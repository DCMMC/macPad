#pragma once

#include <fcntl.h>
#include <stdbool.h>
#include <sys/stat.h>
#include <unistd.h>

// hostd needs Procursus tools on iPadOS. Inside Ventura those names shadow
// macOS commands (stat exited 134 on 20D67). Both launchers use absolute paths.
#define MACWS_GUEST_COMMAND_PATH "PATH=/usr/bin:/bin:/usr/sbin:/sbin"

// Keep the user application's preferences and LaunchServices queries in the
// same guest session. Only UID 501 callers receive this environment.
enum { MacWSUserEnvironmentCount = 7 };

static inline size_t MacWSUserEnvironment(const char *rootFS,
                                         const char *out[MacWSUserEnvironmentCount]) {
    int root = open(rootFS, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    int fd = root < 0 ? -1 : openat(root, "private/var/folders/zz/macws_uid501/T",
        O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW_ANY);
    struct stat st;
    bool userTemp = fd >= 0 && !fstat(fd, &st) && st.st_uid == 501 &&
                    (st.st_mode & 0777) == 0700;
    if (fd >= 0) close(fd);
    if (root >= 0) close(root);
    out[0] = "HOME=/Users/mobile";
    out[1] = "USER=mobile";
    out[2] = "LOGNAME=mobile";
    out[3] = userTemp ? "TMPDIR=/var/folders/zz/macws_uid501/T/" : "TMPDIR=/tmp";
    out[4] = "MACWS_SYNTHETIC_MOBILE_USER=1";
    out[5] = "MACWS_APP_MOUNT_COMPAT=1";
    out[6] = MACWS_GUEST_COMMAND_PATH;
    return MacWSUserEnvironmentCount;
}
