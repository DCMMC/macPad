#pragma once

#import <UIKit/UIKit.h>

NS_ASSUME_NONNULL_BEGIN

@interface MacWSAppCatalogPicker : UITableViewController
+ (void)presentFrom:(UIViewController *)presenter
              query:(NSString *)query
            english:(BOOL)english
               open:(void (^)(NSString *guestPath))open;
@end

NS_ASSUME_NONNULL_END
