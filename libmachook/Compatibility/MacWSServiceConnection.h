#ifndef MACWS_SERVICE_CONNECTION_H
#define MACWS_SERVICE_CONNECTION_H

#include <xpc/xpc.h>
#include "MacWSDesktopServices.h"

typedef xpc_connection_t (*MacWSMachConstructor)(
    const char *, dispatch_queue_t, uint64_t);

// Both the early dyld interpose and the shared-cache hook use this boundary.
// The constructor must be the caller's original libxpc function, never a
// second name lookup. A failed construction is final for that request.
xpc_connection_t MacWSCreateServiceConnection(
    const MacWSServiceRoute *route, dispatch_queue_t queue,
    MacWSMachConstructor create);
bool MacWSTakeSingletonActivation(xpc_connection_t connection);

#endif
