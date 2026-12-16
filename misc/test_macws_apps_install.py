"""Exercise the installer against disposable Applications directories only."""
from __future__ import annotations

import binascii
import fcntl
import io
import json
import os
from pathlib import Path
import plistlib
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "layout/usr/macOS/bin"))
from macws_apps import archive, bundle, components, install, maintenance, tree
sys.path.pop(0)


def unicode_zip_member(raw, utf8, *, system=0):
    """Bit 11 clear, identical legacy bytes in both headers, Unicode Path v1."""
    class LegacyName(zipfile.ZipInfo):
        def _encodeFilenameFlags(self, *args):
            return raw, 0

    item = LegacyName(raw.decode("cp437"))
    item.create_system = system
    item.extra = struct.pack("<HHBI", 0x7075, 5 + len(utf8), 1, binascii.crc32(raw)) + utf8
    return item


class Guest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.root = self.tmp / "Guest"
        self.apps = self.root / "Users/mobile/Applications"
        self.apps.mkdir(parents=True)
        version = self.root / "System/Library/CoreServices/SystemVersion.plist"
        version.parent.mkdir(parents=True)
        version.write_bytes(plistlib.dumps({"ProductVersion": "13.4"}))
        self.zip = self.tmp / "Sample.zip"

    def reject(self, source, message=None, **kwargs):
        with self.assertRaisesRegex(ValueError, message or "."):
            install.install(source, self.root, **kwargs)
        self.assertEqual(list(self.apps.iterdir()), [])


