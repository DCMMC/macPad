// Private to MacWSHOI4Launcher. Nothing here starts Steam, executes Workshop
// code, writes to the depot or touches the user's save directory.
#pragma once
#import <Foundation/Foundation.h>
#include <dirent.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

// Clausewitz settings and Valve's text manifest both contain nested records.
// Retain the original ranges so a change of language changes only one value.
@interface HOIField : NSObject
@property(copy) NSString *key, *text;
@property NSRange range;
@property(copy) NSArray<HOIField *> *items;
@end
@implementation HOIField
@end

static void HOISkip(NSScanner *s) {
    while (YES) {
        [s scanCharactersFromSet:NSCharacterSet.whitespaceAndNewlineCharacterSet intoString:nil];
        if (![s scanString:@"#" intoString:nil] && ![s scanString:@"//" intoString:nil]) return;
        [s scanUpToCharactersFromSet:NSCharacterSet.newlineCharacterSet intoString:nil];
    }
}

static NSString *HOIAtom(NSScanner *s) {
    if ([s scanString:@"\"" intoString:nil]) {
        NSUInteger start = s.scanLocation;
        while (!s.isAtEnd) {
            [s scanUpToCharactersFromSet:[NSCharacterSet characterSetWithCharactersInString:@"\"\\"]
                              intoString:nil];
            NSUInteger end = s.scanLocation;
            if ([s scanString:@"\"" intoString:nil])
                return [s.string substringWithRange:NSMakeRange(start, end - start)];
            if (![s scanString:@"\\" intoString:nil] || s.isAtEnd) break;
            s.scanLocation++;
        }
        return nil;
    }
    NSString *word = nil;
    [s scanUpToCharactersFromSet:[NSCharacterSet characterSetWithCharactersInString:@"{}=\"# \t\r\n"]
                      intoString:&word];
    return word;
}

static NSArray<HOIField *> *HOIFields(NSScanner *s, BOOL vdf, NSUInteger depth, NSUInteger *budget) {
    if (depth > 24) return nil;
    NSMutableArray *items = [NSMutableArray array];
    while (YES) {
        HOISkip(s);
        if (s.isAtEnd) return depth ? nil : items;
        if ([s scanString:@"}" intoString:nil]) return depth ? items : nil;
        if (!*budget) return nil;
        (*budget)--;
        HOIField *item = [HOIField new];
        NSUInteger start = s.scanLocation;
        NSString *key = HOIAtom(s);
        if (!key) return nil;
        NSUInteger end = s.scanLocation;
        HOISkip(s);
        if (!vdf && ![s scanString:@"=" intoString:nil]) {
            if (!depth) return nil;
            item.text = key;
        } else {
            if (!key.length) return nil;
            item.key = key;
            HOISkip(s);
            start = s.scanLocation;
            if ([s scanString:@"{" intoString:nil]) {
                item.items = HOIFields(s, vdf, depth + 1, budget);
                if (!item.items) return nil;
            } else {
                item.text = HOIAtom(s);
                if (!item.text) return nil;
            }
            end = s.scanLocation;
        }
        item.range = NSMakeRange(start, end - start);
        [items addObject:item];
    }
}

static NSArray<HOIField *> *HOIParse(NSString *text, BOOL vdf) {
    if (!text || [text rangeOfString:@"\0"].location != NSNotFound) return nil;
    NSScanner *s = [NSScanner scannerWithString:text];
    s.charactersToBeSkipped = nil;
    [s scanString:@"\uFEFF" intoString:nil];
    NSUInteger budget = 32768;
    return HOIFields(s, vdf, 0, &budget);
}

// Distinguish a missing field from malformed or ambiguous configuration.
static HOIField *HOIFind(NSArray<HOIField *> *fields, NSString *key, BOOL *valid) {
    HOIField *result = nil;
    for (HOIField *f in fields) {
        if (f.key && [f.key caseInsensitiveCompare:key] == NSOrderedSame) {
            if (result) *valid = NO;
            result = f;
        }
    }
    return result;
}

