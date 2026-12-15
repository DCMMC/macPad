"""Read direct imports for explicit installed guest apps. Does not launch or copy.

Run as an ordinary iPad user, for example

    python3 -I -B misc/macws_app_matrix.py '/Applications/Example.app'

Add --services for a bounded inventory of embedded XPC bundles and the
physical system framework versions named by the main executable. These
are on-disk declarations, not evidence of registration or an XPC reply.
Use --framework to inspect an exact system framework install name separately.

    python3 -I -B misc/macws_app_matrix.py --framework /System/Library/Frameworks/WebKit.framework/Versions/A/WebKit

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
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--root", type=Path, default=Path("/var/mnt/rootfs"))
    parser.add_argument("--modules", type=Path, default=Path("/var/jb/usr/macOS/bin"))
    parser.add_argument("--services", action="store_true",
                        help="report XPC identities and their exact bundle paths")
    parser.add_argument("--framework", action="append", default=[], metavar="IMAGE",
                        help="inspect this versioned system framework separately (repeatable)")
    parser.add_argument("apps", nargs="*")
    args = parser.parse_args(argv)
    if os.geteuid() == 0:
        parser.error("run as an ordinary user")
    if (not 1 <= len(args.apps) + len(args.framework) <= 16
            or not args.root.is_absolute() or not args.modules.is_absolute()):
        parser.error("use absolute directories and 1 to 16 explicit guest paths")
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(args.modules))
    try:
        from macws_apps import inspection
        if args.services or args.framework:
            from macws_apps import services
    except ImportError:
        parser.error("missing macPad app modules, use --modules with a current build")
    if not all(inspection.valid_path(p, matrix=True) for p in args.apps):
        parser.error("expected an explicit guest application path")
    if args.framework and not all(services.valid_framework(p) for p in args.framework):
        parser.error("expected a versioned system framework image")
    guest = inspection.guest_version(args.root)
    if not guest:
        parser.error("cannot determine the guest macOS version")
    rows = [inspection.inspect_row(args.root, guest, p, matrix=True)
            for p in dict.fromkeys(args.apps)]
    if args.services:
        for row in rows:
            row["services"] = services.inspect_services(args.root, row["path"])
    report = dict(scope="static-only", guest=guest, apps=rows)
    if args.framework:
        report["frameworks"] = [services.inspect_framework(args.root, name)
                                for name in dict.fromkeys(args.framework)]
    print(json.dumps(report, separators=(",", ":")))


if __name__ == "__main__":
    main()
