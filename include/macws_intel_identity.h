#pragma once
#import <Foundation/Foundation.h>
#include <sys/sysctl.h>
#include "macws_intel_launch.h"

// KERN_PROCARGS2 starts with argc, the kernel executable name, padding,
// then argv. Only inspect the first three arguments. Never read or log
// environment entries as application identity.
static inline NSString *MacWSIntelArgument(const char *data, size_t size) {
    int argc = 0;
    if (size <= sizeof(argc)) return nil;
    memcpy(&argc, data, sizeof(argc));
    if (argc < 3) return nil;
    const char *end = data + size;
    const char *arg = data + sizeof(argc);
    const char *nul = memchr(arg, 0, end - arg);
    if (!nul || strcmp(arg, MACWS_INTEL_UMBRELLA)) return nil;
    arg = nul + 1;
    while (arg < end && !*arg) arg++;
    const char *expected[] = {MACWS_INTEL_BIN, "-native"};
    for (unsigned i = 0; i < 2; ++i) {
        if (arg >= end || !(nul = memchr(arg, 0, end - arg)) ||
            strcmp(arg, expected[i])) return nil;
        arg = nul + 1;
    }
    if (arg >= end || *arg != '/' || !(nul = memchr(arg, 0, end - arg)) ||
        nul - arg >= PATH_MAX) return nil;
    NSString *path = [NSString stringWithUTF8String:arg];
    if (!path || ![path isEqualToString:path.stringByStandardizingPath]) return nil;
    return path;
}

// The caller must verify the actual umbrella executable and the UID and
// start time on both sides of this read. Never use argv to authenticate IPC.
static inline NSString *MacWSIntelGuestArgumentForPID(pid_t pid) {
    if (pid <= 1) return nil;
    int mib[] = {CTL_KERN, 49 /* KERN_PROCARGS2 */, pid};
    size_t length = 32768;
    char *data = malloc(length);
    if (!data) return nil;
    NSString *guest = sysctl(mib, 3, data, &length, NULL, 0) == 0 && length <= 32768
        ? MacWSIntelArgument(data, length) : nil;
    free(data);
    return guest;
}
