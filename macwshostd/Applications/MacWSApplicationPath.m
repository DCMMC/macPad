#import "MacWSApplicationPath.h"
#import "../MacWSHostLog.h"
#import "../../include/macws_app_bundle.h"

#include <errno.h>
#include <limits.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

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
    if ([rootPath hasPrefix:@MACWS_USER_APP_ROOT] &&
        (![guestPath hasPrefix:@MACWS_USER_APP_ROOT] ||
         ![guestPath isEqualToString:[hostPath substringFromIndex:@(rootFS).length]])) {
        if (errorOut) *errorOut = @"用户应用目录不允许使用链接重定向启动路径";
        return nil;
    }
    HostLog(@"launch-path accepted requested=%s executable=%s",
            requestedPath, resolved + rootLength);
    return guestPath;
}
