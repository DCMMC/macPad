"""Bundle extraction. Archive readers never choose filesystem destinations."""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import binascii
import os
import stat
import struct
import subprocess
import tempfile
import threading
import zipfile

from .pkg import PackageBudget, extract_pkg
from .tree import Tree, MAX_BYTES, MAX_ENTRIES, bundle_root, check_space, copy_exact, copy_bundle, parts_of

READER = Path("/var/jb/usr/macOS/bin/macpad-7zz")
READER_FALLBACK = Path("/var/jb/usr/bin/7z")
FORMAT_ERROR = "无法读取磁盘映像，请使用未加密的 HFS+ 或 APFS 映像，或下载 ZIP 版"
MAX_CHOICES = 32
_ALL = object()


class ZipChoices(Exception):
    """A plain ZIP offered multiple applications without staging any files."""

    def __init__(self, paths):
        super().__init__("请选择要安装的应用")
        self.paths = paths


def _wanted(path: str) -> bool:
    return (not path.startswith("__MACOSX/") and not path.split("/")[-1].startswith("._")
            and (bool(bundle_root(path)) or path.lower().endswith(".pkg")))


def _zip_image(path: str) -> bool:
    return (path.lower().endswith(".dmg") and not path.startswith("__MACOSX/")
            and not path.split("/")[-1].startswith("._") and not bundle_root(path))


def _zip_sidecar(name: str) -> bool:
    # A vendor can store real files named ._foo inside the bundle, including
    # AppleDouble metadata. Keep these as ordinary data, never apply xattrs.
    # Finder's separate __MACOSX tree and siblings of an app stay excluded.
    parent, _, leaf = name.rpartition("/")
    if leaf == "._Icon\r" and parent.lower().endswith(".app"):
        # Keep Finder's companion metadata out of the filesystem. Only
        # the empty Icon marker has a control-character exception.
        return False
    return (leaf.startswith("._") and not name.startswith("__MACOSX/")
            and bool(bundle_root(parent)))


def _write(tree, name, kind, stream, size, mode, symlink=None):
    if not _wanted(name):
        copy_exact(stream, size)
    elif kind == "d":
        if size:
            raise ValueError("目录大小异常")
        tree.directory(name)
    elif kind == "l":
        if not 0 < size <= 1025:
            raise ValueError("符号链接长度异常")
        target = stream.read(size)
        if len(target) != size:
            raise ValueError("符号链接不完整")
        text = target.removesuffix(b"\0").decode("utf-8")
        if symlink and text != symlink:
            raise ValueError("磁盘映像的符号链接与目录不匹配")
        tree.link(name, text)
    elif kind == "-":
        tree.file(name, stream, size, mode)
    else:
        raise ValueError("安装包包含不支持的文件类型")


def _zip(source, dest, reader, selected):
    tree = Tree(dest)
    with source.open("rb") as stream:
        # ZipFile allocates the complete central directory in its constructor.
        # Reuse its bounded EOCD/ZIP64 reader first, on the same descriptor.
        end = zipfile._EndRecData(stream)
        if not end or end[zipfile._ECD_SIZE] > 32 << 20 or end[zipfile._ECD_ENTRIES_TOTAL] > MAX_ENTRIES:
            raise ValueError("ZIP 目录过大、文件过多或数据不完整")
        with zipfile.ZipFile(stream) as archive:
            result = _unpack_zip(archive, tree, reader, selected)
    tree.finish()
    return result


def _zip_unicode_path(item):
    # Info-ZIP Unicode Path (0x7075). Python 3.9 ignores this field and
    # newer zipfile versions apply it to filename but retain orig_filename
    # for local-header checks. Always bind it to the original name bytes.
    extra = item.extra
    offset = 0
    name = None
    while offset + 4 <= len(extra):
        tag, size = struct.unpack_from("<HH", extra, offset)
        offset += 4
        end = offset + size
        if end > len(extra):
            raise ValueError("ZIP 扩展字段不完整")
        if tag == 0x7075:
            if name is not None or size <= 5 or extra[offset] != 1:
                raise ValueError("ZIP Unicode 路径字段无效或重复")
            encoding = "utf-8" if item.flag_bits & 0x800 else "cp437"
            raw = item.orig_filename.encode(encoding)
            if binascii.crc32(raw) != struct.unpack_from("<I", extra, offset + 1)[0]:
                raise ValueError("ZIP Unicode 路径校验失败")
            name = extra[offset + 5:end].decode("utf-8")
        offset = end
    return name


