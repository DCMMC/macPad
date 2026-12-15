#import "MacWSAppInspection.h"
#include <fcntl.h>
#include <spawn.h>
#include <poll.h>
#include <signal.h>
#include <sys/wait.h>
#include <unistd.h>

static BOOL English(void) {
    return [[NSUserDefaults.standardUserDefaults stringForKey:@"MacWSControlCenterLanguage"]
            isEqualToString:@"en"];
}

static NSString *Text(NSString *zh, NSString *en) { return English() ? en : zh; }

static BOOL IsHexString(NSString *value, NSUInteger length) {
    if (![value isKindOfClass:NSString.class] || value.length != length) return NO;
    NSCharacterSet *hex = [NSCharacterSet characterSetWithCharactersInString:@"0123456789abcdef"];
    return [value rangeOfCharacterFromSet:hex.invertedSet].location == NSNotFound;
}

static BOOL IsLibraryPath(NSString *path) {
    NSString *root = @"/Users/mobile/Applications/";
    if (![path isKindOfClass:NSString.class] || ![path hasPrefix:root]) return NO;
    NSString *name = [path substringFromIndex:root.length];
    return ![name hasPrefix:@"."] && ![name containsString:@"/"] && ![name containsString:@"\\"] &&
        [name rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location == NSNotFound &&
        [name.pathExtension.lowercaseString isEqualToString:@"app"];
}

NSString *MacWSInstalledResultPath(NSDictionary *result) {
    NSString *path = result[@"path"];
    if (result[@"error"] || result[@"update"] || result[@"licenseReview"] || !IsLibraryPath(path)) return nil;
    if ([result[@"alreadyInstalled"] isEqual:@YES]) {
        if (![result[@"installed"] isEqual:@NO] || !IsHexString(result[@"receipt"], 32) ||
            ![result[@"name"] isEqual:path.lastPathComponent]) return nil;
    } else if (![result[@"installed"] isEqual:@YES]) return nil;
    return path;
}

static NSString *DependencySummary(NSDictionary *result, BOOL english) {
    NSDictionary *report = result[@"diagnostics"];
    if (![report isKindOfClass:NSDictionary.class]) return @"";
    NSMutableArray<NSString *> *lines = [NSMutableArray array];
    NSString *runtime = report[@"runtime"];
    if ([runtime isKindOfClass:NSString.class] && ![runtime isEqualToString:@"Unknown"])
        [lines addObject:runtime];
    for (NSString *key in @[@"missing", @"unresolved"]) {
        NSArray *items = report[key];
        if (![items isKindOfClass:NSArray.class] || !items.count) continue;
        NSString *name = items.firstObject;
        if (![name isKindOfClass:NSString.class]) continue;
        NSString *label = [key isEqualToString:@"missing"]
            ? (english ? @"Missing in bundle" : @"包内缺少依赖")
            : (english ? @"Unresolved path" : @"依赖路径待确认");
        [lines addObject:[NSString stringWithFormat:@"%@ · %@%@", label, name,
            items.count > 1 ? @" …" : @""]];
    }
    if ([report[@"truncated"] boolValue])
        [lines addObject:(english ? @"Partial dependency scan" : @"仅检查了部分依赖")];

    return [lines componentsJoinedByString:@"\n"];
}

// The helper runs with the Host user's identity. No shell, privileged service,
// package scripts or launch requests are involved in parsing an archive.
static NSDictionary *RunHelper(NSArray<NSString *> *arguments, NSTimeInterval timeout) {
    const char *python = "/var/jb/usr/bin/python3";
    const char *args[15] = {python, "-I", "-B", "/var/jb/usr/macOS/bin/macws_install_app.py"};
    const NSUInteger maxReply = 384 * 1024; // 256 KiB of base64-encoded license source plus JSON.
    unsigned count = 4;
    if (arguments.count > sizeof(args) / sizeof(*args) - count - 1) return nil;
    // Keep all UTF-8 storage alive through posix_spawn, including arguments
    // obtained from temporary URLs and receipt dictionaries.
    __attribute__((objc_precise_lifetime)) NSArray *kept = arguments;
    for (NSString *argument in kept) {
        if (![argument isKindOfClass:NSString.class] || !argument.length ||
            [argument rangeOfString:@"\0"].location != NSNotFound || !argument.UTF8String) return nil;
        args[count++] = argument.UTF8String;
    }
    char *env[] = {"PATH=/var/jb/usr/bin:/usr/bin:/bin", "LANG=en_US.UTF-8", NULL};
    int channel[2];
    if (pipe(channel)) return nil;
    posix_spawn_file_actions_t actions;
    int error = posix_spawn_file_actions_init(&actions);
    pid_t child = -1;
    if (!error) {
        error = posix_spawn_file_actions_addclose(&actions, channel[0]);
        if (!error) error = posix_spawn_file_actions_adddup2(&actions, channel[1], STDOUT_FILENO);
        if (!error && channel[1] != STDOUT_FILENO)
            error = posix_spawn_file_actions_addclose(&actions, channel[1]);
        if (!error && fcntl(channel[1], F_SETFD, FD_CLOEXEC) < 0) error = errno;
        if (!error) error = posix_spawn(&child, python, &actions, NULL, (char *const *)args, env);
        posix_spawn_file_actions_destroy(&actions);
    }
    close(channel[1]);
    if (error) {
        close(channel[0]);
        return nil;
    }
    NSMutableData *data = [NSMutableData data];
    char buffer[4096];
    NSTimeInterval deadline = NSProcessInfo.processInfo.systemUptime + timeout;
    BOOL timedOut = NO;
    struct pollfd watch = { .fd = channel[0], .events = POLLIN };
    for (;;) {
        NSTimeInterval left = deadline - NSProcessInfo.processInfo.systemUptime;
        int ready = left > 0 ? poll(&watch, 1, (int)(left * 1000)) : 0;
        if (ready < 0 && errno == EINTR) continue;
        if (ready <= 0 || data.length > maxReply) {
            timedOut = YES;
            kill(child, SIGTERM);
            break;
        }
        ssize_t n = read(channel[0], buffer, sizeof(buffer));
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) break;
        if (data.length <= maxReply) [data appendBytes:buffer length:(NSUInteger)n];
    }
    close(channel[0]);
    int status = 0;
    pid_t pid;
    NSTimeInterval end = NSProcessInfo.processInfo.systemUptime + 5;
    for (;;) {
        pid = waitpid(child, &status, WNOHANG);
        if (pid < 0 && errno == EINTR) continue;
        if (pid) break;
        if (NSProcessInfo.processInfo.systemUptime >= end) {
            kill(child, SIGKILL);
            do { pid = waitpid(child, &status, 0); } while (pid == -1 && errno == EINTR);
            timedOut = YES;
            break;
        }
        usleep(10000);
    }
    if (timedOut) return @{@"error": Text(@"操作超时，请检查已安装应用和备份后重试。",
                                        @"Timed out. Check Installed Apps and Backups before retrying.")};
    if (pid != child || !WIFEXITED(status) || data.length > maxReply) return nil;
    id reply = [NSJSONSerialization JSONObjectWithData:data options:0 error:NULL];
    if (![reply isKindOfClass:NSDictionary.class]) return nil;
    if (WEXITSTATUS(status) && ![reply[@"error"] isKindOfClass:NSString.class]) return nil;
    return reply;
}

