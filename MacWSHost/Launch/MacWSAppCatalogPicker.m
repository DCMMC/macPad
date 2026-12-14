#import "MacWSAppCatalogPicker.h"
#import "MacWSAppCatalog.h"

@interface MacWSAppCatalogPicker () <UISearchBarDelegate>
@end

@implementation MacWSAppCatalogPicker {
    BOOL _english;
    UISearchBar *_searchBar;
    NSArray<MacWSInstalledApp *> *_apps;
    NSArray<MacWSInstalledApp *> *_results;
    void (^_open)(NSString *);
}

+ (void)presentFrom:(UIViewController *)presenter
              query:(NSString *)query
            english:(BOOL)english
               open:(void (^)(NSString *guestPath))open {
    MacWSAppCatalogPicker *picker = [[self alloc] initWithStyle:UITableViewStyleInsetGrouped];
    picker->_english = english;
    picker->_open = [open copy];
    picker->_searchBar = [UISearchBar new];
    picker->_searchBar.text = query;
    UINavigationController *navigation = [[UINavigationController alloc]
        initWithRootViewController:picker];
    navigation.modalPresentationStyle = UIModalPresentationFormSheet;
    [presenter presentViewController:navigation animated:YES completion:nil];
}

- (void)viewDidLoad {
    [super viewDidLoad];
    self.title = _english ? @"Installed Apps" : @"已安装应用";
    self.navigationItem.leftBarButtonItem = [[UIBarButtonItem alloc]
        initWithBarButtonSystemItem:UIBarButtonSystemItemCancel
                             target:self action:@selector(cancel)];
    self.navigationItem.rightBarButtonItem = [[UIBarButtonItem alloc]
        initWithBarButtonSystemItem:UIBarButtonSystemItemRefresh
                             target:self action:@selector(reload)];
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

- (void)reload {
    self.navigationItem.rightBarButtonItem.enabled = NO;
    _apps = nil;
    [self filter];
    __weak typeof(self) weakSelf = self;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        NSArray *apps = MacWSReadInstalledApps(@"/var/mnt/rootfs");
        dispatch_async(dispatch_get_main_queue(), ^{
            MacWSAppCatalogPicker *picker = weakSelf;
            if (!picker) return;
            picker->_apps = apps;
            picker.navigationItem.rightBarButtonItem.enabled = YES;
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
    return (NSInteger)_results.count;
}

- (UITableViewCell *)tableView:(UITableView *)tableView
         cellForRowAtIndexPath:(NSIndexPath *)indexPath {
    UITableViewCell *cell = [tableView dequeueReusableCellWithIdentifier:@"App" forIndexPath:indexPath];
    MacWSInstalledApp *app = _results[indexPath.row];
    UIListContentConfiguration *content = [UIListContentConfiguration subtitleCellConfiguration];
    content.text = app.name;
    content.secondaryText = app.guestPath;
    content.secondaryTextProperties.numberOfLines = 0;
    content.image = [UIImage systemImageNamed:@"app"];
    cell.contentConfiguration = content;
    cell.accessibilityIdentifier = app.guestPath;
    return cell;
}

- (void)tableView:(UITableView *)tableView didSelectRowAtIndexPath:(NSIndexPath *)indexPath {
    if ((NSUInteger)indexPath.row >= _results.count || !_open) return;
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
