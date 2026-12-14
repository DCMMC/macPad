"""Bounded inventory of optional macOS bundle executables.

Inspect physical framework versions, never their aliases. Multiple versions
or unused helpers can coexist. No child is assumed to be used at runtime.
"""
from __future__ import annotations

from contextlib import contextmanager
import os
import stat
import struct


_MAX_ENTRIES = 256
_MAX_COMPONENTS = 32
_KINDS = {".xpc": "xpc", ".appex": "extension", ".app": "helper"}


@contextmanager
def directory(root, *parts):
    """Anchor each single-component lookup at its parent, refusing aliases."""
    flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
    fd = os.dup(root) if isinstance(root, int) else os.open(root, flags)
    try:
        for part in parts:
            if part in ("", ".", "..") or "/" in part:
                raise ValueError("invalid directory component")
            parent, fd = fd, os.open(part, flags, dir_fd=fd)
            os.close(parent)
        yield fd
    finally:
        os.close(fd)


class _LimitReached(Exception):
    pass


def executable_header(stream, size):
    """Distinguish loose MH_EXECUTE tools from executable-mode data and dylibs.

    A universal image's first slice identifies its file type even for an
    Intel-only tool. The normal parser still checks the native slices.
    """
    header = stream.read(24)
    if len(header) < 16:
        return False
    for endian in (">", "<"):
        magic, count = struct.unpack_from(endian + "II", header)
        if magic not in (0xcafebabe, 0xcafebabf):
            continue
        wide = magic == 0xcafebabf
        table_end = 8 + count * (32 if wide else 20)
        if not 1 <= count <= 64 or table_end > size or len(header) < 24:
            return False
        start, = struct.unpack_from(endian + ("Q" if wide else "I"), header, 16)
        if not table_end <= start <= size - 16:
            return False
        stream.seek(start)
        header = stream.read(16)
        break
    return (len(header) >= 16 and header[:4] == b"\xcf\xfa\xed\xfe" and
            struct.unpack_from("<I", header, 12)[0] == 2)


def inspect_components(contents, main, check):
    kinds = dict.fromkeys(_KINDS.values(), 0)
    report = dict(count=0, kinds=kinds, attention=0, samples=[], truncated=False)
    remaining = _MAX_ENTRIES

    def entries(base, folder, visit):
        # scandir is lazy. Bound even directories full of irrelevant files.
        nonlocal remaining
        try:
            with directory(base, *folder.split("/")) as fd, os.scandir(fd) as items:
                for item in items:
                    if not remaining:
                        raise _LimitReached
                    remaining -= 1
                    if not item.name.startswith("."):
                        try:
                            visit(fd, item)
                        except InterruptedError:
                            raise
                        except OSError:
                            report["truncated"] = True
        except InterruptedError:
            raise
        except FileNotFoundError:
            pass  # Most apps omit several of these optional directories.
        except (OSError, NotImplementedError):
            report["truncated"] = True

    def candidate(parent, item, *, tools=False):
        kind = _KINDS.get(os.path.splitext(item.name)[1].lower())
        if not kind:
            if not tools or not item.is_file(follow_symlinks=False):
                return
            if (item.name.endswith(".macws-preload-backup") or
                    os.path.samestat(main, item.stat(follow_symlinks=False))):
                return
        if report["count"] >= _MAX_COMPONENTS:
            raise _LimitReached
        result = check(parent, item.name, loose=not kind)
        if result is None:
            return
        reason = result.get("reason")
        kind = kind or "helper"
        report["count"] += 1
        kinds[kind] += 1
        if reason:
            report["attention"] += 1
            if len(report["samples"]) < 3:
                label = item.name[:64] if item.name.isprintable() and "\\" not in item.name else "?"
                report["samples"].append(dict(kind=kind, name=label, reason=reason))

    def locations(base, *, aliases=False):
        for folder in ("XPCServices", "PlugIns", "Helpers"):
            if aliases:
                try:
                    mode = os.stat(folder, dir_fd=base, follow_symlinks=False).st_mode
                except FileNotFoundError:
                    continue
                if stat.S_ISLNK(mode):
                    continue  # Usually points to Versions/Current/<folder>.
            entries(base, folder, tool_or_bundle if folder == "Helpers" else candidate)

    def tool_or_bundle(parent, item):
        candidate(parent, item, tools=True)

    def version(parent, item):
        if item.is_dir(follow_symlinks=False):
            with directory(parent, item.name) as fd:
                locations(fd)

    def framework(parent, item):
        if not item.name.lower().endswith(".framework"):
            candidate(parent, item)
            return
        with directory(parent, item.name) as fd:
            entries(fd, "Versions", version)
            locations(fd, aliases=True)

    try:
        locations(contents)
        entries(contents, "Frameworks", framework)
        entries(contents, "Library/LoginItems", candidate)
        entries(contents, "Library/LaunchServices", tool_or_bundle)
        entries(contents, "MacOS", tool_or_bundle)
    except _LimitReached:
        report["truncated"] = True
    return report
