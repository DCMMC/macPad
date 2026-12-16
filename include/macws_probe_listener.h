#pragma once
#import "macws_probe_echo.h"

@interface MacWSProbeEchoService : NSObject <NSXPCListenerDelegate, ProbeEcho>
@end

@implementation MacWSProbeEchoService
- (BOOL)listener:(NSXPCListener *)listener shouldAcceptNewConnection:(NSXPCConnection *)peer {
    if (peer.effectiveUserIdentifier != geteuid() || peer.processIdentifier <= 1) return NO;
    peer.exportedInterface = [NSXPCInterface interfaceWithProtocol:@protocol(ProbeEcho)];
    peer.exportedObject = self;
    [peer resume];
    return YES;
}

- (void)echo:(NSUUID *)challenge
       reply:(void (^)(NSUUID *, int, int, unsigned))reply {
    reply(challenge, NSXPCConnection.currentConnection.processIdentifier, getpid(), geteuid());
}
@end
