#import "MacWSApplicationSessions.h"
#import "MacWSProcessIdentity.h"
#import "MacWSIntelIdentity.h"
#import "../MacWSHostLog.h"
#import "../../include/macws_app_bundle.h"

#include <errno.h>
#include <signal.h>
#include <unistd.h>

@implementation MacWSApplicationSession
- (instancetype)initWithIdentifier:(NSString *)identifier executable:(NSString *)path
                        generation:(MacWSProcessGeneration)generation {
    if ((self = [super init])) {
        _identifier = [identifier copy];
        _rootPath = [path copy];
        _pid = generation.pid;
        _generation = generation;
    }
    return self;
}

- (BOOL)matchesLiveProcess {
    return MacWSSameProcess(_generation, MacWSReadProcessGeneration(_pid));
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
    // Hostd owns a small number of GUI roots. Keep recency without polling
    // the global process table or conflating different owners of one image.
    NSMutableArray<MacWSApplicationSession *> *_instances;
}

- (instancetype)init {
    if ((self = [super init])) _instances = [NSMutableArray array];
    return self;
}

- (NSArray<MacWSApplicationSession *> *)snapshot { return _instances.copy; }
- (NSUInteger)count { return _instances.count; }
- (void)removeAllObjects { [_instances removeAllObjects]; }

- (MacWSApplicationSession *)sessionForPID:(pid_t)pid {
    for (MacWSApplicationSession *session in _instances.reverseObjectEnumerator)
        if (session.pid == pid) return session;
    return nil;
}

- (void)trackIdentifier:(NSString *)identifier executable:(NSString *)path pid:(pid_t)pid {
    if (pid <= 1 || pid == getpid() || !path.length || !identifier.length) return;
    MacWSProcessGeneration current = MacWSReadProcessGeneration(pid);
    if (!current.pid) return;
    MacWSApplicationSession *old = [self sessionForPID:pid];
    BOOL sameOwner = old && MacWSSameProcess(old.generation, current) &&
        [old.rootPath isEqualToString:path];
    // Opening a path may select a job already managed by its own launcher.
    // Reuse that owner without granting generic teardown responsibility.
    if (sameOwner && [identifier isEqualToString:@"custom-path"])
        identifier = old.identifier;
    BOOL same = sameOwner && [old.identifier isEqualToString:identifier];
    if (same && old == _instances.lastObject) return;
    if (old) [_instances removeObjectIdenticalTo:old];
    MacWSApplicationSession *entry = same ? old :
        [[MacWSApplicationSession alloc] initWithIdentifier:identifier
                                                 executable:path generation:current];
    [_instances addObject:entry];
    if (!same)
        HostLog(@"app-session track id=%@ pid=%d executable=%@ uid=%u",
                identifier, pid, path, current.uid);
}

- (pid_t)liveOwnerOfExecutable:(NSString *)path {
    return [self ownerOfExecutable:path allowFallback:YES];
}

- (pid_t)selectedOwnerOfExecutable:(NSString *)path {
    return [self ownerOfExecutable:path allowFallback:NO];
}

- (pid_t)ownerOfExecutable:(NSString *)path allowFallback:(BOOL)fallback {
    if (!path.length) return 0;
    for (MacWSApplicationSession *session in _instances.reverseObjectEnumerator) {
        if (![session.rootPath isEqualToString:path]) continue;
        if ((![path hasPrefix:@MACWS_USER_APP_ROOT] || session.generation.uid == 501) &&
            [MacWSApplicationPathForPID(session.pid) isEqualToString:path] &&
            session.matchesLiveProcess) return session.pid;
        if (!fallback) return 0;
    }
    return 0;
}

- (NSString *)removePID:(pid_t)pid {
    MacWSApplicationSession *session = [self sessionForPID:pid];
    if (session) [_instances removeObjectIdenticalTo:session];
    return session.identifier;
}

- (BOOL)stopStandaloneApplications:(NSString **)message {
    // User imports and the generic launch path own their lifetimes here.
    // Job-backed apps, carriers and system services keep their own teardown.
    // Check the current executable immediately before sending TERM. Never
    // infer process ownership from a bundle name or a catalog scan.
    NSMutableDictionary<NSNumber *, MacWSApplicationSession *> *pending = [NSMutableDictionary dictionary];
    for (MacWSApplicationSession *session in self.snapshot) {
        NSString *path = session.rootPath;
        pid_t pid = session.pid;
        BOOL user = [path hasPrefix:@MACWS_USER_APP_ROOT];
        if (![session.identifier isEqualToString:@"custom-path"] ||
            !MacWSIsLibraryExecutable(path) || (user && session.generation.uid != 501)) continue;
        if (![MacWSApplicationPathForPID(pid) isEqualToString:path] ||
            !session.matchesLiveProcess) continue;
        int result = kill(pid, SIGTERM);
        int error = result ? errno : 0;
        HostLog(@"workspace-stop %@ pid=%d signal=TERM errno=%d",
                user ? @"user-app" : @"catalog-app", pid, error);
        if (error != ESRCH) pending[@(pid)] = session;
    }
    // One monotonic deadline for the entire set. If ownership changes,
    // never follow a reused PID to its next process.
    NSProcessInfo *clock = NSProcessInfo.processInfo;
    NSTimeInterval deadline = clock.systemUptime + 2.0;
    while (pending.count) {
        for (NSNumber *key in pending.allKeys) {
            pid_t pid = key.intValue;
            NSString *current = MacWSApplicationPathForPID(pid);
            MacWSProcessGeneration observed = MacWSReadProcessGeneration(pid);
            if ((current && ![current isEqualToString:pending[key].rootPath]) ||
                (observed.pid && !MacWSSameProcess(pending[key].generation, observed)) ||
                (kill(pid, 0) != 0 && errno == ESRCH))
                [pending removeObjectForKey:key];
        }
        if (!pending.count) break;
        if (clock.systemUptime >= deadline) {
            if (message) *message = [NSString stringWithFormat:@"请先退出 %@ 再停止工作区",
                                                   pending.allValues.firstObject.rootPath.lastPathComponent];
            return NO;
        }
        usleep(50000);
    }
    return YES;
}
@end
