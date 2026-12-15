#import "MacWSAppInstaller.h"
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>
#import "MacWSAppInspection.h"
#import "MacWSPackageLicense.h"

static NSString *Text(NSString *zh, NSString *en) {
    return [[NSUserDefaults.standardUserDefaults stringForKey:@"MacWSControlCenterLanguage"]
            isEqualToString:@"en"] ? en : zh;
}

@interface MacWSAppInstaller () <UIDocumentPickerDelegate>
@end

@implementation MacWSAppInstaller {
    NSURL *_source;
    NSString *_acceptedLicense;
    void (^_opened)(NSString *);
    UILabel *_status;
    UIButton *_action;
    UIActivityIndicatorView *_progress;
    NSString *_path;
    BOOL _choosing;
    BOOL _scoped;
}

+ (BOOL)handlesURL:(NSURL *)url {
    return url.isFileURL &&
        [@[@"app", @"zip", @"dmg", @"pkg"] containsObject:url.pathExtension.lowercaseString];
}

+ (void)presentFrom:(UIViewController *)controller sourceURL:(NSURL *)url
          installed:(void (^)(NSString *))installed {
    if (controller.presentedViewController) return;
    MacWSAppInstaller *sheet = [self new];
    sheet->_source = url;
    sheet->_opened = [installed copy];
    sheet->_scoped = [url startAccessingSecurityScopedResource];
    UINavigationController *nav = [[UINavigationController alloc] initWithRootViewController:sheet];
    nav.modalPresentationStyle = UIModalPresentationFormSheet;
    [controller presentViewController:nav animated:YES completion:nil];
}

- (void)dealloc {
    if (_scoped) [_source stopAccessingSecurityScopedResource];
}

- (void)viewDidLoad {
    [super viewDidLoad];
    self.title = Text(@"安装 Mac 应用", @"Install Mac App");
    self.view.backgroundColor = UIColor.systemGroupedBackgroundColor;
    self.navigationItem.leftBarButtonItem = [[UIBarButtonItem alloc]
        initWithBarButtonSystemItem:UIBarButtonSystemItemClose target:self action:@selector(closeSheet)];
    _status = [UILabel new];
    _status.font = [UIFont preferredFontForTextStyle:UIFontTextStyleBody];
    _status.adjustsFontForContentSizeCategory = YES;
    _status.numberOfLines = 0;
    _status.textAlignment = NSTextAlignmentCenter;
    _progress = [[UIActivityIndicatorView alloc] initWithActivityIndicatorStyle:UIActivityIndicatorViewStyleMedium];
    _progress.hidesWhenStopped = YES;
    _action = [UIButton buttonWithConfiguration:UIButtonConfiguration.filledButtonConfiguration
                                primaryAction:nil];
    [_action addTarget:self action:@selector(proceed) forControlEvents:UIControlEventTouchUpInside];
    UIStackView *stack = [[UIStackView alloc] initWithArrangedSubviews:@[_status, _progress, _action]];
    stack.axis = UILayoutConstraintAxisVertical;
    stack.spacing = 20;
    stack.translatesAutoresizingMaskIntoConstraints = NO;
    UIScrollView *scroll = [UIScrollView new];
    scroll.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:scroll];
    [scroll addSubview:stack];
    UILayoutGuide *safe = self.view.safeAreaLayoutGuide;
    UILayoutGuide *content = scroll.contentLayoutGuide;
    [NSLayoutConstraint activateConstraints:@[
        [scroll.topAnchor constraintEqualToAnchor:safe.topAnchor],
        [scroll.bottomAnchor constraintEqualToAnchor:safe.bottomAnchor],
        [scroll.leadingAnchor constraintEqualToAnchor:safe.leadingAnchor],
        [scroll.trailingAnchor constraintEqualToAnchor:safe.trailingAnchor],
        [stack.widthAnchor constraintEqualToAnchor:scroll.frameLayoutGuide.widthAnchor constant:-48],
        [stack.leadingAnchor constraintEqualToAnchor:content.leadingAnchor constant:24],
        [stack.trailingAnchor constraintEqualToAnchor:content.trailingAnchor constant:-24],
        [stack.topAnchor constraintEqualToAnchor:content.topAnchor constant:32],
        [stack.bottomAnchor constraintEqualToAnchor:content.bottomAnchor constant:-32],
        [_action.heightAnchor constraintGreaterThanOrEqualToConstant:46],
    ]];
    [self showSource];
}