static NSString *HOILanguage(NSString *source, NSString *selection, NSString **current) {
    NSArray *root = HOIParse(source, NO);
    if (!root) return nil;
    BOOL valid = YES;
    HOIField *system = HOIFind(root, @"System", &valid);
    HOIField *language = HOIFind(system.items, @"language", &valid);
    HOIField *value = HOIFind(language.items, @"value", &valid);
    if (!valid || (system && !system.items) || (language && !language.items) ||
        (value && !value.text)) return nil;
    if (current) *current = value.text;
    if (!selection || [value.text isEqual:selection]) return source;
    if (![selection hasPrefix:@"l_"] || selection.length > 48 ||
        [selection rangeOfCharacterFromSet:[NSCharacterSet characterSetWithCharactersInString:
            @"abcdefghijklmnopqrstuvwxyz_"].invertedSet].location != NSNotFound) return nil;
    NSString *quoted = [NSString stringWithFormat:@"\"%@\"", selection];
    if (value) return [source stringByReplacingCharactersInRange:value.range withString:quoted];
    BOOL hasVersion = HOIFind(language.items, @"version", &valid) != nil;
    if (!valid) return nil;
    NSString *body = [NSString stringWithFormat:@"\r\n\t\tvalue=%@%@\r\n\t", quoted,
                      hasVersion ? @"" : @"\r\n\t\tversion=0"];
    if (!language) body = [NSString stringWithFormat:@"\r\n\t\"language\"={%@}\r\n", body];
    if (!system) return [source stringByAppendingFormat:@"%@\"System\"={%@}\r\n",
                        source.length ? @"\r\n" : @"", body];
    return [source stringByReplacingCharactersInRange:NSMakeRange((language ?: system).range.location+1, 0)
                                           withString:body];
}

static BOOL HOICanonical(NSString *path, BOOL directory) {
    char where[PATH_MAX];
    const char *name = path.fileSystemRepresentation;
    struct stat info;
    return name && realpath(name, where) && !strcmp(name, where) &&
        !lstat(name, &info) && (directory ? S_ISDIR(info.st_mode) : S_ISREG(info.st_mode));
}

// Missing optional configuration is represented by empty data. Never treat
// an unreadable, linked, oversized or incomplete file as an empty profile.
static NSData *HOIRead(NSString *path, NSUInteger limit, BOOL optional) {
    struct stat st;
    const char *name = path.fileSystemRepresentation;
    if (lstat(name, &st)) return optional && errno == ENOENT ? NSData.data : nil;
    if (!HOICanonical(path, NO)) return nil;
    int fd = open(name, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0) return nil;
    NSMutableData *data = nil;
    if (!fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_size >= 0 && (uint64_t)st.st_size <= limit) {
        data = [NSMutableData dataWithLength:(NSUInteger)st.st_size];
        NSUInteger used = 0;
        while (used < data.length) {
            ssize_t n = read(fd, (char *)data.mutableBytes + used, data.length - used);
            if (n < 0 && errno == EINTR) continue;
            if (n <= 0) { data = nil; break; }
            used += n;
        }
        char tail;
        if (read(fd, &tail, 1) != 0) data = nil;
    }
    close(fd);
    return data;
}

static NSString *HOIText(NSData *data) {
    return data ? [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding] : nil;
}

static id HOIJSON(NSData *data, Class kind) {
    id obj = data.length ? [NSJSONSerialization JSONObjectWithData:data options:0 error:NULL] : nil;
    return [obj isKindOfClass:kind] ? obj : nil;
}

static BOOL HOIDigits(NSString *item) {
    return item.length > 0 && item.length <= 20 && ![item hasPrefix:@"0"] &&
        [item rangeOfCharacterFromSet:[NSCharacterSet characterSetWithCharactersInString:
            @"0123456789"].invertedSet].location == NSNotFound;
}

static BOOL HOIVersionMatches(NSString *game, NSString *required) {
    NSArray *version = [game componentsSeparatedByString:@"."];
    NSArray *pattern = [required componentsSeparatedByString:@"."];
    if (version.count != 3 || pattern.count != 3) return NO;
    for (NSUInteger i = 0; i < 3; ++i) {
        if (i == 2 && [pattern[i] isEqual:@"*"]) continue;
        if (![version[i] isEqual:pattern[i]]) return NO;
    }
    return YES;
}

static NSString *const HOIMarker = @"# macPad Steam Workshop 394360\n";

@interface HOIMod : NSObject
@property(copy) NSString *item, *name, *version, *file, *descriptor;
@property BOOL compatible;
@end
@implementation HOIMod
@end

