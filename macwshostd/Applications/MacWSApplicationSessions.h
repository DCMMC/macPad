#pragma once

#import <Foundation/Foundation.h>
#import "MacWSProcessGeneration.h"

// Mutation belongs to hostd's serialized control queue. Other subsystems
// consume immutable snapshots so they can retire entries during enumeration.
@interface MacWSApplicationSession : NSObject
@property(nonatomic, readonly) pid_t pid;
@property(nonatomic, readonly) MacWSProcessGeneration generation;
- (BOOL)matchesLiveProcess;
// Control queue only. Failed catalog work may retry on the next explicit open.
@property(nonatomic) BOOL catalogScheduled;
@property(nonatomic, readonly, copy) NSString *identifier;
@property(nonatomic, readonly, copy) NSString *rootPath;
@end

@interface MacWSApplicationSessions : NSObject
@property(nonatomic, readonly) NSArray<MacWSApplicationSession *> *snapshot;
@property(nonatomic, readonly) NSUInteger count;

- (void)trackIdentifier:(NSString *)identifier executable:(NSString *)path pid:(pid_t)pid;
// Most recently selected surviving instance. Distinct processes for the
// same app keep independent entries. A late reaper must still own its entry.
- (MacWSApplicationSession *)sessionForPID:(pid_t)pid;
- (pid_t)liveOwnerOfExecutable:(NSString *)path;
// Document delivery may never fall through to another instance when the
// owner selected by this launch transaction disappears.
- (pid_t)selectedOwnerOfExecutable:(NSString *)path;
- (NSString *)removePID:(pid_t)pid;
- (void)removeAllObjects;

// Call only when shutting down a workspace, before its sockets disappear.
// A refusal leaves the records and desktop available for a manual close.
- (BOOL)stopStandaloneApplications:(NSString **)message;
@end

// Used when recovering from a daemon restart with a live workspace.
// A recognized bundle shape alone never grants ownership of a process.
BOOL MacWSIsLibraryExecutable(NSString *rootPath);
