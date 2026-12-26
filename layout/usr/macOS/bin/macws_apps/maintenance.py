"""Reversible per-user bundle moves. No authority over unmanaged copies.

Each import gets a private receipt before publication. The same directory
holds that copy when removed. Its location is the state, so interrupted
moves don't leave a database saying a bundle is installed when it isn't.
"""
from __future__ import annotations

from contextlib import contextmanager, suppress
import ctypes
import errno
import fcntl
import hashlib
import json
import os
import plistlib
import stat
import sys
import unicodedata

from .components import directory
from .inspection import valid_path
from .tree import (BLOCK, MAX_BYTES, MAX_ENTRIES, MAX_FONTS, MAX_FONT_BYTES,
                   MAX_TOTAL_FONT_BYTES, check_space, parts_of)

LIBRARY = "/Users/mobile/Applications/"
STORE = ".macpad-library"
RECEIPT = "receipt.json"
_MAX_RECEIPT = 128 << 10
STALE = "此副本已变化或缺少 macPad 安装记录。请刷新列表并在 Finder 中核对。"
COLLISION = "已有同名应用，已保留原版本。请先在「已安装应用」中移除或在 Finder 中移走原应用。"


def _owned(fd, private=False):
    info = os.fstat(fd)
    if info.st_uid != os.geteuid() or (private and info.st_mode & 0o077):
        raise ValueError("请检查应用目录的所有者和权限")
    return info


def _lock(fd, mode):
    try:
        fcntl.flock(fd, mode | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        raise ValueError("正在安装或打开其他应用，请稍后再试") from exc


def check_library(root, home, apps):
    """The live paths must still refer to the directories held by this writer."""
    with directory(root, "Users", "mobile") as user, directory(user, "Applications") as current:
        if not (os.path.samestat(_owned(home), os.fstat(user))
                and os.path.samestat(_owned(apps), os.fstat(current))):
            raise ValueError(STALE)


@contextmanager
def library(root, *, create=False, staging=False):
    """Serialize writers on the home fd. Hostd only shares the Applications fd."""
    home = root / "Users/mobile"
    if (os.geteuid() == 0 or not home.is_dir() or home.resolve() != home
            or home.stat().st_uid != os.geteuid() or (home / "Applications").is_symlink()):
        raise ValueError("请检查 macOS 的 /Users/mobile/Applications 目录及其所有者")
    with directory(root, "Users", "mobile") as user:
        _owned(user)
        _lock(user, fcntl.LOCK_EX)
        if create:
            try:
                os.mkdir("Applications", 0o755, dir_fd=user)
            except FileExistsError:
                pass
        with directory(user, "Applications") as apps:
            _lock(apps, fcntl.LOCK_SH if staging else fcntl.LOCK_EX)
            check_library(root, user, apps)
            yield user, apps


@contextmanager
def _store(home, create=False):
    if create:
        try:
            os.mkdir(STORE, 0o700, dir_fd=home)
        except FileExistsError:
            pass
    with directory(home, STORE) as store:
        _owned(store, private=True)
        yield store


def _identity(fd):
    # The random staging directory's identity survives same-volume moves.
    # Mount device numbers can change on reboot and are not persisted.
    st = _owned(fd)
    birth = int(getattr(st, "st_birthtime", 0) * 1e9)
    return f"{st.st_ino:016x}{birth:016x}"


def _valid_token(value):
    return isinstance(value, str) and len(value) == 32 and all(c in "0123456789abcdef" for c in value)


@contextmanager
def _regular(parent, name, limit, *, private=False):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    with os.fdopen(fd, "rb") as stream:
        st = _owned(fd, private=private)
        if not stat.S_ISREG(st.st_mode) or not 0 <= st.st_size <= limit:
            raise ValueError(STALE)
        yield stream, st.st_size
        if os.fstat(fd).st_ctime_ns != st.st_ctime_ns:
            raise ValueError(STALE)


def _stream_digest(stream, left, destination=None):
    sha = hashlib.sha256()
    while left:
        data = stream.read(min(left, BLOCK))
        if not data:
            raise ValueError(STALE)
        if destination is not None:
            destination.write(data)
        sha.update(data)
        left -= len(data)
    return sha.hexdigest()


def _digest(parent, name, limit):
    with _regular(parent, name, limit) as (stream, left):
        return _stream_digest(stream, left)


def _font_key(name):
    if (not isinstance(name, str) or len(parts_of(name)) != 1 or name.startswith(".")
            or not name.lower().endswith((".otf", ".ttf"))):
        raise ValueError(STALE)
    return unicodedata.normalize("NFD", name).casefold()


def _font_hashes(folder, *, destination=None, expected=None, private=False):
    """Read only a flat, bounded set. Copy from the exact descriptors we hash."""
    before = _owned(folder, private=private)
    if private and stat.S_IMODE(before.st_mode) != 0o700:
        raise ValueError(STALE)
    files, seen = {}, set()
    remaining = MAX_TOTAL_FONT_BYTES
    with os.scandir(folder) as entries:
        for entry in entries:
            name = entry.name
            key = _font_key(name)
            st = entry.stat(follow_symlinks=False)
            if (len(files) >= MAX_FONTS or key in seen or not stat.S_ISREG(st.st_mode)
                    or st.st_nlink != 1 or st.st_uid != os.geteuid()
                    or not 0 < st.st_size <= min(remaining, MAX_FONT_BYTES)
                    or (private and stat.S_IMODE(st.st_mode) != 0o600)):
                raise ValueError(STALE)
            files[name] = st
            seen.add(key)
            remaining -= st.st_size
    if expected is not None and files.keys() != expected.keys():
        raise ValueError(STALE)
    if destination is not None:
        check_space(destination, MAX_TOTAL_FONT_BYTES - remaining)
    hashes = {}
    for name, st in files.items():
        with _regular(folder, name, st.st_size, private=private) as (stream, size):
            opened = os.fstat(stream.fileno())
            if not os.path.samestat(st, opened) or st.st_ctime_ns != opened.st_ctime_ns:
                raise ValueError(STALE)
            if destination is None:
                hashes[name] = _stream_digest(stream, size)
            else:
                fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=destination)
                with os.fdopen(fd, "wb") as out:
                    hashes[name] = _stream_digest(stream, size, out)
                    out.flush()
                    os.fsync(fd)
    if not hashes or before.st_ctime_ns != os.fstat(folder).st_ctime_ns:
        raise ValueError(STALE)
    return hashes


