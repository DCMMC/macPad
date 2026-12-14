#pragma once

#import <Foundation/Foundation.h>
#include <xpc/xpc.h>

// Initialize exactly once before publishing the hostd XPC listener.
// Failure to publish the wait socket is a startup failure.
BOOL MacWSStartSteamIPC(const char *rootFS);

// Called on hostd's XPC path before the GUI queue and busy gate. YES means
// the service owns the request and its reply, including protocol errors.
BOOL MacWSHandleSteamIPC(xpc_object_t request, const char *op);
