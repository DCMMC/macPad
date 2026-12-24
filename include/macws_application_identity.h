#pragma once

#import <Foundation/Foundation.h>
#include <stdlib.h>
#include <sys/file.h>
#include "macws_app_bundle.h"
#include "macws_intel_identity.h"
#include "../macwshostd/Applications/MacWSProcessGeneration.h"

#if __has_include(<libproc.h>)
#include <libproc.h>
#else
// Same Darwin ABI on iPhoneOS, which omits libproc.h.
extern int proc_pidpath(int pid, void *buffer, uint32_t buffersize);
#endif

// URLByResolvingSymlinksInPath can shorten /private/var back to /var.
// Use the same physical spelling for no-follow opens and both reply URLs.
static inline NSURL *MacWSPhysicalAppURL(NSURL *url, BOOL directory) {
    char path[PATH_MAX];
    if (!url.isFileURL || !realpath(url.fileSystemRepresentation, path)) return nil;
    return [NSURL fileURLWithFileSystemRepresentation:path isDirectory:directory relativeToURL:nil];
}

// The target is a stack snapshot. Under manual reference counting its
// object fields are borrowed from the calling autorelease pool. Complete
// every check before that pool drains. Never carry a snapshot into a reply.
typedef struct {
    NSURL *url;
    NSURL *binary;
    NSString *identifier;
    struct stat original;
} MacWSApplicationTarget;

static inline BOOL MacWSApplicationFileUnchanged(const MacWSApplicationTarget *target) {
    struct stat current;
    return !fstatat(AT_FDCWD, target->binary.fileSystemRepresentation, &current, AT_SYMLINK_NOFOLLOW_ANY) &&
        target->original.st_dev == current.st_dev && target->original.st_ino == current.st_ino;
}

static inline int MacWSReadApplicationTarget(NSURL *url, MacWSApplicationTarget *target) {
    if (!target || !url.isFileURL) return 64;
    NSURL *contents = [url URLByAppendingPathComponent:@"Contents" isDirectory:YES];
    int folder = open(contents.fileSystemRepresentation,
                      O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW_ANY);
    if (folder < 0) return 66;
    NSDictionary *info = MacWSReadAppManifest(folder);
    NSString *identifier = info[@"CFBundleIdentifier"];
    NSString *name = MacWSBundleExecutableName(info);
    NSString *relative = name ? [@"MacOS" stringByAppendingPathComponent:name] : nil;
    struct stat original;
    BOOL valid = [info[@"CFBundlePackageType"] isEqual:@"APPL"] &&
        [identifier isKindOfClass:NSString.class] && identifier.length && identifier.length <= 255 &&
        [identifier rangeOfString:@"\0"].location == NSNotFound && relative &&
        relative.UTF8String &&
        !fstatat(folder, relative.UTF8String, &original, AT_SYMLINK_NOFOLLOW_ANY) &&
        S_ISREG(original.st_mode) && (original.st_mode & 0111);
    close(folder);
    if (!valid) return 65;
    // Appending the plist name to a file URL can decompose it. Keep the
    // physical spelling used by proc_pidpath and the verified AppKit reply.
    // Permit only a canonical equivalent leaf on the very same file.
    NSURL *declared = [contents URLByAppendingPathComponent:relative isDirectory:NO];
    NSURL *binary = MacWSPhysicalAppURL(declared, NO);
    if (![binary.URLByDeletingLastPathComponent isEqual:declared.URLByDeletingLastPathComponent] ||
        ![binary.lastPathComponent.decomposedStringWithCanonicalMapping
            isEqual:name.decomposedStringWithCanonicalMapping]) return 65;
    MacWSApplicationTarget checked = {url, binary, identifier, original};
    if (!MacWSApplicationFileUnchanged(&checked)) return 65;
    *target = checked;
    return 0;
}

// Only this public subset of NSRunningApplication is needed. The iOS SDK
// contains Foundation but no AppKit declaration or linked application class.
@protocol MacWSRunningApplicationRecord <NSObject>
@property (readonly) pid_t processIdentifier;
@property (readonly, getter=isTerminated) BOOL terminated;
@property (readonly, copy) NSString *bundleIdentifier;
@property (readonly, copy) NSURL *bundleURL;
@property (readonly, copy) NSURL *executableURL;
@end

