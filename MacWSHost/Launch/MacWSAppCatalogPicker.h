#pragma once

#import <UIKit/UIKit.h>

NS_ASSUME_NONNULL_BEGIN
@class MacWSInstalledApp;

@interface MacWSAppCatalogPicker : UITableViewController
+ (void)presentCatalogFrom:(UIViewController *)presenter
                      apps:(NSArray<MacWSInstalledApp *> *)apps
                     query:(NSString *)query
                failedPath:(nullable NSString *)failedPath
                   english:(BOOL)english
                      open:(void (^)(NSString *guestPath))open;
+ (void)presentBackupsFrom:(UIViewController *)presenter
                     query:(NSString *)query
                   english:(BOOL)english
                      open:(void (^)(NSString *guestPath))open;
+ (void)presentFrom:(UIViewController *)presenter
              query:(NSString *)query
            english:(BOOL)english
           document:(nullable NSString *)documentName
               open:(void (^)(NSString *guestPath))open;
@end

NS_ASSUME_NONNULL_END
