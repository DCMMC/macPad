#import <AppKit/AppKit.h>
#import "MacWSHOI4Launcher.h"
#import "MacWSHOI4Settings.h"
#import "../include/macws_intel_launch.h"

static NSString *const HOIApps = @"/Users/root/Library/Application Support/Steam/steamapps";
static NSString *const HOIUser = @"/Users/mobile/Documents/Paradox Interactive/Hearts of Iron IV";

static NSTextField *Label(NSView *parent, NSRect frame, NSString *string, CGFloat size,
                          NSFontWeight weight, NSColor *color) {
    NSTextField *label = [NSTextField labelWithString:string];
    label.frame = frame;
    label.font = [NSFont systemFontOfSize:size weight:weight];
    label.textColor = color;
    label.lineBreakMode = NSLineBreakByTruncatingTail;
    [parent addSubview:label];
    return label;
}

@interface HOIList : NSView
@end
@implementation HOIList
- (BOOL)isFlipped { return YES; }
@end

@interface HOIPanel : NSObject <NSWindowDelegate>
@property(strong) NSWindow *window;
@property(strong) HOIProfile *game;
@property(strong) NSPopUpButton *language;
@property(strong) NSSegmentedControl *section;
@property(strong) HOIList *workshopView, *dlcView;
@property(strong) NSScrollView *list;
@property(strong) NSTextField *summary, *status, *version, *hint;
@property(strong) NSButton *play, *confirm;
@property(strong) NSMutableArray<NSButton *> *checks, *dlcChecks;
@end

@implementation HOIPanel
- (NSButton *)button:(NSString *)text frame:(NSRect)frame action:(SEL)action {
    NSButton *b = [NSButton buttonWithTitle:text target:self action:action];
    b.frame = frame;
    b.controlSize = NSControlSizeLarge;
    [self.window.contentView addSubview:b];
    return b;
}

- (void)cancel:(id)sender {
    (void)sender;
    [NSApp stopModalWithCode:NSModalResponseCancel];
}

- (BOOL)windowShouldClose:(NSWindow *)window {
    [self cancel:window];
    return NO;
}

- (NSSet<NSString *> *)selected {
    NSMutableSet *selected = [NSMutableSet set];
    for (NSButton *check in _checks)
        if (check.state == NSControlStateValueOn) [selected addObject:_game.mods[check.tag].file];
    return selected;
}

- (BOOL)hasMismatch {
    for (NSButton *check in _checks)
        if (check.state == NSControlStateValueOn && !_game.mods[check.tag].compatible) return YES;
    return NO;
}

- (NSDictionary<NSString *, NSNumber *> *)dlcChanges {
    NSMutableDictionary *edits = [NSMutableDictionary dictionary];
    for (NSButton *check in _dlcChecks) {
        NSString *file = _game.dlcs[check.tag][@"file"];
        BOOL allowed = check.state == NSControlStateValueOn;
        BOOL wasAllowed = ![_game.load[@"disabled_dlcs"] containsObject:file];
        if (allowed != wasAllowed) edits[file] = @(allowed);
    }
    return edits;
}

- (void)updateSummary {
    if (_section.selectedSegment == 1) {
        NSUInteger disabled = 0;
        for (NSButton *check in _dlcChecks)
            if (check.state == NSControlStateValueOff) ++disabled;
        _summary.stringValue = [NSString stringWithFormat:@"本地 %lu 项    ·    停用 %lu 项",
                                (unsigned long)_dlcChecks.count, (unsigned long)disabled];
        _hint.stringValue = @"勾选允许加载，实际可用内容由 Steam 确认。更改 DLC 可能影响存档。";
    } else {
        _summary.stringValue = [NSString stringWithFormat:@"已安装 %lu 个    ·    选中 %lu 个",
                                (unsigned long)_checks.count, (unsigned long)self.selected.count];
        _hint.stringValue = @"在 Steam 创意工坊订阅或取消订阅，下载完成后刷新列表。";
    }
}

- (void)showSection:(id)sender {
    (void)sender;
    if (!_game) return;
    BOOL dlc = _section.selectedSegment == 1;
    _list.documentView = dlc ? _dlcView : _workshopView;
    [_list setAccessibilityLabel:dlc ? @"本地 DLC" : @"下载完成的模组"];
    [self updateSummary];
}

