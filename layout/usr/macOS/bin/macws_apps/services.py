"""Explicit, read-only XPC inventory. No registration or service activation.

An app can carry several versions of a private framework. Preserve each
physical owner, even for identical service identifiers. For system frameworks
follow only a direct required load of an exact physical version. An explicit
standalone query never adds a dependency to an app. Shared-cache images need
not exist as files beside the framework's XPCServices directory.
"""
from __future__ import annotations

import errno
from itertools import islice
import os
import re
import stat

from .components import directory, inspect_components
from .inspection import _ERRORS, _file, _imports, _open_image, _plist, valid_path
from .tree import parts_of


_MAX_FRAMEWORKS = 128
_MAX_SYSTEM_ENTRIES = 256
_MAX_SERVICES = 32
_SYSTEM_ROOTS = ("/System/Library/Frameworks/", "/System/Library/PrivateFrameworks/")
_OS_MOUNT = ("System", "Volumes", "Preboot", "Cryptexes", "OS")


def _failure(error):
    if isinstance(error, FileNotFoundError):
        return "missing-file"
    if isinstance(error, PermissionError):
        return "permission-denied"
    if isinstance(error, OSError) and error.errno in (errno.ELOOP, errno.ENOTDIR):
        return "unsafe-path"
    return "unverified-image"


def _label(value):
    if (isinstance(value, str) and 0 < len(value) <= 255 and value.isprintable()
            and len(value.encode()) <= 255):
        return value
    return None


def _architecture(subtype):
    return "arm64e" if subtype == 2 else "arm64"


