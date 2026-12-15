#import "MacWSPackageLicense.h"
#import "MacWSPackageLicenseText.h"

@interface MacWSPackageLicenseSheet : UIViewController <UIAdaptivePresentationControllerDelegate>
@property(nonatomic, copy) NSDictionary *review;
@property(nonatomic, copy) NSString *token;
@property(nonatomic, copy) void (^decided)(NSString *);
@property(nonatomic) BOOL english;
@end

@implementation MacWSPackageLicenseSheet
- (void)viewDidLoad {
    [super viewDidLoad];
    self.title = self.english ? @"License Agreement" : @"许可协议";
    self.view.backgroundColor = UIColor.systemBackgroundColor;
    UITextView *body = [UITextView new];
    body.editable = NO;
    body.selectable = NO;
    body.dataDetectorTypes = UIDataDetectorTypeNone;
    body.adjustsFontForContentSizeCategory = YES;
    body.font = [UIFont preferredFontForTextStyle:UIFontTextStyleBody];
    body.textColor = UIColor.labelColor;
    body.textContainerInset = UIEdgeInsetsMake(20, 20, 28, 20);
    body.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:body];
    UILayoutGuide *safe = self.view.safeAreaLayoutGuide;
    [NSLayoutConstraint activateConstraints:@[
        [body.leadingAnchor constraintEqualToAnchor:safe.leadingAnchor],
        [body.trailingAnchor constraintEqualToAnchor:safe.trailingAnchor],
        [body.topAnchor constraintEqualToAnchor:safe.topAnchor],
        [body.bottomAnchor constraintEqualToAnchor:safe.bottomAnchor],
    ]];
    NSString *text = MacWSLicensePlainText(self.review);
    NSString *cancel = self.english ? @"Close" : @"关闭";
    if (text) {
        self.token = self.review[@"token"];
        body.text = [NSString stringWithFormat:@"%@  ·  %@\n\n%@",
                     self.review[@"package"], self.review[@"language"], text];
        cancel = self.english ? @"Decline" : @"拒绝";
        self.navigationItem.rightBarButtonItem = [[UIBarButtonItem alloc]
            initWithTitle:self.english ? @"Agree" : @"同意" style:UIBarButtonItemStyleDone
            target:self action:@selector(agree)];
    } else {
        body.text = self.english
            ? @"The license could not be displayed safely. Installation cannot continue."
            : @"无法安全显示许可协议，不能继续安装。";
    }
    self.review = nil;
    self.navigationItem.leftBarButtonItem = [[UIBarButtonItem alloc]
        initWithTitle:cancel style:UIBarButtonItemStylePlain target:self action:@selector(decline)];
}

- (void)agree { [self finish:self.token]; }
- (void)decline { [self finish:nil]; }

- (void)finish:(NSString *)token {
    void (^decided)(NSString *) = self.decided;
    if (!decided || self.navigationController.isBeingDismissed) return;
    self.decided = nil;
    [self.navigationController dismissViewControllerAnimated:YES completion:^{ decided(token); }];
}

- (void)presentationControllerDidDismiss:(UIPresentationController *)presentationController {
    (void)presentationController;
    void (^decided)(NSString *) = self.decided;
    self.decided = nil;
    if (decided) decided(nil);
}
@end

void MacWSPresentPackageLicense(UIViewController *presenter, NSDictionary *review, BOOL english,
                               void (^decided)(NSString *)) {
    if (!presenter.viewIfLoaded.window || presenter.presentedViewController ||
        presenter.isBeingDismissed || ![review isKindOfClass:NSDictionary.class]) {
        decided(nil);
        return;
    }
    MacWSPackageLicenseSheet *sheet = [MacWSPackageLicenseSheet new];
    sheet.review = review;
    sheet.english = english;
    sheet.decided = decided;
    UINavigationController *navigation = [[UINavigationController alloc] initWithRootViewController:sheet];
    navigation.modalPresentationStyle = UIModalPresentationFormSheet;
    navigation.preferredContentSize = CGSizeMake(680, 820);
    navigation.presentationController.delegate = sheet;
    [presenter presentViewController:navigation animated:YES completion:nil];
}
