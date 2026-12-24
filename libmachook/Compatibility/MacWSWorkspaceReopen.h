#pragma once
#import <objc/runtime.h>
@class NSURL;

// Only the explicit, application-only NSWorkspace open. Document, scheme
// and web URL routes have distinct delivery and acknowledgement contracts.
void MacWSInstallWorkspaceReopen(Class workspaceClass);
BOOL MacWSOpenFinderIntelBundle(NSURL *url);