def _check_fonts(slot, row):
    try:
        expected_folder = os.stat("Fonts", dir_fd=slot, follow_symlinks=False)
    except FileNotFoundError:
        if "fontsSHA256" not in row:
            return
        raise ValueError(STALE) from None
    if "fontsSHA256" not in row or not stat.S_ISDIR(expected_folder.st_mode):
        raise ValueError(STALE)
    with directory(slot, "Fonts") as fonts:
        expected = row["fontsSHA256"]
        if (not os.path.samestat(expected_folder, os.fstat(fonts))
                or _font_hashes(fonts, expected=expected, private=True) != expected
                or not os.path.samestat(expected_folder, os.stat("Fonts", dir_fd=slot,
                                                                 follow_symlinks=False))):
            raise ValueError(STALE)


def _fingerprint(app, row):
    executable = row.get("executable")
    if (not isinstance(executable, str) or not executable or "/" in executable
            or executable in (".", "..") or "\0" in executable):
        raise ValueError(STALE)
    with directory(app, "Contents") as contents, directory(contents, "MacOS") as folder:
        with _regular(contents, "Info.plist", 4 << 20) as (stream, size):
            manifest = stream.read(size)
        info = plistlib.loads(manifest)
        if (not isinstance(info, dict) or info.get("CFBundleExecutable") != executable
                or info.get("CFBundleIdentifier", "") != row["identifier"]
                or str(info.get("CFBundleShortVersionString", ""))[:80] != row["version"]):
            raise ValueError(STALE)
        return [hashlib.sha256(manifest).hexdigest(), _digest(folder, executable, 384 << 20)]


