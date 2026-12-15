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