- (void)selectionChanged:(id)sender {
    // The confirmation belongs to one selection and one Workshop snapshot.
    BOOL mismatch = self.hasMismatch;
    if (sender != _confirm || !mismatch) _confirm.state = NSControlStateValueOff;
    _confirm.hidden = !mismatch;
    _hint.hidden = mismatch;
    _play.enabled = _game && (!mismatch || _confirm.state == NSControlStateValueOn);
    [self updateSummary];
    _status.textColor = NSColor.secondaryLabelColor;
    if (!_game.mods) {
        _status.stringValue = @"工坊清单暂不可用。保留上次模组配置。";
    } else if (mismatch) {
        _status.textColor = NSColor.systemOrangeColor;
        _status.stringValue = _play.enabled ? @"请核对模组依赖，建议备份存档。" :
            @"所选模组可能无法启动或读档，请先勾选上方确认框。";
    } else if (_game.skipped) {
        _status.stringValue = [NSString stringWithFormat:@"有 %lu 个项目缺少有效描述文件。",
                              (unsigned long)_game.skipped];
    } else {
        _status.stringValue = @"开始时保存选择，取消可放弃更改。";
    }
}

- (void)reload:(id)sender {
    (void)sender;
    // Preserve only the user's uncommitted edits. Unchanged items follow
    // the new disk snapshot, including downloads completed since opening.
    NSString *language = _language.selectedItem.representedObject;
    if ([language isEqual:_game.language]) language = nil;
    NSDictionary *dlcEdits = self.dlcChanges;
    NSMutableDictionary<NSString *, NSNumber *> *edits = [NSMutableDictionary dictionary];
    for (NSButton *check in _checks) {
        NSString *file = _game.mods[check.tag].file;
        BOOL selected = check.state == NSControlStateValueOn;
        if (selected != [_game.load[@"enabled_mods"] containsObject:file]) edits[file] = @(selected);
    }
    _play.enabled = NO;
    _confirm.hidden = YES;
    _confirm.state = NSControlStateValueOff;
    _hint.hidden = NO;
    _game = [HOIProfile new];
    NSString *failure = [_game loadSteamApps:HOIApps profile:HOIUser];
    [_language removeAllItems];
    _list.documentView = nil;
    _workshopView = nil;
    _dlcView = nil;
    _checks = [NSMutableArray array];
    _dlcChecks = [NSMutableArray array];
    if (failure) {
        _game = nil;
        _summary.stringValue = @"";
        _version.stringValue = @"";
        _status.stringValue = failure;
        _status.textColor = NSColor.systemRedColor;
        return;
    }
    if (!language || ![[_game.options valueForKey:@"value"] containsObject:language])
        language = _game.language;
    _version.stringValue = [NSString stringWithFormat:@"Steam    /    v%@", _game.version];
    for (NSDictionary *entry in _game.options) {
        NSString *value = entry[@"value"];
        NSString *text = [value isEqual:@"l_simp_chinese"] ? @"简体中文" : entry[@"label"];
        [_language addItemWithTitle:text];
        _language.lastItem.representedObject = value;
        if ([value isEqual:language]) [_language selectItem:_language.lastItem];
    }
    CGFloat width = _list.contentSize.width - 16;
    HOIList *view = [[HOIList alloc] initWithFrame:NSMakeRect(0, 0, width,
        MAX(_list.contentSize.height, 52 * _game.mods.count))];
    if (!_game.mods.count) {
        Label(view, NSMakeRect(18, 20, width - 30, 26), @"暂时没有可用的工坊模组",
              16, NSFontWeightMedium, NSColor.labelColor);
        Label(view, NSMakeRect(18, 52, width - 30, 25),
              @"请先在 Steam 创意工坊订阅，等待下载完成后点击刷新。",
              14, NSFontWeightRegular, NSColor.secondaryLabelColor);
    }
    for (HOIMod *mod in _game.mods) {
        NSInteger row = (NSInteger)_checks.count;
        CGFloat y = row * 52;
        NSButton *check = [NSButton checkboxWithTitle:mod.name target:self action:@selector(selectionChanged:)];
        check.tag = row;
        check.frame = NSMakeRect(15, y + 7, width - 192, 38);
        check.font = [NSFont systemFontOfSize:15 weight:NSFontWeightMedium];
        check.controlSize = NSControlSizeLarge;
        check.lineBreakMode = NSLineBreakByTruncatingTail;
        check.toolTip = [NSString stringWithFormat:@"%@ · %@", mod.name, mod.item];
        BOOL enabled = edits[mod.file] ? edits[mod.file].boolValue :
            [_game.load[@"enabled_mods"] containsObject:mod.file];
        if (enabled) check.state = NSControlStateValueOn;
        [view addSubview:check];
        [_checks addObject:check];
        NSString *detail = !mod.version.length ? @"版本未知" :
            [NSString stringWithFormat:@"%@  %@", mod.compatible ? @"适配" : @"版本不符", mod.version];
        NSTextField *info = Label(view, NSMakeRect(width - 171, y + 16, 163, 22),
            detail, 14, NSFontWeightMedium, mod.compatible ? NSColor.secondaryLabelColor : NSColor.systemOrangeColor);
        info.alignment = NSTextAlignmentRight;
        if (row) {
            NSBox *line = [[NSBox alloc] initWithFrame:NSMakeRect(15, y, width - 22, 1)];
            line.boxType = NSBoxSeparator;
            [view addSubview:line];
        }
    }
    _workshopView = view;
    _dlcView = [[HOIList alloc] initWithFrame:NSMakeRect(0, 0, width,
        MAX(_list.contentSize.height, 44 * _game.dlcs.count))];
    if (!_game.dlcs.count) {
        Label(_dlcView, NSMakeRect(18, 20, width - 30, 26), @"未找到可管理的本地 DLC。保留现有设置。",
              15, NSFontWeightMedium, NSColor.secondaryLabelColor);
    }
    for (NSDictionary *item in _game.dlcs) {
        NSInteger row = (NSInteger)_dlcChecks.count;
        NSString *file = item[@"file"];
        NSButton *check = [NSButton checkboxWithTitle:item[@"name"] target:self
                                                action:@selector(selectionChanged:)];
        check.tag = row;
        check.frame = NSMakeRect(15, row * 44 + 4, width - 120, 36);
        check.font = [NSFont systemFontOfSize:15 weight:NSFontWeightMedium];
        check.controlSize = NSControlSizeLarge;
        check.lineBreakMode = NSLineBreakByTruncatingTail;
        check.toolTip = file;
        BOOL allowed = dlcEdits[file] ? [dlcEdits[file] boolValue] :
            ![_game.load[@"disabled_dlcs"] containsObject:file];
        check.state = allowed ? NSControlStateValueOn : NSControlStateValueOff;
        [_dlcView addSubview:check];
        [_dlcChecks addObject:check];
        NSTextField *code = Label(_dlcView, NSMakeRect(width - 100, row * 44 + 12, 90, 22),
            [item[@"code"] uppercaseString], 14, NSFontWeightMedium, NSColor.secondaryLabelColor);
        code.alignment = NSTextAlignmentRight;
    }
    [self showSection:nil];
    [self selectionChanged:nil];
}

