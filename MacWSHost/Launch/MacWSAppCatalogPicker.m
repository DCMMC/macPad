#import "MacWSAppCatalogPicker.h"
#import "MacWSAppCatalog.h"
#import "MacWSAppInspection.h"
#import "MacWSAppInstaller.h"

@interface MacWSAppCatalogPicker () <UISearchBarDelegate>
@end

@implementation MacWSAppCatalogPicker {
    BOOL _english;
    BOOL _inspecting;
    BOOL _showBackups;
    BOOL _loading;
    NSString *_libraryError;
    NSArray<NSDictionary *> *_backups;
    NSArray<NSDictionary *> *_backupResults;
    UIBarButtonItem *_toggle;
    NSString *_documentName;
    NSString *_failedPath;
    NSString *_familyQuery;
    UISearchBar *_searchBar;
    NSArray<MacWSInstalledApp *> *_apps;
    NSArray<MacWSInstalledApp *> *_results;
    void (^_open)(NSString *);
}

+ (void)presentFrom:(UIViewController *)presenter
              query:(NSString *)query
            english:(BOOL)english
           document:(NSString *)documentName
               open:(void (^)(NSString *guestPath))open {
    [self presentFrom:presenter query:query english:english document:documentName backups:NO apps:nil failedPath:nil open:open];
}

+ (void)presentBackupsFrom:(UIViewController *)presenter
                     query:(NSString *)query
                   english:(BOOL)english
                      open:(void (^)(NSString *guestPath))open {
    [self presentFrom:presenter query:query english:english document:nil backups:YES apps:nil failedPath:nil open:open];
}

+ (void)presentCatalogFrom:(UIViewController *)presenter
                      apps:(NSArray<MacWSInstalledApp *> *)apps
                     query:(NSString *)query
                failedPath:(NSString *)failedPath
                   english:(BOOL)english
                      open:(void (^)(NSString *))open {
    [self presentFrom:presenter query:query english:english document:nil
              backups:NO apps:apps failedPath:failedPath open:open];
}

+ (void)presentFrom:(UIViewController *)presenter
              query:(NSString *)query
            english:(BOOL)english
           document:(NSString *)documentName
            backups:(BOOL)backups
               apps:(NSArray<MacWSInstalledApp *> *)apps
         failedPath:(NSString *)failedPath
               open:(void (^)(NSString *guestPath))open {
    MacWSAppCatalogPicker *picker = [[self alloc] initWithStyle:UITableViewStyleInsetGrouped];
    picker->_english = english;
    picker->_apps = apps;
    picker->_failedPath = [failedPath copy];
    picker->_familyQuery = failedPath ? [query copy] : nil;
    picker->_showBackups = backups;
    picker->_documentName = [documentName copy];
    picker->_open = [open copy];
    picker->_searchBar = [UISearchBar new];
    picker->_searchBar.text = query;
    UINavigationController *navigation = [[UINavigationController alloc]
        initWithRootViewController:picker];
    navigation.modalPresentationStyle = UIModalPresentationFormSheet;
    [presenter presentViewController:navigation animated:YES completion:nil];
}

- (BOOL)showingOtherCopies {
    return _failedPath && !_showBackups && [_searchBar.text isEqualToString:_familyQuery];
}

- (NSString *)catalogTitle {
    if (_documentName.length) return _english ? @"Open With" : @"选择打开方式";
    if (_showBackups) return _english ? @"Backups" : @"备份";
    if ([self showingOtherCopies]) return _english ? @"Other Copies" : @"其他副本";
    return _english ? @"Installed Apps" : @"已安装应用";
}

- (void)viewDidLoad {
    [super viewDidLoad];
    self.title = [self catalogTitle];
    self.navigationItem.prompt = _documentName;
    self.navigationItem.leftBarButtonItem = [[UIBarButtonItem alloc]
        initWithBarButtonSystemItem:UIBarButtonSystemItemCancel
                             target:self action:@selector(cancel)];
    self.navigationItem.rightBarButtonItem = [[UIBarButtonItem alloc]
        initWithBarButtonSystemItem:UIBarButtonSystemItemRefresh
                             target:self action:@selector(reload)];
    if (!_documentName.length) {
        _toggle = [[UIBarButtonItem alloc] initWithTitle:@""
            style:UIBarButtonItemStylePlain target:self action:@selector(toggleBackups)];
        self.navigationItem.rightBarButtonItems = @[self.navigationItem.rightBarButtonItem, _toggle];
    }
    _searchBar.delegate = self;
    [self updateSearchMode];
    [_searchBar sizeToFit];
    self.tableView.tableHeaderView = _searchBar;
    self.tableView.keyboardDismissMode = UIScrollViewKeyboardDismissModeOnDrag;
    [self.tableView registerClass:UITableViewCell.class forCellReuseIdentifier:@"App"];
    if (_apps) [self filter];
    else [self reload];
}

