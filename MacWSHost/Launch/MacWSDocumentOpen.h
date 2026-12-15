#pragma once
#import <UIKit/UIKit.h>

NS_ASSUME_NONNULL_BEGIN

typedef NS_ENUM(NSInteger, MacWSDocumentAction) {
    MacWSDocumentUseDefault,
    MacWSDocumentChooseApp,
    MacWSDocumentInstallApp,
};

// Hold the provider's original URL through selection and workspace startup.
// Only the importer or installer makes a copy, after an explicit decision.
@interface MacWSDocumentOpen : NSObject
@property(nonatomic, readonly) NSURL *url;
- (instancetype)initWithURL:(NSURL *)url;
+ (void)pickFrom:(UIViewController *)presenter
        selected:(void (^)(MacWSDocumentOpen *document))selected;
- (void)offerFrom:(UIViewController *)presenter english:(BOOL)english
           choose:(void (^)(MacWSDocumentAction action))choose;
@end

NS_ASSUME_NONNULL_END
