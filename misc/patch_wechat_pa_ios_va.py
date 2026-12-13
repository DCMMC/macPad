"""Port exact WeChat 4.1.15 Chromium PartitionAlloc images to iPadOS VA.

The official universal build contains three independent macOS Chromium
allocators. ``libmmmojo.dylib`` reserves two 16-GiB core pools, while the
embedded WeChatAppEx Framework and its helper executable each reserve a glued
32-GiB region and divide it into the same two pools.  The target iPad kernel
cannot reserve the intervals required by those unmodified images.

This UUID- and whole-file-hash-locked transform changes the complete allocator
geometry to Chromium's 8-GiB iOS shape: allocation sizes, inlined pool masks,
the few RE-confirmed register-form mask materializations, and folded
super-page indices move together.  It does not bypass an allocation result or
an allocator check.  Unknown files and partially patched files fail closed.

Invoke with python3; the target jailbreak rejects script shebang execution.
"""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import shutil
import struct
import sys
from pathlib import Path

import patch_electron_pa_ios_va as engine


OLD_CORE_BASE_MASK = 0xFFFFFFFC00000000
NEW_CORE_BASE_MASK = 0xFFFFFFFE00000000
OLD_CORE_OFFSET_MASK = 0x00000003FFFFFFFF
NEW_CORE_OFFSET_MASK = 0x00000001FFFFFFFF
OLD_GLUE_BASE_MASK = 0xFFFFFFF800000000
NEW_GLUE_BASE_MASK = 0xFFFFFFFC00000000
OLD_GLUE_OFFSET_MASK = 0x00000007FFFFFFFF
NEW_GLUE_OFFSET_MASK = 0x00000003FFFFFFFF