- (void)cancel {
    _open = nil;
    [self dismissViewControllerAnimated:YES completion:nil];
}

- (void)updateSearchMode {
    _toggle.title = _showBackups ? (_english ? @"Installed" : @"已安装") : (_english ? @"Backups" : @"备份");
    self.title = [self catalogTitle];
    _searchBar.placeholder = _showBackups ? (_english ? @"Name or version" : @"应用名称或版本")
                                         : (_english ? @"Name, version or bundle ID" : @"应用名称、版本或标识符");
}

- (void)toggleBackups {
    if (_loading || _inspecting || _documentName.length) return;
    _showBackups = !_showBackups;
    self.navigationItem.prompt = nil;
    [self updateSearchMode];
    [self reload];
}

- (void)setLoading:(BOOL)loading {
    _loading = loading;
    for (UIBarButtonItem *button in self.navigationItem.rightBarButtonItems)
        button.enabled = !loading;
}

- (void)reload {
    if (_loading || _inspecting) return;
    [self setLoading:YES];
    _libraryError = nil;
    _apps = nil;
    _backups = nil;
    [self filter];
    if (_showBackups) {
        MacWSListRemovedApps(^(NSDictionary *reply) {
            [self setLoading:NO];
            if ([reply[@"backups"] isKindOfClass:NSArray.class]) self->_backups = reply[@"backups"];
            else self->_libraryError = reply[@"error"] ?:
                (self->_english ? @"Could not list backups." : @"无法读取备份。");
            [self filter];
        });
        return;
    }
    NSString *documentName = _documentName;
    __weak typeof(self) weakSelf = self;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        NSArray *apps = documentName.length
            ? MacWSReadInstalledAppsForDocument(@"/var/mnt/rootfs", documentName)
            : MacWSReadInstalledApps(@"/var/mnt/rootfs");
        dispatch_async(dispatch_get_main_queue(), ^{
            MacWSAppCatalogPicker *picker = weakSelf;
            if (!picker) return;
            picker->_apps = apps;
            [picker setLoading:NO];
            [picker filter];
        });
    });
}

- (void)filter {
    NSString *query = [_searchBar.text stringByTrimmingCharactersInSet:
        NSCharacterSet.whitespaceAndNewlineCharacterSet];
    BOOL alternatives = [self showingOtherCopies];
    _results = alternatives ? MacWSOtherAppCopies(_apps ?: @[], _failedPath)
                            : MacWSMatchingApps(_apps ?: @[], query);
    if (_failedPath && !_showBackups && !_inspecting)
        self.title = [self catalogTitle];
    NSMutableArray *backups = [NSMutableArray array];
    for (NSDictionary *row in _backups) {
        if (![row isKindOfClass:NSDictionary.class] ||
            ![row[@"receipt"] isKindOfClass:NSString.class] ||
            ![row[@"path"] isKindOfClass:NSString.class] ||
            ![row[@"version"] isKindOfClass:NSString.class]) continue;
        if (!query.length || [[row[@"path"] lastPathComponent] localizedCaseInsensitiveContainsString:query]
            || [row[@"version"] localizedCaseInsensitiveContainsString:query]) [backups addObject:row];
    }
    _backupResults = backups;
    [self.tableView reloadData];
}

- (void)searchBar:(UISearchBar *)searchBar textDidChange:(NSString *)text {
    (void)searchBar;
    (void)text;
    [self filter];
}

- (void)searchBarSearchButtonClicked:(UISearchBar *)searchBar {
    [searchBar resignFirstResponder];
}

