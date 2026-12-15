"""Optional bundle images are static hints, never launch admission."""
import json
import os
from pathlib import Path
import plistlib
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "layout/usr/macOS/bin"))
from macws_apps import components, diagnostics, inspection
sys.path.pop(0)


def load(name, tag=0xC):
    data = name.encode() + b"\0"
    offset = 12 if tag == 0x8000001C else 24
    size = (offset + len(data) + 7) & ~7
    return (struct.pack("<III", tag, size, offset) + bytes(offset - 12) +
            data + bytes(size - offset - len(data)))


def image(*loads, cpu=0x0100000c, target=1, minimum=0x0c0000):
    commands = struct.pack("<6I", 0x32, 24, target, minimum, 0, 0) + b"".join(loads)
    header = struct.pack("<8I", 0xfeedfacf, cpu, 0, 2, 1 + len(loads), len(commands), 0, 0)
    return header + commands


class AppComponents(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        system = self.root / "System/Library/CoreServices"
        system.mkdir(parents=True)
        (system / "SystemVersion.plist").write_bytes(plistlib.dumps({"ProductVersion": "13.4"}))
        self.path = "/Applications/Mystery.app"
        self.contents = self.root / self.path[1:] / "Contents"
        self.main = self.bundle(self.contents.parent)

    def bundle(self, path, data=None, info=None):
        contents = path / "Contents"
        executable = contents / "MacOS" / path.stem
        executable.parent.mkdir(parents=True)
        if info is None:
            info = {"CFBundleExecutable": path.stem}
        (contents / "Info.plist").write_bytes(plistlib.dumps(info))
        executable.write_bytes(data if data is not None else image())
        executable.chmod(0o755)
        return executable

    def inspect(self):
        row = inspection.inspect_installed(self.root, self.path)
        self.assertEqual(row["acceptance"], "untested")
        self.assertEqual(row["scope"], "static-only")
        return row

    def test_service_failures_do_not_reject_the_main_app(self):
        self.bundle(self.contents / "PlugIns/Panel.appex", image(minimum=0x0e0000))
        self.bundle(self.contents / "XPCServices/Login.xpc").unlink()
        self.bundle(self.contents / "Frameworks/Helper.app", image(cpu=0x01000007))
        row = self.inspect()
        self.assertEqual(row["preflight"], "attention")
        self.assertEqual(row["diagnostics"]["status"], "unknown")
        report = row["components"]
        self.assertEqual(report["kinds"], {"xpc": 1, "extension": 1, "helper": 1})
        self.assertEqual((report["count"], report["attention"]), (3, 3))
        self.assertEqual({item["reason"] for item in report["samples"]},
                         {"missing-file", "requires-newer-macos", "no-arm64-image"})
        self.assertIn("辅助程序", row["advice"])
        self.assertIn("helper", row["advice_en"])
        self.main.write_bytes(image(minimum=0x0e0000))
        self.assertEqual(self.inspect()["preflight"], "unsupported")

    def test_extensions_folder_is_checked_during_normal_inspection(self):
        self.bundle(self.contents / "Extensions/Editor.appex", info={}).unlink()
        report = self.inspect()["components"]
        self.assertEqual(report["kinds"], {"xpc": 0, "extension": 1, "helper": 0})
        self.assertEqual(report["samples"][0]["reason"], "missing-file")

    def test_framework_versions_aliases_and_helpers_without_declared_executable(self):
        framework = self.contents / "Frameworks/Any.framework"
        version = framework / "Versions/A"
        self.bundle(version / "Helpers/C.app", info={})
        (framework / "Versions/Current").symlink_to("A")
        (framework / "Helpers").symlink_to("Versions/Current/Helpers")
        self.bundle(version / "XPCServices/S.xpc", image(target=6, minimum=0x100500))
        tool = version / "Helpers/tool"
        tool.write_bytes(image())
        tool.chmod(0o755)
        self.bundle(self.contents / "Frameworks/Direct.framework/Helpers/P.app")
        row = self.inspect()
        self.assertEqual(row["preflight"], "unknown")
        self.assertEqual(row["components"]["kinds"], {"xpc": 1, "extension": 0, "helper": 3})
        self.assertFalse(row["components"]["truncated"])
        (self.contents / "Info.plist").write_bytes(plistlib.dumps({}))
        self.assertEqual(self.inspect()["preflight"], "unavailable")

    def test_child_links_fifos_and_invalid_names_do_not_escape_or_block(self):
        outside = self.root / "Private"
        target = self.bundle(outside / "External.app")
        (self.contents / "XPCServices").symlink_to(outside)
        linked = self.bundle(self.contents / "Helpers/Bad.app")
        linked.unlink()
        linked.symlink_to(target)
        pipe = self.bundle(self.contents / "Helpers/Pipe.app")
        pipe.unlink()
        os.mkfifo(pipe)
        self.bundle(self.contents / "PlugIns/Bad.appex", info={"CFBundleExecutable": str(target)})
        row = self.inspect()
        self.assertEqual(row["components"]["attention"], 3)
        self.assertTrue(row["components"]["truncated"])
        self.assertNotIn("Private", json.dumps(row))

    def test_entry_component_and_output_budgets(self):
        for i in range(8):
            binary = self.bundle(self.contents / f"Helpers/Item{i}.app")
            binary.chmod(0o444)
        with patch.object(components, "_MAX_COMPONENTS", 5):
            report = self.inspect()["components"]
            self.assertEqual(report["count"], 5)
            self.assertEqual(len(report["samples"]), 3)
            self.assertTrue(report["truncated"])
        with patch.object(components, "_MAX_ENTRIES", 2):
            report = self.inspect()["components"]
            self.assertEqual(report["count"], 2)
            self.assertTrue(report["truncated"])
        self.assertEqual(binary.stat().st_mode & 0o777, 0o444)

    def test_sibling_tools_and_service_locations_exclude_resources(self):
        self.bundle(self.contents / "Library/LoginItems/Agent.app")
        service = self.contents / "Library/LaunchServices/Worker"
        service.parent.mkdir()
        service.write_bytes(image(cpu=0x01000007))
        service.chmod(0o755)
        tool = self.main.with_name("plugin_host")
        tool.write_bytes(image())
        tool.chmod(0o444)
        os.link(self.main, self.main.with_name("main-alias"))
        self.main.with_name("old.macws-preload-backup").write_bytes(image())
        self.main.with_name("README").write_bytes(b"not an executable")
        self.main.with_name("resource").touch()
        self.main.with_name("symlink").symlink_to(service)
        report = self.inspect()["components"]
        self.assertEqual(report["count"], 3)
        self.assertEqual({(r["name"], r["reason"]) for r in report["samples"]},
                         {("Worker", "no-arm64-image"), ("plugin_host", "missing-execute-bit")})
        self.assertFalse(report["truncated"])

    def test_loose_helpers_distinguish_universal_tools_from_libraries(self):
        helpers = self.contents / "Helpers"
        helpers.mkdir()
        library = bytearray(image())
        struct.pack_into("<I", library, 12, 6)  # MH_DYLIB with execute permission
        intel = image(cpu=0x01000007)
        for name, body in (("tool", intel), ("library", library)):
            cpu, = struct.unpack_from("<I", body, 4)
            table = struct.pack(">7I", 0xcafebabe, 1, cpu, 0, 28, len(body), 0)
            (helpers / name).write_bytes(table + body)
            (helpers / name).chmod(0o755)
        report = self.inspect()["components"]
        self.assertEqual(report["count"], 1)
        self.assertEqual(report["samples"][0]["name"], "tool")
        self.assertEqual(report["samples"][0]["reason"], "no-arm64-image")

    def test_partial_direct_imports_keep_concrete_child_advice(self):
        self.bundle(self.contents / "Helpers/Worker.app", image(minimum=0x0e0000))
        row = self.inspect()
        row["diagnostics"]["unresolved"] = ["library"]
        zh, en = inspection._advice(row)
        self.assertIn("Worker.app", zh)
        self.assertIn("Worker.app", en)

    def test_interruption_propagates(self):
        self.bundle(self.contents / "XPCServices/A.xpc")
        with patch.object(components.os, "scandir", side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                self.inspect()

    def test_child_imports_use_exact_image_folder_and_outer_boundary(self):
        service = self.bundle(self.contents / "XPCServices/Login.xpc", image(
            load("@loader_path/Local.dylib", 0x8000001F),
            load("@executable_path/../../../..//Frameworks/Common"),
            load("@loader_path/Optional.dylib", 0x80000018),
            load("/usr/lib/libSystem.B.dylib")))
        (self.contents / "Frameworks").mkdir()
        (self.contents / "Frameworks/Common").touch()
        (self.main.parent / "Local.dylib").touch()  # Decoy at the app level.
        panel = self.bundle(self.contents / "PlugIns/Panel.appex", image(
            load("@executable_path/Local.dylib"), load("@loader_path/Absent.dylib", 0x80000023)))
        panel.with_name("Local.dylib").touch()
        helper = self.bundle(self.contents / "Frameworks/Lib.framework/Versions/A/Helpers/Agent.app",
                             image(load("@loader_path/Agent.dylib")))
        helper.with_name("Agent.dylib").touch()
        row = self.inspect()
        self.assertEqual(row["diagnostics"]["status"], "unknown")
        self.assertEqual(row["preflight"], "attention")
        checks = row["components"]
        self.assertEqual(checks["imports"], {"checked": 3, "linked": 6})
        self.assertEqual({(s["name"], s["reason"], s["dependency"]) for s in checks["samples"]},
                         {("Login.xpc", "missing-dependency", "Local.dylib"),
                          ("Panel.appex", "missing-dependency", "Absent.dylib")})
        service.with_name("Local.dylib").touch()
        panel.with_name("Absent.dylib").touch()
        self.assertEqual(self.inspect()["preflight"], "unknown")

    def test_inherited_rpath_and_escaping_link_are_unknown_never_missing(self):
        panel = self.bundle(self.contents / "PlugIns/Panel.appex", image(
            load("@rpath/Kit"), load("@loader_path/../Frameworks", 0x8000001C)))
        folder = panel.parents[1] / "Frameworks"
        folder.mkdir()
        helper = self.contents / "Helpers/tool"
        helper.parent.mkdir()
        helper.write_bytes(image(load("@loader_path/External")))
        helper.chmod(0o755)
        helper.with_name("External").symlink_to("../../../external")
        (self.root / "Applications/external").touch()
        row = self.inspect()
        self.assertEqual({(s["reason"], s["dependency"]) for s in row["components"]["samples"]},
                         {("unresolved-dependency", "Kit"), ("unresolved-dependency", "External")})
        (folder / "Kit").touch()
        self.assertEqual(self.inspect()["components"]["attention"], 1)
        helper.with_name("External").unlink()
        helper.with_name("External").touch()
        self.assertEqual(self.inspect()["preflight"], "unknown")

    def test_component_dependency_budget_shared_and_system_apps_unchanged(self):
        for i in range(4):
            self.bundle(self.contents / f"Helpers/Worker{i}.app", image(
                load("@loader_path/A"), load("@loader_path/B")))
        self.bundle(self.contents / "XPCServices/S.xpc", image(
            load("/System/iOSSupport/usr/lib/Swift"), target=6, minimum=0x100500))
        with patch.object(diagnostics, "_MAX_PROBES", 3), \
                patch.object(diagnostics, "_local_file", wraps=diagnostics._local_file) as check:
            row = self.inspect()
            self.assertEqual(check.call_count, 3)
        self.assertTrue(row["components"]["truncated"])
        self.assertEqual(row["components"]["imports"]["checked"], 5)
        self.assertEqual(row["components"]["attention"], 4)
        self.assertNotIn("Swift", json.dumps(row))
        self.path = "/System/Applications/Mystery.app"
        target = self.root / self.path[1:]
        target.parent.mkdir()
        self.contents.parent.rename(target)
        with patch.object(diagnostics, "_local_file", side_effect=AssertionError("system probe")):
            result = self.inspect()
        self.assertNotIn("imports", result["components"])
        self.assertEqual(result["preflight"], "unknown")

    def test_repeated_versions_never_hide_concrete_missing_file(self):
        versions = self.contents / "Frameworks/Lib.framework/Versions"
        for name in ("A", "B", "C", "D"):
            self.bundle(versions / name / "Helpers/Agent.app", image(load("@rpath/Kit")))
        self.bundle(self.contents / "Library/LoginItems/Login.app", image(load("@loader_path/File")))
        report = self.inspect()["components"]
        self.assertEqual(report["attention"], 5)
        self.assertEqual([row["name"] for row in report["samples"]], ["Login.app", "Agent.app"])

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "Apple tools required")
    def test_real_arm64_service_imports_without_dependent_dylib_traversal(self):
        self.path = "/Users/mobile/Applications/Mystery.app"
        target = self.root / self.path[1:]
        target.parent.mkdir(parents=True)
        self.contents.parent.rename(target)
        helper = self.bundle(target / "Contents/XPCServices/Read.xpc")
        dylib = self.root / "libFixture.dylib"
        cc = ["clang", "-arch", "arm64", "-mmacosx-version-min=12", "-x", "c", "-"]
        subprocess.run(cc + ["-dynamiclib", "-install_name", "@loader_path/libFixture.dylib",
                             "-o", dylib], input=b"int value(void){return 1;}", check=True)
        subprocess.run(cc + ["-x", "none", dylib, "-o", helper],
                       input=b"int value(void); int main(void){return value();}", check=True)
        before = helper.read_bytes()
        row = self.inspect()
        self.assertEqual(row["components"]["samples"], [
            dict(kind="xpc", name="Read.xpc", reason="missing-dependency", dependency=dylib.name)])
        dylib.rename(helper.with_name(dylib.name))
        self.assertEqual(self.inspect()["preflight"], "unknown")
        self.assertEqual(helper.read_bytes(), before)
