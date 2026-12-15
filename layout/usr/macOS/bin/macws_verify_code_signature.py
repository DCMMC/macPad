"""Check embedded Mach-O code pages using bounded reads on one descriptor.

This checks file consistency only. It cannot identify the publisher, verify
bundle resources or predict whether the OS will allow execution.
"""

from __future__ import annotations

import hashlib
import os
import stat
import struct
import sys
from pathlib import Path

LC_CODE_SIGNATURE = 0x1D
CSMAGIC_EMBEDDED_SIGNATURE = 0xFADE0CC0
CSMAGIC_CODEDIRECTORY = 0xFADE0C02
_BLOCK = 256 << 10
_HASHES = {1: (hashlib.sha1, 20), 2: (hashlib.sha256, 32),
           3: (hashlib.sha256, 20), 4: (hashlib.sha384, 48)}


class InvalidSignature(ValueError):
    """The input does not describe a supported set of code pages."""


class PageMismatch(InvalidSignature):
    """A supported code slot disagrees with the actual file bytes."""


class _Region:
    """Offsets in load commands, embedded containers and slices have distinct bases."""

    def __init__(self, stream, base, size):
        self.stream = stream
        self.base = base
        self.size = size

    def part(self, offset, size):
        if offset < 0 or size <= 0 or offset + size > self.size:
            raise InvalidSignature("range outside container")
        return _Region(self.stream, self.base + offset, size)

    def read(self, offset, size):
        if offset < 0 or size < 0 or size > _BLOCK or offset + size > self.size:
            raise InvalidSignature("read outside container")
        self.stream.seek(self.base + offset)
        data = self.stream.read(size)
        if len(data) != size:
            raise InvalidSignature("short read")
        return data

    def unpack(self, fmt, offset=0):
        return struct.unpack(fmt, self.read(offset, struct.calcsize(fmt)))


def _slices(file):
    magic = file.read(0, 4)
    formats = {
        b"\xca\xfe\xba\xbe": (">", False),
        b"\xbe\xba\xfe\xca": ("<", False),
        b"\xca\xfe\xba\xbf": (">", True),
        b"\xbf\xba\xfe\xca": ("<", True),
    }
    if magic not in formats:
        yield file
        return
    endian, wide = formats[magic]
    count, = file.unpack(endian + "I", 4)
    stride = 32 if wide else 20
    if not 1 <= count <= 64:
        raise InvalidSignature("invalid architecture count")
    table_end = 8 + count * stride
    ranges = []
    for index in range(count):
        offset, size = file.unpack(endian + ("QQ" if wide else "II"), 16 + index * stride)
        ranges.append((offset, size))
    end = table_end
    for offset, size in sorted(ranges):
        if offset < end:
            raise InvalidSignature("overlapping slices")
        yield file.part(offset, size)
        end = offset + size


def _verify_code_directory(image, blob):
    (magic, length, version, _, hash_offset, _, _, slots, limit,
     hash_size, hash_type, _, shift) = blob.unpack(">9I4B")
    if magic != CSMAGIC_CODEDIRECTORY or length < 44 or length != blob.size:
        raise InvalidSignature("invalid CodeDirectory")
    if version >= 0x20300:
        large_limit, = blob.unpack(">Q", 56)
        limit = large_limit or limit
    if not 0 < limit <= image.size or shift > 30:
        raise InvalidSignature("invalid code limit or page size")
    algorithm, expected_size = _HASHES.get(hash_type, (None, None))
    if hash_size != expected_size:
        raise InvalidSignature("unsupported code hash format")
    page = 1 << shift if shift else limit
    if slots != (limit + page - 1) // page:
        raise InvalidSignature("code-slot count mismatch")
    hashes = blob.part(hash_offset, slots * hash_size)

    # Read a run of slot digests and pages together. Repeatedly seeking
    # between the file's start and signature for every 4 KiB page is costly.
    batch = min(_BLOCK // hash_size, max(1, _BLOCK // page))
    for first in range(0, slots, batch):
        count = min(batch, slots - first)
        expected = hashes.read(first * hash_size, count * hash_size)
        start = first * page
        length = min(limit - start, count * page)
        if length > _BLOCK:
            # A large page (including a single unpaged image) is one digest.
            digest = algorithm()
            for off in range(0, length, _BLOCK):
                digest.update(image.read(start + off, min(_BLOCK, length - off)))
            actual = digest.digest()[:hash_size]
        else:
            data = memoryview(image.read(start, length))
            actual = b"".join(algorithm(data[i:i + page]).digest()[:hash_size]
                              for i in range(0, length, page))
        if expected != actual:
            raise PageMismatch("code page hash mismatch")


def _verify_slice(image):
    formats = {
        b"\xcf\xfa\xed\xfe": ("<", 32), b"\xfe\xed\xfa\xcf": (">", 32),
        b"\xce\xfa\xed\xfe": ("<", 28), b"\xfe\xed\xfa\xce": (">", 28),
    }
    magic = image.read(0, 4)
    if magic not in formats:
        raise InvalidSignature("slice is not Mach-O")
    endian, header_size = formats[magic]
    count, size = image.unpack(endian + "II", 16)
    if count > 4096:
        raise InvalidSignature("invalid load command count")
    commands = image.part(header_size, size)
    cursor = 0
    signature = None
    for _ in range(count):
        tag, length = commands.unpack(endian + "II", cursor)
        if length < 8 or cursor + length > size:
            raise InvalidSignature("invalid load command")
        if tag == LC_CODE_SIGNATURE:
            if length < 16 or signature is not None:
                raise InvalidSignature("invalid LC_CODE_SIGNATURE")
            signature = image.part(*commands.unpack(endian + "II", cursor + 8))
        cursor += length
    if signature is None or cursor != size:
        raise InvalidSignature("missing signature or invalid command size")
    magic, length, count = signature.unpack(">III")
    if magic != CSMAGIC_EMBEDDED_SIGNATURE or count > 64 or 12 + count * 8 > length:
        raise InvalidSignature("invalid embedded-signature index")
    container = signature.part(0, length)
    directories = []
    for index in range(count):
        offset, = container.unpack(">I", 16 + index * 8)
        kind, size = container.unpack(">II", offset)
        if size < 8:
            raise InvalidSignature("invalid embedded blob")
        blob = container.part(offset, size)
        if kind == CSMAGIC_CODEDIRECTORY:
            directories.append(blob)
    if not 1 <= len(directories) <= 6:  # Primary plus up to five alternate slots.
        raise InvalidSignature("unsupported CodeDirectory count")
    for blob in directories:
        _verify_code_directory(image, blob)


def verify_stream(stream, before):
    """True for matching pages, False for a mismatch, None for unverifiable data."""
    if not stat.S_ISREG(before.st_mode):
        return None
    try:
        for image in _slices(_Region(stream, 0, before.st_size)):
            _verify_slice(image)
        result = True
    except PageMismatch:
        result = False
    except (InvalidSignature, OverflowError, struct.error):
        return None
    after = os.fstat(stream.fileno())
    if (not os.path.samestat(before, after) or before.st_size != after.st_size
            or before.st_ctime_ns != after.st_ctime_ns):
        return None
    return result


def verify_file(path: Path) -> bool:
    try:
        with path.open("rb") as stream:
            return verify_stream(stream, os.fstat(stream.fileno())) is True
    except InterruptedError:
        raise
    except OSError:
        return False


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(f"usage: {argv[0]} MACHO", file=sys.stderr)
        return 64
    return 0 if verify_file(Path(argv[1])) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
