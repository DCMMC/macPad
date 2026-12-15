#include "MacWSServiceConnection.h"
#import <objc/runtime.h>
#import <os/lock.h>

// An unconsumed marker belongs to the OS_xpc_connection object. A table of
// raw pointers could outlive a cancelled connection, or evict a live request
// during a burst. Neither the queue nor the client's XPC context is ours.
static char activationKey;
static os_unfair_lock activationLock = OS_UNFAIR_LOCK_INIT;

xpc_connection_t MacWSCreateServiceConnection(
        const MacWSServiceRoute *route, dispatch_queue_t queue,
        MacWSMachConstructor create) {
    xpc_connection_t connection = create(route->listener, queue, 0);
    if (connection && route->singleInstance) {
        // The class is immortal. No retain cycle or additional owner of the
        // connection. The connection has not escaped to its caller yet.
        id object = (__bridge id)connection;
        objc_setAssociatedObject(object, &activationKey, object_getClass(object),
                                 OBJC_ASSOCIATION_ASSIGN);
    }
    return connection;
}

bool MacWSTakeSingletonActivation(xpc_connection_t connection) {
    if (!connection) return false;
    id object = (__bridge id)connection;
    if (!objc_getAssociatedObject(object, &activationKey)) return false;
    os_unfair_lock_lock(&activationLock);
    bool found = objc_getAssociatedObject(object, &activationKey) != nil;
    if (found)
        objc_setAssociatedObject(object, &activationKey, nil, OBJC_ASSOCIATION_ASSIGN);
    os_unfair_lock_unlock(&activationLock);
    return found;
}
