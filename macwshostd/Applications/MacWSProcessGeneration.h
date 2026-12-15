#pragma once

#include "../../include/macws_process_ancestry.h"
#include <stdbool.h>
#include <sys/sysctl.h>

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
