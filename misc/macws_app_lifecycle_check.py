"""Check one app through the installed macPad service on a running iPad.

    python3 -I -B misc/macws_app_lifecycle_check.py --app '/Applications/Example.app' --run

Add --document '/Users/Shared/MacWS Imports/sample.txt' to request that file
twice. Without --run only the arguments are validated. The app stays open.
Review its visible content and interaction separately. The first request can
already be warm. Timings cover control replies, not first visible pixels.
"""
import argparse
import json
import re
import subprocess
import sys
import time

BIN = "/var/jb/usr/macOS/bin"
PROTOCOL = 12  # MACWS_CONTROL_VERSION in include/macws_control_protocol.h
IMPORTS = "/Users/Shared/MacWS Imports"


class CheckFailed(Exception):
    """Only fixed diagnostic codes may leave the probe boundary."""


class PrivateParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse normally echoes unrecognized arguments, including paths.
        super().error("expected one --app, optional --document and optional --run")


def arguments(argv):
    parser = PrivateParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--app", required=True, action="append", metavar="APP")
    parser.add_argument("--document", action="append", metavar="FILE")
    parser.add_argument("--run", action="store_true", help="send two requests to hostd")
    args = parser.parse_args(argv)
    if len(args.app) != 1 or len(args.document or []) > 1:
        parser.error("duplicate argument")
    sys.path.insert(0, BIN)
    try:
        from macws_apps.inspection import valid_path
    except ImportError:
        parser.exit(2, "Current installed macPad app modules are required.\n")
    finally:
        sys.path.pop(0)
    if not valid_path(args.app[0], matrix=True):
        parser.error("invalid app")
    command = ["launch-path", args.app[0]]
    if args.document:
        parent, _, name = args.document[0].rpartition("/")
        base, _, batch = parent.rpartition("/")
        provider = base == IMPORTS and re.fullmatch(
            r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", batch, re.I)
        if ((parent != IMPORTS and not provider) or not name or name.startswith(".") or
                not name.isprintable() or "\\" in name or len(name.encode()) > 255):
            parser.error("invalid imported file")
        command = ["open-documents", args.app[0], args.document[0]]
    return command, args.run


def probe(name, *args, timeout=8):
    # Messages and errors can contain filenames. Never forward them, including
    # the command line embedded in subprocess exceptions.
    try:
        result = subprocess.run([BIN + "/" + name, *args], stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise CheckFailed("timeout") from None
    except OSError:
        raise CheckFailed("probe-unavailable") from None
    if result.returncode:
        raise CheckFailed("probe-failed")
    return result.stdout.splitlines()


def check(report, command):
    for step in ("first", "repeat"):
        report["stage"] = step + "-thermal"
        lines = probe("macwsthermal")
        if len(lines) != 1 or not lines[0].startswith(b"thermal-state=nominal raw=0 "):
            raise CheckFailed("nominal-thermal-state-required")
        report["stage"] = step + "-status"
        lines = probe("macws_control_probe", "status")
        # Only status includes the service protocol. Never parse a free-form
        # message as a protocol field or use the active PID from status.
        if (len(lines) < 2 or not lines[0].startswith(b"ok=yes launched-pid=0 message=")
                or not lines[1].startswith(f"protocol={PROTOCOL} ".encode())):
            raise CheckFailed("invalid-status-or-protocol")
        if not lines[1].startswith(f"protocol={PROTOCOL} rootfs=yes windowserver=yes busy=no ".encode()):
            raise CheckFailed("workspace-not-ready")
        report["stage"] = step + "-request"
        start = time.monotonic()
        reply = probe("macws_control_probe", *command, timeout=90)
        elapsed = round(time.monotonic() - start, 3)
        match = re.fullmatch(rb"ok=yes launched-pid=([1-9][0-9]{0,9}) message=.*", reply[0]) \
            if len(reply) == 1 else None
        if not match or not 1 < int(match[1]) <= 2147483647:
            raise CheckFailed("invalid-launch-reply")
        pid = int(match[1])
        report[step] = dict(protocol=PROTOCOL, pid=pid, seconds=elapsed)
        if pid != report["first"]["pid"]:
            raise CheckFailed("pid-changed")
    report.update(stage="complete", result="same-pid")


def main(argv=None):
    command, run = arguments(argv)
    report = dict(operation=command[0], pixel_check="pending", result="not-run")
    if run:
        try:
            check(report, command)
        except CheckFailed as error:
            report.update(result="stopped", reason=str(error))
    print(json.dumps(report, separators=(",", ":")))
    return int(report["result"] == "stopped")


if __name__ == "__main__":
    sys.exit(main())
