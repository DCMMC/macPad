"""Run the production Foundation catalog against disposable guest trees."""
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HOST = ROOT / "MacWSHost"
LAUNCH = HOST / "Launch"
HOSTD = ROOT / "macwshostd"


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "Apple Foundation required")
class HostAppCatalog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build = tempfile.TemporaryDirectory()
        cls.addClassCleanup(build.cleanup)
        cls.probe = Path(build.name) / "catalog"
        program = r"""
#import "MacWSAppCatalog.h"
#import "Applications/MacWSApplicationPath.h"
#import "MacWSHostLog.h"
#import "macws_control_protocol.h"
#include <stdio.h>

void HostLog(NSString *format, ...) { (void)format; }
int main(int argc, const char **argv) { @autoreleasepool {
    if (argc != 3 && argc != 4) return 2;
    NSString *query = @(argv[2]);
    NSMutableArray *apps = [NSMutableArray array];
    NSMutableDictionary *resolved = [NSMutableDictionary dictionary];
    NSArray *catalog = argc == 4 ? MacWSReadInstalledAppsForDocument(@(argv[1]), @(argv[3]))
                                 : MacWSReadInstalledApps(@(argv[1]));
    NSArray *filtered = MacWSMatchingApps(catalog, query);
    NSMutableDictionary *versions = [NSMutableDictionary dictionary];
    NSMutableDictionary *copies = [NSMutableDictionary dictionary];
    NSMutableDictionary *sources = [NSMutableDictionary dictionary];
    for (MacWSInstalledApp *app in catalog) {
        versions[app.guestPath] = app.version;
        copies[app.guestPath] = [MacWSOtherAppCopies(catalog, app.guestPath) valueForKey:@"guestPath"];
        NSURL *source = MacWSLocalInstallSource(app);
        if (source) sources[app.guestPath] = source.path;
    }
    for (MacWSInstalledApp *app in filtered) {
        [apps addObject:app.guestPath];
        resolved[app.guestPath] = ResolveExecutableRootPath(argv[1], app.guestPath.UTF8String, NULL)
            ?: NSNull.null;
    }
    NSMutableArray *shortcuts = [NSMutableArray array];
    for (MacWSAppShortcut *s in MacWSAppShortcuts()) {
        [shortcuts addObject:@[s.identifier, s.availabilityKey, @(s.requiresConfirmation),
            @(s.hiddenWhenUnavailable), @(MacWSIsAppShortcutURL(s.identifier)),
            [s titleForEnglish:YES], [s titleForEnglish:NO], s.symbol]];
    }
    NSDictionary *result = @{
        @"apps":apps, @"shortcuts":shortcuts, @"resolved":resolved,
        @"picker":@(MacWSShortcutNeedsPicker(filtered)), @"versions":versions,
        @"copies":copies, @"sources":sources,
        @"match":MacWSShortcutForQuery(query).identifier ?: @"",
        @"url":@(MacWSIsAppShortcutURL(query)),
    };
    NSData *data = [NSJSONSerialization dataWithJSONObject:result options:0 error:nil];
    fwrite(data.bytes, 1, data.length, stdout);
    return 0;
} }
"""
        subprocess.run(["clang", "-x", "objective-c", "-", "-fobjc-arc", "-Wall", "-Wextra",
                        "-Werror", "-I", str(LAUNCH), "-I", str(ROOT / "include"),
                        "-I", str(HOSTD), "-framework", "Foundation",
                        "-framework", "UniformTypeIdentifiers",
                        str(LAUNCH / "MacWSAppCatalog.m"), str(HOSTD / "Applications/MacWSApplicationPath.m"),
                        "-o", str(cls.probe)], input=program, text=True, check=True)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "guest"

    def catalog(self, query="", document=None):
        args = [self.probe, self.root, query]
        if document is not None:
            args.append(document)
        return json.loads(subprocess.check_output(args, timeout=5))

    def bundle(self, path, **metadata):
        contents = self.root / path / "Contents"
        binary = contents / "MacOS" / "App Binary"
        binary.parent.mkdir(parents=True)
        binary.touch(mode=0o755)
        info = {"CFBundleExecutable": binary.name, **metadata}
        (contents / "Info.plist").write_bytes(plistlib.dumps(info, fmt=plistlib.FMT_BINARY))
        return contents

    def test_system_and_user_apps_with_the_same_name_stay_distinct(self):
        roots = ["System/Applications", "System/Applications/Utilities", "Users/mobile/Applications"]
        paths = [root + "/Reader.app" for root in roots]
        for path in paths:
            self.bundle(path)
        self.bundle("System/Applications/Utilities/More/Reader.app")
        results = self.catalog("reader")
        self.assertEqual(results["apps"], sorted("/" + p for p in paths))
        for path in results["apps"]:
            self.assertEqual(results["resolved"][path], path + "/Contents/MacOS/App Binary")

    def test_open_with_exact_before_family_preserves_search_and_duplicate_paths(self):
        self.bundle("Applications/A.app", CFBundleDocumentTypes=[{"LSItemContentTypes": ["public.data"]}])
        self.bundle("Applications/B.app", CFBundleDocumentTypes=[{"LSItemContentTypes": ["public.image"]}])
        self.bundle("Applications/Reader.app", CFBundleDocumentTypes=[{"CFBundleTypeExtensions": ["PNG"]}])
        self.bundle("Users/mobile/Applications/Reader.app", CFBundleDocumentTypes=[
            {"CFBundleTypeRole": "Viewer", "LSItemContentTypes": ["public.png"]}])
        paths = self.catalog()["apps"]
        for name in ["README", "photo.png.zip", "archive.unrelated"]:
            self.assertEqual(self.catalog(document=name)["apps"], paths)
        self.assertEqual(self.catalog(document="photo.PnG")["apps"], paths[2:] + paths[1::-1])
        self.assertEqual(self.catalog("reader", "photo.png")["apps"], paths[2:])

    def test_open_with_requires_matching_local_type_and_valid_handler(self):
        uti = "org.example.custom"
        handler = {"LSItemContentTypes": [uti]}
        declaration = {"UTTypeIdentifier": uti,
                       "UTTypeTagSpecification": {"public.filename-extension": "custom"}}
        for i, bad in enumerate([False, [7], [{}], [dict(handler, CFBundleTypeRole="None")],
                                 [dict(handler, LSHandlerRank="None")], [{"CFBundleTypeExtensions": ["*"]}],
                                 [{"LSItemContentTypes": uti, "CFBundleTypeExtensions": ["custom"]}],
                                 [{"LSItemContentTypes": [False, {}, []]}]]):
            self.bundle(f"Applications/A{i}.app", CFBundleDocumentTypes=bad,
                        UTExportedTypeDeclarations=[declaration])
        self.bundle("Applications/B.app", CFBundleDocumentTypes=[handler],
                    UTImportedTypeDeclarations=[0, {"UTTypeIdentifier": uti, "UTTypeTagSpecification": []}])
        self.bundle("Applications/C.app", CFBundleDocumentTypes=[handler],
                    UTImportedTypeDeclarations=[declaration])
        declaration["UTTypeTagSpecification"]["public.filename-extension"] = [0, "CUSTOM"]
        self.bundle("Applications/D.app", CFBundleDocumentTypes=[handler],
                    UTExportedTypeDeclarations=[declaration])
        paths = self.catalog()["apps"]
        self.assertEqual(self.catalog(document="sample.custom")["apps"], paths[-2:] + paths[:-2])

    def test_pinned_shortcuts_and_online_confirmation(self):
        shortcuts = self.catalog()["shortcuts"]
        self.assertEqual([row[0] for row in shortcuts],
                         ["glassdemo", "terminal", "activity-monitor", "finder", "vscode",
                          "system-settings", "maps", "weather", "sublime", "steam",
                          "cs2", "cs2-online", "amadine", "word", "excel", "powerpoint"])
        for name, key, confirm, hide, url, en, zh, symbol in shortcuts:
            self.assertTrue(en and zh and symbol)
            self.assertEqual(key, name.replace("-", "_") + "_available")
            self.assertEqual(confirm, name == "cs2-online")
            self.assertEqual(hide, name in ("cs2", "cs2-online"))
            self.assertEqual(url, not confirm)
        self.assertTrue(self.catalog("asphalt")["url"])
        for query, expected in [("cs2-online", ""), ("Counter-Strike 2 (Online Preview)", ""),
                                ("Counter Strike 2", "cs2"), (" PPT ", "powerpoint"),
                                ("VS code", "vscode"), ("终端", "terminal"), ("天气", "weather"),
                                ("Other Terminal", ""), ("/Applications/Steam Tools.app", "")]:
            with self.subTest(query=query):
                result = self.catalog(query)
                self.assertEqual(result["match"], expected)
                self.assertFalse(result["url"])

    def test_all_roots_duplicate_names_search_exact_launch_and_rescan(self):
        path = "Applications/Steam Tools.app"
        user = "Users/root/" + path
        mobile = "Users/mobile/" + path
        self.assertEqual(self.catalog()["apps"], [])
        app = self.bundle(path, CFBundleName="游戏助手", CFBundleIdentifier="com.example.Tool")
        self.bundle(user, CFBundleDisplayName="Steam", CFBundleName=1337)
        self.bundle(mobile, CFBundleIdentifier="com.example.Mobile")
        result = self.catalog("tools")
        paths = ["/" + name for name in (path, mobile, user)]
        self.assertEqual(result["apps"], paths)
        self.assertEqual(result["resolved"], {p: p + "/Contents/MacOS/App Binary" for p in paths})
        self.assertEqual(self.catalog("example.mobile")["apps"], ["/" + mobile])
        for query in ["助手", "EXAMPLE.tool"]:
            self.assertEqual(self.catalog(query)["apps"], ["/" + path])
        self.assertEqual(self.catalog("Steam Tools")["match"], "")
        (app / "Info.plist").unlink()
        self.assertEqual(self.catalog()["apps"], ["/" + mobile, "/" + user])

    def test_shortcut_alias_and_library_copy_are_disambiguated_by_path(self):
        regular = "/Applications/Visual Studio Code.app"
        user = "/Users/mobile/Applications/Visual Studio Code.app"
        self.bundle(regular[1:], CFBundleShortVersionString="1.2")
        self.assertFalse(self.catalog("vscode")["picker"])
        self.bundle(user[1:], CFBundleVersion="567")
        for alias in ("VS Code", "vscode", "code", "visual studio"):
            result = self.catalog(alias)
            self.assertEqual(result["apps"], [regular, user])
            self.assertTrue(result["picker"])
            self.assertEqual(result["versions"], {regular: "1.2", user: "567"})
        shutil.rmtree(self.root / regular[1:])
        self.assertTrue(self.catalog("VS Code")["picker"])
        self.assertEqual(self.catalog("567")["apps"], [user])

    def test_alternatives_do_not_use_fuzzy_names_or_privileged_sources(self):
        original = "/Users/mobile/Applications/Editor.app"
        workspace = "/Applications/Editor (older).app"
        second = "/Users/mobile/Applications/Renamed.app"
        for path in (original, workspace, second, "/System/Applications/Editor.app",
                     "/Users/root/Applications/Editor.app"):
            self.bundle(path[1:], CFBundleIdentifier="test.editor", CFBundleShortVersionString="1.0")
        self.bundle("Applications/Editor.app", CFBundleIdentifier="test.editor.extra")
        self.bundle("Applications/Invalid.app", CFBundleIdentifier=["test.editor"])
        self.bundle("Applications/Space.app", CFBundleIdentifier=" test.editor")
        self.bundle("Applications/Bad.app", CFBundleIdentifier="test.editor\n", CFBundleVersion="bad\nversion")
        self.bundle("Applications/Absent.app")
        result = self.catalog()
        self.assertEqual(result["copies"][original], [workspace, second])
        self.assertEqual(result["versions"]["/Applications/Bad.app"], "")
        for name in ("Editor", "Invalid", "Space", "Bad", "Absent"):
            self.assertEqual(result["copies"]["/Applications/" + name + ".app"], [])
        self.assertEqual(result["sources"][workspace], "/var/mnt/rootfs" + workspace)
        self.assertTrue(all(p.startswith("/Applications/") for p in result["sources"]))
        shutil.rmtree(self.root / workspace[1:])
        self.assertEqual(self.catalog()["copies"][original], [second])

    def test_discovery_skips_malformed_hidden_nested_and_linked_bundles(self):
        self.bundle("Applications/.staged.app")
        self.bundle("Users/mobile/Applications/.macpad-import-123/Stage.app")
        self.bundle("Applications/Folder/Helper.app")
        self.bundle("Applications/bad.app", CFBundleExecutable=["array"])
        self.bundle("Applications/nonleaf.app", CFBundleExecutable="../MacOS/App Binary")
        self.bundle("Applications/missing.app", CFBundleExecutable="Missing")
        app = self.bundle("Applications/No Mode.app")
        (app / "MacOS/App Binary").chmod(0o644)
        outside = self.bundle("Elsewhere/Other.app")
        (self.root / "Applications/Link.app").symlink_to(outside.parent)
        linked = self.bundle("Applications/Linked Binary.app")
        (linked / "MacOS/App Binary").unlink()
        (linked / "MacOS/App Binary").symlink_to(outside / "MacOS/App Binary")
        (self.bundle("Applications/Oversized.app") / "Info.plist").write_bytes(b"x" * 4194305)
        self.assertEqual(self.catalog()["apps"], [])

    def test_mobile_redirects_and_blocking_manifest_do_not_hide_valid_siblings(self):
        base = "Users/mobile/Applications/"
        original = self.bundle(base + "工具 App.app")
        (original.parent.parent / "Alias.app").symlink_to(original.parent)
        for component in ("Contents", "Contents/MacOS", "Contents/MacOS/App Binary"):
            alias = self.bundle(base + component.split("/")[-1] + ".app").parent / component
            if alias.is_dir():
                shutil.rmtree(alias)
            else:
                alias.unlink()
            alias.symlink_to(original.parent / component)
        pipe = self.bundle(base + "Pipe.app") / "Info.plist"
        pipe.unlink()
        os.mkfifo(pipe)
        expected = "/" + base + "工具 App.app"
        result = self.catalog()
        self.assertEqual(result["apps"], [expected])
        self.assertEqual(result["resolved"], {expected: expected + "/Contents/MacOS/App Binary"})

    def test_no_parent_link_or_blocking_manifest(self):
        outside = self.bundle("Elsewhere/root/Applications/Example.app")
        self.bundle("Elsewhere/mobile/Applications/Example.app")
        (self.root / "Users").symlink_to(self.root / "Elsewhere")
        manifest = self.bundle("Applications/Linked.app") / "Info.plist"
        manifest.unlink()
        manifest.symlink_to(outside / "Info.plist")
        pipe = self.bundle("Applications/Pipe.app") / "Info.plist"
        pipe.unlink()
        os.mkfifo(pipe)
        self.assertEqual(self.catalog()["apps"], [])