class ImportBoundaries(Guest):
    def test_zip_preserves_in_bundle_sidecars_as_data_only(self):
        resource = "Folder/Example.app/Contents/Resources/说明.txt"
        companion = resource.replace("说明", "._说明")
        metadata = b"\x00\x05\x16\x07\x00\x02\x00\x00Mac OS X" + bytes(128)
        sidecar = zipfile.ZipInfo(companion)
        sidecar.create_system = 0
        sidecar.external_attr = 0x20
        with zipfile.ZipFile(self.zip, "w") as z:
            z.writestr(sidecar, metadata)
            z.writestr(resource, b"original")
            z.writestr("__MACOSX/" + companion, b"unrelated")
            z.writestr("Folder/._Example.app", b"wrapper")
            z.writestr("Folder/Example.app/Icon\r", b"")
            z.writestr("Folder/Example.app/._Icon\r", metadata)
            z.writestr("Other.app/Contents/._notice", b"other")
            z.writestr("Other.app/Contents/notice", b"text")
        with self.assertRaises(archive.ZipChoices) as choices:
            archive.extract(self.zip, self.apps, selected=None)
        self.assertEqual(choices.exception.paths, ["Folder/Example.app", "Other.app"])
        missing = archive.extract(self.zip, self.apps, selected="Folder/Example.app")
        self.assertNotIn(companion, missing)
        saved = self.apps / companion
        self.assertEqual(saved.read_bytes(), metadata)
        self.assertEqual(stat.S_IMODE(saved.stat().st_mode), 0o644)
        self.assertEqual((self.apps / resource).read_bytes(), b"original")
        self.assertFalse((self.apps / "__MACOSX").exists())
        self.assertFalse((self.apps / "Folder/._Example.app").exists())
        self.assertTrue((self.apps / "Folder/Example.app/Icon\r").is_file())
        self.assertFalse((self.apps / "Folder/Example.app/._Icon\r").exists())
        self.assertFalse((self.apps / "Other.app").exists())

    def test_zip_sidecars_share_boundaries_and_never_become_executable(self):
        for mode in (stat.S_IFREG | 0o755, stat.S_IFREG | 0o4644, stat.S_IFLNK | 0o644,
                     stat.S_IFDIR | 0o755, stat.S_IFIFO | 0o644):
            with self.subTest(mode=mode):
                entry = zipfile.ZipInfo("App.app/Contents/._demo")
                entry.create_system = 3
                entry.external_attr = mode << 16
                with zipfile.ZipFile(self.zip, "w") as z:
                    z.writestr(entry, b"demo")
                self.reject(self.zip, "普通文件")
        for name in ("App.app/../._x", "App.app/._X", "App.app/._x/y"):
            with self.subTest(name=name):
                with zipfile.ZipFile(self.zip, "w") as z:
                    z.writestr("App.app/._x", b"a")
                    z.writestr(name, b"b")
                self.reject(self.zip, "路径")

    def test_paths_and_name_collisions(self):
        for path in ("", ".", "..", "/App", "App/../outside", "App//file", "App/./file",
                     "App\\file", "App\x00file", "App\nfile", "é" * 128, "a/" * 65 + "b"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                tree.parts_of(path)
        for second in ("é", "É", "e\u0301", "é/child"):
            stage = tree.Tree(Path(tempfile.mkdtemp(dir=self.tmp)))
            stage.file("A.app/é", io.BytesIO(b"ok"), 2, 0o644)
            with self.subTest(second=second), self.assertRaises(ValueError):
                stage.file("A.app/" + second, io.BytesIO(), 0, 0o644)

    def test_defer_links_and_reject_conflicting_children(self):
        stage = tree.Tree(self.apps)
        stage.link("A.app/Current", "Versions/A")
        self.assertFalse((self.apps / "A.app/Current").is_symlink())
        with self.assertRaises(ValueError):
            stage.file("A.app/Current/child", io.BytesIO(), 0, 0o644)
        stage.file("A.app/Versions/A/data", io.BytesIO(b"ok"), 2, 0o644)
        stage.finish()
        self.assertEqual((self.apps / "A.app/Current/data").read_bytes(), b"ok")

    def test_link_cannot_leave_and_reenter_the_same_app(self):
        stage = tree.Tree(self.apps)
        stage.file("A.app/Contents/data", io.BytesIO(b"ok"), 2, 0o644)
        with self.assertRaises(ValueError):
            stage.link("A.app/Contents/alias", "../../A.app/Contents/data")
            stage.finish()

    def test_zip_names_links_and_special_files(self):
        for path, mode, data in (
                ("../Other.app/file", stat.S_IFREG, b"x"),
                ("A.app/../../outside", stat.S_IFREG, b"x"),
                ("A.app/mode", stat.S_IFREG | 0o4755, b"x"),
                ("A.app/fifo", stat.S_IFIFO | 0o644, b""),
                ("A.app/F", stat.S_IFLNK, b"/Applications"),
                ("A.app/F", stat.S_IFLNK, b"../B.app/target"),
                ("A.app/F", stat.S_IFLNK, b"missing"),
                ("A.app/F", stat.S_IFLNK, b"F")):
            with self.subTest(path=path, data=data):
                with zipfile.ZipFile(self.zip, "w") as z:
                    z.writestr("B.app/target", b"x")
                    entry = zipfile.ZipInfo(path)
                    entry.create_system = 3
                    entry.external_attr = mode << 16
                    z.writestr(entry, data)
                self.reject(self.zip)
        self.assertFalse((self.apps / "outside").exists())

    def test_zip_root_marker_keeps_path_checks_and_collisions(self):
        for name in ("./../A.app/file", ".//A.app/file", "././A.app/file",
                     "./A.app/./file", "./A.app/../file", "./A.app/data"):
            with self.subTest(name=name):
                with zipfile.ZipFile(self.zip, "w") as z:
                    z.writestr("A.app/data", "original")
                    z.writestr(name, "collision")
                self.reject(self.zip, "路径")

    def test_unmarked_unix_zip_paths_preserve_legacy_and_explicit_names(self):
        # Simulate the unflagged central and local name bytes that zipfile
        # cannot write via writestr. Keep both headers the same length.
        with zipfile.ZipFile(self.zip, "w") as z:
            z.writestr("./__MACOSX/Ignore.app/data", b"ignore")
            z.writestr("./A.app/marker", b"unmarked")
            z.writestr("A.app/x", b"cp437")
            z.writestr("A.app/测试", b"flagged")
            dos = zipfile.ZipInfo("A.app/windows")
            dos.create_system = 0
            z.writestr(dos, b"dos")
        raw = self.zip.read_bytes().replace(b"A.app/marker", "A.app/示例".encode())
        raw = raw.replace(b"A.app/x", b"A.app/\x82")
        raw = raw.replace(b"A.app/windows", b"A.app/\xc3\xa9-file")
        self.zip.write_bytes(raw)
        stage = self.tmp / "Stage"
        stage.mkdir()
        archive.extract(self.zip, stage)
        self.assertEqual([p.name for p in stage.iterdir()], ["A.app"])
        self.assertEqual({p.name: p.read_bytes() for p in (stage / "A.app").iterdir()},
                         {"示例": b"unmarked", "é": b"cp437", "测试": b"flagged",
                          b"\xc3\xa9-file".decode("cp437"): b"dos"})
        with zipfile.ZipFile(self.zip, "w") as z:
            z.writestr("./A.app/marker", "original")
            z.writestr("A.app/示例", "collision")
        self.zip.write_bytes(self.zip.read_bytes().replace(b"A.app/marker", "A.app/示例".encode()))
        self.reject(self.zip, "路径")

    def test_zip_unicode_path_extra_recovers_legacy_and_unflagged_names(self):
        name = "Demo.app/Contents/Resources/中文.txt"
        for encoding, system in (("gbk", 0), ("utf-8", 3)):
            with self.subTest(encoding=encoding):
                stage = Path(tempfile.mkdtemp(dir=self.tmp))
                raw = name.encode(encoding)
                item = unicode_zip_member(raw, name.encode(), system=system)
                # A preceding unrelated field must not hide the Unicode path.
                item.extra = struct.pack("<HHB", 0x5455, 1, 0) + item.extra
                with zipfile.ZipFile(self.zip, "w") as z:
                    z.writestr(item, b"content")
                with zipfile.ZipFile(self.zip) as z:
                    self.assertEqual(z.infolist()[0].orig_filename.encode("cp437"), raw)
                    self.assertIsNone(z.testzip())
                archive.extract(self.zip, stage)
                self.assertEqual((stage / name).read_bytes(), b"content")

    def test_zip_unicode_path_rejects_ambiguous_and_unsafe_entries(self):
        raw = b"A.app/\xd6\xd0"
        name = "A.app/中".encode()
        good = unicode_zip_member(raw, name).extra
        cases = [
            (raw, name, good + good), (raw, name, good[:4] + b"\x02" + good[5:]),
            (raw, name, good[:5] + bytes(4) + good[9:]), (raw, b"\xff", None),
            (raw, name + b"\0x", None), (raw + b"\0x", name, None),
            (raw, b"../" + name, None), (b"../" + raw, name, None),
            (raw, name + b"/", None), (raw, name + b"/file", None),
            (raw, b"B" + name[1:], None), (b"A.app/file", name, None),
            (raw, name + b"/..", None), (raw, b"/" + name, None),
            (raw, name + b"\\file", None),
            (raw, name + b".app", None), (raw, "A.app/.中".encode(), None),
        ]
        for original, utf8, extra in cases:
            with self.subTest(original=original, utf8=utf8, extra=extra):
                item = unicode_zip_member(original, utf8)
                if extra is not None:
                    item.extra = extra
                with zipfile.ZipFile(self.zip, "w") as z:
                    z.writestr(item, b"content")
                with self.assertRaises((ValueError, zipfile.BadZipFile)):
                    archive.extract(self.zip, self.apps)
                self.assertEqual(list(self.apps.iterdir()), [])

    def test_zip_unicode_path_must_agree_with_explicit_utf8(self):
        name = "A.app/甲"
        for path in (name, "A.app/乙"):
            item = zipfile.ZipInfo(name)
            item.extra = unicode_zip_member(name.encode(), path.encode()).extra
            with zipfile.ZipFile(self.zip, "w") as z:
                z.writestr(item, b"content")
            stage = Path(tempfile.mkdtemp(dir=self.tmp))
            if path == name:
                archive.extract(self.zip, stage)
                self.assertEqual((stage / path).read_bytes(), b"content")
            else:
                with self.assertRaises(ValueError):
                    archive.extract(self.zip, stage)

    def test_zip_unicode_path_keeps_local_header_and_collision_checks(self):
        raw = b"A.app/\xd6\xd0"
        name = "A.app/中"
        with zipfile.ZipFile(self.zip, "w") as z:
            z.writestr(unicode_zip_member(raw, name.encode()), b"first")
            z.writestr(name, b"second")
        self.reject(self.zip, "路径")
        self.zip.write_bytes(self.zip.read_bytes().replace(raw, b"B" + raw[1:], 1))
        with self.assertRaises(zipfile.BadZipFile):
            install.install(self.zip, self.root)
        self.assertEqual(list(self.apps.iterdir()), [])

    def test_limits_and_truncation(self):
        with zipfile.ZipFile(self.zip, "w") as z:
            z.writestr("A.app/one", b"x")
            z.writestr("A.app/two", b"y")
        with patch.object(archive, "MAX_ENTRIES", 1):
            self.reject(self.zip)
        with patch.object(tree, "RESERVE", 1 << 63):
            self.reject(self.zip, "空间")
        with patch.object(tree, "MAX_BYTES", 1):
            self.reject(self.zip, "GiB")
        with self.assertRaises(ValueError):
            tree.copy_exact(io.BytesIO(b"short"), 10)
        self.zip.write_bytes(self.zip.read_bytes()[:-10])
        with self.assertRaises((ValueError, zipfile.BadZipFile)):
            install.install(self.zip, self.root)
        self.assertEqual(list(self.apps.iterdir()), [])

    def test_zip_catalog_limit_applies_before_reading_directory(self):
        # Sparse fixture with a complete EOCD. ZipFile must not materialize
        # this oversized central directory before the import budget check.
        size = (32 << 20) + 1
        with self.zip.open("wb") as stream:
            stream.seek(size)
            stream.write(struct.pack("<4s4H2IH", b"PK\x05\x06", 0, 0, 1, 1, size, 0, 0))
        with patch.object(zipfile, "ZipFile", side_effect=AssertionError("late check")):
            self.reject(self.zip)

    def test_empty_unsupported_and_aliased_sources(self):
        with zipfile.ZipFile(self.zip, "w") as z:
            z.writestr("manual.txt", b"manual")
            z.writestr("__MACOSX/Example.app/Contents/._Info.plist", b"ignored")
        self.reject(self.zip, "未找到")
        link = self.tmp / "Link.zip"
        link.symlink_to(self.zip)
        self.reject(link)
        other = self.tmp / "Other.bin"
        other.write_bytes(self.zip.read_bytes())
        self.reject(other)
        self.apps.rmdir()
        elsewhere = self.tmp / "Elsewhere"
        elsewhere.mkdir()
        self.apps.symlink_to(elsewhere, target_is_directory=True)
        self.reject(self.zip, "Applications")

    def test_locked_and_replaced_source(self):
        with zipfile.ZipFile(self.zip, "w") as z:
            z.writestr("A.app/data", b"example")
        fd = os.open(self.apps, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.reject(self.zip, "正在安装")
        finally:
            os.close(fd)

        def replace_during_read(source, *args, **kwargs):
            archive.extract(source, *args, **kwargs)
            source.write_bytes(b"changed")

        with patch.object(install, "extract", replace_during_read):
            self.reject(self.zip, "源文件")

    def test_malformed_bundle_and_invalid_executable_metadata(self):
        app = self.tmp / "Broken.app"
        contents = app / "Contents"
        contents.mkdir(parents=True)
        for value in (1, ["name"], "MacOS/demo", "..", "", "missing"):
            with self.subTest(value=value):
                (contents / "Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": value}))
                self.reject(app)

    def test_macho_rejections_precede_publication(self):
        app = self.tmp / "Broken.app"
        binary = app / "Contents/MacOS/demo"
        binary.parent.mkdir(parents=True)
        (app / "Contents/Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": "demo"}))

        def image(platform=1, cpu=0x0100000c, minimum=0x0d0000, encrypted=False):
            cmds = struct.pack("<6I", 0x32, 24, platform, minimum, 0, 0)
            if encrypted:
                cmds += struct.pack("<6I", 0x2c, 24, 0, 0, 1, 0)
            return struct.pack("<8I", 0xfeedfacf, cpu, 0, 2, 1 + encrypted, len(cmds), 0, 0) + cmds

        for blob, message in ((image(cpu=0x01000007), "Intel"), (image(platform=2), "平台"),
                              (image(minimum=0x0d0401), "13.4.1"), (image(encrypted=True), "授权"),
                              (image(), "代码页"), (image()[:-1], None)):
            with self.subTest(message=message):
                binary.write_bytes(blob)
                self.reject(app, message)

    def test_disk_image_rejects_special_permissions(self):
        image = self.tmp / "Install.dmg"
        image.touch()
        for mode in (b"-rwsr-xr-x", b"-rwxr-Sr--", b"-rwxr-xr-t"):
            dest = Path(tempfile.mkdtemp(dir=self.tmp))
            table = (b"Type = Dmg\nType = HFS\n----------\n"
                     b"Path = A.app/data\nSize = 3\nMode = " + mode + b"\n")
            with self.subTest(mode=mode), patch.object(archive, "_seven", side_effect=[
                    io.BytesIO(table), io.BytesIO(b"abc")]), self.assertRaises(ValueError):
                archive.extract(image, dest, reader=image)

    def test_disk_image_listing_and_exact_stream_consumption(self):
        image = self.tmp / "Install.dmg"
        image.touch()
        header = b"Type = Dmg\nType = HFS\n----------\n"
        table = (b"Path = Readme\nSize = 2\nMode = -rw-r--r--\n\n"
                 b"Path = A.app/data\nSize = 3\nMode = -rwxr-xr-x\n\n"
                 b"Path = A.app/link\nSize = 5\nMode = lrwxrwxrwx\nSymbolic Link = data\n")
        payload = b"xxabcdata\0"
        for fs in (b"HFS", b"APFS"):
            dest = Path(tempfile.mkdtemp(dir=self.tmp))
            with self.subTest(fs=fs), patch.object(archive, "_seven", side_effect=[
                    io.BytesIO(header.replace(b"HFS", fs) + table), io.BytesIO(payload)]):
                archive.extract(image, dest, reader=image)
                self.assertFalse((dest / "Readme").exists())
                self.assertEqual((dest / "A.app/link").read_bytes(), b"abc")
                self.assertTrue((dest / "A.app/data").stat().st_mode & stat.S_IXUSR)
        for data in (payload[:-1], payload + b"x", payload.replace(b"data", b"xxxx")):
            with self.subTest(data=data), patch.object(archive, "_seven", side_effect=[
                    io.BytesIO(header + table), io.BytesIO(data)]):
                self.reject(image, reader=image)
        for bad in (header.replace(b"HFS", b"Mub") + table, header + table + b"Size = 1\n",
                    header + table.replace(b"Size = 3", b"Size = -2"),
                    header + table.replace(b"A.app/link", b"../A.app/link"),
                    header + table.replace(b"Size = 2", b"Size = 9999999999999")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                archive._listing(bad)


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang") and shutil.which("codesign"),
                     "Requires Apple compiler and codesign")
