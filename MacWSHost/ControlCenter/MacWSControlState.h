#pragma once
#import <Foundation/Foundation.h>

// Read one daemon reply. The Scene and the panel consume the same snapshot.
// A shortcut may start a stopped workspace. It still needs an available app,
// a prepared root, and a live control service that can accept work.
typedef struct {
    BOOL connected, busy, rootReady, running, retry;
} MacWSControlState;

static inline MacWSControlState MacWSControlStateFromReply(NSDictionary *reply) {
    return (MacWSControlState){
        .connected = ![reply[@"connection_error"] boolValue],
        .busy = [reply[@"busy"] boolValue],
        .rootReady = [reply[@"rootfs_ready"] boolValue],
        .running = [reply[@"windowserver_running"] boolValue],
        .retry = [reply[@"startup_retry_available"] boolValue],
    };
}

static inline BOOL MacWSCanLaunchApp(MacWSControlState state) {
    return state.connected && !state.busy && state.rootReady;
}

static inline BOOL MacWSShowPrimaryAction(MacWSControlState state, BOOL systemPage) {
    return !state.running || state.busy || systemPage;
}