- (NSString *)tableView:(UITableView *)tableView titleForFooterInSection:(NSInteger)section {
    (void)tableView;
    (void)section;
    if (_libraryError) return _libraryError;
    if (_showBackups && _loading) return _english ? @"Checking backups…" : @"正在核对备份…";
    if (_showBackups && !_loading) {
        if (!_backups.count) return _english ? @"No backups yet." : @"暂无备份。";
        if (!_backupResults.count) return _english ? @"No matching backups." : @"没有匹配的备份。";
        return _english ? @"Select a backup to review it. When switching versions, macPad saves the current copy here. Backups use disk space."
                        : @"点选备份可查看恢复选项。切换版本时，macPad 会将当前版本保存在这里。备份仍占用储存空间。";
    }
    if (!_apps) return _english ? @"Reading application folders…" : @"正在读取应用目录…";
    if (!_apps.count) return _english
        ? @"No apps found. Choose Install App in Control Center."
        : @"未找到应用。请在控制中心选择「安装应用」。";
    if (!_results.count) return _english ? @"No matching apps." : @"没有匹配的应用。";
    if ([self showingOtherCopies])
        return _english ? @"These copies declare the same bundle ID. Check the source, version and path. macPad has not tested them."
                        : @"这些副本声明了相同的应用标识符。请核对来源、版本和路径，能否运行仍需验证。";
    return nil;
}

- (NSInteger)tableView:(UITableView *)tableView numberOfRowsInSection:(NSInteger)section {
    (void)tableView;
    (void)section;
    return (NSInteger)(_showBackups ? _backupResults.count : _results.count);
}

- (UITableViewCell *)tableView:(UITableView *)tableView
         cellForRowAtIndexPath:(NSIndexPath *)indexPath {
    UITableViewCell *cell = [tableView dequeueReusableCellWithIdentifier:@"App" forIndexPath:indexPath];
    UIListContentConfiguration *content = [UIListContentConfiguration subtitleCellConfiguration];
    if (_showBackups) {
        NSDictionary *row = _backupResults[indexPath.row];
        content.text = [row[@"path"] lastPathComponent];
        content.secondaryText = row[@"version"];
        if ([row[@"installed"] isKindOfClass:NSNumber.class]) {
            NSDate *date = [NSDate dateWithTimeIntervalSince1970:[row[@"installed"] doubleValue]];
            NSString *time = [NSDateFormatter localizedStringFromDate:date
                dateStyle:NSDateFormatterMediumStyle timeStyle:NSDateFormatterShortStyle];
            content.secondaryText = [NSString stringWithFormat:@"%@   %@ %@", row[@"version"],
                _english ? @"Installed" : @"安装于", time];
        }
        content.image = [UIImage systemImageNamed:@"clock.arrow.circlepath"];
        cell.accessoryType = UITableViewCellAccessoryDisclosureIndicator;
        cell.accessibilityIdentifier = row[@"receipt"];
        cell.contentConfiguration = content;
        return cell;
    }
    MacWSInstalledApp *app = _results[indexPath.row];
    content.text = app.name;
    content.secondaryText = app.version.length
        ? [NSString stringWithFormat:@"%@  ·  %@", app.version, app.guestPath] : app.guestPath;
    content.secondaryTextProperties.numberOfLines = 0;
    BOOL import = [self showingOtherCopies] && MacWSLocalInstallSource(app);
    if ([self showingOtherCopies]) {
        NSString *action = import ? (_english ? @"Copy to My Apps…" : @"复制到我的应用…")
                                  : (_english ? @"Open" : @"打开");
        content.secondaryText = [NSString stringWithFormat:@"%@\n%@", content.secondaryText, action];
    }
    content.image = [UIImage systemImageNamed:import ? @"arrow.down.app" : @"app"];
    cell.contentConfiguration = content;
    cell.accessoryType = UITableViewCellAccessoryDetailButton;
    cell.accessibilityIdentifier = app.guestPath;
    return cell;
}

- (void)tableView:(UITableView *)tableView accessoryButtonTappedForRowWithIndexPath:(NSIndexPath *)indexPath {
    if (_loading || _inspecting || _showBackups || (NSUInteger)indexPath.row >= _results.count) return;
    MacWSInstalledApp *app = _results[indexPath.row];
    NSString *path = app.guestPath;
    UITableViewCell *cell = [tableView cellForRowAtIndexPath:indexPath];
    if (![path isEqualToString:cell.accessibilityIdentifier]) return;
    _inspecting = YES;
    self.title = _english ? @"Checking app…" : @"正在检查应用…";
    __weak typeof(self) weakSelf = self;
    MacWSInspectLibraryApp(path, ^(NSString *summary, NSString *receipt) {
        MacWSAppCatalogPicker *picker = weakSelf;
        if (!picker) return;
        picker->_inspecting = NO;
        picker.title = [picker catalogTitle];
        if (!picker->_open || !picker.viewIfLoaded.window || picker.presentedViewController) return;
        [picker showApp:app summary:summary receipt:receipt];
    });
}