def _same_zip_component(old, new):
    if old == new:
        return True
    # A character-set conversion must not change an ASCII component,
    # turn a hidden directory into a visible one, or move a bundle boundary.
    return (not old.isascii() and not new.isascii()
            and old.startswith(".") == new.startswith(".")
            and old.lower().endswith(".app") == new.lower().endswith(".app"))


def _zip_member_name(item):
    original = item.orig_filename
    if item.flag_bits & 1 or "\0" in original:
        raise ValueError("无法读取加密或名称异常的 ZIP 文件")
    unicode_path = _zip_unicode_path(item)
    name = unicode_path if unicode_path is not None else original
    if item.filename not in (original, name) or "\0" in name:
        raise ValueError("ZIP 文件名异常")
    if name != original:
        # A legacy encoding can change non-ASCII text, not the directory
        # structure or a name already marked as UTF-8. Validate both paths.
        old = original.removeprefix("./").removesuffix("/")
        new = name.removeprefix("./").removesuffix("/")
        # The extraction plan checks the member type and mode separately.
        left, right = (parts_of(p, icon_file=item.file_size == 0) for p in (old, new))
        if (item.flag_bits & 0x800 or original.endswith("/") != name.endswith("/")
                or original.startswith("./") != name.startswith("./")
                or len(left) != len(right) or _wanted(old) != _wanted(new)
                or _zip_sidecar(old) != _zip_sidecar(new)
                or _zip_image(old) != _zip_image(new)
                or not all(_same_zip_component(a, b) for a, b in zip(left, right))):
            raise ValueError("ZIP Unicode 路径与原始文件名冲突")
    # macOS ditto and zip can store UTF-8 names without setting bit 11.
    # zipfile decoded these as CP437. Recover the original Unix bytes only
    # for strict UTF-8, keeping ZipInfo intact for local-header validation.
    if (unicode_path is None and item.create_system == 3
            and not item.flag_bits & 0x800 and not name.isascii()):
        try:
            name = name.encode("cp437").decode("utf-8")
        except UnicodeDecodeError:
            pass
    # bsdtar archiving "." emits this marker. Leave every other segment
    # untouched for the shared path and collision checks below.
    return name.removeprefix("./").removesuffix("/")


def _zip_selection(archive, dest, members, selected):
    """Only skip payloads if the plain member tree determines all choices."""
    roots = set()
    for _, name, kind, _ in members:
        root = bundle_root(name)
        # Links need Tree.finish against real files. Standalone packages,
        # hidden .app containers and non-directory roots need the full walk.
        if (kind not in ("-", "d") or not root or (name == root and kind != "d")
                or any(p.startswith(".") and p.lower().endswith(".app") for p in root.split("/"))):
            return None
        roots.add(root)
    if len(roots) < 2:
        return None
    if len(roots) > MAX_CHOICES:
        raise ValueError("安装包包含的应用过多")
    if selected is not None and selected not in roots:
        raise ValueError("安装包中找不到选中的应用")

    # Include implicit directories, mode checks and normalization conflicts
    # across *all* bundles. Validate local headers without inflating skipped
    # files. The selected payload still goes through the normal CRC reader.
    plan = Tree(dest)
    for item, name, kind, mode in members:
        if kind == "d" and item.file_size:
            raise ValueError("目录大小异常")
        # Tree.directory always creates 0755. Only files consume Unix modes.
        plan._claim(name, kind == "d", create=False, mode=mode if kind == "-" else 0,
                    size=item.file_size)
        if selected is None or not (name == selected or name.startswith(selected + "/")):
            with archive.open(item):
                pass
    if selected is None:
        raise ZipChoices(sorted(roots, key=Path))
    return selected


