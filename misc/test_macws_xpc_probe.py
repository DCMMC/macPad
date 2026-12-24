"""The bundle probe exercises LaunchServices, AppKit and a real XPC service."""
import json
import os
from pathlib import Path
import platform
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import macws_xpc_probe as probe

NATIVE = (sys.platform == "darwin" and platform.machine() == "arm64" and
          shutil.which("xcrun") and os.getuid() != 0)


class ProbeEvidence(unittest.TestCase):
    def test_require_a_real_pair_with_exact_identity(self):
        request = dict(uid=os.getuid(), client=42, worker=0, sequence=1, code=0, phase="request")
        answer = dict(request, phase="reply", worker=62)
        with patch.object(probe, "events", return_value=[request]):
            self.assertIsNone(probe.reply(42, 1))
        with patch.object(probe, "events", return_value=[request, answer]):
            self.assertEqual(probe.reply(42, 1), answer)
        for change in [dict(uid=os.getuid()+1), dict(client=43), dict(sequence=2), dict(worker=42),
                       dict(worker=0), dict(worker=True), dict(phase="identity-mismatch"),
                       dict(code=4097), dict(phase="timeout"), dict(name="Private")]:
            with self.subTest(change=change), patch.object(probe, "events",
                    return_value=[request, dict(answer, **change)]):
                with self.assertRaises(RuntimeError):
                    probe.reply(42, 1)

    def test_status_is_private_and_bounded(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "status"
            path.write_bytes(b'{}\n{"incomplete"')
            path.chmod(0o600)
            native_open = os.open
            with patch.object(probe.os, "open", side_effect=lambda _, flags: native_open(path, flags)):
                self.assertEqual(probe.events(42), [{}])
                path.chmod(0o644)
                with self.assertRaises(RuntimeError):
                    probe.events(42)
                path.chmod(0o600)
                path.write_bytes(b"A" * 8193)
                with self.assertRaises(RuntimeError):
                    probe.events(42)


@unittest.skipUnless(NATIVE, "Apple silicon developer tools and an ordinary user required")
class NativeProbe(unittest.TestCase):
    def test_lookup_classifier_discloses_only_a_bounded_numeric_error(self):
        sources = Path(probe.__file__).resolve().parents[1] / "macwsworkspacectl"
        driver = r"""
#import "MacWSServiceCheck.h"
int main(void) { @autoreleasepool {
    (void)MacWSCheckProbeLoopback;
    (void)MacWSCheckProbeService;
    NSString *marker = @"failed at lookup with error ";
    NSString *sample = @"The connection to service named example was invalidated: "
                        "failed at lookup with error 159 - private reason /private/secret";
    for (id debug in @[sample, [marker stringByAppendingString:@"3."],
            @"private reason", @42, @{}, @"otherfailed at lookup with error 123",
            [marker stringByAppendingString:@"123456 - private reason"],
            [marker stringByAppendingString:@"12abc"], [marker stringByAppendingString:@"-2"],
            [sample stringByAppendingString:sample],
            [sample stringByPaddingToLength:2100 withString:@"x" startingAtIndex:0]]) {
        NSDictionary *info = @{NSDebugDescriptionErrorKey:debug};
        for (NSString *domain in @[NSCocoaErrorDomain, NSOSStatusErrorDomain]) {
            for (NSNumber *code in @[@4099, @4097]) {
                NSError *error = [NSError errorWithDomain:domain code:code.integerValue userInfo:info];
                NSString *result = MacWSProbeLookupError(error);
                if (result) puts(result.UTF8String);
            }
        }
    }
} }
"""
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder) / "classify"
            subprocess.run(["xcrun", "clang", "-fobjc-arc", "-Wall", "-Wextra", "-Werror",
                            "-framework", "AppKit", "-I", sources, "-x", "objective-c", "-",
                            "-o", binary], input=driver, text=True, check=True, timeout=60)
            result = subprocess.run([binary], check=True, text=True, capture_output=True, timeout=5)
            self.assertEqual(result.stdout.splitlines(), ["159", "3"] + ["unknown"] * 9)

    def test_direct_service_control_requires_the_exact_fixture_and_worker(self):
        if os.stat("/dev/console").st_uid != os.getuid():
            self.skipTest("requires a logged-in Aqua session")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            ctl = root / "macwsworkspacectl"
            sources = Path(probe.__file__).resolve().parents[1] / "macwsworkspacectl"
            subprocess.run(["xcrun", "clang", "-mmacosx-version-min=13.0", "-fobjc-arc",
                            "-Werror", "-Wno-deprecated-declarations", "-framework", "AppKit",
                            "-framework", "ApplicationServices", "-framework", "QuickLookThumbnailing",
                            "-framework", "CoreImage", "-framework", "Metal", "-framework", "CoreGraphics",
                            sources / "main.m", sources / "MacWSWebContent.m",
                            sources / "MacWSHOI4Launcher.m", "-o", ctl],
                           check=True, timeout=60)

            def run(image, expected, *args):
                result = subprocess.run([image, "verify-probe-service", *args],
                                        capture_output=True, text=True, timeout=12)
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
                if expected:
                    self.assertNotIn("phase=request", result.stdout)
                return result.stdout

            run(ctl, 64)
            local = subprocess.check_output([ctl, "verify-probe-loopback"], text=True, timeout=12)
            self.assertRegex(local, rf"\Aloopback-check pid=([1-9]\d*) uid={os.getuid()} phase=request\n"
                                    r"loopback-check pid=\1 phase=reply self=\1 code=0 cocoa=0\n\Z")
            app, _ = probe.build(root / "trial", ctl)
            client = app / "Contents/MacOS" / ctl.name
            self.assertEqual(client.read_bytes(), ctl.read_bytes())
            run(client, 64, "other.service")
            reply = run(client, 0)
            self.assertRegex(reply, rf"\Aservice-check pid=([1-9]\d*) uid={os.getuid()} phase=request\n"
                                    r"service-check pid=\1 phase=reply worker=[1-9]\d* code=0 cocoa=0\n\Z")
            self.assertNotIn("WorkspaceProbe", reply)
            run(ctl, 64, "appkit")
            run(client, 64, "appkit", "other.service")
            self.assertRegex(run(client, 0, "appkit"),
                             rf"\Aservice-app pid=([1-9]\d*) uid={os.getuid()} identity=matched launched=1 attached=0\n"
                             rf"service-check pid=\1 uid={os.getuid()} phase=request\n"
                             r"service-check pid=\1 phase=reply worker=[1-9]\d* code=0 cocoa=0\n\Z")
            for binary, identity in ((ctl, "standalone"), (client, "matched")):
                local = subprocess.check_output([binary, "verify-probe-loopback", "appkit"],
                                                text=True, timeout=12)
                self.assertRegex(local, rf"\Aloopback-app pid=([1-9]\d*) uid={os.getuid()} "
                                 rf"identity={identity} launched=1 attached=0\n"
                                 rf"loopback-check pid=\1 uid={os.getuid()} phase=request\n"
                                 r"loopback-check pid=\1 phase=reply self=\1 code=0 cocoa=0\n\Z")
                html = subprocess.check_output([binary, "verify-html-import", "appkit"],
                                               text=True, timeout=15)
                self.assertRegex(html, rf"\Ahtml-app pid=([1-9]\d*) uid={os.getuid()} "
                                 rf"identity={identity} launched=1 attached=0\n"
                                 r"content-check pid=\1 source=html step=appkit\n"
                                 r"content-check pid=\1 source=html step=import\n"
                                 r"content-check pid=\1 source=html step=matched\n\Z")
            content = app / "Contents/XPCServices/ProbeEcho.xpc/Contents"
            plist = content / "Info.plist"
            original = plist.read_bytes()
            for key, value in (("CFBundleIdentifier", "org.macpad.other"),
                               ("CFBundlePackageType", "APPL"), ("CFBundleExecutable", "Other"),
                               ("XPCService", {"ServiceType": "User"}), ("XPCService", "bad")):
                with self.subTest(key=key):
                    record = plistlib.loads(original)
                    record[key] = value
                    plist.write_bytes(plistlib.dumps(record))
                    run(client, 65)
            plist.write_bytes(original)
            image = content / "MacOS/ProbeEcho"
            image.rename(content / "MacOS/alias")
            image.symlink_to("alias")
            run(client, 65)
            run(client, 65, "appkit")
            content.rename(content.with_name("Renamed"))
            run(client, 66)

    def test_bundle_import_keeps_the_xpc_executable_intact(self):
        modules = Path(probe.__file__).resolve().parents[1] / "layout/usr/macOS/bin"
        with patch.object(sys, "path", [str(modules), *sys.path]):
            from macws_apps.install import install
            from macws_apps.inspection import inspect_row
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            app, identifier = probe.build(root / "source")
            (root / "Users/mobile").mkdir(parents=True)
            version = root / "System/Library/CoreServices/SystemVersion.plist"
            version.parent.mkdir(parents=True)
            version.write_bytes(plistlib.dumps(dict(ProductVersion="13.4")))
            result = install(app.with_suffix(".zip"), root)
            self.assertEqual(result["identifier"], identifier)
            self.assertTrue(result["installed"])
            report = inspect_row(root, "13.4", result["path"], matrix=True)
            self.assertEqual(report["acceptance"], "untested")
            self.assertEqual(report["components"]["kinds"]["xpc"], 1)
            worker = "Contents/XPCServices/ProbeEcho.xpc/Contents/MacOS/ProbeEcho"
            installed = root / result["path"].lstrip("/") / worker
            self.assertEqual(installed.read_bytes(), (app / worker).read_bytes())
            self.assertTrue(os.access(installed, os.X_OK))

    def test_real_nsworkspace_reopen_and_xpc_round_trip(self):
        if os.stat("/dev/console").st_uid != os.getuid():
            self.skipTest("requires a logged-in Aqua session")
        result = subprocess.run([sys.executable, "-I", "-B", probe.__file__, "run"],
                                text=True, capture_output=True, timeout=80)
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual(len(lines), 6)
        for index, generation in enumerate((1, 2)):
            cold, reopened, end = lines[index*3:index*3+3]
            self.assertEqual([cold["sequence"], reopened["sequence"]], [1, 2])
            self.assertEqual(cold["client"], reopened["client"])
            for item in (cold, reopened):
                self.assertEqual(item["generation"], generation)
                self.assertNotEqual(item["client"], item["worker"])
                self.assertEqual(item["phase"], "reply")
                self.assertEqual(item["uid"], os.getuid())
            self.assertEqual(end, dict(generation=generation, teardown="observed"))


if __name__ == "__main__":
    unittest.main()
