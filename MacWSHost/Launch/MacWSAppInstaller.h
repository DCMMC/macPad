#pragma once
#import <UIKit/UIKit.h>

NS_ASSUME_NONNULL_BEGIN
@interface MacWSAppInstaller : UIViewController
+ (BOOL)handlesURL:(NSURL *)url;
+ (void)presentFrom:(UIViewController *)controller
          sourceURL:(nullable NSURL *)url
          installed:(void (^)(NSString *guestPath))installed;
@end
NS_ASSUME_NONNULL_END
