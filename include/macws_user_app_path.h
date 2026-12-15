#pragma once

#include <limits.h>
#include <string.h>
#include <strings.h>

#define MACWS_USER_APP_ROOT "/Users/mobile/Applications/"

// Match the user library's top-level path shape without touching the filesystem.
// Only the .app extension ignores case. Preserve the exact name for receipts,
// and return a pointer into the original path for executable comparisons.
// The caller still checks the manifest, process identity or receipt as needed.
static inline const char *MacWSUserAppExecutable(const char *path, char bundle[NAME_MAX + 1]) {
    static const char middle[] = "/Contents/MacOS/";
    if (!path || strncmp(path, MACWS_USER_APP_ROOT, sizeof(MACWS_USER_APP_ROOT) - 1)) return NULL;
    const char *name = path + sizeof(MACWS_USER_APP_ROOT) - 1;
    const char *slash = strchr(name, '/');
    if (!slash || name[0] == '.' || slash - name <= 4 || slash - name > NAME_MAX ||
        strncasecmp(slash - 4, ".app", 4) || strncmp(slash, middle, sizeof(middle) - 1)) return NULL;
    const char *exe = slash + sizeof(middle) - 1;
    if (!*exe || strchr(exe, '/') || !strcmp(exe, ".") || !strcmp(exe, "..")) return NULL;
    if (bundle) {
        memcpy(bundle, name, slash - name);
        bundle[slash - name] = 0;
    }
    return exe;
}
