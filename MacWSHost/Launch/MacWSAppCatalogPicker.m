#import "MacWSAppCatalogPicker.h"
#import "MacWSAppCatalog.h"
#import "MacWSAppInspection.h"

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
    MacWSAppCatalogPicker *picker = [[self alloc] initWithStyle:UITableViewStyleInsetGrouped];
    picker->_english = english;
    picker->_documentName = [documentName copy];
    picker->_open = [open copy];
    picker->_searchBar = [UISearchBar new];
    picker->_searchBar.text = query;
    UINavigationController *navigation = [[UINavigationController alloc]
        initWithRootViewController:picker];
    navigation.modalPresentationStyle = UIModalPresentationFormSheet;
    [presenter presentViewController:navigation animated:YES completion:nil];
}

- (NSString *)catalogTitle {
    if (_documentName.length) return _english ? @"Open With" : @"选择打开方式";
    if (_showBackups) return _english ? @"Backups" : @"备份";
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
        _toggle = [[UIBarButtonItem alloc] initWithTitle:_english ? @"Backups" : @"备份"
            style:UIBarButtonItemStylePlain target:self action:@selector(toggleBackups)];
        self.navigationItem.rightBarButtonItems = @[self.navigationItem.rightBarButtonItem, _toggle];
    }
    _searchBar.delegate = self;
    _searchBar.placeholder = _english ? @"Name or bundle ID" : @"应用名称或标识符";
    [_searchBar sizeToFit];
    self.tableView.tableHeaderView = _searchBar;
    self.tableView.keyboardDismissMode = UIScrollViewKeyboardDismissModeOnDrag;
    [self.tableView registerClass:UITableViewCell.class forCellReuseIdentifier:@"App"];
    [self reload];
}

- (void)cancel {
    [self dismissViewControllerAnimated:YES completion:nil];
}

- (void)toggleBackups {
    if (_loading || _inspecting || _documentName.length) return;
    _showBackups = !_showBackups;
    self.navigationItem.prompt = nil;
    _toggle.title = _showBackups ? (_english ? @"Installed" : @"已安装") : (_english ? @"Backups" : @"备份");
    self.title = [self catalogTitle];
    _searchBar.text = @"";
    _searchBar.placeholder = _showBackups ? (_english ? @"Name or version" : @"应用名称或版本")
                                         : (_english ? @"Name or bundle ID" : @"应用名称或标识符");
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
    NSMutableArray *matches = [NSMutableArray array];
    for (MacWSInstalledApp *app in _apps) {
        if ([app matchesQuery:query]) [matches addObject:app];
    }
    _results = [matches copy];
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
        return _english ? @"Select a version to restore it. Remove the installed copy first. Backups use disk space in ~/.macpad-library."
                        : @"点选版本即可恢复。如果已安装同名应用，请先移除。备份仍占用储存空间，存放在 /Users/mobile/.macpad-library。";
    }
    if (!_apps) return _english ? @"Reading application folders…" : @"正在读取应用目录…";
    if (!_apps.count) return _english
        ? @"No apps found. Choose Install App in Control Center."
        : @"未找到应用。请在控制中心选择「安装应用」。";
    if (!_results.count) return _english ? @"No matching apps." : @"没有匹配的应用。";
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
    content.secondaryText = app.guestPath;
    content.secondaryTextProperties.numberOfLines = 0;
    content.image = [UIImage systemImageNamed:@"app"];
    cell.contentConfiguration = content;
    cell.accessoryType = UITableViewCellAccessoryDetailButton;
    cell.accessibilityIdentifier = app.guestPath;
    return cell;
}

- (void)tableView:(UITableView *)tableView accessoryButtonTappedForRowWithIndexPath:(NSIndexPath *)indexPath {
    if (_loading || _inspecting || _showBackups || (NSUInteger)indexPath.row >= _results.count) return;
    NSString *path = _results[indexPath.row].guestPath;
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
        [picker showApp:path summary:summary receipt:receipt];
    });
}

