#ifndef MACWS_DESKTOP_SERVICES_H
#define MACWS_DESKTOP_SERVICES_H

#include "MacWSProcessEnvironment.h"
#include <stdio.h>

// Both dyld's bootstrap interpose and the shared-cache XPC route publish
// these exact names. Return the original pointer when a rule does not apply
// so each caller can continue with its transport-specific mappings.
static inline const char *MacWSSettingsExtensionEndpoint(
    const char *name, const char *program) {
    if (!name) return name;
    bool isExtension = MacWSIsHostedAppExtension();
    bool isHost = program && !strcmp(program, "System Settings");
    if (!isHost && !isExtension) return name;

    static const char extensionKit[] = ".extensionkit.internal";
    static const char viewBridge[] = ".viewbridge";
    size_t length = strlen(name);
    size_t suffixLength = sizeof(extensionKit) - 1;
    if (length <= suffixLength ||
        strcmp(name + length - suffixLength, extensionKit)) {
        suffixLength = sizeof(viewBridge) - 1;
        if (length <= suffixLength ||
            strcmp(name + length - suffixLength, viewBridge)) return name;
    }

    static const char prefix[] = "com.apple.";
    size_t identifierLength = length - suffixLength;
    if (identifierLength <= sizeof(prefix) - 1 ||
        strncmp(name, prefix, sizeof(prefix) - 1)) return name;
    for (size_t i = 0; i < identifierLength; ++i) {
        char c = name[i];
        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
              (c >= '0' && c <= '9') || c == '.' || c == '-')) return name;
    }

    // Keep separate storage per thread and per interpose translation unit.
    // A nested lookup through the other route must not overwrite our name.
    static __thread char rewritten[512];
    int written = snprintf(rewritten, sizeof(rewritten),
                           "com.macwsguide.settings-extension-carrier.%s", name);
    return written > 0 && (size_t)written < sizeof(rewritten) ? rewritten : name;
}

static inline const char *MacWSSystemStatusService(const char *name) {
    if (!name) return name;
    if (!strcmp(name, "com.apple.systemstatus"))
        return "com.apple.macosbooter.systemstatus";
    if (!strcmp(name, "com.apple.systemstatus.publisher"))
        return "com.apple.macosbooter.systemstatus.publisher";
    if (!strcmp(name, "com.apple.systemstatus.activityattribution"))
        return "com.apple.macosbooter.systemstatus.activityattribution";
    return name;
}

static inline const char *MacWSIconService(const char *name) {
    if (!name) return name;
    if (!strcmp(name, "com.apple.iconservices"))
        return "com.apple.macosbooter.iconservices";
    if (!strcmp(name, "com.apple.iconservices.store"))
        return "com.apple.macosbooter.iconservices.store";
    return name;
}

#endif
