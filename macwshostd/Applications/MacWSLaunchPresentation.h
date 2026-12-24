#pragma once

#include "MacWSProcessGeneration.h"
#include "../../include/macws_stream_protocol.h"
#include <unistd.h>

// One AppKit publication can contain a document, its sheet and a panel.
// An auxiliary window can keep the owner alive without being a Scene target.
typedef struct {
    uint64_t generation;
    bool scene;
    bool workspacePanel;
    bool preserveOwner;
} MacWSLaunchPresentation;

// The descriptor pins a single publication even if AppKit replaces the file.
// Generation-only readers never need the entries. A reopen looks only at
// newer publications, including when the previous snapshot had no windows.
static inline MacWSLaunchPresentation MacWSInspectLaunchPresentation(
        int fd, pid_t pid, uint32_t requiredFlags, uint64_t after) {
    MacWSLaunchPresentation result = {0};
    MacWSWindowMetricsHeader header;
    struct stat file;
    if (fstat(fd, &file) || !S_ISREG(file.st_mode) ||
        file.st_size < (off_t)sizeof(header) ||
        read(fd, &header, sizeof(header)) != (ssize_t)sizeof(header) ||
        !MacWSWindowMetricsAreValid(&header, (size_t)file.st_size) ||
        !MacWSPublishedByProcess(MacWSReadProcessGeneration(pid), &file)) return result;
    result.generation = header.generation;
    if (!requiredFlags || header.generation <= after) return result;

    // V2 and V3 share the window number and flags. Read the bounded entry
    // array once, including entries after a panel that may own a Scene.
    uint8_t entries[MACWS_STREAM_MAX_WINDOWS * sizeof(MacWSWindowMetricsEntry)];
    size_t bytes = (size_t)file.st_size - sizeof(header);
    if (bytes && read(fd, entries, bytes) != (ssize_t)bytes) {
        // An incomplete generation proves neither readiness nor windowlessness.
        result.preserveOwner = true;
        return result;
    }
    for (uint32_t i = 0; i < header.entryCount; i++) {
        MacWSWindowMetricsEntry entry = {0};
        memcpy(&entry, entries + (size_t)i * header.entrySize, header.entrySize);
        bool panel = (entry.flags & MacWSWindowMetricsWorkspacePanel) != 0;
        // The AppKit fullscreen transition publishes Focused|FullscreenCanvas
        // without Visible (HOI4 window 198, 0xd40). displayd verifies the
        // matching on-screen CGWindow independently. Do not reopen or retire
        // this owner as windowless on a second launch.
        const uint32_t canvas = MacWSStreamWindowFocused | MacWSStreamWindowFullscreenCanvas;
        bool focusedCanvas = (entry.flags & canvas) == canvas;
        if (!panel && !focusedCanvas && !(entry.flags & MacWSStreamWindowVisible)) continue;
        // A zero ID can never be presented, but a visible entry is
        // insufficient evidence for automated windowless recovery.
        result.preserveOwner = true;
        if (!entry.windowID ||
            (entry.flags & (MacWSStreamWindowTransient | MacWSStreamWindowMenuBar)))
            continue;
        if (panel) {
            result.workspacePanel = true;
        } else if ((entry.flags & requiredFlags) == requiredFlags ||
                   (requiredFlags == MacWSStreamWindowVisible && focusedCanvas)) {
            result.scene = true;
            break;
        }
    }
    return result;
}