- (void)showApp:(MacWSInstalledApp *)app summary:(NSString *)summary receipt:(NSString *)receipt {
    NSString *path = app.guestPath;
    BOOL managed = !_documentName.length && !_showBackups && receipt.length == 32 &&
        [path.stringByDeletingLastPathComponent isEqualToString:@"/Users/mobile/Applications"];
    NSString *note = @"";
    if (managed)
        note = _english ? @"Save your work and quit before removing. The backup still uses disk space. Documents and settings stay in place."
                        : @"移除前请保存文稿并退出应用。应用将移至「备份」，仍占用储存空间。文稿和设置会保留。";
    UIAlertController *report = [UIAlertController alertControllerWithTitle:path.lastPathComponent
        message:[NSString stringWithFormat:@"%@\n\n%@%@%@", summary, path, note.length ? @"\n\n" : @"", note]
        preferredStyle:UIAlertControllerStyleAlert];
    if (managed) {
        [report addAction:[UIAlertAction actionWithTitle:_english ? @"Move to Backups" : @"移至备份"
            style:UIAlertActionStyleDestructive
            handler:^(__unused UIAlertAction *action) {
                [self moveApp:path receipt:receipt restore:NO replacement:nil];
            }]];
    }
    if (!_documentName.length && MacWSLocalInstallSource(app)) {
        [report addAction:[UIAlertAction actionWithTitle:_english ? @"Copy to My Apps…" : @"复制到我的应用…"
            style:UIAlertActionStyleDefault handler:^(__unused UIAlertAction *choice) {
                [self importWorkspaceCopy:app];
            }]];
    }
    [report addAction:[UIAlertAction actionWithTitle:_english ? @"Done" : @"完成"
        style:UIAlertActionStyleCancel handler:nil]];
    [self presentViewController:report animated:YES completion:nil];
}

- (void)showLibraryError:(NSString *)error {
    _libraryError = error;
    [self.tableView reloadData];
    UIAlertController *alert = [UIAlertController alertControllerWithTitle:[self catalogTitle]
        message:error preferredStyle:UIAlertControllerStyleAlert];
    [alert addAction:[UIAlertAction actionWithTitle:_english ? @"OK" : @"好"
        style:UIAlertActionStyleCancel handler:nil]];
    [self presentViewController:alert animated:YES completion:nil];
}

- (void)reviewBackup:(NSDictionary *)row {
    NSString *path = row[@"path"], *receipt = row[@"receipt"];
    [self setLoading:YES];
    self.title = _english ? @"Checking backup…" : @"正在核对备份…";
    MacWSOfferRestore(path, receipt, ^(NSDictionary *offer) {
        [self setLoading:NO];
        self.title = [self catalogTitle];
        if (!self->_open || !self->_showBackups || !self.viewIfLoaded.window || self.presentedViewController) return;
        if (offer[@"error"]) {
            [self showLibraryError:offer[@"error"]];
            return;
        }
        // Only a validated, read-only offer can supply a replacement token.
        NSString *replacement = offer[@"replace"];
        BOOL english = self->_english;
        NSString *unknown = english ? @"Unknown version" : @"版本未知";
        NSString *version = [offer[@"version"] length] ? offer[@"version"] : unknown;
        NSString *action = english ? @"Restore" : @"恢复";
        NSString *message = [NSString stringWithFormat:@"%@\n%@", version, path];
        if (replacement) {
            NSString *previous = [offer[@"previous"] length] ? offer[@"previous"] : unknown;
            action = english ? @"Back Up and Restore" : @"备份并恢复";
            message = [NSString stringWithFormat:english
                ? @"%@\n\nSave your work and quit the app. macPad will back up the installed copy (%@) and restore the selected copy (%@)."
                : @"%@\n\n请先保存文稿并退出应用。macPad 将备份当前版本（%@），再恢复所选版本（%@）。",
                path, previous, version];
        }
        UIAlertController *alert = [UIAlertController alertControllerWithTitle:
            english ? @"Restore This Version?" : @"恢复这个版本？"
            message:message preferredStyle:UIAlertControllerStyleAlert];
        [alert addAction:[UIAlertAction actionWithTitle:english ? @"Cancel" : @"取消"
            style:UIAlertActionStyleCancel handler:nil]];
        [alert addAction:[UIAlertAction actionWithTitle:action style:UIAlertActionStyleDefault
            handler:^(__unused UIAlertAction *choice) {
                [self moveApp:path receipt:receipt restore:YES replacement:replacement];
            }]];
        [self presentViewController:alert animated:YES completion:nil];
    });
}

