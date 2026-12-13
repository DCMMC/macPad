"""Verify that every Mach-O slice's CodeDirectory matches its code bytes.

This intentionally validates only the executable code slots used to decide
whether a file must be re-signed.  Entitlement/profile policy remains owned by
sign_installed.sh.  Unknown signature layouts fail closed so the caller signs
the file again instead of trusting a stale CodeDirectory hash.
"""

from __future__ import annotations

import hashlib
import struct
import sys
from pathlib import Path


LC_CODE_SIGNATURE = 0x1D
CSMAGIC_EMBEDDED_SIGNATURE = 0xFADE0CC0
CSMAGIC_CODEDIRECTORY = 0xFADE0C02


class InvalidSignature(ValueError):
    pass


def _u32(data: bytes, offset: int, endian: str) -> int:
    if offset < 0 or offset + 4 > len(data):
        raise InvalidSignature("truncated integer")
    return struct.unpack_from(endian + "I", data, offset)[0]


def _u64(data: bytes, offset: int, endian: str) -> int:
    if offset < 0 or offset + 8 > len(data):
        raise InvalidSignature("truncated integer")
    return struct.unpack_from(endian + "Q", data, offset)[0]


def _slices(data: bytes) -> list[tuple[int, int]]:
    if len(data) < 4:
        raise InvalidSignature("file is too short")
    magic = data[:4]
    fat_formats = {
        b"\xca\xfe\xba\xbe": (">", False),
        b"\xbe\xba\xfe\xca": ("<", False),
        b"\xca\xfe\xba\xbf": (">", True),
        b"\xbf\xba\xfe\xca": ("<", True),
    }
    if magic not in fat_formats:
        return [(0, len(data))]
    endian, is_64 = fat_formats[magic]
    count = _u32(data, 4, endian)
    entry_size = 32 if is_64 else 20
    if count == 0 or count > 64 or 8 + count * entry_size > len(data):
        raise InvalidSignature("invalid fat architecture table")
    result: list[tuple[int, int]] = []
    for index in range(count):
        entry = 8 + index * entry_size
        if is_64:
            offset = _u64(data, entry + 8, endian)
            size = _u64(data, entry + 16, endian)
        else:
            offset = _u32(data, entry + 8, endian)
            size = _u32(data, entry + 12, endian)
        if size == 0 or offset > len(data) or size > len(data) - offset:
            raise InvalidSignature("fat slice is outside the file")
        result.append((offset, size))
    return result


def _code_directory_hash(data: bytes, hash_type: int) -> bytes:
    if hash_type == 1:
        return hashlib.sha1(data).digest()
    if hash_type in (2, 3):
        return hashlib.sha256(data).digest()
    if hash_type == 4:
        return hashlib.sha384(data).digest()
    raise InvalidSignature(f"unsupported CodeDirectory hash type {hash_type}")


def _verify_code_directory(
    whole_file: bytes, slice_offset: int, slice_size: int, blob: bytes
) -> None:
    if len(blob) < 44 or _u32(blob, 0, ">") != CSMAGIC_CODEDIRECTORY:
        raise InvalidSignature("invalid CodeDirectory")
    length = _u32(blob, 4, ">")
    if length < 44 or length > len(blob):
        raise InvalidSignature("invalid CodeDirectory length")
    version = _u32(blob, 8, ">")
    hash_offset = _u32(blob, 16, ">")
    code_slots = _u32(blob, 28, ">")
    code_limit = _u32(blob, 32, ">")
    hash_size = blob[36]
    hash_type = blob[37]
    page_shift = blob[39]
    if version >= 0x20300:
        if length < 64:
            raise InvalidSignature("truncated CodeDirectory v0x20300")
        code_limit_64 = _u64(blob, 56, ">")
        if code_limit_64:
            code_limit = code_limit_64
    if code_limit == 0 or code_limit > slice_size:
        raise InvalidSignature("CodeDirectory code limit is outside slice")
    if hash_size == 0 or hash_size > 64:
        raise InvalidSignature("invalid CodeDirectory hash size")
    page_size = code_limit if page_shift == 0 else 1 << page_shift
    if page_size <= 0 or page_size > (1 << 30):
        raise InvalidSignature("invalid CodeDirectory page size")
    expected_slots = (code_limit + page_size - 1) // page_size
    if code_slots != expected_slots or code_slots == 0:
        raise InvalidSignature("CodeDirectory code-slot count mismatch")
    if hash_offset > length or code_slots > (length - hash_offset) // hash_size:
        raise InvalidSignature("CodeDirectory code hashes are truncated")

    for index in range(code_slots):
        begin = index * page_size
        end = min(begin + page_size, code_limit)
        page = whole_file[slice_offset + begin:slice_offset + end]
        digest = _code_directory_hash(page, hash_type)[:hash_size]
        stored_offset = hash_offset + index * hash_size
        stored = blob[stored_offset:stored_offset + hash_size]
        if digest != stored:
            raise InvalidSignature(f"code-slot {index} hash mismatch")


