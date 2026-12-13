#ifndef MACWS_GAME_BUTTONS_H
#define MACWS_GAME_BUTTONS_H

#include "macws_host_protocol.h"

// Real state from independent pointer and finger owners. Releasing either
// owner must not release a button still physically held by the other.
typedef struct {
    uint32_t pointer;
    uint32_t finger;
} MacWSGameButtonLedger;

static inline uint32_t MacWSGameButtons(const MacWSGameButtonLedger *state) {
    return state->pointer | state->finger;
}

static inline uint32_t MacWSGameButtonsUpdate(MacWSGameButtonLedger *state,
                                             MacWSInputSource source,
                                             uint32_t buttons) {
    if (source == MacWSInputSourceIndirectPointer) state->pointer = buttons & 3u;
    else if (source == MacWSInputSourceFinger) state->finger = buttons & 1u;
    return MacWSGameButtons(state);
}

// UIKit's terminal touch phase, rather than a buttonMask snapshot on that
// event, releases the button owned by the contact. This also preserves the
// other button when simultaneous pointer contacts end separately.
typedef struct {
    uint64_t primaryContact;
    uint64_t secondaryContact;
    uint32_t buttons;
} MacWSGamePointerContacts;

static inline uint32_t MacWSGamePointerBegin(MacWSGamePointerContacts *state,
                                            uint64_t contact, uint32_t mask) {
    if (!contact) return state->buttons;
    mask &= 3u;
    if (!mask) mask = 1u; // indirect pointer contact without secondary is primary
    uint32_t added = mask & ~state->buttons;
    if (added & 1u) {
        state->primaryContact = contact;
        state->buttons |= 1u;
    } else if (added & 2u) {
        state->secondaryContact = contact;
        state->buttons |= 2u;
    }
    return state->buttons;
}

static inline uint32_t MacWSGamePointerEnd(MacWSGamePointerContacts *state,
                                          uint64_t contact) {
    if (!contact) return state->buttons;
    if (state->primaryContact == contact) {
        state->primaryContact = 0;
        state->buttons &= ~1u;
    }
    if (state->secondaryContact == contact) {
        state->secondaryContact = 0;
        state->buttons &= ~2u;
    }
    return state->buttons;
}

static inline int MacWSGameButtonRecordValid(const MacWSInputRecord *record) {
    return record && record->kind == MacWSInputKindGameButtons &&
        MacWSInputVersionSupportsKind(record->version, record->kind) &&
        record->targetPID > 1 &&
        MacWSInputWindowIDForScene(record->sceneID) != 0 &&
        (record->source == MacWSInputSourceIndirectPointer ||
         record->source == MacWSInputSourceFinger) &&
        record->flags == 0 && (record->buttons & ~3u) == 0 &&
        record->frameWidth > 0 && record->frameHeight > 0 &&
        record->frameWidth <= 16384 && record->frameHeight <= 16384 &&
        record->x >= 0 && record->x < record->frameWidth &&
        record->y >= 0 && record->y < record->frameHeight;
}
#endif
