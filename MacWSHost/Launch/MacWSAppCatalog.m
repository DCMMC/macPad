#import "MacWSAppCatalog.h"
#import "macws_app_bundle.h"
#import "macws_control_protocol.h"
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>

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
    BOOL hoi4 = [identifier isEqualToString:@MACWS_CONTROL_APP_HOI4];
    item->_hiddenWhenUnavailable = hoi4 || item.requiresConfirmation ||
        [identifier isEqualToString:@MACWS_CONTROL_APP_CS2];
    if (hoi4) {
        item->_availabilityKey = @MACWS_CONTROL_KEY_HOI4_AVAILABLE;
    } else if (item.hiddenWhenUnavailable) {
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
            [MacWSAppShortcut shortcut:@MACWS_CONTROL_APP_HOI4 symbol:@"map.fill"
                               chinese:@"钢铁雄心 IV" english:@"Hearts of Iron IV"
                               aliases:@[@"钢铁雄心4", @"钢铁雄心四", @"钢4", @"钢四",
                                         @"hoi 4", @"hearts of iron 4"]],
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

static NSString *CatalogText(id value, NSUInteger limit) {
    if (![value isKindOfClass:NSString.class] || ![value length] || [value length] > limit ||
        [value rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location != NSNotFound)
        return @"";
    return [value stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
}

@implementation MacWSInstalledApp {
    NSArray<NSString *> *_searchTerms;
}

+ (instancetype)appAtPath:(NSString *)guestPath info:(NSDictionary *)info {
    MacWSInstalledApp *app = [self new];
    app->_guestPath = [guestPath copy];
    app->_name = guestPath.lastPathComponent.stringByDeletingPathExtension;
    app->_version = CatalogText(info[@"CFBundleShortVersionString"], 80);
    if (!app->_version.length) app->_version = CatalogText(info[@"CFBundleVersion"], 80);
    NSString *identifier = info[@"CFBundleIdentifier"];
    app->_bundleIdentifier = [CatalogText(identifier, 255) isEqual:identifier] ? identifier : @"";
    NSMutableArray *terms = [NSMutableArray arrayWithObjects:guestPath.lastPathComponent, app.name, nil];
    for (NSString *key in @[@"CFBundleDisplayName", @"CFBundleName", @"CFBundleIdentifier"]) {
        NSString *value = info[key];
        if ([value isKindOfClass:NSString.class] && value.length && value.length <= 256)
            [terms addObject:value];
    }
    if (app.version.length) [terms addObject:app.version];
    app->_searchTerms = [terms copy];
    return app;
}

- (BOOL)matchesShortcutAlias:(MacWSAppShortcut *)shortcut {
    for (NSString *term in _searchTerms) {
        if ([shortcut matchesShortcut:term.lowercaseString]) return YES;
    }
    return NO;
}

- (BOOL)matchesQuery:(NSString *)query {
    if (!query.length) return YES;
    for (NSString *term in _searchTerms) {
        if ([term localizedCaseInsensitiveContainsString:query]) return YES;
    }
    return NO;
}
@end

// Keep alias matching local to the picker. It must never assign a shortcut
// to an installed bundle or change the order of Open With results.
NSArray<MacWSInstalledApp *> *MacWSMatchingApps(NSArray<MacWSInstalledApp *> *apps, NSString *query) {
    if (!query.length) return apps;
    MacWSAppShortcut *shortcut = MacWSShortcutForQuery(query);
    NSMutableArray *matches = [NSMutableArray array];
    for (MacWSInstalledApp *app in apps) {
        if ([app matchesQuery:query] || (shortcut && [app matchesShortcutAlias:shortcut]))
            [matches addObject:app];
    }
    return [matches copy];
}

BOOL MacWSShortcutNeedsPicker(NSArray<MacWSInstalledApp *> *matches) {
    if (matches.count != 1) return matches.count > 1;
    // A user copy may be the only result while the workspace shortcut is
    // absent. Show its path before opening it, even for an exact name hit.
    return [matches.firstObject.guestPath hasPrefix:@"/Users/"];
}

NSArray<MacWSInstalledApp *> *MacWSOtherAppCopies(NSArray<MacWSInstalledApp *> *apps,
                                                  NSString *failedPath) {
    NSString *identifier = nil;
    for (MacWSInstalledApp *app in apps) {
        if ([app.guestPath isEqualToString:failedPath]) {
            identifier = app.bundleIdentifier;
            break;
        }
    }
    if (!identifier.length) return @[];
    NSMutableArray *copies = [NSMutableArray array];
    for (MacWSInstalledApp *app in apps) {
        if ([app.guestPath isEqualToString:failedPath] ||
            ![app.bundleIdentifier isEqualToString:identifier]) continue;
        if ([app.guestPath hasPrefix:@MACWS_USER_APP_ROOT] || MacWSLocalInstallSource(app))
            [copies addObject:app];
    }
    return [copies copy];
}

NSURL *MacWSLocalInstallSource(MacWSInstalledApp *app) {
    // This action copies a catalog entry through the regular unprivileged
    // importer. Do not accept a search string, identifier or arbitrary URL.
    NSString *path = app.guestPath;
    if (![path.stringByDeletingLastPathComponent isEqualToString:@"/Applications"] ||
        ![path.lastPathComponent.pathExtension.lowercaseString isEqualToString:@"app"] ||
        [path.lastPathComponent hasPrefix:@"."]) return nil;
    return [NSURL fileURLWithPath:[@"/var/mnt/rootfs" stringByAppendingString:path] isDirectory:YES];
}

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

static void ReadAppDirectory(int root, NSString *directory,
                             void (^addApp)(NSString *, NSDictionary *)) {
    int fd = openat(root, directory.fileSystemRepresentation, kAppDirectory);
    if (fd < 0) return;
    DIR *dir = fdopendir(fd);
    if (!dir) {
        close(fd);
        return;
    }
    struct dirent *entry;
    while ((entry = readdir(dir))) {
        if (entry->d_name[0] == '.') continue;
        @autoreleasepool {
            NSString *name = [NSString stringWithUTF8String:entry->d_name];
            if (![name.pathExtension.lowercaseString isEqualToString:@"app"]) continue;
            NSDictionary *info = ReadAppInfo(dirfd(dir), name);
            if (info) addApp([NSString stringWithFormat:@"/%@/%@", directory, name], info);
        }
    }
    closedir(dir);
}

static void SortApps(NSMutableArray<MacWSInstalledApp *> *apps) {
    [apps sortUsingComparator:^NSComparisonResult(MacWSInstalledApp *a, MacWSInstalledApp *b) {
        NSComparisonResult order = [a.name localizedStandardCompare:b.name];
        return order == NSOrderedSame ? [a.guestPath compare:b.guestPath] : order;
    }];
}

NSString *MacWSWorkspaceShortcutPath(NSString *identifier) {
    // Mirror only the /Applications profiles in hostd. Search terms, bundle
    // identifiers and third-party metadata never select a launch profile.
    static NSDictionary<NSString *, NSString *> *paths;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        paths = @{
            @"vscode": @"/Applications/Visual Studio Code.app",
            @"sublime": @"/Applications/Sublime Text.app",
            @"steam": @"/Applications/Steam.app",
            @"amadine": @"/Applications/Amadine.app",
            @"word": @"/Applications/Microsoft Word.app",
            @"excel": @"/Applications/Microsoft Excel.app",
            @"powerpoint": @"/Applications/Microsoft PowerPoint.app",
        };
    });
    return paths[identifier];
}

NSArray<MacWSInstalledApp *> *MacWSReadShortcutChoices(NSString *rootFS, NSString *identifier) {
    NSString *path = MacWSWorkspaceShortcutPath(identifier);
    if (!path) return @[];
    int root = open(rootFS.fileSystemRepresentation, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (root < 0) return @[];
    NSDictionary *info = ReadAppInfo(root, [path substringFromIndex:1]);
    if (!info) {
        close(root);
        return @[];
    }
    MacWSInstalledApp *workspace = [MacWSInstalledApp appAtPath:path info:info];
    NSMutableArray *copies = [NSMutableArray array];
    ReadAppDirectory(root, @"Users/mobile/Applications", ^(NSString *guestPath, NSDictionary *manifest) {
        MacWSInstalledApp *app = [MacWSInstalledApp appAtPath:guestPath info:manifest];
        if ([app.name isEqualToString:workspace.name] ||
            (workspace.bundleIdentifier.length &&
             [app.bundleIdentifier isEqualToString:workspace.bundleIdentifier]))
            [copies addObject:app];
    });
    close(root);
    if (!copies.count) return @[];
    SortApps(copies);
    [copies insertObject:workspace atIndex:0];
    return [copies copy];
}

// Guest declarations are untrusted hints. Never register them in iPadOS or
// resolve arbitrary guest-supplied identifiers through the Host's type registry.
static NSArray *DeclarationList(id value) {
    return [value isKindOfClass:NSArray.class] && [value count] <= 4096 ? value : nil;
}

static NSString *DeclarationString(id value) {
    return [value isKindOfClass:NSString.class] && [value length] && [value length] <= 255
        ? [value lowercaseString] : nil;
}

static BOOL IncludesExtension(id extensions, NSString *suffix) {
    for (id entry in DeclarationList(extensions)) {
        if ([DeclarationString(entry) isEqualToString:suffix]) return YES;
    }
    return NO;
}

typedef NS_ENUM(NSUInteger, DocumentMatch) {
    DocumentExact, DocumentFamily, DocumentOther
};

static DocumentMatch MatchDocument(NSDictionary *info, NSString *suffix,
                                   NSString *identifier, NSSet<NSString *> *families) {
    NSMutableSet *claimed = [NSMutableSet set];
    // A binary plist may share one large nested list across many entries.
    // Bound per-app work even when the serialized manifest is small.
    NSUInteger budget = 16384;
    for (id entry in DeclarationList(info[@"CFBundleDocumentTypes"])) {
        if (![entry isKindOfClass:NSDictionary.class]) continue;
        id role = entry[@"CFBundleTypeRole"], rank = entry[@"LSHandlerRank"];
        if (role && ![@[@"Editor", @"Viewer"] containsObject:role]) continue;
        if (rank && ![@[@"Owner", @"Default", @"Alternate"] containsObject:rank]) continue;
        // LSItemContentTypes supersedes legacy filename extensions.
        if (!entry[@"LSItemContentTypes"]) {
            NSUInteger count = DeclarationList(entry[@"CFBundleTypeExtensions"]).count;
            if (count > budget) return DocumentOther;
            budget -= count;
            if (IncludesExtension(entry[@"CFBundleTypeExtensions"], suffix)) return DocumentExact;
            continue;
        }
        NSArray *types = DeclarationList(entry[@"LSItemContentTypes"]);
        if (types.count > budget) return DocumentOther;
        budget -= types.count;
        for (id value in types) {
            NSString *type = DeclarationString(value);
            if (!type || [@[@"public.item", @"public.data", @"public.content", @"*"]
                          containsObject:type]) continue;
            if ([type isEqualToString:identifier]) return DocumentExact;
            [claimed addObject:type];
        }
    }
    if (!claimed.count) return DocumentOther;
    // A type declaration alone does not mean the app accepts that document.
    for (NSString *key in @[@"UTExportedTypeDeclarations", @"UTImportedTypeDeclarations"]) {
        for (id entry in DeclarationList(info[key])) {
            if (![entry isKindOfClass:NSDictionary.class]) continue;
            NSString *type = DeclarationString(entry[@"UTTypeIdentifier"]);
            if (!type || ![claimed containsObject:type]) continue;
            id tags = entry[@"UTTypeTagSpecification"];
            if (![tags isKindOfClass:NSDictionary.class]) continue;
            id extensions = tags[@"public.filename-extension"];
            NSUInteger count = DeclarationList(extensions).count;
            if (count > budget) return DocumentOther;
            budget -= count;
            if ([DeclarationString(extensions) isEqualToString:suffix] ||
                IncludesExtension(extensions, suffix)) return DocumentExact;
        }
    }
    return [claimed intersectsSet:families] ? DocumentFamily : DocumentOther;
}

NSArray<MacWSInstalledApp *> *MacWSReadInstalledApps(NSString *rootFS) {
    return MacWSReadInstalledAppsForDocument(rootFS, @"");
}

void MacWSLoadAppCatalog(void (^completion)(NSArray<MacWSInstalledApp *> *)) {
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        NSArray *apps = MacWSReadInstalledApps(@"/var/mnt/rootfs");
        dispatch_async(dispatch_get_main_queue(), ^{ completion(apps); });
    });
}

