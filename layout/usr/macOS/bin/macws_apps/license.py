"""Explicit, per-package license review for offline application imports."""
from __future__ import annotations

import base64
import hashlib
import os
import re

_LIMIT = 256 * 1024
_UNREADABLE = "无法完整显示此 PKG 的许可协议，请使用厂商提供的安装器"
_CHANGED = "安装包或许可协议已变化，请重新选择并查看协议"


class ReviewRequired(Exception):
    """No files may be published when this result is returned."""

    def __init__(self, review):
        super().__init__("请先查看安装包的许可协议")
        self.review = review


def license_entry(document, entries, language):
    """Select a declared local resource, never an arbitrary path or URL."""
    nodes = [n for n in document.iter() if n.tag.rsplit("}", 1)[-1] == "license"]
    if not nodes:
        return None
    node = nodes[0]
    if (len(nodes) != 1 or node not in document or node.tag != "license" or
            len(node) or (node.text or "").strip() or set(node.attrib) != {"file"}):
        raise ValueError(_UNREADABLE)
    name = node.get("file")
    if (not name.isprintable() or len(name) > 255 or "/" in name or "\\" in name
            or name.startswith(".") or not name.lower().endswith((".txt", ".rtf"))):
        raise ValueError(_UNREADABLE)
    # Control Center specifies a language only. Preserve prior defaults before
    # trying further regions. Use the exact selected directory in the token.
    chinese = ("zh_CN", "zh-Hans", "zh_Hans", "zh", "zh-CN", "zh-Hans-CN", "zh_Hans_CN")
    english = ("English", "en", "en_US", "en-US", "en_GB", "en-GB")
    preferred = chinese + english if language == "zh" else english + chinese
    for code in (*preferred, "Base", "und"):
        key = ("Resources", name) if code == "und" else ("Resources", code + ".lproj", name)
        if key in entries:
            return entries[key], code, name.rsplit(".", 1)[1].lower()
    raise ValueError(_UNREADABLE)


class PackageReview:
    """Keep a decision within one helper invocation. No persistent acceptance."""

    def __init__(self, language="zh", accepted=None, *, preview=False):
        if (language not in ("zh", "en") or
                accepted is not None and (preview or not re.fullmatch("[0-9a-f]{64}", accepted))):
            raise ValueError("许可协议参数无效")
        self.language = language
        self.accepted = accepted
        self.preview = preview
        self.pending = None
        self.confirmed = False
        self.fonts = None

    def check(self, stream, language, format_name, data):
        if (not 0 < len(data) <= _LIMIT or self.pending or self.confirmed or
                format_name not in ("txt", "rtf")):
            raise ValueError(_UNREADABLE)
        # Bind the choice to both the selected localization and every byte of
        # the inner package. A file provider can replace a URL between calls.
        digest = hashlib.sha256(b"macpad-pkg-v1\0" + language.encode() + b"\0" +
                                format_name.encode() + b"\0" + hashlib.sha256(data).digest())
        stream.seek(0)
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
        token = digest.hexdigest()
        if self.accepted is not None:
            if self.accepted != token:
                raise ValueError(_CHANGED)
            self.confirmed = True
            return
        self.pending = dict(token=token, package=os.path.basename(stream.name),
                            language=language, format=format_name,
                            data=base64.b64encode(data).decode("ascii"))
        if not self.preview:
            raise ReviewRequired(self.pending)

    def verify(self):
        # A confirmation must never silently turn into an ordinary install.
        if self.accepted is not None and not self.confirmed:
            raise ValueError(_CHANGED)
