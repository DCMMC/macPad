"""Compile hostd's real path routing, startup and document transaction on macOS."""
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "macwshostd/main.m").read_text()


def function(signature):
    start = SOURCE.rindex("static " + signature + "(")
    return SOURCE[start:SOURCE.index("\n}", start) + 2] + "\n"


def constants(*names):
    result = ""
    for name in names:
        start = SOURCE.index("static const char *const " + name + " =")
        result += SOURCE[start:SOURCE.index(";", start) + 1] + "\n"
    return result


PREAMBLE = r"""
#import <Foundation/Foundation.h>
#include <assert.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/sysctl.h>
#include <xpc/xpc.h>
#include <os/lock.h>
#include <stdatomic.h>
#include <spawn.h>
#include "macws_app_bundle.h"
#include "macws_control_protocol.h"
#include "macws_host_protocol.h"
#include "MacWSApplicationPath.h"
#include "MacWSUserEnvironment.h"
#include "MacWSProcessGeneration.h"
#include "MacWSLaunchExit.h"
#include "Documents/MacWSDocumentDelivery.h"
extern char **environ;
static const char *kRootFS = ".", *kChrootExec = "/unused";
static int launches, windows, special, prepared, sent, resolved;
int transfers;
NSString *mode;
static os_unfair_lock gStateLock = OS_UNFAIR_LOCK_INIT;
static NSString *gActiveAppID, *executable;
static pid_t gActiveAppPID, registeredPID;
void HostLog(NSString *format, ...) {}
static pid_t TrackedApplicationOwner(NSString *path) {
    if (![path isEqual:executable] || [mode isEqual:@"stale"] ||
        ([mode isEqual:@"replaced"] && transfers)) return 0;
    return registeredPID;
}
@interface SessionProbe : NSObject
+ (pid_t)selectedOwnerOfExecutable:(NSString *)path;
@end
@implementation SessionProbe
+ (pid_t)selectedOwnerOfExecutable:(NSString *)path {
    return TrackedApplicationOwner(path);
}
@end
#define gApplicationSessions SessionProbe
static MacWSProcessGeneration generation;
static NSString *image;
static MacWSProcessGeneration ReadGeneration(pid_t pid) {
    assert(pid == getppid());
    MacWSProcessGeneration observed = generation;
    if ([mode isEqual:@"recycled-before-endpoint"]) generation.micros++;
    return observed;
}
#define MacWSReadProcessGeneration ReadGeneration
#define RootExecutablePathForPID(pid) image
static void TrackApplicationSession(NSString *label, NSString *path, pid_t pid) {
    registeredPID = pid;
    executable = path;
    // Simulate an unrelated frontmost app at delivery time.
    gActiveAppPID = 1;
}
static int spawnOwner(pid_t *pid, char *const args[], char **environment) {
    if ([@(args[4]) hasPrefix:@MACWS_USER_APP_ROOT]) {
        const char *entries[MacWSUserEnvironmentCount];
        size_t n = MacWSUserEnvironment(kRootFS, entries);
        for (size_t i = 0; i < n; i++) {
            int count = 0;
            for (char **e = environment; *e; e++)
                if (!strcmp(*e, entries[i])) count++;
            assert(count == 1);
        }
        assert(!strcmp(entries[4], "MACWS_SYNTHETIC_MOBILE_USER=1"));
        assert(!strcmp(entries[5], "MACWS_APP_MOUNT_COMPAT=1"));
    }
    launches++;
    assert(!strcmp(args[1], [@(args[4]) hasPrefix:@MACWS_USER_APP_ROOT] ? "501" : "0"));
    *pid = getppid();
    image = @(args[4]);
    generation = (MacWSProcessGeneration){*pid, atoi(args[1]), 1234, 42};
    if ([mode isEqual:@"wrong-launch-uid"]) generation.uid = 0;
    return 0;
}
#define SpawnMacOSApplication(pid,file,actions,args,env,app) spawnOwner(pid,args,env)
#define HasExecutableFileMode(file) (access(file, X_OK) == 0)
#define RefreshUserApplicationRecord(...) ((void)0)
#define JobHasPID(...) YES
#define FindRunningRootExecutable(...) 0
#define FindRunningSteamExecutable() 1101
#define PrepareSystemApplicationCode(...) YES
#define RootApplicationRequiresNativeMetal(...) NO
#define BeginApplicationChildReaper(...) ((void)0)
#define ReopenForPresentation(...) (++windows, YES)
#define RequestApplicationReopen(...) (++windows, YES)
#define RequestFinderBrowserWindow(...) (++windows, YES)
#define WaitForWindowMetricsFlagsAfterGeneration(...) (++windows, YES)
#define WaitForWindowMetrics(...) (++windows, YES)
#define WaitForInitialApplicationWindow(...) (++windows, YES)
static BOOL CheckSettingsExtensionProcess(pid_t pid, NSTimeInterval timeout, NSString **message) {
    assert(pid == getppid() && timeout > 0);
    ++windows;
    if (![mode isEqual:@"extension-failure"]) return YES;
    *message = @"missing-extension";
    return NO;
}
static int retired;
#define TerminateWindowlessRootExecutable(...) (++retired, NO)
#define LaunchVSCode(...) (special=1, YES)
#define LaunchMapsViaUIKitCarrier(...) (special=2, YES)
#define LaunchWeatherViaUIKitCarrier(...) (special=3, YES)
#define LaunchSteam(window,msg) (special=4, (window))
#define LaunchCS2(online,msg) (special=(online)?6:5, YES)
#define LaunchAsphaltViaUIKitCarrier(...) (special=7, YES)
#define LaunchGeekbench(...) (special=8, YES)
#define EnsureRunningBoardSettingsBridge(...) (++prepared, YES)
#define PrepareSettingsExtensions(...) (++prepared, YES)
#define RetireRootExecutableForCatalogRefresh(...) NO
static NSString *batchFile = @"/Users/Shared/MacWS Imports/6117A448-B351-4750-B080-2C4BA3487215/sample.txt";
static NSString *ResolveImportedDocumentApplication(NSString *path, NSString **message) {
    resolved++;
    assert([path isEqual:batchFile]);
    return [mode isEqual:@"no-handler"] ? nil : @"/Applications/Microsoft Word.app/Contents/MacOS/Microsoft Word";
}
"""

