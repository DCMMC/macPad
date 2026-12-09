"""Normalize the saved MSAA mode for the provisioned iPad14,5 CS2 runtime."""

import os
import re
import stat
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile


VIDEO_ID = {b"Version": b"17", b"VendorID": b"4203", b"DeviceID": b"218300935"}
BACKUP_SUFFIX = ".before-macpad-msaa"
MAX_PROFILE_BYTES = 64 * 1024


def setting(data, key):
    pattern = rb'(?m)^[ \t]*"' + re.escape(key) + rb'"[ \t]+"([0-9]+)"[ \t]*\r?$'
    matches = list(re.finditer(pattern, data))
    return matches[0] if len(matches) == 1 else None


def normalize(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return False
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid():
            raise ValueError("CS2 video profile is not a regular user-owned file")
        data = source.read(MAX_PROFILE_BYTES + 1)
        if len(data) > MAX_PROFILE_BYTES:
            raise ValueError("CS2 video profile exceeds its size limit")
    for key, value in VIDEO_ID.items():
        match = setting(data, key)
        if not match or match[1] != value:
            return False
    msaa = setting(data, b"setting.msaa_samples")
    if not msaa or msaa[1] not in (b"2", b"4", b"8"):
        return False

    backup = path.with_name(path.name + BACKUP_SUFFIX)
    try:
        # Preserve the original inode once. The new file is installed using
        # rename, so other processes never read a truncated configuration.
        os.link(path, backup, follow_symlinks=False)
    except FileExistsError:
        pass
    changed = data[:msaa.start(1)] + b"0" + data[msaa.end(1):]
    with NamedTemporaryFile(dir=path.parent, prefix=".macws-cs2-", delete=False) as temp:
        replacement = Path(temp.name)
        try:
            os.fchmod(temp.fileno(), stat.S_IMODE(info.st_mode))
            temp.write(changed)
            temp.close()
            os.replace(replacement, path)
        finally:
            replacement.unlink(missing_ok=True)
    return True


def main():
    if len(sys.argv) != 2 or os.geteuid() != 501:
        return 64
    try:
        userdata = Path(sys.argv[1])
        if not userdata.exists():
            return 0
        changed = sum(
            normalize(account / "730/local/cfg/cs2_video.txt")
            for account in userdata.iterdir()
            if re.fullmatch(r"[1-9][0-9]{0,9}", account.name)
            and not account.is_symlink() and account.is_dir()
        )
        print(f"MacPad CS2: MSAA disabled in {changed} matching video profiles")
    except (OSError, ValueError) as error:
        print(f"MacPad CS2: video profile preflight failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
