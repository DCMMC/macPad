#import "MacWSControlCenter.h"
#import "MacWSControlStyle.h"
#import "MacWSSessionCheck.h"
#import "MacWSAppCatalog.h"

typedef NS_ENUM(NSInteger, ControlPage) { Apps, Controls, System };

static NSString *MacWSLocalizedPhase(NSString *phase, BOOL english) {
    if (!english || phase.length == 0) return phase;
    static NSDictionary<NSString *, NSString *> *translations;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        translations = @{
            @"就绪": @"Ready",
            @"操作失败": @"Operation Failed",
            @"检查并修复启动环境…": @"Checking and repairing the environment…",
            @"等待 WindowServer、触控与窗口流…": @"Waiting for WindowServer, touch, and window streaming…",
            @"停止 macOS GUI…": @"Stopping the macOS GUI…",
            @"停止工作区并修复启动环境…": @"Stopping and repairing the workspace…",
            @"重新签名并恢复信任缓存…": @"Re-signing and restoring the trust cache…",
            @"执行安全恢复…": @"Running safe recovery…",
            @"启动 macOS 应用…": @"Launching a macOS app…",
            @"启动 macOS 路径…": @"Launching a macOS path…",
            @"正在验证系统设置扩展运行时…": @"Verifying System Settings extensions…",
            @"正在增量更新系统设置依赖…": @"Updating System Settings dependencies…",
            @"正在完整修复系统设置扩展…": @"Fully repairing System Settings extensions…",
            @"请求刷新共享帧…": @"Requesting a display refresh…",
            @"安全保护已触发": @"Safety protection triggered",
            @"正在生成启动配置…": @"Generating startup configuration…",
            @"正在清理旧的服务状态…": @"Cleaning previous service state…",
            @"正在准备应用运行环境…": @"Preparing the application runtime…",
            @"正在验证图形启动条件…": @"Validating graphics startup requirements…",
            @"正在启动安全保护…": @"Starting safety protection…",
            @"正在启动 macOS 系统服务…": @"Starting macOS system services…",
            @"正在等待第一帧画面…": @"Waiting for the first frame…",
            @"macOS 工作区已就绪": @"macOS workspace is ready",
        };
    });
    return translations[phase] ?: phase;
}

@implementation MacWSControlCenter {
    MacWSControlState _workspace;
    BOOL _english, _keyboardActive, _controlsEnabled;
    NSUInteger _windowCount;
    UIButton *_close, *_primary, *_menuBarButton, *_closeWindowButton, *_toggleButton;
    UIButton *_installedAppsButton, *_installAppButton, *_openDocumentButton, *_keyboardButton;
    UIButton *_resetZoomButton, *_retryStartupButton, *_repairDesktopButton, *_checkButton;
    UILabel *_checkResult;
    NSDictionary<NSString *, UIButton *> *_applicationButtons;
    UILabel *_state, *_serviceLabel, *_phaseLabel, *_statusLabel, *_interopLabel;
    UILabel *_noticeLabel, *_startupLogSectionLabel, *_applicationsSectionLabel;
    NSString *_lastStatusError;
    BOOL _showingStatusError;
    UILabel *_languageSectionLabel, *_touchSectionLabel, *_displaySectionLabel, *_zoomSectionLabel;
    UIView *_dot;
    UISegmentedControl *_tabs, *_languageControl;
    NSArray<UIStackView *> *_pages;
    UIScrollView *_scroll;
    UIStackView *_body;
    UITextView *_logsView;
}