def _read_service(contents, name, row):
    info = _plist(contents, "Info.plist")
    # ExtensionKit can supply attributes without an XPC package declaration.
    # Inspect only the exact bundle stem if the executable key is absent.
    extension = (name.lower().endswith(".appex") and
                 isinstance(info.get("EXAppExtensionAttributes"), dict))
    if info.get("CFBundlePackageType") == "XPC!":
        row["packageType"] = "XPC!"
    elif not extension or "CFBundlePackageType" in info:
        row["reason"] = "invalid-package-type"
        return
    identifier = _label(info.get("CFBundleIdentifier"))
    if not identifier or not re.fullmatch(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*", identifier):
        row["reason"] = "invalid-identifier"
        return
    row["identifier"] = identifier
    service = info.get("XPCService", {})
    if isinstance(service, dict):
        row["serviceType"] = _label(service.get("ServiceType"))
        row["runLoopType"] = _label(service.get("RunLoopType"))
        multiple = service.get("_MultipleInstances")
        if isinstance(multiple, bool):
            row["multipleInstances"] = multiple
    else:
        row["reason"] = "invalid-service-declaration"

    inferred = extension and "CFBundleExecutable" not in info
    executable = _label(os.path.splitext(name)[0] if inferred else info.get("CFBundleExecutable"))
    if not executable or "/" in executable or "\\" in executable or executable in (".", ".."):
        row["reason"] = "invalid-executable"
        return
    row["executable"] = executable
    row["executableSource"] = "bundle-stem" if inferred else "declared"
    with directory(contents, "MacOS") as folder:
        with _file(folder, executable, 4 << 30) as (stream, st):
            images = _imports(stream, st.st_size)
    for subtype, (platform, minimum, imports) in sorted(images.items()):
        row["slices"].append(dict(architecture=_architecture(subtype), platform=platform,
                                  platformMinimum=".".join(map(str, minimum)),
                                  linked=len(imports.loads), truncated=imports.truncated))
    if not images:
        row["reason"] = "no-arm64-image"
    elif not st.st_mode & 0o111:
        row["reason"] = "missing-execute-bit"


def _service(records, parent, name, path, owner, source):
    if len(records) >= _MAX_SERVICES:
        return False
    row = dict(path=path, owner=owner, source=source, identifier=None, executable=None,
               packageType=None, serviceType=None, runLoopType=None, multipleInstances=None,
               slices=[], reason=None)
    records.append(row)
    try:
        with directory(parent, name, "Contents") as contents:
            _read_service(contents, name, row)
    except InterruptedError:
        raise
    except _ERRORS as error:
        row["reason"] = _failure(error)
    return True


def _embedded(contents, main, path, report):
    def check(parent, name, loader, *, loose):
        if loose or not name.lower().endswith((".xpc", ".appex")):
            return None
        parts = loader[:-2]  # Exclude Contents/MacOS of the service itself.
        if not all(_label(part) and "\\" not in part for part in parts):
            report["truncated"] = True
            return None
        prefix = parts[:-2]  # Exclude e.g. XPCServices/Echo.xpc.
        private = prefix[:2] == ("Contents", "Frameworks")
        owner = "/".join((path, *prefix)) if private else path
        if not _service(report["records"], parent, name, "/".join((path, *parts)), owner,
                        "private-framework" if private else "application"):
            report["truncated"] = True
        return {}

    result = inspect_components(contents, main, check, stable=True)
    report["truncated"] |= result["truncated"]


def _system_image(load):
    # A basename, Versions/Current or unversioned install name cannot select
    # a physical version. Do not resolve aliases or search sibling versions.
    if not isinstance(load, str) or not load.startswith(_SYSTEM_ROOTS):
        return None
    try:
        parts = parts_of(load[1:])
    except ValueError:
        return None
    # An umbrella can name an embedded framework by its full versioned
    # install name. Do not inspect the enclosing framework's other services.
    if not (7 <= len(parts) <= 15 and (len(parts) - 7) % 4 == 0):
        return None
    if (parts[-4] != parts[-1] + ".framework" or
            any(not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.+-]*", p) for p in parts)):
        return None
    for index in range(3, len(parts) - 1, 4):
        if (not parts[index].endswith(".framework") or parts[index + 1] != "Versions"
                or parts[index + 2].lower() == "current"
                or (index < len(parts) - 4 and parts[index + 3] != "Frameworks")):
            return None
    return parts


def valid_framework(image):
    return _system_image(image) is not None


def _physical_image(root, parts):
    """Recognize only Ventura's two exact relative links, never follow either.

    Reconstruct the final name from validated load components and a fixed
    mount prefix. Even if a link changes while being read, its target is never
    supplied to open(). Every physical directory is opened with O_NOFOLLOW.
    """
    with directory(root, *parts[:3]) as library:
        entry = os.stat(parts[3], dir_fd=library, follow_symlinks=False)
        if not stat.S_ISLNK(entry.st_mode):
            return parts
        expected = "../../../System/Cryptexes/OS/" + "/".join(parts[:4])
        if os.readlink(parts[3], dir_fd=library) != expected:
            raise OSError(errno.ELOOP, "unexpected framework link")
    with directory(root, "System", "Cryptexes") as cryptex:
        entry = os.stat("OS", dir_fd=cryptex, follow_symlinks=False)
        if (not stat.S_ISLNK(entry.st_mode) or
                os.readlink("OS", dir_fd=cryptex) != "../../" + "/".join(_OS_MOUNT)):
            raise OSError(errno.ELOOP, "unexpected OS Cryptex link")
    return [*_OS_MOUNT, *parts]


def _frameworks(images, report):
    loads = {}
    for subtype, (_, _, imports) in sorted(images.items()):
        report["truncated"] |= imports.truncated
        for load in imports.loads:
            if not load.startswith(_SYSTEM_ROOTS) or ".framework/" not in load:
                continue
            if load not in loads and len(loads) >= _MAX_FRAMEWORKS:
                report["truncated"] = True
                break
            loads.setdefault(load, set()).add(_architecture(subtype))
    for load, architectures in loads.items():
        parts = _system_image(load)
        if not parts:
            report["unresolvedFrameworks"] += 1
            continue
        framework = dict(path=None, image=load, storage=None,
                         architectures=sorted(architectures), reason=None)
        report["frameworks"].append(framework)
        yield parts, framework


def _system_services(version, owner, report, remaining):
    """Return the unused directory-entry budget, or None if a limit stopped us."""
    try:
        with directory(version, "XPCServices") as folder:
            with os.scandir(folder) as entries:
                names = [entry.name for entry in islice(entries, remaining + 1)]
            if len(names) > remaining:
                return None
            remaining -= len(names)
            for name in sorted(names):
                if name.startswith(".") or not name.lower().endswith(".xpc"):
                    continue
                if not _label(name) or "\\" in name:
                    report["truncated"] = True
                    continue
                path = owner + "/XPCServices/" + name
                if not _service(report["records"], folder, name, path, owner, "system-framework"):
                    return None
    except FileNotFoundError:
        pass  # Most frameworks do not supply XPC services.
    return remaining


def _system(root, frameworks, report):
    remaining = _MAX_SYSTEM_ENTRIES
    for parts, framework in frameworks:
        try:
            parts = _physical_image(root, parts)
            with directory(root, *parts[:-1]) as version:
                framework["path"] = "/" + "/".join(parts[:-1])
                try:
                    mode = os.stat(parts[-1], dir_fd=version, follow_symlinks=False).st_mode
                    if not stat.S_ISREG(mode):
                        framework["reason"] = "unsafe-path"
                        continue
                    framework["storage"] = "file"
                except FileNotFoundError:
                    framework["storage"] = "unknown-or-shared-cache"
                remaining = _system_services(version, framework["path"], report, remaining)
                if remaining is None:
                    report["truncated"] = True
                    return
        except InterruptedError:
            raise
        except _ERRORS as error:
            framework["reason"] = _failure(error)


def inspect_framework(root, image):
    """Inspect one explicit install name without inferring an application owner."""
    parts = _system_image(image)
    if not parts:
        raise ValueError("expected a versioned system framework image")
    report = dict(path=None, image=image, storage=None, reason=None,
                  records=[], truncated=False, acceptance="untested")
    try:
        with directory(root) as guest:
            _system(guest, [(parts, report)], report)
    except InterruptedError:
        raise
    except _ERRORS as error:
        report["reason"] = _failure(error)
    return report


def inspect_services(root, path):
    """Return physical candidates, never a statement about runtime availability."""
    report = dict(records=[], frameworks=[], unresolvedFrameworks=0, truncated=False)
    if not valid_path(path, matrix=True):
        return dict(report, reason="invalid-path")
    try:
        with directory(root) as guest:
            with directory(guest, *path[1:].split("/"), "Contents") as contents:
                with _open_image(contents) as (stream, main, _, _):
                    images = _imports(stream, main.st_size)
                _embedded(contents, main, path, report)
            if not images:
                report["reason"] = "no-arm64-image"
            _system(guest, _frameworks(images, report), report)
    except InterruptedError:
        raise
    except _ERRORS as error:
        report["reason"] = _failure(error)
    return report