NSArray<MacWSInstalledApp *> *MacWSReadInstalledAppsForDocument(
        NSString *rootFS, NSString *documentName) {
    int root = open(rootFS.fileSystemRepresentation, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (root < 0) return @[];
    NSString *suffix = DeclarationString(documentName.pathExtension);
    if ([suffix isEqualToString:@"*"]) suffix = nil;
    UTType *type = suffix ? [UTType typeWithFilenameExtension:suffix] : nil;
    NSMutableSet *families = [NSMutableSet set];
    for (UTType *parent in type.supertypes) [families addObject:parent.identifier.lowercaseString];
    NSArray<NSMutableArray<MacWSInstalledApp *> *> *groups =
        @[[NSMutableArray array], [NSMutableArray array], [NSMutableArray array]];
    void (^addApp)(NSString *, NSDictionary *) = ^(NSString *path, NSDictionary *info) {
        DocumentMatch match = suffix
            ? MatchDocument(info, suffix, type.identifier.lowercaseString, families)
            : DocumentOther;
        [groups[match] addObject:[MacWSInstalledApp appAtPath:path info:info]];
    };
    for (NSString *directory in MacWSAppLibraryDirectories())
        ReadAppDirectory(root, directory, addApp);
    // Read the one known bundle relative to the guest root. Never follow
    // Safari.app links or enumerate sibling bundles in the mounted Cryptex.
    NSString *safari = @MACWS_SAFARI_APP_PATH;
    NSDictionary *info = ReadAppInfo(root, [safari substringFromIndex:1]);
    if ([@"com.apple.Safari" isEqual:info[@"CFBundleIdentifier"]] &&
        [@"Safari" isEqual:info[@"CFBundleExecutable"]] &&
        [@"APPL" isEqual:info[@"CFBundlePackageType"]])
        addApp(safari, info);
    close(root);
    NSMutableArray *items = [NSMutableArray array];
    for (NSMutableArray *group in groups) {
        SortApps(group);
        [items addObjectsFromArray:group];
    }
    return [items copy];
}
