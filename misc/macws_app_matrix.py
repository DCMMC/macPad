"""Read direct imports for explicit installed guest apps. Does not launch or copy.

Run as an ordinary iPad user, for example

    python3 -I -B misc/macws_app_matrix.py '/Applications/Example.app'

Use --modules /absolute/path/to/layout/usr/macOS/bin for a trusted source
checkout. The root and module directory are separate from guest bundle paths.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/var/mnt/rootfs"))
    parser.add_argument("--modules", type=Path, default=Path("/var/jb/usr/macOS/bin"))
    parser.add_argument("apps", nargs="+")
    args = parser.parse_args(argv)
    if os.geteuid() == 0:
        parser.error("run as an ordinary user")
    if len(args.apps) > 16 or not args.root.is_absolute() or not args.modules.is_absolute():
        parser.error("use absolute directories and at most 16 explicit guest paths")
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(args.modules))
    try:
        from macws_apps import inspection
    except ImportError:
        parser.error("missing macPad app modules, use --modules with a current build")
    if not all(inspection.valid_path(p, matrix=True) for p in args.apps):
        parser.error("expected an explicit guest application path")
    guest = inspection.guest_version(args.root)
    if not guest:
        parser.error("cannot determine the guest macOS version")
    rows = [inspection.inspect_row(args.root, guest, p, matrix=True)
            for p in dict.fromkeys(args.apps)]
    print(json.dumps(dict(scope="static-only", guest=guest, apps=rows), separators=(",", ":")))


if __name__ == "__main__":
    main()
