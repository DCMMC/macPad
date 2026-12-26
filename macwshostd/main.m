// macwshostd — root-side, typed control plane for the native iPadOS host.
//
// This service intentionally exposes no shell strings and no arbitrary paths.
// Every request maps to a fixed operation and fixed argv/path allowlist.  The
// existing macos_gui.sh remains the single source of truth for chroot repair,
// GUI lifecycle, and crash-loop protection.

@import Foundation;
@import Darwin;

#include <dispatch/dispatch.h>
#include <arpa/inet.h>
#include <dlfcn.h>
#include <fcntl.h>
#include <limits.h>
#include <netdb.h>
#include <pwd.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <spawn.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/event.h>
#include <sys/file.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/sysctl.h>
#include <sys/types.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <unistd.h>
#include <xpc/xpc.h>
#include <mach/mach_time.h>
#include <mach/task.h>
#include <notify.h>

// Use the repository's one canonical protocol directory explicitly. Device
// source sync is deliberately non-destructive, so an old device-only header
// left beside main.m must never shadow a newly synchronized protocol through
// quoted-include search order.
#include "../include/macws_control_protocol.h"
#import "../include/macws_app_bundle.h"
#include "../include/macws_cs2_runtime.h"
#import "Applications/MacWSIntelIdentity.h"
#include "../include/macws_file_copy.h"
#include "../include/macws_host_protocol.h"
#include "../include/macws_steam_mach_rendezvous_protocol.h"
#include "../include/macws_steam_semaphore_protocol.h"
#include "../include/macws_stream_protocol.h"
#include "../include/macws_settings_bridge_notify.h"
#import "../include/macws_extension_catalog.h"
#include "../include/macws_settings_paths.h"
#include "../include/macws_power_lifecycle.h"

#import "Applications/MacWSApplicationPath.h"
#import "Applications/MacWSUserEnvironment.h"
#import "Applications/MacWSProcessIdentity.h"
#import "Applications/MacWSApplicationSessions.h"
#import "Applications/MacWSLaunchChecks.h"
#import "Applications/MacWSLaunchPresentation.h"
#import "Applications/MacWSLaunchExit.h"
#import "Applications/MacWSLaunchArtifacts.h"
#import "Applications/MacWSApplicationRetirement.h"
#import "Documents/MacWSDocumentDelivery.h"
#import "MacWSHostLog.h"
#import "MacWSSteamIPC.h"
#import "Workspace/MacWSWorkspaceJobs.h"
#import "Workspace/MacWSSessionChecks.h"

extern char **environ;

// Darwin's public spawn.h does not expose this Apple-private declaration,
// although libsystem has shipped it since iOS 6.  XNU 8792 maps process type
// 0x100 to TASK_APPTYPE_APP_DEFAULT.  macOS AppKit's concurrent scrolling
// creates a CA_CLIENT work interval; the iOS kernel deliberately rejects that
// work-interval type with KERN_NOT_SUPPORTED when task_is_app() is false.
// Mark the child at its real spawn boundary instead of translating the work
// interval or suppressing AppKit's invariant.
extern int posix_spawnattr_setprocesstype_np(posix_spawnattr_t *attr,
                                              int processType);
#define MACWS_POSIX_SPAWN_PROC_TYPE_APP_DEFAULT 0x00000100

static const char *const kLogPath = "/var/mobile/Library/Logs/MacWSHostd.log";
static const char *const kPreviousLogPath =
    "/var/mobile/Library/Logs/MacWSHostd.log.previous";
static const off_t kMaximumLogBytes = 16 * 1024 * 1024;
static const char *const kStartupLogPath =
    "/var/mobile/Library/Logs/MacWSStartup.log";
static const char *const kDesktopRepairLogPath =
    "/var/mobile/Library/Logs/MacWSDesktopRepair.log";
static const char *const kGUIStartState =
    "/tmp/macos_gui_start.state";
static const char *const kPostinstLog = "/var/jb/var/mobile/postinst.log";
static const char *const kRootFS = "/var/mnt/rootfs";
static const char *const kMacWSHostExecutable =
    "/var/jb/Applications/MacWSHost.app/MacWSHost";
static const char *const kProviderImportRoot =
    "/var/mnt/rootfs/Users/Shared/MacWS Imports";
static const char *const kGUI = "/var/jb/usr/macOS/bin/macos_gui.sh";
static const char *const kBash = "/var/jb/usr/bin/bash";
static const char *const kLaunchctl = "/var/jb/usr/bin/launchctl";
static const char *const kKillall = "/var/jb/usr/bin/killall";
static const char *const kChrootExec = "/var/jb/usr/macOS/bin/launchdchrootexec";
static const char *const kWorkspaceCtl = "/usr/local/bin/macwsworkspacectl";
static const char *const kPostinst = "/var/jb/usr/macOS/bin/postinst.sh";
static const char *const kSettingsExtensionsRuntime =
    "/var/jb/usr/macOS/bin/ensure_settings_extensions_runtime.sh";
static const char *const kSettingsExtensionsRuntimeLog =
    "/var/jb/var/mobile/settings-extensions-runtime.log";
static const char *const kFrame = "/var/mnt/rootfs/private/tmp/macws_vnc_fb";
static const char *const kInputSocket = "/var/mnt/rootfs/private/tmp/macws_host_input.sock";
static const char *const kVNCPointerProxySocket =
    "/var/mnt/rootfs/private/tmp/macws_vnc_pointer_proxy.sock";
static const char *const kCaptureFlag = "/var/mnt/rootfs/tmp/macws_capture_final";
static const char *const kCaptureAck = "/var/mnt/rootfs/tmp/macws_capture_done";
static const char *const kWindowServerLog = "/var/jb/var/mobile/WindowServer.err";
static const char *const kSafetyTrip = "/tmp/macws_safety_trip";
static const char *const kWorkspaceSleepState =
    "/var/mobile/Library/Logs/MacWSWorkspaceSleep.plist";
static const char *const kWindowServerLabel = MACWS_WS_JOB;
static const char *const kInputLabel = MACWS_INPUT_JOB;
static const char *const kDisplayLabel = MACWS_DISPLAY_JOB;
static const char *const kVSCodeLabel =
    "UIKitApplication:com.macwsguide.vscode";
static const char *const kVSCodePlist =
    "/var/jb/usr/macOS/gui-launchd/com.macwsguide.vscode.plist";
static const char *const kVSCodeLog = "/var/jb/var/mobile/vscode.log";
static const char *const kVSCodeHealthMarker =
    "/tmp/vscode-health-marker";
static const char *const kCoreAudioLabel = "com.apple.audio.coreaudiod";
static const char *const kCoreAudioPlist =
    "/var/jb/usr/macOS/gui-launchd/com.macwsguide.coreaudiod.plist";
static const char *const kAudioComponentRegistrarLabel =
    "com.apple.macosbooter.audio.AudioComponentRegistrar";
static const char *const kAudioComponentRegistrarPlist =
    "/var/jb/usr/macOS/gui-launchd/com.macwsguide.audiocomponentregistrar.plist";
static const char *const kAudioOutputLabel =
    "com.macwsguide.audio-output";
static const char *const kAudioOutputPlist =
    "/var/jb/usr/macOS/gui-launchd/com.macwsguide.audio-output.plist";
static const char *const kVSCodeURLSocket =
    "/var/mnt/rootfs" MACWS_VSCODE_URL_SOCKET_PATH;
static const char *const kVSCodeExecutable =
    "/Applications/Visual Studio Code.app/Contents/MacOS/Electron";
// Current VS Code's bundle metadata names the thin launcher `Code`, while the
// production launchd job intentionally runs the equivalent `Electron` entry
// with MacWS's JIT/environment contract. Dock resolves CFBundleExecutable and
// therefore presents this path to the generic launch boundary.
static const char *const kVSCodeBundleExecutable =
    "/Applications/Visual Studio Code.app/Contents/MacOS/Code";
static const char *const kGeekbenchExecutable =
    "/Applications/Geekbench 6.app/Contents/MacOS/Geekbench 6";
static const char *const kGeekbenchBackendExecutable =
    "/Applications/Geekbench 6.app/Contents/Resources/geekbench_aarch64";
static const char *const kGeekbenchLabel =
    "UIKitApplication:com.macwsguide.geekbench";
static const char *const kGeekbenchPlist =
    "/var/jb/usr/macOS/gui-launchd/com.macwsguide.geekbench.plist";
static const char *const kUIKitSystemPlist =
    "/var/jb/usr/macOS/LaunchDaemons/com.apple.uikitsystemapp.plist";
static const char *const kUIKitSystemExecutable =
    "/System/Library/CoreServices/UIKitSystem.app/Contents/MacOS/UIKitSystem";
static const char *const kMapsExecutable =
    "/System/Applications/Maps.app/Contents/MacOS/Maps";
static const char *const kMapsHostCarrierMarker =
    "/tmp/macws-maps-host-carrier.pid";
static const char *const kWeatherExecutable =
    "/System/Applications/Weather.app/Contents/MacOS/Weather";
static const char *const kWeatherBundleIdentifier = "com.apple.weather";
static const char *const kWeatherContainerHome =
    "/Users/mobile/Library/Containers/com.apple.weather/Data";
static const char *const kWeatherKnownSceneSessions =
    "/var/mnt/rootfs/Users/mobile/Library/Containers/com.apple.weather/Data/"
    "Library/Saved Application State/com.apple.weather~iosmac.savedState/"
    "KnownSceneSessions/data.data";
static const char *const kWeatherKnownSceneSessionsLegacyPreBootstrap =
    "/var/mnt/rootfs/Users/mobile/Library/Containers/com.apple.weather/Data/"
    "Library/Saved Application State/com.apple.weather~iosmac.savedState/"
    "KnownSceneSessions/data.data.macws-pre-bootstrap";
static const char *const kWeatherKnownSceneSessionsLegacyLastStale =
    "/var/mnt/rootfs/Users/mobile/Library/Containers/com.apple.weather/Data/"
    "Library/Saved Application State/com.apple.weather~iosmac.savedState/"
    "KnownSceneSessions/data.data.macws-last-stale";
static const char *const kWeatherKnownSceneSessionsBackup =
    "/var/mnt/rootfs/Users/mobile/Library/Containers/com.apple.weather/Data/"
    "Library/.macws-weather-known-scene-last.data";
static const char *const kWeatherKnownSceneSessionsLegacyBackup =
    "/var/mnt/rootfs/Users/mobile/Library/Containers/com.apple.weather/Data/"
    "Library/.macws-weather-known-scene-legacy.data";
static const char *const kAsphaltExecutable =
    "/Applications/Asphalt.app/Contents/MacOS/Asphalt";
static const char *const kAsphaltBundleIdentifier =
    "com.gameloft.asphalt9mac";
static const char *const kAsphaltContainerHome =
    "/Users/mobile/Library/Containers/com.gameloft.asphalt9mac/Data";
static const char *const kCatalystRequestPath =
    "/tmp/macws-catalyst-launch-request.plist";
static const char *const kSteamLabel =
    "UIKitApplication:com.macwsguide.steam";
static const char *const kSteamPlist =
    "/var/jb/usr/macOS/gui-launchd/com.macwsguide.steam.runtime.plist";
static const char *const kSteamOuterExecutable =
    "/Applications/Steam.app/Contents/MacOS/steam_osx";
static const char *const kSteamLiveExecutable =
    "/Users/root/Library/Application Support/Steam/Steam.AppBundle/Steam/Contents/MacOS/steam_osx";
static const char *const kSteamUIExecutable =
    "/Users/root/Library/Application Support/Steam/Steam.AppBundle/Steam/Contents/MacOS/Frameworks/Steam Helper.app/Contents/MacOS/Steam Helper";
static const char *const kSteamOverlayExecutable =
    "/Users/root/Library/Application Support/Steam/Steam.AppBundle/Steam/Contents/MacOS/gameoverlayui";
static const char *const kStrayExecutable =
    "/Users/root/Library/Application Support/Steam/steamapps/macws-runtime/Stray/Stray.app/Contents/MacOS/Stray-Mac-Shipping";
static const char *const kMetalCompatWorkingDirectory =
    "/var/jb/var/mobile/macws-metal-compat";
static const char *const kMetalCompatExactDirectory =
    "/var/mnt/rootfs/usr/local/share/macws/stray/exact";
static const char *const kMetalCompatConverter =
    "/var/jb/usr/macOS/bin/repack_metallib_macabi.py";
static const char *const kMetalCompatInstaller =
    "/var/jb/usr/macOS/bin/install_stray_exact_metallib.py";
static const char *const kProcursusPython = "/var/jb/usr/bin/python3";
static const char *const kLLVM16Dis =
    "/var/jb/usr/lib/llvm-16/bin/llvm-dis";
static const char *const kLLVM16As =
    "/var/jb/usr/lib/llvm-16/bin/llvm-as";
static const char *const kMetalCompatLog =
    "/var/jb/var/mobile/macws-metal-compat.log";
static const char *const kMetalCompatProbeExecutable =
    "/var/jb/usr/macOS/bin/macws_control_probe";
static CFStringRef const kMapsHostLaunchNotification =
    CFSTR("com.macwsguide.host.launch-maps");
static CFStringRef const kCatalystHostLaunchNotification =
    CFSTR("com.macwsguide.host.launch-catalyst");
static pid_t FindRunningSteamExecutable(void);
static BOOL SteamPIDMatchesProductionJob(pid_t pid, NSString *actualPath);
static void TrackApplicationSession(NSString *identifier,
                                    NSString *rootPath, pid_t pid);
static void ApplicationSessionObservedExit(pid_t pid, NSString *identifier,
                                           NSString *witness);
static void StartApplicationSessionSupervisor(void);
static void StartWorkspacePowerCoordinator(void);

static dispatch_queue_t gControlQueue;
static dispatch_queue_t gLogQueue;
static dispatch_queue_t gMetalCompatQueue;
static dispatch_queue_t gProviderFileQueue;
static os_unfair_lock gStateLock = OS_UNFAIR_LOCK_INIT;
static os_unfair_lock gStatusJobsLock = OS_UNFAIR_LOCK_INIT;
static BOOL gBusy;
static NSString *gPhase = @"就绪";
static NSString *gLastError = @"";
static BOOL gStartupOperationActive;
static BOOL gStartupRetryAvailable;
static time_t gStartupBeganAt;
static pid_t gActiveAppPID;
static NSString *gActiveAppID = @"";
// All application entry points (Control Center, Dock and direct AppKit
// relaunch) converge on this process-identity table.  It is deliberately
// owned by gControlQueue so launch, exit observation and orphan cleanup
// form one serialized session transaction instead of racing independent
// one-shot repairs.
static MacWSApplicationSessions *gApplicationSessions;
static dispatch_source_t gApplicationSupervisorTimer;
static MacWSProcessGeneration gObservedOrphanOverlay;
static CFAbsoluteTime gObservedOrphanOverlaySince;
// Steam's overlay is discovered while a Steam session is live and then
// followed by exact PID/path identity.  Do not rescan every process once per
// second after Steam has exited: on-device sampling showed that the old idle
// supervisor spent most of its runnable time in that global scan.
static pid_t gKnownSteamOverlayPID;
static pid_t gKnownStrayPID;
static BOOL gSteamProcessDiscoveryPrimed;
static BOOL gSteamOwnerWasPresent;
static CFAbsoluteTime gNextSteamProcessDiscovery;
static _Atomic bool gWorkspaceSleeping;
static uint64_t gWorkspacePowerGeneration;
static NSArray<NSDictionary *> *gSuspendedWorkspaceProcesses;
static int gLockStateToken = -1;
static int gScreenBlankToken = -1;

void HostLog(NSString *format, ...) {
    // HostLog is already the daemon's authoritative timestamped persistent
    // channel. Mirroring every Steam semaphore/rendezvous event through
    // NSLog wrote the same stream into launchd's stderr file as well; runtime
    // on 2026-08-28 found 230 MB and 173 MB copies with matching tail lines.
    // Keep framework/uncaught diagnostics on launchd stderr, but do not send
    // this deliberately high-rate application log there a second time.
    va_list args;
    va_start(args, format);
    NSString *message = [[NSString alloc] initWithFormat:format arguments:args];
    va_end(args);
    dispatch_async(gLogQueue ?: dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        @autoreleasepool {
            static off_t logBytes = 0;
            static BOOL logBytesKnown = NO;
            NSString *line = [NSString stringWithFormat:@"%.3f %@\n",
                              NSDate.date.timeIntervalSince1970, message];
            NSData *data = [line dataUsingEncoding:NSUTF8StringEncoding];
            if (!logBytesKnown) {
                struct stat status = {0};
                if (stat(kLogPath, &status) == 0 && status.st_size > 0) {
                    logBytes = status.st_size;
                }
                logBytesKnown = YES;
            }
            if (logBytes >= kMaximumLogBytes ||
                data.length > (NSUInteger)(kMaximumLogBytes - logBytes)) {
                (void)unlink(kPreviousLogPath);
                if (rename(kLogPath, kPreviousLogPath) == 0 ||
                    errno == ENOENT) {
                    logBytes = 0;
                }
            }
            int fd = open(kLogPath,
                          O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0644);
            if (fd < 0) return;
            ssize_t written = write(fd, data.bytes, data.length);
            if (written > 0) logBytes += written;
            close(fd);
        }
    });
}

static void SetState(BOOL busy, NSString *phase, NSString *error) {
    os_unfair_lock_lock(&gStateLock);
    gBusy = busy;
    if (phase) gPhase = [phase copy];
    if (error) gLastError = [error copy];
    os_unfair_lock_unlock(&gStateLock);
    HostLog(@"state busy=%@ phase=%@ error=%@", busy ? @"YES" : @"NO",
            phase ?: gPhase, error ?: gLastError);
}

static BOOL HasExecutableFileMode(const char *path) {
    struct stat status = {0};
    return path && stat(path, &status) == 0 && S_ISREG(status.st_mode) &&
        (status.st_mode & (S_IXUSR | S_IXGRP | S_IXOTH)) != 0;
}

static BOOL CS2RuntimeAvailable(void) {
    static BOOL supported;
    static dispatch_once_t deviceOnce;
    dispatch_once(&deviceOnce, ^{
        char machine[32] = {0};
        char build[32] = {0};
        size_t machineSize = sizeof(machine), buildSize = sizeof(build);
        supported = sysctlbyname("hw.machine", machine, &machineSize, NULL, 0) == 0 &&
            sysctlbyname("kern.osversion", build, &buildSize, NULL, 0) == 0 &&
            !strcmp(machine, "iPad14,5") && !strcmp(build, "20A8372");
    });
    if (!supported) return NO;

    // Only a locally provisioned runtime advertises a shortcut. The trust
    // check below uses the same fixed, administrator-owned code paths.
    struct stat directory = {0};
    if (lstat(MACWS_CS2_ROOTFS MACWS_CS2_RUNTIME, &directory) != 0 ||
        !S_ISDIR(directory.st_mode) || directory.st_uid != 0 ||
        (directory.st_mode & 022) != 0) return NO;
    const char *files[] = {
        MACWS_CS2_ROOTFS MACWS_CS2_EXECUTABLE,
        MACWS_CS2_ROOTFS MACWS_CS2_HOOK,
        MACWS_CS2_ROOTFS MACWS_CS2_DRIVER,
        MACWS_CS2_ROOTFS MACWS_CS2_LOADER,
        MACWS_CS2_ROOTFS MACWS_CS2_SDL,
        MACWS_CS2_ROOTFS MACWS_CS2_RUNTIME "/vulkan-icd.json",
        MACWS_CS2_ROOTFS MACWS_CS2_RUNTIME "/baseline.json",
        MACWS_CS2_ROOTFS MACWS_CS2_RUNTIME "/loader/glibc/ld-linux-x86-64.so.2",
    };
    for (size_t index = 0; index < sizeof(files) / sizeof(files[0]); index++) {
        struct stat status = {0};
        if (lstat(files[index], &status) != 0 || !S_ISREG(status.st_mode) ||
            status.st_uid != 0 || (status.st_mode & 022) != 0) return NO;
    }
    return HasExecutableFileMode(MACWS_CS2_ROOTFS MACWS_CS2_EXECUTABLE) &&
        access(MACWS_CS2_ROOTFS MACWS_CS2_RUNTIME "/game/game/bin/linuxsteamrt64/cs2", R_OK) == 0 &&
        access(MACWS_CS2_ROOTFS MACWS_CS2_RUNTIME "/sniper/files/lib/x86_64-linux-gnu", R_OK | X_OK) == 0 &&
        access(MACWS_CS2_ROOTFS MACWS_CS2_STEAM_CLIENT, R_OK) == 0;
}

// Catalyst's responsible-process carrier supplies HOME explicitly, but the
// mounted Ventura filesystem does not have containermanagerd to materialize a
// first-run container.  Runtime on iPad13,6 showed Weather's executable and
// UIKitSystem service present while this one directory was absent; the
// already-working Asphalt carrier has the concrete ownership/mode contract
// mirrored below.  Only fixed allowlist constants reach this helper.
static BOOL EnsureCatalystContainer(const char *containerHome,
                                    NSString **message) {
    if (!containerHome ||
        strncmp(containerHome, "/Users/mobile/Library/Containers/",
                strlen("/Users/mobile/Library/Containers/")) != 0 ||
        strstr(containerHome, "..") != NULL) {
        if (message) *message = @"Catalyst 容器路径不在允许范围内";
        return NO;
    }
    NSString *dataPath = [@(kRootFS) stringByAppendingString:@(containerHome)];
    if (![dataPath.lastPathComponent isEqualToString:@"Data"]) {
        if (message) *message = @"Catalyst 容器必须以 Data 为根";
        return NO;
    }
    NSString *containerPath = dataPath.stringByDeletingLastPathComponent;
    NSArray<NSDictionary<NSString *, id> *> *directories = @[
        @{@"path": containerPath, @"mode": @(0700)},
        @{@"path": dataPath, @"mode": @(0700)},
        @{@"path": [dataPath stringByAppendingPathComponent:@"Documents"],
          @"mode": @(0755)},
        @{@"path": [dataPath stringByAppendingPathComponent:@"Library"],
          @"mode": @(0755)},
    ];
    for (NSDictionary<NSString *, id> *entry in directories) {
        NSString *path = entry[@"path"];
        mode_t mode = (mode_t)[entry[@"mode"] unsignedShortValue];
        const char *fileSystemPath = path.fileSystemRepresentation;
        struct stat status = {0};
        if (lstat(fileSystemPath, &status) != 0) {
            if (errno != ENOENT || mkdir(fileSystemPath, mode) != 0) {
                if (message) *message = [NSString stringWithFormat:
                    @"无法创建 Catalyst 容器 %@（errno=%d）",
                    path.lastPathComponent, errno];
                return NO;
            }
        } else if (!S_ISDIR(status.st_mode) || S_ISLNK(status.st_mode)) {
            if (message) *message = [NSString stringWithFormat:
                @"Catalyst 容器路径不是目录：%@", path];
            return NO;
        }
        if (chown(fileSystemPath, 501, 501) != 0 ||
            chmod(fileSystemPath, mode) != 0) {
            if (message) *message = [NSString stringWithFormat:
                @"无法设置 Catalyst 容器权限 %@（errno=%d）",
                path.lastPathComponent, errno];
            return NO;
        }
    }
    return YES;
}

// Runtime-confirmed on iPad13,6 with Weather pids 79331/89014/89042: UIKit
// first tracked the current process's newly requested persistent scene ID,
// then restored the preceding process's ID from this exact archive. FuseBoard
// reused one FUScene identifier for both transactions, after which
// UINSApplicationDelegate logged "untracked scene, ignoring" and the real
// Weather NSWindow remained onscreen=false with CGSCopySpacesForWindows=().
// A clean-launch A/B at pid 90330 then moved data.data but left two earlier
// MacWS backups in KnownSceneSessions; UIKit still restored the ID contained
// by those backups. Move every exact, known MacWS filename out of Saved
// Application State as well as the stock archive. Weather locations and
// preferences live elsewhere and remain untouched. Two fixed backups retain
// the last stock/legacy inputs without accumulating files across launches.
static BOOL MoveWeatherSceneStateFile(const char *source,
                                      const char *destination,
                                      const char *label,
                                      long long *bytesMoved,
                                      NSString **message) {
    struct stat stateStatus = {0};
    if (lstat(source, &stateStatus) != 0) {
        if (errno == ENOENT) return YES;
        if (message) *message = [NSString stringWithFormat:
            @"无法检查天气场景恢复记录（errno=%d）", errno];
        return NO;
    }
    if (!S_ISREG(stateStatus.st_mode) || S_ISLNK(stateStatus.st_mode) ||
        stateStatus.st_nlink != 1 ||
        (stateStatus.st_uid != 0 && stateStatus.st_uid != 501)) {
        HostLog(@"weather scene-restoration reject mode=%#o uid=%u links=%u",
                stateStatus.st_mode, stateStatus.st_uid,
                (unsigned)stateStatus.st_nlink);
        if (message) *message = @"天气场景恢复记录的类型或所有者异常，未修改";
        return NO;
    }

    struct stat backupStatus = {0};
    int backupResult = lstat(destination, &backupStatus);
    int backupError = errno;
    if (backupResult == 0 &&
        (!S_ISREG(backupStatus.st_mode) ||
         S_ISLNK(backupStatus.st_mode) || backupStatus.st_nlink != 1 ||
         (backupStatus.st_uid != 0 && backupStatus.st_uid != 501))) {
        HostLog(@"weather scene-restoration backup-reject mode=%#o uid=%u "
                "links=%u", backupStatus.st_mode, backupStatus.st_uid,
                (unsigned)backupStatus.st_nlink);
        if (message) *message = @"天气场景恢复备份的类型或所有者异常，未修改";
        return NO;
    } else if (backupResult != 0 && backupError != ENOENT) {
        if (message) *message = [NSString stringWithFormat:
            @"无法检查天气场景恢复备份（errno=%d）", backupError];
        return NO;
    }

    if (rename(source, destination) != 0) {
        if (message) *message = [NSString stringWithFormat:
            @"无法轮换天气场景恢复记录（errno=%d）", errno];
        return NO;
    }
    if (bytesMoved) *bytesMoved += (long long)stateStatus.st_size;
    HostLog(@"weather scene-restoration moved label=%s bytes=%lld uid=%u "
            "backup=%s", label, (long long)stateStatus.st_size,
            stateStatus.st_uid, destination);
    return YES;
}

static BOOL RotateWeatherKnownSceneSessions(NSString **message) {
    long long bytesMoved = 0;
    if (!MoveWeatherSceneStateFile(
            kWeatherKnownSceneSessionsLegacyPreBootstrap,
            kWeatherKnownSceneSessionsLegacyBackup, "legacy-pre-bootstrap",
            &bytesMoved, message)) return NO;
    if (!MoveWeatherSceneStateFile(
            kWeatherKnownSceneSessionsLegacyLastStale,
            kWeatherKnownSceneSessionsLegacyBackup, "legacy-last-stale",
            &bytesMoved, message)) return NO;
    if (!MoveWeatherSceneStateFile(
            kWeatherKnownSceneSessions, kWeatherKnownSceneSessionsBackup,
            "stock", &bytesMoved, message)) return NO;
    HostLog(@"weather scene-restoration clean moved-total-bytes=%lld",
            bytesMoved);
    return YES;
}

// Build a private, deterministic envp for one child. posix_spawn consumes the
// strings synchronously, so the caller frees it immediately after the call.
// Existing entries with the same key are replaced instead of relying on the
// undefined first/last behavior of duplicate environment variables.
static char **CopyEnvironmentAdding(const char *const *additions,
                                    size_t additionCount) {
    size_t inheritedCount = 0;
    for (char **cursor = environ; cursor && *cursor; cursor++) {
        BOOL replaced = NO;
        for (size_t index = 0; index < additionCount; index++) {
            const char *equals = additions[index]
                ? strchr(additions[index], '=') : NULL;
            size_t keyLength = equals
                ? (size_t)(equals - additions[index]) : 0;
            if (keyLength != 0 &&
                strncmp(*cursor, additions[index], keyLength) == 0 &&
                (*cursor)[keyLength] == '=') {
                replaced = YES;
                break;
            }
        }
        if (!replaced) inheritedCount++;
    }

    char **result = calloc(inheritedCount + additionCount + 1,
                           sizeof(*result));
    if (!result) return NULL;
    size_t output = 0;
    for (char **cursor = environ; cursor && *cursor; cursor++) {
        BOOL replaced = NO;
        for (size_t index = 0; index < additionCount; index++) {
            const char *equals = additions[index]
                ? strchr(additions[index], '=') : NULL;
            size_t keyLength = equals
                ? (size_t)(equals - additions[index]) : 0;
            if (keyLength != 0 &&
                strncmp(*cursor, additions[index], keyLength) == 0 &&
                (*cursor)[keyLength] == '=') {
                replaced = YES;
                break;
            }
        }
        if (!replaced) result[output++] = strdup(*cursor);
    }
    for (size_t index = 0; index < additionCount; index++)
        result[output++] = strdup(additions[index]);
    for (size_t index = 0; index < output; index++) {
        if (!result[index]) {
            for (size_t cleanup = 0; cleanup < output; cleanup++)
                free(result[cleanup]);
            free(result);
            return NULL;
        }
    }
    return result;
}

static void FreeCopiedEnvironment(char **environment) {
    if (!environment) return;
    for (char **cursor = environment; *cursor; cursor++) free(*cursor);
    free(environment);
}

