#import "MacWSApplicationPath.h"
#import "../MacWSHostLog.h"
#import "../../include/macws_app_bundle.h"

#import "../../include/macws_import_path.h"

#include <errno.h>
#include <limits.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/file.h>

static BOOL MatchesUserExecutable(const char *rootFS, NSString *requested,
                                  NSString *physical, const struct stat *resolved) {
    if ([requested isEqualToString:physical]) return YES;
    if (!MacWSSameUserSpelling(requested, physical)) return NO;
    // Check the original UTF-8 bytes directly. fileSystemRepresentation
    // would decompose them again, defeating this independent lookup.
    int root = open(rootFS, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (root < 0) return NO;
    struct stat st;
    const char *path = requested.UTF8String;
    BOOL same = path && !fstatat(root, path + 1, &st, AT_SYMLINK_NOFOLLOW_ANY) &&
        S_ISREG(st.st_mode) && st.st_dev == resolved->st_dev && st.st_ino == resolved->st_ino;
    close(root);
    return same;
}

NSString *ResolveExecutableRootPath(const char *rootFS, const char *requestedPath,
                                    NSString **errorOut) {
    if (errorOut) *errorOut = nil;
    if (!requestedPath || requestedPath[0] != '/' ||
        strnlen(requestedPath, PATH_MAX) >= PATH_MAX) {
        if (errorOut) *errorOut = @"请输入 macOS 绝对路径";
        return nil;
    }
    NSString *rootPath = [[NSString stringWithUTF8String:requestedPath]
        stringByStandardizingPath];
    if (!rootPath.length) {
        if (errorOut) *errorOut = @"应用路径不是有效的 UTF-8 字符串";
        return nil;
    }

    NSString *hostPath = [@(rootFS) stringByAppendingString:rootPath];
    BOOL directory = NO;
    if (![NSFileManager.defaultManager fileExistsAtPath:hostPath isDirectory:&directory]) {
        if (errorOut) *errorOut = @"路径不存在";
        return nil;
    }
    if (directory) {
        NSString *contents = [hostPath stringByAppendingPathComponent:@"Contents"];
        int fd = open(contents.fileSystemRepresentation, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
        NSDictionary *plist = fd < 0 ? nil : MacWSReadAppManifest(fd);
        if (fd >= 0) close(fd);
        NSString *executable = MacWSBundleExecutableName(plist);
        if (!executable) {
            if (errorOut) *errorOut = plist
                ? @"Info.plist 中的 CFBundleExecutable 必须是有效的文件名"
                : @"应用缺少有效的 Contents/Info.plist";
            return nil;
        }
        hostPath = [[contents stringByAppendingPathComponent:@"MacOS"]
                    stringByAppendingPathComponent:executable];
    }

    char resolvedRoot[PATH_MAX] = {0};
    char resolved[PATH_MAX] = {0};
    char target[PATH_MAX] = {0};
    if (![hostPath getFileSystemRepresentation:target maxLength:sizeof(target)]) {
        if (errorOut) *errorOut = @"应用的可执行文件路径过长或无效";
        return nil;
    }
    if (!realpath(rootFS, resolvedRoot)) {
        HostLog(@"launch-path reject stage=root-realpath errno=%d (%s)",
                errno, strerror(errno));
        if (errorOut) *errorOut = @"无法解析 macOS 根目录";
        return nil;
    }
    if (!realpath(target, resolved)) {
        int failure = errno;
        HostLog(@"launch-path reject stage=target-realpath path=%@ errno=%d (%s)",
                hostPath, failure, strerror(failure));
        if (errorOut) *errorOut = failure == ENOENT
            ? @"找不到应用声明的可执行文件" : @"无法解析应用的可执行文件路径";
        return nil;
    }

    // iPadOS canonicalizes /var to /private/var. Compare both canonical paths
    // at a component boundary, so a sibling such as rootfs-copy never matches.
    size_t rootLength = strlen(resolvedRoot);
    if (strncmp(resolved, resolvedRoot, rootLength) != 0 || resolved[rootLength] != '/') {
        HostLog(@"launch-path reject stage=boundary root=%s target=%s",
                resolvedRoot, resolved);
        if (errorOut) *errorOut = @"目标不在 macOS 根目录内";
        return nil;
    }
    struct stat status = {0};
    // Host-native access(X_OK) is not the guest executable-mode contract.
    if (stat(resolved, &status) != 0 || !S_ISREG(status.st_mode) ||
        !(status.st_mode & (S_IXUSR | S_IXGRP | S_IXOTH))) {
        HostLog(@"launch-path reject stage=mode target=%s mode=%#o",
                resolved, status.st_mode);
        if (errorOut) *errorOut = @"解析后的文件不可执行";
        return nil;
    }
    NSString *guestPath = [NSString stringWithUTF8String:resolved + rootLength];
    if (!guestPath.length) {
        if (errorOut) *errorOut = @"无法读取应用的可执行文件名";
        return nil;
    }
    // Never let an alias, staging tree or a removed copy select the
    // administrator launch profile. Only visible top-level apps can run.
    if ([rootPath.lowercaseString hasPrefix:@"/users/mobile/"] ||
        [guestPath.lowercaseString hasPrefix:@"/users/mobile/"]) {
        NSArray<NSString *> *parts = guestPath.pathComponents;
        if (![rootPath hasPrefix:@MACWS_USER_APP_ROOT] ||
            ![guestPath hasPrefix:@MACWS_USER_APP_ROOT] ||
            !MatchesUserExecutable(rootFS, [hostPath substringFromIndex:@(rootFS).length],
                                   guestPath, &status) ||
            parts.count != 8 || [parts[4] hasPrefix:@"."] ||
            ![parts[4].pathExtension.lowercaseString isEqual:@"app"] ||
            ![parts[5] isEqual:@"Contents"] || ![parts[6] isEqual:@"MacOS"]) {
            if (errorOut) *errorOut = @"请从用户应用目录打开已安装的应用";
            return nil;
        }
    }
    HostLog(@"launch-path accepted requested=%@ executable=%@", rootPath, guestPath);
    return guestPath;
}

int MacWSLockUserApplication(const char *rootFS, NSString *executable,
                             NSString **errorOut) {
    int root = open(rootFS, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    int library = root < 0 ? -1 : openat(root, "Users/mobile/Applications",
        O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW_ANY);
    if (root >= 0) close(root);
    struct stat st;
    if (library < 0 || fstat(library, &st) ||
        st.st_uid != (geteuid() ?: 501) || flock(library, LOCK_SH | LOCK_NB)) {
        if (library >= 0) close(library);
        if (errorOut) *errorOut = @"无法访问用户应用目录或正在维护应用，请稍后重试";
        return -1;
    }
    NSString *bundle = executable.stringByDeletingLastPathComponent
        .stringByDeletingLastPathComponent.stringByDeletingLastPathComponent;
    if (![bundle hasPrefix:@MACWS_USER_APP_ROOT] ||
        ![ResolveExecutableRootPath(rootFS, bundle.UTF8String, NULL)
            isEqual:executable]) {
        close(library);
        if (errorOut) *errorOut = @"应用入口已变更，请刷新应用列表";
        return -1;
    }
    return library;
}

// The provider may supply NFC while the Ventura file URL returns NFD.
// Only the leaf of an imported document may change spelling. Compare the
// original UTF-8 bytes on disk, without another Foundation normalization.
static BOOL SameHandlerDocument(const char *rootFS, NSString *document, id value) {
    if (![value isKindOfClass:NSString.class]) return NO;
    NSString *reported = value;
    if ([document isEqual:reported]) return YES;
    if (!MacWSIsImportedDocument(document) || !MacWSIsImportedDocument(reported) ||
        ![document.decomposedStringWithCanonicalMapping
            isEqual:reported.decomposedStringWithCanonicalMapping]) return NO;
    if (![document.stringByDeletingLastPathComponent
            isEqual:reported.stringByDeletingLastPathComponent]) return NO;

    int root = open(rootFS, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (root < 0) return NO;
    struct stat first, second;
    const char *a = document.UTF8String, *b = reported.UTF8String;
    BOOL same = a && b &&
        !fstatat(root, a + 1, &first, AT_SYMLINK_NOFOLLOW_ANY) &&
        !fstatat(root, b + 1, &second, AT_SYMLINK_NOFOLLOW_ANY) &&
        S_ISREG(first.st_mode) && S_ISREG(second.st_mode) &&
        first.st_dev == second.st_dev && first.st_ino == second.st_ino;
    close(root);
    return same;
}

NSString *MacWSReadDocumentHandler(const char *rootFS, NSString *file,
                                    NSString *document) {
    int fd = open(file.fileSystemRepresentation, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0) return nil;
    struct stat st;
    NSData *data = nil;
    if (!fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_uid == (geteuid() ?: 501) &&
        st.st_size > 0 && st.st_size <= 64 * 1024) {
        NSFileHandle *handle = [[NSFileHandle alloc] initWithFileDescriptor:fd closeOnDealloc:NO];
        data = [handle readDataUpToLength:st.st_size error:NULL];
    }
    close(fd);
    if (!data || data.length != (NSUInteger)st.st_size) return nil;
    id result = [NSPropertyListSerialization propertyListWithData:data
        options:NSPropertyListImmutable format:NULL error:NULL];
    if (![result isKindOfClass:NSDictionary.class] ||
        !SameHandlerDocument(rootFS, document, result[@"document_path"])) return nil;
    NSString *app = result[@"application_path"];
    if (![app isKindOfClass:NSString.class] || !app.isAbsolutePath ||
        ![app.pathExtension.lowercaseString isEqual:@"app"] ||
        [app.lastPathComponent hasPrefix:@"."] ||
        [app rangeOfString:@"\0"].location != NSNotFound) return nil;
    // Ventura's system Safari entry is a link into the mounted Cryptex.
    // Admit only its known aliases and require the exact canonical bundle.
    NSString *cryptex = @MACWS_SAFARI_APP_PATH;
    BOOL safari = [app isEqual:cryptex] || [app isEqual:@"/System/Cryptexes/App/System/Applications/Safari.app"] ||
        [app isEqual:@"/System/Applications/Safari.app"] || [app isEqual:@"/Applications/Safari.app"];
    if (!safari && ![app isEqual:@"/System/Library/CoreServices/Finder.app"] &&
        ![MacWSAppLibraryDirectories() containsObject:
            [app.stringByDeletingLastPathComponent substringFromIndex:1]]) return nil;
    // Keep the handler's original spelling until the independent file check.
    const char *requested = [app hasPrefix:@MACWS_USER_APP_ROOT]
        ? app.UTF8String : app.fileSystemRepresentation;
    NSString *target = ResolveExecutableRootPath(rootFS, requested, NULL);
    NSString *bundle = target.stringByDeletingLastPathComponent
        .stringByDeletingLastPathComponent.stringByDeletingLastPathComponent;
    if (safari && [bundle isEqual:cryptex]) return bundle;
    return ([app isEqual:bundle] || MacWSSameUserSpelling(app, bundle)) ? bundle : nil;
}