PROFILES = (
    {
        "name": "WeChat 4.1.15.22 libmmmojo arm64 / iPadOS VA",
        "uuid": "4c4c4440-5555-3144-a1fa-0531763c9deb",
        "input_sha256s": {
            "e70449f249cb316a8569686b7b7ee67ea5155d19c94e20bed322e8a9a21193bc",
        },
        "patched_text_sha256": (
            "77310d71194ccd18714c3d64ff0dc0d5195435f2534f24c8752a061cad6413b4"
        ),
        "logical_map": {
            OLD_CORE_BASE_MASK: NEW_CORE_BASE_MASK,
        },
        "exact_logical": {},
        "logical_counts": {
            OLD_CORE_BASE_MASK: 981,
        },
        # One MOV/ORR form belongs to the vectorized core-pool classifier and
        # is rewritten explicitly below; no other equal materialization exists.
        "retained_counts": {
            OLD_CORE_BASE_MASK: 0,
        },
        "materializations": {
            # RE-confirmed via UUID +0x1286f4: the value is duplicated into a
            # vector and ANDed with candidate addresses before comparing with
            # PartitionAddressSpace's core-pool base.
            0x001286F4: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
        },
        # RE-confirmed via PartitionAddressSpace::Init at UUID +0x121a24.
        "move_wide": {
            0x00121A4C: (16 << 30, 8 << 30),
            0x00121A50: (16 << 30, 8 << 30),
            0x00121A54: (16 << 30, 8 << 30),
            0x00121A88: (16 << 30, 8 << 30),
            0x00121ABC: (16 << 30, 8 << 30),
            0x00121AD0: (16 << 30, 8 << 30),
        },
        # RE-confirmed ReservationOffsetTable folded index.  The source
        # register is X19 in this image, so lock the complete instruction.
        "word_patches": {
            0x000AF784: (0xD3558668, 0xD3558268),
        },
        # This image uses classic lazy-bind opcodes rather than chained
        # fixups. Its initializer also runs before an inserted-library
        # constructor can safely rewrite __la_symbol_ptr. Keep the entry start
        # and total byte count unchanged while selecting flat lookup and the
        # same-length exported adapter name `_mwmp`.
        "lazy_mmap_import": {
            "dataoff": 0x001A8948,
            "datasize": 0x00001888,
            "entry_offset": 0x030D,
            "old_entry": bytes.fromhex(
                "72b0022012405f6d6d6170009000"
            ),
            "new_entry": bytes.fromhex(
                "72b0023e405f6d776d7000900000"
            ),
        },
    },
    {
        "name": "WeChat 4.1.15.22 WeChatAppEx Framework arm64 / iPadOS VA",
        "uuid": "4c4c44da-5555-3144-a1bd-eaed57c34496",
        "input_sha256s": {
            "597c01fa2a3917379c62d34fdc48b9ea3e3ef175dbb45496ff5e987c109a8ef6",
        },
        "patched_text_sha256": (
            "fd9d5b814b591fe9370ca3bf5fa0a5f2fcdaabeb762061d7c5aaa44a029626b1"
        ),
        "logical_map": {
            OLD_CORE_BASE_MASK: NEW_CORE_BASE_MASK,
            OLD_CORE_OFFSET_MASK: NEW_CORE_OFFSET_MASK,
        },
        "logical_counts": {
            OLD_CORE_BASE_MASK: 41595,
            OLD_CORE_OFFSET_MASK: 542,
        },
        # Equal MOV/ORR constants outside this manifest are deliberately left
        # unchanged.  Several encode unrelated packed values, just as in V8.
        "retained_counts": {
            OLD_CORE_BASE_MASK: 121,
            OLD_CORE_OFFSET_MASK: 18,
        },
        # Only these twelve 32-GiB base masks classify against the glued-pool
        # global at 0xb65b000+0xb80 and therefore follow its new 16-GiB
        # geometry.  Four other AND masks with the same numeric value at
        # +0x68ffb8c/+0x6902430/+0x690eb8c/+0x69103d8 are RE-confirmed signed
        # arithmetic, and every 0x7ffffffff AND is a non-PA bit operation.
        # Leaving those unrelated instructions intact is load-bearing.
        "exact_logical": {
            0x0636DBD0: (OLD_GLUE_BASE_MASK, NEW_GLUE_BASE_MASK),
            0x06375A8C: (OLD_GLUE_BASE_MASK, NEW_GLUE_BASE_MASK),
            0x06376BF0: (OLD_GLUE_BASE_MASK, NEW_GLUE_BASE_MASK),
            0x06377D40: (OLD_GLUE_BASE_MASK, NEW_GLUE_BASE_MASK),
            0x0637821C: (OLD_GLUE_BASE_MASK, NEW_GLUE_BASE_MASK),
            0x06378AB4: (OLD_GLUE_BASE_MASK, NEW_GLUE_BASE_MASK),
            0x06378D8C: (OLD_GLUE_BASE_MASK, NEW_GLUE_BASE_MASK),
            0x06378E58: (OLD_GLUE_BASE_MASK, NEW_GLUE_BASE_MASK),
            0x06379D78: (OLD_GLUE_BASE_MASK, NEW_GLUE_BASE_MASK),
            0x0637AEC8: (OLD_GLUE_BASE_MASK, NEW_GLUE_BASE_MASK),
            0x0637B148: (OLD_GLUE_BASE_MASK, NEW_GLUE_BASE_MASK),
            0x0637B5E8: (OLD_GLUE_BASE_MASK, NEW_GLUE_BASE_MASK),
        },
        "materializations": {
            # RE-confirmed in the allocator ownership/classification paths
            # around PartitionAddressSpace::Init, not selected by value alone.
            0x06369CD4: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x06369D48: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x0636A4A0: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x0636C84C: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x0636C8DC: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x0636C974: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
        },
        # RE-confirmed via PartitionAddressSpace::Init at UUID +0x636a388.
        "move_wide": {
            0x0636A3BC: (32 << 30, 16 << 30),
            0x0636A3C0: (32 << 30, 16 << 30),
            0x0636A3E4: (16 << 30, 8 << 30),
            0x0636A40C: (16 << 30, 8 << 30),
            0x0636A428: (16 << 30, 8 << 30),
            0x0636A464: (16 << 30, 8 << 30),
        },
        # All folded ReservationOffsetTable indices reported by the exact
        # __text scan.  Shrinking 16 GiB to 8 GiB changes width 13 to 12.
        "word_patches": {
            # RE-confirmed via PartitionAddressSpace::Init +0x636a388 and its
            # mapper +0x1a266a8: x0 is the preferred mapping hint, x1/x2 are
            # the complete glued reservation size/alignment, and the mapper
            # still rejects any returned address that violates alignment.
            # The original zero asks the macOS random-hint provider for an
            # address; on iPadOS that path reaches the 32-GiB over-allocation
            # fallback and returns ENOMEM.  Prefer the probe-validated aligned
            # 32-GiB base without MAP_FIXED; libc and PartitionAlloc retain
            # authority to reject a collision or a nonconforming result.
            0x0636A3B8: (0xD2800000, 0xD2C00100),
            0x000085F0: (0xD3558408, 0xD3558008),
            0x00010D7C: (0xD3558408, 0xD3558008),
            0x000DB434: (0xD3558408, 0xD3558008),
            0x0636CCE8: (0xD3558408, 0xD3558008),
        },
        # AppEx is part of WeChat's initial dependency closure. Its chained
        # libSystem mmap bind is fixed before an inserted-library constructor
        # can receive an add-image callback, so runtime GOT rewriting is too
        # late. Redirect only import 0x172 to the same-length `_mwmp` symbol
        # via flat lookup. libmachook exports that exact mmap-compatible entry
        # and validates the caller UUID/instruction window before adapting the
        # aligned reservation. Every offset and header field below is locked
        # to this UUID/hash profile.
        "chained_mmap_import": {
            "dataoff": 0x0B704000,
            "datasize": 0x0004D998,
            "starts_offset": 0x20,
            "imports_offset": 0x420,
            "symbols_offset": 0x48F4,
            "imports_count": 0x1135,
            "imports_format": 1,
            "symbols_format": 0,
            "import_index": 0x172,
            "name_offset": 0x44F0,
            "old_entry": 0x0089E042,
            "new_entry": 0x0089E0FE,
            "old_name": b"_mmap\0",
            "new_name": b"_mwmp\0",
        },
    },
    {
        "name": "WeChat 4.1.15.22 WeChatAppEx helper arm64 / iPadOS VA",
        "uuid": "4c4c44e0-5555-3144-a1ef-34db4930ec1d",
        "input_sha256s": {
            "157a471a4af338cc5b08287f5d296e8e841e29ac20696f82f0b6bbac87a54139",
        },
        "text_vm_bias": 0x100000000,
        "patched_text_sha256": (
            "77fc34856549bcfcff08ca4b85b50fe4134881823a297b93b8ef187a5275c0bf"
        ),
        "logical_map": {
            OLD_CORE_BASE_MASK: NEW_CORE_BASE_MASK,
        },
        "logical_counts": {
            OLD_CORE_BASE_MASK: 78,
        },
        "retained_counts": {
            OLD_CORE_BASE_MASK: 0,
        },
        # RE-confirmed in the helper's compiled PartitionAlloc ownership,
        # freelist and pointer-classification paths. Unlike the much larger
        # Framework image, every equal MOV/ORR materialization in this small
        # helper belongs to that allocator copy. They are listed explicitly
        # so an updated binary cannot silently broaden the transform.
        "materializations": {
            0x00001A7C: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00001C64: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00002300: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00002464: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x000029DC: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00002D78: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00002F4C: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x000035C0: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00003730: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x000038B0: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00003E8C: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00004050: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x000046F0: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x000048C8: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00004EEC: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x000051C4: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x0000578C: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x000058FC: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00005A7C: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00018744: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00019888: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00019FF0: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x0001A1D4: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x0001B5CC: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x0001B640: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x0001BB74: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x0001BBEC: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x0001C7F0: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x0001DA60: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x0001DF44: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x0001DF98: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x0001E0BC: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x0001E894: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x0001EA00: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x0001F020: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x0001F18C: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x0001F7CC: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x0001F938: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x0001FF78: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x000200E4: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x000209A8: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00020B10: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00020C84: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00020E28: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x000218F8: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00021A60: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00021BD4: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00021D78: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x000227A4: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x0002290C: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00023100: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00023268: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00023C2C: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00023D8C: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x000240A0: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x0002420C: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00024C98: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00024E20: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00025074: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00025288: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x0002597C: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x0002604C: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00026190: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x000269A0: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
            0x00026F60: (OLD_CORE_BASE_MASK, NEW_CORE_BASE_MASK),
        },
        # RE-confirmed via the helper's PartitionAddressSpace::Init at
        # UUID +0x197a0. Keep the already-aligned 32-GiB preferred address,
        # shrink only the glued reservation and its two core-pool sizes.
        "move_wide": {
            0x000197D4: (32 << 30, 16 << 30),
            0x000197F0: (16 << 30, 8 << 30),
            0x00019810: (16 << 30, 8 << 30),
            0x00019824: (16 << 30, 8 << 30),
            0x00019850: (16 << 30, 8 << 30),
        },
        # RE-confirmed glued-pool classifiers. Each compares against the
        # global established by PartitionAddressSpace::Init before entering
        # the core-pool classifier; all seven therefore follow 32 -> 16 GiB.
        "exact_logical": {
            0x000234E8: (OLD_GLUE_BASE_MASK, NEW_GLUE_BASE_MASK),
            0x00024594: (OLD_GLUE_BASE_MASK, NEW_GLUE_BASE_MASK),
            0x00025648: (OLD_GLUE_BASE_MASK, NEW_GLUE_BASE_MASK),
            0x00025B24: (OLD_GLUE_BASE_MASK, NEW_GLUE_BASE_MASK),
            0x000263BC: (OLD_GLUE_BASE_MASK, NEW_GLUE_BASE_MASK),
            0x000265A4: (OLD_GLUE_BASE_MASK, NEW_GLUE_BASE_MASK),
            0x00026670: (OLD_GLUE_BASE_MASK, NEW_GLUE_BASE_MASK),
        },
        "word_patches": {
            0x00018138: (0xD3558408, 0xD3558008),
            0x000182AC: (0xD3558408, 0xD3558008),
        },
        # The executable uses chained fixups, and its initializer executes
        # before a late rebinder can take effect. Redirect only its exact mmap
        # import to the ABI-identical flat `_mwmp` adapter.
        "chained_mmap_import": {
            "dataoff": 0x00070000,
            "datasize": 0x000013C0,
            "starts_offset": 0x20,
            "imports_offset": 0x78,
            "symbols_offset": 0x3E8,
            "imports_count": 0xDC,
            "imports_format": 1,
            "symbols_format": 0,
            "import_index": 0x82,
            "name_offset": 0x0A5B,
            "old_entry": 0x0014B61F,
            "new_entry": 0x0014B6FE,
            "old_name": b"_mmap\0",
            "new_name": b"_mwmp\0",
        },
    },
)


