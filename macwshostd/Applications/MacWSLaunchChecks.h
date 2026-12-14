#pragma once
#include <dispatch/dispatch.h>

// One launch, no cached results. A speculative catalog read does not
// register anything. Join it before any repair and discard the observation
// if runtime reconciliation could have changed the catalog's inputs.
typedef struct {
    int runtime;
    int catalog;
} MacWSLaunchChecks;

static inline MacWSLaunchChecks MacWSCheckLaunchPrerequisites(
        int (^verifyRuntime)(void), int (^readCatalog)(void)) {
    dispatch_group_t group = dispatch_group_create();
    __block int catalog = -1;
    dispatch_group_async(group, dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        catalog = readCatalog();
    });
    int runtime = verifyRuntime();
    dispatch_group_wait(group, DISPATCH_TIME_FOREVER);
    return (MacWSLaunchChecks){runtime, catalog};
}