- (instancetype)initWithTarget:(id<MacWSControlCenterActions>)target {
    if (!(self = [super initWithEffect:[UIBlurEffect effectWithStyle:UIBlurEffectStyleSystemMaterial]]))
        return nil;
    self.translatesAutoresizingMaskIntoConstraints = NO;
    self.layer.cornerRadius = 22;
    self.layer.cornerCurve = kCACornerCurveContinuous;
    self.clipsToBounds = YES;
    self.contentView.backgroundColor = UIColor.clearColor;
    self.layer.borderWidth = 0.5;
    self.layer.borderColor = [UIColor.separatorColor
        colorWithAlphaComponent:0.35].CGColor;
    _toggleButton = [UIButton buttonWithType:UIButtonTypeSystem];
    [_toggleButton addTarget:target action:@selector(showControls) forControlEvents:UIControlEventTouchUpInside];
    _toggle = MacWSControlToggle(_toggleButton);
    _close = MacWSControlButton(target, @selector(hideControls), @"xmark", NO);
    [_close.widthAnchor constraintEqualToConstant:44].active = YES;
    [_close.heightAnchor constraintEqualToConstant:44].active = YES;
    _primary = MacWSControlButton(target, @selector(primaryAction), @"play.fill", YES);
    [_primary.heightAnchor constraintGreaterThanOrEqualToConstant:48].active = YES;
    _noticeLabel = MacWSControlLabel(@"", [UIFont preferredFontForTextStyle:UIFontTextStyleFootnote],
                                     UIColor.systemCyanColor);
    _noticeLabel.hidden = YES;
    _pages = @[[self appsPage:target], [self controlsPage:target], [self systemPage:target]];
    _tabs = [[UISegmentedControl alloc] initWithItems:@[@"", @"", @""]];
    _tabs.accessibilityIdentifier = @"control-pages";
    _tabs.selectedSegmentIndex = Apps;
    [_tabs addTarget:self action:@selector(changePage) forControlEvents:UIControlEventValueChanged];
    _scroll = [UIScrollView new];
    _scroll.keyboardDismissMode = UIScrollViewKeyboardDismissModeOnDrag;
    _scroll.contentInsetAdjustmentBehavior = UIScrollViewContentInsetAdjustmentNever;
    _body = MacWSControlColumn(@[_noticeLabel, _pages[Apps]], 12);
    _body.translatesAutoresizingMaskIntoConstraints = NO;
    _body.layoutMarginsRelativeArrangement = YES;
    _body.layoutMargins = UIEdgeInsetsMake(0, 0, 18, 0);
    [_scroll addSubview:_body];
    UIStackView *shell = MacWSControlColumn(@[[self header], _tabs, _scroll], 14);
    shell.translatesAutoresizingMaskIntoConstraints = NO;
    [self.contentView addSubview:shell];
    [NSLayoutConstraint activateConstraints:@[
        [shell.leadingAnchor constraintEqualToAnchor:self.contentView.leadingAnchor constant:16],
        [shell.trailingAnchor constraintEqualToAnchor:self.contentView.trailingAnchor constant:-16],
        [shell.topAnchor constraintEqualToAnchor:self.contentView.topAnchor constant:16],
        [shell.bottomAnchor constraintEqualToAnchor:self.contentView.bottomAnchor],
        [_body.leadingAnchor constraintEqualToAnchor:_scroll.contentLayoutGuide.leadingAnchor],
        [_body.trailingAnchor constraintEqualToAnchor:_scroll.contentLayoutGuide.trailingAnchor],
        [_body.topAnchor constraintEqualToAnchor:_scroll.contentLayoutGuide.topAnchor],
        [_body.bottomAnchor constraintEqualToAnchor:_scroll.contentLayoutGuide.bottomAnchor],
        [_body.widthAnchor constraintEqualToAnchor:_scroll.frameLayoutGuide.widthAnchor],
    ]];
    [self updateState];
    return self;
}

- (void)installInView:(UIView *)view topAnchor:(NSLayoutYAxisAnchor *)top {
    [view addSubview:self];
    [view addSubview:_toggle];
    UILayoutGuide *safe = view.safeAreaLayoutGuide;
    NSLayoutConstraint *responsiveWidth = [self.widthAnchor
        constraintEqualToAnchor:safe.widthAnchor multiplier:0.92];
    responsiveWidth.priority = 999;
    [NSLayoutConstraint activateConstraints:@[
        [self.leadingAnchor constraintEqualToAnchor:safe.leadingAnchor constant:12],
        [self.topAnchor constraintEqualToAnchor:top constant:12],
        [self.bottomAnchor constraintEqualToAnchor:safe.bottomAnchor constant:-12],
        [self.widthAnchor constraintLessThanOrEqualToConstant:420],
        responsiveWidth,
        [_toggle.trailingAnchor constraintEqualToAnchor:
            safe.trailingAnchor constant:-6],
        [_toggle.topAnchor constraintEqualToAnchor:
            safe.topAnchor constant:1],
        [_toggle.widthAnchor constraintEqualToConstant:38],
        [_toggle.heightAnchor constraintEqualToConstant:22],
    ]];
}

