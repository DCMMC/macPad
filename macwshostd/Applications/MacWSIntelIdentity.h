#pragma once
#import "MacWSProcessIdentity.h"
#import "MacWSProcessGeneration.h"
#include "../../include/macws_intel_identity.h"

// Only user-facing launch, reuse and teardown may ask for a guest identity.
// Control peers, service allowlists and signing always use the kernel path.
static inline NSString *MacWSApplicationPathForPID(pid_t pid) {
    NSString *path = RootExecutablePathForPID(pid);
    if (![path isEqualToString:@MACWS_INTEL_UMBRELLA]) return path;
    MacWSProcessGeneration owner = MacWSReadProcessGeneration(pid);
    if (owner.uid != 501) return nil;
    NSString *guest = MacWSIntelGuestArgumentForPID(pid);
    if (!guest) return nil;
    NSString *image = [@"/var/mnt/rootfs" stringByAppendingString:guest];
    MacWSIntelMode mode = macws_intel_image(image.fileSystemRepresentation);
    if ((mode != MacWSIntelNativeAPI && mode != MacWSIntelOpenGL) ||
        ![RootExecutablePathForPID(pid) isEqualToString:path] ||
        !MacWSSameProcess(owner, MacWSReadProcessGeneration(pid))) return nil;
    return guest;
}
