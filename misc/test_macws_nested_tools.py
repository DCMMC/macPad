"""Nested loose tools share the existing inspection and import budgets."""
import os
import plistlib
import shutil
import stat
import subprocess
import sys
import unittest
from unittest.mock import patch
import zipfile

if __package__:
    from . import test_macws_apps_install as fixtures
    from .test_app_components import image, load
    from .test_app_bundle_plugins import image as plugin_image
else:
    import test_macws_apps_install as fixtures
    from test_app_components import image, load
    from test_app_bundle_plugins import image as plugin_image

from macws_apps import components, inspection, install, services


class NestedTools(fixtures.Guest):
    def setUp(self):
        super().setUp()
        self.app = self.apps / "Editor.app"
        self.path = "/Users/mobile/Applications/Editor.app"
        self.contents = self.app / "Contents"
        self.main = self.tool("MacOS/Editor")
        info = dict(CFBundleExecutable="Editor", CFBundleIdentifier="org.example.editor",
                    CFBundlePackageType="APPL")
        (self.contents / "Info.plist").write_bytes(plistlib.dumps(info))

    def tool(self, path, data=None):
        target = self.contents / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(image() if data is None else data)
        target.chmod(0o755)
        return target

    def inspect(self):
        row = inspection.inspect_row(self.root, "13.4", self.path)
        self.assertEqual(row["acceptance"], "untested")
        return row["components"]

    def pages(self):
        return install._component_pages(self.app, self.main.name, self.app.name, set())[0]

    def test_shared_support_bin_is_a_tool_root_not_an_application_library(self):
        helper = self.tool("SharedSupport/bin/Worker", image(load("@loader_path/Lib.dylib")))
        self.tool("SharedSupport/bin/subdir/Tool")
        self.tool("SharedSupport/bin/Unavailable.xpc/Contents/MacOS/Unavailable")
        self.tool("SharedSupport/Resources/Script")
        self.tool("SharedSupport/bin/README", b"data")
        helper.with_name("Alias").symlink_to("Worker")
        report = self.inspect()
        self.assertEqual((report["count"], report["attention"]), (2, 1))
        self.assertEqual(report["samples"][0]["name"], "Worker")
        helper.with_name("Lib.dylib").touch()
        self.assertEqual(self.inspect()["attention"], 0)
        with patch.object(install, "verify_stream", return_value=True):
            self.assertEqual(self.pages()["matched"], 2)
        with patch.object(components, "_MAX_COMPONENTS", 1):
            self.assertTrue(self.pages()["truncated"])
        os.rename(helper.parent, helper.parent.with_name("Saved"))
        helper.parent.symlink_to("Saved")
        self.assertEqual(self.inspect()["count"], 0)

    def test_large_support_bin_cannot_displace_existing_nested_helpers(self):
        original = self.tool("Helpers/bin/Worker")
        for index in range(8):
            self.tool(f"SharedSupport/bin/Tool{index}")
        with patch.object(components, "_MAX_ENTRIES", 8), \
                patch.object(install, "verify_stream", return_value=True) as check:
            report = self.pages()
            self.assertTrue(report["truncated"])
            self.assertEqual(report["matched"], 1)
            check.assert_called_once()
            self.assertTrue(os.path.samestat(check.call_args.args[1], original.stat()))

    def test_nested_loader_identity_and_advisory_results(self):
        helper = self.tool("MacOS/bin/codec/Decoder", image(load("@loader_path/Private.dylib")))
        self.main.with_name("Private.dylib").touch()
        self.tool("Helpers/Converters/Legacy", image(cpu=0x01000007))
        self.tool("Library/LaunchServices/group/New", image(minimum=0x0f0000))
        self.tool("Frameworks/Lib.framework/Versions/A/Helpers/bin/Other")
        findings = self.inspect()
        self.assertEqual(findings["kinds"]["helper"], 4)
        self.assertFalse(findings["truncated"])
        self.assertEqual({(x["name"], x["reason"]) for x in findings["samples"]},
                         {("Legacy", "no-arm64-image"), ("New", "requires-newer-macos"),
                          ("Decoder", "missing-dependency")})
        helper.with_name("Private.dylib").touch()
        self.assertEqual(self.inspect()["attention"], 2)

    def test_aliases_special_files_resources_and_bundles_are_not_loose_tools(self):
        outside = self.tool("Resources/ignore")
        self.tool("MacOS/bin/fake.app/Contents/MacOS/Fake")
        self.tool("MacOS/bin/fake.xpc/Contents/MacOS/Fake")
        self.tool("MacOS/bin/Data.bundle/Worker")
        self.tool("MacOS/bin/.cache/Worker")
        self.tool("MacOS/bin/ReSourCes/Worker")
        self.tool("MacOS/bin/locale.lproj/Worker")
        self.tool("MacOS/bin/Unexpected.plugin/Worker")
        self.tool("MacOS/bin/Group.custom/Contents/MacOS/Worker")
        self.tool("MacOS/bin/Old.macws-preload-backup")
        self.tool("MacOS/bin/Readme", b"plain text")
        self.tool("MacOS/bin/Library", plugin_image(6))
        folder = self.contents / "MacOS/bin"
        (folder / "link").symlink_to(outside)
        (folder / "child").symlink_to(outside.parent)
        (folder / "loop").symlink_to(folder)
        os.mkfifo(folder / "pipe")
        os.link(self.main, folder / "alias")
        self.assertEqual(self.inspect()["count"], 0)
        self.assertEqual(services.inspect_services(self.root, self.path)["records"], [])
        os.link(outside, folder / "shared")
        with patch.object(install, "verify_stream", side_effect=AssertionError("unexpected read")):
            self.assertTrue(self.pages()["truncated"])
        self.assertEqual(self.inspect()["count"], 0)

    def test_replaced_missing_and_unreadable_directories_remain_partial(self):
        original = components.directory
        for case in ("replacement", "link", "missing", "unreadable", "interrupt"):
            folder = self.tool("MacOS/" + case + "/Tool").parent

            def change(base, *parts):
                if parts == ("MacOS", case):
                    if case == "interrupt":
                        raise InterruptedError
                    if case == "unreadable":
                        raise PermissionError
                    retired = self.tmp / case
                    folder.rename(retired)
                    if case == "replacement":
                        self.tool("MacOS/" + case + "/Other")
                    if case == "link":
                        folder.symlink_to(retired)
                return original(base, *parts)

            with self.subTest(case=case), patch.object(components, "directory", change):
                if case == "interrupt":
                    with self.assertRaises(InterruptedError):
                        self.inspect()
                else:
                    report = self.inspect()
                    self.assertTrue(report["truncated"])
                    self.assertEqual(report["count"], 0)
            if folder.is_symlink():
                folder.unlink()
            elif folder.exists():
                shutil.rmtree(folder)

    def test_existing_helpers_and_plugins_keep_priority_and_one_byte_budget(self):
        direct = self.tool("MacOS/Last")
        plugin = self.tool("PlugIns/Extra.view/Contents/MacOS/Tool", plugin_image())
        (plugin.parents[1] / "Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": "Tool"}))
        self.tool("Helpers/A/B/Nested")
        with patch.object(components, "_MAX_COMPONENTS", 2):
            report = self.inspect()
            self.assertTrue(report["truncated"])
            self.assertEqual((report["kinds"]["helper"], report["kinds"]["plugin"]), (1, 1))
        size = direct.stat().st_size + plugin.stat().st_size
        with patch.object(install, "COMPONENT_BYTES", size), patch.object(install, "verify_stream",
                                                                         return_value=True) as check:
            report = self.pages()
            self.assertEqual(check.call_count, 2)
            self.assertEqual(report["samples"], ["Nested"])
            self.assertEqual((report["matched"], report["unchecked"]), (2, 1))

    def test_stable_selection_and_shared_entry_and_depth_limits(self):
        self.tool("MacOS/Pack/Z")
        first = self.tool("MacOS/Pack/A")
        self.tool("MacOS/Pack/More/Other")
        with patch.object(components, "_MAX_ENTRIES", 4):
            # Editor and Pack consume two. Refuse an arbitrary subset of three.
            report = self.pages()
            self.assertTrue(report["truncated"])
            self.assertEqual(report["matched"] + report["unchecked"], 0)
        with patch.object(components, "_MAX_TOOL_DEPTH", 1):
            report = self.inspect()
            self.assertEqual(report["count"], 2)
            self.assertTrue(report["truncated"])
        with patch.object(components, "_MAX_COMPONENTS", 1), \
                patch.object(install, "verify_stream", return_value=True) as check:
            report = self.pages()
            self.assertTrue(report["truncated"])
            self.assertTrue(os.path.samestat(check.call_args.args[1], first.stat()))

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "Apple compiler required")
    def test_zip_provenance_applies_only_to_checked_nested_tools(self):
        source = self.tmp / "input"
        subprocess.run(["clang", "-arch", "arm64", "-mmacosx-version-min=12", "-x", "c", "-",
                        "-o", source], input=b"int main(void) { return 0; }", check=True)
        binary = source.read_bytes()
        manifest = (self.contents / "Info.plist").read_bytes()
        with zipfile.ZipFile(self.zip, "w") as z:
            z.writestr("Demo.app/Contents/Info.plist", manifest)
            z.write(source, "Demo.app/Contents/MacOS/Editor")
            for name in ("bin/codecs/Tool", "bin/other/Tool", "bin/Resources/Tool", "bin/Bad"):
                entry = zipfile.ZipInfo("Demo.app/Contents/MacOS/" + name)
                if name == "bin/other/Tool":
                    entry.create_system, entry.external_attr = 3, (stat.S_IFREG | 0o644) << 16
                else:
                    entry.create_system, entry.external_attr = 0, 32
                z.writestr(entry, image() if name == "bin/Bad" else binary)
        before = self.zip.read_bytes()
        preview = install.install(self.zip, self.root, preview=True)
        self.assertEqual(preview["restoredExecutables"], 1)
        result = install.install(self.zip, self.root)
        self.assertEqual(result["codePages"], preview["codePages"])
        self.assertEqual(result["restoredExecutables"], 1)
        folder = self.apps / "Demo.app/Contents/MacOS/bin"
        for path in ("codecs/Tool", "other/Tool", "Resources/Tool", "Bad"):
            self.assertEqual(stat.S_IMODE((folder / path).stat().st_mode),
                             0o744 if path == "codecs/Tool" else 0o644)
        self.assertEqual((folder / "codecs/Tool").read_bytes(), binary)
        self.assertTrue(install.install(self.zip, self.root, offer_update=True)["alreadyInstalled"])
        self.assertEqual(self.zip.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
