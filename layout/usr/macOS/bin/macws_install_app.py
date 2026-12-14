"""User-initiated installation. No package scripts, shell commands or launch."""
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
from macws_apps.install import install


def _terminate(signum, frame):
    # Unwind the decoder and staging contexts on a Host timeout.
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    raise InterruptedError("已取消安装")


def main():
    signal.signal(signal.SIGTERM, _terminate)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--select")
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    try:
        if os.geteuid() == 0:
            raise ValueError("请使用普通用户导入应用")
        result = install(args.source, Path("/var/mnt/rootfs"),
                         preview=args.preview, selected=args.select)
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
