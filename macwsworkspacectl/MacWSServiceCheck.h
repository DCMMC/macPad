#pragma once
#import <AppKit/AppKit.h>
#include <pthread.h>
#import "../include/macws_application_identity.h"
#import "../include/macws_probe_listener.h"
#include "../include/macws_session_result.h"

// Only classify a lookup failure of the fixture's own named connection.
// Never log the description, service name, paths or localized error text.
static NSString *MacWSProbeLookupError(NSError *error) {
    if (![error.domain isEqual:NSCocoaErrorDomain] || error.code != NSXPCConnectionInvalid)
        return nil;
    NSString *debug = error.userInfo[NSDebugDescriptionErrorKey];
    if (![debug isKindOfClass:NSString.class] || debug.length > 2048) return @"unknown";
    NSString *key = @"failed at lookup with error ";
    NSRange marker = [debug rangeOfString:key];
    if (marker.location == NSNotFound ||
        (marker.location && ![[debug substringToIndex:marker.location] hasSuffix:@": "]))
        return @"unknown";
    NSString *tail = [debug substringFromIndex:NSMaxRange(marker)];
    NSRange digits = [tail rangeOfString:@"^[1-9][0-9]{0,4}(?= - |\\.?\\z)"
                                 options:NSRegularExpressionSearch];
    if (digits.location == NSNotFound || [tail containsString:key]) return @"unknown";
    return @([tail substringWithRange:digits].integerValue).stringValue;
}

static int MacWSCheckEcho(NSXPCConnection *peer, NSString *binary, struct stat image) {
    peer.remoteObjectInterface = [NSXPCInterface interfaceWithProtocol:@protocol(ProbeEcho)];
    [peer resume];
    const char *label = binary ? "service-check" : "loopback-check";
    printf("%s pid=%d uid=%u phase=request\n", label, getpid(), geteuid());
    fflush(stdout);
    NSUUID *challenge = NSUUID.UUID;
    __block const char *phase = NULL;
    __block NSInteger code = 0;
    __block BOOL cocoa = NO;
    __block NSString *lookup = nil;
    __block int worker = 0;
    id<ProbeEcho> proxy = [peer remoteObjectProxyWithErrorHandler:^(NSError *error) {
        dispatch_async(dispatch_get_main_queue(), ^{
            if (phase) return;
            phase = "error";
            code = error.code;
            cocoa = [error.domain isEqual:NSCocoaErrorDomain];
            if (binary) lookup = MacWSProbeLookupError(error);
        });
    }];
    [proxy echo:challenge reply:^(NSUUID *response, int client, int pid, unsigned uid) {
        char path[4 * PATH_MAX] = {};
        struct stat current;
        // The anonymous control never qualifies as a worker process.
        BOOL matched = !binary
            ? [challenge isEqual:response] && client == getpid() && pid == client &&
              peer.processIdentifier == pid && uid == geteuid() && peer.effectiveUserIdentifier == uid
            : MacWSProbeReplyMatches(peer, challenge, response, client, pid, uid) &&
              proc_pidpath(pid, path, sizeof(path)) > 0 &&
              MacWSRunningPathMatches([NSString stringWithUTF8String:path], binary) &&
              !fstatat(AT_FDCWD, binary.fileSystemRepresentation, &current, AT_SYMLINK_NOFOLLOW_ANY) &&
              current.st_dev == image.st_dev && current.st_ino == image.st_ino;
        dispatch_async(dispatch_get_main_queue(), ^{
            if (phase) return;
            phase = matched ? "reply" : "identity-mismatch";
            if (matched) worker = pid;
        });
    }];
    double deadline = NSProcessInfo.processInfo.systemUptime + 5;
    while (!phase && NSProcessInfo.processInfo.systemUptime < deadline) {
        @autoreleasepool {
            [NSRunLoop.mainRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.025]];
        }
    }
    [peer invalidate];
    if (lookup) printf("service-lookup pid=%d error=%s\n", getpid(), lookup.UTF8String);
    printf("%s pid=%d phase=%s %s=%d code=%ld cocoa=%d\n", label, getpid(),
           phase ?: "timeout", binary ? "worker" : "self", worker, (long)code, cocoa);
    return !phase ? MacWSCheckTimedOut : worker ? 0 : 1;
}