// Accept metadata from an installed, unpacked Workshop item only. A remote
// descriptor cannot pick its own source directory or replace a local .mod.
static HOIMod *HOIWorkshopMod(NSString *base, NSString *item, NSString *game) {
    if (!HOIDigits(item)) return nil;
    NSString *dir = [base stringByAppendingPathComponent:item];
    NSString *source = HOIText(HOIRead([dir stringByAppendingPathComponent:@"descriptor.mod"],
                                       65536, NO));
    NSArray *entries = HOIParse(source, NO);
    BOOL valid = YES;
    NSString *name = HOIFind(entries, @"name", &valid).text;
    NSString *remote = HOIFind(entries, @"remote_file_id", &valid).text;
    NSString *version = HOIFind(entries, @"supported_version", &valid).text;
    if (!valid || !name.length || name.length > 256 || version.length > 48 ||
        [name rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location != NSNotFound ||
        (version && [version rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location != NSNotFound) ||
        ![remote isEqual:item] || HOIFind(entries, @"path", &valid) ||
        HOIFind(entries, @"archive", &valid)) return nil;
    for (HOIField *entry in entries) {
        if (!entry.key.length || [entry.key rangeOfCharacterFromSet:
            [NSCharacterSet characterSetWithCharactersInString:@"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_0123456789"].invertedSet].location != NSNotFound)
            return nil;
        if ([entry.key caseInsensitiveCompare:@"replace_path"] == NSOrderedSame &&
            (!entry.text.length || entry.text.isAbsolutePath ||
             [entry.text.pathComponents containsObject:@".."] || [entry.text containsString:@"\\"])) return nil;
    }
    if ([source hasPrefix:@"\uFEFF"]) source = [source substringFromIndex:1];
    HOIMod *mod = [HOIMod new];
    mod.item = item;
    mod.name = name;
    mod.version = version ?: @"";
    mod.compatible = HOIVersionMatches(game, version);
    mod.file = [NSString stringWithFormat:@"mod/macpad_ugc_%@.mod", item];
    mod.descriptor = [NSString stringWithFormat:@"%@%@\npath=\"%@\"\n", HOIMarker, source, dir];
    return mod;
}

static NSArray<HOIMod *> *HOIWorkshop(NSString *workshop, NSString *game, NSUInteger *skipped) {
    NSString *manifest = [workshop stringByAppendingPathComponent:@"appworkshop_394360.acf"];
    NSData *bytes = HOIRead(manifest, 2 << 20, YES);
    if (!bytes) return nil;
    if (!bytes.length) return @[];
    NSArray *root = HOIParse(HOIText(bytes), YES);
    BOOL valid = YES;
    NSArray *app = HOIFind(root, @"AppWorkshop", &valid).items;
    NSString *appid = HOIFind(app, @"appid", &valid).text;
    HOIField *installed = HOIFind(app, @"WorkshopItemsInstalled", &valid);
    if (!valid || ![appid isEqual:@"394360"] || (installed && !installed.items) ||
        installed.items.count > 512) return nil;
    NSString *base = [workshop stringByAppendingPathComponent:@"content/394360"];
    NSMutableSet *seen = [NSMutableSet set];
    NSMutableArray *list = [NSMutableArray array];
    for (HOIField *f in installed.items) {
        if (!HOIDigits(f.key) || !f.items || [seen containsObject:f.key]) return nil;
        [seen addObject:f.key];
        HOIMod *mod = HOIWorkshopMod(base, f.key, game);
        if (mod) [list addObject:mod];
        else if (skipped) ++*skipped;
    }
    return list;
}

static BOOL HOIStringList(id obj) {
    if (![obj isKindOfClass:NSArray.class]) return NO;
    for (id entry in obj) if (![entry isKindOfClass:NSString.class]) return NO;
    return YES;
}

static NSArray *HOILanguageOptions(NSString *depot) {
    NSData *layout = HOIRead([depot stringByAppendingPathComponent:@"settings-layout.json"],
                             256 << 10, NO);
    NSMutableArray *options = [NSMutableArray array];
    NSMutableSet *seen = [NSMutableSet set];
    for (id section in HOIJSON(layout, NSArray.class)) {
        if (![section isKindOfClass:NSDictionary.class] || ![section[@"category"] isEqual:@"System"] ||
            ![section[@"settings"] isKindOfClass:NSArray.class]) continue;
        for (id setting in section[@"settings"]) {
            if (![setting isKindOfClass:NSDictionary.class] || ![setting[@"name"] isEqual:@"language"] ||
                ![setting[@"provider"] isEqual:@"lang"] || ![setting[@"options"] isKindOfClass:NSArray.class])
                continue;
            for (id item in setting[@"options"]) {
                if (![item isKindOfClass:NSDictionary.class]) continue;
                NSString *label = item[@"label"], *value = item[@"value"];
                if (![label isKindOfClass:NSString.class] || !label.length || label.length > 64 ||
                    ![value isKindOfClass:NSString.class] || !HOILanguage(@"", value, NULL) ||
                    [seen containsObject:value]) continue;
                [seen addObject:value];
                [options addObject:item];
            }
        }
    }
    return options.count && options.count <= 64 ? options : nil;
}

static BOOL HOICreateDirectory(NSString *path) {
    if (!HOICanonical(path.stringByDeletingLastPathComponent, YES)) return NO;
    if (mkdir(path.fileSystemRepresentation, 0700) && errno != EEXIST) return NO;
    return HOICanonical(path, YES);
}

static BOOL HOIManagedName(NSString *file) {
    NSString *prefix = @"mod/macpad_ugc_";
    if (![file hasPrefix:prefix] || ![file hasSuffix:@".mod"] || file.length <= prefix.length + 4)
        return NO;
    return HOIDigits([file substringWithRange:NSMakeRange(prefix.length, file.length - prefix.length - 4)]);
}

// The list of enabled mods is published last. Recheck each snapshot first
// and undo only our own exact writes if another application edits a file.
static BOOL HOICommit(NSArray<NSArray *> *changes) {
    NSMutableArray *done = [NSMutableArray array];
    for (NSArray *change in changes) {
        NSString *file = change[0];
        NSData *old = change[1], *data = change[2];
        struct stat st;
        BOOL existed = lstat(file.fileSystemRepresentation, &st) == 0;
        if ([HOIRead(file, 2 << 20, YES) isEqual:old] &&
            HOICanonical(file.stringByDeletingLastPathComponent, YES)) {
            if ([data isEqual:old]) continue;
            if ([data writeToFile:file options:NSDataWritingAtomic error:NULL]) {
                [done addObject:@[file, old, data, @(existed)]];
                continue;
            }
        }
        for (NSArray *entry in done.reverseObjectEnumerator) {
            if (![HOIRead(entry[0], 2 << 20, NO) isEqual:entry[2]]) continue;
            if ([entry[3] boolValue])
                [entry[1] writeToFile:entry[0] options:NSDataWritingAtomic error:NULL];
            else
                unlink([entry[0] fileSystemRepresentation]);
        }
        return NO;
    }
    return YES;
}

// These are local game descriptors, not an ownership list. Only ever write
// relative exclusions back to the player's existing launcher configuration.
static NSArray<NSDictionary *> *HOIDLC(NSString *depot) {
    NSString *root = [depot stringByAppendingPathComponent:@"dlc"];
    if (!HOICanonical(root, YES)) return nil;
    DIR *dir = opendir(root.fileSystemRepresentation);
    if (!dir) return nil;
    NSMutableArray *names = [NSMutableArray array];
    for (;;) {
        errno = 0;
        struct dirent *ent = readdir(dir);
        if (!ent) {
            if (errno) names = nil;
            break;
        }
        if (names.count >= 512) { names = nil; break; }
        NSString *leaf = [NSString stringWithUTF8String:ent->d_name];
        [names addObject:leaf ?: @""];
    }
    closedir(dir);
    if (!names) return nil;
    NSMutableArray *result = [NSMutableArray array];
    for (NSString *leaf in [names sortedArrayUsingSelector:@selector(compare:)].reverseObjectEnumerator) {
        if ([leaf rangeOfString:@"\\Adlc[0-9]{3}_[A-Za-z0-9_]{1,128}\\z"
                        options:NSRegularExpressionSearch].location == NSNotFound) continue;
        NSString *code = [leaf substringToIndex:6];
        NSString *folder = [NSString stringWithFormat:@"dlc/%@/", leaf];
        NSString *file = [NSString stringWithFormat:@"%@%@.dlc", folder, code];
        NSData *bytes = HOIRead([depot stringByAppendingPathComponent:file], 16384, NO);
        NSArray *fields = HOIParse(HOIText(bytes), NO);
        BOOL valid = YES;
        NSString *name = HOIFind(fields, @"name", &valid).text;
        NSString *path = HOIFind(fields, @"path", &valid).text;
        NSString *archive = HOIFind(fields, @"archive", &valid).text;
        NSString *steam = HOIFind(fields, @"steam_id", &valid).text;
        if (!valid || !name.length || name.length > 200 || !HOIDigits(steam) ||
            [name rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location != NSNotFound)
            continue;
        // Older packs omit the trailing slash. Accept only the descriptor's
        // own directory or its named archive, never a path from another pack.
        if (archive) {
            if (path || ![archive isEqual:[NSString stringWithFormat:@"%@%@.zip", folder, code]])
                continue;
        } else if (![path isEqual:folder] && ![path isEqual:[@"dlc/" stringByAppendingString:leaf]]) {
            continue;
        }
        [result addObject:@{@"file": file, @"name": name, @"id": steam, @"code": code}];
    }
    return result;
}

@interface HOIProfile : NSObject
@property(copy) NSString *version, *language, *profile, *workshop;
@property(copy) NSString *depot;
@property(copy) NSArray<NSDictionary *> *dlcs;
@property(copy) NSArray *options;
@property(copy) NSArray<HOIMod *> *mods;
@property(copy) NSDictionary *load;
@property(copy) NSData *settingsBytes, *loadBytes;
@property NSUInteger skipped;
@end

@implementation HOIProfile
- (NSString *)loadSteamApps:(NSString *)apps profile:(NSString *)profile {
    NSString *depot = [apps stringByAppendingPathComponent:@"common/Hearts of Iron IV"];
    NSDictionary *config = HOIJSON(HOIRead([depot stringByAppendingPathComponent:
        @"launcher-settings.json"], 65536, NO), NSDictionary.class);
    if (![config[@"gameId"] isEqual:@"hoi4"] || ![config[@"distPlatform"] isEqual:@"steam"] ||
        ![config[@"exePath"] isEqual:@"hoi4.app/Contents/MacOS/hoi4"] ||
        ![config[@"gameDataPath"] isEqual:@"~/Documents/Paradox Interactive/Hearts of Iron IV"] ||
        ![config[@"rawVersion"] isKindOfClass:NSString.class] || ![config[@"rawVersion"] length] ||
        [config[@"rawVersion"] length] > 48)
        return @"游戏安装目录或版本信息不匹配。请在 Steam 验证游戏文件。";
    self.version = config[@"rawVersion"];
    self.depot = depot;
    self.dlcs = HOIDLC(depot);
    self.options = HOILanguageOptions(depot);
    if (!_options) return @"无法读取游戏的语言列表。";
    self.profile = profile;
    self.workshop = [apps stringByAppendingPathComponent:@"workshop"];
    self.settingsBytes = HOIRead([profile stringByAppendingPathComponent:@"pdx_settings.txt"],
                                 1 << 20, YES);
    NSString *current = nil;
    if (!HOILanguage(HOIText(_settingsBytes), nil, &current))
        return @"无法安全更新 pdx_settings.txt。原文件未改动。";
    if (!current) {
        BOOL ok = YES;
        NSString *legacy = HOIText(HOIRead([profile stringByAppendingPathComponent:@"settings.txt"],
                                          1 << 20, YES));
        current = HOIFind(HOIParse(legacy, NO), @"language", &ok).text;
        if (!ok) current = nil;
    }
    self.language = current ?: @"l_english";
    self.loadBytes = HOIRead([profile stringByAppendingPathComponent:@"dlc_load.json"], 1 << 20, YES);
    self.load = _loadBytes.length ? HOIJSON(_loadBytes, NSDictionary.class) :
        @{@"enabled_mods": @[], @"disabled_dlcs": @[]};
    if (!_loadBytes || !_load || !HOIStringList(_load[@"enabled_mods"] ?: @[]) ||
        !HOIStringList(_load[@"disabled_dlcs"] ?: @[]))
        return @"无法读取 dlc_load.json。已保留现有模组与 DLC 设置。";
    _skipped = 0;
    self.mods = HOIWorkshop(_workshop, _version, &_skipped);
    return nil;
}

- (NSString *)saveLanguage:(NSString *)language enabled:(NSSet<NSString *> *)selected
                dlcChanges:(NSDictionary<NSString *, NSNumber *> *)edits {
    if (![[_options valueForKey:@"value"] containsObject:language]) return @"请选择游戏已安装的语言。";
    NSString *settings = HOILanguage(HOIText(_settingsBytes), language, NULL);
    if (!settings) return @"无法更新语言设置。";
    NSString *folder = [_profile stringByAppendingPathComponent:@"mod"];
    if (!HOICreateDirectory(_profile.stringByDeletingLastPathComponent) ||
        !HOICreateDirectory(_profile) || (selected.count && !HOICreateDirectory(folder)))
        return @"无法创建用户游戏设置目录。";
    NSMutableArray *changes = [NSMutableArray array];
    NSMutableArray *enabled = [(_load[@"enabled_mods"] ?: @[]) mutableCopy];
    NSMutableArray *disabled = [(_load[@"disabled_dlcs"] ?: @[]) mutableCopy];
    if (edits.count) {
        if (![_dlcs isEqual:HOIDLC(_depot)]) return @"DLC 清单已改变。请刷新后再开始。";
        NSUInteger matched = 0;
        for (NSDictionary *item in _dlcs) {
            NSString *file = item[@"file"];
            NSNumber *allowed = edits[file];
            if (!allowed) continue;
            ++matched;
            if (allowed.boolValue) [disabled removeObject:file];
            else if (![disabled containsObject:file]) [disabled addObject:file];
        }
        if (matched != edits.count) return @"找不到所选 DLC。请刷新后再开始。";
    }
    if (_mods) {
        NSArray<HOIMod *> *fresh = HOIWorkshop(_workshop, _version, NULL);
        if (!fresh || ![[fresh valueForKey:@"descriptor"] isEqual:[_mods valueForKey:@"descriptor"]])
            return @"创意工坊清单已改变。请刷新后再开始。";
        for (NSString *name in [enabled copy]) {
            if (!HOIManagedName(name) || [selected containsObject:name]) continue;
            NSString *file = [_profile stringByAppendingPathComponent:name];
            NSData *old = HOIRead(file, 128 << 10, YES);
            if (old && (!old.length || [HOIText(old) hasPrefix:HOIMarker])) [enabled removeObject:name];
        }
        NSUInteger matched = 0;
        for (HOIMod *mod in _mods) {
            if (![selected containsObject:mod.file]) continue;
            NSString *file = [_profile stringByAppendingPathComponent:mod.file];
            NSData *old = HOIRead(file, 128 << 10, YES);
            if (!old || ([NSFileManager.defaultManager fileExistsAtPath:file] &&
                        ![HOIText(old) hasPrefix:HOIMarker]))
                return @"模组描述文件已被其他程序使用。请检查用户 mod 目录。";
            [changes addObject:@[file, old, [mod.descriptor dataUsingEncoding:NSUTF8StringEncoding]]];
            if (![enabled containsObject:mod.file]) [enabled addObject:mod.file];
            ++matched;
        }
        if (matched != selected.count) return @"部分模组尚未下载完成。";
    } else if (selected.count) return @"请刷新创意工坊清单。";
    NSString *pdx = [_profile stringByAppendingPathComponent:@"pdx_settings.txt"];
    [changes addObject:@[pdx, _settingsBytes, [settings dataUsingEncoding:NSUTF8StringEncoding]]];
    NSData *json = _loadBytes;
    BOOL modsChanged = ![enabled isEqual:(_load[@"enabled_mods"] ?: @[])];
    BOOL dlcChanged = ![disabled isEqual:(_load[@"disabled_dlcs"] ?: @[])];
    if (modsChanged || dlcChanged) {
        NSMutableDictionary *output = _load.mutableCopy;
        if (modsChanged) output[@"enabled_mods"] = enabled;
        if (dlcChanged) output[@"disabled_dlcs"] = disabled;
        json = [NSJSONSerialization dataWithJSONObject:output
            options:NSJSONWritingPrettyPrinted | NSJSONWritingWithoutEscapingSlashes error:NULL];
        if (!json || json.length > (1 << 20)) return @"无法保存模组与 DLC 配置。";
    }
    [changes addObject:@[[_profile stringByAppendingPathComponent:@"dlc_load.json"], _loadBytes, json]];
    if (!HOICommit(changes)) return @"设置被其他程序更改或无法写入。请刷新后重试。";
    return nil;
}
@end
