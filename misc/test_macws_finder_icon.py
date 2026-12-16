"""Finder's empty custom-icon file must survive every package reader."""
import io
import stat
import zipfile
from unittest.mock import patch

if __package__:
    from . import test_macws_apps_install as base, test_macws_apps_pkg as flat
else:
    import test_macws_apps_install as base, test_macws_apps_pkg as flat

tree, archive, pkg = base.tree, base.archive, flat.pkg
ICON = "Café.app/Icon\r"


class FinderIcon(base.Guest):
    def test_dmg_stream_and_copy_keep_exact_leaf(self):
        listing = ("Type = Dmg\nType = APFS\n----------\n"
                   f"Path = {ICON}\nSize = 0\nMode = -rw-r--r--\n\n"
                   "Path = Café.app/Icon\nSize = 3\nMode = -rw-r--r--\n").encode()
        image = self.tmp / "trial.dmg"
        image.touch()
        with patch.object(archive, "_seven", side_effect=[io.BytesIO(listing), io.BytesIO(b"abc")]):
            archive.extract(image, self.apps, reader=image)
        copied = self.tmp / "copy"
        copied.mkdir()
        tree.copy_bundle(self.apps / "Café.app", copied)
        for root in (self.apps, copied):
            self.assertEqual((root / ICON).read_bytes(), b"")
            self.assertEqual((root / "Café.app/Icon").read_bytes(), b"abc")

    def test_zip_preview_and_selected_import(self):
        with zipfile.ZipFile(self.zip, "w") as z:
            z.writestr(base.unicode_zip_member(ICON.encode("utf-8"), ICON.encode()), b"")
            z.writestr("Other.app/file", b"other")
        with self.assertRaises(archive.ZipChoices) as choices:
            archive.extract(self.zip, self.apps, selected=None)
        self.assertEqual(choices.exception.paths, ["Café.app", "Other.app"])
        self.assertFalse(list(self.apps.iterdir()))
        archive.extract(self.zip, self.apps, selected="Café.app")
        self.assertEqual((self.apps / ICON).read_bytes(), b"")
        self.assertFalse((self.apps / "Other.app").exists())

    def test_pkg_component_in_app_install_location(self):
        data = flat.cpio(flat.record("./Icon\r", mode=stat.S_IFREG | 0o644),
                         flat.record("./Contents/data", b"data"))
        dest = tree.Tree(self.apps)
        pkg._cpio(io.BytesIO(data), ["Applications", "Café.app"], dest,
                  pkg.PackageBudget(100, 10000))
        self.assertEqual((self.apps / "Applications" / ICON).read_bytes(), b"")

    def test_carriage_return_is_never_a_general_path_exception(self):
        with self.assertRaises(ValueError):
            tree.parts_of(ICON)
        for path in ("Icon\r", "A.app/Icon\r/data", "A.app/Icon\r\r", "A.app/other\r",
                     "A.app/../Icon\r", "Bad\r.app/Icon\r", "A.app/Contents/MacOS/Icon\r"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                tree.Tree(self.apps).file(path, io.BytesIO(), 0, 0o644)
        for kind, mode, data in (("", 0o755, b""), ("", 0o644, b"x"),
                                 ("/", stat.S_IFDIR | 0o755, b""),
                                 ("", stat.S_IFLNK | 0o777, b"Icon")):
            with zipfile.ZipFile(self.zip, "w") as z:
                entry = zipfile.ZipInfo(ICON + kind)
                entry.external_attr = mode << 16
                entry.create_system = 3
                z.writestr(entry, data)
                z.writestr("B.app/data", b"ok")
            with self.subTest(mode=mode, size=len(data)):
                self.reject(self.zip)

    def test_dos_marker_with_contradictory_attributes(self):
        for attributes in (0x10, 0x81ed0000, 0xa1ff0000, 0x89a40000):
            with zipfile.ZipFile(self.zip, "w") as z:
                entry = zipfile.ZipInfo(ICON)
                entry.create_system = 0
                entry.external_attr = attributes
                z.writestr(entry, b"")
                z.writestr("B.app/data", b"ok")
            with self.subTest(attributes=attributes):
                self.reject(self.zip)
