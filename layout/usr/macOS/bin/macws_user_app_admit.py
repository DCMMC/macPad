"""Ask autosignd to admit every Mach-O in a newly installed application.

The Control Center importer runs as UID 501 and cannot write Dopamine's
trustcache. After publication it sends the bundle path to the iOS-side
daemon, which re-signs untrusted vendor images and registers the resulting
CDHashes. Unit tests on a Mac have no daemon; those runs skip admission.
"""
from __future__ import annotations

import os
import socket
import sys

SOCKETS = ("/tmp/autosignd.sock", "/var/mnt/rootfs/tmp/autosignd.sock")
TIMEOUT = 180


def daemon_socket():
    for path in SOCKETS:
        if os.path.exists(path):
            return path
    return None


def admit(path, timeout=TIMEOUT):
    if not isinstance(path, str) or not path.startswith("/") or "\n" in path:
        raise ValueError("admission path must be a chroot-absolute bundle")
    sock_path = daemon_socket()
    if sock_path is None:
        return False
    request = ("BUNDLE " + path + "\n").encode("utf-8")
    client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        client.settimeout(timeout)
        client.connect(sock_path)
        client.sendall(request)
        reply = client.recv(8)
    finally:
        client.close()
    if reply != b"OK\n":
        raise RuntimeError("autosignd rejected bundle admission")
    return True


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: macws_user_app_admit.py /Users/mobile/Applications/App.app")
    try:
        admitted = admit(sys.argv[1])
    except (OSError, RuntimeError, ValueError) as error:
        print("USER-APP-ADMISSION FAILED: " + str(error), file=sys.stderr)
        raise SystemExit(1)
    print("USER-APP-ADMISSION " + ("ok" if admitted else "skipped"), flush=True)
