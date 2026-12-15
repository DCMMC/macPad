#pragma once

#import <Foundation/Foundation.h>
#include "../../include/macws_session_result.h"

// Host selects a mode, never a command, destination or process identity.
// A completed diagnostic can include failing capabilities. The wire reply
// contains only these labels and outcomes, never application logs.
static inline NSString *MacWSRunSessionChecks(BOOL network,
        NSString *(^blocked)(void), int (^run)(const char *), BOOL *complete) {
    static const struct { const char *name, *command; BOOL web; } checks[] = {
        {"login", "verify-user-session", NO},
        {"local", "verify-web-content", YES},
        {"network", "verify-network", NO},
        {"web", "verify-web-network", YES},
    };
    *complete = NO;
    NSMutableArray *lines = [NSMutableArray array];
    for (NSUInteger i = 0; i < (network ? 4u : 2u); i++) {
        NSString *reason = blocked();
        if (reason) return reason;
        int status = run(checks[i].command);
        NSString *value;
        if (status == 0) value = @"pass";
        else if (status == 1) value = @"fail";
        else if (status == MacWSCheckTimedOut) value = @"timeout";
        else if (checks[i].web && status == MacWSCheckContentTerminated) value = @"terminated";
        else return @"unavailable";
        [lines addObject:[NSString stringWithFormat:@"%s=%@", checks[i].name, value]];
    }
    *complete = YES;
    return [lines componentsJoinedByString:@"\n"];
}
