// Keep a single dlsym interposition. Forward the caller's handle once, then
// let compatibility adapters match the actual resolved implementation.
#include "interpose.h"
#include <dlfcn.h>
#include <errno.h>
#include <string.h>

extern void *MacWSDiagnosticRandomSymbol(const char *, void *, void *);
extern void *MacWSResolveAudioQueueSymbol(const char *, void *);

static void *MacWSLookupSymbol(void *handle, const char *symbol) {
    void *result = dlsym(handle, symbol);
    int savedError = errno;
    if (result && symbol && !strncmp(symbol, "AudioQueue", 10))
        result = MacWSResolveAudioQueueSymbol(symbol, result);
    else if (symbol && !strcmp(symbol, "getentropy"))
        result = MacWSDiagnosticRandomSymbol(symbol, result, __builtin_return_address(0));
    errno = savedError;
    return result;
}

DYLD_INTERPOSE(MacWSLookupSymbol, dlsym)
