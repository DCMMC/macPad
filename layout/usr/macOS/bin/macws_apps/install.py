"""Single-bundle transaction with explicit selection and exclusive publication."""
from __future__ import annotations

import ctypes
import errno
import fcntl
import os
from pathlib import Path
import plistlib
import sys
import tempfile

from .archive import bundles, extract
from .bundle import inspect


def _publish(app, target):
    # Avoid the check-then-rename race, including a concurrently created
    # empty directory. The stage is on the same volume as the destination.
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        result = libc.renamex_np(os.fsencode(app), os.fsencode(target), 4)  # RENAME_EXCL
    elif hasattr(libc, "renameat2"):
        result = libc.renameat2(-100, os.fsencode(app), -100, os.fsencode(target), 1)
    else:
        raise OSError(errno.ENOTSUP, "缺少独占重命名支持")
    if result:
        err = ctypes.get_errno()
        if err in (errno.EEXIST, errno.ENOTEMPTY):
            raise ValueError("已有同名应用，已保留原版本。请先在 Finder 中移走原应用")
        raise OSError(err, os.strerror(err))


def install(source: Path, root: Path, *, reader=None, selected=None, preview=False):
    root = root.resolve(strict=True)
    home = root / "Users/mobile"
    folder = home / "Applications"
    if (not home.is_dir() or home.resolve() != home or home.stat().st_uid != os.geteuid()
            or folder.is_symlink()):
        raise ValueError("请检查 macOS 的 /Users/mobile/Applications 目录及其所有者")
    folder.mkdir(mode=0o755, exist_ok=True)
    if folder.stat().st_uid != os.geteuid():
        raise ValueError("Applications 目录不属于当前用户")
    system = root / "System/Library/CoreServices/SystemVersion.plist"
    with system.open("rb") as stream:
        guest = plistlib.load(stream)["ProductVersion"]
    # Directory flock avoids creating lock files. A process exit releases it.
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("正在安装其他应用，请稍后再试") from exc
        with tempfile.TemporaryDirectory(prefix=".macpad-import-", dir=folder) as temp:
            stage = Path(temp)
            before = source.lstat()
            extract(source, stage, reader, guest_version=guest)
            after = source.lstat()
            if (before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
                    after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                raise ValueError("安装期间源文件发生变化，请重新选择")
            found = sorted(bundles(stage))
            if not found:
                raise ValueError("未找到独立的 Mac 应用，请选择包含 .app 的安装包")
            if len(found) > 32:
                raise ValueError("安装包包含的应用过多")
            choices = {app.relative_to(stage).as_posix(): app for app in found}
            if selected is None and len(found) > 1:
                return {"choices": list(choices)}
            app = choices.get(selected) if selected is not None else found[0]
            if not app:
                raise ValueError("安装包中找不到选中的应用")
            result = inspect(app, guest)
            if not preview:
                _publish(app, folder / app.name)
            return dict(result, path="/Users/mobile/Applications/" + app.name, installed=not preview)
    finally:
        os.close(fd)
