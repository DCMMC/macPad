"""Compile the actual launch admission loop against deterministic witnesses."""
from pathlib import Path
import shutil
import plistlib
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / 'macwshostd/main.m').read_text()
START = SOURCE.rindex('static BOOL WaitForInitialApplicationWindow(')
FUNCTION = SOURCE[START:SOURCE.index('\n}', START) + 2]


class AppLaunchAdmission(unittest.TestCase):
    def test_native_metal_profile_covers_real_app_bundles(self):
        start = SOURCE.index('static BOOL RootApplicationRequiresNativeMetal(')
        function = SOURCE[start:SOURCE.index('\n}', start) + 2]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name, identifier in [('Bench', 'com.primatelabs.Geekbench6'),
                                     ('Other', 'org.example.other')]:
                contents = root / f'{name}.app/Contents'
                (contents / 'MacOS').mkdir(parents=True)
                (contents / 'Info.plist').write_bytes(plistlib.dumps(
                    {'CFBundleIdentifier': identifier}))
            program = '''
#import <Foundation/Foundation.h>
#import "macws_app_bundle.h"
#include <assert.h>
static const char *kRootFS;
#define HostLog(...) ((void)0)
''' + function + '''
int main(int argc, char **argv) { @autoreleasepool {
    kRootFS = argv[1];
    assert(RootApplicationRequiresNativeMetal(@"/Bench.app/Contents/MacOS/Bench"));
    assert(RootApplicationRequiresNativeMetal(@"/Other.app/Contents/MacOS/Other"));
    assert(!RootApplicationRequiresNativeMetal(@"/Missing.app/Contents/MacOS/App"));
    assert(!RootApplicationRequiresNativeMetal(@"/Bench.app/Contents/Resources/worker"));
    return 0;
} }
'''
            binary = root / 'profile'
            subprocess.run(['clang', '-x', 'objective-c', '-', '-fobjc-arc',
                            '-framework', 'Foundation', '-I', str(ROOT/'include'), '-o', str(binary)],
                           input=program, text=True, capture_output=True, check=True)
            subprocess.run([str(binary), folder], check=True)

    @unittest.skipUnless(shutil.which('cc'), 'C compiler required')
    def test_actual_loop_event_race_exit_and_deadline(self):
        prefix = r'''
#include <assert.h>
#include <stdio.h>
#include <stdbool.h>
#include <sys/types.h>
#include <limits.h>
typedef struct { int status; pid_t child; } MacWSLaunchExit;
typedef double CFAbsoluteTime;
typedef double NSTimeInterval;
typedef bool BOOL;
#define YES true
#define NO false
#define MIN(a,b) ((a)<(b)?(a):(b))
#define HostLog(...) ((void)0)
static double now, window_at, endpoint_at, exit_at, sent_at, snapshot_at;
static int ReadWindowMetricsGeneration(pid_t pid) { return pid == 42 && now >= snapshot_at; }
static int requests;
static CFAbsoluteTime CFAbsoluteTimeGetCurrent(void) { return now; }
#define MacWSStreamWindowVisible 1
static BOOL WaitForWindowMetricsFlagsAfterGeneration(pid_t pid, NSTimeInterval duration,
    int flags, int generation, MacWSLaunchExit *status, BOOL *panel) {
    assert(flags == 1 && !generation);
    assert(duration >= 0 && pid == 42);
    if (now >= window_at) return true;
    if (now >= exit_at) { status->status = 0; return false; }
    now += duration;
    return false;
}
static BOOL MacWSAppSocketReady(pid_t pid, const char *path) { return pid == 42 && now >= endpoint_at; }
static BOOL ReopenForPresentation(pid_t pid, NSTimeInterval remaining, BOOL *panel, MacWSLaunchExit *out) {
    assert(out);
    assert(pid == 42 && remaining > 0);
    requests++; sent_at = now;
    return true;
}
static void reset(void) {
    now = 0; window_at = endpoint_at = exit_at = snapshot_at = 100;
    sent_at = -1; requests = 0;
}
'''
        suffix = r'''
int main(void) {
    MacWSLaunchExit status = {.status = -1};
    reset(); endpoint_at = 0.4;
    assert(WaitForInitialApplicationWindow(42, 30, &status, NULL));
    assert(requests == 1 && sent_at < 0.51); /* not the old three-second grace */
    reset(); window_at = 0; endpoint_at = 0;
    assert(WaitForInitialApplicationWindow(42, 30, &status, NULL));
    assert(requests == 0); /* existing real window wins, no duplicate reopen */
    reset(); exit_at = 0.1;
    assert(!WaitForInitialApplicationWindow(42, 30, &status, NULL));
    assert(requests == 0 && now < 0.2);
    reset(); status.status = -1;
    assert(!WaitForInitialApplicationWindow(42, 0.25, &status, NULL));
    assert(requests == 0 && now < 0.31);
    BOOL panel = false;
    status.child = 42;
    reset(); endpoint_at = 0.25; snapshot_at = 2.65;
    assert(WaitForInitialApplicationWindow(42, 30, &status, &panel));
    assert(requests == 1 && sent_at >= snapshot_at && sent_at < 2.76);
    reset(); endpoint_at = 0; snapshot_at = window_at = 0.25;
    assert(WaitForInitialApplicationWindow(42, 30, &status, &panel));
    assert(!requests);
    reset(); endpoint_at = 0;
    assert(!WaitForInitialApplicationWindow(42, 0.25, &status, &panel));
    assert(!requests && now < 0.31);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder) / 'admission'
            subprocess.run(['cc', '-x', 'c', '-', '-O2', '-o', str(binary)],
                           input=prefix + FUNCTION + suffix, text=True,
                           capture_output=True, check=True)
            subprocess.run([str(binary)], capture_output=True, check=True)

    @unittest.skipUnless(shutil.which('clang'), 'Apple Foundation required')
    def test_metrics_poller_respects_remaining_budget(self):
        # Drive the production loop with a monotonic clock. Model the time
        # spent checking a missing sidecar, including a check that runs late.
        start = SOURCE.rindex('static BOOL WaitForWindowMetricsFlagsAfterGeneration(')
        poller = SOURCE[start:SOURCE.index('\n}', start) + 2]
        start = SOURCE.rindex('static MacWSLaunchPresentation ReadLaunchPresentation(')
        reader = SOURCE[start:SOURCE.index('\n}', start) + 2]
        program = r'''
