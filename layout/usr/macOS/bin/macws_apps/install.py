"""Single-bundle transaction with explicit selection and exclusive publication."""
from __future__ import annotations

from pathlib import Path
import os
import plistlib
import stat
import tempfile

from macws_verify_code_signature import verify_stream
from . import bundle
from .archive import bundles, extract
from .components import directory
from .inspection import visit_component_images
from .maintenance import LIBRARY, library, publish


COMPONENT_BYTES = 64 << 20


def _native_tool(stream, size):
    """Use the importer's macOS executable rules, including its platform checks."""
    try:
        return any(bundle._inspect_slice(stream, start, length)
                   for start, length in bundle.native_slices(stream, size))
    except ValueError:
        return False


def _component_pages(app, executable, member, missing_modes):
    """Advisory checks in the selected staging directory, never on launch."""
    remaining = COMPONENT_BYTES
    matched = failed = restored = 0

    def check(stream, st, info, loader, name):
        nonlocal remaining, matched, failed, restored
        if st.st_size <= remaining:
            remaining -= st.st_size
            outcome = verify_stream(stream, st)
            if outcome is True:
                # Only an explicit ZIP provenance record can opt a helper in.
                # Use this same staged descriptor and leave source files alone.
                if (missing_modes and stat.S_IMODE(st.st_mode) == 0o644
                        and st.st_nlink == 1 and st.st_uid == os.geteuid()
                        and "/".join((member, *loader, name)) in missing_modes
                        and (info is None or info.get("CFBundleExecutable") == name)
                        and _native_tool(stream, st.st_size)):
                    if os.fstat(stream.fileno()).st_ctime_ns != st.st_ctime_ns:
                        return dict(reason="unchecked")
                    os.fchmod(stream.fileno(), 0o744)
                    restored += 1
                matched += 1
                return {}
            if outcome is False:
                failed += 1
                return dict(reason="page-mismatch")
        return dict(reason="unchecked")

    with directory(app, "Contents") as contents:
        with directory(contents, "MacOS") as folder:
            main = os.stat(executable, dir_fd=folder, follow_symlinks=False)
        report = visit_component_images(contents, main, check, stable=True)
    return dict(matched=matched, failed=failed, unchecked=report["count"] - matched - failed,
                truncated=report["truncated"], samples=[row["name"] for row in report["samples"]]), restored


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
            missing_modes = extract(source, stage, reader, guest_version=guest)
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
            result = bundle.inspect(app, guest)
            children, restored = _component_pages(app, result["executable"],
                                                  app.relative_to(stage).as_posix(), missing_modes)
            result["codePages"] = dict(main="matched", launch="untested", components=children)
            if restored:
                result["restoredExecutables"] = restored
            result.update(path=LIBRARY + app.name, installed=False)
            if not preview:
                result.update(publish(root, home, apps, app, result,
                                      offer_update=offer_update, update=update))
            return result
