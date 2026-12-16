"""Run the macOS document router in a native, UI-less AppKit application."""
from pathlib import Path
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = ROOT / "libmachook/AppInputBridge.m"

# An isolated main bundle makes NSDocumentController use actual type declarations.
# The controller supplies deferred replies, without opening a Finder window,
# reading a user's documents, or presenting a document on screen.
SOURCE = r"""
#import <AppKit/AppKit.h>
#import <objc/message.h>
#import "MacWSDocumentOpen.h"

_Static_assert(sizeof(MacWSDocumentEvent) == sizeof(AppleEvent), "AEDataModel.h descriptor");
_Static_assert(offsetof(MacWSDocumentEvent, dataHandle) == offsetof(AppleEvent, dataHandle),
               "AEDataModel.h packing");
_Static_assert(sizeof(Size) == sizeof(long), "AEGetParamPtr size");

static NSMutableArray *pending, *delivered;
static int replies, opened, result, batches;
static BOOL accepted;
static const char *route;
static BOOL synchronous;

@interface TrialDocument : NSDocument @end
@implementation TrialDocument @end
@interface TrialController : NSDocumentController @end
@implementation TrialController
- (void)openDocumentWithContentsOfURL:(NSURL *)url display:(BOOL)display
                  completionHandler:(void (^)(NSDocument *, BOOL, NSError *))block {
    assert(display && [url.pathExtension isEqual:@"txt"]);
    opened++;
    if (synchronous) {
        block([[[TrialDocument alloc] init] autorelease], YES, nil);
    } else {
        [pending addObject:[[block copy] autorelease]];
    }
}
@end

@interface Delegate : NSObject <NSApplicationDelegate> @end
@implementation Delegate
- (BOOL)applicationShouldOpenUntitledFile:(NSApplication *)sender { (void)sender; return NO; }
@end
static BOOL single(id obj, SEL sel, id app, NSString *file) {
    (void)obj; (void)sel; (void)app;
    [delivered addObject:file.lastPathComponent];
    return ![file.lastPathComponent isEqual:@"refuse.txt"];
}
static void files(id obj, SEL sel, id app, NSArray *paths) {
    (void)sel;
    const char *mode = getenv("TRIAL_MODE");
    NSAppleEventManager *manager = NSAppleEventManager.sharedAppleEventManager;
    batches++;
    for (NSString *path in paths) [delivered addObject:path.lastPathComponent];
    if (!strcmp(mode, "legacyEarly")) {
        assert(!manager.currentAppleEvent && !manager.currentReplyAppleEvent);
        return;
    }
    NSAppleEventDescriptor *event = manager.currentAppleEvent;
    NSAppleEventDescriptor *reply = manager.currentReplyAppleEvent;
    assert(event.eventClass == kCoreEventClass && event.eventID == kAEOpenDocuments);
    assert(reply && [event paramDescriptorForKeyword:keyDirectObject].numberOfItems
                    == (NSInteger)paths.count);
    if (!strcmp(mode, "legacyNested")) {
        if (batches == 2) {
            [app replyToOpenOrPrint:NSApplicationDelegateReplyFailure];
            return;
        }
        __block int inner = 0;
        MacWSRouteDocumentURLs(app, obj, @[[NSURL fileURLWithPath:paths.firstObject]],
            ^(BOOL ok, const char *handler, int status) {
                assert(!ok && status == errAEEventFailed && strstr(handler, "odoc"));
                inner++;
            });
        assert(inner == 1 && event == manager.currentAppleEvent &&
               reply == manager.currentReplyAppleEvent);
        [app replyToOpenOrPrint:NSApplicationDelegateReplyCancel];
    } else if (!strcmp(mode, "legacyCancel")) {
        [app replyToOpenOrPrint:NSApplicationDelegateReplyCancel];
    } else if (!strcmp(mode, "legacyFailure")) {
        [app replyToOpenOrPrint:NSApplicationDelegateReplyFailure];
    } else if (!strcmp(mode, "legacySuccess")) {
        [app replyToOpenOrPrint:NSApplicationDelegateReplySuccess];
    }
    // "legacy" omits the reply, "legacyLate" replies after the route returns.
}
static void urls(id obj, SEL sel, id app, NSArray *items) {
    (void)obj; (void)sel; (void)app;
    for (NSURL *url in items) [delivered addObject:url.lastPathComponent];
}
static NSURL *sample(NSString *file) {
    return [NSURL fileURLWithPath:[@(getenv("TRIAL_DIR")) stringByAppendingPathComponent:file]];
}
static void complete(NSUInteger index, BOOL success) {
    MacWSControllerResult done = pending[index];
    if (success) done([[[TrialDocument alloc] init] autorelease], NO, nil);
    else done(nil, NO, [NSError errorWithDomain:NSCocoaErrorDomain code:NSUserCancelledError userInfo:nil]);
}
int main(void) { @autoreleasepool {
    const char *mode = getenv("TRIAL_MODE");
    BOOL all = !strcmp(mode, "mixed");
    BOOL legacy = !strncmp(mode, "legacy", 6), file = !strcmp(mode, "single");
    if (all || !strcmp(mode, "urls"))
        class_addMethod(Delegate.class, @selector(application:openURLs:), (IMP)urls, "v32@0:8@16@24");
    if (all || legacy)
        class_addMethod(Delegate.class, @selector(application:openFiles:), (IMP)files, "v32@0:8@16@24");
    if (all || legacy || file)
        class_addMethod(Delegate.class, @selector(application:openFile:), (IMP)single, "B32@0:8@16@24");
    NSApplication *app = NSApplication.sharedApplication;
    Delegate *delegate = [Delegate new];
    app.delegate = delegate;
    TrialController *controller = [TrialController new];
    assert(controller == NSDocumentController.sharedDocumentController);
    if (strcmp(mode, "legacyEarly")) [app finishLaunching];
    pending = [NSMutableArray new];
    delivered = [NSMutableArray new];
    synchronous = !strcmp(mode, "inline");
    @autoreleasepool {
        NSURL *t = sample(@"data.txt"), *u = sample(@"other.unclaimed");
        assert(MacWSControllerClaimsURL(controller, t));
        assert(!MacWSControllerClaimsURL(controller, u));
        NSArray *input = (all || !strcmp(mode, "urls")) ? @[u,t,u,sample(@"second.txt")]
            : @[t,sample(@"refuse.txt")];
        if (!strcmp(mode, "legacyFailure")) input = @[t];
        MacWSRouteDocumentURLs(app, delegate, input, ^(BOOL ok, const char *handler, int status) {
            assert((status == 0) == ok && NSThread.isMainThread);
            replies++;
            route = handler;
            accepted = ok;
            result = status;
        });
    }
    if (file || legacy) {
        assert(!opened && !pending.count);
        if (!strcmp(mode, "legacyLate")) [app replyToOpenOrPrint:NSApplicationDelegateReplyFailure];
        NSAppleEventManager *manager = NSAppleEventManager.sharedAppleEventManager;
        assert(!manager.currentAppleEvent && !manager.currentReplyAppleEvent);
        BOOL nested = !strcmp(mode, "legacyNested"), fail = !strcmp(mode, "legacyFailure");
        NSArray *expected = nested ? @[@"data.txt", @"refuse.txt", @"data.txt"] :
            fail ? @[@"data.txt"] : @[@"data.txt", @"refuse.txt"];
        assert([delivered isEqual:expected] && batches == (nested ? 2 : legacy ? 1 : 0));
        int error = file ? -1 : fail ? errAEEventFailed :
            (nested || !strcmp(mode, "legacyCancel")) ? userCanceledErr : 0;
        assert(replies == 1 && result == error && accepted == (error == 0));
        assert(strstr(route, legacy ? "openFiles:" : "openFile:"));
        if (legacy) assert(strstr(route, !strcmp(mode, "legacyEarly") ? "delegate" : "odoc"));
    } else {
        assert(opened == 2);
        if (all || !strcmp(mode, "urls")) {
            assert([delivered isEqual:(@[@"other.unclaimed", @"other.unclaimed"])]);
        } else assert(!delivered.count);
        BOOL xpc = !strcmp(mode, "xpc");
        BOOL foreign = !strcmp(mode, "foreign");
        BOOL fail = !strcmp(mode, "decline") || xpc || foreign;
        if (xpc || foreign) {
            MacWSControllerResult done = pending[1];
            done(nil, NO, [NSError errorWithDomain:foreign ? @"Foreign" : NSCocoaErrorDomain
                                               code:NSXPCConnectionInvalid userInfo:nil]);
            complete(1, YES);
            assert(!replies);
            complete(0, NO);
            assert(result == (foreign ? -1 : NSXPCConnectionInvalid));
        } else if (!synchronous) {
            assert(!replies && pending.count == 2);
            complete(1, !fail);
            complete(1, fail);
            assert(!replies);
            complete(0, YES);
            complete(0, NO);
            assert(result == (fail ? NSUserCancelledError : 0));
        }
        assert(replies == 1 && accepted != fail);
        assert(strstr(route, "NSDocumentController"));
    }
    printf("%s managed=%d delivered=%lu replies=%d accepted=%d\n",
        mode, opened, (unsigned long)delivered.count, replies, accepted);
    app.delegate = nil;
    [delegate release];
    [pending release];
    [delivered release];
    [controller release];
} }
"""


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "macOS AppKit required")
class NativeDocuments(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        contents = cls.root / "DocumentTrial.app/Contents"
        cls.tool = contents / "MacOS/DocumentTrial"
        cls.tool.parent.mkdir(parents=True)
        (contents / "Info.plist").write_bytes(plistlib.dumps(dict(
            CFBundleIdentifier="org.macpad.tests.document-routing",
            NSPrincipalClass="NSApplication", CFBundleExecutable=cls.tool.name,
            CFBundlePackageType="APPL", LSBackgroundOnly=True,
            CFBundleDocumentTypes=[dict(CFBundleTypeName="Text", CFBundleTypeRole="Editor",
                                        LSItemContentTypes=["public.plain-text"],
                                        NSDocumentClass="TrialDocument")],
        )))
        for f in ("data.txt", "second.txt", "refuse.txt", "other.unclaimed"):
            (cls.root / f).write_bytes(b"local fixture")
        subprocess.run(["clang", "-Wall", "-Wextra", "-Werror", "-fno-objc-arc", "-fblocks",
                        "-x", "objective-c", "-", "-framework", "AppKit",
                        "-I", ROOT / "libmachook/Compatibility", "-o", cls.tool],
                       input=SOURCE, text=True, check=True)

    def run_mode(self, *modes):
        for mode in modes:
            with self.subTest(mode=mode):
                trial = subprocess.run([self.tool], capture_output=True, text=True, timeout=12,
                                       env=dict(os.environ, TRIAL_MODE=mode, TRIAL_DIR=str(self.root)))
                self.assertEqual(trial.returncode, 0, trial.stdout + trial.stderr)
                self.assertIn("replies=1", trial.stdout)

    def test_claimed_and_unclaimed_urls_are_disjoint(self):
        self.run_mode("mixed", "urls")

    def test_out_of_order_duplicate_and_inline_controller_replies(self):
        self.run_mode("success", "decline", "inline", "xpc", "foreign")

    def test_legacy_delegate_precedence_and_partial_failure(self):
        self.run_mode("legacy", "single")

    def test_appkit_inline_reply_is_not_lost_or_replayed(self):
        self.run_mode("legacySuccess", "legacyCancel", "legacyFailure")

    def test_appkit_preserves_the_outer_event_and_never_waits_for_a_reply(self):
        self.run_mode("legacyNested", "legacyEarly", "legacyLate")

    def test_no_prerequisite_screen_or_pointer_route(self):
        post = BRIDGE.read_text().split("static void MacWSPostInputOnMainThread(MacWSInputRecord record) {", 1)[1]
        before = post.split('Class screenClass = objc_getClass("NSScreen")', 1)[0]
        self.assertIn("MacWSHandleOpenDocuments(record, application);", before)
        self.assertNotIn("MacWSInstallPressedMouseButtonsBridge", before)