LC_DYLD_CHAINED_FIXUPS = 0x80000034
LC_DYLD_INFO_ONLY = 0x80000022


def load_commands(data: bytearray) -> list[tuple[int, int, int]]:
    if len(data) < 32 or data[:4] != b"\xcf\xfa\xed\xfe":
        raise ValueError("import profile requires arm64 Mach-O")
    command_count, command_bytes = struct.unpack_from("<II", data, 16)
    if command_count > 4096 or 32 + command_bytes > len(data):
        raise ValueError("invalid Mach-O load commands")
    cursor = 32
    commands_end = 32 + command_bytes
    result: list[tuple[int, int, int]] = []
    for _ in range(command_count):
        if cursor + 8 > commands_end:
            raise ValueError("truncated Mach-O load command")
        command, command_size = struct.unpack_from("<II", data, cursor)
        if command_size < 8 or cursor + command_size > commands_end:
            raise ValueError("invalid Mach-O load command")
        result.append((command, command_size, cursor))
        cursor += command_size
    return result


def lazy_mmap_import_offset(
    data: bytearray, profile: dict[str, object], *, patched: bool
) -> int:
    spec = profile.get("lazy_mmap_import")
    if not spec:
        raise ValueError("profile has no lazy mmap import")
    matches = [
        (size, offset) for command, size, offset in load_commands(data)
        if command == LC_DYLD_INFO_ONLY
    ]
    if len(matches) != 1 or matches[0][0] != 48:
        raise ValueError(f"invalid LC_DYLD_INFO_ONLY commands {matches!r}")
    command_offset = matches[0][1]
    fields = struct.unpack_from("<10I", data, command_offset + 8)
    lazy_bind_off, lazy_bind_size = fields[6], fields[7]
    expected = (spec["dataoff"], spec["datasize"])
    if (lazy_bind_off, lazy_bind_size) != expected:
        raise ValueError(
            "lazy-bind payload "
            f"{(lazy_bind_off, lazy_bind_size)!r}; expected {expected!r}"
        )
    entry_offset = lazy_bind_off + spec["entry_offset"]
    expected_entry = spec["new_entry"] if patched else spec["old_entry"]
    actual = bytes(data[entry_offset:entry_offset + len(expected_entry)])
    if actual != expected_entry:
        raise ValueError(
            f"lazy mmap import {actual.hex()}; expected "
            f"{expected_entry.hex()}"
        )
    return entry_offset


