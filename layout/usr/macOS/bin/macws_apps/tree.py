"""Single constrained filesystem writer for all package formats."""
from __future__ import annotations

import os
from collections import deque
from pathlib import Path
import shutil
import stat
import unicodedata
from typing import BinaryIO

MAX_BYTES = 8 * 1024**3
MAX_ENTRIES = 100_000
RESERVE = 512 * 1024**2
BLOCK = 256 * 1024
MAX_FONTS = 128
MAX_FONT_BYTES = 32 << 20
MAX_TOTAL_FONT_BYTES = 512 << 20


def parts_of(name: str, *, icon_file=False) -> list[str]:
    parts = name.split("/")
    # Finder stores a custom icon in the resource fork of an empty file
    # literally named "Icon\r". Preserve its name byte for byte. Only the
    # final CR of an app's own marker can qualify, never a path component.
    marker = (icon_file and len(parts) >= 2 and parts[-1] == "Icon\r"
              and parts[-2].lower().endswith(".app") and not parts[-2].startswith("."))
    if (len(parts) > 64 or len(name.encode()) > 900 or "\\" in name
            or any(ord(c) < 32 or ord(c) == 127 for c in (name[:-1] if marker else name))
            or any(p in ("", ".", "..") or len(p.encode()) > 255 for p in parts)):
        raise ValueError("安装包包含无效或越界路径")
    return parts


def bundle_root(name: str) -> str | None:
    for i, part in enumerate(name.split("/")):
        if part.lower().endswith(".app") and not part.startswith("."):
            return "/".join(name.split("/")[:i+1])
    return None


def check_space(folder: Path, size: int) -> None:
    if shutil.disk_usage(folder).free < size + RESERVE:
        raise ValueError("设备空间不足，安装后需保留至少 512 MiB 可用空间")


def copy_exact(reader: BinaryIO, size: int, output: BinaryIO | None = None) -> None:
    while size:
        block = reader.read(min(BLOCK, size))
        if not block:
            raise ValueError("安装包数据不完整，请重新下载")
        if output:
            output.write(block)
        size -= len(block)


class Tree:
    """A new, empty staging directory. No link exists during file extraction."""

    def __init__(self, dest: Path):
        if dest.is_symlink() or any(dest.iterdir()):
            raise ValueError("需要空的临时目录")
        self.dest = dest.resolve(strict=True)
        self.remaining = MAX_BYTES
        self.entries = {}
        self.links = []
        self.until_space_check = 0

    def _claim(self, name: str, directory: bool = False, *, create=True, mode=0, size=None) -> Path:
        if mode & 0o7000:
            raise ValueError("不支持包含特殊权限的文件")
        path = self.dest
        parts = parts_of(name, icon_file=not directory and size == 0 and not mode & 0o111)
        for i, part in enumerate(parts):
            path /= part
            is_dir = directory or i < len(parts) - 1
            key = unicodedata.normalize("NFD", str(path)).casefold()
            if key in self.entries:
                if is_dir and self.entries[key] == (path, True):
                    continue
                raise ValueError("安装包包含重复或互相冲突的路径")
            if len(self.entries) >= MAX_ENTRIES:
                raise ValueError("安装包内的文件数量过多")
            self.entries[key] = (path, is_dir)
            if is_dir and create:
                path.mkdir(mode=0o755)
        return path

    def directory(self, rel: str) -> None:
        self._claim(rel, True)

    def file(self, rel: str, stream: BinaryIO, size: int, mode: int) -> None:
        if not 0 <= size <= self.remaining:
            raise ValueError("安装包解压后超过 8 GiB")
        if size >= self.until_space_check:
            check_space(self.dest, size)
            self.until_space_check = 16 << 20
        self.until_space_check -= size
        self.remaining -= size
        path = self._claim(rel, mode=mode, size=size)
        with path.open("xb") as out:
            copy_exact(stream, size, out)
        path.chmod(0o755 if mode & 0o111 else 0o644)

    def link(self, rel: str, target: str) -> None:
        bundle = bundle_root(rel)
        if (not bundle or not target or len(target.encode()) > 1024
                or target.startswith("/") or "\\" in target or "\0" in target):
            raise ValueError("安装包包含无效或外部符号链接")
        path = self._claim(rel)
        self.links.append((path, target, self.dest / bundle))

    def finish(self) -> None:
        # Resolve each prefix against the staged link map before touching
        # the filesystem. Checking only the final realpath allows a target
        # to leave an app and re-enter via its old staging directory.
        links = {path: target for path, target, _ in self.links}
        for path, target, bundle in self.links:
            here = path.parent
            pending = deque(Path(target).parts)
            hops = 0
            if not here.is_relative_to(bundle):
                raise ValueError("应用目录不能是符号链接")
            while pending:
                part = pending.popleft()
                if part == "..":
                    if here == bundle:
                        raise ValueError("符号链接越过应用目录")
                    here = here.parent
                elif here / part in links:
                    hops += 1
                    if hops > 32:
                        raise ValueError("符号链接层数过多")
                    pending.extendleft(reversed(Path(links[here / part]).parts))
                else:
                    here /= part
        for path, target, _ in self.links:
            os.symlink(target, path)
        for path, _, bundle in self.links:
            try:
                path.resolve(strict=True).relative_to(bundle)
            except (ValueError, OSError, RuntimeError) as exc:
                raise ValueError("应用包含损坏、循环或指向应用外部的符号链接") from exc


def copy_bundle(source: Path, dest: Path) -> None:
    tree = Tree(dest)
    for directory, folders, files in os.walk(source, followlinks=False, onerror=_raise):
        base = Path(directory)
        for name in folders + files:
            path = base / name
            rel = path.relative_to(source.parent).as_posix()
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode):
                tree.link(rel, os.readlink(path))
            elif stat.S_ISDIR(info.st_mode):
                tree.directory(rel)
            elif stat.S_ISREG(info.st_mode):
                with path.open("rb") as reader:
                    tree.file(rel, reader, info.st_size, info.st_mode)
            else:
                raise ValueError("应用包含特殊文件")
    tree.finish()


def _raise(error: OSError):
    raise error
