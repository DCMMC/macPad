#pragma once

#import <Foundation/Foundation.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

#include "macws_user_app_path.h"

// Ventura's Safari aliases can be symbolic links. The Cryptex is not a
// general application library. Only this canonical path is a catalog entry.
#define MACWS_SAFARI_APP_PATH "/System/Volumes/Preboot/Cryptexes/App/System/Applications/Safari.app"

// Relative to the guest root. The catalog and lifecycle boundary agree on
// exactly which top-level applications may be represented by the Host.
static inline NSArray<NSString *> *MacWSAppLibraryDirectories(void) {
    return @[@"Applications", @"Users/mobile/Applications", @"Users/root/Applications",
             @"System/Applications", @"System/Applications/Utilities"];
}

static inline NSDictionary *MacWSReadAppManifest(int contents) {
    int fd = openat(contents, "Info.plist", O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0) return nil;
    struct stat info;
    NSData *data = nil;
    if (!fstat(fd, &info) && S_ISREG(info.st_mode) &&
        info.st_size > 0 && info.st_size <= 4 * 1024 * 1024) {
        NSFileHandle *file = [[NSFileHandle alloc] initWithFileDescriptor:fd closeOnDealloc:NO];
        data = [file readDataUpToLength:(NSUInteger)info.st_size error:NULL];
#if !__has_feature(objc_arc)
        [file release];
#endif
    }
    close(fd);
    if (!data || data.length != (NSUInteger)info.st_size) return nil;
    id plist = [NSPropertyListSerialization propertyListWithData:data
        options:NSPropertyListImmutable format:NULL error:NULL];
    return [plist isKindOfClass:NSDictionary.class] ? plist : nil;
}

// Host discovery and hostd must agree on the executable declared by an app.
// Info.plist is external data. Never treat its value as a relative path, or
// send NSString selectors to an arbitrary property-list object.
static inline NSString *MacWSBundleExecutableName(NSDictionary *info) {
    if (![info isKindOfClass:NSDictionary.class]) return nil;
    NSString *name = info[@"CFBundleExecutable"];
    if (![name isKindOfClass:NSString.class] || !name.length ||
        [name isEqualToString:@"."] || [name isEqualToString:@".."] ||
        [name rangeOfString:@"/"].location != NSNotFound ||
        [name rangeOfString:@"\0"].location != NSNotFound)
        return nil;
    return name;
}
