#pragma once

#import <AppKit/AppKit.h>
#include <pthread.h>
#include <sys/file.h>
#include "../include/macws_app_bundle.h"
#include "../include/macws_session_result.h"
#include "../macwshostd/Applications/MacWSProcessGeneration.h"

// URLByResolvingSymlinksInPath can shorten /private/var back to /var.
// Use the same physical spelling for no-follow opens and both reply URLs.
static NSURL *MacWSPhysicalAppURL(NSURL *url, BOOL directory) {
    char path[PATH_MAX];
    if (!url.isFileURL || !realpath(url.fileSystemRepresentation, path)) return nil;
    return [NSURL fileURLWithFileSystemRepresentation:path isDirectory:directory relativeToURL:nil];
}

// A launch error can have a useful underlying cause even when LaunchServices
// reports just -10810. Never print userInfo, URLs or localized descriptions.
static void MacWSReportOpenErrors(NSError *error) {
    for (unsigned depth = 0; error && depth < 8; depth++) {
        NSString *domain = error.domain;
        if (!domain.length || domain.length > 128 ||
            [domain rangeOfString:@"[^A-Za-z0-9_.-]" options:NSRegularExpressionSearch].location != NSNotFound)
            domain = @"unknown";
        fprintf(stdout, "application-error depth=%u domain=%s code=%ld\n",
                depth, domain.UTF8String, (long)error.code);
        id cause = error.userInfo[NSUnderlyingErrorKey];
        error = [cause isKindOfClass:NSError.class] ? cause : nil;
    }
}

// NSWorkspace calls back on a concurrent queue. Serialize the result and the
// deadline on the main loop, including when the request outlives this check.
// A timeout does not cancel an open, so never retry or terminate a target.
static int MacWSCheckApplicationURL(NSWorkspace *workspace, NSURL *url, NSTimeInterval timeout) {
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
        !fstatat(folder, relative.fileSystemRepresentation, &original, AT_SYMLINK_NOFOLLOW_ANY) &&
        S_ISREG(original.st_mode) && (original.st_mode & 0111);
    close(folder);
    if (!valid) return 65;

    NSWorkspaceOpenConfiguration *config = NSWorkspaceOpenConfiguration.configuration;
    config.activates = NO;
    config.addsToRecentItems = NO;
    config.promptsUserIfNeeded = NO;
    config.allowsRunningApplicationSubstitution = NO;
    __block BOOL completed = NO;
    __block NSRunningApplication *app = nil;
    __block NSError *error = nil;
    double deadline = NSProcessInfo.processInfo.systemUptime + timeout;
    [workspace openApplicationAtURL:url configuration:config
        completionHandler:^(NSRunningApplication *result, NSError *failure) {
            dispatch_async(dispatch_get_main_queue(), ^{
                if (completed || NSProcessInfo.processInfo.systemUptime >= deadline) return;
                app = result;
                error = failure;
                completed = YES;
            });
        }];
    while (!completed && NSProcessInfo.processInfo.systemUptime < deadline) {
        @autoreleasepool {
            [NSRunLoop.mainRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.025]];
        }
    }
    if (!completed || !app || error) {
        fprintf(stdout, "application-check caller=%d uid=%u phase=%s\n",
                getpid(), geteuid(), completed ? "failed" : "timeout");
        MacWSReportOpenErrors(error);
        return completed ? 1 : MacWSCheckTimedOut;
    }

    // The caller asked for one particular installation. Even with substitution
    // disabled, verify the returned process and both URLs before reporting it.
    pid_t pid = app.processIdentifier;
    MacWSProcessGeneration owner = MacWSReadProcessGeneration(pid);
    NSURL *binary = [contents URLByAppendingPathComponent:relative isDirectory:NO];
    struct stat current;
    BOOL matched = owner.pid > 1 && owner.uid == geteuid() &&
        [identifier isEqual:app.bundleIdentifier] &&
        [url isEqual:MacWSPhysicalAppURL(app.bundleURL, YES)] &&
        [binary isEqual:MacWSPhysicalAppURL(app.executableURL, NO)] &&
        !stat(binary.fileSystemRepresentation, &current) &&
        original.st_dev == current.st_dev && original.st_ino == current.st_ino &&
        !app.terminated && [app isEqual:[NSRunningApplication runningApplicationWithProcessIdentifier:pid]] &&
        MacWSSameProcess(owner, MacWSReadProcessGeneration(pid));
    fprintf(stdout, "application-check caller=%d uid=%u phase=%s pid=%d\n",
            getpid(), geteuid(), matched ? "matched" : "identity-mismatch", matched ? pid : 0);
    return matched ? 0 : 1;
}

// Only explicit top-level applications. Resolve the system's Safari aliases
// to the one known Cryptex entry, never to a user library or a helper.
static int MacWSVerifyOpenApplication(const char *bytes) {
    if (!pthread_main_np() || getuid() < 501 || geteuid() != getuid() ||
        !getgid() || getegid() != getgid() || !bytes || *bytes != '/') return 64;
    NSString *path = [NSString stringWithUTF8String:bytes];
    if (![path.pathExtension.lowercaseString isEqual:@"app"] ||
        [path.lastPathComponent hasPrefix:@"."]) return 64;
    NSURL *url = MacWSPhysicalAppURL([NSURL fileURLWithPath:path isDirectory:YES], YES);
    if ([url.path isEqual:@MACWS_SAFARI_APP_PATH]) {
        if (![@[@MACWS_SAFARI_APP_PATH, @"/System/Cryptexes/App/System/Applications/Safari.app",
                @"/System/Applications/Safari.app", @"/Applications/Safari.app"] containsObject:path])
            return 64;
    } else if (![url.path isEqual:path] ||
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
    int status = MacWSCheckApplicationURL(NSWorkspace.sharedWorkspace, url, 10);
    if (library >= 0) close(library);
    return status;
}
