#pragma once
#import <Foundation/Foundation.h>
#include <pwd.h>
#include <sys/stat.h>
#include <unistd.h>

// Run inside the same Ventura login session as an imported app. Keep these
// checks separate from LS registration and never delay an ordinary launch.
static BOOL MatchesLogin(const struct passwd *record) {
    return record && record->pw_uid == 501 && record->pw_gid == 501 &&
        record->pw_name && !strcmp(record->pw_name, "mobile") &&
        record->pw_dir && !strcmp(record->pw_dir, "/Users/mobile");
}

static BOOL CheckLoginDirectories(void) {
    int names[] = {_CS_DARWIN_USER_DIR, _CS_DARWIN_USER_CACHE_DIR, _CS_DARWIN_USER_TEMP_DIR};
    for (unsigned index = 0; index < sizeof(names) / sizeof(*names); index++) {
        char path[PATH_MAX];
        size_t needed = confstr(names[index], path, sizeof(path));
        struct stat st;
        if (!needed || needed > sizeof(path) || stat(path, &st) || !S_ISDIR(st.st_mode) ||
            st.st_uid != geteuid() || (st.st_mode & 0777) != 0700 ||
            access(path, W_OK | X_OK)) return NO;
        if (names[index] == _CS_DARWIN_USER_TEMP_DIR &&
            ![NSTemporaryDirectory().stringByStandardizingPath
                isEqualToString:@(path).stringByStandardizingPath]) return NO;
    }
    return YES;
}

// Read a fixed system manifest both ways and compare the actual bytes.
// A callback alone does not establish a working File Coordination transaction.
static BOOL CheckCoordinatedRead(void) {
    NSURL *url = [NSURL fileURLWithPath:@"/System/Library/CoreServices/SystemVersion.plist"];
    NSData *expected = [NSData dataWithContentsOfURL:url];
    if (!expected.length) return NO;
    __block NSUInteger calls = 0;
    __block BOOL matched = NO;
    NSError *error = nil;
    NSFileCoordinator *coordinator = [[NSFileCoordinator alloc] initWithFilePresenter:nil];
    [coordinator coordinateReadingItemAtURL:url options:0 error:&error byAccessor:^(NSURL *item) {
        calls++;
        matched = [[NSData dataWithContentsOfURL:item] isEqualToData:expected];
    }];
    fprintf(stdout, "user-session coordinated-read calls=%lu matched=%d error=%ld\n",
            (unsigned long)calls, matched, (long)error.code);
    return !error && calls == 1 && matched;
}

static int MacWSVerifyUserSession(void) {
    if (getuid() != 501 || geteuid() != 501 || getgid() != 501 || getegid() != 501)
        return 64;
    BOOL uid = MatchesLogin(getpwuid(501));
    BOOL name = MatchesLogin(getpwnam("mobile"));
    char storage[4096];
    struct passwd entry, *found = NULL;
    int byUID = getpwuid_r(501, &entry, storage, sizeof(storage), &found);
    BOOL uidR = !byUID && found == &entry && MatchesLogin(found);
    found = NULL;
    int byName = getpwnam_r("mobile", &entry, storage, sizeof(storage), &found);
    BOOL nameR = !byName && found == &entry && MatchesLogin(found);
    BOOL home = [NSHomeDirectory() isEqualToString:@"/Users/mobile"];
    BOOL directories = CheckLoginDirectories();
    fprintf(stdout, "user-session uid=%d name=%d uid-r=%d/%d name-r=%d/%d home=%d dirs=%d\n",
            uid, name, uidR, byUID, nameR, byName, home, directories);
    fflush(stdout);
    BOOL coordination = CheckCoordinatedRead();
    return uid && name && uidR && nameR && home && directories && coordination ? 0 : 1;
}
