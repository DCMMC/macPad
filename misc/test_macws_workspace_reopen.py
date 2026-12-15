"""Exercise the workspace callback and the live same-ID reopen transaction."""
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid


ROOT = Path(__file__).resolve().parents[1]
COMPAT = ROOT / "libmachook/Compatibility"
DRIVER = r"""
#import <AppKit/AppKit.h>
#import <objc/runtime.h>
#include <assert.h>
#import "MacWSWorkspaceReopen.m"

static NSError *failure(NSString *domain, NSInteger code, NSError *cause) {
    return [NSError errorWithDomain:domain code:code
        userInfo:cause ? @{NSUnderlyingErrorKey: cause} : nil];
}

static NSError *wrapped(NSError *cause) {
    return failure(NSCocoaErrorDomain, 256, cause);
}

static void errors(void) {
    NSError *missing = failure(NSOSStatusErrorDomain, -600, nil);
    NSError *other = failure(@"RBSAssertionErrorDomain", 2, nil);
    assert(MacWSMissingReopenEndpoint(missing));
    assert(MacWSMissingReopenEndpoint(wrapped(missing)));
    assert(!MacWSMissingReopenEndpoint(nil));
    assert(!MacWSMissingReopenEndpoint(wrapped(nil)));
    assert(!MacWSMissingReopenEndpoint(wrapped(wrapped(missing))));
    assert(!MacWSMissingReopenEndpoint(failure(NSCocoaErrorDomain, -600, nil)));
    assert(!MacWSMissingReopenEndpoint(failure(NSPOSIXErrorDomain, 256, missing)));
    assert(!MacWSMissingReopenEndpoint(failure(NSCocoaErrorDomain, 257, missing)));
    assert(!MacWSMissingReopenEndpoint(failure(NSOSStatusErrorDomain, -10810, nil)));
    assert(!MacWSMissingReopenEndpoint(failure(NSOSStatusErrorDomain, -600, other)));
    assert(!MacWSMissingReopenEndpoint(wrapped(failure(NSOSStatusErrorDomain, -600, other))));
    assert(!MacWSMissingReopenEndpoint(wrapped(other)));
    // An NSError may report several causes in addition to (or instead
    // of) NSUnderlyingErrorKey. Do not ignore a second failure.
    NSError *many = [NSError errorWithDomain:NSOSStatusErrorDomain code:-600
        userInfo:@{NSMultipleUnderlyingErrorsKey: @[other]}];
    assert(!MacWSMissingReopenEndpoint(many));
    assert(!MacWSMissingReopenEndpoint(wrapped(many)));
    NSError *mixed = [NSError errorWithDomain:NSCocoaErrorDomain code:256
        userInfo:@{NSUnderlyingErrorKey: missing, NSMultipleUnderlyingErrorsKey: @[other]}];
    assert(!MacWSMissingReopenEndpoint(mixed));
}

static NSURL *absentApplication(void) {
    NSString *path = [NSString stringWithFormat:@"/Applications/%@.app", NSUUID.UUID.UUIDString];
    assert(![NSFileManager.defaultManager fileExistsAtPath:path]);
    return [NSURL fileURLWithPath:path isDirectory:YES];
}

static void configurations(void) {
    NSURL *url = absentApplication();
    NSWorkspaceOpenConfiguration *normal = NSWorkspaceOpenConfiguration.configuration;
    assert(MacWSOrdinaryReopen(url, (id)normal));
    assert(!MacWSOrdinaryReopen(nil, (id)normal));
    assert(!MacWSOrdinaryReopen(url, nil));
    assert(!MacWSOrdinaryReopen(url, (id)[NSObject new]));
    for (NSString *bad in @[@"https://example.invalid/Editor.app",
                            @"file://server/Applications/Editor.app",
                            @"file:///Applications/Editor.txt",
                            @"file:///Applications/Editor.app?flag",
                            @"file:///Applications/Editor.app#fragment"])
        assert(!MacWSOrdinaryReopen([NSURL URLWithString:bad], (id)normal));
    assert(!MacWSOrdinaryReopen([NSURL URLWithString:@"Other.app" relativeToURL:url], (id)normal));
    NSArray *changes = @[
        ^(NSWorkspaceOpenConfiguration *c) { c.activates = NO; },
        ^(NSWorkspaceOpenConfiguration *c) { c.hides = YES; },
        ^(NSWorkspaceOpenConfiguration *c) { c.hidesOthers = YES; },
        ^(NSWorkspaceOpenConfiguration *c) { c.forPrinting = YES; },
        ^(NSWorkspaceOpenConfiguration *c) { c.createsNewApplicationInstance = YES; },
        ^(NSWorkspaceOpenConfiguration *c) { c.requiresUniversalLinks = YES; },
        ^(NSWorkspaceOpenConfiguration *c) { c.arguments = @[@"--test"]; },
        ^(NSWorkspaceOpenConfiguration *c) { c.environment = @{@"TRIAL": @"1"}; },
        ^(NSWorkspaceOpenConfiguration *c) { c.appleEvent = NSAppleEventDescriptor.nullDescriptor; },
        ^(NSWorkspaceOpenConfiguration *c) { c.architecture = CPU_TYPE_X86_64; },
    ];
    for (void (^change)(NSWorkspaceOpenConfiguration *) in changes) {
        NSWorkspaceOpenConfiguration *config = [normal copy];
        change(config);
        assert(!MacWSOrdinaryReopen(url, (id)config));
    }
}

typedef void (^Reply)(NSRunningApplication *, NSError *);
@interface TrialWorkspace : NSObject
@property NSURL *url;
@property NSWorkspaceOpenConfiguration *config;
@property NSError *error;
@property NSRunningApplication *app;
@property unsigned calls;
@property BOOL receivedCallback;
@end

@implementation TrialWorkspace
- (void)openApplicationAtURL:(NSURL *)url configuration:(NSWorkspaceOpenConfiguration *)config
           completionHandler:(Reply)completion {
    assert([self.url isEqual:url] && self.config == config);
    self.calls++;
    self.receivedCallback = completion != nil;
    if (completion)
        dispatch_async(dispatch_get_main_queue(), ^{
            completion(self.app, self.error);
            // A duplicate from the underlying implementation must not win
            // while the first failure is still being checked on a worker.
            if (getuid() >= 501 && getuid() == geteuid())
                completion(nil, failure(NSPOSIXErrorDomain, 22, nil));
        });
}
@end

static void replay(NSError *error, BOOL expectsReply) {
    TrialWorkspace *workspace = [TrialWorkspace new];
    workspace.url = absentApplication();
    workspace.config = NSWorkspaceOpenConfiguration.configuration;
    workspace.app = error ? nil : NSRunningApplication.currentApplication;
    assert(error || workspace.app);
    workspace.error = error;
    __block unsigned replies = 0;
    Reply callback = ^(NSRunningApplication *app, NSError *result) {
        assert(app == workspace.app && result == workspace.error);
        @synchronized (workspace) { assert(++replies == 1); }
    };
    [workspace openApplicationAtURL:workspace.url configuration:workspace.config
                 completionHandler:expectsReply ? callback : nil];
    NSDate *limit = [NSDate dateWithTimeIntervalSinceNow:2];
    while (expectsReply && limit.timeIntervalSinceNow > 0) {
        @synchronized (workspace) { if (replies) break; }
        [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.01]];
    }
    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.02]];
    assert(workspace.calls == 1 && workspace.receivedCallback == expectsReply);
    @synchronized (workspace) { assert(replies == (unsigned)expectsReply); }
}

static void callbacks(void) {
    SEL open = @selector(openApplicationAtURL:configuration:completionHandler:);
    IMP original = class_getMethodImplementation(TrialWorkspace.class, open);
    IMP system = class_getMethodImplementation(NSWorkspace.class, open);
    MacWSInstallWorkspaceReopen(TrialWorkspace.class);
    MacWSInstallWorkspaceReopen(TrialWorkspace.class);
    assert(original != class_getMethodImplementation(TrialWorkspace.class, open));
    assert(system == class_getMethodImplementation(NSWorkspace.class, open));
    NSError *missing = failure(NSOSStatusErrorDomain, -600, nil);
    replay(nil, YES);
    replay(failure(NSOSStatusErrorDomain, -10810, nil), YES);
    replay(wrapped(failure(@"RBSRequestErrorDomain", 5, nil)), YES);
    replay(missing, NO);
    replay(missing, YES);
    replay(wrapped(missing), YES);
}

int main(int argc, char **argv) { @autoreleasepool {
    if (argc != 2) return 64;
    if (!strcmp(argv[1], "errors")) errors();
    else if (!strcmp(argv[1], "configs")) configurations();
    else if (!strcmp(argv[1], "callbacks")) callbacks();
    else return 64;
    return 0;
} }
"""


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "macOS AppKit required")
class WorkspaceReopen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.tool = Path(temp.name) / "replay"
        subprocess.run(["clang", "-x", "objective-c", "-", "-fobjc-arc", "-fblocks",
                        "-I", COMPAT, "-I", ROOT / "include",
                        "-framework", "AppKit", "-Wall", "-Wextra", "-Werror", "-o", cls.tool],
                       input=DRIVER, text=True, check=True)

    def test_only_specific_missing_endpoint_errors_apply(self):
        subprocess.run([self.tool, "errors"], check=True, timeout=8)

    def test_only_ordinary_local_activation_applies(self):
        subprocess.run([self.tool, "configs"], check=True, timeout=8)

    def test_original_result_is_preserved_without_a_live_target(self):
        subprocess.run([self.tool, "callbacks"], check=True, timeout=10)


