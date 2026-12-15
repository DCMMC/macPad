#import "MacWSApplicationRetirement.h"
#import "MacWSProcessIdentity.h"
#import "MacWSProcessGeneration.h"
#import "../MacWSHostLog.h"
#include <errno.h>
#include <signal.h>
#include <unistd.h>

static BOOL ProcessGone(pid_t pid) {
    return kill(pid, 0) != 0 && errno == ESRCH;
}

BOOL MacWSRetireApplication(pid_t pid, NSString *path, MacWSRetirementReason reason,
                            MacWSJobMatches jobMatches, NSString **message) {
    if (pid <= 1 || pid == getpid() || !path.isAbsolutePath) return NO;
    NSString *operation = reason == MacWSRetireCatalogRefresh
        ? @"catalog-refresh-retire" : @"windowless-retire";
    // Keep the existing grace periods. Re-read identity even after the
    // short TERM wait. An unreadable PID is not authority to signal it.
    MacWSProcessGeneration owner = MacWSReadProcessGeneration(pid);
    NSProcessInfo *clock = NSProcessInfo.processInfo;
    for (int attempt = 0; attempt < 2; ++attempt) {
        int sig = attempt == 0 ? SIGTERM : SIGKILL;
        NSString *actual = RootExecutablePathForPID(pid);
        BOOL matches = [actual isEqualToString:path] ||
            (actual.length && jobMatches && jobMatches(pid, actual));
        if (!matches || !MacWSSameProcess(owner, MacWSReadProcessGeneration(pid))) {
            if (ProcessGone(pid)) return YES;
            HostLog(@"launch-app %@ pid=%d result=unconfirmed-owner", operation, pid);
            if (message) *message = @"无法确认原应用的进程身份，已保留进程。请手动退出后重试。";
            return NO;
        }
        int status = kill(pid, sig);
        int error = status == 0 ? 0 : errno;
        HostLog(@"launch-app %@ pid=%d executable=%@ signal=%s errno=%d", operation,
                pid, path, sig == SIGTERM ? "TERM" : "KILL", error);
        if (error == ESRCH) return YES;
        if (error) {
            if (message) *message = [NSString stringWithFormat:
                @"旧应用进程无法退出（PID %d，errno=%d）", pid, error];
            return NO;
        }
        NSTimeInterval end = clock.systemUptime + (attempt == 0 ? 0.4 : 1.0);
        do {
            if (ProcessGone(pid)) return YES;
            usleep(50000);
        } while (clock.systemUptime < end);
    }
    if (ProcessGone(pid)) return YES;
    if (message) *message = [NSString stringWithFormat:
        @"旧应用进程退出超时（PID %d），未创建重复进程", pid];
    return NO;
}
