"""Read apps and optional companion fonts from flat macOS packages.

XAR is an index, never a filesystem destination. We read only metadata and
the referenced CPIO payloads. No installer code, receipts or ownership changes
are applied. The caller owns the temporary tree and discards it on any error.
"""
from __future__ import annotations

import bz2
from dataclasses import dataclass
import hashlib
import io
import lzma
import os
from pathlib import Path
import stat
import struct
from urllib.parse import unquote
import xml.etree.ElementTree as ET
import zlib

from .bundle import version
from .license import PackageReview, license_entry
from .requirements import check_version_predicate
from .tree import (MAX_BYTES, MAX_ENTRIES, MAX_FONTS, MAX_FONT_BYTES, MAX_TOTAL_FONT_BYTES,
                   Tree, bundle_root, copy_exact, parts_of)

_BLOCK = 64 * 1024
_MAX_XML = 4 * 1024 * 1024
_MAX_COMPONENTS = 32
_XAR = struct.Struct(">4sHHQQI")
_XZ = b"\xfd7zXZ\x00"
_HASHES = {1: "sha1", 2: "md5", 3: "sha256", 4: "sha512"}
_INVALID = "PKG 内容不完整或格式错误，请重新下载安装包"
_UNSUPPORTED = "此 PKG 需要 macOS 安装器，请下载独立的 .app 或 ZIP 版本"


def _read(stream, size):
    data = stream.read(size)
    if len(data) != size:
        raise ValueError(_INVALID)
    return data


def _blocks(stream, remaining):
    while remaining:
        chunk = _read(stream, min(_BLOCK, remaining))
        remaining -= len(chunk)
        yield chunk


class _Chunks(io.RawIOBase):
    """Expose bounded decoder chunks as a stream for the shared file writer."""

    def __init__(self, chunks):
        self.chunks = iter(chunks)
        self.rest = memoryview(b"")

    def readable(self):
        return True

    def readinto(self, out):
        if not self.rest:
            self.rest = memoryview(next(self.chunks, b""))
        n = min(len(out), len(self.rest))
        out[:n] = self.rest[:n]
        self.rest = self.rest[n:]
        return n


def _inflate(chunks, codec):
    if codec == "xz":
        decoder = lzma.LZMADecompressor(format=lzma.FORMAT_XZ, memlimit=96 << 20)
    elif codec == "bz2":
        decoder = bz2.BZ2Decompressor()
    else:
        # XAR labels both zlib and gzip members application/x-gzip.
        decoder = zlib.decompressobj(47)
    for chunk in chunks:
        if decoder.eof:
            raise ValueError(_INVALID)
        while True:
            data = decoder.decompress(chunk, _BLOCK)
            if data:
                yield data
            if decoder.eof:
                if decoder.unused_data:
                    raise ValueError(_INVALID)
                break
            if codec in ("xz", "bz2"):
                if decoder.needs_input:
                    break
                chunk = b""
            else:
                chunk = decoder.unconsumed_tail
                if not chunk:
                    break
    if not decoder.eof:
        raise ValueError(_INVALID)


def _check_size(chunks, expected):
    for data in chunks:
        expected -= len(data)
        if expected < 0:
            raise ValueError(_INVALID)
        yield data
    if expected:
        raise ValueError(_INVALID)


def _pbzx(stream):
    # Each block carries its actual output and stored sizes. A short final
    # block is legal. Equally sized blocks are stored without compression.
    magic, limit = struct.unpack(">4sQ", _read(stream, 12))
    if magic != b"pbzx" or not 0 < limit <= 64 << 20:
        raise ValueError(_UNSUPPORTED)
    count = 0
    while stream.peek(1):
        plain, stored = struct.unpack(">QQ", _read(stream, 16))
        count += 1
        if count > MAX_ENTRIES or not 0 < stored <= plain <= limit:
            raise ValueError(_INVALID)
        blocks = _blocks(stream, stored)
        if stored == plain:
            yield from blocks
        else:
            yield from _check_size(_inflate(blocks, "xz"), plain)


