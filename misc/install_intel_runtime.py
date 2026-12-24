#!/usr/bin/env python3
"""Provision the validated, optional M2 runtime from local build products.

No Steam files, credentials or Apple game assets are copied. Preserve the
original diagnostic runtime. Run on the iPad host, as the workspace installer.
"""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import tempfile

DEST = Path("/var/mnt/rootfs/usr/local/share/macws/intel")
BIN = Path("TranslatedGame.app/Contents/MacOS")
DIGESTS = {
    BIN / "ocerz": "cc81e3ae2d31a42e33669918df49577f5afbd3bd43d4aa2ff0ac1c7f6a8dc411",
    BIN / "ocerz-umbrella": "b311cd85e2079ceefefc63818eb29254e57be61625f7a447b83f8ee4f6d006cc",
    Path("libGLMetal.dylib"): "b6610802c206ced9e9e1974dc42a9aa4e5e48409d35008aca79023ea1c076934",
    Path("libGLMetalInject.dylib"): "c1424840103802a3fed9d7f8438abaf4168a8c117f055987ce9c81bef074a155",
}
DATA = {
    "apis": "9d32f27d4575d9e68517472357abe7e18e3f8d45f9f1742f347423c046b63085",
    "guest": "a9915c2f203ea0021632be6f870fda795ff6e1bd6dccb3eb15bcee7fe530cd36",
}


def copy(source, dest, executable=False):
    if source.is_symlink() or not source.is_file() or source.stat().st_size > 16 << 20:
        raise ValueError(f"Invalid runtime input {source}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as src, dest.open("xb") as dst:
        shutil.copyfileobj(src, dst)
    dest.chmod(0o755 if executable else 0o644)
    return hashlib.sha256(dest.read_bytes())


def stage(args, out):
    for name, expected in DIGESTS.items():
        source = args.bin / name.name if name.parent == BIN else (
            args.inject if name.name == "libGLMetalInject.dylib" else args.glmetal)
        if copy(source, out / name, True).hexdigest() != expected:
            raise ValueError(f"Unrecognised build of {name}")
    for key, expected in DATA.items():
        directory = args.runtime / key
        digest = hashlib.sha256()
        for path in sorted(directory.rglob("*")):
            if path.name.startswith(".") or path.is_dir():
                continue
            relative = path.relative_to(directory)
            data = copy(path, out / key / relative)
            digest.update(relative.as_posix().encode() + b"\0" + data.digest())
        if digest.hexdigest() != expected:
            raise ValueError(f"Unrecognised {key} runtime")
    entry = Path("/var/jb/usr/macOS/bin/macws_intel_run.sh")
    if entry.stat().st_uid or entry.stat().st_mode & 0o022:
        raise ValueError("Install the package-owned entry script first")
    copy(entry, out / "run.sh")
    out.chmod(0o755)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("bin", "runtime", "glmetal", "inject"):
        parser.add_argument("--" + arg, type=Path, required=True)
    args = parser.parse_args()
    if os.geteuid() or DEST.parent.stat().st_uid or DEST.parent.stat().st_mode & 0o022:
        raise SystemExit("Requires the root-owned macPad runtime directory and installer")
    if os.path.lexists(DEST):
        raise SystemExit(f"Already installed at {DEST}. Preserve or move it before replacement.")
    os.umask(0o022)
    with tempfile.TemporaryDirectory(dir=DEST.parent, prefix=".intel-") as staging:
        out = Path(staging) / "intel"
        stage(args, out)
        out.rename(DEST)
    print(f"Installed the validated macPad Intel runtime at {DEST}")


if __name__ == "__main__":
    main()