- (void)moveApp:(NSString *)path receipt:(NSString *)receipt restore:(BOOL)restore
     replacement:(NSString *)replacement {
    if (_inspecting || _loading || _documentName.length || restore != _showBackups) return;
    [self setLoading:YES];
    self.navigationItem.prompt = nil;
    self.navigationItem.leftBarButtonItem.enabled = NO;
    self.navigationController.modalInPresentation = YES;
    self.title = _english ? @"Checking copy…" : @"正在核对应用…";
    MacWSMoveLibraryApp(path, receipt, restore, replacement, ^(NSDictionary *result) {
        [self setLoading:NO];
        self.navigationItem.leftBarButtonItem.enabled = YES;
        self.navigationController.modalInPresentation = NO;
        self.title = [self catalogTitle];
        if (!self->_open || !self.viewIfLoaded.window) return;
        if (result[@"error"]) {
            [self showLibraryError:result[@"error"]];
            return;
        }
        if (restore) {
            self->_showBackups = NO;
            [self updateSearchMode];
        }
        self.navigationItem.prompt = restore ? (self->_english ? @"Restored" : @"已恢复") :
            (self->_english ? @"Moved to Backups" : @"已移至备份");
        [self reload];
        if (restore) [self offerOpenRestoredPath:path];
    });
}

- (void)offerOpenRestoredPath:(NSString *)path {
    UIAlertController *alert = [UIAlertController alertControllerWithTitle:_english ? @"Restored" : @"已恢复"
        message:path preferredStyle:UIAlertControllerStyleAlert];
    [alert addAction:[UIAlertAction actionWithTitle:_english ? @"Done" : @"完成"
        style:UIAlertActionStyleCancel handler:nil]];
    [alert addAction:[UIAlertAction actionWithTitle:_english ? @"Open App" : @"打开应用"
        style:UIAlertActionStyleDefault handler:^(__unused UIAlertAction *choice) {
            [self openSelectedPath:path];
        }]];
    [self presentViewController:alert animated:YES completion:nil];
}

- (void)tableView:(UITableView *)tableView didSelectRowAtIndexPath:(NSIndexPath *)indexPath {
    if (_loading || _inspecting || !_open) return;
    if (_showBackups) {
        if ((NSUInteger)indexPath.row >= _backupResults.count) return;
        NSDictionary *row = _backupResults[indexPath.row];
        UITableViewCell *cell = [tableView cellForRowAtIndexPath:indexPath];
        if (![row[@"receipt"] isEqual:cell.accessibilityIdentifier]) return;
        [tableView deselectRowAtIndexPath:indexPath animated:NO];
        [self reviewBackup:row];
        return;
    }
    if ((NSUInteger)indexPath.row >= _results.count) return;
    NSString *path = _results[indexPath.row].guestPath;
    // A filter or refresh may have replaced the row during the gesture.
    UITableViewCell *cell = [tableView cellForRowAtIndexPath:indexPath];
    if (![path isEqualToString:cell.accessibilityIdentifier]) return;
    [tableView deselectRowAtIndexPath:indexPath animated:NO];
    MacWSInstalledApp *app = _results[indexPath.row];
    // A failed download cannot promote an alternative to the workspace
    // account. A local source still goes through confirmation and import.
    if ([self showingOtherCopies] && MacWSLocalInstallSource(app))
        [self importWorkspaceCopy:app];
    else
        [self openSelectedPath:path];
}

- (void)importWorkspaceCopy:(MacWSInstalledApp *)app {
    NSURL *source = MacWSLocalInstallSource(app);
    UIViewController *parent = self.navigationController.presentingViewController;
    if (!source || !parent || !_open || _showBackups || _documentName.length) return;
    void (^open)(NSString *) = _open;
    _open = nil;
    [self.navigationController dismissViewControllerAnimated:YES completion:^{
        if (!parent.viewIfLoaded.window || parent.presentedViewController) return;
        [MacWSAppInstaller presentFrom:parent sourceURL:source installed:open];
    }];
}

- (void)openSelectedPath:(NSString *)path {
    if (!_open || _showBackups) return;
    void (^open)(NSString *) = _open;
    _open = nil;
    [self dismissViewControllerAnimated:YES completion:^{ open(path); }];
}
@end
