"""Exercise multi-app ZIP choices, selective staging and the original install transaction."""
import plistlib
import shutil
import stat
import sys
import unittest
import zipfile
from unittest.mock import patch

if __package__:
    from . import test_macws_apps_install as fixtures
else:
    import test_macws_apps_install as fixtures

archive, install, tree = fixtures.archive, fixtures.install, fixtures.tree


class PlainZip(fixtures.Guest):
    def write(self, *entries):
        with zipfile.ZipFile(self.zip, "w", compression=zipfile.ZIP_DEFLATED) as z:
            for name, data in entries:
                z.writestr(name, data)

    def test_choices_match_full_walk_without_inflating_or_writing(self):
        name = "层/示例.app/Contents/data"
        self.write(("Suite.app/Tiny", b"small"), ("./Suite/Big.APP/", b""),
                   ("./Suite/Big.APP/Contents/Helpers/Nested.app/data", bytes(1 << 20)),
                   ("__MACOSX/Other.app/ignored", b"x"), ("Vendor/._Extra.app", b"x"),
                   ("Suite/Big.APP/Resources/Install.pkg", b"x"),
                   ("Suite/Big.APP/Resources/Install.dmg", b"x"), ("Outside.dmg", b"x"),
                   (fixtures.unicode_zip_member(name.encode("gbk"), name.encode()), b"ok"))
        # Match Path order (not slash-separated string order) and unwrapped extraction.
        stage = self.tmp / "All"
        stage.mkdir()
        archive.extract(self.zip, stage)
        expected = [p.relative_to(stage).as_posix() for p in sorted(archive.bundles(stage))]
        self.assertEqual(expected, ["Suite/Big.APP", "Suite.app", "层/示例.app"])
        with patch.object(zipfile.ZipExtFile, "read", side_effect=AssertionError("inflated")), \
                patch.object(archive, "_write", side_effect=AssertionError("staged")):
            for preview in (False, True):
                result = install.install(self.zip, self.root, preview=preview)
                self.assertEqual(result, {"choices": expected})
            for wrong in ("../Suite.app", "Suite", "suite.app", "Suite/Big.APP/Contents/Helpers/Nested.app"):
                self.reject(self.zip, "选中", selected=wrong)
            self.reject(self.zip, "许可协议", accepted_license="a" * 64)
        self.assertFalse(list(self.apps.iterdir()))

    def test_selection_keeps_only_exact_subtree_and_its_mode_provenance(self):
        a, b = "Vendor/App.app", "Vendor/App.appX/Tool.app"
        dos = zipfile.ZipInfo(a + "/Helpers/DOS")
        dos.create_system, dos.external_attr = 0, 32
        self.write((b + "/Other", bytes(2 << 20)), (a + "/Helpers/Nested.app/code", b"nest"),
                   (a + "/One.pkg", b"pkg"), (a + "/Two.DMG", b"dmg"), (dos, b"dos"))
        original = zipfile.ZipExtFile.read

        def only_selected(stream, *args):
            self.assertTrue(stream.name.startswith(a + "/"), stream.name)
            return original(stream, *args)

        small = shutil.disk_usage(self.apps)._replace(free=tree.RESERVE + 32768)
        with patch.object(tree.shutil, "disk_usage", return_value=small), \
                patch.object(zipfile.ZipExtFile, "read", only_selected):
            self.assertEqual(archive.extract(self.zip, self.apps, selected=a), {dos.filename})
        data = {p.relative_to(self.apps / a).as_posix(): p.read_bytes()
                for p in self.apps.rglob("*") if p.is_file() and (self.apps / a) in p.parents}
        self.assertFalse((self.apps / b).exists())
        self.assertEqual(data, {"Helpers/Nested.app/code": b"nest", "One.pkg": b"pkg",
                                "Two.DMG": b"dmg", "Helpers/DOS": b"dos"})

    def test_unselected_paths_collisions_types_modes_and_links_still_rejected(self):
        for name, mode, data in (
                ("Other.app/../out", stat.S_IFREG, b"x"),
                ("Other.app/e\u0301", stat.S_IFREG, b"x"),
                ("Other.app/É/child", stat.S_IFREG, b"x"),
                ("Other.app/unsafe", stat.S_IFREG | 0o4755, b"x"),
                ("Other.app/directory/", stat.S_IFDIR, b"x"),
                ("Other.app/disguised/", stat.S_IFLNK, b""),
                ("Other.app/pipe", stat.S_IFIFO, b""),
                ("Other.app/link", stat.S_IFLNK, b"../Keep.app/data")):
            entry = zipfile.ZipInfo(name)
            entry.create_system, entry.external_attr = 3, mode << 16
            self.write(("Keep.app/data", b"x"), ("Other.app/é", b"x"), (entry, data))
            for selected in (None, "Keep.app"):
                with self.subTest(name=name, selected=selected):
                    with patch.object(install.bundle, "inspect", side_effect=AssertionError("inspected")):
                        self.reject(self.zip, selected=selected)

    def test_unselected_local_headers_and_selected_crc_checked(self):
        with zipfile.ZipFile(self.zip, "w") as z:
            z.writestr("Keep.app/data", b"payload")
            z.writestr("Other.app/item", b"more")
        original = self.zip.read_bytes()
        self.zip.write_bytes(original.replace(b"Other.app/item", b"Other.app/fake", 1))
        for selected in (None, "Keep.app"):
            with self.assertRaises(zipfile.BadZipFile):
                install.install(self.zip, self.root, selected=selected)
        self.zip.write_bytes(original.replace(b"payload", b"content", 1))
        with self.assertRaises(zipfile.BadZipFile):
            install.install(self.zip, self.root, selected="Keep.app")
        self.assertFalse(list(self.apps.iterdir()))

    def test_directory_modes_are_normalized_but_special_file_modes_rejected(self):
        folder = zipfile.ZipInfo("Suite/A.app/")
        folder.create_system, folder.external_attr = 3, (stat.S_IFDIR | 0o2755) << 16
        entries = [(folder, b""), ("Suite/A.app/data", b"x"), ("B.app/data", b"y")]
        self.write(*entries)
        self.assertEqual(install.install(self.zip, self.root)["choices"], ["B.app", "Suite/A.app"])
        stage = self.tmp / "Selected"
        stage.mkdir()
        archive.extract(self.zip, stage, selected="Suite/A.app")
        self.assertEqual(stat.S_IMODE((stage / "Suite/A.app").stat().st_mode),
                         stat.S_IMODE((stage / "Suite").stat().st_mode))
        self.assertFalse((stage / "Suite/A.app").stat().st_mode & 0o7000)
        special = zipfile.ZipInfo("Suite/A.app/worker")
        special.create_system, special.external_attr = 3, (stat.S_IFREG | 0o2755) << 16
        self.write(*entries, (special, b"x"))
        for selected in (None, "Suite/A.app", "B.app"):
            self.reject(self.zip, "特殊权限", selected=selected)

    def test_whole_archive_counts_and_space_limits(self):
        self.write(("A.app/tiny", b"x"), ("B.app/vendor/huge", bytes(1 << 20)))
        for module, limit, value in ((archive, "MAX_BYTES", self.zip.stat().st_size),
                                     (archive, "MAX_ENTRIES", 1), (tree, "MAX_ENTRIES", 4)):
            with self.subTest(limit=limit, value=value), patch.object(module, limit, value):
                for selected in (None, "A.app"):
                    self.reject(self.zip, "过多|过大", selected=selected)
        with patch.object(tree, "RESERVE", 1 << 63):
            self.assertEqual(install.install(self.zip, self.root)["choices"], ["A.app", "B.app"])
            self.reject(self.zip, "空间", selected="A.app")
        self.write(*[(f"{i}.app/data", b"x") for i in range(33)])
        self.reject(self.zip, "应用过多", selected="0.app")

    def test_fallback_for_links_flat_packages_and_hidden_app_containers(self):
        link = zipfile.ZipInfo("B.app/link")
        link.create_system, link.external_attr = 3, (stat.S_IFLNK | 0o777) << 16
        for extra in ((link, b"data"), ("Vendor.pkg", b"flat"), (".off.app/Hidden.app/file", b"x")):
            with self.subTest(name=extra[0]):
                self.write(("A.app/data", b"a"), ("B.app/data", b"b"), extra)
                with patch.object(archive, "_write", wraps=archive._write) as writer:
                    result = install.install(self.zip, self.root, preview=True)
                self.assertEqual(result, {"choices": ["A.app", "B.app"]})
                self.assertEqual(writer.call_count, 3)

    def test_choices_recheck_source_before_returning(self):
        self.write(("A.app/x", b""), ("B.app/y", b""))
        original = archive._zip_selection

        def replace_after_scan(*args):
            try:
                return original(*args)
            finally:
                self.zip.rename(self.tmp / "previous")
                self.write(("C.app/z", b""))

        with patch.object(archive, "_zip_selection", replace_after_scan):
            self.reject(self.zip, "源文件发生变化")


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang") and shutil.which("codesign"),
                     "macOS and Apple compiler required")