def _read(slot, token):
    _owned(slot, private=True)
    with _regular(slot, RECEIPT, _MAX_RECEIPT, private=True) as (stream, size):
        row = json.loads(stream.read(size))
    if (not isinstance(row, dict) or row.get("format") != 1 or row.get("receipt") != token
            or not all(isinstance(row.get(k), str) for k in ("name", "version", "identifier"))
            or len(row["version"]) > 80 or len(row["identifier"]) > 255
            or not valid_path(LIBRARY + row["name"])):
        raise ValueError(STALE)
    if "fontsSHA256" in row:
        hashes = row["fontsSHA256"]
        if (not isinstance(hashes, dict) or not 1 <= len(hashes) <= MAX_FONTS
                or len({_font_key(name) for name in hashes}) != len(hashes)
                or any(not isinstance(value, str) or len(value) != 64
                       or any(c not in "0123456789abcdef" for c in value) for value in hashes.values())):
            raise ValueError(STALE)
    return row


def _match(parent, name, token, slot, *, check_bytes=True):
    row = _read(slot, token)
    with directory(parent, name) as app:
        if _identity(app) != token:
            raise ValueError(STALE)
        if row["name"] != name:
            # APFS can resolve two canonical spellings to one directory.
            # Require both names to resolve independently, without aliases.
            if unicodedata.normalize("NFD", row["name"]) != unicodedata.normalize("NFD", name):
                raise ValueError(STALE)
            with directory(parent, row["name"]) as recorded:
                if not os.path.samestat(os.fstat(app), os.fstat(recorded)):
                    raise ValueError(STALE)
        if check_bytes and _fingerprint(app, row) != row.get("sha256"):
            raise ValueError(STALE)
        if check_bytes:
            _check_fonts(slot, row)
    return row


def refresh_fingerprint(root, path):
    """Rewrite the receipt after privileged admission mutates signed images."""
    if not valid_path(path) or not path.startswith(LIBRARY):
        raise ValueError(STALE)
    name = path[len(LIBRARY):]
    with directory(root, "Users", "mobile") as home, directory(home, "Applications") as apps:
        with directory(apps, name) as app:
            token = _identity(app)
        with _store(home) as store, directory(store, token) as slot:
            row = _match(apps, name, token, slot, check_bytes=False)
            with directory(apps, name) as app:
                row["sha256"] = _fingerprint(app, row)
            data = json.dumps(row, ensure_ascii=False).encode("utf-8")
            if len(data) > _MAX_RECEIPT:
                raise ValueError(STALE)
            fd = os.open(RECEIPT, os.O_WRONLY | os.O_TRUNC | os.O_NOFOLLOW, dir_fd=slot)
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(fd)
            return token


def receipt_for(root, path):
    """A UI hint only. An explicit mutation rechecks the bytes under lock."""
    if not valid_path(path) or not path.startswith(LIBRARY):
        return None
    name = path[len(LIBRARY):]
    try:
        with directory(root, "Users", "mobile") as home, directory(home, "Applications") as apps:
            with directory(apps, name) as app:
                token = _identity(app)
            with _store(home) as store, directory(store, token) as slot:
                _match(apps, name, token, slot, check_bytes=False)
                return token
    except InterruptedError:
        raise
    except (ValueError, OSError, RecursionError):
        return None


