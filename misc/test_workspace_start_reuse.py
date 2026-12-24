"""Compile the production hostd decision and exercise it with local job snapshots."""
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
HOSTD = ROOT / "macwshostd"
SOURCE = (HOSTD / "main.m").read_text()
HEADER = "PID\tStatus\tLabel\n"
LABELS = ["UIKitApplication:com.macwsguide." + name
          for name in ("windowserver", "input", "display", "osxvnc")]
LABELS.extend(["com.macwsguide.dock", "com.macwsguide.watchdog"])
READY = "schema=macws-gui-start-v1\nphase=ready\nmode=coexist\n"


def function(signature):
    start = SOURCE.index(signature)
    return SOURCE[start:SOURCE.index("\n}", start) + 2] + "\n"


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "Foundation required")
class WorkspaceStart(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.base = Path(tmp.name)
        cls.runner = cls.base / "probe"
        cls.owners = []
        for _ in LABELS:
            child = subprocess.Popen(["/bin/sleep", "90"])
            cls.addClassCleanup(child.wait)
            cls.addClassCleanup(child.terminate)
            cls.owners.append(child.pid)
        cls.rows = [f"{pid}\t0\t{label}\n" for pid, label in zip(cls.owners, LABELS)]
        program = r"""
#import "Workspace/MacWSWorkspaceJobs.h"
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#define HostLog(...) ((void)0)
static const char *kLaunchctl = "./list-jobs", *kGUIStartState = "state";
static const char *kInputSocket = "input", *kVNCPointerProxySocket = "pointer";
static BOOL RootFSReady(void) { return access("root", F_OK) == 0; }
static int starts;
static BOOL StartGUI(BOOL experimental, NSString **message) {
    starts++;
    return experimental && message && rename("after", "jobs") == 0;
}
""" + function("static BOOL IsSocket(") + function("static NSString *ReadSmallTextFile(") + \
            function("static NSString *GUIStartStateValue(") + function("static BOOL StartOrReuseWorkspace(")
        program += r"""
int main(void) { @autoreleasepool {
    NSString *message = nil;
    BOOL first = StartOrReuseWorkspace(YES, &message);
    BOOL second = first && StartOrReuseWorkspace(YES, &message);
    printf("%d %d %d\n", first, second, starts);
} }
"""
        subprocess.run(["clang", "-x", "objective-c", "-", "-I", HOSTD, "-fobjc-arc",
                        "-Wall", "-Wextra", "-Werror", "-framework", "Foundation",
                        HOSTD / "Workspace/MacWSWorkspaceJobs.m", "-o", cls.runner],
                       input=program, text=True, check=True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "state").write_text(READY)
        (self.dir / "root").touch()
        for name in ("input", "pointer"):
            endpoint = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            self.addCleanup(endpoint.close)
            endpoint.bind(str(self.dir / name))
        self.command("cat jobs")

    def command(self, body):
        path = self.dir / "list-jobs"
        path.write_text('#!/bin/sh\n[ "$1" = list ] || exit 99\n' + body + "\n")
        path.chmod(0o755)

    def check(self, snapshot, result="0 0 0"):
        (self.dir / "jobs").write_text(snapshot)
        reply = subprocess.check_output([self.runner], cwd=self.dir, timeout=6, text=True)
        self.assertEqual(reply.strip(), result)

    def test_queued_start_creates_once_then_reuses(self):
        (self.dir / "after").write_text(HEADER + "".join(self.rows))
        self.check(HEADER + "23\t0\tother\n", "1 1 1")
        # The first job would be lost by a 32 KiB output tail.
        self.check(HEADER + "".join(self.rows) + "24\t0\tother\n" * 5000, "1 1 0")

    def test_no_restart_on_invalid_or_incomplete_snapshot(self):
        full = HEADER + "".join(self.rows)
        for data in ("", HEADER, full.rstrip(), full[4:], full + self.rows[0],
                     full + "bad\n", full + "23\t0\tother\n" * 100000,
                     full.replace(str(self.owners[1]), str(self.owners[0]), 1),
                     full.replace(str(self.owners[2]), "2000000000", 1)):
            self.check(data)
        for row in self.rows[1:]:
            self.check(full.replace(row, ""))
        self.command("cat jobs; exit 42")
        self.check(full)

    def test_incomplete_command_cannot_hang_queued_start(self):
        # Emit an otherwise valid cold-start snapshot, then hang in the
        # same process. The reader has to dispose of it before returning.
        self.command("cat jobs; exec /bin/sleep 30")
        self.check(HEADER + "23\t0\tother\n")

    def test_live_workspace_preserved_if_endpoint_or_state_incomplete(self):
        full = HEADER + "".join(self.rows)
        for state in ("", READY.replace("ready", "services"), READY.replace("coexist", "exclusive")):
            (self.dir / "state").write_text(state)
            self.check(full)
        (self.dir / "state").write_text(READY)
        (self.dir / "root").unlink()
        self.check(full)
        (self.dir / "root").touch()
        (self.dir / "pointer").unlink()
        (self.dir / "pointer").touch()
        self.check(full)

    def test_only_ordinary_start_uses_reuse(self):
        serve = SOURCE[SOURCE.index("static void ServeRequest("):]
        self.assertEqual(serve.count("StartOrReuseWorkspace("), 1)
        self.assertIn("StartOrReuseWorkspace(experimental, &message)",
                      serve.split("MACWS_CONTROL_OP_START)", 1)[1].split("MACWS_CONTROL_OP_STOP)", 1)[0])
        repair = serve.split("MACWS_CONTROL_OP_REPAIR_DESKTOP)", 1)[1].split("MACWS_CONTROL_OP_RECOVER)", 1)[0]
        self.assertIn("StartGUI(NO, &startMessage)", repair)
        self.assertIn("stopped && StartGUI(NO,", repair)

    def test_known_shortcuts_and_tracked_pid_are_exact(self):
        program = r"""
#import <Foundation/Foundation.h>
#include <unistd.h>
#include <signal.h>
#import "Applications/MacWSApplicationSessions.h"
#include "../include/macws_intel_launch.h"
#include "../include/macws_control_protocol.h"
static MacWSApplicationSessions *gApplicationSessions;
void HostLog(NSString *format, ...) { (void)format; }
static NSString *path;
NSString *RootExecutablePathForPID(pid_t pid) {
    return pid == getppid() ? path : nil;
}
static const char *kVSCodeExecutable = "/Applications/VSCode/Electron";
static const char *kVSCodeBundleExecutable = "/Applications/VSCode/Code";
static const char *kSteamOuterExecutable = "/Applications/Steam/steam";
static const char *kSteamLiveExecutable = "/Steam/live/steam";
static const char *kWeatherExecutable = "/System/Weather";
static const char *kAsphaltExecutable = "/Applications/Asphalt";
static const struct { const char *identifier, *rootPath; } kAllowedApps[] = {
    {"terminal", "/System/Terminal"}, {"sublime", "/Applications/Sublime Text.app/Contents/MacOS/sublime_text"}
};
""" + function("static const char *ShortcutForGuestExecutable(") + function("static pid_t TrackedApplicationOwner(")
        program += r"""
int main(void) { @autoreleasepool {
    assert(!strcmp(ShortcutForGuestExecutable(@(kVSCodeExecutable)), "vscode"));
    assert(!strcmp(ShortcutForGuestExecutable(@MACWS_HOI4_EXECUTABLE), "hoi4"));
    assert(!strcmp(ShortcutForGuestExecutable(@(kVSCodeBundleExecutable)), "vscode"));
    assert(!strcmp(ShortcutForGuestExecutable(@(kSteamOuterExecutable)), "steam"));
    assert(!strcmp(ShortcutForGuestExecutable(@(kSteamLiveExecutable)), "steam"));
    assert(!strcmp(ShortcutForGuestExecutable(@"/System/Terminal"), "terminal"));
    NSString *original = @(kAllowedApps[1].rootPath);
    NSString *copy = [@"/Users/mobile" stringByAppendingString:original];
    assert(!strcmp(ShortcutForGuestExecutable(original), "sublime"));
    assert(!ShortcutForGuestExecutable(copy));
    assert(!ShortcutForGuestExecutable(@"/Users/mobile/Applications/VSCode/Code"));
    gApplicationSessions = [MacWSApplicationSessions new];
    [gApplicationSessions trackIdentifier:@"custom-path" executable:copy pid:getppid()];
    path = original;
    assert(!TrackedApplicationOwner(copy));
    assert(!TrackedApplicationOwner(original));
    path = copy;
    // The fixture uses the actual parent process on this Mac.
    assert(TrackedApplicationOwner(copy) == (geteuid() == 501 ? getppid() : 0));
} }
"""
        probe = self.dir / "route"
        subprocess.run(["clang", "-x", "objective-c", "-", "-fobjc-arc", "-Wall",
                        "-Wextra", "-Werror", "-framework", "Foundation", "-I", HOSTD,
                        HOSTD / "Applications/MacWSApplicationSessions.m", "-o", probe],
                       input=program, text=True, check=True)
        subprocess.run([probe], timeout=3, check=True)