static uint64_t ArmCapture(void) {
    struct timespec now = {0};
    if (clock_gettime(CLOCK_REALTIME, &now) != 0) return 0;
    static _Atomic uint64_t lastGeneration = 0;
    uint64_t generation = (uint64_t)now.tv_sec * 1000000000ull +
                          (uint64_t)now.tv_nsec;
    uint64_t previous = atomic_load(&lastGeneration);
    while (generation <= previous) generation = previous + 1;
    atomic_store(&lastGeneration, generation);

    char value[48];
    int length = snprintf(value, sizeof(value), "%llu\n",
                          (unsigned long long)generation);
    int fd = open(kCaptureFlag,
                  O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    if (fd < 0) return 0;
    ssize_t written = write(fd, value, (size_t)length);
    int savedErrno = errno;
    close(fd);
    if (written != length) {
        errno = written < 0 ? savedErrno : EIO;
        (void)unlink(kCaptureFlag);
        return 0;
    }
    HostLog(@"capture armed generation=%llu",
            (unsigned long long)generation);
    return generation;
}

static void RemovePath(const char *path) {
    if (unlink(path) != 0 && errno != ENOENT)
        HostLog(@"unlink failed path=%s errno=%d (%s)", path, errno, strerror(errno));
}

static int RunCommandWithEnvironmentToLog(const char *const argv[],
                                          char *const environment[],
                                          BOOL waitForExit,
                                          const char *logPath) {
    posix_spawn_file_actions_t actions;
    posix_spawn_file_actions_init(&actions);
    int logFD = open(logPath ? logPath : kLogPath,
                     O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0644);
    if (logFD >= 0) {
        posix_spawn_file_actions_adddup2(&actions, logFD, STDOUT_FILENO);
        posix_spawn_file_actions_adddup2(&actions, logFD, STDERR_FILENO);
        posix_spawn_file_actions_addclose(&actions, logFD);
    }
    pid_t pid = 0;
    int spawnError = posix_spawn(&pid, argv[0], &actions, NULL,
                                 (char *const *)argv,
                                 environment ? environment : environ);
    posix_spawn_file_actions_destroy(&actions);
    if (logFD >= 0) close(logFD);
    if (spawnError != 0) {
        HostLog(@"spawn failed executable=%s error=%d (%s)", argv[0],
                spawnError, strerror(spawnError));
        return 128 + spawnError;
    }
    HostLog(@"spawned pid=%d executable=%s wait=%@", pid, argv[0],
            waitForExit ? @"YES" : @"NO");
    if (!waitForExit) return 0;
    int status = 0;
    while (waitpid(pid, &status, 0) < 0) {
        if (errno == EINTR) continue;
        HostLog(@"waitpid failed pid=%d errno=%d", pid, errno);
        return 127;
    }
    if (WIFEXITED(status)) return WEXITSTATUS(status);
    if (WIFSIGNALED(status)) return 128 + WTERMSIG(status);
    return 126;
}

static int RunCommandWithEnvironment(const char *const argv[],
                                     char *const environment[],
                                     BOOL waitForExit) {
    return RunCommandWithEnvironmentToLog(argv, environment, waitForExit,
                                          kLogPath);
}

static int RunCommand(const char *const argv[], BOOL waitForExit) {
    return RunCommandWithEnvironment(argv, environ, waitForExit);
}

static int RunCommandToLog(const char *const argv[], BOOL waitForExit,
                           const char *logPath) {
    return RunCommandWithEnvironmentToLog(argv, environ, waitForExit,
                                          logPath);
}

static int SpawnMacOSApplication(pid_t *pid,
                                 const char *path,
                                 const posix_spawn_file_actions_t *actions,
                                 char *const argv[],
                                 char *const environment[],
                                 BOOL applicationProcessType) {
    posix_spawnattr_t attributes;
    int error = posix_spawnattr_init(&attributes);
    if (error != 0) return error;

    // macwshostd is a long-lived launchd/XPC service.  posix_spawn inherits
    // the calling thread's signal mask unless POSIX_SPAWN_SETSIGMASK is set;
    // a dispatch worker may therefore launch Terminal with interactive
    // signals blocked.  AppKit then starts the shell and every foreground
    // command with the same mask, so the PTY can echo ^C while SIGINT never
    // reaches the job.  Establish the normal exec boundary explicitly.
    sigset_t emptyMask;
    sigemptyset(&emptyMask);
    error = posix_spawnattr_setsigmask(&attributes, &emptyMask);

    sigset_t defaultSignals;
    sigemptyset(&defaultSignals);
    const int interactiveSignals[] = {
        SIGHUP, SIGINT, SIGQUIT, SIGPIPE, SIGTERM,
        SIGCHLD, SIGTSTP, SIGTTIN, SIGTTOU,
    };
    for (size_t index = 0;
         error == 0 && index < sizeof(interactiveSignals) /
                                sizeof(interactiveSignals[0]);
         index++) {
        if (sigaddset(&defaultSignals, interactiveSignals[index]) != 0)
            error = errno;
    }
    if (error == 0)
        error = posix_spawnattr_setsigdefault(&attributes, &defaultSignals);
    // An application owns its lifetime, not the launcher's launchd process
    // group. Runtime-confirmed on 2026-09-19: Word 8439 and Terminal 13515
    // both inherited hostd's PGID 92633. Reloading that job can therefore
    // include user documents and shells in launchd's group cleanup. Set the
    // child's group atomically at spawn (0 means the new child's own PID),
    // retaining waitpid/reaping and the existing AppKit scheduling contract.
    // The package installer separately defers reload for old shared groups;
    // this only establishes the invariant for newly launched applications.
    if (error == 0)
        error = posix_spawnattr_setpgroup(&attributes, 0);
    if (error == 0) {
        error = posix_spawnattr_setflags(
            &attributes, POSIX_SPAWN_SETSIGMASK | POSIX_SPAWN_SETSIGDEF |
                         POSIX_SPAWN_SETPGROUP | POSIX_SPAWN_START_SUSPENDED);
    }
    if (error == 0 && applicationProcessType) {
        error = posix_spawnattr_setprocesstype_np(
            &attributes, MACWS_POSIX_SPAWN_PROC_TYPE_APP_DEFAULT);
    }
    if (error == 0) {
        error = posix_spawn(pid, path, actions, &attributes, argv,
                            environment ? environment : environ);
    }
    posix_spawnattr_destroy(&attributes);
    if (error) return error;

    // The child owns its PID, but cannot publish a new socket or metrics
    // until we resume it. Do not let stale records satisfy either waiter.
    error = MacWSPrepareLaunchArtifacts(kRootFS, *pid);
    if (!error && kill(*pid, SIGCONT)) error = errno;
    if (error) {
        // No reaper has been installed for this unstarted child.
        (void)kill(*pid, SIGKILL);
        while (waitpid(*pid, NULL, 0) < 0 && errno == EINTR) {}
        *pid = -1;
    }
    return error;
}

static NSString *CaptureCommand(const char *const argv[], NSUInteger limit) {
    int pipes[2];
    if (pipe(pipes) != 0) return @"";
    posix_spawn_file_actions_t actions;
    posix_spawn_file_actions_init(&actions);
    posix_spawn_file_actions_adddup2(&actions, pipes[1], STDOUT_FILENO);
    posix_spawn_file_actions_adddup2(&actions, pipes[1], STDERR_FILENO);
    posix_spawn_file_actions_addclose(&actions, pipes[0]);
    posix_spawn_file_actions_addclose(&actions, pipes[1]);
    pid_t pid = 0;
    int error = posix_spawn(&pid, argv[0], &actions, NULL,
                            (char *const *)argv, environ);
    posix_spawn_file_actions_destroy(&actions);
    close(pipes[1]);
    if (error != 0) {
        close(pipes[0]);
        return [NSString stringWithFormat:@"spawn %s: %s", argv[0], strerror(error)];
    }
    NSMutableData *data = [NSMutableData data];
    uint8_t buffer[4096];
    for (;;) {
        ssize_t count = read(pipes[0], buffer, sizeof(buffer));
        if (count > 0) {
            if (data.length + (NSUInteger)count > limit) {
                NSUInteger skip = data.length + (NSUInteger)count - limit;
                if (skip < data.length)
                    [data replaceBytesInRange:NSMakeRange(0, skip) withBytes:NULL length:0];
                else
                    [data setLength:0];
            }
            NSUInteger room = limit - data.length;
            [data appendBytes:buffer length:MIN((NSUInteger)count, room)];
        } else if (count < 0 && errno == EINTR) {
            continue;
        } else {
            break;
        }
    }
    close(pipes[0]);
    (void)waitpid(pid, NULL, 0);
    NSString *text = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
    return text ?: @"";
}

static BOOL InspectJob(const char *label, int *pidOut, BOOL *loadedOut) {
    const char *argv[] = {kLaunchctl, "list", label, NULL};
    NSString *output = CaptureCommand(argv, 32768);
    NSRegularExpression *regex = [NSRegularExpression
        regularExpressionWithPattern:@"\\\"PID\\\"\\s*=\\s*([0-9]+)" options:0 error:nil];
    NSTextCheckingResult *match = [regex firstMatchInString:output options:0
                                                     range:NSMakeRange(0, output.length)];
    int pid = 0;
    if (match.numberOfRanges > 1)
        pid = [[output substringWithRange:[match rangeAtIndex:1]] intValue];
    if (loadedOut) {
        NSString *marker = [NSString stringWithFormat:@"\"Label\" = \"%s\"",
                            label];
        *loadedOut = [output containsString:marker];
    }
    if (pidOut) *pidOut = pid;
    return pid > 0;
}

static BOOL JobHasPID(const char *label, int *pidOut) {
    return InspectJob(label, pidOut, NULL);
}

// AddStatus is the UI's polling hot path.  Do not synthesize one logical
// status reply from several independently spawned `launchctl list <label>`
// commands: on the production iPad that accumulated 27,152 hostd forks, and
// a 2026-08-27 live witness had all three calls report false while one
// `launchctl list` snapshot contained WindowServer=49273, input=49266 and
// Dock=63979.  Read the launchd namespace once so the reply is coherent.  A
// failed snapshot may reuse only a recent PID which the kernel still reports
// alive; a successful snapshot, including an absent job, always replaces the
// cache immediately.
static void InspectStatusJobs(int *windowServerPIDOut,
                              int *inputPIDOut,
                              int *dockPIDOut) {
    MacWSWorkspaceJobs jobs;
    BOOL fresh = MacWSReadWorkspaceJobs(kLaunchctl, &jobs);
    int windowServerPID = MAX(0, jobs.server);
    int inputPID = MAX(0, jobs.input);
    int dockPID = MAX(0, jobs.dock);
    NSTimeInterval now = NSDate.timeIntervalSinceReferenceDate;
    static int cachedWindowServerPID = 0;
    static int cachedInputPID = 0;
    static int cachedDockPID = 0;
    static NSTimeInterval cachedAt = 0;
    os_unfair_lock_lock(&gStatusJobsLock);
    if (fresh) {
        cachedWindowServerPID = windowServerPID;
        cachedInputPID = inputPID;
        cachedDockPID = dockPID;
        cachedAt = now;
    } else if (cachedAt != 0 && now - cachedAt <= 5.0) {
        windowServerPID = cachedWindowServerPID;
        inputPID = cachedInputPID;
        dockPID = cachedDockPID;
    }
    os_unfair_lock_unlock(&gStatusJobsLock);

    // The fallback is only a short transport-failure grace period.  It cannot
    // turn a dead cached job into a positive status witness.
    if (windowServerPID > 1 && kill(windowServerPID, 0) != 0)
        windowServerPID = 0;
    if (inputPID > 1 && kill(inputPID, 0) != 0)
        inputPID = 0;
    if (dockPID > 1 && kill(dockPID, 0) != 0)
        dockPID = 0;

    if (windowServerPIDOut) *windowServerPIDOut = windowServerPID;
    if (inputPIDOut) *inputPIDOut = inputPID;
    if (dockPIDOut) *dockPIDOut = dockPID;
}

static BOOL WaitForJobPID(const char *label, NSTimeInterval timeout,
                          int *pidOut) {
    int pid = 0;
    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:timeout];
    do {
        if (JobHasPID(label, &pid)) {
            if (pidOut) *pidOut = pid;
            return YES;
        }
        usleep(100000);
    } while (deadline.timeIntervalSinceNow > 0);
    if (pidOut) *pidOut = 0;
    return NO;
}

static BOOL RootFSReady(void) {
    static const char *const paths[] = {
        "/var/mnt/rootfs/bin/bash",
        "/var/mnt/rootfs/System/Library/PrivateFrameworks/"
            "SkyLight.framework/Resources/WindowServer",
        kGUI,
        kChrootExec,
    };
    static const int modes[] = {X_OK, X_OK, R_OK, X_OK};
    static const BOOL chrootExecutables[] = {YES, YES, NO, NO};
    int errors[sizeof(paths) / sizeof(paths[0])] = {0};
    uint32_t readyMask = 0;
    for (NSUInteger index = 0;
         index < sizeof(paths) / sizeof(paths[0]); index++) {
        errno = 0;
        if (chrootExecutables[index]) {
            // These macOS binaries are executed by launchdchrootexec after it
            // changes root, not by this iOS daemon.  iOS MAC policy can make
            // access(X_OK) report EPERM for the hostd security principal even
            // while the real chroot launcher executes the same vnode.  Check
            // the invariant hostd actually owns here: the mounted vnode must
            // be reachable, regular, and carry an executable mode bit.  The
            // subsequent startup path still executes it and waits for the
            // real WindowServer/input/display endpoints before declaring the
            // workspace ready.
            struct stat status = {0};
            if (stat(paths[index], &status) == 0 &&
                S_ISREG(status.st_mode) &&
                (status.st_mode & (S_IXUSR | S_IXGRP | S_IXOTH)) != 0) {
                readyMask |= 1u << index;
            } else {
                errors[index] = errno ?: EACCES;
            }
        } else if (access(paths[index], modes[index]) == 0) {
            readyMask |= 1u << index;
        } else {
            errors[index] = errno;
        }
    }

    // Keep one transition witness for the daemon's own filesystem view. This
    // is intentionally not a bypass: the UI must stay disabled when the
    // launcher itself cannot prove the files are reachable, but the exact
    // errno is required to distinguish a missing mount from a process-policy
    // failure. AddStatus polls frequently, so log only when the result changes.
    static uint64_t previousSignature = UINT64_MAX;
    uint64_t signature = readyMask;
    for (NSUInteger index = 0;
         index < sizeof(errors) / sizeof(errors[0]); index++) {
        signature = (signature * 1315423911u) ^ (uint32_t)errors[index];
    }
    if (signature != previousSignature) {
        previousSignature = signature;
        HostLog(@"rootfs-probe ready=%@ mask=%#x "
                "bash-errno=%d ws-errno=%d gui-errno=%d exec-errno=%d",
                readyMask == 0xf ? @"YES" : @"NO", readyMask,
                errors[0], errors[1], errors[2], errors[3]);
    }
    return readyMask == 0xf;
}

static BOOL ReadFrame(uint32_t *width, uint32_t *height) {
    uint32_t header[4] = {0};
    int fd = open(kFrame, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return NO;
    struct stat st = {0};
    if (fstat(fd, &st) != 0) {
        close(fd);
        return NO;
    }
    ssize_t count = read(fd, header, sizeof(header));
    close(fd);
    if (count != sizeof(header) || header[0] != MACWS_FRAME_MAGIC ||
        header[1] == 0 || header[2] == 0 || header[1] > 16384 ||
        header[2] > 16384 || header[3] != header[1] * 4u)
        return NO;
    uint64_t required = sizeof(header) + (uint64_t)header[3] * header[2];
    if ((uint64_t)st.st_size < required) return NO;
    if (width) *width = header[1];
    if (height) *height = header[2];
    return YES;
}

static BOOL ReadCaptureAck(int expectedPID, uint64_t expectedGeneration,
                           uint64_t *generationOut) {
    char value[96] = {0};
    int fd = open(kCaptureAck, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return NO;
    ssize_t count = read(fd, value, sizeof(value) - 1);
    close(fd);
    if (count <= 0) return NO;
    int pid = 0;
    unsigned long long generation = 0;
    if (sscanf(value, "%d %llu", &pid, &generation) != 2 ||
        pid != expectedPID || generation == 0 ||
        (expectedGeneration != 0 && generation != expectedGeneration))
        return NO;
    if (generationOut) *generationOut = (uint64_t)generation;
    return YES;
}

static BOOL IsSocket(const char *path) {
    struct stat st;
    return lstat(path, &st) == 0 && S_ISSOCK(st.st_mode);
}

static BOOL MacWSAppSocketReady(pid_t pid, const char *path) {
    struct stat st;
    return lstat(path, &st) == 0 && S_ISSOCK(st.st_mode) &&
           MacWSPublishedByProcess(MacWSReadProcessGeneration(pid), &st);
}

static BOOL IsAppInputSocket(pid_t pid) {
    if (pid <= 1) return NO;
    char path[128];
    snprintf(path, sizeof(path),
             "/var/mnt/rootfs/private/tmp/macws_app_input.%d.sock", pid);
    return MacWSAppSocketReady(pid, path);
}

static void SetString(xpc_object_t reply, const char *key, NSString *value) {
    xpc_dictionary_set_string(reply, key, value.UTF8String ?: "");
}

static NSString *ReadSmallTextFile(const char *path, NSUInteger limit) {
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return @"";
    NSMutableData *data = [NSMutableData dataWithLength:limit];
    ssize_t count = read(fd, data.mutableBytes, data.length);
    close(fd);
    if (count <= 0) return @"";
    data.length = (NSUInteger)count;
    NSString *text = [[NSString alloc] initWithData:data
                                           encoding:NSUTF8StringEncoding];
    return [text stringByTrimmingCharactersInSet:
        NSCharacterSet.whitespaceAndNewlineCharacterSet] ?: @"";
}

static NSString *TailFile(const char *path, NSUInteger limit);

static NSString *GUIStartStateValue(NSString *state, NSString *key) {
    NSString *prefix = [key stringByAppendingString:@"="];
    for (NSString *line in [state componentsSeparatedByCharactersInSet:
             NSCharacterSet.newlineCharacterSet]) {
        if ([line hasPrefix:prefix]) return [line substringFromIndex:prefix.length];
    }
    return @"";
}

static NSString *StartupPhaseDisplay(NSString *phaseCode) {
    if (!phaseCode.length) return @"检查并修复启动环境…";
    static NSDictionary<NSString *, NSString *> *phases;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        phases = @{
            @"preparing": @"正在生成启动配置…",
            @"cleaning": @"正在清理旧的服务状态…",
            @"assets": @"正在准备应用运行环境…",
            @"preflight": @"正在验证图形启动条件…",
            @"safety": @"正在启动安全保护…",
            @"trust": @"检查并修复启动环境…",
            @"services": @"正在启动 macOS 系统服务…",
            @"first-frame": @"正在等待第一帧画面…",
            @"ready": @"macOS 工作区已就绪",
        };
    });
    return phases[phaseCode] ?: @"检查并修复启动环境…";
}

static NSString *StartupLogText(time_t startupBeganAt,
                                BOOL includePostinst) {
    NSMutableString *text = [NSMutableString string];
    NSString *startup = TailFile(kStartupLogPath, 12288);
    if (startup.length) [text appendString:startup];

    struct stat postinstStatus = {0};
    BOOL currentPostinst = includePostinst &&
        stat(kPostinstLog, &postinstStatus) == 0 &&
        postinstStatus.st_mtime >= startupBeganAt;
    if (currentPostinst) {
        NSString *postinst = TailFile(kPostinstLog, 12288);
        if (postinst.length) {
            if (text.length) [text appendString:@"\n\n"];
            [text appendString:@"=== postinst.sh ===\n"];
            [text appendString:postinst];
        }
    }
    if (!text.length)
        [text appendString:@"等待启动日志…"];
    return text;
}

static void AddStatus(xpc_object_t reply) {
    int wsPID = 0;
    int inputPID = 0;
    int systemInputPID = 0;
    InspectStatusJobs(&wsPID, &inputPID, &systemInputPID);
    BOOL ws = wsPID > 1;
    BOOL inputJob = inputPID > 1;
    BOOL systemInputReady = systemInputPID > 1 &&
        IsAppInputSocket(systemInputPID);
    uint32_t width = 0, height = 0;
    uint64_t frameGeneration = 0;
    BOOL frame = ws && ReadFrame(&width, &height) &&
        ReadCaptureAck(wsPID, 0, &frameGeneration);
    BOOL busy;
    BOOL startupActive;
    BOOL startupRetryAvailable;
    time_t startupBeganAt;
    NSString *phase;
    NSString *lastError;
    os_unfair_lock_lock(&gStateLock);
    busy = gBusy;
    startupActive = gStartupOperationActive;
    startupRetryAvailable = gStartupRetryAvailable;
    startupBeganAt = gStartupBeganAt;
    phase = gPhase;
    lastError = gLastError;
    pid_t activeAppPID = gActiveAppPID;
    NSString *activeAppID = gActiveAppID;
    if (activeAppPID > 1 && kill(activeAppPID, 0) != 0 && errno == ESRCH) {
        gActiveAppPID = 0;
        gActiveAppID = @"";
        activeAppPID = 0;
        activeAppID = @"";
    }
    os_unfair_lock_unlock(&gStateLock);

    NSString *startupPhaseCode = (startupActive || startupRetryAvailable)
        ? GUIStartStateValue(ReadSmallTextFile(kGUIStartState, 4096), @"phase") : @"";
    if (startupActive)
        phase = StartupPhaseDisplay(startupPhaseCode);

    // macos_gui.sh runs its watchdog independently so it can still recover the
    // device if this daemon or the App disconnects. Surface its durable reason
    // through the typed status protocol instead of leaving the UI looking like
    // an unexplained WindowServer exit.
    NSString *safetyTrip = ReadSmallTextFile(kSafetyTrip, 1024);
    if (!ws && !busy && safetyTrip.length) {
        phase = @"安全保护已触发";
        lastError = safetyTrip;
    }

    xpc_dictionary_set_uint64(reply, "protocol_version", MACWS_CONTROL_VERSION);
    xpc_dictionary_set_bool(reply, "busy", busy);
    xpc_dictionary_set_bool(reply, "workspace_sleeping",
                            atomic_load(&gWorkspaceSleeping));
    xpc_dictionary_set_bool(reply, "startup_retry_available",
                            startupRetryAvailable);
    SetString(reply, "phase", phase);
    SetString(reply, "last_error", lastError);
    SetString(reply, "safety_trip", safetyTrip);
    xpc_dictionary_set_bool(reply, "rootfs_ready", RootFSReady());
    xpc_dictionary_set_bool(reply, "windowserver_running", ws);
    xpc_dictionary_set_int64(reply, "windowserver_pid", wsPID);
    xpc_dictionary_set_bool(reply, "input_running", inputJob && IsSocket(kInputSocket));
    xpc_dictionary_set_int64(reply, "input_pid", inputPID);
    xpc_dictionary_set_bool(reply, MACWS_CONTROL_KEY_SYSTEM_INPUT_READY,
                            systemInputReady);
    xpc_dictionary_set_int64(reply, MACWS_CONTROL_KEY_SYSTEM_INPUT_PID,
                             systemInputReady ? systemInputPID : 0);
    xpc_dictionary_set_int64(reply, "active_app_pid", activeAppPID);
    SetString(reply, "active_app_id", activeAppID);
    xpc_dictionary_set_bool(reply, "app_input_ready",
                            IsAppInputSocket(activeAppPID));
    xpc_dictionary_set_bool(reply, "frame_ready", frame);
    xpc_dictionary_set_uint64(reply, "frame_width", width);
    xpc_dictionary_set_uint64(reply, "frame_height", height);
    xpc_dictionary_set_uint64(reply, "frame_generation", frameGeneration);
    // Kept for older Host clients; production compatibility is built in and
    // is no longer represented as an experimental marker-file mode.
    xpc_dictionary_set_bool(reply, "experimental_mode", false);
    SetString(reply, "startup_log",
              (startupActive || startupRetryAvailable)
                  ? StartupLogText(startupBeganAt,
                                   [startupPhaseCode isEqualToString:@"trust"] ||
                                       startupRetryAvailable)
                  : @"");
    xpc_dictionary_set_bool(reply, "glassdemo_available", access("/var/mnt/rootfs/tmp/GlassDemo", X_OK) == 0);
    xpc_dictionary_set_bool(reply, "terminal_available", access("/var/mnt/rootfs/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal", X_OK) == 0);
    xpc_dictionary_set_bool(reply, "activity_monitor_available", access("/var/mnt/rootfs/System/Applications/Utilities/Activity Monitor.app/Contents/MacOS/Activity Monitor", X_OK) == 0);
    xpc_dictionary_set_bool(reply, "finder_available", access("/var/mnt/rootfs/System/Library/CoreServices/Finder.app/Contents/MacOS/Finder", X_OK) == 0);
    xpc_dictionary_set_bool(reply, "system_settings_available",
        access("/var/mnt/rootfs/System/Applications/System Settings.app/Contents/MacOS/System Settings", X_OK) == 0);
    xpc_dictionary_set_bool(reply, "maps_available",
        access("/var/mnt/rootfs/System/Applications/Maps.app/Contents/MacOS/Maps", X_OK) == 0);
    xpc_dictionary_set_bool(reply, "vscode_available",
        access("/var/mnt/rootfs/Applications/Visual Studio Code.app/Contents/MacOS/Electron", X_OK) == 0 &&
        access(kVSCodePlist, R_OK) == 0);
    xpc_dictionary_set_bool(reply, "amadine_available", HasExecutableFileMode(
        "/var/mnt/rootfs/Applications/Amadine.app/Contents/MacOS/Amadine"));
    xpc_dictionary_set_bool(reply, "word_available", HasExecutableFileMode(
        "/var/mnt/rootfs/Applications/Microsoft Word.app/Contents/MacOS/Microsoft Word"));
    xpc_dictionary_set_bool(reply, "excel_available", HasExecutableFileMode(
        "/var/mnt/rootfs/Applications/Microsoft Excel.app/Contents/MacOS/Microsoft Excel"));
    xpc_dictionary_set_bool(reply, "powerpoint_available", HasExecutableFileMode(
        "/var/mnt/rootfs/Applications/Microsoft PowerPoint.app/Contents/MacOS/Microsoft PowerPoint"));
    xpc_dictionary_set_bool(reply, "weather_available", HasExecutableFileMode(
        "/var/mnt/rootfs/System/Applications/Weather.app/Contents/MacOS/Weather"));
    xpc_dictionary_set_bool(reply, "sublime_available", HasExecutableFileMode(
        "/var/mnt/rootfs/Applications/Sublime Text.app/Contents/MacOS/sublime_text"));
    xpc_dictionary_set_bool(reply, "steam_available",
        access(kSteamPlist, R_OK) == 0 &&
        (HasExecutableFileMode(
             "/var/mnt/rootfs/Applications/Steam.app/Contents/MacOS/steam_osx") ||
         HasExecutableFileMode(
             "/var/mnt/rootfs/Users/root/Library/Application Support/Steam/Steam.AppBundle/Steam/Contents/MacOS/steam_osx")));
    BOOL cs2Available = CS2RuntimeAvailable();
    xpc_dictionary_set_bool(reply, MACWS_CONTROL_KEY_HOI4_AVAILABLE,
        HasExecutableFileMode("/var/mnt/rootfs" MACWS_HOI4_EXECUTABLE) &&
        macws_intel_runtime_available(kRootFS, true));
    xpc_dictionary_set_bool(reply, MACWS_CONTROL_KEY_CS2_AVAILABLE, cs2Available);
    xpc_dictionary_set_bool(reply, MACWS_CONTROL_KEY_CS2_ONLINE_AVAILABLE, cs2Available);
    xpc_dictionary_set_bool(reply, "asphalt_available", HasExecutableFileMode(
        "/var/mnt/rootfs/Applications/Asphalt.app/Contents/MacOS/Asphalt"));
}

static NSString *TailFile(const char *path, NSUInteger limit) {
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return @"";
    off_t end = lseek(fd, 0, SEEK_END);
    off_t start = end > (off_t)limit ? end - (off_t)limit : 0;
    (void)lseek(fd, start, SEEK_SET);
    NSMutableData *data = [NSMutableData dataWithLength:(NSUInteger)(end - start)];
    ssize_t count = read(fd, data.mutableBytes, data.length);
    close(fd);
    if (count < 0) return @"";
    data.length = (NSUInteger)count;
    NSString *text = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
    return text ?: @"";
}

static void ReplyResult(xpc_object_t request, BOOL ok, NSString *message,
                        void (^extra)(xpc_object_t reply)) {
    xpc_connection_t peer = xpc_dictionary_get_remote_connection(request);
    xpc_object_t reply = xpc_dictionary_create_reply(request);
    if (!peer || !reply) return;
    xpc_dictionary_set_bool(reply, "ok", ok);
    SetString(reply, "message", message ?: @"");
    if (extra) extra(reply);
    xpc_connection_send_message(peer, reply);
}

// macOS Libinfo normally sends getaddrinfo requests to mDNSResponder.  The
// chroot has the Ventura client frameworks but not a viable resolver daemon in
// its bootstrap namespace, while this iOS-native daemon has the real network
// configuration and resolver service.  Preserve the standard getaddrinfo ABI
// across a small typed XPC request; callers reconstruct ordinary addrinfo
// nodes and keep the successful local macOS path untouched.
static void ReplyHostResolution(xpc_object_t request) {
    xpc_connection_t peer = xpc_dictionary_get_remote_connection(request);
    xpc_object_t reply = xpc_dictionary_create_reply(request);
    if (!peer || !reply) return;

    const char *node = xpc_dictionary_get_string(
        request, MACWS_CONTROL_KEY_DNS_NODE);
    const char *service = xpc_dictionary_get_string(
        request, MACWS_CONTROL_KEY_DNS_SERVICE);
    if (!node || node[0] == '\0' || strnlen(node, 254) > 253 ||
        (service && strnlen(service, 65) > 64)) {
        xpc_dictionary_set_int64(reply, "gai_error", EAI_NONAME);
        xpc_connection_send_message(peer, reply);
        return;
    }

    struct addrinfo hints = {0};
    hints.ai_flags = (int)xpc_dictionary_get_int64(
        request, MACWS_CONTROL_KEY_DNS_FLAGS);
    hints.ai_family = (int)xpc_dictionary_get_int64(
        request, MACWS_CONTROL_KEY_DNS_FAMILY);
    hints.ai_socktype = (int)xpc_dictionary_get_int64(
        request, MACWS_CONTROL_KEY_DNS_SOCKTYPE);
    hints.ai_protocol = (int)xpc_dictionary_get_int64(
        request, MACWS_CONTROL_KEY_DNS_PROTOCOL);
    if (hints.ai_family != AF_UNSPEC && hints.ai_family != AF_INET &&
        hints.ai_family != AF_INET6) {
        xpc_dictionary_set_int64(reply, "gai_error", EAI_FAMILY);
        xpc_connection_send_message(peer, reply);
        return;
    }

    struct addrinfo *resolved = NULL;
    int error = getaddrinfo(node, service && service[0] ? service : NULL,
                            &hints, &resolved);
    xpc_dictionary_set_int64(reply, "gai_error", error);
    if (error == 0) {
        xpc_object_t entries = xpc_array_create(NULL, 0);
        size_t count = 0;
        for (const struct addrinfo *item = resolved;
             item && count < 64; item = item->ai_next, count++) {
            if (!item->ai_addr || item->ai_addrlen == 0 ||
                item->ai_addrlen > sizeof(struct sockaddr_storage)) continue;
            xpc_object_t entry = xpc_dictionary_create(NULL, NULL, 0);
            xpc_dictionary_set_int64(entry, "flags", item->ai_flags);
            xpc_dictionary_set_int64(entry, "family", item->ai_family);
            xpc_dictionary_set_int64(entry, "socktype", item->ai_socktype);
            xpc_dictionary_set_int64(entry, "protocol", item->ai_protocol);
            xpc_dictionary_set_data(entry, "address", item->ai_addr,
                                    item->ai_addrlen);
            if (item->ai_canonname)
                xpc_dictionary_set_string(entry, "canonname",
                                          item->ai_canonname);
            xpc_array_append_value(entries, entry);
        }
        xpc_dictionary_set_value(reply, "results", entries);
        freeaddrinfo(resolved);
    }
    xpc_connection_send_message(peer, reply);
}

static BOOL WaitForGUIComponents(NSTimeInterval timeout, int *wsPIDOut) {
    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:timeout];
    while (deadline.timeIntervalSinceNow > 0) {
        int pid = 0;
        if (JobHasPID(kWindowServerLabel, &pid) &&
            JobHasPID(kInputLabel, NULL) &&
            JobHasPID(kDisplayLabel, NULL) &&
            IsSocket(kInputSocket) &&
            IsSocket(kVNCPointerProxySocket)) {
            if (wsPIDOut) *wsPIDOut = pid;
            return YES;
        }
        usleep(250000);
    }
    return NO;
}

static BOOL WaitForCapture(int wsPID, uint64_t generation,
                           NSTimeInterval timeout, BOOL *processExited) {
    if (processExited) *processExited = NO;
    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:timeout];
    while (deadline.timeIntervalSinceNow > 0) {
        if (kill(wsPID, 0) != 0 && errno == ESRCH) {
            if (processExited) *processExited = YES;
            return NO;
        }
        if (ReadCaptureAck(wsPID, generation, NULL) && ReadFrame(NULL, NULL))
            return YES;
        usleep(100000);
    }
    return NO;
}

static void RotateWindowServerLog(void) {
    NSString *previous = [@(kWindowServerLog) stringByAppendingString:@".previous"];
    (void)unlink(previous.fileSystemRepresentation);
    if (rename(kWindowServerLog, previous.fileSystemRepresentation) == 0)
        HostLog(@"rotated WindowServer log to %@", previous);
}

static BOOL StopGUI(NSString **message);

