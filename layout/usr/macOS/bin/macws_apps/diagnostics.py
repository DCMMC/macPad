"""Advisory hints from one selected executable, never an admission decision.

Only inspect direct load commands and metadata inside the staged app. A system
library may live in the shared cache. Even a complete set of local files says
nothing about OS admission, helper processes or a usable first window.
"""
from __future__ import annotations

from collections import deque
import os
import re
import stat
import struct


# Exclude ID, weak and lazy loads. Missing optional libraries need not block startup.
_REQUIRED = {0xC, 0x8000001F, 0x80000023}
_RPATH = 0x8000001C
_MAX_LOADS = 128
_MAX_RPATHS = 16
_MAX_HINTS = 6
_MAX_PROBES = 256

# Framework names in the binary, independent of app name, plist and bundle ID.
_FRAMEWORKS = (
    ("Electron", {"Electron Framework.framework"}),
    ("Chromium", {"Chromium Framework.framework", "Chromium Embedded Framework.framework",
                  "Google Chrome Framework.framework", "libcef.dylib"}),
    ("Unity", {"UnityPlayer.dylib", "UnityPlayer.framework", "UnityFramework.framework"}),
    ("Qt", {"QtCore.framework", "QtGui.framework", "QtWidgets.framework"}),
    ("Native", {"AppKit.framework", "Cocoa.framework", "SwiftUI.framework"}),
)


def _runtime(loads):
    parts = {part for path in loads for part in path.split("/")}
    for family, markers in _FRAMEWORKS:
        if markers & parts:
            return family
        if family == "Qt" and any(re.fullmatch(r"libQt[56](Core|Gui|Widgets)(\.\d+)*\.dylib", p)
                                  for p in parts):
            return family
    return "Unknown"


def _local_file(app, path, loader):
    """Return True, False or None (indeterminate). Never follow an external link."""
    # The caller selects the directory for each token. Walk from the outer
    # bundle to permit shared frameworks without following external links.
    if not path.startswith(("@loader_path/", "@executable_path/")):
        return None
    todo = deque(loader)
    todo.extend(path.split("/")[1:])
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parents = []
    try:
        # Installed-app inspection supplies its already anchored bundle fd.
        parents.append(os.dup(app) if isinstance(app, int) else os.open(app, flags))
        for _ in range(64):
            if not todo:
                return False
            part = todo.popleft()
            if part in ("", "."):
                continue
            if part == "..":
                if len(parents) == 1:
                    return None
                os.close(parents.pop())
                continue
            mode = os.stat(part, dir_fd=parents[-1], follow_symlinks=False).st_mode
            if stat.S_ISLNK(mode):
                link = os.readlink(part, dir_fd=parents[-1])
                if link.startswith("/") or len(link) > 900:
                    return None
                todo.extendleft(reversed(link.split("/")))
            elif not todo:
                return stat.S_ISREG(mode)
            elif stat.S_ISDIR(mode):
                parents.append(os.open(part, flags, dir_fd=parents[-1]))
            else:
                return False
        return None
    except (FileNotFoundError, NotADirectoryError):
        return False
    except InterruptedError:
        # The installer raises this on Host timeout to unwind the staging tree.
        raise
    except (OSError, NotImplementedError):
        return None
    finally:
        for fd in reversed(parents):
            os.close(fd)


class ProbeBudget:
    """A single budget can cover all optional images in the outer app."""

    def __init__(self):
        self.remaining = _MAX_PROBES


class MainImports:
    """Collect hints during the existing, bounds-checked Mach-O command walk."""

    def __init__(self):
        self.loads = {}
        self.rpaths = {}
        self.truncated = False
        self.partial_rpaths = False

    def record(self, tag, commands, offset, size):
        if tag != _RPATH and tag not in _REQUIRED:
            return
        rpath = tag == _RPATH
        target = self.rpaths if rpath else self.loads
        limit = _MAX_RPATHS if rpath else _MAX_LOADS
        minimum = 12 if rpath else 24
        if len(target) < limit and size > minimum:
            start = struct.unpack_from("<I", commands, offset + 8)[0]
            if minimum <= start < size:
                data = commands[offset + start:offset + min(start + 1024, size)]
                name, end, _ = data.partition(b"\0")
                if name and end:
                    try:
                        text = name.decode("utf-8")
                    except UnicodeDecodeError:
                        text = ""
                    if text and text.isprintable():
                        target[text] = None
                        return
        # A malformed, oversized or unsupported hint must never change the
        # installer's decision or turn an incomplete rpath into a missing file.
        self.truncated = True
        self.partial_rpaths |= rpath

    def report(self, app, *, component_loader=None, budget=None, plugin=False):
        missing, unresolved = [], []
        budget = budget or ProbeBudget()
        loader = component_loader or ("Contents", "MacOS")
        truncated = self.truncated
        for load in self.loads:
            if load.startswith(("/System/Library/", "/usr/lib/")):
                continue
            if load.startswith("@rpath/"):
                candidates = [root + "/" + load[7:] for root in self.rpaths]
                # Additional host search roots may be available to a service
                # at runtime. A local hit is useful, a miss is inconclusive.
                unknown = component_loader is not None or not candidates or self.partial_rpaths
            else:
                candidates = [load]
                unknown = False
            for candidate in candidates:
                if not budget.remaining:
                    truncated = unknown = True
                    continue
                budget.remaining -= 1
                # MH_BUNDLE is loaded into the app. MH_EXECUTE helpers retain
                # their own executable directory for both tokens.
                base = (("Contents", "MacOS") if plugin and candidate.startswith("@executable_path/")
                        else loader)
                local = _local_file(app, candidate, base)
                if local:
                    break
                unknown |= local is None
            else:
                hints = unresolved if unknown else missing
                name = load.rsplit("/", 1)[-1][:96] or "?"
                if len(hints) < _MAX_HINTS:
                    hints.append(name)
                else:
                    truncated = True
        return dict(runtime=_runtime(self.loads), linked=len(self.loads),
                    missing=missing, unresolved=unresolved, truncated=truncated,
                    status="attention" if missing or unresolved or truncated else "unknown")
