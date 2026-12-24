#ifndef MACWS_INTEL_LAUNCH_H
#define MACWS_INTEL_LAUNCH_H

/* Shared by hostd (with a guest root prefix) and the Ventura exec adapters.
 * Inspect only the main image. Never select a translator for a native slice,
 * an encrypted image, a simulator, a plug-in, or an unrecognised file. */
#include "macws_macho_arch.h"
#include <limits.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

#define MACWS_INTEL_ROOT "/usr/local/share/macws/intel"
#define MACWS_INTEL_ENTRY MACWS_INTEL_ROOT "/run.sh"
#define MACWS_INTEL_BIN MACWS_INTEL_ROOT "/TranslatedGame.app/Contents/MacOS/ocerz"
#define MACWS_INTEL_UMBRELLA MACWS_INTEL_BIN "-umbrella"
#define MACWS_HOI4_APP "/Users/root/Library/Application Support/Steam/steamapps/common/Hearts of Iron IV/hoi4.app"
#define MACWS_HOI4_EXECUTABLE MACWS_HOI4_APP "/Contents/MacOS/hoi4"

typedef enum {
    MacWSIntelNone,
    MacWSIntelNativeAPI,
    MacWSIntelOpenGL,
    MacWSIntelNewerSystem,
} MacWSIntelMode;

static inline bool macws_intel_runtime_available(const char *root, bool gl) {
    const char *const files[] = {
        MACWS_INTEL_ENTRY, MACWS_INTEL_BIN, MACWS_INTEL_UMBRELLA,
        MACWS_INTEL_ROOT "/apis/macos", MACWS_INTEL_ROOT "/guest/usr",
        MACWS_INTEL_ROOT "/libGLMetal.dylib", MACWS_INTEL_ROOT "/libGLMetalInject.dylib"
    };
    for (size_t i = 0; i < (gl ? 7u : 5u); i++) {
        char path[PATH_MAX];
        struct stat st;
        if (strlcpy(path, root, sizeof(path)) >= sizeof(path) ||
            strlcat(path, files[i], sizeof(path)) >= sizeof(path) ||
            lstat(path, &st) || st.st_uid != 0 || (st.st_mode & 0022) ||
            ((i == 3 || i == 4) ? !S_ISDIR(st.st_mode) : !S_ISREG(st.st_mode)) ||
            ((i == 1 || i == 2) && !(st.st_mode & S_IXOTH))) return false;
    }
    return true;
}

static inline MacWSIntelMode macws_intel_commands(const uint8_t *bytes,
                                                 uint32_t size, uint32_t count) {
    uint32_t minimum = 0;
    bool gl = false;
    for (uint32_t i = 0, cursor = 0; i < count; i++) {
        if (size - cursor < 8) return MacWSIntelNone;
        const uint32_t *cmd = (const uint32_t *)(bytes + cursor);
        uint32_t n = cmd[1];
        if (n < 8 || (n & 7) || n > size - cursor) return MacWSIntelNone;
        switch (cmd[0]) {
            case LC_BUILD_VERSION:
                if (minimum || n < 24 || cmd[2] != PLATFORM_MACOS || !cmd[3] ||
                    cmd[5] > (n - 24) / 8) return MacWSIntelNone;
                minimum = cmd[3];
                break;
            case LC_VERSION_MIN_MACOSX:
                if (minimum || n < 16 || !cmd[2]) return MacWSIntelNone;
                minimum = cmd[2];
                break;
            case LC_VERSION_MIN_IPHONEOS:
            case LC_VERSION_MIN_TVOS:
            case LC_VERSION_MIN_WATCHOS:
            case LC_ENCRYPTION_INFO:
                return MacWSIntelNone;
            case LC_ENCRYPTION_INFO_64:
                if (n < 24 || cmd[4]) return MacWSIntelNone;
                break;
            case LC_LOAD_DYLIB:
            case LC_LOAD_WEAK_DYLIB:
            case LC_REEXPORT_DYLIB:
            case LC_LOAD_UPWARD_DYLIB: {
                if (n < 24 || cmd[2] < 24 || cmd[2] >= n) return MacWSIntelNone;
                const char *name = (const char *)cmd + cmd[2];
                if (!memchr(name, 0, n - cmd[2])) return MacWSIntelNone;
                if (strstr(name, "/OpenGL.framework/")) gl = true;
                break;
            }
        }
        cursor += n;
        if (i + 1 == count && cursor != size) return MacWSIntelNone;
    }
    if (!minimum) return MacWSIntelNone;
    if (minimum > 0x000d0400u) return MacWSIntelNewerSystem; // Ventura 13.4
    return gl ? MacWSIntelOpenGL : MacWSIntelNativeAPI;
}

