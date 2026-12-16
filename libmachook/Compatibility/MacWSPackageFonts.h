#pragma once

#import <CoreText/CoreText.h>
#import <Foundation/Foundation.h>
#import <CommonCrypto/CommonDigest.h>
#import <objc/runtime.h>
#include <crt_externs.h>
#include <dirent.h>
#include <dlfcn.h>
#include <fcntl.h>
#include <mach-o/dyld.h>
#include <mach-o/loader.h>
#include <pthread.h>
#include <stdatomic.h>
#include <sys/stat.h>
#include <unistd.h>
#include "../../include/macws_user_app_path.h"

// Use runtime strings and a C notification callback. This image is shared
// with arm64e guests where static observer blocks aren't safe to retain.
static NSString *MacWSFontString(const char *text) {
    return [objc_getClass("NSString") stringWithUTF8String:text];
}

static void MacWSFontClose(int *fd) {
    if (*fd >= 0) close(*fd);
}
#define MACWS_FONT_FD __attribute__((cleanup(MacWSFontClose))) int

static int MacWSFontOpen(int parent, const char *name, bool directory, mode_t mode) {
    if (parent < 0 && parent != AT_FDCWD) return -1;
    int fd = openat(parent, name, O_RDONLY | O_CLOEXEC | O_NOFOLLOW_ANY | O_NONBLOCK |
                                  (directory ? O_DIRECTORY : 0));
    if (fd < 0) return -1;
    struct stat st;
    if (fstat(fd, &st) || st.st_uid != 501 ||
        (directory ? !S_ISDIR(st.st_mode) : !S_ISREG(st.st_mode) || st.st_nlink != 1) ||
        (mode ? (st.st_mode & 07777) != mode : (st.st_mode & 07022) != 0)) {
        close(fd);
        return -1;
    }
    return fd;
}

static bool MacWSFontUnchanged(int fd, const struct stat *before) {
    struct stat after;
    return !fstat(fd, &after) && after.st_ctimespec.tv_sec == before->st_ctimespec.tv_sec &&
           after.st_ctimespec.tv_nsec == before->st_ctimespec.tv_nsec &&
           after.st_size == before->st_size;
}

static NSData *MacWSFontRead(int parent, const char *name, mode_t mode, size_t limit) {
    MACWS_FONT_FD fd = MacWSFontOpen(parent, name, false, mode);
    struct stat st;
    if (fd < 0 || fstat(fd, &st) || st.st_size <= 0 || (uint64_t)st.st_size > limit) return nil;
    NSMutableData *data = [objc_getClass("NSMutableData") dataWithLength:(NSUInteger)st.st_size];
    size_t offset = 0;
    while (offset < data.length) {
        ssize_t result = read(fd, (char *)data.mutableBytes + offset, data.length - offset);
        if (result < 0 && errno == EINTR) continue;
        if (result <= 0) return nil;
        offset += (size_t)result;
    }
    return MacWSFontUnchanged(fd, &st) ? data : nil;
}

static bool MacWSFontDigestMatches(const unsigned char *digest, id expected) {
    if (![expected isKindOfClass:objc_getClass("NSString")] || [expected length] != 64)
        return false;
    char hex[65];
    for (size_t i = 0; i < CC_SHA256_DIGEST_LENGTH; i++)
        snprintf(hex + i * 2, 3, "%02x", digest[i]);
    return [expected isEqual:MacWSFontString(hex)];
}

// Keep only file references and identity, never the package's entire font
// collection. CoreText can fault pages from the verified files on demand.
typedef struct {
    CFURLRef reference;
    struct stat identity;
} MacWSPackageFont;

// A chroot can report host paths. Accept only the installation's recorded
// canonical root, on a component boundary, never a path containing a marker
// somewhere in the middle. Ordinary guest paths require no metadata.
static const char *MacWSFontGuestPath(const char *path) {
    static const char root[] = "/private/var/mnt/rootfs";
    if (strncmp(path, root, sizeof(root) - 1) || path[sizeof(root) - 1] != '/') return path;
    const char *hostRoot = getenv("MACWS_CHROOT_HOST_ROOT");
    return hostRoot && !strcmp(hostRoot, root) ? path + sizeof(root) - 1 : path;
}