static BOOL StartGUI(BOOL experimental, NSString **message) {
    (void)experimental; // Legacy wire field; production adapters are mandatory.
    if (!RootFSReady()) {
        *message = @"macOS rootfs 或启动组件不完整";
        return NO;
    }
    RemovePath(kFrame);
    RemovePath(kCaptureFlag);
    RemovePath(kCaptureAck);
    RemovePath(kSafetyTrip);

    RotateWindowServerLog();
    SetState(YES, @"检查并修复启动环境…", @"");
    const char *startArgv[] = {kBash, kGUI, "start", "coexist",
                               "--no-terminal", "--no-vnc", NULL};
    int startupLogFD = open(kStartupLogPath,
                            O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    if (startupLogFD >= 0) close(startupLogFD);
    int rc = RunCommandToLog(startArgv, YES, kStartupLogPath);
    if (rc != 0) {
        *message = [NSString stringWithFormat:@"GUI 启动脚本失败（退出码 %d）", rc];
        return NO;
    }
    // The script has already loaded and validated WindowServer, inputd and
    // displayd.  In the native window architecture there is intentionally no
    // AppKit window yet (`--no-terminal --no-vnc`), so requiring a framebuffer
    // acknowledgement here creates a circular dependency: the user cannot
    // launch an app until a frame exists, while no frame can exist until an
    // app is launched.  Runtime-confirmed on 2026-07-31: all three services
    // remained healthy for a minute with a zero-window DisplayStream, then the
    // old 60-second capture deadline tore them down.  Establish workspace
    // readiness from the actual service endpoints, including OSXvnc's
    // localhost-only pointer proxy used for native Mission Control drags;
    // LaunchAllowedApp separately requires that process's real NSWindow
    // metrics before reporting success.
    SetState(YES, @"等待 WindowServer、触控与窗口流…", @"");
    int wsPID = 0;
    if (WaitForGUIComponents(15.0, &wsPID)) {
        *message = @"macOS 工作区、触控桥与窗口流已就绪";
        return YES;
    }

    HostLog(@"workspace endpoints unavailable after launcher success");
    NSString *stopMessage = nil;
    (void)StopGUI(&stopMessage);
    *message = @"macOS 工作区服务未能完成就绪，已安全停止";
    return NO;
}

// Evaluate queued START requests on the control queue, after the previous
// transaction has finished. Only an explicitly absent WindowServer permits a
// cold start. An incomplete live session is left intact for Repair Desktop.
// Repair and recovery call StartGUI directly and always perform their work.
static BOOL StartOrReuseWorkspace(BOOL experimental, NSString **message) {
    MacWSWorkspaceJobs jobs;
    if (!MacWSReadWorkspaceJobs(kLaunchctl, &jobs) || jobs.server == 1) {
        HostLog(@"workspace-start action=defer reason=job-snapshot-unavailable");
        *message = @"未能确认工作区状态，已保留当前会话，请稍后重试";
        return NO;
    }
    if (jobs.server <= 0) return StartGUI(experimental, message);

    NSString *state = ReadSmallTextFile(kGUIStartState, 4096);
    if (!MacWSWorkspaceJobsLive(jobs) || !RootFSReady() ||
        ![GUIStartStateValue(state, @"schema") isEqualToString:@"macws-gui-start-v1"] ||
        ![GUIStartStateValue(state, @"phase") isEqualToString:@"ready"] ||
        ![GUIStartStateValue(state, @"mode") isEqualToString:@"coexist"] ||
        !IsSocket(kInputSocket) || !IsSocket(kVNCPointerProxySocket)) {
        HostLog(@"workspace-start action=defer windowserver=%d reason=incomplete-session",
                jobs.server);
        *message = @"工作区正在变化或组件不完整，已保留会话。请稍后重试或使用修复桌面";
        return NO;
    }
    HostLog(@"workspace-start action=reuse windowserver=%d input=%d display=%d dock=%d",
            jobs.server, jobs.input, jobs.display, jobs.dock);
    *message = @"macOS 工作区已在运行，正在使用现有会话";
    return YES;
}

static BOOL StopGUI(NSString **message) {
    if (![gApplicationSessions stopStandaloneApplications:message]) return NO;
    // macos_gui.sh already stops the managed GUI jobs. Capture the two
    // carrier processes before unloading so a later same-name process or
    // recycled PID never inherits the old workspace's shutdown signal.
    MacWSApplicationSessions *carriers = [MacWSApplicationSessions new];
    for (NSString *path in @[@(kUIKitSystemExecutable),
            @"/var/jb/Applications/MacWSCatalystLauncher.app/MacWSCatalystLauncher"]) {
        pid_t pid = FindRunningRootExecutable(path);
        if (pid > 1 && [RootExecutablePathForPID(pid) isEqualToString:path])
            [carriers trackIdentifier:@"carrier" executable:path pid:pid];
    }
    const char *argv[] = {kBash, kGUI, "stop", NULL};
    int rc = RunCommand(argv, YES);
    const char *unloadUIKitSystem[] = {
        kLaunchctl, "unload", kUIKitSystemPlist, NULL,
    };
    (void)RunCommand(unloadUIKitSystem, YES);
    for (MacWSApplicationSession *carrier in carriers.snapshot) {
        if ([RootExecutablePathForPID(carrier.pid) isEqualToString:carrier.rootPath] &&
            carrier.matchesLiveProcess) (void)kill(carrier.pid, SIGKILL);
    }
    os_unfair_lock_lock(&gStateLock);
    gActiveAppPID = 0;
    gActiveAppID = @"";
    os_unfair_lock_unlock(&gStateLock);
    [gApplicationSessions removeAllObjects];
    gObservedOrphanOverlay = (MacWSProcessGeneration){0};
    gObservedOrphanOverlaySince = 0;
    gKnownSteamOverlayPID = 0;
    gKnownStrayPID = 0;
    gSteamProcessDiscoveryPrimed = NO;
    gSteamOwnerWasPresent = NO;
    gNextSteamProcessDiscovery = 0;
    RemovePath(kFrame);
    RemovePath(kCaptureFlag);
    RemovePath(kCaptureAck);
    if (rc != 0) {
        *message = [NSString stringWithFormat:@"停止脚本失败（退出码 %d）", rc];
        return NO;
    }
    *message = @"macOS GUI 已停止，iPadOS 保持运行";
    return YES;
}

typedef struct {
    const char *identifier;
    const char *rootPath;
    const char *logPath;
} AllowedApp;

static const AllowedApp kAllowedApps[] = {
    {"glassdemo", "/tmp/GlassDemo", "/var/mobile/Library/Logs/GlassDemo.host.log"},
    {"terminal", "/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal", "/var/mobile/Library/Logs/Terminal.host.log"},
    {"activity-monitor", "/System/Applications/Utilities/Activity Monitor.app/Contents/MacOS/Activity Monitor", "/var/mobile/Library/Logs/ActivityMonitor.host.log"},
    {"finder", "/System/Library/CoreServices/Finder.app/Contents/MacOS/Finder", "/var/mobile/Library/Logs/Finder.host.log"},
    {"system-settings", "/System/Applications/System Settings.app/Contents/MacOS/System Settings", "/var/mobile/Library/Logs/SystemSettings.host.log"},
    {"maps", "/System/Applications/Maps.app/Contents/MacOS/Maps", "/var/mobile/Library/Logs/Maps.host.log"},
    {"amadine", "/Applications/Amadine.app/Contents/MacOS/Amadine", "/var/mobile/Library/Logs/Amadine.host.log"},
    {"word", "/Applications/Microsoft Word.app/Contents/MacOS/Microsoft Word", "/var/mobile/Library/Logs/MicrosoftWord.host.log"},
    {"excel", "/Applications/Microsoft Excel.app/Contents/MacOS/Microsoft Excel", "/var/mobile/Library/Logs/MicrosoftExcel.host.log"},
    {"powerpoint", "/Applications/Microsoft PowerPoint.app/Contents/MacOS/Microsoft PowerPoint", "/var/mobile/Library/Logs/MicrosoftPowerPoint.host.log"},
    {"sublime", "/Applications/Sublime Text.app/Contents/MacOS/sublime_text", "/var/mobile/Library/Logs/SublimeText.host.log"},
};

// Only report the bundle selected by the shortcut. Do not use the last
// successfully launched process or search other apps with the same name.
static NSString *ShortcutBundleForInspection(const char *identifier) {
    if (!identifier) return nil;
    const char *path = NULL;
    if (!strcmp(identifier, "vscode")) path = kVSCodeExecutable;
    else if (!strcmp(identifier, "weather")) path = kWeatherExecutable;
    else if (!strcmp(identifier, "steam")) path = kSteamOuterExecutable;
    else if (!strcmp(identifier, "asphalt")) path = kAsphaltExecutable;
    for (size_t i = 0; !path && i < sizeof(kAllowedApps) / sizeof(kAllowedApps[0]); i++)
        if (!strcmp(identifier, kAllowedApps[i].identifier)) path = kAllowedApps[i].rootPath;
    if (!path) return nil;
    NSString *bundle = @(path).stringByDeletingLastPathComponent
        .stringByDeletingLastPathComponent.stringByDeletingLastPathComponent;
    return [bundle.pathExtension.lowercaseString isEqual:@"app"] ? bundle : nil;
}

// Ordinary catalog apps and explicit paths use the same launch transaction.
static BOOL UsesGenericAppLaunch(const char *identifier, NSString *path) {
    return !strcmp(identifier, "custom-path") || [path hasPrefix:@"/Applications/"] ||
        [path hasPrefix:@MACWS_USER_APP_ROOT];
}

// A native Host launch needs an independently presentable AppKit window.
// Readiness, workspace panel fallback and preservation of existing UI are
// separate decisions made from the same owner-validated publication.
static MacWSLaunchPresentation ReadLaunchPresentation(
        pid_t pid, uint32_t requiredFlags, uint64_t after) {
    char path[PATH_MAX];
    snprintf(path, sizeof(path),
             "/var/mnt/rootfs/private/tmp/macws_window_metrics.%d.bin", pid);
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOFOLLOW);
    if (fd < 0) return (MacWSLaunchPresentation){0};
    MacWSLaunchPresentation result =
        MacWSInspectLaunchPresentation(fd, pid, requiredFlags, after);
    close(fd);
    return result;
}

static uint64_t ReadWindowMetricsGeneration(pid_t pid) {
    return ReadLaunchPresentation(pid, 0, 0).generation;
}

// A failed launch or reopen can leave a dialog waiting for user input.
// Recheck the exact current publication before automatic windowless
// recovery. Do not report readiness or retire a window's owner here.
static BOOL PreservePresentedApplication(pid_t pid, NSString **message) {
    if (!ReadLaunchPresentation(pid, MacWSStreamWindowVisible, 0).preserveOwner)
        return NO;
    if (message) *message = @"已保留应用，请在完整工作区查看现有窗口或对话框。";
    HostLog(@"launch-app preserve pid=%d reason=published-ui", pid);
    return YES;
}

static BOOL WaitForWindowMetricsFlagsAfterGeneration(
        pid_t pid, NSTimeInterval timeout, uint32_t requiredFlags,
        uint64_t minimumGenerationExclusive, MacWSLaunchExit *exitOut,
        BOOL *workspacePanel) {
    if (workspacePanel) *workspacePanel = NO;
    // AppInputBridge removes this PID-scoped sidecar in the target process's
    // constructor before it starts publishing.  Removing it here races a
    // process that is already running (notably a reused VS Code launch): its
    // unchanged-window fast path would then have no reason to recreate the
    // file, turning a healthy window into a 30-second false timeout.
    if (timeout <= 0) return NO;
    uint64_t deadline = clock_gettime_nsec_np(CLOCK_MONOTONIC) +
        (uint64_t)(timeout * NSEC_PER_SEC);
    // A reopen can publish its next generation within one frame. Back off
    // to the normal startup cadence instead of polling every frame.
    useconds_t delay = minimumGenerationExclusive ? 16000 : 100000;
    while (clock_gettime_nsec_np(CLOCK_MONOTONIC) < deadline) {
        if (MacWSTryReapLaunch(pid, exitOut)) return NO;

        MacWSLaunchPresentation current =
            ReadLaunchPresentation(pid, requiredFlags, minimumGenerationExclusive);
        if (current.scene) return YES;
        if (workspacePanel && requiredFlags == MacWSStreamWindowVisible &&
            current.workspacePanel) {
            *workspacePanel = YES;
            return YES;
        }
        // The initial-window race gives us only 50 ms before checking the
        // AppInput endpoint. Include time spent reading the metrics file.
        uint64_t now = clock_gettime_nsec_np(CLOCK_MONOTONIC);
        if (now >= deadline) break;
        uint64_t remaining = (deadline - now) / NSEC_PER_USEC;
        if (!remaining) break;
        usleep((useconds_t)MIN(remaining, delay));
        delay = MIN(delay * 2, 100000u);
    }
    return NO;
}

static BOOL WaitForWindowMetricsFlags(pid_t pid, NSTimeInterval timeout,
                                      uint32_t requiredFlags,
                                      MacWSLaunchExit *exitOut) {
    return WaitForWindowMetricsFlagsAfterGeneration(
        pid, timeout, requiredFlags, 0, exitOut, NULL);
}

static BOOL WaitForWindowMetrics(pid_t pid, NSTimeInterval timeout,
                                 MacWSLaunchExit *exitOut) {
    return WaitForWindowMetricsFlags(pid, timeout,
                                     MacWSStreamWindowVisible,
                                     exitOut);
}

// launchd reaps macwshostd itself, but a successfully launched macOS app is
// our direct child.  WaitForWindowMetrics owns waitpid only until the first
// real window is published; after that there was previously no waiter at all.
// Runtime witness on 2026-08-01: killed Terminal PID 6471 remained
// `Z <defunct>` with macwshostd as PPID, so later launch/reuse transactions
// accumulated stale process state.  Install one blocking waiter only after
// the initial-window transaction has finished, avoiding a race with its
// WNOHANG exit witness while guaranteeing every long-lived app is reaped.
static void BeginApplicationChildReaper(pid_t pid, NSString *identifier) {
    if (pid <= 1) return;
    MacWSApplicationSession *owner = [gApplicationSessions sessionForPID:pid];
    NSString *identifierCopy = [identifier copy] ?: @"app";
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        int status = 0;
        pid_t waited = 0;
        do {
            waited = waitpid(pid, &status, 0);
        } while (waited < 0 && errno == EINTR);
        if (waited == pid) {
            NSString *result = WIFEXITED(status)
                ? [NSString stringWithFormat:@"exit-%d", WEXITSTATUS(status)]
                : (WIFSIGNALED(status)
                    ? [NSString stringWithFormat:@"signal-%d", WTERMSIG(status)]
                    : [NSString stringWithFormat:@"status-%d", status]);
            HostLog(@"launch-app reaped id=%@ pid=%d result=%@",
                    identifierCopy, pid, result);
            dispatch_async(gControlQueue, ^{
                // A delayed callback may arrive after PID reuse or a restart.
                if (!owner || [gApplicationSessions sessionForPID:pid] != owner) return;
                ApplicationSessionObservedExit(
                    pid, identifierCopy,
                    [@"waitpid:" stringByAppendingString:result]);
            });
        } else if (errno != ECHILD) {
            HostLog(@"launch-app reap-failed id=%@ pid=%d errno=%d (%s)",
                    identifierCopy, pid, errno, strerror(errno));
        }
    });
}

static BOOL WaitForLaunchEndpoint(pid_t pid, NSTimeInterval timeout,
                                  MacWSLaunchExit *launch) {
    if (pid <= 1) return NO;
    char path[PATH_MAX] = {0};
    int length = snprintf(path, sizeof(path),
        "/var/mnt/rootfs/private/tmp/macws_app_input.%d.sock", pid);
    if (length <= 0 || (size_t)length >= sizeof(path)) return NO;
    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:timeout];
    while (deadline.timeIntervalSinceNow > 0) {
        if (launch && launch->child == pid) {
            if (MacWSTryReapLaunch(pid, launch)) return NO;
        } else if (kill(pid, 0) != 0 && errno == ESRCH) return NO;
        if (MacWSAppSocketReady(pid, path)) return YES;
        NSTimeInterval left = deadline.timeIntervalSinceNow;
        if (left > 0) usleep((useconds_t)(MIN(left, 0.05) * 1000000));
    }
    return NO;
}

static BOOL WaitForAppInputEndpoint(pid_t pid, NSTimeInterval timeout) {
    return WaitForLaunchEndpoint(pid, timeout, NULL);
}

// Race the first window against application readiness without a fixed grace
// period. User-library launches also need a main-queue publication (below).
// Runtime-confirmed 2026-09-12: Excel 21855, PowerPoint 23558 and Sublime
// 23729 waited ~3.05 s before application-reopen was sent. No visible metrics
// or protocol checks are relaxed by this admission policy.
static BOOL WaitForInitialApplicationWindow(pid_t pid, NSTimeInterval timeout,
                                            MacWSLaunchExit *exitOut, BOOL *workspacePanel);

static BOOL SendAppInputRecord(pid_t pid, MacWSInputRecord *record,
                               int *errorOut) {
    if (pid <= 1 || !record) {
        if (errorOut) *errorOut = EINVAL;
        return NO;
    }
    int socketFD = socket(AF_UNIX, SOCK_DGRAM, 0);
    if (socketFD < 0) {
        if (errorOut) *errorOut = errno;
        return NO;
    }
    struct sockaddr_un address = {0};
    address.sun_family = AF_UNIX;
    int length = snprintf(address.sun_path, sizeof(address.sun_path),
        "/var/mnt/rootfs/private/tmp/macws_app_input.%d.sock", pid);
    if (length <= 0 || (size_t)length >= sizeof(address.sun_path)) {
        close(socketFD);
        if (errorOut) *errorOut = ENAMETOOLONG;
        return NO;
    }
    record->targetPID = pid;
    record->version = MacWSInputWireVersionForKind(record->kind);
    ssize_t sent = sendto(socketFD, record, sizeof(*record), 0,
        (const struct sockaddr *)&address, sizeof(address));
    int savedError = sent < 0 ? errno :
        (sent == (ssize_t)sizeof(*record) ? 0 : EMSGSIZE);
    close(socketFD);
    if (errorOut) *errorOut = savedError;
    return savedError == 0;
}

// Finder launched as a chroot executable reaches NSApplication's ordinary
// event loop but does not create a browser window by itself. Runtime evidence
// on 2026-08-01: PID 1400 kept a valid zero-entry metrics sidecar for 30 s,
// while its AppInputBridge endpoint was live and the process stayed healthy.
// Ask that exact AppKit process to resolve and perform its standard enabled
// Command-N menu target/action, then require a visible-window metrics witness.
// This is the missing launch action, not a synthetic window or uptime check.
static BOOL RequestFinderBrowserWindow(pid_t pid, NSTimeInterval timeout,
                                       MacWSLaunchExit *launch) {
    if (!WaitForLaunchEndpoint(pid, MIN(timeout, 5.0), launch)) {
        HostLog(@"finder-bootstrap pid=%d result=no-appinput-endpoint", pid);
        return NO;
    }
    static _Atomic uint32_t sampleSequence = 0;
    MacWSInputRecord record = {
        .magic = MACWS_INPUT_MAGIC,
        .version = MACWS_INPUT_VERSION,
        .kind = MacWSInputKindCreateInitialWindow,
        .x = 0.0f,
        .y = 0.0f,
        .frameWidth = 1,
        .frameHeight = 1,
        .targetPID = pid,
        .source = MacWSInputSourceUnknown,
        .sampleSequence = atomic_fetch_add(&sampleSequence, 1) + 1,
    };
    int sendError = 0;
    BOOL sent = SendAppInputRecord(pid, &record, &sendError);
    HostLog(@"finder-bootstrap pid=%d action=appkit-command-n sent=%@ "
            "errno=%d", pid, sent ? @"YES" : @"NO", sendError);
    if (!sent) return NO;
    BOOL ready = WaitForWindowMetrics(pid, timeout, launch);
    HostLog(@"finder-bootstrap pid=%d result=%@ exit-status=%d", pid,
            ready ? @"window-ready" : @"no-visible-window", launch ? launch->status : -1);
    return ready;
}

// Apps launched by launchdchrootexec have a valid AppKit event loop,
// HIServices process record and real NSWindows, but launchservicesd cannot
// create their AppleEvent endpoint (runtime: both PID and ProcessSerialNumber
// kAEReopenApplication sends return procNotFound/-600).  System Settings is a
// concrete witness: its SwiftUI delegate creates an ordered-out settings scene
// at (239,87,715x625), then waits for the ordinary reopen lifecycle before
// ordering it on screen. Deliver that exact public NSApplicationDelegate
// lifecycle inside the owning process and require a visible metrics entry.
static BOOL ReopenForPresentation(pid_t pid, NSTimeInterval timeout,
                                  BOOL *workspacePanel, MacWSLaunchExit *exitOut) {
    if (!WaitForLaunchEndpoint(pid, MIN(timeout, 5.0), exitOut)) {
        HostLog(@"application-reopen pid=%d result=no-appinput-endpoint", pid);
        return NO;
    }
    uint64_t previousGeneration = ReadWindowMetricsGeneration(pid);
    static _Atomic uint32_t sampleSequence = 0;
    MacWSInputRecord record = {
        .magic = MACWS_INPUT_MAGIC,
        .version = MACWS_INPUT_VERSION,
        .kind = MacWSInputKindReopenApplication,
        .frameWidth = 1,
        .frameHeight = 1,
        .targetPID = pid,
        .source = MacWSInputSourceUnknown,
        .sampleSequence = atomic_fetch_add(&sampleSequence, 1) + 1,
    };
    int sendError = 0;
    BOOL sent = SendAppInputRecord(pid, &record, &sendError);
    HostLog(@"application-reopen pid=%d sent=%@ errno=%d",
            pid, sent ? @"YES" : @"NO", sendError);
    if (!sent) return NO;
    BOOL ready = WaitForWindowMetricsFlagsAfterGeneration(
        pid, timeout, MacWSStreamWindowVisible, previousGeneration,
        exitOut, workspacePanel);
    HostLog(@"application-reopen pid=%d result=%@ previous-generation=%llu "
            "current-generation=%llu exit-status=%d", pid,
            ready ? @"window-ready" : @"no-visible-window",
            (unsigned long long)previousGeneration,
            (unsigned long long)ReadWindowMetricsGeneration(pid), exitOut ? exitOut->status : -1);
    return ready;
}

static BOOL RequestApplicationReopen(pid_t pid, NSTimeInterval timeout) {
    return ReopenForPresentation(pid, timeout, NULL, NULL);
}

static BOOL WaitForInitialApplicationWindow(pid_t pid, NSTimeInterval timeout,
                                            MacWSLaunchExit *exitOut, BOOL *workspacePanel) {
    CFAbsoluteTime deadline = CFAbsoluteTimeGetCurrent() + timeout;
    char endpoint[PATH_MAX];
    snprintf(endpoint, sizeof(endpoint),
        "/var/mnt/rootfs/private/tmp/macws_app_input.%d.sock", pid);
    while (CFAbsoluteTimeGetCurrent() < deadline) {
        // The constructor binds the socket before the main queue has entered
        // AppKit. PID 25404 received reopen at generation 0 and never produced
        // a window in the first transaction. Wait for one valid AppKit snapshot
        // from a new user-library child, even if it is empty. Sample *before*
        // the window check so an already visible first window wins the race.
        BOOL waitForAppKit = workspacePanel && exitOut && exitOut->child == pid;
        BOOL canReopen = !waitForAppKit || ReadWindowMetricsGeneration(pid) != 0;
        NSTimeInterval remaining = deadline - CFAbsoluteTimeGetCurrent();
        if (WaitForWindowMetricsFlagsAfterGeneration(pid, MIN(remaining, 0.05),
                MacWSStreamWindowVisible, 0, exitOut, workspacePanel))
            return YES;
        if (exitOut && exitOut->status >= 0) return NO;
        if (canReopen && MacWSAppSocketReady(pid, endpoint)) {
            remaining = deadline - CFAbsoluteTimeGetCurrent();
            if (remaining <= 0) return NO;
            HostLog(@"launch-app lifecycle-ready pid=%d route=%s", pid,
                    waitForAppKit ? "appkit-ready-reopen" : "endpoint-driven-reopen");
            return ReopenForPresentation(pid, remaining, workspacePanel, exitOut);
        }
    }
    return NO;
}

// Return a live, real Ventura Settings UI extension. System Settings persists
// the selected pane, so Appearance is not a valid universal readiness proxy:
// after reopening on Displays, Bluetooth, etc. the shell is healthy while the
// Appearance executable is correctly absent. Match the exact stock extension
// point in the appex's Info.plist as well as its strict on-disk executable
// path; an unrelated ExtensionKit child cannot satisfy this witness.
static pid_t FindRunningSettingsExtension(NSString **executableOut) {
    typedef int (*MacWSProcListPIDs)(uint32_t, uint32_t, void *, int);
    static MacWSProcListPIDs procListPIDs;
    static dispatch_once_t procOnce;
    dispatch_once(&procOnce, ^{
        procListPIDs = (MacWSProcListPIDs)dlsym(
            RTLD_DEFAULT, "proc_listpids");
    });
    if (!procListPIDs) return 0;

    int capacity = procListPIDs(1 /* PROC_ALL_PIDS */, 0, NULL, 0);
    if (capacity <= 0) return 0;
    pid_t *pids = calloc(1, (size_t)capacity);
    if (!pids) return 0;
    int bytes = procListPIDs(1, 0, pids, capacity);
    int count = bytes > 0 ? bytes / (int)sizeof(pid_t) : 0;
    pid_t found = 0;
    for (int index = 0; index < count; index++) {
        pid_t pid = pids[index];
        if (pid <= 1 || pid == getpid()) continue;
        NSString *rootPath = RootExecutablePathForPID(pid);
        const char *path = rootPath.UTF8String;
        if (!MacWSIsStockSettingsExecutable(path)) continue;
        NSString *contents = rootPath.stringByDeletingLastPathComponent.stringByDeletingLastPathComponent;
        NSString *host = [@(kRootFS) stringByAppendingString:contents];
        int fd = open(host.fileSystemRepresentation, O_RDONLY | O_CLOEXEC | O_DIRECTORY | O_NOFOLLOW);
        NSDictionary *info = fd < 0 ? nil : MacWSReadAppManifest(fd);
        if (fd >= 0) close(fd);
        if (!MacWSExtensionIdentifier(info, @MACWS_SETTINGS_POINT).length) continue;
        NSString *declared = MacWSBundleExecutableName(info);
        if (info[@"CFBundleExecutable"] && ![declared isEqual:rootPath.lastPathComponent]) continue;
        if (kill(pid, 0) != 0 && errno != EPERM) continue;
        found = pid;
        if (executableOut) *executableOut = rootPath;
        break;
    }
    free(pids);
    return found;
}

// The foreground pane can still be blank while a background pane runs.
// This is a prerequisite only. Never advertise it as rendered content or
// use a failed service check to discard a shell with a live window.
static BOOL CheckSettingsExtensionProcess(pid_t owner, NSTimeInterval timeout,
                                          NSString **message) {
    NSProcessInfo *clock = NSProcessInfo.processInfo;
    NSTimeInterval deadline = clock.systemUptime + timeout;
    do {
        NSString *executable = nil;
        pid_t extensionPID = FindRunningSettingsExtension(&executable);
        if (extensionPID > 1) {
            HostLog(@"system-settings extension owner=%d result=process-observed "
                    "pid=%d executable=%@ content=unverified", owner, extensionPID, executable);
            return YES;
        }
        usleep(100000);
    } while (clock.systemUptime < deadline);
    HostLog(@"system-settings extension owner=%d result=missing-process", owner);
    *message = @"系统设置已创建窗口，但未检测到设置面板进程。请稍后重试。";
    return NO;
}

static off_t FileSizeAtPath(const char *path) {
    struct stat st = {0};
    return stat(path, &st) == 0 && st.st_size > 0 ? st.st_size : 0;
}

// Associate Electron's own renderer-health diagnostics with one launch.  The
// production log is append-only, so a byte boundary avoids both stale alerts
// from a prior PID and assumptions about wall-clock/time-zone formatting.
static void WriteVSCodeHealthMarker(pid_t pid, off_t logOffset) {
    char value[96];
    int length = snprintf(value, sizeof(value), "%d %lld\n", pid,
                          (long long)MAX(logOffset, (off_t)0));
    int fd = open(kVSCodeHealthMarker,
                  O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    if (fd < 0) return;
    (void)write(fd, value, (size_t)length);
    close(fd);
}

static BOOL ReadVSCodeHealthMarker(pid_t *pidOut, off_t *logOffsetOut) {
    char value[96] = {0};
    int fd = open(kVSCodeHealthMarker, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return NO;
    ssize_t count = read(fd, value, sizeof(value) - 1);
    close(fd);
    int pid = 0;
    long long offset = 0;
    if (count <= 0 || sscanf(value, "%d %lld", &pid, &offset) != 2 ||
        pid <= 1 || offset < 0)
        return NO;
    if (pidOut) *pidOut = (pid_t)pid;
    if (logOffsetOut) *logOffsetOut = (off_t)offset;
    return YES;
}

static BOOL VSCodeLogContainsNeedleAfter(off_t startOffset,
                                         const char *needle) {
    if (!needle || !*needle) return NO;
    const NSUInteger needleLength = strlen(needle);
    const NSUInteger overlap = needleLength > 0 ? needleLength - 1 : 0;
    int fd = open(kVSCodeLog, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return NO;
    struct stat st = {0};
    if (fstat(fd, &st) != 0 || startOffset < 0 || startOffset > st.st_size) {
        close(fd);
        return NO;
    }
    if (lseek(fd, startOffset, SEEK_SET) < 0) {
        close(fd);
        return NO;
    }
    NSData *needleData = [NSData dataWithBytes:needle length:needleLength];
    NSMutableData *window = [NSMutableData data];
    uint8_t buffer[32768];
    for (;;) {
        ssize_t count = read(fd, buffer, sizeof(buffer));
        if (count > 0) {
            [window appendBytes:buffer length:(NSUInteger)count];
            if ([window rangeOfData:needleData options:0
                              range:NSMakeRange(0, window.length)].location !=
                    NSNotFound) {
                close(fd);
                return YES;
            }
            if (window.length > overlap) {
                NSData *tail = [window subdataWithRange:
                    NSMakeRange(window.length - overlap, overlap)];
                [window setData:tail];
            }
        } else if (count < 0 && errno == EINTR) {
            continue;
        } else {
            break;
        }
    }
    close(fd);
    return NO;
}

static BOOL VSCodeLogContainsUnresponsiveAfter(off_t startOffset) {
    return VSCodeLogContainsNeedleAfter(
        startOffset, "CodeWindow: detected unresponsive");
}

static BOOL VSCodeLogContainsCommandBufferFailureAfter(off_t startOffset) {
    return VSCodeLogContainsNeedleAfter(
        startOffset, "Completed MTLCommandBuffer failed, and error is "
                     "Internal Error");
}

// Observe the target's exit without mutating Dock. Runtime log
// 1788447667.111..1788447668.038 proves the old "refresh" implementation sent
// SIGTERM to healthy Dock PID 72537 after VS Code PID 65948 had already exited,
// then waited for Dock PID 54080. That compatibility repair was the reported
// Dock restart; process exit is not authority to tear down Dock's menus,
// Spaces, or unrelated application state. The still-missing LaunchServices
// termination notification remains a separately labelled compatibility gap.
static BOOL RefreshDockAfterProcessExit(pid_t targetPID, NSString **message) {
    if (targetPID <= 1) {
        *message = @"缺少有效的应用进程标识，Dock 未改动";
        return NO;
    }
    NSDate *exitDeadline = [NSDate dateWithTimeIntervalSinceNow:0.65];
    while (exitDeadline.timeIntervalSinceNow > 0) {
        errno = 0;
        if (kill(targetPID, 0) != 0 && errno == ESRCH) break;
        usleep(50000);
    }
    errno = 0;
    if (kill(targetPID, 0) == 0 || errno != ESRCH) {
        HostLog(@"dock-refresh skipped target=%d reason=still-running",
                targetPID);
        *message = [NSString stringWithFormat:
            @"应用 PID %d 仍在运行，未重建 Dock 状态", targetPID];
        return YES;
    }

    HostLog(@"dock-refresh target=%d result=preserved "
            "compatibility-gap=launchservices-termination-notification",
            targetPID);
    *message = @"应用已退出；Dock 保持运行";
    return YES;
}

static BOOL QueryScreenLocked(BOOL *knownOut) {
    typedef mach_port_t (*MacWSSpringBoardPort)(void);
    // SpringBoardServices declares both output slots as Objective-C BOOL.
    // Keep the dynamically-resolved ABI exact instead of relying on C bool
    // happening to share its current one-byte representation.
    typedef void (*MacWSScreenLockStatus)(mach_port_t, BOOL *, BOOL *);
    static MacWSSpringBoardPort serverPort;
    static MacWSScreenLockStatus lockStatus;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        void *springboard = dlopen(
            "/System/Library/PrivateFrameworks/"
            "SpringBoardServices.framework/SpringBoardServices",
            RTLD_NOW | RTLD_LOCAL);
        if (!springboard) return;
        serverPort = (MacWSSpringBoardPort)dlsym(
            springboard, "SBSSpringBoardServerPort");
        lockStatus = (MacWSScreenLockStatus)dlsym(
            springboard, "SBGetScreenLockStatus");
    });
    if (!serverPort || !lockStatus) {
        if (knownOut) *knownOut = NO;
        return NO;
    }
    BOOL locked = NO;
    BOOL passcodeEnabled = NO;
    mach_port_t port = serverPort();
    if (port == MACH_PORT_NULL) {
        if (knownOut) *knownOut = NO;
        return NO;
    }
    lockStatus(port, &locked, &passcodeEnabled);
    if (knownOut) *knownOut = YES;
    return locked;
}

static void SetWorkspaceSleepMarker(BOOL sleeping) {
    if (!sleeping) {
        if (unlink(MACWS_WORKSPACE_SLEEP_MARKER_HOST) != 0 && errno != ENOENT)
            HostLog(@"workspace-power marker-remove errno=%d", errno);
        return;
    }
    int descriptor = open(MACWS_WORKSPACE_SLEEP_MARKER_HOST,
                          O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC |
                              O_NOFOLLOW,
                          0644);
    if (descriptor < 0) {
        HostLog(@"workspace-power marker-create errno=%d", errno);
        return;
    }
    const char state[] = "sleeping\n";
    ssize_t written = write(descriptor, state, sizeof(state) - 1);
    int writeError = errno;
    close(descriptor);
    if (written != (ssize_t)(sizeof(state) - 1)) {
        HostLog(@"workspace-power marker-write errno=%d", writeError);
        (void)unlink(MACWS_WORKSPACE_SLEEP_MARKER_HOST);
    }
}

static void SignalWorkspaceDisplayWake(void) {
    int descriptor = socket(AF_UNIX, SOCK_DGRAM, 0);
    if (descriptor < 0) return;
    struct sockaddr_un address = {0};
    address.sun_family = AF_UNIX;
    address.sun_len = sizeof(address);
    strlcpy(address.sun_path,
            "/var/mnt/rootfs" MACWS_INTERACTION_WAKE_SOCKET_PATH,
            sizeof(address.sun_path));
    const uint8_t token = 1;
    (void)sendto(descriptor, &token, sizeof(token), MSG_DONTWAIT,
                 (const struct sockaddr *)&address, sizeof(address));
    close(descriptor);
}

static void AddWorkspaceProcessAndDescendants(
        NSMutableDictionary<NSNumber *, NSDictionary *> *processes,
        pid_t rootPID, NSString *source) {
    if (rootPID <= 1 || rootPID == getpid()) return;
    typedef int (*MacWSProcListChildPIDs)(pid_t, void *, int);
    static MacWSProcListChildPIDs listChildren;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        listChildren = (MacWSProcListChildPIDs)dlsym(
            RTLD_DEFAULT, "proc_listchildpids");
    });

    NSMutableArray<NSNumber *> *pending =
        [NSMutableArray arrayWithObject:@(rootPID)];
    for (NSUInteger cursor = 0; cursor < pending.count && cursor < 2048;
         cursor++) {
        pid_t pid = (pid_t)pending[cursor].intValue;
        NSNumber *key = @(pid);
        if (processes[key] || pid <= 1 || pid == getpid()) continue;
        NSString *path = RootExecutablePathForPID(pid);
        if (!path.length) continue;
        errno = 0;
        if (kill(pid, 0) != 0 && errno == ESRCH) continue;
        processes[key] = @{
            @"pid": key,
            @"path": path,
            @"source": source ?: @"workspace",
        };
        if (!listChildren) continue;
        pid_t children[512] = {0};
        int childCount = listChildren(pid, children, sizeof(children));
        if (childCount <= 0) continue;
        childCount = MIN(childCount,
                         (int)(sizeof(children) / sizeof(children[0])));
        for (int index = 0; index < childCount; index++) {
            if (children[index] > 1)
                [pending addObject:@(children[index])];
        }
    }
}

static NSArray<NSDictionary *> *CollectWorkspaceApplicationProcesses(void) {
    NSMutableDictionary<NSNumber *, NSDictionary *> *processes =
        [NSMutableDictionary dictionary];

    // These jobs are the visible Aqua applications, not the chroot's service
    // plane. WindowServer sleeps at its display-completion boundary; the
    // service daemons remain available so hostd can always wake the session.
    static NSSet<NSString *> *applicationLabels;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        applicationLabels = [NSSet setWithArray:@[
            @"com.macwsguide.finder-desktop",
            @"com.macwsguide.dock",
            @"com.macwsguide.systemuiserver",
            @"com.macwsguide.controlcenter",
            @"UIKitApplication:com.macwsguide.terminal",
            @"UIKitApplication:com.macwsguide.osxvnc",
            @"UIKitApplication:com.macwsguide.vscode",
            @"UIKitApplication:com.macwsguide.steam",
            @"UIKitApplication:com.macwsguide.geekbench",
            @"UIKitApplication:com.macwsguide.chrome150",
            @"com.macwsguide.systemsettings",
            @"com.macwsguide.glassdemo",
        ]];
    });
    const char *argv[] = {kLaunchctl, "list", NULL};
    NSString *snapshot = CaptureCommand(argv, 128 * 1024);
    for (NSString *line in [snapshot componentsSeparatedByCharactersInSet:
             NSCharacterSet.newlineCharacterSet]) {
        NSArray<NSString *> *columns = [line componentsSeparatedByString:@"\t"];
        if (columns.count < 3) continue;
        pid_t pid = (pid_t)[columns[0] intValue];
        NSString *label = columns[2];
        if (pid <= 1 || ![applicationLabels containsObject:label]) continue;
        AddWorkspaceProcessAndDescendants(processes, pid, label);
    }

    for (MacWSApplicationSession *session in gApplicationSessions.snapshot) {
        if (!session.matchesLiveProcess) continue;
        pid_t pid = session.pid;
        NSString *identifier = session.identifier ?: @"application";
        AddWorkspaceProcessAndDescendants(processes, pid, identifier);
    }

    return [processes.allValues sortedArrayUsingComparator:
        ^NSComparisonResult(NSDictionary *left, NSDictionary *right) {
            NSInteger leftPID = [left[@"pid"] integerValue];
            NSInteger rightPID = [right[@"pid"] integerValue];
            if (leftPID < rightPID) return NSOrderedAscending;
            if (leftPID > rightPID) return NSOrderedDescending;
            return NSOrderedSame;
        }];
}

