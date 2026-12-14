"""CLI fixtures for the bounded read-only installed-app compatibility report."""
import json
import os
from pathlib import Path
import plistlib
import stat
import struct
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
COMMAND = ROOT / "misc/macws_app_matrix.py"
MODULES = ROOT / "layout/usr/macOS/bin"


def image(dependency, cpu=0x0100000C, platform=1, minimum=0x0C0000):
    path = dependency.encode() + b"\0"
    width = (24 + len(path) + 7) & ~7
    build = struct.pack("<6I", 0x32, 24, platform, minimum, 0, 0)
    dylib = struct.pack("<6I", 0xC, width, 24, 0, 0, 0) + path + bytes(width - 24 - len(path))
    return struct.pack("<8I", 0xfeedfacf, cpu, 0, 2, 2, len(build + dylib), 0, 0) + build + dylib


class ApplicationMatrixTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.guest = Path(tmp.name)
        system = self.guest / "System/Library/CoreServices"
        system.mkdir(parents=True)
        (system / "SystemVersion.plist").write_bytes(plistlib.dumps({"ProductVersion": "13.4"}))
        self.prefix = [sys.executable, "-I", "-B", COMMAND, "--modules", MODULES, "--root", self.guest]

    def app(self, path, library="/System/Library/Frameworks/AppKit.framework/AppKit",
            cpu=0x0100000C, platform=1, minimum=0x0C0000, **metadata):
        contents = self.guest / path.lstrip("/") / "Contents"
        binary = contents / "MacOS/Example"
        binary.parent.mkdir(parents=True)
        info = dict(CFBundleExecutable="Example", CFBundleShortVersionString="1.2")
        info.update(metadata)
        (contents / "Info.plist").write_bytes(plistlib.dumps(info))
        binary.write_bytes(image(library, cpu, platform, minimum))
        binary.chmod(0o755)
        return binary

    def matrix(self, *paths):
        result = subprocess.run([*self.prefix, *paths], capture_output=True, timeout=6)
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)
        self.assertEqual(output["scope"], "static-only")
        self.assertEqual(output["guest"], "13.4")
        for row in output["apps"]:
            self.assertEqual(row["acceptance"], "untested")
        return output["apps"]

    def inspect(self, path, *extra, failed=False):
        # Substitute a disposable root in the child only. There is no root
        # option or environment override in the packaged installer.
        program = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import macws_install_app as cli
cli.ROOT = Path(sys.argv[2])
sys.argv = ["macws_install_app.py", "--inspect-installed"] + sys.argv[3:]
def forbidden(*args, **kwargs):
    raise AssertionError("installer invoked by inspection")