static bool MacWSFontMatchesReference(const MacWSPackageFont *font) {
    UInt8 path[PATH_MAX];
    if (!font->reference || !CFURLIsFileReferenceURL(font->reference) ||
        !CFURLGetFileSystemRepresentation(font->reference, true, path, sizeof(path))) return false;
    MACWS_FONT_FD fd = MacWSFontOpen(AT_FDCWD, MacWSFontGuestPath((char *)path), false, 0600);
    struct stat current;
    return fd >= 0 && !fstat(fd, &current) && current.st_dev == font->identity.st_dev &&
           current.st_ino == font->identity.st_ino && MacWSFontUnchanged(fd, &font->identity);
}

static bool MacWSFontVerify(int folder, const char *name, id expected, size_t *remaining,
                            MacWSPackageFont *font) {
    MACWS_FONT_FD fd = MacWSFontOpen(folder, name, false, 0600);
    if (fd < 0 || fstat(fd, &font->identity)) return false;
    off_t left = font->identity.st_size;
    if (left < 12 || left > (32 << 20) || (uint64_t)left > *remaining) return false;
    *remaining -= left;
    CC_SHA256_CTX ctx;
    CC_SHA256_Init(&ctx);
    unsigned char data[64u << 10], digest[CC_SHA256_DIGEST_LENGTH];
    while (left) {
        ssize_t n = read(fd, data, MIN(sizeof(data), (size_t)left));
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) return false;
        if (left == font->identity.st_size && (n < 4 ||
            (memcmp(data, "OTTO", 4) && memcmp(data, "\0\1\0\0", 4) && memcmp(data, "true", 4))))
            return false; // no collections or embedded containers
        CC_SHA256_Update(&ctx, data, (CC_LONG)n);
        left -= n;
    }
    CC_SHA256_Final(digest, &ctx);
    char path[PATH_MAX];
    if (!MacWSFontDigestMatches(digest, expected) || !MacWSFontUnchanged(fd, &font->identity) ||
        fcntl(fd, F_GETPATH, path)) return false;
    const char *guest = MacWSFontGuestPath(path);
    CFURLRef url = CFURLCreateFromFileSystemRepresentation(NULL, (UInt8 *)guest, strlen(guest), false);
    if (!url) return false;
    font->reference = CFURLCreateFileReferenceURL(NULL, url, NULL);
    CFRelease(url);
    if (!MacWSFontMatchesReference(font)) return false;
    CFArrayRef descriptors = CTFontManagerCreateFontDescriptorsFromURL(font->reference);
    if (!descriptors) return false;
    // The sfnt signature above excludes multi-face collections. A single
    // variable face can still yield many named-instance descriptors.
    bool parsed = CFArrayGetCount(descriptors) > 0;
    CFRelease(descriptors);
    return parsed && MacWSFontUnchanged(fd, &font->identity);
}

static bool MacWSFontCollect(int folder, NSDictionary *hashes, MacWSPackageFont *fonts) {
    struct stat before;
    if (fstat(folder, &before)) return false;
    int copy = fcntl(folder, F_DUPFD_CLOEXEC, 0);
    if (copy < 0) return false;
    DIR *dir = fdopendir(copy);
    if (!dir) { close(copy); return false; }
    NSMutableSet *seen = [(Class)objc_getClass("NSMutableSet") setWithCapacity:hashes.count];
    size_t remaining = 512u << 20;
    bool complete = false;
    for (;;) {
        errno = 0;
        struct dirent *entry = readdir(dir);
        if (!entry) { complete = !errno && seen.count == hashes.count; break; }
        const char *name = entry->d_name;
        if (!strcmp(name, ".") || !strcmp(name, "..")) continue;
        const char *suffix = strrchr(name, '.');
        if (seen.count >= hashes.count || name[0] == '.' || strchr(name, '\\') || !suffix ||
            (strcasecmp(suffix, ".ttf") && strcasecmp(suffix, ".otf"))) break;
        @autoreleasepool {
            NSString *key = MacWSFontString(name);
            NSString *folded = [key.decomposedStringWithCanonicalMapping
                stringByFoldingWithOptions:NSCaseInsensitiveSearch locale:nil];
            if (!key || !hashes[key] || [seen containsObject:folded] ||
                [key rangeOfCharacterFromSet:[objc_getClass("NSCharacterSet")
                    controlCharacterSet]].location != NSNotFound) break;
            if (!MacWSFontVerify(folder, name, hashes[key], &remaining, &fonts[seen.count])) break;
            [seen addObject:folded];
        }
    }
    closedir(dir);
    if (!complete || !MacWSFontUnchanged(folder, &before)) return false;
    for (NSUInteger i = 0; i < hashes.count; i++)
        if (!MacWSFontMatchesReference(&fonts[i])) return false;
    return true;
}