class SignedAppInstall(Guest):
    """Build our own Universal app and verify the installed copy with Apple's tools."""

    @classmethod
    def setUpClass(cls):
        build = tempfile.TemporaryDirectory()
        cls.addClassCleanup(build.cleanup)
        cls.fixture = Path(build.name) / "Sample App.app"
        # Exercise the exact Info.plist-to-filename lookup with non-ASCII ZIP names.
        binary = cls.fixture / "Contents/MacOS/示例"
        binary.parent.mkdir(parents=True)
        info = dict(CFBundleIdentifier="org.example.macpad.install-test", CFBundleVersion="1",
                    CFBundleShortVersionString="1.0", CFBundleExecutable=binary.name,
                    CFBundlePackageType="APPL", LSMinimumSystemVersion="11.0",
                    LSMinimumSystemVersionByArchitecture={"arm64": "12.3"})
        (cls.fixture / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
        resources = cls.fixture / "Contents/Resources"
        (resources / "Versions/A").mkdir(parents=True)
        (resources / "Versions/A/Text").write_text("example")
        (resources / "Versions/Current").symlink_to("A")
        (resources / "Text").symlink_to("Versions/Current/Text")
        source = Path(build.name) / "example.c"
        source.write_text("int main(void) { return 0; }")
        subprocess.run(["clang", "-arch", "arm64", "-arch", "x86_64", "-mmacosx-version-min=12",
                        source, "-o", binary], check=True)
        subprocess.run(["codesign", "-f", "-s", "-", "--timestamp=none", cls.fixture],
                       check=True, capture_output=True)
        cls.executable = binary.relative_to(cls.fixture)

    def setUp(self):
        super().setUp()
        self.source = self.tmp / "Source" / self.fixture.name
        shutil.copytree(self.fixture, self.source, symlinks=True)
        self.target = self.apps / self.fixture.name

    def verify_copy(self, result):
        self.assertEqual(result["path"], "/Users/mobile/Applications/" + self.fixture.name)
        self.assertTrue(result["installed"])
        self.assertEqual(result["architecture"], "arm64")
        self.assertEqual(result["minimum"], "12.3.0")
        self.assertEqual(result["version"], "1.0")
        self.assertEqual(list(self.apps.iterdir()), [self.target])
        self.assertEqual((self.target / self.executable).read_bytes(),
                         (self.fixture / self.executable).read_bytes())
        self.assertTrue((self.target / self.executable).stat().st_mode & stat.S_IXUSR)
        self.assertTrue((self.target / "Contents/Resources/Text").is_symlink())
        self.assertEqual((self.target / "Contents/Resources/Text").read_text(), "example")
        subprocess.run(["codesign", "--verify", "--strict", self.target], check=True)

    def test_preview_and_direct_install(self):
        result = install.install(self.source, self.root, preview=True)
        self.assertFalse(result["installed"])
        self.assertEqual(list(self.apps.iterdir()), [])
        self.assertEqual(result["codePages"], {
            "main": "matched", "launch": "untested",
            "components": dict(matched=0, failed=0, unchecked=0, truncated=False, samples=[])})
        self.verify_copy(install.install(self.source, self.root))

    def test_confirmed_import_completes_the_login_home_without_following_existing_entries(self):
        home = self.apps.parent
        outside = self.tmp / "Original"
        outside.mkdir(mode=0o755)
        (home / "Music").symlink_to(outside)
        (home / "Pictures").write_text("keep")
        (home / "Downloads").mkdir(mode=0o755)
        downloads = (home / "Downloads").stat()
        install.install(self.source, self.root, preview=True)
        self.assertFalse((home / "Documents").exists())
        result = install.install(self.source, self.root)
        self.assertEqual(result["unavailableFolders"], 2)
        self.assertTrue((home / "Music").is_symlink())
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual((home / "Pictures").read_text(), "keep")
        current = (home / "Downloads").stat()
        self.assertTrue(os.path.samestat(downloads, current))
        self.assertEqual(downloads.st_mode, current.st_mode)
        for name in ("Desktop", "Documents", "Movies"):
            self.assertEqual(stat.S_IMODE((home / name).stat().st_mode), 0o700)
        (home / "Movies").rmdir()
        same = install.install(self.source, self.root, offer_update=True)
        self.assertTrue(same["alreadyInstalled"])
        self.assertTrue((home / "Movies").is_dir())

    def add_component(self, relative):
        path = self.source / "Contents" / relative
        if path.suffix in (".xpc", ".appex", ".app"):
            contents = path / "Contents"
            contents.mkdir(parents=True)
            (contents / "Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": path.stem}))
            path = contents / "MacOS" / path.stem
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(self.fixture / self.executable, path)
        path.chmod(0o755)
        return path

    def change_code_page(self, binary):
        data = bytearray(binary.read_bytes())
        start, _ = next(bundle.native_slices(io.BytesIO(data), len(data)))
        data[start + 28] ^= 1  # Reserved header byte inside the signed first code page.
        binary.write_bytes(data)

    def test_component_code_pages_are_advisory_and_preserve_input(self):
        paths = [self.add_component(name) for name in (
            "MacOS/Worker", "XPCServices/Index.xpc", "PlugIns/Reader.appex")]
        good = install.install(self.source, self.root, preview=True)["codePages"]
        self.assertEqual(good["components"], dict(matched=3, failed=0, unchecked=0,
                                                  truncated=False, samples=[]))
        self.assertEqual(good["launch"], "untested")
        for path in paths:
            self.change_code_page(path)
        paths.append(self.add_component("Helpers/Other.app"))
        paths.append(self.source / self.executable)
        before = {path: (path.read_bytes(), stat.S_IMODE(path.stat().st_mode)) for path in paths}
        preview = install.install(self.source, self.root, preview=True)
        self.assertFalse(list(self.apps.iterdir()))
        report = preview["codePages"]
        self.assertEqual((report["main"], report["launch"]), ("matched", "untested"))
        children = report["components"]
        self.assertEqual((children["matched"], children["failed"], children["unchecked"]), (1, 3, 0))
        self.assertFalse(children["truncated"])
        self.assertCountEqual(children["samples"], ["Worker", "Index.xpc", "Reader.appex"])
        result = self.cli("--offer-update", "--", self.source)
        self.assertTrue(result["installed"])
        self.assertEqual(result["codePages"], report)
        for source, expected in before.items():
            for path in (source, self.target / source.relative_to(self.source)):
                self.assertEqual((path.read_bytes(), stat.S_IMODE(path.stat().st_mode)), expected)

    def test_component_code_page_budget_and_samples_are_bounded(self):
        names = [f"Tool{i}" for i in range(5)]
        for name in names:
            self.add_component("Helpers/" + name)
        with patch.object(components, "_MAX_COMPONENTS", 2):
            limited = install.install(self.source, self.root, preview=True)["codePages"]["components"]
        self.assertTrue(limited["truncated"])
        self.assertEqual(limited["matched"], 2)
        with patch.object(install, "COMPONENT_BYTES", 0), \
                patch.object(install, "verify_stream", side_effect=AssertionError("over budget")):
            report = install.install(self.source, self.root, preview=True)["codePages"]
        self.assertEqual(report["main"], "matched")
        children = report["components"]
        self.assertEqual((children["matched"], children["failed"], children["unchecked"]), (0, 0, 5))
        self.assertEqual(len(children["samples"]), 3)
        self.assertTrue(set(children["samples"]).issubset(names))
        with patch.object(install, "COMPONENT_BYTES", (self.source / self.executable).stat().st_size):
            result = install.install(self.source, self.root)
        self.assertTrue(result["installed"])
        children = result["codePages"]["components"]
        self.assertEqual((children["matched"], children["failed"], children["unchecked"]), (1, 0, 4))

    def test_component_check_cancellation_cleans_stage_before_publication(self):
        child = self.add_component("Helpers/Worker")
        original = child.read_bytes()
        with patch.object(install, "verify_stream", side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                install.install(self.source, self.root, offer_update=True)
        self.assertEqual(child.read_bytes(), original)
        self.assertEqual(list(self.apps.iterdir()), [])
        self.assertFalse((self.apps.parent / maintenance.STORE).exists())

    def test_unreadable_component_layout_is_not_a_confirmed_page_mismatch(self):
        helper = self.add_component("XPCServices/Legacy.xpc")
        helper.write_bytes(b"#!/bin/sh\nexit 0\n")
        alias = self.add_component("PlugIns/Alias.appex")
        alias.unlink()
        alias.symlink_to(os.path.relpath(self.source / self.executable, alias.parent))
        result = install.install(self.source, self.root)
        self.assertTrue(result["installed"])
        children = result["codePages"]["components"]
        self.assertEqual((children["matched"], children["failed"], children["unchecked"]), (0, 0, 2))
        self.assertCountEqual(children["samples"], ["Legacy.xpc", "Alias.appex"])

    def test_zip_missing_unix_mode_only_repairs_checked_native_helpers_in_staging(self):
        worker = self.add_component("Helpers/Worker")
        service = self.add_component("XPCServices/Read.xpc")
        extension = self.add_component("Extensions/Other.appex")
        explicit = self.add_component("Helpers/IntentionallyOff")
        bad = self.add_component("Helpers/Changed")
        self.change_code_page(bad)
        resource = self.add_component("Resources/Example")
        with zipfile.ZipFile(self.zip, "w") as archive_file:
            for path in self.source.rglob("*"):
                if not path.is_file() or path.is_symlink():
                    continue
                name = "Folder/" + path.relative_to(self.source.parent).as_posix()
                entry = zipfile.ZipInfo(name)
                entry.create_system = 3 if path == explicit else 0
                entry.external_attr = ((stat.S_IFREG | 0o644) << 16) if path == explicit else 32
                archive_file.writestr(entry, path.read_bytes())
        original = self.zip.read_bytes()
        with patch.object(install, "COMPONENT_BYTES", 0):
            preview = install.install(self.zip, self.root, preview=True)
            self.assertNotIn("restoredExecutables", preview)
        installed = install.install(self.zip, self.root)
        self.assertEqual(installed["restoredExecutables"], 3)
        self.assertEqual(installed["codePages"]["components"]["failed"], 1)
        self.assertEqual(self.zip.read_bytes(), original)
        for path in (worker, service, extension, explicit, bad, resource):
            dest = self.target / path.relative_to(self.source)
            self.assertEqual(stat.S_IMODE(dest.stat().st_mode),
                             0o744 if path in (worker, service, extension) else 0o644)
            self.assertEqual(dest.read_bytes(), path.read_bytes())
        duplicate = install.install(self.zip, self.root, offer_update=True)
        self.assertTrue(duplicate["alreadyInstalled"])

    def test_direct_bundle_without_helper_execute_permission_stays_unchanged(self):
        helper = self.add_component("Helpers/Worker")
        helper.chmod(0o644)
        result = install.install(self.source, self.root)
        self.assertNotIn("restoredExecutables", result)
        self.assertEqual(result["codePages"]["components"]["matched"], 1)
        for path in (helper, self.target / helper.relative_to(self.source)):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o644)

    def test_budget_limited_zip_review_and_install_choose_the_same_helpers(self):
        def write_zip(names):
            with zipfile.ZipFile(self.zip, "w") as archive_file:
                for rel in ("Contents/Info.plist", self.executable):
                    archive_file.write(self.source / rel, self.fixture.name + "/" + str(rel))
                for name in names:
                    entry = zipfile.ZipInfo(self.fixture.name + "/Contents/Helpers/" + name)
                    entry.create_system, entry.external_attr = 0, 32
                    archive_file.writestr(entry, (self.source / self.executable).read_bytes())

        write_zip(["Z", "A"])
        with patch.object(components, "_MAX_ENTRIES", 1):
            preview = install.install(self.zip, self.root, preview=True)
            self.assertTrue(preview["codePages"]["components"]["truncated"])
            self.assertNotIn("restoredExecutables", preview)
        with patch.object(install, "COMPONENT_BYTES", (self.source / self.executable).stat().st_size):
            initial = install.install(self.zip, self.root)
            self.assertEqual(initial["restoredExecutables"], 1)
            self.assertEqual(initial["codePages"]["components"]["samples"], ["Z"])
            write_zip(["A", "Z"])
            repeat = install.install(self.zip, self.root, offer_update=True)
            self.assertTrue(repeat["alreadyInstalled"])
            self.assertEqual(initial["codePages"], repeat["codePages"])

    def cli(self, *args, success=True):
        # Use the production parser and output contract with a disposable guest.
        program = ("import sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); "
                   "import macws_install_app as cli; cli.ROOT=Path(sys.argv[2]); "
                   "sys.argv=['installer']+sys.argv[3:]; sys.exit(cli.main())")
        script_dir = Path(__file__).resolve().parents[1] / "layout/usr/macOS/bin"
        result = subprocess.run([sys.executable, "-I", "-B", "-c", program, script_dir,
                                 self.root, *args], capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0 if success else 1, result)
        data = json.loads(result.stdout)
        self.assertEqual("error" not in data, success)
        return data

    def test_cli_reversible_removal_never_overwrites_or_adopts_a_copy(self):
        self.assertEqual(self.cli("--list-removed")["backups"], [])
        result = self.cli("--offer-update", "--", self.source)
        self.verify_copy(result)
        path, token = result["path"], result["receipt"]
        self.assertEqual(self.cli("--inspect-installed", "--", path)["receipt"], token)
        store = self.apps.parent / maintenance.STORE
        self.assertEqual((store / token).stat().st_mode & 0o077, 0)
        self.assertTrue(self.cli("--remove", token, "--", path)["removed"])
        self.assertFalse(self.target.exists())
        preview = self.cli("--offer-restore", token, "--", path)
        self.assertTrue(preview["vacant"])
        self.assertNotIn("replace", preview)
        self.cli("--replace-restore", token, "f" * 64, "--", path, success=False)
        self.assertFalse(self.target.exists())
        self.assertEqual(self.cli("--list-removed")["backups"][0]["receipt"], token)
        shutil.copytree(self.fixture, self.target, symlinks=True)
        inode = self.target.stat().st_ino
        self.assertNotIn("receipt", self.cli("--inspect-installed", "--", path))
        self.cli("--restore", token, "--", path, success=False)
        self.cli("--offer-restore", token, "--", path, success=False)
        self.cli("--remove", token, "--", path, success=False)
        self.cli("--offer-update", "--", self.source, success=False)
        self.assertEqual(self.target.stat().st_ino, inode)
        self.target.rename(self.tmp / "External.app")
        self.assertTrue(self.cli("--restore", token, "--", path)["restored"])
        self.assertEqual(self.cli("--list-removed")["backups"], [])
        self.verify_copy(result)

    def test_same_managed_bundle_is_a_read_only_result_only_for_offer_update(self):
        first = self.cli("--offer-update", "--", self.source)
        inode = self.target.stat().st_ino
        self.cli("--", self.source, success=False)
        self.cli("--update", "0" * 64, "--", self.source, success=False)
        repeat = self.cli("--offer-update", "--", self.source)
        self.assertTrue(repeat["alreadyInstalled"])
        self.assertFalse(repeat["installed"])
        self.assertNotIn("update", repeat)
        for key in ("path", "name", "version", "receipt", "diagnostics", "minimum", "architecture", "codePages"):
            self.assertEqual(repeat[key], first[key])
        self.assertEqual(self.target.stat().st_ino, inode)
        self.assertEqual(self.cli("--list-removed")["backups"], [])
        self.assertEqual([entry.name for entry in (self.apps.parent / maintenance.STORE).iterdir()],
                         [first["receipt"]])
        self.verify_copy(first)

    def test_tree_comparison_is_not_a_launch_or_first_import_cost(self):
        with patch.object(maintenance, "_tree_digest", side_effect=AssertionError("tree scan")):
            first = install.install(self.source, self.root, offer_update=True)
            self.assertEqual(maintenance.receipt_for(self.root, first["path"]), first["receipt"])
            self.assertEqual(maintenance.removed(self.root), [])

    def test_duplicate_requires_every_entry_and_a_matching_receipt(self):
        first = install.install(self.source, self.root)
        resources = self.target / "Contents/Resources"
        text = resources / "Versions/A/Text"
        link = resources / "Text"
        receipt = self.apps.parent / maintenance.STORE / first["receipt"] / maintenance.RECEIPT

        def refuse():
            with self.assertRaises(ValueError):
                install.install(self.source, self.root, offer_update=True)

        text.write_text("changed")
        refuse()
        text.write_text("example")
        text.chmod(0o755)
        refuse()
        text.chmod(0o644)
        link.unlink()
        link.symlink_to("Versions/A/Text")  # Same bytes at the end of a different link.
        refuse()
        link.unlink()
        link.symlink_to("Versions/Current/Text")
        (resources / "Extra").mkdir()
        refuse()
        (resources / "Extra").rmdir()
        self.assertTrue(install.install(self.source, self.root, offer_update=True)["alreadyInstalled"])
        row = json.loads(receipt.read_bytes())
        row["sha256"][1] = "0" * 64
        receipt.write_text(json.dumps(row))
        refuse()
        self.verify_copy(first)

    def test_refuse_changed_bundles_unsafe_paths_links_and_busy_launch(self):
        result = install.install(self.source, self.root)
        path, token = result["path"], result["receipt"]
        for name, receipt in ((path, "../bad"), ("/Applications/Example.app", token),
                              (path.replace("/Sample", "/./Sample"), token)):
            with self.assertRaises(ValueError):
                maintenance.move(self.root, name, receipt, restore=False)
        fd = os.open(self.apps, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            with self.assertRaisesRegex(ValueError, "正在安装"):
                maintenance.move(self.root, path, token, restore=False)
        finally:
            os.close(fd)
        store = self.apps.parent / maintenance.STORE
        store.rename(self.tmp / "Saved")
        store.symlink_to(self.tmp / "Saved")
        with self.assertRaises(OSError):
            maintenance.move(self.root, path, token, restore=False)
        store.unlink()
        (self.tmp / "Saved").rename(store)
        self.verify_copy(result)
        (self.target / self.executable).write_bytes(b"changed")
        with self.assertRaises(ValueError):
            maintenance.move(self.root, path, token, restore=False)
        self.assertEqual((self.target / self.executable).read_bytes(), b"changed")

    def test_live_helper_blocks_removal(self):
        result = install.install(self.source, self.root)
        helper = self.target / "Contents/MacOS/Helper"
        subprocess.run(["clang", "-x", "c", "-", "-o", helper], check=True,
                       input=b"#include <unistd.h>\nint main(void) {return sleep(10);}")
        with subprocess.Popen([helper]) as child:
            try:
                with self.assertRaisesRegex(ValueError, "退出应用"):
                    maintenance.move(self.root, result["path"], result["receipt"], restore=False)
                self.assertIsNone(child.poll())
                self.assertTrue(self.target.exists())
            finally:
                child.terminate()

    def test_canonical_alias_preserves_receipt_and_helper_guard(self):
        source = self.source.rename(self.source.with_name("Café.app"))
        result = install.install(source, self.root)
        name = result["name"]
        alt = unicodedata.normalize("NFD", name)
        if alt == name:
            alt = unicodedata.normalize("NFC", name)
        if not (self.apps / alt).exists():
            self.assertIsNone(maintenance.receipt_for(self.root, maintenance.LIBRARY + alt))
            return
        path = maintenance.LIBRARY + alt
        token = result["receipt"]
        self.assertIsNone(maintenance.receipt_for(self.root, maintenance.LIBRARY + alt.upper()))
        self.assertEqual(maintenance.receipt_for(self.root, path), token)
        # The helper path and receipt spelling may independently be NFC or NFD.
        helper = self.apps / name / "Contents/MacOS/Worker"
        subprocess.run(["clang", "-x", "c", "-", "-o", helper], check=True,
                       input=b"#include <unistd.h>\nint main(void) {return sleep(10);}")
        with subprocess.Popen([helper]) as child:
            try:
                for form in ("NFC", "NFD"):
                    with self.assertRaisesRegex(ValueError, "退出应用"):
                        maintenance._ensure_closed(self.root.resolve(), unicodedata.normalize(form, name))
                with self.assertRaisesRegex(ValueError, "退出应用"):
                    maintenance.move(self.root, path, token, restore=False)
            finally:
                child.terminate()
        helper.unlink()
        self.assertTrue(maintenance.move(self.root, path, token, restore=False)["removed"])
        self.assertTrue(maintenance.restore_offer(self.root, path, token)["vacant"])
        self.assertTrue(maintenance.move(self.root, path, token, restore=True)["restored"])
        self.assertEqual(maintenance.receipt_for(self.root, result["path"]), token)
        self.assertEqual(os.listdir(self.apps), [name])
        source = source.rename(source.with_name(alt))
        repeated = install.install(source, self.root, offer_update=True)
        self.assertTrue(repeated["alreadyInstalled"])
        self.assertEqual(repeated["receipt"], token)
        manifest = source / "Contents/Info.plist"
        info = plistlib.loads(manifest.read_bytes())
        info["CFBundleShortVersionString"] = "2.0"
        manifest.write_bytes(plistlib.dumps(info))
        subprocess.run(["codesign", "-f", "-s", "-", "--timestamp=none", source],
                       check=True, capture_output=True)
        offer = install.install(source, self.root, offer_update=True)
        second = install.install(source, self.root, update=offer["update"])
        self.assertEqual(os.listdir(self.apps), [second["name"]])
        self.assertEqual(maintenance.removed(self.root)[0]["path"], result["path"])
        old = maintenance.restore_offer(self.root, path, token)
        restored = maintenance.restore_offer(self.root, path, token, replace=old["replace"])
        self.assertEqual(restored["backup"], second["receipt"])
        self.assertEqual(os.listdir(self.apps), [name])
        self.assertEqual(maintenance.receipt_for(self.root, path), token)

    def test_external_replacement_during_process_scan_keeps_both_copies(self):
        first, proposal = self.prepare_update()
        saved = self.tmp / "Original.app"

        def finder_swap(root, name):
            self.target.rename(saved)
            shutil.copytree(self.fixture, self.target, symlinks=True)

        with patch.object(maintenance, "_ensure_closed", side_effect=finder_swap), \
                patch.object(maintenance, "_move", side_effect=AssertionError("unexpected rename")):
            with self.assertRaisesRegex(ValueError, "已变化"):
                install.install(self.source, self.root, update=proposal)
        self.assertTrue(saved.is_dir())
        self.assertIsNone(maintenance.receipt_for(self.root, first["path"]))
        self.assertEqual(maintenance.removed(self.root), [])
        self.verify_copy(first)

    def test_source_swap_at_rename_is_returned_exclusively(self):
        first = install.install(self.source, self.root)
        saved = self.tmp / "Original.app"
        move = maintenance._move

        def finder_swap(src, name, dst):
            if not saved.exists():
                self.target.rename(saved)
                shutil.copytree(self.fixture, self.target, symlinks=True)
            move(src, name, dst)

        with patch.object(maintenance, "_move", side_effect=finder_swap):
            with self.assertRaisesRegex(ValueError, "已变化"):
                maintenance.move(self.root, first["path"], first["receipt"], restore=False)
        self.assertTrue(saved.is_dir())
        self.assertIsNone(maintenance.receipt_for(self.root, first["path"]))
        self.assertEqual(maintenance.removed(self.root), [])
        self.verify_copy(first)

    def prepare_update(self):
        first = install.install(self.source, self.root)
        manifest = self.source / "Contents/Info.plist"
        info = plistlib.loads(manifest.read_bytes())
        info["CFBundleShortVersionString"] = "2.0"
        manifest.write_bytes(plistlib.dumps(info))
        subprocess.run(["codesign", "-f", "-s", "-", "--timestamp=none", self.source],
                       check=True, capture_output=True)
        offer = install.install(self.source, self.root, offer_update=True)
        self.assertEqual(offer["previous"], "1.0")
        self.assertFalse(offer["installed"])
        self.assertEqual(offer["codePages"]["launch"], "untested")
        self.verify_copy(first)
        return first, offer["update"]

    def test_update_binds_whole_candidate_and_keeps_previous_copy(self):
        first, proposal = self.prepare_update()
        resource = self.source / "Contents/Resources/Versions/A/Text"
        resource.write_text("changed")
        with self.assertRaises(ValueError):
            install.install(self.source, self.root, update=proposal)
        self.verify_copy(first)
        resource.write_text("example")
        second = self.cli("--update", proposal, "--", self.source)
        self.assertTrue(second["installed"])
        self.assertEqual(second["version"], "2.0")
        self.assertNotEqual(first["receipt"], second["receipt"])
        subprocess.run(["codesign", "--verify", "--strict", self.target], check=True)
        self.assertEqual(maintenance.removed(self.root)[0]["receipt"], first["receipt"])
        maintenance.move(self.root, second["path"], second["receipt"], restore=False)
        maintenance.move(self.root, first["path"], first["receipt"], restore=True)
        self.verify_copy(first)

    def test_update_publication_failure_restores_previous_copy(self):
        first, proposal = self.prepare_update()
        move = maintenance._move

        def interrupt(src, name, dst):
            if publish.call_count == 2:
                raise OSError("simulated publish error")
            move(src, name, dst)

        with patch.object(maintenance, "_move", side_effect=interrupt) as publish:
            with self.assertRaisesRegex(OSError, "simulated"):
                install.install(self.source, self.root, update=proposal)
            self.assertEqual(publish.call_count, 3)
        self.verify_copy(first)
        self.assertEqual(maintenance.removed(self.root), [])

    def restore_fixture(self):
        first, proposal = self.prepare_update()
        second = install.install(self.source, self.root, update=proposal)
        offer = self.cli("--offer-restore", first["receipt"], "--", first["path"])
        self.assertFalse(offer["vacant"])
        self.assertEqual(offer["previous"], second["version"])
        self.assertEqual(offer["version"], first["version"])
        self.assertRegex(offer["replace"], r"^[0-9a-f]{64}$")
        self.assertEqual(maintenance.receipt_for(self.root, first["path"]), second["receipt"])
        return first, second, offer["replace"]

    def test_explicit_backup_then_restore_is_reversible_and_cannot_be_replayed(self):
        first, second, proposal = self.restore_fixture()
        path, token = first["path"], first["receipt"]
        self.cli("--restore", token, "--", path, success=False)
        self.cli("--replace-restore", token, "0" * 64, "--", path, success=False)
        self.assertEqual(maintenance.receipt_for(self.root, path), second["receipt"])
        result = self.cli("--replace-restore", token, proposal, "--", path)
        self.assertEqual(result, dict(restored=True, removed=False, path=path,
                                      receipt=token, backup=second["receipt"], version="1.0"))
        self.cli("--replace-restore", token, proposal, "--", path, success=False)
        self.verify_copy(first)
        self.assertEqual(self.cli("--list-removed")["backups"][0]["receipt"], second["receipt"])
        reverse = maintenance.restore_offer(self.root, path, second["receipt"])
        restored = maintenance.restore_offer(self.root, path, second["receipt"], replace=reverse["replace"])
        self.assertEqual(restored["backup"], token)
        self.assertEqual(maintenance.receipt_for(self.root, path), second["receipt"])

    def test_restore_confirmation_binds_both_complete_copies_and_destination(self):
        first, second, proposal = self.restore_fixture()
        path, token = first["path"], first["receipt"]
        backup = self.apps.parent / maintenance.STORE / token / self.fixture.name
        for app in (backup, self.target):
            resource = app / "Contents/Resources/Versions/A/Text"
            resource.write_text("changed")
            with self.subTest(app=app), self.assertRaisesRegex(ValueError, "已变化"):
                maintenance.restore_offer(self.root, path, token, replace=proposal)
            resource.write_text("example")
            self.assertEqual(maintenance.receipt_for(self.root, path), second["receipt"])
        maintenance.move(self.root, path, second["receipt"], restore=False)
        with self.assertRaises(ValueError):
            maintenance.restore_offer(self.root, path, token, replace=proposal)
        self.assertFalse(self.target.exists())
        third = install.install(self.source, self.root)
        self.assertNotEqual(third["receipt"], second["receipt"])
        with self.assertRaises(ValueError):
            maintenance.restore_offer(self.root, path, token, replace=proposal)
        self.assertEqual(maintenance.receipt_for(self.root, path), third["receipt"])

    def test_restore_checks_receipt_identity_against_each_manifest_and_skips_running_app(self):
        first, second, proposal = self.restore_fixture()
        path, token = first["path"], first["receipt"]
        store = self.apps.parent / maintenance.STORE
        for copy in (first, second):
            receipt = store / copy["receipt"] / maintenance.RECEIPT
            contents = receipt.read_bytes()
            row = json.loads(contents)
            for key, value in (("identifier", ""), ("identifier", "other.app"), ("version", "0.1")):
                with self.subTest(copy=copy["receipt"], key=key, value=value):
                    receipt.write_text(json.dumps(dict(row, **{key: value})))
                    with self.assertRaisesRegex(ValueError, "已变化"):
                        maintenance.restore_offer(self.root, path, token)
            receipt.write_bytes(contents)
        with patch.object(maintenance, "_ensure_closed", side_effect=ValueError("still running")), \
                patch.object(maintenance, "_move", side_effect=AssertionError("unexpected rename")):
            with self.assertRaisesRegex(ValueError, "still running"):
                maintenance.restore_offer(self.root, path, token, replace=proposal)
        self.assertEqual(maintenance.receipt_for(self.root, path), second["receipt"])
        self.assertEqual(maintenance.removed(self.root)[0]["receipt"], token)

    def test_failed_restore_rolls_back_or_leaves_both_backups_if_obstructed(self):
        first, second, proposal = self.restore_fixture()
        path, token = first["path"], first["receipt"]
        move = maintenance._move
        marker = self.target / "untouched"

        def fail_restore(src, name, dst):
            if calls.call_count == 2:
                if obstruct:
                    self.target.mkdir()
                    marker.write_text("external")
                raise OSError("simulated restore failure")
            move(src, name, dst)

        for obstruct in (False, True):
            with self.subTest(obstruct=obstruct), patch.object(maintenance, "_move", side_effect=fail_restore) as calls:
                with self.assertRaises(ValueError if obstruct else OSError):
                    maintenance.restore_offer(self.root, path, token, replace=proposal)
                self.assertEqual(calls.call_count, 3)
                backups = {item["receipt"] for item in maintenance.removed(self.root)}
                if obstruct:
                    self.assertEqual(marker.read_text(), "external")
                    self.assertEqual(backups, {token, second["receipt"]})
                else:
                    self.assertEqual(maintenance.receipt_for(self.root, path), second["receipt"])
                    self.assertEqual(backups, {token})

    def test_no_overwrite_including_empty_directory(self):
        self.target.mkdir()
        for with_file in (False, True):
            marker = self.target / "keep"
            if with_file:
                marker.write_bytes(b"keep")
            with self.subTest(with_file=with_file), self.assertRaisesRegex(ValueError, "同名"):
                install.install(self.source, self.root)
            self.assertEqual(list(self.apps.iterdir()), [self.target])
            if with_file:
                self.assertEqual(marker.read_bytes(), b"keep")
            else:
                self.assertEqual(list(self.target.iterdir()), [])

    def test_main_code_and_minimum_version_are_checked(self):
        manifest = self.source / "Contents/Info.plist"
        original = manifest.read_bytes()
        info = plistlib.loads(original)
        info["LSMinimumSystemVersionByArchitecture"]["arm64"] = "14.0"
        manifest.write_bytes(plistlib.dumps(info))
        self.reject(self.source, "14.0.0")
        manifest.write_bytes(original)
        self.change_code_page(self.source / self.executable)
        self.reject(self.source, "代码页")

    def test_multi_zip_requires_exact_choice_and_excludes_nested_apps(self):
        with zipfile.ZipFile(self.zip, "w", compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr("Readme", "ignored")
            z.writestr("Other.app/Contents/Helpers/Nested.app/data", b"not a standalone app")
            z.write(self.source / self.executable, "Other.app/Contents/Helpers/Worker")
            for path in self.source.rglob("*"):
                name = "Install/" + path.relative_to(self.source.parent).as_posix()
                if path.is_symlink():
                    entry = zipfile.ZipInfo(name)
                    entry.create_system = 3
                    entry.external_attr = (stat.S_IFLNK | 0o777) << 16
                    z.writestr(entry, os.readlink(path))
                elif path.is_file():
                    z.writestr(name, path.read_bytes())  # No executable bits.
        selected = "Install/" + self.fixture.name
        with patch.object(install, "verify_stream", side_effect=AssertionError("unselected helper")):
            self.assertEqual(install.install(self.zip, self.root), {"choices": [selected, "Other.app"]})
            self.assertEqual(list(self.apps.iterdir()), [])
            self.reject(self.zip, selected="../" + selected)
            self.verify_copy(install.install(self.zip, self.root, selected=selected))

    @unittest.skipUnless(shutil.which("ditto"), "Apple ditto unavailable")
    def test_real_mac_zip_preserves_framework_links_and_signature(self):
        subprocess.run(["ditto", "-c", "-k", "--keepParent", "--sequesterRsrc",
                        self.source, self.zip], check=True)
        self.verify_copy(install.install(self.zip, self.root))

    def test_zip_unicode_path_preserves_declared_main_executable(self):
        with zipfile.ZipFile(self.zip, "w") as z:
            for path in self.source.rglob("*"):
                name = path.relative_to(self.source.parent).as_posix()
                if path == self.source / self.executable:
                    z.writestr(unicode_zip_member(name.encode("gbk"), name.encode()), path.read_bytes())
                elif path.is_symlink():
                    entry = zipfile.ZipInfo(name)
                    entry.create_system = 3
                    entry.external_attr = (stat.S_IFLNK | 0o777) << 16
                    z.writestr(entry, os.readlink(path))
                elif path.is_file():
                    z.write(path, name)
        original = self.zip.read_bytes()
        self.verify_copy(install.install(self.zip, self.root))
        self.assertEqual(self.zip.read_bytes(), original)

    def test_real_unix_zip_writers_preserve_the_declared_executable(self):
        for command in (["/usr/bin/tar", "--format", "zip", "-cf", self.zip, "."],
                        ["/usr/bin/zip", "-qry", self.zip, "."]):
            with self.subTest(writer=command[0]):
                self.zip.unlink(missing_ok=True)
                subprocess.run(command, cwd=self.source.parent, check=True)
                self.verify_copy(install.install(self.zip, self.root))
                shutil.rmtree(self.target)

    @unittest.skipUnless(shutil.which("hdiutil") and shutil.which("7zz"),
                         "Requires Apple hdiutil and a current 7zz")
    def test_real_hfs_and_apfs_images(self):
        reader = Path(shutil.which("7zz"))
        for fs in ("HFS+", "APFS"):
            with self.subTest(fs=fs):
                image = self.tmp / (fs + ".dmg")
                subprocess.run(["hdiutil", "create", "-srcfolder", self.source.parent,
                                "-fs", fs, "-volname", "Demo Installer", "-format", "UDZO",
                                image], capture_output=True, check=True, timeout=90)
                self.verify_copy(install.install(image, self.root, reader=reader))
                shutil.rmtree(self.target)

    @unittest.skipUnless(shutil.which("pkgbuild"), "Apple package tools unavailable")
    def test_apple_component_package_inside_zip(self):
        pkg = self.tmp / "Sample.pkg"
        subprocess.run(["pkgbuild", "--component", self.source, "--install-location",
                        "/Applications", pkg], capture_output=True, check=True)
        with zipfile.ZipFile(self.zip, "w") as z:
            z.write(pkg, "Vendor/Install.pkg")
        self.verify_copy(install.install(self.zip, self.root))


if __name__ == "__main__":
    unittest.main()
