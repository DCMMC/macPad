"""Run production prerequisite scheduling and failure paths with two workers."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "needs libdispatch")
class CheckLaunch(unittest.TestCase):
    def test_catalog_observation_never_crosses_a_runtime_repair(self):
        daemon = (ROOT / "macwshostd/main.m").read_text()
        start = daemon.index("static BOOL PrepareSettingsExtensions(")
        source = r"""
#import <Foundation/Foundation.h>
#import "Applications/MacWSLaunchChecks.h"
#include <unistd.h>
#include <assert.h>
#define SetState(...) ((void)0)
#define HostLog(...) ((void)0)
#define unlink(...) ((void)0)
static dispatch_semaphore_t started, catalog;
static int scenarios, repaired, catalogCalls, consumed, checked, done;
static int VerifySettingsRuntime(void) {
    dispatch_semaphore_signal(started);
    assert(!dispatch_semaphore_wait(catalog,dispatch_time(DISPATCH_TIME_NOW,NSEC_PER_SEC)));
    return scenarios & 1;
}
static int VerifySystemSettingsCatalog(void) {
    if (catalogCalls++ == 0) {
        dispatch_semaphore_signal(catalog);
        assert(!dispatch_semaphore_wait(started,dispatch_time(DISPATCH_TIME_NOW,NSEC_PER_SEC)));
        done = 1;
        return scenarios & 2;
    }
    assert(done && (!(scenarios & 1) || repaired));
    return scenarios & 4;
}
static BOOL RepairSettingsRuntime(int err, NSString **message) {
    assert(done && err == 1);
    repaired = 1;
    return !(scenarios & 8);
}
static BOOL EnsureSystemSettingsCatalog(int status, BOOL *fixed, NSString **message) {
    checked++;
    consumed = status;
    return !status;
}
""" + daemon[start:daemon.index("\n}", start) + 2] + r"""
int main(void) { @autoreleasepool {
    for (scenarios=0;scenarios<16;scenarios++) {
        catalogCalls = done = checked = repaired = consumed = 0;
        catalog=dispatch_semaphore_create(0); started=dispatch_semaphore_create(0);
        BOOL result=PrepareSettingsExtensions(NULL,NULL);
        assert(done && repaired == (scenarios & 1));
        if (repaired && (scenarios & 8)) {
            assert(!result && !checked && catalogCalls==1);
        } else {
            assert(checked==1 && catalogCalls == ((scenarios & 3) ? 2 : 1));
            assert(consumed==((scenarios & 3) ? scenarios & 4 : 0));
            assert(result == !consumed);
        }
    }
} }
"""
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "test"
            subprocess.run(["clang", "-x", "objective-c", "-", "-fobjc-arc",
                            "-I", ROOT / "macwshostd", "-framework", "Foundation",
                            "-Wall", "-Werror", "-o", exe], input=source, check=True, text=True)
            subprocess.run([exe], check=True, timeout=5)
