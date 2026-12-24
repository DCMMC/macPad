"""Run the Host's real reply and retry code with controlled callback ordering."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
HOST = (ROOT / "MacWSHost/main.m").read_text()


def method(name):
    start = HOST.index("- (void)" + name)
    return HOST[start:HOST.index("\n}", start) + 2]


DRIVER = r'''
#import <Foundation/Foundation.h>
#import "macws_control_protocol.h"
#import "macws_stream_protocol.h"
#include <assert.h>
#include <signal.h>
#include <unistd.h>

// Drive the main-queue blocks one at a time, without wall-clock delays.
typedef void (^Reply)(NSDictionary *);
static Reply replies[16];
static unsigned submitted, catalogs, applied, failures;
static dispatch_block_t retry, deadline;
static uint64_t interval;
static void schedule(uint64_t delay, dispatch_block_t block) {
    if (delay == 30 * NSEC_PER_SEC) deadline = block;
    else { interval = delay; retry = block; }
}
#define dispatch_after(t, q, b) schedule(t, b)
#define dispatch_time(start, delta) (delta)
#define MacWSLocalized(cn, en) (en)
#define MacWSInspectApp(...) abort()
#define MacWSLog(...) ((void)0)
#define MacWSRequestNewScene(...) abort()
// WINDOW_IDENTITY
static NSMutableSet *MacWSObservedWindowIdentities, *MacWSPendingWindowSceneIdentities;
static NSMutableSet *MacWSPreviouslyFrontmostWindowIdentities;
static NSMutableDictionary<NSString *, NSNumber *> *MacWSClosingWindowIdentities;
static CFTimeInterval clockTime;
#define CACurrentMediaTime() clockTime

@interface MacWSStreamWindow : NSObject
@property MacWSStreamWindowDescriptor descriptor;
@property (nonatomic, copy) NSString *title;
@end
@implementation MacWSStreamWindow
@end
static uint32_t presented, activated;

@interface Controller : NSObject {
@public
    Controller *_controlClient, *_metalView;
    int _streamMode, _windowID;
    uint64_t _operationRevision;
    NSObject *_openRequest;
    BOOL bootstrap, _bootstrapWindowReplacementPending;
    // PENDING_FIELDS
}
@property int32_t targetPID;
@property BOOL fullscreenInputTransactionActive, completed;
@end
@implementation Controller
- (void)setControlsEnabled:(BOOL)value {}
- (void)setNotice:(NSString *)text success:(BOOL)success {}
- (void)refreshStatus {}
- (void)setFullscreenWorkspaceEnabled:(BOOL)enabled {}
- (void)hideControls {}
- (void)suspendStream {}
- (void)configureStreamMode:(int)mode windowID:(int)window {}
- (void)refreshSemanticMenuWithCompletion:(id)done {}
- (void)requestStreamWindowList { ++catalogs; }
- (BOOL)hasForegroundFullscreenWorkspace { return YES; }
- (BOOL)hasIncomingFullscreenDrawableForWindow:(MacWSStreamWindow *)item {
    return self.completed && (item.descriptor.flags & MacWSStreamWindowFullscreenCanvas);
}
- (void)activateMacWindow:(MacWSStreamWindow *)window {
    assert(!activated);
    activated = window.descriptor.windowID;
}
- (void)openWindowInCurrentScene:(MacWSStreamWindow *)window reason:(NSString *)reason {
    assert(!presented);
    presented = window.descriptor.windowID;
}
- (void)offerDocumentHandler:(NSDictionary *)arguments failure:(NSString *)failure { ++failures; }
- (void)performOperation:(NSString *)op arguments:(NSDictionary *)args completion:(Reply)done {
    assert(submitted < 16);
    replies[submitted++] = done;
}
- (void)applyStatus:(NSDictionary *)status {
    ++applied;
    if (bootstrap) {
        bootstrap = NO;
        [self runOperation:@MACWS_CONTROL_OP_LAUNCH_APP arguments:@{@"app_id":@"terminal"}];
    }
}
// HOST_METHODS
@end

static NSDictionary *accepted(int pid) {
    return @{@"ok":@YES, @"launched_app_pid":@(pid), @"windowserver_running":@YES};
}

static void runRetries(int count, uint64_t expected) {
    for (int i = 0; i < count; ++i) {
        assert(retry && interval == expected);
        dispatch_block_t block = retry;
        retry = nil;
        block();
    }
    assert(!retry);
}

static void lateDocument(Controller *host) {
    [host runOperation:@MACWS_CONTROL_OP_OPEN_DOCUMENTS arguments:@{}];
    replies[submitted - 1](accepted(getpid()));
    runRetries(20, 500 * NSEC_PER_MSEC);
    assert(deadline && host->_pendingApplicationWindowPID == getpid());
}

static MacWSStreamWindow *itemFor(pid_t owner, uint32_t window, uint32_t flags, int width) {
    MacWSStreamWindow *item = [MacWSStreamWindow new];
    item.descriptor = (MacWSStreamWindowDescriptor){
        .ownerPID = owner, .windowID = window, .flags = flags,
        .logicalWidth = width, .logicalHeight = 300,
    };
    return item;
}

static void publish(Controller *host, pid_t owner, uint32_t window, uint32_t flags) {
    [host openPendingApplicationWindowFromCatalog:@[itemFor(owner, window, flags, 400)]];
}

static void windowOrder(Controller *host) {
    uint32_t visible = MacWSStreamWindowVisible | MacWSStreamWindowOnScreen;
    MacWSStreamWindow *blank = itemFor(getpid(), 528, visible, 900);
    MacWSStreamWindow *file = itemFor(getpid(), 529, visible, 300);
    MacWSStreamWindow *key = itemFor(getpid(), 529, visible | MacWSStreamWindowFocused, 300);
    MacWSStreamWindow *panel = itemFor(getpid(), 530, visible | MacWSStreamWindowTransient, 600);
    for (NSArray *batch in @[@[blank, file], @[file, blank]]) {
        MacWSObservedWindowIdentities = nil;
        [host openNewMacWindowsFromCatalog:batch];
        assert(!activated && MacWSObservedWindowIdentities.count == 2);
    }
    MacWSObservedWindowIdentities = nil;
    [host openNewMacWindowsFromCatalog:@[blank, key]];
    assert(activated == 529);
    activated = 0;
    [host openNewMacWindowsFromCatalog:@[blank, key]];
    assert(!activated);
    MacWSObservedWindowIdentities = nil;
    [host openNewMacWindowsFromCatalog:@[panel, file]];
    assert(activated == 529);
    activated = 0;
    host->_metalView.targetPID = getpid();
    [host openNewMacWindowsFromCatalog:@[blank, file]];
    assert(!activated);
    host->_metalView.targetPID = 0;

    lateDocument(host);
    [host openPendingApplicationWindowFromCatalog:@[file, blank]];
    assert(host->_pendingApplicationCandidateWindowID == 529);
    deadline();
    runRetries(1, 500 * NSEC_PER_MSEC);
}

int main(void) { @autoreleasepool {
    Controller *host = [Controller new];
    host->_controlClient = host->_metalView = [Controller new];
    NSString *document = @MACWS_CONTROL_OP_OPEN_DOCUMENTS;
    [host runOperation:document arguments:@{}];
    [host runOperation:document arguments:@{}];
    replies[1](accepted(100));
    replies[0](accepted(200));
    assert(applied == 1 && catalogs == 1 && host->_pendingApplicationWindowPID == 100);

    // Retire a prior ACK immediately, even before we know if the next open succeeds.
    host->_pendingApplicationCandidateWindowID = 77;
    host->_pendingApplicationCandidateSince = 1;
    dispatch_block_t oldRetry = retry, oldDeadline = deadline;
    [host runOperation:document arguments:@{}];
    assert(!host->_pendingApplicationWindowPID && !host->_pendingApplicationCandidateWindowID);
    assert(!host->_pendingApplicationWindowAttempts && !host->_pendingApplicationWindowRetryScheduled);
    assert(!host->_pendingApplicationIdentifier && !host->_pendingApplicationCandidateSince);
    replies[2](@{@"ok":@NO});
    assert(failures == 1 && !host->_pendingApplicationWindowPID);

    // Same PID, new document. Stale timers must not consume its retry or clear it.
    [host runOperation:document arguments:@{}];
    replies[3](accepted(100));
    assert(deadline && retry && host->_pendingApplicationWindowRetryScheduled);
    oldRetry();
    oldDeadline();
    assert(host->_pendingApplicationWindowPID == 100 && catalogs == 2);
    assert(host->_pendingApplicationWindowRetryScheduled);
    runRetries(20, 500 * NSEC_PER_MSEC);
    assert(host->_pendingApplicationWindowPID == 100 && catalogs == 22);
    deadline();
    deadline = nil;
    assert(!host->_pendingApplicationWindowPID && !host->_pendingApplicationWindowAttempts);

    // applyStatus can itself submit a bootstrap launch during an open reply.
    host->bootstrap = YES;
    [host runOperation:document arguments:@{}];
    replies[4](accepted(300));
    assert(submitted == 6 && !retry && !deadline && !host->_pendingApplicationWindowPID);
    replies[5](accepted(400));
    runRetries(20, 500 * NSEC_PER_MSEC);
    assert(!deadline && host->_pendingApplicationWindowPID == 400);

    [host runOperation:@MACWS_CONTROL_OP_LAUNCH_APP arguments:@{@"app_id":@MACWS_CONTROL_APP_CS2}];
    replies[6](accepted(500));
    runRetries(80, 3 * NSEC_PER_SEC);
    assert(!deadline && !host->_pendingApplicationWindowPID);
    assert(submitted == 7);

    // A quiet, late document may produce only one unsolicited catalog.
    // Explicit list requests are the only way to get an unchanged second
    // catalog from MacWSStreamClient. No clock advance alone is evidence.
    uint32_t visible = MacWSStreamWindowVisible;
    lateDocument(host);
    clockTime = 23;
    unsigned before = catalogs;
    publish(host, getpid() + 1, 9, visible);
    publish(host, getpid(), 0, visible);
    publish(host, getpid(), 9, visible | MacWSStreamWindowTransient);
    assert(!retry && !presented);
    publish(host, getpid(), 42, visible);
    assert(!presented);
    clockTime += 0.5;
    if (retry) runRetries(1, 500 * NSEC_PER_MSEC);
    assert(!presented);
    if (catalogs > before) publish(host, getpid(), 42, visible);
    printf("late-window polls=20 extra=%u presented=%u pending=%d\n",
           catalogs - before, presented, !!host->_pendingApplicationWindowPID);
    fflush(stdout);
    assert(catalogs == before + 1 && presented == 42 && !host->_pendingApplicationWindowPID);
    presented = 0;

    // A changed catalog must not authorize a stale candidate. The one
    // fresh query cannot become a new polling loop.
    lateDocument(host);
    publish(host, getpid(), 42, visible);
    clockTime += 0.5;
    runRetries(1, 500 * NSEC_PER_MSEC);
    publish(host, getpid(), 43, visible);
    assert(!retry && !presented);
    deadline();
    assert(!host->_pendingApplicationWindowPID);

    // Losing the candidate before the resample retires the extra query.
    lateDocument(host);
    before = catalogs;
    publish(host, getpid(), 42, visible);
    [host openPendingApplicationWindowFromCatalog:@[]];
    runRetries(1, 500 * NSEC_PER_MSEC);
    assert(catalogs == before && !presented);
    deadline();
    windowOrder(host);

    // Never issue a stale list request after expiry or a same-PID reopen.
    lateDocument(host);
    publish(host, getpid(), 42, visible);
    before = catalogs;
    deadline();
    runRetries(1, 500 * NSEC_PER_MSEC);
    assert(catalogs == before && !presented);
    lateDocument(host);
    publish(host, getpid(), 42, visible);
    oldRetry = retry;
    assert(oldRetry);
    lateDocument(host);
    before = catalogs;
    oldRetry();
    assert(catalogs == before && !presented);
    deadline();
} }
'''


class DocumentGeneration(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "requires Foundation")
    def test_reordered_control_replies_and_bounded_document_followup(self):
        ivars = HOST.split("@implementation MacWSViewController {", 1)[1].split("\n}", 1)[0]
        fields = "\n".join(line for line in ivars.splitlines() if "_pendingApplication" in line)
        methods = "\n".join(map(method, ["clearPendingApplicationWindow {",
                                         "expirePendingDocumentWindowAfterDelivery {",
                                         "schedulePendingApplicationWindowRetry {",
                                         "openPendingApplicationWindowFromCatalog:",
                                         "runOperation:"]))
        start = HOST.index("- (void)openNewMacWindowsFromCatalog:")
        stop = HOST.index("if (![self isWindowDiscoveryCoordinator]) return;", start)
        methods += "\n" + HOST[start:stop] + "}"
        start = HOST.rindex("static NSString *MacWSWindowIdentity(")
        identity = HOST[start:HOST.index("\n}", start) + 2]
        code = DRIVER.replace("// HOST_METHODS", methods).replace("// PENDING_FIELDS", fields)
        code = code.replace("// WINDOW_IDENTITY", identity)
        with tempfile.TemporaryDirectory() as folder:
            replay = Path(folder) / "replay"
            subprocess.run(["clang", "-fobjc-arc", "-framework", "Foundation", "-I", ROOT / "include",
                            "-x", "objective-c", "-", "-o", replay], text=True, input=code, check=True)
            subprocess.run([replay], check=True, timeout=5)

    def test_retirement_and_scene_fallback_respect_the_current_owner(self):
        match = method("openPendingApplicationWindowFromCatalog:")
        self.assertIn("kill(ownerPID, 0) != 0 && errno == ESRCH", match)
        self.assertIn("[self clearPendingApplicationWindow];", match.split("for (MacWSStreamWindow")[0])
        fallback = match.split("title, NO, ^(NSError *error)")[1]
        self.assertLess(fallback.index("request != self->_pendingApplicationRequest"),
                        fallback.index("[self openWindowInCurrentScene:target"))


if __name__ == "__main__":
    unittest.main()
