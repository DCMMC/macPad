#import <Foundation/Foundation.h>

// The service reports both sides of a real transport. Never substitute the
// client's PID for the server, including on interruption or invalidation.
@protocol ProbeEcho
- (void)echo:(NSUUID *)challenge
       reply:(void (^)(NSUUID *response, int client, int worker, unsigned uid))reply;
@end
