#import "MacWSApplicationSessions.h"
#import "MacWSProcessIdentity.h"
#import "../MacWSHostLog.h"
#import "../../include/macws_app_bundle.h"

#include <errno.h>
#include <signal.h>
#include <unistd.h>

@implementation MacWSApplicationSession
- (instancetype)initWithIdentifier:(NSString *)identifier executable:(NSString *)path pid:(pid_t)pid {
    if ((self = [super init])) {
        _identifier = [identifier copy];
        _rootPath = [path copy];
        _pid = pid;
    }
    return self;
}
@end

BOOL MacWSIsLibraryExecutable(NSString *path) {
    if (!path.isAbsolutePath || ![path isEqualToString:path.stringByStandardizingPath])
        return NO;
    NSString *bin = path.stringByDeletingLastPathComponent;
    NSString *contents = bin.stringByDeletingLastPathComponent;
    NSString *bundle = contents.stringByDeletingLastPathComponent;
    if (![bin.lastPathComponent isEqualToString:@"MacOS"] ||
        ![contents.lastPathComponent isEqualToString:@"Contents"] ||
        ![bundle.pathExtension.lowercaseString isEqualToString:@"app"] ||
        [bundle.lastPathComponent hasPrefix:@"."]) return NO;
    NSString *parent = bundle.stringByDeletingLastPathComponent;
    // Ventura can resolve a system app's canonical executable into its
    // Cryptex even when the selected catalog path was /System/Applications.
    if ([parent isEqualToString:@"/System/Volumes/Preboot/Cryptexes/App/System/Applications"])
        return YES;
    if (parent.length < 2) return NO;
    return [MacWSAppLibraryDirectories() containsObject:[parent substringFromIndex:1]];
}

@implementation MacWSApplicationSessions {
    NSMutableDictionary<NSString *, MacWSApplicationSession *> *_byPath;
}

- (instancetype)init {
    if ((self = [super init])) _byPath = [NSMutableDictionary dictionary];
    return self;
}

- (NSArray<MacWSApplicationSession *> *)snapshot { return _byPath.allValues; }
- (NSUInteger)count { return _byPath.count; }
- (void)removeAllObjects { [_byPath removeAllObjects]; }

- (void)trackIdentifier:(NSString *)identifier executable:(NSString *)path pid:(pid_t)pid {
    if (pid <= 1 || pid == getpid() || !path.length || !identifier.length) return;
    MacWSApplicationSession *old = _byPath[path];
    if (old.pid == pid && [old.identifier isEqualToString:identifier]) return;
    _byPath[path] = [[MacWSApplicationSession alloc] initWithIdentifier:identifier
                                                          executable:path pid:pid];
    if (old.pid != pid)
        HostLog(@"app-session track id=%@ pid=%d executable=%@ previous=%d",
                identifier, pid, path, old.pid);
}

- (pid_t)liveOwnerOfExecutable:(NSString *)path {
    if (!path.length) return 0;
    pid_t pid = _byPath[path].pid;
    return pid > 1 && [RootExecutablePathForPID(pid) isEqualToString:path] &&
           kill(pid, 0) == 0 ? pid : 0;
}

- (NSString *)removePID:(pid_t)pid {
    NSString *removed = nil;
    for (MacWSApplicationSession *session in self.snapshot) {
        if (session.pid != pid) continue;
        removed = session.identifier;
        [_byPath removeObjectForKey:session.rootPath];
    }
    return removed;
}

- (BOOL)stopStandaloneApplications:(NSString **)message {
    // User imports and the generic launch path own their lifetimes here.
    // Job-backed apps, carriers and system services keep their own teardown.
    // Check the current executable immediately before sending TERM. Never
    // infer process ownership from a bundle name or a catalog scan.
    NSMutableDictionary<NSNumber *, NSString *> *pending = [NSMutableDictionary dictionary];
    for (MacWSApplicationSession *session in self.snapshot) {
        NSString *path = session.rootPath;
        pid_t pid = session.pid;
        BOOL user = [path hasPrefix:@MACWS_USER_APP_ROOT];
        if (!(user || [session.identifier isEqualToString:@"custom-path"]) ||
            !MacWSIsLibraryExecutable(path) || pending[@(pid)]) continue;
        if (![RootExecutablePathForPID(pid) isEqualToString:path]) continue;
        int result = kill(pid, SIGTERM);
        int error = result ? errno : 0;
        HostLog(@"workspace-stop %@ pid=%d signal=TERM errno=%d",
                user ? @"user-app" : @"catalog-app", pid, error);
        if (error != ESRCH) pending[@(pid)] = path;
    }
    // One monotonic deadline for the entire set. If ownership changes,
    // never follow a reused PID to its next process.
    NSProcessInfo *clock = NSProcessInfo.processInfo;
    NSTimeInterval deadline = clock.systemUptime + 2.0;
    while (pending.count) {
        for (NSNumber *key in pending.allKeys) {
            pid_t pid = key.intValue;
            NSString *current = RootExecutablePathForPID(pid);
            if ((current && ![current isEqualToString:pending[key]]) ||
                (!current && kill(pid, 0) != 0 && errno == ESRCH))
                [pending removeObjectForKey:key];
        }
        if (!pending.count) break;
        if (clock.systemUptime >= deadline) {
            if (message) *message = [NSString stringWithFormat:@"请先退出 %@ 再停止工作区",
                                                   pending.allValues.firstObject.lastPathComponent];
            return NO;
        }
        usleep(50000);
    }
    return YES;
}
@end
