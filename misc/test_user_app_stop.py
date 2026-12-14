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
    NSString *message = nil;
    for (int i = 0; i < 2; i++) {
        changed = NO;
        owner = startChild(i);
        [sessions trackIdentifier:@"TextEdit" executable:editor pid:owner];
        [sessions trackIdentifier:@"custom-path" executable:editor pid:owner];
        assert(sessions.count == 4 && [sessions liveOwnerOfExecutable:editor] == owner);
        if (!i) {
            assert([sessions stopStandaloneApplications:&message] && changed && !message);
            assert(![sessions liveOwnerOfExecutable:editor]);
        } else {
            assert(![sessions stopStandaloneApplications:&message] && !changed);
            assert([message containsString:@"TextEdit"] && sessions.count == 4);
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