- (void)viewDidAppear:(BOOL)animated {
    [super viewDidAppear:animated];
    if (!_source && !_choosing) [self chooseFile];
}

- (void)showSource {
    NSString *sourceName = _source.lastPathComponent;
    if ([_source.path.stringByDeletingLastPathComponent isEqualToString:@"/var/mnt/rootfs/Applications"]) {
        self.title = Text(@"复制到我的应用", @"Copy to My Apps");
        sourceName = [@"/Applications" stringByAppendingPathComponent:sourceName];
    } else {
        self.title = Text(@"安装 Mac 应用", @"Install Mac App");
    }
    _status.text = _source ? [NSString stringWithFormat:@"%@\n\n%@", sourceName,
        Text(@"只安装来自可信来源的应用。macPad 会检查兼容性并复制到 /Users/mobile/Applications。不会执行安装脚本或覆盖已有应用。安装后由你决定是否打开。",
             @"Only install apps from a trusted source. macPad checks compatibility and copies to /Users/mobile/Applications. It rejects scripted packages and preserves existing apps. You decide when to open it.")]
        : Text(@"选择 DMG、PKG、ZIP 或 .app 文件。", @"Choose a DMG, PKG, ZIP or .app file.");
    [_action setTitle:_source ? Text(@"检查并安装", @"Check and Install") :
        Text(@"选择文件", @"Choose File") forState:UIControlStateNormal];
}

- (void)chooseFile {
    _choosing = YES;
    NSMutableArray<UTType *> *types = [NSMutableArray arrayWithObject:UTTypeApplicationBundle];
    for (NSString *ext in @[@"dmg", @"pkg", @"zip"]) {
        UTType *type = [UTType typeWithFilenameExtension:ext];
        if (type) [types addObject:type];
    }
    UIDocumentPickerViewController *picker = [[UIDocumentPickerViewController alloc]
        initForOpeningContentTypes:types asCopy:YES];
    picker.delegate = self;
    [self presentViewController:picker animated:YES completion:nil];
}

- (void)documentPickerWasCancelled:(UIDocumentPickerViewController *)controller {
    (void)controller;
    [self closeSheet];
}

- (void)documentPicker:(UIDocumentPickerViewController *)controller
    didPickDocumentsAtURLs:(NSArray<NSURL *> *)urls {
    (void)controller;
    if (_scoped) [_source stopAccessingSecurityScopedResource];
    _source = urls.firstObject;
    _acceptedLicense = nil;
    _scoped = [_source startAccessingSecurityScopedResource];
    [self showSource];
}

- (void)closeSheet {
    [self.navigationController dismissViewControllerAnimated:YES completion:nil];
}

- (void)proceed {
    if (_path) {
        NSString *path = _path;
        void (^open)(NSString *) = _opened;
        [self.navigationController dismissViewControllerAnimated:YES completion:^{ open(path); }];
    } else if (!_source) {
        [self chooseFile];
    } else {
        _acceptedLicense = nil;
        [self installSelection:nil update:nil];
    }
}

- (void)installSelection:(NSString *)selection update:(NSString *)token {
    if (!_action.enabled) return;
    self.navigationController.modalInPresentation = YES;
    self.navigationItem.leftBarButtonItem.enabled = NO;
    _action.enabled = NO;
    [_progress startAnimating];
    _status.text = Text(@"正在读取安装包并检查应用，请保持 macPad 在前台…",
                        @"Reading package and checking the app. Keep macPad in front…");
    NSURL *source = _source;
    NSString *accepted = _acceptedLicense;
    BOOL english = [Text(@"zh", @"en") isEqualToString:@"en"];
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        __block NSDictionary *result = nil;
        NSFileCoordinator *coordinator = [[NSFileCoordinator alloc] initWithFilePresenter:nil];
        NSError *error = nil;
        [coordinator coordinateReadingItemAtURL:source options:0 error:&error byAccessor:^(NSURL *url) {
            result = MacWSRunInstaller(url, selection, token, accepted, english);
        }];
        dispatch_async(dispatch_get_main_queue(), ^{
            [self showResult:result error:error selection:selection];
        });
    });
}