static void PersistSuspendedWorkspaceProcesses(
        NSArray<NSDictionary *> *processes) {
    if (processes.count == 0) {
        (void)unlink(kWorkspaceSleepState);
        return;
    }
    if (![processes writeToFile:@(kWorkspaceSleepState) atomically:YES])
        HostLog(@"workspace-power state-write failed path=%s",
                kWorkspaceSleepState);
}

static NSArray<NSDictionary *> *LoadSuspendedWorkspaceProcesses(void) {
    NSArray *stored = [NSArray arrayWithContentsOfFile:@(kWorkspaceSleepState)];
    if (![stored isKindOfClass:NSArray.class]) return @[];
    NSMutableArray<NSDictionary *> *validated = [NSMutableArray array];
    for (id item in stored) {
        if (![item isKindOfClass:NSDictionary.class]) continue;
        NSNumber *pid = item[@"pid"];
        NSString *path = item[@"path"];
        if (![pid isKindOfClass:NSNumber.class] ||
            ![path isKindOfClass:NSString.class] ||
            pid.intValue <= 1 || !path.length) continue;
        [validated addObject:item];
    }
    return validated;
}

static void ResumeWorkspaceApplications(void) {
    NSArray<NSDictionary *> *processes = gSuspendedWorkspaceProcesses;
    if (processes.count == 0)
        processes = LoadSuspendedWorkspaceProcesses();
    NSUInteger resumed = 0;
    for (NSDictionary *entry in processes.reverseObjectEnumerator) {
        pid_t pid = (pid_t)[entry[@"pid"] intValue];
        NSString *expectedPath = entry[@"path"];
        NSString *currentPath = RootExecutablePathForPID(pid);
        if (![currentPath isEqualToString:expectedPath]) {
            HostLog(@"workspace-power resume-skip pid=%d expected=%@ actual=%@",
                    pid, expectedPath, currentPath ?: @"<absent>");
            continue;
        }
        if (kill(pid, SIGCONT) == 0) resumed++;
    }
    gSuspendedWorkspaceProcesses = nil;
    (void)unlink(kWorkspaceSleepState);
    HostLog(@"workspace-power applications-resumed count=%lu",
            (unsigned long)resumed);
}

static void ApplyWorkspacePowerState(BOOL sleeping, NSString *witness) {
    BOOL staleSleepState = !sleeping &&
        (access(MACWS_WORKSPACE_SLEEP_MARKER_HOST, F_OK) == 0 ||
         access(kWorkspaceSleepState, F_OK) == 0);
    if (atomic_load(&gWorkspaceSleeping) == sleeping && !staleSleepState)
        return;
    gWorkspaceSleeping = sleeping;
    uint64_t generation = ++gWorkspacePowerGeneration;
    if (sleeping) {
        SetWorkspaceSleepMarker(YES);
        notify_post(MACWS_WORKSPACE_WILL_SLEEP_NOTIFY);
        HostLog(@"workspace-power transition=sleep generation=%llu witness=%@",
                (unsigned long long)generation, witness);
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 250 * NSEC_PER_MSEC),
                       gControlQueue, ^{
            if (!gWorkspaceSleeping ||
                generation != gWorkspacePowerGeneration) return;
            NSArray<NSDictionary *> *processes =
                CollectWorkspaceApplicationProcesses();
            NSMutableArray<NSDictionary *> *suspended =
                [NSMutableArray arrayWithCapacity:processes.count];
            for (NSDictionary *entry in processes) {
                pid_t pid = (pid_t)[entry[@"pid"] intValue];
                NSString *expectedPath = entry[@"path"];
                NSString *currentPath = RootExecutablePathForPID(pid);
                // Collection walks a live process tree. Revalidate the exact
                // executable immediately before the signal so an exited PID
                // cannot be recycled into an unrelated native process during
                // the short notification grace interval.
                if (![currentPath isEqualToString:expectedPath]) {
                    HostLog(@"workspace-power suspend-skip pid=%d expected=%@ actual=%@",
                            pid, expectedPath,
                            currentPath ?: @"<absent>");
                    continue;
                }
                if (kill(pid, SIGSTOP) == 0) [suspended addObject:entry];
            }
            gSuspendedWorkspaceProcesses = suspended.copy;
            PersistSuspendedWorkspaceProcesses(gSuspendedWorkspaceProcesses);
            HostLog(@"workspace-power applications-suspended count=%lu",
                    (unsigned long)gSuspendedWorkspaceProcesses.count);
        });
        return;
    }

    SetWorkspaceSleepMarker(NO);
    SignalWorkspaceDisplayWake();
    ResumeWorkspaceApplications();
    notify_post(MACWS_WORKSPACE_DID_WAKE_NOTIFY);
    HostLog(@"workspace-power transition=wake generation=%llu witness=%@",
            (unsigned long long)generation, witness);
}

static void EvaluateWorkspacePowerState(NSString *witness) {
    BOOL known = NO;
    BOOL locked = QueryScreenLocked(&known);
    if (!known) {
        HostLog(@"workspace-power state=unknown witness=%@", witness);
        return;
    }
    ApplyWorkspacePowerState(locked, witness);
}

static void StartWorkspacePowerCoordinator(void) {
    uint32_t lockResult = notify_register_dispatch(
        "com.apple.springboard.lockstate", &gLockStateToken, gControlQueue,
        ^(int token) {
            (void)token;
            EvaluateWorkspacePowerState(@"springboard-lockstate");
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW,
                                         250 * NSEC_PER_MSEC),
                           gControlQueue, ^{
                EvaluateWorkspacePowerState(@"springboard-lockstate-settled");
            });
        });
    uint32_t blankResult = notify_register_dispatch(
        "com.apple.springboard.hasBlankedScreen", &gScreenBlankToken,
        gControlQueue, ^(int token) {
            (void)token;
            EvaluateWorkspacePowerState(@"springboard-screen-blank");
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW,
                                         250 * NSEC_PER_MSEC),
                           gControlQueue, ^{
                EvaluateWorkspacePowerState(@"springboard-screen-blank-settled");
            });
        });
    HostLog(@"workspace-power coordinator-ready lock-notify=%u blank-notify=%u",
            lockResult, blankResult);
    dispatch_async(gControlQueue, ^{
        EvaluateWorkspacePowerState(@"hostd-startup");
    });
}

// Steam is one user-visible application session split across processes:
// steam_osx owns the launchd job and lifetime, while its direct, argument-free
// Steam Helper child owns the AppKit window and AppInputBridge endpoint.  Do
// not scan by process name: CEF renderer/GPU helpers have the same executable,
// and a helper left by a different Steam generation must not satisfy launch.
static pid_t FindSteamUIProcess(pid_t steamPID, BOOL requireScene) {
    if (steamPID <= 1) return 0;
    typedef int (*MacWSProcListChildPIDs)(pid_t, void *, int);
    static MacWSProcListChildPIDs procListChildPIDs;
    static dispatch_once_t procOnce;
    dispatch_once(&procOnce, ^{
        procListChildPIDs = (MacWSProcListChildPIDs)dlsym(
            RTLD_DEFAULT, "proc_listchildpids");
    });
    if (!procListChildPIDs) return 0;

    pid_t children[512] = {0};
    // Runtime-confirmed on iPadOS 16.3 on 2026-08-22: for Steam PID 22860,
    // proc_listchildpids returned 36 PID entries (not a byte count), including
    // direct UI owner 23268.  A fixed, bounded buffer avoids the API's NULL
    // sizing result, which describes global capacity rather than this parent.
    int count = procListChildPIDs(
        steamPID, children, (int)sizeof(children));
    if (count <= 0) return 0;
    count = MIN(count, (int)(sizeof(children) / sizeof(children[0])));
    for (int index = 0; index < count; index++) {
        pid_t child = children[index];
        if (child <= 1) continue;
        NSString *path = RootExecutablePathForPID(child);
        if (![path isEqualToString:@(kSteamUIExecutable)]) continue;
        errno = 0;
        if (kill(child, 0) != 0 && errno == ESRCH) continue;
        if (requireScene) {
            if (WaitForWindowMetrics(child, 0.11, NULL)) return child;
        } else if (ReadLaunchPresentation(child, MacWSStreamWindowVisible, 0).preserveOwner) {
            // A helper with a dialog may need input in the full desktop even
            // though it cannot satisfy a standalone Scene request.
            return child;
        }
    }
    return 0;
}

static pid_t WaitForSteamUIProcess(pid_t steamPID, NSTimeInterval timeout) {
    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:timeout];
    while (deadline.timeIntervalSinceNow > 0) {
        pid_t owner = FindSteamUIProcess(steamPID, YES);
        if (owner > 1) return owner;
        errno = 0;
        if (kill(steamPID, 0) != 0 && errno == ESRCH) return 0;
        usleep(100000);
    }
    return 0;
}

// Routes are derived from the canonical guest executable only. A newly
// imported bundle with the same name must retain its own user identity.
static const char *ShortcutForGuestExecutable(NSString *rootPath) {
    if ([rootPath isEqualToString:@MACWS_HOI4_EXECUTABLE]) return MACWS_CONTROL_APP_HOI4;
    if ([rootPath isEqualToString:@(kVSCodeExecutable)] ||
        [rootPath isEqualToString:@(kVSCodeBundleExecutable)]) return "vscode";
    if ([rootPath isEqualToString:@(kSteamOuterExecutable)] ||
        [rootPath isEqualToString:@(kSteamLiveExecutable)]) return "steam";
    if ([rootPath isEqualToString:@(kWeatherExecutable)]) return "weather";
    if ([rootPath isEqualToString:@(kAsphaltExecutable)]) return "asphalt";
    for (NSUInteger index = 0;
         index < sizeof(kAllowedApps) / sizeof(kAllowedApps[0]); index++) {
        if ([rootPath isEqualToString:@(kAllowedApps[index].rootPath)])
            return kAllowedApps[index].identifier;
    }
    return NULL;
}

static NSString *ApplicationSessionIdentifierForPath(NSString *rootPath) {
    if (!rootPath.length) return @"app";
    const char *shortcut = ShortcutForGuestExecutable(rootPath);
    if (shortcut) return @(shortcut);
    if ([rootPath isEqualToString:@MACWS_CS2_EXECUTABLE]) return @MACWS_CONTROL_APP_CS2;
    return rootPath.lastPathComponent.length
        ? rootPath.lastPathComponent : @"app";
}

// Track the concrete process that owns one user-visible application session.
// Identity includes the exact path, PID, process birth time and UID. A Dock
// label, p_comm string or a stale LaunchServices record is never accepted as
// proof that the session is reusable.
static void TrackApplicationSession(NSString *identifier,
                                    NSString *rootPath, pid_t pid) {
    if (pid <= 1 || !rootPath.length || !gApplicationSessions) return;
    NSString *resolvedIdentifier = identifier.length
        ? identifier : ApplicationSessionIdentifierForPath(rootPath);
    [gApplicationSessions trackIdentifier:resolvedIdentifier executable:rootPath pid:pid];
    if ([resolvedIdentifier isEqualToString:@"steam"] ||
        [resolvedIdentifier isEqualToString:@"stray"] ||
        [rootPath isEqualToString:@(kStrayExecutable)]) {
        // A newly tracked owner starts one bounded discovery cycle so the
        // exact overlay/game PIDs can subsequently be followed without a
        // process-table scan on every supervisor tick.
        gNextSteamProcessDiscovery = 0;
    }
}

static void ApplicationSessionObservedExit(pid_t pid, NSString *identifier,
                                           NSString *witness) {
    if (pid <= 1) return;
    NSString *retired = [gApplicationSessions removePID:pid];
    BOOL removed = retired != nil;
    NSString *resolvedIdentifier = identifier.length ? identifier : (retired ?: @"app");
    os_unfair_lock_lock(&gStateLock);
    if (gActiveAppPID == pid) {
        gActiveAppPID = 0;
        gActiveAppID = @"";
        removed = YES;
    }
    os_unfair_lock_unlock(&gStateLock);
    if (!removed) return;
    HostLog(@"app-session exit id=%@ pid=%d witness=%@",
            resolvedIdentifier, pid, witness ?: @"process-absent");
}

static BOOL ApplicationSessionPIDMatchesPath(pid_t pid, NSString *rootPath,
                                             NSString *identifier) {
    errno = 0;
    if (kill(pid, 0) != 0 && errno == ESRCH) return NO;
    NSString *actualPath = MacWSApplicationPathForPID(pid);
    if (!actualPath.length) return errno == EPERM;
    if ([identifier isEqualToString:@"steam"])
        return [actualPath isEqualToString:@(kSteamOuterExecutable)] ||
               [actualPath isEqualToString:@(kSteamLiveExecutable)] ||
               SteamPIDMatchesProductionJob(pid, actualPath);
    return [actualPath isEqualToString:rootPath];
}

static BOOL CheckOverlayIdentity(MacWSProcessGeneration overlay) {
    return [RootExecutablePathForPID(overlay.pid) isEqualToString:@(kSteamOverlayExecutable)] &&
        MacWSSameProcess(overlay, MacWSReadProcessGeneration(overlay.pid));
}

static void RetireConfirmedSteamOverlayOrphan(void) {
    CFAbsoluteTime now = CFAbsoluteTimeGetCurrent();
    pid_t steamPID = 0;
    for (MacWSApplicationSession *session in gApplicationSessions.snapshot) {
        NSString *identifier = session.identifier ?: @"";
        NSString *rootPath = session.rootPath ?: @"";
        if ([identifier isEqualToString:@"steam"]) {
            steamPID = session.pid;
            break;
        }
        if ([identifier isEqualToString:@"stray"] ||
            [rootPath isEqualToString:@(kStrayExecutable)])
            gKnownStrayPID = session.pid;
    }

    if (gKnownSteamOverlayPID > 1 &&
        !ApplicationSessionPIDMatchesPath(
            gKnownSteamOverlayPID, @(kSteamOverlayExecutable), @"overlay"))
        gKnownSteamOverlayPID = 0;
    if (gKnownStrayPID > 1 &&
        !ApplicationSessionPIDMatchesPath(
            gKnownStrayPID, @(kStrayExecutable), @"stray"))
        gKnownStrayPID = 0;

    BOOL trackedOwnerPresent = steamPID > 1 || gKnownStrayPID > 1;
    BOOL transitionNeedsDiscovery =
        gSteamOwnerWasPresent && !trackedOwnerPresent;
    BOOL discoveryDue = !gSteamProcessDiscoveryPrimed ||
        transitionNeedsDiscovery ||
        (steamPID > 1 && now >= gNextSteamProcessDiscovery);
    if (discoveryDue) {
        // Periodically refresh while Steam is active and once when its
        // last tracked owner disappears. A surviving Stray still owns the
        // overlay after Steam quits.
        gKnownSteamOverlayPID =
            FindRunningRootExecutable(@(kSteamOverlayExecutable));
        gKnownStrayPID = FindRunningRootExecutable(@(kStrayExecutable));
        gSteamProcessDiscoveryPrimed = YES;
        gNextSteamProcessDiscovery = now + 5.0;
        trackedOwnerPresent = steamPID > 1 || gKnownStrayPID > 1;
    }
    gSteamOwnerWasPresent = trackedOwnerPresent;

    pid_t overlayPID = gKnownSteamOverlayPID;
    pid_t strayPID = gKnownStrayPID;
    if (overlayPID <= 1 || steamPID > 1 || strayPID > 1) {
        gObservedOrphanOverlay = (MacWSProcessGeneration){0};
        gObservedOrphanOverlaySince = 0;
        return;
    }
    MacWSProcessGeneration overlay = MacWSReadProcessGeneration(overlayPID);
    if (!overlay.pid) return;
    if (!MacWSSameProcess(gObservedOrphanOverlay, overlay)) {
        gObservedOrphanOverlay = overlay;
        gObservedOrphanOverlaySince = now;
        HostLog(@"app-session orphan-observed id=steam-overlay pid=%d "
                "owners=absent grace=2s", overlayPID);
        return;
    }
    if (now - gObservedOrphanOverlaySince < 2.0) return;

    // Runtime-confirmed on 2026-08-22: overlay PID 11489 survived both Stray
    // PID 11479 and Steam PID 5656, was reparented to launchd, consumed ~44%%
    // CPU and ignored SIGTERM.  Only the exact installed overlay executable
    // reaches this path, and both of its legitimate owners must remain absent
    // for a complete grace interval before the bounded TERM/KILL transaction.
    // Discover late owners at the end of the grace period. This includes
    // Steam launches from inside the desktop that predate session recovery.
    pid_t lateSteam = FindRunningSteamExecutable();
    if (lateSteam > 1) {
        TrackApplicationSession(@"steam", RootExecutablePathForPID(lateSteam), lateSteam);
        gObservedOrphanOverlay = (MacWSProcessGeneration){0};
        return;
    }
    gKnownStrayPID = FindRunningRootExecutable(@(kStrayExecutable));
    if (gKnownStrayPID > 1 || !CheckOverlayIdentity(overlay)) {
        gObservedOrphanOverlay = (MacWSProcessGeneration){0};
        return;
    }
    HostLog(@"app-session orphan-retire id=steam-overlay pid=%d signal=TERM",
            overlayPID);
    if (kill(overlayPID, SIGTERM) != 0 && errno != ESRCH) return;
    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:0.4];
    while (deadline.timeIntervalSinceNow > 0) {
        errno = 0;
        if (kill(overlayPID, 0) != 0 && errno == ESRCH) break;
        usleep(50000);
    }
    errno = 0;
    if (kill(overlayPID, 0) == 0 && FindRunningSteamExecutable() <= 1 &&
        FindRunningRootExecutable(@(kStrayExecutable)) <= 1 && CheckOverlayIdentity(overlay)) {
        HostLog(@"app-session orphan-retire id=steam-overlay pid=%d "
                "signal=KILL reason=term-timeout", overlayPID);
        (void)kill(overlayPID, SIGKILL);
    }
    gKnownSteamOverlayPID = 0;
    gObservedOrphanOverlay = (MacWSProcessGeneration){0};
    gObservedOrphanOverlaySince = 0;
}

static BOOL CanSeedApplicationSession(NSString *path, uid_t uid) {
    if (![path containsString:@".app/Contents/MacOS/"]) {
        char bundle[NAME_MAX + 1];
        if (uid != 501 || !MacWSUserAppExecutable(path.UTF8String, bundle)) return NO;
        // Compare only the extension without case for the same exclusions.
        // Recovery still checks and records the original executable path.
        path = [NSString stringWithFormat:@"/%@.app/", [@(bundle) stringByDeletingPathExtension]];
    }
    return ![path containsString:@"/Dock.app/"] &&
           ![path containsString:@"/SystemUIServer.app/"] &&
           ![path containsString:@"/ControlCenter.app/"] &&
           ![path containsString:@"/NotificationCenter.app/"] &&
           ![path containsString:@"/loginwindow.app/"] &&
           ![path containsString:@"/CoreLocationAgent.app/"] &&
           ![path containsString:@"/UIKitSystem.app/"] &&
           ![path containsString:@"/Frameworks/"];
}

static void SeedApplicationSessions(void) {
    // Recover sessions that predate a hostd restart from the authoritative
    // per-process window catalogs.  This is what makes quit convergence a
    // service invariant rather than state remembered only by the launch UI.
    NSString *metricsDirectory = @"/var/mnt/rootfs/private/tmp";
    NSArray<NSString *> *entries =
        [NSFileManager.defaultManager contentsOfDirectoryAtPath:metricsDirectory
                                                          error:nil];
    for (NSString *entry in entries) {
        int pid = 0;
        char extra = 0;
        if (sscanf(entry.UTF8String, "macws_window_metrics.%d.bin%c",
                   &pid, &extra) != 1 || pid <= 1) continue;
        MacWSProcessGeneration generation = MacWSReadProcessGeneration(pid);
        if (!generation.pid || !ReadWindowMetricsGeneration(pid)) continue;
        NSString *rootPath = MacWSApplicationPathForPID((pid_t)pid);
        if (!CanSeedApplicationSession(rootPath, generation.uid)) continue;
        // A live AppInput socket and the window catalog must agree before
        // a recovered generic session can participate in workspace stop.
        NSString *identifier = ApplicationSessionIdentifierForPath(rootPath);
        if (!ShortcutForGuestExecutable(rootPath) && MacWSIsLibraryExecutable(rootPath) &&
            ![rootPath isEqualToString:@(kGeekbenchExecutable)]) {
            NSString *socket = [metricsDirectory stringByAppendingFormat:
                @"/macws_app_input.%d.sock", pid];
            struct stat st;
            if (lstat(socket.fileSystemRepresentation, &st) ||
                !S_ISSOCK(st.st_mode) || !MacWSPublishedByProcess(generation, &st)) continue;
            identifier = @"custom-path";
        }
        if (MacWSSameProcess(generation, MacWSReadProcessGeneration(pid)))
            TrackApplicationSession(identifier, rootPath, (pid_t)pid);
    }
    pid_t vscodePID = FindRunningRootExecutable(@(kVSCodeExecutable));
    if (vscodePID > 1)
        TrackApplicationSession(@"vscode", @(kVSCodeExecutable), vscodePID);
    pid_t steamPID = FindRunningSteamExecutable();
    if (steamPID > 1) {
        NSString *steamPath = RootExecutablePathForPID(steamPID);
        TrackApplicationSession(@"steam",
            steamPath.length ? steamPath : @(kSteamLiveExecutable), steamPID);
    }
}

static void StartApplicationSessionSupervisor(void) {
    if (gApplicationSupervisorTimer) return;
    SeedApplicationSessions();
    gApplicationSupervisorTimer = dispatch_source_create(
        DISPATCH_SOURCE_TYPE_TIMER, 0, 0, gControlQueue);
    dispatch_source_set_timer(gApplicationSupervisorTimer,
        dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC), NSEC_PER_SEC,
        100 * NSEC_PER_MSEC);
    dispatch_source_set_event_handler(gApplicationSupervisorTimer, ^{
        for (MacWSApplicationSession *session in gApplicationSessions.snapshot) {
            pid_t pid = session.pid;
            NSString *identifier = session.identifier ?: @"app";
            NSString *rootPath = session.rootPath ?: @"";
            if (session.matchesLiveProcess && ApplicationSessionPIDMatchesPath(
                    pid, rootPath, identifier)) continue;
            ApplicationSessionObservedExit(
                pid, identifier, @"supervisor:path-or-process-absent");
        }
        RetireConfirmedSteamOverlayOrphan();
    });
    dispatch_resume(gApplicationSupervisorTimer);
    HostLog(@"app-session supervisor-ready interval=1s sessions=%lu",
            (unsigned long)gApplicationSessions.count);
}

// An AppKit application can outlive its last NSWindow.  That is the normal
// result after an iPad Scene asks AppInputBridge to performClose:, but such a
// process cannot satisfy a later launch request by merely being "reused".
// Call only after failure to obtain a window. Failure of a service used
// by an existing window is not a reason to retire that window's owner.
static BOOL TerminateWindowlessRootExecutable(pid_t pid, NSString *rootPath,
                                              NSString **message) {
    if (PreservePresentedApplication(pid, message)) return NO;
    MacWSJobMatches job = nil;
    if ([rootPath isEqualToString:@(kSteamOuterExecutable)] ||
        [rootPath isEqualToString:@(kSteamLiveExecutable)]) {
        pid_t ui = FindSteamUIProcess(pid, NO);
        if (ui > 1 && PreservePresentedApplication(ui, message)) return NO;
        job = ^BOOL(pid_t owner, NSString *actual) {
            return SteamPIDMatchesProductionJob(owner, actual);
        };
    }
    return MacWSRetireApplication(pid, rootPath, MacWSRetireWindowless, job, message);
}

// A LaunchServices session can discard its mounted Settings extension records
// while leaving the already-running SwiftUI shell alive.  Once that shell has
// cached an empty PPCenter catalog, reopening its NSWindow cannot populate the
// panes: runtime A/B on 2026-08-12 kept the old shell blank after all 48
// records verified, while retiring that exact executable and launching it
// again immediately created real Appearance/Trackpad/Mouse extension
// processes.  Retire only that identified process, with the same bounded
// cooperative grace used for a windowless application.
static BOOL RetireRootExecutableForCatalogRefresh(pid_t pid,
                                                  NSString *rootPath,
                                                  NSString **message) {
    return pid <= 1 || MacWSRetireApplication(pid, rootPath,
        MacWSRetireCatalogRefresh, nil, message);
}

// Validate the records actually visible to the current LaunchServices
// generation immediately before launching System Settings.  The startup
// marker alone is insufficient: runtime-confirmed on 2026-08-12, the same
// session that had prepared 48/48 panes later returned an
// LSApplicationExtensionRecord with identifier=<nil>, platform=0 and url=nil.
// Re-register through stock LaunchServices only when the exact verifier fails;
// do not manufacture a pane or treat process uptime as content readiness.
static int VerifySystemSettingsCatalog(void) {
    const char *verify[] = {
        kChrootExec, "0", "0", kRootFS, kWorkspaceCtl,
        "verify-launchservices-catalog", NULL,
    };
    return RunCommand(verify, YES);
}

static BOOL EnsureSystemSettingsCatalog(int verifyResult, BOOL *repairedOut,
                                        NSString **message) {
    if (repairedOut) *repairedOut = NO;
    if (verifyResult == 0) {
        HostLog(@"system-settings catalog result=verified action=reuse");
        return YES;
    }

    static const char *const registrationEnvironment[] = {
        "MACWS_CATALOG_REGISTRATION=1",
    };
    char **environment = CopyEnvironmentAdding(
        registrationEnvironment,
        sizeof(registrationEnvironment) /
            sizeof(registrationEnvironment[0]));
    if (!environment) {
        *message = @"无法构造系统设置目录修复环境";
        return NO;
    }
    const char *repairCatalog[] = {
        kChrootExec, "0", "0", kRootFS, kWorkspaceCtl,
        "repair-launchservices-catalog", NULL,
    };
    int repairResult = RunCommandWithEnvironment(
        repairCatalog, environment, YES);
    FreeCopiedEnvironment(environment);
    int repairedVerifyResult = repairResult == 0
        ? VerifySystemSettingsCatalog() : 126;
    HostLog(@"system-settings catalog result=%s initial_verify=%d "
            "repair=%d final_verify=%d",
            repairedVerifyResult == 0 ? "repaired" : "failed",
            verifyResult, repairResult, repairedVerifyResult);
    if (repairedVerifyResult != 0) {
        *message = [NSString stringWithFormat:
            @"系统设置目录修复失败（验证 %d，修复 %d，复验 %d）",
            verifyResult, repairResult, repairedVerifyResult];
        return NO;
    }
    if (repairedOut) *repairedOut = YES;
    return YES;
}

static pid_t RunningBoardSettingsBridgePublisherPID(void) {
    uint64_t state = 0;
    return MacWSSettingsBridgeLiveCapabilities(&state)
        ? (pid_t)MacWSSettingsBridgePublisher(state) : 0;
}

// RunningBoard is a stock iOS daemon and can predate Dopamine's injection
// environment after a fresh boot. Runtime LLDB on pid 48077 proved that its
// image list lacked MacWSCatalystLaunch.dylib; the next Settings request then
// reached launchd with the real macOS Appearance path and failed with
// OSLaunchdErrorDomain/148. Restart exactly that daemon only when the tweak's
// live capability does not identify the current process generation, and
// require the new hook-installed capability before submitting a pane request.
static BOOL EnsureRunningBoardSettingsBridge(NSString **message) {
    NSString *runningBoardPath = @"/usr/libexec/runningboardd";
    pid_t currentPID = FindRunningRootExecutable(runningBoardPath);
    pid_t publisherPID = RunningBoardSettingsBridgePublisherPID();
    // notifyd can ask a live publisher to restore its state after a service
    // reconnect. Give that asynchronous reply a bounded chance before the
    // existing cold-boot recovery restarts a pre-jailbreak RunningBoard.
    if (currentPID > 1 && publisherPID != currentPID) {
        for (unsigned attempt = 0; attempt < 4; attempt++) {
            usleep(25000);
            publisherPID = RunningBoardSettingsBridgePublisherPID();
            if (publisherPID == currentPID) break;
        }
    }
    if (currentPID > 1 && publisherPID == currentPID) {
        HostLog(@"system-settings runningboard-bridge result=verified pid=%d",
                currentPID);
        return YES;
    }

    HostLog(@"system-settings runningboard-bridge action=restart "
            "current-pid=%d publisher-pid=%d", currentPID, publisherPID);
    const char *restart[] = {
        kLaunchctl, "kickstart", "-k",
        "user/foreground/com.apple.runningboardd", NULL,
    };
    int restartResult = RunCommand(restart, YES);
    if (restartResult != 0) {
        *message = [NSString stringWithFormat:
            @"系统设置启动桥接器重启失败（状态 %d）", restartResult];
        return NO;
    }

    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:6.0];
    pid_t replacementPID = 0;
    do {
        replacementPID = FindRunningRootExecutable(runningBoardPath);
        publisherPID = RunningBoardSettingsBridgePublisherPID();
        if (replacementPID > 1 && replacementPID != currentPID &&
            publisherPID == replacementPID) {
            HostLog(@"system-settings runningboard-bridge result=recovered "
                    "old-pid=%d new-pid=%d", currentPID, replacementPID);
            return YES;
        }
        usleep(100000);
    } while (deadline.timeIntervalSinceNow > 0);

    HostLog(@"system-settings runningboard-bridge result=failed old-pid=%d "
            "replacement-pid=%d publisher-pid=%d", currentPID, replacementPID,
            publisherPID);
    *message = @"系统设置启动桥接器未进入就绪状态";
    return NO;
}

// The desktop needs the shared ViewBridge/ExtensionKit service contracts, but
// it does not execute Settings pane binaries.  Reconcile
// those per-pane carriers at the actual application boundary so a libmachook
// deployment cannot hold WindowServer startup behind minutes of unrelated
// signing and trustcache work.  This remains fail-closed: System Settings is
// launched only after the unchanged complete verifier succeeds.
static int VerifySettingsRuntime(void) {
    const char *verify[] = {kBash, kSettingsExtensionsRuntime, "--verify", NULL};
    return RunCommandToLog(verify, YES, kSettingsExtensionsRuntimeLog);
}

static BOOL RepairSettingsRuntime(int initialVerify, NSString **message) {
    SetState(YES, @"正在增量更新系统设置依赖…", @"");
    const char *repairDependencies[] = {
        kBash, kSettingsExtensionsRuntime, "--repair-dependencies", NULL,
    };
    int dependencyRepair = RunCommandToLog(
        repairDependencies, YES, kSettingsExtensionsRuntimeLog);
    int dependencyVerify = dependencyRepair == 0
        ? VerifySettingsRuntime() : 126;
    if (dependencyVerify == 0) {
        HostLog(@"system-settings runtime result=verified "
                "action=dependency-reconcile initial_verify=%d repair=%d",
                initialVerify, dependencyRepair);
        return YES;
    }

    SetState(YES, @"正在完整修复系统设置扩展…", @"");
    const char *prepare[] = {
        kBash, kSettingsExtensionsRuntime, NULL,
    };
    int prepareResult = RunCommandToLog(
        prepare, YES, kSettingsExtensionsRuntimeLog);
    int finalVerify = prepareResult == 0
        ? VerifySettingsRuntime() : 126;
    HostLog(@"system-settings runtime result=%s initial_verify=%d "
            "dependency_repair=%d dependency_verify=%d prepare=%d "
            "final_verify=%d",
            finalVerify == 0 ? "prepared" : "failed",
            initialVerify, dependencyRepair, dependencyVerify,
            prepareResult, finalVerify);
    if (finalVerify != 0) {
        *message = [NSString stringWithFormat:
            @"系统设置扩展运行时准备失败（验证 %d，准备 %d，复验 %d）",
            initialVerify, prepareResult, finalVerify];
        return NO;
    }
    return YES;
}

static BOOL PrepareSettingsExtensions(BOOL *repaired, NSString **message) {
    SetState(YES, @"正在验证系统设置扩展运行时…", @"");
    (void)unlink(kSettingsExtensionsRuntimeLog);
    MacWSLaunchChecks checks = MacWSCheckLaunchPrerequisites(
        ^{ return VerifySettingsRuntime(); }, ^{ return VerifySystemSettingsCatalog(); });
    if (checks.runtime) {
        if (!RepairSettingsRuntime(checks.runtime, message)) return NO;
    } else {
        HostLog(@"system-settings runtime result=verified action=reuse");
    }
    // An early catalog miss can be transient. Repeat after the runtime
    // check has settled before considering any change to LaunchServices.
    int catalog = (checks.runtime || checks.catalog)
        ? VerifySystemSettingsCatalog() : checks.catalog;
    return EnsureSystemSettingsCatalog(catalog, repaired, message);
}

