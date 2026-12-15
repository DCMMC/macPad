"""Exercise the guest ACK writer and hostd poller against the same fake clock."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
BRIDGE = (ROOT / "libmachook/AppInputBridge.m").read_text()
DELIVERY = (ROOT / "macwshostd/Documents/MacWSDocumentDelivery.m").read_text()


def section(text, start, stop):
    return text[text.index(start):text.index(stop, text.index(start))]


DRIVER = r"""
#import <Foundation/Foundation.h>
#include <assert.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#include "macws_host_protocol.h"
#include "MacWSDocumentOpen.h"

// Use a private working directory. All ACK bytes, fsync, rename,
// descriptor checks and cleanup use the actual filesystem.
#undef MACWS_OPEN_DOCUMENT_SIDECAR_PREFIX
#define MACWS_OPEN_DOCUMENT_SIDECAR_PREFIX "./trial"
typedef id (*MacWSMsgID)(id, SEL);
typedef BOOL (*MacWSMsgBoolSEL)(id, SEL, SEL);
typedef void (*MacWSMsgVoidBool)(id, SEL, BOOL);
static double now, activationTime, flushTime;
static int activations, polls;
static MacWSInputRecord request = {.timestamp = 100, .sceneID = 42};
static NSArray *MacWSCopyValidatedOpenDocumentPaths(MacWSInputRecord record) {
    return [@[@"/sample.txt"] copy];
}
static BOOL MacWSRuntimeDiagnosticsEnabled(void) { return NO; }
static void MacWSPublishWindowMetrics(void) {}
static void MacWSNotifyDisplayCatalogChanged(char c) {}
@interface Trial : NSObject @end
@implementation Trial
+ (instancetype)processInfo { static Trial *t; if (!t) t = [Trial new]; return t; }
- (double)systemUptime { return now; }
- (id)delegate { return self; }
- (BOOL)application:(id)sender openFile:(NSString *)file { return YES; }
- (void)activateIgnoringOtherApps:(BOOL)value { ++activations; now += activationTime; }
@end
#define NSProcessInfo Trial
static int flush(int fd) { now += flushTime; return fsync(fd); }
#define fsync flush
// GUEST
static void finalPoll(useconds_t delay) {
    assert(++polls == 1 && delay > 0 && delay <= 20000);
    now = request.timestamp + MACWS_DOCUMENT_REPLY_SECONDS - 0.001;
    MacWSHandleOpenDocuments(request, Trial.processInfo);
    now += 0.002;
}
#define usleep finalPoll
// HOST
int main(void) { @autoreleasepool {
    DocumentFiles files;
    MacWSOpenDocumentPaths(request, files.sidecar, sizeof(files.sidecar),
                           files.ack, sizeof(files.ack));
    double deadline = request.timestamp + MACWS_DOCUMENT_REPLY_SECONDS;
    now = deadline;
    MacWSHandleOpenDocuments(request, Trial.processInfo);
    assert(!activations && access(files.ack, F_OK) < 0);
    now = deadline - 0.05;
    activationTime = 0.20;
    MacWSHandleOpenDocuments(request, Trial.processInfo);
    assert(activations == 1 && access(files.ack, F_OK) < 0);
    now = deadline - 0.05;
    activationTime = 0;
    flushTime = 0.20;
    MacWSHandleOpenDocuments(request, Trial.processInfo);
    assert(activations == 2 && access(files.ack, F_OK) < 0);
    now = deadline - 0.01;
    flushTime = 0;
    assert(WaitForOpenDocumentAck(getpid(), geteuid(), request.sceneID, 1,
                                  &files, deadline) == DocumentReplyAccepted);
    assert(polls == 1 && activations == 3 && access(files.ack, F_OK) < 0);
} }
"""


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "Foundation required")
class DocumentDeadline(unittest.TestCase):
    def test_activation_flush_and_final_poll(self):
        guest = section(BRIDGE, "static void MacWSOpenDocumentPaths(",
                        "static NSArray<NSString *> *MacWSCopyValidatedOpenDocumentPaths(")
        guest += section(BRIDGE, "static BOOL MacWSWriteOpenDocumentAck(",
                         "static void MacWSHandlePerformQuit(")
        host = section(DELIVERY, "typedef struct {", "static BOOL OpenDocumentHostPaths(")
        host += section(DELIVERY, "typedef NS_ENUM(NSInteger, DocumentReply)", "typedef struct {")
        source = DRIVER.replace("// GUEST", guest).replace("// HOST", host)
        with tempfile.TemporaryDirectory() as folder:
            tool = Path(folder) / "trial"
            subprocess.run(["clang", "-fno-objc-arc", "-fblocks", "-Werror",
                            "-framework", "Foundation", "-I", ROOT / "include",
                            "-I", ROOT / "libmachook/Compatibility",
                            "-x", "objective-c", "-", "-o", tool],
                           input=source, text=True, check=True)
            subprocess.run([tool], cwd=folder, capture_output=True, check=True, timeout=5)
            self.assertEqual(list(Path(folder).iterdir()), [tool])
