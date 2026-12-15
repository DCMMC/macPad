#pragma once
#import <UIKit/UIKit.h>

// Call on the main thread. Only an explicit agreement returns the reviewed token.
NS_ASSUME_NONNULL_BEGIN
void MacWSPresentPackageLicense(UIViewController *presenter, NSDictionary *review, BOOL english,
                               void (^decided)(NSString * _Nullable token));
NS_ASSUME_NONNULL_END
