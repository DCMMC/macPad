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
    __block unsigned images = 0;
    __block int imageStatus = 0;
    int (^run)(const char *, NSString *) = ^int(const char *command, NSString *argument) {
        if (!strcmp(command, "verify-image-filter")) {
            assert([argument isEqual:@"16"] && (calls == 2 || calls == 4));
            ++images;
            return imageStatus;
        }
        assert(!argument && calls < 4 && !strcmp(names[calls], command));
        return codes[calls++];
    };
    NSString *(^ready)(void) = ^NSString *{ return nil; };
    BOOL complete = NO;
    NSString *report = MacWSRunSessionChecks(NO, NO, ready, run, &complete);
    assert(complete && calls == 2 && [report isEqual:@"login=pass\nlocal=terminated"]);
    calls = 0;
    report = MacWSRunSessionChecks(YES, NO, ready, run, &complete);
    assert(complete && calls == 4 &&
           [report isEqual:@"login=pass\nlocal=terminated\nnetwork=pass\nweb=terminated"]);
    assert(!images);
    calls = 0;
    report = MacWSRunSessionChecks(YES, YES, ready, run, &complete);
    assert(complete && calls == 4 && images == 1 &&
           [report isEqual:@"login=pass\nlocal=terminated\nnetwork=pass\nweb=terminated\nimage=pass"]);
    NSDictionary *outcomes = @{@0:@"pass", @2:@"fail", @3:@"fail", @4:@"fail", @8:@"fail",
        @124:@"timeout", @1:@"unavailable", @42:@"unavailable", @64:@"unavailable",
        @134:@"unavailable", @137:@"unavailable", @(-1):@"unavailable"};
    for (NSNumber *code in outcomes) {
        calls = images = 0;
        imageStatus = code.intValue;
        report = MacWSRunSessionChecks(NO, YES, ready, run, &complete);
        assert(complete && calls == 2 && images == 1);
        assert([report isEqual:[@"login=pass\nlocal=terminated\nimage=" stringByAppendingString:outcomes[code]]]);
    }
    calls = 0;
    results[0] = 1; results[1] = 124;
    report = MacWSRunSessionChecks(NO, NO, ready, run, &complete);
    assert(complete && [report isEqual:@"login=fail\nlocal=timeout"]);
    for (unsigned limit = 0; limit <= 4; limit++) {
        calls = images = 0;
        report = MacWSRunSessionChecks(YES, YES, ^NSString *{
            return calls < limit ? nil : @"sleeping";
        }, run, &complete);
        assert(!complete && calls == limit && !images && [report isEqual:@"sleeping"]);
    }
    for (NSNumber *failure in @[@42, @64, @127, @(-1)]) {
        calls = 0;
        results[0] = failure.intValue;
        report = MacWSRunSessionChecks(YES, YES, ready, run, &complete);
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
