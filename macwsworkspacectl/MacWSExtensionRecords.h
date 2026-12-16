#pragma once
#import "../include/macws_extension_catalog.h"
#import <dlfcn.h>
#import <objc/message.h>
#import <objc/runtime.h>
#include <stdlib.h>

// A file provider and LaunchServices may use different Unicode spellings
// for one user bundle. Reject aliases even when both URL paths look alike.
static BOOL MacWSUserBundleMatchesURL(NSString *path, NSURL *url) {
    if (!url.isFileURL || url.isFileReferenceURL || url.host.length || url.user ||
        url.password || url.port || url.query || url.fragment ||
        !MacWSSameUserSpelling(path, url.path)) return NO;
    struct stat expected, record;
    char physical[PATH_MAX];
    const char *name = path.UTF8String, *reported = url.path.UTF8String;
    return name && reported &&
        !fstatat(AT_FDCWD, name, &expected, AT_SYMLINK_NOFOLLOW_ANY) &&
        !fstatat(AT_FDCWD, reported, &record, AT_SYMLINK_NOFOLLOW_ANY) &&
        S_ISDIR(expected.st_mode) && S_ISDIR(record.st_mode) &&
        expected.st_dev == record.st_dev && expected.st_ino == record.st_ino &&
        realpath(name, physical) && MacWSSameUserSpelling(path, @(physical));
}

