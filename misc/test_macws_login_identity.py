"""Replay the production passwd lookups against deterministic libc responses."""

from pathlib import Path
import subprocess
import tempfile
import unittest

COMPAT = Path(__file__).resolve().parents[1] / "libmachook/Compatibility"


class LoginIdentity(unittest.TestCase):
    def test_native_precedence_buffer_ownership_and_parallel_queries(self):
        with tempfile.TemporaryDirectory() as folder:
            app = Path(folder) / "login"
            subprocess.run(["cc", "-std=c11", "-D_POSIX_C_SOURCE=200809L", "-O2",
                            "-Wall", "-Wextra", "-Werror", "-pthread", "-I", COMPAT,
                            "-x", "c", "-", "-o", app], input=PROBE, check=True, text=True)
            subprocess.run([app], check=True, timeout=10)


PROBE = r"""
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <pwd.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static const char *key = "MACWS_SYNTHETIC_MOBILE_USER";
static uid_t real = 501, effective = 501;
static struct passwd native = {.pw_uid = 812, .pw_dir = "/Users/Original"};
static int present, status;
static _Thread_local int calls;

static uid_t real_uid(void) {
    errno = EINVAL;  // The adapter may not leak its own errno to callers.
    return real;
}

static struct passwd *lookup(void) {
    ++calls;
    return present ? &native : NULL;
}

static int lookup_r(struct passwd *out, struct passwd **result) {
    ++calls;
    *result = NULL;
    if (status) {
        errno = EACCES;
        return status;
    }
    if (present) {
        *out = native;
        *result = out;
    }
    return 0;
}

#define getuid() real_uid()
#define geteuid() effective
#define getpwuid(uid) lookup()
#define getpwnam(name) lookup()
#define getpwuid_r(uid,pwd,buf,len,res) lookup_r(pwd,res)
#define getpwnam_r(name,pwd,buf,len,res) lookup_r(pwd,res)
#include "MacWSLoginIdentity.h"

enum { needed = sizeof("mobile") + sizeof("*") + sizeof("Mobile User") +
                sizeof("/Users/mobile") + sizeof("/bin/bash")
#ifdef __APPLE__
                + sizeof("")
#endif
};

static void check(const struct passwd *pwd, const char *storage) {
    assert(pwd->pw_uid == 501 && pwd->pw_gid == 501);
    const char *actual[] = {pwd->pw_name, pwd->pw_passwd, pwd->pw_gecos, pwd->pw_dir, pwd->pw_shell,
#ifdef __APPLE__
                            pwd->pw_class,
#endif
    };
    const char *expected[] = {"mobile", "*", "Mobile User", "/Users/mobile", "/bin/bash", ""};
    for (size_t i = 0; i < sizeof(actual) / sizeof(*actual); ++i) {
        if (storage)
            assert((uintptr_t)actual[i] - (uintptr_t)storage < needed - strlen(expected[i]));
        assert(!strcmp(actual[i], expected[i]));
    }
#ifdef __APPLE__
    assert(!pwd->pw_change && !pwd->pw_expire);
#endif
}

static void query(int byName, uid_t uid, const char *name, size_t size, int expected, int match) {
    struct passwd row = {.pw_uid = 987}, *found = &native;
    char storage[needed + 2];
    memset(storage, 0x5a, sizeof(storage));
    int before = calls;
    errno = EAGAIN;
    int rc = byName ? macws_getpwnam_r(name, &row, storage + 1, size, &found)
                    : macws_getpwuid_r(uid, &row, storage + 1, size, &found);
    assert(rc == expected && calls == before + 1);
    assert(errno == (status ? EACCES : EAGAIN));
    assert(storage[0] == 0x5a && storage[needed + 1] == 0x5a);
    assert(found == (match ? &row : NULL));
    if (match && !present) {
        check(&row, storage + 1);
    } else {
        if (match) assert(row.pw_uid == 812 && row.pw_dir == native.pw_dir);
        else assert(row.pw_uid == 987);
        for (size_t i = 0; i < sizeof(storage); ++i) assert(storage[i] == 0x5a);
    }
}

static void *parallel(void *context) {
    char first[needed], second[needed];
    struct passwd a, b, *one, *two;
    for (int i = 0; i < 500; i++) {
        assert(!macws_getpwuid_r(501, &a, first, sizeof(first), &one));
        assert(!macws_getpwnam_r("mobile", &b, second, sizeof(second), &two));
        assert(one == &a && two == &b);
        check(&a, first);
        check(&b, second);
        b.pw_dir[0] = 'X';
        check(&a, first);
    }
    assert(calls == 1000);
    return context;
}

int main(void) {
    const char *invalid[] = {NULL, "", "0", "01", "1 ", "true"};
    for (int byName = 0; byName <= 1; ++byName) {
        for (size_t i = 0; i < sizeof(invalid) / sizeof(*invalid); ++i) {
            assert(!(invalid[i] ? setenv(key, invalid[i], 1) : unsetenv(key)));
            query(byName, 501, "mobile", needed, 0, 0);
            assert(!macws_getpwuid(501) && !macws_getpwnam("mobile"));
        }
        assert(!setenv(key, "1", 1));
        real = 0;
        query(byName, 501, "mobile", needed, 0, 0);
        real = 501;
        effective = 0;
        query(byName, 501, "mobile", needed, 0, 0);
        effective = 501;
        query(byName, 0, "Mobile", needed, 0, 0);
        query(byName, 502, "mobile ", needed, 0, 0);
        status = EIO;
        query(byName, 501, "mobile", needed, EIO, 0);
        status = ERANGE;
        query(byName, 501, "mobile", needed, ERANGE, 0);
        status = 0;
        present = 1;
        query(byName, 501, "mobile", 0, 0, 1);
        assert(macws_getpwuid(501) == &native && macws_getpwnam("mobile") == &native);
        present = 0;
        for (size_t n = 0; n < needed; ++n) query(byName, 501, "mobile", n, ERANGE, 0);
        query(byName, 501, "mobile", needed, 0, 1);
    }
    check(macws_getpwuid(501), NULL);
    check(macws_getpwnam("mobile"), NULL);
    macws_getpwuid(501)->pw_dir = "/borrowed";
    pthread_t threads[8];
    for (int i = 0; i < 8; ++i) assert(!pthread_create(&threads[i], NULL, parallel, NULL));
    for (int i = 0; i < 8; ++i) assert(!pthread_join(threads[i], NULL));
    printf("login native=first exact=%d short=ERANGE owned=8000 threads=8\n", needed);
}
"""


if __name__ == "__main__":
    unittest.main()