cli.install = forbidden
sys.exit(cli.main())
"""
        result = subprocess.run([sys.executable, "-I", "-B", "-c", program,
                                 MODULES, self.guest, *extra, "--", path],
                                capture_output=True, timeout=6)
        self.assertEqual(result.returncode, int(failed), result.stderr)
        self.assertLess(len(result.stdout), 24 << 10)
        reply = json.loads(result.stdout)
        self.assertEqual("error" in reply, failed)
        self.assertNotIn("installed", reply)
        if not extra:
            self.assertEqual(reply["acceptance"], "untested")
            self.assertEqual(reply["scope"], "static-only")
            self.assertTrue(reply["advice"] and reply["advice_en"])
            if failed:
                self.assertEqual(reply["preflight"], "unavailable")
                self.assertEqual(reply["error_en"], reply["advice_en"])
        return reply

    @unittest.skipIf(os.geteuid() == 0, "CLI requires an ordinary user")
    def test_installed_cli_matches_matrix_and_never_changes_permission(self):
        paths = [root + "/Read Only.app" for root in
                 ("/Applications", "/Users/mobile/Applications", "/Users/root/Applications",
                  "/System/Applications", "/System/Applications/Utilities")]
        files = [self.app(path, "@loader_path/../Frameworks/libQt6Core.dylib") for path in paths]
        files[1].chmod(0o444)
        library = files[0].parent.parent / "Frameworks/libQt6Core.dylib"
        library.parent.mkdir()
        library.write_bytes(b"dependency")
        expected = self.matrix(*paths)
        self.assertEqual(expected[0]["diagnostics"]["missing"], [])
        self.assertEqual(expected[1]["reason"], "missing-execute-bit")
        self.assertEqual(expected[2]["diagnostics"]["missing"], ["libQt6Core.dylib"])
        before = {p: p.stat().st_mtime_ns for p in self.guest.rglob("*")}
        for path, row in zip(paths, expected):
            reply = self.inspect(path)
            self.assertEqual({k: reply[k] for k in row}, row)
        self.assertEqual(stat.S_IMODE(files[1].stat().st_mode), 0o444)
        self.assertEqual(before, {p: p.stat().st_mtime_ns for p in self.guest.rglob("*")})

    @unittest.skipIf(os.geteuid() == 0, "CLI requires an ordinary user")
    def test_installed_cli_explains_versions_architecture_and_script(self):
        old = "/Applications/Intel.app"
        new = "/Applications/New.app"
        script = "/Applications/Script.app"
        self.app(old, cpu=0x01000007)
        self.app(new, LSMinimumSystemVersion="14.1")
        self.app(script).write_bytes(b"#!/bin/sh\nexit 1\n")
        for path, reason, hint in [(old, "no-arm64-image", "arm64"),
                                   (new, "requires-newer-macos", "14.1.0"),
                                   (script, "script-launcher", "script")]:
            reply = self.inspect(path)
            self.assertEqual(reply["preflight"], "unsupported")
            self.assertEqual(reply["reason"], reason)
            self.assertIn(hint, reply["advice_en"])

    @unittest.skipIf(os.geteuid() == 0, "CLI requires an ordinary user")
    def test_installed_cli_rejects_redirects_and_noncanonical_input(self):
        finder = "/System/Library/CoreServices/Finder.app"
        safari = "/System/Volumes/Preboot/Cryptexes/App/System/Applications/Safari.app"
        self.app(safari)
        self.assertEqual(self.inspect(safari)["path"], safari)
        self.assertEqual(self.inspect(safari.replace("Safari", "Other"), failed=True)["reason"], "invalid-path")
        self.app(finder)
        self.assertEqual(self.inspect(finder)["path"], finder)
        binary = self.app("/Applications/A.app")
        for name in ["/Applications/./A.app", "/Applications//A.app", "/Applications/A.app/",
                     "/Users/mobile/../Applications/A.app", "/Applications/.A.app",
                     "/System/Library/CoreServices/A.app", "/Users/mobile/Documents/Private.app"]:
            self.assertEqual(self.inspect(name, failed=True)["reason"], "invalid-path")
        self.assertEqual(self.inspect("/Applications/Missing.app", failed=True)["reason"], "missing-file")
        self.inspect("/Applications/A.app", "--preview", failed=True)
        self.inspect("/Applications/A.app", "--select", "A.app", failed=True)
        (self.guest / "Users/mobile").mkdir(parents=True)
        (self.guest / "Users/mobile/Applications").symlink_to(self.guest / "Applications")
        reply = self.inspect("/Users/mobile/Applications/A.app", failed=True)
        self.assertEqual(reply["reason"], "unsafe-path")
        manifest = binary.parent.parent / "Info.plist"
        manifest.unlink()
        os.mkfifo(manifest)
        self.assertEqual(self.inspect("/Applications/A.app", failed=True)["reason"],
                         "unreadable-or-unsupported-bundle")

    @unittest.skipIf(os.geteuid() == 0, "CLI requires an ordinary user")
    def test_mixed_compatibility_and_no_implicit_discovery(self):
        native = "/System/Applications/Utilities/Terminal.app"
        qt = "/Users/mobile/Applications/Q.app"
        newer = "/Applications/New.app"
        x86 = "/Applications/Intel.app"
        self.app(native)
        self.app(qt, "@executable_path/../Frameworks/libQt6Core.dylib")
        self.app(newer, LSMinimumSystemVersionByArchitecture={"arm64": "14.0"})
        self.app(x86, cpu=0x01000007)
        self.app("/Users/mobile/Applications/Private.app")
        rows = self.matrix(native, qt, newer, x86, native)
        self.assertEqual([r["path"] for r in rows], [native, qt, newer, x86])
        self.assertEqual(rows[0]["preflight"], "unknown")
        self.assertEqual(rows[0]["diagnostics"]["runtime"], "Native")
        self.assertEqual(rows[1]["preflight"], "attention")
        self.assertEqual(rows[1]["diagnostics"]["runtime"], "Qt")
        self.assertEqual(rows[1]["diagnostics"]["missing"], ["libQt6Core.dylib"])
        self.assertEqual(rows[2]["reason"], "requires-newer-macos")
        self.assertEqual(rows[2]["minimum"], "14.0.0")
        self.assertEqual(rows[3]["reason"], "no-arm64-image")

    @unittest.skipIf(os.geteuid() == 0, "CLI requires an ordinary user")
    def test_catalyst_target_is_not_a_macos_version(self):
        current = "/System/Applications/Example.app"
        newer = "/Applications/New.app"
        unknown = "/Applications/Mystery.app"
        overlay = "/System/iOSSupport/System/Library/Frameworks/UIKit.framework/UIKit"
        self.app(current, overlay, platform=6, minimum=0x100500, LSMinimumSystemVersion="13.4")
        self.app(newer, overlay, platform=6, minimum=0x100500, LSMinimumSystemVersion="14.0")
        self.app(unknown, "@loader_path/Absent", platform=6, minimum=0x100500)
        row, newer_row, no_version = self.matrix(current, newer, unknown)
        self.assertEqual(row["preflight"], "unknown")
        self.assertEqual(row["platform"], "Mac Catalyst")
        self.assertEqual(row["platformMinimum"], "16.5.0")
        self.assertEqual(row["minimum"], "13.4.0")
        self.assertEqual(row["diagnostics"]["runtime"], "Mac Catalyst")
        self.assertEqual(row["diagnostics"]["linked"], 1)
        self.assertEqual(row["diagnostics"]["unresolved"], [])
        self.assertEqual(newer_row["reason"], "requires-newer-macos")
        self.assertIsNone(no_version["minimum"])
        self.assertEqual(no_version["diagnostics"]["missing"], ["Absent"])

    @unittest.skipIf(os.geteuid() == 0, "CLI requires an ordinary user")
    def test_catalyst_report_does_not_admit_malformed_or_other_platforms(self):
        ios = "/System/Applications/Weather.app"
        malformed = "/Applications/Short.app"
        self.app(ios, platform=2, minimum=0x100500)
        binary = self.app(malformed, platform=6, minimum=0x100500)
        data = bytearray(binary.read_bytes())
        struct.pack_into("<I", data, 32 + 20, 1)  # ntools exceeds the command.
        binary.write_bytes(data)
        for row in self.matrix(ios, malformed):
            self.assertEqual(row["preflight"], "unavailable")
            self.assertNotIn("platform", row)

    @unittest.skipIf(os.geteuid() == 0, "CLI requires an ordinary user")
    def test_inspection_does_not_change_permissions_copy_or_execute(self):
        path = "/Applications/NoExec.app"
        binary = self.app(path)
        binary.chmod(0o444)
        before = {p: (p.stat().st_ino, p.stat().st_mtime_ns) for p in self.guest.rglob("*")}
        row, = self.matrix(path)
        self.assertEqual(row["reason"], "missing-execute-bit")
        self.assertEqual(stat.S_IMODE(binary.stat().st_mode), 0o444)
        self.assertEqual(before, {p: (p.stat().st_ino, p.stat().st_mtime_ns)
                                  for p in self.guest.rglob("*")})

    @unittest.skipIf(os.geteuid() == 0, "CLI requires an ordinary user")
    def test_links_special_files_and_bad_manifests_do_not_abort_batch(self):
        root = self.guest / "Applications"
        target = self.app("/Applications/Good.app")
        (root / "Link.app").symlink_to(root / "Good.app")
        linked = self.app("/Applications/Binary.app")
        linked.unlink()
        linked.symlink_to(target)
        pipe = self.app("/Applications/Pipe.app")
        pipe.unlink()
        os.mkfifo(pipe)
        damaged = self.app("/Applications/Broken.app")
        (damaged.parent.parent / "Info.plist").write_bytes(b"<?xml version='1.0'?><plist>")
        large = self.app("/Applications/Large.app")
        with (large.parent.parent / "Info.plist").open("r+b") as f:
            f.truncate((4 << 20) + 1)
        self.app("/Applications/Escape.app", CFBundleExecutable="../../Good.app/Contents/MacOS/Example")
        names = ["Link", "Binary", "Pipe", "Broken", "Large", "Escape", "Absent", "Good"]
        rows = self.matrix(*("/Applications/" + n + ".app" for n in names))
        self.assertTrue(all(r["preflight"] == "unavailable" for r in rows[:-1]))
        self.assertEqual(rows[-1]["preflight"], "unknown")

    def test_refuse_non_app_paths_and_oversized_batches(self):
        for paths in [[], ["/Applications/../Private.app"], ["relative.app"], ["/tmp/Hidden.app"],
                      ["/Applications/*.txt"], ["/Applications/Demo.app"] * 17]:
            with self.subTest(paths=paths):
                result = subprocess.run([*self.prefix, *paths], capture_output=True, timeout=6)
                self.assertEqual(result.returncode, 2)
                self.assertFalse(result.stdout)

    def test_refuse_privileged_execution(self):
        program = ('import runpy, os, sys; os.geteuid = lambda: 0; '
                   'sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name="__main__")')
        result = subprocess.run([*self.prefix[:3], "-c", program, *self.prefix[3:],
                                 "/Applications/Demo.app"], capture_output=True, timeout=6)
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"ordinary user", result.stderr)