- (void)launch:(id)sender {
    (void)sender;
    if (!_game || !_play.enabled || (self.hasMismatch && _confirm.state != NSControlStateValueOn)) return;
    NSString *language = _language.selectedItem.representedObject;
    NSSet *enabled = self.selected;
    NSDictionary *edits = self.dlcChanges;
    NSString *failure = [_game saveLanguage:language enabled:enabled dlcChanges:edits];
    if (failure) {
        _status.textColor = NSColor.systemRedColor;
        _status.stringValue = failure;
        _status.toolTip = failure;
        return;
    }
    fprintf(stderr, "macPad HOI4 play version=%s language=%s workshop=%lu\n",
            _game.version.UTF8String, language.UTF8String, (unsigned long)enabled.count);
    if (edits.count) fprintf(stderr, "macPad HOI4 DLC changes=%lu\n", (unsigned long)edits.count);
    [NSApp stopModalWithCode:NSModalResponseOK];
}

- (int)run {
    self.window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, 710, 520)
        styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable
        backing:NSBackingStoreBuffered defer:NO];
    _window.title = @"macPad · 钢铁雄心 IV 启动器";
    _window.releasedWhenClosed = NO;
    _window.delegate = self;
    NSView *body = _window.contentView;
    Label(body, NSMakeRect(28, 454, 385, 40), @"钢铁雄心 IV", 28, NSFontWeightBold, NSColor.labelColor);
    self.version = Label(body, NSMakeRect(425, 461, 255, 24), @"", 15, NSFontWeightMedium, NSColor.secondaryLabelColor);
    _version.alignment = NSTextAlignmentRight;
    Label(body, NSMakeRect(30, 402, 145, 27), @"游戏语言", 17, NSFontWeightSemibold, NSColor.labelColor);
    self.language = [[NSPopUpButton alloc] initWithFrame:NSMakeRect(152, 398, 265, 36) pullsDown:NO];
    _language.controlSize = NSControlSizeLarge;
    [_language setAccessibilityLabel:@"游戏语言"];
    [body addSubview:_language];
    self.section = [NSSegmentedControl segmentedControlWithLabels:@[@"Steam 创意工坊", @"DLC"]
        trackingMode:NSSegmentSwitchTrackingSelectOne target:self action:@selector(showSection:)];
    _section.controlSize = NSControlSizeLarge;
    _section.frame = NSMakeRect(27, 335, 245, 38);
    _section.selectedSegment = 0;
    [body addSubview:_section];
    self.summary = Label(body, NSMakeRect(288, 340, 290, 23), @"", 14, NSFontWeightRegular, NSColor.secondaryLabelColor);
    [self button:@"刷新" frame:NSMakeRect(589, 336, 98, 37) action:@selector(reload:)];
    self.list = [[NSScrollView alloc] initWithFrame:NSMakeRect(30, 100, 650, 223)];
    _list.borderType = NSBezelBorder;
    _list.hasVerticalScroller = YES;
    _list.autohidesScrollers = YES;
    [body addSubview:_list];
    self.hint = Label(body, NSMakeRect(31, 69, 655, 22), @"", 13, NSFontWeightRegular, NSColor.secondaryLabelColor);
    // On the guest, constructing NSAlert can block on a synchronous
    // IconServices reply. Keep the explicit decision in this window.
    self.confirm = [NSButton checkboxWithTitle:@"我已了解版本兼容风险，仍要加载所选模组"
        target:self action:@selector(selectionChanged:)];
    _confirm.frame = NSMakeRect(31, 62, 650, 34);
    _confirm.font = [NSFont systemFontOfSize:15 weight:NSFontWeightMedium];
    _confirm.controlSize = NSControlSizeLarge;
    [body addSubview:_confirm];
    self.status = Label(body, NSMakeRect(31, 27, 422, 24), @"", 14, NSFontWeightRegular, NSColor.secondaryLabelColor);
    [self button:@"取消" frame:NSMakeRect(462, 19, 84, 40) action:@selector(cancel:)].keyEquivalent = @"\e";
    self.play = [self button:@"开始游戏" frame:NSMakeRect(551, 19, 136, 40) action:@selector(launch:)];
    _play.keyEquivalent = @"\r";
    [self reload:nil];
    [_window center];
    [_window makeKeyAndOrderFront:nil];
    [NSApp activateIgnoringOtherApps:YES];
    fprintf(stderr, "macPad HOI4 launcher pid=%d window=%ld languages=%ld installed=%lu skipped=%lu\n",
            getpid(), (long)_window.windowNumber, (long)_language.numberOfItems,
            (unsigned long)_checks.count, (unsigned long)_game.skipped);
    NSModalResponse result = [NSApp runModalForWindow:_window];
    [_window orderOut:nil];
    return result == NSModalResponseOK ? 0 : 2;
}
@end

int MacWSHOI4Launcher(void) {
    if (getuid() != 501 || geteuid() != 501 || !HOICanonical(@MACWS_HOI4_EXECUTABLE, NO) ||
        access(MACWS_HOI4_EXECUTABLE, X_OK) || !macws_intel_runtime_available("", true) ||
        macws_intel_image(MACWS_HOI4_EXECUTABLE) != MacWSIntelOpenGL) {
        fprintf(stderr, "macPad HOI4 launcher requires the installed Steam game and Intel runtime\n");
        return 66;
    }
    umask(077);
    [NSApplication sharedApplication];
    [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
    [NSApp finishLaunching];
    return [[HOIPanel new] run];
}
