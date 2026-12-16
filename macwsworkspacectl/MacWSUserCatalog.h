#pragma once
#import <AppKit/AppKit.h>
#import <CoreServices/CoreServices.h>
#import "MacWSExtensionRecords.h"
#include <sys/file.h>

// Explicit, single-application operation in the user's macOS session.
// Use the full result list. A bundle ID can have several installed copies.
static BOOL MacWSHasAppRecord(NSString *identifier, NSString *path) {
    for (NSURL *url in [NSWorkspace.sharedWorkspace
            URLsForApplicationsWithBundleIdentifier:identifier])
        if (url.isFileURL && MacWSMatchesAppDirectory(path, url.path)) return YES;
    return NO;
}

static int MacWSCheckUserCatalog(int library, NSString *path, BOOL write) {
    NSString *contents = [path.lastPathComponent stringByAppendingPathComponent:@"Contents"];
    int folder = openat(library, contents.fileSystemRepresentation,
        O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW_ANY);
    if (folder < 0) return 66;
    NSDictionary *info = MacWSReadAppManifest(folder);
    NSString *identifier = info[@"CFBundleIdentifier"];
    NSString *exe = MacWSBundleExecutableName(info);
    struct stat st;
    BOOL valid = [identifier isKindOfClass:NSString.class] && identifier.length &&
        identifier.length <= 255 && [identifier rangeOfString:@"\0"].location == NSNotFound &&
        exe && !fstatat(folder, [@"MacOS" stringByAppendingPathComponent:exe].fileSystemRepresentation,
                        &st, AT_SYMLINK_NOFOLLOW_ANY) &&
        S_ISREG(st.st_mode) && st.st_uid == 501 && (st.st_mode & 0111);
    NSMutableArray *roots = [NSMutableArray array];
    for (NSString *entry in @[@"PlugIns", @"Extensions"]) {
        if (fstatat(folder, entry.UTF8String, &st, AT_SYMLINK_NOFOLLOW) != 0) {
            if (errno != ENOENT) valid = NO;
            continue;
        }
        if (!S_ISDIR(st.st_mode)) valid = NO;
        NSString *component = [@"Contents" stringByAppendingPathComponent:entry];
        [roots addObject:[NSURL fileURLWithPath:[path stringByAppendingPathComponent:component]
                                    isDirectory:YES]];
    }
    close(folder);
    if (!valid) return 65;
    NSError *error = nil;
    NSArray *candidates = MacWSExtensionCandidates(roots, nil, &error);
    if (!candidates) {
        fprintf(stderr, "user-application: incomplete extension catalog (%ld)\n", (long)error.code);
        return 65;
    }
    if (write) {
        NSURL *url = [NSURL fileURLWithPath:path isDirectory:YES];
        // LSInfo.h: inUpdate=false skips a known path with unchanged mtime.
        // A replacement or restore can keep both and change its document
        // types. Refresh just this URL in hostd's per-launch registration.
        OSStatus status = LSRegisterURL((__bridge CFURLRef)url, true);
        if (status) {
            fprintf(stderr, "user-application: registration failed status=%d\n", (int)status);
            return 1;
        }
    }
    // On 20D67 both new copies were absent throughout a two-second
    // same-process poll, then present in the next process. A submitted
    // registration must be verified by a new reader before reporting success.
    if (!write && !MacWSHasAppRecord(identifier, path)) {
        fprintf(stderr, "user-application: exact URL not registered\n");
        return 1;
    }
    if (candidates.count) {
        int status = CheckExtensionRecords(candidates, "user", write, NO);
        if (status) return status;
    }
    fprintf(stdout, "user-application-%s uid=%u extensions=%lu path=%s\n",
            write ? "submitted" : "verified",
            geteuid(), (unsigned long)candidates.count, path.fileSystemRepresentation);
    return 0;
}

static int MacWSUserCatalog(NSString *path, BOOL write) {
    if (getuid() != 501 || geteuid() != 501 || ![path hasPrefix:@MACWS_USER_APP_ROOT] ||
        ![path isEqual:[@MACWS_USER_APP_ROOT stringByAppendingString:path.lastPathComponent]] ||
        ![path.pathExtension.lowercaseString isEqual:@"app"] || [path.lastPathComponent hasPrefix:@"."])
        return 64;
    int library = open(MACWS_USER_APP_ROOT,
        O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW_ANY);
    if (library < 0) return 66;
    struct stat st;
    int status = 75;
    if (!fstat(library, &st) && st.st_uid == 501 && !flock(library, LOCK_SH | LOCK_NB))
        status = MacWSCheckUserCatalog(library, path, write);
    close(library);
    return status;
}
