"""Single-bundle transaction with explicit selection and exclusive publication."""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import os
import plistlib
import secrets
import stat
import sys

from macws_verify_code_signature import verify_stream
from . import bundle
from .archive import MAX_CHOICES, ZipChoices, bundles, extract
from .components import directory
from .inspection import visit_component_images
from .license import PackageReview, ReviewRequired
from .maintenance import LIBRARY, STALE, check_library, library, publish, refresh_fingerprint


COMPONENT_BYTES = 64 << 20
USER_FOLDERS = ("Desktop", "Documents", "Downloads", "Movies", "Music", "Pictures")
def _live_admission_root(root):
    """True only for the device rootfs, including /var -> /private/var."""
    resolved = Path(root).resolve()
    live = {Path("/").resolve(), Path("/var/mnt/rootfs").resolve(),
            Path("/private/var/mnt/rootfs")}
    return resolved in live


def _admit_published_bundle(root, path):
    """Re-sign and trustcache a published user bundle on the live device.

    Temporary test roots never talk to autosignd. Admission mutates Mach-O
    signatures, so the install receipt is rewritten afterwards.
    Runtime-confirmed on 2026-12-26: Path("/var/mnt/rootfs").resolve() is
    /private/var/mnt/rootfs, so a literal /var comparison skipped admission
    after a successful Hex Fiend publication.
    """
    if not _live_admission_root(root):
        return
    try:
        helper_dir = str(Path(__file__).resolve().parents[1])
        if helper_dir not in sys.path:
            sys.path.insert(0, helper_dir)
        from macws_user_app_admit import admit
        if admit(path):
            refresh_fingerprint(root, path)
    except (OSError, RuntimeError, ValueError, ImportError) as error:
        # Publication already succeeded. The next launch retries admission.
        print("USER-APP-ADMISSION deferred: " + str(error), file=sys.stderr)


def _initialize_user_folders(home):
    """Complete a minimal login home after the user has confirmed an install.

    Work relative to the UID-owned home descriptor. Never traverse, replace
    or change permissions on existing user entries, including aliases.
    """
    unavailable = 0
    for name in USER_FOLDERS:
        try:
            try:
                os.mkdir(name, 0o700, dir_fd=home)
            except FileExistsError:
                pass
            st = os.stat(name, dir_fd=home, follow_symlinks=False)
            if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid():
                unavailable += 1
        except InterruptedError:
            raise
        except OSError:
            # A failed folder creation cannot undo a committed publication.
            unavailable += 1
    return unavailable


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

    def check(stream, st, info, loader, name, *, plugin=False):
        nonlocal remaining, matched, failed, restored
        if st.st_size <= remaining:
            remaining -= st.st_size
            outcome = verify_stream(stream, st)
            if outcome is True:
                # Only an explicit ZIP provenance record can opt a helper in.
                # Use this same staged descriptor and leave source files alone.
                if (not plugin and missing_modes and stat.S_IMODE(st.st_mode) == 0o644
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


@contextmanager
def _staging(root, home, apps, source):
    """Create and remove only this import, even if Finder moves Applications."""
    name = ".macpad-import-" + secrets.token_hex(8)
    stage = root / LIBRARY.lstrip("/") / name
    os.mkdir(name, 0o700, dir_fd=apps)
    with directory(apps, name) as fd:
        identity = os.fstat(fd)
        try:
            before = source.lstat()

            def recheck():
                check_library(root, home, apps)
                if not os.path.samestat(identity, os.stat(name, dir_fd=apps, follow_symlinks=False)):
                    raise ValueError(STALE)
                after = source.lstat()
                if (not os.path.samestat(before, after) or before.st_size != after.st_size
                        or before.st_mtime_ns != after.st_mtime_ns or before.st_ctime_ns != after.st_ctime_ns):
                    raise ValueError("安装期间源文件发生变化，请重新选择")

            recheck()
            yield stage, recheck
        finally:
            # Python 3.9 lacks shutil.rmtree(dir_fd=...). Walk from the open
            # stage, never from a potentially replaced user-facing pathname.
            for _, dirs, files, parent in os.fwalk(".", topdown=False, dir_fd=fd):
                for leaf in files:
                    os.unlink(leaf, dir_fd=parent)
                for child in dirs:
                    if stat.S_ISLNK(os.stat(child, dir_fd=parent, follow_symlinks=False).st_mode):
                        os.unlink(child, dir_fd=parent)
                    else:
                        os.rmdir(child, dir_fd=parent)
            if os.path.samestat(identity, os.stat(name, dir_fd=apps, follow_symlinks=False)):
                os.rmdir(name, dir_fd=apps)


def install(source: Path, root: Path, *, reader=None, selected=None, preview=False,
            offer_update=False, update=None, language="zh", accepted_license=None):
    if sum([bool(preview), bool(offer_update), update is not None]) > 1:
        raise ValueError("请只选择一种安装操作")
    review = PackageReview(language, accepted_license, preview=preview)
    root = root.resolve(strict=True)
    with library(root, create=True, staging=True) as (home, apps):
        system = root / "System/Library/CoreServices/SystemVersion.plist"
        with system.open("rb") as stream:
            guest = plistlib.load(stream)["ProductVersion"]
        with _staging(root, home, apps, source) as (stage, recheck):
            try:
                missing_modes = extract(source, stage, reader, guest_version=guest, review=review,
                                        selected=selected)
            except ZipChoices as choices:
                review.verify()
                recheck()
                return {"choices": choices.paths}
            except ReviewRequired:
                # Stop before extracting a licensed payload. Recheck the
                # provider file before showing even the license to the user.
                if not review.pending:
                    raise
            review.verify()
            recheck()
            if review.pending and not preview:
                return dict(installed=False, licenseReview=review.pending)
            found = sorted(bundles(stage))
            if not found:
                raise ValueError("未找到独立的 Mac 应用，请选择包含 .app 的安装包")
            if len(found) > MAX_CHOICES:
                raise ValueError("安装包包含的应用过多")
            choices = {app.relative_to(stage).as_posix(): app for app in found}
            if selected is None and len(found) > 1:
                result = {"choices": list(choices)}
                if review.pending:
                    result["licenseReview"] = review.pending
                return result
            app = choices.get(selected) if selected is not None else found[0]
            if not app:
                raise ValueError("安装包中找不到选中的应用")
            result = bundle.inspect(app, guest, allow_intel=bundle.intel_available(root))
            children, restored = _component_pages(app, result["executable"],
                                                  app.relative_to(stage).as_posix(), missing_modes)
            result["codePages"] = dict(main="matched", launch="untested", components=children)
            if restored:
                result["restoredExecutables"] = restored
            result.update(path=LIBRARY + app.name, installed=False)
            if review.fonts is not None:
                result["privateFonts"] = len(list(review.fonts.iterdir()))
            if review.pending:
                result["licenseReview"] = review.pending
            recheck()
            if not preview:
                result.update(publish(root, home, apps, app, result, recheck=recheck,
                                      offer_update=offer_update, update=update, fonts=review.fonts))
                if result["installed"] or result.get("alreadyInstalled"):
                    skipped = _initialize_user_folders(home)
                    if skipped:
                        result["unavailableFolders"] = skipped
                    _admit_published_bundle(root, result["path"])
            return result
