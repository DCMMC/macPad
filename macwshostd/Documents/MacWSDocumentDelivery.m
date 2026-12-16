#import "MacWSDocumentDelivery.h"
#import "../MacWSHostLog.h"
#import "../Applications/MacWSProcessGeneration.h"
#import "../../include/macws_app_bundle.h"
#import "../../include/macws_import_path.h"
#include "../../include/macws_control_protocol.h"

#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static NSArray<NSString *> *ValidatedDocumentPaths(
        xpc_object_t request, const char *rootFS, BOOL *userImport, NSString **message) {
    xpc_object_t values = xpc_dictionary_get_value(
        request, MACWS_CONTROL_KEY_DOCUMENT_PATHS);
    if (!values || xpc_get_type(values) != XPC_TYPE_ARRAY) {
        if (message) *message = @"缺少文稿路径列表";
        return nil;
    }
    size_t count = xpc_array_get_count(values);
    if (count == 0 || count > 128) {
        if (message) *message = @"文稿数量必须在 1 到 128 之间";
        return nil;
    }
    char resolvedRoot[PATH_MAX] = {0};
    if (!realpath(rootFS, resolvedRoot)) {
        if (message) *message = @"无法解析 macOS 根目录";
        return nil;
    }
    size_t rootLength = strlen(resolvedRoot);
    NSMutableArray<NSString *> *paths = [NSMutableArray arrayWithCapacity:count];
    for (size_t index = 0; index < count; index++) {
        xpc_object_t value = xpc_array_get_value(values, index);
        const char *requested = value && xpc_get_type(value) == XPC_TYPE_STRING
            ? xpc_string_get_string_ptr(value) : NULL;
        if (!requested || requested[0] != '/' ||
            strlen(requested) >= PATH_MAX) {
            if (message) *message = @"文稿路径不是有效的 macOS 绝对路径";
            return nil;
        }
        NSString *rootPath = [@(requested) stringByStandardizingPath];
        NSString *hostPath = [@(rootFS) stringByAppendingString:rootPath];
        char resolved[PATH_MAX] = {0};
        struct stat status = {0};
        if (!realpath(hostPath.fileSystemRepresentation, resolved) ||
            strncmp(resolved, resolvedRoot, rootLength) != 0 ||
            resolved[rootLength] != '/' || stat(resolved, &status) != 0 ||
            !S_ISREG(status.st_mode)) {
            HostLog(@"open-documents reject index=%zu requested=%s "
                    "resolved=%s errno=%d (%s)", index, requested,
                    resolved[0] ? resolved : "(none)", errno,
                    strerror(errno));
            if (message) *message = @"文稿不在受控 macOS 根目录内，或不是普通文件";
            return nil;
        }
        // A single Open In copy can be opened in its owner's login.
        // The caller cannot select a UID. Ignore aliases and path rewrites.
        if (count == 1 && status.st_uid == 501 && [rootPath isEqual:@(requested)] &&
            MacWSIsImportedDocument(rootPath) &&
            [[@(resolved + rootLength) decomposedStringWithCanonicalMapping]
                isEqual:rootPath.decomposedStringWithCanonicalMapping])
            *userImport = YES;
        [paths addObject:rootPath];
    }
    return paths;
}

static BOOL WriteAllBytes(int descriptor, const void *bytes, size_t length) {
    const uint8_t *cursor = bytes;
    while (length != 0) {
        ssize_t count = write(descriptor, cursor, length);
        if (count < 0 && errno == EINTR) continue;
        if (count <= 0) return NO;
        cursor += (size_t)count;
        length -= (size_t)count;
    }
    return YES;
}

typedef struct {
    char sidecar[PATH_MAX];
    char ack[PATH_MAX];
} DocumentFiles;

static BOOL OpenDocumentHostPaths(const char *rootFS, pid_t targetPID, uint64_t nonce,
                                  DocumentFiles *files) {
    int sidecar = snprintf(files->sidecar, sizeof(files->sidecar), "%s%s.%d.%016llx.plist", rootFS,
             MACWS_OPEN_DOCUMENT_SIDECAR_PREFIX, targetPID,
             (unsigned long long)nonce);
    int ack = snprintf(files->ack, sizeof(files->ack), "%s%s_ack.%d.%016llx.bin", rootFS,
             MACWS_OPEN_DOCUMENT_SIDECAR_PREFIX, targetPID,
             (unsigned long long)nonce);
    return sidecar > 0 && (size_t)sidecar < sizeof(files->sidecar) &&
        ack > 0 && (size_t)ack < sizeof(files->ack);
}

