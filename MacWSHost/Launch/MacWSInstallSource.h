#pragma once
#import <Foundation/Foundation.h>
#include <sys/stat.h>

// Use the same pathname bytes as RunHelper. A directory's metadata cannot
// describe its contents. Leave .app comparisons to the existing importer.
static NSArray *MacWSInstallSourceIdentity(NSURL *url) {
    NSString *path = url.path;
    struct stat info;
    if (!url.isFileURL || !path.isAbsolutePath || !path.UTF8String ||
        [path rangeOfString:@"\0"].location != NSNotFound || lstat(path.UTF8String, &info)) return nil;
    if (S_ISDIR(info.st_mode)) return @[];
    if (!S_ISREG(info.st_mode)) return nil;
    return @[path, @(info.st_dev), @(info.st_ino), @(info.st_size),
        @(info.st_ctimespec.tv_sec), @(info.st_ctimespec.tv_nsec),
        @(info.st_mtimespec.tv_sec), @(info.st_mtimespec.tv_nsec)];
}

// Run on a worker queue. A prompt spans two coordinated reads. Bind the
// response before presenting it and recheck before invoking the helper again.
static NSDictionary *MacWSCoordinatedInstall(NSURL *source, NSArray *__strong *reviewed,
                                             BOOL english, NSDictionary *(^run)(NSURL *)) {
    NSArray *expected = *reviewed;
    __block NSArray *next = nil;
    __block NSDictionary *reply = nil;
    __block BOOL unavailable = YES;
    NSFileCoordinator *coordinator = [[NSFileCoordinator alloc] initWithFilePresenter:nil];
    [coordinator coordinateReadingItemAtURL:source options:0 error:NULL byAccessor:^(NSURL *url) {
        NSArray *before = MacWSInstallSourceIdentity(url);
        if (!before || (expected && ![expected isEqual:before])) return;
        unavailable = NO;
        reply = run(url);
        // A terminal reply can already describe a committed install. Don't
        // turn it into a failed import if the provider releases the file.
        if (reply[@"choices"] || reply[@"licenseReview"] || reply[@"update"]) {
            if ([before isEqual:MacWSInstallSourceIdentity(url)]) next = before;
            else unavailable = YES;
        }
    }];
    *reviewed = next;
    if (!unavailable) return reply;
    return @{@"error": english ? @"The installer changed or is unavailable. Choose it again."
                               : @"安装包已变化或无法读取，请重新选择。"};
}