def patch_lazy_mmap_import(
    data: bytearray, profile: dict[str, object]
) -> list[int]:
    spec = profile.get("lazy_mmap_import")
    if not spec:
        return []
    offset = lazy_mmap_import_offset(data, profile, patched=False)
    data[offset:offset + len(spec["new_entry"])] = spec["new_entry"]
    lazy_mmap_import_offset(data, profile, patched=True)
    return [offset]


def chained_mmap_import_offsets(
    data: bytearray, profile: dict[str, object], *, patched: bool
) -> tuple[int, int]:
    spec = profile.get("chained_mmap_import")
    if not spec:
        raise ValueError("profile has no chained mmap import")
    commands: list[tuple[int, int]] = []
    for command, command_size, cursor in load_commands(data):
        if command == LC_DYLD_CHAINED_FIXUPS:
            if command_size != 16:
                raise ValueError("invalid LC_DYLD_CHAINED_FIXUPS size")
            commands.append(struct.unpack_from("<II", data, cursor + 8))
    expected_command = (spec["dataoff"], spec["datasize"])
    if commands != [expected_command]:
        raise ValueError(
            f"chained-fixups command {commands!r}; expected "
            f"{[expected_command]!r}"
        )

    dataoff, datasize = commands[0]
    if dataoff + datasize > len(data):
        raise ValueError("chained-fixups payload is outside file")
    header = struct.unpack_from("<7I", data, dataoff)
    expected_header = (
        0,
        spec["starts_offset"],
        spec["imports_offset"],
        spec["symbols_offset"],
        spec["imports_count"],
        spec["imports_format"],
        spec["symbols_format"],
    )
    if header != expected_header:
        raise ValueError(
            f"chained-fixups header {header!r}; expected {expected_header!r}"
        )
    if spec["imports_format"] != 1:
        raise ValueError("only DYLD_CHAINED_IMPORT is supported")
    import_offset = (
        dataoff + spec["imports_offset"] + 4 * spec["import_index"]
    )
    symbol_offset = dataoff + spec["symbols_offset"] + spec["name_offset"]
    expected_entry = spec["new_entry"] if patched else spec["old_entry"]
    expected_name = spec["new_name"] if patched else spec["old_name"]
    actual_entry = struct.unpack_from("<I", data, import_offset)[0]
    actual_name = bytes(data[symbol_offset:symbol_offset + len(expected_name)])
    if actual_entry != expected_entry or actual_name != expected_name:
        raise ValueError(
            "chained mmap import mismatch: "
            f"entry={actual_entry:#010x} name={actual_name!r}; expected "
            f"entry={expected_entry:#010x} name={expected_name!r}"
        )
    if actual_entry >> 9 != spec["name_offset"]:
        raise ValueError("chained mmap import name offset changed")
    return import_offset, symbol_offset