#import <Foundation/Foundation.h>
#include <assert.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include "macws_host_protocol.h"
#include "macws_stream_protocol.h"
#include "Applications/MacWSLaunchExit.h"
#include "Applications/MacWSLaunchPresentation.h"
#include "Applications/MacWSProcessGeneration.h"
static uint64_t simulatedMicros, budget, work;
static unsigned checks, sleeps;
static useconds_t firstSleep;
static int absent(void) {
    assert(++checks < 30);
    simulatedMicros += work;
    return -1;
}
static int advance(useconds_t delay) {
    assert(delay && delay <= 100000 && simulatedMicros + delay <= budget);
    if (!sleeps++) firstSleep = delay;
    simulatedMicros += delay;
    return 0;
}
#define clock_gettime_nsec_np(clock) (simulatedMicros * NSEC_PER_USEC)
#define open(...) absent()
#define usleep(delay) advance(delay)
''' + reader + '\n' + poller + r'''
static void run(uint64_t timeout, uint64_t cost, uint64_t prior) {
    simulatedMicros = checks = sleeps = firstSleep = 0;
    budget = timeout;
    work = cost;
    assert(!WaitForWindowMetricsFlagsAfterGeneration(getpid(), timeout / 1e6,
        MacWSStreamWindowVisible, prior, NULL, NULL));
    assert(simulatedMicros >= budget);
}
int main(void) { @autoreleasepool {
    run(0, 0, 0);
    assert(!checks && !sleeps);
    run(50000, 4500, 0);
    assert(sleeps == 1 && firstSleep == 45500);
    run(500, 600, 0);
    assert(checks == 1 && !sleeps);
    run(1000000, 0, 7);
    assert(firstSleep <= 20000 && sleeps <= 14);
} return 0; }
'''
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder) / 'deadline'
            subprocess.run(['clang', '-x', 'objective-c', '-', '-fobjc-arc',
                            '-framework', 'Foundation', '-I', str(ROOT / 'include'),
                            '-I', str(ROOT / 'macwshostd'), '-Wall', '-Werror', '-o', str(binary)],
                           input=program, text=True, check=True)
            subprocess.run([str(binary)], cwd=folder, timeout=3, check=True)

    @unittest.skipUnless(shutil.which('clang'), 'Apple Foundation required')
    def test_recovery_keeps_the_owner_of_auxiliary_ui(self):
        # Replay the two existing process ownership models. Only process table
        # observations and dispatch to the retirement transaction are simulated.
        def definition(signature):
            start = SOURCE.rindex('static ' + signature + '(')
            return SOURCE[start:SOURCE.index('\n}', start) + 2]

        program = r'''
