#pragma once
#import <Foundation/Foundation.h>

// Called under NSFileCoordinator on a worker queue.
NSDictionary *MacWSRunInstaller(NSURL *url, NSString *selection, NSString *updateToken,
                                NSString *acceptedLicense, BOOL english);
NSString *MacWSInstallationSummary(NSDictionary *result);
// Returns the exact user-library path only for a completed or identical install.
NSString *MacWSInstalledResultPath(NSDictionary *result);

// Only on explicit inspection or after an unsuccessful launch. Returns on main.
void MacWSInspectApp(NSString *guestPath, BOOL launchFailed, void (^completion)(NSString *summary));

// These callbacks run on main. A receipt only identifies one managed copy.
void MacWSInspectLibraryApp(NSString *guestPath, void (^completion)(NSString *summary, NSString *receipt));
void MacWSListRemovedApps(void (^completion)(NSDictionary *result));
// Read-only. Ask for confirmation before handing the proposed replacement
// token back to the helper. A vacant destination needs no replacement token.
void MacWSOfferRestore(NSString *guestPath, NSString *receipt, void (^completion)(NSDictionary *offer));
void MacWSMoveLibraryApp(NSString *guestPath, NSString *receipt, BOOL restore,
                         NSString *replacement,
                         void (^completion)(NSDictionary *result));
