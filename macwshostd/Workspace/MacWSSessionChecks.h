#pragma once

#import <Foundation/Foundation.h>
#include "../../include/macws_session_result.h"

// Host selects a mode, never a command, destination or process identity.
// A completed diagnostic can include failing capabilities. The wire reply
// contains only these labels and outcomes, never application logs.
static inline NSString *MacWSRunSessionChecks(BOOL network, BOOL image,
        NSString *(^blocked)(void), int (^run)(const char *, NSString *), BOOL *complete) {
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
        int status = run(checks[i].command, nil);
        NSString *value;
        if (status == 0) value = @"pass";
        else if (status == 1) value = @"fail";
        else if (status == MacWSCheckTimedOut) value = @"timeout";
        else if (checks[i].web && status == MacWSCheckContentTerminated) value = @"terminated";
        else return @"unavailable";
        [lines addObject:[NSString stringWithFormat:@"%s=%@", checks[i].name, value]];
    }
    if (image) {
        NSString *reason = blocked();
        if (reason) return reason;
        // This is the final, optional row. A missing older tool or abnormal
        // exit cannot invalidate prior results or prove a pixel mismatch.
        int status = run("verify-image-filter", @"16");
        NSString *value;
        switch (status) {
            case 0: value = @"pass"; break;
            case MacWSCheckTimedOut: value = @"timeout"; break;
            case 2: case 3: case 4: case 8: value = @"fail"; break;
            default: value = @"unavailable"; break;
        }
        [lines addObject:[@"image=" stringByAppendingString:value]];
    }
    *complete = YES;
    return [lines componentsJoinedByString:@"\n"];
}
