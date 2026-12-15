"""A downloaded ZIP can transport one disk image, without recursive extraction."""
import io
import shutil
import stat
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

if __package__:
    from . import test_macws_apps_install as fixtures, test_macws_apps_pkg as packages
else:
    import test_macws_apps_install as fixtures
    import test_macws_apps_pkg as packages

archive, install = fixtures.archive, fixtures.install


def listing(name, data, *, mode="-rw-r--r--", extra=""):
    return io.BytesIO(("Type = Dmg\nType = HFS\n----------\n"
                       f"Path = {name}\nSize = {len(data)}\nMode = {mode}\n{extra}").encode())


class WrappedImage(fixtures.Guest):
    def wrap(self, name="Vendor/Setup.DMG", data=b"disk", mode=stat.S_IFREG):
        with zipfile.ZipFile(self.zip, "w") as z:
            entry = zipfile.ZipInfo(name)
            entry.external_attr = mode << 16
            entry.create_system = 3
            z.writestr(entry, data)

    def test_direct_apps_take_precedence_and_keep_embedded_resources(self):
        with zipfile.ZipFile(self.zip, "w") as z:
            z.writestr("Unrelated.dmg", b"never read")
            z.writestr("Demo.app/Contents/Resources/Embedded.dmg", b"resource")
            z.writestr("Another.app/contents", b"two")
            z.writestr("Other.dmg", b"never read")
        with patch.object(archive, "_seven", side_effect=AssertionError("unrelated image")):
            missing = archive.extract(self.zip, self.apps)
        self.assertEqual(missing, set())
        self.assertEqual(sorted(p.name for p in archive.bundles(self.apps)), ["Another.app", "Demo.app"])
        self.assertEqual((self.apps / "Demo.app/Contents/Resources/Embedded.dmg").read_bytes(),
                         b"resource")
        self.assertFalse(list(self.apps.glob("*.dmg")))

    def test_ambiguous_or_invalid_images_never_reach_decoder(self):
        with patch.object(archive, "_seven", side_effect=AssertionError("invalid image")):
            with zipfile.ZipFile(self.zip, "w") as z:
                z.writestr("A.dmg", b"x")
                z.writestr("Vendor/B.DMG", b"y")
            self.reject(self.zip, "多个", reader=self.zip)
            for name, mode in (("../X.dmg", stat.S_IFREG), ("X.dmg/", stat.S_IFDIR),
                               ("X.dmg", stat.S_IFLNK), ("X.dmg", stat.S_IFIFO),
                               ("X.dmg", stat.S_IFREG | 0o4755)):
                with self.subTest(name=name, mode=mode):
                    self.wrap(name=name, mode=mode)
                    self.reject(self.zip, reader=self.zip)
            with zipfile.ZipFile(self.zip, "w") as z:
                z.writestr(fixtures.unicode_zip_member("示例.bin".encode("gbk"), "示例.dmg".encode()), b"x")
            self.reject(self.zip, "冲突", reader=self.zip)

    def test_no_recursion_or_encrypted_content(self):
        self.wrap()
        data = b"another"
        with patch.object(archive, "_seven", side_effect=[
                listing("Other.dmg", data), io.BytesIO(data)]) as seven:
            self.reject(self.zip, "未找到", reader=self.zip)
            self.assertEqual(seven.call_count, 2)
        with patch.object(archive, "_seven", return_value=listing(
                "Demo.app/file", data, extra="Encrypted = +\n")) as seven:
            self.reject(self.zip, "未加密", reader=self.zip)
            self.assertEqual(seven.call_count, 1)

    def test_zip_and_image_share_limits_before_streaming(self):
        self.wrap(data=b"1234")
        size = self.zip.stat().st_size
        for limit, value in (("MAX_BYTES", size), ("MAX_ENTRIES", 1)):
            with self.subTest(limit=limit), patch.object(archive, limit, value), \
                    patch.object(archive, "_seven", return_value=listing("Demo.app/item", bytes(size))) as seven:
                self.reject(self.zip, "过大", reader=self.zip)
                self.assertEqual(seven.call_count, 1)

    def test_package_review_budget_and_inner_package_identity(self):
        self.wrap()

        def components(extra=b""):
            payload = packages.cpio(packages.record(packages.EXEC, b"app" + extra))
            return packages.package(payload, distribution=(
                b'<installer-gui-script><license file="Terms.txt"/><pkg-ref>#Demo.pkg</pkg-ref>'
                b'</installer-gui-script>'), resources=[("English", "Terms.txt", b"Terms")])

        def read(data, **kwargs):
            with patch.object(archive, "_seven", side_effect=[
                    listing("Volume/Setup.pkg", data), io.BytesIO(data)]):
                return install.install(self.zip, self.root, reader=self.zip, **kwargs)

        pkg = components()
        review = read(pkg)["licenseReview"]
        self.assertEqual(review["package"], "Setup.pkg")
        self.assertEqual(list(self.apps.iterdir()), [])
        with self.assertRaisesRegex(ValueError, "变化"):
            read(components(b"changed"), accepted_license=review["token"])
        for limit, value in (("MAX_BYTES", len(pkg) + 4), ("MAX_ENTRIES", 2)):
            with self.subTest(limit=limit), patch.object(archive, limit, value), \
                    self.assertRaisesRegex(ValueError, "过大"):
                read(pkg, accepted_license=review["token"])
        self.assertEqual(list(self.apps.iterdir()), [])