LIVE = r"""
#import <AppKit/AppKit.h>
#include <assert.h>
#import "MacWSWorkspaceReopen.m"

// Only the frontmost result is controlled. Neither LSUIElement process
// creates a window, receives an Apple event or takes keyboard focus.
@interface Catalog : NSObject <MacWSOpenWorkspace>
@property NSArray *runningApplications;
@property id frontmostApplication;
@end
@implementation Catalog
@end

static int child(void) {
    alarm(25);
    [NSApplication sharedApplication];
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_DEFAULT, 0), ^{
        (void)getchar();
        dispatch_async(dispatch_get_main_queue(), ^{ [NSApp terminate:nil]; });
    });
    dispatch_async(dispatch_get_main_queue(), ^{
        assert([@"ready" writeToFile:@"ready" atomically:YES
              encoding:NSUTF8StringEncoding error:NULL]);
    });
    [NSApp run];
    return 0;
}

static int endpoint(pid_t pid) {
    int fd = socket(AF_UNIX, SOCK_DGRAM, 0);
    struct sockaddr_un addr = {.sun_family=AF_UNIX};
    int n = snprintf(addr.sun_path, sizeof(addr.sun_path), TRIAL "macws_app_input.%d.sock", pid);
    assert(n > 0 && (size_t)n < sizeof(addr.sun_path));
    assert(fd >= 0 && !bind(fd, (const struct sockaddr *)&addr, sizeof(addr)));
    assert(!chmod(addr.sun_path, 0600));
    struct timeval limit = {.tv_sec=3};
    assert(!setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &limit, sizeof(limit)));
    return fd;
}

static void publish(pid_t pid, uint64_t generation, uint32_t flags) {
    struct {
        MacWSWindowMetricsHeader header;
        MacWSWindowMetricsEntry entry;
    } data = {
        .header = {.magic=MACWS_WINDOW_METRICS_MAGIC, .version=MACWS_WINDOW_METRICS_VERSION,
            .size=sizeof(MacWSWindowMetricsHeader), .entrySize=sizeof(MacWSWindowMetricsEntry),
            .entryCount=1, .generation=generation},
        .entry = {.windowID=72, .flags=flags}
    };
    NSString *path = [NSString stringWithFormat:@TRIAL "macws_window_metrics.%d.bin", pid];
    assert([[NSData dataWithBytes:&data length:sizeof(data)] writeToFile:path atomically:YES]);
}

static void empty(int fd) {
    char c;
    assert(recv(fd, &c, 1, MSG_DONTWAIT) < 0 && errno == EAGAIN);
}

static void exercise(NSURL *url, pid_t pid, pid_t sibling) {
    NSRunningApplication *app = [NSRunningApplication runningApplicationWithProcessIdentifier:pid];
    NSRunningApplication *other = [NSRunningApplication runningApplicationWithProcessIdentifier:sibling];
    assert(app && other && [app.bundleIdentifier isEqual:other.bundleIdentifier]);
    assert(![app.bundleURL isEqual:other.bundleURL] && !app.active && !other.active);
    Catalog *workspace = [Catalog new];
    workspace.runningApplications = @[other, app];
    workspace.frontmostApplication = app;
    int fd = endpoint(pid), wrong = endpoint(sibling);
    const uint32_t focused = MacWSStreamWindowVisible | MacWSStreamWindowFocused;
    publish(pid, 1, focused);
    publish(sibling, 1, focused);
    struct timeval start;
    assert(!gettimeofday(&start, NULL));
    // Missing, ambiguous or newer candidates must never receive a message.
    workspace.runningApplications = @[other];
    assert(!ReopenExisting(workspace, url, start));
    workspace.runningApplications = @[app, app];
    assert(!ReopenExisting(workspace, url, start));
    workspace.runningApplications = @[other, app];
    assert(!ReopenExisting(workspace, url, (struct timeval){0}));
    NSString *socketPath = [NSString stringWithFormat:@TRIAL "macws_app_input.%d.sock", pid];
    assert(!chmod(socketPath.fileSystemRepresentation, 0644));
    assert(!ReopenExisting(workspace, url, start));
    assert(!chmod(socketPath.fileSystemRepresentation, 0600));
    empty(fd); empty(wrong);
    puts("reopen preflight=4 sends=0");

    for (NSString *mode in @[@"matched", @"stale", @"unfocused", @"wrong-front"]) {
        publish(pid, 10, focused);
        workspace.frontmostApplication = [mode isEqual:@"wrong-front"] ? other : app;
        dispatch_group_t group = dispatch_group_create();
        dispatch_group_async(group, dispatch_get_global_queue(QOS_CLASS_DEFAULT, 0), ^{
            @autoreleasepool {
                MacWSInputRecord event;
                assert(recv(fd, &event, sizeof(event), 0) == sizeof(event));
                assert(event.magic == MACWS_INPUT_MAGIC && event.version == MACWS_INPUT_LEGACY_VERSION);
                assert(event.kind == MacWSInputKindReopenApplication && event.targetPID == pid);
                uint32_t flags = [mode isEqual:@"unfocused"] ? MacWSStreamWindowVisible : focused;
                publish(pid, [mode isEqual:@"stale"] ? 10 : 11, flags);
            }
        });
        id result = ReopenExisting(workspace, url, start);
        assert(!dispatch_group_wait(group, dispatch_time(DISPATCH_TIME_NOW, 4 * NSEC_PER_SEC)));
        assert(result == ([mode isEqual:@"matched"] ? app : nil));
        empty(fd); empty(wrong);
        printf("reopen mode=%s accepted=%d sends=1 sibling=0\n", mode.UTF8String, result != nil);
    }
    close(fd); close(wrong);
}

int main(int argc, char **argv) { @autoreleasepool {
    if (argc == 1) return child();
    if (argc != 4) return 64;
    NSURL *url = MacWSPhysicalAppURL([NSURL fileURLWithPath:@(argv[1]) isDirectory:YES], YES);
    exercise(url, atoi(argv[2]), atoi(argv[3]));
    return 0;
} }
"""


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "macOS AppKit required")
class LiveReopen(unittest.TestCase):
    def test_completed_reopen_requires_exact_owner_fresh_focus_and_frontmost(self):
        if (os.getuid() < 501 or os.getuid() != os.geteuid() or
                os.stat("/dev/console").st_uid != os.getuid() or
                subprocess.check_output(["/bin/launchctl", "managername"], timeout=5).strip() != b"Aqua"):
            self.skipTest("requires ordinary console user in Aqua")
        with tempfile.TemporaryDirectory(prefix="ws-reopen-", dir="/private/tmp") as tmp:
            root = Path(tmp)
            driver = root / "replay"
            # Redirect only the two sidecars to a private directory. The
            # matcher, process ownership reads and wire format stay intact.
            source = (COMPAT / "MacWSWorkspaceReopen.m").read_text()
            self.assertEqual(source.count('"/private/tmp/'), 2)
            source = source.replace('"/private/tmp/', '"'+tmp+'/')
            code = LIVE.replace('#import "MacWSWorkspaceReopen.m"', source)
            subprocess.run(["clang", "-x", "objective-c", "-", "-fobjc-arc", "-fblocks",
                            "-I", COMPAT, "-I", ROOT / "include", f'-DTRIAL="{tmp}/"',
                            "-framework", "AppKit", "-Wall", "-Wextra", "-Werror", "-o", driver],
                           input=code, text=True, check=True, timeout=60)
            first, second = [root / name / "Sample.app" for name in ("A", "B")]
            exe = "Contents/MacOS/Sample"
            (first / exe).parent.mkdir(parents=True)
            shutil.copyfile(driver, first / exe)
            (first / exe).chmod(0o700)
            info = dict(CFBundleIdentifier="org.macpad.Reopen." + uuid.uuid4().hex,
                        CFBundleExecutable="Sample", CFBundleName="Sample",
                        CFBundlePackageType="APPL", CFBundleVersion="1", LSUIElement=True)
            (first / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
            shutil.copytree(first, second)
            with (subprocess.Popen([first / exe], cwd=first.parent, stdin=subprocess.PIPE) as a,
                  subprocess.Popen([second / exe], cwd=second.parent, stdin=subprocess.PIPE) as b):
                try:
                    deadline = time.monotonic() + 5
                    for bundle in (first, second):
                        ready = bundle.parent / "ready"
                        while not ready.exists() and time.monotonic() < deadline:
                            time.sleep(.02)
                        self.assertTrue(ready.is_file())
                    output = subprocess.check_output([driver, first, str(a.pid), str(b.pid)],
                                                     timeout=15, text=True)
                    self.assertEqual(output.splitlines(), [
                        "reopen preflight=4 sends=0",
                        "reopen mode=matched accepted=1 sends=1 sibling=0",
                        "reopen mode=stale accepted=0 sends=1 sibling=0",
                        "reopen mode=unfocused accepted=0 sends=1 sibling=0",
                        "reopen mode=wrong-front accepted=0 sends=1 sibling=0",
                    ])
                finally:
                    for process in (a, b):
                        process.stdin.close()
                    for process in (a, b):
                        self.assertEqual(process.wait(timeout=5), 0)