static BOOL MacWSProbeUser(void) {
    return pthread_main_np() && getuid() >= 501 && getuid() == geteuid() &&
        getgid() && getgid() == getegid();
}

// A private same-process endpoint isolates encoding and dispatch. Never
// publish its endpoint or connect it to a named service.
static int MacWSCheckProbeLoopback(void) {
    if (!MacWSProbeUser()) return 64;
    [NSApplication sharedApplication];
    __attribute__((objc_precise_lifetime)) MacWSProbeEchoService *server = [MacWSProbeEchoService new];
    NSXPCListener *listener = NSXPCListener.anonymousListener;
    listener.delegate = server;
    [listener resume];
    NSXPCConnection *peer = [[NSXPCConnection alloc] initWithListenerEndpoint:listener.endpoint];
    int status = MacWSCheckEcho(peer, nil, (struct stat){});
    [listener invalidate];
    return status;
}

// Explicit application-scoped control for misc/macws_xpc_probe.py. Only the
// fixture's own service is eligible. Do not start an executable ourselves
// or substitute another service if the system declines this connection.
static int MacWSCheckProbeService(void) {
    if (!MacWSProbeUser()) return 64;
    NSBundle *bundle = NSBundle.mainBundle;
    NSString *identifier = bundle.bundleIdentifier;
    NSString *prefix = @"org.macpad.WorkspaceProbe.";
    if (![identifier hasPrefix:prefix] || identifier.length != prefix.length + 32 ||
        [[identifier substringFromIndex:prefix.length]
            rangeOfCharacterFromSet:[NSCharacterSet characterSetWithCharactersInString:
                @"0123456789abcdef"].invertedSet].location != NSNotFound) return 64;
    NSURL *url = MacWSPhysicalAppURL(bundle.bundleURL, YES);
    MacWSApplicationTarget target = {};
    if (!url || MacWSReadApplicationTarget(url, &target) ||
        ![target.identifier isEqual:identifier] ||
        !MacWSRunningOwner(&target, MacWSReadProcessGeneration(getpid()))) return 65;
    NSString *name = [identifier stringByAppendingString:@".echo"];
    NSString *contents = [url.path stringByAppendingPathComponent:
        @"Contents/XPCServices/ProbeEcho.xpc/Contents"];
    int fd = open(contents.fileSystemRepresentation, O_RDONLY | O_CLOEXEC | O_DIRECTORY | O_NOFOLLOW_ANY);
    if (fd < 0) return 66;
    NSDictionary *info = MacWSReadAppManifest(fd);
    struct stat image;
    BOOL executable = !fstatat(fd, "MacOS/ProbeEcho", &image, AT_SYMLINK_NOFOLLOW_ANY) &&
        S_ISREG(image.st_mode) && (image.st_mode & 0111);
    close(fd);
    NSDictionary *service = info[@"XPCService"];
    if (!executable || ![info[@"CFBundleIdentifier"] isEqual:name] ||
        ![info[@"CFBundlePackageType"] isEqual:@"XPC!"] ||
        ![MacWSBundleExecutableName(info) isEqual:@"ProbeEcho"] ||
        ![service isKindOfClass:NSDictionary.class] ||
        ![service[@"ServiceType"] isEqual:@"Application"]) return 65;

    [NSApplication sharedApplication];
    NSXPCConnection *peer = [[NSXPCConnection alloc] initWithServiceName:name];
    return MacWSCheckEcho(peer, [contents stringByAppendingPathComponent:@"MacOS/ProbeEcho"], image);
}
