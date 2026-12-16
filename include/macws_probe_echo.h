#pragma once
#import <Foundation/Foundation.h>
#include <unistd.h>

// Used only by the Workspace Probe fixture and its direct-launch control.
// Never pass a service name on the command line.
@protocol ProbeEcho
- (void)echo:(NSUUID *)challenge
       reply:(void (^)(NSUUID *response, int client, int worker, unsigned uid))reply;
@end

static inline BOOL MacWSProbeReplyMatches(NSXPCConnection *connection, NSUUID *challenge,
                                         NSUUID *response, int client, int worker, unsigned uid) {
    return connection && [challenge isEqual:response] && client == getpid() &&
        worker > 1 && worker != client && worker == connection.processIdentifier &&
        uid == geteuid() && uid == connection.effectiveUserIdentifier;
}
