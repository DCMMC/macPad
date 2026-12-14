"""Summarize one short, trusted oslog/hostd excerpt for a single PID.

    python3 -I -B misc/macws_app_runtime.py --pid 123 < launch.log

Supply records from a single process lifetime. Counts refer to log lines,
including retries. Neither presence nor absence of a line proves usable UI.
"""
import argparse
from collections import Counter
import json
import os
import re
import select
import sys
import time

MAX_BYTES = 4 << 20
MAX_LINES = 20000
MAX_LINE = 4096
MAX_SECONDS = 10
ANSI = re.compile(rb"\x1b\[[0-9;]{0,40}m")


def rules(pid):
    # Match the whole record, including the log producer. A PID in a user
    # message or a WebKit child's [PID=0] field never identifies the sender.
    log = r"<[A-Za-z]+> {1,8}\d\d:\d\d:\d\d {1,8}"
    kernel = log + r"kernel_task\[0\]: "
    sandbox = (kernel + r"Sandbox: hook\.\.execve\(\) killing [^\[\]:]+"
               rf"\[pid={pid}, uid=[0-9]+\]: ")
    web = (log + rf"[^\[\]:]+\[{pid}\]: 0x[0-9a-fA-F]+ - "
           r"\[PID=0\] WebProcessProxy::")
    host = r"[0-9]{10}\.[0-9]{3} "
    doc = (host + rf"open-documents app=/[^\r\n]+\.app pid={pid} "
           r"nonce=[0-9a-f]{16} count=[1-9][0-9]* result=")
    ext = host + rf"system-settings extension owner={pid} result="
    expressions = {
        "xpc-lookup-denied": kernel + rf"System Policy: (?:[^\[\]():]|\([A-Za-z -]+\))+\({pid}\) "
                             r"deny\(1\) mach-lookup [\w.-]+ \(xpc\)",
        "exec-path-failed": sandbox + r"\(err=2\) failed to set executable path",
        "exec-policy-failed": sandbox + r"\(err=1\) failed to apply exec policy",
        "web-process-launch-failed": web + r"didFinishLaunching: Invalid connection "
                                     r"identifier \(web process failed to launch\)",
        "web-process-termination-or-launch-failure": web +
            r"processDidTerminateOrFailedToLaunch: reason=Crash",
        "window-reported": host + rf"launch-app window-ready id=[\w.-]+ pid={pid} path=DisplayStream",
        "document-accepted": doc + "appkit-accepted",
        "document-ack-timeout": doc + "ack-timeout",
        "extension-observed": ext + r"process-observed pid=[1-9][0-9]* executable=/.+ content=unverified",
        "extension-missing": ext + "missing-process",
    }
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


def summarize(pid, data, truncated=False):
    patterns = rules(pid)
    counts = Counter()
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
            if matches(record):
                counts[label] += 1
                break
    return dict(acceptance="untested", counts=counts, truncated=truncated)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        super().error("expected one --pid with a positive process identifier")


if __name__ == "__main__":
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--pid", required=True, action="append")
    args = parser.parse_args()
    if (len(args.pid) != 1 or not re.fullmatch(r"[1-9][0-9]{0,9}", args.pid[0])
            or not 1 < int(args.pid[0]) <= 2147483647):
        parser.error("invalid pid")
    print(json.dumps(summarize(int(args.pid[0]), *read_clip(sys.stdin.fileno()))))
