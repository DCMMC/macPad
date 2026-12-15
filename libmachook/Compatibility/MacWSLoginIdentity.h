#pragma once

#include "MacWSProcessEnvironment.h"
#include <errno.h>
#include <pwd.h>
#include <unistd.h>

// On the restored Ventura rootfs, `id -P mobile` and getpwuid(501) returned
// no record and the uid-501 cfprefsd write probe reported "Could not write
// domain". Supply only the missing login identity. The real agent still
// performs its own persistent writes and reads under /Users/mobile.
// Keep the original confstr and non-reentrant session contract. Reentrant
// lookups additionally require the real UID to be the login user.
static bool macws_synthetic_mobile_user_enabled(void) {
    return geteuid() == 501 &&
        MacWSProcessMarkerIsOne(getenv("MACWS_SYNTHETIC_MOBILE_USER"));
}

#ifdef __APPLE__
#define MACWS_MOBILE_CLASS .pw_class = "",
#else
#define MACWS_MOBILE_CLASS
#endif
#define MACWS_MOBILE_LOGIN { \
    .pw_name = "mobile", .pw_passwd = "*", .pw_uid = 501, .pw_gid = 501, \
    MACWS_MOBILE_CLASS \
    .pw_gecos = "Mobile User", .pw_dir = "/Users/mobile", .pw_shell = "/bin/bash" \
}

// The legacy APIs share a borrowed record. Never read back this mutable
// object when preparing a caller-owned result for the reentrant APIs.
static const struct passwd kMacWSMobileLogin = MACWS_MOBILE_LOGIN;
static struct passwd g_macws_mobile_passwd = MACWS_MOBILE_LOGIN;
#undef MACWS_MOBILE_LOGIN
#undef MACWS_MOBILE_CLASS

static struct passwd *macws_getpwuid(uid_t uid) {
    struct passwd *record = getpwuid(uid);
    if (record || uid != kMacWSMobileLogin.pw_uid || !macws_synthetic_mobile_user_enabled())
        return record;
    return &g_macws_mobile_passwd;
}

static struct passwd *macws_getpwnam(const char *name) {
    struct passwd *record = getpwnam(name);
    if (record || !name || strcmp(name, kMacWSMobileLogin.pw_name) ||
        !macws_synthetic_mobile_user_enabled()) return record;
    return &g_macws_mobile_passwd;
}

static int MacWSCopyMobileLogin(struct passwd *record, char *buffer, size_t length,
                                struct passwd **result) {
    int saved = errno;
    bool enabled = getuid() == 501 && macws_synthetic_mobile_user_enabled();
    errno = saved;
    if (!enabled) return 0;

    struct passwd login = kMacWSMobileLogin;
    char **fields[] = {
        &login.pw_name, &login.pw_passwd,
#ifdef __APPLE__
        &login.pw_class,
#endif
        &login.pw_gecos, &login.pw_dir, &login.pw_shell,
    };
    // Check the entire record before writing any field. On ERANGE the
    // original libc miss leaves *result null and the caller can retry.
    size_t required = 0;
    for (size_t i = 0; i < sizeof(fields) / sizeof(*fields); ++i)
        required += strlen(*fields[i]) + 1;
    if (!buffer || length < required) return ERANGE;
    for (size_t i = 0; i < sizeof(fields) / sizeof(*fields); ++i) {
        size_t bytes = strlen(*fields[i]) + 1;
        memcpy(buffer, *fields[i], bytes);
        *fields[i] = buffer;
        buffer += bytes;
    }
    *record = login;
    *result = record;
    return 0;
}

static int macws_getpwuid_r(uid_t uid, struct passwd *record, char *buffer,
                            size_t length, struct passwd **result) {
    int status = getpwuid_r(uid, record, buffer, length, result);
    if (status || !result || *result || !record || uid != kMacWSMobileLogin.pw_uid)
        return status;
    return MacWSCopyMobileLogin(record, buffer, length, result);
}

static int macws_getpwnam_r(const char *name, struct passwd *record, char *buffer,
                            size_t length, struct passwd **result) {
    int status = getpwnam_r(name, record, buffer, length, result);
    if (status || !result || *result || !record || !name ||
        strcmp(name, kMacWSMobileLogin.pw_name)) return status;
    return MacWSCopyMobileLogin(record, buffer, length, result);
}
