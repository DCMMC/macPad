#pragma once
#import <Foundation/Foundation.h>

// Called under NSFileCoordinator on a worker queue.
NSDictionary *MacWSRunInstaller(NSURL *url, NSString *selection);
NSString *MacWSInstallationSummary(NSDictionary *result);

// Only on explicit inspection or after an unsuccessful launch. Returns on main.
void MacWSInspectApp(NSString *guestPath, BOOL launchFailed, void (^completion)(NSString *summary));
