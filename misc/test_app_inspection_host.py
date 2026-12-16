"""Exercise the actual Foundation report presentation and installer arguments."""
from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HOST = ROOT / "MacWSHost"
LAUNCH = HOST / "Launch"


class AppInspectionHost(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "Requires Foundation")
    def test_read_only_mode_is_separate_from_install_and_failure_does_not_claim_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            fixture = tmp / "helper.py"
            fixture.write_text("""
import json, sys
args = sys.argv[1:]
out = {'args':args}
if args[0] == '--offer-restore':
    out.update(path=args[-1], receipt=args[1], version='1', previous='2',
               vacant=False, replace='a'*64)
elif args[0] == '--replace-restore':
    out.update(path=args[-1], receipt=args[1], version='1', backup='b'*32,
               restored=True, removed=False)
print(json.dumps(out))
""")
            text = (LAUNCH / "MacWSAppInspection.m").read_text()
            text = text.replace('/var/jb/usr/bin/python3', sys.executable)
            text = text.replace('/var/jb/usr/macOS/bin/macws_install_app.py', str(fixture))
            text += r'''
#include <assert.h>
static void TestLibrary(void) {
    NSString *path = @"/Users/mobile/Applications/Two Words.app";
    NSString *receipt = [@"0" stringByPaddingToLength:32 withString:@"0" startingAtIndex:0];
    NSString *token = [@"a" stringByPaddingToLength:64 withString:@"a" startingAtIndex:0];
    NSMutableDictionary *installed = [@{@"alreadyInstalled":@YES, @"installed":@NO,
        @"path":path, @"name":@"Two Words.app", @"receipt":receipt} mutableCopy];
    assert([MacWSInstalledResultPath(installed) isEqual:path]);
    installed[@"update"] = token;
    assert(!MacWSInstalledResultPath(installed));
    [installed removeObjectForKey:@"update"];
    installed[@"licenseReview"] = @{};
    assert(!MacWSInstalledResultPath(installed));
    [installed removeObjectForKey:@"licenseReview"];
    installed[@"path"] = @"/Applications/Two Words.app";
    assert(!MacWSInstalledResultPath(installed));
    installed[@"path"] = @"/Users/mobile/Applications/.stage/Two Words.app";
    assert(!MacWSInstalledResultPath(installed));
    installed[@"path"] = path;
    installed[@"receipt"] = @"invalid";
    assert(!MacWSInstalledResultPath(installed));
    installed[@"installed"] = @YES;
    assert(!MacWSInstalledResultPath(installed));
    [installed removeObjectForKey:@"alreadyInstalled"];
    [installed removeObjectForKey:@"receipt"];
    assert([MacWSInstalledResultPath(installed) isEqual:path]);

    NSMutableDictionary *empty = [@{@"path":path, @"receipt":receipt, @"version":@"1",
        @"vacant":@YES} mutableCopy];
    assert(ValidRestoreOffer(empty, path, receipt));
    empty[@"replace"] = token;
    assert(!ValidRestoreOffer(empty, path, receipt));
    empty[@"vacant"] = @NO;
    assert(!ValidRestoreOffer(empty, path, receipt));
    empty[@"previous"] = @"2";
    assert(ValidRestoreOffer(empty, path, receipt));
    assert(!ValidRestoreOffer(empty, path, @"wrong"));
    assert(!ValidRestoreOffer(empty, @"/Applications/Two Words.app", receipt));
    empty[@"replace"] = token.uppercaseString;
    assert(!ValidRestoreOffer(empty, path, receipt));
    assert(!MoveArguments(path, receipt, YES, @""));
    assert(!MoveArguments(path, receipt, YES, token.uppercaseString));
    assert(!MoveArguments(path, receipt, NO, token));
    assert(!MoveArguments(@"/Applications/Two Words.app", receipt, YES, token));
    NSArray *expected = @[@"--restore", receipt, @"--", path];
    assert([MoveArguments(path, receipt, YES, nil) isEqual:expected]);
    expected = @[@"--remove", receipt, @"--", path];
    assert([MoveArguments(path, receipt, NO, nil) isEqual:expected]);
    NSDictionary *plain = @{@"path":path, @"receipt":receipt, @"restored":@YES, @"removed":@NO};
    assert(ValidMoveResult(plain, path, receipt, YES, nil));
    assert(!ValidMoveResult(plain, path, receipt, YES, token));
    assert(!ValidMoveResult(plain, path, receipt, NO, nil));

    __block BOOL completed = NO;
    MacWSOfferRestore(path, receipt, ^(NSDictionary *offer) {
        assert(NSThread.isMainThread);
        NSArray *args = @[@"--offer-restore", receipt, @"--", path];
        assert([offer[@"args"] isEqual:args]);
        MacWSMoveLibraryApp(path, receipt, YES, offer[@"replace"], ^(NSDictionary *result) {
            assert(NSThread.isMainThread);
            NSArray *commit = @[@"--replace-restore", receipt, token, @"--", path];
            assert([result[@"args"] isEqual:commit]);
            assert(!ValidMoveResult(result, path, receipt, YES, nil));
            assert(!ValidMoveResult(result, path, result[@"backup"], YES, token));
            completed = YES;
        });
    });
    while (!completed) [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.02]];
}

int main(void) { @autoreleasepool {
    TestLibrary();
    NSDictionary *clean = @{@"main":@"matched", @"launch":@"untested",
        @"components":@{@"matched":@4, @"failed":@0, @"unchecked":@0, @"truncated":@NO}};
    assert([CodePageSummary(clean, NO) containsString:@"主程序代码页一致"]);
    assert([CodePageSummary(clean, YES) containsString:@"4 matched"]);
    NSString *zipSummary = MacWSInstallationSummary(@{@"codePages":clean, @"restoredExecutables":@1});
    assert([zipSummary containsString:@"ZIP"]);
    NSString *proposal = MacWSInstallationSummary(@{@"privateFonts":@85, @"update":@"pending"});
    assert([proposal containsString:@"85"]);
    assert(![proposal containsString:@"saved"] && ![proposal containsString:@"已为"]);
    assert(![MacWSInstallationSummary(@{@"codePages":clean}) containsString:@"ZIP"]);
    assert(![CodePageSummary(clean, YES) containsString:@"Review"]);
    NSMutableDictionary *partial = [clean mutableCopy];
    partial[@"components"] = @{@"matched":@2, @"failed":@1, @"unchecked":@1,
        @"truncated":@YES, @"samples":@[@"Helper.xpc", NSNull.null, @"a/b", @"beyond"]};
    NSString *warning = CodePageSummary(partial, YES);
    assert([warning containsString:@"1 mismatched, 1 unchecked"]);
    assert([warning containsString:@"Partial component scan"]);
    assert([warning containsString:@"Helper.xpc"]);
    assert(![warning containsString:@"a/b"] && ![warning containsString:@"beyond"]);
    assert([CodePageSummary(partial, NO) containsString:@"重新获取"]);
    assert([MacWSInstallationSummary(@{@"codePages":partial}) containsString:@"Helper.xpc"]);
    assert(!CodePageSummary(nil, YES).length && !CodePageSummary((id)NSNull.null, NO).length);
    partial[@"components"] = @{@"matched":NSNull.null};
    assert(!CodePageSummary(partial, NO).length);
    partial[@"components"] = @{@"matched":@32, @"failed":@1, @"unchecked":@1, @"truncated":@NO};
    assert(!CodePageSummary(partial, NO).length);
    assert(MacWSInstallationSummary(@{}).length);
    NSString *path = @"/Applications/Two Words.app";
    NSURL *source = [NSURL fileURLWithPath:@"/input/Archive.zip"];
    assert(!RunHelper(@[@"1", @"2", @"3", @"4", @"5", @"6", @"7", @"8", @"9", @"10", @"11"], 1));
    assert(!RunHelper(@[@"a\0b"], 1));
    NSArray *expected = @[@"--inspect-installed", @"--", path];
    assert([RunHelper(expected, 8)[@"args"] isEqual:expected]);
    expected = @[@"--offer-update", @"--select=Two Words.app", @"--", @"/input/Archive.zip"];
    assert([MacWSRunInstaller(source, @"Two Words.app", nil, nil, NO)[@"args"] isEqual:expected]);
    expected = @[@"--offer-update", @"--select=--tools/Editor.app", @"--", @"/input/Archive.zip"];
    assert([MacWSRunInstaller(source, @"--tools/Editor.app", nil, nil, NO)[@"args"] isEqual:expected]);
    expected = @[@"--update", @"token", @"--select=Two Words.app", @"--", @"/input/Archive.zip"];
    assert([MacWSRunInstaller(source, @"Two Words.app", @"token", nil, NO)[@"args"] isEqual:expected]);
    NSString *agreement = [@"a" stringByPaddingToLength:64 withString:@"a" startingAtIndex:0];
    expected = @[@"--update", @"token", @"--select=Two Words.app", @"--license-language",
                 @"en", @"--accepted-license", agreement, @"--", @"/input/Archive.zip"];
    assert([MacWSRunInstaller(source, @"Two Words.app", @"token", agreement, YES)[@"args"] isEqual:expected]);
    assert(!MacWSRunInstaller(source, nil, nil, @"invalid", YES));
    expected = @[@"--remove", @"token", @"--", path];
    assert([RunHelper(expected, 8)[@"args"] isEqual:expected]);
    assert(!MacWSRunInstaller([NSURL URLWithString:@"https://example.com/app"], nil, nil, nil, NO));
    NSMutableDictionary *row = [@{
        @"scope":@"static-only", @"path":path, @"version":@"1.2",
        @"guest":@"13.4", @"minimum":NSNull.null, @"preflight":@"unknown",
        @"architecture":@"arm64", @"advice_en":@"Launch is untested.",
        @"advice":@"尚未验证", @"diagnostics":@{@"runtime":@"Electron"}
    } mutableCopy];
    NSString *result = InspectionSummary(row, path, YES, NO);
    assert([result containsString:@"Launch is untested."]);
    assert([result containsString:@"Electron"]);
    assert(![result containsString:@"null"]);
    assert(![InspectionSummary(row, path, YES, YES) containsString:@"untested"]);
    assert(![InspectionSummary(row, @"/Applications/Different.app", YES, NO) containsString:@"1.2"]);
    row[@"diagnostics"] = @{@"missing":@[@"MyLib.dylib"], @"truncated":@YES};
    row[@"preflight"] = @"attention";
    assert([InspectionSummary(row, path, NO, YES) containsString:@"MyLib.dylib"]);
    assert([InspectionSummary(row, path, NO, YES) containsString:@"部分依赖"]);
    row[@"components"] = @{@"count":@3, @"attention":@1, @"truncated":@YES};
    assert([InspectionSummary(row, path, NO, NO) containsString:@"3 个组件，1 个需确认"]);
    assert([InspectionSummary(row, path, YES, NO) containsString:@"Partial component scan"]);
    row[@"components"] = @{@"count":@3, @"attention":@2, @"samples":@[
        @{@"name":@"Read.xpc", @"reason":@"missing-dependency", @"dependency":@"libRead.dylib"},
        @{@"name":@"Preview.appex", @"reason":@"unresolved-dependency", @"dependency":@"kit"},
        NSNull.null
    ]};
    NSString *en = InspectionSummary(row, path, YES, NO);
    NSString *zh = InspectionSummary(row, path, NO, NO);
    assert([en containsString:@"Read.xpc · Missing in bundle libRead.dylib"]);
    assert([en containsString:@"Preview.appex · Path unverified kit"]);
    assert([zh containsString:@"Read.xpc · 包内缺少依赖 libRead.dylib"]);
    assert([zh containsString:@"Preview.appex · 依赖路径待确认 kit"]);
    row[@"components"] = @{@"count":NSNull.null, @"attention":@5};
    assert(![InspectionSummary(row, path, YES, NO) containsString:@"Components checked"]);
    return 0;
} }
'''
            exe = tmp / "inspection"
            subprocess.run(["clang", "-x", "objective-c", "-", "-fobjc-arc", "-fblocks",
                            "-I", LAUNCH, "-Wall", "-Wextra", "-Werror",
                            "-framework", "Foundation", "-o", exe], input=text,
                           text=True, check=True)
            subprocess.run([exe], check=True, timeout=12)

    def test_restore_is_reviewed_and_open_is_separate(self):
        picker = (LAUNCH / "MacWSAppCatalogPicker.m").read_text()
        installer = (LAUNCH / "MacWSAppInstaller.m").read_text()
        toggle = picker.split("- (void)toggleBackups {")[1].split("- (void)setLoading:")[0]
        self.assertNotIn("_searchBar.text =", toggle)
        self.assertIn("presentBackupsFrom:", picker)
        self.assertIn("app.version, app.guestPath", picker)
        review = picker.split("- (void)reviewBackup:")[1].split("- (void)moveApp:")[0]
        self.assertIn("MacWSOfferRestore(path, receipt", review)
        self.assertIn('offer[@"previous"]', review)
        self.assertIn('offer[@"version"]', review)
        self.assertIn("style:UIAlertActionStyleCancel handler:nil", review)
        self.assertLess(review.index("handler:^"), review.index("restore:YES replacement:replacement"))
        self.assertNotIn("MacWSMoveLibraryApp(", review)
        success = picker.split("- (void)offerOpenRestoredPath:")[1].split("didSelectRowAtIndexPath:")[0]
        self.assertLess(success.index("handler:^"), success.index("openSelectedPath:path"))
        self.assertIn('result[@"alreadyInstalled"]', installer)
        self.assertIn("MacWSInstallationSummary(result)", installer.split("NSString *proposal =")[1]
                      .split("UIAlertController *sheet")[0])
        self.assertIn("MacWSInstalledResultPath(result)", installer)
        self.assertNotIn("open(path)", installer.split("- (void)showResult:")[1])

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "Requires Foundation")
    def test_control_state_and_launch_availability(self):
        text = r"""
#import "MacWSControlState.h"
#include <assert.h>
int main(void) { @autoreleasepool {
    for (int mask = 0; mask < 32; ++mask) {
        NSDictionary *reply = @{@"connection_error":@((mask & 1) != 0),
            @"busy":@((mask & 2) != 0), @"rootfs_ready":@((mask & 4) != 0),
            @"windowserver_running":@((mask & 8) != 0),
            @"startup_retry_available":@((mask & 16) != 0)};
        MacWSControlState state = MacWSControlStateFromReply(reply);
        assert(MacWSCanLaunchApp(state) == ((mask & 7) == 4));
        assert(MacWSShowPrimaryAction(state, YES));
        assert(MacWSShowPrimaryAction(state, NO) == ((mask & 10) != 8));
        assert(state.retry == ((mask & 16) != 0));
    }
    assert(!MacWSCanLaunchApp(MacWSControlStateFromReply(@{})));
} }
"""
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "control"
            subprocess.run(["clang", "-x", "objective-c", "-", "-fobjc-arc",
                            "-I", HOST / "ControlCenter", "-Wall", "-Wextra", "-Werror",
                            "-framework", "Foundation", "-o", exe], input=text,
                           text=True, check=True)
            subprocess.run([exe], check=True, timeout=5)

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "Requires Foundation")
    def test_resolved_launch_error_does_not_survive_or_erase_newer_notices(self):
        panel = (HOST / "ControlCenter/MacWSControlCenter.m").read_text()
        methods = panel[panel.index("- (void)setNotice:"):panel.index("- (void)showStartupRequest")]
        apply = panel.split("- (void)applyState:", 1)[1].split("\n}", 1)[0]
        self.assertIn("[self updateStatusNotice:reply]", apply)
        self.assertNotIn("[self setNotice:lastError", (HOST / "main.m").read_text())
        source = r"""
#import <Foundation/Foundation.h>
#include <assert.h>
@interface UIColor : NSObject
+ (NSString *)systemGreenColor;
+ (NSString *)systemOrangeColor;
@end
@implementation UIColor
+ (NSString *)systemGreenColor { return @"success"; }
+ (NSString *)systemOrangeColor { return @"failure"; }
@end
@interface Label : NSObject
@property BOOL hidden;
@property (copy) NSString *text, *textColor;
@end
@implementation Label
@end
@interface Panel : NSObject
- (void)run;
@end
@implementation Panel {
    Label *_noticeLabel;
    NSString *_lastStatusError;
    BOOL _showingStatusError;
}
""" + methods + r"""
- (void)run {
    _noticeLabel = [Label new];
    NSDictionary *failure = @{@"ok":@YES, @"last_error":@"launch failed"};
    NSDictionary *ready = @{@"ok":@YES, @"last_error":@""};
    [self updateStatusNotice:failure];
    assert(!_noticeLabel.hidden && [_noticeLabel.textColor isEqual:@"failure"]);
    for (NSDictionary *reply in @[@{}, @{@"last_error":NSNull.null},
                                  @{@"connection_error":@YES, @"last_error":@""}]) {
        [self updateStatusNotice:reply];
        assert([_noticeLabel.text isEqual:@"launch failed"]);
    }
    [self updateStatusNotice:ready];
    assert(_noticeLabel.hidden && !_noticeLabel.text.length);
    [self updateStatusNotice:failure];
    assert(!_noticeLabel.hidden);
    [self setNotice:@"saved" success:YES];
    [self updateStatusNotice:failure];
    [self updateStatusNotice:ready];
    assert([_noticeLabel.text isEqual:@"saved"] && [_noticeLabel.textColor isEqual:@"success"]);
    [self updateStatusNotice:failure];
    [self setNotice:@"launch failed" success:NO];
    [self updateStatusNotice:ready];
    assert(!_noticeLabel.hidden && [_noticeLabel.text isEqual:@"launch failed"]);
    [self updateStatusNotice:failure];
    [self setNotice:@"submitted" success:YES];
    [self updateStatusNotice:@{@"ok":@NO, @"last_error":@"launch failed"}];
    assert([_noticeLabel.text isEqual:@"launch failed"]);
    NSDictionary *trip = @{@"ok":@YES, @"last_error":@"thermal", @"safety_trip":@"thermal",
                           @"windowserver_running":@NO};
    [self updateStatusNotice:trip];
    [self setNotice:@"other" success:YES];
    [self updateStatusNotice:trip];
    assert([_noticeLabel.text isEqual:@"thermal"]);
}
@end
int main(void) { @autoreleasepool { [[Panel new] run]; } }
"""
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "notices"
            subprocess.run(["clang", "-x", "objective-c", "-", "-fobjc-arc",
                            "-Wall", "-Wextra", "-Werror", "-framework", "Foundation", "-o", exe],
                           input=source, text=True, check=True)
            subprocess.run([exe], check=True, timeout=5)

    def test_control_center_lifecycle(self):
        host = (HOST / "main.m").read_text()
        shell = (HOST / "ControlCenter/MacWSControlCenter.m").read_text()
        self.assertIn('[[MacWSControlCenter alloc] initWithTarget:self]', host)
        self.assertIn('[_body.arrangedSubviews.lastObject removeFromSuperview]', shell)
        self.assertIn('if (show && !_primary.superview)', shell)
        self.assertIn('MacWSShowPrimaryAction(_workspace, _tabs.selectedSegmentIndex == System)', shell)
        self.assertIn('button.enabled = canLaunch && available', shell)
        self.assertIn('shortcut.requiresConfirmation', shell)
        self.assertIn('@selector(confirmCS2OnlineLaunch)', shell)
        self.assertIn('[_controlCenter applyState:state reply:status]', host)
        self.assertIn('MacWSControlCenterActions', host)
        makefile = (HOST / "Makefile").read_text()
        for source in ("MacWSControlCenter.m", "MacWSControlStyle.m"):
            self.assertIn("ControlCenter/" + source, makefile)
        self.assertIn('UIAlertActionStyleDestructive', host.split('- (void)primaryAction {')[1])
        self.assertIn('if (request != self->_pendingApplicationRequest) return;', host)
        self.assertIn('if (revision == self->_statusRevision)', host)
        self.assertIn('MacWSInspectApp(path, YES', host)
        self.assertIn('MacWSInspectLibraryApp(path,', (LAUNCH / "MacWSAppCatalogPicker.m").read_text())
        self.assertIn('MACWS_CONTROL_KEY_APP_PATH', (HOST / "MacWSControlClient.m").read_text())
        self.assertIn('components,diagnostics,inspection', (ROOT / "misc/device_pipeline.sh").read_text())

    def test_open_with_reuses_the_copy_only_after_user_selection(self):
        host = (HOST / "main.m").read_text()
        action = host.split('- (void)offerDocumentHandler:')[1].split('- (void)runOperation:')[0]
        self.assertIn('paths.count != 1 || arguments[@MACWS_CONTROL_KEY_APP_PATH]', action)
        self.assertIn('MacWSIsImportedDocument(document)', action)
        self.assertIn('open:^(NSString *guestPath)', action)
        self.assertNotIn('importDocumentURL:', action)
        self.assertIn('@MACWS_CONTROL_KEY_APP_PATH: guestPath', action)
        self.assertIn('@MACWS_CONTROL_KEY_DOCUMENT_PATHS: @[document]', action)
        self.assertLess(action.index('open:^(NSString *guestPath)'), action.index('runOperation:'))

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "Requires Foundation")
    def test_provider_copy_reaches_the_open_with_sheet(self):
        source = (HOST / "MacWSInteropClient.m").read_text()
        stage = source.split("static BOOL MacWSStageProviderURL(")[1].split("static BOOL MacWSStageProviderData(")[0]
        self.assertIn("MacWSNewImportBatch()", stage)
        text = r'''
#import "MacWSImportPath.h"
#include <assert.h>
int main(void) { @autoreleasepool {
    NSString *batch = MacWSNewImportBatch();
    NSString *file = [batch stringByAppendingPathComponent:@"测试 sample.txt"];
    NSString *guest = [file substringFromIndex:MacWSRootFSHostPrefix.length];
    assert(MacWSIsImportedDocument(guest));
    assert(MacWSIsImportedDocument(@"/Users/Shared/MacWS Imports/flat.txt"));
    assert(!MacWSIsImportedDocument(file));
    assert(!MacWSIsImportedDocument([guest stringByAppendingString:@"/nested.txt"]));
    assert(!MacWSIsImportedDocument([guest stringByAppendingString:@"/"]));
    assert(!MacWSIsImportedDocument(@"/Users/Shared/MacWS Imports/other/file.txt"));
    assert(!MacWSIsImportedDocument(@"/Users/Shared/MacWS Imports/../file.txt"));
    assert(!MacWSIsImportedDocument(@"/Users/Shared/MacWS Imports/.."));
    assert(!MacWSIsImportedDocument(@"/Users/Shared/MacWS Imports//file.txt"));
    assert(!MacWSIsImportedDocument(@"/Users/Shared/MacWS Imports2/file.txt"));
    assert(!MacWSIsImportedDocument(nil));
    puts("provider-batch=UUID offer=1 invalid-paths=rejected");
    return 0;
} }
'''
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "provider"
            subprocess.run(["clang", "-x", "objective-c", "-", "-fobjc-arc", "-I", HOST,
                            "-Wall", "-Wextra", "-Werror", "-framework", "Foundation",
                            "-o", exe], input=text, text=True, check=True)
            subprocess.run([exe], check=True, timeout=8)