def _unpack_zip(archive, tree, reader, selected):
    missing_modes = set()
    items = archive.infolist()
    total = sum(i.file_size for i in items)
    if len(items) > MAX_ENTRIES or total > MAX_BYTES:
        raise ValueError("ZIP 解压后过大或文件过多")
    images, members = [], []
    for item in items:
        name = _zip_member_name(item)
        sidecar = _zip_sidecar(name)
        if not _wanted(name) and not sidecar:
            if _zip_image(name):
                images.append((item, name))
            continue
        mode = item.external_attr >> 16 if item.create_system == 3 else 0
        kind = stat.filemode(mode)[0] if stat.S_IFMT(mode) else "-"
        if item.is_dir() and kind not in ("d", "-"):
            raise ValueError("ZIP 目录与文件类型不匹配")
        kind = "d" if item.is_dir() else kind
        # Require unambiguous attributes for the one control-character
        # exception, including archives declaring a non-Unix creator.
        raw_mode = item.external_attr >> 16
        if sidecar and (kind != "-" or item.external_attr & 0x10
                        or stat.S_IFMT(raw_mode) not in (0, stat.S_IFREG)
                        or raw_mode & 0o7111):
            raise ValueError("ZIP 应用内的 ._ 附属文件必须是不可执行的普通文件")
        parts_of(name, icon_file=(kind == "-" and item.file_size == 0
                                  and not item.external_attr & 0x10
                                  and stat.S_IFMT(raw_mode) in (0, stat.S_IFREG)
                                  and not raw_mode & 0o7111))
        members.append((item, name, kind, mode))
    root = None if selected is _ALL else _zip_selection(archive, tree.dest, members, selected)
    for item, name, kind, mode in members:
        if root and name != root and not name.startswith(root + "/"):
            continue
        with archive.open(item) as f:
            if _zip_sidecar(name):
                tree.file(name, f, item.file_size, mode)
            else:
                _write(tree, name, kind, f, item.file_size, mode)
            if f.read(1):
                raise ValueError("ZIP 文件大小与目录不匹配")
        # A DOS entry can carry only DOS attributes. Do not infer missing
        # permissions from a staged 0644 mode, which may be intentional.
        if (item.create_system == 0 and not item.external_attr >> 16 and not item.is_dir()
                and not _zip_sidecar(name)):
            missing_modes.add(name)
    # Preserve direct apps (including their own .dmg resources) and flat
    # installers regardless of ZIP order. Never open an unrelated disk image.
    if tree.entries or not images:
        return missing_modes, None
    if len(images) != 1:
        raise ValueError("ZIP 中有多个磁盘映像，请先解压并选择要安装的 DMG")
    item, name = images[0]
    parts_of(name)
    mode = item.external_attr >> 16
    if (item.is_dir() or item.external_attr & 0x10
            or (stat.S_IFMT(mode) and not stat.S_ISREG(mode)) or not item.file_size):
        raise ValueError("ZIP 中的磁盘映像必须是普通文件")

    # The outer file is temporary, never part of a choice or a receipt.
    # Keep the original image paths and use its own modes, not those of
    # the ZIP wrapper. _dmg does not follow further nested disk images.
    budget = PackageBudget(MAX_ENTRIES - len(items), MAX_BYTES - total)
    with tempfile.TemporaryDirectory(prefix=".macpad-image-", dir=tree.dest) as scratch:
        image = Path(scratch) / "Installer.dmg"
        with archive.open(item) as f:
            Tree(image.parent).file(image.name, f, item.file_size, mode)
            if f.read(1):
                raise ValueError("ZIP 文件大小与目录不匹配")
        _dmg(image, tree, reader, budget)
    return None, budget


@contextmanager
def _seven(reader, operation, source):
    # Only list and stream to stdout. Never allow the decoder to create paths,
    # apply ownership, prompt for a password or inherit the foreground terminal.
    args = [str(reader), operation, "-sns-", "-sccUTF-8", "-y",
            "-slt" if operation == "l" else "-so", "--", str(source.resolve())]
    with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          stdin=subprocess.DEVNULL, env={"PATH": "/var/jb/usr/bin:/usr/bin:/bin",
                          "LANG": "en_US.UTF-8"}) as process:
        deadline = threading.Timer(300, process.kill)
        deadline.start()
        try:
            yield process.stdout
            if process.wait() != 0:
                raise ValueError(FORMAT_ERROR)
        finally:
            deadline.cancel()
            if process.poll() is None:
                process.kill()


