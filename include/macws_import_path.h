#pragma once
#import <Foundation/Foundation.h>

// The Host and the guest document dispatcher share the provider grammar.
// Matching the name never substitutes for checking the file on disk.
static NSString *const MacWSImportsGuestRoot = @"/Users/Shared/MacWS Imports";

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
