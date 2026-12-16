#pragma once

#import <Foundation/Foundation.h>
#include <xpc/xpc.h>
#include "../../include/macws_host_protocol.h"

// All calls are synchronous on hostd's serialized control queue. The launcher
// supplies the canonical executable of this request. Each owner lookup must
// check that executable against the live process, independent of foreground UI.
typedef struct {
    const char *rootFS;
    NSString *(*defaultHandler)(NSString *document, NSString **message);
    BOOL (*launch)(const char *application, BOOL userImport,
                   NSString **executable, NSString **message);
    pid_t (*owner)(NSString *executable);
    BOOL (*waitForEndpoint)(pid_t pid, NSTimeInterval timeout);
    BOOL (*send)(pid_t pid, MacWSInputRecord *record, int *error);
} MacWSDocumentServices;

// Return a PID only after a matching private acknowledgement from AppKit.
// A failed acknowledgement does not authorize replaying a delivered event.
BOOL MacWSDeliverDocuments(xpc_object_t request, const MacWSDocumentServices *services,
                           pid_t *targetPIDOut, NSString **message);
