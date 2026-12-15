"""Exercise Darwin child ownership, exit reason ordering and UI fallback."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "Darwin required")
class LaunchExit(unittest.TestCase):
    def run_probe(self, source):
        with tempfile.TemporaryDirectory() as folder:
            probe = Path(folder) / "exit"
            subprocess.run(["clang", "-x", "objective-c", "-", "-fobjc-arc",
                            "-framework", "Foundation", "-I", ROOT / "macwshostd",
                            "-Wall", "-Wextra", "-Werror", "-o", probe],
                           input=source, text=True, check=True)
            subprocess.run([probe], cwd=folder, timeout=5, check=True)

    def test_live_child_early_exit_and_document_endpoint(self):
        source = (ROOT / "macwshostd/main.m").read_text()
        start = source.index("static BOOL WaitForLaunchEndpoint(")
        endpoint = source[start:source.index("\n}", start) + 2]
        endpoint = endpoint.replace("/var/mnt/rootfs/private/tmp/", "./")
        self.run_probe(r"""
#include "Applications/MacWSLaunchExit.h"
#include <assert.h>
#include <unistd.h>
void HostLog(NSString *format, ...) { (void)format; }
static BOOL IsSocket(const char *path) { return access(path, F_OK) == 0; }
""" + endpoint + r"""
int main(void) { @autoreleasepool {
    for (int i = 0; i < 2; ++i) {
        int gate[2];
        assert(!pipe(gate));
        pid_t pid = fork();
        assert(pid >= 0);
        if (!pid) {
            close(gate[1]);
            char ch;
            read(gate[0], &ch, 1);
            _exit(42);
        }
        close(gate[0]);
        MacWSLaunchExit launch = {.child = pid, .status = -1};
        assert(!MacWSTryReapLaunch(pid, &launch));
        assert(launch.status == -1 && !launch.reason.domain);
        assert(!MacWSTryReapLaunch(0, &launch));
        if (i) assert(!kill(pid, SIGKILL));
        close(gate[1]);
        siginfo_t event = {0};
        assert(!waitid(P_PID, pid, &event, WEXITED | WNOWAIT) && event.si_pid == pid);
        MacWSLaunchExit other = {.child = getpid(), .status = -1};
        assert(!MacWSTryReapLaunch(pid, &other) && other.status == -1);
        assert(!WaitForLaunchEndpoint(pid, 1.0, &launch));
        if (i) {
            assert(WIFSIGNALED(launch.status) && WTERMSIG(launch.status) == SIGKILL);
            NSString *message = MacWSLaunchExitMessage(@"Trial", launch, YES, YES);
            assert([message containsString:@"文稿"] && [message containsString:@"信号 9"]);
            assert(![message containsString:@"签名"] && ![message containsString:@"执行策略"]);
        } else {
            assert(WIFEXITED(launch.status) && WEXITSTATUS(launch.status) == 42);
            assert([MacWSLaunchExitMessage(@"Trial", launch, NO, NO) containsString:@"状态 42"]);
        }
        assert(waitpid(pid, NULL, WNOHANG) == -1 && errno == ECHILD);
    }
} }
""")

    def test_reason_precedes_reap_and_incomplete_evidence_is_discarded(self):
        self.run_probe(r"""
#import <Foundation/Foundation.h>
#include "../include/macws_process_ancestry.h"
#include <assert.h>
#include <sys/wait.h>
static int step, mode;
static int peek(idtype_t type, id_t pid, siginfo_t *event, int flags) {
    assert(type == P_PID && pid == 42 && flags == (WNOWAIT | WNOHANG | WEXITED));
    assert(++step == 1);
    if (mode == 1) return -1;
    if (mode != 2) event->si_pid = 42;
    return 0;
}
static int readReason(int pid, int flavor, uint64_t arg, void *out, int size);
static pid_t reap(pid_t pid, int *out, int flags) {
    assert(pid == 42 && flags == WNOHANG);
    assert(++step == (mode == 1 ? 2 : 3));
    if (mode == 3) { errno = ECHILD; return -1; }
    *out = SIGKILL;
    return pid;
}
#define waitid peek
#define waitpid reap
#define proc_pidinfo readReason
#include "Applications/MacWSLaunchExit.h"
void HostLog(NSString *format, ...) { (void)format; }
static int readReason(int pid, int flavor, uint64_t arg, void *out, int size) {
    assert(++step == 2 && pid == 42 && flavor == 25 && !arg && size == 24);
    *(MacWSExitReason *)out = (MacWSExitReason){9, 8, 0, 2000};
    return mode == 4 ? size - 1 : size;
}
int main(void) { @autoreleasepool {
    for (mode = 0; mode <= 4; ++mode) {
        step = 0;
        MacWSLaunchExit launch = {.child = 42, .status = -1};
        BOOL done = MacWSTryReapLaunch(42, &launch);
        assert(done == (mode != 2 && mode != 3));
        assert(launch.status == (done ? SIGKILL : -1));
        assert(launch.reason.domain == (mode == 0 ? 9u : 0u));
        if (!done) continue;
        NSString *message = MacWSLaunchExitMessage(@"Trial", launch, NO, YES);
        assert([message containsString:@"安装文件已保留"]);
        assert([message containsString:@"执行策略"] == (mode == 0));
    }
    assert(!MacWSLaunchExitAdvice((MacWSExitReason){.domain=2, .code=9}));
    assert(!MacWSLaunchExitAdvice((MacWSExitReason){.domain=9, .code=2}));
    NSString *load = MacWSLaunchExitAdvice((MacWSExitReason){.domain=9, .code=1, .flags=0x40});
    assert([load containsString:@"未能载入"] && ![load containsString:@"签名"]);
    assert(!MacWSLaunchExitAdvice((MacWSExitReason){.domain=9, .code=8, .flags=4}));
    assert(!MacWSLaunchExitAdvice((MacWSExitReason){.domain=3, .flags=4}));
    assert([MacWSLaunchExitAdvice((MacWSExitReason){.domain=1}) containsString:@"内存"]);
    assert([MacWSLaunchExitAdvice((MacWSExitReason){.domain=3}) containsString:@"签名"]);
    assert([MacWSLaunchExitAdvice((MacWSExitReason){.domain=6}) containsString:@"动态加载"]);
    assert([MacWSLaunchExitAdvice(((MacWSExitReason){.domain=9, .code=14})) containsString:@"平台"]);
} }
""")