@unittest.skipUnless(sys.platform == "darwin" and all(shutil.which(tool) for tool in
                     ("clang", "codesign", "hdiutil", "7zz", "pkgbuild")), "Apple tools and 7zz required")
class RealImages(unittest.TestCase):
    def test_signed_apps_on_hfs_apfs_and_apple_package(self):
        # Reuse the existing signed universal fixture and its strict signature
        # and symlink verification without re-running its entire test suite.
        trial = fixtures.SignedAppInstall()
        trial.setUpClass()
        self.addCleanup(trial.doClassCleanups)
        trial.setUp()
        self.addCleanup(trial.doCleanups)
        reader = Path(shutil.which("7zz"))
        for fs in ("HFS+", "APFS"):
            with self.subTest(fs=fs):
                source = trial.tmp / fs
                source.mkdir()
                if fs == "HFS+":
                    for name in (trial.source.name, "Second.app"):
                        shutil.copytree(trial.source, source / name, symlinks=True)
                else:
                    subprocess.run(["pkgbuild", "--component", trial.source, "--install-location",
                                    "/Applications", source / "Setup.pkg"], capture_output=True,
                                   check=True, timeout=45)
                image = trial.tmp / (fs + ".dmg")
                subprocess.run(["hdiutil", "create", "-srcfolder", source,
                                "-fs", fs, "-volname", "Demo Installer", "-format", "UDZO",
                                image], capture_output=True, check=True, timeout=90)
                direct = install.install(image, trial.root, reader=reader, preview=True)
                with zipfile.ZipFile(trial.zip, "w", compression=zipfile.ZIP_DEFLATED) as z:
                    z.writestr("__MACOSX/._Image.dmg", b"metadata")
                    z.writestr("Vendor/._Image.dmg", b"metadata")
                    z.write(image, "./Vendor/下载.DMG")
                    z.writestr("Vendor/Readme.txt", b"documentation")
                wrapped = install.install(trial.zip, trial.root, reader=reader, preview=True)
                self.assertEqual(wrapped, direct)
                selected = None
                if fs == "HFS+":
                    self.assertEqual(len(wrapped["choices"]), 2)
                    selected = next(p for p in wrapped["choices"] if Path(p).name == trial.fixture.name)
                    trial.reject(trial.zip, "选中", reader=reader, selected="../" + selected)
                self.assertFalse(list(trial.apps.iterdir()))
                trial.verify_copy(install.install(trial.zip, trial.root, reader=reader, selected=selected))
                shutil.rmtree(trial.target)
