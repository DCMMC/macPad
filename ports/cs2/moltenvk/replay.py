#!/usr/bin/env python3
"""Run the optional CS2 profile's native Metal and presentation regressions."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def compiler_flags(build: Path) -> list[str]:
    # Use exactly this build's private headers, macros, SDK and C++ ABI.
    commands = subprocess.check_output(
        ["ninja", "-C", str(build), "-t", "commands", "MoltenVK"], text=True)
    (command,) = [shlex.split(line) for line in commands.splitlines()
                  if line.endswith("/MVKCommandEncoderState.mm")]
    return command[:command.index("-MD")]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Prepared MoltenVK tree")
    parser.add_argument("--build", type=Path, required=True, help="Corresponding Ninja build")
    parser.add_argument("--library-dir", type=Path, help="Directory containing an ABI-matched libMoltenVK.1.dylib")
    args = parser.parse_args()
    build = args.build.resolve()
    libdir = (args.library_dir or build / "MoltenVK").resolve()
    library = libdir / "libMoltenVK.1.dylib"
    if not library.is_file():
        parser.error(f"Missing {library}")
    env = dict(os.environ, MACWS_MVK_USE_LEGACY_ARGUMENT_ENCODERS="1",
               MVK_CONFIG_DEFER_SHADER_WRITE="0", DYLD_LIBRARY_PATH=str(libdir))
    flags = compiler_flags(build)
    failed = False
    with tempfile.TemporaryDirectory() as temp:
        for name in ("moltenvk-resource-usage-replay", "moltenvk-descriptor-range-replay"):
            exe = Path(temp) / name
            subprocess.run([*flags, "-Wno-unguarded-availability-new", str(HERE / (name + ".mm")),
                            "-x", "none", str(library), "-framework", "Metal", "-framework",
                            "Foundation", "-framework", "IOSurface", "-Wl,-rpath," + str(libdir),
                            "-o", str(exe)], cwd=build, check=True)
            failed |= subprocess.run([str(exe)], env=env).returncode != 0
    # Replay lifetimes with the selected source, independently of the dylib.
    for script in ("replay_present.py", "replay_drawable.py"):
        failed |= subprocess.run([sys.executable, str(HERE / script),
                                  "--source", str(args.source)]).returncode != 0
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