- (UIStackView *)header {
    UIImageView *icon = [[UIImageView alloc] initWithImage:
        [UIImage systemImageNamed:@"rectangle.on.rectangle.angled"]];
    icon.contentMode = UIViewContentModeCenter;
    icon.tintColor = UIColor.whiteColor;
    icon.backgroundColor = UIColor.systemIndigoColor;
    icon.layer.cornerRadius = 12;
    icon.layer.cornerCurve = kCACornerCurveContinuous;
    [icon.widthAnchor constraintEqualToConstant:44].active = YES;
    [icon.heightAnchor constraintEqualToConstant:44].active = YES;
    UILabel *title = [UILabel new];
    title.text = @"macPad";
    title.font = [UIFont systemFontOfSize:23 weight:UIFontWeightBold];
    _dot = [UIView new];
    _dot.layer.cornerRadius = 4;
    [_dot.widthAnchor constraintEqualToConstant:8].active = YES;
    [_dot.heightAnchor constraintEqualToConstant:8].active = YES;
    _state = [UILabel new];
    _state.font = [UIFont preferredFontForTextStyle:UIFontTextStyleFootnote];
    _state.textColor = UIColor.secondaryLabelColor;
    _state.adjustsFontSizeToFitWidth = YES;
    UIStackView *status = [[UIStackView alloc] initWithArrangedSubviews:@[_dot, _state]];
    status.spacing = 6;
    status.alignment = UIStackViewAlignmentCenter;
    UIStackView *header = [[UIStackView alloc] initWithArrangedSubviews:
        @[icon, MacWSControlColumn(@[title, status], 1), _close]];
    header.spacing = 12;
    header.alignment = UIStackViewAlignmentCenter;
    return header;
}

- (UIStackView *)appsPage:(id<MacWSControlCenterActions>)target {
    _appSearchField = MacWSAppSearchField(target);
    _installedAppsButton = MacWSControlButton(target, @selector(showInstalledApps), @"square.grid.2x2", NO);
    _installedAppsButton.accessibilityIdentifier = @"installed-apps";
    _installAppButton = MacWSControlButton(target, @selector(chooseAppInstaller), @"arrow.down.app", YES);
    _installAppButton.accessibilityIdentifier = @"install-app";
    _openDocumentButton = MacWSControlButton(target, @selector(chooseDocument), @"doc", NO);
    _openDocumentButton.accessibilityIdentifier = @"open-document";
    _openDocumentButton.enabled = NO;
    for (UIButton *button in @[_installedAppsButton, _installAppButton, _openDocumentButton])
        [button.heightAnchor constraintGreaterThanOrEqualToConstant:44].active = YES;
    _windowPickerButton = MacWSControlButton(target, @selector(openWindowPicker),
                                            @"macwindow.on.rectangle", NO);
    _closeWindowButton = MacWSControlButton(target, @selector(closeCurrentWindow), @"xmark.square", NO);
    _menuBarButton = MacWSControlButton(target, @selector(openFullscreenWorkspace),
                                       @"arrow.up.left.and.arrow.down.right", NO);
    _applicationsSectionLabel = MacWSSectionTitle();
    UIStackView *shortcuts = [UIStackView new];
    shortcuts.axis = UILayoutConstraintAxisVertical;
    shortcuts.spacing = 10;
    NSMutableDictionary *buttons = [NSMutableDictionary dictionary];
    UIStackView *row = nil;
    for (MacWSAppShortcut *shortcut in MacWSAppShortcuts()) {
        SEL action = shortcut.requiresConfirmation
            ? @selector(confirmCS2OnlineLaunch) : @selector(launchApplication:);
        UIButton *button = MacWSControlButton(target, action, shortcut.symbol, NO);
        MacWSFormatShortcut(button);
        button.accessibilityIdentifier = shortcut.identifier;
        button.enabled = NO;
        buttons[shortcut.identifier] = button;
        if (shortcut.hiddenWhenUnavailable) {
            button.hidden = YES;
            [shortcuts addArrangedSubview:button];
            row = nil;
            continue;
        }
        if (!row || row.arrangedSubviews.count == 2) {
            row = [UIStackView new];
            row.distribution = UIStackViewDistributionFillEqually;
            row.spacing = 8;
            [shortcuts addArrangedSubview:row];
        }
        [row addArrangedSubview:button];
    }
    _applicationButtons = [buttons copy];
    return MacWSControlColumn(@[_appSearchField, MacWSControlPair(_installedAppsButton, _installAppButton),
                                _openDocumentButton,
                                MacWSControlPair(_windowPickerButton, _menuBarButton),
                                _applicationsSectionLabel, shortcuts, _closeWindowButton], 10);
}

