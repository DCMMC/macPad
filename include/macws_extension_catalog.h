#pragma once
#import <Foundation/Foundation.h>
#import "macws_app_bundle.h"

// Discover one extension point from explicit system and containing-app roots.
// Do not load plug-ins, recurse into helpers, or silently collapse two copies
// of an identifier. The caller owns registration and checks the exact URL
// returned by LaunchServices. Return nil on an incomplete enumeration.
static inline NSString *MacWSExtensionIdentifier(NSDictionary *info, NSString *point) {
    NSDictionary *attributes = info[@"EXAppExtensionAttributes"];
    if (![attributes isKindOfClass:NSDictionary.class] ||
        ![point isEqual:attributes[@"EXExtensionPointIdentifier"]]) return nil;
    NSString *identifier = info[@"CFBundleIdentifier"];
    return [identifier isKindOfClass:NSString.class] ? identifier : @"";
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
        contents = [contents sortedArrayUsingComparator:^NSComparisonResult(NSURL *a, NSURL *b) {
            return [a.lastPathComponent localizedStandardCompare:b.lastPathComponent];
        }];
        for (NSURL *url in contents) {
            if (![url.pathExtension isEqual:@"appex"]) continue;
            NSURL *directory = [url URLByAppendingPathComponent:@"Contents" isDirectory:YES];
            int fd = open(directory.fileSystemRepresentation,
                          O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW_ANY);
            NSDictionary *info = fd < 0 ? nil : MacWSReadAppManifest(fd);
            if (fd >= 0) close(fd);
            NSString *identifier = MacWSExtensionIdentifier(info, point);
            if (info && !identifier) continue; // A different extension point.
            if (!identifier.length || [seen containsObject:identifier]) {
                if (error) *error = [NSError errorWithDomain:NSCocoaErrorDomain
                    code:NSFileReadCorruptFileError userInfo:@{NSURLErrorKey:url}];
                return nil;
            }
            [seen addObject:identifier];
            [rows addObject:@{@"url":url, @"identifier":identifier}];
        }
    }
    return [rows copy];
}
