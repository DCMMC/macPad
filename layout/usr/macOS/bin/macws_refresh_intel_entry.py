#!/usr/bin/env python3
"""Update the package-owned wrapper in an existing optional Intel runtime."""
import hashlib
import os
from pathlib import Path
import stat
import tempfile

# The original installer copied this wrapper only during initial provisioning.
# Leave other versions and locally maintained runtimes alone.
PREVIOUS = "000d0380bc09ef2446815886ba63da15d97ff93288e4d1d881d7bf93cbccee2b"


def trusted(path, kind):
    info = path.lstat()
    return kind(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022


def refresh(guest, source):
    entry = guest / "usr/local/share/macws/intel/run.sh"
    if not os.path.lexists(entry):
        return
    for path in entry.parents:
        if path == guest:
            break
        if not trusted(path, stat.S_ISDIR):
            raise ValueError(f"Untrusted runtime directory {path}")
    for path in (source, entry, guest / "usr/local/bin/macwsworkspacectl"):
        if not trusted(path, stat.S_ISREG):
            raise ValueError(f"Untrusted launcher file {path}")
    if entry.stat().st_size > 65536 or hashlib.sha256(entry.read_bytes()).hexdigest() != PREVIOUS:
        return
    content = source.read_bytes()
    if b"macwsworkspacectl hoi4-launcher" not in content or len(content) > 65536:
        raise ValueError("Missing packaged launcher")
    with tempfile.NamedTemporaryFile(dir=entry.parent, delete=False) as temp:
        staged = Path(temp.name)
        try:
            temp.write(content)
            temp.flush()
            os.fchmod(temp.fileno(), 0o644)
            os.replace(staged, entry)
        finally:
            staged.unlink(missing_ok=True)


if __name__ == "__main__":
    refresh(Path("/var/mnt/rootfs"), Path(__file__).with_name("macws_intel_run.sh"))