def _ensure_closed(root, name):
    """Reject the main process and helpers running inside this bundle."""
    paths = {"", str(root)}
    if str(root).startswith("/private/var/"):
        paths.add(str(root)[len("/private"):])
    elif str(root).startswith("/var/"):
        paths.add("/private" + str(root))
    libraries = tuple(os.fsencode(x + LIBRARY) for x in paths)
    expected = unicodedata.normalize("NFD", name)
    if sys.platform == "darwin":
        libc = ctypes.CDLL(None, use_errno=True)
        pids = (ctypes.c_int * 8192)()
        n = libc.proc_listpids(4, os.geteuid(), pids, ctypes.sizeof(pids))  # PROC_UID_ONLY
        if not 0 < n < ctypes.sizeof(pids) or n % 4 or os.getpid() not in pids[:n // 4]:
            raise ValueError("无法确认应用已退出")
        buf = ctypes.create_string_buffer(4096)
        for pid in pids[:n // 4]:
            if pid <= 1:
                continue
            if libc.proc_pidpath(pid, buf, len(buf)) <= 0:
                if ctypes.get_errno() in (errno.ESRCH, errno.ENOENT):
                    continue
                raise ValueError("无法确认应用已退出")
            path = buf.value
            if not path.startswith(libraries):
                continue
            for prefix in libraries:
                if path.startswith(prefix):
                    bundle, slash, _ = path[len(prefix):].partition(b"/")
                    if slash and unicodedata.normalize("NFD", os.fsdecode(bundle)) == expected:
                        raise ValueError("请先退出应用及其辅助程序，再试一次")
                    break
    else:
        raise ValueError("此平台无法确认应用已退出")


def _move(src, name, dst):
    """One exclusive rename. Only anchored descriptors and a simple name."""
    libc = ctypes.CDLL(None, use_errno=True)
    encoded = os.fsencode(name)
    if sys.platform == "darwin":
        result = libc.renameatx_np(src, encoded, dst, encoded, 4)  # RENAME_EXCL
    elif hasattr(libc, "renameat2"):
        result = libc.renameat2(src, encoded, dst, encoded, 1)  # RENAME_NOREPLACE
    else:
        raise OSError(errno.ENOTSUP, "缺少独占重命名支持")
    if result:
        err = ctypes.get_errno()
        if err in (errno.EEXIST, errno.ENOTEMPTY):
            raise ValueError(COLLISION)
        raise OSError(err, os.strerror(err))


def _move_copy(src, name, dst, token):
    # Finder and app self-updaters don't necessarily take the library lock.
    # Check the exact source again after the process scan, directly before
    # rename. Hold its descriptor so the inode cannot be recycled meanwhile.
    with directory(src, name) as app:
        if _identity(app) != token:
            raise ValueError(STALE)
        _move(src, name, dst)
        # Never accept a different source swapped in the final syscall gap.
        # Return the unexpected entry only to an empty location.
        moved = os.stat(name, dir_fd=dst, follow_symlinks=False)
        if not os.path.samestat(os.fstat(app), moved):
            _move(dst, name, src)
            raise ValueError(STALE)


def _replace_copy(root, apps, name, old, current, src, slot, incoming, *, before_move=None):
    """An explicitly confirmed update or restore always preserves both copies."""
    _ensure_closed(root, name)
    previous, token = current["receipt"], incoming["receipt"]
    # The process scan may take time. Match the reviewed rows, not just a
    # potentially replaced file and a corresponding new digest on disk.
    if _match(apps, name, previous, old) != current or _match(src, name, token, slot) != incoming:
        raise ValueError(STALE)
    if before_move:
        before_move()
    # Preserve each version's recorded spelling, including on rollback.
    _move_copy(apps, current["name"], old, previous)
    try:
        _move_copy(src, incoming["name"], apps, token)
    except Exception:
        # If a third-party install obstructs rollback, leave the previous
        # version discoverable in Backups. Never overwrite the new occupant.
        _move_copy(old, current["name"], apps, previous)
        raise


def move(root, path, token, *, restore):
    if not valid_path(path) or not path.startswith(LIBRARY) or not _valid_token(token):
        raise ValueError(STALE)
    root = root.resolve(strict=True)
    name = path[len(LIBRARY):]
    with library(root) as (home, apps), _store(home) as store, directory(store, token) as slot:
        src, dst = (slot, apps) if restore else (apps, slot)
        _ensure_closed(root, name)
        row = _match(src, name, token, slot)
        _move_copy(src, row["name"], dst, token)
    return dict(path=path, receipt=token, restored=restore, removed=not restore)


def removed(root):
    rows = []
    try:
        with directory(root, "Users", "mobile") as home, _store(home) as store:
            with os.scandir(store) as entries:
                for i, item in enumerate(entries):
                    if i >= 4096:
                        raise ValueError("安装记录过多，请在 Finder 中查看备份目录")
                    if not _valid_token(item.name):
                        continue
                    try:
                        with directory(store, item.name) as slot:
                            row = _read(slot, item.name)
                            with directory(slot, row["name"]) as app:
                                if _identity(app) == item.name:
                                    rows.append(dict(path=LIBRARY + row["name"], receipt=item.name,
                                                     version=row["version"],
                                                     installed=int(os.fstat(app).st_birthtime)))
                    except InterruptedError:
                        raise
                    except (OSError, ValueError, RecursionError):
                        continue
    except FileNotFoundError:
        pass
    return sorted(rows, key=lambda r: (r["path"], r["receipt"]))


def _tree_digest(bundle):
    """Hash paths, modes, file bytes and link targets, without following links.

    Only explicit re-imports and version changes need a full tree comparison.
    """
    digest = hashlib.sha256()
    remaining, count = MAX_BYTES, MAX_ENTRIES

    def visit(parent, path):
        nonlocal remaining, count
        before = _owned(parent)
        digest.update(json.dumps([path, before.st_mode]).encode())
        with os.scandir(parent) as entries:
            names = []
            for entry in entries:
                if not count or len(path) >= 64:
                    raise ValueError(STALE)
                count -= 1
                names.append(entry.name)
        for name in sorted(names):
            st = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if st.st_uid != os.geteuid():
                raise ValueError(STALE)
            if stat.S_ISREG(st.st_mode):
                value = _digest(parent, name, remaining)
                remaining -= st.st_size
            elif stat.S_ISLNK(st.st_mode):
                value = os.readlink(name, dir_fd=parent)
            elif stat.S_ISDIR(st.st_mode):
                with directory(parent, name) as subfolder:
                    visit(subfolder, path + [name])
                value = None
            else:
                raise ValueError(STALE)
            after = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if not os.path.samestat(st, after) or after.st_ctime_ns != st.st_ctime_ns:
                raise ValueError(STALE)
            digest.update(json.dumps([path, name, st.st_mode, value]).encode())
        if os.fstat(parent).st_ctime_ns != before.st_ctime_ns:
            raise ValueError(STALE)

    visit(bundle, [])
    return digest.hexdigest()


def _managed_digest(parent, row):
    name, token = row["name"], row["receipt"]
    with directory(parent, name) as app:
        if _identity(app) != token:
            raise ValueError(STALE)
        digest = _tree_digest(app)
        if not os.path.samestat(os.fstat(app), os.stat(name, dir_fd=parent, follow_symlinks=False)):
            raise ValueError(STALE)
        return digest


def _proposal(*fields):
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def restore_offer(root, path, token, *, replace=None):
    """Preview without moving anything, or commit a specific two-copy proposal.

    An empty destination still requires the original exclusive restore action.
    A replacement confirmation never degrades into that action, or vice versa.
    """
    if not valid_path(path) or not path.startswith(LIBRARY) or not _valid_token(token):
        raise ValueError(STALE)
    root = root.resolve(strict=True)
    name = path[len(LIBRARY):]
    with library(root) as (home, apps), _store(home) as store, directory(store, token) as slot:
        saved = _match(slot, name, token, slot)
        result = dict(path=path, receipt=token, version=saved["version"])
        try:
            os.stat(name, dir_fd=apps, follow_symlinks=False)
        except FileNotFoundError:
            if replace is not None:
                raise ValueError(STALE)
            return dict(result, vacant=True)
        previous = receipt_for(root, path)
        if not previous or previous == token:
            raise ValueError(COLLISION)
        with directory(store, previous) as old:
            current = _match(apps, name, previous, old)
            if not saved["identifier"].strip() or current["identifier"] != saved["identifier"]:
                raise ValueError(COLLISION)
            proposal = _proposal("restore", current, _managed_digest(apps, current),
                                 saved, _managed_digest(slot, saved))
            if replace is None:
                return dict(result, vacant=False, previous=current["version"], replace=proposal)
            if replace != proposal:
                raise ValueError(STALE)
            _replace_copy(root, apps, name, old, current, slot, slot, saved)
            return dict(result, restored=True, removed=False, backup=previous)


def _discard_unpublished(store, slot, row, stage):
    # A cancellation after the final rename must leave the receipt. Only
    # unlink expected leaf names, never recurse or follow links.
    token = row["receipt"]
    with directory(stage, row["name"]) as original:
        if _identity(original) != token:
            return
    if not os.path.samestat(os.stat(token, dir_fd=store, follow_symlinks=False), os.fstat(slot)):
        return
    if "fontsSHA256" in row:
        with suppress(FileNotFoundError), directory(slot, "Fonts") as target:
            for name in row["fontsSHA256"]:
                with suppress(FileNotFoundError):
                    os.unlink(name, dir_fd=target)
            os.rmdir("Fonts", dir_fd=slot)
    with suppress(FileNotFoundError):
        os.unlink(RECEIPT, dir_fd=slot)
    os.rmdir(token, dir_fd=store)


@contextmanager
def _pending_receipt(store, row, fonts, stage):
    """Keep auxiliary files outside the app and retain them with this version."""
    token = row["receipt"]
    data = json.dumps(row, ensure_ascii=False).encode("utf-8")
    if len(data) > _MAX_RECEIPT:
        raise ValueError(STALE)
    os.mkdir(token, 0o700, dir_fd=store)
    with directory(store, token) as slot:
        try:
            if fonts is not None:
                os.mkdir("Fonts", 0o700, dir_fd=slot)
                with directory(fonts) as source, directory(slot, "Fonts") as target:
                    expected = row["fontsSHA256"]
                    if _font_hashes(source, destination=target, expected=expected) != expected:
                        raise ValueError(STALE)
            fd = os.open(RECEIPT, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=slot)
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(fd)
            yield slot
        except Exception:
            # A failed copy or cancelled update must not strand up to 256 MiB.
            with suppress(OSError, ValueError):
                _discard_unpublished(store, slot, row, stage)
            raise


def publish(root, home, apps, app, result, *, recheck, offer_update=False, update=None, fonts=None):
    name = app.name
    if not valid_path(LIBRARY + name):
        raise ValueError("应用名称无效")
    with directory(app.parent) as stage, directory(stage, name) as bundle:
        executable = result["executable"]
        row = dict(format=1, receipt=_identity(bundle), executable=executable, name=name,
                   identifier=result["identifier"], version=result["version"])
        row["sha256"] = _fingerprint(bundle, row)
        if fonts is not None:
            with directory(fonts) as source:
                row["fontsSHA256"] = _font_hashes(source)
        with _store(home, create=True) as store:
            previous = None
            try:
                os.stat(name, dir_fd=apps, follow_symlinks=False)
            except FileNotFoundError:
                if update is not None:
                    raise ValueError(STALE)
            else:
                if not offer_update and update is None:
                    raise ValueError(COLLISION)
                previous = receipt_for(root, LIBRARY + name)
                if not previous:
                    raise ValueError(COLLISION)
                with directory(store, previous) as old:
                    prior = _match(apps, name, previous, old)
                    if prior["identifier"] != row["identifier"]:
                        raise ValueError(COLLISION)
                    candidate = _tree_digest(bundle)
                    if prior["sha256"] == row["sha256"]:
                        # A font-only revision requires an identical app tree.
                        if (prior["version"] != row["version"] or prior["executable"] != executable
                                or candidate != _managed_digest(apps, prior)):
                            raise ValueError(COLLISION)
                        if prior.get("fontsSHA256") == row.get("fontsSHA256"):
                            if not offer_update:
                                raise ValueError(COLLISION)
                            recheck()
                            return dict(alreadyInstalled=True, installed=False, receipt=previous)
                    if not prior["identifier"]:
                        raise ValueError(COLLISION)
                    incoming = row["sha256"] if fonts is None else (row["sha256"], row["fontsSHA256"])
                    proposal = _proposal("update", prior, name, incoming, candidate)
                if update is None:
                    recheck()
                    return dict(update=proposal, previous=prior["version"], installed=False)
                if update != proposal:
                    raise ValueError(STALE)
            token = row["receipt"]
            with _pending_receipt(store, row, fonts, stage) as slot:
                def before_move():
                    # The process scan and final byte checks can outlive a
                    # Finder move. Validate each held directory at commit.
                    recheck()
                    for fd, parent, leaf in ((store, home, STORE), (slot, store, token)):
                        if not os.path.samestat(_owned(fd, private=True),
                                                os.stat(leaf, dir_fd=parent, follow_symlinks=False)):
                            raise ValueError(STALE)
                    if not os.path.samestat(_owned(stage), app.parent.lstat()):
                        raise ValueError(STALE)

                if not previous:
                    _check_fonts(slot, row)
                # Extraction, candidate comparison and receipt preparation
                # can overlap launches. A racing launch cancels this commit.
                _lock(apps, fcntl.LOCK_EX)
                try:
                    if previous:
                        with directory(store, previous) as old:
                            _replace_copy(root, apps, name, old, prior, stage, slot, row,
                                          before_move=before_move)
                    else:
                        before_move()
                        _move_copy(stage, name, apps, token)
                finally:
                    _lock(apps, fcntl.LOCK_SH)
            return dict(receipt=token, installed=True)
