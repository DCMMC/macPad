"""Private PKG font sidecars and versioned publication in an isolated user home."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import plistlib
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "layout/usr/macOS/bin"))
from macws_apps import maintenance as m
sys.path.pop(0)


class PackageFonts(unittest.TestCase):
    name = "Demo.app"
    path = m.LIBRARY + name

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.home = self.root / "Users/mobile"
        self.home.mkdir(parents=True)
        self.target = self.home / "Applications" / self.name
        self.store = self.home / m.STORE
        self.fonts = self.root / "Staged Fonts"
        self.fonts.mkdir()
        self.font = self.fonts / "界面.otf"
        self.font.write_bytes(b"first font")
        # These data-only fixtures never create a process.
        closed = patch.object(m, "_ensure_closed")
        self.scan = closed.start()
        self.addCleanup(closed.stop)

    def publish(self, version="1", *, with_fonts=True, **kwargs):
        app = Path(tempfile.mkdtemp(dir=self.root)) / self.name
        folder = app / "Contents/MacOS"
        folder.mkdir(parents=True)
        info = dict(CFBundleIdentifier="example.demo", CFBundleExecutable="demo",
                    CFBundleShortVersionString=version)
        (folder / "demo").write_bytes(b"main")
        (app / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
        result = dict(executable="demo", identifier="example.demo", version=version)
        with m.library(self.root, create=True, staging=True) as (home, apps):
            return m.publish(self.root, home, apps, app, result,
                             recheck=lambda: m.check_library(self.root, home, apps),
                             fonts=self.fonts if with_fonts else None, **kwargs)

    def slot(self, result):
        return self.store / result["receipt"]

    def receipt(self, result):
        return json.loads((self.slot(result) / m.RECEIPT).read_bytes())

    def test_private_fonts_stay_with_the_copy_and_never_modify_the_app(self):
        (self.fonts / "Latin.TTF").write_bytes(b"second font")
        first = self.publish()
        folder = self.slot(first) / "Fonts"
        self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700)
        expected = {}
        for source in self.fonts.iterdir():
            copy = folder / source.name
            self.assertEqual(stat.S_IMODE(copy.stat().st_mode), 0o600)
            self.assertNotEqual(copy.stat().st_ino, source.stat().st_ino)
            self.assertEqual(copy.read_bytes(), source.read_bytes())
            expected[source.name] = hashlib.sha256(source.read_bytes()).hexdigest()
        self.assertEqual(self.receipt(first)["fontsSHA256"], expected)
        self.assertFalse((self.root / "Library").exists())
        self.assertFalse((self.home / "Library").exists())
        self.assertEqual(sorted(p.name for p in self.target.rglob("*")),
                         ["Contents", "Info.plist", "MacOS", "demo"])
        self.assertTrue(self.publish(offer_update=True)["alreadyInstalled"])
        self.assertEqual(list(self.store.iterdir()), [folder.parent])
        for restore in (False, True):
            m.move(self.root, self.path, first["receipt"], restore=restore)
            self.assertEqual(self.target.exists(), restore)
            self.assertEqual(self.receipt(first)["fontsSHA256"], expected)
            self.assertTrue(folder.is_dir())

    def test_legacy_receipt_and_confirmed_addition_and_removal(self):
        first = self.publish(with_fonts=False)
        self.assertNotIn("fontsSHA256", self.receipt(first))
        self.assertFalse((self.slot(first) / "Fonts").exists())
        self.assertTrue(self.publish(with_fonts=False, offer_update=True)["alreadyInstalled"])
        add = self.publish(offer_update=True)["update"]
        second = self.publish(update=add)
        self.assertTrue((self.slot(second) / "Fonts").is_dir())
        remove = self.publish(with_fonts=False, offer_update=True)["update"]
        third = self.publish(with_fonts=False, update=remove)
        self.assertNotIn("fontsSHA256", self.receipt(third))
        self.assertTrue((self.slot(second) / "Fonts").is_dir())
        (self.slot(third) / "Fonts").mkdir()
        with self.assertRaises(ValueError):
            self.publish(with_fonts=False, offer_update=True)

    def test_update_and_restore_confirmation_bind_both_font_sets(self):
        first = self.publish()
        self.font.write_bytes(b"second")
        proposed = self.publish(offer_update=True)["update"]
        self.font.write_bytes(b"third")
        with self.assertRaises(ValueError):
            self.publish(update=proposed)
        self.font.write_bytes(b"second")
        second = self.publish(update=proposed)
        token = first["receipt"]
        restore = m.restore_offer(self.root, self.path, token)["replace"]
        for copy in (first, second):
            slot = self.slot(copy)
            font = slot / "Fonts" / self.font.name
            original = font.read_bytes()
            receipt = slot / m.RECEIPT
            before = receipt.read_bytes()
            font.write_bytes(b"new")
            with self.assertRaises(ValueError):
                m.restore_offer(self.root, self.path, token, replace=restore)
            row = self.receipt(copy)
            row["fontsSHA256"][font.name] = hashlib.sha256(b"new").hexdigest()
            receipt.write_text(json.dumps(row))
            with self.assertRaises(ValueError):
                m.restore_offer(self.root, self.path, token, replace=restore)
            receipt.write_bytes(before)
            font.write_bytes(original)
        restored = m.restore_offer(self.root, self.path, token, replace=restore)
        self.assertEqual(restored["backup"], second["receipt"])

    def test_mismatched_font_rejects_duplicate_update_removal_and_restore(self):
        first = self.publish()
        token = first["receipt"]
        copy = self.slot(first) / "Fonts" / self.font.name
        copy.write_bytes(b"changed")
        for version in ("1", "2"):
            with self.assertRaises(ValueError):
                self.publish(version, offer_update=True)
        with self.assertRaises(ValueError):
            m.move(self.root, self.path, token, restore=False)
        self.assertTrue(self.target.exists())
        copy.write_bytes(self.font.read_bytes())
        m.move(self.root, self.path, token, restore=False)
        copy.unlink()
        with self.assertRaises(ValueError):
            m.move(self.root, self.path, token, restore=True)
        self.assertFalse(self.target.exists())

    def test_changed_during_process_scan_leaves_only_previous_copy(self):
        first = self.publish()
        proposal = self.publish("2", offer_update=True)["update"]
        copy = self.slot(first) / "Fonts" / self.font.name
        self.scan.side_effect = lambda *_: copy.write_bytes(b"changed during scan")
        with self.assertRaises(ValueError):
            self.publish("2", update=proposal)
        self.assertEqual(list(self.store.iterdir()), [self.slot(first)])
        self.assertTrue(self.target.is_dir())

    def test_replacement_during_copy_and_interrupted_publication(self):
        def change_font(*_):
            self.font.write_bytes(b"other font")

        with patch.object(m, "check_space", side_effect=change_font), self.assertRaises(ValueError):
            self.publish()
        self.assertEqual(list(self.store.iterdir()), [])
        self.assertFalse(self.target.exists())
        with patch.object(m.os, "fsync", side_effect=InterruptedError), self.assertRaises(InterruptedError):
            self.publish()
        self.assertEqual(list(self.store.iterdir()), [])
        self.assertFalse(self.target.exists())

    def test_foreign_font_directory_and_links_cannot_be_adopted(self):
        first = self.publish()
        fonts = self.slot(first) / "Fonts"
        fonts.rename(self.root / "Original fonts")
        for link in (False, True):
            if link:
                fonts.symlink_to(self.root / "Original fonts")
            with self.assertRaises(ValueError):
                m.move(self.root, self.path, first["receipt"], restore=False)
        fonts.unlink()
        fonts.mkdir(mode=0o700)
        os.link(self.font, fonts / self.font.name)
        with self.assertRaises(ValueError):
            m.move(self.root, self.path, first["receipt"], restore=False)
        self.assertTrue(self.target.exists())

    def test_reject_empty_links_subdirectories_wrong_types_and_size_limits(self):
        self.font.unlink()
        with self.assertRaises(ValueError):
            self.publish()
        target = self.root / "Outside"
        target.write_bytes(b"untouched")
        for make in (lambda: self.font.touch(), lambda: self.font.mkdir(),
                     lambda: os.mkfifo(self.font), lambda: self.font.symlink_to(target),
                     lambda: os.link(target, self.font)):
            make()
            with self.assertRaises(ValueError):
                self.publish()
            if self.font.is_dir():
                self.font.rmdir()
            else:
                self.font.unlink()
        self.assertEqual(target.read_bytes(), b"untouched")
        for name in ("other.dfont", ".hidden.ttf", "bad\\name.otf"):
            path = self.fonts / name
            path.write_bytes(b"data")
            with self.assertRaises(ValueError):
                self.publish()
            path.unlink()
        with self.font.open("wb") as stream:
            stream.truncate((32 << 20) + 1)
        with self.assertRaises(ValueError):
            self.publish()
        self.font.write_bytes(b"123")
        (self.fonts / "more.ttf").write_bytes(b"456")
        with patch.object(m, "MAX_TOTAL_FONT_BYTES", 5), self.assertRaises(ValueError):
            self.publish()
        self.assertFalse(self.target.exists())

    def test_long_receipt_at_limit_and_duplicate_normalization(self):
        self.font.unlink()
        for i in range(128):
            (self.fonts / (str(i) + "中文" * 30 + ".ttf")).write_bytes(b"font")
        extra = self.fonts / "extra.ttf"
        extra.write_bytes(b"extra")
        with self.assertRaises(ValueError):
            self.publish()
        extra.unlink()
        first = self.publish()
        self.assertGreater((self.slot(first) / m.RECEIPT).stat().st_size, 16384)
        self.assertEqual(len(self.receipt(first)["fontsSHA256"]), 128)
        self.assertTrue(self.publish(offer_update=True)["alreadyInstalled"])
        self.assertEqual(m._font_key("É.otf"), m._font_key("e\u0301.OTF"))
        receipt = self.slot(first) / m.RECEIPT
        row = self.receipt(first)
        row["fontsSHA256"] = {"É.otf": "0" * 64, "e\u0301.OTF": "0" * 64}
        receipt.write_text(json.dumps(row))
        self.assertIsNone(m.receipt_for(self.root, self.path))


if __name__ == "__main__":
    unittest.main()