static inline BOOL MacWSApplicationMatches(const MacWSApplicationTarget *target, pid_t pid,
                                           id application) {
    id<MacWSRunningApplicationRecord> app = application;
    return app && pid > 1 && app.processIdentifier == pid && !app.terminated &&
        [target->identifier isEqual:app.bundleIdentifier] &&
        [target->url isEqual:MacWSPhysicalAppURL(app.bundleURL, YES)] &&
        [target->binary isEqual:MacWSPhysicalAppURL(app.executableURL, NO)];
}

// An installed URL, a live process and a LaunchServices application record
// are different observations. Establish ownership independently of AppKit.
// proc_pidpath can include the outer mount (MacWSProcessIdentity.m).
static inline BOOL MacWSRunningPathMatches(NSString *reported, NSString *expected) {
    if ([reported isEqual:expected]) return YES;
    for (NSString *prefix in @[@"/private/var/mnt/rootfs/", @"/var/mnt/rootfs/"]) {
        if ([reported hasPrefix:prefix])
            return [[reported substringFromIndex:prefix.length - 1] isEqual:expected];
    }
    return NO;
}

static inline BOOL MacWSRunningImageMatches(const MacWSApplicationTarget *target,
                                           MacWSProcessGeneration owner) {
    char path[4 * PATH_MAX] = {};
    if (owner.pid <= 1) return NO;
    if (proc_pidpath(owner.pid, path, sizeof(path)) <= 0) return NO;
    NSString *reported = [NSString stringWithUTF8String:path];
    if (!MacWSRunningPathMatches(reported, target->binary.path)) {
        if (owner.uid != 501 || !MacWSRunningPathMatches(reported, @MACWS_INTEL_UMBRELLA))
            return NO;
        MacWSIntelMode mode = macws_intel_image(target->binary.fileSystemRepresentation);
        if ((mode != MacWSIntelNativeAPI && mode != MacWSIntelOpenGL) ||
            ![MacWSIntelGuestArgumentForPID(owner.pid) isEqual:target->binary.path] ||
            proc_pidpath(owner.pid, path, sizeof(path)) <= 0 ||
            ![reported isEqual:[NSString stringWithUTF8String:path]]) return NO;
    }
    return MacWSApplicationFileUnchanged(target) &&
        MacWSSameProcess(owner, MacWSReadProcessGeneration(owner.pid));
}

static inline BOOL MacWSRunningOwner(const MacWSApplicationTarget *target, MacWSProcessGeneration owner) {
    if (owner.uid != geteuid() &&
        (owner.uid != 0 || [target->url.path hasPrefix:@MACWS_USER_APP_ROOT])) return NO;
    return MacWSRunningImageMatches(target, owner);
}

// Only explicit top-level applications. Resolve the system's Safari aliases
// to the one known Cryptex entry, never to a user library or a helper.
// The callback runs synchronously on the caller's thread while the shared
// lock is held. Callers must supply their own autorelease pool.
static inline int MacWSWithLocalApplication(NSString *path, int (^operation)(NSURL *)) {
    if (getuid() < 501 || geteuid() != getuid() || !getgid() || getegid() != getgid() ||
        !operation || ![path isKindOfClass:NSString.class] || ![path hasPrefix:@"/"] ||
        [path rangeOfString:@"\0"].location != NSNotFound) return 64;
    if (![path.pathExtension.lowercaseString isEqual:@"app"] ||
        [path.lastPathComponent hasPrefix:@"."]) return 64;
    NSURL *url = MacWSPhysicalAppURL([NSURL fileURLWithPath:path isDirectory:YES], YES);
    if ([url.path isEqual:@MACWS_SAFARI_APP_PATH]) {
        if (![@[@MACWS_SAFARI_APP_PATH, @"/System/Cryptexes/App/System/Applications/Safari.app",
                @"/System/Applications/Safari.app", @"/Applications/Safari.app"] containsObject:path])
            return 64;
    } else if (!MacWSMatchesAppDirectory(path, url.path) ||
               ![MacWSAppLibraryDirectories() containsObject:
                   [path.stringByDeletingLastPathComponent substringFromIndex:1]]) {
        return 64;
    }
    int library = -1;
    if ([path hasPrefix:@MACWS_USER_APP_ROOT]) {
        library = open(MACWS_USER_APP_ROOT, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW_ANY);
        if (library < 0) return 66;
        struct stat st;
        if (fstat(library, &st) || st.st_uid != geteuid() || flock(library, LOCK_SH | LOCK_NB)) {
            close(library);
            return 75;
        }
    }
    @try {
        return operation(url);
    } @finally {
        if (library >= 0) close(library);
    }
}
