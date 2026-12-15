"""Single-bundle transaction with explicit selection and exclusive publication."""
from __future__ import annotations

from pathlib import Path
import plistlib
import tempfile

from .archive import bundles, extract
from .bundle import inspect
from .maintenance import LIBRARY, library, publish


def install(source: Path, root: Path, *, reader=None, selected=None, preview=False,
            offer_update=False, update=None):
    if sum([bool(preview), bool(offer_update), update is not None]) > 1:
        raise ValueError("请只选择一种安装操作")
    root = root.resolve(strict=True)
    folder = root / LIBRARY.lstrip("/")
    with library(root, create=True) as (home, apps):
        system = root / "System/Library/CoreServices/SystemVersion.plist"
        with system.open("rb") as stream:
            guest = plistlib.load(stream)["ProductVersion"]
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
            result.update(path=LIBRARY + app.name, installed=False)
            if not preview:
                result.update(publish(root, home, apps, app, result,
                                      offer_update=offer_update, update=update))
            return result