static BOOL MapsHostCarrierMarkerMatches(pid_t pid) {
    char value[32] = {0};
    int fd = open(kMapsHostCarrierMarker, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return NO;
    ssize_t count = read(fd, value, sizeof(value) - 1);
    close(fd);
    int markerPID = 0;
    return count > 0 && sscanf(value, "%d", &markerPID) == 1 &&
        markerPID == pid && pid > 1;
}

static BOOL CatalystChildMarkerMatches(pid_t pid, const char *rootExecutable,
                                       const char *bundleIdentifier) {
    if (pid <= 1 || !rootExecutable || !bundleIdentifier) return NO;
    char markerPath[PATH_MAX] = {0};
    int length = snprintf(
        markerPath, sizeof(markerPath),
        "/var/mnt/rootfs/private/tmp/macws_catalyst_child.%d.info", pid);
    if (length <= 0 || (size_t)length >= sizeof(markerPath)) return NO;
    int fd = open(markerPath, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) return NO;
    struct stat status = {0};
    char payload[PATH_MAX + 512] = {0};
    ssize_t count = read(fd, payload, sizeof(payload) - 1);
    int statusResult = fstat(fd, &status);
    close(fd);
    if (count <= 0 || (size_t)count >= sizeof(payload) ||
        statusResult != 0 || !S_ISREG(status.st_mode) ||
        status.st_uid != 0 || (status.st_mode & 022) != 0 ||
        status.st_nlink != 1) return NO;
    payload[count] = '\0';
    NSString *expected = [NSString stringWithFormat:@"v1\n%s\n%s\n",
                          rootExecutable, bundleIdentifier];
    return strcmp(payload, expected.UTF8String) == 0;
}

static BOOL WriteCatalystLaunchRequest(const char *rootExecutable,
                                       const char *bundleIdentifier,
                                       const char *containerHome,
                                       NSString **message) {
    NSDictionary *request = @{
        @"root_executable": @(rootExecutable),
        @"bundle_identifier": @(bundleIdentifier),
        @"container_home": @(containerHome),
    };
    NSError *serializationError = nil;
    NSData *data = [NSPropertyListSerialization
        dataWithPropertyList:request
                      format:NSPropertyListBinaryFormat_v1_0
                     options:0
                       error:&serializationError];
    if (!data) {
        *message = [NSString stringWithFormat:
            @"无法构造 Catalyst 启动请求：%@",
            serializationError.localizedDescription ?: @"未知错误"];
        return NO;
    }
    char temporaryPath[PATH_MAX] = {0};
    int length = snprintf(temporaryPath, sizeof(temporaryPath),
                          "%s.new.%d", kCatalystRequestPath, getpid());
    if (length <= 0 || (size_t)length >= sizeof(temporaryPath)) {
        *message = @"Catalyst 启动请求路径过长";
        return NO;
    }
    unlink(temporaryPath);
    int fd = open(temporaryPath,
                  O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW,
                  0600);
    if (fd < 0) {
        *message = [NSString stringWithFormat:
            @"无法创建 Catalyst 启动请求（errno=%d）", errno];
        return NO;
    }
    const uint8_t *cursor = data.bytes;
    size_t remaining = data.length;
    BOOL written = YES;
    while (remaining > 0) {
        ssize_t count = write(fd, cursor, remaining);
        if (count < 0 && errno == EINTR) continue;
        if (count <= 0) {
            written = NO;
            break;
        }
        cursor += count;
        remaining -= (size_t)count;
    }
    if (written && fsync(fd) != 0) written = NO;
    if (close(fd) != 0) written = NO;
    if (!written || rename(temporaryPath, kCatalystRequestPath) != 0) {
        int savedError = errno;
        unlink(temporaryPath);
        *message = [NSString stringWithFormat:
            @"无法发布 Catalyst 启动请求（errno=%d）", savedError];
        return NO;
    }
    return YES;
}

static void RetireLegacyMapsUIKitCarrier(void) {
    // The pre-fullscreen architecture foregrounded this UIApplication and
    // kept its empty UIWindowScene alive after Maps exited.  A process whose
    // executable is still MacWSCatalystLauncher is necessarily that legacy
    // UI carrier: the new helper replaces itself with launchdchrootexec before
    // Maps starts.  Retire it before notifying the foreground Host so the
    // user cannot inherit the old black iPadOS window after an upgrade.
    const char *retire[] = {
        kKillall, "-TERM", "MacWSCatalystLauncher", NULL,
    };
    int result = RunCommand(retire, YES);
    HostLog(@"maps legacy-ui-carrier retire result=%d", result);
}

// Maps is a Mac Catalyst application. MacWSHost is already the foreground
// UIApplication and owns the user's fullscreen scene. Ask that existing Host
// to spawn a setuid helper which immediately execs Maps as its direct child.
// This preserves the valid UIKit/FrontBoard responsible-process ancestry
// without ever foregrounding the old empty MacWSCatalystLauncher UIWindowScene.
static BOOL LaunchMapsViaUIKitCarrier(NSString **message) {
    NSString *mapsRootPath = @(kMapsExecutable);
    NSString *mapsHostPath = [@("/var/mnt/rootfs")
        stringByAppendingString:mapsRootPath];
    if (access(mapsHostPath.fileSystemRepresentation, X_OK) != 0 ||
        access(kUIKitSystemPlist, R_OK) != 0) {
        *message = @"Maps 的 Catalyst 启动组件不完整，请先修复环境";
        return NO;
    }
    if (!JobHasPID(kWindowServerLabel, NULL) ||
        !JobHasPID(kDisplayLabel, NULL)) {
        *message = @"请先启动 macOS GUI 与 DisplayStream";
        return NO;
    }

    RetireLegacyMapsUIKitCarrier();

    pid_t uikitSystemPID = FindRunningRootExecutable(
        @(kUIKitSystemExecutable));
    if (uikitSystemPID <= 1) {
        const char *loadUIKitSystem[] = {
            kLaunchctl, "load", kUIKitSystemPlist, NULL,
        };
        const char *kickstartUIKitSystem[] = {
            kLaunchctl, "kickstart", "-k",
            "user/501/com.apple.uikitsystemapp", NULL,
        };
        (void)RunCommand(loadUIKitSystem, YES);
        (void)RunCommand(kickstartUIKitSystem, YES);
        uikitSystemPID = WaitForRunningRootExecutable(
            @(kUIKitSystemExecutable), 8.0);
        if (uikitSystemPID <= 1) {
            *message = @"UIKitSystem 未能完成 Catalyst 场景服务启动";
            return NO;
        }
    }

    pid_t mapsPID = FindRunningRootExecutable(mapsRootPath);
    BOOL freshHostChild = MapsHostCarrierMarkerMatches(mapsPID);
    if (mapsPID > 1 && !freshHostChild) {
        // A previously published Catalyst scene may be reopened in place.
        // If it is a stale windowless generation, retire it before asking the
        // live Host for one new exact process generation.
        if (RequestApplicationReopen(mapsPID, 8.0)) {
            os_unfair_lock_lock(&gStateLock);
            gActiveAppPID = mapsPID;
            gActiveAppID = @"maps";
            os_unfair_lock_unlock(&gStateLock);
            TrackApplicationSession(@"maps", mapsRootPath, mapsPID);
            HostLog(@"launch-app reuse id=maps pid=%d route=existing-window",
                    mapsPID);
            *message = @"地图已在运行，现有原生窗口已进入窗口列表";
            return YES;
        }
        if (!TerminateWindowlessRootExecutable(
                mapsPID, mapsRootPath, message)) return NO;
        mapsPID = 0;
    }
    if (mapsPID <= 1) {
        unlink(kMapsHostCarrierMarker);
        CFNotificationCenterPostNotification(
            CFNotificationCenterGetDarwinNotifyCenter(),
            kMapsHostLaunchNotification, NULL, NULL, true);
        // The Host-owned setuid carrier intentionally waits up to 30 seconds
        // for macwsinteropd's real location-provider readiness marker before
        // it execs Maps.  A three-second parent timeout reported failure and
        // the frontend retry then called RetireLegacyMapsUIKitCarrier(),
        // SIGTERM'ing the still-correct helper every ~5 seconds.  Runtime
        // witness 2026-08-21: helpers 77970 and 77991 were killed this way;
        // generation 78017 succeeded only after the provider became ready.
        // Give that upstream protocol its declared 30 seconds plus a bounded
        // five-second exec/process-publication allowance.
        mapsPID = WaitForRunningRootExecutable(mapsRootPath, 35.0);
        freshHostChild = MapsHostCarrierMarkerMatches(mapsPID);
    }
    if (mapsPID <= 1) {
        *message = @"MacWSHost 未能从当前工作区启动地图；没有创建黑色 UIKit 载体窗口";
        return NO;
    }
    if (!freshHostChild) {
        *message = @"地图进程没有匹配当前 MacWSHost 的启动代次，已拒绝创建额外 iOS 场景";
        return NO;
    }
    // Do not synchronously wait up to 30 seconds for a Catalyst window here.
    // The foreground Host already owns the DisplayStream catalog and can
    // observe the exact (PID, window ID) publication without polling.  Return
    // the responsible process immediately so its generic pending-window
    // transaction can stabilize and activate that native window while input
    // and the control center remain responsive.
    os_unfair_lock_lock(&gStateLock);
    gActiveAppPID = mapsPID;
    gActiveAppID = @"maps";
    os_unfair_lock_unlock(&gStateLock);
    TrackApplicationSession(@"maps", mapsRootPath, mapsPID);
    HostLog(@"launch-app process-ready id=maps pid=%d uikitsystem=%d "
            "route=existing-MacWSHost catalog=asynchronous", mapsPID,
            uikitSystemPID);
    *message = @"地图正在当前工作区打开，未创建新的 iPadOS 窗口";
    return YES;
}

// Asphalt is the first third-party Catalyst control-center target. Its
// executable, bundle identity and container are an exact allowlist entry;
// macwshostd publishes one root-owned request and the already-foreground
// MacWSHost creates the responsible-process child. The container is owned by
// the iPadOS login uid (501), matching a normal Catalyst application and its
// Data Protection Keychain session. This is the same upstream
// UIKit/FrontBoard ancestry that runtime-confirmed the native AGX drawable,
// not a bare chroot spawn or a second black UIKit scene.
static BOOL LaunchCatalystViaUIKitCarrier(const char *identifier,
                                          const char *displayName,
                                          const char *executable,
                                          const char *bundleIdentifier,
                                          const char *containerHome,
                                          NSString **message) {
    NSString *rootPath = @(executable);
    NSString *hostPath = [@(kRootFS) stringByAppendingString:rootPath];
    NSString *hostContainer = [@(kRootFS) stringByAppendingString:@(containerHome)];
    NSString *name = @(displayName);
    if (!EnsureCatalystContainer(containerHome, message)) return NO;
    struct stat containerStatus = {0};
    if (!HasExecutableFileMode(hostPath.fileSystemRepresentation) ||
        stat(hostContainer.fileSystemRepresentation, &containerStatus) != 0 ||
        !S_ISDIR(containerStatus.st_mode) ||
        access(kUIKitSystemPlist, R_OK) != 0) {
        *message = [NSString stringWithFormat:
            @"%@ 的可执行文件、容器或 Catalyst 服务不完整", name];
        return NO;
    }
    if (!JobHasPID(kWindowServerLabel, NULL) ||
        !JobHasPID(kDisplayLabel, NULL)) {
        *message = @"请先启动 macOS GUI 与 DisplayStream";
        return NO;
    }

    pid_t uikitSystemPID = FindRunningRootExecutable(
        @(kUIKitSystemExecutable));
    if (uikitSystemPID <= 1) {
        const char *loadUIKitSystem[] = {
            kLaunchctl, "load", kUIKitSystemPlist, NULL,
        };
        const char *kickstartUIKitSystem[] = {
            kLaunchctl, "kickstart", "-k",
            "user/501/com.apple.uikitsystemapp", NULL,
        };
        (void)RunCommand(loadUIKitSystem, YES);
        (void)RunCommand(kickstartUIKitSystem, YES);
        uikitSystemPID = WaitForRunningRootExecutable(
            @(kUIKitSystemExecutable), 8.0);
        if (uikitSystemPID <= 1) {
            *message = [NSString stringWithFormat:
                @"UIKitSystem 未能完成 %@ 场景服务启动", name];
            return NO;
        }
    }

    pid_t catalystPID = FindRunningRootExecutable(rootPath);
    if (catalystPID > 1) {
        BOOL exactCarrier = CatalystChildMarkerMatches(
            catalystPID, executable, bundleIdentifier);
        if (exactCarrier && RequestApplicationReopen(catalystPID, 8.0)) {
            os_unfair_lock_lock(&gStateLock);
            gActiveAppPID = catalystPID;
            gActiveAppID = @(identifier);
            os_unfair_lock_unlock(&gStateLock);
            TrackApplicationSession(@(identifier), rootPath, catalystPID);
            *message = [NSString stringWithFormat:
                @"%@ 已在当前 macPad 工作区运行", name];
            return YES;
        }
        if (!TerminateWindowlessRootExecutable(catalystPID, rootPath, message))
            return NO;
    }

    if (strcmp(identifier, "weather") == 0 &&
        !RotateWeatherKnownSceneSessions(message)) return NO;

    RetireLegacyMapsUIKitCarrier();
    if (!WriteCatalystLaunchRequest(
            executable, bundleIdentifier, containerHome, message)) return NO;
    CFNotificationCenterPostNotification(
        CFNotificationCenterGetDarwinNotifyCenter(),
        kCatalystHostLaunchNotification, NULL, NULL, true);
    catalystPID = WaitForRunningRootExecutable(rootPath, 5.0);
    unlink(kCatalystRequestPath);
    if (catalystPID <= 1) {
        *message = [NSString stringWithFormat:
            @"macPad 未能在当前工作区启动 %@", name];
        return NO;
    }
    if (!CatalystChildMarkerMatches(
            catalystPID, executable, bundleIdentifier)) {
        NSString *retireMessage = nil;
        (void)TerminateWindowlessRootExecutable(
            catalystPID, rootPath, &retireMessage);
        *message = [NSString stringWithFormat:
            @"%@ 进程缺少匹配的 Host Catalyst 身份，已拒绝", name];
        return NO;
    }
    os_unfair_lock_lock(&gStateLock);
    gActiveAppPID = catalystPID;
    gActiveAppID = @(identifier);
    os_unfair_lock_unlock(&gStateLock);
    TrackApplicationSession(@(identifier), rootPath, catalystPID);
    HostLog(@"launch-app process-ready id=%s pid=%d uikitsystem=%d "
            "route=existing-MacWSHost catalog=asynchronous",
            identifier, catalystPID, uikitSystemPID);
    *message = [NSString stringWithFormat:
        @"%@ 正在当前工作区打开，未创建新的 iPadOS 窗口", name];
    return YES;
}

static BOOL LaunchAsphaltViaUIKitCarrier(NSString **message) {
    return LaunchCatalystViaUIKitCarrier(
        "asphalt", "Asphalt", kAsphaltExecutable,
        kAsphaltBundleIdentifier, kAsphaltContainerHome, message);
}

static BOOL LaunchWeatherViaUIKitCarrier(NSString **message) {
    return LaunchCatalystViaUIKitCarrier(
        "weather", "天气", kWeatherExecutable,
        kWeatherBundleIdentifier, kWeatherContainerHome, message);
}

static BOOL EnsureVSCodeAudioBridge(NSString **message) {
    const char *labels[] = {
        kAudioComponentRegistrarLabel, kCoreAudioLabel, kAudioOutputLabel,
    };
    const char *plists[] = {
        kAudioComponentRegistrarPlist, kCoreAudioPlist, kAudioOutputPlist,
    };
    for (NSUInteger index = 0;
         index < sizeof(labels) / sizeof(labels[0]); index++) {
        BOOL loaded = NO;
        int pid = 0;
        (void)InspectJob(labels[index], &pid, &loaded);
        if (!loaded) {
            if (access(plists[index], R_OK) != 0) {
                if (message) *message = [NSString stringWithFormat:
                    @"VS Code 音频服务配置缺失：%s", plists[index]];
                return NO;
            }
            const char *loadArgv[] = {
                kLaunchctl, "load", plists[index], NULL,
            };
            int result = RunCommand(loadArgv, YES);
            (void)InspectJob(labels[index], &pid, &loaded);
            HostLog(@"vscode-audio self-heal label=%s load=%d loaded=%@ pid=%d",
                    labels[index], result, loaded ? @"YES" : @"NO", pid);
            if (result != 0 || !loaded) {
                if (message) *message = [NSString stringWithFormat:
                    @"VS Code 音频服务未能注册：%s", labels[index]];
                return NO;
            }
        }
        if (strcmp(labels[index], kAudioOutputLabel) == 0 && pid <= 1) {
            // KeepAlive normally starts this job immediately.  If launchd has
            // retained a loaded-but-dormant definition, explicitly requesting
            // the same registered job is cheaper and safer than cycling the
            // rest of the audio graph.
            const char *startArgv[] = {
                kLaunchctl, "start", labels[index], NULL,
            };
            (void)RunCommand(startArgv, YES);
            if (!WaitForJobPID(labels[index], 3.0, &pid)) {
                if (message)
                    *message = @"VS Code 音频输出服务已注册但未运行";
                return NO;
            }
        }
    }
    return YES;
}

static BOOL LaunchVSCode(BOOL documentOpenPending, NSString **message) {
    if (access(kVSCodePlist, R_OK) != 0 ||
        access("/var/mnt/rootfs/Applications/Visual Studio Code.app/Contents/MacOS/Electron",
               X_OK) != 0) {
        *message = @"VS Code 或生产启动配置不存在";
        return NO;
    }
    // cleanup_all intentionally unloads project-owned jobs during emergency
    // recovery. A later window-only recovery can leave the long-lived
    // coreaudiod/registrar alive while macwsaudiooutd remains absent; runtime
    // evidence on 2026-09-16 showed exactly that split state and a silent
    // YouTube renderer. Repair the complete three-job contract before both a
    // fresh VS Code launch and reuse of an existing Electron generation.
    if (!EnsureVSCodeAudioBridge(message)) return NO;
    int pid = 0;
    off_t launchLogOffset = FileSizeAtPath(kVSCodeLog);
    BOOL jobLoaded = NO;
    BOOL reusedJob = InspectJob(kVSCodeLabel, &pid, &jobLoaded);
    if (!reusedJob) {
        // A one-shot launchd job can remain loaded with no PID after Electron
        // exits. Treat that state separately from a genuinely absent job: the
        // former needs `start`, while the latter needs `load` immediately.
        const char *startArgv[] = {kLaunchctl, "start", kVSCodeLabel, NULL};
        const char *loadArgv[] = {kLaunchctl, "load", kVSCodePlist, NULL};
        int loadResult = 0;
        if (jobLoaded) {
            (void)RunCommand(startArgv, YES);
            (void)WaitForJobPID(kVSCodeLabel, 2.0, &pid);
        } else {
            // Runtime-confirmed on 2026-08-02: after an ordinary unload the
            // former start-first path waited its entire two-second dormant-job
            // grace even though `launchctl list` had already established that
            // the label did not exist. Load an absent job immediately; retain
            // start-first only for the distinct loaded-without-PID state.
            loadResult = RunCommand(loadArgv, YES);
            (void)WaitForJobPID(kVSCodeLabel, 3.0, &pid);
        }
        if (pid <= 1) {
            if (jobLoaded)
                loadResult = RunCommand(loadArgv, YES);
            if (!WaitForJobPID(kVSCodeLabel, 3.0, &pid)) {
                // A loaded-but-damaged definition did not respond to start and
                // also rejected load. Refresh that exact production plist;
                // never use a bare Electron spawn with a different environment.
                HostLog(@"launch-app vscode-refresh-job start/load result=%d",
                        loadResult);
                const char *unloadArgv[] = {
                    kLaunchctl, "unload", kVSCodePlist, NULL};
                (void)RunCommand(unloadArgv, YES);
                launchLogOffset = FileSizeAtPath(kVSCodeLog);
                if (RunCommand(loadArgv, YES) != 0)
                    pid = 0;
                else
                    (void)WaitForJobPID(kVSCodeLabel, 10.0, &pid);
            }
        }
    }
    if (pid <= 1) {
        *message = @"VS Code 生产任务未取得进程";
        return NO;
    }
    if (!reusedJob) WriteVSCodeHealthMarker(pid, launchLogOffset);
    if (reusedJob) {
        uint32_t workspaceFlags = MacWSStreamWindowVisible |
                                  MacWSStreamWindowResizable;
        pid_t markerPID = 0;
        off_t markerOffset = 0;
        BOOL markerMatches = ReadVSCodeHealthMarker(&markerPID, &markerOffset) &&
                             markerPID == pid;
        BOOL electronUnresponsive = markerMatches &&
            VSCodeLogContainsUnresponsiveAfter(markerOffset);
        BOOL metalCommandFailure = markerMatches &&
            VSCodeLogContainsCommandBufferFailureAfter(markerOffset);
        // A document can be the event that creates the first editor window.
        // A missing resizable window alone must not retire a live document
        // handler. Keep the renderer-failure recovery and the full cold
        // window/content checks for a new Electron process.
        if (documentOpenPending && !electronUnresponsive && !metalCommandFailure &&
            [RootExecutablePathForPID(pid) isEqualToString:@(kVSCodeExecutable)] &&
            WaitForAppInputEndpoint(pid, 0.5)) {
            if (!markerMatches)
                WriteVSCodeHealthMarker(pid, FileSizeAtPath(kVSCodeLog));
            os_unfair_lock_lock(&gStateLock);
            gActiveAppPID = pid;
            gActiveAppID = @"vscode";
            os_unfair_lock_unlock(&gStateLock);
            TrackApplicationSession(@"vscode", @(kVSCodeExecutable), pid);
            HostLog(@"launch-document reuse id=vscode pid=%d endpoint=ready", pid);
            return YES;
        }
        BOOL workspaceReady = WaitForWindowMetricsFlags(
            pid, 3.0, workspaceFlags, NULL);
        if (!markerMatches)
            WriteVSCodeHealthMarker(pid, FileSizeAtPath(kVSCodeLog));
        if (!workspaceReady && !electronUnresponsive && !metalCommandFailure &&
            PreservePresentedApplication(pid, message)) return NO;
        if (!workspaceReady || electronUnresponsive || metalCommandFailure) {
            // Runtime-confirmed on 2026-07-31: Electron logged
            // `CodeWindow: detected unresponsive`; its metrics sidecar then
            // continued to describe a visible/resizable base NSWindow under
            // the recovery sheet. Window geometry therefore cannot establish
            // renderer health. Use Electron's exact per-launch health witness;
            // the production launchd job remains the restart boundary.
            HostLog(@"launch-app vscode-restart pid=%d "
                    "reason=%@", pid,
                    electronUnresponsive ? @"electron-unresponsive" :
                    (metalCommandFailure ? @"metal-command-buffer-failure" :
                                           @"no-resizable-workspace"));
            const char *unloadArgv[] = {kLaunchctl, "unload", kVSCodePlist, NULL};
            (void)RunCommand(unloadArgv, YES);
            launchLogOffset = FileSizeAtPath(kVSCodeLog);
            const char *loadArgv[] = {kLaunchctl, "load", kVSCodePlist, NULL};
            if (RunCommand(loadArgv, YES) != 0) {
                *message = @"VS Code 无响应实例已停止，但生产任务重启失败";
                return NO;
            }
            pid = 0;
            (void)WaitForJobPID(kVSCodeLabel, 15.0, &pid);
            if (pid <= 1) {
                *message = @"VS Code 生产任务重启后未取得进程";
                return NO;
            }
            WriteVSCodeHealthMarker(pid, launchLogOffset);
        }
    }
    os_unfair_lock_lock(&gStateLock);
    gActiveAppPID = pid;
    gActiveAppID = @"vscode";
    os_unfair_lock_unlock(&gStateLock);
    TrackApplicationSession(@"vscode", @(kVSCodeExecutable), pid);
    if (!WaitForWindowMetricsFlags(pid, 30.0,
            MacWSStreamWindowVisible | MacWSStreamWindowResizable, NULL)) {
        *message = @"VS Code 正在运行，但 30 秒内没有发布可调尺寸的工作区窗口";
        return NO;
    }
    // A black Electron client still owns a perfectly real, visible NSWindow.
    // Runtime-confirmed on VS Code PID 27637 / GPU helper 27643 on
    // 2026-08-22: the raw WindowServer capture and macPad capture were both
    // black while this exact Metal completion error repeated in vscode.log.
    // Treat renderer completion as part of content readiness; geometry alone
    // must never turn that failure into a successful launch result.
    usleep(500000);
    pid_t healthPID = 0;
    off_t healthOffset = 0;
    if (ReadVSCodeHealthMarker(&healthPID, &healthOffset) &&
        healthPID == pid &&
        VSCodeLogContainsCommandBufferFailureAfter(healthOffset)) {
        HostLog(@"launch-app content-failed id=vscode pid=%d "
                "reason=metal-command-buffer-failure", pid);
        *message = @"VS Code 窗口已出现，但渲染命令失败，未把黑色窗口视为可用";
        return NO;
    }
    HostLog(@"launch-app window-ready id=vscode pid=%d path=DisplayStream", pid);
    *message = @"VS Code 已通过生产 AGX/JIT 配置启动，窗口已进入列表";
    return YES;
}

static NSString *ValidatedWebURL(xpc_object_t request, NSString **message) {
    const char *requested = xpc_dictionary_get_string(
        request, MACWS_CONTROL_KEY_WEB_URL);
    size_t length = requested
        ? strnlen(requested, MACWS_VSCODE_URL_MAX_BYTES + 1) : 0;
    if (length == 0 || length > MACWS_VSCODE_URL_MAX_BYTES) {
        if (message) *message = @"网页链接为空或过长";
        return nil;
    }
    NSString *value = [[NSString alloc] initWithBytes:requested
                                               length:length
                                             encoding:NSUTF8StringEncoding];
    NSURLComponents *components = value
        ? [NSURLComponents componentsWithString:value] : nil;
    NSString *scheme = components.scheme.lowercaseString;
    BOOL valid = components &&
        ([scheme isEqualToString:@"http"] ||
         [scheme isEqualToString:@"https"]) &&
        components.host.length != 0 &&
        components.user.length == 0 && components.password.length == 0 &&
        components.URL.absoluteString.length != 0;
    if (!valid) {
        if (message) *message = @"只接受不含用户凭据的完整 HTTP/HTTPS 链接";
        return nil;
    }
    NSData *encoded = [components.URL.absoluteString
        dataUsingEncoding:NSUTF8StringEncoding];
    if (encoded.length == 0 || encoded.length > MACWS_VSCODE_URL_MAX_BYTES) {
        if (message) *message = @"规范化后的网页链接过长";
        return nil;
    }
    return components.URL.absoluteString;
}

static BOOL SendAllSocketBytes(int descriptor, const void *buffer,
                               size_t length, int *errorOut) {
    const uint8_t *bytes = buffer;
    size_t offset = 0;
    while (offset < length) {
        ssize_t amount = send(descriptor, bytes + offset, length - offset, 0);
        if (amount < 0 && errno == EINTR) continue;
        if (amount <= 0) {
            if (errorOut) *errorOut = amount < 0 ? errno : EPIPE;
            return NO;
        }
        offset += (size_t)amount;
    }
    return YES;
}

static BOOL SendWebURLToVSCodeExtension(NSString *url,
                                        NSTimeInterval timeout,
                                        int *errorOut) {
    NSData *payload = [url dataUsingEncoding:NSUTF8StringEncoding];
    if (payload.length == 0 || payload.length > MACWS_VSCODE_URL_MAX_BYTES) {
        if (errorOut) *errorOut = EINVAL;
        return NO;
    }
    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:timeout];
    int descriptor = -1;
    int savedError = ENOENT;
    while (deadline.timeIntervalSinceNow > 0) {
        descriptor = socket(AF_UNIX, SOCK_STREAM, 0);
        if (descriptor < 0) {
            savedError = errno;
            break;
        }
        struct timeval socketTimeout = {.tv_sec = 10, .tv_usec = 0};
        (void)setsockopt(descriptor, SOL_SOCKET, SO_SNDTIMEO,
                         &socketTimeout, sizeof(socketTimeout));
        (void)setsockopt(descriptor, SOL_SOCKET, SO_RCVTIMEO,
                         &socketTimeout, sizeof(socketTimeout));
        struct sockaddr_un address = {0};
        address.sun_family = AF_UNIX;
        strlcpy(address.sun_path, kVSCodeURLSocket,
                sizeof(address.sun_path));
        if (connect(descriptor, (const struct sockaddr *)&address,
                    sizeof(address)) == 0) break;
        savedError = errno;
        close(descriptor);
        descriptor = -1;
        usleep(50000);
    }
    if (descriptor < 0) {
        if (errorOut) *errorOut = savedError;
        return NO;
    }
    uint32_t networkLength = htonl((uint32_t)payload.length);
    BOOL transferred = SendAllSocketBytes(
        descriptor, &networkLength, sizeof(networkLength), &savedError) &&
        SendAllSocketBytes(descriptor, payload.bytes, payload.length,
                           &savedError);
    // The request is length-framed, so EOF is not part of its boundary.
    // Do not half-close here: Node net.Server defaults allowHalfOpen to false
    // and would mirror our FIN before the asynchronous simpleBrowser.show
    // command can write its one-byte completion acknowledgement.
    uint8_t acknowledgement = 0;
    ssize_t received = transferred
        ? recv(descriptor, &acknowledgement, sizeof(acknowledgement), 0) : -1;
    if (received < 0) savedError = errno;
    else if (received != 1 || acknowledgement != 1) savedError = EPROTO;
    close(descriptor);
    BOOL accepted = transferred && received == 1 && acknowledgement == 1;
    if (errorOut) *errorOut = accepted ? 0 : savedError;
    return accepted;
}

static void ActivateVSCodeAfterWebOpen(pid_t pid) {
    if (pid <= 1 || !WaitForAppInputEndpoint(pid, 1.0)) return;
    static _Atomic uint32_t sequence = 0;
    MacWSInputRecord record = {
        .magic = MACWS_INPUT_MAGIC,
        .version = MACWS_INPUT_VERSION,
        .kind = MacWSInputKindActivateTarget,
        .frameWidth = 1,
        .frameHeight = 1,
        .targetPID = pid,
        .source = MacWSInputSourceUnknown,
        .sampleSequence = atomic_fetch_add(&sequence, 1) + 1,
    };
    int sendError = 0;
    BOOL sent = SendAppInputRecord(pid, &record, &sendError);
    HostLog(@"open-web-url activate pid=%d sent=%@ errno=%d", pid,
            sent ? @"YES" : @"NO", sendError);
}

static BOOL OpenWebURLRequest(xpc_object_t request, pid_t *targetPIDOut,
                              NSString **message) {
    NSString *url = ValidatedWebURL(request, message);
    if (!url) return NO;
    if (!LaunchVSCode(NO, message)) return NO;
    os_unfair_lock_lock(&gStateLock);
    pid_t targetPID = gActiveAppPID;
    os_unfair_lock_unlock(&gStateLock);
    if (targetPID <= 1) {
        if (message) *message = @"VS Code 已启动，但没有有效进程";
        return NO;
    }
    int sendError = 0;
    BOOL accepted = SendWebURLToVSCodeExtension(url, 12.0, &sendError);
    NSURLComponents *components = [NSURLComponents componentsWithString:url];
    HostLog(@"open-web-url target=vscode pid=%d result=%@ errno=%d "
            "scheme=%@ host=%@",
            targetPID, accepted ? @"simple-browser-accepted" : @"failed",
            sendError, components.scheme ?: @"", components.host ?: @"");
    if (!accepted) {
        if (message) *message = [NSString stringWithFormat:
            @"VS Code Simple Browser 没有确认链接（errno=%d）", sendError];
        return NO;
    }
    ActivateVSCodeAfterWebOpen(targetPID);
    if (targetPIDOut) *targetPIDOut = targetPID;
    if (message) *message = @"链接已由 VS Code Simple Browser 接收";
    return YES;
}

static BOOL SteamPIDMatchesProductionJob(pid_t pid, NSString *actualPath) {
    if (pid <= 1) return NO;
    int jobPID = 0;
    if (!JobHasPID(kSteamLabel, &jobPID) || jobPID != pid) return NO;
    NSString *path = actualPath.length
        ? actualPath : RootExecutablePathForPID(pid);
    // Runtime-confirmed on 2026-08-22 for the production Steam job PID 12654:
    // proc_pidpath returned the argv-relative spelling `./steam_osx`, even
    // though launchd had already exec'd the exact Steam job and its visible
    // AppKit/CEF window was live. Bind that spelling only to the PID currently
    // owned by the exact launchd label; the preflight shell is rejected by its
    // different basename until exec completes.
    return [path isEqualToString:@(kSteamOuterExecutable)] ||
           [path isEqualToString:@(kSteamLiveExecutable)] ||
           [path.lastPathComponent isEqualToString:@"steam_osx"];
}

static pid_t FindRunningSteamExecutable(void) {
    pid_t pid = FindRunningRootExecutable(@(kSteamLiveExecutable));
    if (pid > 1) return pid;
    pid = FindRunningRootExecutable(@(kSteamOuterExecutable));
    if (pid > 1) return pid;
    int jobPID = 0;
    if (JobHasPID(kSteamLabel, &jobPID) &&
        SteamPIDMatchesProductionJob((pid_t)jobPID,
                                     RootExecutablePathForPID(jobPID))) {
        static pid_t loggedJobPID = 0;
        if (loggedJobPID != (pid_t)jobPID) {
            loggedJobPID = (pid_t)jobPID;
            HostLog(@"launch-app steam-identity pid=%d "
                    "source=launchd-job proc-path=%@", jobPID,
                    RootExecutablePathForPID(jobPID) ?: @"(unavailable)");
        }
        return (pid_t)jobPID;
    }
    return 0;
}

