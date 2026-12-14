"""Read-only compatibility hints, independent of install and launch admission."""
import io
import json
import os
from pathlib import Path
import plistlib
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "layout/usr/macOS/bin"))
from macws_apps import bundle, diagnostics, install
sys.path.pop(0)


def command(path, tag=0xC):
    data = path.encode() + b"\0"
    offset = 12 if tag == 0x8000001C else 24
    size = (offset + len(data) + 7) & ~7
    return (struct.pack("<III", tag, size, offset) + bytes(offset - 12) +
            data + bytes(size - offset - len(data)))


def build_version(platform=1):
    return struct.pack("<6I", 0x32, 24, platform, 0x0D0000, 0, 0)


def image(*commands, subtype=0, target=None):
    body = (target or build_version()) + b"".join(commands)
    return struct.pack("<8I", 0xfeedfacf, 0x0100000C, subtype, 2,
                       len(commands) + 1, len(body), 0, 0) + body


def universal(*images):
    offset = 8 + 20 * len(images)
    table = struct.pack(">II", 0xcafebabe, len(images))
    for data in images:
        _, cpu, subtype = struct.unpack_from("<III", data)
        table += struct.pack(">5I", cpu, subtype, offset, len(data), 0)
        offset += len(data)
    return table + b"".join(images)


