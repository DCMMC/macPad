"""Bounded inventory of optional macOS bundle executables.

Inspect physical framework versions, never their aliases. Multiple versions
or unused helpers can coexist. No child is assumed to be used at runtime.
"""
from __future__ import annotations

from collections import deque
from contextlib import contextmanager
from itertools import islice
import os
import stat
import struct


_MAX_ENTRIES = 256
_MAX_COMPONENTS = 32
_MAX_TOOL_DEPTH = 4
_KINDS = {".xpc": "xpc", ".appex": "extension", ".app": "helper"}
_NON_TOOL_DIRS = {"contents", "resources", "frameworks", "plugins", "xpcservices",
                  "extensions", "_codesignature"}
_NON_TOOL_SUFFIXES = (".bundle", ".framework", ".plugin", ".lproj", ".xcassets")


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


def executable_header(stream, size, *, plugin=False, declared_bundle=False):
    """Identify MH_EXECUTE tools or a declared, loadable plug-in image.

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
    if len(header) < 16 or header[:4] != b"\xcf\xfa\xed\xfe":
        return False
    kind = struct.unpack_from("<I", header, 12)[0]
    if not plugin:
        return kind == 2  # MH_EXECUTE
    # Some Ventura NSBundle plug-ins have a dylib principal image. Do not
    # treat arbitrary dylibs in a resource directory as plug-ins.
    return kind == 8 or (kind == 6 and declared_bundle)


def inspect_components(contents, main, check, *, stable=False, plugins=False):
    kinds = dict.fromkeys(_KINDS.values(), 0)
    report = dict(count=0, kinds=kinds, attention=0, samples=[], truncated=False)
    remaining = _MAX_ENTRIES
    optional_plugins = []
    tool_dirs = deque()

    def entries(base, folder, visit, prefix=("Contents",), *, expected=None):
        # scandir is lazy. Bound even directories full of irrelevant files.
        nonlocal remaining
        try:
            parts = tuple(folder.split("/"))
            with directory(base, *parts) as fd, os.scandir(fd) as items:
                if expected is not None and not os.path.samestat(expected, os.fstat(fd)):
                    report["truncated"] = True
                    return
                if stable:
                    # The import budget can affect a staged ZIP's helper modes.
                    # Never choose a random subset of an oversized directory.
                    ordered = list(islice(items, remaining + 1))
                    if len(ordered) > remaining:
                        raise _LimitReached
                    items = sorted(ordered, key=lambda entry: entry.name)
                for item in items:
                    if not remaining:
                        raise _LimitReached
                    remaining -= 1
                    if not item.name.startswith("."):
                        try:
                            visit(fd, item, prefix + parts)
                        except InterruptedError:
                            raise
                        except OSError:
                            report["truncated"] = True
        except InterruptedError:
            raise
        except FileNotFoundError:
            # Missing optional roots are normal. A queued directory was
            # already observed and must still be the same physical folder.
            if expected is not None:
                report["truncated"] = True
        except (OSError, NotImplementedError):
            report["truncated"] = True

    def candidate(parent, item, prefix, *, tools=False):
        kind = _KINDS.get(os.path.splitext(item.name)[1].lower())
        if not kind:
            # Keep existing helpers first in the component and page budgets.
            # Remember only names from this bounded walk, never DirEntry fds.
            if (plugins and prefix == ("Contents", "PlugIns")
                    and item.is_dir(follow_symlinks=False)):
                optional_plugins.append(item.name)
                return
            if not tools or not item.is_file(follow_symlinks=False):
                return
            if (item.name.endswith(".macws-preload-backup") or
                    os.path.samestat(main, item.stat(follow_symlinks=False))):
                return
        if report["count"] >= _MAX_COMPONENTS:
            raise _LimitReached
        loader = prefix + (item.name, "Contents", "MacOS") if kind else prefix
        result = check(parent, item.name, loader, loose=not kind)
        record(kind or "helper", item.name, result)

    def record(kind, name, result):
        if result is None:
            return
        reason = result.get("reason")
        report["count"] += 1
        kinds[kind] = kinds.get(kind, 0) + 1
        if "linked" in result:
            imports = report.setdefault("imports", dict(checked=0, linked=0))
            imports["checked"] += 1
            imports["linked"] += result["linked"]
            report["truncated"] |= result["truncated"]
        if reason:
            report["attention"] += 1
            label = name[:64] if name.isprintable() and "\\" not in name else "?"
            sample = dict(kind=kind, name=label, reason=reason)
            if "dependency" in result:
                sample["dependency"] = result["dependency"]
            report["samples"].append(sample)

    def locations(base, prefix=("Contents",), *, aliases=False):
        for folder in ("XPCServices", "PlugIns", "Helpers", "Extensions"):
            if aliases:
                try:
                    mode = os.stat(folder, dir_fd=base, follow_symlinks=False).st_mode
                except FileNotFoundError:
                    continue
                if stat.S_ISLNK(mode):
                    continue  # Usually points to Versions/Current/<folder>.
            entries(base, folder, tool_or_bundle if folder == "Helpers" else candidate, prefix)

    def tool_or_bundle(parent, item, prefix, depth=0):
        # Only the image visitor requests plug-ins and loose executables.
        # Do not extend the service manifest search into arbitrary folders.
        if not plugins:
            return candidate(parent, item, prefix, tools=True)
        if os.path.splitext(item.name)[1].lower() in _KINDS:
            if not depth:
                candidate(parent, item, prefix)
            return
        if item.is_dir(follow_symlinks=False):
            name = item.name.lower()
            if name in _NON_TOOL_DIRS or name.endswith(_NON_TOOL_SUFFIXES):
                return
            if depth >= _MAX_TOOL_DEPTH:
                report["truncated"] = True
                return
            tool_dirs.append((prefix + (item.name,), item.stat(follow_symlinks=False), depth + 1))
            return
        if depth:
            # No bundle inference in a tool subdirectory. Ignore aliases,
            # special files and files shared with an unknown location.
            if not item.is_file(follow_symlinks=False):
                return
            info = item.stat(follow_symlinks=False)
            if info.st_nlink != 1:
                if not os.path.samestat(main, info):
                    report["truncated"] = True
                return
        candidate(parent, item, prefix, tools=True)

    def version(parent, item, prefix):
        if item.is_dir(follow_symlinks=False):
            with directory(parent, item.name) as fd:
                locations(fd, prefix + (item.name,))

    def framework(parent, item, prefix):
        if not item.name.lower().endswith(".framework"):
            candidate(parent, item, prefix)
            return
        with directory(parent, item.name) as fd:
            path = prefix + (item.name,)
            entries(fd, "Versions", version, path)
            locations(fd, path, aliases=True)

    def drain_tool_dirs():
        # Reopen from Contents without retaining any DirEntry.
        while tool_dirs:
            path, expected, depth = tool_dirs.popleft()
            entries(contents, "/".join(path[1:]),
                    lambda fd, item, prefix: tool_or_bundle(fd, item, prefix, depth),
                    expected=expected)

    try:
        locations(contents)
        entries(contents, "Frameworks", framework)
        entries(contents, "Library/LoginItems", candidate)
        entries(contents, "Library/LaunchServices", tool_or_bundle)
        entries(contents, "MacOS", tool_or_bundle)
        if optional_plugins:
            # Charge even a non-code candidate against the remaining plist
            # budget. A resource directory must not provoke an unbounded scan.
            attempts = _MAX_COMPONENTS - report["count"]
            with directory(contents, "PlugIns") as parent:
                for name in optional_plugins[:attempts]:
                    loader = ("Contents", "PlugIns", name, "Contents", "MacOS")
                    record("plugin", name, check(parent, name, loader, loose=False, plugin=True))
            if len(optional_plugins) > attempts:
                raise _LimitReached
        # Preserve the selection of nested tools from earlier importers,
        # including their ZIP mode provenance, before charging new roots.
        drain_tool_dirs()
        if plugins:
            # Some apps ship command-line tools in SharedSupport/bin.
            # Do not search the surrounding data directory or register
            # nested bundles there as services.
            entries(contents, "SharedSupport/bin",
                    lambda fd, item, prefix: tool_or_bundle(fd, item, prefix, 1))
            drain_tool_dirs()
    except InterruptedError:
        raise
    except OSError:
        report["truncated"] = True
    except _LimitReached:
        report["truncated"] = True
    # Unconfirmed rpaths and repeated framework versions must not crowd out
    # distinct, concrete findings. Keep total counts independent of samples.
    samples = sorted(report["samples"], key=lambda row: row["reason"] == "unresolved-dependency")
    seen = set()
    report["samples"] = []
    for sample in samples:
        if sample["name"] not in seen:
            seen.add(sample["name"])
            report["samples"].append(sample)
            if len(seen) == 3:
                break
    return report
