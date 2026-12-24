#!/usr/bin/env python3
"""Build the optional SDL3 macabi library from the user's installed Steam.

The current Steam client embeds an MTLB 2.2 archive without MDSZ tags or
a target OS byte. Its seven offsets, module hashes and decoded triples are
checked before converting to the current metal2metal input layout. Never
write to a Steam depot or redistribute the source or output library.
"""
import argparse
import hashlib
from pathlib import Path
import re
import struct
import subprocess
import tempfile

import repack_metallib_macabi as metal
from install_stray_exact_metallib import fnv1a64

SOURCE_SHA256 = "d3b97331d7421ac8d7a9ee6aaa925bb7f1d3428853d514c2a5bf32c2b1fd702b"
OUTPUT_SHA256 = "7a5ac439eda8fa7ade1a1aad98ad5e3be98703f0242946940091d3fceb606b88"
LENGTH = 38225
SOURCE_TRIPLE = "air64-apple-macosx10.11.0"


def embedded_library(image):
    if image.stat().st_size > 32 << 20:
        raise ValueError("SDL image exceeds the profile bound")
    data = image.read_bytes()
    for match in re.finditer(b"MTLB", data):
        lib = data[match.start():match.start() + LENGTH]
        if hashlib.sha256(lib).hexdigest() == SOURCE_SHA256:
            return lib
    raise ValueError("No matching SDL Metal library in this Steam build")


def check_module(module, llvm_dis, target):
    text = subprocess.run([llvm_dis, "-o", "-", "-"], input=module,
                          stdout=subprocess.PIPE, check=True).stdout.decode()
    triples = [m.group("triple") for m in metal.AIR_TARGET_LINE.finditer(text)]
    if triples != [target]:
        raise ValueError(f"Unexpected AIR target {triples}")


def normalize(lib, llvm_dis):
    if len(lib) != LENGTH or hashlib.sha256(lib).hexdigest() != SOURCE_SHA256:
        raise ValueError("Unrecognised SDL source library")
    start, size, public, _, _, _, air, air_size = struct.unpack_from("<8Q", lib, 24)
    count = metal.u32(lib, start)
    if count != 7 or public != start + size + 4 or air + air_size != len(lib):
        raise ValueError("Unexpected SDL function table")
    groups = []
    pos = start + 4
    for _ in range(count):
        group = lib[pos:pos + metal.u32(lib, pos)]
        offset = metal.u64(group, group.index(b"OFFT") + 6 + 16)
        groups.append((offset, group))
        pos += len(group)
    if pos != public or groups[0][0] != 0:
        raise ValueError("Unaccounted function or bitcode bytes")
    out = bytearray(lib[:start + 4])
    for (begin, group), (end, _) in zip(groups, groups[1:] + [(air_size, b"")]):
        module = lib[air + begin:air + end]
        tag = group.index(b"HASH") + 6
        if begin >= end or end > air_size or not group.endswith(b"ENDT") or (
                hashlib.sha256(module).digest() != group[tag:tag + 32]):
            raise ValueError("Invalid SDL bitcode offset or hash")
        check_module(module, llvm_dis, SOURCE_TRIPLE)
        length_tag = struct.pack("<4sHQ", b"MDSZ", 8, len(module))
        out.extend(struct.pack("<I", len(group) + len(length_tag)))
        out.extend(group[4:-4] + length_tag + b"ENDT")
    # 2.7 also terminates the header extension list, even when empty.
    # This marker is outside the function group byte count.
    group_delta = len(out) - public
    out.extend(b"ENDT")
    delta = len(out) - public
    out.extend(lib[public:])
    struct.pack_into("<Q", out, 32, size + group_delta)
    for offset in (16, 40, 56, 72):
        struct.pack_into("<Q", out, offset, metal.u64(lib, offset) + delta)
    struct.pack_into("<HH", out, 6, *metal.CURRENT_MTLB_FILE_VERSION)
    struct.pack_into("<BHH", out, 11, metal.MACOS_TARGET_OS, 10, 11)
    metal.parse_function_records(out)
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sdl", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--llvm", type=Path, default=Path("/opt/homebrew/opt/llvm@15/bin"))
    args = parser.parse_args()
    llvm_dis = (args.llvm / "llvm-dis").resolve()
    source = embedded_library(args.sdl)
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        normalized = work / "sdl-macos.metallib"
        normalized.write_bytes(normalize(source, llvm_dis))
        output = work / "sdl-macabi.metallib"
        metal.main([str(normalized), str(output), "--llvm-dis", str(llvm_dis),
                    "--llvm-as", str((args.llvm / "llvm-as").resolve()),
                    "--auto-lower-known-air"])
        result = output.read_bytes()
        records = metal.parse_function_records(result)
        if len(records) != 7:
            raise ValueError("Incomplete converted library")
        for rec in records:
            pos = metal.u64(result, 72) + rec["bitcode_offset"]
            module = result[pos:pos + rec["bitcode_size"]]
            h, _ = rec["tags"]["HASH"]
            if hashlib.sha256(module).digest() != result[h:h + 32]:
                raise ValueError("Converted module digest mismatch")
            check_module(module, llvm_dis, metal.get_profile(metal.DEFAULT_PROFILE).target_triple)
    if hashlib.sha256(result).hexdigest() != OUTPUT_SHA256:
        raise ValueError("Output differs from the tested profile. Use LLVM 15.0.7.")
    print(f"verified {len(records)} functions, {len(result)} bytes, "
          f"FNV {fnv1a64(result):016x}, SHA-256 {hashlib.sha256(result).hexdigest()}")
    with args.output.open("xb") as dest:
        dest.write(result)


if __name__ == "__main__":
    main()
