#pragma once

#include "../../include/macws_process_ancestry.h"
#include <stdbool.h>
#include <sys/sysctl.h>
#include <sys/stat.h>

// A PID and path can both be reused. Capture Darwin's process birth time and
// effective UID in the same kernel read. Never accept an incomplete record.
typedef struct {
    pid_t pid;
    uid_t uid;
    uint64_t seconds;
    uint64_t micros;
} MacWSProcessGeneration;

static inline MacWSProcessGeneration MacWSReadProcessGeneration(pid_t pid) {
    MacWSProcBSDInfo info = {0};
    if (pid <= 1 ||
        proc_pidinfo(pid, MacWSProcPIDTBSDInfoFlavor, 0, &info, sizeof(info)) != sizeof(info) ||
        info.pbi_pid != (uint32_t)pid || info.pbi_status == SZOMB ||
        !info.pbi_start_tvsec || info.pbi_start_tvusec >= 1000000)
        return (MacWSProcessGeneration){0};
    return (MacWSProcessGeneration){pid, info.pbi_uid, info.pbi_start_tvsec, info.pbi_start_tvusec};
}

static inline bool MacWSSameProcess(MacWSProcessGeneration a, MacWSProcessGeneration b) {
    return a.pid > 1 && a.pid == b.pid && a.uid == b.uid &&
        a.seconds == b.seconds && a.micros == b.micros;
}

// The kernel start time and the publication timestamp are both wall clock
// values. Compare at the kernel's microsecond precision, including within
// one second. Never delete records on a running application's reuse path.
static inline bool MacWSPublishedByProcess(MacWSProcessGeneration owner,
                                          const struct stat *st) {
    if (owner.pid <= 1 || !owner.seconds || st->st_uid != owner.uid ||
        st->st_nlink != 1 || st->st_mtimespec.tv_sec < 0) return false;
    uint64_t seconds = (uint64_t)st->st_mtimespec.tv_sec;
    return seconds > owner.seconds ||
           (seconds == owner.seconds &&
            (uint64_t)(st->st_mtimespec.tv_nsec / 1000) >= owner.micros);
}
