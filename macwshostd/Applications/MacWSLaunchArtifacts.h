#pragma once

#include "../../include/macws_stream_protocol.h"
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <sys/stat.h>
#include <unistd.h>

// Only a newly spawned, still suspended GUI child can own this PID. A
// previous incarnation may have exited without running its destructors.
// In particular, a UID 501 editor can't retire a UID 0 socket in sticky
// /private/tmp. Never use this on a running/reused application.
static inline int MacWSRetireLaunchArtifact(int dir, pid_t pid, bool metrics) {
    char name[64];
    int n = snprintf(name, sizeof(name), metrics ? "macws_window_metrics.%d.bin"
                                                 : "macws_app_input.%d.sock", pid);
    if (n <= 0 || (size_t)n >= sizeof(name)) return EINVAL;
    struct stat st;
    if (fstatat(dir, name, &st, AT_SYMLINK_NOFOLLOW))
        return errno == ENOENT ? 0 : errno;
    if (st.st_nlink != 1 || (st.st_uid != 0 && st.st_uid != 501) ||
        (st.st_mode & 07022)) return EPERM;
    if (metrics) {
        if (!S_ISREG(st.st_mode)) return EINVAL;
        int fd = openat(dir, name, O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK);
        if (fd < 0) return errno;
        MacWSWindowMetricsHeader header;
        struct stat opened;
        bool valid = !fstat(fd, &opened) && opened.st_dev == st.st_dev &&
            opened.st_ino == st.st_ino && opened.st_size > 0 &&
            read(fd, &header, sizeof(header)) == (ssize_t)sizeof(header) &&
            MacWSWindowMetricsAreValid(&header, (size_t)opened.st_size);
        close(fd);
        if (!valid) return EINVAL;
    } else if (!S_ISSOCK(st.st_mode) || (st.st_mode & 0777) != 0600) {
        return EINVAL;
    }
    return unlinkat(dir, name, 0) ? errno : 0;
}

static inline int MacWSPrepareLaunchArtifacts(const char *root, pid_t pid) {
    if (pid <= 1) return EINVAL;
    const int flags = O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC;
    int dir = open(root, flags);
    if (dir < 0) return errno;
    const char *components[] = {"private", "tmp"};
    for (size_t i = 0; i < 2; ++i) {
        int next = openat(dir, components[i], flags);
        int error = errno;
        close(dir);
        if (next < 0) return error;
        dir = next;
    }
    int error = MacWSRetireLaunchArtifact(dir, pid, true);
    if (!error) error = MacWSRetireLaunchArtifact(dir, pid, false);
    close(dir);
    return error;
}
