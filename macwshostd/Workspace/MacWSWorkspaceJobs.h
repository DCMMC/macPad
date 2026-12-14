#pragma once

#import <Foundation/Foundation.h>

#define MACWS_WS_JOB "UIKitApplication:com.macwsguide.windowserver"
#define MACWS_INPUT_JOB "UIKitApplication:com.macwsguide.input"
#define MACWS_DISPLAY_JOB "UIKitApplication:com.macwsguide.display"
#define MACWS_DOCK_JOB "com.macwsguide.dock"

typedef struct {
    pid_t server, input, display, dock, pointer, watchdog;
} MacWSWorkspaceJobs;

// A failed command, truncated result, or ambiguous job identity must never
// authorize a new desktop generation. No cached PIDs are returned here.
BOOL MacWSReadWorkspaceJobs(const char *launchctl, MacWSWorkspaceJobs *jobs);
BOOL MacWSWorkspaceJobsLive(MacWSWorkspaceJobs jobs);
