#import "MacWSAppCatalog.h"
#import "macws_app_bundle.h"
#import "macws_control_protocol.h"

#include <dirent.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

@implementation MacWSAppShortcut {
    NSString *_chinese;
    NSString *_english;
    NSArray<NSString *> *_aliases;
}

+ (instancetype)shortcut:(NSString *)identifier
                  symbol:(NSString *)symbol
                 chinese:(NSString *)chinese
                 english:(NSString *)english
                 aliases:(NSArray<NSString *> *)aliases {
    MacWSAppShortcut *item = [self new];
    item->_identifier = identifier;
    item->_symbol = symbol;
    item->_chinese = chinese;
    item->_english = english;
    item->_aliases = aliases;
    item->_requiresConfirmation = [identifier isEqualToString:@MACWS_CONTROL_APP_CS2_ONLINE];
    item->_hiddenWhenUnavailable = item.requiresConfirmation ||
        [identifier isEqualToString:@MACWS_CONTROL_APP_CS2];
    if (item.hiddenWhenUnavailable) {
        item->_availabilityKey = item.requiresConfirmation
            ? @MACWS_CONTROL_KEY_CS2_ONLINE_AVAILABLE : @MACWS_CONTROL_KEY_CS2_AVAILABLE;
    } else {
        NSString *key = [identifier stringByReplacingOccurrencesOfString:@"-" withString:@"_"];
        item->_availabilityKey = [key stringByAppendingString:@"_available"];
    }
    return item;
}

- (NSString *)titleForEnglish:(BOOL)english {
    return english ? _english : _chinese;
}

- (BOOL)matchesShortcut:(NSString *)query {
    return !self.requiresConfirmation &&
        ([self.identifier isEqualToString:query] ||
         [_chinese.lowercaseString isEqualToString:query] ||
         [_english.lowercaseString isEqualToString:query] ||
         [_aliases containsObject:query]);
}
@end

NSArray<MacWSAppShortcut *> *MacWSAppShortcuts(void) {
    static NSArray<MacWSAppShortcut *> *shortcuts;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        shortcuts = @[
            [MacWSAppShortcut shortcut:@"glassdemo" symbol:@"sparkles.rectangle.stack"
                               chinese:@"GlassDemo" english:@"GlassDemo" aliases:@[@"glass"]],
            [MacWSAppShortcut shortcut:@"terminal" symbol:@"terminal"
                               chinese:@"终端" english:@"Terminal" aliases:@[]],
            [MacWSAppShortcut shortcut:@"activity-monitor" symbol:@"waveform.path.ecg.rectangle"
                               chinese:@"活动监视器" english:@"Activity Monitor" aliases:@[@"活动", @"activity"]],
            [MacWSAppShortcut shortcut:@"finder" symbol:@"folder"
                               chinese:@"Finder" english:@"Finder" aliases:@[]],
            [MacWSAppShortcut shortcut:@"vscode" symbol:@"chevron.left.forwardslash.chevron.right"
                               chinese:@"VS Code" english:@"VS Code"
                               aliases:@[@"visual studio", @"visual studio code", @"code"]],
            [MacWSAppShortcut shortcut:@"system-settings" symbol:@"gearshape"
                               chinese:@"系统设置" english:@"System Settings" aliases:@[@"设置", @"settings"]],
            [MacWSAppShortcut shortcut:@"maps" symbol:@"map"
                               chinese:@"地图" english:@"Maps" aliases:@[]],
            [MacWSAppShortcut shortcut:@"weather" symbol:@"cloud.sun"
                               chinese:@"天气" english:@"Weather" aliases:@[]],
            [MacWSAppShortcut shortcut:@"sublime" symbol:@"chevron.left.forwardslash.chevron.right"
                               chinese:@"Sublime Text" english:@"Sublime Text" aliases:@[]],
            [MacWSAppShortcut shortcut:@"steam" symbol:@"gamecontroller"
                               chinese:@"Steam" english:@"Steam" aliases:@[]],
            [MacWSAppShortcut shortcut:@MACWS_CONTROL_APP_CS2 symbol:@"gamecontroller.fill"
                               chinese:@"Counter-Strike 2（离线）" english:@"Counter-Strike 2 (Offline)"
                               aliases:@[@"counter-strike 2", @"counter strike 2", @"反恐精英 2"]],
            [MacWSAppShortcut shortcut:@MACWS_CONTROL_APP_CS2_ONLINE symbol:@"network"
                               chinese:@"Counter-Strike 2（联机测试）" english:@"Counter-Strike 2 (Online Preview)"
                               aliases:@[]],
            [MacWSAppShortcut shortcut:@"amadine" symbol:@"paintbrush.pointed"
                               chinese:@"Amadine" english:@"Amadine" aliases:@[]],
            [MacWSAppShortcut shortcut:@"word" symbol:@"doc.richtext"
                               chinese:@"Word" english:@"Word" aliases:@[@"microsoft word"]],
            [MacWSAppShortcut shortcut:@"excel" symbol:@"tablecells"
                               chinese:@"Excel" english:@"Excel" aliases:@[@"microsoft excel"]],
            [MacWSAppShortcut shortcut:@"powerpoint" symbol:@"play.rectangle"
                               chinese:@"PowerPoint" english:@"PowerPoint" aliases:@[@"microsoft powerpoint", @"ppt"]],
        ];
    });
    return shortcuts;
}

