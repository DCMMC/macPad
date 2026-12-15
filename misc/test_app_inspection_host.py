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
print(json.dumps({'args':sys.argv[1:]}))
""")
            text = (LAUNCH / "MacWSAppInspection.m").read_text()
            text = text.replace('/var/jb/usr/bin/python3', sys.executable)
            text = text.replace('/var/jb/usr/macOS/bin/macws_install_app.py', str(fixture))
            text += r'''
#include <assert.h>
int main(void) { @autoreleasepool {
    NSString *path = @"/Applications/Two Words.app";
    NSURL *source = [NSURL fileURLWithPath:@"/input/Archive.zip"];
    assert(!RunHelper(@[@"arg", @"arg", @"arg", @"arg", @"arg", @"arg", @"arg"], 1));
    assert(!RunHelper(@[@"a\0b"], 1));
    NSArray *expected = @[@"--inspect-installed", @"--", path];
    assert([RunHelper(expected, 8)[@"args"] isEqual:expected]);
    expected = @[@"--offer-update", @"--select", @"Two Words.app", @"--", @"/input/Archive.zip"];
    assert([MacWSRunInstaller(source, @"Two Words.app", nil)[@"args"] isEqual:expected]);
    expected = @[@"--update", @"token", @"--select", @"Two Words.app", @"--", @"/input/Archive.zip"];
    assert([MacWSRunInstaller(source, @"Two Words.app", @"token")[@"args"] isEqual:expected]);
    expected = @[@"--remove", @"token", @"--", path];
    assert([RunHelper(expected, 8)[@"args"] isEqual:expected]);
    assert(!MacWSRunInstaller([NSURL URLWithString:@"https://example.com/app"], nil, nil));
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
