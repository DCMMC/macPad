#pragma once

#import <AppKit/AppKit.h>
#include <pthread.h>
#include "../include/macws_application_identity.h"
#include "../include/macws_session_result.h"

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
static int MacWSCheckOpening(NSWorkspace *workspace, NSURL *url, NSTimeInterval timeout,
                             pid_t expected) {
    MacWSApplicationTarget target = {};
    int status = MacWSReadApplicationTarget(url, &target);
    if (status) return status;
    MacWSProcessGeneration prior = {};
    if (expected) {
        prior = MacWSReadProcessGeneration(expected);
        if (prior.uid != geteuid() || !MacWSRunningOwner(&target, prior) ||
            !MacWSApplicationMatches(&target, expected,
                [NSRunningApplication runningApplicationWithProcessIdentifier:expected])) return 1;
    }

    NSWorkspaceOpenConfiguration *config = NSWorkspaceOpenConfiguration.configuration;
    config.activates = expected != 0;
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
    BOOL matched = owner.pid > 1 && owner.uid == geteuid() &&
        (!expected || (pid == expected && MacWSSameProcess(prior, owner))) &&
        MacWSApplicationMatches(&target, pid, app) && MacWSApplicationFileUnchanged(&target) &&
        [app isEqual:[NSRunningApplication runningApplicationWithProcessIdentifier:pid]] &&
        MacWSSameProcess(owner, MacWSReadProcessGeneration(pid));
    fprintf(stdout, "application-check caller=%d uid=%u phase=%s pid=%d\n",
            getpid(), geteuid(), matched ? "matched" : "identity-mismatch", matched ? pid : 0);
    return matched ? 0 : 1;
}

static int MacWSCheckApplicationURL(NSWorkspace *workspace, NSURL *url, NSTimeInterval timeout) {
    return MacWSCheckOpening(workspace, url, timeout, 0);
}

static int MacWSWithCatalogApplication(const char *bytes, int (^operation)(NSURL *)) {
    if (!pthread_main_np() || !bytes || *bytes != '/') return 64;
    return MacWSWithLocalApplication([NSString stringWithUTF8String:bytes], operation);
}

static inline int MacWSVerifyOpenApplication(const char *bytes) {
    return MacWSWithCatalogApplication(bytes, ^int(NSURL *url) {
        return MacWSCheckApplicationURL(NSWorkspace.sharedWorkspace, url, 10);
    });
}
