"""Exercise the actual shared manifest reader without loading any bundle."""
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "needs Foundation")
class ExtensionCatalog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.tool = Path(tmp.name) / "discover"
        source = r"""
#import "macws_extension_catalog.h"
int main(int argc, char **argv) { @autoreleasepool {
    if (argc != 4) return 2;
    NSArray *paths = @[[NSURL fileURLWithPath:@(argv[1]) isDirectory:YES],
                       [NSURL fileURLWithPath:@(argv[2]) isDirectory:YES]];
    NSError *error = nil;
    NSArray *rows = MacWSExtensionCandidates(paths, *argv[3] ? @(argv[3]) : nil, &error);
    if (!rows) return error ? 1 : 3;
    for (NSDictionary *row in rows) {
        printf("%s\t%s", [row[@"identifier"] UTF8String],
               [row[@"url"] fileSystemRepresentation]);
        if (!*argv[3])
            printf("\t%s\t%s", [row[@"EXExtensionPointIdentifier"] UTF8String] ?: "-",
                   [row[@"NSExtensionPointIdentifier"] UTF8String] ?: "-");
        printf("\n");
    }
} }
"""
        subprocess.run(["clang", "-x", "objective-c", "-", "-fobjc-arc", "-Wall", "-Wextra",
                        "-Werror", "-I", ROOT / "include", "-framework", "Foundation",
                        "-o", cls.tool], input=source, text=True, check=True)

    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.base = Path(root.name).resolve()
        self.one = self.base / "System"
        self.two = self.base / "Viewer.app/Contents/PlugIns"
        self.a = self.extension(self.one, "External", "example.one")
        self.b = self.extension(self.two, "Included", "example.two")

    def extension(self, root, name, identifier, point="example.viewer"):
        url = root / (name + ".appex")
        data = {"CFBundleIdentifier": identifier,
                "EXAppExtensionAttributes": {"EXExtensionPointIdentifier": point}}
        (url / "Contents").mkdir(parents=True)
        (url / "Contents/Info.plist").write_bytes(plistlib.dumps(data))
        return url

    def scan(self, expected=0, point="example.viewer"):
        result = subprocess.run([self.tool, self.one, self.two, point],
                                capture_output=True, text=True, timeout=4)
        self.assertEqual(result.returncode, expected, result.stderr)
        return result.stdout.splitlines()

    def test_selects_both_roots_only_same_point(self):
        self.extension(self.two, "Other", "example.search", "example.search")
        self.extension(self.two, ".staged", "example.temporary")
        self.assertEqual(self.scan(), ["example.one\t" + str(self.a),
                                       "example.two\t" + str(self.b)])

    def test_duplicate_and_bad_metadata_prevent_partial_result(self):
        self.extension(self.two, "Duplicate", "example.one")
        self.assertFalse(self.scan(1))
        (self.a / "Contents/Info.plist").write_bytes(b"broken")
        self.assertFalse(self.scan(1))

    def test_missing_root_and_alias_refused(self):
        self.two.rename(self.base / "retired")
        self.assertFalse(self.scan(1))
        self.two.mkdir()
        (self.two / "Alias.appex").symlink_to(self.a)
        self.assertFalse(self.scan(1))

    def test_user_bundle_keeps_both_points_in_one_record(self):
        url = self.extension(self.two, "Share", "example.share")
        path = url / "Contents/Info.plist"
        info = {"CFBundleIdentifier": "example.share",
                "NSExtension": {"NSExtensionPointIdentifier": "com.apple.share-services"}}
        path.write_bytes(plistlib.dumps(info))
        self.assertEqual(len(self.scan()), 2)
        expected = [f"example.one\t{self.a}\texample.viewer\t-",
                    f"example.two\t{self.b}\texample.viewer\t-"]
        for ex in (None, "com.apple.share-services", "example.picker"):
            with self.subTest(ex=ex):
                if ex:
                    info["EXAppExtensionAttributes"] = {"EXExtensionPointIdentifier": ex}
                content = plistlib.dumps(info)
                path.write_bytes(content)
                self.assertEqual(self.scan(point=""), expected + [
                    f"example.share\t{url}\t{ex or '-'}\tcom.apple.share-services"])
                self.assertEqual(path.read_bytes(), content)
                # A named point still matches only the ExtensionKit declaration.
                self.assertEqual(self.scan(point="com.apple.share-services"),
                                 [f"example.share\t{url}"] if ex == "com.apple.share-services" else [])

    def test_user_rejects_malformed_declaration_even_beside_valid_one(self):
        path = self.b / "Contents/Info.plist"
        for key, field, other, other_field in (
                ("EXAppExtensionAttributes", "EXExtensionPointIdentifier",
                 "NSExtension", "NSExtensionPointIdentifier"),
                ("NSExtension", "NSExtensionPointIdentifier",
                 "EXAppExtensionAttributes", "EXExtensionPointIdentifier")):
            for bad in ([], "bad", {}, {field: 1}, {field: ["bad"]}, {field: ""},
                        {field: " "}, {field: "bad\0name"}):
                with self.subTest(key=key, bad=bad):
                    info = {"CFBundleIdentifier": "example.two", key: bad,
                            other: {other_field: "example.good"}}
                    path.write_bytes(plistlib.dumps(info, fmt=plistlib.FMT_BINARY))
                    self.assertFalse(self.scan(1, point=""))

    def test_user_requires_a_point_and_rejects_duplicate_bundle_identifiers(self):
        path = self.b / "Contents/Info.plist"
        path.write_bytes(plistlib.dumps({"CFBundleIdentifier": "example.two"}))
        self.assertFalse(self.scan(1, point=""))
        path.write_bytes(plistlib.dumps({
            "CFBundleIdentifier": "example.one",
            "NSExtension": {"NSExtensionPointIdentifier": "example.other"}}))
        self.assertFalse(self.scan(1, point=""))

    def test_user_extension_scan_never_publishes_partial_set(self):
        for n in range(31):
            self.extension(self.two, str(n), f"example.ext{n}")
        self.assertFalse(self.scan(1, point=""))
        self.assertEqual(len(self.scan()), 33)