# Hostd normally runs as root, guest applications as root or 501. Exercise
# the descriptor handoff on a private file without requiring privileged tests.
OWNER_FIXTURE = r"""
#import <Foundation/Foundation.h>
#include <assert.h>
#include <sys/sysctl.h>
#include <sys/stat.h>
#include <unistd.h>
extern int transfers;
extern NSString *mode;
static int chownProbe(int fd, uid_t uid, gid_t gid) {
    assert(uid == 501 && gid == (gid_t)-1);
    transfers++;
    if ([mode isEqual:@"chown-failed"]) { errno = EPERM; return -1; }
    return fchown(fd, getuid(), gid);
}
static int processInfo(int *mib, size_t count, struct kinfo_proc *process) {
    assert(count == 4 && mib[2] == KERN_PROC_PID && mib[3] == getppid());
    process->kp_proc.p_pid = mib[3];
    process->kp_eproc.e_ucred.cr_uid = [mode isEqual:@"wrong-process-uid"] ? 0 : 501;
    return 0;
}
static int endpointInfo(const char *path, struct stat *info) {
    int result = lstat(path, info);
    assert(result || info->st_uid == getuid());
    info->st_uid = [mode isEqual:@"wrong-endpoint-uid"] ? 0 : 501;
    return result;
}
static int ackInfo(int fd, struct stat *info) {
    int result = fstat(fd, info);
    assert(result || info->st_uid == getuid());
    info->st_uid = [mode isEqual:@"wrong-ack-uid"] ? 0 : 501;
    return result;
}
#define geteuid() 0
#define fchown chownProbe
#define sysctl(mib,count,proc,...) processInfo(mib,count,proc)
#define lstat endpointInfo
#define fstat ackInfo
#import "Documents/MacWSDocumentDelivery.m"
"""

