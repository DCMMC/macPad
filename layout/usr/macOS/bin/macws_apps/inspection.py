"""Read-only compatibility hints for explicitly requested guest applications.

Never import a bundle, read the entire executable, change permissions, copy,
launch or sign anything. The installer and offline matrix share this reader.
"""
from __future__ import annotations

from contextlib import contextmanager
import errno
import os
import plistlib
import stat
import struct
from xml.parsers.expat import ExpatError

from . import bundle
from .components import directory as _directory, executable_header, inspect_components
from .diagnostics import ProbeBudget


_ROOTS = {"/Applications", "/Users/mobile/Applications", "/Users/root/Applications",
          "/System/Applications", "/System/Applications/Utilities"}
_ERRORS = (OSError, ValueError, EOFError, TypeError, OverflowError, RecursionError,
           IndexError, KeyError, plistlib.InvalidFileException, ExpatError, struct.error)


def valid_path(value, *, matrix=False):
    # Validate raw text before pathlib could normalize a dot or empty component.
    if not isinstance(value, str):
        return False
    directory, _, name = value.rpartition("/")
    allowed = (directory in _ROOTS or value == "/System/Library/CoreServices/Finder.app" or
               value == "/System/Volumes/Preboot/Cryptexes/App/System/Applications/Safari.app" or
               (matrix and directory == "/System/Library/CoreServices"))
    return (allowed and name.lower().endswith(".app") and not name.startswith(".")
            and name.isprintable() and len(name.encode()) <= 255 and "\\" not in name)


@contextmanager
def _file(parent, name, limit):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
            raise ValueError("invalid size or type")
        yield stream, info


def _plist(parent, name):
    with _file(parent, name, 4 << 20) as (stream, st):
        data = plistlib.loads(stream.read(st.st_size))
        if not isinstance(data, dict):
            raise ValueError("invalid plist")
        return data


def _imports(binary, size, *, plugin=False, allow_intel=False):
    # The installer's inspect() can restore execute permission on a staged ZIP.
    # Reuse only its read-only slice parser here. Never read full executables.
    slices = {}
    for index, (start, length) in enumerate(bundle.main_slices(binary, size, allow_intel)):
        if index >= 4:
            raise ValueError("too many native slices")
        result = bundle._inspect_slice(binary, start, length, allow_catalyst=True,
                                       plugin=plugin, allow_intel=allow_intel)
        if result:
            subtype, details = result
            slices[subtype] = details
    return slices


def guest_version(root):
    try:
        with _directory(root, "System", "Library", "CoreServices") as system:
            version = _plist(system, "SystemVersion.plist")["ProductVersion"]
            bundle.version(version)
            return version
    except InterruptedError:
        raise
    except _ERRORS:
        return None


@contextmanager
def _open_image(contents, *, child_name=None):
    info = _plist(contents, "Info.plist")
    # Some helper bundles omit the key and use the exact bundle stem.
    # This fallback is advisory only. Main app resolution stays strict.
    executable = info.get("CFBundleExecutable", child_name)
    if not isinstance(executable, str) or len(bundle.parts_of(executable)) != 1:
        raise ValueError("invalid executable")
    with _directory(contents, "MacOS") as folder:
        with _file(folder, executable, 4 << 30) as (stream, st):
            yield stream, st, info, executable


def _scan_bundle(app, guest, *, check_imports, allow_intel=False):
    with _directory(app, "Contents") as contents:
        with _open_image(contents) as (stream, st, info, _):
            result = _scan_image(stream, st, guest, info, app, allow_intel=allow_intel)
        if "diagnostics" in result:
            children = result["components"] = _components(contents, guest, st, app if check_imports else None)
            if result["preflight"] == "unknown" and (children["attention"] or children["truncated"]):
                result["preflight"] = "attention"
        return result