class MainImageDiagnostics(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.app = self.root / "Mystery.app"
        self.executable = self.app / "Contents/MacOS/Example"
        self.executable.parent.mkdir(parents=True)
        info = {"CFBundleExecutable": self.executable.name,
                "CFBundleIdentifier": "org.example.Electron", "CFBundleVersion": "1"}
        (self.app / "Contents/Info.plist").write_bytes(plistlib.dumps(info))

    def report(self, *cmds):
        data = image(*cmds)
        _, (platform, version, imports) = bundle._inspect_slice(io.BytesIO(data), 0, len(data))
        self.assertEqual(platform, "macOS")
        self.assertEqual(version, (13, 0, 0))
        return imports.report(self.app)

    def test_installer_stays_macos_only_with_distinct_target_and_encryption_errors(self):
        encrypted = struct.pack("<6I", 0x2C, 24, 0, 0, 1, 0)
        for data, message in [(image(target=build_version(6)), "其他平台"),
                              (image(target=build_version(2)), "其他平台"),
                              (image(target=struct.pack("<4I", 0x25, 16, 0x100500, 0)), "并非 macOS"),
                              (image(encrypted), "商店授权")]:
            with self.subTest(data=data), patch.object(bundle, "verify_file") as verify:
                self.executable.write_bytes(data)
                with self.assertRaisesRegex(ValueError, message):
                    bundle.inspect(self.app, "13.4")
                verify.assert_not_called()

    def test_inspection_rejects_conflicting_targets_and_encryption_in_either_order(self):
        catalyst = build_version(6)
        legacy = struct.pack("<4I", 0x24, 16, 0x0C0301, 0)
        encrypted = struct.pack("<6I", 0x2C, 24, 0, 0, 1, 0)
        truncated = struct.pack("<II", 0x2C, 8)
        for other in (build_version(), build_version(2), catalyst, legacy, encrypted, truncated):
            for first, second in ((other, catalyst), (catalyst, other)):
                data = image(second, target=first)
                with self.subTest(first=first, second=second), self.assertRaises(ValueError):
                    bundle._inspect_slice(io.BytesIO(data), 0, len(data), allow_catalyst=True)
        data = image(target=legacy)
        for opt_in in (False, True):
            _, (platform, minimum, _) = bundle._inspect_slice(
                io.BytesIO(data), 0, len(data), allow_catalyst=opt_in)
            self.assertEqual((platform, minimum), ("macOS", (12, 3, 1)))

    def test_runtime_uses_required_loads_only_and_never_predicts_success(self):
        for marker, family in [
            ("Electron Framework.framework/Electron Framework", "Electron"),
            ("Chromium Framework.framework/Chromium Framework", "Chromium"),
            ("Chromium Embedded Framework.framework/Chromium Embedded Framework", "Chromium"),
            ("UnityPlayer.dylib", "Unity"),
            ("QtCore.framework/Versions/A/QtCore", "Qt"),
            ("libQt6Gui.6.dylib", "Qt"),
            ("NoElectron Framework.framework/Electron", "Unknown"),
        ]:
            with self.subTest(marker=marker):
                self.assertEqual(self.report(command("@rpath/" + marker))["runtime"], family)
        native = self.report(command("/System/Library/Frameworks/Cocoa.framework/Versions/A/Cocoa"),
                             command("/usr/lib/libSystem.B.dylib"),
                             command("@loader_path/UnityPlayer.dylib", 0x80000018),
                             command("@loader_path/libcef.dylib", 0xD),
                             command("@loader_path/QtGui.framework/QtGui", 0x20))
        self.assertEqual(native, dict(runtime="Native", status="unknown", missing=[],
                                      unresolved=[], truncated=False, linked=2))
        self.assertEqual(self.report()["runtime"], "Unknown")

    def test_missing_required_files_are_distinct_from_unresolved_references(self):
        report = self.report(command("@executable_path/../Frameworks/Absent"),
                             command("@rpath/PrivateLib.dylib"),
                             command("/opt/vendor/private/External.dylib"),
                             command("@loader_path/Reexport", 0x8000001F),
                             command("@loader_path/Upward", 0x80000023))
        self.assertEqual(report["missing"], ["Absent", "Reexport", "Upward"])
        self.assertEqual(report["unresolved"], ["PrivateLib.dylib", "External.dylib"])
        self.assertEqual(report["status"], "attention")
        self.assertNotIn("/opt/vendor/private", json.dumps(report))

    def test_rpath_all_candidates_and_versioned_framework_link(self):
        framework = self.app / "Contents/Frameworks/Electron Framework.framework"
        versions = framework / "Versions"
        (versions / "A").mkdir(parents=True)
        (versions / "Current").symlink_to("A")
        (framework / "Electron Framework").symlink_to("Versions/Current/Electron Framework")
        import_cmd = command("@rpath/Electron Framework.framework/Electron Framework")
        local = command("@loader_path/../Frameworks", 0x8000001C)
        outside = command("/Library/Frameworks", 0x8000001C)
        self.assertEqual(self.report(import_cmd, local)["missing"], ["Electron Framework"])
        self.assertEqual(self.report(import_cmd, local, outside)["unresolved"], ["Electron Framework"])
        (versions / "A/Electron Framework").write_bytes(b"present")
        result = self.report(import_cmd, outside, local)
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["runtime"], "Electron")

    def test_external_paths_link_cycles_and_special_files(self):
        binary_dir = self.executable.parent
        (self.root / "secret").write_text("unrelated")
        (binary_dir / "Outside").symlink_to("../../../secret")
        (binary_dir / "Absolute").symlink_to(self.root / "secret")
        (binary_dir / "Cycle").symlink_to("Cycle")
        os.mkfifo(binary_dir / "Pipe")
        result = self.report(*(command("@loader_path/" + s) for s in
                               ("Outside", "Absolute", "Cycle", "../../../secret", "Pipe")))
        self.assertEqual(result["unresolved"], ["Outside", "Absolute", "Cycle", "secret"])
        self.assertEqual(result["missing"], ["Pipe"])

    def test_malformed_load_names_do_not_block_inspection_or_guess_missing(self):
        bad = struct.pack("<II", 0xC, 8)
        unterminated = struct.pack("<III", 0x8000001C, 16, 12) + b"abcd"
        report = self.report(bad, unterminated, command("@rpath/Foo"),
                             command("@loader_path/../Frameworks", 0x8000001C),
                             command("@loader_path/Bad\nName"))
        self.assertTrue(report["truncated"])
        self.assertEqual(report["missing"], [])
        self.assertEqual(report["unresolved"], ["Foo"])

    def test_unreadable_directory_is_unknown_but_cancellation_propagates(self):
        load = command("@loader_path/Library")
        with patch.object(diagnostics.os, "open", side_effect=PermissionError):
            report = self.report(load)
            self.assertEqual(report["missing"], [])
            self.assertEqual(report["unresolved"], ["Library"])
        with patch.object(diagnostics.os, "open", side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                self.report(load)

    def test_scan_and_output_budgets(self):
        loads = [command("@rpath/" + "a" * 200 + str(i)) for i in range(200)]
        roots = [command("@loader_path/path" + str(i), 0x8000001C) for i in range(24)]
        with patch.object(diagnostics, "_local_file", return_value=False) as check:
            result = self.report(*loads, *roots)
        self.assertLessEqual(check.call_count, 256)
        self.assertEqual(result["linked"], 128)
        self.assertEqual(result["missing"], [])  # Some search roots were omitted.
        self.assertLessEqual(len(result["unresolved"]), 6)
        self.assertTrue(result["truncated"])
        self.assertLess(len(json.dumps(result)), 1200)

    def test_only_selected_slice_contributes_hints(self):
        self.executable.write_bytes(universal(
            image(command("@rpath/UnityPlayer.dylib"), subtype=2),
            image(command("@loader_path/libQt6Core.dylib"))))
        self.executable.chmod(0o755)
        with patch.object(bundle, "verify_file", return_value=True) as check:
            result = bundle.inspect(self.app, "13.4")
        check.assert_called_once_with(self.executable)
        self.assertEqual(result["architecture"], "arm64")
        self.assertEqual(result["diagnostics"]["runtime"], "Qt")
        self.assertEqual(result["diagnostics"]["missing"], ["libQt6Core.dylib"])

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang") and
                         shutil.which("codesign"), "Apple build tools required")
    def test_signed_app_with_missing_dylib_keeps_original_bytes_and_installs(self):
        dylib = self.root / "libTest.dylib"
        compiler = ["clang", "-arch", "arm64", "-mmacosx-version-min=12", "-x", "c", "-"]
        subprocess.run(compiler + ["-dynamiclib", "-install_name", "@rpath/libTest.dylib",
                                   "-o", dylib], input=b"int test(void){return 0;}", check=True)
        subprocess.run(compiler + ["-x", "none", dylib, "-Wl,-rpath,@loader_path/../Frameworks",
                                   "-o", self.executable],
                       input=b"int test(void); int main(void){return test();}", check=True)
        subprocess.run(["codesign", "-f", "-s", "-", "--timestamp=none", self.app],
                       check=True, capture_output=True)
        guest = self.root / "Guest"
        (guest / "Users/mobile").mkdir(parents=True)
        version = guest / "System/Library/CoreServices/SystemVersion.plist"
        version.parent.mkdir(parents=True)
        version.write_bytes(plistlib.dumps({"ProductVersion": "13.4"}))
        before = self.executable.read_bytes()
        mode = stat.S_IMODE(self.executable.stat().st_mode)
        preview = install.install(self.app, guest, preview=True)
        self.assertFalse(preview["installed"])
        self.assertEqual(preview["diagnostics"]["missing"], ["libTest.dylib"])
        result = install.install(self.app, guest)
        self.assertTrue(result["installed"])
        self.assertEqual(result["diagnostics"], preview["diagnostics"])
        installed = guest / result["path"].lstrip("/")
        copied = installed / "Contents/MacOS/Example"
        self.assertEqual(before, copied.read_bytes())
        self.assertEqual(mode, stat.S_IMODE(copied.stat().st_mode))
        subprocess.run(["codesign", "--verify", "--strict", installed], check=True)