- (UIStackView *)controlsPage:(id<MacWSControlCenterActions>)target {
    _keyboardButton = MacWSControlButton(target, @selector(keyboardAction), @"keyboard", NO);
    _resetZoomButton = MacWSControlButton(target, @selector(resetZoomAction), @"arrow.counterclockwise", NO);
    _languageSectionLabel = MacWSSectionTitle();
    _touchSectionLabel = MacWSSectionTitle();
    _displaySectionLabel = MacWSSectionTitle();
    _zoomSectionLabel = MacWSSectionTitle();
    _inputModeControl = [[UISegmentedControl alloc]
        initWithItems:@[@"直接触控", @"精确触控板", @"游戏视角"]];
    [_inputModeControl addTarget:target action:@selector(inputModeChanged:)
                forControlEvents:UIControlEventValueChanged];

    _densityControl = [[UISegmentedControl alloc]
        initWithItems:@[@"Retina 标准", @"Retina 放大"]];
    [_densityControl addTarget:target action:@selector(densityChanged:)
               forControlEvents:UIControlEventValueChanged];

    _zoomScaleControl = [[UISegmentedControl alloc]
        initWithItems:@[@"双指双击 1.5×", @"双指双击 2.0×"]];
    [_zoomScaleControl addTarget:target action:@selector(zoomScaleChanged:)
                 forControlEvents:UIControlEventValueChanged];
    _languageControl = [[UISegmentedControl alloc]
        initWithItems:@[@"中文", @"English"]];
    [_languageControl addTarget:target action:@selector(languageChanged:)
               forControlEvents:UIControlEventValueChanged];
    return MacWSControlColumn(@[_touchSectionLabel, _inputModeControl, _keyboardButton,
                                _displaySectionLabel, _densityControl, _zoomSectionLabel,
                                _zoomScaleControl, _resetZoomButton, _languageSectionLabel,
                                _languageControl], 14);
}

