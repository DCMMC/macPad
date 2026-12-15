#import <AppKit/AppKit.h>
#import "ProbeEcho.h"
#include <fcntl.h>
#include <unistd.h>
#include <sys/stat.h>

@interface Client : NSObject <NSApplicationDelegate>
@end

@implementation Client {
    NSXPCConnection *_peer;
    NSWindow *_window;
    NSTextField *_label;
    NSUInteger _sequence;
    NSString *_status;
    int _fd;
    BOOL _automatic;
}

// One private file per process, opened exclusively. Each completed action
// appends one JSON line. Never record the request UUID or any user data.
- (void)record:(NSString *)phase worker:(int)worker code:(NSInteger)code {
    NSDictionary *row = @{@"phase":phase, @"sequence":@(_sequence), @"worker":@(worker),
                          @"client":@(getpid()), @"uid":@(geteuid()), @"code":@(code)};
    NSData *data = [NSJSONSerialization dataWithJSONObject:row options:0 error:nil];
    fprintf(stderr, "workspace-probe phase=%s sequence=%lu client=%d worker=%d code=%ld\n",
            phase.UTF8String, (unsigned long)_sequence, getpid(), worker, (long)code);
    if (write(_fd, data.bytes, data.length) == (ssize_t)data.length)
        write(_fd, "\n", 1);
    _label.stringValue = [NSString stringWithFormat:@"Request %lu    %@    PID %d",
                          (unsigned long)_sequence, phase, worker];
}

- (void)finish:(NSString *)phase sequence:(NSUInteger)sequence worker:(int)pid code:(NSInteger)code {
    dispatch_async(dispatch_get_main_queue(), ^{
        if (sequence != self->_sequence || !self->_peer) return;
        [self record:phase worker:pid code:code];
        [self->_peer invalidate];
        self->_peer = nil;
        if (self->_automatic && (sequence >= 2 || ![phase isEqual:@"reply"])) {
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC), dispatch_get_main_queue(), ^{
                [NSApp terminate:nil];
            });
        }
    });
}

- (void)request {
    if (_peer) return;
    _sequence++;
    [self record:@"request" worker:0 code:0];
    NSString *name = [NSBundle.mainBundle.bundleIdentifier stringByAppendingString:@".echo"];
    _peer = [[NSXPCConnection alloc] initWithServiceName:name];
    _peer.remoteObjectInterface = [NSXPCInterface interfaceWithProtocol:@protocol(ProbeEcho)];
    [_peer resume];
    NSUInteger current = _sequence;
    NSUUID *challenge = NSUUID.UUID;
    id<ProbeEcho> proxy = [_peer remoteObjectProxyWithErrorHandler:^(NSError *error) {
        [self finish:@"xpc-error" sequence:current worker:0 code:error.code];
    }];
    __weak NSXPCConnection *peer = _peer;
    [proxy echo:challenge reply:^(NSUUID *response, int client, int worker, unsigned uid) {
        NSXPCConnection *connection = peer;
        BOOL valid = [challenge isEqual:response] && client == getpid() && worker > 1 &&
            worker != client && worker == connection.processIdentifier &&
            uid == geteuid() && uid == connection.effectiveUserIdentifier;
        [self finish:valid ? @"reply" : @"identity-mismatch" sequence:current worker:worker code:0];
    }];
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 5 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        [self finish:@"timeout" sequence:current worker:0 code:0];
    });
}

- (void)applicationDidFinishLaunching:(NSNotification *)note {
    _automatic = [NSProcessInfo.processInfo.arguments containsObject:@"--unattended"];
    _status = [NSString stringWithFormat:@"/private/tmp/macws-xpc-%u-%d.json", geteuid(), getpid()];
    _fd = open(_status.fileSystemRepresentation,
               O_WRONLY | O_CLOEXEC | O_NOFOLLOW | O_CREAT | O_EXCL, 0600);
    if (_fd < 0) {
        perror("workspace-probe status");
        [NSApp terminate:nil];
        return;
    }
    if (!_automatic) {
        _window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, 420, 110)
            styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable
            backing:NSBackingStoreBuffered defer:NO];
        _window.title = @"Workspace Probe";
        _window.releasedWhenClosed = NO;
        _label = [NSTextField labelWithString:@""];
        _label.frame = NSMakeRect(16, 42, 388, 26);
        _label.alignment = NSTextAlignmentCenter;
        _label.font = [NSFont systemFontOfSize:17];
        [_window.contentView addSubview:_label];
        [_window center];
        [_window orderFront:nil];
    }
    [self request];
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (_automatic ? 12 : 45) * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        [NSApp terminate:nil];
    });
}

- (BOOL)applicationShouldHandleReopen:(NSApplication *)application hasVisibleWindows:(BOOL)visible {
    if (_sequence) {
        [_window orderFront:nil];
        [self request];
    }
    return NO;
}

- (void)applicationWillTerminate:(NSNotification *)note {
    [_peer invalidate];
    if (_status && _fd >= 0) {
        struct stat opened, present;
        if (!fstat(_fd, &opened) && !lstat(_status.fileSystemRepresentation, &present) &&
            opened.st_dev == present.st_dev && opened.st_ino == present.st_ino)
            unlink(_status.fileSystemRepresentation);
        close(_fd);
    }
}
@end

int main(void) {
    @autoreleasepool {
        if (!geteuid()) return 1;
        static Client *client;
        client = [Client new];
        NSApplication *app = NSApplication.sharedApplication;
        app.delegate = client;
        [app run];
    }
    return 0;
}