def _scan_image(stream, st, guest, info, app, *, loader=None, budget=None, plugin=False,
                allow_intel=False):
    if stream.read(2) == b"#!":
        return dict(preflight="unsupported", reason="script-launcher")
    images = _imports(stream, st.st_size, plugin=plugin, allow_intel=allow_intel)
    if not images:
        return dict(preflight="unsupported", reason="no-arm64-image")
    subtype = 0 if 0 in images else next(iter(images))
    architecture = bundle.architecture(subtype)
    platform, deployment, imports = images[subtype]
    by_arch = info.get("LSMinimumSystemVersionByArchitecture", {})
    if not isinstance(by_arch, dict):
        raise ValueError("invalid minimum")
    declared = by_arch.get(architecture, info.get("LSMinimumSystemVersion"))
    required = bundle.version(declared) if declared else None
    linked = len(imports.loads)
    if platform == "macOS":
        required = max(required, deployment) if required else deployment
    if platform == "Mac Catalyst":
        # Catalyst deployment targets (e.g. 16.5 on Ventura 13.4) are not
        # macOS minima. Use only the macOS version declared by the bundle.
        # The iOSSupport overlay is a system lookup like /System/Library.
        # These dependencies can live in the guest's shared cache.
        imports.loads = {s: None for s in imports.loads
                         if not s.startswith(("/System/iOSSupport/System/Library/",
                                              "/System/iOSSupport/usr/lib/"))}
    if loader is not None:
        if required and required > bundle.version(guest):
            return dict(reason="requires-newer-macos")
        if not plugin and not st.st_mode & 0o111:
            return dict(reason="missing-execute-bit")
        if app is None:
            return {}
        report = imports.report(app, component_loader=loader, budget=budget, plugin=plugin)
        child = dict(linked=linked, truncated=report["truncated"])
        for key in ("missing", "unresolved"):
            if report[key]:
                child.update(reason=key + "-dependency", dependency=report[key][0])
                break
        return child
    report = imports.report(app)
    report["linked"] = linked
    if subtype == bundle.INTEL:
        report["runtime"] = bundle.INTEL_RUNTIME
    if platform == "Mac Catalyst" and report["runtime"] in ("Native", "Unknown"):
        report["runtime"] = platform
    version = info.get("CFBundleShortVersionString", "")
    row = dict(preflight=report["status"], diagnostics=report, architecture=architecture,
               platform=platform, platformMinimum=".".join(map(str, deployment)),
               minimum=".".join(map(str, required)) if required else None,
               version=version[:64] if isinstance(version, str) and version.isprintable() else "")
    if required and required > bundle.version(guest):
        row.update(preflight="unsupported", reason="requires-newer-macos")
    elif not st.st_mode & 0o111:
        row.update(preflight="attention", reason="missing-execute-bit")
    return row


def _components(contents, guest, main, app):
    budget = ProbeBudget()

    def scan(stream, st, info, loader, name, *, plugin=False):
        return _scan_image(stream, st, guest, info or {}, app, loader=loader, budget=budget,
                           plugin=plugin)

    return visit_component_images(contents, main, scan)


def visit_component_images(contents, main, visit, *, stable=False):
    """Visit already-opened images. The caller chooses the work per descriptor."""
    def check(parent, name, loader, loose, *, plugin=False):
        known_image = not loose and not plugin
        try:
            if loose:
                with _file(parent, name, 4 << 30) as (stream, st):
                    if os.path.samestat(main, st) or not executable_header(stream, st.st_size):
                        return None
                    known_image = True
                    stream.seek(0)
                    return visit(stream, st, None, loader, name)
            with _directory(parent, name, "Contents") as child:
                # Unlike helper bundles, unknown plug-in formats require an
                # explicit executable and a physical, loadable bundle image.
                stem = None if plugin else os.path.splitext(name)[0]
                with _open_image(child, child_name=stem) as (stream, st, info, executable):
                    if plugin:
                        principal = info.get("NSPrincipalClass")
                        declared = (info.get("CFBundlePackageType") == "BNDL" and
                                    isinstance(principal, str) and bool(principal.strip()))
                        if (st.st_nlink != 1 or os.path.samestat(main, st)
                                or not executable_header(stream, st.st_size, plugin=True,
                                                         declared_bundle=declared)):
                            return None
                        known_image = True
                        stream.seek(0)
                        return visit(stream, st, info, loader, executable, plugin=True)
                    return visit(stream, st, info, loader, executable)
        except InterruptedError:
            raise
        except FileNotFoundError:
            return dict(reason="missing-file") if known_image else None
        except _ERRORS:
            return dict(reason="unverified-image") if known_image else None

    return inspect_components(contents, main, check, stable=stable, plugins=True)


def inspect_row(root, guest, path, *, matrix=False):
    """A static check never constitutes successful runtime acceptance."""
    if not valid_path(path, matrix=matrix):
        return dict(acceptance="untested", preflight="unavailable", reason="invalid-path")
    try:
        with _directory(root, *path[1:].split("/")) as app:
            user_app = path.startswith(("/Users/mobile/Applications/", "/Applications/"))
            result = _scan_bundle(app, guest, check_imports=user_app,
                                  allow_intel=bundle.intel_available(root))
    except InterruptedError:
        raise
    except _ERRORS as error:
        reason = "unreadable-or-unsupported-bundle"
        if isinstance(error, FileNotFoundError):
            reason = "missing-file"
        elif isinstance(error, PermissionError):
            reason = "permission-denied"
        elif isinstance(error, OSError) and error.errno in (errno.ELOOP, errno.ENOTDIR):
            reason = "unsafe-path"
        result = dict(preflight="unavailable", reason=reason)
    return dict(path=path, acceptance="untested", **result)


