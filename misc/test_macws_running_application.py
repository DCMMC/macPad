"""Inspect disposable running AppKit instances without opening or focusing one."""
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
import unittest
import uuid

if __package__:
    from . import test_macws_application_check as fixture
else:
    import test_macws_application_check as fixture


DRIVER = r"""
#import "MacWSRunningApplication.h"

@interface Record : NSObject
@property pid_t processIdentifier;
@end
@implementation Record
@end

static int replay(void) {
    NSString *app = @"/Applications/Sample.app/Contents/MacOS/Sample";
    assert(MacWSRunningPathMatches(app, app));
    for (NSString *root in @[@"/private/var/mnt/rootfs", @"/var/mnt/rootfs"])
        assert(MacWSRunningPathMatches([root stringByAppendingString:app], app));
    assert(!MacWSRunningPathMatches([@"/var/mnt/rootfs2" stringByAppendingString:app], app));
    assert(!MacWSRunningPathMatches([@"/archive" stringByAppendingString:app], app));
    assert(!MacWSRunningPathMatches(@"./Sample", app));
    NSDictionary *window = @{
        (id)kCGWindowOwnerPID:@45, (id)kCGWindowLayer:@0,
        (id)kCGWindowIsOnscreen:@YES, (id)kCGWindowAlpha:@1,
        (id)kCGWindowBounds:CFBridgingRelease(CGRectCreateDictionaryRepresentation(
            CGRectMake(0, 0, 60, 40)))};
    NSMutableArray *windows = [NSMutableArray arrayWithObject:window];
    for (NSDictionary *change in @[@{(id)kCGWindowOwnerPID:@46}, @{(id)kCGWindowLayer:@7},
            @{(id)kCGWindowIsOnscreen:@NO}, @{(id)kCGWindowAlpha:@0},
            @{(id)kCGWindowBounds:@{}}, @{(id)kCGWindowBounds:
                CFBridgingRelease(CGRectCreateDictionaryRepresentation(CGRectZero))}]) {
        NSMutableDictionary *other = [window mutableCopy];
        [other addEntriesFromDictionary:change];
        [windows addObject:other];
    }
    assert(MacWSOnscreenCount(windows, 45) == 1);
    assert(MacWSOnscreenCount(@[], 45) == 0);
    assert(MacWSOnscreenCount(nil, 45) == -1);
    MacWSApplicationTarget target = {};
    Record *record = [Record new];
    record.processIdentifier = getpid();
    assert(!strcmp(MacWSRunningRecord(&target, getpid(), nil), "missing"));
    assert(!strcmp(MacWSRunningRecord(&target, getpid()+1, (id)record), "other"));
    assert(!strcmp(MacWSRunningList(&target, getpid(), (id)@[record, record]), "ambiguous"));
    assert(!strcmp(MacWSRunningList(&target, getpid(), nil), "unavailable"));
    assert(!strcmp(MacWSRunningList(&target, getpid(), @[]), "missing"));
    return 0;
}

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc == 1) return replay();
        if (argc != 4) return 99;
        if (!strcmp(argv[1], "public")) return MacWSInspectRunningApplication(argv[2], argv[3]);
        NSURL *url = MacWSPhysicalAppURL([NSURL fileURLWithPath:@(argv[2]) isDirectory:YES], YES);
        if (!strcmp(argv[1], "target")) {
            MacWSApplicationTarget target = {};
            int code = MacWSReadApplicationTarget(url, &target);
            if (code) return code;
            assert(MacWSApplicationFileUnchanged(&target));
            assert([target.binary.lastPathComponent isEqual:@(argv[3])]);
            return 0;
        }
        return MacWSInspectRunningURL(url, atoi(argv[3]));
    }
}
"""


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "macOS SDK required")
class RunningApplication(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.root = Path(temporary.name).resolve()
        cls.driver = cls.root / "inspect"
        subprocess.run(["xcrun", "clang", "-mmacosx-version-min=13.0", "-fobjc-arc",
                        "-Wall", "-Wextra", "-Werror", "-framework", "AppKit",
                        "-framework", "CoreGraphics", "-I", fixture.WORKSPACE,
                        "-x", "objective-c", "-", "-o", cls.driver],
                       input=DRIVER, text=True, check=True, timeout=60)

    def inspect(self, expected, *args):
        result = subprocess.run([self.driver, *args], capture_output=True, text=True, timeout=8)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr[-400:])
        self.assertNotIn(str(self.root), result.stdout)
        return result.stdout

    def test_path_mapping_window_filter_and_duplicate_records(self):
        self.assertEqual(self.inspect(0), "")

    def test_invalid_pid_and_non_catalog_request(self):
        for pid in ["", "1", "0", "+44", "-2", "45x", " 45", "044", "2147483648", "9" * 40]:
            with self.subTest(pid=pid):
                self.assertEqual(self.inspect(64, "public", "/System/Applications/TextEdit.app", pid), "")
        for path in ["Relative.app", "/Users/mobile/Applications/.restore.app",
                     "/Applications/Example.app/Contents/Helpers/Example.app"]:
            self.assertEqual(self.inspect(64, "public", path, str(os.getpid())), "")

    def test_physical_main_image_spelling_only(self):
        for form in ("NFC", "NFD"):
            app = self.root / form / "Café.app"
            folder = app / "Contents/MacOS"
            folder.mkdir(parents=True)
            (folder / unicodedata.normalize(form, "Résumé")).touch(mode=0o755)
            physical = os.listdir(folder)[0]
            (folder / "Alias").symlink_to(physical)
            for declared, code in (("Résumé", 0), (unicodedata.normalize("NFD", "Résumé"), 0),
                                   ("résumé", 65), ("Alias", 65)):
                info = dict(CFBundleIdentifier="org.macpad.Target", CFBundlePackageType="APPL",
                            CFBundleExecutable=declared)
                (app / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
                with self.subTest(form=form, declared=declared):
                    self.inspect(code, "target", app, physical)

    def test_two_directly_spawned_copies_have_distinct_exact_owners(self):
        if (os.getuid() < 501 or os.getuid() != os.geteuid() or
                os.stat("/dev/console").st_uid != os.getuid() or
                subprocess.check_output(["/bin/launchctl", "managername"], timeout=5).strip() != b"Aqua"):
            self.skipTest("requires ordinary console user in Aqua")
        app = self.root / "First/Sample.app"
        other = self.root / "Second/Sample.app"
        # A file URL constructed from the manifest may normalize the main
        # image even when proc_pidpath returns the physical spelling.
        exe = "Contents/MacOS/Résumé"
        (app / exe).parent.mkdir(parents=True)
        fixture.compile_tool(fixture.APP, app / exe)
        info = dict(CFBundleIdentifier="org.macpad.RunningCheck." + uuid.uuid4().hex,
                    CFBundleExecutable="Résumé", CFBundleName="Sample", CFBundlePackageType="APPL",
                    CFBundleVersion="1", LSUIElement=True)
        (app / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
        shutil.copytree(app, other)
        with subprocess.Popen([app / exe]) as first, subprocess.Popen([other / exe]) as second:
            deadline = time.monotonic() + 6
            for bundle, owner in ((app, first), (other, second)):
                marker = bundle.parent / "started"
                while not marker.exists() and time.monotonic() < deadline:
                    time.sleep(.02)
                self.assertEqual(marker.read_text(), str(owner.pid))
            for bundle, owner, wrong in ((app, first, second), (other, second, first)):
                output = self.inspect(0, "inspect", bundle, str(owner.pid))
                fields = dict(field.split("=") for field in output.split()[1:])
                self.assertEqual(fields["phase"], "verified")
                self.assertEqual(fields["owner"], str(os.getuid()))
                self.assertEqual(fields["pid"], str(owner.pid))
                for key in ("pid-query", "bundle-query", "workspace"):
                    self.assertEqual(fields[key], "match", output)
                self.assertIn(fields["frontmost"], ("other", "missing"))
                self.assertEqual(fields["active"], "no")
                self.assertEqual(fields["onscreen"], "0")
                self.assertIn("phase=unverified", self.inspect(1, "inspect", bundle, str(wrong.pid)))
            self.assertEqual(first.wait(timeout=8), 0)
            self.assertEqual(second.wait(timeout=8), 0)
        self.assertIn("phase=unverified", self.inspect(1, "inspect", app, str(first.pid)))


if __name__ == "__main__":
    unittest.main()