NSDictionary *MacWSRunInstaller(NSURL *url, NSString *selection, NSString *updateToken,
                                NSString *acceptedLicense, BOOL english) {
    if (!url.isFileURL || !url.path.isAbsolutePath) return nil;
    NSMutableArray *args = [NSMutableArray array];
    if (updateToken) [args addObjectsFromArray:@[@"--update", updateToken]];
    else [args addObject:@"--offer-update"];
    // Archive members can begin with a dash. Always bind the value so it
    // cannot be treated as another installer option.
    if (selection) [args addObject:[@"--select=" stringByAppendingString:selection]];
    if (english) [args addObjectsFromArray:@[@"--license-language", @"en"]];
    if (acceptedLicense) {
        if (!IsHexString(acceptedLicense, 64)) return nil;
        [args addObjectsFromArray:@[@"--accepted-license", acceptedLicense]];
    }
    [args addObjectsFromArray:@[@"--", url.path]];
    return RunHelper(args, 660);
}

static void RunLibraryRequest(NSArray *arguments, NSTimeInterval timeout, void (^completion)(NSDictionary *)) {
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        NSDictionary *result = RunHelper(arguments, timeout);
        dispatch_async(dispatch_get_main_queue(), ^{ completion(result); });
    });
}

void MacWSListRemovedApps(void (^completion)(NSDictionary *)) {
    RunLibraryRequest(@[@"--list-removed"], 15, completion);
}

