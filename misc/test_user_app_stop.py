"""Run the production stop transaction using simulated PID/path ownership."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "Foundation required")
class StopUserApps(unittest.TestCase):
    def test_identity_revalidation_and_failed_stop(self):
        root = Path(__file__).resolve().parents[1]
        daemon = (root / "macwshostd/main.m").read_text()
        start = daemon.index("static BOOL StopUserApplicationSessions(")
        end = daemon.index("\n}", start) + 2
        stop = daemon[daemon.index("static BOOL StopGUI(NSString **message) {"):].split("\n}", 1)[0]
        self.assertLess(stop.index("if (!StopUserApplicationSessions("), stop.index("RunCommand("))
        program = r"""
#import "macws_app_bundle.h"
#include <assert.h>
#include <errno.h>
#include <signal.h>
#include <string.h>
static NSString *app = @"/Users/mobile/Applications/A.app/Contents/MacOS/main";
static NSString *helper = @"/Users/mobile/Applications/A.app/Contents/Helpers/X.app/Contents/MacOS/main";
static NSString *other = @"/Applications/A.app/Contents/MacOS/main";
static int sent, expired;
static NSString *RootExecutablePathForPID(pid_t pid) {
    if (pid == 42 && sent && !expired) return other;
    if (pid == 43) return other;
    if (pid == 44) return helper;
    return app;
}
static int fakeSignal(pid_t pid, int sig) {
    assert(pid == 42 && sig == SIGTERM);
    sent++;
    return 0;
}
#define kill fakeSignal
#define HostLog(...) ((void)0)
""" + daemon[start:end] + r"""
int main(void) { @autoreleasepool {
    NSString *message = nil;
    NSArray *rows = @[
        @{@"pid": @0, @"rootPath":app}, @{@"pid": @1, @"rootPath":app},
        @{@"pid": @(getpid()), @"rootPath":app},
        @{@"pid": @43, @"rootPath":app}, @{@"pid": @43, @"rootPath":other},
        @{@"pid": @44, @"rootPath":helper},
        @{@"pid": @42, @"rootPath":app}, @{@"pid": @42, @"rootPath":app},
    ];
    assert(StopUserApplicationSessions(rows, &message) && sent == 1 && !message);
    sent = 0;
    expired = 1;
    assert(!StopUserApplicationSessions(rows, &message));
    assert(sent == 1 && [message containsString:@"main"]);
} }
"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "stop"
            subprocess.run(["clang", "-fobjc-arc", "-framework", "Foundation", "-I",
                            root / "include", "-Wall", "-Werror", "-x", "objective-c",
                            "-", "-o", path], input=program, text=True, check=True)
            subprocess.run([path], timeout=6, check=True)
