"""Local process-only CoreText tests with an original, one-glyph font."""
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import struct
import subprocess
import sys
import tempfile
import unicodedata
import unittest

ROOT = Path(__file__).resolve().parents[1]
GUEST = "/Users/mobile/Applications/Example.app/Contents/MacOS/Example"


def make_font(path, name="MacPadTestFace"):
    """Build a minimal TrueType font from scratch, with no third-party assets."""
    def words(*values):
        return struct.pack(f">{len(values)}H", *(v & 0xffff for v in values))

    def checksum(data):
        return sum(x for x, in struct.iter_unpack(">I", data)) & 0xffffffff

    names = strings = b""
    for key, value in [(1, name), (2, "Regular"), (4, name), (6, name)]:
        encoded = value.encode("utf-16be")
        names += words(3, 1, 0x0409, key, len(encoded), len(strings))
        strings += encoded
    # One contour, three on-curve points. Coordinates are stored as deltas.
    box = words(10, 10, 590, 730)
    glyph = words(1) + box + words(2, 0) + bytes([1, 1, 1]) + words(10, 290, 290, 10, 720, -720) + b"\0"
    code = 0xe00a
    cmap = words(4, 32, 0, 4, 4, 1, 0, code, 0xffff, 0, code, 0xffff, 1 - code, 1, 0, 0)
    tables = {
        "head": words(1, 0, 1, 0, 0, 0, 0x5f0f, 0x3cf5, 3, 1000) + bytes(16) + box
                + words(0, 3, 2, 0, 0),
        "hhea": words(1, 0, 800, -200, 0, 600, 10, 10, 590, 1) + bytes(14) + words(1),
        "maxp": words(1, 0, 2, 3, 1, 0, 0, 2) + bytes(16),
        "hmtx": words(600, 0, 10),
        "glyf": glyph,
        "loca": words(0, 0, len(glyph) // 2),
        "name": words(0, 4, 6 + len(names)) + names + strings,
        "post": words(3, 0) + bytes(28),
        "OS/2": words(0, 600, 400, 5) + bytes(50) + b"TEST"
                + words(0, code, code, 800, -200, 0, 800, 200),
        "cmap": words(0, 1, 3, 1, 0, 12) + cmap,
    }
    directory = words(1, 0, len(tables), 128, 3, 32)
    payload = b""
    for tag, data in sorted(tables.items()):
        offset = 12 + 16 * len(tables) + len(payload)
        if tag == "head":
            adjustment = offset + 8
        padded = data + bytes(-len(data) % 4)
        directory += tag.encode() + struct.pack(">III", checksum(padded), offset, len(data))
        payload += padded
    font = bytearray(directory + payload)
    struct.pack_into(">I", font, adjustment, (0xb1b0afba - checksum(font)) & 0xffffffff)
    Path(path).write_bytes(font)


@unittest.skipUnless(sys.platform == "darwin" and os.getuid() == os.geteuid() == 501
                     and shutil.which("clang"), "requires a normal UID 501 Mac account")
class PackageFonts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.tool = Path(tmp.name) / "probe"
        source = r"""
#import "MacWSPackageFonts.h"
static bool witness(void) {
    CTFontRef font = CTFontCreateWithName(CFSTR("MacPadTestFace"), 18, NULL);
    CFStringRef name = CTFontCopyPostScriptName(font);
    UniChar scalar = 0xe00a;
    CGGlyph glyph = 0;
    bool match = CFEqual(name, CFSTR("MacPadTestFace")) &&
        CTFontGetGlyphsForCharacters(font, &scalar, &glyph, 1) && glyph == 1;
    CFRelease(name);
    CFRelease(font);
    return match;
}
int main(int argc, char **argv) { @autoreleasepool {
    if (argc != 3 || !MacWSFontNativeMac() || witness()) return 2;
    MacWSObservePackageFonts(); // No AppKit activity in this CLI.
    size_t count = MacWSRegisterPackageFontsAt(argv[1], argv[2]);
    printf("%zu %d\n", count, witness());
} }
"""
        subprocess.run(["clang", "-x", "objective-c", "-", "-fno-objc-arc", "-Wall", "-Wextra",
                        "-Werror", "-I", ROOT / "libmachook/Compatibility", "-framework", "Foundation",
                        "-framework", "CoreText", "-o", cls.tool], input=source, text=True, check=True)

    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.home = Path(root.name).resolve()
        self.app = self.home / "Applications/Example.app"
        self.exe = self.app / "Contents/MacOS/Example"
        self.exe.parent.mkdir(parents=True)
        self.exe.write_bytes(b"not executed or hashed on startup")
        self.exe.chmod(0o755)
        self.manifest = self.app / "Contents/Info.plist"
        info = dict(CFBundleExecutable="Example", CFBundleIdentifier="org.example.test")
        self.manifest.write_bytes(plistlib.dumps(info))
        st = self.app.stat()
        token = f"{st.st_ino:016x}{int(st.st_birthtime * 1e9):016x}"
        store = self.home / ".macpad-library"
        store.mkdir(mode=0o700)
        self.slot = store / token
        self.slot.mkdir(mode=0o700)
        self.folder = self.slot / "Fonts"
        self.folder.mkdir(mode=0o700)
        self.font = self.folder / "Witness.TtF"
        make_font(self.font)
        self.font.chmod(0o600)
        self.receipt = self.slot / "receipt.json"
        self.row = dict(format=1, receipt=token, executable="Example", name="Example.app",
                        identifier=info["CFBundleIdentifier"], version="",
                        sha256=[self.digest(self.manifest), self.digest(self.exe)],
                        fontsSHA256={self.font.name: self.digest(self.font)})
        self.save()

    @staticmethod
    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def save(self):
        self.receipt.write_text(json.dumps(self.row))
        self.receipt.chmod(0o600)

    def run_probe(self, guest=GUEST, expected="0 0", host_root=""):
        result = subprocess.run([self.tool, self.home, guest], capture_output=True,
                                text=True, check=True, timeout=15,
                                env=dict(os.environ, MACWS_CHROOT_HOST_ROOT=host_root))
        self.assertEqual(result.stdout.strip(), expected, result.stderr)
        return result.stderr

    def test_private_font_matches_in_one_process_only(self):
        self.assertIn("registered=1 expected=1", self.run_probe(expected="1 1"))
        self.folder.rename(self.slot / "Disabled")
        self.assertNotIn("PACKAGE-FONTS", self.run_probe())

    def test_mixed_case_suffix_still_requires_the_exact_receipt_name(self):
        renamed = self.app.with_suffix(".App")
        self.app.rename(renamed)
        guest = GUEST.replace(self.app.name, renamed.name)
        self.run_probe(guest)
        self.row["name"] = renamed.name
        self.save()
        self.run_probe(guest, "1 1")

    def test_receipt_and_manifest_match_canonical_names_only(self):
        app = self.app.rename(self.app.with_name("Café.app"))
        (app / "Contents/MacOS/Example").rename(app / "Contents/MacOS/Résumé")
        manifest = app / "Contents/Info.plist"
        info = plistlib.loads(manifest.read_bytes())
        guest = "/Users/mobile/Applications/Café.app/Contents/MacOS/Résumé"
        for form in ("NFD", "NFC"):
            self.row["name"] = unicodedata.normalize(form, "Café.app")
            self.row["executable"] = unicodedata.normalize(form, "Résumé")
            info["CFBundleExecutable"] = unicodedata.normalize(
                "NFC" if form == "NFD" else "NFD", "Résumé")
            manifest.write_bytes(plistlib.dumps(info))
            self.row["sha256"][0] = self.digest(manifest)
            self.save()
            for request in ("NFC", "NFD"):
                with self.subTest(receipt=form, request=request):
                    self.run_probe(unicodedata.normalize(request, guest), "1 1")
        self.run_probe(guest.replace("Café", "café"))
        self.run_probe(guest.replace("Résumé", "résumé"))
        for key, invalid in (("name", "café.app"), ("executable", "résumé"),
                             ("executable", "Résumé\0"), ("name", 42)):
            original = self.row[key]
            self.row[key] = invalid
            self.save()
            with self.subTest(key=key, value=invalid):
                self.run_probe(guest)
            self.row[key] = original
        info["CFBundleExecutable"] = "résumé"
        manifest.write_bytes(plistlib.dumps(info))
        self.row["sha256"][0] = self.digest(manifest)
        self.save()
        self.run_probe(guest)
        # Even mutually consistent metadata must match physical case.
        self.row["executable"] = "résumé"
        self.save()
        self.run_probe(guest.replace("Résumé", "résumé"))
        self.row["name"] = "café.app"
        self.row["executable"] = "Résumé"
        info["CFBundleExecutable"] = "Résumé"
        manifest.write_bytes(plistlib.dumps(info))
        self.row["sha256"][0] = self.digest(manifest)
        self.save()
        self.run_probe(guest.replace("Café", "café"))

    def test_rejects_collections_even_when_extension_is_ttf(self):
        self.font.write_bytes(b"ttcf" + self.font.read_bytes()[4:])
        self.row["fontsSHA256"][self.font.name] = self.digest(self.font)
        self.save()
        self.run_probe()

    def test_exact_host_root_boundary(self):
        root = "/private/var/mnt/rootfs"
        self.run_probe(root + GUEST, "1 1", root)
        self.run_probe(root + GUEST)
        self.run_probe(root + "-old" + GUEST, host_root=root)
        self.run_probe("/tmp" + root + GUEST, host_root=root)
        self.run_probe("/tmp" + GUEST, host_root="/tmp")

    def test_identity_and_declared_executable(self):
        for invalid in (GUEST.replace("Example.app", ".Hidden.app"),
                        GUEST.replace("Example.app", "Dir/Example.app"), GUEST + "/Helper",
                        GUEST + "Helper", GUEST.replace("mobile", "other")):
            self.run_probe(invalid)
        self.row["receipt"] = "0" * 32
        self.save()
        self.run_probe()
        self.row["receipt"] = self.slot.name
        info = plistlib.loads(self.manifest.read_bytes())
        info["CFBundleExecutable"] = "Other"
        self.manifest.write_bytes(plistlib.dumps(info))
        self.row["sha256"][0] = self.digest(self.manifest)
        self.save()
        self.run_probe()

    def test_permissions_links_and_digest(self):
        for path in (self.app, self.exe, self.folder, self.slot, self.font, self.receipt):
            with self.subTest(path=path):
                original = path.stat().st_mode
                path.chmod(original | 0o020)
                self.run_probe()
                path.chmod(original)
                saved = self.home / "saved"
                path.rename(saved)
                path.symlink_to(saved)
                self.run_probe()
                path.unlink()
                saved.rename(path)
        self.row["fontsSHA256"][self.font.name] = "0" * 64
        self.save()
        self.run_probe()

    def test_corrupt_extra_missing_or_oversize_font_is_atomic(self):
        extra = self.folder / "Extra.otf"
        extra.write_bytes(b"OTTO" + b"\0" * 20)
        extra.chmod(0o600)
        self.run_probe()
        self.row["fontsSHA256"][extra.name] = self.digest(extra)
        self.save()
        self.run_probe()
        with extra.open("wb") as stream:
            stream.truncate((32 << 20) + 1)
        self.run_probe()
        extra.unlink()
        self.run_probe()
        os.mkfifo(extra, mode=0o600)
        self.run_probe()

    def test_font_count_and_receipt_bounds(self):
        digest = self.digest(self.font)
        for index in range(128):
            copy = self.folder / f"copy-{index}.ttf"
            shutil.copyfile(self.font, copy)
            copy.chmod(0o600)
            self.row["fontsSHA256"][copy.name] = digest
        self.save()
        self.run_probe()
        self.row["fontsSHA256"] = {self.font.name: digest}
        for path in self.folder.glob("copy-*"):
            path.unlink()
        self.row["oversize"] = "x" * (128 << 10)
        self.save()
        self.run_probe()
