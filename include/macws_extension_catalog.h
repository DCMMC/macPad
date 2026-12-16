#pragma once
#import <Foundation/Foundation.h>
#import "macws_app_bundle.h"

static inline BOOL MacWSValidExtensionPoint(id value) {
    return [value isKindOfClass:NSString.class] && [value length] &&
        [value rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location == NSNotFound &&
        [value rangeOfCharacterFromSet:NSCharacterSet.whitespaceCharacterSet].location == NSNotFound;
}

// A nil point selects both ExtensionKit and NSExtension declarations in
// one containing app. A named point keeps the exact ExtensionKit contract.
// Do not load plug-ins, recurse into helpers, or silently collapse two copies
// of an identifier. The caller owns registration and checks the exact URL
// returned by LaunchServices. Return nil on an incomplete enumeration.
static inline NSString *MacWSExtensionIdentifier(NSDictionary *info, NSString *point) {
    NSDictionary *attributes = info[@"EXAppExtensionAttributes"];
    id ex = [attributes isKindOfClass:NSDictionary.class]
        ? attributes[@"EXExtensionPointIdentifier"] : nil;
    if (point && ![point isEqual:ex]) return nil;
    if (!point) {
        NSDictionary *legacy = info[@"NSExtension"];
        id ns = [legacy isKindOfClass:NSDictionary.class]
            ? legacy[@"NSExtensionPointIdentifier"] : nil;
        // A single bundle can advertise two distinct extension points. Validate
        // every present declaration independently, including its container.
        if ((!attributes && !legacy) || (attributes && !MacWSValidExtensionPoint(ex)) ||
            (legacy && !MacWSValidExtensionPoint(ns))) return @"";
    }
    NSString *identifier = info[@"CFBundleIdentifier"];
    return [identifier isKindOfClass:NSString.class] && identifier.length <= 255 &&
        [identifier rangeOfString:@"\0"].location == NSNotFound ? identifier : @"";
}

static inline NSArray<NSDictionary *> *MacWSExtensionCandidates(
        NSArray<NSURL *> *directories, NSString *point, NSError **error) {
    NSMutableArray *rows = [NSMutableArray array];
    NSMutableSet *seen = [NSMutableSet set];
    NSFileManager *manager = NSFileManager.defaultManager;
    for (NSURL *root in directories) {
        NSError *failure = nil;
        NSArray<NSURL *> *contents = [manager contentsOfDirectoryAtURL:root
            includingPropertiesForKeys:nil options:NSDirectoryEnumerationSkipsHiddenFiles
            error:&failure];
        if (!contents) {
            if (error) *error = failure;
            return nil;
        }
        if (!point && contents.count > 256) {
            if (error) *error = [NSError errorWithDomain:NSCocoaErrorDomain
                code:NSFileReadTooLargeError userInfo:@{NSURLErrorKey:root}];
            return nil;
        }
        contents = [contents sortedArrayUsingComparator:^NSComparisonResult(NSURL *a, NSURL *b) {
            return [a.lastPathComponent localizedStandardCompare:b.lastPathComponent];
        }];
        for (NSURL *url in contents) {
            // The user importer accepts mixed-case suffixes. Preserve the
            // exact URL, including its case, for the LaunchServices record.
            NSString *suffix = url.pathExtension;
            if (!point && [url.path hasPrefix:@MACWS_USER_APP_ROOT])
                suffix = suffix.lowercaseString;
            if (![suffix isEqual:@"appex"]) continue;
            NSURL *directory = [url URLByAppendingPathComponent:@"Contents" isDirectory:YES];
            int fd = open(directory.fileSystemRepresentation,
                          O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW_ANY);
            NSDictionary *info = fd < 0 ? nil : MacWSReadAppManifest(fd);
            if (fd >= 0) close(fd);
            NSString *identifier = MacWSExtensionIdentifier(info, point);
            if (info && !identifier) continue; // A different extension point.
            if (!identifier.length || [seen containsObject:identifier] ||
                (!point && rows.count >= 32)) {
                if (error) *error = [NSError errorWithDomain:NSCocoaErrorDomain
                    code:NSFileReadCorruptFileError userInfo:@{NSURLErrorKey:url}];
                return nil;
            }
            [seen addObject:identifier];
            NSMutableDictionary *row = [@{@"url":url, @"identifier":identifier} mutableCopy];
            if (!point) {
                // Keep both names for discovery but register this URL only once.
                row[@"EXExtensionPointIdentifier"] =
                    info[@"EXAppExtensionAttributes"][@"EXExtensionPointIdentifier"];
                row[@"NSExtensionPointIdentifier"] =
                    info[@"NSExtension"][@"NSExtensionPointIdentifier"];
            }
            [rows addObject:[row copy]];
        }
    }
    return [rows copy];
}