static BOOL PublishOpenDocumentSidecar(pid_t targetPID, uid_t owner, uint64_t nonce,
                                       NSArray<NSString *> *paths,
                                       const DocumentFiles *files,
                                       NSString **message) {
    NSDictionary *payload = @{
        @"version": @1,
        @"nonce": @(nonce),
        @"target_pid": @(targetPID),
        @"paths": paths,
    };
    NSError *serializationError = nil;
    NSData *data = [NSPropertyListSerialization
        dataWithPropertyList:payload
                      format:NSPropertyListBinaryFormat_v1_0
                     options:0
                       error:&serializationError];
    if (!data) {
        if (message) *message = [NSString stringWithFormat:
            @"无法构造文稿投递数据：%@",
            serializationError.localizedDescription ?: @"未知错误"];
        return NO;
    }
    char temporary[PATH_MAX] = {0};
    int pathLength = snprintf(temporary, sizeof(temporary), "%s.new.%d",
                              files->sidecar, getpid());
    if (pathLength <= 0 || (size_t)pathLength >= sizeof(temporary)) {
        if (message) *message = @"文稿投递路径过长";
        return NO;
    }
    (void)unlink(temporary);
    (void)unlink(files->sidecar);
    (void)unlink(files->ack);
    int descriptor = open(temporary,
        O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (descriptor < 0) {
        if (message) *message = [NSString stringWithFormat:
            @"无法创建文稿投递数据（errno=%d）", errno];
        return NO;
    }
    // AppInputBridge accepts only a private file owned by its effective UID.
    // Transfer this one descriptor to the verified target before publication.
    BOOL written = WriteAllBytes(descriptor, data.bytes, data.length) &&
        (owner == geteuid() || fchown(descriptor, owner, (gid_t)-1) == 0) &&
        fsync(descriptor) == 0;
    int savedError = written ? 0 : (errno ?: EIO);
    if (close(descriptor) != 0 && written) {
        written = NO;
        savedError = errno;
    }
    if (written && rename(temporary, files->sidecar) != 0) {
        written = NO;
        savedError = errno;
    }
    if (!written) {
        (void)unlink(temporary);
        if (message) *message = [NSString stringWithFormat:
            @"无法发布文稿投递数据（errno=%d）", savedError];
    }
    return written;
}

typedef NS_ENUM(NSInteger, DocumentReply) {
    DocumentReplyTimeout,
    DocumentReplyInvalid,
    DocumentReplyOwnerChanged,
    DocumentReplyDeclined,
    DocumentReplyAccepted,
};

static DocumentReply WaitForOpenDocumentAck(pid_t targetPID, uid_t owner, uint64_t nonce,
                                            uint32_t expectedCount, const DocumentFiles *files,
                                            NSTimeInterval deadline) {
    NSProcessInfo *clock = NSProcessInfo.processInfo;
    DocumentReply result = DocumentReplyTimeout;
    // A reply can be published while the final poll sleeps. Always look
    // once on wake before expiring and removing the transaction files.
    for (;;) {
        int descriptor = open(files->ack, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
        if (descriptor >= 0) {
            MacWSOpenDocumentAck ack = {0};
            struct stat status = {0};
            ssize_t count;
            do {
                count = read(descriptor, &ack, sizeof(ack));
            } while (count < 0 && errno == EINTR);
            BOOL complete = fstat(descriptor, &status) == 0 &&
                count == (ssize_t)sizeof(ack) &&
                status.st_size == (off_t)sizeof(ack) &&
                S_ISREG(status.st_mode) && status.st_nlink == 1 &&
                status.st_uid == owner && (status.st_mode & 077) == 0;
            close(descriptor);
            // The receiver atomically publishes one terminal reply. Validate
            // its full identity before interpreting either possible count.
            result = DocumentReplyInvalid;
            if (complete && ack.magic == MACWS_OPEN_DOCUMENT_ACK_MAGIC &&
                ack.version == MACWS_OPEN_DOCUMENT_ACK_VERSION &&
                ack.size == sizeof(ack) && ack.nonce == nonce &&
                ack.targetPID == targetPID) {
                if (ack.acceptedCount == 0) result = DocumentReplyDeclined;
                else if (ack.acceptedCount == expectedCount) result = DocumentReplyAccepted;
            }
            break;
        }
        int error = errno;
        if (error != ENOENT && error != EINTR) {
            result = DocumentReplyInvalid;
            break;
        }
        NSTimeInterval remaining = deadline - clock.systemUptime;
        if (remaining <= 0) break;
        if (error == EINTR) continue;
        if (kill(targetPID, 0) != 0 && errno == ESRCH) {
            result = DocumentReplyOwnerChanged;
            break;
        }
        usleep((useconds_t)MIN(20000.0, remaining * 1e6));
    }
    (void)unlink(files->ack);
    (void)unlink(files->sidecar);
    return result;
}

typedef struct {
    MacWSProcessGeneration process;
    dev_t device;
    ino_t inode;
} DocumentEndpoint;

static BOOL DocumentEndpointOwner(const MacWSDocumentServices *services,
                                  pid_t pid, NSString *rootPath, DocumentEndpoint *owner) {
    if (pid <= 1 || services->owner(rootPath) != pid) return NO;
    MacWSProcessGeneration process = MacWSReadProcessGeneration(pid);
    if (process.pid != pid) return NO;
    uid_t uid = process.uid;
    if ((uid != 0 && uid != 501) ||
        (uid != 501 && [rootPath hasPrefix:@MACWS_USER_APP_ROOT])) return NO;
    char path[PATH_MAX];
    int length = snprintf(path, sizeof(path), "%s/private/tmp/macws_app_input.%d.sock",
                          services->rootFS, pid);
    if (length <= 0 || (size_t)length >= sizeof(path)) return NO;
    struct stat st = {0};
    if (lstat(path, &st) != 0 || !S_ISSOCK(st.st_mode) ||
        !MacWSPublishedByProcess(process, &st))
        return NO;
    *owner = (DocumentEndpoint){process, st.st_dev, st.st_ino};
    return YES;
}

static BOOL SameDocumentEndpoint(const MacWSDocumentServices *services, NSString *rootPath,
                                 DocumentEndpoint owner) {
    DocumentEndpoint current;
    return DocumentEndpointOwner(services, owner.process.pid, rootPath, &current) &&
        MacWSSameProcess(owner.process, current.process) &&
        owner.device == current.device && owner.inode == current.inode;
}

BOOL MacWSDeliverDocuments(xpc_object_t request, const MacWSDocumentServices *services,
                           pid_t *targetPIDOut, NSString **message) {
    if (targetPIDOut) *targetPIDOut = 0;
    BOOL userImport = NO;
    NSArray<NSString *> *paths = ValidatedDocumentPaths(request, services->rootFS,
                                                       &userImport, message);
    if (!paths) return NO;
    const char *applicationPath = xpc_dictionary_get_string(
        request, MACWS_CONTROL_KEY_APP_PATH);
    // The C path returned by fileSystemRepresentation is also used after
    // the launch and ACK callbacks. Retain its owner for the transaction.
    __attribute__((objc_precise_lifetime)) NSString *resolvedApplication = nil;
    if (!applicationPath || !*applicationPath) {
        // Open-In submits one imported document per transaction. Finder's
        // existing explicit-app, multi-document transaction is unchanged.
        if (paths.count != 1 || !MacWSIsImportedDocument(paths.firstObject)) {
            if (message) *message = @"自动打开方式仅接受一个已导入的文稿";
            return NO;
        }
        resolvedApplication = services->defaultHandler(
            paths.firstObject, message);
        if (!resolvedApplication) return NO;
        applicationPath = resolvedApplication.fileSystemRepresentation;
    }
    NSString *rootPath = nil;
    if (!services->launch(applicationPath, userImport, &rootPath, message)) return NO;
    pid_t targetPID = services->owner(rootPath);
    DocumentEndpoint owner;
    if (!services->waitForEndpoint(targetPID, 2.0) ||
        !DocumentEndpointOwner(services, targetPID, rootPath, &owner)) {
        if (message) *message = @"目标应用没有可用的 AppKit 文稿端点";
        return NO;
    }
    uint64_t nonce = 0;
    do {
        nonce = ((uint64_t)arc4random() << 32) | arc4random();
    } while (nonce == 0);
    DocumentFiles files;
    if (!OpenDocumentHostPaths(services->rootFS, targetPID, nonce, &files)) {
        if (message) *message = @"文稿投递路径过长";
        return NO;
    }
    if (!PublishOpenDocumentSidecar(targetPID, owner.process.uid, nonce, paths, &files, message))
        return NO;
    static _Atomic uint32_t sequence = 0;
    MacWSInputRecord record = {
        .magic = MACWS_INPUT_MAGIC,
        .version = MACWS_INPUT_VERSION,
        .kind = MacWSInputKindOpenDocuments,
        .sceneID = nonce,
        .x = 0.0f,
        .y = 0.0f,
        .frameWidth = 1,
        .frameHeight = 1,
        .targetPID = targetPID,
        .source = MacWSInputSourceUnknown,
        .sampleSequence = atomic_fetch_add(&sequence, 1) + 1,
    };
    if (!SameDocumentEndpoint(services, rootPath, owner)) {
        (void)unlink(files.sidecar);
        if (message) *message = @"文稿投递前目标应用的身份已变化";
        return NO;
    }
    record.timestamp = NSProcessInfo.processInfo.systemUptime;
    int sendError = 0;
    if (!services->send(targetPID, &record, &sendError)) {
        (void)unlink(files.sidecar);
        if (message) *message = [NSString stringWithFormat:
            @"无法投递 AppKit 文稿事件（errno=%d）", sendError];
        return NO;
    }
    // Reply after the actual AppKit handler or document completion. Runtime witness 1788787445.832..1788787453.912 showed
    // Preview opening the document while the former eight-second deadline
    // expired first; the subsequent window was published at 1788787468.522.
    // Keep the success criterion unchanged and wait for that real handler
    // completion through a cold-launch-sized bounded interval.
    DocumentReply reply = WaitForOpenDocumentAck(
        targetPID, owner.process.uid, nonce, (uint32_t)paths.count, &files,
        record.timestamp + MACWS_DOCUMENT_REPLY_SECONDS);
    if ((reply == DocumentReplyAccepted || reply == DocumentReplyDeclined) &&
        !SameDocumentEndpoint(services, rootPath, owner))
        reply = DocumentReplyOwnerChanged;
    NSString *outcome;
    switch (reply) {
        case DocumentReplyAccepted:
            outcome = @"appkit-accepted";
            break;
        case DocumentReplyDeclined:
            outcome = @"appkit-declined";
            if (message) {
                *message = paths.count == 1 ? @"目标应用拒绝了本次打开请求"
                    : @"目标应用未接受全部文稿，部分文稿可能已打开";
                if (owner.process.uid == 501 && !userImport)
                    *message = [*message stringByAppendingString:
                        @"。应用以普通用户运行，请检查文稿的读取权限。"];
            }
            break;
        case DocumentReplyInvalid:
            outcome = @"ack-invalid";
            if (message) *message = @"应用返回的文稿确认信息无效，请先检查文稿是否已打开";
            break;
        case DocumentReplyOwnerChanged:
            outcome = @"owner-changed";
            if (message) *message = @"文稿投递后目标应用或其接收端点已变化，无法确认打开结果";
            break;
        case DocumentReplyTimeout:
            outcome = @"ack-timeout";
            if (message) *message = @"等待应用确认文稿超时，请先检查文稿是否已打开";
            break;
    }
    HostLog(@"open-documents app=%@ pid=%d nonce=%016llx count=%lu "
            "result=%@", applicationPath ? @(applicationPath) : @"(nil)", targetPID,
            (unsigned long long)nonce, (unsigned long)paths.count, outcome);
    if (reply != DocumentReplyAccepted) return NO;
    if (targetPIDOut) *targetPIDOut = targetPID;
    if (message) *message = [NSString stringWithFormat:
        @"已由目标应用接收 %lu 个文稿", (unsigned long)paths.count];
    if (message && userImport && owner.process.uid == 0)
        *message = [*message stringByAppendingString:
            @"。当前应用以管理员身份运行，保存后其他应用可能无法读取。"];
    return YES;
}