def _listing(data):
    header, sep, body = data.decode("utf-8").partition("\n----------\n")
    types = [line[7:] for line in header.split("\n") if line.startswith("Type = ")]
    if "Encrypted = +" in header.splitlines():
        raise ValueError(FORMAT_ERROR)
    if not sep or types not in (["Dmg", "APFS"], ["Dmg", "HFS"], ["HFS"], ["APFS"]):
        if "Dmg" in types and "APFS" in header:
            raise ValueError("此映像需要新版 APFS 读取器，请更新 macPad 或下载 ZIP 版")
        raise ValueError(FORMAT_ERROR)
    entries = []
    total = 0
    for block in body.rstrip("\n").split("\n\n"):
        fields = {}
        for line in block.split("\n"):
            key, equals, value = line.partition(" = ")
            if not equals or key in fields:
                raise ValueError(FORMAT_ERROR)
            fields[key] = value
        name, mode = fields.get("Path"), fields.get("Mode", "")
        if (not name or not mode or "Size" not in fields or
                fields.get("Encrypted") == "+" or fields.get("Alternate Stream") == "+"
                or fields.get("Hard Link")):
            raise ValueError(FORMAT_ERROR)
        size = int(fields["Size"] or "0")
        total += size
        if size < 0 or total > MAX_BYTES or len(entries) >= MAX_ENTRIES:
            raise ValueError("磁盘映像解压后过大或文件过多")
        if _wanted(name):
            parts_of(name, icon_file=mode.startswith("-") and size == 0 and "x" not in mode)
            if any(c in mode for c in "sStT"):
                raise ValueError("不支持包含特殊权限的文件")
        entries.append((name, mode, size, fields.get("Symbolic Link")))
    return entries, total


def _dmg(source, tree, reader, budget=None):
    if reader is None:
        reader = READER if READER.is_file() else READER_FALLBACK
    if not reader.is_file():
        raise ValueError("未安装磁盘映像读取器，请安装 macPad 的 7zz 组件或改用 ZIP")
    with _seven(reader, "l", source) as listing:
        data = listing.read((32 << 20) + 1)
        if len(data) > 32 << 20:
            raise ValueError("磁盘映像目录过大")
    entries, total = _listing(data)
    if budget is not None:
        budget.charge(total, len(entries))
    check_space(tree.dest, total)
    with _seven(reader, "x", source) as stream:
        for name, mode, size, target in entries:
            _write(tree, name, mode[0], stream, size, 0o755 if "x" in mode else 0o644, target)
        if stream.read(1):
            raise ValueError("磁盘映像数据与目录不匹配")


def extract(source: Path, dest: Path, reader: Path | None = None, guest_version=None, *,
            review=None, selected=_ALL):
    """Return exact ZIP members lacking Unix modes. Pass selected=None to request choices."""
    suffix = source.suffix.lower()
    if source.is_symlink():
        raise ValueError("请选择实际文件，不能使用替身")
    if suffix == ".app" and source.is_dir():
        copy_bundle(source, dest)
        return
    if not source.is_file() or source.stat().st_size > MAX_BYTES:
        raise ValueError("请选择小于 8 GiB 的安装包")
    if suffix == ".pkg":
        extract_pkg(source, dest, guest_version=guest_version, review=review)
        return
    missing_modes = budget = None
    if suffix == ".zip":
        missing_modes, budget = _zip(source, dest, reader, selected)
    elif suffix == ".dmg":
        tree = Tree(dest)
        _dmg(source, tree, reader)
        tree.finish()
    else:
        raise ValueError("请选择 DMG、PKG、ZIP 或 .app")
    # Some vendors ship a single flat installer inside a disk image.
    if not any(bundles(dest)):
        packages = [p for p in dest.rglob("*") if p.suffix.lower() == ".pkg" and p.is_file()]
        if len(packages) == 1:
            payload = dest / ".payload"
            payload.mkdir()
            extract_pkg(packages[0], payload, guest_version=guest_version, review=review, budget=budget)
            return None  # The inner PKG carries its own mode information.
    return missing_modes


def bundles(dest):
    for directory, folders, _ in os.walk(dest, followlinks=False):
        for name in folders[:]:
            if name.lower().endswith(".app"):
                folders.remove(name)
                if not name.startswith("."):
                    yield Path(directory) / name
