#pragma once

#import <Foundation/Foundation.h>

// Resolves a guest absolute .app or executable path against the daemon's
// configured root. Returns the canonical guest executable path on success.
// Does not alter the bundle, launch a process or select a launch profile.
NSString *ResolveExecutableRootPath(const char *rootFS, const char *requestedPath,
                                    NSString **errorOut);
