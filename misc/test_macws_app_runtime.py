"""Replay redacted hostd and oslog lines. No device or privileged access."""
import json
import subprocess
import sys
import unittest
from unittest import mock

import macws_app_runtime as runtime

KERNEL = "<Error>  04:17:03 kernel_task[0]: "
DENIED = KERNEL + "System Policy: Safari(54723) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)"
APP = "<Error>  04:17:03 Safari[54723]: 0x122008ec0 - [PID=0] WebProcessProxy::"
FAILED = APP + "didFinishLaunching: Invalid connection identifier (web process failed to launch)"
CRASH = APP + "processDidTerminateOrFailedToLaunch: reason=Crash"
EXEC = ("<Error>  04:13:58 kernel_task[0]: Sandbox: hook..execve() killing "
        "com.apple.systempreferences.GeneralSettings[pid=54596, uid=501]: "
        "(err=2) failed to set executable path")
WINDOW = "1797277855.055 launch-app window-ready id=custom-path pid=50080 path=DisplayStream"
DOC = ("1797276355.187 open-documents app=/Applications/Visual Studio Code.app "
       "pid=42183 nonce=84c4d50578de9639 count=1 result=appkit-accepted")
EXT = ("1797279200.870 system-settings extension owner=54466 result=process-observed "
       "pid=54482 executable=/private/Example content=unverified")


class RuntimeEvidence(unittest.TestCase):
    def invoke(self, *args, clip="", code=0):
        result = subprocess.run([sys.executable, "-I", "-B", runtime.__file__, *args],
                                input=clip, capture_output=True, text=True, timeout=3)
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertNotIn("Private", result.stdout + result.stderr)
        if code == 0:
            return json.loads(result.stdout)

    def test_color_retries_and_redaction(self):
        color = DENIED.replace("kernel_task[0]", "\033[1;36mkernel_task\033[1;37m[0]\033[0m")
        result = self.invoke("--pid", "54723", clip="\r\r\n".join([
            color, FAILED, CRASH, DENIED.replace("WebContent", "Networking"), EXEC, WINDOW,
            DENIED.replace("Safari", "Private App"), FAILED.replace("Safari", "Private App")]))
        self.assertEqual(result, dict(acceptance="untested", truncated=False, counts={
            "xpc-lookup-denied": 3, "web-process-launch-failed": 2,
            "web-process-termination-or-launch-failure": 1}))

    def test_pid_sources_and_phases(self):
        clip = "\n".join([DENIED, FAILED, CRASH, EXEC, WINDOW, DOC, EXT,
                          DOC.replace("appkit-accepted", "ack-timeout"),
                          EXEC.replace("err=2", "err=1").replace(
                              "set executable path", "apply exec policy")]).encode()
        for pid, expected in [(54596, {"exec-policy-failed": 1, "exec-path-failed": 1}),
                              (42183, {"document-accepted": 1, "document-ack-timeout": 1}),
                              (50080, {"window-reported": 1}), (54466, {"extension-observed": 1}),
                              (54482, {}), (5472, {})]:
            self.assertEqual(runtime.summarize(pid, clip)["counts"], expected)

    def test_reject_misleading_records_and_arguments(self):
        forged = ["unrelated " + DENIED, DENIED.replace("kernel_task[0]", "App[54723]"),
                  DENIED.replace("Safari", "Private App(8821)"),
                  DENIED.replace("54723", "547230"), FAILED.replace("54723", "5472"),
                  FAILED.replace("[PID=0]", "[PID=54723]"), WINDOW + " pid=54723",
                  DOC.replace("Code", "Code pid=444").replace("42183", "54723"),
                  "<Error>  04:17:03 Alias[5]: " + FAILED, "note " + EXEC]
        self.assertFalse(runtime.summarize(54723, "\n".join(forged).encode())["counts"])
        for args in ([], ["--pid", "1"], ["--pid", "Private"], ["--pid", "2147483648"],
                     ["--pid", "2", "--pid", "3"]):
            self.invoke(*args, code=2)

    def test_limits_do_not_count_partial_records(self):
        with mock.patch.object(runtime, "MAX_LINES", 1):
            result = runtime.summarize(54723, ("\n" + FAILED).encode())
            self.assertTrue(result["truncated"])
            self.assertFalse(result["counts"])
        with mock.patch.object(runtime, "MAX_BYTES", len(FAILED)), \
                mock.patch.object(runtime.select, "select", return_value=([0], [], [])), \
                mock.patch.object(runtime.os, "read", return_value=(FAILED + "X").encode()):
            self.assertEqual(runtime.read_clip(0), (b"", True))
        with mock.patch.object(runtime.select, "select", return_value=([], [], [])):
            self.assertEqual(runtime.read_clip(0), (b"", True))


if __name__ == "__main__":
    unittest.main()