def patch_chained_mmap_import(
    data: bytearray, profile: dict[str, object]
) -> list[int]:
    spec = profile.get("chained_mmap_import")
    if not spec:
        return []
    import_offset, symbol_offset = chained_mmap_import_offsets(
        data, profile, patched=False
    )
    struct.pack_into("<I", data, import_offset, spec["new_entry"])
    data[symbol_offset:symbol_offset + len(spec["new_name"])] = \
        spec["new_name"]
    chained_mmap_import_offsets(data, profile, patched=True)
    return [import_offset, symbol_offset]


def profile_for_hash(digest: str) -> dict[str, object]:
    for profile in PROFILES:
        if digest in profile["input_sha256s"]:
            return profile
    supported = sorted(
        digest
        for profile in PROFILES
        for digest in profile["input_sha256s"]
    )
    raise ValueError(
        f"unsupported input SHA-256 {digest}; expected one of {supported}"
    )


def profile_for_uuid(image_uuid: str) -> dict[str, object]:
    matches = [
        profile for profile in PROFILES
        if image_uuid.lower() == profile["uuid"]
    ]
    if len(matches) != 1:
        supported = sorted(profile["uuid"] for profile in PROFILES)
        raise ValueError(
            f"unsupported WeChat UUID {image_uuid}; expected one of {supported}"
        )
    return matches[0]