// Compare receipt, dyld and physical names without folding case. An
// equivalent Unicode spelling must also resolve to the pinned entry.
static bool MacWSFontMatchesEntry(int parent, int fd, const char *requested, id recorded) {
    if (![recorded isKindOfClass:objc_getClass("NSString")]) return false;
    NSString *leaf = recorded;
    NSString *expected = MacWSFontString(requested).decomposedStringWithCanonicalMapping;
    if (![expected isEqual:leaf.decomposedStringWithCanonicalMapping]) return false;
    struct stat pinned, current;
    char physical[PATH_MAX];
    if (!leaf.UTF8String || fstat(fd, &pinned) ||
        fstatat(parent, leaf.UTF8String, &current, AT_SYMLINK_NOFOLLOW_ANY) ||
        pinned.st_dev != current.st_dev || pinned.st_ino != current.st_ino ||
        fcntl(fd, F_GETPATH, physical)) return false;
    const char *slash = strrchr(physical, '/');
    return slash && [expected isEqual:MacWSFontString(slash + 1).decomposedStringWithCanonicalMapping];
}

static size_t MacWSRegisterPackageFontsAt(const char *homePath, const char *path) {
    char app[NAME_MAX + 1], token[33];
    if (getuid() != 501 || geteuid() != 501) return 0;
    const char *exe = MacWSUserAppExecutable(MacWSFontGuestPath(path), app);
    if (!exe) return 0;
    MACWS_FONT_FD home = MacWSFontOpen(AT_FDCWD, homePath, true, 0);
    MACWS_FONT_FD store = MacWSFontOpen(home, ".macpad-library", true, 0700);
    if (store < 0) return 0;
    MACWS_FONT_FD apps = MacWSFontOpen(home, "Applications", true, 0);
    MACWS_FONT_FD bundle = MacWSFontOpen(apps, app, true, 0);
    struct stat st;
    if (bundle < 0 || fstat(bundle, &st)) return 0;
    // Match maintenance._identity() including Python's double rounding.
    double birth = (double)st.st_birthtimespec.tv_sec + st.st_birthtimespec.tv_nsec / 1e9;
    if (birth < 0 || birth * 1e9 >= 0x1p64) return 0;
    snprintf(token, sizeof(token), "%016llx%016llx", (unsigned long long)st.st_ino,
             (unsigned long long)(birth * 1e9));
    MACWS_FONT_FD slot = MacWSFontOpen(store, token, true, 0700);
    MACWS_FONT_FD folder = MacWSFontOpen(slot, "Fonts", true, 0700);
    if (folder < 0) return 0; // Ordinary apps pay for no file reads or parsing.
    NSData *json = MacWSFontRead(slot, "receipt.json", 0600, 128u << 10);
    NSDictionary *row = json ? [objc_getClass("NSJSONSerialization")
        JSONObjectWithData:json options:0 error:NULL] : nil;
    if (![row isKindOfClass:objc_getClass("NSDictionary")]) return 0;
    id version = row[MacWSFontString("format")];
    if (![version isKindOfClass:objc_getClass("NSNumber")] ||
        CFGetTypeID((__bridge CFTypeRef)version) != CFNumberGetTypeID() || [version doubleValue] != 1 ||
        ![row[MacWSFontString("receipt")] isEqual:MacWSFontString(token)] ||
        !MacWSFontMatchesEntry(apps, bundle, app, row[MacWSFontString("name")])) return 0;
    MACWS_FONT_FD contents = MacWSFontOpen(bundle, "Contents", true, 0);
    MACWS_FONT_FD macOS = MacWSFontOpen(contents, "MacOS", true, 0);
    MACWS_FONT_FD program = MacWSFontOpen(macOS, exe, false, 0);
    if (program < 0 || fstat(program, &st) || !(st.st_mode & S_IXUSR) ||
        !MacWSFontMatchesEntry(macOS, program, exe, row[MacWSFontString("executable")])) return 0;
    NSData *plist = MacWSFontRead(contents, "Info.plist", 0, 4u << 20);
    NSArray *digests = row[MacWSFontString("sha256")];
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    if (!plist || ![digests isKindOfClass:objc_getClass("NSArray")] || digests.count != 2 ||
        !MacWSFontDigestMatches(CC_SHA256(plist.bytes, (CC_LONG)plist.length, digest),
                                digests.firstObject)) return 0;
    NSDictionary *info = [objc_getClass("NSPropertyListSerialization")
        propertyListWithData:plist options:NSPropertyListImmutable format:NULL error:NULL];
    if (![info isKindOfClass:objc_getClass("NSDictionary")] ||
        !MacWSFontMatchesEntry(macOS, program, exe, info[MacWSFontString("CFBundleExecutable")])) return 0;
    id identifier = info[MacWSFontString("CFBundleIdentifier")] ?: MacWSFontString("");
    if (![identifier isKindOfClass:objc_getClass("NSString")] ||
        ![identifier isEqual:row[MacWSFontString("identifier")]]) return 0;
    NSDictionary *hashes = row[MacWSFontString("fontsSHA256")];
    if (![hashes isKindOfClass:objc_getClass("NSDictionary")] ||
        !hashes.count || hashes.count > 128) return 0;
    MacWSPackageFont *fonts = calloc(hashes.count, sizeof(*fonts));
    if (!fonts) return 0;
    size_t registered = 0;
    if (MacWSFontCollect(folder, hashes, fonts)) {
        for (NSUInteger i = 0; i < hashes.count; i++)
            if (CTFontManagerRegisterFontsForURL(fonts[i].reference, kCTFontManagerScopeProcess, NULL))
                registered++;
    }
    for (NSUInteger i = 0; i < hashes.count; i++)
        if (fonts[i].reference) CFRelease(fonts[i].reference);
    free(fonts);
    dprintf(STDERR_FILENO, "#### PACKAGE-FONTS pid=%d registered=%zu expected=%zu\n",
            getpid(), registered, (size_t)hashes.count);
    return registered;
}
#undef MACWS_FONT_FD