#import <Foundation/Foundation.h>
#include "Applications/MacWSApplicationRetirement.h"
#include "Applications/MacWSLaunchPresentation.h"
#include <assert.h>
#include <errno.h>
#include <signal.h>
#define HostLog(...) ((void)0)
static const char *kSteamOuterExecutable = "/outer";
static const char *kSteamLiveExecutable = "/client";
static const char *kSteamUIExecutable = "/helper";
static pid_t observed;
static unsigned retired;
static MacWSLaunchPresentation ReadLaunchPresentation(pid_t pid, uint32_t flags, uint64_t after) {
    assert(flags == MacWSStreamWindowVisible && after == 0);
    return (MacWSLaunchPresentation){.preserveOwner = pid == observed};
}
BOOL MacWSRetireApplication(pid_t pid, NSString *path, MacWSRetirementReason reason,
                           MacWSJobMatches job, NSString **message) {
    assert(pid == 42 && reason == MacWSRetireWindowless);
    assert((job != nil) == [path isEqual:@"/client"]);
    retired++;
    return YES;
}
static int childrenOf(pid_t pid, void *out, int size) {
    assert(pid == 42 && size >= 3 * sizeof(pid_t));
    memcpy(out, (pid_t[]){43, 44, 45}, 3 * sizeof(pid_t));
    return 3;
}
#define dlsym(handle, name) childrenOf
#define kill(pid, sig) 0
#define RootExecutablePathForPID(pid) ((pid) == 44 ? @"/unrelated" : @"/helper")
#define SteamPIDMatchesProductionJob(...) NO
#define WaitForWindowMetrics(...) NO
''' + '\n'.join(definition(name) for name in (
            'BOOL PreservePresentedApplication', 'pid_t FindSteamUIProcess',
            'BOOL TerminateWindowlessRootExecutable',
        )) + r'''