def transformed_data(input_path: Path) -> tuple[bytearray, dict[str, object]]:
    data = bytearray(input_path.read_bytes())
    input_digest = hashlib.sha256(data).hexdigest()
    profile = profile_for_hash(input_digest)
    image_uuid, text_address, text_size, text_offset = engine.parse_macho(data)
    if image_uuid.lower() != profile["uuid"]:
        raise ValueError(
            f"input hash selected UUID {profile['uuid']}, got {image_uuid}"
        )
    expected_text_address = text_offset + profile.get("text_vm_bias", 0)
    if text_address != expected_text_address:
        raise ValueError(
            f"unexpected __text VM/file relation {text_address:#x}/"
            f"{text_offset:#x}; expected VM {expected_text_address:#x}"
        )
    if text_offset + text_size > len(data):
        raise ValueError("__text extends beyond file")

    logical_map = profile["logical_map"]
    materializations = profile["materializations"]
    logical_counts: Counter[int] = Counter()
    retained_counts: Counter[int] = Counter()
    changed: list[int] = []
    applied_materializations: list[int] = []
    for offset in range(text_offset, text_offset + text_size, 4):
        word = struct.unpack_from("<I", data, offset)[0]
        immediate = engine.decode_logical_immediate(word)
        if immediate not in logical_map:
            continue
        if engine.is_logical_mask_operation(word):
            logical_counts[immediate] += 1
            struct.pack_into(
                "<I", data, offset,
                engine.rewrite_logical_immediate(word, logical_map[immediate]),
            )
            changed.append(offset)
            continue
        explicit = materializations.get(offset)
        if explicit is None:
            retained_counts[immediate] += 1
            continue
        old_value, new_value = explicit
        opcode = (word >> 29) & 3
        source_register = (word >> 5) & 31
        if (immediate != old_value or opcode != 1 or source_register != 31):
            raise ValueError(
                f"materialization {offset:#x}: unexpected word {word:#010x}"
            )
        struct.pack_into(
            "<I", data, offset,
            engine.rewrite_logical_immediate(word, new_value),
        )
        applied_materializations.append(offset)
        changed.append(offset)

    observed_logical_counts = {
        value: logical_counts[value] for value in logical_map
    }
    observed_retained_counts = {
        value: retained_counts[value] for value in logical_map
    }
    if observed_logical_counts != profile["logical_counts"]:
        raise ValueError(
            "logical-immediate manifest mismatch: "
            f"got {observed_logical_counts}, "
            f"expected {profile['logical_counts']}"
        )
    if observed_retained_counts != profile["retained_counts"]:
        raise ValueError(
            "retained-immediate manifest mismatch: "
            f"got {observed_retained_counts}, "
            f"expected {profile['retained_counts']}"
        )
    if set(applied_materializations) != set(materializations):
        raise ValueError(
            "materialization manifest mismatch: "
            f"got {sorted(applied_materializations)}, "
            f"expected {sorted(materializations)}"
        )

    exact_logical_patches: list[int] = []
    for offset, (old_value, new_value) in profile["exact_logical"].items():
        word = struct.unpack_from("<I", data, offset)[0]
        actual = engine.decode_logical_immediate(word)
        if actual != old_value or not engine.is_logical_mask_operation(word):
            raise ValueError(
                f"exact logical patch {offset:#x}: unexpected word "
                f"{word:#010x} value={actual!r}"
            )
        struct.pack_into(
            "<I", data, offset,
            engine.rewrite_logical_immediate(word, new_value),
        )
        exact_logical_patches.append(offset)
        changed.append(offset)

    move_patches: list[int] = []
    for offset, (old_value, new_value) in profile["move_wide"].items():
        word = struct.unpack_from("<I", data, offset)[0]
        actual = engine.decode_move_wide(word)
        if actual != old_value:
            raise ValueError(
                f"move-wide {offset:#x}: got {actual!r}, expected {old_value:#x}"
            )
        struct.pack_into(
            "<I", data, offset, engine.rewrite_move_wide(word, new_value)
        )
        move_patches.append(offset)
        changed.append(offset)

    word_patches: list[int] = []
    for offset, (old_word, new_word) in profile["word_patches"].items():
        actual = struct.unpack_from("<I", data, offset)[0]
        if actual != old_word:
            raise ValueError(
                f"word patch {offset:#x}: got {actual:#010x}, "
                f"expected {old_word:#010x}"
            )
        struct.pack_into("<I", data, offset, new_word)
        word_patches.append(offset)
        changed.append(offset)

    lazy_import_patches = patch_lazy_mmap_import(data, profile)
    chained_import_patches = patch_chained_mmap_import(data, profile)

    text_digest = hashlib.sha256(
        data[text_offset:text_offset + text_size]
    ).hexdigest()
    manifest = {
        "profile": profile["name"],
        "uuid": image_uuid,
        "input_sha256": input_digest,
        "output_sha256": hashlib.sha256(data).hexdigest(),
        "patched_text_sha256": text_digest,
        "logical_counts": {
            f"{value:#018x}": logical_counts[value]
            for value in logical_map
        },
        "retained_logical_counts": {
            f"{value:#018x}": retained_counts[value]
            for value in logical_map
        },
        "materializations": [
            f"{offset:#x}" for offset in sorted(applied_materializations)
        ],
        "exact_logical": [
            f"{offset:#x}" for offset in sorted(exact_logical_patches)
        ],
        "move_wide": [f"{offset:#x}" for offset in sorted(move_patches)],
        "word_patches": [f"{offset:#x}" for offset in sorted(word_patches)],
        "chained_import_patches": [
            f"{offset:#x}" for offset in chained_import_patches
        ],
        "lazy_import_patches": [
            f"{offset:#x}" for offset in lazy_import_patches
        ],
        "total_instructions_changed": len(changed),
    }
    return data, manifest


