#import "MacWSDocumentOpen.h"
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>
#import <objc/runtime.h>

// UIKit dismisses both pickers and alerts automatically. Wait until the
// presenter is free before offering a second sheet. Do not use a timed delay.
static void AfterDismissal(UIViewController *sheet, dispatch_block_t next) {
    dispatch_async(dispatch_get_main_queue(), ^{
        id<UIViewControllerTransitionCoordinator> transition = sheet.transitionCoordinator;
        if (sheet.isBeingDismissed && transition) {
            [transition animateAlongsideTransition:nil
                completion:^(id<UIViewControllerTransitionCoordinatorContext> context) {
                    if (!context.isCancelled) dispatch_async(dispatch_get_main_queue(), next);
                }];
            return;
        }
        if (!sheet.presentingViewController) next();
        else if (!sheet.isBeingDismissed)
            [sheet dismissViewControllerAnimated:YES completion:next];
    });
}

@interface MacWSDocumentPickerDelegate : NSObject <UIDocumentPickerDelegate>
@property(nonatomic, copy) void (^selected)(MacWSDocumentOpen *);
@end

@implementation MacWSDocumentPickerDelegate
- (void)documentPickerWasCancelled:(UIDocumentPickerViewController *)picker {
    self.selected = nil;
}

- (void)documentPicker:(UIDocumentPickerViewController *)picker
 didPickDocumentsAtURLs:(NSArray<NSURL *> *)urls {
    void (^selected)(MacWSDocumentOpen *) = self.selected;
    self.selected = nil;
    if (!selected || urls.count != 1 || !urls.firstObject.isFileURL) return;
    MacWSDocumentOpen *document = [[MacWSDocumentOpen alloc] initWithURL:urls.firstObject];
    AfterDismissal(picker, ^{ selected(document); });
}
@end

@implementation MacWSDocumentOpen {
    BOOL _scoped;
}

- (instancetype)initWithURL:(NSURL *)url {
    if ((self = [super init])) {
        _url = url;
        _scoped = [url startAccessingSecurityScopedResource];
    }
    return self;
}

- (void)dealloc {
    if (_scoped) [_url stopAccessingSecurityScopedResource];
}

+ (void)pickFrom:(UIViewController *)presenter
        selected:(void (^)(MacWSDocumentOpen *))selected {
    UIDocumentPickerViewController *picker = [[UIDocumentPickerViewController alloc]
        initForOpeningContentTypes:@[UTTypeData] asCopy:NO];
    picker.allowsMultipleSelection = NO;
    MacWSDocumentPickerDelegate *delegate = [MacWSDocumentPickerDelegate new];
    delegate.selected = selected;
    picker.delegate = delegate;
    // The delegate property is weak. A dismissal without a callback should
    // release the selection block just like an explicit cancellation.
    objc_setAssociatedObject(picker, @selector(pickFrom:selected:), delegate,
                             OBJC_ASSOCIATION_RETAIN_NONATOMIC);
    [presenter presentViewController:picker animated:YES completion:nil];
}

- (void)offerFrom:(UIViewController *)presenter english:(BOOL)english
           choose:(void (^)(MacWSDocumentAction))choose {
    BOOL zip = [_url.pathExtension.lowercaseString isEqualToString:@"zip"];
    UIAlertController *options = [UIAlertController alertControllerWithTitle:_url.lastPathComponent
        message:english ? @"Opening a document imports a copy and leaves the original unchanged."
                        : @"打开文稿会导入一份副本，原文件保持不变。"
        preferredStyle:UIAlertControllerStyleAlert];
    __weak UIAlertController *sheet = options;
    __block void (^pending)(MacWSDocumentAction) = choose;
    void (^add)(NSString *, MacWSDocumentAction) = ^(NSString *title, MacWSDocumentAction action) {
        [options addAction:[UIAlertAction actionWithTitle:title style:UIAlertActionStyleDefault
            handler:^(__unused UIAlertAction *button) {
                void (^decision)(MacWSDocumentAction) = pending;
                pending = nil;
                if (decision) AfterDismissal(sheet, ^{ decision(action); });
            }]];
    };
    add(zip ? (english ? @"Open as Document" : @"作为文稿打开")
            : (english ? @"Use Default App" : @"用默认应用"), MacWSDocumentUseDefault);
    add(english ? @"Open With…" : @"选择打开方式…", MacWSDocumentChooseApp);
    if (zip) add(english ? @"Install App" : @"安装应用", MacWSDocumentInstallApp);
    [options addAction:[UIAlertAction actionWithTitle:english ? @"Cancel" : @"取消"
        style:UIAlertActionStyleCancel handler:^(__unused UIAlertAction *button) {
            pending = nil;
        }]];
    [presenter presentViewController:options animated:YES completion:nil];
}
@end