- (void)showApp:(NSString *)path summary:(NSString *)summary receipt:(NSString *)receipt {
    BOOL restore = _showBackups;
    BOOL managed = !_documentName.length && receipt.length == 32 &&
        [path.stringByDeletingLastPathComponent isEqualToString:@"/Users/mobile/Applications"];
    NSString *note = @"";
    if (managed && restore)
        note = _english ? @"Restore the app to its original location? Existing apps will be preserved."
                        : @"恢复到原来的位置？不会覆盖已有应用。";
    else if (managed)
        note = _english ? @"Save your work and quit before removing. The backup still uses disk space. Documents and settings stay in place."
                        : @"移除前请保存文稿并退出应用。应用将移至「备份」，仍占用储存空间。文稿和设置会保留。";
    UIAlertController *report = [UIAlertController alertControllerWithTitle:path.lastPathComponent
        message:[NSString stringWithFormat:@"%@\n\n%@%@%@", summary, path, note.length ? @"\n\n" : @"", note]
        preferredStyle:UIAlertControllerStyleAlert];
    if (managed) {
        NSString *title = restore ? (_english ? @"Restore" : @"恢复") : (_english ? @"Move to Backups" : @"移至备份");
        [report addAction:[UIAlertAction actionWithTitle:title
            style:restore ? UIAlertActionStyleDefault : UIAlertActionStyleDestructive
            handler:^(__unused UIAlertAction *action) {
                [self moveApp:path receipt:receipt restore:restore];
            }]];
    }
    [report addAction:[UIAlertAction actionWithTitle:_english ? @"Done" : @"完成"
        style:UIAlertActionStyleCancel handler:nil]];
    [self presentViewController:report animated:YES completion:nil];
}

- (void)moveApp:(NSString *)path receipt:(NSString *)receipt restore:(BOOL)restore {
    if (_inspecting || _loading || _documentName.length || restore != _showBackups) return;
    [self setLoading:YES];
    self.navigationItem.leftBarButtonItem.enabled = NO;
    self.navigationController.modalInPresentation = YES;
    self.title = _english ? @"Checking copy…" : @"正在核对应用…";
    MacWSMoveLibraryApp(path, receipt, restore, ^(NSDictionary *result) {
        [self setLoading:NO];
        self.navigationItem.leftBarButtonItem.enabled = YES;
        self.navigationController.modalInPresentation = NO;
        self.title = [self catalogTitle];
        if ([result[@"path"] isEqual:path] && [result[@"receipt"] isEqual:receipt] &&
            [result[restore ? @"restored" : @"removed"] isEqual:@YES]) {
            self.navigationItem.prompt = restore ? (self->_english ? @"Restored" : @"已恢复") :
                (self->_english ? @"Moved to Backups" : @"已移至备份");
            [self reload];
        } else {
            self->_libraryError = result[@"error"] ?:
                (self->_english ? @"Check Installed Apps and Backups." : @"请检查已安装应用和备份。");
            self.navigationItem.prompt = self->_libraryError;
            [self.tableView reloadData];
        }
    });
}

- (void)tableView:(UITableView *)tableView didSelectRowAtIndexPath:(NSIndexPath *)indexPath {
    if (_loading || _inspecting || !_open) return;
    if (_showBackups) {
        if ((NSUInteger)indexPath.row >= _backupResults.count) return;
        NSDictionary *row = _backupResults[indexPath.row];
        UITableViewCell *cell = [tableView cellForRowAtIndexPath:indexPath];
        if (![row[@"receipt"] isEqual:cell.accessibilityIdentifier]) return;
        [tableView deselectRowAtIndexPath:indexPath animated:NO];
        [self showApp:row[@"path"] summary:row[@"version"] receipt:row[@"receipt"]];
        return;
    }
    if ((NSUInteger)indexPath.row >= _results.count) return;
    NSString *path = _results[indexPath.row].guestPath;
    // A filter or refresh may have replaced the row during the gesture.
    UITableViewCell *cell = [tableView cellForRowAtIndexPath:indexPath];
    if (![path isEqualToString:cell.accessibilityIdentifier]) return;
    void (^open)(NSString *) = _open;
    _open = nil;
    [tableView deselectRowAtIndexPath:indexPath animated:NO];
    [self dismissViewControllerAnimated:YES completion:^{ open(path); }];
}
@end
