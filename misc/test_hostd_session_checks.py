"""Replay the native capability checks without a workspace or network."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

DRIVER = r'''
#import "Workspace/MacWSSessionChecks.h"
#include <assert.h>

int main(void) { @autoreleasepool {
    const char *expected[] = {"verify-user-session", "verify-web-content",
                              "verify-network", "verify-web-network"};
    int results[] = {0, 42, 0, 42};
    int *codes = results;
    const char **names = expected;
    __block unsigned calls = 0;
    int (^run)(const char *) = ^int(const char *command) {
        assert(calls < 4 && !strcmp(names[calls], command));
        return codes[calls++];
    };
    NSString *(^ready)(void) = ^NSString *{ return nil; };
    BOOL complete = NO;
    NSString *report = MacWSRunSessionChecks(NO, ready, run, &complete);
    assert(complete && calls == 2 && [report isEqual:@"login=pass\nlocal=terminated"]);
    calls = 0;
    report = MacWSRunSessionChecks(YES, ready, run, &complete);
    assert(complete && calls == 4 &&
           [report isEqual:@"login=pass\nlocal=terminated\nnetwork=pass\nweb=terminated"]);
    calls = 0;
    results[0] = 1; results[1] = 124;
    report = MacWSRunSessionChecks(NO, ready, run, &complete);
    assert(complete && [report isEqual:@"login=fail\nlocal=timeout"]);
    for (unsigned limit = 0; limit < 4; limit++) {
        calls = 0;
        report = MacWSRunSessionChecks(YES, ^NSString *{
            return calls < limit ? nil : @"sleeping";
        }, run, &complete);
        assert(!complete && calls == limit && [report isEqual:@"sleeping"]);
    }
    for (NSNumber *failure in @[@42, @64, @127, @(-1)]) {
        calls = 0;
        results[0] = failure.intValue;
        report = MacWSRunSessionChecks(YES, ready, run, &complete);
        assert(!complete && calls == 1 && [report isEqual:@"unavailable"]);
    }
    return 0;
} }
'''


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "requires Foundation")
class NativeSessionChecks(unittest.TestCase):
    def test_offline_boundaries_results_and_early_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "session"
            subprocess.run(["clang", "-x", "objective-c", "-", "-fobjc-arc", "-Wall",
                            "-Wextra", "-Werror", "-I", ROOT / "macwshostd", "-framework",
                            "Foundation", "-o", exe], input=DRIVER, text=True, check=True)
            subprocess.run([exe], check=True, timeout=5)


if __name__ == "__main__":
    unittest.main()
