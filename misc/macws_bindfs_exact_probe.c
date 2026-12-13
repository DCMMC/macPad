// Diagnostic-only same-volume bindfs probe.
//
// The packaged mount_bindfs helper currently short-circuits when source and
// target reside on the same APFS volume, even when they are different vnodes.
// This probe deliberately omits that preflight check and makes the exact
// mount(2) call observed in the installed helper.  It exists to test whether
// an iOS PluginKit data-container path can be made reachable after entering
// the MacWS chroot; it is not a sandbox bypass or a production mount policy.

#include <dlfcn.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/stat.h>

typedef int (*macws_root_steal_ucred_t)(uint64_t saved, uint64_t *result);

int main(int argc, char **argv) {
    if (argc != 3) {
        fprintf(stderr, "usage: %s <source-dir> <target-dir>\n", argv[0]);
        return 2;
    }

    struct stat source_status = {0};
    struct stat target_status = {0};
    if (stat(argv[1], &source_status) != 0 ||
        !S_ISDIR(source_status.st_mode) ||
        stat(argv[2], &target_status) != 0 ||
        !S_ISDIR(target_status.st_mode)) {
        fprintf(stderr, "source/target must be existing directories: %s\n",
                strerror(errno));
        return 3;
    }
    if (source_status.st_dev == target_status.st_dev &&
        source_status.st_ino == target_status.st_ino) {
        fprintf(stderr, "source and target are the same vnode\n");
        return 4;
    }

    void *jailbreak = dlopen("/var/jb/usr/lib/libjailbreak.dylib", RTLD_NOW);
    if (!jailbreak) jailbreak = dlopen("/usr/lib/libjailbreak.dylib", RTLD_NOW);
    macws_root_steal_ucred_t steal = jailbreak
        ? (macws_root_steal_ucred_t)dlsym(
              jailbreak, "jbclient_root_steal_ucred")
        : NULL;
    if (!steal) {
        fprintf(stderr, "jbclient_root_steal_ucred unavailable\n");
        return 5;
    }

    uint64_t saved = 0;
    if (steal(0, &saved) != 0 || saved == 0) {
        fprintf(stderr, "failed to acquire mount credential\n");
        return 6;
    }
    // RE-confirmed via the installed iPadOS 16.5.1 mount_bindfs image at
    // main+0x1fc: source, target, flags 0x404, NULL.
    int result = mount(argv[1], argv[2], 0x404, NULL);
    int mount_error = errno;
    int restore_error = steal(saved, NULL);
    if (jailbreak) dlclose(jailbreak);
    if (restore_error != 0) {
        fprintf(stderr, "failed to restore mount credential\n");
        return 7;
    }
    if (result != 0) {
        fprintf(stderr, "mount failed: errno=%d %s\n", mount_error,
                strerror(mount_error));
        return 8;
    }
    printf("mounted exact bindfs %s on %s\n", argv[1], argv[2]);
    return 0;
}