int main(void) { @autoreleasepool {
    NSString *message = nil;
    observed = 42;
    assert(!TerminateWindowlessRootExecutable(42, @"/test", &message));
    assert(message.length && !retired);
    observed = 45;
    assert(!FindSteamUIProcess(42, YES));
    assert(!TerminateWindowlessRootExecutable(42, @"/client", &message));
    assert(!retired);
    observed = 44;
    assert(TerminateWindowlessRootExecutable(42, @"/client", &message));
    assert(TerminateWindowlessRootExecutable(42, @"/test", &message));
    assert(retired == 2);
} return 0; }
'''
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder) / 'recovery'
            subprocess.run(['clang', '-x', 'objective-c', '-', '-fobjc-arc',
                            '-framework', 'Foundation', '-I', str(ROOT / 'macwshostd'),
                            '-Wall', '-Werror', '-o', str(binary)],
                           input=program, text=True, check=True)
            subprocess.run([str(binary)], cwd=folder, timeout=3, check=True)

    @unittest.skipUnless(shutil.which('clang'), 'Apple Foundation required')
    def test_workspace_panel_admission_and_reopen_generation(self):
        # Run the actual metrics poller and reopen transport over private files
        # and a Unix socket. Only the chroot path becomes the fixture cwd.
        def definition(signature):
            start = SOURCE.rindex('static ' + signature + '(')
            return SOURCE[start:SOURCE.index('\n}', start) + 2]

        helpers = '\n'.join(definition(name) for name in (
            'MacWSLaunchPresentation ReadLaunchPresentation',
            'BOOL PreservePresentedApplication',
            'uint64_t ReadWindowMetricsGeneration',
            'BOOL WaitForWindowMetricsFlagsAfterGeneration',
            'BOOL WaitForWindowMetricsFlags', 'BOOL WaitForWindowMetrics',
            'BOOL MacWSAppSocketReady', 'BOOL WaitForLaunchEndpoint', 'BOOL WaitForAppInputEndpoint',
            'BOOL SendAppInputRecord',
            'BOOL ReopenForPresentation', 'BOOL RequestApplicationReopen',
            'BOOL WaitForInitialApplicationWindow',
        )).replace('/var/mnt/rootfs/private/tmp/', './')
        self.assertNotIn('/var/mnt/rootfs/', helpers)
        launch = SOURCE.split('static BOOL LaunchRootExecutable(', 1)[1]
        policy = launch.split('BOOL *workspacePanel) {', 1)[1].split('NSString *hostPath =', 1)[0]
        program = r'''
#import <Foundation/Foundation.h>
#include <assert.h>
#include <stdatomic.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/wait.h>
#include "macws_app_bundle.h"
#include "macws_host_protocol.h"
#include "macws_stream_protocol.h"
#include "Applications/MacWSLaunchExit.h"
#include "Applications/MacWSLaunchPresentation.h"
#include "Applications/MacWSProcessGeneration.h"
#define HostLog(...) ((void)0)
''' + helpers + r'''
static BOOL admit(NSString *rootPath, BOOL *workspacePanel) {
''' + policy + r'''
    MacWSLaunchExit status = {.status = -1};
    return WaitForInitialApplicationWindow(getpid(), 0.25, &status, workspacePanel);
}

static char path[PATH_MAX];
static void publishVersion(uint16_t version, uint64_t generation, uint32_t windowID,
                           uint32_t first, uint32_t second) {
    MacWSWindowMetricsHeader header = {
        .magic = MACWS_WINDOW_METRICS_MAGIC, .version = version,
        .size = sizeof(header), .entrySize = version == 2
            ? MACWS_WINDOW_METRICS_V2_ENTRY_SIZE : sizeof(MacWSWindowMetricsEntry),
        .entryCount = second ? 2u : 1u, .generation = generation,
    };
    MacWSWindowMetricsEntry entries[] = {
        {.windowID = windowID, .flags = first}, {.windowID = 43, .flags = second},
    };
    FILE *out = fopen("next.bin", "wb");
    assert(out && fwrite(&header, sizeof(header), 1, out) == 1);
    for (uint32_t i = 0; i < header.entryCount; i++)
        assert(fwrite(&entries[i], header.entrySize, 1, out) == 1);
    assert(fclose(out) == 0 && rename("next.bin", path) == 0);
}
static void publish(uint64_t generation, uint32_t windowID, uint32_t first, uint32_t second) {
    publishVersion(MACWS_WINDOW_METRICS_VERSION, generation, windowID, first, second);
}