- (UIStackView *)systemPage:(id<MacWSControlCenterActions>)target {
    _serviceLabel = MacWSControlLabel(@"正在连接 root 控制服务…",
        [UIFont monospacedSystemFontOfSize:12 weight:UIFontWeightSemibold],
        UIColor.systemOrangeColor);
    _phaseLabel = MacWSControlLabel(@"打开 App 后会自动检查重启恢复状态",
        [UIFont preferredFontForTextStyle:UIFontTextStyleFootnote],
        UIColor.secondaryLabelColor);

    UIStackView *serviceCard = [[UIStackView alloc]
        initWithArrangedSubviews:@[_serviceLabel, _phaseLabel]];
    serviceCard.axis = UILayoutConstraintAxisVertical;
    serviceCard.spacing = 5;
    serviceCard.layoutMargins = UIEdgeInsetsMake(12, 13, 12, 13);
    serviceCard.layoutMarginsRelativeArrangement = YES;
    serviceCard.backgroundColor = [UIColor.secondarySystemFillColor colorWithAlphaComponent:0.48];
    serviceCard.layer.cornerRadius = 12;
    _repairDesktopButton = MacWSControlButton(target, @selector(repairDesktopAction),
                                              @"arrow.clockwise.circle", NO);
    _repairDesktopButton.accessibilityIdentifier = @"repair-desktop";
    _checkButton = MacWSControlButton(target, @selector(checkSessionAction), @"stethoscope", NO);
    _checkButton.accessibilityIdentifier = @"check-session";
    [_checkButton.heightAnchor constraintGreaterThanOrEqualToConstant:44].active = YES;
    _checkResult = MacWSControlLabel(@"", [UIFont preferredFontForTextStyle:UIFontTextStyleFootnote],
                                    UIColor.labelColor);
    _checkResult.accessibilityIdentifier = @"check-session-results";
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    [center addObserver:self selector:@selector(sessionCheckChanged:) name:MacWSSessionCheckDidChange object:nil];
    [center addObserver:self selector:@selector(sessionCheckChanged:)
                   name:NSProcessInfoThermalStateDidChangeNotification object:nil];
    _startupLogSectionLabel = MacWSSectionTitle();
    _startupLogSectionLabel.hidden = YES;
    _retryStartupButton = MacWSControlButton(target, @selector(retryStartupAction), @"arrow.clockwise", YES);
    _retryStartupButton.hidden = YES;
    _statusLabel = MacWSControlLabel(@"画面：正在连接 WindowServer 共享帧…",
        [UIFont monospacedSystemFontOfSize:12 weight:UIFontWeightRegular], UIColor.secondaryLabelColor);
    UIFont *detail = [UIFont monospacedSystemFontOfSize:11 weight:UIFontWeightRegular];
    _inputLabel = MacWSControlLabel(@"触控：等待桥接服务", detail, UIColor.systemCyanColor);
    _interopLabel = MacWSControlLabel(@"互操作：等待 macOS 剪贴板与文件桥", detail, UIColor.systemIndigoColor);
    _logsView = [UITextView new];
    _logsView.editable = NO;
    _logsView.selectable = YES;
    _logsView.backgroundColor = [UIColor.blackColor colorWithAlphaComponent:0.35];
    _logsView.textColor = UIColor.systemGreenColor;
    _logsView.font = [UIFont monospacedSystemFontOfSize:10 weight:UIFontWeightRegular];
    _logsView.layer.cornerRadius = 10;
    _logsView.textContainerInset = UIEdgeInsetsMake(10, 10, 10, 10);
    _logsView.hidden = YES;
    _logsView.accessibilityLabel = @"macPad 启动日志";
    NSLayoutConstraint *logHeight = [_logsView.heightAnchor constraintEqualToConstant:220];
    logHeight.priority = UILayoutPriorityRequired - 1;
    logHeight.active = YES;
    return MacWSControlColumn(@[serviceCard, _checkButton, _checkResult, _repairDesktopButton, _retryStartupButton,
                                _startupLogSectionLabel, _logsView, _statusLabel,
                                _inputLabel, _interopLabel], 12);
}

- (void)sessionCheckChanged:(NSNotification *)notification {
    if (!NSThread.isMainThread) {
        dispatch_async(dispatch_get_main_queue(), ^{ [self updateSessionCheck]; });
        return;
    }
    [self updateSessionCheck];
}

- (void)updateSessionCheck {
    _checkButton.enabled = _controlsEnabled && [MacWSSessionCheck canStartInState:_workspace];
    BOOL wait = ![MacWSSessionCheck isRunning] && _workspace.running &&
        NSProcessInfo.processInfo.thermalState != NSProcessInfoThermalStateNominal;
    NSString *title = wait ? (_english ? @"Let iPad cool down" : @"请等待 iPad 降温")
                           : (_english ? @"Compatibility Check…" : @"兼容性自检…");
    MacWSSetButton(_checkButton, title, wait ? @"thermometer" : @"stethoscope");
    NSString *summary = [MacWSSessionCheck summaryForEnglish:_english];
    _checkResult.hidden = !summary.length;
    _checkResult.text = summary;
}

- (void)showSystem {
    if (_tabs.selectedSegmentIndex == System) return;
    _tabs.selectedSegmentIndex = System;
    [self changePage];
}

- (void)changePage {
    [self endEditing:YES];
    // Keep controls alive but detach inactive stacks. Hiding an entire page
    // would impose a zero-height constraint on its fixed-height children.
    [_body.arrangedSubviews.lastObject removeFromSuperview];
    [_body addArrangedSubview:_pages[_tabs.selectedSegmentIndex]];
    [self updateState];
    [_scroll setContentOffset:CGPointZero animated:NO];
    UIAccessibilityPostNotification(UIAccessibilityLayoutChangedNotification, _tabs);
}

