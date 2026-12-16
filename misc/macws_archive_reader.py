"""Offline deployment checks for the optional standalone macPad DMG reader."""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tarfile


BUILDER = Path(__file__).with_name("build_app_archive_reader.sh")
ROOT = Path("/var/jb/usr/macOS")
FALLBACK = Path("/var/jb/usr/bin/7z")
NOTICES = ("License.txt", "copying.txt", "unRarLicense.txt")


def release():
    # Use the build script's pins without sourcing it or contacting the network.
    script = BUILDER.read_text()
    version = re.findall(r"^version=([0-9]+\.[0-9]+)$", script, re.M)
    digest = re.findall(r"^digest=([0-9a-f]{64})$", script, re.M)
    if len(version) != 1 or len(digest) != 1:
        raise ValueError("Cannot identify pinned 7-Zip release")
    return version[0], digest[0]


def files(version):
    yield "bin/macpad-7zz"
    for leaf in (*NOTICES, "README.txt", BUILDER.name, f"7zip-{version}.tar.gz"):
        yield "share/7zip/" + leaf


def check_target(binary):
    # The builder emits a thin arm64 iPhoneOS executable. Never execute a
    # candidate on the build Mac or mistake a macOS 7zz for the iPad reader.
    with binary.open("rb") as stream:
        magic, cpu, subtype, kind, count, size, _, _ = struct.unpack("<8I", stream.read(32))
        if ((magic, cpu, subtype, kind) != (0xfeedfacf, 0x0100000c, 0, 2)
                or count > 4096 or size > 4 << 20):
            raise ValueError("Expected the thin arm64 macpad-7zz executable")
        commands = stream.read(size)
    offset = 0
    platforms = []
    for _ in range(count):
        cmd, length = struct.unpack_from("<II", commands, offset)
        if length < 8 or length % 8 or offset + length > len(commands):
            raise ValueError("Invalid macpad-7zz load commands")
        if cmd == 0x32 and length >= 24:  # LC_BUILD_VERSION
            platforms.append(struct.unpack_from("<I", commands, offset + 8)[0])
        offset += length
    if offset != size or platforms != [2]:
        raise ValueError("Expected an iPhoneOS build of macpad-7zz")


def manifest(root):
    version, expected = release()
    digest = hashlib.sha256()
    source = f"share/7zip/7zip-{version}.tar.gz"
    for directory in ("bin", "share", "share/7zip"):
        if (root / directory).is_symlink():
            raise ValueError(f"Linked reader directory: {directory}")
    for name in files(version):
        path = root / name
        if path.is_symlink() or not path.is_file() or not path.stat().st_size:
            raise ValueError(f"Missing or invalid DMG reader file: {name}")
        checksum = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1 << 20), b""):
                checksum.update(block)
        if name == source and checksum.hexdigest() != expected:
            raise ValueError("DMG reader source differs from the pinned release")
        digest.update(checksum.digest())
    check_target(root / "bin/macpad-7zz")
    share = root / "share/7zip"
    if (share / BUILDER.name).read_bytes() != BUILDER.read_bytes():
        raise ValueError("DMG reader rebuild script differs from the pinned release")
    with tarfile.open(root / source, "r:gz") as archive:
        for name in NOTICES:
            entry = archive.extractfile(f"7zip-{version}/DOC/{name}")
            if entry is None or entry.read() != (share / name).read_bytes():
                raise ValueError(f"DMG reader notice differs from source: {name}")
    return digest.hexdigest()


def formats(reader):
    if not reader.is_file() or not os.access(reader, os.X_OK):
        return set()
    try:
        result = subprocess.run([reader, "i", "-sns-", "-sccUTF-8", "-y"],
                                stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, timeout=10, check=True,
                                env={"PATH": "/var/jb/usr/bin:/usr/bin:/bin", "LANG": "en_US.UTF-8"})
    except (OSError, subprocess.SubprocessError):
        return set()
    rows = result.stdout.partition(b"Formats:")[2].partition(b"Codecs:")[0]
    # Some system 7z builds prefix format flags with a library index.
    names = set()
    for row in rows.splitlines():
        fields = row.split()
        if fields and fields[0].isdigit():
            fields = fields[1:]
        if len(fields) >= 3:
            names.add(fields[1])
    return {name for name in ("HFS", "APFS") if name.encode() in names and b"Dmg" in names}


def probe(full, required):
    # Match archive._dmg exactly. A present but broken reader hides 7z.
    packaged = ROOT / "bin/macpad-7zz"
    reader = packaged if packaged.is_file() else FALLBACK
    available = formats(reader)
    print(f"DMG reader {reader}: declared formats {','.join(sorted(available)) or 'none'}",
          file=sys.stderr)
    if len(available) != 2:
        print("For HFS+ and APFS, supply APP_ARCHIVE_READER or run "
              "misc/build_app_archive_reader.sh --source LOCAL_TARBALL before deployment.",
              file=sys.stderr)
        if required or (full and reader == packaged):
            raise ValueError("Complete DMG support required")
    if full and reader == packaged:
        # A full dpkg upgrade can remove a reader from the previous package.
        # Only reuse it with matching source and redistribution notices.
        manifest(ROOT)
        print(ROOT)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("files")
    commands.add_parser("manifest").add_argument("directory", type=Path)
    check = commands.add_parser("probe")
    check.add_argument("--full", action="store_true")
    check.add_argument("--required", action="store_true")
    args = parser.parse_args()
    if args.action == "files":
        print(*files(release()[0]), sep="\n")
    elif args.action == "manifest":
        print(manifest(args.directory))
    else:
        probe(args.full, args.required)


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, struct.error, ValueError, tarfile.TarError) as exc:
        sys.exit(f"DMG reader preflight failed: {exc}")