static inline MacWSIntelMode macws_intel_image_fd(int fd) {
    struct stat st;
    struct fat_header fh;
    if (fstat(fd, &st) || !S_ISREG(st.st_mode) ||
        !(st.st_mode & (S_IXUSR | S_IXGRP | S_IXOTH)) ||
        (st.st_mode & (S_ISUID | S_ISGID)) || st.st_size < 32 ||
        pread(fd, &fh, sizeof(fh), 0) != sizeof(fh)) return MacWSIntelNone;
    uint64_t start = 0, length = (uint64_t)st.st_size;
    if (fh.magic != MH_MAGIC_64) {
        bool wide = fh.magic == FAT_CIGAM_64 || fh.magic == FAT_MAGIC_64;
        if (!wide && fh.magic != FAT_CIGAM && fh.magic != FAT_MAGIC)
            return MacWSIntelNone;
        bool swap = fh.magic == FAT_CIGAM || fh.magic == FAT_CIGAM_64;
        uint32_t count = macws_swap32_if(fh.nfat_arch, swap);
        size_t width = wide ? sizeof(struct fat_arch_64) : sizeof(struct fat_arch);
        if (!count || count > 64) return MacWSIntelNone;
        uint64_t end = sizeof(fh) + count * width;
        for (uint32_t i = 0; i < count; i++) {
            union { struct fat_arch a; struct fat_arch_64 b; } entry;
            if (pread(fd, &entry, width, sizeof(fh) + i * width) != (ssize_t)width)
                return MacWSIntelNone;
            uint32_t cpu = macws_swap32_if(entry.a.cputype, swap);
            if (cpu == CPU_TYPE_ARM64) return MacWSIntelNone;
            uint64_t offset = wide ? (swap ? OSSwapInt64(entry.b.offset) : entry.b.offset)
                                   : macws_swap32_if(entry.a.offset, swap);
            uint64_t extent = wide ? (swap ? OSSwapInt64(entry.b.size) : entry.b.size)
                                   : macws_swap32_if(entry.a.size, swap);
            if (offset < end || offset > (uint64_t)st.st_size ||
                extent > (uint64_t)st.st_size - offset) return MacWSIntelNone;
            if (cpu == CPU_TYPE_X86_64) {
                if (start) return MacWSIntelNone;
                start = offset;
                length = extent;
            }
        }
        if (!start) return MacWSIntelNone;
    }
    struct mach_header_64 mh;
    if (length < sizeof(mh) || pread(fd, &mh, sizeof(mh), start) != sizeof(mh) ||
        mh.magic != MH_MAGIC_64 || mh.cputype != CPU_TYPE_X86_64 ||
        mh.filetype != MH_EXECUTE || !mh.ncmds || mh.ncmds > 4096 ||
        !mh.sizeofcmds || mh.sizeofcmds > (4u << 20) ||
        mh.sizeofcmds > length - sizeof(mh)) return MacWSIntelNone;
    uint8_t *commands = malloc(mh.sizeofcmds);
    if (!commands) return MacWSIntelNone;
    MacWSIntelMode result = MacWSIntelNone;
    if (pread(fd, commands, mh.sizeofcmds, start + sizeof(mh)) == mh.sizeofcmds)
        result = macws_intel_commands(commands, mh.sizeofcmds, mh.ncmds);
    free(commands);
    return result;
}

static inline MacWSIntelMode macws_intel_image(const char *path) {
    if (!path || !*path) return MacWSIntelNone;
    int fd = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) return MacWSIntelNone;
    MacWSIntelMode result = macws_intel_image_fd(fd);
    close(fd);
    return result;
}
#endif
