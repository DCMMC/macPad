#pragma once
#import <AppKit/AppKit.h>
#include <pthread.h>
#include "../include/macws_application_identity.h"
#include "../include/macws_session_result.h"

// Report only identity comparisons. A catalog record alone cannot tell us
// which application the framework actually sees in this process.
static void MacWSReportProbeApplication(const char *label, BOOL launched, BOOL attached) {
    NSBundle *bundle = NSBundle.mainBundle;
    NSURL *url = MacWSPhysicalAppURL(bundle.bundleURL, YES);
    NSRunningApplication *app = NSRunningApplication.currentApplication;
    const char *identity = "standalone";
    if ([url.pathExtension.lowercaseString isEqual:@"app"]) {
        MacWSApplicationTarget target = {};
        if (MacWSReadApplicationTarget(url, &target) ||
            ![target.identifier isEqual:bundle.bundleIdentifier] ||
            !MacWSRunningOwner(&target, MacWSReadProcessGeneration(getpid())))
            identity = "unverified";
        else
            identity = MacWSApplicationMatches(&target, getpid(), app) ? "matched" : "mismatch";
    }
    printf("%s pid=%d uid=%u identity=%s launched=%d attached=%d\n",
           label, getpid(), geteuid(), identity, launched, attached);
    fflush(stdout);
}

// Each diagnostic owns one fresh process. The caller reports success at
// the actual operation boundary, when any required view has been attached.
static int MacWSAfterAppLaunch(const char *label, int (^check)(void)) {
    if (!pthread_main_np() || !getuid() || getuid() != geteuid()) return 64;
    [NSApplication sharedApplication];
    // A direct finishLaunching call did not publish the notification on
    // the reference Mac. Run the actual application loop in this fresh CLI.
    __block int result = MacWSCheckTimedOut;
    void (^stop)(void) = ^{
        [NSApp stop:nil];
        // stop: takes effect after the next event. Never wait for user input.
        [NSApp postEvent:[NSEvent otherEventWithType:NSEventTypeApplicationDefined
            location:NSZeroPoint modifierFlags:0 timestamp:0 windowNumber:0
            context:nil subtype:0 data1:0 data2:0] atStart:YES];
    };
    NSTimer *deadline = [NSTimer scheduledTimerWithTimeInterval:3 repeats:NO block:^(NSTimer *timer) {
        (void)timer;
        MacWSReportProbeApplication(label, NO, NO);
        stop();
    }];
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    id observer = [center addObserverForName:NSApplicationDidFinishLaunchingNotification
        object:NSApp queue:nil usingBlock:^(NSNotification *note) {
            (void)note;
            if (!deadline.valid) return;
            [deadline invalidate];
            // Leave the launch notification before entering the bounded
            // framework check. The main dispatch queue must remain available.
            [NSTimer scheduledTimerWithTimeInterval:0 repeats:NO block:^(NSTimer *timer) {
                (void)timer;
                NSRunningApplication *current = NSRunningApplication.currentApplication;
                if (NSApp.running && !current.terminated && current.processIdentifier == getpid()) {
                    result = check();
                } else {
                    MacWSReportProbeApplication(label, NO, NO);
                    result = 1;
                }
                stop();
            }];
        }];
    [NSApp run];
    [deadline invalidate];
    [center removeObserver:observer];
    return result;
}

static inline int MacWSAppKitProbe(const char *label, int (*probe)(void)) {
    if (getuid() < 501 || !getgid() || getgid() != getegid()) return 64;
    return MacWSAfterAppLaunch(label, ^int{
        MacWSReportProbeApplication(label, YES, NO);
        return probe();
    });
}
