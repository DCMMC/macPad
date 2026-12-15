#import "ProbeEcho.h"
#include <unistd.h>

@interface EchoService : NSObject <NSXPCListenerDelegate, ProbeEcho>
@end

@implementation EchoService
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

int main(void) {
    @autoreleasepool {
        if (!geteuid()) return 1;
        static EchoService *service;
        service = [EchoService new];
        NSXPCListener *listener = NSXPCListener.serviceListener;
        listener.delegate = service;
        [listener resume];
    }
    return 0;
}
