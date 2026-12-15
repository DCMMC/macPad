"""Compile the session store against simulated and real child process exits."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
APPS = ROOT / "macwshostd/Applications"


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "Foundation required")
class StopUserApps(unittest.TestCase):
    def test_stop_precedes_desktop_teardown(self):
        daemon = (ROOT / "macwshostd/main.m").read_text()
        stop = daemon.split("static BOOL StopGUI(NSString **message) {", 1)[1].split("\n}", 1)[0]
        self.assertLess(stop.index("stopStandaloneApplications:message"), stop.index("RunCommand("))
        self.assertIn("if (![gApplicationSessions stopStandaloneApplications:message]) return NO;", stop)
        self.assertNotIn("kKillall", stop)
        self.assertIn("carrier.matchesLiveProcess", stop)

    def test_identity_revalidation_and_failed_stop(self):
        program = r"""
#import "MacWSApplicationSessions.h"
#include <assert.h>
#include <errno.h>
#include <signal.h>
#include <unistd.h>
#include <sys/wait.h>
#include <spawn.h>
extern char **environ;
static NSString *app = @"/Users/mobile/Applications/A.app/Contents/MacOS/main";
static NSString *helper = @"/Users/mobile/Applications/A.app/Contents/Helpers/X.app/Contents/MacOS/main";
static NSString *other = @"/Applications/A.app/Contents/MacOS/main";
static NSString *editor = @"/System/Applications/TextEdit.app/Contents/MacOS/TextEdit";
static pid_t owner, swapped, untouched;
static BOOL changed;
void HostLog(NSString *format, ...) { (void)format; }
NSString *RootExecutablePathForPID(pid_t pid) {
    if (pid == swapped) return other;
    if (pid == untouched) return helper;
    if (pid != owner) return nil;
    int status = 0;
    if (waitpid(owner, &status, WNOHANG) == owner) {
        assert(WIFSIGNALED(status) && WTERMSIG(status) == SIGTERM);
        changed = YES;
        return other; // PID changed hands after TERM.
    }
    return editor;
}
static pid_t startChild(BOOL ignore) {
    pid_t pid;
    char *args[] = {"/bin/sleep", "12", NULL};
    if (ignore) signal(SIGTERM, SIG_IGN);
    assert(!posix_spawn(&pid, args[0], NULL, NULL, args, environ));
    if (ignore) signal(SIGTERM, SIG_DFL);
    return pid;
}
static void cleanup(pid_t pid) {
    int status;
    assert(!waitpid(pid, &status, WNOHANG));
    assert(!kill(pid, SIGKILL));
    assert(waitpid(pid, &status, 0) == pid);
}
int main(void) { @autoreleasepool {
    assert(MacWSIsLibraryExecutable(app));
    assert(MacWSIsLibraryExecutable(editor));
    assert(MacWSIsLibraryExecutable(@"/System/Applications/Utilities/T.app/Contents/MacOS/T"));
    assert(MacWSIsLibraryExecutable(@"/System/Volumes/Preboot/Cryptexes/App/System/Applications/Safari.app/Contents/MacOS/Safari"));
    assert(!MacWSIsLibraryExecutable(helper));
    assert(!MacWSIsLibraryExecutable(@"/System/Library/CoreServices/Dock.app/Contents/MacOS/Dock"));
    assert(!MacWSIsLibraryExecutable(@"/Applications/.Stage.app/Contents/MacOS/Test"));
    assert(!MacWSIsLibraryExecutable(@"/Applications/More/A.app/Contents/MacOS/Test"));
    MacWSApplicationSessions *sessions = [MacWSApplicationSessions new];
    for (NSNumber *pid in @[@0, @1, @(getpid())])
        [sessions trackIdentifier:@"custom-path" executable:app pid:pid.intValue];
    assert(!sessions.count);
    untouched = startChild(NO);
    swapped = startChild(NO);
    [sessions trackIdentifier:@"custom-path" executable:app pid:swapped];
    [sessions trackIdentifier:@"custom-path" executable:helper pid:untouched];
    [sessions trackIdentifier:@"managed-job" executable:other pid:swapped];
    assert(![sessions liveOwnerOfExecutable:app]);
    assert([sessions liveOwnerOfExecutable:other] == swapped);
    assert([[sessions sessionForPID:swapped].identifier isEqual:@"managed-job"]);
    NSString *message = nil;
    for (int i = 0; i < 2; i++) {
        changed = NO;
        owner = startChild(i);
        [sessions trackIdentifier:@"custom-path" executable:editor pid:owner];
        MacWSApplicationSession *first = [sessions sessionForPID:owner];
        [sessions trackIdentifier:@"custom-path" executable:editor pid:owner];
        assert([sessions sessionForPID:owner] == first);
        assert(sessions.count == 3 && [sessions liveOwnerOfExecutable:editor] == owner);
        if (!i) {
            assert([sessions stopStandaloneApplications:&message] && changed && !message);
            assert(![sessions liveOwnerOfExecutable:editor]);
        } else {
            assert(![sessions stopStandaloneApplications:&message] && !changed);
            assert([message containsString:@"TextEdit"] && sessions.count == 3);
            cleanup(owner);
        }
        assert([[sessions removePID:owner] isEqualToString:@"custom-path"]);
        assert(![sessions removePID:owner]);
    }
    cleanup(swapped);
    cleanup(untouched);
    [sessions removeAllObjects];
    assert(!sessions.count);
    puts("workspace-stop catalog=retired unrelated=preserved timeout=refused");
} }
"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "stop"
            subprocess.run(["clang", "-fobjc-arc", "-framework", "Foundation", "-I",
                            APPS, "-Wall", "-Werror", "-x", "objective-c", "-",
                            APPS / "MacWSApplicationSessions.m", "-o", path],
                           input=program, text=True, check=True)
            subprocess.run([path], timeout=8, check=True)

    def test_reused_pid_independent_instances_and_managed_owners(self):
        program = r"""
#define proc_pidinfo processInfo
#import "MacWSApplicationSessions.h"
#import "../MacWSHostLog.h"
#include <assert.h>
#include <signal.h>
#include <unistd.h>
static NSString *app = @"/Users/mobile/Applications/Editor.app/Contents/MacOS/Editor";
static NSString *helper = @"/Users/mobile/Applications/Editor.app/Contents/Helpers/A.app/Contents/MacOS/A";
static int signals[9], births[9], uids[9];
static BOOL zombie[9], stale[9];
int processInfo(int pid, int flavor, uint64_t arg, void *buffer, int size) {
    assert(pid >= 10 && pid <= 18 && flavor == 3 && arg == 0);
    assert(size == sizeof(MacWSProcBSDInfo));
    int i = pid - 10;
    if (i == 8) return size - 4;
    *(MacWSProcBSDInfo *)buffer = (MacWSProcBSDInfo) {
        .pbi_pid = pid, .pbi_uid = uids[i], .pbi_status = zombie[i] ? SZOMB : 2,
        .pbi_start_tvsec = 10, .pbi_start_tvusec = births[i],
    };
    return size;
}
void HostLog(NSString *format, ...) { (void)format; }
NSString *RootExecutablePathForPID(pid_t pid) {
    return pid == 14 || stale[pid-10] ? helper : app;
}
static int signalOwner(pid_t pid, int sig) {
    if (!sig) return 0;
    assert(sig == SIGTERM && (pid == 10 || pid == 11));
    signals[pid-10]++;
    births[pid-10]++; // same PID, UID and executable, immediately after TERM
    return 0;
}
#define kill signalOwner
#import "MacWSApplicationSessions.m"
int main(void) { @autoreleasepool {
    MacWSApplicationSessions *sessions = [MacWSApplicationSessions new];
    for (int i = 0; i < 9; i++) uids[i] = 501;
    [sessions trackIdentifier:@"custom-path" executable:app pid:10];
    [sessions trackIdentifier:@"custom-path" executable:app pid:11];
    assert(sessions.count == 2 && [sessions selectedOwnerOfExecutable:app] == 11);
    MacWSApplicationSession *prior = [sessions sessionForPID:11];
    births[1]++;
    assert(!prior.matchesLiveProcess);
    assert(![sessions selectedOwnerOfExecutable:app]); // document may not change owners
    assert([sessions liveOwnerOfExecutable:app] == 10); // subsequent open may reuse the sibling
    [sessions trackIdentifier:@"custom-path" executable:app pid:11];
    assert(prior != [sessions sessionForPID:11]);
    assert([sessions liveOwnerOfExecutable:app] == 11 && sessions.count == 2);
    [sessions trackIdentifier:@"custom-path" executable:app pid:10];
    assert([sessions selectedOwnerOfExecutable:app] == 10);
    assert([[sessions removePID:10] isEqual:@"custom-path"]);
    assert([sessions selectedOwnerOfExecutable:app] == 11 && sessions.count == 1);
    [sessions trackIdentifier:@"custom-path" executable:app pid:10];
    [sessions trackIdentifier:@"managed-job" executable:app pid:12];
    [sessions trackIdentifier:@"custom-path" executable:app pid:12];
    assert([[sessions sessionForPID:12].identifier isEqual:@"managed-job"]);
    [sessions trackIdentifier:@"custom-path" executable:app pid:13];
    births[3]++;
    [sessions trackIdentifier:@"custom-path" executable:helper pid:14];
    [sessions trackIdentifier:@"custom-path" executable:app pid:15];
    uids[5] = 0;
    assert(![sessions selectedOwnerOfExecutable:app]);
    [sessions trackIdentifier:@"custom-path" executable:app pid:15];
    assert(![sessions selectedOwnerOfExecutable:app]);
    [sessions trackIdentifier:@"custom-path" executable:app pid:16];
    stale[6] = YES;
    zombie[7] = YES;
    [sessions trackIdentifier:@"custom-path" executable:app pid:17];
    [sessions trackIdentifier:@"custom-path" executable:app pid:18];
    assert(sessions.count == 7);
    assert([sessions stopStandaloneApplications:NULL]);
    assert(signals[0] == 1 && signals[1] == 1);
    assert([sessions liveOwnerOfExecutable:app] == 12);
    puts("multi-instance siblings=2 reaped=independent stale=refused managed=preserved");
} }
"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "sessions"
            subprocess.run(["clang", "-fobjc-arc", "-framework", "Foundation", "-I",
                            APPS, "-Wall", "-Wextra", "-Werror", "-x", "objective-c",
                            "-", "-o", path], input=program, text=True, check=True)
            subprocess.run([path], timeout=5, check=True)
