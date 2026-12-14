#pragma once
#import <Foundation/Foundation.h>

// The provider and the Open With sheet must agree on the exact guest path.
// Keep the rootfs prefix out of requests sent to the macOS workspace.
static NSString *const MacWSRootFSHostPrefix = @"/var/mnt/rootfs";
static NSString *const MacWSImportsGuestRoot = @"/Users/Shared/MacWS Imports";

static inline NSString *MacWSNewImportBatch(void) {
    return [[MacWSRootFSHostPrefix stringByAppendingString:MacWSImportsGuestRoot]
        stringByAppendingPathComponent:NSUUID.UUID.UUIDString];
}

// This only controls the choice of app. The daemon still resolves and
// validates the file and the target on every request, including retries.
static inline BOOL MacWSIsImportedDocument(NSString *path) {
    if (![path isKindOfClass:NSString.class]) return NO;
    NSString *prefix = [MacWSImportsGuestRoot stringByAppendingString:@"/"];
    if (![path hasPrefix:prefix]) return NO;
    NSArray<NSString *> *parts = [[path substringFromIndex:prefix.length]
        componentsSeparatedByString:@"/"];
    if (parts.count == 2) {
        NSString *batch = parts.firstObject;
        NSUUID *uuid = [[NSUUID alloc] initWithUUIDString:batch];
        if (![uuid.UUIDString isEqualToString:batch.uppercaseString]) return NO;
    } else if (parts.count != 1) {
        return NO;
    }
    NSString *leaf = parts.lastObject;
    return leaf.length && ![leaf isEqualToString:@"."] && ![leaf isEqualToString:@".."] &&
        [leaf rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location == NSNotFound;
}