// Registration and verification operate on one existing bundle. No bundle
// code is loaded and no system catalog is reseeded to repair a user app.
static int CheckExtensionRecords(NSArray<NSDictionary *> *candidates,
                                 const char *kind, BOOL registerRecords, BOOL verifyHere) {
    void *launchServices = dlopen(
        "/System/Library/Frameworks/CoreServices.framework/Versions/A/"
        "Frameworks/LaunchServices.framework/Versions/A/LaunchServices",
        RTLD_NOW | RTLD_LOCAL);
    typedef int32_t (*LSRegisterPluginURL)(CFURLRef);
    LSRegisterPluginURL registerPluginURL = launchServices
        ? (LSRegisterPluginURL)dlsym(launchServices,
                                     "_LSRegisterPluginURL")
        : NULL;
    if (!launchServices || (registerRecords && !registerPluginURL)) {
        fprintf(stderr,
                "macwsworkspacectl: LaunchServices plug-in registrar is "
                "unavailable: %s\n", dlerror() ?: "unknown error");
        if (launchServices) dlclose(launchServices);
        return 69;
    }

    Class recordClass = NSClassFromString(@"LSApplicationExtensionRecord");
    if (!recordClass) {
        fprintf(stderr,
                "macwsworkspacectl: LSApplicationExtensionRecord is "
                "unavailable\n");
        dlclose(launchServices);
        return 69;
    }

    if (registerRecords) {
        for (NSDictionary *candidate in candidates) {
            NSURL *url = candidate[@"url"];
            int32_t status = registerPluginURL((__bridge CFURLRef)url);
            if (status != 0) {
                fprintf(stderr, "macwsworkspacectl: stock LaunchServices registration "
                        "failed status=%d identifier=%s path=%s\n", status,
                        [candidate[@"identifier"] UTF8String], url.path.fileSystemRepresentation);
                dlclose(launchServices);
                return 1;
            }
        }
    }

    if (registerRecords && !verifyHere) {
        dlclose(launchServices);
        return 0;
    }

    // LaunchServices commits plug-in registrations as one database
    // transaction.  Runtime evidence on the iPad was explicit: registering
    // AppleIDSettings returned status 0, but an initWithURL:error: performed
    // before later plug-ins were submitted still returned -10814.  Aborting
    // there left the catalog with only the first five records and made System
    // Settings show only Appearance.  Once the remaining URLs were submitted,
    // the stock enumerator returned all 48 matching records.
    //
    // Keep status checking on every stock registration, then validate only
    // after the complete candidate set has been submitted.  No failure is
    // accepted as success: every record must still resolve to the exact
    // platform-1 identifier and URL before services are published.
    NSUInteger registeredCount = 0;
    NSUInteger validationAttempts = registerRecords ? 41 : 1;
    NSString *failedExpected = nil;
    NSString *failedIdentifier = nil;
    NSString *failedURL = nil;
    NSString *failedError = nil;
    unsigned failedPlatform = 0;
    for (NSUInteger attempt = 0; attempt < validationAttempts; attempt++) {
        registeredCount = 0;
        failedExpected = nil;
        failedIdentifier = nil;
        failedURL = nil;
        failedError = nil;
        failedPlatform = 0;
        for (NSDictionary<NSString *, id> *candidate in candidates) {
            @autoreleasepool {
                NSURL *url = candidate[@"url"];
                NSString *expectedIdentifier = candidate[@"identifier"];
                NSError *recordError = nil;
                id record = ((id (*)(id, SEL))objc_msgSend)(
                    (id)recordClass, sel_registerName("alloc"));
                record = record
                    ? ((id (*)(id, SEL, id, id *))objc_msgSend)(
                          record, sel_registerName("initWithURL:error:"),
                          url, &recordError)
                    : nil;
                NSString *identifier = record
                    ? ((id (*)(id, SEL))objc_msgSend)(
                          record, sel_registerName("bundleIdentifier"))
                    : nil;
                unsigned platform = record
                    ? ((unsigned (*)(id, SEL))objc_msgSend)(
                          record, sel_registerName("platform"))
                    : 0;
                NSURL *recordURL = record
                    ? ((id (*)(id, SEL))objc_msgSend)(
                          record, sel_registerName("URL"))
                    : nil;
                BOOL valid =
                    [identifier isEqualToString:expectedIdentifier] &&
                    platform == 1 &&
                    (!strcmp(kind, "user") ? MacWSUserBundleMatchesURL(url.path, recordURL)
                                           : [recordURL.path isEqualToString:url.path]);
                if (!valid) {
                    failedExpected = expectedIdentifier;
                    failedIdentifier = identifier;
                    failedPlatform = platform;
                    failedURL = recordURL.path;
                    failedError = recordError.description;
                    break;
                }
                registeredCount++;
            }
        }
        if (registeredCount == candidates.count) break;
        // Runtime-confirmed via launchservices-reactivation-ab.log on
        // 2026-08-23: _LSRegisterPluginURL accepted all 48 URLs, while an
        // immediate LSApplicationExtensionRecord lookup could still return
        // -10814 midway through the same asynchronous database commit. A
        // second process one second later verified all 48. Wait on the actual
        // records here for at most two seconds; success still requires every
        // exact identifier, platform and URL, so this is not a check bypass.
        if (attempt + 1 < validationAttempts) usleep(50 * 1000);
    }

    if (registeredCount != candidates.count) {
        fprintf(stderr,
                "macwsworkspacectl: registered %s record failed "
                "validation expected=%s identifier=%s platform=%u url=%s "
                "error=%s attempts=%lu\n", kind,
                failedExpected.UTF8String ?: "<nil>",
                failedIdentifier.UTF8String ?: "<nil>", failedPlatform,
                failedURL.UTF8String ?: "<nil>",
                failedError.UTF8String ?: "none",
                (unsigned long)validationAttempts);
        dlclose(launchServices);
        return 1;
    }
    for (NSDictionary<NSString *, id> *candidate in candidates) {
        NSURL *url = candidate[@"url"];
        NSString *identifier = candidate[@"identifier"];
        fprintf(stdout,
                "%s-extension-%s identifier=%s platform=1 path=%s\n", kind,
                registerRecords ? "ready" : "verified",
                identifier.UTF8String, url.path.fileSystemRepresentation);
    }

    NSUInteger candidateCount = candidates.count;
    fprintf(stdout,
            "%s-extensions-%s candidates=%lu records=%lu\n", kind,
            registerRecords ? "ready" : "verified",
            (unsigned long)candidateCount,
            (unsigned long)registeredCount);
    dlclose(launchServices);
    return 0;
}
