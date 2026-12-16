#pragma once
#import <Foundation/Foundation.h>
// A native macOS consumer of the workspace's WebKit, independent of Safari.
// No iOS renderer, custom loading scheme or alternate network stack.
int MacWSVerifyWebContent(BOOL online);

// Separate, opt-in AppKit control. Same URL, storage and checks as above.
int MacWSVerifyWebApplication(BOOL online, BOOL attachWindow);
