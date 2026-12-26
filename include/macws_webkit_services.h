#ifndef MACWS_WEBKIT_SERVICES_H
#define MACWS_WEBKIT_SERVICES_H
#include <string.h>
// Runtime Safari XPC trace selects these exact services. Native macOS bundle
// identifiers must not resolve to an iPadOS WebKit process/version. Preserve
// XPC per-instance activation and the one-shot bootstrap context through the
// same freestanding first-image transition as DockHelper.
typedef struct {
    const char *original;
    const char *privateName;
    const char *proxy;
    const char *target;
} MacWSWebKitService;
static const MacWSWebKitService MacWSWebKitServices[] = {
    {"com.apple.WebKit.WebContent", "com.apple.macosbooter.WebKit.WebContent", "WebContentProxy",
     "/System/Library/Frameworks/WebKit.framework/Versions/A/XPCServices/com.apple.WebKit.WebContent.xpc/Contents/MacOS/com.apple.WebKit.WebContent"},
    {"com.apple.WebKit.Networking", "com.apple.macosbooter.WebKit.Networking", "WebNetworkingProxy",
     "/System/Library/Frameworks/WebKit.framework/Versions/A/XPCServices/com.apple.WebKit.Networking.xpc/Contents/MacOS/com.apple.WebKit.Networking"},
    {"com.apple.WebKit.GPU", "com.apple.macosbooter.WebKit.GPU", "WebGPUProxy",
     "/System/Library/Frameworks/WebKit.framework/Versions/A/XPCServices/com.apple.WebKit.GPU.xpc/Contents/MacOS/com.apple.WebKit.GPU"},
    {"com.apple.Safari.SandboxBroker", "com.apple.macosbooter.Safari.SandboxBroker", "SafariSandboxProxy",
     "/System/Volumes/Preboot/Cryptexes/App/System/Applications/Safari.app/Contents/XPCServices/com.apple.Safari.SandboxBroker.xpc/Contents/MacOS/com.apple.Safari.SandboxBroker"},
};

static inline const char *MacWSWebKitPrivateServiceName(const char *name) {
    if (!name) return name;
    for (unsigned i = 0; i < sizeof(MacWSWebKitServices) / sizeof(MacWSWebKitServices[0]); ++i) {
        if (!strcmp(name, MacWSWebKitServices[i].original) ||
            !strcmp(name, MacWSWebKitServices[i].privateName))
            return MacWSWebKitServices[i].privateName;
    }
    return name;
}

static inline int MacWSWebKitServiceName(const char *name) {
    if (!name) return 0;
    for (unsigned i = 0; i < sizeof(MacWSWebKitServices) / sizeof(MacWSWebKitServices[0]); ++i) {
        if (!strcmp(name, MacWSWebKitServices[i].original) ||
            !strcmp(name, MacWSWebKitServices[i].privateName))
            return 1;
    }
    return 0;
}
#endif
