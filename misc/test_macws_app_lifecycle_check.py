"""Run the lifecycle CLI against disposable device-tool stand-ins."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "misc/macws_app_lifecycle_check.py"
MODULES = ROOT / "layout/usr/macOS/bin"
APP = "/Users/mobile/Applications/Private 编 辑.app"
DOC = "/Users/Shared/MacWS Imports/Private file.txt"
BATCH = "/Users/Shared/MacWS Imports/6117A448-B351-4750-B080-2C4BA3487215/Private file.txt"
THERMAL = "thermal-state=nominal raw=0 low-power=no effective-temp-centic=2810"
STATUS = ("ok=yes launched-pid=0 message=Private\n"
          "protocol=12 rootfs=yes windowserver=yes busy=no phase=Private\navailability")
REPLY = "ok=yes launched-pid=4321 message=Private"


class LifecycleCheck(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "macws_apps").symlink_to(MODULES / "macws_apps", target_is_directory=True)
        for tool in ("macwsthermal", "macws_control_probe"):
            path = self.root / tool
            path.write_text(f"#!{sys.executable}\n" + r"""
import json, os, sys, time
from pathlib import Path
calls = Path("calls")
index = len(calls.read_text().splitlines()) if calls.exists() else 0
with calls.open("a") as out:
    print(json.dumps([Path(sys.argv[0]).name] + sys.argv[1:]), file=out)
print("Private " + str(sys.argv), file=sys.stderr)
reply = json.loads(Path("replies").read_text())[index]
if reply == "hang":
    time.sleep(20)
print(reply)
sys.exit(int(reply == "Private error"))
""")
            path.chmod(0o700)

    def invoke(self, *args, replies=(), code=0):
        (self.root / "replies").write_text(json.dumps(replies))
        log = self.root / "calls"
        log.unlink(missing_ok=True)
        wrapper = r"""
import sys, subprocess
sys.path[:0] = sys.argv[1:3]
import macws_app_lifecycle_check as cli
cli.BIN = sys.argv[3]
native = subprocess.run
def bounded(*args, **kwargs):
    assert 0 < kwargs["timeout"] <= 90
    kwargs["timeout"] = min(kwargs["timeout"], 1)
    return native(*args, **kwargs)
cli.subprocess.run = bounded
sys.exit(cli.main(sys.argv[4:]))
"""
        result = subprocess.run([sys.executable, "-I", "-B", "-c", wrapper,
                                 CLI.parent, MODULES, self.root, *args],
                                cwd=self.root, capture_output=True, timeout=10)
        self.assertNotIn(b"Private", result.stdout + result.stderr)
        self.assertEqual(result.returncode, code, result.stderr)
        calls = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
        self.assertEqual(len(calls), len(replies))
        if code == 2:
            return
        report = json.loads(result.stdout)
        self.assertEqual(report["pixel_check"], "pending")
        return report, calls

    def test_requires_explicit_run_and_exact_paths(self):
        report, _ = self.invoke("--app", APP, "--document", DOC)
        self.assertEqual(report["result"], "not-run")
        for args in (("--app", APP, "--ru"), ("--app", APP, "--app", APP),
                     ("--app", APP, APP), ("--app", APP, "--document", DOC, "--document", DOC),
                     ("--app", "/Applications/../Private.app"), ("--app", APP + "/Contents"),
                     ("--app", APP, "--document", "/tmp/Private.txt"),
                     ("--app", APP, "--document", BATCH.replace("6117A448", "wrong")),
                     ("--app", APP, "--document", BATCH + "/another"),
                     ("--app", APP, "--document", DOC + "/../another")):
            with self.subTest(args=args):
                self.invoke("--run", *args, code=2)

    def test_probe_order_pid_and_protocol(self):
        version = (ROOT / "include/macws_control_protocol.h").read_text()
        self.assertIn("#define MACWS_CONTROL_VERSION 12u", version)
        for args, operation in (([], ["launch-path", APP]),
                                (["--document", BATCH], ["open-documents", APP, BATCH]),
                                (["--document", DOC], ["open-documents", APP, DOC])):
            report, calls = self.invoke("--run", "--app", APP, *args,
                                        replies=[THERMAL, STATUS, REPLY] * 2)
            self.assertEqual(calls, [["macwsthermal"], ["macws_control_probe", "status"],
                                     ["macws_control_probe", *operation]] * 2)
            self.assertEqual(report["result"], "same-pid")
            for key in ("first", "repeat"):
                self.assertEqual(report[key]["pid"], 4321)
                self.assertEqual(report[key]["protocol"], 12)
                self.assertGreaterEqual(report[key]["seconds"], 0)

    def test_failure_always_stops_before_next_request(self):
        for index, reply in ((0, "thermal-state=fair raw=1"), (0, "unknown"),
                             (1, STATUS.replace("busy=no", "busy=yes")),
                             (2, REPLY.replace("yes", "no")), (2, REPLY + "\n" + REPLY),
                             (2, REPLY.replace("4321", "1")), (2, "hang"),
                             (3, "thermal-state=critical raw=3"),
                             (4, STATUS.replace("protocol=12", "protocol=13")),
                             (5, "Private error"), (5, REPLY.replace("4321", "4322"))):
            with self.subTest(index=index, reply=reply):
                sequence = [THERMAL, STATUS, REPLY] * 2
                report, _ = self.invoke("--run", "--app", APP, "--document", DOC,
                                        replies=sequence[:index] + [reply], code=1)
                self.assertEqual(report["result"], "stopped")
                if reply == "hang":
                    self.assertEqual(report["reason"], "timeout")


if __name__ == "__main__":
    unittest.main()
