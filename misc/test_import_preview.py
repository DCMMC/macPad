"""Exercise the native snapshot and rendering code used by the Host."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid


HOST = Path(__file__).resolve().parents[1] / "MacWSHost"
NATIVE = sys.platform == "darwin" and shutil.which("clang")


def rotated_pdf():
    # Crop away the blue border. Clockwise rotation puts the red left half at the top.
    marks = (b"0 0 1 rg 0 0 160 100 re f\n1 0 0 rg 20 20 60 60 re f\n"
             b"0 1 0 rg 80 20 60 60 re f\n")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 160 100] /Resources <<>> "
        b"/CropBox [20 20 140 80] /Rotate 90 /Contents 4 0 R >>",
        b"<< /Length %d >>\nstream\n" % len(marks) + marks + b"endstream",
    ]
    pdf = b"%PDF-1.4\n"
    offsets = []
    for index, body in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n" % index + body + b"\nendobj\n"
    start = len(pdf)
    pdf += b"xref\n0 5\n0000000000 65535 f \n"
    pdf += b"".join(b"%010d 00000 n \n" % pos for pos in offsets)
    return pdf + b"trailer\n<< /Size 5 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % start


@unittest.skipUnless(NATIVE, "requires Foundation, ImageIO and CoreGraphics")
class ImportPreview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.exe = Path(tmp.name) / "probe"
        code = r'''
#include <assert.h>
#include <unistd.h>
static int mutate;
static ssize_t readWithMutation(int fd, void *buffer, size_t length) {
    ssize_t count = read(fd, buffer, length);
    if (mutate && count > 0) assert(truncate("input", 1) == 0);
    return count;
}
#define read readWithMutation
#import "MacWSImportPreview.h"
#undef read

static void verifyPage(CGImageRef page, size_t height) {
    assert(page && CGImageGetHeight(page) == height && CGImageGetWidth(page) == height / 2);
    CFDataRef pixels = CGDataProviderCopyData(CGImageGetDataProvider(page));
    size_t stride = CGImageGetBytesPerRow(page);
    const UInt8 *top = CFDataGetBytePtr(pixels) + stride * 2 + 8;
    const UInt8 *bottom = CFDataGetBytePtr(pixels) + stride * (height - 3) + height;
    assert(top[0] > 210 && top[1] < 40 && top[2] < 40);
    assert(bottom[0] < 40 && bottom[1] > 210 && bottom[2] < 40);
    CFRelease(pixels);
}

int main(int argc, const char **argv) { @autoreleasepool {
    assert(argc == 3);
    NSString *mode = @(argv[1]), *guest = @(argv[2]);
    mutate = [mode isEqual:@"mutate"];
    BOOL big = NO;
    NSData *data = MacWSPreviewSnapshot(@".", guest, &big);
    if (mutate || [mode isEqual:@"reject"]) { assert(!data && !big); return 0; }
    if ([mode isEqual:@"large"]) { assert(!data && big); return 0; }
    assert(data && !big);
    if ([mode isEqual:@"text"]) {
        assert([MacWSPreviewPlainText(data) isEqual:@"你好\nWorld!"]);
    } else if ([mode isEqual:@"binary"]) {
        assert(!MacWSPreviewPlainText(data));
    } else if ([mode isEqual:@"bad"]) {
        assert(!MacWSCreateImportPreview(data, MacWSPreviewKindForPath(guest)));
    } else {
        assert(MacWSPreviewKindForPath(guest) == MacWSPreviewPDF);
        CGImageRef page = MacWSCreateImportPreview(data, MacWSPreviewPDF);
        verifyPage(page, 2048);
        NSMutableData *png = [NSMutableData data];
        CGImageDestinationRef sink = CGImageDestinationCreateWithData(
            (__bridge CFMutableDataRef)png, (__bridge CFStringRef)UTTypePNG.identifier, 1, NULL);
        CGImageDestinationAddImage(sink, page, NULL);
        assert(CGImageDestinationFinalize(sink));
        CFRelease(sink);
        CGImageRelease(page);
        CGImageRef image = MacWSCreateImportPreview(png, MacWSPreviewImage);
        assert(image && CGImageGetHeight(image) == 2048 && CGImageGetWidth(image) == 1024);
        CGImageRelease(image);
        CGDataProviderRef src = CGDataProviderCreateWithCFData((__bridge CFDataRef)data);
        CGPDFDocumentRef pdf = CGPDFDocumentCreateWithProvider(src);
        CGImageRef drag = MacWSCreatePDFPreview(pdf, 180);
        verifyPage(drag, 180);
        CGImageRelease(drag);
        CGPDFDocumentRelease(pdf);
        CGDataProviderRelease(src);
    }
} }
'''
        subprocess.run(["clang", "-x", "objective-c", "-", "-fobjc-arc", "-Wall", "-Wextra",
                        "-Werror", "-I", HOST, "-framework", "Foundation", "-framework", "ImageIO",
                        "-framework", "UniformTypeIdentifiers", "-framework", "CoreGraphics",
                        "-o", cls.exe], input=code, text=True, check=True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.batch = self.root / "Users/Shared/MacWS Imports" / str(uuid.uuid4())
        self.batch.mkdir(parents=True)

    def probe(self, mode, path):
        subprocess.run([self.exe, mode, "/" + str(path.relative_to(self.root))],
                       cwd=self.root, timeout=8, check=True)

    def test_rotated_and_cropped_page_drag_and_import_plus_png(self):
        pdf = self.batch / "rotated.pdf"
        pdf.write_bytes(rotated_pdf())
        self.probe("pdf", pdf)
        for suffix in ("png", "pdf"):
            broken = self.batch / ("broken." + suffix)
            broken.write_bytes(b"invalid")
            self.probe("bad", broken)

    def test_plain_text_encoding_validation_and_mutation(self):
        for path, encoding in [(self.batch / "文稿.txt", "utf-8"),
                               (self.batch.parent / "file.txt", "utf-16")]:
            path.write_text("你好\nWorld!", encoding=encoding)
            self.probe("text", path)
            path.write_bytes(b"AB\0CD")
            self.probe("binary", path)
        (self.root / "input").symlink_to(path)
        self.probe("mutate", path)

    def test_size_limits_before_decode(self):
        for suffix, limit in [("log", 256 * 1024), ("pdf", 16 * 1024 * 1024)]:
            path = self.batch / ("large." + suffix)
            with path.open("wb") as output:
                output.truncate(limit + 1)
            self.probe("large", path)

    def test_reject_aliases_non_regular_files_and_invalid_paths(self):
        outside = self.root / "other.txt"
        outside.write_text("not a staged file")
        self.probe("reject", outside)
        name = self.batch / "test.txt"
        name.symlink_to(outside)
        self.probe("reject", name)
        name.unlink()
        os.link(outside, name)
        self.probe("reject", name)
        name.unlink()
        os.mkfifo(name)
        self.probe("reject", name)
        name.unlink()
        name.mkdir()
        self.probe("reject", name)
        name.rmdir()
        name.write_text("ordinary file")
        for directory in self.batch, self.batch.parent, self.batch.parent.parent, self.root / "Users":
            original = directory.rename(directory.with_name("original"))
            directory.symlink_to(original)
            self.probe("reject", name)
            directory.unlink()
            original.rename(directory)


if __name__ == "__main__":
    unittest.main()
