"""Summarize a short oslog, log show --style compact or hostd excerpt for one PID.

    python3 -I -B misc/macws_app_runtime.py --pid 123 < launch.log

Add --services-from MATRIX_JSON with up to one app from macws_app_matrix.py
--services and/or explicit --framework queries. Matches are zero-based
positions in that file, grouped by exact XPC identifier. Ambiguity counts
lines matching more than one distinct bundle path. No paths or names are
printed. The caller must pair the matrix with the correct process lifetime.

Supply trusted records from a single process lifetime. Counts refer to log
lines, including retries. The kernel and launchd can report the same event.
The "services" field refers to kernel XPC denials. Separate "launchd" groups
describe the requestor's lookup errors when present. Do not add the counts.
Neither presence nor absence of a line proves usable UI.
"""
import argparse
from collections import Counter
import json
import os
import re
import select
import stat
import sys
import time

MAX_BYTES = 4 << 20
MAX_LINES = 20000
MAX_LINE = 4096
MAX_SECONDS = 10
MAX_MATRIX_BYTES = 2 << 20
ANSI = re.compile(rb"\x1b\[[0-9;]{0,40}m")


def rules(pid):
    # Match the whole record, including the log producer. A PID in a user
    # message or a WebKit child's [PID=0] field never identifies the sender.
    log = r"<[A-Za-z]+> {1,8}\d\d:\d\d:\d\d {1,8}"
    compact = (r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3} ")
    kernel = (rf"(?:{log}kernel_task\[0\]: |"
              rf"{compact}E  kernel\[0:[0-9a-f]{{1,16}}\] \(Sandbox\) )")
    # On the device, launchd reports both the pid domain and the requestor.
    # Only attribute identical pairs. Its short process name can differ from
    # the kernel's spelling. A bare numeric error in client output is not
    # evidence of a policy denial.
    launchd = (compact + r"Df launchd\[1:[0-9a-f]{1,16}\] "
               rf"\[pid/{pid} \[(?P<client>[^\[\]:]{{1,63}})\]:\] ")
    lookup = r" lookup: name = (?P<service>[A-Za-z0-9.-]{1,255}), "
    requestor = rf"requestor = (?P=client)\[{pid}\], error = "
    instance = (r"instance = [0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}, "
                r"flags = 0x20, ")
    sandbox = (kernel + r"Sandbox: hook\.\.execve\(\) killing [^\[\]:]+"
               rf"\[pid={pid}, uid=[0-9]+\]: ")
    caller = log + rf"[^\[\]:]+\[{pid}\]: "
    web = caller + r"0x[0-9a-fA-F]+ - \[PID=0\] WebProcessProxy::"
    host = r"[0-9]{10}\.[0-9]{3} "
    doc = (host + r"open-documents app=/[^\r\n]+\.(?i:app)(?:/Contents/MacOS/[^/\r\n]+)? "
           rf"pid={pid} " + r"nonce=(?!0{16} )[0-9a-f]{16} count=(?:[1-9][0-9]?|1[01][0-9]|12[0-8]) result=")
    ext = host + rf"system-settings extension owner={pid} result="
    denied = kernel + rf"System Policy: (?:[^\[\]():]|\([A-Za-z -]+\))+\({pid}\) deny\(1\) "
    expressions = {
        # The PID belongs to the requesting client. Do not assign a system
        # daemon's nearby error or a target executable's exit to that client.
        "launchservices-open-failed": caller +
            r"LAUNCH: Launch failure with -10810/kLSUnknownErr <FSNode 0x[0-9a-fA-F]+> "
            r"\{ isDir = y, path = '/[^\r\n]+\.(?i:app)' \}",
        "launchservices-missing-attribute": caller +
            r"Launch Services, forced to convert an NSError to an OSStatus, came up with "
            r"kLSUnknownError for Error Domain=RBSAssertionErrorDomain Code=2 "
            r'"Could not find attribute name in domain plist" '
            r"UserInfo=\{NSLocalizedFailureReason=Could not find attribute name in domain plist\}",
        "xpc-lookup-denied": denied + r"mach-lookup (?P<service>[\w.-]+) \(xpc\)",
        "launchd-lookup-denied-159": (launchd + "denied" + lookup + instance +
                                      requestor + "159: Sandbox restriction"),
        "launchd-lookup-failed-3": (launchd + "failed" + lookup + requestor +
                                    "3: No such process"),
        "dynamic-code-denied": denied + "dynamic-code-generation",
        "exec-path-failed": sandbox + r"\(err=2\) failed to set executable path",
        "exec-policy-failed": sandbox + r"\(err=1\) failed to apply exec policy",
        # This is the initial waiter's observation. There is no PID in the
        # AMFI text for a rejected path. Never infer a CT decision from 9/1.
        "exec-load-failed": host + rf"launch-app early-exit pid={pid} status=9 namespace=9 "
                                   r"code=1 flags=0x40 stage=(?:document|window)",
        "web-process-launch-failed": web + r"didFinishLaunching: Invalid connection "
                                     r"identifier \(web process failed to launch\)",
        "web-process-termination-or-launch-failure": web +
            r"processDidTerminateOrFailedToLaunch: reason=Crash",
        "window-reported": host + rf"launch-app window-ready id=[\w.-]+ pid={pid} path=DisplayStream",
        "document-accepted": doc + "appkit-accepted",
        "document-declined": doc + "appkit-declined",
        "document-ack-invalid": doc + "ack-invalid",
        "document-owner-changed": doc + "owner-changed",
        "document-ack-timeout": doc + "ack-timeout",
        "extension-observed": ext + r"process-observed pid=[1-9][0-9]* executable=/.+ content=unverified",
        "extension-missing": ext + "missing-process",
        # These describe only the macOS client checks, never a browser's UI.
        "probe-loopback-reply": rf"loopback-check pid={pid} phase=reply self={pid} code=0 cocoa=0",
        "probe-service-reply": rf"service-check pid={pid} phase=reply worker=(?P<worker>[1-9][0-9]{{0,9}})"
                               r" code=0 cocoa=0",
        "probe-service-invalid": rf"service-check pid={pid} phase=error worker=0 code=4099 cocoa=1",
        "probe-service-lookup": rf"service-lookup pid={pid} error=(?P<number>[1-9][0-9]{{0,4}}|unknown)",
        "probe-loopback-invalid": rf"loopback-check pid={pid} phase=error self=0 code=4099 cocoa=1",
        "html-import-invalid": rf"html-import pid={pid} cocoa=1 code=4099 depth=[0-2] "
                               r"service=(?:unknown|com\.apple\.[a-zA-Z0-9_.-]{1,118})",
        "web-app": rf"web-app pid={pid} uid=[1-9][0-9]{{0,9}} "
                   r"identity=(?P<identity>matched|standalone|unverified|mismatch) "
                   r"launched=1 attached=(?P<attached>[01])",
        "foundation-content-matched": rf"network-check pid={pid} phase=content-matched "
                                      r"status=200 bytes=(?P<size>[1-9][0-9]{0,4}) timeout=0 code=0",
        "foundation-check-failed": rf"network-check pid={pid} phase=(?:network-error|content-mismatch|"
                                   r"credentials-refused|redirect-refused|too-large|unexpected-response|timeout) "
                                   r"status=(?:0|[1-5][0-9]{2}) bytes=[0-9]{1,5} timeout=[01] code=-?[0-9]{1,10}",
    }
    for name in ("service", "loopback", "html"):
        expressions[f"probe-{name}-app"] = (
            rf"{name}-app pid={pid} uid=[1-9][0-9]{{0,9}} "
            r"identity=(?P<identity>matched|standalone|unverified|mismatch) launched=1 attached=0")
    for source in ("local", "https"):
        prefix = rf"web-check pid={pid} source={source} phase="
        expressions[f"webkit-{source}-rendered"] = prefix + "content-rendered timeout=0 code=0"
        expressions[f"webkit-{source}-terminated"] = prefix + "process-terminated timeout=0 code=0"
        expressions[f"webkit-{source}-failed"] = prefix + (
            r"(?:(?:no-navigation|provisional-error|navigation-error|unexpected-url|redirect|"
            r"unexpected-response|unexpected-document|dom-error|snapshot-error) timeout=0|"
            r"(?:request|provisional|response|commit|document|snapshot) timeout=1) code=-?[0-9]{1,10}")
        expressions[f"webkit-{source}-progress"] = (
            rf"web-progress pid={pid} source={source} last="
            r"(?P<last>request|provisional|response|commit|document|snapshot) status=(?:0|[1-5][0-9]{2})")
    return [(key, re.compile(pattern).fullmatch) for key, pattern in expressions.items()]