// Inspect the loaded main image only. A Catalyst executable can also use
// AppKit, but isn't a native macOS package target.
static bool MacWSFontNativeMac(void) {
    // dyld image index zero need not be the executable in a guest.
    const struct mach_header_64 *main = _NSGetMachExecuteHeader();
    if (!main || main->magic != MH_MAGIC_64 || main->filetype != MH_EXECUTE) return false;
    const uint8_t *at = (const uint8_t *)(main + 1);
    size_t remaining = main->sizeofcmds;
    bool desktop = false;
    for (uint32_t i = 0; i < main->ncmds; ++i) {
        const struct load_command *lc = (const void *)at;
        if (remaining < sizeof(*lc) || lc->cmdsize < sizeof(*lc) ||
            lc->cmdsize > remaining || lc->cmdsize % 8) return false;
        if (lc->cmd == LC_BUILD_VERSION) {
            const struct build_version_command *build = (const void *)at;
            if (lc->cmdsize < sizeof(*build) || build->platform != PLATFORM_MACOS) return false;
            desktop = true;
        } else if (lc->cmd == LC_VERSION_MIN_MACOSX) desktop = true;
        at += lc->cmdsize;
        remaining -= lc->cmdsize;
    }
    return desktop;
}

static void MacWSFontWillFinish(CFNotificationCenterRef center, void *observer, CFStringRef name,
                                const void *object, CFDictionaryRef info) {
    (void)info;
    void **app = (void **)dlsym(RTLD_DEFAULT, "NSApp");
    if (!object || !app || object != *app || !pthread_main_np()) return;
    CFNotificationCenterRemoveObserver(center, observer, name, NULL);
    char path[PATH_MAX];
    uint32_t capacity = sizeof(path);
    if (_NSGetExecutablePath(path, &capacity)) return;
    @autoreleasepool { (void)MacWSRegisterPackageFontsAt("/Users/mobile", path); }
}

// Called once while the regular AppKit endpoint starts. Never create NSApp,
// and never inspect the library on window, input, or periodic callbacks.
static inline void MacWSObservePackageFonts(void) {
    char path[PATH_MAX];
    uint32_t capacity = sizeof(path);
    if (_NSGetExecutablePath(path, &capacity) ||
        !MacWSUserAppExecutable(MacWSFontGuestPath(path), NULL) ||
        getuid() != 501 || geteuid() != 501 || !MacWSFontNativeMac()) return;
    static atomic_flag armed = ATOMIC_FLAG_INIT;
    if (atomic_flag_test_and_set(&armed)) return;
    CFStringRef name = CFStringCreateWithCString(NULL, "NSApplicationWillFinishLaunchingNotification",
                                                kCFStringEncodingASCII);
    if (name) {
        CFNotificationCenterAddObserver(CFNotificationCenterGetLocalCenter(), &armed,
            MacWSFontWillFinish, name, NULL, CFNotificationSuspensionBehaviorDeliverImmediately);
        CFRelease(name);
    }
}
