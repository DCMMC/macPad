#!/usr/bin/env python3
"""Stable CLI for MacWS's profile-driven Metal AIR-to-AIR translator."""

from __future__ import annotations

import argparse
import pathlib
import sys

import repack_metallib_macabi
from metal2metal_manifest import verify_runtime_manifest


def main(argv: list[str] | None = None) -> None:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if not arguments or arguments[0] in ("-h", "--help"):
        print(
            "usage: metal2metal.py translate INPUT OUTPUT [options]\n"
            "       metal2metal.py verify-runtime-manifest MANIFEST "
            "--source SOURCE --output OUTPUT [--device-reader]"
        )
        return
    command = arguments.pop(0)
    if command == "translate":
        repack_metallib_macabi.main(arguments)
        return
    if command == "verify-runtime-manifest":
        parser = argparse.ArgumentParser(prog=(
            "metal2metal.py verify-runtime-manifest"
        ))
        parser.add_argument("manifest", type=pathlib.Path)
        parser.add_argument("--source", required=True, type=pathlib.Path)
        parser.add_argument("--output", required=True, type=pathlib.Path)
        parser.add_argument("--runtime-source-path")
        parser.add_argument("--runtime-output-path")
        parser.add_argument("--device-reader", action="store_true",
                            help="Parse every output module with the installed Apple LLVM")
        args = parser.parse_args(arguments)
        manifest = verify_runtime_manifest(
            args.manifest, args.source, args.output
        )
        # Staged files can have temporary names and a host-side root prefix.
        # Check both guest paths explicitly when a route owner provides them.
        paths = (args.runtime_source_path, args.runtime_output_path)
        if any(path is not None for path in paths):
            for label, path in zip(("source", "output"), paths):
                if not path or not path.startswith("/") or manifest[label].get("runtime_path") != path:
                    parser.error(f"{label} runtime path missing or mismatched")
        if args.device_reader:
            from metal2metal_reader import AppleAIRReader, verify_air_modules
            try:
                count = verify_air_modules(args.output, manifest, AppleAIRReader())
            except (OSError, AttributeError, ValueError) as exc:
                raise SystemExit(f"Metal device verification failed: {exc}") from exc
            print(f"device-readable={count}")
        print(
            f"verified profile={manifest['profile']} "
            f"translated={len(manifest['translated_functions'])} "
            f"manifest={args.manifest}"
        )
        return
    raise SystemExit(f"unknown metal2metal command: {command}")


if __name__ == "__main__":
    main()