def _xml(data):
    # Restrict the XML vocabulary to UTF-8 without DTDs or custom entities.
    if b"\0" in data or b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise ValueError(_INVALID)
    parser = ET.XMLPullParser(events=("start", "end"))
    depth = nodes = 0
    root = None
    text = data.decode("utf-8-sig")
    for pos in range(0, len(text), _BLOCK):
        parser.feed(text[pos:pos + _BLOCK])
        for event, node in parser.read_events():
            if event == "start":
                if root is None:
                    root = node
                nodes += 1
                depth += 1
                if depth > 40 or nodes > 50000:
                    raise ValueError("PKG 目录过大，请改用独立应用版本")
            else:
                depth -= 1
    parser.close()
    if root is None:
        raise ValueError(_INVALID)
    return root


def _number(node, key):
    value = node.findtext(key, "")
    if not value.isascii() or not value.isdigit() or len(value) > 16:
        raise ValueError(_INVALID)
    return int(value)


def _index(source):
    magic, header, version, packed, plain, digest_id = _XAR.unpack(_read(source, _XAR.size))
    if magic != b"xar!" or version != 1 or header != _XAR.size:
        raise ValueError("只支持扁平 XAR 格式的 PKG，请下载独立应用版本")
    if max(packed, plain) > _MAX_XML:
        raise ValueError("PKG 目录过大，请改用独立应用版本")
    data = _read(source, packed)
    heap = source.tell()
    xml = _xml(b"".join(_check_size(_inflate([data], "zlib"), plain)))
    toc = xml.find("toc")
    if xml.tag != "xar" or len(xml.findall("toc")) != 1:
        raise ValueError(_INVALID)
    if digest_id:
        algorithm = _HASHES.get(digest_id)
        checksum = toc.find("checksum")
        if not algorithm or checksum is None or checksum.get("style") != algorithm:
            raise ValueError(_INVALID)
        digest = hashlib.new(algorithm, data).digest()
        source.seek(heap + _number(checksum, "offset"))
        if _number(checksum, "size") != len(digest) or _read(source, len(digest)) != digest:
            raise ValueError("PKG 目录校验失败，请重新下载安装包")
    elif toc.find("checksum") is not None:
        raise ValueError(_INVALID)

    entries = {}

    def walk(parent, prefix):
        for item in parent.findall("file"):
            # Apple productbuild can repeat identical <name> elements.
            name_nodes = item.findall("name")
            names = {n.text for n in name_nodes}
            if len(names) != 1 or any(n.attrib or len(n) for n in name_nodes):
                raise ValueError(_INVALID)
            name = names.pop()
            if not name or name in (".", "..") or "/" in name or "\\" in name or len(name) > 255:
                raise ValueError(_INVALID)
            path = prefix + (name,)
            kind = item.findtext("type")
            if name.casefold() in {"scripts", "preinstall", "postinstall", "preflight", "postflight"}:
                raise ValueError("此 PKG 包含安装脚本，请改用不需要脚本的独立应用版本")
            if path in entries or kind not in ("file", "directory"):
                raise ValueError(_INVALID)
            entries[path] = item
            if kind == "directory":
                walk(item, path)
            elif item.find("file") is not None:
                raise ValueError(_INVALID)

    walk(toc, ())
    return heap, entries


def _verified(chunks, checksum):
    if checksum is None:
        yield from chunks
        return
    algorithm = checksum.get("style")
    if algorithm not in _HASHES.values():
        raise ValueError(_UNSUPPORTED)
    digest = hashlib.new(algorithm)
    for block in chunks:
        digest.update(block)
        yield block
    if digest.hexdigest() != (checksum.text or "").strip().lower():
        raise ValueError("PKG 文件校验失败，请重新下载安装包")


