"""Modern NSWorkspace launch check. Only the disposable test app is opened."""
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid


WORKSPACE = Path(__file__).resolve().parents[1] / "macwsworkspacectl"
DRIVER = r"""
#import "MacWSApplicationCheck.h"

@interface Replay : NSObject
@property unsigned calls;
@property NSString *mode;
@end
@implementation Replay
- (void)openApplicationAtURL:(NSURL *)url configuration:(NSWorkspaceOpenConfiguration *)config
        completionHandler:(void (^)(NSRunningApplication *, NSError *))done {
    assert(url.isFileURL && !config.activates && !config.promptsUserIfNeeded);
    assert(!config.allowsRunningApplicationSubstitution && !config.createsNewApplicationInstance);
    assert(!config.addsToRecentItems && ++_calls == 1);
    if ([_mode isEqual:@"timeout"]) return;
    if ([_mode isEqual:@"identity"]) {
        done(NSRunningApplication.currentApplication, nil);
        return;
    }
    NSError *cause = [NSError errorWithDomain:@"RBSAssertionErrorDomain" code:2
        userInfo:@{NSLocalizedDescriptionKey:@"private reason"}];
    NSError *error = [NSError errorWithDomain:NSOSStatusErrorDomain code:-10810
        userInfo:@{NSUnderlyingErrorKey:cause, NSFilePathErrorKey:@"/private/document"}];
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_DEFAULT, 0), ^{
        done(nil, error);
        done(nil, cause);
    });
}
@end

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc != 3) return 99;
        NSString *mode = @(argv[1]);
        if ([mode isEqual:@"validate"]) return MacWSVerifyOpenApplication(argv[2]);
        NSURL *url = MacWSPhysicalAppURL([NSURL fileURLWithPath:@(argv[2]) isDirectory:YES], YES);
        if (!url) return 66;
        if ([mode isEqual:@"real"]) return MacWSCheckApplicationURL(NSWorkspace.sharedWorkspace, url, 10);
        Replay *replay = [Replay new];
        replay.mode = mode;
        int status = MacWSCheckApplicationURL((id)replay, url, [mode isEqual:@"timeout"] ? .05 : 2);
        assert(replay.calls == (status == 65 || status == 66 ? 0 : 1));
        return status;
    }
}
"""

APP = r"""
#import <AppKit/AppKit.h>
#include <unistd.h>
int main(void) {
    @autoreleasepool {
        [NSApplication sharedApplication];
        NSURL *dir = NSBundle.mainBundle.bundleURL.URLByDeletingLastPathComponent;
        NSURL *marker = [dir URLByAppendingPathComponent:@"started"];
        if (![@(getpid()).stringValue writeToURL:marker atomically:YES
            encoding:NSUTF8StringEncoding error:nil]) return 1;
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 3 * NSEC_PER_SEC),
                       dispatch_get_main_queue(), ^{ [NSApp terminate:nil]; });
        [NSApp run];
    }
}
"""


def compile_tool(source, target):
    subprocess.run(["xcrun", "clang", "-mmacosx-version-min=13.0", "-fobjc-arc",
                    "-Wall", "-Wextra", "-Werror", "-framework", "AppKit", "-I", WORKSPACE,
                    "-x", "objective-c", "-", "-o", target],
                   input=source, text=True, check=True, timeout=60)


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "macOS SDK required")
class ApplicationCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.root = Path(temporary.name).resolve()
        cls.driver = cls.root / "check"
        compile_tool(DRIVER, cls.driver)
        cls.app = cls.root / "Open Probe.app"
        executable = cls.app / "Contents/MacOS/Open Probe"
        executable.parent.mkdir(parents=True)
        compile_tool(APP, executable)
        info = dict(CFBundleIdentifier="org.macpad.OpenCheck." + uuid.uuid4().hex,
                    CFBundleExecutable=executable.name, CFBundleName=executable.name,
                    CFBundlePackageType="APPL", CFBundleVersion="1", LSUIElement=True)
        (cls.app / "Contents/Info.plist").write_bytes(plistlib.dumps(info))

    def probe(self, mode, status, path=None):
        result = subprocess.run([self.driver, mode, path or self.app],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, status, result.stdout + result.stderr[-500:])
        return result.stdout

    def test_only_top_level_catalog_bundles(self):
        for path in [self.app, "Relative.app", "/Users/mobile/Applications/.backup.app",
                     "/Applications/Parent.app/Contents/Helpers/Nested.app"]:
            with self.subTest(path=path):
                self.probe("validate", 64, path)
        self.probe("invalid", 66, self.root / "absent.app")
        invalid = self.root / "Invalid.app"
        (invalid / "Contents").mkdir(parents=True)
        self.probe("invalid", 65, invalid)

    def test_error_chain_suppresses_descriptions_and_keeps_first_completion(self):
        lines = self.probe("error", 1).splitlines()
        self.assertRegex(lines[0], r"^application-check caller=\d+ uid=\d+ phase=failed$")
        self.assertEqual(lines[1:], [
            "application-error depth=0 domain=NSOSStatusErrorDomain code=-10810",
            "application-error depth=1 domain=RBSAssertionErrorDomain code=2"])

    def test_wrong_process_and_missing_completion(self):
        self.assertIn("phase=identity-mismatch pid=0", self.probe("identity", 1))
        self.assertIn("phase=timeout", self.probe("timeout", 124))

    def test_live_copy_and_caller_uid(self):
        if (os.getuid() < 501 or os.getuid() != os.geteuid() or
                os.stat("/dev/console").st_uid != os.getuid() or
                subprocess.check_output(["/bin/launchctl", "managername"], timeout=5).strip() != b"Aqua"):
            self.skipTest("requires ordinary console user in Aqua")
        output = self.probe("real", 0)
        match = re.fullmatch(r"application-check caller=(\d+) uid=(\d+) phase=matched pid=(\d+)\n", output)
        self.assertIsNotNone(match, output)
        caller, uid, pid = map(int, match.groups())
        self.assertNotEqual(caller, pid)
        self.assertEqual(uid, os.getuid())
        marker = self.root / "started"
        deadline = time.monotonic() + 8
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(.05)
        self.assertEqual(marker.read_text(), str(pid))
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            time.sleep(.1)
        self.fail("test app did not exit")


if __name__ == "__main__":
    unittest.main()
