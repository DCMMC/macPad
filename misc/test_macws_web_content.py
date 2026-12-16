"""Exercise the native WebKit probe with its in-memory HTML fixture only."""
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid


WORKSPACE = Path(__file__).resolve().parents[1] / "macwsworkspacectl"
DRIVER = r"""
// Compile the production code in this translation unit to test its private
// snapshot predicate without exporting a test-only symbol.
#import "MacWSWebContent.m"
#import "MacWSContentChecks.h"

static int CheckBlankFrames(void) {
    uint8_t pixels[160 * 100];
    CGColorSpaceRef gray = CGColorSpaceCreateDeviceGray();
    if (!gray) return 2;
    CGContextRef bitmap = CGBitmapContextCreate(pixels, 160, 100, 8, 160,
                                                gray, (CGBitmapInfo)kCGImageAlphaNone);
    CGColorSpaceRelease(gray);
    if (!bitmap) return 3;
    int status = 0;
    for (int shade = 0; shade <= 255; shade += 85) {
        memset(pixels, shade, sizeof(pixels));
        CGImageRef frame = CGBitmapContextCreateImage(bitmap);
        if (!frame) {
            status = 4;
            break;
        }
        NSImage *image = [[NSImage alloc] initWithCGImage:frame size:NSMakeSize(160, 100)];
        CGImageRelease(frame);
        if (!image || HasPageContrast(image)) {
            status = 5;
            break;
        }
    }
    CGContextRelease(bitmap);
    return status;
}

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc == 2 && !strcmp(argv[1], "blank")) return CheckBlankFrames();
        if (argc == 2 && !strcmp(argv[1], "script")) return MacWSVerifyScriptEngine();
        if (argc == 2 && !strcmp(argv[1], "html")) return MacWSVerifyHTMLImport();
        if (argc == 2 && !strcmp(argv[1], "appkit")) return MacWSVerifyWebApplication(NO, NO);
        if (argc == 2 && !strcmp(argv[1], "window")) return MacWSVerifyWebApplication(NO, YES);
        if (argc != 1) return 64;
        return MacWSVerifyWebContent(NO);
    }
}
"""


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "macOS tools required")
class NativeWebContent(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.driver = Path(directory.name) / "local-web-check"
        subprocess.run(["xcrun", "clang", "-fobjc-arc", "-Wall", "-Wextra", "-Werror",
                        "-Wno-deprecated-declarations", "-framework", "AppKit", "-framework",
                        "CoreGraphics", "-I", WORKSPACE, "-x", "objective-c", "-", "-o", cls.driver],
                       input=DRIVER, text=True, check=True, timeout=60)

    def test_webkit_is_not_a_startup_dependency(self):
        links = subprocess.check_output(["xcrun", "otool", "-L", self.driver], text=True, timeout=10)
        self.assertIn("AppKit.framework/", links)
        self.assertNotIn("WebKit.framework/", links)
        self.assertNotIn("JavaScriptCore.framework/", links)

    def run_in_aqua(self, *args, binary=None):
        if not os.getuid() or os.getuid() != os.geteuid() or os.stat("/dev/console").st_uid != os.getuid():
            self.skipTest("requires a non-root console user")
        session = subprocess.run(["/bin/launchctl", "managername"], text=True,
                                 capture_output=True, timeout=5)
        if session.returncode or session.stdout.strip() != "Aqua":
            self.skipTest("requires the local Aqua session")
        result = subprocess.run([binary or self.driver, *args], text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr[-1500:])
        return result.stdout

    def test_uniform_snapshots_are_rejected(self):
        self.run_in_aqua("blank")

    def test_standalone_frameworks(self):
        for source in ("script", "html"):
            with self.subTest(source=source):
                result = self.run_in_aqua(source)
                self.assertTrue(result.endswith(f"source={source} step=matched\n"), result)

    def test_local_dom_click_and_rendered_snapshot(self):
        # The production probe checks layout, clicks the button, verifies the
        # changed DOM, then requires a nonuniform snapshot before success.
        output = self.run_in_aqua()
        self.assertRegex(output, r"\Aweb-check pid=[1-9]\d* source=local "
                                 r"phase=content-rendered timeout=0 code=0\n\Z")

    def test_same_image_after_appkit_launch_with_and_without_a_bundle(self):
        contents = self.driver.parent / "Local Web Check.app/Contents"
        app = contents / "MacOS" / self.driver.name
        app.parent.mkdir(parents=True)
        shutil.copy2(self.driver, app)
        info = dict(CFBundleIdentifier="org.macpad.WorkspaceContent.t" + uuid.uuid4().hex,
                    CFBundlePackageType="APPL", CFBundleExecutable=app.name,
                    CFBundleName="Local Web Check", CFBundleVersion="1", LSUIElement=True)
        (contents / "Info.plist").write_bytes(plistlib.dumps(info))
        for binary, identity in ((self.driver, "standalone"), (app, "matched")):
            for mode, attached in (("appkit", 0), ("window", 1)):
                with self.subTest(identity=identity, mode=mode):
                    output = self.run_in_aqua(mode, binary=binary)
                    self.assertRegex(output, r"\Aweb-app pid=([1-9]\d*) "
                                     rf"uid={os.getuid()} identity={identity} launched=1 attached={attached}\n"
                                     r"web-check pid=\1 source=local phase=content-rendered timeout=0 code=0\n\Z")


if __name__ == "__main__":
    unittest.main()
