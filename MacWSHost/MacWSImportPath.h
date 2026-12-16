#pragma once
#import "../include/macws_import_path.h"

// The provider and the Open With sheet must agree on the exact guest path.
// Keep the rootfs prefix out of requests sent to the macOS workspace.
static NSString *const MacWSRootFSHostPrefix = @"/var/mnt/rootfs";

static inline NSString *MacWSNewImportBatch(void) {
    return [[MacWSRootFSHostPrefix stringByAppendingString:MacWSImportsGuestRoot]
        stringByAppendingPathComponent:NSUUID.UUID.UUIDString];
}
