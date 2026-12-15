"""Run the Host license decoder on macOS without presenting or installing."""
import base64
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "needs AppKit")
class LicenseText(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.tool = Path(tmp.name) / "read"
        source = r"""
#import "MacWSPackageLicenseText.h"
int main(void) { @autoreleasepool {
    NSData *input = [NSFileHandle.fileHandleWithStandardInput readDataToEndOfFile];
    NSArray *items = [NSJSONSerialization JSONObjectWithData:input options:0 error:nil];
    NSMutableArray *results = [NSMutableArray array];
    for (NSDictionary *item in items) {
        NSString *text = MacWSLicensePlainText(item);
        [results addObject:text ?: NSNull.null];
    }
    [NSFileHandle.fileHandleWithStandardOutput writeData:
        [NSJSONSerialization dataWithJSONObject:results options:0 error:nil]];
} }
"""
        subprocess.run(["clang", "-x", "objective-c", "-", "-fobjc-arc", "-Wall", "-Wextra",
                        "-Werror", "-I", ROOT / "MacWSHost/Launch", "-framework", "AppKit",
                        "-o", cls.tool], input=source, text=True, check=True)

    def decode(self, *items):
        reviews = [dict({"package": "Example.pkg", "token": "a0" * 32, "language": "und",
                         "format": "txt", "data": "SGk="}, **overrides) for overrides in items]
        result = subprocess.run([self.tool], input=json.dumps(reviews), text=True,
                                capture_output=True, check=True, timeout=15)
        return json.loads(result.stdout)

    @staticmethod
    def entry(data, fmt="txt"):
        return {"data": base64.b64encode(data).decode(), "format": fmt}

    def test_complete_plain_text(self):
        txt = "第一行\nEnglish\n最后一行"
        rtf = rb"{\rtf1\ansi Read \b this\b0  \u20013?\u25991?}"
        large = b"a" * (256 * 1024)
        self.assertEqual(self.decode(self.entry(txt.encode()), self.entry(rtf, "rtf"),
                                     self.entry(large), self.entry(large + b"b")),
                         [txt, "Read this 中文", large.decode(), None])

    def test_invalid_metadata_and_blank_data(self):
        entries = [{"token": "A" * 64}, {"token": "a" * 63}, {"package": "../Other.pkg"},
                   {"package": 2}, {"language": "\n"}, {"package": "\u202erename"},
                   {"format": "html"}, {"data": "bad!"}, {"data": ""}, self.entry(b"\xff"),
                   self.entry(b" \t\n"), self.entry("\u200b".encode()), self.entry(b"a\0b"),
                   self.entry(b"<html>Read me</html>")]
        self.assertEqual(self.decode(*entries), [None] * len(entries))

    def test_bad_or_interactive_rtf(self):
        entries = [self.entry(doc, "rtf") for doc in [
            b"plain", rb"{\rtf1}", rb"{\rtf1 open", rb"{\rtf1 \'\x}",
            rb"{\rtf1 test}{\rtf1 other}", rb"{\rtf1 {\object test}}",
            rb"{\rtf1 {\field{\*\fldinst HYPERLINK test}{\fldrslt test}}}",
            rb"{\rtf1 {\pict test}}", rb"{\rtf1 {\*\htmltag test}}",
            rb"{\rtf1 <a>test</a>}", rb"{\rtf1 \bin4 test}",
        ]]
        self.assertEqual(self.decode(*entries), [None] * len(entries))
