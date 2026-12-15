#pragma once

#import "../MacWSHostLog.h"
#include "../../include/macws_process_ancestry.h"
#include <errno.h>
#include <signal.h>
#include <sys/wait.h>

// xnu-8792.81.2, bsd/sys/proc_info.h: proc_exitreasonbasicinfo (flavor 25).
// The iOS SDK omits this declaration. Never fetch the variable-length payload.
typedef struct __attribute__((packed)) {
    uint32_t domain;
    uint64_t code;
    uint64_t flags;
    uint32_t payloadBytes;
} MacWSExitReason;
_Static_assert(sizeof(MacWSExitReason) == 24, "Darwin exit reason ABI changed");

typedef struct {
    pid_t child; // Set only during the first launch, before the asynchronous reaper.
    int status;  // Raw waitpid status, or -1 while pending.
    MacWSExitReason reason;
} MacWSLaunchExit;

// Only the initial launch transaction owns this wait. Reopen and window
// probes must leave the status for the existing asynchronous reaper, even
// if the process happens to be a child of hostd. Never wait twice on a PID.
static inline BOOL MacWSTryReapLaunch(pid_t pid, MacWSLaunchExit *out) {
    if (pid <= 1 || !out || out->child != pid || out->status >= 0) return NO;
    // waitid leaves a terminated child waitable. Read its reason before
    // waitpid consumes it. On unsupported systems waitpid is authoritative.
    MacWSExitReason reason = {0};
    siginfo_t event = {0};
    if (!waitid(P_PID, (id_t)pid, &event, WEXITED | WNOWAIT | WNOHANG)) {
        if (!event.si_pid) return NO;
        if (event.si_pid == pid &&
            proc_pidinfo(pid, 25, 0, &reason, sizeof(reason)) != sizeof(reason))
            reason = (MacWSExitReason){0};
    }
    int status;
    pid_t waited;
    do {
        waited = waitpid(pid, &status, WNOHANG);
    } while (waited < 0 && errno == EINTR);
    if (waited != pid) return NO;
    out->status = status;
    out->reason = reason;
    return YES;
}

// xnu-8792.81.2, bsd/sys/reason.h. A namespace is not a specific CT
// policy. A userspace-supplied code cannot attest to a kernel decision.
static inline NSString *MacWSLaunchExitAdvice(MacWSExitReason reason) {
    if (reason.domain == 6) // OS_REASON_DYLD
        return @"收到动态加载错误。请核对应用版本及其依赖。";
    if (reason.flags & 0x4) return nil; // OS_REASON_FLAG_FROM_USERSPACE
    switch (reason.domain) {
        case 1: // OS_REASON_JETSAM
            return @"系统内存管理已终止此进程。请保存工作并退出闲置应用后再试。";
        case 3: // OS_REASON_CODESIGNING
            return @"系统报告代码签名错误。请选择可信来源的兼容版本。";
        case 9: // OS_REASON_EXEC
            if (reason.code == 1) // EXEC_EXIT_REASON_BAD_MACHO
                return @"系统未能载入这个可执行文件。请核对来源，或选择其他兼容版本。";
            if (reason.code == 8) // EXEC_EXIT_REASON_SECURITY_POLICY
                return @"系统执行策略拒绝了此次启动。请使用兼容版本。";
            if (reason.code == 14) // EXEC_EXIT_REASON_WRONG_PLATFORM
                return @"系统报告目标平台不匹配。请核对此版本支持的平台。";
            break;
    }
    return nil;
}

static inline NSString *MacWSLaunchExitMessage(NSString *name, MacWSLaunchExit exit,
                                                BOOL document, BOOL userLibrary) {
    HostLog(@"launch-app early-exit pid=%d status=%d namespace=%u code=%llu flags=%#llx stage=%s",
            exit.child, exit.status, exit.reason.domain, (unsigned long long)exit.reason.code,
            (unsigned long long)exit.reason.flags, document ? "document" : "window");
    NSString *stage = document ? @"文稿投递就绪前" : @"创建窗口前";
    NSString *result;
    if (WIFSIGNALED(exit.status)) {
        result = [NSString stringWithFormat:@"被信号 %d 终止", WTERMSIG(exit.status)];
    } else if (WIFEXITED(exit.status)) {
        result = [NSString stringWithFormat:@"退出（状态 %d）", WEXITSTATUS(exit.status)];
    } else {
        result = @"停止";
    }
    NSString *advice = MacWSLaunchExitAdvice(exit.reason);
    if (!advice && WIFSIGNALED(exit.status) && WTERMSIG(exit.status) == SIGKILL)
        advice = @"仅凭信号无法判定原因。请查看设备日志。";
    return [NSString stringWithFormat:@"%@ 在%@%@。%@%@", name, stage, result,
        userLibrary ? @"安装文件已保留。" : @"", advice ?: @""];
}
