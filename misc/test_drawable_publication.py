"""One producer acquisition can reach three independently hooked callbacks."""
import pathlib
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(sys.platform == "darwin", "Requires the Objective-C runtime")
class DrawablePublication(unittest.TestCase):
    def test_single_winner_recycling_and_independent_drawables(self):
        code = r'''
#import "MacWSDrawablePublication.h"
#import <dispatch/dispatch.h>
#include <stdatomic.h>
#include <assert.h>
int main(void) {
    @autoreleasepool {
        NSObject *d = [NSObject new], *other = [NSObject new];
        assert(!MacWSClaimDrawablePublication(nil));
        assert(MacWSClaimDrawablePublication(other));
        assert(MacWSClaimDrawablePublication(other));
        MacWSBeginDrawableAcquisition(other);
        for (int i = 0; i < 100; ++i) {
            MacWSBeginDrawableAcquisition(d);
            __block _Atomic int publications = 0;
            dispatch_apply(16, dispatch_get_global_queue(0, 0), ^(size_t index) {
                if (MacWSClaimDrawablePublication(d)) atomic_fetch_add(&publications, 1);
            });
            assert(publications == 1);
            assert(!MacWSClaimDrawablePublication(d));
        }
        assert(MacWSClaimDrawablePublication(other));
        assert(!MacWSClaimDrawablePublication(other));
    }
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            output = pathlib.Path(tmp) / "lease"
            headers = pathlib.Path(__file__).resolve().parents[1] / "libmachook"
            subprocess.run(["clang", "-x", "objective-c", "-fobjc-arc", "-fblocks",
                            "-I", headers, "-framework", "Foundation", "-o", output, "-"],
                           input=code, text=True, check=True)
            subprocess.run([output], check=True, timeout=10)
