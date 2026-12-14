#import "MacWSAppInstaller.h"
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>
#include <spawn.h>
#include <poll.h>
#include <signal.h>
#include <sys/wait.h>
#include <unistd.h>

static NSString *Text(NSString *zh, NSString *en) {
    return [[NSUserDefaults.standardUserDefaults stringForKey:@"MacWSControlCenterLanguage"]
            isEqualToString:@"en"] ? en : zh;
}

// The helper runs with the Host user's identity. No shell, privileged service,
// package scripts or launch requests are involved in parsing an archive.
static NSDictionary *RunInstaller(NSURL *url, NSString *selection) {
    const char *python = "/var/jb/usr/bin/python3";
    const char *args[10] = {python, "-I", "-B", "/var/jb/usr/macOS/bin/macws_install_app.py"};
    unsigned count = 4;
    if (selection) {
        args[count++] = "--select";
        args[count++] = selection.UTF8String;
    }
    args[count++] = "--";
    args[count++] = url.fileSystemRepresentation;
    char *env[] = {"PATH=/var/jb/usr/bin:/usr/bin:/bin", "LANG=en_US.UTF-8", NULL};
    int channel[2];
    if (pipe(channel)) return nil;
    posix_spawn_file_actions_t actions;
    int error = posix_spawn_file_actions_init(&actions);
    pid_t child = -1;
    if (!error) {
        error = posix_spawn_file_actions_addclose(&actions, channel[0]);
        if (!error) error = posix_spawn_file_actions_adddup2(&actions, channel[1], STDOUT_FILENO);
        if (!error && channel[1] != STDOUT_FILENO)
            error = posix_spawn_file_actions_addclose(&actions, channel[1]);
        if (!error) error = posix_spawn(&child, python, &actions, NULL, (char *const *)args, env);
        posix_spawn_file_actions_destroy(&actions);
    }
    close(channel[1]);
    if (error) {
        close(channel[0]);
        return nil;
    }
    NSMutableData *data = [NSMutableData data];
    char buffer[4096];
    NSTimeInterval deadline = NSProcessInfo.processInfo.systemUptime + 660;
    BOOL timedOut = NO;
    struct pollfd watch = { .fd = channel[0], .events = POLLIN };
    for (;;) {
        NSTimeInterval left = deadline - NSProcessInfo.processInfo.systemUptime;
        int ready = left > 0 ? poll(&watch, 1, (int)(left * 1000)) : 0;
        if (ready < 0 && errno == EINTR) continue;
        if (ready <= 0 || data.length > 256 * 1024) {
            timedOut = YES;
            kill(child, SIGTERM);
            break;
        }
        ssize_t n = read(channel[0], buffer, sizeof(buffer));
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) break;
        if (data.length <= 256 * 1024) [data appendBytes:buffer length:(NSUInteger)n];
    }
    close(channel[0]);
    int status = 0;
    pid_t pid;
    NSTimeInterval end = NSProcessInfo.processInfo.systemUptime + 5;
    for (;;) {
        pid = waitpid(child, &status, WNOHANG);
        if (pid < 0 && errno == EINTR) continue;
        if (pid) break;
        if (NSProcessInfo.processInfo.systemUptime >= end) {
            kill(child, SIGKILL);
            do { pid = waitpid(child, &status, 0); } while (pid == -1 && errno == EINTR);
            timedOut = YES;
            break;
        }
        usleep(10000);
    }
    if (timedOut) return @{@"error": Text(@"安装超时，请检查已安装应用后重试。",
                                        @"Timed out. Check Installed Apps before retrying.")};
    if (pid != child || !WIFEXITED(status) || data.length > 256 * 1024) return nil;
    id reply = [NSJSONSerialization JSONObjectWithData:data options:0 error:NULL];
    if (![reply isKindOfClass:NSDictionary.class]) return nil;
    if (WEXITSTATUS(status) && ![reply[@"error"] isKindOfClass:NSString.class]) return nil;
    return reply;
}

@interface MacWSAppInstaller () <UIDocumentPickerDelegate>
@end

@implementation MacWSAppInstaller {
    NSURL *_source;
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
    _status.text = _source ? [NSString stringWithFormat:@"%@\n\n%@", _source.lastPathComponent,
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
        [self installSelection:nil];
    }
}

- (void)installSelection:(NSString *)selection {
    if (!_action.enabled) return;
    self.navigationController.modalInPresentation = YES;
    self.navigationItem.leftBarButtonItem.enabled = NO;
    _action.enabled = NO;
    [_progress startAnimating];
    _status.text = Text(@"正在读取安装包并检查应用，请保持 macPad 在前台…",
                        @"Reading package and checking the app. Keep macPad in front…");
    NSURL *source = _source;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        __block NSDictionary *result = nil;
        NSFileCoordinator *coordinator = [[NSFileCoordinator alloc] initWithFilePresenter:nil];
        NSError *error = nil;
        [coordinator coordinateReadingItemAtURL:source options:0 error:&error byAccessor:^(NSURL *url) {
            result = RunInstaller(url, selection);
        }];
        dispatch_async(dispatch_get_main_queue(), ^{
            [self showResult:result error:error];
        });
    });
}

- (void)showResult:(NSDictionary *)result error:(NSError *)error {
    [_progress stopAnimating];
    self.navigationController.modalInPresentation = NO;
    self.navigationItem.leftBarButtonItem.enabled = YES;
    _action.enabled = YES;
    NSArray *choices = result[@"choices"];
    if ([choices isKindOfClass:NSArray.class] && choices.count) {
        [self showSource];
        UIAlertController *list = [UIAlertController alertControllerWithTitle:
            Text(@"选择要安装的应用", @"Select an App") message:nil preferredStyle:UIAlertControllerStyleAlert];
        for (NSString *choice in choices) {
            if (![choice isKindOfClass:NSString.class]) continue;
            [list addAction:[UIAlertAction actionWithTitle:choice style:UIAlertActionStyleDefault
                handler:^(__unused UIAlertAction *action) { [self installSelection:choice]; }]];
        }
        [list addAction:[UIAlertAction actionWithTitle:Text(@"取消", @"Cancel")
            style:UIAlertActionStyleCancel handler:nil]];
        [self presentViewController:list animated:YES completion:nil];
        return;
    }
    NSString *path = result[@"path"];
    if ([result[@"installed"] boolValue] && [path isKindOfClass:NSString.class] &&
        [path.stringByDeletingLastPathComponent isEqualToString:@"/Users/mobile/Applications"] &&
        [path.pathExtension.lowercaseString isEqualToString:@"app"]) {
        _path = path;
        _status.text = [NSString stringWithFormat:@"%@\n%@   %@\n%@",
            Text(@"已安装", @"Installed"), path.lastPathComponent,
            result[@"version"] ?: @"", result[@"architecture"] ?: @""];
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