static BOOL MatchesCopy(NSDictionary *reply, NSString *path, NSString *receipt) {
    return !reply[@"error"] && [reply[@"path"] isEqual:path] && [reply[@"receipt"] isEqual:receipt];
}

static BOOL ValidRestoreOffer(NSDictionary *offer, NSString *path, NSString *receipt) {
    if (!MatchesCopy(offer, path, receipt) || ![offer[@"version"] isKindOfClass:NSString.class])
        return NO;
    if ([offer[@"vacant"] isEqual:@YES]) return !offer[@"replace"] && !offer[@"previous"];
    return [offer[@"vacant"] isEqual:@NO] && IsHexString(offer[@"replace"], 64) &&
        [offer[@"previous"] isKindOfClass:NSString.class];
}

static NSDictionary *LibraryFailure(NSDictionary *reply) {
    if ([reply[@"error"] isKindOfClass:NSString.class]) return @{@"error":reply[@"error"]};
    return @{@"error": Text(@"请刷新已安装应用和备份后重试。",
                             @"Refresh Installed Apps and Backups, then try again.")};
}

// Comparing two complete bundles can take as long as installing an update.
static const NSTimeInterval kRestoreComparisonTimeout = 660;

void MacWSOfferRestore(NSString *path, NSString *receipt, void (^completion)(NSDictionary *)) {
    if (!IsLibraryPath(path) || !IsHexString(receipt, 32)) {
        dispatch_async(dispatch_get_main_queue(), ^{ completion(LibraryFailure(nil)); });
        return;
    }
    RunLibraryRequest(@[@"--offer-restore", receipt, @"--", path], kRestoreComparisonTimeout, ^(NSDictionary *reply) {
        completion(ValidRestoreOffer(reply, path, receipt) ? reply : LibraryFailure(reply));
    });
}

static NSArray *MoveArguments(NSString *path, NSString *receipt, BOOL restore, NSString *replacement) {
    if (!IsLibraryPath(path) || !IsHexString(receipt, 32)) return nil;
    if (!replacement) return @[restore ? @"--restore" : @"--remove", receipt, @"--", path];
    if (!restore || !IsHexString(replacement, 64)) return nil;
    return @[@"--replace-restore", receipt, replacement, @"--", path];
}

static BOOL ValidMoveResult(NSDictionary *reply, NSString *path, NSString *receipt,
                            BOOL restore, NSString *replacement) {
    if (!MatchesCopy(reply, path, receipt) || ![reply[@"restored"] isEqual:@(restore)] ||
        ![reply[@"removed"] isEqual:@(!restore)]) return NO;
    if (!replacement) return !reply[@"backup"];
    return IsHexString(reply[@"backup"], 32) && ![reply[@"backup"] isEqual:receipt] &&
        [reply[@"version"] isKindOfClass:NSString.class];
}

void MacWSMoveLibraryApp(NSString *path, NSString *receipt, BOOL restore, NSString *replacement,
                         void (^completion)(NSDictionary *)) {
    NSArray *arguments = MoveArguments(path, receipt, restore, replacement);
    if (!arguments) {
        dispatch_async(dispatch_get_main_queue(), ^{ completion(LibraryFailure(nil)); });
        return;
    }
    RunLibraryRequest(arguments, replacement ? kRestoreComparisonTimeout : 60, ^(NSDictionary *reply) {
        completion(ValidMoveResult(reply, path, receipt, restore, replacement) ? reply : LibraryFailure(reply));
    });
}

