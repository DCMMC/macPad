#pragma once
#include "macws_host_protocol.h"
#include <stdbool.h>
#include <math.h>

// A direct touch borrows the shared pointer for the atomic button pair.
// A trackpad, Pencil, held button or exact AppKit target owns its position.
// Legacy senders have no direct-touch bit and retain their old semantics.
static inline bool MacWSTapBorrowsCursor(const MacWSInputRecord *record) {
    return record->kind == MacWSInputKindTap &&
        record->source == MacWSInputSourceFinger && record->targetPID > 1 &&
        !MacWSInputWindowIDForScene(record->sceneID) &&
        record->flags == (MacWSInputFlagDirectTouchTap | MacWSInputFlagGlobalSystemSurface);
}

// Keep the actual pre-contact position. Never manufacture a screen edge,
// infer the Dock from a fixed rectangle, or replay a button as a move.
static inline bool MacWSReturnCursorRecord(
        const MacWSInputRecord *tap, int hitPID, int previousPID,
        double x, double y, MacWSInputRecord *motion) {
    if (!MacWSTapBorrowsCursor(tap) || hitPID != tap->targetPID ||
        previousPID <= 1 || previousPID == hitPID ||
        !isfinite(x) || !isfinite(y) || x < 0 || y < 0 ||
        x >= 1 || y >= 1) return false;
    float px = (float)(x * tap->frameWidth), py = (float)(y * tap->frameHeight);
    if (px >= tap->frameWidth || py >= tap->frameHeight) return false;
    *motion = (MacWSInputRecord){
        .magic = MACWS_INPUT_MAGIC, .version = MacWSInputWireVersionForKind(MacWSInputKindHover),
        .sceneID = tap->sceneID, .kind = MacWSInputKindHover, .timestamp = tap->timestamp,
        .targetPID = tap->targetPID, .flags = MacWSInputFlagGlobalSystemSurface,
        .source = MacWSInputSourceFinger, .frameWidth = tap->frameWidth,
        .frameHeight = tap->frameHeight, .x = px, .y = py,
    };
    return true;
}
