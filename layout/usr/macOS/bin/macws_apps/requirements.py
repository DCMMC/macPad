"""Recognize a single declarative minimum-OS predicate in a PKG Distribution."""
from __future__ import annotations

import re

from .bundle import version as _version


_UNSUPPORTED = "此 PKG 需要 macOS 安装器，请下载独立的 .app 或 ZIP 版本"
_RELEASE = re.compile(r"[1-9][0-9]{0,4}(?:\.(?:0|[1-9][0-9]{0,4})){0,2}")

# This is an entire installer-generated function, not a search for one
# expression in arbitrary code. A newline after return changes JS semantics.
_MINIMUM = re.compile(r"""
    \s*function\s+InstallationCheck\s*\(\s*prefix\s*\)\s*\{\s*
    if\s*\(\s*system\.compareVersions\s*\(\s*system\.version\.ProductVersion\s*,\s*
        '(?P<minimum>[0-9.]{1,17})'\s*\)\s*<\s*0\s*\)\s*\{\s*
        my\.result\.message\s*=\s*system\.localizedStringWithFormat\s*\(\s*
            'ERROR_[0-9A-F]{10}'\s*,\s*'(?P=minimum)'\s*\)\s*;\s*
        my\.result\.type\s*=\s*'Fatal'\s*;\s*
        return[ \t]+false\s*;\s*
    \}\s*
    return[ \t]+true\s*;\s*
    \}\s*
""", re.ASCII | re.VERBOSE)


def check_version_predicate(root, guest):
    """Accept no predicate or the known version-only template. Never run scripts."""
    scripts, checks = [], []
    for node in root.iter():
        if not isinstance(node.tag, str):
            raise ValueError(_UNSUPPORTED)
        tag = node.tag.rsplit("}", 1)[-1]
        if tag in ("script", "installation-check"):
            if node.tag != tag or len(node) or node not in root:
                raise ValueError(_UNSUPPORTED)
            (scripts if tag == "script" else checks).append(node)
            if len(checks) > 1 or len(scripts) > 2:
                raise ValueError(_UNSUPPORTED)
    if not scripts and not checks:
        return
    if (root.tag != "installer-gui-script" or not checks or not scripts
            or checks[0].attrib != {"script": "InstallationCheck()"}
            or (checks[0].text or "").strip() or (root.text or "").strip()
            or any((child.tail or "").strip() for child in root)
            or any(node.attrib or len(node.text or "") > 2048 for node in scripts)):
        raise ValueError(_UNSUPPORTED)
    for node in root.iter():
        if (node.tag in ("scripts", "preinstall", "postinstall")
                or node.get("require-scripts", "false") != "false"
                or (node is not checks[0] and "script" in node.attrib)):
            raise ValueError(_UNSUPPORTED)

    bodies = [node.text for node in scripts if (node.text or "").strip()]
    match = _MINIMUM.fullmatch(bodies[0]) if len(bodies) == 1 else None
    if not match or not _RELEASE.fullmatch(match["minimum"]):
        raise ValueError(_UNSUPPORTED)
    if not isinstance(guest, str) or not _RELEASE.fullmatch(guest):
        raise ValueError("此 PKG 需要检查 macOS 版本，请先挂载 macOS 系统")
    minimum = match["minimum"]
    if _version(guest) < _version(minimum):
        raise ValueError(f"此 PKG 需要 macOS {minimum} 或以上，当前为 {guest}。请下载旧版本")
