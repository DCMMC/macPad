"""Replay redacted hostd and oslog lines. No device or privileged access."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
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
COMPACT_KERNEL = "2026-12-26 01:03:30.815 E  kernel[0:485f6c] (Sandbox) "
COMPACT_LAUNCHD = "2026-12-26 01:03:30.815 Df launchd[1:485f6c] [pid/61097 [Safari]:] "
DENIED_159 = (COMPACT_LAUNCHD + "denied lookup: name = com.apple.WebKit.WebContent, "
              "instance = 9E950C51-A120-496F-937F-3055FE99AAA7, flags = 0x20, "
              "requestor = Safari[61097], error = 159: Sandbox restriction")
MISSING_3 = (COMPACT_LAUNCHD + "failed lookup: name = com.apple.Safari.SandboxBroker, "
             "requestor = Safari[61097], error = 3: No such process")


class RuntimeEvidence(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.matrix = Path(temp.name) / "Private.json"

    def inventory(self, *names, frameworks=(), truncated=False):
        def group(names):
            rows = [dict(packageType="XPC!", identifier=name,
                         path=f"/Applications/Private.app/Contents/XPCServices/{index}.xpc")
                    for index, name in enumerate(names)]
            return dict(records=rows, truncated=truncated)
        content = dict(scope="static-only", apps=[dict(acceptance="untested", services=group(names))],
                       frameworks=[group(group_names) for group_names in frameworks])
        self.matrix.write_text(json.dumps(content))
        return content

    def invoke(self, *args, clip="", code=0):
        result = subprocess.run([sys.executable, "-I", "-B", runtime.__file__, *args],
                                input=clip, capture_output=True, text=True, timeout=3)
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertNotIn("Private", result.stdout + result.stderr)
        if code == 0:
            return json.loads(result.stdout)

    def test_launchservices_counts_only_the_client_and_does_not_assume_a_cause(self):
        caller = "<Error>  02:31:11 Private App[17362]: "
        failure = (caller + "LAUNCH: Launch failure with -10810/kLSUnknownErr <FSNode 0x142f08250> "
                   "{ isDir = y, path = '/Users/mobile/Applications/Private (4200).App' }")
        attribute = (caller + "Launch Services, forced to convert an NSError to an OSStatus, came up "
                     "with kLSUnknownError for Error Domain=RBSAssertionErrorDomain Code=2 "
                     '"Could not find attribute name in domain plist" '
                     "UserInfo={NSLocalizedFailureReason=Could not find attribute name in domain plist}")
        clip = "\n".join([failure, failure.replace("17362", "173620"), "note " + failure,
                          failure.replace("isDir = y", "isDir = n"), failure + " extra",
                          failure.replace(".App'", ".txt'"), attribute.replace("Code=2", "Code=3"),
                          attribute.replace("17362", "17365"), attribute[:-1],
                          "<Error>  02:31:11 runningboardd[1218]: Could not find attribute name "
                          "LaunchRoleUserInteractive in domain plist com.apple.launchservicesd"])
        result = self.invoke("--pid", "17362", clip=clip)
        self.assertEqual(result["counts"], {"launchservices-open-failed": 1})
        self.assertEqual(result["acceptance"], "untested")
        self.assertEqual(self.invoke("--pid", "17365", clip=clip)["counts"],
                         {"launchservices-missing-attribute": 1})

    def test_native_clients_are_separate_from_window_and_browser_acceptance(self):
        local = "web-check pid=56062 source=local phase=process-terminated timeout=0 code=0"
        https = "web-check pid=56084 source=https phase=content-rendered timeout=0 code=0"
        net = "network-check pid=56071 phase=content-matched status=200 bytes=577 timeout=0 code=0"
        clip = "\n".join([
            KERNEL + "System Policy: macwsworkspacectl(56062) deny(1) dynamic-code-generation",
            "web-progress pid=56062 source=local last=request status=0", local, https, net,
            "prefix " + local, local + " extra", local[:-1], local.replace("56062", "560620"),
            net.replace("200", "404"), net.replace("577", "65537"), https.replace("code=0", "code=1"),
        ])
        for pid, expected in [
            (56062, {"webkit-local-terminated": 1, "webkit-local-progress-request": 1,
                     "dynamic-code-denied": 1}),
            (56071, {"foundation-content-matched": 1}), (56084, {"webkit-https-rendered": 1}),
        ]:
            result = runtime.summarize(pid, clip.encode())
            self.assertEqual(result["counts"], expected)
            self.assertEqual(result["acceptance"], "untested")

    def test_loopback_is_not_a_worker_and_an_exec_failure_is_not_a_ct_decision(self):
        clip = "\n".join([
            "loopback-check pid=42 phase=reply self=42 code=0 cocoa=0",
            "loopback-check pid=42 phase=reply self=43 code=0 cocoa=0",
            "service-check pid=42 phase=error worker=0 code=4099 cocoa=1",
            "service-check pid=42 phase=error worker=0 code=4099 cocoa=0",
            "html-import pid=43 cocoa=1 code=4099 depth=0 service=com.apple.private-name",
            "web-app pid=44 uid=501 identity=matched launched=1 attached=1",
            "web-app pid=44 uid=501 identity=matched launched=0 attached=1",
            "1797414521.809 launch-app early-exit pid=45 status=9 namespace=9 code=1 flags=0x40 stage=document",
            KERNEL + "AMFI: '/private': unsuitable CT policy 0x20 for this platform/device, rejecting signature.",
            *(f"service-check pid=46 phase=reply worker={p} code=0 cocoa=0"
              for p in (1, 46, 47, 2147483648)),
        ]).encode()
        for pid, counts in [(42, {"probe-loopback-reply": 1, "probe-service-invalid": 1}),
                            (43, {"html-import-invalid": 1}), (44, {"web-app-matched-window": 1}),
                            (45, {"exec-load-failed": 1}), (46, {"probe-service-reply": 1})]:
            result = runtime.summarize(pid, clip)
            self.assertEqual(result, dict(acceptance="untested", counts=counts, truncated=False))

    def test_appkit_controls_do_not_relabel_lookup_errors_as_denials(self):
        clip = "\n".join([
            "service-app pid=31244 uid=501 identity=matched launched=1 attached=0",
            "service-lookup pid=31244 error=3",
            "service-check pid=31244 phase=error worker=0 code=4099 cocoa=1",
            "service-lookup pid=31244 error=0003",
            "service-lookup pid=31244 error=123456",
            "service-lookup pid=31244 error=3 - Private",
            "service-lookup pid=31223 error=unknown",
            "loopback-app pid=31256 uid=501 identity=matched launched=1 attached=0",
            "html-app pid=31272 uid=501 identity=mismatch launched=1 attached=0",
            "html-app pid=31272 uid=501 identity=matched launched=0 attached=0",
            "html-app pid=31272 uid=501 identity=matched launched=1 attached=1"])
        for pid, counts in [(31244, {"probe-service-app-matched": 1, "probe-service-lookup-3": 1,
                                    "probe-service-invalid": 1}),
                            (31223, {"probe-service-lookup-unknown": 1}),
                            (31256, {"probe-loopback-app-matched": 1}),
                            (31272, {"probe-html-app-mismatch": 1})]:
            self.assertEqual(self.invoke("--pid", str(pid), clip=clip),
                             dict(acceptance="untested", counts=counts, truncated=False))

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

    def test_document_reply_outcomes_are_independent(self):
        declined = DOC.replace("appkit-accepted", "appkit-declined")
        invalid = DOC.replace("appkit-accepted", "ack-invalid")
        changed = DOC.replace("appkit-accepted", "owner-changed")
        records = [
            DOC, declined, invalid, changed, DOC.replace("appkit-accepted", "ack-timeout"),
            declined.replace(".app ", ".App/Contents/MacOS/Editor ").replace("count=1", "count=128"),
            invalid.replace("42183", "421830"), declined + " appkit-accepted",
            declined.replace("count=1", "count=0"), declined.replace("count=1", "count=129"),
            invalid.replace("84c4d50578de9639", "0" * 16), changed.replace(".app", ".apps"),
        ]
        self.assertEqual(runtime.summarize(42183, "\n".join(records).encode()),
                         dict(acceptance="untested", truncated=False, counts={
                             "document-accepted": 1, "document-declined": 2,
                             "document-ack-timeout": 1, "document-ack-invalid": 1,
                             "document-owner-changed": 1}))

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

    def test_match_exact_xpc_identifiers_and_pid_without_disclosing_them(self):
        web, net = "com.apple.WebKit.WebContent", "org.Private.Network"
        self.inventory(web, "org.Private", frameworks=[[], [net]], truncated=True)
        logs = [DENIED, DENIED, DENIED.replace(web, net), DENIED.replace(web, net.lower()),
                DENIED.replace(web, net + ".suffix"), DENIED.replace("54723", "547230"),
                DENIED.replace("kernel_task[0]", "Private[54723]"), "Private " + DENIED, FAILED]
        result = self.invoke("--pid", "54723", "--services-from", self.matrix, clip="\n".join(logs))
        self.assertNotIn("WebKit", json.dumps(result))
        self.assertEqual(result["acceptance"], "untested")
        self.assertFalse(result["truncated"])
        self.assertEqual(result["counts"], {"xpc-lookup-denied": 5, "web-process-launch-failed": 1})
        self.assertEqual(result["services"], dict(matches=[
            dict(count=2, positions=[dict(app=0, record=0)]),
            dict(count=1, positions=[dict(framework=1, record=0)])],
            unmatched=2, ambiguous=0, truncated=True))

    def test_compact_distinguishes_kernel_launchd_and_app_bundle_from_framework(self):
        web, broker = "com.apple.WebKit.WebContent", "com.apple.Safari.SandboxBroker"
        self.inventory(broker, web + ".Safari", frameworks=[[web]])
        denied = DENIED.replace(KERNEL, COMPACT_KERNEL).replace("54723", "61097")
        lines = [denied, DENIED_159, MISSING_3, MISSING_3, MISSING_3.replace(broker, "org.example.other")]
        result = self.invoke("--pid", "61097", "--services-from", self.matrix, clip="\n".join(lines))
        self.assertEqual(result["counts"], {"xpc-lookup-denied": 1, "launchd-lookup-denied-159": 1,
                                             "launchd-lookup-failed-3": 3})
        self.assertEqual(result["services"]["matches"],
                         [dict(count=1, positions=[dict(framework=0, record=0)])])
        self.assertEqual(result["launchd"]["launchd-lookup-denied-159"], result["services"])
        self.assertEqual(result["launchd"]["launchd-lookup-failed-3"],
                         dict(matches=[dict(count=2, positions=[dict(app=0, record=0)])],
                              ambiguous=0, unmatched=1, truncated=False))
        for value in ("Safari", "WebContent", "SandboxBroker", "other", "9E950C51", "61097"):
            self.assertNotIn(value, json.dumps(result))
        self.assertEqual(result["acceptance"], "untested")

    def test_compact_requires_exact_domain_requestor_and_producer(self):
        lines = [MISSING_3.replace("pid/61097", "pid/610970"),
                 MISSING_3.replace("Safari[61097]", "Safari[6109]"),
                 MISSING_3.replace("Safari[61097]", "Editor[61097]"),
                 MISSING_3.replace("launchd[1:", "launchd[11:"),
                 MISSING_3.replace("3: No such process", "159: Sandbox restriction"),
                 MISSING_3.replace("failed lookup", "denied lookup"),
                 DENIED_159.replace("flags = 0x20", "flags = 0x0"),
                 DENIED_159.replace("9E950C51", "invalid"),
                 DENIED_159.replace("pid/61097", "gui/61097"),
                 DENIED_159.replace("launchd[1:", "Client[1:"),
                 DENIED_159 + " extra", "echo " + MISSING_3]
        self.assertEqual(runtime.summarize(61097, "\n".join(lines).encode())["counts"], {})
        original = COMPACT_KERNEL + EXEC.split("kernel_task[0]: ", 1)[1]
        derived = [original, original.replace("kernel[0:", "kernel[8:"),
                   original.replace("(Sandbox)", "(Other)"), original.replace("54596", "545960")]
        self.assertEqual(runtime.summarize(54596, "\n".join(derived).encode())["counts"],
                         {"exec-path-failed": 1})

    def test_ambiguity_counts_lines_and_distinguishes_repeated_physical_paths(self):
        web = "com.apple.WebKit.WebContent"
        data = self.inventory(web, frameworks=[[web], [web]])
        args = ("--pid", "54723", "--services-from", self.matrix)
        logs = "\n".join([DENIED] * 3)
        repeated = self.invoke(*args, clip=logs)["services"]
        self.assertEqual(repeated["ambiguous"], 0)
        self.assertEqual(len(repeated["matches"][0]["positions"]), 3)
        row = data["frameworks"][1]["records"][0]
        row["path"] = "/System/Library/PrivateFrameworks/Private.framework/Versions/A/XPCServices/A.xpc"
        row["reason"] = "missing-file"  # Declared identity, no evidence of execution.
        self.matrix.write_text(json.dumps(data))
        distinct = self.invoke(*args, clip=logs)["services"]
        self.assertEqual(distinct, dict(repeated, ambiguous=3))
        row["packageType"] = None
        data["apps"][0]["services"]["records"][0]["identifier"] = None
        self.matrix.write_text(json.dumps(data))
        match = self.invoke(*args, clip=logs)["services"]["matches"][0]
        self.assertEqual(match, dict(count=3, positions=[dict(framework=0, record=0)]))

    def test_standalone_framework_query_needs_no_invented_app_owner(self):
        data = self.inventory(frameworks=[[], ["com.apple.WebKit.WebContent"]])
        data["apps"] = []
        self.matrix.write_text(json.dumps(data))
        result = self.invoke("--pid", "54723", "--services-from", self.matrix, clip=DENIED)
        self.assertEqual(result["services"]["matches"], [
            dict(count=1, positions=[dict(framework=1, record=0)])])

    def test_reject_invalid_or_oversized_matrix_without_path_or_traceback(self):
        data = self.inventory("org.Private")
        app, = data["apps"]
        group = app["services"]
        row, = group["records"]
        args = ("--pid", "54723", "--services-from", self.matrix)
        for value in [None, {}, dict(data, apps=[]), dict(data, apps=[app, app]),
                      dict(data, apps=[dict(acceptance="untested")]),
                      dict(data, frameworks=[group] * 16),
                      dict(data, frameworks=[dict(group, records=[row] * 33)]),
                      dict(data, frameworks=[dict(group, truncated=0)]),
                      dict(data, frameworks=[dict(group, records=[None])]),
                      dict(data, frameworks=[dict(group, records=[dict(row, identifier=[])])]),
                      dict(data, frameworks=[dict(group, records=[dict(row, path="/../a.xpc")])])]:
            self.matrix.write_text(json.dumps(value))
            self.invoke(*args, code=2)
        for payload in [b"Private", b"\xff", b"[" * 2000, b"1" * 100000,
                        b'{"extra":NaN}', b'{"scope":"Private",' + json.dumps(data).encode()[1:]]:
            self.matrix.write_bytes(payload)
            self.invoke(*args, code=2)
        self.inventory("org.Private")
        self.invoke(*args, "--services-from", self.matrix, code=2)
        with self.matrix.open("r+b") as stream:
            stream.truncate(runtime.MAX_MATRIX_BYTES + 1)
        self.invoke(*args, code=2)

    def test_special_files_never_opened(self):
        self.inventory("org.Private")
        link = self.matrix.with_name("Private.link")
        link.symlink_to(self.matrix)
        fifo = self.matrix.with_name("Private.pipe")
        os.mkfifo(fifo)
        for item in (link, fifo, self.matrix.parent, Path(os.devnull)):
            with mock.patch.object(runtime.os, "open", side_effect=AssertionError):
                with self.assertRaises(ValueError):
                    runtime.read_services(item)
            self.invoke("--pid", "54723", "--services-from", item, code=2)


if __name__ == "__main__":
    unittest.main()
