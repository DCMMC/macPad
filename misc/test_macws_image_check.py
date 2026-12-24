"""Exercise both Metal blur entry points and replay bad bitmap readbacks."""
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CTL = ROOT / "macwsworkspacectl"
RADII = ("2", "8", "16")

# Keep the production validator intact. Only this test executable substitutes
# the final CIContext bitmap write with a known 128x128 RGBA8 frame.
REPLAY = r"""
#import "MacWSImageCheck.h"

@interface BitmapReplay : NSObject
@end
@implementation BitmapReplay
- (void)render:(CIImage *)image toBitmap:(void *)data rowBytes:(size_t)stride
        bounds:(CGRect)bounds format:(CIFormat)format colorSpace:(CGColorSpaceRef)space {
    if (!image || !space || stride != 512 || format != kCIFormatRGBA8 ||
        !CGRectEqualToRect(bounds, CGRectMake(0, 0, 128, 128)) ||
        fread(data, stride, 128, stdin) != 128 || getchar() != EOF) exit(65);
}
@end

int main(void) {
    @autoreleasepool {
        return MacWSCheckBlurPixels((id)[BitmapReplay new], 8);
    }
}
"""


def frame(horizontal=True, vertical=True):
    # Independent continuous Gaussian integral over a half-plane at sigma 8.
    # The production check uses discrete weights truncated at four sigma.
    edge = [.5 * (1 + math.erf((x + .5 - 64) / (8 * math.sqrt(2)))) for x in range(128)]
    step = [int(x >= 64) for x in range(128)]
    pixels = bytearray()
    for y in edge if vertical else step:
        for x in edge if horizontal else step:
            pixels.extend((round(255 * x), round(255 * y), round(255 * x * y), 255))
    return pixels


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "macOS SDK required")
class ImageCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.probe = cls.root / "probe"
        cls.ctl = cls.root / "macwsworkspacectl"
        cls.replay = cls.root / "replay"
        clang = ["xcrun", "--sdk", "macosx", "clang", "-mmacosx-version-min=13.0",
                 "-fobjc-arc", "-Wall", "-Wextra", "-Werror", "-I", CTL,
                 "-framework", "Foundation", "-framework", "Metal",
                 "-framework", "CoreImage", "-framework", "CoreGraphics"]
        subprocess.run([*clang, ROOT / "misc/macws_coreimage_probe.m", "-o", cls.probe],
                       check=True, timeout=60)
        subprocess.run([*clang, "-Wno-deprecated-declarations", "-framework", "AppKit",
                        "-framework", "ApplicationServices", "-framework", "QuickLookThumbnailing",
                        CTL / "main.m", CTL / "MacWSWebContent.m", CTL / "MacWSHOI4Launcher.m",
                        "-o", cls.ctl],
                       check=True, timeout=60)
        subprocess.run([*clang, "-x", "objective-c", "-", "-o", cls.replay],
                       input=REPLAY, text=True, check=True, timeout=60)

    def render(self, command, expected):
        run = subprocess.run(command, env=dict(os.environ, CI_PRINT_TREE="4"), cwd=self.root,
                             capture_output=True, text=True, timeout=20)
        if run.returncode == 2:
            self.skipTest("no system Metal device")
        self.assertEqual(run.returncode, 0, run.stderr)
        results = re.findall(r"CI-PROBE blur radius=(\d+) opaque=16384/16384 "
                             r"max-error=(\d+) mean-error=([0-9.]+)", run.stderr)
        self.assertEqual([r for r, _, _ in results], list(expected), run.stderr)
        for radius, peak, mean in results:
            self.assertLessEqual(int(peak), 12)
            self.assertLessEqual(float(mean), 2)
            # Graph diagnostics vary by OS. When present, verify the real
            # processor path independently of the bitmap result.
            if "program graph get_bitmap" in run.stderr:
                self.assertIn("metal context", run.stderr)
                self.assertIn(f"CIBlurProcessor-{radius}(", run.stderr)

    def test_metal_readback(self):
        self.render([self.probe, "--blur"], RADII)
        for radius in RADII:
            with self.subTest(radius=radius):
                self.render([self.ctl, "verify-image-filter", radius], [radius])
                self.render([self.probe, "--blur", radius], [radius])

    def test_system_document_icon(self):
        run = subprocess.run([self.ctl, "verify-file-icon"], cwd=self.root,
                             capture_output=True, text=True, timeout=18)
        self.assertEqual(run.returncode, 0, run.stderr + run.stdout)
        self.assertRegex(run.stdout, r"file-icon-check visible=[1-9]\d* different=[1-9]\d* total=4096")

    def test_only_declared_radii(self):
        for command in ([self.ctl, "verify-image-filter"], [self.probe, "--blur"]):
            for args in ([""], ["0"], ["1.5"], ["-2"], ["016"], ["16x"], ["17"], ["8", "2"]):
                with self.subTest(command=command, args=args):
                    run = subprocess.run(command + args, capture_output=True, timeout=5)
                    self.assertEqual(run.returncode, 64)
                    self.assertNotIn(b"CI-PROBE blur begin", run.stderr)

    def test_bitmap_controls(self):
        valid = frame()
        missing_alpha = valid.copy()
        missing_alpha[-1] = 0
        single_error = valid.copy()
        single_error[0] = 64
        bias = bytearray(min(255, c + 8) for c in valid)
        for name, pixels, expected in (
            ("Gaussian", valid, 0),
            ("sharp", frame(False, False), 4),
            ("horizontal only", frame(True, False), 4),
            ("vertical only", frame(False, True), 4),
            ("constant", bytes([127, 127, 127, 255]) * 16384, 4),
            ("empty", bytes(len(valid)), 4),
            ("partial", valid[:32768] + bytes(32768), 4),
            ("alpha only", missing_alpha, 4),
            ("peak error only", single_error, 4),
            ("mean error only", bias, 4),
        ):
            with self.subTest(case=name):
                run = subprocess.run([self.replay], input=pixels, capture_output=True, timeout=5)
                self.assertEqual(run.returncode, expected, run.stderr)
                self.assertIn(b"CI-PROBE blur radius=8 opaque=", run.stderr)


if __name__ == "__main__":
    unittest.main()