static BOOL LaunchSteam(BOOL requireWindow, NSString **message) {
    NSString *outerHostPath = [@(kRootFS)
        stringByAppendingString:@(kSteamOuterExecutable)];
    NSString *liveHostPath = [@(kRootFS)
        stringByAppendingString:@(kSteamLiveExecutable)];
    if (access(kSteamPlist, R_OK) != 0 ||
        (!HasExecutableFileMode(outerHostPath.fileSystemRepresentation) &&
         !HasExecutableFileMode(liveHostPath.fileSystemRepresentation))) {
        *message = @"Steam 或其生产运行任务不存在";
        return NO;
    }
    if (!JobHasPID(kWindowServerLabel, NULL) ||
        !JobHasPID(kDisplayLabel, NULL)) {
        *message = @"请先启动 macOS GUI 与 DisplayStream";
        return NO;
    }

    pid_t steamPID = FindRunningSteamExecutable();
    if (steamPID > 1 && !requireWindow) return YES;
    if (steamPID > 1) {
        NSString *steamPath = RootExecutablePathForPID(steamPID);
        if (![steamPath isEqualToString:@(kSteamOuterExecutable)] &&
            ![steamPath isEqualToString:@(kSteamLiveExecutable)])
            steamPath = @(kSteamLiveExecutable);
        TrackApplicationSession(@"steam", steamPath, steamPID);
        pid_t windowOwner = FindSteamUIProcess(steamPID, YES);
        if (windowOwner > 1 &&
            RequestApplicationReopen(windowOwner, 2.0)) {
            os_unfair_lock_lock(&gStateLock);
            gActiveAppPID = steamPID;
            gActiveAppID = @"steam";
            os_unfair_lock_unlock(&gStateLock);
            HostLog(@"launch-app steam-reopen main=%d owner=%d result=ready",
                    steamPID, windowOwner);
            *message = @"Steam 已在运行，现有窗口已重新进入工作区";
            return YES;
        }
        // Runtime-confirmed on 2026-08-22: launchd reported the Steam job as
        // not running while a prior Dock launch still looked active and its
        // tile could not reopen a window.  A process is reusable only after
        // the real AppKit reopen transaction publishes a fresh window.  If
        // that fails, retire this exact executable before starting the same
        // production launchd job; do not report PID uptime as launch success.
        HostLog(@"launch-app steam-restart pid=%d reason=no-visible-window",
                steamPID);
        NSString *retireMessage = nil;
        if (!TerminateWindowlessRootExecutable(
                steamPID, steamPath, &retireMessage)) {
            *message = retireMessage ?: @"Steam 无窗口实例无法退出";
            return NO;
        }
        ApplicationSessionObservedExit(
            steamPID, @"steam", @"reopen-failed:exact-retire");
        NSDate *jobExitDeadline = [NSDate dateWithTimeIntervalSinceNow:2.0];
        int staleJobPID = 0;
        while (jobExitDeadline.timeIntervalSinceNow > 0 &&
               JobHasPID(kSteamLabel, &staleJobPID) &&
               staleJobPID == steamPID) {
            usleep(50000);
        }
    }

    int jobPID = 0;
    BOOL jobLoaded = NO;
    (void)InspectJob(kSteamLabel, &jobPID, &jobLoaded);
    const char *startArgv[] = {kLaunchctl, "start", kSteamLabel, NULL};
    const char *loadArgv[] = {kLaunchctl, "load", kSteamPlist, NULL};
    int launchResult = jobLoaded
        ? RunCommand(startArgv, YES) : RunCommand(loadArgv, YES);
    if (launchResult != 0) {
        *message = [NSString stringWithFormat:
            @"Steam 生产任务启动失败（退出码 %d）", launchResult];
        return NO;
    }
    // A CS2 launch needs the Steam process for IPC, independent of the
    // Steam Helper's window. A cold Steam job on iPad14,5 published its
    // executable after the interactive launch's 20-second deadline.
    NSTimeInterval deadline = NSDate.date.timeIntervalSince1970 +
        (requireWindow ? 20.0 : 75.0);
    do {
        steamPID = FindRunningSteamExecutable();
        if (steamPID > 1) break;
        usleep(100000);
    } while (NSDate.date.timeIntervalSince1970 < deadline);
    if (steamPID <= 1) {
        *message = requireWindow
            ? @"Steam 生产任务已提交，但 20 秒内没有取得 steam_osx 进程"
            : @"Steam 正在启动。请在 Steam 就绪后重新打开 Counter-Strike 2";
        return NO;
    }
    if (!requireWindow) return YES;
    os_unfair_lock_lock(&gStateLock);
    gActiveAppPID = steamPID;
    gActiveAppID = @"steam";
    os_unfair_lock_unlock(&gStateLock);
    NSString *steamPath = RootExecutablePathForPID(steamPID);
    TrackApplicationSession(@"steam",
        steamPath.length ? steamPath : @(kSteamLiveExecutable), steamPID);
    HostLog(@"launch-app process-ready id=steam pid=%d label=%s",
            steamPID, kSteamLabel);
    pid_t windowOwner = WaitForSteamUIProcess(steamPID, 30.0);
    if (windowOwner <= 1) {
        *message = @"Steam 主进程已启动，但 30 秒内没有 Helper 发布可用窗口";
        HostLog(@"launch-app steam-window result=timeout main=%d owner=absent",
                steamPID);
        return NO;
    }
    HostLog(@"launch-app steam-window result=ready main=%d owner=%d "
            "path=DisplayStream", steamPID, windowOwner);
    *message = @"Steam 已通过生产运行任务打开并发布窗口";
    return YES;
}

static BOOL PrepareCS2TrustBundle(void) {
    const char *path = MACWS_CS2_ROOTFS MACWS_CS2_CA_BUNDLE;
    const char *directory = MACWS_CS2_ROOTFS "/private/etc/ssl/certs";
    const char *venturaBundle = MACWS_CS2_ROOTFS "/private/etc/ssl/cert.pem";
    struct stat info = {0};
    if (lstat(directory, &info) != 0 || !S_ISDIR(info.st_mode) ||
        info.st_uid != 0 || (info.st_mode & 022) != 0) return NO;
    if (lstat(path, &info) != 0) {
        if (errno != ENOENT ||
            lstat(venturaBundle, &info) != 0 || !S_ISREG(info.st_mode) ||
            info.st_uid != 0 || (info.st_mode & 022) != 0 || info.st_size == 0)
            return NO;
        // Linux libvideo checks this conventional Debian CA path. Reuse
        // Ventura's roots and let OpenSSL perform its normal verification.
        if (symlink("../cert.pem", path) != 0 && errno != EEXIST) return NO;
    }
    return stat(path, &info) == 0 && S_ISREG(info.st_mode) &&
        info.st_uid == 0 && (info.st_mode & 022) == 0 && info.st_size > 0 &&
        access(path, R_OK) == 0;
}

static BOOL WaitForCS2SteamIPC(NSString **message) {
    const char *pipePath = MACWS_CS2_ROOTFS "/private/tmp/steam.pipe";
    NSTimeInterval deadline = NSDate.date.timeIntervalSince1970 + 75.0;
    do {
        struct stat status = {0};
        if (lstat(pipePath, &status) == 0 && S_ISFIFO(status.st_mode) &&
            status.st_uid == 501) {
            // An existing FIFO can outlive its reader. A nonblocking writer
            // open tests for a reader without sending any Steam IPC bytes.
            int fd = open(pipePath, O_WRONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
            if (fd >= 0) {
                close(fd);
                HostLog(@"cs2-steam-ipc reader=ready");
                return YES;
            }
        }
        usleep(250000);
    } while (NSDate.date.timeIntervalSince1970 < deadline);
    HostLog(@"cs2-steam-ipc reader=timeout");
    *message = @"Steam 的本地连接尚未就绪。请确认 Steam 已打开并登录，再启动 Counter-Strike 2";
    return NO;
}

static const char *const kCS2OfflineLabel =
    "UIKitApplication:com.macwsguide.cs2-offline";
static const char *const kCS2OnlineLabel =
    "UIKitApplication:com.macwsguide.cs2-online";
static const char *const kCS2OfflinePlist =
    "/var/jb/usr/macOS/gui-launchd/com.macwsguide.cs2-offline.runtime.plist";
static const char *const kCS2OnlinePlist =
    "/var/jb/usr/macOS/gui-launchd/com.macwsguide.cs2-online.runtime.plist";

static BOOL StartCS2InteractiveJob(const char *label, const char *plistPath,
                                   const char *const *arguments,
                                   const char *const *environment,
                                   const char *logPath, pid_t *pidOut,
                                   NSString **message) {
    NSMutableArray<NSString *> *jobArguments = [NSMutableArray array];
    for (const char *const *argument = arguments; *argument; argument++)
        [jobArguments addObject:@(*argument)];
    NSMutableDictionary<NSString *, NSString *> *jobEnvironment =
        [NSMutableDictionary dictionary];
    for (const char *const *entry = environment; *entry; entry++) {
        const char *equals = strchr(*entry, '=');
        if (!equals) continue;
        NSString *key = [[NSString alloc] initWithBytes:*entry
            length:(size_t)(equals - *entry) encoding:NSUTF8StringEncoding];
        jobEnvironment[key] = @(equals + 1);
    }
    // The Control Center child otherwise inherits the hostd service coalition.
    // XNU's per-cluster counters on iPad14,5 recorded zero performance-core
    // instructions for that child. The separate Interactive job was observed
    // running on both CPU clusters under the system scheduler.
    NSDictionary *job = @{
        @"Label": @(label),
        @"ProgramArguments": jobArguments,
        @"EnvironmentVariables": jobEnvironment,
        @"RunAtLoad": @YES,
        @"KeepAlive": @NO,
        @"ProcessType": @"Interactive",
        @"StandardOutPath": @(logPath),
        @"StandardErrorPath": @(logPath),
    };
    const char *remove[] = {kLaunchctl, "remove", label, NULL};
    const char *load[] = {kLaunchctl, "load", plistPath, NULL};
    struct stat directory = {0};
    if (lstat("/var/jb/usr/macOS/gui-launchd", &directory) != 0 ||
        !S_ISDIR(directory.st_mode) || directory.st_uid != 0 ||
        (directory.st_mode & 022) != 0) {
        *message = @"Counter-Strike 2 启动任务目录权限无效";
        return NO;
    }
    BOOL loaded = NO;
    if (InspectJob(label, NULL, &loaded) ||
        (loaded && RunCommand(remove, YES) != 0)) {
        *message = @"Counter-Strike 2 的上一次启动任务仍在运行";
        return NO;
    }
    NSError *error = nil;
    if (unlink(plistPath) != 0 && errno != ENOENT) {
        *message = @"无法清理 Counter-Strike 2 的旧启动任务配置";
        return NO;
    }
    if (![job writeToURL:[NSURL fileURLWithPath:@(plistPath)] error:&error]) {
        HostLog(@"cs2-interactive-job write-failed label=%s error=%@", label,
                error);
        *message = @"无法创建 Counter-Strike 2 的独立启动任务";
        return NO;
    }
    int jobPID = 0;
    BOOL live = RunCommand(load, YES) == 0 && WaitForJobPID(label, 8.0, &jobPID);
    (void)unlink(plistPath);
    if (!live ||
        (![RootExecutablePathForPID(jobPID) isEqualToString:@MACWS_CS2_EXECUTABLE] &&
         WaitForRunningRootExecutable(@MACWS_CS2_EXECUTABLE, 2.0) != jobPID)) {
        (void)RunCommand(remove, YES);
        *message = @"Counter-Strike 2 启动任务未进入游戏进程，请查看启动日志";
        return NO;
    }
    *pidOut = jobPID;
    return YES;
}

static BOOL LaunchCS2(BOOL online, NSString **message) {
    if (!CS2RuntimeAvailable()) {
        *message = @"此设备尚未安装适用的 Counter-Strike 2 运行时";
        return NO;
    }
    if (!JobHasPID(kWindowServerLabel, NULL) || !JobHasPID(kDisplayLabel, NULL)) {
        *message = @"请先启动 macOS 工作区";
        return NO;
    }

    const char *jobLabel = online ? kCS2OnlineLabel : kCS2OfflineLabel;
    const char *otherJob = online ? kCS2OfflineLabel : kCS2OnlineLabel;
    pid_t pid = FindRunningRootExecutable(@MACWS_CS2_EXECUTABLE);
    BOOL spawned = pid <= 1;
    int jobPID = 0;
    if ((!spawned && (!JobHasPID(jobLabel, &jobPID) || jobPID != pid)) ||
        JobHasPID(otherJob, NULL)) {
        *message = @"请退出当前 Counter-Strike 2 进程，再选择启动模式";
        return NO;
    }
    if (spawned) {
        if (!PrepareCS2TrustBundle() && online) {
            *message = @"无法读取 Counter-Strike 2 所需的 TLS 根证书";
            return NO;
        }
        // Restore the provisioned CodeDirectories after a reboot. The
        // platform still verifies each executable and dylib on load.
        struct stat audioSDL = {0};
        BOOL hasMacPadAudio = lstat(MACWS_CS2_ROOTFS MACWS_CS2_SDL_WITH_AUDIO,
                                   &audioSDL) == 0 &&
            S_ISREG(audioSDL.st_mode) && audioSDL.st_uid == 0 &&
            (audioSDL.st_mode & 022) == 0 && audioSDL.st_size > 0;
        if (hasMacPadAudio && !JobHasPID(kAudioOutputLabel, NULL)) {
            const char *startAudio[] = { kLaunchctl, "start", kAudioOutputLabel, NULL };
            (void)RunCommand(startAudio, YES);
            if (!WaitForJobPID(kAudioOutputLabel, 3.0, NULL)) {
                *message = @"Counter-Strike 2 所需的 macPad 音频服务未运行";
                return NO;
            }
        }
        const char *trust[] = {
            "/var/jb/usr/bin/timeout", "-k", "2", "15",
            "/var/jb/usr/bin/python3", "/var/jb/usr/macOS/bin/macws_boot_trust.py",
            MACWS_CS2_ROOTFS MACWS_CS2_EXECUTABLE,
            MACWS_CS2_ROOTFS MACWS_CS2_HOOK, MACWS_CS2_ROOTFS MACWS_CS2_DRIVER,
            MACWS_CS2_ROOTFS MACWS_CS2_LOADER,
            hasMacPadAudio ? MACWS_CS2_ROOTFS MACWS_CS2_SDL_WITH_AUDIO
                           : MACWS_CS2_ROOTFS MACWS_CS2_SDL,
            NULL,
        };
        const char *logPath = MACWS_CS2_ROOTFS MACWS_CS2_RUNTIME "/launch.log";
        if (unlink(logPath) != 0 && errno != ENOENT) {
            *message = @"无法准备 Counter-Strike 2 启动日志";
            return NO;
        }
        if (RunCommandToLog(trust, YES, logPath) != 0) {
            *message = @"Counter-Strike 2 运行时代码准入失败";
            return NO;
        }
        if (!LaunchSteam(NO, message) || !WaitForCS2SteamIPC(message)) return NO;
        const char *videoProfile[] = {
            "/var/jb/usr/bin/timeout", "-k", "2", "5",
            "/var/jb/usr/bin/sudo", "-n", "-u", "mobile", "--",
            "/var/jb/usr/bin/python3", "/var/jb/usr/macOS/bin/macws_cs2_video_profile.py",
            MACWS_CS2_ROOTFS "/Users/root/Library/Application Support/Steam/userdata",
            NULL,
        };
        if (RunCommandToLog(videoProfile, YES, logPath) != 0) {
            *message = @"无法准备 Counter-Strike 2 图形设置，请查看启动日志";
            return NO;
        }

        const char *arguments[] = {
            kChrootExec, "501", "501", kRootFS, MACWS_CS2_EXECUTABLE, "run",
            "--game-dir", MACWS_CS2_RUNTIME "/game",
            "--runtime-dir", MACWS_CS2_RUNTIME "/sniper/files",
            "--glibc", MACWS_CS2_RUNTIME "/loader/glibc",
            "--baseline", MACWS_CS2_RUNTIME "/baseline.json",
            "--overlay-dir", MACWS_CS2_RUNTIME "/overlay",
            "--shims-dir", MACWS_CS2_RUNTIME "/shims",
            "--", "-nojoy", "-windowed", "-w", "1280", "-h", "800",
            "+fps_max", "60", online ? NULL : "-insecure", NULL,
        };
        const char *environment[] = {
            "HOME=/Users/root", "USER=mobile", "TMPDIR=/private/tmp",
            "CS2METAL_STEAMCLIENT=" MACWS_CS2_STEAM_CLIENT,
            hasMacPadAudio ? "CS2METAL_SDL3=" MACWS_CS2_SDL_WITH_AUDIO
                           : "CS2METAL_SDL3=" MACWS_CS2_SDL,
            "SDL_VULKAN_LIBRARY=" MACWS_CS2_LOADER,
            "CS2METAL_VULKAN_LOADER=" MACWS_CS2_LOADER,
            "VK_DRIVER_FILES=" MACWS_CS2_RUNTIME "/vulkan-icd.json",
            "MVK_CONFIG_SYNCHRONOUS_QUEUE_SUBMITS=0", "MVK_CONFIG_DEFER_SHADER_WRITE=0",
            "MACWS_MVK_USE_LEGACY_ARGUMENT_ENCODERS=1", "MACWS_MVK_SCAN_SHADER_MASK=1",
            "MACWS_MVK_SCAN_VERTEX_MASK=1", "MACWS_MVK_SCAN_VECTOR_MASK=1",
            "MACWS_CATALYST_DIRECT_DRAWABLE=1", "MACWS_CS2_KCMD_CAPTURE_AB=1",
            "MACWS_AGX_OPCODE_ZERO_COMPAT=1", "MACWS_SYNTHETIC_MOBILE_USER=1",
            "MACWS_AGX_NATIVE=1", "MACWS_JIT_MPROTECT_COMPAT=1",
            "CS2METAL_NO_INTRO=1",
            hasMacPadAudio ? "SDL_AUDIO_DRIVER=macpad" : "SDL_AUDIO_DRIVER=dummy",
            NULL,
        };
        if (!StartCS2InteractiveJob(jobLabel,
                online ? kCS2OnlinePlist : kCS2OfflinePlist,
                arguments, environment, logPath, &pid, message)) return NO;
        HostLog(@"cs2-launch-profile pid=%d size=1280x800 audio=%s job=%s",
                pid, hasMacPadAudio ? "macpad" : "dummy (legacy runtime)",
                jobLabel);
    }

    // Cold CS2 startup can exceed three minutes. Return its process identity
    // promptly so Host can await the authoritative window catalog while the
    // control queue and ordinary application launches remain responsive.
    TrackApplicationSession(@MACWS_CONTROL_APP_CS2, @MACWS_CS2_EXECUTABLE, pid);
    os_unfair_lock_lock(&gStateLock);
    gActiveAppPID = pid;
    gActiveAppID = @MACWS_CONTROL_APP_CS2;
    os_unfair_lock_unlock(&gStateLock);
    HostLog(@"launch-app accepted id=cs2 pid=%d reused=%d online=%d",
            pid, !spawned, online);
    *message = @"Counter-Strike 2 正在打开，首次启动可能需要几分钟";
    return YES;
}

static BOOL PrepareSystemApplicationCode(NSString *rootPath,
                                         NSString **message) {
    // Runtime-confirmed: Calculator's BasicAndSci.calcview failed NSBundle
    // preflight, leaving normalSize: nil and a real 0x0 CalcWindow. Registering
    // the two stock plugin CodeDirectories (without altering either image)
    // made NSBundle load and the full calculator appear. Exec admission alone
    // cannot cover plugins dynamically selected by NSBundle later in launch.
    // TextEdit separately had a trusted stock main image but died in sandbox
    // exec policy; merging the existing MacWS profile admitted its real UI.
    BOOL systemApp = [rootPath hasPrefix:@"/System/Applications/"] ||
        [rootPath hasPrefix:@"/System/Library/CoreServices/"] ||
        [rootPath hasPrefix:@"/System/Volumes/Preboot/Cryptexes/App/System/Applications/"];
    if (!systemApp) {
        // User imports keep vendor signatures until this privileged helper
        // asks autosignd to convert untrusted images and refresh Dopamine's
        // trustcache. AMFI otherwise rejects Developer ID policy 0x20 before
        // libmachook can run. Already-admitted bundles take the daemon's
        // trusted-hash fast path.
        NSRange mainImage = [rootPath rangeOfString:@".app/Contents/MacOS/"
                                          options:NSBackwardsSearch];
        if (mainImage.location == NSNotFound) return YES;
        NSString *bundle = [rootPath substringToIndex:mainImage.location + 4];
        const char *admit[] = {
            "/var/jb/usr/bin/timeout", "-k", "5", "180",
            "/var/jb/usr/bin/python3", "/var/jb/usr/macOS/bin/macws_user_app_admit.py",
            bundle.fileSystemRepresentation, NULL,
        };
        CFAbsoluteTime began = CFAbsoluteTimeGetCurrent();
        int result = RunCommandToLog(admit, YES,
            "/var/mobile/Library/Logs/AppPluginTrust.host.log");
        HostLog(@"launch-app user-admission bundle=%@ result=%d seconds=%.3f",
                bundle, result, CFAbsoluteTimeGetCurrent() - began);
        if (result != 0) {
            *message = @"应用签名准入未完成，请查看 AppPluginTrust 日志";
            return NO;
        }
        return YES;
    }
    NSRange mainImage = [rootPath rangeOfString:@".app/Contents/MacOS/"
                                      options:NSBackwardsSearch];
    if (mainImage.location == NSNotFound) return YES;
    NSString *bundle = [rootPath substringToIndex:mainImage.location + 4];
    // The helper preserves already-converted main images and all plugin
    // signatures. Only a main image missing the existing chroot profile gets
    // a backed-up, atomic first-use conversion; live trust is checked each
    // time. No rootfs scan or process-lifetime pathname success cache.
    const char *prepare[] = {
        "/var/jb/usr/bin/timeout", "-k", "2", "20",
        "/var/jb/usr/bin/python3", "/var/jb/usr/macOS/bin/macws_system_app_prepare.py",
        rootPath.fileSystemRepresentation, NULL,
    };
    CFAbsoluteTime began = CFAbsoluteTimeGetCurrent();
    int result = RunCommandToLog(prepare, YES,
        "/var/mobile/Library/Logs/AppPluginTrust.host.log");
    HostLog(@"launch-app code-admission bundle=%@ result=%d seconds=%.3f",
            bundle, result, CFAbsoluteTimeGetCurrent() - began);
    if (result != 0) {
        *message = @"系统应用的启动策略或插件准入未完成，请查看 AppPluginTrust 日志";
        return NO;
    }
    return YES;
}

static BOOL RootApplicationRequiresNativeMetal(NSString *rootPath) {
    NSString *macOSDirectory = rootPath.stringByDeletingLastPathComponent;
    NSString *contents = macOSDirectory.stringByDeletingLastPathComponent;
    if (![macOSDirectory.lastPathComponent isEqualToString:@"MacOS"] ||
        ![contents.lastPathComponent isEqualToString:@"Contents"]) return NO;
    int fd = open([@(kRootFS) stringByAppendingString:contents].fileSystemRepresentation,
                  O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    NSDictionary *info = fd < 0 ? nil : MacWSReadAppManifest(fd);
    if (fd >= 0) close(fd);
    // The native device is a GUI-app launch contract, not a Geekbench-only
    // workaround. Word's mso40ui calls MTLCreateSystemDefaultDevice too; the
    // CPU profile returns nil there. Keep this boundary to real app bundles
    // with their own Info.plist, excluding arbitrary CLI tools and services.
    return [info isKindOfClass:[NSDictionary class]] && info.count != 0;
}

// A remembered session is only a lookup hint. Check the current kernel path
// before reusing it, and keep the existing AppKit endpoint/window checks.
// This runs on the control queue which owns gApplicationSessions.
static pid_t TrackedApplicationOwner(NSString *rootPath) {
    return [gApplicationSessions liveOwnerOfExecutable:rootPath];
}

static BOOL CheckLaunchIdentity(MacWSProcessGeneration owner, NSString *path,
                                NSString **message) {
    if (owner.pid > 1 && (![path hasPrefix:@MACWS_USER_APP_ROOT] || owner.uid == 501) &&
        [MacWSApplicationPathForPID(owner.pid) isEqualToString:path] &&
        MacWSSameProcess(owner, MacWSReadProcessGeneration(owner.pid))) return YES;
    if (message) *message = @"应用进程身份已变化或无法确认，已取消本次打开操作。";
    return NO;
}

static int RunUserWorkspaceTask(const char *operation, NSString *path, NSString *output) {
    const char *argv[] = {
        "/var/jb/usr/bin/timeout", "-k", "2", "15", kChrootExec, "501", "501", kRootFS,
        kWorkspaceCtl, operation, path.fileSystemRepresentation, output.fileSystemRepresentation, NULL
    };
    const char *additions[MacWSUserEnvironmentCount];
    size_t count = MacWSUserEnvironment(kRootFS, additions);
    char **environment = CopyEnvironmentAdding(additions, count);
    int result = environment ? RunCommandWithEnvironment(argv, environment, YES) : -1;
    FreeCopiedEnvironment(environment);
    return result;
}

// On the control queue, coalesce work for this exact process generation.
// A denied executable never publishes handlers. Registration does not block
// the visible window or document ACK and never sends another open event.
static void RefreshUserApplicationRecord(NSString *executable, MacWSProcessGeneration owner) {
    if (![executable hasPrefix:@MACWS_USER_APP_ROOT]) return;
    MacWSApplicationSession *session = [gApplicationSessions sessionForPID:owner.pid];
    if (!session || session.catalogScheduled || ![session.rootPath isEqual:executable] ||
        !MacWSSameProcess(session.generation, owner)) return;
    session.catalogScheduled = YES;
    static dispatch_queue_t queue;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        queue = dispatch_queue_create("org.macws.user-catalog", DISPATCH_QUEUE_SERIAL);
    });
    dispatch_async(queue, ^{
        @autoreleasepool {
            int result = 75;
            int library = MacWSLockUserApplication(kRootFS, executable, NULL);
            if (library >= 0) {
                if (CheckLaunchIdentity(owner, executable, NULL)) {
                    NSString *app = executable.stringByDeletingLastPathComponent
                        .stringByDeletingLastPathComponent.stringByDeletingLastPathComponent;
                    result = RunUserWorkspaceTask("register-user-application", app, nil);
                    if (!result) result = RunUserWorkspaceTask("verify-user-application", app, nil);
                }
                close(library);
            }
            HostLog(@"user-catalog pid=%d result=%d", owner.pid, result);
            if (result) dispatch_async(gControlQueue, ^{
                session.catalogScheduled = NO;
            });
        }
    });
}