def patch(input_path: Path, output_path: Path) -> dict[str, object]:
    if input_path.resolve() == output_path.resolve():
        raise ValueError("input and output must differ; preserve the original")
    data, manifest = transformed_data(input_path)
    profile = profile_for_hash(manifest["input_sha256"])
    expected_text = profile["patched_text_sha256"]
    if not expected_text:
        raise ValueError(
            "profile output hash is not sealed; inspect the derived manifest "
            f"and set patched_text_sha256={manifest['patched_text_sha256']}"
        )
    if manifest["patched_text_sha256"] != expected_text:
        raise ValueError(
            "patched __text SHA-256 "
            f"{manifest['patched_text_sha256']}; expected {expected_text}"
        )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(data)
    shutil.copymode(input_path, output_path)
    return manifest


def verify_patched(input_path: Path) -> dict[str, object]:
    data = bytearray(input_path.read_bytes())
    image_uuid, text_address, text_size, text_offset = engine.parse_macho(data)
    profile = profile_for_uuid(image_uuid)
    expected_text_address = text_offset + profile.get("text_vm_bias", 0)
    if text_address != expected_text_address:
        raise ValueError(
            f"unexpected __text VM/file relation {text_address:#x}/"
            f"{text_offset:#x}; expected VM {expected_text_address:#x}"
        )
    expected_text = profile["patched_text_sha256"]
    if not expected_text:
        raise ValueError("profile output hash is not sealed")
    actual_text = hashlib.sha256(
        data[text_offset:text_offset + text_size]
    ).hexdigest()
    if actual_text != expected_text:
        raise ValueError(
            f"unported or partial __text SHA-256 {actual_text}; "
            f"expected {expected_text}"
        )
    if profile.get("chained_mmap_import"):
        chained_mmap_import_offsets(data, profile, patched=True)
    if profile.get("lazy_mmap_import"):
        lazy_mmap_import_offset(data, profile, patched=True)
    return {
        "profile": profile["name"],
        "uuid": image_uuid,
        "patched_text_sha256": actual_text,
        "pool_size_gib": 8,
        "status": "verified",
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--derive-manifest", action="store_true",
        help="compute the exact candidate output manifest without writing it",
    )
    parser.add_argument(
        "--verify-patched", action="store_true",
        help="verify an already-ported arm64 slice without modifying it",
    )
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path, nargs="?")
    arguments = parser.parse_args()
    try:
        if arguments.derive_manifest:
            if arguments.output is not None or arguments.verify_patched:
                parser.error("--derive-manifest accepts only one input")
            _, manifest = transformed_data(arguments.input)
        elif arguments.verify_patched:
            if arguments.output is not None:
                parser.error("--verify-patched accepts only one input")
            manifest = verify_patched(arguments.input)
        else:
            if arguments.output is None:
                parser.error("output is required when applying the port")
            manifest = patch(arguments.input, arguments.output)
    except (OSError, ValueError, struct.error) as error:
        print(f"patch_wechat_pa_ios_va: {error}", file=sys.stderr)
        return 1
    print(json.dumps(manifest, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
