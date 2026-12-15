#pragma once
#import <Foundation/Foundation.h>

// Called under NSFileCoordinator on a worker queue.
NSDictionary *MacWSRunInstaller(NSURL *url, NSString *selection, NSString *updateToken);
NSString *MacWSInstallationSummary(NSDictionary *result);

// Only on explicit inspection or after an unsuccessful launch. Returns on main.
void MacWSInspectApp(NSString *guestPath, BOOL launchFailed, void (^completion)(NSString *summary));

// These callbacks run on main. A receipt only identifies one managed copy.
void MacWSInspectLibraryApp(NSString *guestPath, void (^completion)(NSString *summary, NSString *receipt));
void MacWSListRemovedApps(void (^completion)(NSDictionary *result));
void MacWSMoveLibraryApp(NSString *guestPath, NSString *receipt, BOOL restore,
                         void (^completion)(NSDictionary *result));
