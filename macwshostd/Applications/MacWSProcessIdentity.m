#import "MacWSProcessIdentity.h"
#import "MacWSIntelIdentity.h"

#include <dispatch/dispatch.h>
#include <dlfcn.h>
#include <errno.h>
#include <limits.h>
#include <signal.h>
#include <stdlib.h>
#include <unistd.h>

// Return an already-running instance of this exact chroot executable. App
// identity is the resolved executable path, not a display name or p_comm:
// those can collide and would make a different application steal the Scene.
// proc_pidpath may expose either the process's chroot-relative macOS path or
// the iOS host path, depending on which kernel image supplied the caller.
pid_t FindRunningRootExecutable(NSString *rootPath) {
    if (!rootPath.length) return 0;
    typedef int (*MacWSProcListPIDs)(uint32_t, uint32_t, void *, int);
    typedef int (*MacWSProcPIDPath)(int, void *, uint32_t);
    static MacWSProcListPIDs procListPIDs;
    static MacWSProcPIDPath procPIDPath;
    static dispatch_once_t procOnce;
    dispatch_once(&procOnce, ^{
        procListPIDs = (MacWSProcListPIDs)dlsym(
            RTLD_DEFAULT, "proc_listpids");
        procPIDPath = (MacWSProcPIDPath)dlsym(
            RTLD_DEFAULT, "proc_pidpath");
    });
    if (!procListPIDs || !procPIDPath) return 0;
    NSString *hostPath = [@("/var/mnt/rootfs")
        stringByAppendingString:rootPath];
    char canonicalHostPath[PATH_MAX] = {0};
    if (realpath(hostPath.fileSystemRepresentation, canonicalHostPath)) {
        hostPath = [NSString stringWithUTF8String:canonicalHostPath];
    }
    const uint32_t allPIDs = 1; // PROC_ALL_PIDS from Darwin libproc.h
    int capacity = procListPIDs(allPIDs, 0, NULL, 0);
    if (capacity <= 0) return 0;
    pid_t *pids = calloc(1, (size_t)capacity);
    if (!pids) return 0;
    int bytes = procListPIDs(allPIDs, 0, pids, capacity);
    int count = bytes > 0 ? bytes / (int)sizeof(pid_t) : 0;
    pid_t found = 0;
    for (int index = 0; index < count; index++) {
        pid_t pid = pids[index];
        if (pid <= 1 || pid == getpid()) continue;
        char processPath[4096] = {0};
        if (procPIDPath(pid, processPath, sizeof(processPath)) <= 0)
            continue;
        NSString *candidate = [NSString stringWithUTF8String:processPath];
        if ([candidate hasSuffix:@MACWS_INTEL_UMBRELLA] &&
            ![rootPath isEqualToString:@MACWS_INTEL_UMBRELLA])
            candidate = MacWSApplicationPathForPID(pid);
        if (![candidate isEqualToString:rootPath] &&
            ![candidate isEqualToString:hostPath]) continue;
        if (kill(pid, 0) == 0 || errno == EPERM) {
            found = pid;
            break;
        }
    }
    free(pids);
    return found;
}

NSString *RootExecutablePathForPID(pid_t pid) {
    if (pid <= 1) return nil;
    typedef int (*MacWSProcPIDPath)(int, void *, uint32_t);
    static MacWSProcPIDPath procPIDPath;
    static dispatch_once_t procOnce;
    dispatch_once(&procOnce, ^{
        procPIDPath = (MacWSProcPIDPath)dlsym(
            RTLD_DEFAULT, "proc_pidpath");
    });
    if (!procPIDPath) return nil;
    char processPath[PATH_MAX] = {0};
    if (procPIDPath(pid, processPath, sizeof(processPath)) <= 0) return nil;
    NSString *path = [NSString stringWithUTF8String:processPath];
    // proc_pidpath() canonicalizes the bind-mounted macOS root differently
    // across iOS vnode generations. Runtime-confirmed on 2026-08-22: the
    // VS Code PID 61312 resolved through `/private/var/mnt/rootfs/...`, while
    // the supervisor had stored `/Applications/...`; treating those as two
    // identities produced a false exit one second after a healthy launch.
    // Strip either spelling before comparing the executable identity.
    static NSArray<NSString *> *hostRoots;
    static dispatch_once_t rootsOnce;
    dispatch_once(&rootsOnce, ^{
        hostRoots = @[@"/private/var/mnt/rootfs", @"/var/mnt/rootfs"];
    });
    for (NSString *hostRoot in hostRoots) {
        if (![path hasPrefix:[hostRoot stringByAppendingString:@"/"]])
            continue;
        path = [path substringFromIndex:hostRoot.length];
        break;
    }
    // Runtime-confirmed by MacWSHostd.log at 1787515957.282: a rootless
    // native executable launched through `/var/jb/usr/...` is reported by
    // proc_pidpath as
    // `/private/preboot/<hash>/dopamine-*/procursus/usr/...`.  Normalize the
    // real rootless mount to its stable public alias before applying exact
    // executable allowlists.  Require both the private-preboot root and the
    // `/procursus/` component so an unrelated path containing that word
    // cannot acquire a native-service identity.
    if ([path hasPrefix:@"/private/preboot/"]) {
        NSRange procursus = [path rangeOfString:@"/procursus/"];
        if (procursus.location != NSNotFound) {
            NSString *suffix = [path substringFromIndex:
                NSMaxRange(procursus) - 1];
            path = [@"/var/jb" stringByAppendingString:suffix];
        }
    }
    return path;
}

pid_t WaitForRunningRootExecutable(NSString *rootPath,
                                          NSTimeInterval timeout) {
    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:timeout];
    do {
        pid_t pid = FindRunningRootExecutable(rootPath);
        if (pid > 1) return pid;
        usleep(100000);
    } while (deadline.timeIntervalSinceNow > 0);
    return 0;
}