- (void)setEnglish:(BOOL)english {
    _english = english;
    _close.accessibilityLabel = english ? @"Close Control Center" : @"关闭控制中心";
    [_tabs setTitle:english ? @"Apps" : @"应用" forSegmentAtIndex:Apps];
    [_tabs setTitle:english ? @"Controls" : @"操控" forSegmentAtIndex:Controls];
    [_tabs setTitle:english ? @"System" : @"系统" forSegmentAtIndex:System];
    _languageControl.selectedSegmentIndex = english ? 1 : 0;
    _toggleButton.accessibilityLabel = english
        ? @"macPad Control Center" : @"macPad 控制中心";
    _languageSectionLabel.text = (english ? @"LANGUAGE" : @"语言");
    _touchSectionLabel.text = (english ? @"TOUCH MODE" : @"触摸方式");
    _displaySectionLabel.text = (english ? @"DISPLAY DENSITY" : @"显示密度");
    _applicationsSectionLabel.text = (english ? @"QUICK LAUNCH" : @"快速启动");
    _zoomSectionLabel.text = (english ? @"ZOOM VIEW" : @"放大视角");
    _startupLogSectionLabel.text = english
        ? @"STARTUP LOG (LIVE)" : @"启动日志（实时）";
    [_inputModeControl setTitle:(english ? @"Direct Touch" : @"直接触控")
              forSegmentAtIndex:0];
    [_inputModeControl setTitle:(english ? @"Precision Trackpad" : @"精确触控板")
              forSegmentAtIndex:1];
    [_inputModeControl setTitle:(english ? @"Game Camera" : @"游戏视角")
              forSegmentAtIndex:2];
    NSArray *density = english
        ? @[@"Retina Standard", @"Retina Larger"]
        : @[@"Retina 标准", @"Retina 放大"];
    NSArray *zoom = english ? @[@"Two-Finger Double-Tap 1.5×",
                                @"Two-Finger Double-Tap 2.0×"]
                            : @[@"双指双击 1.5×", @"双指双击 2.0×"];
    for (NSInteger index = 0; index < 2; index++)
        [_densityControl setTitle:density[(NSUInteger)index]
                forSegmentAtIndex:index];
    for (NSInteger index = 0; index < 2; index++)
        [_zoomScaleControl setTitle:zoom[(NSUInteger)index]
                  forSegmentAtIndex:index];

    for (MacWSAppShortcut *shortcut in MacWSAppShortcuts()) {
        MacWSSetButton(_applicationButtons[shortcut.identifier],
                       [shortcut titleForEnglish:english], shortcut.symbol);
    }
    MacWSSetButton(_installedAppsButton, english ? @"Installed Apps" : @"已安装应用", @"square.grid.2x2");
    MacWSSetButton(_installAppButton, english ? @"Install App…" : @"安装应用…", @"arrow.down.app");
    MacWSSetButton(_openDocumentButton, english ? @"Open Document…" : @"打开文稿…", @"doc");
    MacWSSetButton(_repairDesktopButton, english ? @"Repair Desktop" : @"修复桌面", @"arrow.clockwise.circle");
    [self updateSessionCheck];
    MacWSSetButton(_closeWindowButton, english ? @"Close This macOS Window" : @"关闭此 macOS 窗口", @"xmark.square");
    MacWSSetButton(_resetZoomButton, english ? @"Exit Zoom View" : @"退出放大视角", @"arrow.counterclockwise");
    MacWSSetButton(_retryStartupButton, english ? @"Try Starting Again" : @"重新尝试启动", @"arrow.clockwise");
    _logsView.accessibilityLabel = english ? @"macPad Startup Log" : @"macPad 启动日志";
    _appSearchField.placeholder = english
        ? @"Search apps or enter an absolute macOS path"
        : @"搜索应用或输入 macOS 绝对路径";
    [self setKeyboardActive:_keyboardActive];
    [self setWindowCount:_windowCount];
    [self updatePrimaryButtonWithPhase:nil];
    [self updateState];
}

- (void)setKeyboardActive:(BOOL)active {
    _keyboardActive = active;
    MacWSSetButton(_keyboardButton,
                   active ? (_english ? @"Hide Software Keyboard" : @"收起虚拟键盘")
                          : (_english ? @"Open Software Keyboard" : @"打开虚拟键盘"),
                   active ? @"keyboard.chevron.compact.down" : @"keyboard");
}

