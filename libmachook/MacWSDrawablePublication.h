#pragma once

#import <Foundation/Foundation.h>
#import <objc/runtime.h>
#include <pthread.h>

// One CAMetalLayer acquisition can visit the AGX subclass, its superclass
// and a later -present on a different thread. The drawable and its underlying
// IOSurface can both be recycled. Rearm on acquisition, never on completion.
// Keep the state on the drawable so it cannot retain a retired pool.
static char MacWSDrawablePublicationKey;
static pthread_mutex_t MacWSDrawablePublicationLock = PTHREAD_MUTEX_INITIALIZER;

static inline void MacWSBeginDrawableAcquisition(id drawable) {
    if (!drawable) return;
    pthread_mutex_lock(&MacWSDrawablePublicationLock);
    objc_setAssociatedObject(drawable, &MacWSDrawablePublicationKey, @NO,
                             OBJC_ASSOCIATION_RETAIN_NONATOMIC);
    pthread_mutex_unlock(&MacWSDrawablePublicationLock);
}

static inline BOOL MacWSClaimDrawablePublication(id drawable) {
    if (!drawable) return NO;
    pthread_mutex_lock(&MacWSDrawablePublicationLock);
    NSNumber *claimed = objc_getAssociatedObject(
        drawable, &MacWSDrawablePublicationKey);
    BOOL publish = !claimed.boolValue;
    // A drawable from an unobserved provider has no known reuse boundary.
    // Preserve its existing presentation route without caching a stale claim.
    if (claimed && publish) {
        objc_setAssociatedObject(drawable, &MacWSDrawablePublicationKey, @YES,
                                 OBJC_ASSOCIATION_RETAIN_NONATOMIC);
    }
    pthread_mutex_unlock(&MacWSDrawablePublicationLock);
    return publish;
}
