#pragma once

#include "macws_application_identity.h"
#include "macws_control_protocol.h"
#include <xpc/xpc.h>

// Also built against the iOS SDK for the injected macOS client.
extern xpc_connection_t MacWSIntelXPCConnectionCreate(
    const char *, dispatch_queue_t, uint64_t) __asm("_xpc_connection_create_mach_service");

// Use the same typed request as the app library. No argv, environment,
// nested bundle, shell text or caller-supplied executable crosses this IPC.
// Zero means this is not an Intel request. A negative result is final.
static inline pid_t MacWSOpenIntelUserBundle(NSURL *url) {
    NSString *path = url.path;
    if (!url.isFileURL || url.host.length || url.baseURL || url.user ||
        url.password || url.port || url.query || url.fragment ||
        ![path hasPrefix:@MACWS_USER_APP_ROOT] ||
        ![path isEqual:[@MACWS_USER_APP_ROOT stringByAppendingString:path.lastPathComponent]] ||
        [path.lastPathComponent hasPrefix:@"."] ||
        ![path.pathExtension.lowercaseString isEqual:@"app"]) return 0;
    NSURL *physical = MacWSPhysicalAppURL(url, YES);
    if (!MacWSMatchesAppDirectory(path, physical.path)) return 0;
    MacWSApplicationTarget target = {};
    if (MacWSReadApplicationTarget(physical, &target) || target.original.st_uid != 501)
        return 0;
    MacWSIntelMode mode = macws_intel_image(target.binary.fileSystemRepresentation);
    if (mode != MacWSIntelNativeAPI && mode != MacWSIntelOpenGL) return 0;
    if (!macws_intel_runtime_available("", mode == MacWSIntelOpenGL)) return -1;
    xpc_connection_t connection = MacWSIntelXPCConnectionCreate(
        MACWS_CONTROL_SERVICE, dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), 0);
    if (!connection) return -1;
    xpc_connection_set_event_handler(connection, ^(xpc_object_t event) { (void)event; });
    xpc_connection_resume(connection);
    xpc_object_t request = xpc_dictionary_create(NULL, NULL, 0);
    xpc_dictionary_set_string(request, MACWS_CONTROL_KEY_OP, MACWS_CONTROL_OP_LAUNCH_PATH);
    xpc_dictionary_set_string(request, MACWS_CONTROL_KEY_APP_PATH, physical.fileSystemRepresentation);
    xpc_object_t reply = xpc_connection_send_message_with_reply_sync(connection, request);
    int64_t pid = reply && xpc_get_type(reply) == XPC_TYPE_DICTIONARY &&
        xpc_dictionary_get_bool(reply, "ok") ?
        xpc_dictionary_get_int64(reply, "launched_app_pid") : -1;
    xpc_connection_cancel(connection);
#if !OS_OBJECT_USE_OBJC || !__has_feature(objc_arc)
    if (reply) xpc_release(reply);
    xpc_release(request);
    xpc_release(connection);
#endif
    if (pid <= 1 || pid > INT_MAX || !MacWSApplicationFileUnchanged(&target)) return -1;
    MacWSProcessGeneration owner = MacWSReadProcessGeneration((pid_t)pid);
    return owner.uid == 501 && MacWSRunningImageMatches(&target, owner) ? (pid_t)pid : -1;
}
