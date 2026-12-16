"""Native app + embedded XPC acceptance fixture for an Apple silicon Mac.

    python3 misc/macws_xpc_probe.py build /path/to/new-dir
    python3 misc/macws_xpc_probe.py run
    python3 misc/macws_xpc_probe.py build /path/to/new-dir --control /path/to/macwsworkspacectl

The default zip is suitable for a normal install trial. The optional control
uses the project's CLI instead of the GUI and is run with verify-probe-service.
It tests service lookup separately from NSWorkspace launch. No special entitlements or
system registration are required. Manual launches show a small window, write
one private JSON line per event to /private/tmp/macws-xpc-UID-PID.json, and
exit after 45 seconds. The unattended Mac runner creates no windows.
"""
import argparse
import json
import os
from pathlib import Path
import plistlib
import shutil
import stat
import subprocess
import tempfile
import time
import uuid
import zipfile

SOURCES = Path(__file__).resolve().parent / "workspace_probe"
APP = "Workspace Probe"


def compile_tool(source, target, framework="AppKit"):
    subprocess.run(["xcrun", "clang", "-O2", "-arch", "arm64", "-mmacosx-version-min=12.0",
                    "-fobjc-arc", "-Wall", "-Werror", "-framework", framework,
                    SOURCES / (source + ".m"), "-o", target], check=True, timeout=60)


def build(directory, control=None):
    """Create a distinct bundle identity for each trial to avoid LS collisions."""
    directory.mkdir(mode=0o700)
    app_name = APP if control is None else "Workspace Service Check"
    app = directory / f"{app_name}.app"
    service = app / "Contents/XPCServices/ProbeEcho.xpc"
    identifier = "org.macpad.WorkspaceProbe." + uuid.uuid4().hex

    def bundle(base, name, kind, suffix, source, framework, **extra):
        contents = base / "Contents"
        binaries = contents / "MacOS"
        binaries.mkdir(parents=True)
        info = dict(CFBundleIdentifier=identifier + suffix, CFBundlePackageType=kind,
                    CFBundleExecutable=name, CFBundleName=name, CFBundleVersion="1",
                    CFBundleShortVersionString="1.0", LSMinimumSystemVersion="12.0")
        info.update(extra)
        (contents / "Info.plist").write_bytes(plistlib.dumps(info))
        if source is None:
            shutil.copy2(control, binaries / name)
        else:
            compile_tool(source, binaries / name, framework)

    if control is None:
        bundle(app, APP, "APPL", "", "Client", "AppKit", LSUIElement=True)
    else:
        bundle(app, "macwsworkspacectl", "APPL", "", None, None, LSUIElement=True,
               LSMinimumSystemVersion="13.0")
    bundle(service, "ProbeEcho", "XPC!", ".echo", "ProbeEcho", "Foundation",
           XPCService=dict(ServiceType="Application"))
    with zipfile.ZipFile(app.with_suffix(".zip"), "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(app.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(directory))
    return app, identifier


def wait(predicate, label, timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = predicate()
        if result:
            return result
        time.sleep(0.05)
    raise RuntimeError(label + " timeout")


def events(pid):
    path = f"/private/tmp/macws-xpc-{os.getuid()}-{pid}.json"
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return []
    try:
        identity = os.fstat(fd)
        if (identity.st_uid != os.getuid() or identity.st_mode != (stat.S_IFREG | 0o600)
                or identity.st_size > 8192):
            raise RuntimeError("invalid status file")
        raw = os.read(fd, 8192)
    finally:
        os.close(fd)
    try:
        return [json.loads(line) for line in raw.split(b"\n")[:-1]]
    except ValueError:
        raise RuntimeError("invalid status data") from None


def reply(pid, count):
    lines = events(pid)
    if len(lines) < count * 2:
        return None
    if len(lines) != count * 2:
        raise RuntimeError("unexpected request count")
    request, result = lines[-2:]
    for row in (request, result):
        fields = {"uid", "client", "worker", "sequence", "code"}
        if (not isinstance(row, dict) or row.keys() != fields | {"phase"} or
                any(type(row[key]) is not int for key in fields) or
                row["uid"] != os.getuid() or row["client"] != pid or row["sequence"] != count):
            raise RuntimeError("invalid status identity")
    if (request["phase"] != "request" or request["code"] or request["worker"] or
            result["phase"] != "reply" or result["code"] or
            not 1 < result["worker"] <= 2147483647 or result["worker"] == pid):
        raise RuntimeError(f'no valid XPC reply (code {result["code"]})')
    return result


def gone(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def run(directory):
    app, identifier = build(directory)
    launcher = directory / "open-fixture"
    compile_tool("Open", launcher)

    def open_app():
        value = subprocess.check_output([launcher, app, identifier], timeout=10)
        return int(value)

    for generation in range(1, 3):
        pid = open_app()
        workers = set()
        try:
            for count in (1, 2):
                if count == 2 and open_app() != pid:
                    raise RuntimeError("reopen changed client")
                result = wait(lambda: reply(pid, count), "reply")
                workers.add(result["worker"])
                print(json.dumps(dict(generation=generation, **result)), flush=True)
        finally:
            # Let the app exit on its own. A stale status file from a reused
            # PID must never qualify as a completed generation.
            wait(lambda: gone(pid), "client teardown", 14)
            if os.path.lexists(f"/private/tmp/macws-xpc-{os.getuid()}-{pid}.json"):
                raise RuntimeError("client left stale status")
            for worker in workers:
                wait(lambda: gone(worker), "service teardown")
        print(json.dumps(dict(generation=generation, teardown="observed")), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    builder = commands.add_parser("build")
    builder.add_argument("directory", type=Path)
    builder.add_argument("--control", type=Path, metavar="MACWSWORKSPACECTL",
                         help="use an existing project CLI for a direct-launch control")
    commands.add_parser("run")
    args = parser.parse_args()
    if os.getuid() == 0:
        parser.error("run as an ordinary user")
    if args.action == "build":
        app, _ = build(args.directory, args.control)
        print(app.with_suffix(".zip"))
    else:
        with tempfile.TemporaryDirectory() as tmp:
            run(Path(tmp) / "probe")
