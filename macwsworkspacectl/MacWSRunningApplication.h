#pragma once

#import "MacWSApplicationCheck.h"

// A matching ID on a different installation is never evidence for this PID.
// Examine only the requested process, without reporting any unrelated apps.
static const char *MacWSRunningRecord(const MacWSApplicationTarget *target, pid_t pid,
                                       NSRunningApplication *app) {
    if (!app) return "missing";
    if (app.processIdentifier != pid) return "other";
    return MacWSApplicationMatches(target, pid, app) ? "match" : "mismatch";
}

static const char *MacWSRunningList(const MacWSApplicationTarget *target, pid_t pid,
                                     NSArray<NSRunningApplication *> *apps) {
    if (!apps) return "unavailable";
    NSRunningApplication *found = nil;
    for (NSRunningApplication *app in apps) {
        if (app.processIdentifier != pid) continue;
        if (found) return "ambiguous";
        found = app;
    }
    return MacWSRunningRecord(target, pid, found);
}

// Count geometrically valid, on-screen normal-layer windows. This says
// nothing about occlusion, pixel contents or whether the app handles input.
static NSInteger MacWSOnscreenCount(NSArray<NSDictionary *> *windows, pid_t pid) {
    if (!windows) return -1;
    NSInteger count = 0;
    for (NSDictionary *entry in windows) {
        if ([entry[(id)kCGWindowOwnerPID] intValue] != pid ||
            ![entry[(id)kCGWindowLayer] isEqual:@0] ||
            ![entry[(id)kCGWindowIsOnscreen] boolValue] ||
            !([entry[(id)kCGWindowAlpha] doubleValue] > 0)) continue;
        NSDictionary *bounds = entry[(id)kCGWindowBounds];
        CGRect frame;
        if ([bounds isKindOfClass:NSDictionary.class] &&
            CGRectMakeWithDictionaryRepresentation((__bridge CFDictionaryRef)bounds, &frame) &&
            isfinite(frame.origin.x) && isfinite(frame.origin.y) &&
            isfinite(frame.size.width) && isfinite(frame.size.height) &&
            frame.size.width > 0 && frame.size.height > 0) ++count;
    }
    return count;
}

static int MacWSInspectRunningURL(NSURL *url, pid_t pid) {
    MacWSApplicationTarget target = {};
    int status = MacWSReadApplicationTarget(url, &target);
    if (status) return status;
    MacWSProcessGeneration owner = MacWSReadProcessGeneration(pid);
    if (!MacWSRunningOwner(&target, owner)) {
        printf("running-application caller=%d uid=%u pid=%d phase=unverified\n",
               getpid(), geteuid(), pid);
        return 1;
    }
    NSWorkspace *workspace = NSWorkspace.sharedWorkspace;
    NSRunningApplication *queried = [NSRunningApplication runningApplicationWithProcessIdentifier:pid];
    const char *byPID = MacWSRunningRecord(&target, pid, queried);
    const char *active = !strcmp(byPID, "match") ? (queried.active ? "yes" : "no") : "unknown";
    const char *byID = MacWSRunningList(&target, pid,
        [NSRunningApplication runningApplicationsWithBundleIdentifier:target.identifier]);
    const char *listed = MacWSRunningList(&target, pid, workspace.runningApplications);
    const char *front = MacWSRunningRecord(&target, pid, workspace.frontmostApplication);
    const char *menu = MacWSRunningRecord(&target, pid, workspace.menuBarOwningApplication);
    NSArray *windows = CFBridgingRelease(CGWindowListCopyWindowInfo(
        kCGWindowListOptionOnScreenOnly, kCGNullWindowID));
    NSInteger onscreen = MacWSOnscreenCount(windows, pid);
    if (!MacWSRunningOwner(&target, owner)) {
        printf("running-application caller=%d uid=%u pid=%d phase=changed\n",
               getpid(), geteuid(), pid);
        return 1;
    }
    printf("running-application caller=%d uid=%u pid=%d owner=%u phase=verified "
           "pid-query=%s bundle-query=%s workspace=%s frontmost=%s menu=%s active=%s onscreen=%ld\n",
           getpid(), geteuid(), pid, owner.uid, byPID, byID, listed, front, menu, active, (long)onscreen);
    return 0;
}

static int MacWSWithRunningApplication(const char *path, const char *pidText,
                                       int (^operation)(NSURL *, pid_t)) {
    if (!pidText || !*pidText || *pidText == '0' ||
        strspn(pidText, "0123456789") != strlen(pidText)) return 64;
    long pid = strtol(pidText, NULL, 10);
    if (pid <= 1 || pid > INT32_MAX) return 64;
    return MacWSWithCatalogApplication(path, ^int(NSURL *url) {
        return operation(url, (pid_t)pid);
    });
}

static int MacWSInspectRunningApplication(const char *path, const char *pidText) {
    return MacWSWithRunningApplication(path, pidText, ^int(NSURL *url, pid_t pid) {
        return MacWSInspectRunningURL(url, pid);
    });
}