def _member(source, heap, entry, limit):
    info = entry.find("data")
    if info is None or entry.findtext("type") != "file":
        raise ValueError(_INVALID)
    offset = heap + _number(info, "offset")
    packed, plain = _number(info, "length"), _number(info, "size")
    if max(packed, plain) > limit or offset + packed > os.fstat(source.fileno()).st_size:
        raise ValueError(_INVALID)
    source.seek(offset)
    blocks = _verified(_blocks(source, packed), info.find("archived-checksum"))
    encoding = info.find("encoding")
    style = encoding.get("style") if encoding is not None else "application/octet-stream"
    if style == "application/x-gzip":
        blocks = _inflate(blocks, "zlib")
    elif style == "application/x-bzip2":
        blocks = _inflate(blocks, "bz2")
    elif style != "application/octet-stream":
        raise ValueError(_UNSUPPORTED)
    yield from _verified(_check_size(blocks, plain), info.find("extracted-checksum"))


def _guest_version(guest):
    if not guest:
        raise ValueError("此 PKG 需要检查 macOS 版本，请先挂载 macOS 系统")
    return version(guest)


def _check_volume(node, guest):
    # productbuild emits a declarative range for --min-os-version.
    # Arbitrary checks, including a JavaScript expression, are unsupported.
    if (node.attrib or len(node) != 1 or node[0].tag != "allowed-os-versions"
            or node[0].attrib or not 1 <= len(node[0]) <= 32):
        raise ValueError(_UNSUPPORTED)
    current = _guest_version(guest)
    accepted = False
    for rule in node[0]:
        if (rule.tag != "os-version" or len(rule) or not rule.attrib
                or rule.attrib.keys() - {"min", "before"}):
            raise ValueError(_UNSUPPORTED)
        lower = version(rule.get("min", "0"))
        upper = version(rule.get("before")) if "before" in rule.attrib else None
        accepted |= lower <= current and (upper is None or current < upper)
    if not accepted:
        raise ValueError(f"此 PKG 不支持当前 macOS {guest}，请下载适用于该系统的版本")


def _check_choice(node):
    # Import all local components only when the stated defaults agree.
    # selected and enabled can be expressions, unlike the start_* defaults.
    if (node.attrib.keys() - {"id", "title", "description", "tooltip", "customLocation",
                              "start_selected", "start_enabled", "start_visible", "visible"}
            or node.get("start_selected", "true") != "true"
            or node.get("start_enabled", "true") != "true"
            or node.get("start_visible", "true") not in ("true", "false")
            or node.get("visible", "true") not in ("true", "false")
            or node.get("customLocation", "/Applications").rstrip("/") != "/Applications"
            or (node.text or "").strip()
            or any(child.tag != "pkg-ref" or (child.tail or "").strip() for child in node)):
        raise ValueError(_UNSUPPORTED)


def _check_outline(root):
    # Extracting every component is safe only for an unambiguous choice
    # tree. A missing line can otherwise add a choice the installer omits.
    outlines = root.findall("choices-outline")
    if not outlines:
        return
    if len(outlines) != 1 or outlines[0].attrib:
        raise ValueError(_UNSUPPORTED)
    declared = [choice.get("id") for choice in root.findall("choice")]
    listed = set()
    for line in outlines[0].iter():
        if line is outlines[0]:
            continue
        choice = line.get("choice")
        if (line.tag != "line" or set(line.attrib) != {"choice"} or not choice
                or choice in listed):
            raise ValueError(_UNSUPPORTED)
        listed.add(choice)
    if not listed or len(declared) != len(listed) or set(declared) != listed:
        raise ValueError(_UNSUPPORTED)

    # productbuild splits each package's metadata, choice and local URL
    # across records with the same id. Only a direct choice selects it.
    selected = root.findall("choice/pkg-ref")
    records = selected + root.findall("pkg-ref")
    ids = {node.get("id") for node in selected}
    if (not ids or any(not name or not name.strip() for name in ids)
            or len(records) != len(root.findall(".//pkg-ref"))
            or any(node.get("id") not in ids for node in records)):
        raise ValueError(_UNSUPPORTED)
    return ids