- (void)showResult:(NSDictionary *)result error:(NSError *)error selection:(NSString *)selection {
    [_progress stopAnimating];
    self.navigationController.modalInPresentation = NO;
    self.navigationItem.leftBarButtonItem.enabled = YES;
    _action.enabled = YES;
    if (!error && result[@"licenseReview"]) {
        [self showSource];
        _acceptedLicense = nil;
        NSURL *source = _source;
        if (![result[@"licenseReview"] isKindOfClass:NSDictionary.class]) return;
        MacWSPresentPackageLicense(self, result[@"licenseReview"],
                                  [Text(@"zh", @"en") isEqualToString:@"en"], ^(NSString *token) {
            if (!token || self->_source != source || !self.viewIfLoaded.window) return;
            self->_acceptedLicense = [token copy];
            [self installSelection:selection update:nil];
        });
        return;
    }
    NSArray *choices = result[@"choices"];
    if ([choices isKindOfClass:NSArray.class] && choices.count) {
        [self showSource];
        UIAlertController *list = [UIAlertController alertControllerWithTitle:
            Text(@"选择要安装的应用", @"Select an App") message:nil preferredStyle:UIAlertControllerStyleAlert];
        for (NSString *choice in choices) {
            if (![choice isKindOfClass:NSString.class]) continue;
            [list addAction:[UIAlertAction actionWithTitle:choice style:UIAlertActionStyleDefault
                handler:^(__unused UIAlertAction *action) { [self installSelection:choice update:nil]; }]];
        }
        [list addAction:[UIAlertAction actionWithTitle:Text(@"取消", @"Cancel")
            style:UIAlertActionStyleCancel handler:nil]];
        [self presentViewController:list animated:YES completion:nil];
        return;
    }
    NSString *path = result[@"path"];
    NSString *proposal = result[@"update"];
    if ([proposal isKindOfClass:NSString.class] && proposal.length == 64 &&
        [path isKindOfClass:NSString.class] && !error) {
        [self showSource];
        NSString *note = Text(
            @"请先保存文稿并退出应用。仅在信任新版本来源时继续。名称和标识符相同不能验证发布者。原版本将保存在「已安装应用」的「备份」中，仍占用储存空间。",
            @"Save your work and quit the app. Only continue if you trust the source. The same name and ID do not verify the publisher. Installed Apps → Backups keeps the previous version on disk.");
        NSString *message = [NSString stringWithFormat:@"%@\n%@ → %@\n\n%@\n\n%@", path,
            result[@"previous"] ?: @"", result[@"version"] ?: @"", MacWSInstallationSummary(result), note];
        UIAlertController *sheet = [UIAlertController alertControllerWithTitle:
            Text(@"安装这个版本？", @"Install This Version?") message:message
            preferredStyle:UIAlertControllerStyleAlert];
        [sheet addAction:[UIAlertAction actionWithTitle:Text(@"取消", @"Cancel")
            style:UIAlertActionStyleCancel handler:nil]];
        [sheet addAction:[UIAlertAction actionWithTitle:Text(@"备份并安装", @"Back Up and Install")
            style:UIAlertActionStyleDefault handler:^(__unused UIAlertAction *action) {
                [self installSelection:selection update:proposal];
            }]];
        [self presentViewController:sheet animated:YES completion:nil];
        return;
    }
    NSString *installedPath = error ? nil : MacWSInstalledResultPath(result);
    _acceptedLicense = nil;
    if (installedPath) {
        _path = installedPath;
        NSString *heading = [result[@"alreadyInstalled"] isEqual:@YES]
            ? Text(@"已安装相同副本，无需重复安装", @"An identical copy is already installed.")
            : Text(@"已安装", @"Installed");
        _status.text = [NSString stringWithFormat:@"%@\n%@\n%@   %@  ·  macOS %@+\n%@",
            heading, installedPath, result[@"version"] ?: @"", result[@"architecture"] ?: @"",
            result[@"minimum"] ?: @"?", MacWSInstallationSummary(result)];
        [_action setTitle:Text(@"打开应用", @"Open App") forState:UIControlStateNormal];
    } else {
        _status.text = error.localizedDescription ?: result[@"error"] ?:
            Text(@"无法读取安装包。请检查空间和安装组件。", @"Check storage and installer components.");
        if (_scoped) [_source stopAccessingSecurityScopedResource];
        _scoped = NO;
        _source = nil;
        _choosing = YES;
        [_action setTitle:Text(@"选择其他文件", @"Choose Another File") forState:UIControlStateNormal];
    }
}
@end
