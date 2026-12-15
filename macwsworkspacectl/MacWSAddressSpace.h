#ifndef MACWS_ADDRESS_SPACE_H
#define MACWS_ADDRESS_SPACE_H

#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/mman.h>

// Would a 96 GiB span on a 32 GiB boundary fit inside this reservation?
// Compare offsets so that even a last byte at UINTPTR_MAX is representable.
static bool MacWSFitsAligned96GiB(uintptr_t base, size_t length) {
    const uint64_t alignment = UINT64_C(32) << 30;
    const uint64_t needed = UINT64_C(96) << 30;
    if (length < needed || length - 1 > UINTPTR_MAX - base) return false;
    const uint64_t remainder = base % alignment;
    const uint64_t padding = remainder ? alignment - remainder : 0;
    return padding <= length - needed;
}

// Run only on request in a disposable process. This measures contiguous
// virtual capacity in this process's current layout. It never touches the
// reserved pages and cannot predict JavaScriptCore startup in another task.
static int MacWSInspectAddressSpace(void) {
    static const unsigned sizes[] = {1, 4, 16, 32, 64, 96, 128};
    for (size_t i = 0; i < sizeof(sizes) / sizeof(sizes[0]); ++i) {
        const unsigned gib = sizes[i];
        const uint64_t bytes = (uint64_t)gib << 30;
        const size_t length = (size_t)bytes;
        void *base = MAP_FAILED;
        int mapError = EOVERFLOW;
        if (length == bytes) {
            base = mmap(NULL, length, PROT_NONE, MAP_PRIVATE | MAP_ANON, -1, 0);
            mapError = base == MAP_FAILED ? errno : 0;
        }
        const bool mapped = base != MAP_FAILED;
        const char *aligned = "na";
        bool released = false;
        int releaseError = 0;
        if (mapped) {
            if (gib == 128)
                aligned = MacWSFitsAligned96GiB((uintptr_t)base, length) ? "yes" : "no";
            released = munmap(base, length) == 0;
            if (!released) releaseError = errno;
        }
        if (printf("address-space gib=%u mapped=%s errno=%d released=%s "
                   "release-errno=%d aligned96=%s\n",
                   gib, mapped ? "yes" : "no", mapError,
                   mapped ? (released ? "yes" : "no") : "na",
                   releaseError, aligned) < 0 || fflush(stdout) != 0)
            return 1;
        if (mapped && !released) return 1;
    }
    // A rejected reservation is a valid observation.
    return 0;
}

#endif