def _check_distribution(root, components, guest):
    if root.tag != "installer-gui-script":
        raise ValueError(_INVALID)
    check_version_predicate(root, guest)
    selected = _check_outline(root)
    locations = {}
    refs = set()
    for node in root.iter():
        if node.tag.startswith("{") and node.tag.rsplit("}", 1)[-1] in ("choice", "choices-outline", "pkg-ref"):
            raise ValueError(_UNSUPPORTED)
        if node.tag == "volume-check":
            _check_volume(node, guest)
        if node.get("require-scripts", "false") != "false":
            raise ValueError(_UNSUPPORTED)
        if node.tag == "choice":
            _check_choice(node)
        if node.tag == "pkg-ref":
            if (node.get("onConclusion", "none") != "none"
                    or any(key.rsplit("}", 1)[-1] in ("active", "script", "onConclusionScript")
                           for key in node.attrib)):
                raise ValueError(_UNSUPPORTED)
            ref = (node.text or "").strip()
            if ref:
                if not ref.startswith("#"):
                    raise ValueError(_UNSUPPORTED)
                path = (unquote(ref[1:], errors="strict"),)
                if selected is not None and locations.setdefault(node.get("id"), path) != path:
                    raise ValueError(_UNSUPPORTED)
                refs.add(path)
    if selected is not None and (locations.keys() != selected or len(locations) != len(refs)):
        raise ValueError(_UNSUPPORTED)
    if refs != components:
        raise ValueError("PKG 组件不完整或需要在线安装，请下载完整的独立应用版本")


def _components(source, heap, entries, guest, review):
    prefixes = {p[:-1] for p in entries if p[-1] in ("PackageInfo", "Payload")}
    if not prefixes or len(prefixes) > _MAX_COMPONENTS:
        raise ValueError(_UNSUPPORTED)
    distribution = entries.get(("Distribution",))
    license_info = None
    if distribution is not None:
        document = _xml(b"".join(_member(source, heap, distribution, _MAX_XML)))
        _check_distribution(document, prefixes, guest)
        license_info = license_entry(document, entries, review.language)
    elif prefixes != {()}:
        raise ValueError(_UNSUPPORTED)
    for prefix in sorted(prefixes):
        info = entries.get(prefix + ("PackageInfo",))
        payload = entries.get(prefix + ("Payload",))
        if info is None or payload is None:
            raise ValueError(_UNSUPPORTED)
        root = _xml(b"".join(_member(source, heap, info, _MAX_XML)))
        if root.tag != "pkg-info" or root.get("postinstall-action", "none") != "none" or \
                any(n.tag in ("scripts", "script", "preinstall", "postinstall") for n in root.iter()):
            raise ValueError(_UNSUPPORTED)
        minimum = root.get("minimumSystemVersion")
        if minimum is not None and _guest_version(guest) < version(minimum):
            raise ValueError(f"此 PKG 需要 macOS {minimum} 或以上，当前为 {guest}。请下载旧版本")
        location = root.get("install-location", "/").rstrip("/")
        # A product can ship its fonts in a separate component. The location
        # is a payload prefix only. _companion_font still validates each
        # member and writes exclusively to the private staging tree.
        if (location not in ("", "/Applications", "/Library/Fonts")
                and not location.startswith("/Applications/")):
            raise ValueError("此 PKG 需要写入系统目录，请改用独立的 .app 版本")
        yield (parts_of(location[1:]) if location else []), payload
    # The caller materializes the plan before touching any payload. Ask for
    # review only after all PackageInfo manifests passed validation.
    if license_info:
        entry, language, kind = license_info
        data = b"".join(_member(source, heap, entry, 256 * 1024))
        review.check(source, language, kind, data)


@dataclass
class PackageBudget:
    """Bound work across a wrapped image and its optional CPIO payloads."""
    entries: int
    remaining: int
    fonts: int = 0
    font_bytes: int = 0

    def charge(self, size, entries=1):
        self.entries -= entries
        self.remaining -= size
        if self.entries < 0 or self.remaining < 0:
            raise ValueError("解压后过大或文件过多，请改用较小的安装包")