RECEIVER = r"""
static BOOL SendAppInputRecord(pid_t pid, MacWSInputRecord *record, int *error) {
    sent++;
    assert(pid == getppid() && record->targetPID == pid && record->sceneID != 0);
    assert(record->kind == MacWSInputKindOpenDocuments);
    char path[PATH_MAX], ack[PATH_MAX];
    snprintf(path, sizeof(path), ".%s.%d.%016llx.plist",
             MACWS_OPEN_DOCUMENT_SIDECAR_PREFIX, pid, (unsigned long long)record->sceneID);
    snprintf(ack, sizeof(ack), ".%s_ack.%d.%016llx.bin",
             MACWS_OPEN_DOCUMENT_SIDECAR_PREFIX, pid, (unsigned long long)record->sceneID);
    struct stat info;
    assert(lstat(path, &info) == 0 && S_ISREG(info.st_mode) && (info.st_mode & 0777) == 0600);
    NSDictionary *data = [NSDictionary dictionaryWithContentsOfFile:@(path)];
    assert([data[@"target_pid"] intValue] == pid);
    assert([data[@"nonce"] unsignedLongLongValue] == record->sceneID);
    NSArray *expected = [mode isEqual:@"provider"] ? @[batchFile] : @[@"/sample.txt", @"/other.txt"];
    assert([data[@"paths"] isEqual:expected]);
    if ([mode isEqual:@"send-failed"]) return NO;
    MacWSOpenDocumentAck result = {
        MACWS_OPEN_DOCUMENT_ACK_MAGIC, MACWS_OPEN_DOCUMENT_ACK_VERSION,
        sizeof(result), record->sceneID, pid, (uint32_t)expected.count
    };
    if ([mode isEqual:@"wrong-nonce"]) result.nonce++;
    if ([mode isEqual:@"wrong-count"]) result.acceptedCount++;
    if ([mode isEqual:@"wrong-pid"]) result.targetPID++;
    int descriptor = open(ack, O_CREAT | O_EXCL | O_WRONLY, 0600);
    assert(descriptor >= 0 && write(descriptor, &result, sizeof(result)) == sizeof(result));
    if ([mode isEqual:@"public-ack"]) assert(fchmod(descriptor, 0644) == 0);
    close(descriptor);
    return YES;
}
"""

