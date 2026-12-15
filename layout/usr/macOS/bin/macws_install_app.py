"""Inspect installed apps or import a file. No package scripts, shell commands or launch."""
import argparse
import json
import os
from pathlib import Path
import plistlib
import signal
import sys
import zipfile

# Run with python3 -I -B. Only packaged modules are added to the search path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from macws_apps import maintenance
from macws_apps.install import install
from macws_apps.inspection import inspect_installed

ROOT = Path("/var/mnt/rootfs")


def _terminate(signum, frame):
    # Unwind the decoder and staging contexts on a Host timeout.
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    raise InterruptedError("已取消安装")


def main():
    signal.signal(signal.SIGTERM, _terminate)
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--select")
    parser.add_argument("--license-language", choices=("zh", "en"))
    parser.add_argument("--accepted-license", metavar="TOKEN",
                        help="confirm the exact package and terms previously shown to the user")
    parser.add_argument("--inspect-installed", action="store_true",
                        help="read a guest app's metadata and imports without installing or launching")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--remove", metavar="RECEIPT", help="move a managed app to private backup")
    actions.add_argument("--restore", metavar="RECEIPT", help="restore to the original empty location")
    actions.add_argument("--offer-restore", metavar="RECEIPT",
                         help="check a backup and propose a reversible version change")
    actions.add_argument("--replace-restore", nargs=2, metavar=("RECEIPT", "TOKEN"),
                         help="back up the current version and restore a confirmed backup")
    actions.add_argument("--list-removed", action="store_true", help="list reversible app backups")
    actions.add_argument("--offer-update", action="store_true",
                         help="install if absent, otherwise return a matching update proposal")
    actions.add_argument("--update", metavar="TOKEN", help="apply a confirmed update proposal")
    # Keep raw guest path components intact until the inspector validates them.
    parser.add_argument("source", nargs="?")
    args = parser.parse_args()
    try:
        if os.geteuid() == 0:
            raise ValueError("请使用普通用户导入应用")
        if (args.list_removed or args.remove is not None or args.restore is not None
                or args.offer_restore is not None or args.replace_restore is not None):
            if (args.select is not None or args.preview or args.inspect_installed
                    or args.accepted_license is not None or args.license_language
                    or args.list_removed != (args.source is None)):
                raise ValueError("应用管理参数不完整或冲突")
            if args.list_removed:
                result = {"backups": maintenance.removed(ROOT)}
            elif args.offer_restore is not None:
                result = maintenance.restore_offer(ROOT, args.source, args.offer_restore)
            elif args.replace_restore is not None:
                receipt, proposal = args.replace_restore
                result = maintenance.restore_offer(ROOT, args.source, receipt, replace=proposal)
            else:
                result = maintenance.move(ROOT, args.source, args.remove or args.restore,
                                          restore=args.restore is not None)
        elif not args.source:
            raise ValueError("请选择应用")
        elif args.inspect_installed:
            if (args.preview or args.select is not None or args.offer_update or args.update is not None
                    or args.accepted_license is not None or args.license_language):
                raise ValueError("检查已安装应用时不能选择或导入安装包")
            result = inspect_installed(ROOT, args.source)
            if "error" not in result:
                receipt = maintenance.receipt_for(ROOT, args.source)
                if receipt:
                    result["receipt"] = receipt
        else:
            result = install(Path(args.source), ROOT, preview=args.preview, selected=args.select,
                             offer_update=args.offer_update, update=args.update,
                             language=args.license_language or "zh", accepted_license=args.accepted_license)
    except (UnicodeError, plistlib.InvalidFileException, zipfile.BadZipFile,
            EOFError, KeyError, OverflowError, NotImplementedError) as exc:
        result = {"error": "文件不完整或格式不受支持，请重新下载。", "type": type(exc).__name__}
    except (ValueError, OSError) as exc:
        result = {"error": str(exc)[:512]}
    except Exception as exc:
        result = {"error": "读取安装包失败，未完成安装。", "type": type(exc).__name__}
    print(json.dumps(result, ensure_ascii=True))
    return int("error" in result)


if __name__ == "__main__":
    sys.exit(main())