- (void)setWindowCount:(NSUInteger)count {
    _windowCount = count;
    NSString *title = _english ? @"Windows" : @"窗口列表";
    if (count) title = [NSString stringWithFormat:@"%@ · %lu", title, (unsigned long)count];
    MacWSSetButton(_windowPickerButton, title, @"macwindow.on.rectangle");
}

- (void)setFullscreen:(BOOL)fullscreen hasWindow:(BOOL)hasWindow {
    MacWSSetButton(_menuBarButton,
                   fullscreen ? (_english ? @"Window Mode" : @"窗口模式")
                              : (_english ? @"Full Screen" : @"全屏桌面"),
                   fullscreen ? @"arrow.down.right.and.arrow.up.left"
                              : @"arrow.up.left.and.arrow.down.right");
    _closeWindowButton.hidden = fullscreen || !hasWindow;
    _closeWindowButton.enabled = _menuBarButton.enabled && !_closeWindowButton.hidden;
}

- (void)setControlsEnabled:(BOOL)enabled {
    if (_controlsEnabled != enabled) {
        _controlsEnabled = enabled;
        [self updateSessionCheck];
    }
    _primary.enabled = enabled;
    _repairDesktopButton.enabled = enabled;
    _windowPickerButton.enabled = enabled;
    _closeWindowButton.enabled = enabled && !_closeWindowButton.hidden;
    _menuBarButton.enabled = enabled;
    _inputModeControl.enabled = enabled;
    _densityControl.enabled = enabled;
    _zoomScaleControl.enabled = enabled;
    _resetZoomButton.enabled = enabled;
    _retryStartupButton.enabled = enabled;
    _appSearchField.enabled = enabled;
    if (!enabled) {
        _installedAppsButton.enabled = NO;
        _installAppButton.enabled = NO;
        _openDocumentButton.enabled = NO;
        for (UIButton *button in _applicationButtons.objectEnumerator) button.enabled = NO;
    }
}

- (void)setDisplayStatus:(NSString *)status {
    _statusLabel.text = [(_english ? @"Display · " : @"画面：") stringByAppendingString:status];
}

- (void)setInteropStatus:(NSString *)status connected:(BOOL)connected {
    _interopLabel.text = [(_english ? @"Interop · " : @"互操作：") stringByAppendingString:status];
    _interopLabel.textColor = connected ? UIColor.systemGreenColor : UIColor.systemOrangeColor;
}

- (void)setNotice:(NSString *)notice success:(BOOL)success {
    _showingStatusError = NO;
    _noticeLabel.hidden = notice.length == 0;
    _noticeLabel.text = notice;
    _noticeLabel.textColor = success ? UIColor.systemGreenColor : UIColor.systemOrangeColor;
}

- (void)updateStatusNotice:(NSDictionary *)reply {
    // Other Scenes and document opens can resolve a launch failure. A
    // partial reply or a disconnected service cannot confirm recovery.
    NSString *error = reply[@"last_error"];
    if ([reply[@"connection_error"] boolValue] || ![error isKindOfClass:NSString.class]) return;
    if (!error.length) {
        _lastStatusError = nil;
        if (_showingStatusError) [self setNotice:@"" success:YES];
        return;
    }

    // Repeated status polls must not overwrite a newer local message.
    // An actual failed operation may report the same error again.
    BOOL failedOperation = [reply[@"ok"] isEqual:@NO];
    BOOL safetyTrip = [reply[@"safety_trip"] isEqual:error] && ![reply[@"windowserver_running"] boolValue];
    if ([_lastStatusError isEqualToString:error] && !failedOperation && !safetyTrip) return;
    _lastStatusError = [error copy];
    [self setNotice:error success:NO];
    _showingStatusError = YES;
}

- (void)showStartupRequest {
    _retryStartupButton.hidden = YES;
    _startupLogSectionLabel.hidden = NO;
    [self showLog:_english ? @"Requesting startup…" : @"正在请求启动…"];
    [self showSystem];
}

- (BOOL)hideVisibleLog {
    if (_logsView.hidden) return NO;
    _logsView.hidden = YES;
    return YES;
}