def _header(stream):
    """Return mode, link count, name size, file size, padding and group ID."""
    magic = _read(stream, 6)
    if magic == b"070707":
        raw = _read(stream, 70)
        if raw.strip(b"01234567"):
            raise ValueError(_INVALID)
        # ODC uses seven six-digit octal fields, mtime, namesize and filesize.
        dev, ino, mode, _, _, links, _, _, name, size = struct.unpack("6s6s6s6s6s6s6s11s6s11s", raw)
        return int(mode, 8), int(links, 8), int(name, 8), int(size, 8), False, (dev, ino)
    if magic == b"070701":
        raw = _read(stream, 104)
        if raw.strip(b"0123456789abcdefABCDEF"):
            raise ValueError(_INVALID)
        # Newc uses thirteen eight-digit hexadecimal fields and aligns to 4 bytes.
        fields = [int(raw[i:i + 8], 16) for i in range(0, len(raw), 8)]
        ino, mode, _, _, links, _, size, major, minor, _, _, name, _ = fields
        return mode, links, name, size, True, (major, minor, ino)
    raise ValueError("不支持此 PKG 的 Payload 格式，请下载普通 .app 或 ZIP 版本")


def _companion_font(tree, budget, stream, parts, mode, links, size):
    """Stage only flat font files. The real /Library is never a destination."""
    if parts in (["Library"], ["Library", "Fonts"]) and stat.S_ISDIR(mode) and not size:
        return
    if (len(parts) != 3 or parts[1] != "Fonts" or parts[2].startswith(".")
            or not stat.S_ISREG(mode) or mode & 0o7000 or links != 1):
        raise ValueError("此 PKG 需要安装应用以外的文件，请改用独立的 .app 版本")
    signatures = {".otf": (b"OTTO",), ".ttf": (b"\0\1\0\0", b"true")}
    allowed = signatures.get(Path(parts[2]).suffix.lower())
    if (not allowed or not 12 <= size <= MAX_FONT_BYTES or budget.fonts >= MAX_FONTS
            or budget.font_bytes + size > MAX_TOTAL_FONT_BYTES):
        raise ValueError("安装包中的字体不受支持或超过容量限制")
    path = "/".join(parts)
    tree.file(path, stream, size, 0o600)
    with (tree.dest / path).open("rb") as staged:
        if staged.read(4) not in allowed:
            raise ValueError("字体内容与文件类型不符")
    budget.fonts += 1
    budget.font_bytes += size


def _record_replica(groups, key, links, mode, size, tree, path):
    # pkgbuild's ODC can repeat complete records for a shared resource.
    # Keep each one an independent Tree file. Never link archive paths.
    if not 2 <= links <= MAX_ENTRIES or not size:
        raise ValueError("不支持缺少完整数据的硬链接")
    digest = hashlib.sha256()
    with (tree.dest / path).open("rb") as staged:
        for chunk in iter(lambda: staged.read(_BLOCK), b""):
            digest.update(chunk)
    identity = (links, mode, size, bundle_root(path), digest.digest())
    expected, count = groups.get(key, (identity, 0))
    if expected != identity or count >= links:
        raise ValueError("安装包内的硬链接副本不一致")
    groups[key] = (identity, count + 1)


