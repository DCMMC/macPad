"""Replay the on-demand Host compatibility check locally with a fake control client."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
HOST = ROOT / "MacWSHost"
PANEL = HOST / "ControlCenter"


DRIVER = r'''
#import "MacWSSessionCheck.h"
#import "MacWSControlClient.h"
#import "macws_control_protocol.h"
#include <assert.h>

static NSProcessInfoThermalState temperature;
static dispatch_block_t deadline;
static MacWSControlCompletion status, answer;
static NSString *mode;
static BOOL foreground;
static unsigned checks;
@interface Thermal : NSObject
@end
@implementation Thermal
+ (Thermal *)processInfo { return [self new]; }
- (NSProcessInfoThermalState)thermalState { return temperature; }
@end
#define NSProcessInfo Thermal
#define dispatch_after(t, q, b) do { assert((t) >= 60 * NSEC_PER_SEC); deadline = b; } while (0)
#define dispatch_time(start, delta) (delta)
#import "MacWSSessionCheck.m"

@interface Replay : NSObject
@end
@implementation Replay
- (void)fetchStatus:(MacWSControlCompletion)done { assert(!status); status = done; }
- (void)performOperation:(NSString *)operation arguments:(NSDictionary *)args
              completion:(MacWSControlCompletion)done {
    assert([operation isEqual:@MACWS_CONTROL_OP_CHECK_SESSION] && args.count == 2);
    assert([args[@MACWS_CONTROL_KEY_CHECK_IMAGE] isEqual:@YES]);
    mode = args[@MACWS_CONTROL_KEY_CHECK_MODE];
    ++checks;
    answer = done;
}
@end

static void begin(BOOL network) {
    [MacWSSessionCheck startWithClient:(id)[Replay new] network:network
                           stillActive:^BOOL{ return foreground; }];
}
static void respond(MacWSControlCompletion __strong *slot, NSDictionary *value) {
    assert(*slot);
    MacWSControlCompletion block = *slot;
    *slot = nil;
    block(value);
}
static NSString *summary(BOOL en) { return [MacWSSessionCheck summaryForEnglish:en]; }

int main(void) { @autoreleasepool {
    NSDictionary *ready = @{@"rootfs_ready":@YES, @"windowserver_running":@YES};
    assert(!summary(NO) && ![MacWSSessionCheck isRunning]);
    assert([MacWSSessionCheck canStartInState:MacWSControlStateFromReply(ready)]);
    begin(YES);
    assert(!status);
    foreground = YES;
    temperature = NSProcessInfoThermalStateFair;
    assert(![MacWSSessionCheck canStartInState:MacWSControlStateFromReply(ready)]);
    begin(NO);
    assert(!status && [summary(YES) containsString:@"cool"]);
    temperature = NSProcessInfoThermalStateNominal;
    begin(NO);
    temperature = NSProcessInfoThermalStateSerious;
    respond(&status, ready);
    assert(!checks && [summary(NO) containsString:@"降温"]);
    temperature = NSProcessInfoThermalStateNominal;
    for (NSString *key in @[@"connection_error", @"busy", @"rootfs_ready", @"windowserver_running"]) {
        NSMutableDictionary *state = ready.mutableCopy;
        state[key] = @(![ready[key] boolValue]);
        assert(![MacWSSessionCheck canStartInState:MacWSControlStateFromReply(state)]);
        begin(YES);
        respond(&status, state);
        assert(!checks && ![MacWSSessionCheck isRunning]);
    }
    begin(YES);
    foreground = NO;
    respond(&status, ready);
    assert(!checks);
    foreground = YES;

    begin(NO);
    begin(YES);
    assert(![MacWSSessionCheck canStartInState:MacWSControlStateFromReply(ready)]);
    respond(&status, ready);
    begin(YES);
    assert(!status && checks == 1 && [mode isEqual:@"local"]);
    respond(&answer, @{@"ok":@YES, @"message":@"login=pass\nlocal=fail"});
    assert([summary(NO) isEqual:@"用户会话 · 通过\n本地网页 · 未通过"]);
    assert([summary(YES) isEqual:@"User session · Passed\nLocal page · Failed"]);

    begin(YES);
    respond(&status, ready);
    assert([mode isEqual:@"network"]);
    respond(&answer, @{@"ok":@YES, @"message":@"login=timeout\nlocal=terminated\nnetwork=pass\nweb=fail"});
    assert([summary(YES) isEqual:@"User session · Timed out\nLocal page · WebKit interrupted\nHTTPS · Passed\nWeb page · Failed"]);

    // Both the old and current daemons can report the paired web failures.
    // No prior result should affect the next offline report.
    for (NSString *image in @[@"", @"\nimage=pass", @"\nimage=unavailable"]) {
        begin(YES);
        respond(&status, ready);
        NSString *paired = [@"login=pass\nlocal=terminated\nnetwork=pass\nweb=terminated"
                            stringByAppendingString:image];
        respond(&answer, @{@"ok":@YES, @"message":paired});
        assert([summary(YES) containsString:@"HTTPS retrieved the page"]);
        assert([summary(NO) containsString:@"Safari 可能显示空白页"]);
        assert([summary(NO) containsString:@"本地网页 · WebKit 加载中断"]);
        assert([summary(NO) containsString:@"在线网页 · WebKit 加载中断"]);
        assert(![summary(YES) containsString:@"Include Network Check"]);
        begin(NO);
        respond(&status, ready);
        respond(&answer, @{@"ok":@YES, @"message":[@"login=pass\nlocal=terminated" stringByAppendingString:image]});
        assert([summary(NO) containsString:@"包含联网检查"]);
        assert([summary(YES) containsString:@"test HTTPS separately"]);
        assert(![summary(YES) containsString:@"Safari"] && ![summary(NO) containsString:@"已获取"]);
    }
    for (NSString *mixed in @[@"login=fail\nlocal=terminated\nnetwork=pass\nweb=terminated",
                              @"login=pass\nlocal=pass\nnetwork=pass\nweb=terminated",
                              @"login=pass\nlocal=terminated\nnetwork=timeout\nweb=terminated",
                              @"login=pass\nlocal=terminated\nnetwork=pass\nweb=fail"]) {
        begin(YES);
        respond(&status, ready);
        respond(&answer, @{@"ok":@YES, @"message":mixed});
        assert(![summary(YES) containsString:@"Safari"] && ![summary(NO) containsString:@"已获取"]);
    }

    begin(NO);
    respond(&status, ready);
    respond(&answer, @{@"ok":@YES, @"message":@"login=pass\nlocal=fail\nimage=pass"});
    assert([summary(NO) isEqual:@"用户会话 · 通过\n本地网页 · 未通过\n图像模糊 · 通过"]);
    assert([summary(YES) hasSuffix:@"Image blur · Passed"]);
    begin(YES);
    respond(&status, ready);
    respond(&answer, @{@"ok":@YES, @"message":@"login=pass\nlocal=terminated\nnetwork=timeout\nweb=pass\nimage=unavailable"});
    assert([summary(YES) hasSuffix:@"HTTPS · Timed out\nWeb page · Passed\nImage blur · Unavailable"]);
    assert([summary(NO) hasSuffix:@"在线网页 · 通过\n图像模糊 · 无法检查"]);

    for (NSString *message in @[@"login=pass", @"login=pass\nlogin=pass", @"local=pass\nlogin=pass",
                               @"login=pass\nlocal=pass\n", @"login=terminated\nlocal=fail",
                               @"login=pass\nlocal=pass\nimage=terminated", @"login=unavailable\nlocal=pass",
                               @"login=pass\nlocal=pass\nweb=pass", @"login=pass\nlocal=pass\nimage=pass\nimage=pass",
                               @"login=fail\nlocal=private", @"login=pass\nlocal=pass\nnetwork=pass\nweb=pass"]) {
        begin(NO);
        respond(&status, ready);
        respond(&answer, @{@"ok":@YES, @"message":message});
        assert([summary(YES) containsString:@"format"]);
    }
    for (NSString *message in @[@"sleeping", @"cooldown", @"unavailable", @"invalid", @"busy", @"thermal",
                               @"raw service failure with private data", @"login=pass\nlocal=pass"]) {
        begin(NO);
        respond(&status, ready);
        respond(&answer, @{@"ok":@NO, @"message":message});
        assert(summary(NO).length && summary(YES).length && ![summary(YES) containsString:@"private"]);
        assert(![summary(YES) containsString:@"Passed"]);
    }
    begin(YES);
    respond(&status, ready);
    dispatch_block_t timeout = deadline;
    timeout();
    assert(![MacWSSessionCheck isRunning]);
    begin(NO);
    timeout();
    respond(&answer, @{@"ok":@NO, @"message":@"busy"});
    assert([MacWSSessionCheck isRunning]);
    respond(&status, ready);
    respond(&answer, @{@"ok":@YES, @"message":@"login=pass\nlocal=pass"});
    assert([summary(NO) isEqual:@"用户会话 · 通过\n本地网页 · 通过"]);
} }
'''


class HostSessionCheck(unittest.TestCase):
    def test_explicit_control_center_action_only(self):
        panel = (PANEL / 'MacWSControlCenter.m').read_text()
        system = panel.split('- (UIStackView *)systemPage:')[1].split('- (void)showSystem')[0]
        self.assertIn('@selector(checkSessionAction)', system)
        self.assertIn('NSProcessInfoThermalStateDidChangeNotification', system)
        self.assertIn('ControlCenter/MacWSSessionCheck.m', (HOST / 'Makefile').read_text())
        host = (HOST / 'main.m').read_text()
        action = host.split('- (void)checkSessionAction {')[1].split('\n}')[0]
        self.assertEqual(host.count('[MacWSSessionCheck startWithClient:'), 1)
        self.assertEqual(action.count('https://example.com/'), 2)
        self.assertIn('图像模糊', action)
        self.assertIn('blurred image', action)
        self.assertEqual(action.count('start(NO);'), 1)
        self.assertEqual(action.count('start(YES);'), 1)
        self.assertIn('UIAlertActionStyleCancel handler:nil', action)
        self.assertIn('UISceneActivationStateForegroundActive', action)
        self.assertNotIn('runOperation:', action)
        self.assertNotIn('startWithExperimentalMode:', action)

    @unittest.skipUnless(sys.platform == 'darwin' and shutil.which('clang'), 'requires Foundation')
    def test_local_replay_does_not_contact_services(self):
        with tempfile.TemporaryDirectory() as folder:
            replay = Path(folder) / 'replay'
            subprocess.run(['clang', '-fobjc-arc', '-framework', 'Foundation', '-Wall', '-Wextra', '-Werror',
                            '-I', ROOT / 'include', '-I', HOST, '-I', PANEL, '-x', 'objective-c',
                            '-', '-o', replay], text=True, input=DRIVER, check=True)
            subprocess.run([replay], check=True, timeout=5)


if __name__ == '__main__':
    unittest.main()
