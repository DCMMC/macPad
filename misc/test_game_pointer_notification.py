"""Run the production notification callback against the observed queue cycle."""
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class GamePointerNotificationTests(unittest.TestCase):
    @unittest.skipUnless(platform.system() == 'Darwin' and shutil.which('cc'),
                         'requires native Foundation and dispatch')
    def test_notification_unwinds_before_device_queue_query(self):
        source = (ROOT/'MacWSHost/Rendering/MacWSMetalView.m').read_text()
        start = source.index('- (void)gamePointerDeviceChanged:(NSNotification *)notification {')
        end = source.index('\n- (BOOL)gamePointerCaptureReady',start)
        callback = source[start:end].replace('MacWSMetalView', 'ReplayPointerView')
        # The queue topology comes directly from the device watchdog: main is
        # in the disconnect observer while the device queue is removing it.
        template = r'''
#import <Foundation/Foundation.h>
#import <dispatch/dispatch.h>
#include <stdio.h>
#include <stdlib.h>
static dispatch_queue_t devices;
static BOOL notificationReturned;
@interface ReplayPointerView : NSObject
- (void)refreshGamePointerDevice;
- (void)gamePointerDeviceChanged:(NSNotification *)notification;
@end
@implementation ReplayPointerView
CALLBACK
- (void)refreshGamePointerDevice {
    if (!notificationReturned) { puts("INLINE DEVICE QUERY"); fflush(stdout); }
    dispatch_sync(devices, ^{ });
    if (!notificationReturned) exit(3);
    puts("GAME-POINTER-NOTIFICATION callback-unwound=YES device-query-completed=YES PASS");
    fflush(stdout); exit(0);
}
@end
static ReplayPointerView *view;
int main(void) { @autoreleasepool {
    view=[ReplayPointerView new];
    devices=dispatch_queue_create("replay.devices",DISPATCH_QUEUE_SERIAL);
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 2*NSEC_PER_SEC),
        dispatch_get_global_queue(QOS_CLASS_UTILITY,0), ^{ exit(2); });
    dispatch_async(devices, ^{
        dispatch_sync(dispatch_get_main_queue(), ^{
            [view gamePointerDeviceChanged:nil];
            notificationReturned=YES;
        });
    });
    dispatch_main();
} }
'''
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)
            for name, body, expected in [
                ('legacy', '- (void)gamePointerDeviceChanged:(NSNotification *)notification {\n(void)notification;[self refreshGamePointerDevice];\n}',2),
                ('production', callback,0),
            ]:
                code=path/(name+'.m');binary=path/name
                code.write_text(template.replace('CALLBACK',body))
                subprocess.run(['cc','-fobjc-arc','-fblocks','-Wall','-Wextra',
                    str(code),'-framework','Foundation','-o',str(binary)],
                    check=True,capture_output=True)
                run=subprocess.run([str(binary)],capture_output=True,text=True,timeout=5)
                self.assertIn(run.returncode, (2, -5) if name=='legacy' else (expected,), run.stdout+run.stderr)
                if name=='production':self.assertIn('callback-unwound=YES',run.stdout)
                else:self.assertIn('INLINE DEVICE QUERY',run.stdout)


if __name__=='__main__': unittest.main()
