#pragma once
#include "macws_stream_protocol.h"
#include "macws_catalyst_drawable_protocol.h"

// A game may submit a 1x canvas into a 2x AppKit window. Only the current
// full content rectangle is eligible, with no arbitrary scaling tolerance.
static inline bool MacWSCanvasContentMatches(
        MacWSStreamWindowDescriptor window, MacWSCatalystDrawableRecord frame,
        int32_t pid, uint32_t windowID, uint32_t width, uint32_t height) {
    const uint32_t required = MacWSStreamWindowFocused |
        MacWSStreamWindowFullscreenCanvas | MacWSStreamWindowOnScreen;
    if (pid <= 1 || !windowID || window.ownerPID != pid ||
        window.windowID != windowID ||
        (window.flags & required) != required ||
        (window.flags & MacWSStreamWindowTransient) ||
        frame.ownerPID != pid || frame.producerPID != pid || !frame.sequence ||
        !frame.width || !frame.height || width != window.pixelWidth ||
        height != window.pixelHeight) return false;
    if (frame.width == window.pixelWidth && frame.height == window.pixelHeight)
        return true;
    return window.backingScale == 2 && window.logicalWidth == frame.width &&
        window.logicalHeight == frame.height &&
        (uint64_t)frame.width * 2 == window.pixelWidth &&
        (uint64_t)frame.height * 2 == window.pixelHeight;
}

static inline bool MacWSWindowCanvasMatches(
        MacWSStreamWindowDescriptor window, MacWSStreamFrameDescriptor base,
        MacWSCatalystDrawableRecord frame, int32_t pid, uint32_t windowID) {
    return base.windowID == windowID &&
        !(base.flags & MacWSStreamFrameFinalComposite) &&
        MacWSCanvasContentMatches(window, frame, pid, windowID,
                                  base.contentWidth, base.contentHeight);
}
