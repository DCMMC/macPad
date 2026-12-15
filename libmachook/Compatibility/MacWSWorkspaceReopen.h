#pragma once
#import <objc/runtime.h>

// Only the explicit, application-only NSWorkspace open. Document, scheme
// and web URL routes have distinct delivery and acknowledgement contracts.
void MacWSInstallWorkspaceReopen(Class workspaceClass);