def read_clip(fd):
    deadline = time.monotonic() + MAX_SECONDS
    data = bytearray()
    while len(data) <= MAX_BYTES:
        left = deadline - time.monotonic()
        if left <= 0 or not select.select([fd], [], [], left)[0]:
            break
        block = os.read(fd, min(65536, MAX_BYTES + 1 - len(data)))
        if not block:
            return data, False
        data.extend(block)
    # Never match a prefix cut off at a byte or time limit.
    return data[:data.rfind(b"\n", 0, MAX_BYTES) + 1], True


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate key")
    return fields


def _invalid_number(value):
    raise ValueError("invalid number")


def _integer(value):
    # Python 3.9 on the guest has no default decimal conversion limit.
    if len(value) > 20:
        raise ValueError("oversized integer")
    return int(value)


def read_services(path):
    """Read a bounded regular file. No matrix-supplied path is ever opened."""
    before = os.lstat(path)
    if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= MAX_MATRIX_BYTES:
        raise ValueError("invalid matrix file")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        current = os.fstat(fd)
        if not stat.S_ISREG(current.st_mode) or not os.path.samestat(before, current):
            raise ValueError("changed matrix file")
        data = stream.read(MAX_MATRIX_BYTES + 1)
        if len(data) != before.st_size:
            raise ValueError("changed matrix size")
    matrix = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_fields,
                        parse_int=_integer,
                        parse_constant=_invalid_number, parse_float=_invalid_number)
    if (not isinstance(matrix, dict) or matrix.get("scope") != "static-only" or
            not isinstance(matrix.get("apps"), list) or len(matrix["apps"]) > 1):
        raise ValueError("expected at most one application")
    apps = matrix["apps"]
    frameworks = matrix.get("frameworks", [])
    if (not isinstance(frameworks, list) or not 1 <= len(apps) + len(frameworks) <= 16 or
            (apps and (not isinstance(apps[0], dict) or apps[0].get("acceptance") != "untested"))):
        raise ValueError("invalid matrix")
    index = {}
    truncated = False
    groups = [(dict(app=0), apps[0].get("services"))] if apps else []
    groups.extend((dict(framework=i), group) for i, group in enumerate(frameworks))
    for source, group in groups:
        if (not isinstance(group, dict) or type(group.get("truncated")) is not bool or
                not isinstance(group.get("records"), list) or len(group["records"]) > 32):
            raise ValueError("invalid service inventory")
        truncated |= group["truncated"]
        for j, row in enumerate(group["records"]):
            if not isinstance(row, dict):
                raise ValueError("invalid service row")
            name, bundle = row.get("identifier"), row.get("path")
            if name is None or row.get("packageType") != "XPC!":
                continue
            if (not isinstance(name, str) or not 0 < len(name) <= 255 or
                    not re.fullmatch(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*", name) or
                    not isinstance(bundle, str) or not bundle.startswith("/") or
                    len(bundle) > 4096 or not bundle.isprintable() or
                    not bundle.lower().endswith((".xpc", ".appex")) or
                    any(part in ("", ".", "..") for part in bundle[1:].split("/"))):
                raise ValueError("invalid service identity")
            position = dict(source, record=j)
            index.setdefault(name, []).append((bundle, position))
    return index, truncated


def _correlate(inventory, denials):
    index, truncated = inventory
    matches = []
    unmatched = ambiguous = 0
    for name, count in denials.items():
        candidates = index.get(name)
        if not candidates:
            unmatched += count
            continue
        if len({path for path, _ in candidates}) > 1:
            ambiguous += count
        matches.append(dict(count=count, positions=[pos for _, pos in candidates]))
    return dict(matches=matches, unmatched=unmatched, ambiguous=ambiguous, truncated=truncated)


def summarize(pid, data, truncated=False, *, services=None):
    patterns = rules(pid)
    counts = Counter()
    denials = Counter()
    lookups = {}
    lines = data.split(b"\n", MAX_LINES)
    if len(lines) > MAX_LINES and lines[-1]:
        truncated = True
    for line in lines[:MAX_LINES]:
        if len(line) > MAX_LINE:
            truncated = True
            continue
        record = ANSI.sub(b"", line).rstrip(b"\r").decode(errors="replace")
        if not record.isprintable() or record.count(" pid=") > 1:
            continue
        for label, matches in patterns:
            match = matches(record)
            if match:
                if label == "foundation-content-matched" and int(match["size"]) > 65536:
                    break
                if label == "probe-service-reply":
                    worker = int(match["worker"])
                    if worker == pid or not 1 < worker <= 2147483647:
                        break
                if label == "web-app":
                    mode = "window" if match["attached"] == "1" else "appkit"
                    label = f"web-app-{match['identity']}-{mode}"
                elif label.endswith("-app"):
                    label = f"{label}-{match['identity']}"
                elif label == "probe-service-lookup":
                    # Keep the number as evidence only. This record has
                    # no framework name and cannot identify a policy denial.
                    label = f"{label}-{match['number']}"
                if label.endswith("-progress"):
                    label = label + "-" + match["last"]
                counts[label] += 1
                if services is not None and label == "xpc-lookup-denied":
                    denials[match["service"]] += 1
                elif services is not None and label.startswith("launchd-lookup-"):
                    lookups.setdefault(label, Counter())[match["service"]] += 1
                break
    result = dict(acceptance="untested", counts=counts, truncated=truncated)
    if services is not None:
        result["services"] = _correlate(services, denials)
        if lookups:
            result["launchd"] = {key: _correlate(services, values)
                                 for key, values in lookups.items()}
    return result


class Parser(argparse.ArgumentParser):
    def error(self, message):
        super().error("expected one --pid with a positive process identifier")


if __name__ == "__main__":
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--pid", required=True, action="append")
    parser.add_argument("--services-from", action="append", metavar="MATRIX_JSON")
    args = parser.parse_args()
    if (len(args.pid) != 1 or not re.fullmatch(r"[1-9][0-9]{0,9}", args.pid[0])
            or not 1 < int(args.pid[0]) <= 2147483647):
        parser.error("invalid pid")
    services = None
    if args.services_from:
        try:
            path, = args.services_from
            services = read_services(path)
        except (OSError, ValueError, RecursionError):
            parser.exit(2, "expected a bounded --services-from matrix with at most one app\n")
    print(json.dumps(summarize(int(args.pid[0]), *read_clip(sys.stdin.fileno()), services=services)))
