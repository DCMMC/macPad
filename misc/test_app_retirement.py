"""Run both retirement transactions against a deterministic process table."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HOSTD = Path(__file__).resolve().parents[1] / "macwshostd"


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "Foundation required")
class AppRetirement(unittest.TestCase):
    def test_identity_before_each_signal(self):
        source = r"""
#import <Foundation/Foundation.h>
#import "MacWSHostLog.h"

#include <assert.h>
#include <errno.h>
#include <signal.h>
#include <unistd.h>
static int scenario, signals;
static NSString *expected = @"/Applications/Editor.app/Contents/MacOS/Editor";
void HostLog(NSString *format, ...) {}
NSString *RootExecutablePathForPID(pid_t pid) {
    assert(pid == 42);
    if (scenario == 1 || scenario == 2) return nil;
    if (scenario == 3 && signals) return @"/Applications/Other";
    if (scenario == 4) return @"./relative";
    return expected;
}
static int sendSignal(pid_t pid, int sig) {
    assert(pid == 42);
    if (!sig) {
        if (scenario == 1 || (signals && scenario != 3 && scenario != 5 && scenario != 6) || signals == 2) {
            errno = ESRCH;
            return -1;
        }
        return 0;
    }
    assert(sig == (!signals ? SIGTERM : SIGKILL));
    assert(!signals || scenario == 5);
    signals++;
    return 0;
}
#import "Applications/MacWSProcessGeneration.h"
static MacWSProcessGeneration observedOwner(pid_t pid) {
    // The replacement has the same executable, UID and PID.
    return (MacWSProcessGeneration){pid, 501, 100, scenario == 6 && signals ? 100 : 50};
}
#define MacWSReadProcessGeneration observedOwner
#define kill sendSignal
#import "Applications/MacWSApplicationRetirement.m"
int main(void) { @autoreleasepool {
    for (int reason = 0; reason <= 1; reason++) {
        for (scenario = 0; scenario <= 6; scenario++) {
            signals = 0;
            NSString *message = nil;
            MacWSJobMatches job = nil;
            if (scenario == 4) job = ^BOOL(pid_t pid, NSString *actual) {
                return pid == 42 && [actual isEqual:@"./relative"];
            };
            BOOL ok = MacWSRetireApplication(42, expected, reason, job, &message);
            assert(ok == (scenario != 2 && scenario != 3 && scenario != 6));
            assert(ok == !message);
            assert(signals == ((int[]){1,0,0,1,1,2,1})[scenario]);
        }
    }
    assert(!MacWSRetireApplication(getpid(), expected, 0, nil, NULL));
    assert(!MacWSRetireApplication(1, expected, 0, nil, NULL));
} }
"""
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "test"
            subprocess.run(["clang", "-x", "objective-c", "-", "-fobjc-arc",
                            "-I", HOSTD, "-framework", "Foundation",
                            "-Wall", "-Werror", "-o", exe], input=source, check=True, text=True)
            subprocess.run([exe], check=True, timeout=6)
