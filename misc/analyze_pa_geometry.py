"""Inventory AArch64 Chromium PartitionAlloc geometry in one thin Mach-O.

This is a read-only porting aid. It reports, but never rewrites, the exact
move-wide sizes, logical masks, non-mask materializations and folded UBFX
super-page indices needed before creating a UUID-locked iPadOS profile.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
from pathlib import Path

import patch_electron_pa_ios_va as engine


VALUES = (
    4 << 30,
    8 << 30,
    16 << 30,
    32 << 30,
    0xFFFFFFFE00000000,
    0xFFFFFFFC00000000,
    0xFFFFFFF800000000,
    0x00000001FFFFFFFF,
    0x00000003FFFFFFFF,
    0x00000007FFFFFFFF,
)


def summarize(offsets: list[int]) -> dict[str, object]:
    return {
        "count": len(offsets),
        "offsets": [f"{offset:#x}" for offset in offsets]
        if len(offsets) <= 128
        else [
            *[f"{offset:#x}" for offset in offsets[:32]],
            "...",
            *[f"{offset:#x}" for offset in offsets[-32:]],
        ],
    }


def analyze(path: Path) -> dict[str, object]:
    data = bytearray(path.read_bytes())
    image_uuid, text_address, text_size, text_offset = engine.parse_macho(data)
    move: dict[int, list[int]] = {value: [] for value in VALUES}
    masks: dict[int, list[int]] = {value: [] for value in VALUES}
    retained: dict[int, list[int]] = {value: [] for value in VALUES}
    ubfx_21_13: list[dict[str, object]] = []
    for offset in range(text_offset, text_offset + text_size, 4):
        word = struct.unpack_from("<I", data, offset)[0]
        moved = engine.decode_move_wide(word)
        if moved in move:
            move[moved].append(offset)
        logical = engine.decode_logical_immediate(word)
        if logical in masks:
            (masks if engine.is_logical_mask_operation(word) else retained)[
                logical
            ].append(offset)
        # UBFM Xd,Xn,#21,#33 is the compiler's folded spelling of
        # (address & (16GiB-1)) >> 21. Its UBFX alias has width 13.
        if (
            (word & 0xFF800000) == 0xD3000000
            and ((word >> 16) & 0x3F) == 21
            and ((word >> 10) & 0x3F) == 33
        ):
            ubfx_21_13.append(
                {
                    "offset": f"{offset:#x}",
                    "word": f"{word:#010x}",
                    "source": (word >> 5) & 31,
                    "destination": word & 31,
                }
            )
    return {
        "path": str(path),
        "sha256": hashlib.sha256(data).hexdigest(),
        "uuid": image_uuid,
        "text_address": f"{text_address:#x}",
        "text_offset": f"{text_offset:#x}",
        "text_size": f"{text_size:#x}",
        "move_wide": {
            f"{value:#018x}": summarize(move[value]) for value in VALUES
        },
        "logical_masks": {
            f"{value:#018x}": summarize(masks[value]) for value in VALUES
        },
        "retained_logical_materializations": {
            f"{value:#018x}": summarize(retained[value]) for value in VALUES
        },
        "ubfx_21_13": ubfx_21_13,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("image", type=Path)
    arguments = parser.parse_args()
    print(json.dumps(analyze(arguments.image), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