static BOOL LaunchRootExecutable(const char *identifier,
                                 NSString *rootPath,
                                 const char *logPath,
                                 NSTimeInterval timeout,
                                 BOOL documentOpenPending, BOOL userImport,
                                 NSString **message, BOOL *workspacePanel) {
    BOOL userLibrary = [rootPath hasPrefix:@MACWS_USER_APP_ROOT];
    if (!userLibrary) workspacePanel = NULL;
    NSString *hostPath = [@("/var/mnt/rootfs") stringByAppendingString:rootPath];
    // access(X_OK) asks iPadOS whether this foreign-platform Mach-O may be
    // executed directly in the caller's native context.  AMFI correctly
    // answers EPERM for Finder even though launchdchrootexec can admit the
    // trusted image after entering the macOS root.  Validate the filesystem
    // invariant here; the real chroot launch remains the admission witness.
    if (!HasExecutableFileMode(hostPath.fileSystemRepresentation)) {
        *message = [NSString stringWithFormat:@"应用不存在或不可执行: %@",
                    rootPath];
        return NO;
    }
    MacWSIntelMode intel = macws_intel_image(hostPath.fileSystemRepresentation);
    BOOL translated = intel == MacWSIntelNativeAPI || intel == MacWSIntelOpenGL;
    if (intel == MacWSIntelNewerSystem) {
        *message = @"此 Intel 应用需要更新的 macOS 版本，当前工作区为 13.4。";
        return NO;
    }
    if (!strcmp(identifier, MACWS_CONTROL_APP_HOI4) && !translated) {
        *message = @"未找到兼容的钢铁雄心 IV macOS 主程序，请检查 Steam 安装。";
        return NO;
    }
    if (translated && !macws_intel_runtime_available(kRootFS, intel == MacWSIntelOpenGL)) {
        *message = @"此应用需要 macPad Intel 运行组件，当前工作区未安装完整组件。";
        return NO;
    }
    // Take one fresh snapshot for both jobs before touching any app. A
    // windowless existing process must not be retired on a broken desktop.
    MacWSWorkspaceJobs jobs;
    if (!MacWSReadWorkspaceJobs(kLaunchctl, &jobs) ||
        jobs.server <= 1 || jobs.display <= 1 || jobs.server == jobs.display) {
        *message = @"请先启动 macOS GUI 与 DisplayStream";
        return NO;
    }
    MacWSProcessGeneration server = MacWSReadProcessGeneration(jobs.server);
    MacWSProcessGeneration display = MacWSReadProcessGeneration(jobs.display);
    if (!server.pid || !display.pid) {
        *message = @"无法确认 WindowServer 和 DisplayStream 状态，请稍后重试。";
        return NO;
    }
    // Preparation and AppKit waits can outlive either service. Check the
    // same process generations at handoff without another launchctl call.
    BOOL (^presentationLive)(NSString **) = ^BOOL(NSString **error) {
        if (MacWSSameProcess(server, MacWSReadProcessGeneration(server.pid)) &&
            MacWSSameProcess(display, MacWSReadProcessGeneration(display.pid))) return YES;
        *error = @"窗口服务已变化，请等待工作区就绪后重试。";
        return NO;
    };

    pid_t existingPID = TrackedApplicationOwner(rootPath);
    if (!existingPID) existingPID = FindRunningRootExecutable(rootPath);
    BOOL retiredWindowless = NO;
    while (existingPID > 1) {
        MacWSProcessGeneration owner = MacWSReadProcessGeneration(existingPID);
        if (!CheckLaunchIdentity(owner, rootPath, message)) return NO;
        if (documentOpenPending) {
            BOOL endpointReady = WaitForAppInputEndpoint(
                existingPID, MIN(timeout, 5.0));
            if (!CheckLaunchIdentity(owner, rootPath, message) || !presentationLive(message))
                return NO;
            if (!endpointReady) {
                HostLog(@"launch-document reuse pid=%d executable=%@ "
                        "result=no-appinput-endpoint", existingPID,
                        rootPath);
                *message = @"目标应用仍在运行，但文稿投递端点未就绪";
                return NO;
            }
            os_unfair_lock_lock(&gStateLock);
            gActiveAppPID = existingPID;
            gActiveAppID = [@(identifier) copy];
            os_unfair_lock_unlock(&gStateLock);
            TrackApplicationSession(@(identifier), rootPath, existingPID);
            RefreshUserApplicationRecord(rootPath, owner);
            HostLog(@"launch-document reuse id=%s pid=%d executable=%@ "
                    "endpoint=ready", identifier, existingPID, rootPath);
            *message = @"目标应用已在运行，文稿投递端点已就绪";
            return YES;
        }
        BOOL finder = strcmp(identifier, "finder") == 0;
        BOOL reopenLifecycle = strcmp(identifier, "system-settings") == 0 ||
                               strcmp(identifier, "maps") == 0;
        // System Settings and Maps own native reopen lifecycles.  Their
        // metrics sidecar may describe a window that has since closed if the
        // application main queue stopped publishing.  Require a fresh
        // generation produced after the exact reopen request; PID uptime or a
        // stale Visible bit is not a launch-success witness.
        // A current visible metrics entry is an immediate reuse witness; a
        // generic AppKit process with zero windows must receive the same real
        // reopen lifecycle as a Dock/open request before it is discarded.
        // Runtime-confirmed with Terminal pid 99506 on 2026-08-06: the app was
        // healthy and idle in NSApplication.run with a live AppInput endpoint,
        // and one ReopenApplication record published its normal Terminal
        // window. The old three-second metrics-only wait could never change a
        // windowless process and was followed by another three-second TERM
        // timeout. Use that upstream lifecycle for every ordinary AppKit app;
        // Finder retains its native Command-N browser transaction below.
        BOOL existingWindow = reopenLifecycle
            ? RequestApplicationReopen(existingPID, 8.0)
            : WaitForWindowMetricsFlagsAfterGeneration(existingPID, 0.15,
                MacWSStreamWindowVisible, 0, NULL, workspacePanel);
        if (existingWindow && strcmp(identifier, "system-settings") == 0 &&
            !CheckSettingsExtensionProcess(existingPID, 12.0, message))
            return NO;
        if (!existingWindow && finder)
            existingWindow = RequestFinderBrowserWindow(existingPID, 8.0, NULL);
        if (!existingWindow && !finder && !reopenLifecycle)
            // Runtime-confirmed on Terminal pid 14367 (2026-08-06): a
            // successful AppKit reopen publishes its window metrics within
            // 400 ms.  A zero-window instance that has not answered after one
            // second never answered during the old 2.5-second grace either;
            // the additional wait only delayed the replacement launch.
            existingWindow = ReopenForPresentation(existingPID, 1.0, workspacePanel, NULL);
        if (!CheckLaunchIdentity(owner, rootPath, message) || !presentationLive(message))
            return NO;
        if (!existingWindow && (userLibrary || retiredWindowless)) {
            *message = @"应用仍在运行，未发现独立窗口。请在完整工作区检查，已保留现有进程。";
            return NO;
        }
        if (!existingWindow) {
            // Runtime-confirmed on the default Terminal bootstrap: closing
            // its last represented iPad Scene leaves a healthy process with
            // a valid zero-entry metrics header. Reusing that process can
            // never produce a Scene; spawning beside it violates the user's
            // one-application-instance model. Retire the windowless instance
            // first, then continue through the ordinary launch path below.
            if (!TerminateWindowlessRootExecutable(existingPID, rootPath,
                                                    message))
                return NO;
            // A second instance might have a usable window. Never retire
            // multiple applications in response to one open request.
            retiredWindowless = YES;
            existingPID = TrackedApplicationOwner(rootPath);
        } else {
            os_unfair_lock_lock(&gStateLock);
            gActiveAppPID = existingPID;
            gActiveAppID = [@(identifier) copy];
            os_unfair_lock_unlock(&gStateLock);
            TrackApplicationSession(@(identifier), rootPath, existingPID);
            RefreshUserApplicationRecord(rootPath, owner);
            HostLog(@"launch-app reuse id=%s pid=%d executable=%@ "
                    "identity=proc_pidpath",
                    identifier, existingPID, rootPath);
            *message = [NSString stringWithFormat:
                @"%@ 已在运行，正在打开现有窗口", userLibrary ? rootPath.lastPathComponent : @(identifier)];
            return YES;
        }
    }

    // The translated Mach-O is read as guest data. Keep its signature intact.
    if ((!translated && !PrepareSystemApplicationCode(rootPath, message)) ||
        !presentationLive(message)) return NO;

    posix_spawn_file_actions_t actions;
    posix_spawn_file_actions_init(&actions);
    int logFD = open(logPath, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    if (logFD >= 0) {
        posix_spawn_file_actions_adddup2(&actions, logFD, STDOUT_FILENO);
        posix_spawn_file_actions_adddup2(&actions, logFD, STDERR_FILENO);
        posix_spawn_file_actions_addclose(&actions, logFD);
    }
    const char *rootExecutable = rootPath.fileSystemRepresentation;
    // Ventura editors replace the original inode on save. A fresh system
    // handler for a mobile-owned import must create that replacement as
    // mobile too. Keep fixed profiles, live sessions and other opens intact.
    BOOL userLogin = translated || userLibrary || (documentOpenPending && userImport &&
        ([rootPath hasPrefix:@"/System/Applications/"] ||
         [rootPath hasPrefix:@"/System/Volumes/Preboot/Cryptexes/App/System/Applications/"]));
    const char *login = userLogin ? "501" : "0";
    const char *ordinaryArgv[] = {kChrootExec, login, login, kRootFS,
                                  rootExecutable, NULL};
    const char *cleanStateArgv[] = {kChrootExec, login, login, kRootFS,
        rootExecutable, "-ApplePersistenceIgnoreState", "YES", NULL};
    BOOL cleanState = strcmp(identifier, "terminal") == 0 ||
                      strcmp(identifier, "finder") == 0;
    const char *intelArgv[] = {kChrootExec, "501", "501", kRootFS,
        "/bin/bash", "-p", MACWS_INTEL_ENTRY,
        intel == MacWSIntelOpenGL ? "gl" : "native", rootExecutable, NULL};
    const char *const *argv = translated ? intelArgv :
        (cleanState ? cleanStateArgv : ordinaryArgv);
    // Runtime-confirmed on 2026-08-02: Terminal's ordinary launch restored
    // two historical windows/tabs (including diagnostic text) and needed
    // 3.30 s to publish a usable window. With AppKit's persistence override it
    // published one clean window in 1.50 s. Finder likewise accumulated one
    // restored browser per prior test launch. Start both user-facing shell
    // apps cleanly; this changes their launch transaction upstream and does
    // not hide extra catalog entries or relax the real-window witness below.
    pid_t pid = 0;
    char **childEnvironment = environ;
    char **ownedEnvironment = NULL;
    const char *additions[MacWSUserEnvironmentCount + 6];
    size_t additionCount = userLogin ? MacWSUserEnvironment(kRootFS, additions) : 0;
    // Provisioned apps also run in Ventura. Keep their existing account,
    // preferences and temp directory while resolving guest tools there.
    BOOL generic = UsesGenericAppLaunch(identifier, rootPath);
    if (!userLogin && generic) additions[additionCount++] = MACWS_GUEST_COMMAND_PATH;
    BOOL nativeAGX = strcmp(identifier, "glassdemo") == 0 ||
        RootApplicationRequiresNativeMetal(rootPath);
    if (nativeAGX) {
        additions[additionCount++] = "MACWS_AGX_NATIVE=1";
        additions[additionCount++] = "MACWS_AGX_REGISTER_CLASSES=1";
        HostLog(@"launch-metal-profile executable=%@ native=YES", rootPath);
    }
    if (strcmp(identifier, "terminal") == 0) {
        // Keep the Control Center/Dock launch transaction equivalent to the
        // production Terminal launchd job emitted by macos_gui.sh. Runtime on
        // Terminal pid 92921 proved that Host-v5 key events reached its real
        // TTView and bash stayed alive, while the captured window remained
        // blank for more than 40 seconds: this direct-spawn path had omitted
        // both of that job's display-clock contracts. The existing 750-ms
        // settle remains explicitly scoped/labeled as a Terminal usability
        // scaffold in AppInputBridge; this branch fixes launch-environment
        // drift rather than introducing another redraw mechanism.
        additions[additionCount++] = "CA_VSYNC_OFF=1";
        additions[additionCount++] = "MACWS_APP_DISPLAY_SETTLE_MS=750";
    }
    if (!userLogin && (!strcmp(identifier, "glassdemo") ||
        !strcmp(identifier, "activity-monitor") || !strcmp(identifier, "finder") ||
        generic)) {
        // Runtime-confirmed by Amadine-2026-08-11-141854.ips: creating a
        // document made AppKit resolve a NIB image through NSWorkspace, which
        // dispatched LaunchServices bundle registration and recursively
        // finalized 511 CoreServicesInternal FileCache/CFURL frames when the
        // host mount escaped the chroot.  A controlled A/B with the complete
        // logical-root namespace produced the real canvas and no new crash.
        // Activity Monitor reaches the same root invariant while resolving a
        // sampled process icon: runtime-confirmed by
        // Activity Monitor-2026-08-12-010001.ips, whose crashing thread enters
        // NSWorkspace iconForFile: -> _LSFindOrRegisterBundleNode -> NSURL
        // bookmarkData -> CoreServicesInternal FileCache recursion until the
        // stack guard fires. Scope the filesystem contract to these proven
        // consumers. Finder's file-open A/B on 2026-09-07 reached the same
        // FileCache/CFURL recursion without this environment and reached the
        // real RunningBoard launch boundary with it. Finder keeps its own
        // clean-state and browser-window policy; this only supplies the
        // logical-root filesystem contract.
        additions[additionCount++] = "MACWS_APP_MOUNT_COMPAT=1";
    }
    if (additionCount) {
        ownedEnvironment = CopyEnvironmentAdding(additions, additionCount);
        if (!ownedEnvironment) {
            posix_spawn_file_actions_destroy(&actions);
            if (logFD >= 0) close(logFD);
            *message = @"无法为应用构造启动环境";
            return NO;
        }
        childEnvironment = ownedEnvironment;
    }
    int error = SpawnMacOSApplication(
        &pid, kChrootExec, &actions, (char *const *)argv, childEnvironment,
        YES);
    FreeCopiedEnvironment(ownedEnvironment);
    posix_spawn_file_actions_destroy(&actions);
    if (logFD >= 0) close(logFD);
    if (error != 0) {
        *message = [NSString stringWithFormat:@"拉起应用失败: %s", strerror(error)];
        return NO;
    }
    // Capture the child's birth immediately. launchdchrootexec can still
    // be switching to the requested login; publish only the final identity.
    MacWSProcessGeneration owner = MacWSReadProcessGeneration(pid);
    owner.uid = userLogin ? 501 : 0;
    HostLog(@"launch-app id=%s pid=%d executable=%@", identifier, pid,
            rootPath);
    // A document can itself create the first window. Do not send a
    // reopen event while the caller is waiting to deliver that document.
    MacWSLaunchExit launch = {.child = pid, .status = -1};
    BOOL ready;
    if (documentOpenPending) {
        ready = WaitForLaunchEndpoint(pid, MIN(timeout, 10.0), &launch);
    } else if (!strcmp(identifier, "finder")) {
        ready = RequestFinderBrowserWindow(pid, timeout, &launch);
    } else if (!strcmp(identifier, "system-settings") || !strcmp(identifier, "maps")) {
        ready = ReopenForPresentation(pid, timeout, NULL, &launch);
    } else if (generic) {
        // Runtime-confirmed with Amadine pid 60156/60398 on 2026-08-11:
        // the application stayed at entryCount=0 with a live endpoint.
        // A bare executable launch needs the ordinary AppKit reopen
        // lifecycle if it does not publish its own initial window.
        ready = WaitForInitialApplicationWindow(pid, timeout, &launch, workspacePanel);
    } else {
        ready = WaitForWindowMetrics(pid, timeout, &launch);
    }

    // Keep ownership independent from presentation. An exact live child
    // may still open a document or need to quit with its workspace after
    // the display service changes. Never publish it as active on failure.
    BOOL verified = launch.status < 0 && CheckLaunchIdentity(owner, rootPath, message);
    if (launch.status >= 0 || (!verified && MacWSTryReapLaunch(pid, &launch))) {
        *message = MacWSLaunchExitMessage(rootPath.lastPathComponent, launch,
                                          documentOpenPending, userLibrary);
        return NO;
    }
    if (verified) TrackApplicationSession(@(identifier), rootPath, pid);
    BeginApplicationChildReaper(pid, @(identifier));
    if (!verified || !presentationLive(message)) return NO;
    if (!ready) {
        *message = documentOpenPending ? @"目标应用已启动，但文稿投递端点未就绪" :
            [NSString stringWithFormat:
                @"%@ 已启动，但 %.0f 秒内没有发布可捕获的 AppKit 窗口",
                rootPath.lastPathComponent, timeout];
        return NO;
    }
    if (!documentOpenPending && !strcmp(identifier, "system-settings") &&
        (!CheckSettingsExtensionProcess(pid, 12.0, message) ||
         !CheckLaunchIdentity(owner, rootPath, message) || !presentationLive(message)))
        return NO;

    os_unfair_lock_lock(&gStateLock);
    gActiveAppPID = pid;
    gActiveAppID = [@(identifier) copy];
    os_unfair_lock_unlock(&gStateLock);
    RefreshUserApplicationRecord(rootPath, owner);
    if (documentOpenPending) {
        HostLog(@"launch-document process-ready id=%s pid=%d executable=%@ endpoint=ready",
                identifier, pid, rootPath);
        *message = @"目标应用与文稿投递端点已就绪";
    } else if (workspacePanel && *workspacePanel) {
        HostLog(@"launch-app workspace-panel id=%s pid=%d", identifier, pid);
        *message = @"应用面板已显示，请在完整工作区中继续";
    } else {
        HostLog(@"launch-app window-ready id=%s pid=%d path=DisplayStream", identifier, pid);
        *message = [NSString stringWithFormat:@"%@ 窗口已就绪", rootPath.lastPathComponent];
    }
    return YES;
}

static BOOL LaunchAllowedApp(const char *identifier, BOOL documentOpenPending,
                             NSString **message);

static BOOL LaunchGeekbench(NSString **message) {
    NSString *rootPath = @(kGeekbenchExecutable);
    NSString *hostPath = [@(kRootFS) stringByAppendingString:rootPath];
    if (access(kGeekbenchPlist, R_OK) != 0 ||
        !HasExecutableFileMode(hostPath.fileSystemRepresentation)) {
        *message = @"Geekbench 6 或独立启动任务不存在";
        return NO;
    }
    if (!JobHasPID(kWindowServerLabel, NULL) ||
        !JobHasPID(kDisplayLabel, NULL)) {
        *message = @"请先启动 macOS GUI 与 DisplayStream";
        return NO;
    }

    int jobPID = 0;
    BOOL jobLoaded = NO;
    (void)InspectJob(kGeekbenchLabel, &jobPID, &jobLoaded);
    pid_t legacyPID = FindRunningRootExecutable(rootPath);
    if (legacyPID > 1 && legacyPID != jobPID) {
        // A pre-upgrade direct spawn still belongs to hostd's coalition.
        // Never silently reuse that process and claim the CPU fix is active.
        // Do not interrupt a benchmark already running in the old session.
        if (FindRunningRootExecutable(@(kGeekbenchBackendExecutable)) > 1) {
            *message = @"旧 Geekbench 会话正在跑分；请等本轮结束后再打开";
            return NO;
        }
        HostLog(@"launch-app geekbench retire-legacy pid=%d signal=TERM",
                legacyPID);
        if (kill(legacyPID, SIGTERM) != 0 && errno != ESRCH) {
            *message = @"旧 Geekbench 会话无法退出";
            return NO;
        }
        NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:2.0];
        while (deadline.timeIntervalSinceNow > 0 &&
               kill(legacyPID, 0) == 0) usleep(50000);
        if (kill(legacyPID, 0) == 0) {
            *message = @"旧 Geekbench 会话仍在退出，请稍后重试";
            return NO;
        }
    }

    if (jobPID <= 1) {
        const char *startArgv[] = {kLaunchctl, "start", kGeekbenchLabel, NULL};
        const char *loadArgv[] = {kLaunchctl, "load", kGeekbenchPlist, NULL};
        int result = RunCommand(jobLoaded ? startArgv : loadArgv, YES);
        if (result != 0 || !WaitForJobPID(kGeekbenchLabel, 8.0, &jobPID)) {
            *message = [NSString stringWithFormat:
                @"Geekbench 独立任务启动失败（状态 %d）", result];
            return NO;
        }
    }
    // launchctl can briefly expose launchdchrootexec before its final exec.
    // The live job PID must become the exact benchmark GUI, not merely exist.
    NSDate *execDeadline = [NSDate dateWithTimeIntervalSinceNow:5.0];
    while (execDeadline.timeIntervalSinceNow > 0 &&
           ![RootExecutablePathForPID(jobPID) isEqualToString:rootPath]) {
        if (kill(jobPID, 0) != 0) break;
        usleep(50000);
    }
    if (![RootExecutablePathForPID(jobPID) isEqualToString:rootPath]) {
        *message = @"Geekbench 独立任务没有进入实际 GUI 程序";
        return NO;
    }
    BOOL windowReady = WaitForWindowMetrics(jobPID, 8.0, NULL);
    if (!windowReady)
        windowReady = RequestApplicationReopen(jobPID, 3.0);
    if (!windowReady) {
        *message = @"Geekbench 已启动，但没有发布可显示的窗口";
        return NO;
    }
    os_unfair_lock_lock(&gStateLock);
    gActiveAppPID = jobPID;
    gActiveAppID = @"geekbench";
    os_unfair_lock_unlock(&gStateLock);
    TrackApplicationSession(@"geekbench", rootPath, jobPID);
    HostLog(@"launch-app geekbench pid=%d job=%s path=dedicated-launchd-job",
            jobPID, kGeekbenchLabel);
    *message = @"Geekbench 窗口已就绪";
    return YES;
}

static BOOL LaunchRequestedPath(const char *requestedPath,
                                BOOL documentOpenPending, BOOL userImport,
                                NSString **message, BOOL *workspacePanel,
                                NSString **resolvedExecutable) {
    NSString *error = nil;
    NSString *rootPath = ResolveExecutableRootPath(kRootFS, requestedPath, &error);
    if (!rootPath) {
        *message = error ?: @"无法解析路径";
        return NO;
    }
    if (resolvedExecutable) *resolvedExecutable = rootPath;
    // A Dock tile and Control Center must enter the same application launch
    // transaction.  Preserve the special lifecycle already proven for Maps,
    // VS Code, System Settings, Finder and the other packaged apps instead of
    // reducing a resolved bundle URL to a bare generic exec.
    if ([rootPath isEqualToString:@(kGeekbenchExecutable)])
        return LaunchGeekbench(message);
    const char *shortcut = ShortcutForGuestExecutable(rootPath);
    if (shortcut) return LaunchAllowedApp(shortcut, documentOpenPending, message);
    int library = -1;
    if ([rootPath hasPrefix:@MACWS_USER_APP_ROOT]) {
        library = MacWSLockUserApplication(kRootFS, rootPath, message);
        if (library < 0) return NO;
    }
    BOOL launched = LaunchRootExecutable("custom-path", rootPath,
        "/var/mobile/Library/Logs/CustomApp.host.log", 30.0,
        documentOpenPending, userImport, message, workspacePanel);
    if (library >= 0) close(library);
    return launched;
}

static BOOL LaunchAllowedApp(const char *identifier, BOOL documentOpenPending,
                             NSString **message) {
    if (identifier && strcmp(identifier, "vscode") == 0)
        return LaunchVSCode(documentOpenPending, message);
    if (identifier && strcmp(identifier, "maps") == 0)
        return LaunchMapsViaUIKitCarrier(message);
    if (identifier && strcmp(identifier, "weather") == 0)
        return LaunchWeatherViaUIKitCarrier(message);
    if (identifier && strcmp(identifier, "steam") == 0)
        return LaunchSteam(YES, message);
    if (identifier && strcmp(identifier, MACWS_CONTROL_APP_HOI4) == 0) {
        NSString *game = ResolveExecutableRootPath(kRootFS, MACWS_HOI4_APP, message);
        if (![game isEqualToString:@MACWS_HOI4_EXECUTABLE]) {
            if (game) *message = @"钢铁雄心 IV 的主程序路径与已安装版本不匹配。";
            return NO;
        }
        return LaunchRootExecutable(identifier, game, "/var/mobile/Library/Logs/HOI4.host.log",
                                    45.0, documentOpenPending, NO, message, NULL);
    }
    if (identifier && strcmp(identifier, MACWS_CONTROL_APP_CS2) == 0)
        return LaunchCS2(NO, message);
    if (identifier && strcmp(identifier, MACWS_CONTROL_APP_CS2_ONLINE) == 0)
        return LaunchCS2(YES, message);
    if (identifier && strcmp(identifier, "asphalt") == 0)
        return LaunchAsphaltViaUIKitCarrier(message);
    const AllowedApp *app = NULL;
    for (NSUInteger i = 0; i < sizeof(kAllowedApps) / sizeof(kAllowedApps[0]); i++) {
        if (identifier && strcmp(identifier, kAllowedApps[i].identifier) == 0) {
            app = &kAllowedApps[i];
            break;
        }
    }
    if (!app) {
        *message = @"应用标识不在白名单中";
        return NO;
    }
    if (strcmp(identifier, "system-settings") == 0) {
        if (!EnsureRunningBoardSettingsBridge(message)) return NO;
        BOOL repaired = NO;
        if (!PrepareSettingsExtensions(&repaired, message)) return NO;
        if (repaired) {
            NSString *rootPath = @(app->rootPath);
            pid_t cachedPID = FindRunningRootExecutable(rootPath);
            if (!RetireRootExecutableForCatalogRefresh(
                    cachedPID, rootPath, message)) return NO;
        }
    }
    // A document is itself the opening event. An ordinary app can publish
    // its AppInput endpoint before it has any windows. Do not send a second
    // reopen event or discard a healthy windowless owner while awaiting it.
    // Finder needs its browser transaction and Settings an extension process.
    BOOL endpointOnly = documentOpenPending &&
        strcmp(identifier, "finder") != 0 &&
        strcmp(identifier, "system-settings") != 0 &&
        strcmp(identifier, "glassdemo") != 0;
    if (!LaunchRootExecutable(identifier, @(app->rootPath), app->logPath,
                              30.0, endpointOnly, NO, message, NULL)) return NO;
    if (endpointOnly) return YES;
    if (strcmp(identifier, "glassdemo") == 0) {
        *message = @"GlassDemo 窗口已就绪；从窗口列表打开后即可直接触控";
    } else {
        *message = [NSString stringWithFormat:
            @"已启动 %s，AppKit 窗口已进入 DisplayStream 列表", identifier];
    }
    return YES;
}

static NSString *ResolveImportedDocumentApplication(NSString *path,
                                                     NSString **message) {
    // Resolve inside macOS LaunchServices, not against iOS's file handlers.
    // This subprocess only resolves; it must not call hostd while hostd waits.
    NSString *output = [@"/private/tmp/macws-document-handler-"
        stringByAppendingFormat:@"%@.plist", NSUUID.UUID.UUIDString];
    NSString *hostOutput = [@(kRootFS) stringByAppendingString:output];
    int result = RunUserWorkspaceTask("resolve-document", path, output);
    NSString *application = result == 0
        ? MacWSReadDocumentHandler(kRootFS, hostOutput, path) : nil;
    (void)unlink(hostOutput.fileSystemRepresentation);
    if (!application) {
        if (message) *message = @"macOS 没有找到此文件的打开方式；导入副本仍保留在 MacWS Imports 中";
        return nil;
    }
    HostLog(@"open-in resolve document=%@ application=%@", path, application);
    return application;
}

// gActiveAppPID is UI state and can refer to an unrelated prior request.
// Look up the exact session this serialized launch just registered. Only
// production launchers that change executable may translate the guest path.
static pid_t DocumentApplicationOwner(NSString *rootPath) {
    if ([rootPath isEqualToString:@(kVSCodeBundleExecutable)])
        rootPath = @(kVSCodeExecutable);
    if ([rootPath isEqualToString:@(kSteamOuterExecutable)] ||
        [rootPath isEqualToString:@(kSteamLiveExecutable)])
        return FindRunningSteamExecutable();
    return [gApplicationSessions selectedOwnerOfExecutable:rootPath];
}

static BOOL LaunchDocumentApplication(const char *application, BOOL userImport,
                                      NSString **executable, NSString **message) {
    return LaunchRequestedPath(application, YES, userImport, message, NULL, executable);
}

static BOOL OpenDocumentsRequest(xpc_object_t request, pid_t *targetPIDOut,
                                 NSString **message) {
    const MacWSDocumentServices services = {
        .rootFS = kRootFS,
        .defaultHandler = ResolveImportedDocumentApplication,
        .launch = LaunchDocumentApplication,
        .owner = DocumentApplicationOwner,
        .waitForEndpoint = WaitForAppInputEndpoint,
        .send = SendAppInputRecord,
    };
    return MacWSDeliverDocuments(request, &services, targetPIDOut, message);
}

// UE4's Metal backend streams complete legacy MTLB archives rather than MSL.
// Ventura accepts the container at newLibraryWithData:, but iOS AGX later
// rejects a pipeline whose AIR module still targets macOS.  Translate that
// target at the library boundary in this iOS-native helper, where the device's
// real LLVM tools are available, and persist a byte-exact cache entry.  This
// is deliberately a typed Stray-only operation: no caller supplies a path or
// argv, and a failed structural conversion is returned as a real failure.
enum {
    MacWSMetalLibraryHeaderSize = 88,
    MacWSMetalLibraryMaximumSize = 1024 * 1024,
};

static uint16_t MetalReadU16(const uint8_t *bytes, size_t offset) {
    uint16_t value = 0;
    memcpy(&value, bytes + offset, sizeof(value));
    return value;
}

static uint32_t MetalReadU32(const uint8_t *bytes, size_t offset) {
    uint32_t value = 0;
    memcpy(&value, bytes + offset, sizeof(value));
    return value;
}

static uint64_t MetalReadU64(const uint8_t *bytes, size_t offset) {
    uint64_t value = 0;
    memcpy(&value, bytes + offset, sizeof(value));
    return value;
}

static uint64_t MetalFNV1a64(const uint8_t *bytes, size_t length) {
    uint64_t value = UINT64_C(1469598103934665603);
    for (size_t index = 0; index < length; index++) {
        value ^= bytes[index];
        value *= UINT64_C(1099511628211);
    }
    return value;
}

static BOOL ValidateMetalLibraryData(NSData *data, BOOL source,
                                     uint64_t *hashOut,
                                     NSString **message) {
    const uint8_t *bytes = data.bytes;
    size_t length = data.length;
    if (!bytes || length < MacWSMetalLibraryHeaderSize ||
        length > MacWSMetalLibraryMaximumSize ||
        memcmp(bytes, "MTLB", 4) != 0 ||
        MetalReadU64(bytes, 16) != length) {
        if (message) *message = @"MTLB 头或容器长度无效";
        return NO;
    }
    uint16_t platform = MetalReadU16(bytes, 4);
    uint8_t targetOS = bytes[11];
    if (source) {
        // Metal 902.1 legacy archives encode targetOS=0 and carry the
        // authoritative macOS triple inside each AIR module.  Newer macOS
        // archives use the explicit 0x81 value.  An iOS/macabi archive must
        // never enter this conversion path.
        if (platform != 0x8001 || (targetOS != 0x00 && targetOS != 0x81)) {
            if (message) *message = @"输入不是受支持的 macOS MTLB";
            return NO;
        }
    } else if (platform != 0x8001 || targetOS != 0x86) {
        if (message) *message = @"转换结果没有声明 macabi 目标";
        return NO;
    }
    static const size_t sectionOffsets[] = {24, 40, 56, 72};
    for (size_t index = 0;
         index < sizeof(sectionOffsets) / sizeof(sectionOffsets[0]); index++) {
        size_t field = sectionOffsets[index];
        uint64_t offset = MetalReadU64(bytes, field);
        uint64_t size = MetalReadU64(bytes, field + 8);
        if (offset > length || size > length - offset ||
            ((index == 0 || index == 3) &&
             (offset < MacWSMetalLibraryHeaderSize || size == 0))) {
            if (message) *message = [NSString stringWithFormat:
                @"MTLB section %zu 越界", index];
            return NO;
        }
    }
    uint64_t functionOffset = MetalReadU64(bytes, 24);
    if (functionOffset > length - sizeof(uint32_t)) {
        if (message) *message = @"MTLB function table 越界";
        return NO;
    }
    uint32_t functionCount = MetalReadU32(bytes, (size_t)functionOffset);
    if (functionCount == 0 || functionCount > 65536) {
        if (message) *message = @"MTLB function count 无效";
        return NO;
    }
    if (hashOut) *hashOut = MetalFNV1a64(bytes, length);
    return YES;
}

static BOOL EnsureMetalCompatDirectory(NSString **message) {
    struct stat status = {0};
    if (lstat(kMetalCompatWorkingDirectory, &status) != 0) {
        if (errno != ENOENT ||
            mkdir(kMetalCompatWorkingDirectory, 0700) != 0) {
            if (message) *message = [NSString stringWithFormat:
                @"无法创建 Metal 转换目录（errno=%d）", errno];
            return NO;
        }
    } else if (!S_ISDIR(status.st_mode) || S_ISLNK(status.st_mode)) {
        if (message) *message = @"Metal 转换目录类型无效";
        return NO;
    }
    if (chown(kMetalCompatWorkingDirectory, 0, 0) != 0 ||
        chmod(kMetalCompatWorkingDirectory, 0700) != 0) {
        if (message) *message = [NSString stringWithFormat:
            @"无法保护 Metal 转换目录（errno=%d）", errno];
        return NO;
    }
    return YES;
}

static BOOL WriteMetalDataAtomically(NSData *data, NSString *path,
                                     NSString **message) {
    NSString *template = [path stringByAppendingString:@".XXXXXX"];
    char temporary[PATH_MAX] = {0};
    if (![template getFileSystemRepresentation:temporary
                                      maxLength:sizeof(temporary)]) {
        if (message) *message = @"Metal 临时路径过长";
        return NO;
    }
    int descriptor = mkstemp(temporary);
    if (descriptor < 0) {
        if (message) *message = [NSString stringWithFormat:
            @"无法创建 Metal 临时文件（errno=%d）", errno];
        return NO;
    }
    BOOL ok = fchmod(descriptor, 0600) == 0;
    int savedErrno = ok ? 0 : errno;
    const uint8_t *bytes = data.bytes;
    size_t written = 0;
    while (ok && written < data.length) {
        ssize_t count = write(descriptor, bytes + written,
                              data.length - written);
        if (count > 0) {
            written += (size_t)count;
        } else if (count < 0 && errno == EINTR) {
            continue;
        } else {
            ok = NO;
            savedErrno = count < 0 ? errno : EIO;
        }
    }
    if (ok && fsync(descriptor) != 0) {
        ok = NO;
        savedErrno = errno;
    }
    if (close(descriptor) != 0 && ok) {
        ok = NO;
        savedErrno = errno;
    }
    if (ok && rename(temporary, path.fileSystemRepresentation) != 0) {
        ok = NO;
        savedErrno = errno;
    }
    if (!ok) {
        (void)unlink(temporary);
        if (message) *message = [NSString stringWithFormat:
            @"写入 Metal 转换输入失败（errno=%d）", savedErrno];
    }
    return ok;
}

// The game waits synchronously at -newLibraryWithData:error:, so a wedged
// converter must have a real upper bound.  Put the fixed converter argv in a
// fresh process group, poll the real child status, and terminate that whole
// group on timeout.  Returning 124 keeps Metal's original failure semantics;
// no library or pipeline success is fabricated.
static int RunMetalCompatCommand(const char *const argv[],
                                 NSTimeInterval timeout) {
    posix_spawn_file_actions_t actions;
    int error = posix_spawn_file_actions_init(&actions);
    if (error != 0) return 128 + error;
    int logFD = open(kMetalCompatLog,
                     O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0644);
    if (logFD >= 0) {
        (void)posix_spawn_file_actions_adddup2(
            &actions, logFD, STDOUT_FILENO);
        (void)posix_spawn_file_actions_adddup2(
            &actions, logFD, STDERR_FILENO);
        (void)posix_spawn_file_actions_addclose(&actions, logFD);
    }
    posix_spawnattr_t attributes;
    error = posix_spawnattr_init(&attributes);
    BOOL attributesInitialized = error == 0;
    if (error == 0)
        error = posix_spawnattr_setflags(&attributes,
                                         POSIX_SPAWN_SETPGROUP);
    if (error == 0)
        error = posix_spawnattr_setpgroup(&attributes, 0);
    pid_t pid = 0;
    if (error == 0) {
        error = posix_spawn(&pid, argv[0], &actions, &attributes,
                            (char *const *)argv, environ);
    }
    if (attributesInitialized) posix_spawnattr_destroy(&attributes);
    posix_spawn_file_actions_destroy(&actions);
    if (logFD >= 0) close(logFD);
    if (error != 0) {
        HostLog(@"metal-retarget spawn failed executable=%s error=%d (%s)",
                argv[0], error, strerror(error));
        return 128 + error;
    }

    HostLog(@"metal-retarget spawned pid=%d executable=%s timeout=%.1fs",
            pid, argv[0], timeout);
    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:timeout];
    int status = 0;
    for (;;) {
        pid_t waited = waitpid(pid, &status, WNOHANG);
        if (waited == pid) break;
        if (waited < 0 && errno != EINTR) return 127;
        if (deadline.timeIntervalSinceNow <= 0) {
            HostLog(@"metal-retarget timeout pid=%d executable=%s",
                    pid, argv[0]);
            (void)kill(-pid, SIGTERM);
            NSDate *termDeadline =
                [NSDate dateWithTimeIntervalSinceNow:0.5];
            do {
                waited = waitpid(pid, &status, WNOHANG);
                if (waited == pid) return 124;
                usleep(20000);
            } while (termDeadline.timeIntervalSinceNow > 0);
            (void)kill(-pid, SIGKILL);
            while (waitpid(pid, &status, 0) < 0 && errno == EINTR) {}
            return 124;
        }
        usleep(20000);
    }
    if (WIFEXITED(status)) return WEXITSTATUS(status);
    if (WIFSIGNALED(status)) return 128 + WTERMSIG(status);
    return 126;
}

static pid_t ControlRequestPeerPID(xpc_object_t request) {
    xpc_connection_t peer = xpc_dictionary_get_remote_connection(request);
    if (!peer) return 0;
    typedef pid_t (*ConnectionGetPID)(xpc_connection_t);
    static ConnectionGetPID getPID;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        getPID = (ConnectionGetPID)dlsym(
            RTLD_DEFAULT, "xpc_connection_get_pid");
    });
    return getPID ? getPID(peer) : 0;
}

// Notes 16.3 returns a real callback-scoped NSURL, but the Host's direct
// open(2) receives EPERM even while the URL exists.  Runtime-confirmed via
// /var/mobile/Library/Logs/MacWSHost.log at 1789057282.681 and
// 1789057285.296.  Keep the privilege boundary at the upstream file-open:
// only the exact native MacWSHost executable may request a copy, the source
// must be a regular file below an iOS data/group container, and the new file
// must be created below the fixed MacWS Imports root with O_NOFOLLOW|O_EXCL.
// This preserves the provider's bytes and filename; it does not fabricate a
// successful representation when the real source cannot be opened.
static BOOL MacWSProviderSourcePathAllowed(NSString *path) {
    if (![path isKindOfClass:NSString.class] || path.length == 0 ||
        ![path isAbsolutePath]) return NO;
    NSString *standard = path.stringByStandardizingPath;
    for (NSString *root in @[@"/private/var/mobile/Containers",
                              @"/var/mobile/Containers"]) {
        if ([standard hasPrefix:[root stringByAppendingString:@"/"]])
            return YES;
    }
    return NO;
}

static BOOL MacWSProviderDestinationPathAllowed(NSString *path) {
    if (![path isKindOfClass:NSString.class] || path.length == 0 ||
        ![path isAbsolutePath]) return NO;
    NSString *standard = path.stringByStandardizingPath;
    NSString *root = [@(kProviderImportRoot).stringByStandardizingPath
        stringByAppendingString:@"/"];
    return [standard hasPrefix:root];
}

