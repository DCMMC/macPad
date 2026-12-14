#import "MacWSWorkspaceJobs.h"

#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <poll.h>
#include <signal.h>
#include <spawn.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;

// Unlike a log tail, an incomplete namespace cannot prove a job absent.
// Drain until EOF under one deadline. Do not retain an inherited pipe writer
// across concurrent hostd spawns, or mix diagnostics into the tabular output.
static NSString *JobList(const char *launchctl) {
    int channel[2];
    if (pipe(channel) != 0) return nil;
    posix_spawn_file_actions_t actions;
    int error = posix_spawn_file_actions_init(&actions);
    pid_t child = -1;
    if (!error) {
        error = posix_spawn_file_actions_addclose(&actions, channel[0]);
        if (!error) error = posix_spawn_file_actions_adddup2(&actions, channel[1], STDOUT_FILENO);
        if (!error && channel[1] != STDOUT_FILENO)
            error = posix_spawn_file_actions_addclose(&actions, channel[1]);
        if (!error && fcntl(channel[1], F_SETFD, FD_CLOEXEC) < 0) error = errno;
        const char *argv[] = {launchctl, "list", NULL};
        if (!error) error = posix_spawn(&child, launchctl, &actions, NULL,
                                        (char *const *)argv, environ);
        posix_spawn_file_actions_destroy(&actions);
    }
    close(channel[1]);
    if (error) {
        close(channel[0]);
        return nil;
    }

    NSMutableData *data = [NSMutableData data];
    NSProcessInfo *clock = NSProcessInfo.processInfo;
    NSTimeInterval deadline = clock.systemUptime + 3.0;
    struct pollfd watch = {.fd = channel[0], .events = POLLIN};
    BOOL complete = NO;
    while (clock.systemUptime < deadline) {
        int ready = poll(&watch, 1, MAX(0, (int)((deadline - clock.systemUptime) * 1000)));
        if (ready < 0 && errno == EINTR) continue;
        if (ready <= 0) break;
        unsigned char bytes[8192];
        ssize_t n = read(channel[0], bytes, sizeof(bytes));
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) {
            complete = n == 0;
            break;
        }
        if (data.length + (NSUInteger)n > 1024 * 1024) break;
        [data appendBytes:bytes length:(NSUInteger)n];
    }
    close(channel[0]);
    int status = 0;
    pid_t waited;
    for (;;) {
        waited = waitpid(child, &status, WNOHANG);
        if (waited < 0 && errno == EINTR) continue;
        if (waited != 0) break;
        if (!complete || clock.systemUptime >= deadline) {
            kill(child, SIGKILL);
            do { waited = waitpid(child, &status, 0); } while (waited < 0 && errno == EINTR);
            return nil;
        }
        usleep(1000);
    }
    if (!complete || waited != child || !WIFEXITED(status) || WEXITSTATUS(status))
        return nil;
    return [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
}

BOOL MacWSReadWorkspaceJobs(const char *launchctl, MacWSWorkspaceJobs *jobs) {
    *jobs = (MacWSWorkspaceJobs){0};
    NSString *text = JobList(launchctl);
    if (![text hasPrefix:@"PID\tStatus\tLabel\n"] || ![text hasSuffix:@"\n"]) return NO;
    NSArray<NSString *> *lines = [text componentsSeparatedByString:@"\n"];
    MacWSWorkspaceJobs parsed = {0};
    BOOL liveRow = NO;
    for (NSUInteger i = 1; i + 1 < lines.count; ++i) {
        NSArray<NSString *> *fields = [lines[i] componentsSeparatedByString:@"\t"];
        if (fields.count != 3 || !fields[1].length || !fields[2].length) return NO;
        NSString *label = fields[2];
        pid_t *slot = NULL;
        if ([label isEqualToString:@MACWS_WS_JOB]) slot = &parsed.server;
        else if ([label isEqualToString:@MACWS_INPUT_JOB]) slot = &parsed.input;
        else if ([label isEqualToString:@MACWS_DISPLAY_JOB]) slot = &parsed.display;
        else if ([label isEqualToString:@MACWS_DOCK_JOB]) slot = &parsed.dock;
        else if ([label isEqualToString:@"UIKitApplication:com.macwsguide.osxvnc"]) slot = &parsed.pointer;
        else if ([label isEqualToString:@"com.macwsguide.watchdog"]) slot = &parsed.watchdog;
        if (slot && *slot != 0) return NO;
        if ([fields[0] isEqualToString:@"-"]) {
            if (slot) *slot = -1;
            continue;
        }
        NSInteger pid = fields[0].integerValue;
        if (pid <= 0 || pid > INT_MAX || ![fields[0] isEqualToString:@(pid).stringValue]) return NO;
        if (pid > 1) liveRow = YES;
        if (slot) *slot = (pid_t)pid;
    }
    if (!liveRow) return NO;
    *jobs = parsed;
    return YES;
}

BOOL MacWSWorkspaceJobsLive(MacWSWorkspaceJobs jobs) {
    const pid_t ids[] = {jobs.server, jobs.input, jobs.display, jobs.dock,
                         jobs.pointer, jobs.watchdog};
    for (NSUInteger i = 0; i < sizeof(ids) / sizeof(ids[0]); ++i) {
        if (ids[i] <= 1 || kill(ids[i], 0) != 0) return NO;
        for (NSUInteger j = 0; j < i; ++j)
            if (ids[i] == ids[j]) return NO;
    }
    return YES;
}