MacWSAppShortcut *MacWSShortcutForQuery(NSString *query) {
    NSString *key = [query.lowercaseString stringByTrimmingCharactersInSet:
        NSCharacterSet.whitespaceAndNewlineCharacterSet];
    for (MacWSAppShortcut *shortcut in MacWSAppShortcuts()) {
        if ([shortcut matchesShortcut:key]) return shortcut;
    }
    return nil;
}

BOOL MacWSIsAppShortcutURL(NSString *action) {
    if ([action isEqualToString:@"asphalt"]) return YES; // Existing URL-only shortcut.
    for (MacWSAppShortcut *shortcut in MacWSAppShortcuts()) {
        if (!shortcut.requiresConfirmation && [action isEqualToString:shortcut.identifier])
            return YES;
    }
    return NO;
}

@implementation MacWSInstalledApp {
    NSArray<NSString *> *_searchTerms;
}

+ (instancetype)appAtPath:(NSString *)guestPath info:(NSDictionary *)info {
    MacWSInstalledApp *app = [self new];
    app->_guestPath = [guestPath copy];
    app->_name = guestPath.lastPathComponent.stringByDeletingPathExtension;
    NSMutableArray *terms = [NSMutableArray arrayWithObject:guestPath.lastPathComponent];
    for (NSString *key in @[@"CFBundleDisplayName", @"CFBundleName", @"CFBundleIdentifier"]) {
        NSString *value = info[key];
        if ([value isKindOfClass:NSString.class] && value.length && value.length <= 256)
            [terms addObject:value];
    }
    app->_searchTerms = [terms copy];
    return app;
}

- (BOOL)matchesQuery:(NSString *)query {
    if (!query.length) return YES;
    for (NSString *term in _searchTerms) {
        if ([term localizedCaseInsensitiveContainsString:query]) return YES;
    }
    return NO;
}
@end

// Anchor discovery at the trusted guest root. Never follow symlinks inside
// the guest, enter nested helper apps, or load an NSBundle in the Host.
static const int kAppDirectory = O_RDONLY | O_CLOEXEC | O_DIRECTORY | O_NOFOLLOW_ANY;

static NSDictionary *ReadAppInfo(int directory, NSString *bundle) {
    NSString *relative = [bundle stringByAppendingPathComponent:@"Contents"];
    int contents = openat(directory, relative.fileSystemRepresentation, kAppDirectory);
    if (contents < 0) return nil;
    NSDictionary *info = MacWSReadAppManifest(contents);
    NSString *executable = MacWSBundleExecutableName(info);
    int bin = executable ? openat(contents, "MacOS", kAppDirectory) : -1;
    close(contents);
    if (bin < 0) return nil;
    // access(X_OK) asks the iOS kernel whether it would run this guest image.
    struct stat mode;
    BOOL regular = !fstatat(bin, executable.fileSystemRepresentation, &mode, AT_SYMLINK_NOFOLLOW)
        && S_ISREG(mode.st_mode) && (mode.st_mode & (S_IXUSR | S_IXGRP | S_IXOTH));
    close(bin);
    return regular ? info : nil;
}

NSArray<MacWSInstalledApp *> *MacWSReadInstalledApps(NSString *rootFS) {
    int root = open(rootFS.fileSystemRepresentation, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (root < 0) return @[];
    NSMutableArray<MacWSInstalledApp *> *items = [NSMutableArray array];
    for (NSString *directory in @[@"Applications", @"Users/mobile/Applications", @"Users/root/Applications"]) {
        int fd = openat(root, directory.fileSystemRepresentation, kAppDirectory);
        if (fd < 0) continue;
        DIR *dir = fdopendir(fd);
        if (!dir) {
            close(fd);
            continue;
        }
        struct dirent *entry;
        while ((entry = readdir(dir))) {
            if (entry->d_name[0] == '.') continue;
            @autoreleasepool {
                NSString *name = [NSString stringWithUTF8String:entry->d_name];
                if (![name.pathExtension.lowercaseString isEqualToString:@"app"]) continue;
                NSDictionary *info = ReadAppInfo(dirfd(dir), name);
                if (!info) continue;
                NSString *path = [NSString stringWithFormat:@"/%@/%@", directory, name];
                [items addObject:[MacWSInstalledApp appAtPath:path info:info]];
            }
        }
        closedir(dir);
    }
    close(root);
    [items sortUsingComparator:^NSComparisonResult(MacWSInstalledApp *a, MacWSInstalledApp *b) {
        NSComparisonResult order = [a.name localizedStandardCompare:b.name];
        return order == NSOrderedSame ? [a.guestPath compare:b.guestPath] : order;
    }];
    return [items copy];
}
