#pragma once

#import <Foundation/Foundation.h>

// Resolves a guest absolute .app or executable path against the daemon's
// configured root. Returns the canonical guest executable path on success.
// Does not alter the bundle, launch a process or select a launch profile.
NSString *ResolveExecutableRootPath(const char *rootFS, const char *requestedPath,
                                    NSString **errorOut);

// Serializes the last identity check and spawn with library maintenance.
// Returns an owned directory descriptor. Close it after the launch transaction.
int MacWSLockUserApplication(const char *rootFS, NSString *executable,
                             NSString **errorOut);

// A default handler is a suggestion from the user's LaunchServices database.
// Accept only canonical bundle entries from the same roots as the app library.
NSString *MacWSReadDocumentHandler(const char *rootFS, NSString *file,
                                    NSString *document);