RUN = r"""
int main(int argc, char **argv) { @autoreleasepool {
    mode = @(argv[1]);
    NSString *message = nil;
    if ([mode isEqual:@"extension-failure"]) {
        for (int attempt = 0; attempt < 2; ++attempt) {
            message = nil;
            assert(!LaunchAllowedApp("system-settings", NO, &message));
            assert([message isEqual:@"missing-extension"]);
            assert(!retired && launches == 1 && registeredPID == getppid());
            assert(windows == (attempt + 1) * 2);
        }
        return 0;
    }
    if ([mode isEqual:@"special"]) {
        const char *names[] = {"vscode","maps","weather","steam","cs2","cs2-online","asphalt"};
        for (int i = 0; i < 7; ++i) {
            assert(LaunchAllowedApp(names[i], YES, &message));
            assert(special == i+1);
        }
        assert(!LaunchAllowedApp("unknown", YES, &message));
        assert(LaunchAllowedApp("finder", YES, &message) && windows == 1);
        assert(LaunchAllowedApp("system-settings", YES, &message) && prepared == 2 && windows == 3);
        assert(LaunchAllowedApp("word", NO, &message) && windows == 4);
        assert(DocumentApplicationOwner(@(kSteamOuterExecutable)) == 1101);
        TrackApplicationSession(@"vscode", @(kVSCodeExecutable), getppid());
        assert(DocumentApplicationOwner(@(kVSCodeBundleExecutable)) == getppid());
        return 0;
    }
    int fd = socket(AF_UNIX, SOCK_DGRAM, 0);
    struct sockaddr_un address = {.sun_family = AF_UNIX};
    snprintf(address.sun_path, sizeof(address.sun_path),
             "./private/tmp/macws_app_input.%d.sock", getppid());
    assert(bind(fd, (struct sockaddr *)&address, sizeof(address)) == 0);
    xpc_object_t request = xpc_dictionary_create(NULL, NULL, 0);
    BOOL imported = [mode isEqual:@"provider"] || [mode isEqual:@"no-handler"];
    BOOL invalid = [mode hasPrefix:@"invalid-"];
    if (!imported && ![mode isEqual:@"invalid-default"])
        xpc_dictionary_set_string(request, MACWS_CONTROL_KEY_APP_PATH, argv[2]);
    xpc_object_t paths = xpc_array_create(NULL, 0);
    if (imported) {
        xpc_array_set_string(paths, XPC_ARRAY_APPEND, batchFile.fileSystemRepresentation);
    } else if ([mode isEqual:@"invalid-directory"]) {
        xpc_array_set_string(paths, XPC_ARRAY_APPEND, "/private/tmp");
    } else if ([mode isEqual:@"invalid-missing"]) {
        xpc_array_set_string(paths, XPC_ARRAY_APPEND, "/missing.txt");
    } else {
        xpc_array_set_string(paths, XPC_ARRAY_APPEND, "/sample.txt");
        if (!invalid) xpc_array_set_string(paths, XPC_ARRAY_APPEND, "/other.txt");
    }
    xpc_dictionary_set_value(request, MACWS_CONTROL_KEY_DOCUMENT_PATHS, paths);
    BOOL success = [mode isEqual:@"ok"] || [mode isEqual:@"provider"];
    for (int iteration = 0; iteration < (success ? 2 : 1); ++iteration) {
        pid_t target = 99;
        assert(OpenDocumentsRequest(request, &target, &message) == success);
        assert(target == (success ? getppid() : 0));
        assert(resolved == (imported ? iteration + 1 : 0));
        if (invalid || [mode isEqual:@"no-handler"]) {
            assert(!windows && !launches && !sent && !transfers);
            break;
        }
        assert(windows == 0 && launches == 1);
        if ([mode isEqual:@"recycled-before-endpoint"] || [mode isEqual:@"wrong-launch-uid"])
            assert(!registeredPID && !transfers && !sent);
        if (success) assert(sent == iteration + 1 && transfers == sent);
        if ([mode isEqual:@"stale"] || [mode isEqual:@"replaced"] ||
            [mode isEqual:@"chown-failed"] || [mode hasSuffix:@"process-uid"] ||
            [mode hasSuffix:@"endpoint-uid"]) assert(sent == 0);
        if ([mode isEqual:@"replaced"] || [mode isEqual:@"chown-failed"]) assert(transfers == 1);
    }
    close(fd);
    unlink(address.sun_path);
} }
"""