class HostAppCatalogWiring(unittest.TestCase):
    def test_installer_and_picker_use_exact_path_window_transaction(self):
        source = (HOST / "main.m").read_text()
        self.assertIn("if ([MacWSAppInstaller handlesURL:url])", source)
        self.assertEqual(source.count("[weakSelf openGuestAppPath:guestPath]"), 2)
        self.assertIn("if (ready) [self runOperation:@MACWS_CONTROL_OP_LAUNCH_PATH", source)
        launch = source.split("- (void)runOperation:", 1)[1].split("- (void)primaryAction", 1)[0]
        self.assertIn("@MACWS_CONTROL_OP_LAUNCH_PATH", launch)
        self.assertIn("if (ok && (pathLaunch ||", launch)
        self.assertIn('reply[@"launched_app_pid"]', launch)
        self.assertIn("self->_pendingApplicationWindowPID = launchedPID;", launch)
        self.assertIn("[self schedulePendingApplicationWindowRetry];", launch)
        self.assertIn("[self->_metalView requestStreamWindowList];", launch)

    def test_recovery_requires_explicit_action_and_retains_import_boundary(self):
        source = (HOST / "main.m").read_text()
        action = source.split("- (void)offerLaunchRecovery:")[1].split("- (void)showInstalledApps")[0]
        self.assertIn("MacWSOtherAppCopies(apps, path)", action)
        self.assertIn("presentBackupsFrom:owner query:path.lastPathComponent", action)
        self.assertNotIn("launchApplicationIdentifier:", action)
        picker = (LAUNCH / "MacWSAppCatalogPicker.m").read_text()
        copy = picker.split("- (void)importWorkspaceCopy:")[1].split("- (void)openSelectedPath:")[0]
        self.assertIn("MacWSLocalInstallSource(app)", copy)
        self.assertIn("MacWSAppInstaller presentFrom:parent sourceURL:source", copy)
        self.assertNotIn("open(path)", copy)
        self.assertIn("MacWSShortcutNeedsPicker(MacWSMatchingApps(apps, query))", source)
        self.assertIn("search != owner->_appSearchRevision", source)

    def test_catalog_io_is_explicit_and_off_main_queue(self):
        code = (LAUNCH / "MacWSAppCatalogPicker.m").read_text()
        begin = code.index("dispatch_async(dispatch_get_global_queue(")
        scan = code.index("MacWSReadInstalledApps(")
        finish = code.index("dispatch_async(dispatch_get_main_queue()")
        self.assertLess(begin, scan)
        self.assertTrue(begin < code.index("MacWSReadInstalledAppsForDocument(") < finish)
        self.assertLess(scan, finish)
        self.assertNotIn("MacWSReadInstalledApps(", (HOST / "main.m").read_text())
        self.assertIn("open(path)", code.split("didSelectRowAtIndexPath:", 1)[1])
