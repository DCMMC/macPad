"""Reversible per-user bundle moves. No authority over unmanaged copies.

Each import gets a private receipt before publication. The same directory
holds that copy when removed. Its location is the state, so interrupted
moves don't leave a database saying a bundle is installed when it isn't.
"""
from __future__ import annotations

from contextlib import contextmanager
import ctypes
import errno
import fcntl
import hashlib
import json
import os
import stat
import sys

from .components import directory
from .inspection import valid_path
from .tree import BLOCK, MAX_BYTES, MAX_ENTRIES

LIBRARY = "/Users/mobile/Applications/"
STORE = ".macpad-library"
RECEIPT = "receipt.json"
STALE = "此副本已变化或缺少 macPad 安装记录。请刷新列表并在 Finder 中核对。"
COLLISION = "已有同名应用，已保留原版本。请先在「已安装应用」中移除或在 Finder 中移走原应用。"


def _owned(fd, private=False):
    info = os.fstat(fd)
    if info.st_uid != os.geteuid() or (private and info.st_mode & 0o077):
        raise ValueError("请检查应用目录的所有者和权限")
    return info


@contextmanager
def library(root, *, create=False):
    """Hostd takes a shared lock on this same directory during user launch."""
    home = root / "Users/mobile"
    if (os.geteuid() == 0 or not home.is_dir() or home.resolve() != home
            or home.stat().st_uid != os.geteuid() or (home / "Applications").is_symlink()):
        raise ValueError("请检查 macOS 的 /Users/mobile/Applications 目录及其所有者")
    with directory(home) as user:
        if create:
            try:
                os.mkdir("Applications", 0o755, dir_fd=user)
            except FileExistsError:
                pass
        with directory(user, "Applications") as apps:
            _owned(apps)
            try:
                fcntl.flock(apps, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("正在安装或打开其他应用，请稍后再试") from exc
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


def _digest(parent, name, limit):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    with os.fdopen(fd, "rb") as stream:
        st = _owned(fd)
        if not stat.S_ISREG(st.st_mode) or not 0 <= st.st_size <= limit:
            raise ValueError(STALE)
        sha = hashlib.sha256()
        left = st.st_size
        while left:
            data = stream.read(min(left, BLOCK))
            if not data:
                raise ValueError(STALE)
            sha.update(data)
            left -= len(data)
        if os.fstat(fd).st_ctime_ns != st.st_ctime_ns:
            raise ValueError(STALE)
        return sha.hexdigest()


def _fingerprint(app, executable):
    if (not isinstance(executable, str) or not executable or "/" in executable
            or executable in (".", "..") or "\0" in executable):
        raise ValueError(STALE)
    with directory(app, "Contents") as contents, directory(contents, "MacOS") as folder:
        return [_digest(contents, "Info.plist", 4 << 20),
                _digest(folder, executable, 384 << 20)]


def _read(slot, token):
    _owned(slot, private=True)
    fd = os.open(RECEIPT, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=slot)
    with os.fdopen(fd, "rb") as stream:
        st = _owned(fd, private=True)
        if not stat.S_ISREG(st.st_mode) or not 0 < st.st_size <= 16384:
            raise ValueError(STALE)
        row = json.loads(stream.read(st.st_size))
    if (not isinstance(row, dict) or row.get("format") != 1 or row.get("receipt") != token
            or not all(isinstance(row.get(k), str) for k in ("name", "version", "identifier"))
            or len(row["version"]) > 80 or len(row["identifier"]) > 255
            or not valid_path(LIBRARY + row["name"])):
        raise ValueError(STALE)
    return row


def _match(parent, name, token, slot, *, check_bytes=True):
    row = _read(slot, token)
    with directory(parent, name) as app:
        if row["name"] != name or _identity(app) != token:
            raise ValueError(STALE)
        if check_bytes and _fingerprint(app, row.get("executable")) != row.get("sha256"):
            raise ValueError(STALE)
    return row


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
    aliases = tuple(os.fsencode(x + LIBRARY + name + "/") for x in paths)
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
            if buf.value.startswith(aliases):
                raise ValueError("请先退出应用及其辅助程序，再试一次")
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


def _move_copy(src, name, dst, token, *, to_backup=False):
    # Finder and app self-updaters don't necessarily take the library lock.
    # Check the exact source again after the process scan, directly before
    # rename. Hold its descriptor so the inode cannot be recycled meanwhile.
    with directory(src, name) as app:
        if _identity(app) != token:
            raise ValueError(STALE)
        _move(src, name, dst)
        if to_backup:
            # A name swap in the final syscall gap must not become a managed
            # backup. Return the unexpected entry only to an empty location.
            moved = os.stat(name, dir_fd=dst, follow_symlinks=False)
            if not os.path.samestat(os.fstat(app), moved):
                _move(dst, name, src)
                raise ValueError(STALE)


def move(root, path, token, *, restore):
    if not valid_path(path) or not path.startswith(LIBRARY) or not _valid_token(token):
        raise ValueError(STALE)
    root = root.resolve(strict=True)
    name = path[len(LIBRARY):]
    with library(root) as (home, apps), _store(home) as store, directory(store, token) as slot:
        src, dst = (slot, apps) if restore else (apps, slot)
        _match(src, name, token, slot)
        _ensure_closed(root, name)
        _move_copy(src, name, dst, token, to_backup=not restore)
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


def _proposal(old, new, bundle):
    """Bind a second import to every staged entry, including resources and links.

    The full walk runs only for explicitly requested update proposals or
    confirmations, never on launch, inspection or first import.
    """
    if (not old["identifier"] or old["identifier"] != new["identifier"]
            or old["sha256"] == new["sha256"]):
        raise ValueError(COLLISION)
    payload = [old["receipt"], old["sha256"], new["name"], new["sha256"]]
    digest = hashlib.sha256(json.dumps(payload).encode())
    remaining, count = MAX_BYTES, MAX_ENTRIES

    def visit(parent, path):
        nonlocal remaining, count
        with os.scandir(parent) as entries:
            names = []
            for entry in entries:
                if not count or len(path) >= 64:
                    raise ValueError(STALE)
                count -= 1
                names.append(entry.name)
        for name in sorted(names):
            st = os.stat(name, dir_fd=parent, follow_symlinks=False)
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
            digest.update(json.dumps([path, name, st.st_mode, value]).encode())

    visit(bundle, [])
    return digest.hexdigest()


def publish(root, home, apps, app, result, *, offer_update=False, update=None):
    name = app.name
    if not valid_path(LIBRARY + name):
        raise ValueError("应用名称无效")
    with directory(app.parent) as stage, directory(stage, name) as bundle:
        executable = result["executable"]
        row = dict(format=1, receipt=_identity(bundle), executable=executable, name=name,
                   identifier=result["identifier"], version=result["version"],
                   sha256=_fingerprint(bundle, executable))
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
                    proposal = _proposal(prior, row, bundle)
                if update is None:
                    return dict(update=proposal, previous=prior["version"], installed=False)
                if update != proposal:
                    raise ValueError(STALE)
            token = row["receipt"]
            os.mkdir(token, 0o700, dir_fd=store)
            with directory(store, token) as slot:
                fd = os.open(RECEIPT, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=slot)
                with os.fdopen(fd, "wb") as stream:
                    stream.write(json.dumps(row).encode())
                    stream.flush()
                    os.fsync(fd)
            if previous:
                with directory(store, previous) as old:
                    _match(apps, name, previous, old)
                    _ensure_closed(root, name)
                    _move_copy(apps, name, old, previous, to_backup=True)
                    try:
                        _move_copy(stage, name, apps, token)
                    except Exception:
                        # A racing third-party install must never be overwritten.
                        # If rollback is obstructed, the backup stays discoverable.
                        _move_copy(old, name, apps, previous)
                        raise
            else:
                _move_copy(stage, name, apps, token)
            return dict(receipt=token, installed=True)