static NSString *CodePageSummary(NSDictionary *pages, BOOL english) {
    if (![pages isKindOfClass:NSDictionary.class] || ![pages[@"main"] isEqual:@"matched"] ||
        ![pages[@"launch"] isEqual:@"untested"]) return @"";
    NSDictionary *parts = pages[@"components"];
    if (![parts isKindOfClass:NSDictionary.class]) return @"";
    for (NSString *key in @[@"matched", @"failed", @"unchecked"]) {
        NSNumber *value = parts[key];
        if (![value isKindOfClass:NSNumber.class] || value.unsignedIntegerValue > 32 ||
            ![value isEqualToNumber:@(value.unsignedIntegerValue)]) return @"";
    }
    NSUInteger matched = [parts[@"matched"] unsignedIntegerValue];
    NSUInteger failed = [parts[@"failed"] unsignedIntegerValue];
    NSUInteger unchecked = [parts[@"unchecked"] unsignedIntegerValue];
    if (matched + failed + unchecked > 32 || ![parts[@"truncated"] isKindOfClass:NSNumber.class])
        return @"";
    NSMutableArray *lines = [NSMutableArray arrayWithObject:
        english ? @"Main executable code pages match." : @"主程序代码页一致"];
    if (matched + failed + unchecked) {
        [lines addObject:[NSString stringWithFormat:english
            ? @"Components · %lu matched, %lu mismatched, %lu unchecked"
            : @"辅助组件 · %lu 个一致，%lu 个不一致，%lu 个未核对",
            (unsigned long)matched, (unsigned long)failed, (unsigned long)unchecked]];
    }
    if ([parts[@"truncated"] boolValue])
        [lines addObject:english ? @"Partial component scan" : @"仅检查了部分组件"];
    NSArray *samples = parts[@"samples"];
    if ((failed || unchecked) && [samples isKindOfClass:NSArray.class]) {
        NSMutableArray *names = [NSMutableArray array];
        for (NSUInteger i = 0; i < MIN(samples.count, 3u); i++) {
            NSString *name = samples[i];
            if (![name isKindOfClass:NSString.class] || !name.length || name.length > 128 ||
                [name containsString:@"/"] || [name containsString:@"\\"] ||
                [name rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location != NSNotFound)
                continue;
            [names addObject:name];
        }
        if (names.count) [lines addObject:[(english ? @"Review · " : @"请核对 · ")
            stringByAppendingString:[names componentsJoinedByString:english ? @", " : @"、"]]];
    }
    if (failed) [lines addObject:english
        ? @"Get a fresh copy from the publisher before opening."
        : @"请先从发布者处重新获取完整安装包，再打开应用。"];
    return [lines componentsJoinedByString:@"\n"];
}

NSString *MacWSInstallationSummary(NSDictionary *result) {
    BOOL english = English();
    NSMutableArray *lines = [NSMutableArray array];
    NSString *pages = CodePageSummary(result[@"codePages"], english);
    NSString *details = DependencySummary(result, english);
    if (pages.length) [lines addObject:pages];
    NSNumber *fonts = result[@"privateFonts"];
    if ([fonts isKindOfClass:NSNumber.class] && fonts.integerValue > 0 && fonts.integerValue <= 128)
        [lines addObject:[NSString stringWithFormat:english
            ? @"Package contains %ld app-specific fonts." : @"安装包内含 %ld 款应用专用字体", (long)fonts.integerValue]];
    NSNumber *skipped = result[@"unavailableFolders"];
    if ([skipped isKindOfClass:NSNumber.class] && skipped.integerValue > 0 && skipped.integerValue <= 6)
        [lines addObject:english ? @"Some home folders could not be prepared. Check save locations in Finder."
                                 : @"部分用户目录无法准备。请在 Finder 中核对保存位置。"];
    NSNumber *restored = result[@"restoredExecutables"];
    if (pages.length && [restored isKindOfClass:NSNumber.class] && restored.integerValue > 0 &&
        restored.unsignedIntegerValue <= [result[@"codePages"][@"components"][@"matched"] unsignedIntegerValue])
        [lines addObject:[NSString stringWithFormat:english
            ? @"Restored missing ZIP permissions for %lu helpers."
            : @"已为 %lu 个辅助程序补回 ZIP 缺失的执行权限", (unsigned long)restored.unsignedIntegerValue]];
    if (details.length) [lines addObject:details];
    [lines addObject:english ? @"Publisher and launch unverified." : @"尚未验证发布者身份和能否启动"];
    return [lines componentsJoinedByString:@"\n"];
}

static NSString *ComponentDependencies(NSDictionary *children, BOOL english) {
    NSArray *samples = children[@"samples"];
    if (![samples isKindOfClass:NSArray.class]) return @"";
    NSMutableOrderedSet<NSString *> *details = [NSMutableOrderedSet orderedSet];
    for (NSUInteger i = 0; i < MIN(samples.count, 3u); i++) {
        NSDictionary *item = samples[i];
        if (![item isKindOfClass:NSDictionary.class]) continue;
        NSString *name = item[@"name"], *dependency = item[@"dependency"];
        if (![name isKindOfClass:NSString.class] || !name.length || name.length > 128 ||
            ![dependency isKindOfClass:NSString.class] || !dependency.length || dependency.length > 192)
            continue;
        NSString *label;
        if ([item[@"reason"] isEqual:@"missing-dependency"])
            label = english ? @"Missing in bundle" : @"包内缺少依赖";
        else if ([item[@"reason"] isEqual:@"unresolved-dependency"])
            label = english ? @"Path unverified" : @"依赖路径待确认";
        else continue;
        [details addObject:[NSString stringWithFormat:@"%@ · %@ %@", name, label, dependency]];
    }
    return [details.array componentsJoinedByString:@"\n"];
}

static NSString *InspectionSummary(NSDictionary *row, NSString *guestPath, BOOL english, BOOL launchFailed) {
    if (![row[@"scope"] isEqual:@"static-only"] || ![row[@"path"] isEqual:guestPath])
        return english ? @"Unable to inspect this app." : @"暂时无法检查此应用。";
    NSMutableArray *lines = [NSMutableArray array];
    for (NSString *key in @[@"version", @"architecture"]) {
        NSString *value = row[key];
        if ([value isKindOfClass:NSString.class] && value.length) [lines addObject:value];
    }
    NSString *minimum = row[@"minimum"];
    if ([minimum isKindOfClass:NSString.class])
        [lines addObject:[NSString stringWithFormat:@"macOS %@+", minimum]];
    NSString *details = DependencySummary(row, english);
    if (details.length) [lines addObject:details];
    NSDictionary *children = row[@"components"];
    if ([children isKindOfClass:NSDictionary.class] &&
        [children[@"count"] isKindOfClass:NSNumber.class] &&
        [children[@"attention"] isKindOfClass:NSNumber.class]) {
        NSUInteger count = [children[@"count"] unsignedIntegerValue];
        NSUInteger attention = [children[@"attention"] unsignedIntegerValue];
        if (count && count <= 32 && attention <= count) {
            [lines addObject:[NSString stringWithFormat:english
                ? @"Components checked %lu, flagged %lu" : @"已检查 %lu 个组件，%lu 个需确认",
                (unsigned long)count, (unsigned long)attention]];
        }
        if ([children[@"truncated"] isEqual:@YES])
            [lines addObject:english ? @"Partial component scan" : @"仅检查了部分组件"];
    }
    NSString *advice = row[english ? @"advice_en" : @"advice"];
    if (![advice isKindOfClass:NSString.class]) advice = @"";
    if (launchFailed && [row[@"preflight"] isEqual:@"unknown"])
        advice = english ? @"No missing direct import was identified. Check this version’s system requirements and the device log."
                         : @"没发现明确缺失的直接依赖。请检查这个版本的系统要求和设备日志。";
    NSString *summary = [lines componentsJoinedByString:@" · "];
    if ([children isKindOfClass:NSDictionary.class]) {
        NSString *dependencies = ComponentDependencies(children, english);
        if (dependencies.length)
            summary = [NSString stringWithFormat:@"%@\n%@", summary, dependencies];
    }
    if (!summary.length) return advice;
    return [NSString stringWithFormat:@"%@\n\n%@", summary, advice];
}

static void InspectApp(NSString *path, BOOL launchFailed,
                       void (^completion)(NSString *, NSString *)) {
    BOOL english = English();
    RunLibraryRequest(@[@"--inspect-installed", @"--", path], 8, ^(NSDictionary *row) {
        NSString *receipt = [row[@"path"] isEqual:path] && [row[@"scope"] isEqual:@"static-only"] &&
            [row[@"receipt"] isKindOfClass:NSString.class] ? row[@"receipt"] : nil;
        completion(InspectionSummary(row, path, english, launchFailed), receipt);
    });
}

void MacWSInspectLibraryApp(NSString *path, void (^completion)(NSString *, NSString *)) {
    InspectApp(path, NO, completion);
}

void MacWSInspectApp(NSString *guestPath, BOOL launchFailed, void (^completion)(NSString *)) {
    InspectApp(guestPath, launchFailed, ^(NSString *summary, __unused NSString *receipt) {
        completion(summary);
    });
}