- (void)showLog:(NSString *)text {
    _logsView.hidden = NO;
    if ([_logsView.text isEqualToString:text]) return;
    _logsView.text = text;
    if (text.length) [_logsView scrollRangeToVisible:NSMakeRange(text.length - 1, 1)];
}

- (void)applyState:(MacWSControlState)state reply:(NSDictionary *)reply {
    [self updateStatusNotice:reply];
    BOOL changed = state.connected != _workspace.connected || state.busy != _workspace.busy ||
                   state.running != _workspace.running || state.rootReady != _workspace.rootReady;
    _workspace = state;
    if (changed) {
        [self updateState];
        [self updateSessionCheck];
    }
    NSString *phase = reply[@"phase"] ?: reply[@"message"];
    _serviceLabel.text = state.connected
        ? (_english ? @"● Root control service connected" : @"● root 控制服务已连接")
        : (_english ? @"● Root control service offline" : @"● root 控制服务离线");
    _serviceLabel.textColor = state.connected ? UIColor.systemGreenColor : UIColor.systemRedColor;
    _phaseLabel.text = MacWSLocalizedPhase(phase, _english) ?: (_english ? @"Waiting for status" : @"等待状态");
    [self updatePrimaryButtonWithPhase:reply[@"phase"]];
    NSString *startupLog = reply[@"startup_log"] ?: @"";
    BOOL showLog = startupLog.length > 0 || state.retry;
    _startupLogSectionLabel.hidden = !showLog;
    _logsView.hidden = !showLog;
    _retryStartupButton.hidden = !state.retry;
    if (startupLog.length) [self showLog:startupLog];

    BOOL canLaunch = MacWSCanLaunchApp(state);
    for (MacWSAppShortcut *shortcut in MacWSAppShortcuts()) {
        UIButton *button = _applicationButtons[shortcut.identifier];
        BOOL available = [reply[shortcut.availabilityKey] boolValue];
        if (shortcut.hiddenWhenUnavailable) button.hidden = !available;
        button.enabled = canLaunch && available;
    }
    _installedAppsButton.enabled = canLaunch;
    _installAppButton.enabled = canLaunch;
    _openDocumentButton.enabled = canLaunch;
}

- (void)updatePrimaryButtonWithPhase:(NSString *)phase {
    if (_workspace.busy) {
        MacWSSetButton(_primary, _english ? @"Working…" : (phase ?: @"处理中…"), @"hourglass");
    } else if (_workspace.running) {
        MacWSSetButton(_primary, _english ? @"Stop macOS" : @"停止 macOS", @"stop.fill");
    } else if (_workspace.retry) {
        MacWSSetButton(_primary, _english ? @"Try Starting Again" : @"重新尝试启动", @"arrow.clockwise");
    } else {
        MacWSSetButton(_primary, _workspace.rootReady
            ? (_english ? @"Start macOS Workspace" : @"启动 macOS 工作区")
            : (_english ? @"Initialize and Start" : @"初始化并启动"), @"play.fill");
    }
}

- (void)updateState {
    _dot.backgroundColor = !_workspace.connected || _workspace.busy ? UIColor.systemOrangeColor :
        (_workspace.running ? UIColor.systemGreenColor : UIColor.systemGrayColor);
    _state.text = !_workspace.connected ? (_english ? @"Service unavailable" : @"控制服务未连接") :
        _workspace.busy ? (_english ? @"Working…" : @"工作区处理中…") :
        _workspace.running ? (_english ? @"macOS running" : @"macOS 运行中") :
                   (_english ? @"macOS stopped" : @"macOS 已停止");
    // Start and progress stay within reach on every page. Keep Stop away
    // from app shortcuts, and preserve the controller's confirmation flow.
    BOOL show = MacWSShowPrimaryAction(_workspace, _tabs.selectedSegmentIndex == System);
    if (show && !_primary.superview) [_body insertArrangedSubview:_primary atIndex:0];
    if (!show) [_primary removeFromSuperview];
    UIButtonConfiguration *style = [_primary.configuration copy];
    style.baseBackgroundColor = _workspace.running && !_workspace.busy ? UIColor.systemRedColor : UIColor.systemBlueColor;
    _primary.configuration = style;
}
@end
