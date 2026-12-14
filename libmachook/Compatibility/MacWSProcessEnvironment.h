#ifndef MACWS_PROCESS_ENVIRONMENT_H
#define MACWS_PROCESS_ENVIRONMENT_H

#include <stdbool.h>
#include <stdlib.h>
#include <string.h>

// Read at the point of use. Constructors run in different orders and some
// install services before checking the shell marker. Do not cache a role or
// turn mere presence of a launch variable into an opt-in.
static inline bool MacWSProcessMarkerIsOne(const char *value) {
    return value && strcmp(value, "1") == 0;
}

static inline bool MacWSIsUtilityProcess(void) {
    return MacWSProcessMarkerIsOne(getenv("MACWS_UTILITY_PROCESS"));
}

static inline bool MacWSIsResolvingShellEnvironment(void) {
    return MacWSProcessMarkerIsOne(getenv("VSCODE_RESOLVING_ENVIRONMENT"));
}

static inline bool MacWSIsHostedAppExtension(void) {
    return MacWSProcessMarkerIsOne(getenv("MACWS_APP_EXTENSION"));
}

#endif
