"""Read-only XPC inventory against disposable guest trees and real Mach-O shapes."""
import json
import os
from pathlib import Path
import plistlib
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_app_components import image, load
from test_macws_app_matrix import COMMAND, MODULES

with patch.object(sys, "path", [str(MODULES), *sys.path]):
    from macws_apps import services


APP = "/Users/mobile/Applications/Editor.app"
SAFARI = "/System/Volumes/Preboot/Cryptexes/App/System/Applications/Safari.app"
WEBKIT = "/System/Library/Frameworks/WebKit.framework/Versions/A"
PRIVATE = "/System/Library/PrivateFrameworks/Reader.framework/Versions/12"
OS_VOLUME = "/System/Volumes/Preboot/Cryptexes/OS"


def universal(arm64, arm64e):
    e = bytearray(arm64e)
    struct.pack_into("<I", e, 8, 0x80000002)
    table = struct.pack(">12I", 0xcafebabe, 2, 0x0100000c, 0, 48, len(arm64), 0,
                        0x0100000c, 0x80000002, 48 + len(arm64), len(e), 0)
    return table + arm64 + e


class ServiceInventory(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        system = self.root / "System/Library/CoreServices"
        system.mkdir(parents=True)
        (system / "SystemVersion.plist").write_bytes(plistlib.dumps(dict(ProductVersion="13.4")))

    def bundle(self, path, binary=None, **overrides):
        folder = self.root / path[1:] / "Contents"
        exe = folder / "MacOS/Worker"
        exe.parent.mkdir(parents=True)
        info = dict(CFBundleExecutable="Worker", CFBundleIdentifier="org.example.Repeated",
                    CFBundlePackageType="APPL" if path.endswith(".app") else "XPC!",
                    XPCService=dict(ServiceType="Application", RunLoopType="NSRunLoop",
                                    _MultipleInstances=True))
        info.update(overrides)
        (folder / "Info.plist").write_bytes(plistlib.dumps(info))
        exe.write_bytes(image() if binary is None else binary)
        exe.chmod(0o755)
        return exe

    def cryptex(self, version):
        framework = version.split("/Versions/")[0]
        link = self.root / framework[1:]
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to("../../../System/Cryptexes/OS" + framework)
        mount = self.root / "System/Cryptexes/OS"
        mount.parent.mkdir(parents=True, exist_ok=True)
        if not mount.is_symlink():
            mount.symlink_to("../.." + OS_VOLUME)
        self.bundle(OS_VOLUME + version + "/XPCServices/Echo.xpc")
        return link, mount

    def test_cryptex_pair_preserves_install_name_and_exact_physical_owner(self):
        self.bundle(APP, image(load(WEBKIT + "/WebKit"), load(PRIVATE + "/Reader")))
        for version in (WEBKIT, PRIVATE):
            self.cryptex(version)
            self.bundle(OS_VOLUME + version + "2/XPCServices/OtherVersion.xpc")
        report = services.inspect_services(self.root, APP)
        self.assertEqual([r["image"] for r in report["frameworks"]],
                         [WEBKIT + "/WebKit", PRIVATE + "/Reader"])
        for framework, service, name in zip(report["frameworks"], report["records"], [WEBKIT, PRIVATE]):
            self.assertEqual(framework["path"], OS_VOLUME + name)
            self.assertEqual(framework["storage"], "unknown-or-shared-cache")
            self.assertEqual(service["owner"], OS_VOLUME + name)
            self.assertEqual(service["path"], OS_VOLUME + name + "/XPCServices/Echo.xpc")
        self.assertEqual(len(report["records"]), 2)
        self.assertFalse(report["truncated"])

    def test_cryptex_rejects_substitutions_and_any_extra_link(self):
        first, second = self.cryptex(WEBKIT)
        request = WEBKIT + "/WebKit"
        self.bundle(OS_VOLUME + PRIVATE + "/XPCServices/Private.xpc")

        def check():
            result = services.inspect_framework(self.root, request)
            self.assertEqual(result["reason"], "unsafe-path")
            self.assertFalse(result["records"])

        for link, replacements in [
            (first, ["/System/Cryptexes/OS/System/Library/Frameworks/WebKit.framework",
                     "../../../System/Cryptexes/OS/System/Library/PrivateFrameworks/Reader.framework",
                     "../../../System/Cryptexes/OS/System/Library/Frameworks/./WebKit.framework",
                     "../../../System/Cryptexes/OS/System/Library/Frameworks/WebKit.framework/Versions/B"]),
            (second, [OS_VOLUME, "../../System/Volumes/Preboot/Cryptexes/App",
                      "../../System/Volumes/Preboot/Cryptexes/./OS", "../../" + OS_VOLUME[1:] + "/"])]:
            target = os.readlink(link)
            for replacement in replacements:
                with self.subTest(link=link.name, target=replacement):
                    link.unlink()
                    link.symlink_to(replacement)
                    check()
            link.unlink()
            link.symlink_to(target)
        second.unlink()
        second.mkdir()
        check()
        second.rmdir()
        second.symlink_to("../.." + OS_VOLUME)
        physical = self.root / OS_VOLUME[1:] / WEBKIT[1:]
        for link in (physical / "XPCServices", physical, physical.parents[1],
                     self.root / "System/Volumes", self.root / "System/Cryptexes",
                     self.root / "System/Library/Frameworks"):
            with self.subTest(link=link.name):
                target = self.root / "Redirected"
                link.rename(target)
                link.symlink_to(target)
                check()
                link.unlink()
                target.rename(link)
        self.assertEqual(len(services.inspect_framework(self.root, request)["records"]), 1)

    @unittest.skipIf(os.geteuid() == 0, "CLI requires an ordinary user")
    def test_cli_standalone_framework_is_never_inferred_as_app_dependency(self):
        self.cryptex(WEBKIT)
        self.cryptex(PRIVATE)
        self.bundle(APP, image(load(PRIVATE + "/Reader")))
        command = [sys.executable, "-I", "-B", COMMAND, "--modules", MODULES,
                   "--root", self.root, "--framework", WEBKIT + "/WebKit"]
        standalone = json.loads(subprocess.check_output(command, timeout=6))
        self.assertEqual(standalone["apps"], [])
        framework, = standalone["frameworks"]
        self.assertEqual(framework["acceptance"], "untested")
        self.assertEqual(framework["path"], OS_VOLUME + WEBKIT)
        self.assertEqual(framework["records"][0]["owner"], OS_VOLUME + WEBKIT)
        mixed = json.loads(subprocess.check_output(
            [*command, "--framework", WEBKIT + "/WebKit", "--services", APP], timeout=6))
        self.assertEqual(mixed["frameworks"], standalone["frameworks"])
        self.assertEqual([row["owner"] for row in mixed["apps"][0]["services"]["records"]],
                         [OS_VOLUME + PRIVATE])
        for requests in [[WEBKIT + "/NotWebKit"], [WEBKIT + "/../A/WebKit"],
                         [WEBKIT + "/WebKit"] + [APP] * 16,
                         [OS_VOLUME + WEBKIT + "/WebKit"],
                         [WEBKIT.split("/Versions")[0] + "/WebKit"],
                         [WEBKIT.replace("/A", "/Current") + "/WebKit"],
                         ["/Applications/WebKit.framework/Versions/A/WebKit"],
                         ["/System/Library/Other/WebKit.framework/Versions/A/WebKit"],
                         ["/System/Library/Frameworks/*.framework/Versions/A/*"]]:
            with self.subTest(path=requests[0]):
                result = subprocess.run([*command[:-1], *requests], capture_output=True, timeout=6)
                self.assertEqual(result.returncode, 2)
                self.assertFalse(result.stdout)

    def test_duplicate_ids_physical_versions_and_application_scope(self):
        self.bundle(APP)
        self.bundle(SAFARI)
        source = "/Contents/Frameworks/Lib.framework/Versions/"
        for version in ["A", "B"]:
            self.bundle(APP + source + version + "/XPCServices/Same.xpc")
        (self.root / (APP + source)[1:] / "Current").symlink_to("A")
        self.bundle(APP + "/Contents/Extensions/Editor.appex", XPCService={})
        self.bundle(APP + "/Contents/XPCServices/Same.xpc")
        self.bundle(SAFARI + "/Contents/XPCServices/Same.xpc")
        self.bundle(APP + "/Contents/Resources/Private.xpc")
        result = services.inspect_services(self.root, APP)
        self.assertFalse(result["truncated"])
        rows = result["records"]
        self.assertEqual([r["owner"] for r in rows], [APP, APP, APP + source + "A", APP + source + "B"])
        self.assertEqual(len({r["path"] for r in rows}), 4)
        self.assertEqual({r["identifier"] for r in rows}, {"org.example.Repeated"})
        self.assertTrue(all(r["reason"] is None for r in rows))
        self.assertEqual(rows[0]["source"], "application")
        self.assertEqual(rows[-1]["source"], "private-framework")
        self.assertEqual(rows[-1]["packageType"], "XPC!")
        self.assertEqual(rows[-1]["executable"], "Worker")
        self.assertEqual(rows[-1]["serviceType"], "Application")
        self.assertEqual(rows[-1]["runLoopType"], "NSRunLoop")
        self.assertTrue(rows[-1]["multipleInstances"])
        self.assertIsNone(rows[1]["multipleInstances"])
        self.assertIsNone(rows[1]["serviceType"])
        self.assertEqual(len(services.inspect_services(self.root, SAFARI)["records"]), 1)

    def test_system_framework_ownership_per_slice_even_with_cache_only_image(self):
        main = universal(image(load(WEBKIT + "/WebKit")),
                         image(load(PRIVATE + "/Reader"), load(WEBKIT + "/WebKit")))
        self.bundle(SAFARI, main)
        self.bundle(SAFARI + "/Contents/XPCServices/Sandbox.xpc")
        self.bundle(WEBKIT + "/XPCServices/Renderer.xpc", main)
        self.bundle(WEBKIT[:-1] + "B/XPCServices/Decoy.xpc")
        self.bundle(PRIVATE + "/XPCServices/Task.xpc", XPCService={"_MultipleInstances": False})
        (self.root / PRIVATE[1:] / "Reader").touch()
        result = services.inspect_services(self.root, SAFARI)
        web, private = result["frameworks"]
        self.assertEqual(web["architectures"], ["arm64", "arm64e"])
        self.assertEqual(web["storage"], "unknown-or-shared-cache")
        self.assertEqual(private["architectures"], ["arm64e"])
        self.assertEqual(private["storage"], "file")
        app, renderer, task = result["records"]
        self.assertEqual(app["owner"], SAFARI)
        self.assertEqual(renderer["owner"], WEBKIT)
        self.assertEqual(renderer["source"], "system-framework")
        self.assertEqual([s["architecture"] for s in renderer["slices"]], ["arm64", "arm64e"])
        self.assertEqual([s["linked"] for s in renderer["slices"]], [1, 2])
        self.assertEqual(task["owner"], PRIVATE)
        self.assertIs(task["multipleInstances"], False)
        self.assertFalse(result["truncated"])

    def test_no_transitive_weak_unversioned_aliased_or_escaping_loads(self):
        self.bundle(APP, image(load(WEBKIT + "/WebKit", 0x80000018),
                               load(WEBKIT + "/NotWebKit"),
                               load(WEBKIT.replace("/A", "/Current") + "/WebKit"),
                               load(WEBKIT.split("/Versions")[0] + "/WebKit"),
                               load(WEBKIT + "/../A/WebKit"),
                               load("@rpath/WebKit.framework/Versions/A/WebKit"),
                               load(PRIVATE + "/Reader")))
        self.bundle(APP + "/Contents/XPCServices/Worker.xpc", image(load(WEBKIT + "/WebKit")))
        self.bundle(WEBKIT + "/XPCServices/Unrequested.xpc")
        private = self.root / PRIVATE[1:]
        private.parent.mkdir(parents=True)
        private.symlink_to(self.root / WEBKIT[1:])
        report = services.inspect_services(self.root, APP)
        self.assertEqual(report["unresolvedFrameworks"], 4)
        self.assertEqual(report["frameworks"][0]["reason"], "unsafe-path")
        self.assertEqual([r["owner"] for r in report["records"]], [APP])
        private.unlink()
        missing = services.inspect_services(self.root, APP)["frameworks"][0]
        self.assertEqual(missing["reason"], "missing-file")

    def test_exact_nested_import_only_and_framework_image_redirects(self):
        inner = WEBKIT + "/Frameworks/Inner.framework/Versions/C"
        self.bundle(APP, image(load(inner + "/Inner")))
        self.bundle(WEBKIT + "/XPCServices/Outer.xpc")
        self.bundle(inner + "/XPCServices/Helper.xpc")
        result = services.inspect_services(self.root, APP)
        self.assertEqual([r["owner"] for r in result["records"]], [inner])
        path = self.root / inner[1:] / "Inner"
        path.symlink_to("XPCServices/Helper.xpc/Contents/MacOS/Worker")
        rejected = services.inspect_services(self.root, APP)
        self.assertEqual(rejected["frameworks"][0]["reason"], "unsafe-path")
        self.assertFalse(rejected["records"])

    def test_extensionkit_implicit_image_is_advisory_and_never_overrides_a_path(self):
        self.bundle(APP)
        for name in ("A.appex", "B.appex", "C.xpc", "D.appex"):
            binary = self.bundle(APP + "/Contents/Extensions/" + name)
            binary.rename(binary.with_name(name[0]))
            info = dict(CFBundleIdentifier="org.example.Ext", EXAppExtensionAttributes={})
            if name == "B.appex":
                info["CFBundleExecutable"] = "../B"
            if name == "D.appex":
                info["CFBundlePackageType"] = "APPL"
            (binary.parents[1] / "Info.plist").write_bytes(plistlib.dumps(info))
        rows = services.inspect_services(self.root, APP)["records"]
        self.assertEqual([r["reason"] for r in rows], [
            None, "invalid-executable", "invalid-package-type", "invalid-package-type"])
        self.assertIsNone(rows[0]["packageType"])
        self.assertEqual(rows[0]["executableSource"], "bundle-stem")
        self.assertEqual(rows[0]["executable"], "A")
        self.assertEqual(rows[0]["slices"][0]["architecture"], "arm64")

    def test_missing_rejected_and_unavailable_services(self):
        self.bundle(APP)
        base = APP + "/Contents/XPCServices/"
        self.bundle(base + "A.xpc", CFBundlePackageType="APPL")
        self.bundle(base + "B.xpc", CFBundleExecutable="../Worker")
        self.bundle(base + "C.xpc", CFBundleIdentifier=["bad"])
        self.bundle(base + "D.xpc", image(cpu=0x01000007))
        nonexec = self.bundle(base + "E.xpc")
        nonexec.chmod(0o644)
        self.bundle(base + "F.xpc").unlink()
        pipe = self.bundle(base + "G.xpc")
        pipe.unlink()
        os.mkfifo(pipe)
        link = self.bundle(base + "H.xpc")
        link.unlink()
        link.symlink_to(self.bundle("/Elsewhere/Hidden.xpc"))
        (link.parents[3] / "I.xpc").symlink_to(self.root / "Elsewhere/Hidden.xpc")
        self.bundle(base + "J.xpc", XPCService="wrong")
        rows = services.inspect_services(self.root, APP)["records"]
        self.assertEqual([r["reason"] for r in rows],
                         ["invalid-package-type", "invalid-executable", "invalid-identifier",
                          "no-arm64-image", "missing-execute-bit", "missing-file",
                          "unverified-image", "unsafe-path", "unsafe-path", "invalid-service-declaration"])
        self.assertNotIn("Hidden", json.dumps(rows))
        self.assertNotIn("../Worker", json.dumps(rows))
        self.assertEqual(nonexec.stat().st_mode & 0o777, 0o644)

    def test_bounded_and_interruptible(self):
        self.bundle(APP, image(load(WEBKIT + "/WebKit")))
        self.bundle(APP + "/Contents/XPCServices/Embedded.xpc")
        for i in range(4):
            self.bundle(WEBKIT + f"/XPCServices/{i}.xpc")
        with patch.object(services, "_MAX_SERVICES", 3):
            report = services.inspect_services(self.root, APP)
            self.assertTrue(report["truncated"])
            self.assertEqual(len(report["records"]), 3)
        with patch.object(services, "_MAX_SYSTEM_ENTRIES", 3):
            report = services.inspect_services(self.root, APP)
            self.assertTrue(report["truncated"])
            self.assertEqual(len(report["records"]), 1)
        with patch.object(services.os, "scandir", side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                services.inspect_services(self.root, APP)
        bad = services.inspect_services(self.root, "/Applications/../Elsewhere.app")
        self.assertEqual(bad["reason"], "invalid-path")
        self.assertFalse(bad["records"])

    @unittest.skipIf(os.geteuid() == 0, "CLI requires an ordinary user")
    def test_cli_is_opt_in_and_static_only(self):
        self.bundle(APP)
        self.bundle(APP + "/Contents/Extensions/Tool.appex")
        self.bundle(SAFARI, image(load(WEBKIT + "/WebKit")))
        self.bundle(WEBKIT + "/XPCServices/Renderer.xpc")

        def matrix(*flags):
            args = [sys.executable, "-I", "-B", COMMAND, "--modules", MODULES,
                    "--root", self.root, *flags, APP, SAFARI]
            return json.loads(subprocess.check_output(args, timeout=6))

        default = matrix()
        explicit = matrix("--services")
        self.assertEqual(explicit["scope"], "static-only")
        for row, expected in zip(explicit["apps"], [APP, WEBKIT]):
            self.assertEqual(row["acceptance"], "untested")
            self.assertEqual(row.pop("services")["records"][0]["owner"], expected)
        self.assertEqual(default, explicit)
