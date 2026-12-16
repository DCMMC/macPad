"""Exercise the actual bundle resolver and Steam control dispatch with local fixtures."""
import os
import fcntl
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import unittest

ROOT = Path(__file__).resolve().parents[1]
HOSTD = ROOT / "macwshostd"


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "Foundation required")
class ApplicationPathTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build = tempfile.TemporaryDirectory()
        cls.addClassCleanup(build.cleanup)
        cls.probe = Path(build.name) / "resolve"
        program = r"""
#import "Applications/MacWSApplicationPath.h"
#import "MacWSHostLog.h"
#include <stdio.h>
#include <unistd.h>
#include <string.h>
void HostLog(NSString *format, ...) { (void)format; }
int main(int argc, const char **argv) { @autoreleasepool {
    if (argc == 4) {
        NSString *app = MacWSReadDocumentHandler(argv[1], @(argv[2]), @(argv[3]));
        if (app) puts(app.UTF8String);
        return app ? 0 : 1;
    }
    if (argc != 3) return 2;
    NSString *message = @"stale";
    NSString *path = ResolveExecutableRootPath(argv[1], argv[2], &message);
    if ([path hasPrefix:@"/Users/mobile/Applications/"]) {
        int library = MacWSLockUserApplication(argv[1], path, &message);
        if (library >= 0) close(library);
        else path = nil;
    }
    if ((path && message) || (!path && (!message.length || [message isEqual:@"stale"]))) return 3;
    printf("%s\n", (path ?: message).UTF8String);
    return path ? 0 : 1;
} }
"""
        subprocess.run(["clang", "-x", "objective-c", "-", "-I", str(HOSTD), "-fobjc-arc",
                        "-Wall", "-Wextra", "-Werror", "-framework", "Foundation",
                        str(HOSTD / "Applications/MacWSApplicationPath.m"), "-o", str(cls.probe)],
                       input=program, text=True, check=True)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "root"
        self.contents = self.root / "Applications/工具 App.app/Contents"
        self.launcher = self.contents / "MacOS/工具 Launcher"
        self.launcher.parent.mkdir(parents=True)
        self.launcher.touch(mode=0o755)
        self.plist = self.contents / "Info.plist"
        self.app = "/Applications/工具 App.app"

    def resolve(self, arg, expected=None):
        result = subprocess.run([self.probe, self.root, arg], capture_output=True,
                                text=True, timeout=5)
        self.assertEqual(result.returncode, 0 if expected else 1,
                         (arg, result.stdout, result.stderr))
        if expected:
            self.assertEqual(result.stdout.rstrip(), expected)
        else:
            self.assertTrue(result.stdout.strip())
        return result.stdout

    def test_real_bundle_direct_path_and_alias_resolve_to_same_guest_executable(self):
        target = self.app + "/Contents/MacOS/工具 Launcher"
        for fmt in (plistlib.FMT_BINARY, plistlib.FMT_XML):
            self.plist.write_bytes(plistlib.dumps({"CFBundleExecutable": self.launcher.name}, fmt=fmt))
            self.resolve(self.app, target)
        self.resolve(target, target)
        (self.root / "alias.app").symlink_to(self.contents.parent)
        self.resolve("/alias.app", target)

    def test_malformed_metadata_and_non_leaf_names_return_errors(self):
        self.resolve(self.app)
        self.plist.write_bytes(b"broken Info.plist")
        self.resolve(self.app)
        # Ensure non-leaf paths are rejected even if they name a real file.
        for value in (17, True, [], {}, b"binary", "", ".", "..", "工具 Launcher\0suffix",
                      "./工具 Launcher", "../MacOS/工具 Launcher", "/工具 Launcher"):
            with self.subTest(value=value):
                self.plist.write_bytes(plistlib.dumps({"CFBundleExecutable": value},
                                                      fmt=plistlib.FMT_BINARY))
                self.assertIn("CFBundleExecutable", self.resolve(self.app))

    def test_manifest_must_be_regular_unlinked_and_bounded(self):
        valid = plistlib.dumps({"CFBundleExecutable": self.launcher.name})
        alternate = self.contents / "Alternate.plist"
        alternate.write_bytes(valid)
        self.plist.symlink_to(alternate)
        self.resolve(self.app)
        self.plist.unlink()
        os.mkfifo(self.plist)
        self.resolve(self.app)
        self.plist.unlink()
        # Whitespace-padded valid XML differentiates the size cap from parse failure.
        self.plist.write_bytes(valid + b" " * (4 * 1024 * 1024))
        self.resolve(self.app)

    def test_mobile_library_rejects_redirects_to_same_and_other_roots(self):
        self.plist.write_bytes(plistlib.dumps({"CFBundleExecutable": self.launcher.name}))
        library = "/Users/mobile/Applications/"
        app = library + "工具 App.app"
        folder = self.root / library.lstrip("/")
        folder.mkdir(parents=True)
        local = folder / self.contents.parent.name
        shutil.copytree(self.contents.parent, local)
        relative = "Contents/MacOS/" + self.launcher.name
        self.resolve(app, app + "/" + relative)
        (folder / "Inside.app").symlink_to(local)
        (folder / "Outside.app").symlink_to(self.contents.parent)
        self.resolve(library + "Inside.app")
        self.resolve(library + "Outside.app")
        binary = local / relative
        binary.unlink()
        binary.symlink_to(self.launcher)
        self.resolve(app)
        self.resolve(app + "/" + relative)

    def test_user_library_retains_physical_spelling_across_unicode_forms(self):
        # The ZIP writer preserves member names. A plist, a catalog reader
        # and the filesystem representation may use different Unicode forms.
        library = "/Users/mobile/Applications/"
        folder = self.root / library[1:]
        result = self.root / "handler.plist"
        for label, stem, main, form in (("one", "Café", "Plain", "NFC"),
                                        ("two", "Café", "Résumé", "NFD"),
                                        ("three", "편집기", "편집", "NFC")):
            app = unicodedata.normalize(form, f"{label} {stem}.app")
            contents = folder / app / "Contents"
            bin_dir = contents / "MacOS"
            bin_dir.mkdir(parents=True)
            (bin_dir / unicodedata.normalize(form, main)).touch(mode=0o755)
            (contents / "Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": main}))
            actual = library + next(n for n in os.listdir(folder) if n.startswith(label))
            executable = actual + "/Contents/MacOS/" + os.listdir(bin_dir)[0]
            for requested in ("NFC", "NFD"):
                with self.subTest(app=app, requested=requested):
                    path = unicodedata.normalize(requested, library + app)
                    self.resolve(path, executable)
                    self.resolve(unicodedata.normalize(requested, executable), executable)
                    result.write_bytes(plistlib.dumps({"application_path": path, "document_path": "/demo"}))
                    default = subprocess.check_output([self.probe, self.root, result, "/demo"],
                                                      text=True, timeout=5)
                    self.assertEqual(default.rstrip(), actual)
                    self.resolve(path.replace(label, label.upper()))
            alias = folder / (label + " Alias.app")
            alias.symlink_to(contents.parent)
            self.resolve(library + alias.name)

    def test_only_installed_declared_app_can_launch_outside_maintenance(self):
        self.plist.write_bytes(plistlib.dumps({"CFBundleExecutable": self.launcher.name}))
        home = self.root / "Users/mobile"
        apps = home / "Applications"
        apps.mkdir(parents=True)
        app = apps / "Tool.app"
        shutil.copytree(self.contents.parent, app)
        path = "/Users/mobile/Applications/Tool.app"
        self.resolve(path, path + "/Contents/MacOS/" + self.launcher.name)
        fd = os.open(apps, os.O_DIRECTORY | os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.resolve(path)
        finally:
            os.close(fd)
        (app / "Contents/MacOS/Other").touch(mode=0o755)
        self.resolve(path + "/Contents/MacOS/Other")
        (self.root / "alias").symlink_to(app)
        self.resolve("/alias")
        app.rename(apps / ".hidden.app")
        self.resolve("/Users/mobile/Applications/.hidden.app")
        backup = home / ".macpad-library/token"
        backup.mkdir(parents=True)
        (apps / ".hidden.app").rename(backup / app.name)
        self.resolve("/Users/mobile/.macpad-library/token/Tool.app")
        self.resolve("/Users/mobile/.macpad-library/token/Tool.app/Contents/MacOS/Other")

    def test_default_open_requires_exact_document_and_canonical_app(self):
        self.plist.write_bytes(plistlib.dumps({"CFBundleExecutable": self.launcher.name}))
        (self.root / "Applications/Alias.app").symlink_to(self.contents.parent)
        result = self.root / "handler.plist"
        def check(expected=1):
            reply = subprocess.run([self.probe, self.root, result, "/demo"],
                                   capture_output=True, text=True, timeout=3)
            self.assertEqual(reply.returncode, expected, reply.stderr)
            return reply.stdout.strip()
        def encode(path, document="/demo"):
            result.write_bytes(plistlib.dumps({"application_path": path, "document_path": document},
                                               fmt=plistlib.FMT_BINARY))
        encode(self.app)
        self.assertEqual(check(0), self.app)
        encode(self.app, "/different")
        check()
        for name in (False, [self.app], "/Applications/Alias.app", "/Applications/../Applications/工具 App.app",
                     self.app + "/Contents/MacOS/" + self.launcher.name, "/unmanaged.app", self.app+"\0.app"):
            encode(name)
            check()
        encode(self.app)
        result.write_bytes(result.read_bytes() + b" " * 65536)
        check()
        encode(self.app)
        result.rename(self.root / "original")
        result.symlink_to(self.root / "original")
        check()
        result.unlink()
        os.mkfifo(result)
        check()

    def test_provider_and_file_url_must_identify_the_same_import(self):
        self.plist.write_bytes(plistlib.dumps({"CFBundleExecutable": self.launcher.name}))
        inbox = "/Users/Shared/MacWS Imports/"
        batch = "6117A448-B351-4750-B080-2C4BA3487215"
        parent = self.root / inbox[1:] / batch
        parent.mkdir(parents=True)
        result = self.root / "handler.plist"

        def check(requested, reported, accepted=False):
            result.write_bytes(plistlib.dumps({"application_path": self.app,
                                               "document_path": reported},
                                              fmt=plistlib.FMT_BINARY))
            reply = subprocess.run([self.probe, self.root, result, requested],
                                   capture_output=True, text=True, timeout=3)
            self.assertEqual(reply.returncode, 0 if accepted else 1, (requested, reported))

        for name in ("Café.txt", "한글.txt"):
            original = inbox + batch + "/" + name
            other = unicodedata.normalize("NFD", original)
            check(original, other)  # No file exists.
            item = parent / name
            item.touch()
            if not (self.root / other[1:]).exists():
                (self.root / other[1:]).touch()
                check(original, other)
                continue
            check(original, other, True)
            check(other, original, True)
            check(original, other.upper())
            check(original, other + "\0")
            check(original, [other])
            check(original, other.replace(batch, batch + "/../" + batch))
            check(original, other.replace(batch, batch[:-1] + "6"))
            item.unlink()
            item.symlink_to(self.launcher)
            check(original, other)
            item.unlink()
            item.mkdir()
            check(original, other)

    def test_ventura_document_handler_requires_exact_cryptex_copy(self):
        self.plist.write_bytes(plistlib.dumps({"CFBundleExecutable": self.launcher.name}))
        safari = "/System/Volumes/Preboot/Cryptexes/App/System/Applications/Safari.app"
        target = self.root / safari[1:]
        shutil.copytree(self.contents.parent, target)
        result = self.root / "safari.plist"
        for url in [safari, "/Applications/Safari.app", "/System/Applications/Safari.app",
                    "/System/Cryptexes/App/System/Applications/Safari.app", "/Applications/Other.app"]:
            link = self.root / url[1:]
            if link != target:
                link.parent.mkdir(exist_ok=True, parents=True)
                link.symlink_to(target)
            result.write_bytes(plistlib.dumps({"application_path": url, "document_path": "/demo"}))
            reply = subprocess.run([self.probe, self.root, result, "/demo"],
                                   capture_output=True, text=True, timeout=3)
            self.assertEqual(reply.returncode, int(url.endswith("Other.app")))
            if not reply.returncode:
                self.assertEqual(reply.stdout.strip(), safari)

    def test_missing_target_invalid_arguments_mode_and_canonical_boundary(self):
        self.plist.write_bytes(plistlib.dumps({"CFBundleExecutable": "Gone"}))
        self.resolve(self.app)
        self.resolve("relative")
        self.resolve(b"/\xff")
        self.resolve("/" + "x" * 2048)
        self.launcher.chmod(0o644)
        self.resolve(self.app + "/Contents/MacOS/工具 Launcher")
        sibling = self.root.with_name("root-copy")
        sibling.mkdir()
        (sibling / "tool").touch(mode=0o755)
        (self.root / "external").symlink_to(sibling / "tool")
        self.resolve("/external")


class SteamIPCTests(unittest.TestCase):
    def test_service_dispatch_precedes_gui_serialization_and_startup_is_required(self):
        daemon = (HOSTD / "main.m").read_text()
        entry = daemon.split("int main(", 1)[1]
        self.assertLess(entry.index("if (!MacWSStartSteamIPC(kRootFS)) return 1;"),
                        entry.index("xpc_connection_resume(listener)"))
        route = daemon.split("static void ServeRequest(", 1)[1]
        self.assertLess(route.index("if (MacWSHandleSteamIPC(request, op)) return;"),
                        route.index("dispatch_async(gControlQueue"))
        self.assertNotIn("gControlQueue", (HOSTD / "MacWSSteamIPC.m").read_text())

    @unittest.skipUnless(shutil.which("cc"), "C compiler required")
    def test_actual_dispatch_routes_each_protocol_operation_once_and_declines_others(self):
        source = (HOSTD / "MacWSSteamIPC.m").read_text()
        program = r"""
#include <assert.h>
#include <stdbool.h>
#include <string.h>
#include "macws_steam_mach_rendezvous_protocol.h"
#include "macws_steam_semaphore_protocol.h"
typedef bool BOOL;
typedef void *xpc_object_t;
#define YES true
#define NO false
static int sem, mach;
static void ServeSteamSemaphoreRequest(void *r, const char *op) { assert(r && op); sem++; }
static void ServeSteamMachRendezvousRequest(void *r, const char *op) { assert(r && op); mach++; }
"""
        for signature in ("static BOOL IsSteamSemaphoreOperation(",
                          "static BOOL IsSteamMachRendezvousOperation(",
                          "BOOL MacWSHandleSteamIPC("):
            start = source.index(signature)
            program += source[start:source.index("\n}", start) + 2] + "\n"
        program += "int main(void) {\n"
        for protocol, family in (("semaphore", "SEM"), ("mach_rendezvous", "MACH")):
            header = (ROOT / f"include/macws_steam_{protocol}_protocol.h").read_text()
            ops = re.findall(rf"^#define (MACWS_STEAM_{family}_OP_\w+) ", header, re.M)
            self.assertTrue(ops)
            for op in ops:
                program += f"""
    sem = mach = 0;
    assert(MacWSHandleSteamIPC(&sem, {op}));
    assert(sem == {int(family == 'SEM')} && mach == {int(family == 'MACH')});
    assert(!MacWSHandleSteamIPC(&sem, {op} "-other"));
    assert(sem + mach == 1);
"""
        program += r"""
    sem = mach = 0;
    assert(!MacWSHandleSteamIPC(&sem, NULL));
    assert(!MacWSHandleSteamIPC(&sem, "launch-path"));
    assert(!MacWSHandleSteamIPC(&sem, "status"));
    assert(sem + mach == 0);
}
"""
        with tempfile.TemporaryDirectory() as temp:
            binary = Path(temp) / "dispatch"
            subprocess.run(["cc", "-x", "c", "-", "-I", str(ROOT / "include"),
                            "-Wall", "-Wextra", "-Werror", "-o", str(binary)],
                           input=program, text=True, check=True)
            subprocess.run([str(binary)], check=True, timeout=5)


if __name__ == "__main__":
    unittest.main()