@unittest.skipUnless(sys.platform == 'darwin' and shutil.which('clang'), 'Foundation required')
class DocumentLaunch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.runner = Path(tmp.name) / "check"
        start = SOURCE.rindex("typedef struct {", 0, SOURCE.index("} AllowedApp;"))
        profile = SOURCE[start:SOURCE.index("// A native Host launch", start)]
        routing = SOURCE[SOURCE.index('static BOOL LaunchRequestedPath('):
                         SOURCE.index('static NSString *ResolveImportedDocumentApplication(')]
        helpers = "".join(function(name) for name in (
            "const char *ShortcutForGuestExecutable",
            "char **CopyEnvironmentAdding", "void FreeCopiedEnvironment",
            "BOOL IsSocket", "BOOL WaitForLaunchEndpoint", "BOOL WaitForAppInputEndpoint",
            "BOOL CheckLaunchIdentity", "BOOL LaunchRootExecutable"))
        probe = PREAMBLE + constants(
            "kVSCodeExecutable", "kVSCodeBundleExecutable", "kSteamOuterExecutable",
            "kSteamLiveExecutable", "kWeatherExecutable", "kAsphaltExecutable",
            "kGeekbenchExecutable") + profile + helpers
        probe += SOURCE[SOURCE.index('static BOOL LaunchAllowedApp('):
                        SOURCE.index('static BOOL LaunchGeekbench(')]
        probe += routing + function("pid_t DocumentApplicationOwner")
        probe += function("BOOL LaunchDocumentApplication") + RECEIVER + function("BOOL OpenDocumentsRequest") + RUN
        probe = probe.replace('/var/mnt/rootfs', '.').replace('/var/mobile/Library/Logs/', './')
        applications = ROOT / "macwshostd/Applications"
        fixture = Path(tmp.name) / "delivery.m"
        fixture.write_text(OWNER_FIXTURE)
        subprocess.run(["clang", "-x", "objective-c", "-", "-fobjc-arc",
                        "-framework", "Foundation", "-I", ROOT / "include",
                        "-I", ROOT / "macwshostd", "-I", applications,
                        applications / "MacWSApplicationPath.m", fixture,
                        "-Werror", "-o", cls.runner], input=probe, text=True, check=True)

    def run_probe(self, mode, path="/Applications/Microsoft Word.app/Contents/MacOS/Microsoft Word"):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            for app in (path,
                        "/System/Library/CoreServices/Finder.app/Contents/MacOS/Finder",
                        "/System/Applications/System Settings.app/Contents/MacOS/System Settings"):
                file = base / app.lstrip('/')
                file.parent.mkdir(parents=True, exist_ok=True)
                file.touch(mode=0o755)
                (file.parents[1] / "Info.plist").write_bytes(
                    plistlib.dumps({"CFBundleExecutable": file.name}))
            (base / "sample.txt").touch()
            (base / "other.txt").touch()
            batch = base / "Users/Shared/MacWS Imports/6117A448-B351-4750-B080-2C4BA3487215"
            batch.mkdir(parents=True)
            (batch / "sample.txt").touch()
            endpoint = base / "private/tmp"
            endpoint.mkdir(parents=True)
            subprocess.run([self.runner, mode, path], cwd=base, timeout=5, check=True)
            self.assertEqual(list(endpoint.iterdir()), [])

    def test_registered_and_private_copies_start_then_reuse_without_reopen(self):
        for path in ("/Applications/Microsoft Word.app/Contents/MacOS/Microsoft Word",
                     "/Applications/Sublime Text.app/Contents/MacOS/sublime_text",
                     "/Users/mobile/Applications/Sublime Text.app/Contents/MacOS/sublime_text"):
            with self.subTest(path=path):
                self.run_probe("ok", path)

    def test_no_delivery_to_stale_or_changed_owner(self):
        for mode in ("stale", "replaced", "wrong-launch-uid", "recycled-before-endpoint",
                     "wrong-process-uid", "wrong-endpoint-uid",
                     "chown-failed", "send-failed"):
            with self.subTest(mode=mode):
                self.run_probe(mode, "/Users/mobile/Applications/Editor.app/Contents/MacOS/Editor")

    def test_default_handler_uses_one_existing_provider_copy(self):
        for mode in ("provider", "no-handler", "invalid-default", "invalid-directory", "invalid-missing"):
            with self.subTest(mode=mode):
                self.run_probe(mode)

    def test_accept_only_private_complete_ack_from_owner(self):
        for mode in ("wrong-ack-uid", "wrong-nonce", "wrong-count", "wrong-pid", "public-ack"):
            with self.subTest(mode=mode):
                self.run_probe(mode)

    def test_service_timeout_preserves_new_and_reused_window_owner(self):
        self.run_probe("extension-failure")

    def test_special_routes_and_ordinary_window_launch_unchanged(self):
        self.run_probe("special")


if __name__ == "__main__":
    unittest.main()
