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
#include <assert.h>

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

@interface Controller : NSObject {
@public
    Controller *_controlClient, *_metalView;
    int _streamMode, _windowID;
    uint64_t _operationRevision;
    NSObject *_openRequest;
    BOOL bootstrap;
    // PENDING_FIELDS
}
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
                                         "runOperation:"]))
        code = DRIVER.replace("// HOST_METHODS", methods).replace("// PENDING_FIELDS", fields)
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