class SelectedInstall(unittest.TestCase):
    def test_real_cli_preview_install_duplicate_update_and_stale_confirmation(self):
        fixture = fixtures.SignedAppInstall()
        fixture.setUpClass()
        self.addCleanup(fixture.doClassCleanups)
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        selected = "Suite/" + fixture.source.name
        choice = ["--select", selected, "--", fixture.zip]

        def write(resource):
            with zipfile.ZipFile(fixture.zip, "w") as z:
                z.writestr("Other.app/data", b"other")
                for rel in ("Contents/Info.plist", fixture.executable):
                    z.write(fixture.source / rel, selected + "/" + str(rel))
                z.writestr(selected + "/Contents/Resources/Item", resource)

        write(b"first")
        self.assertEqual(fixture.cli("--preview", "--", fixture.zip), {"choices": ["Other.app", selected]})
        preview = fixture.cli("--preview", *choice)
        self.assertFalse(preview["installed"])
        first = fixture.cli("--offer-update", *choice)
        self.assertTrue(first["installed"])
        self.assertTrue(fixture.cli("--offer-update", *choice)["alreadyInstalled"])
        manifest = fixture.source / "Contents/Info.plist"
        info = plistlib.loads(manifest.read_bytes())
        info["CFBundleShortVersionString"] = "2.0"
        manifest.write_bytes(plistlib.dumps(info))
        write(b"second")
        token = fixture.cli("--offer-update", *choice)["update"]
        write(b"changed")
        fixture.cli("--update", token, *choice, success=False)
        item = fixture.target / "Contents/Resources/Item"
        self.assertEqual(item.read_bytes(), b"first")
        write(b"second")
        second = fixture.cli("--update", token, *choice)
        self.assertEqual(second["version"], "2.0")
        self.assertEqual(item.read_bytes(), b"second")
        self.assertEqual(fixture.cli("--list-removed")["backups"][0]["receipt"], first["receipt"])
        self.assertEqual(list(fixture.apps.iterdir()), [fixture.target])