static BOOL CopyProviderFileForHost(NSString *sourcePath,
                                    NSString *destinationPath,
                                    uint64_t *copiedBytes,
                                    NSString **message) {
    if (!MacWSProviderSourcePathAllowed(sourcePath) ||
        !MacWSProviderDestinationPathAllowed(destinationPath)) {
        if (message) *message = @"提供器暂存路径不在允许范围内";
        return NO;
    }

    char resolvedSource[PATH_MAX] = {0};
    if (!realpath(sourcePath.fileSystemRepresentation, resolvedSource)) {
        if (message) *message = [NSString stringWithFormat:
            @"无法验证提供器源文件（errno=%d）", errno];
        return NO;
    }
    NSString *resolvedSourcePath = [NSString stringWithUTF8String:
        resolvedSource];
    if (!MacWSProviderSourcePathAllowed(resolvedSourcePath)) {
        if (message) *message = @"提供器源文件越过 iOS 容器目录";
        return NO;
    }

    NSString *parentPath = destinationPath.stringByDeletingLastPathComponent;
    char resolvedParent[PATH_MAX] = {0};
    char resolvedRoot[PATH_MAX] = {0};
    if (!realpath(parentPath.fileSystemRepresentation, resolvedParent) ||
        !realpath(kProviderImportRoot, resolvedRoot)) {
        if (message) *message = @"无法验证提供器暂存目录";
        return NO;
    }
    size_t rootLength = strlen(resolvedRoot);
    if (strncmp(resolvedParent, resolvedRoot, rootLength) != 0 ||
        resolvedParent[rootLength] != '/') {
        if (message) *message = @"提供器暂存目录越过固定导入根目录";
        return NO;
    }

    int sourceFD = open(resolvedSource,
                        O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (sourceFD < 0) {
        if (message) *message = [NSString stringWithFormat:
            @"无法读取提供器文件（errno=%d）", errno];
        return NO;
    }
    struct stat sourceStat = {0};
    if (fstat(sourceFD, &sourceStat) != 0 ||
        !S_ISREG(sourceStat.st_mode) || sourceStat.st_size < 0) {
        int savedErrno = errno ?: EINVAL;
        close(sourceFD);
        if (message) *message = [NSString stringWithFormat:
            @"提供器文件类型或大小不受支持（errno=%d）", savedErrno];
        return NO;
    }

    int destinationFD = open(destinationPath.fileSystemRepresentation,
        O_RDWR | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (destinationFD < 0) {
        int savedErrno = errno;
        close(sourceFD);
        if (message) *message = [NSString stringWithFormat:
            @"无法创建提供器暂存文件（errno=%d）", savedErrno];
        return NO;
    }

    uint64_t total = 0;
    BOOL copied = MacWSCopyStableRegularFile(sourceFD, destinationFD, &total) == 0;
    // The root staging fallback creates the same private copy that Host
    // would have created as mobile. Transfer only our newly created file,
    // via its descriptor, after the source and destination hashes agree.
    if (copied && fchown(destinationFD, 501, 501) != 0) copied = NO;
    int savedErrno = copied ? 0 : errno;
    if (close(destinationFD) != 0 && copied) {
        copied = NO;
        savedErrno = errno;
    }
    close(sourceFD);
    if (!copied) {
        unlink(destinationPath.fileSystemRepresentation);
        if (message) *message = [NSString stringWithFormat:
            @"复制提供器文件失败（errno=%d）", savedErrno ?: EIO];
        return NO;
    }
    if (copiedBytes) *copiedBytes = total;
    if (message) *message = @"提供器文件已暂存";
    return YES;
}

static void ServeProviderFileRequest(xpc_object_t request) {
    pid_t peerPID = ControlRequestPeerPID(request);
    NSString *peerPath = RootExecutablePathForPID(peerPID);
    if (peerPID <= 1 || ![peerPath isEqualToString:@(kMacWSHostExecutable)]) {
        ReplyResult(request, NO, @"调用者不是 MacWSHost", nil);
        HostLog(@"provider-stage rejected peer=%d path=%@", peerPID,
                peerPath ?: @"(unknown)");
        return;
    }
    const char *source = xpc_dictionary_get_string(
        request, MACWS_CONTROL_KEY_PROVIDER_SOURCE_PATH);
    const char *destination = xpc_dictionary_get_string(
        request, MACWS_CONTROL_KEY_PROVIDER_DESTINATION_PATH);
    NSString *sourcePath = source ? [NSString stringWithUTF8String:source] : nil;
    NSString *destinationPath = destination
        ? [NSString stringWithUTF8String:destination] : nil;
    uint64_t copiedBytes = 0;
    NSString *message = nil;
    BOOL copied = CopyProviderFileForHost(
        sourcePath, destinationPath, &copiedBytes, &message);
    HostLog(@"provider-stage peer=%d source=%@ destination=%@ bytes=%llu result=%@ message=%@",
            peerPID, sourcePath ?: @"(nil)",
            destinationPath ?: @"(nil)",
            (unsigned long long)copiedBytes,
            copied ? @"ok" : @"failed", message ?: @"");
    ReplyResult(request, copied, message, ^(xpc_object_t reply) {
        xpc_dictionary_set_uint64(reply, "copied_bytes", copiedBytes);
    });
}

static NSData *LoadCachedMetalReplacement(size_t sourceLength,
                                          uint64_t sourceHash,
                                          uint64_t *replacementHashOut,
                                          NSString **message) {
    NSString *stem = [NSString stringWithFormat:@"%zu-%016llx",
                      sourceLength, (unsigned long long)sourceHash];
    NSString *libraryPath = [@(kMetalCompatExactDirectory)
        stringByAppendingPathComponent:[stem stringByAppendingString:
            @".metallib"]];
    NSString *metadataPath = [@(kMetalCompatExactDirectory)
        stringByAppendingPathComponent:[stem stringByAppendingString:@".meta"]];
    struct stat libraryStatus = {0}, metadataStatus = {0};
    if (stat(libraryPath.fileSystemRepresentation, &libraryStatus) != 0 ||
        stat(metadataPath.fileSystemRepresentation, &metadataStatus) != 0 ||
        libraryStatus.st_uid != 0 || metadataStatus.st_uid != 0 ||
        !S_ISREG(libraryStatus.st_mode) || !S_ISREG(metadataStatus.st_mode) ||
        (libraryStatus.st_mode & (S_IWGRP | S_IWOTH)) != 0 ||
        (metadataStatus.st_mode & (S_IWGRP | S_IWOTH)) != 0) {
        return nil;
    }
    NSString *metadata = ReadSmallTextFile(
        metadataPath.fileSystemRepresentation, 128);
    unsigned long long expectedHash = 0;
    unsigned long long expectedLength = 0;
    char trailing = 0;
    if (sscanf(metadata.UTF8String ?: "", "%llu %llx %c",
               &expectedLength, &expectedHash, &trailing) != 2 ||
        expectedLength < MacWSMetalLibraryHeaderSize ||
        expectedLength > MacWSMetalLibraryMaximumSize ||
        libraryStatus.st_size != (off_t)expectedLength) {
        if (message) *message = @"Metal 精确缓存 metadata 无效";
        return nil;
    }
    NSData *replacement = [NSData dataWithContentsOfFile:libraryPath];
    uint64_t observedHash = 0;
    NSString *validationMessage = nil;
    if (!ValidateMetalLibraryData(replacement, NO, &observedHash,
                                  &validationMessage) ||
        observedHash != (uint64_t)expectedHash) {
        if (message) *message = validationMessage ?:
            @"Metal 精确缓存哈希不匹配";
        return nil;
    }
    if (replacementHashOut) *replacementHashOut = observedHash;
    return replacement;
}

static NSData *ConvertAndCacheMetalLibrary(NSData *source,
                                           uint64_t sourceHash,
                                           uint64_t *replacementHashOut,
                                           BOOL *cacheHitOut,
                                           NSString **message) {
    NSData *cached = LoadCachedMetalReplacement(
        source.length, sourceHash, replacementHashOut, nil);
    if (cached) {
        if (cacheHitOut) *cacheHitOut = YES;
        return cached;
    }
    if (cacheHitOut) *cacheHitOut = NO;
    if (!EnsureMetalCompatDirectory(message)) return nil;
    const char *required[] = {
        kProcursusPython, kMetalCompatConverter, kMetalCompatInstaller,
        kLLVM16Dis, kLLVM16As,
    };
    for (size_t index = 0;
         index < sizeof(required) / sizeof(required[0]); index++) {
        if (access(required[index], index == 0 || index >= 3 ? X_OK : R_OK)
                != 0) {
            if (message) *message = [NSString stringWithFormat:
                @"Metal 转换依赖缺失：%s", required[index]];
            return nil;
        }
    }

    NSString *sourceName = [NSString stringWithFormat:
        @"macws_mtl_data_0000_%016llx.bin",
        (unsigned long long)sourceHash];
    NSString *sourcePath = [@(kMetalCompatWorkingDirectory)
        stringByAppendingPathComponent:sourceName];
    NSString *outputPath = [@(kMetalCompatWorkingDirectory)
        stringByAppendingPathComponent:[NSString stringWithFormat:
            @"%zu-%016llx.converted.metallib", source.length,
            (unsigned long long)sourceHash]];
    (void)unlink(outputPath.fileSystemRepresentation);
    if (!WriteMetalDataAtomically(source, sourcePath, message)) return nil;

    const char *convert[] = {
        kProcursusPython, kMetalCompatConverter,
        sourcePath.fileSystemRepresentation,
        outputPath.fileSystemRepresentation,
        "--llvm-dis", kLLVM16Dis,
        "--llvm-as", kLLVM16As,
        "--target-triple", "air64-apple-ios19.0.0-macabi",
        "--container-target", "macabi",
        "--target-major", "19",
        "--target-minor", "0",
        // Apply only lowerings whose complete, registered AIR/LLVM call shape
        // is present.  Runtime A/B for Stray's scene-transition pipeline
        // proved that target retargeting alone leaves a fixed 24-byte memset
        // which iOS 16 AGX rejects, while the equivalent three i64 stores
        // build with the unchanged descriptor.  Unknown shapes still fail
        // closed in the converter.
        "--auto-lower-known-air",
        NULL,
    };
    int conversionResult = RunMetalCompatCommand(convert, 20.0);
    if (conversionResult != 0) {
        if (message) *message = [NSString stringWithFormat:
            @"MTLB 转换失败（退出码 %d）", conversionResult];
        (void)unlink(sourcePath.fileSystemRepresentation);
        (void)unlink(outputPath.fileSystemRepresentation);
        return nil;
    }
    const char *install[] = {
        kProcursusPython, kMetalCompatInstaller,
        sourcePath.fileSystemRepresentation,
        "--prebuilt-replacement", outputPath.fileSystemRepresentation,
        NULL,
    };
    int installResult = RunMetalCompatCommand(install, 10.0);
    (void)unlink(sourcePath.fileSystemRepresentation);
    (void)unlink(outputPath.fileSystemRepresentation);
    if (installResult != 0) {
        if (message) *message = [NSString stringWithFormat:
            @"MTLB 精确缓存安装失败（退出码 %d）", installResult];
        return nil;
    }
    NSData *replacement = LoadCachedMetalReplacement(
        source.length, sourceHash, replacementHashOut, message);
    if (!replacement && message && !*message)
        *message = @"MTLB 转换完成但精确缓存验证失败";
    return replacement;
}

static void ServeMetalLibraryRetargetRequest(xpc_object_t request) {
    pid_t peerPID = ControlRequestPeerPID(request);
    NSString *peerPath = RootExecutablePathForPID(peerPID);
    struct stat probeStatus = {0};
    BOOL productionPeer =
        [peerPath isEqualToString:@(kStrayExecutable)];
    BOOL diagnosticPeer =
        [peerPath isEqualToString:@(kMetalCompatProbeExecutable)] &&
        stat(kMetalCompatProbeExecutable, &probeStatus) == 0 &&
        S_ISREG(probeStatus.st_mode) && probeStatus.st_uid == 0 &&
        (probeStatus.st_mode & (S_IWGRP | S_IWOTH)) == 0;
    if (peerPID <= 1 || (!productionPeer && !diagnosticPeer)) {
        ReplyResult(request, NO, @"调用者不是受支持的 Stray 进程", nil);
        HostLog(@"metal-retarget rejected peer=%d path=%@", peerPID,
                peerPath ?: @"(unknown)");
        return;
    }
    size_t sourceLength = 0;
    const void *sourceBytes = xpc_dictionary_get_data(
        request, MACWS_CONTROL_KEY_METAL_LIBRARY, &sourceLength);
    NSData *source = sourceBytes && sourceLength
        ? [NSData dataWithBytes:sourceBytes length:sourceLength] : nil;
    uint64_t sourceHash = 0;
    NSString *message = nil;
    if (!ValidateMetalLibraryData(source, YES, &sourceHash, &message)) {
        ReplyResult(request, NO, message ?: @"MTLB 输入无效", nil);
        return;
    }
    uint64_t claimedLength = xpc_dictionary_get_uint64(
        request, MACWS_CONTROL_KEY_SOURCE_LENGTH);
    uint64_t claimedHash = xpc_dictionary_get_uint64(
        request, MACWS_CONTROL_KEY_SOURCE_HASH);
    if (claimedLength != sourceLength || claimedHash != sourceHash) {
        ReplyResult(request, NO, @"MTLB 请求身份与字节不匹配", nil);
        return;
    }
    CFAbsoluteTime began = CFAbsoluteTimeGetCurrent();
    uint64_t replacementHash = 0;
    BOOL cacheHit = NO;
    NSData *replacement = ConvertAndCacheMetalLibrary(
        source, sourceHash, &replacementHash, &cacheHit, &message);
    double elapsedMS = (CFAbsoluteTimeGetCurrent() - began) * 1000.0;
    BOOL ok = replacement != nil;
    HostLog(@"metal-retarget peer=%d kind=%@ source=%zu/%016llx result=%@ "
            "replacement=%lu/%016llx cache=%@ elapsed-ms=%.3f message=%@",
            peerPID, productionPeer ? @"stray" : @"diagnostic",
            sourceLength, (unsigned long long)sourceHash,
            ok ? @"ok" : @"failed", (unsigned long)replacement.length,
            (unsigned long long)replacementHash,
            cacheHit ? @"hit" : @"converted", elapsedMS, message ?: @"");
    ReplyResult(request, ok, ok ? @"MTLB 已转换为 macabi" : message,
                ^(xpc_object_t reply) {
        xpc_dictionary_set_uint64(reply, MACWS_CONTROL_KEY_SOURCE_LENGTH,
                                  sourceLength);
        xpc_dictionary_set_uint64(reply, MACWS_CONTROL_KEY_SOURCE_HASH,
                                  sourceHash);
        xpc_dictionary_set_bool(reply, "cache_hit", cacheHit);
        xpc_dictionary_set_double(reply, "elapsed_ms", elapsedMS);
        if (!replacement) return;
        xpc_dictionary_set_uint64(
            reply, MACWS_CONTROL_KEY_REPLACEMENT_LENGTH,
            replacement.length);
        xpc_dictionary_set_uint64(
            reply, MACWS_CONTROL_KEY_REPLACEMENT_HASH, replacementHash);
        xpc_dictionary_set_data(reply, MACWS_CONTROL_KEY_METAL_LIBRARY,
                                replacement.bytes, replacement.length);
    });
}

static void ServeHostGPURecoveryRequest(xpc_object_t request) {
    pid_t peerPID = ControlRequestPeerPID(request);
    const char *domain = xpc_dictionary_get_string(request, "error_domain");
    // MTLCommandBufferErrorAccessRevoked is 4 on iPadOS 16. A new Host
    // process is required after the kernel rejects all of its submissions.
    if (peerPID <= 1 ||
        ![RootExecutablePathForPID(peerPID) isEqualToString:@(kMacWSHostExecutable)] ||
        !domain || strcmp(domain, "MTLCommandBufferErrorDomain") != 0 ||
        xpc_dictionary_get_int64(request, "error_code") != 4) {
        ReplyResult(request, NO, @"显示恢复请求身份或错误类型无效", nil);
        return;
    }
    static CFAbsoluteTime lastRecovery = 0;
    CFAbsoluteTime now = CFAbsoluteTimeGetCurrent();
    if (lastRecovery && now - lastRecovery < 60.0) {
        ReplyResult(request, NO, @"GPU 再次拒绝提交，请重新打开 macPad 并查看诊断日志", nil);
        return;
    }
    lastRecovery = now;
    HostLog(@"host-gpu-recovery accepted peer=%d error=SubmissionsIgnored", peerPID);
    ReplyResult(request, YES, @"正在恢复 macPad 显示连接", nil);
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 200 * NSEC_PER_MSEC),
                   gControlQueue, ^{
        if (![RootExecutablePathForPID(peerPID) isEqualToString:@(kMacWSHostExecutable)])
            return;
        if (kill(peerPID, SIGTERM) != 0) {
            HostLog(@"host-gpu-recovery terminate-failed peer=%d errno=%d", peerPID, errno);
            return;
        }
        for (unsigned attempt = 0; attempt < 40; attempt++) {
            if (![RootExecutablePathForPID(peerPID) isEqualToString:@(kMacWSHostExecutable)])
                break;
            if (attempt == 20 && kill(peerPID, SIGKILL) != 0 && errno != ESRCH) {
                HostLog(@"host-gpu-recovery kill-failed peer=%d errno=%d", peerPID, errno);
                return;
            }
            usleep(50000);
        }
        if ([RootExecutablePathForPID(peerPID) isEqualToString:@(kMacWSHostExecutable)]) {
            HostLog(@"host-gpu-recovery terminate-pending peer=%d", peerPID);
            return;
        }
        const char *open[] = {
            "/var/jb/usr/bin/sudo", "-n", "-u", "mobile", "--",
            "/var/jb/usr/bin/uiopen", "--url", "macwshost://enter-workspace", NULL
        };
        int result = RunCommand(open, YES);
        HostLog(@"host-gpu-recovery reopened previous=%d result=%d", peerPID, result);
    });
}

// Keep diagnostic waits away from the GUI queue. Do not toggle gBusy or
// change startup, foreground ownership or repair state for a read-only test.
static void ServeSessionCheck(xpc_object_t request) {
    MacWSProcessGeneration owner = MacWSReadProcessGeneration(ControlRequestPeerPID(request));
    xpc_object_t mode = xpc_dictionary_get_value(request, MACWS_CONTROL_KEY_CHECK_MODE);
    xpc_object_t image = xpc_dictionary_get_value(request, MACWS_CONTROL_KEY_CHECK_IMAGE);
    if (owner.uid != 501 || !CheckLaunchIdentity(owner, @(kMacWSHostExecutable), NULL) ||
        (image && xpc_get_type(image) != XPC_TYPE_BOOL) ||
        !mode || xpc_get_type(mode) != XPC_TYPE_STRING) {
        ReplyResult(request, NO, @"invalid", nil);
        return;
    }
    const char *choice = xpc_string_get_string_ptr(mode);
    BOOL online = choice && strcmp(choice, "network") == 0;
    BOOL checkImage = image && xpc_bool_get_value(image);
    if (!choice || strlen(choice) != xpc_string_get_length(mode) ||
            (!online && strcmp(choice, "local"))) {
        ReplyResult(request, NO, @"invalid", nil);
        return;
    }
    static _Atomic bool running;
    static NSTimeInterval nextStart;
    if (atomic_exchange(&running, true)) {
        ReplyResult(request, NO, @"busy", nil);
        return;
    }
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        @autoreleasepool {
            __block MacWSProcessGeneration server = {0};
            BOOL complete = NO;
            NSString *summary = MacWSRunSessionChecks(online, checkImage, ^NSString *{
                if (!CheckLaunchIdentity(owner, @(kMacWSHostExecutable), NULL)) return @"unavailable";
                if (atomic_load(&gWorkspaceSleeping) || !access(kWorkspaceSleepState, F_OK))
                    return @"sleeping";
                if (NSProcessInfo.processInfo.thermalState != NSProcessInfoThermalStateNominal)
                    return @"thermal";
                os_unfair_lock_lock(&gStateLock);
                BOOL busy = gBusy || gStartupOperationActive || gStartupRetryAvailable;
                os_unfair_lock_unlock(&gStateLock);
                if (busy) return @"busy";
                if (server.pid) {
                    return MacWSSameProcess(server, MacWSReadProcessGeneration(server.pid))
                        ? nil : @"unavailable";
                }
                NSTimeInterval now = NSProcessInfo.processInfo.systemUptime;
                if (now < nextStart) return @"cooldown";
                MacWSWorkspaceJobs jobs;
                if (!RootFSReady() || !MacWSReadWorkspaceJobs(kLaunchctl, &jobs) ||
                    !MacWSWorkspaceJobsLive(jobs) || !IsSocket(kInputSocket) ||
                    !IsSocket(kVNCPointerProxySocket)) return @"unavailable";
                server = MacWSReadProcessGeneration(jobs.server);
                if (!server.pid) return @"unavailable";
                nextStart = now + 30;
                return nil;
            }, ^int(const char *operation, NSString *argument) {
                return RunUserWorkspaceTask(operation, argument, nil);
            }, &complete);
            atomic_store(&running, false);
            ReplyResult(request, complete, summary, nil);
        }
    });
}

static void ServeRequest(xpc_object_t request) {
    if (xpc_get_type(request) != XPC_TYPE_DICTIONARY) return;
    const char *op = xpc_dictionary_get_string(request, MACWS_CONTROL_KEY_OP);
    if (!op) {
        ReplyResult(request, NO, @"缺少操作类型", nil);
        return;
    }
    if (MacWSHandleSteamIPC(request, op)) return;
    if (strcmp(op, MACWS_CONTROL_OP_CHECK_SESSION) == 0) {
        ServeSessionCheck(request);
        return;
    }
    if (strcmp(op, MACWS_CONTROL_OP_STATUS) == 0) {
        ReplyResult(request, YES, @"状态已刷新", ^(xpc_object_t reply) { AddStatus(reply); });
        return;
    }
    if (strcmp(op, MACWS_CONTROL_OP_RECOVER_HOST_GPU) == 0) {
        dispatch_async(gControlQueue, ^{
            ServeHostGPURecoveryRequest(request);
        });
        return;
    }
    if (strcmp(op, MACWS_CONTROL_OP_LOGS) == 0) {
        ReplyResult(request, YES, @"日志已刷新", ^(xpc_object_t reply) {
            SetString(reply, "hostd_log", TailFile(kLogPath, 32768));
            SetString(reply, "windowserver_log", TailFile("/var/jb/var/mobile/WindowServer.err", 32768));
            SetString(reply, "input_log", TailFile("/var/jb/var/mobile/macwsinputd.err", 16384));
            SetString(reply, "postinst_log", TailFile("/var/jb/var/mobile/postinst.log", 16384));
        });
        return;
    }
    if (strcmp(op, MACWS_CONTROL_OP_RESOLVE_HOST) == 0) {
        ReplyHostResolution(request);
        return;
    }
    if (strcmp(op, MACWS_CONTROL_OP_RETARGET_METAL_LIBRARY) == 0) {
        dispatch_async(gMetalCompatQueue, ^{
            @autoreleasepool {
                ServeMetalLibraryRetargetRequest(request);
            }
        });
        return;
    }
    if (strcmp(op, MACWS_CONTROL_OP_STAGE_PROVIDER_FILE) == 0) {
        dispatch_async(gProviderFileQueue, ^{
            @autoreleasepool {
                ServeProviderFileRequest(request);
            }
        });
        return;
    }

    dispatch_async(gControlQueue, ^{
        os_unfair_lock_lock(&gStateLock);
        BOOL alreadyBusy = gBusy;
        if (!alreadyBusy) gBusy = YES;
        os_unfair_lock_unlock(&gStateLock);
        if (alreadyBusy) {
            ReplyResult(request, NO, @"另一项系统操作正在执行", ^(xpc_object_t reply) { AddStatus(reply); });
            return;
        }

        NSString *message = @"不支持的操作";
        BOOL ok = NO;
        pid_t launchedAppPID = 0;
        BOOL workspacePanel = NO;
        NSString *failedBundle = nil;
        if (strcmp(op, MACWS_CONTROL_OP_START) == 0) {
            os_unfair_lock_lock(&gStateLock);
            gStartupOperationActive = YES;
            gStartupRetryAvailable = NO;
            gStartupBeganAt = time(NULL);
            os_unfair_lock_unlock(&gStateLock);
            BOOL experimental = xpc_dictionary_get_bool(request, MACWS_CONTROL_KEY_EXPERIMENTAL);
            ok = StartOrReuseWorkspace(experimental, &message);
            os_unfair_lock_lock(&gStateLock);
            gStartupOperationActive = NO;
            gStartupRetryAvailable = !ok;
            os_unfair_lock_unlock(&gStateLock);
        } else if (strcmp(op, MACWS_CONTROL_OP_STOP) == 0) {
            SetState(YES, @"停止 macOS GUI…", @"");
            ok = StopGUI(&message);
        } else if (strcmp(op, MACWS_CONTROL_OP_REPAIR) == 0) {
            SetState(YES, @"停止工作区并修复启动环境…", @"");
            if (JobHasPID(kWindowServerLabel, NULL)) {
                NSString *stopMessage = nil;
                if (!StopGUI(&stopMessage)) {
                    message = [NSString stringWithFormat:@"修复前无法安全停止工作区：%@",
                               stopMessage ?: @"未知错误"];
                    SetState(NO, @"操作失败", message);
                    ReplyResult(request, NO, message,
                                ^(xpc_object_t reply) { AddStatus(reply); });
                    return;
                }
            }
            SetState(YES, @"重新签名并恢复信任缓存…", @"");
            const char *argv[] = {kBash, kPostinst, NULL};
            int rc = access(kPostinst, R_OK) == 0 ? RunCommand(argv, YES) : 127;
            ok = rc == 0;
            message = ok ? @"启动环境修复完成" :
                [NSString stringWithFormat:@"环境修复失败（退出码 %d）", rc];
        } else if (strcmp(op, MACWS_CONTROL_OP_REPAIR_DESKTOP) == 0) {
            // This is intentionally distinct from the full environment
            // repair above.  The script keeps WindowServer and ordinary app
            // PIDs alive, then rebuilds only the login-session services that
            // own icons, Dock/Spaces, wallpaper and the menu extras.
            SetState(YES, @"保留应用并修复桌面服务…", @"");
            BOOL windowServerWasRunning =
                JobHasPID(kWindowServerLabel, NULL);
            int rc = 0;
            BOOL escalated = NO;
            BOOL minimalRebuild = NO;
            if (!windowServerWasRunning) {
                // Runtime-confirmed via MacWSDesktopRepair.log:174-177 on
                // 2026-08-23: after an escalated rebuild stopped the damaged
                // generation but its replacement failed preflight, every
                // later Repair Desktop request called the in-place script
                // again.  That script correctly returned "requires a running
                // WindowServer", but hostd treated the typed offline state as
                // a terminal rc=1 and left the button unable to recover the
                // workspace.  A stopped desktop has no application PIDs to
                // preserve, so enter the same production StartGUI transaction
                // used by the primary button and require all of its service
                // endpoint witnesses before reporting success.
                SetState(YES, @"桌面会话离线，正在完整恢复…", @"");
                NSString *startMessage = nil;
                ok = StartGUI(NO, &startMessage);
                message = ok
                    ? @"macOS 桌面会话已重新启动；Dock、桌布、菜单服务与最终合成已恢复"
                    : [NSString stringWithFormat:
                        @"桌面会话离线且恢复失败：%@",
                        startMessage ?: @"启动失败"];
            } else {
                const char *argv[] = {kBash, kGUI, "repair-desktop", NULL};
                rc = RunCommandToLog(argv, YES, kDesktopRepairLogPath);
                escalated = rc == 2;
                if (escalated) {
                    // The in-place path proved its service PIDs but did not
                    // get a fresh WindowServer-owned final-composite witness.
                    // Keeping that generation alive would knowingly return
                    // the Host to a window-layer fallback that cannot
                    // reproduce Dock/menu materials. Escalate only on this
                    // typed result; ordinary script failures never trigger a
                    // broader teardown.
                    SetState(YES, @"最终合成无响应，正在快速切换显示会话…", @"");
                    const char *rebuildArgv[] = {
                        kBash, kGUI, "rebuild-desktop-session",
                        "--no-terminal", "--no-vnc", NULL,
                    };
                    int rebuildRC = RunCommandToLog(
                        rebuildArgv, YES, kDesktopRepairLogPath);
                    minimalRebuild = rebuildRC == 0;
                    if (minimalRebuild) {
                        ok = YES;
                        message = @"最终合成曾失去响应；已快速切换 WindowServer 显示会话并验证 Dock、毛玻璃和输入";
                    } else {
                        // The bounded session-only path changes neither the
                        // persistent LaunchServices catalog nor trust state.
                        // Fall back to the full production transaction only
                        // when its real pixel/input postconditions fail.
                        SetState(YES, @"快速切换失败，正在完整恢复桌面…", @"");
                        NSString *stopMessage = nil;
                        NSString *startMessage = nil;
                        BOOL stopped = StopGUI(&stopMessage);
                        BOOL started = stopped && StartGUI(NO,
                                                           &startMessage);
                        ok = stopped && started;
                        message = ok
                            ? @"快速切换未通过验证；已完成全量桌面恢复"
                            : [NSString stringWithFormat:
                                @"桌面最终合成恢复失败：%@",
                                stopped ? (startMessage ?: @"启动失败")
                                        : (stopMessage ?: @"停止失败")];
                    }
                } else {
                    ok = rc == 0;
                    message = ok
                        ? @"Dock、图标、桌布、菜单服务与最终合成已验证；当前应用已保留"
                        : [NSString stringWithFormat:
                            @"桌面修复失败（退出码 %d），请查看诊断日志", rc];
                }
            }
            HostLog(@"desktop-repair result=%@ rc=%d recovery=%s log=%s",
                    ok ? (!windowServerWasRunning ? @"started-offline" :
                          (escalated ? (minimalRebuild ? @"rebuilt-session" : @"rebuilt-full") : @"ready")) : @"failed",
                    rc,
                    escalated ? (minimalRebuild ? "session" : "full") : "in-place",
                    kDesktopRepairLogPath);
        } else if (strcmp(op, MACWS_CONTROL_OP_RECOVER) == 0) {
            SetState(YES, @"执行安全恢复…", @"");
            ok = StopGUI(&message);
        } else if (strcmp(op, MACWS_CONTROL_OP_LAUNCH_APP) == 0) {
            const char *app = xpc_dictionary_get_string(request, MACWS_CONTROL_KEY_APP_ID);
            if (app && strcmp(app, MACWS_CONTROL_APP_CS2_ONLINE) == 0 &&
                ![RootExecutablePathForPID(ControlRequestPeerPID(request))
                    isEqualToString:@(kMacWSHostExecutable)]) {
                message = @"请在 macPad 控制中心确认启动联机测试";
            } else {
                SetState(YES, @"启动 macOS 应用…", @"");
                ok = LaunchAllowedApp(app, NO, &message);
                if (!ok) failedBundle = ShortcutBundleForInspection(app);
            }
            if (ok) {
                os_unfair_lock_lock(&gStateLock);
                launchedAppPID = gActiveAppPID;
                os_unfair_lock_unlock(&gStateLock);
            }
        } else if (strcmp(op, MACWS_CONTROL_OP_OPEN_DOCUMENTS) == 0) {
            SetState(YES, @"正在打开 macOS 文稿…", @"");
            ok = OpenDocumentsRequest(request, &launchedAppPID, &message);
        } else if (strcmp(op, MACWS_CONTROL_OP_OPEN_WEB_URL) == 0) {
            SetState(YES, @"正在用 VS Code 打开网页…", @"");
            ok = OpenWebURLRequest(request, &launchedAppPID, &message);
        } else if (strcmp(op, MACWS_CONTROL_OP_LAUNCH_PATH) == 0) {
            SetState(YES, @"启动 macOS 路径…", @"");
            ok = LaunchRequestedPath(
                xpc_dictionary_get_string(request, MACWS_CONTROL_KEY_APP_PATH),
                xpc_dictionary_get_bool(
                    request, MACWS_CONTROL_KEY_DOCUMENT_OPEN_PENDING), NO,
                &message, &workspacePanel, NULL);
            if (ok) {
                os_unfair_lock_lock(&gStateLock);
                launchedAppPID = gActiveAppPID;
                os_unfair_lock_unlock(&gStateLock);
            }
        } else if (strcmp(op, MACWS_CONTROL_OP_CAPTURE) == 0) {
            SetState(YES, @"请求刷新共享帧…", @"");
            int wsPID = 0;
            uint64_t generation = 0;
            ok = JobHasPID(kWindowServerLabel, &wsPID) &&
                 (generation = ArmCapture()) != 0 &&
                 WaitForCapture(wsPID, generation, 60.0, NULL);
            message = ok ? @"共享帧已刷新并由 WindowServer 确认" :
                @"WindowServer 未在 60 秒内确认刷新帧";
        } else if (strcmp(op, MACWS_CONTROL_OP_REFRESH_DOCK) == 0) {
            // Retained for protocol compatibility with older Host builds. It
            // now only verifies that the target exited; a normal app close is
            // never authority to terminate the healthy Dock process.
            pid_t targetPID = (pid_t)xpc_dictionary_get_int64(
                request, MACWS_CONTROL_KEY_TARGET_PID);
            ok = RefreshDockAfterProcessExit(targetPID, &message);
        }

        SetState(NO, ok ? @"就绪" : @"操作失败", ok ? @"" : message);
        ReplyResult(request, ok, message, ^(xpc_object_t reply) {
            AddStatus(reply);
            if (failedBundle) SetString(reply, MACWS_CONTROL_KEY_APP_PATH, failedBundle);
            if (workspacePanel && launchedAppPID > 1)
                xpc_dictionary_set_bool(reply, MACWS_CONTROL_KEY_WORKSPACE_PANEL, true);
            if (launchedAppPID > 1)
                xpc_dictionary_set_int64(reply, "launched_app_pid",
                                         launchedAppPID);
        });
    });
}

int main(int argc, const char *argv[]) {
    (void)argc;
    (void)argv;
    @autoreleasepool {
        // launchd provides a deliberately sparse environment.  macos_gui.sh
        // uses standard Procursus tools (id, ps, grep, awk, ...), so define
        // the same explicit iOS-side PATH used by the documented SSH flow.
        setenv("PATH", "/var/jb/usr/bin:/var/jb/usr/sbin:/usr/bin:/bin:/usr/sbin:/sbin", 1);
        setenv("HOME", "/var/jb/var/root", 1);
        setenv("TMPDIR", "/tmp", 1);
        gControlQueue = dispatch_queue_create("com.macwsguide.hostd.control", DISPATCH_QUEUE_SERIAL);
        gLogQueue = dispatch_queue_create("com.macwsguide.hostd.log", DISPATCH_QUEUE_SERIAL);
        gMetalCompatQueue = dispatch_queue_create(
            "com.macwsguide.hostd.metal-compat", DISPATCH_QUEUE_SERIAL);
        gProviderFileQueue = dispatch_queue_create(
            "com.macwsguide.hostd.provider-file", DISPATCH_QUEUE_SERIAL);
        gApplicationSessions = [MacWSApplicationSessions new];
        if (!MacWSStartSteamIPC(kRootFS)) return 1;
        HostLog(@"macwshostd starting pid=%d protocol=%u uid=%d", getpid(),
                MACWS_CONTROL_VERSION, getuid());
        StartApplicationSessionSupervisor();
        StartWorkspacePowerCoordinator();

        xpc_connection_t (*createMach)(const char *, dispatch_queue_t, uint64_t) =
            dlsym(RTLD_DEFAULT, "xpc_connection_create_mach_service");
        if (!createMach) {
            HostLog(@"xpc_connection_create_mach_service symbol missing");
            return 1;
        }
        dispatch_queue_t listenerQueue = dispatch_queue_create(
            "com.macwsguide.hostd.listener", DISPATCH_QUEUE_SERIAL);
        xpc_connection_t listener = createMach(
            MACWS_CONTROL_SERVICE, listenerQueue, XPC_CONNECTION_MACH_SERVICE_LISTENER);
        if (!listener) {
            HostLog(@"failed to create mach listener");
            return 1;
        }
        xpc_connection_set_event_handler(listener, ^(xpc_object_t peer) {
            if (xpc_get_type(peer) != XPC_TYPE_CONNECTION) return;
            xpc_connection_set_event_handler((xpc_connection_t)peer, ^(xpc_object_t event) {
                ServeRequest(event);
            });
            xpc_connection_resume((xpc_connection_t)peer);
        });
        xpc_connection_resume(listener);
        HostLog(@"published %s", MACWS_CONTROL_SERVICE);
        dispatch_main();
    }
    return 0;
}