int main(void) { @autoreleasepool {
    pid_t pid = getpid();
    snprintf(path, sizeof(path), "macws_window_metrics.%d.bin", pid);
    const uint32_t panel = MacWSWindowMetricsWorkspacePanel;
    const uint32_t visible = MacWSStreamWindowVisible;
    const uint32_t transient = MacWSStreamWindowTransient;
    const uint32_t menu = MacWSStreamWindowMenuBar;
    const uint32_t resize = MacWSStreamWindowResizable;
    NSString *app = @MACWS_USER_APP_ROOT "Example.app/Contents/MacOS/Example";
    BOOL fallback = NO;
    MacWSLaunchExit status = {.status = -1};
    publish(7, 42, panel, 0);
    MacWSProcessGeneration owner = MacWSReadProcessGeneration(pid);
    assert(owner.pid == pid && owner.uid == getuid());
    struct stat file;
    assert(!stat(path, &file));
    assert(MacWSPublishedByProcess(owner, &file));
    file.st_uid++;
    assert(!MacWSPublishedByProcess(owner, &file));
    file.st_uid--;
    owner.micros = 567890;
    file.st_mtimespec = (struct timespec){owner.seconds, 567889999};
    assert(!MacWSPublishedByProcess(owner, &file));
    file.st_mtimespec.tv_nsec++;
    assert(MacWSPublishedByProcess(owner, &file));
    struct timespec old[2] = {{1,0},{1,0}};
    assert(!utimensat(AT_FDCWD, path, old, 0));
    assert(!ReadWindowMetricsGeneration(pid));
    assert(!WaitForWindowMetricsFlagsAfterGeneration(pid, 0.01,
        visible, 0, NULL, &fallback));
    assert(!PreservePresentedApplication(pid, NULL));
    assert(!access(path, F_OK));
    publish(7, 42, panel, 0);
    assert(ReadWindowMetricsGeneration(pid) == 7);
    assert(admit(app, &fallback) && fallback);
    assert(!admit(@"/Applications/Example.app/Contents/MacOS/Example", &fallback));
    assert(!WaitForWindowMetrics(pid, 0.05, &status));
    assert(!WaitForWindowMetricsFlagsAfterGeneration(pid, 0.05,
        visible | MacWSStreamWindowResizable, 0, &status, &fallback) && !fallback);
    assert(!WaitForWindowMetricsFlagsAfterGeneration(pid, 0.05, visible, 7, &status, &fallback));
    assert(WaitForWindowMetricsFlagsAfterGeneration(pid, 0.05, visible, 6, &status, &fallback)
           && fallback);
    publish(8, 42, panel, visible);
    assert(admit(app, &fallback) && !fallback);
    publish(8, 42, visible, panel);
    assert(admit(app, &fallback) && !fallback);
    publish(8, 42, panel | transient, 0);
    assert(!admit(app, &fallback) && !fallback);
    publish(8, 42, visible | transient, 0);
    assert(!admit(app, &fallback) && !fallback);
    publish(8, 42, panel | visible, 0);
    assert(admit(app, &fallback) && fallback);
    publish(8, 42, panel, visible | transient);
    assert(admit(app, &fallback) && fallback);
    publish(8, 0, panel, 0);
    assert(!admit(app, &fallback) && !fallback);
    publish(8, 0, visible, 0);
    assert(!admit(app, &fallback) && !fallback);
    // All launch paths apply the same Scene requirements. A dialog or
    // menu can prevent recovery without satisfying an Open request.
    for (uint32_t i = 0; i < 5; ++i) {
        uint32_t flags = ((uint32_t[]){transient, menu, panel, panel | menu, 0})[i];
        publish(8, i == 4 ? 0 : 42, flags | visible | resize, 0);
        assert(!WaitForWindowMetrics(pid, 0.01, &status));
        assert(!WaitForWindowMetricsFlags(pid, 0.01, visible | resize, NULL));
        assert(!WaitForWindowMetricsFlagsAfterGeneration(pid, 0.01,
            visible | resize, 0, NULL, &fallback) && !fallback);
        BOOL accepted = WaitForWindowMetricsFlagsAfterGeneration(
            pid, 0.01, visible, 0, NULL, &fallback);
        assert(accepted == (i == 2) && fallback == accepted);
        NSString *message = nil;
        assert(PreservePresentedApplication(pid, &message) && message.length);
        publish(8, 42, flags | visible, visible | resize);
        assert(WaitForWindowMetricsFlags(pid, 0.01, visible | resize, NULL));
        assert(admit(app, &fallback) && !fallback);
    }
    publish(8, 42, transient, resize);
    assert(!PreservePresentedApplication(pid, NULL));
    publishVersion(2, 8, 42, visible | transient, visible | resize);
    assert(WaitForWindowMetricsFlags(pid, 0.01, visible | resize, NULL));
    publishVersion(2, 8, 42, visible | transient, resize);
    assert(!WaitForWindowMetrics(pid, 0.01, NULL));
    assert(PreservePresentedApplication(pid, NULL));
    publish(8, 42, visible | MacWSStreamWindowFullscreenCanvas, 0);
    assert(WaitForWindowMetrics(pid, 0.01, NULL));
    assert(!WaitForWindowMetricsFlags(pid, 0.01, visible | resize, NULL));
    publish(0, 42, panel, 0);
    assert(!ReadWindowMetricsGeneration(pid));
    assert(!admit(app, &fallback) && !fallback);

    // Reopening must cause a newer publication. Receiving the request or
    // replaying an old generation is insufficient to report a window.
    struct sockaddr_un address = {.sun_family = AF_UNIX};
    snprintf(address.sun_path, sizeof(address.sun_path), "macws_app_input.%d.sock", pid);
    FILE *ordinary = fopen(address.sun_path, "w");
    assert(ordinary && fclose(ordinary) == 0);
    assert(!WaitForAppInputEndpoint(pid, 0.01));
    assert(unlink(address.sun_path) == 0);
    int sock = socket(AF_UNIX, SOCK_DGRAM, 0);
    assert(sock >= 0 && bind(sock, (struct sockaddr *)&address, sizeof(address)) == 0);
    assert(MacWSAppSocketReady(pid, address.sun_path));
    assert(!utimensat(AT_FDCWD, address.sun_path, old, 0));
    assert(!WaitForAppInputEndpoint(pid, 0.01));
    assert(!access(address.sun_path, F_OK));
    assert(!utimensat(AT_FDCWD, address.sun_path, NULL, 0));
    publish(9, 42, visible, 0);
    assert(!RequestApplicationReopen(pid, 0.05));
    MacWSInputRecord record;
    assert(recv(sock, &record, sizeof(record), MSG_DONTWAIT) == sizeof(record));
    assert(record.targetPID == pid && record.kind == MacWSInputKindReopenApplication);
    dispatch_group_t group = dispatch_group_create();
    dispatch_group_async(group, dispatch_get_global_queue(QOS_CLASS_DEFAULT, 0), ^{
        MacWSInputRecord event;
        assert(recv(sock, &event, sizeof(event), 0) == sizeof(event));
        assert(event.targetPID == pid && event.kind == MacWSInputKindReopenApplication);
        publish(10, 42, panel, 0);
    });
    assert(ReopenForPresentation(pid, 2, &fallback, &status) && fallback && status.status == -1);
    dispatch_group_wait(group, DISPATCH_TIME_FOREVER);
    assert(ReadWindowMetricsGeneration(pid) == 10);
    close(sock);
} return 0; }
'''
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder) / 'readiness'
            subprocess.run(['clang', '-x', 'objective-c', '-', '-fobjc-arc',
                            '-framework', 'Foundation', '-I', str(ROOT / 'include'),
                            '-I', str(ROOT / 'macwshostd'), '-Wall', '-Werror', '-o', str(binary)],
                           input=program, text=True, check=True)
            subprocess.run([str(binary)], cwd=folder, timeout=8, check=True)

    def test_document_delivery_branch_remains_separate(self):
        method = SOURCE.split('static BOOL LaunchRootExecutable(', 1)[1]
        self.assertIn('if (documentOpenPending)', method)
        self.assertNotIn('NSTimeInterval initialWindowTimeout = MIN(timeout, 3.0)', method)
        self.assertIn('WaitForInitialApplicationWindow(pid, timeout,', method)

    def test_dynamic_plugins_are_admitted_before_spawn_not_reuse(self):
        method = SOURCE.split('static BOOL LaunchRootExecutable(', 1)[1]
        self.assertLess(method.index('FindRunningRootExecutable(rootPath)'),
                        method.index('PrepareSystemApplicationCode(rootPath, message)'))
        self.assertLess(method.index('PrepareSystemApplicationCode(rootPath, message)'),
                        method.index('SpawnMacOSApplication('))
        preparation = SOURCE.split('static BOOL PrepareSystemApplicationCode(', 1)[1].split(
            'static BOOL LaunchRootExecutable(', 1)[0]
        self.assertIn('macws_system_app_prepare.py', preparation)
        self.assertIn('macws_user_app_admit.py', preparation)
        self.assertIn('result != 0', preparation)
        self.assertNotIn('ldid', preparation)

    def test_runningboard_live_capability_requires_installed_hook(self):
        tweak = (ROOT / 'MacWSCatalystLaunch/Tweak.x').read_text()
        constructor = tweak.split('%ctor {', 1)[1]
        self.assertLess(constructor.index('if (!method) return;'),
                        constructor.index('%init;'))
        self.assertLess(constructor.index('%init;'), constructor.index(
            'if (method_getImplementation(method) == original) return;'))
        self.assertLess(constructor.index(
            'if (method_getImplementation(method) == original) return;'),
            constructor.index('MacWSPublishRunningBoardBridgeReadiness();'))
        self.assertTrue('MACWS_SETTINGS_BRIDGE_REFRESH_NAME' in constructor,
                        'live producer must answer a capability refresh')
        start = SOURCE.index('static pid_t RunningBoardSettingsBridgePublisherPID(')
        consumer = SOURCE[start:SOURCE.index('\n}', start) + 2]
        self.assertTrue('MacWSSettingsBridgeLiveCapabilities(&state)' in consumer,
                        'hostd must verify the live publisher')
        self.assertFalse('macws-runningboard-settings-bridge.ready' in SOURCE + tweak,
                         'Settings readiness must not depend on a file')

    @unittest.skipUnless(shutil.which('cc'), 'C compiler required')
    def test_runningboard_capability_protocol_rejects_other_daemon_and_old_abi(self):
        program = r'''
#include "macws_settings_bridge_protocol.h"
#include "macws_windowing_protocol.h"
#include <assert.h>
int main(void) {
    uint64_t state = MacWSSettingsBridgeState(500);
    assert(MacWSSettingsBridgeStateSupports(state));
    assert(MacWSSettingsBridgePublisher(state) == 500);
    assert(!MacWSSettingsBridgeStateSupports(0));
    assert(!MacWSSettingsBridgeStateSupports(MacWSSettingsBridgeState(1)));
    assert(!MacWSSettingsBridgeStateSupports(state ^ (UINT64_C(1) << 40)));
    assert(!MacWSSettingsBridgeStateSupports(state & ~(UINT64_C(1) << 32)));
    assert(!MacWSSettingsBridgeStateSupports(
        MacWSWindowingState(500, MacWSWindowingRequired)));
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'settings-bridge-protocol'
            subprocess.run(['cc', '-x', 'c', '-', '-I', str(ROOT / 'include'),
                            '-O2', '-o', str(binary)], input=program, text=True,
                           capture_output=True, check=True)
            subprocess.run([str(binary)], capture_output=True, check=True)


if __name__ == '__main__':
    unittest.main()
