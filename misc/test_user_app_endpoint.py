"""Replay endpoint and recovery classification without installing any application."""
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def function(path, name):
    code = (ROOT / path).read_text()
    start = code.index("static BOOL " + name + "(")
    return code[start:code.index("\n}", start) + 2]


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "Foundation required")
class UserAppEndpoint(unittest.TestCase):
    def test_ambiguous_executable_requires_real_nsapp_and_top_level_manifest(self):
        source = r"""
#import <AppKit/AppKit.h>
#import <objc/runtime.h>
#include <dlfcn.h>
#include <pthread.h>
#include <crt_externs.h>
#include "macws_user_app_path.h"
static NSString *MacWSRuntimeString(const char *s) { return @(s); }
static const char *path;
static const char *MacWSAppInputProgramName(void) { return strrchr(path, '/') + 1; }
static int executable(char *dst, uint32_t *length) {
    return strlcpy(dst, path, *length) >= *length;
}
#define getuid() 501
#define geteuid() 501
#define _NSGetExecutablePath executable
"""
        for name in ("MacWSAppInputHasChildRole", "MacWSAppInputHasApplicationOwner",
                     "MacWSAppInputSupportedProcess"):
            source += function("libmachook/AppInputBridge.m", name) + "\n"
        source += r"""
int main(int argc, char **argv) { @autoreleasepool {
    path = MACWS_USER_APP_ROOT "Example.App/Contents/MacOS/HTML Renderer";
    assert(!NSApp && !MacWSAppInputSupportedProcess() && !NSApp);
    [NSApplication sharedApplication];
    [NSApp setActivationPolicy:NSApplicationActivationPolicyProhibited];
    [NSApp finishLaunching];
    BOOL result = MacWSAppInputSupportedProcess();
    assert(NSApp && result == (argc == 1));
    printf("actual app=%d eligible=%d\n", NSApp != nil, result);
    path = MACWS_USER_APP_ROOT "Example.App/Contents/MacOS/GPU Helper";
    assert(!MacWSAppInputSupportedProcess());
    path = MACWS_USER_APP_ROOT "Example.app/Contents/Helpers/Example.app/Contents/MacOS/HTML Renderer";
    assert(!MacWSAppInputSupportedProcess());
    path = "/Applications/Steam.app/Contents/Frameworks/Steam Helper.app/Contents/MacOS/Steam Helper";
    assert(MacWSAppInputSupportedProcess() == (argc == 1 || !strcmp(argv[1], "background")));
} }
"""
        with tempfile.TemporaryDirectory() as temp:
            bundle = Path(temp) / "Example.app/Contents"
            exe = bundle / "MacOS/HTML Renderer"
            exe.parent.mkdir(parents=True)
            info = dict(CFBundleExecutable=exe.name, CFBundlePackageType="APPL",
                        CFBundleIdentifier="org.macpad.test.endpoint", NSPrincipalClass="NSApplication")
            manifest = bundle / "Info.plist"
            manifest.write_bytes(plistlib.dumps(info))
            subprocess.run(["clang", "-x", "objective-c", "-", "-Wall", "-Werror",
                            "-I", ROOT / "include", "-framework", "AppKit", "-o", exe],
                           input=source, check=True, text=True)
            for args in ([], ["--type=gpu-process"], ["--type", "renderer"], ["background"]):
                if args == ["background"]:
                    manifest.write_bytes(plistlib.dumps(dict(info, LSBackgroundOnly=True)))
                subprocess.run([exe, *args], timeout=10, check=True)

    def test_appkit_roles_and_hostd_recovery(self):
        source = r"""
#import <Foundation/Foundation.h>
#include "macws_user_app_path.h"
#include <assert.h>
#include <unistd.h>
static const char *path;
static uid_t real = 501, effective = 501;
static BOOL appKit = YES;
static int executable(char *buffer, uint32_t *length) {
    return !path || strlcpy(buffer, path, *length) >= *length;
}
static const char *MacWSAppInputProgramName(void) {
    return path && strrchr(path, '/') ? strrchr(path, '/') + 1 : NULL;
}
static BOOL MacWSAppInputHasChildRole(void) { return NO; }
static BOOL MacWSAppInputHasApplicationOwner(const char *candidate) {
    (void)candidate;
    return NO;
}
#define _NSGetExecutablePath executable
#define getuid() real
#define geteuid() effective
#define objc_getClass(name) appKit
"""
        source += function("libmachook/AppInputBridge.m", "MacWSAppInputSupportedProcess")
        source += "\n" + function("macwshostd/main.m", "CanSeedApplicationSession")
        source += r"""
static void expect(const char *candidate, BOOL input, BOOL recover) {
    path = candidate;
    assert(MacWSAppInputSupportedProcess() == input);
    assert(CanSeedApplicationSession(path ? @(path) : nil, effective) == recover);
}
int main(void) { @autoreleasepool {
    const char *editor = MACWS_USER_APP_ROOT "编辑器.ApP/Contents/MacOS/Editor";
    char name[NAME_MAX + 1];
    assert(!strcmp(MacWSUserAppExecutable(editor, name), "Editor"));
    assert(!strcmp(name, "编辑器.ApP"));
    expect(editor, YES, YES);
    expect(MACWS_USER_APP_ROOT "Test.APP/Contents/MacOS/Test", YES, YES);
    expect(MACWS_USER_APP_ROOT "Test.app/Contents/MacOS/Test", YES, YES);
    appKit = NO;
    expect(editor, NO, YES);
    appKit = YES;
    real = 0;
    expect(editor, NO, YES);
    effective = 0;
    expect(editor, NO, NO);
    expect("/Applications/Test.app/Contents/MacOS/Test", YES, YES);
    expect("/Applications/Test.App/Contents/MacOS/Test", NO, NO);
    real = effective = 501;
    expect(NULL, NO, NO);
    expect("/usr/bin/vi", NO, NO);
    expect(MACWS_USER_APP_ROOT ".Temp.App/Contents/MacOS/Test", NO, NO);
    expect(MACWS_USER_APP_ROOT "Outer.app/Contents/Helpers/Tool.App/Contents/MacOS/Test", NO, NO);
    expect(MACWS_USER_APP_ROOT "Bad.APP/contents/MacOS/Test", NO, NO);
    expect(MACWS_USER_APP_ROOT "Bad.APP/Contents/Macos/Test", NO, NO);
    expect(MACWS_USER_APP_ROOT "Bad.APP/Contents/MacOS/..", NO, NO);
    expect(MACWS_USER_APP_ROOT "Bad.APP/Contents/MacOS/sub/Test", NO, NO);
    expect(MACWS_USER_APP_ROOT "Tool.App/Contents/MacOS/Tool Helper", NO, YES);
    expect(MACWS_USER_APP_ROOT "UIKitSystem.App/Contents/MacOS/UIKitSystem", NO, NO);
    expect(MACWS_USER_APP_ROOT "Dock.APP/Contents/MacOS/Other", YES, NO);
    expect("/System/Library/CoreServices/Finder.app/Contents/MacOS/Finder", YES, YES);
    expect("/System/Library/CoreServices/Dock.app/Contents/MacOS/Dock", YES, NO);
    expect("/Applications/X.app/Contents/Frameworks/N.app/Contents/MacOS/N", YES, NO);
    puts("mixed-case user app endpoint and session recovery passed");
} }
"""
        with tempfile.TemporaryDirectory() as temp:
            binary = Path(temp) / "endpoint"
            subprocess.run(["clang", "-x", "objective-c", "-", "-fobjc-arc",
                            "-Wall", "-Wextra", "-Werror", "-I", ROOT / "include",
                            "-framework", "Foundation", "-o", binary],
                           text=True, input=source, check=True)
            subprocess.run([binary], check=True, timeout=10)
