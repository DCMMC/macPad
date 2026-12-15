"""Declared, in-process plug-ins are advisory data, never launch targets."""
from pathlib import Path
import os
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
from macws_apps import bundle, components, inspection, install, services
sys.path.pop(0)


def image(kind=8, *loads, cpu=0x0100000c, minimum=0x0c0000):
    commands = struct.pack("<6I", 0x32, 24, 1, minimum, 0, 0)
    for path in loads:
        text = path.encode() + b"\0"
        size = (24 + len(text) + 7) & ~7
        commands += struct.pack("<6I", 0xc, size, 24, 0, 0, 0) + text.ljust(size - 24, b"\0")
    return struct.pack("<8I", 0xfeedfacf, cpu, 0, kind, 1 + len(loads), len(commands), 0, 0) + commands


class BundlePlugins(unittest.TestCase):
    path = "/Applications/Demo.app"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.app = self.root / self.path[1:]
        self.main = self.make(self.app, image(2))
        self.plugins = self.app / "Contents/PlugIns"
        self.plugins.mkdir()

    def make(self, folder, data):
        target = folder / "Contents/MacOS/Declared"
        target.parent.mkdir(parents=True)
        (folder / "Contents/Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": target.name}))
        target.write_bytes(data)
        target.chmod(0o755)
        return target

    def inspect(self):
        row = inspection.inspect_row(self.root, "13.4", self.path)
        self.assertEqual(row["acceptance"], "untested")
        return row["components"]

    def test_arbitrary_named_plugins_do_not_become_xpc_services_or_main_apps(self):
        self.make(self.plugins / "BasicAndSci.calcview", image())
        self.make(self.plugins / "Hexadecimal.calcview", image(minimum=0x0e0000))
        self.make(self.plugins / "Old.custom", image(cpu=0x01000007))
        result = self.inspect()
        self.assertEqual(result["count"], 3)
        self.assertEqual(result["kinds"]["plugin"], 3)
        self.assertEqual({row["reason"] for row in result["samples"]},
                         {"requires-newer-macos", "no-arm64-image"})
        self.assertEqual(services.inspect_services(self.root, self.path)["records"], [])
        self.main.write_bytes(image())
        with self.assertRaises(ValueError):
            bundle.inspect(self.app, "13.4")
        self.assertEqual(inspection.inspect_row(self.root, "13.4", self.path)["preflight"], "unavailable")

    def test_no_stem_fallback_resources_nested_locations_or_links(self):
        self.make(self.plugins / "Data.bundle", b"not a Mach-O file")
        self.make(self.plugins / "Tool.custom", image(2))
        self.make(self.plugins / "Shared.bundle", image(6))
        self.make(self.app / "Contents/Resources/Extra.plugin", image())
        self.make(self.app / "Contents/Frameworks/Other.framework/PlugIns/Nested.calcview", image())
        stem = self.make(self.plugins / "Declared.plugin", image())
        (stem.parents[1] / "Info.plist").write_bytes(plistlib.dumps({}))
        outside = self.make(self.root / "External.other", image())
        (self.plugins / "Alias.some").symlink_to(self.root / "External.other")
        for name in ("soft", "hard", "fifo"):
            path = self.make(self.plugins / f"{name}.plugin", image())
            path.unlink()
            if name == "soft":
                path.symlink_to(outside)
            elif name == "hard":
                os.link(outside, path)
            else:
                os.mkfifo(path)
        self.assertEqual(self.inspect()["count"], 0)
        with patch.object(install, "verify_stream", side_effect=AssertionError("data resource")):
            pages, restored = install._component_pages(self.app, self.main.name, self.app.name, set())
        self.assertEqual((pages["unchecked"], restored), (0, 0))

    def test_principal_image_may_be_a_dylib_but_never_the_main_executable(self):
        path = self.make(self.plugins / "Example.view", image(6))
        info = {"CFBundleExecutable": path.name, "CFBundlePackageType": "BNDL"}
        manifest = path.parents[1] / "Info.plist"
        for principal, expected in ((None, 0), (" ", 0), ("ViewController", 1)):
            if principal is not None:
                info["NSPrincipalClass"] = principal
            manifest.write_bytes(plistlib.dumps(info))
            self.assertEqual(self.inspect()["count"], expected)
        info["CFBundlePackageType"] = "APPL"
        manifest.write_bytes(plistlib.dumps(info))
        self.assertEqual(self.inspect()["count"], 0)
        with path.open("rb") as stream, self.assertRaises(ValueError):
            bundle._inspect_slice(stream, 0, path.stat().st_size)

    def test_import_tokens_distinguish_host_plugin_and_helper(self):
        self.main.with_name("Host.dylib").touch()
        plugin = self.make(self.plugins / "A.plugin",
                           image(8, "@executable_path/Host.dylib", "@loader_path/Local.dylib"))
        plugin.with_name("Local.dylib").touch()
        helper = self.make(self.plugins / "B.appex", image(2, "@executable_path/Host.dylib"))
        self.assertEqual(self.inspect()["samples"], [
            dict(kind="extension", name="B.appex", reason="missing-dependency", dependency="Host.dylib")])
        helper.with_name("Host.dylib").touch()
        self.assertEqual(self.inspect()["attention"], 0)
        plugin.with_name("Local.dylib").unlink()
        self.assertEqual(self.inspect()["samples"], [
            dict(kind="plugin", name="A.plugin", reason="missing-dependency", dependency="Local.dylib")])

    def test_helpers_keep_priority_in_both_budgets(self):
        plugin = self.make(self.plugins / "A.unknown", image())
        tool = self.make(self.app / "Contents/Helpers/Last.app", image(2))
        with patch.object(components, "_MAX_COMPONENTS", 1):
            report = self.inspect()
            self.assertTrue(report["truncated"])
            self.assertEqual(report["kinds"]["helper"], 1)
            self.assertEqual(report["count"], 1)
        with patch.object(install, "COMPONENT_BYTES", tool.stat().st_size), \
                patch.object(install, "verify_stream", return_value=True) as verify:
            pages, _ = install._component_pages(self.app, self.main.name, self.app.name, set())
        self.assertEqual(verify.call_count, 1)
        self.assertTrue(os.path.samestat(verify.call_args.args[1], tool.stat()))
        self.assertEqual(pages["samples"], [plugin.parents[2].name])
        self.assertEqual(pages["unchecked"], 1)

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "Apple tools required")
    def test_compiled_bundles_are_read_only_even_with_dos_zip_mode_provenance(self):
        missing = set()
        children = []
        for name, flag in (("GenericPlugin", "-bundle"), ("GenericView", "-dynamiclib")):
            path = self.make(self.plugins / (name + ".calcview"), b"")
            (path.parents[1] / "Info.plist").write_bytes(plistlib.dumps(
                dict(CFBundleExecutable=path.name, CFBundlePackageType="BNDL", NSPrincipalClass=name)))
            subprocess.run(["clang", "-arch", "arm64", "-mmacosx-version-min=12", flag,
                            "-x", "c", "-", "-o", path], input=b"int value(void) { return 1; }", check=True)
            path.chmod(0o644)
            missing.add(path.relative_to(self.app.parent).as_posix())
            children.append((path, path.read_bytes()))
        with patch.object(os, "fchmod", side_effect=AssertionError("unexpected chmod")), \
                patch.object(install, "_native_tool", side_effect=AssertionError("mode repair")):
            report = self.inspect()
            pages, restored = install._component_pages(self.app, self.main.name, self.app.name, missing)
        self.assertEqual((report["count"], report["attention"]), (2, 0))
        self.assertEqual((pages["matched"], pages["unchecked"], restored), (2, 0, 0))
        for path, data in children:
            self.assertEqual(path.read_bytes(), data)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o644)


if __name__ == "__main__":
    unittest.main()
