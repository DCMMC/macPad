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
    const char *args[11] = {python, "-I", "-B", "/var/jb/usr/macOS/bin/macws_install_app.py"};
    if (arguments.count > 6) return nil;
    unsigned count = 4;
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
        if (ready <= 0 || data.length > 256 * 1024) {
            timedOut = YES;
            kill(child, SIGTERM);
            break;
        }
        ssize_t n = read(channel[0], buffer, sizeof(buffer));
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) break;
        if (data.length <= 256 * 1024) [data appendBytes:buffer length:(NSUInteger)n];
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
    if (pid != child || !WIFEXITED(status) || data.length > 256 * 1024) return nil;
    id reply = [NSJSONSerialization JSONObjectWithData:data options:0 error:NULL];
    if (![reply isKindOfClass:NSDictionary.class]) return nil;
    if (WEXITSTATUS(status) && ![reply[@"error"] isKindOfClass:NSString.class]) return nil;
    return reply;
}

NSDictionary *MacWSRunInstaller(NSURL *url, NSString *selection, NSString *updateToken) {
    if (!url.isFileURL || !url.path.isAbsolutePath) return nil;
    NSMutableArray *args = [NSMutableArray array];
    if (updateToken) [args addObjectsFromArray:@[@"--update", updateToken]];
    else [args addObject:@"--offer-update"];
    if (selection) [args addObjectsFromArray:@[@"--select", selection]];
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

void MacWSMoveLibraryApp(NSString *path, NSString *receipt, BOOL restore,
                         void (^completion)(NSDictionary *)) {
    RunLibraryRequest(@[restore ? @"--restore" : @"--remove", receipt, @"--", path], 60, completion);
}

NSString *MacWSInstallationSummary(NSDictionary *result) {
    NSString *details = DependencySummary(result, English());
    return [NSString stringWithFormat:@"%@%@%@", details, details.length ? @"\n" : @"",
            Text(@"尚未验证启动", @"Launch untested")];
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