_ADVICE = {
    "invalid-path": ("请在已安装应用中选择一个完整的应用包。",
                     "Select a top-level app in Installed Apps."),
    "missing-file": ("未找到应用或主程序。请刷新列表，检查应用包是否完整。",
                     "Refresh Installed Apps and check that the app and executable are present."),
    "permission-denied": ("当前用户无法读取此应用。请检查应用所在目录的访问权限。",
                          "The current user cannot read this app. Check folder access."),
    "unsafe-path": ("路径包含链接或目录结构异常。请选择原始应用包。",
                    "The path contains a link or invalid directory. Select the original app."),
    "unreadable-or-unsupported-bundle": (
        "无法读取应用信息或识别主程序。请检查应用包，确认使用独立的 Mac 版本。",
        "Could not inspect the app or its executable. Check for a complete standalone Mac build."),
    "guest-unavailable": ("无法读取 macOS 系统版本。请检查工作区是否已准备好。",
                          "Cannot read the macOS version. Check the workspace setup."),
    "script-launcher": ("启动器是脚本。请查找原生 Apple 芯片版本。",
                        "The launcher is a script. Look for a native Apple silicon build."),
    "no-arm64-image": ("未找到 Apple 芯片架构。请下载 arm64 或 Universal 版。",
                       "No Apple silicon executable was found. Download an arm64 or Universal build."),
    "missing-execute-bit": ("主程序缺少执行权限。请从可信来源重新获取完整应用。",
                            "The main file lacks execute permission. Obtain an intact copy from a trusted source."),
}


def _advice(row):
    reason = row.get("reason")
    if reason in _ADVICE:
        return _ADVICE[reason]
    if reason == "requires-newer-macos":
        minimum, guest = row["minimum"], row["guest"]
        return (f"需要 macOS {minimum}，当前为 {guest}。请下载兼容旧系统的版本。",
                f"Requires macOS {minimum}. This workspace runs {guest}. Look for an older release.")
    hints = row["diagnostics"]
    if hints["missing"]:
        return ("应用包内未找到部分依赖。请检查应用是否完整。",
                "Some local dependencies were not found. Check the app bundle for missing files.")
    children = row["components"]
    if children["attention"]:
        sample = children["samples"][0]
        name = sample["name"]
        if sample["reason"] in ("missing-dependency", "unresolved-dependency"):
            return ("请核对辅助程序或扩展的依赖并测试相关功能。静态检查不能确认该组件是否会运行。",
                    "Check the component dependencies and test affected features. "
                    "The app might not use every component.")
        zh, en = {
            "missing-file": ("缺少清单或程序文件", "has a missing manifest or executable"),
            "no-arm64-image": ("未找到 arm64 架构", "has no arm64 executable"),
            "missing-execute-bit": ("缺少执行权限", "lacks execute permission"),
            "requires-newer-macos": ("需要更高版本的 macOS", "requires a newer macOS version"),
            "script-launcher": ("使用脚本启动", "uses a script launcher"),
        }.get(sample["reason"], ("无法静态确认", "could not be verified"))
        return (f"辅助程序或扩展 {name} {zh}。请实测相关功能。",
                f"The helper or extension {name} {en}. Test the affected features.")
    if hints["unresolved"] or hints["truncated"]:
        return ("部分依赖无法静态确认。请核对厂商的运行要求。",
                "Some dependencies could not be verified. Check the publisher’s requirements.")
    if children["truncated"]:
        return ("仅检查了部分辅助程序和扩展。请实际测试所需功能。",
                "Only part of the helper and extension scan completed. Test the features you need.")
    return ("静态检查未发现明确问题。还需打开应用并测试所需功能。",
            "No clear issue found in this static check. Launch and feature support remain untested.")


def inspect_installed(root, path):
    guest = guest_version(root) if valid_path(path) else None
    if guest is None and valid_path(path):
        row = dict(path=path, acceptance="untested", preflight="unavailable", reason="guest-unavailable")
    else:
        row = inspect_row(root, guest, path)
    row.update(scope="static-only", guest=guest)
    row["advice"], row["advice_en"] = _advice(row)
    if row["preflight"] == "unavailable":
        row.update(error=row["advice"], error_en=row["advice_en"])
    return row