def _verify_slice(data: bytes, slice_offset: int, slice_size: int) -> None:
    image = data[slice_offset:slice_offset + slice_size]
    if len(image) < 28:
        raise InvalidSignature("Mach-O slice is too short")
    thin_formats = {
        b"\xcf\xfa\xed\xfe": ("<", 32),
        b"\xfe\xed\xfa\xcf": (">", 32),
        b"\xce\xfa\xed\xfe": ("<", 28),
        b"\xfe\xed\xfa\xce": (">", 28),
    }
    if image[:4] not in thin_formats:
        raise InvalidSignature("slice is not Mach-O")
    endian, header_size = thin_formats[image[:4]]
    command_count = _u32(image, 16, endian)
    command_bytes = _u32(image, 20, endian)
    if command_count > 4096 or header_size + command_bytes > len(image):
        raise InvalidSignature("invalid Mach-O load commands")
    cursor = header_size
    signature: tuple[int, int] | None = None
    for _ in range(command_count):
        command = _u32(image, cursor, endian)
        command_size = _u32(image, cursor + 4, endian)
        if command_size < 8 or cursor + command_size > header_size + command_bytes:
            raise InvalidSignature("invalid Mach-O load command")
        if command == LC_CODE_SIGNATURE:
            if command_size < 16 or signature is not None:
                raise InvalidSignature("invalid LC_CODE_SIGNATURE")
            signature = (
                _u32(image, cursor + 8, endian),
                _u32(image, cursor + 12, endian),
            )
        cursor += command_size
    if signature is None:
        raise InvalidSignature("missing LC_CODE_SIGNATURE")
    data_offset, data_size = signature
    if data_size < 12 or data_offset > len(image) or data_size > len(image) - data_offset:
        raise InvalidSignature("code signature is outside slice")
    superblob = image[data_offset:data_offset + data_size]
    if _u32(superblob, 0, ">") != CSMAGIC_EMBEDDED_SIGNATURE:
        raise InvalidSignature("unsupported embedded-signature container")
    super_length = _u32(superblob, 4, ">")
    blob_count = _u32(superblob, 8, ">")
    if (super_length < 12 or super_length > len(superblob) or blob_count > 64 or
            12 + blob_count * 8 > super_length):
        raise InvalidSignature("invalid embedded-signature index")
    directories = 0
    for index in range(blob_count):
        blob_offset = _u32(superblob, 12 + index * 8 + 4, ">")
        if blob_offset + 8 > super_length:
            raise InvalidSignature("signature blob is outside container")
        blob_length = _u32(superblob, blob_offset + 4, ">")
        if blob_length < 8 or blob_length > super_length - blob_offset:
            raise InvalidSignature("invalid signature blob length")
        blob = superblob[blob_offset:blob_offset + blob_length]
        if _u32(blob, 0, ">") != CSMAGIC_CODEDIRECTORY:
            continue
        _verify_code_directory(data, slice_offset, slice_size, blob)
        directories += 1
    if directories == 0:
        raise InvalidSignature("missing CodeDirectory")


def verify_file(path: Path) -> bool:
    try:
        data = path.read_bytes()
        for slice_offset, slice_size in _slices(data):
            _verify_slice(data, slice_offset, slice_size)
        return True
    except (OSError, InvalidSignature, OverflowError, struct.error):
        return False


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(f"usage: {argv[0]} MACHO", file=sys.stderr)
        return 64
    return 0 if verify_file(Path(argv[1])) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