def _cpio(stream, location, tree, budget) -> int:
    """Consume one component and return its number of ordinary app files."""
    app_files = 0
    previous_fonts = budget.fonts
    replicas = {}
    while True:
        mode, links, namesize, size, newc, key = _header(stream)
        if not 1 <= namesize <= 4096:
            raise ValueError(_INVALID)
        raw = _read(stream, namesize)
        if not raw.endswith(b"\0") or b"\0" in raw[:-1]:
            raise ValueError(_INVALID)
        name = raw[:-1].decode("utf-8")
        if newc:
            _read(stream, -(110 + namesize) % 4)
        if name == "TRAILER!!!":
            padding = stream.read(_BLOCK + 1)
            if size or len(padding) > _BLOCK or any(padding):
                raise ValueError(_INVALID)
            if not app_files and budget.fonts == previous_fonts:
                raise ValueError("此 PKG 的组件缺少应用文件或随附字体")
            if any(count != identity[0] for identity, count in replicas.values()):
                raise ValueError("安装包内的硬链接组不完整")
            return app_files
        budget.charge(size + namesize)
        relative = name[2:] if name.startswith("./") else name
        if name in (".", "./"):
            if not stat.S_ISDIR(mode) or size:
                raise ValueError(_INVALID)
            continue
        if relative.endswith("Icon\r"):
            # The app directory can be part of the component install location.
            parts = parts_of("/".join([*location, relative]),
                             icon_file=stat.S_ISREG(mode) and links == 1 and size == 0
                             and not mode & 0o111)
        else:
            parts = location + parts_of(relative)
        path = "/".join(parts)
        if stat.S_ISREG(mode) and parts[-1].startswith("._"):
            # pkgbuild emits AppleDouble sidecars, including ./._Applications,
            # with the directory's link count. Never apply their xattrs.
            if not 26 <= size <= _MAX_XML or _read(stream, 4) != b"\0\x05\x16\x07":
                raise ValueError(_INVALID)
            copy_exact(stream, size - 4)
        elif parts[0] == "Library":
            _companion_font(tree, budget, stream, parts, mode, links, size)
        elif parts[0] != "Applications":
            raise ValueError("此 PKG 需要安装应用以外的文件，请改用独立的 .app 版本")
        elif stat.S_ISDIR(mode):
            if size:
                raise ValueError(_INVALID)
            # Tree creates the required parent wrappers for each app.
            if bundle_root(path):
                tree.directory(path)
        elif mode & 0o7000 or not bundle_root("/".join(parts[:-1])):
            raise ValueError("此 PKG 含硬链接、特殊权限或非应用文件，请改用独立的 .app 版本")
        elif stat.S_ISREG(mode):
            tree.file(path, stream, size, mode & 0o777)
            if links != 1:
                _record_replica(replicas, key, links, mode, size, tree, path)
            app_files += 1
        elif stat.S_ISLNK(mode) and links == 1 and 0 < size <= 4096:
            tree.link(path, _read(stream, size).decode("utf-8"))
        else:
            raise ValueError(_UNSUPPORTED)
        if newc:
            _read(stream, -size % 4)


def _payload_blocks(stream):
    magic = stream.peek(6)
    if magic.startswith(b"pbzx"):
        yield from _pbzx(stream)
        return
    blocks = iter(lambda: stream.read(_BLOCK), b"")
    for prefix, codec in ((b"\x1f\x8b", "gzip"), (b"BZh", "bz2"), (_XZ, "xz")):
        if magic.startswith(prefix):
            yield from _inflate(blocks, codec)
            return
    yield from blocks


def extract_pkg(source: Path, dest: Path, guest_version: str | None = None, *,
                review=None, budget: PackageBudget | None = None) -> None:
    """Extract into the importer's staging area. No script or file is run."""
    tree = Tree(dest)
    if budget is None:
        budget = PackageBudget(MAX_ENTRIES, MAX_BYTES)
    try:
        with source.open("rb") as package:
            heap, entries = _index(package)
            components = list(_components(package, heap, entries, guest_version, review or PackageReview()))
            app_files = 0
            for location, payload in components:
                member = _member(package, heap, payload, MAX_BYTES)
                with io.BufferedReader(_Chunks(member)) as stream:
                    with io.BufferedReader(_Chunks(_payload_blocks(stream))) as decoded:
                        app_files += _cpio(decoded, location, tree, budget)
            if not app_files:
                raise ValueError("此 PKG 没有独立的 .app 内容，请下载完整应用")
        tree.finish()
        if budget.fonts:
            if review is None:
                raise ValueError("需要应用安装器管理随附字体")
            review.fonts = tree.dest / "Library" / "Fonts"
    except (ET.ParseError, zlib.error, lzma.LZMAError, UnicodeError, EOFError) as exc:
        raise ValueError(_INVALID) from exc
    except OSError as exc:
        # BZ2Decompressor raises an errno-less OSError on invalid input.
        if exc.errno is not None:
            raise
        raise ValueError(_INVALID) from exc
