"""App-only PKG extraction, including local Apple tool output when available."""
from __future__ import annotations

import bz2
import gzip
import hashlib
import lzma
from pathlib import Path
import plistlib
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "layout/usr/macOS/bin"))
from macws_apps import pkg
sys.path.pop(0)

EXEC = "./Demo.app/Contents/MacOS/demo"
INFO = b'<pkg-info install-location="/Applications" identifier="dev.demo"><payload/></pkg-info>'
REG = stat.S_IFREG | 0o755
DIR = stat.S_IFDIR | 0o755
LINK = stat.S_IFLNK | 0o777


def record(name, data=b"", mode=REG, nlink=1, newc=False):
    path = name.encode() + b"\0"
    if newc:
        fields = (1, mode, 0, 0, nlink, 0, len(data), 0, 0, 0, 0, len(path), 0)
        header = b"070701" + b"".join(b"%08x" % field for field in fields) + path
        return header + b"\0" * (-len(header) % 4) + data + b"\0" * (-len(data) % 4)
    fields = (0, 1, mode, 0, 0, nlink, 0)
    return (b"070707" + b"".join(b"%06o" % field for field in fields) +
            b"%011o%06o%011o" % (0, len(path), len(data)) + path + data)


def cpio(*records, newc=False):
    return b"".join(records) + record("TRAILER!!!", mode=0, newc=newc) + bytes(11)


def xar(toc, data):
    compressed = zlib.compress(toc)
    return (struct.pack(">4sHHQQI", b"xar!", 28, 1, len(compressed), len(toc), 1)
            + compressed + hashlib.sha1(compressed).digest() + data)


def package(payload, info=INFO, extra=None, distribution=None):
    toc = ET.Element("xar")
    root = parent = ET.SubElement(toc, "toc")
    checksum = ET.SubElement(root, "checksum", style="sha1")
    ET.SubElement(checksum, "offset").text = "0"
    ET.SubElement(checksum, "size").text = "20"
    entries = {"Payload": payload, "PackageInfo": info, **(extra or {})}
    if distribution:
        folder = ET.SubElement(root, "file")
        ET.SubElement(folder, "name").text = "Demo.pkg"
        ET.SubElement(folder, "type").text = "directory"
        parent = folder
        entries["Distribution"] = distribution
    chunks = bytearray()
    for name, data in entries.items():
        item = ET.SubElement(root if name == "Distribution" else parent, "file")
        ET.SubElement(item, "name").text = name
        ET.SubElement(item, "type").text = "file"
        body = ET.SubElement(item, "data")
        plain = name == "Payload"
        packed = data if plain else zlib.compress(data)
        style = "application/octet-stream" if plain else "application/x-gzip"
        ET.SubElement(body, "encoding", style=style)
        for key, value in (("offset", 20 + len(chunks)), ("length", len(packed)), ("size", len(data))):
            ET.SubElement(body, key).text = str(value)
        ET.SubElement(body, "archived-checksum", style="sha256").text = hashlib.sha256(packed).hexdigest()
        ET.SubElement(body, "extracted-checksum", style="sha1").text = hashlib.sha1(data).hexdigest()
        chunks.extend(packed)
    return xar(ET.tostring(toc), bytes(chunks))


class AppPackageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.pkg = self.tmp / "Sample.pkg"
        self.payload = cpio(record(EXEC, b"example"))

    def extract(self, data, guest=None):
        self.pkg.write_bytes(data)
        dest = Path(tempfile.mkdtemp(dir=self.tmp))
        pkg.extract_pkg(self.pkg, dest, guest_version=guest)
        return dest / "Applications/Demo.app"

    def reject(self, data, guest=None):
        with self.assertRaisesRegex(ValueError, "[\u4e00-\u9fff]"):
            self.extract(data, guest)

    def test_component_streaming_modes_and_framework_links(self):
        content = b"example" * 40000
        frames = cpio(record(".", mode=DIR, nlink=3),
                      record("./Demo.app", mode=DIR, nlink=4),
                      record("./Demo.app/Contents/Current", b"MacOS/demo", LINK),
                      record(EXEC, content))
        for encode in (gzip.compress, bz2.compress, lzma.compress, bytes):
            with self.subTest(codec=encode):
                app = self.extract(package(encode(frames)))
                executable = app / "Contents/MacOS/demo"
                self.assertTrue(executable.stat().st_mode & stat.S_IXUSR)
                self.assertEqual(executable.read_bytes(), content)
                self.assertTrue((app / "Contents/Current").is_symlink())
                self.assertEqual((app / "Contents/Current").resolve(), executable.resolve())

    def test_newc_padding_and_root_location(self):
        data = cpio(record("./Applications/Demo.app/Contents/file", b"abc", newc=True),
                    record("./Applications/Demo.app/Contents/name", b"abcdef", newc=True), newc=True)
        app = self.extract(package(data, INFO.replace(b"/Applications", b"/")))
        self.assertEqual((app / "Contents/file").read_bytes(), b"abc")
        self.assertEqual((app / "Contents/name").read_bytes(), b"abcdef")

    def test_distribution_and_mixed_pbzx_blocks(self):
        text = b"abc" * 60000
        frames = cpio(record(EXEC, text))
        small, large = frames[:100], frames[100:]
        compressed = lzma.compress(large)
        pbzx = (b"pbzx" + struct.pack(">QQQ", 1 << 24, len(small), len(small)) + small +
                struct.pack(">QQ", len(large), len(compressed)) + compressed)
        dist = b"<installer-gui-script><pkg-ref>#Demo.pkg</pkg-ref></installer-gui-script>"
        app = self.extract(package(pbzx, distribution=dist))
        self.assertEqual((app / "Contents/MacOS/demo").read_bytes(), text)
        self.reject(package(pbzx[:-1]))
        self.reject(package(pbzx[:12] + struct.pack(">QQ", 1 << 30, 4) + b"test"))

    def test_declarative_os_ranges_and_component_minimum(self):
        dist = (b'<installer-gui-script><pkg-ref>#Demo.pkg</pkg-ref>'
                b'<volume-check><allowed-os-versions><os-version min="13" before="14"/>'
                b'<os-version min="15.3"/></allowed-os-versions></volume-check>'
                b'</installer-gui-script>')
        gated = package(self.payload, distribution=dist)
        for guest in ("12.6", "14", "14.9", "15.2", None):
            self.reject(gated, guest)
        for guest in ("13", "13.4", "15.3"):
            self.assertTrue(self.extract(gated, guest).exists())
        scripted = dist.replace(b'<volume-check>', b'<volume-check script="test()">')
        self.reject(package(self.payload, distribution=scripted), "13.4")
        info = INFO.replace(b"<pkg-info ", b'<pkg-info minimumSystemVersion="13.4" ')
        data = package(self.payload, info)
        self.reject(data, "13.3.9")
        self.reject(data)
        self.assertTrue(self.extract(data, "13.4.0").exists())

    def test_reject_scripts_and_remote_or_conditional_installers(self):
        self.reject(package(self.payload, extra={"Scripts": b"ignored"}))
        self.reject(package(self.payload, INFO.replace(b"<payload/>", b"<scripts><postinstall/></scripts>")))
        for choice in (b"<script>var a;</script>", b'<choice selected="false"/>',
                       b"<pkg-ref>https://example.invalid/a.pkg</pkg-ref>",
                       b'<choice customLocation="/Library"/>',
                       b'<pkg-ref active="false">#Demo.pkg</pkg-ref>',
                       b'<options require-scripts="true"/>'):
            dist = (b"<installer-gui-script><pkg-ref>#Demo.pkg</pkg-ref>" + choice +
                    b"</installer-gui-script>")
            self.reject(package(self.payload, distribution=dist))

    def test_reject_non_app_paths_and_dangerous_links(self):
        self.reject(package(self.payload, INFO.replace(b"/Applications", b"/Library")))
        for item in (record("../outside"), record("/Applications/Demo.app/Contents/bad"),
                     record("Demo.app/../../../outside"), record("Demo.app/Contents/a\\b"),
                     record("./Demo.app/Contents/link", b"../../../outside", LINK),
                     record("./Demo.app/Contents/link", b"/tmp", LINK),
                     record(EXEC, b"hardlink", nlink=2), record(EXEC, b"suid", REG | 0o4000),
                     record(EXEC, b"pipe", stat.S_IFIFO | 0o600), record("readme.txt"),
                     record("._Demo.app", b"not AppleDouble"), record("./Demo.app", b"fake")):
            with self.subTest(item=item[:130]):
                self.reject(package(cpio(record("./Demo.app/control", b"first"), item)))
        self.assertFalse((self.tmp / "outside").exists())

    def test_reject_malformed_bounds_checksum_and_trailing_payload(self):
        self.reject(b"not a package")
        self.reject(package(self.payload)[:-1])
        self.reject(package(cpio(record(".", mode=DIR))))
        self.reject(package(self.payload + self.payload))
        self.reject(package(gzip.compress(self.payload)[:-2]))
        self.reject(package(self.payload[:-40]))
        self.reject(package(b"BZhbad"))
        self.reject(package(record(EXEC, b"abc") + bytes(200)))
        corrupt = bytearray(package(self.payload))
        corrupt[corrupt.index(b"example")] ^= 1
        self.reject(corrupt)
        corrupt = bytearray(package(self.payload))
        corrupt[28 + struct.unpack_from(">Q", corrupt, 8)[0]] ^= 1
        self.reject(corrupt)
        with patch.object(pkg, "MAX_ENTRIES", 1):
            self.reject(package(cpio(record(EXEC), record("./Demo.app/second"))))
        with patch.object(pkg, "MAX_BYTES", 1024):
            self.reject(package(gzip.compress(cpio(record(EXEC, bytes(2000))))))

    def test_reject_dtd_and_excessive_depth_or_truncated_xml(self):
        self.reject(package(self.payload, b"<!DOCTYPE pkg-info>" + INFO))
        self.reject(package(self.payload, b"<pkg-info>"))
        self.reject(xar(b"<xar><toc>" + b"<d>" * 60 + b"</d>" * 60 + b"</toc></xar>", b""))
        self.reject(xar(b"<!DOCTYPE xar><xar><toc/></xar>", b""))

    @unittest.skipUnless(shutil.which("pkgbuild") and shutil.which("productbuild"),
                         "Apple package tools unavailable")
    def test_real_apple_component_and_distribution(self):
        root = self.tmp / "source"
        app = root / "Demo.app"
        (app / "Contents/MacOS").mkdir(parents=True)
        exe = app / "Contents/MacOS/demo"
        exe.write_bytes(b"local fixture" * 100)
        exe.chmod(0o755)
        (app / "Contents/Current").symlink_to("MacOS/demo")
        (app / "Contents/Info.plist").write_bytes(plistlib.dumps(dict(
            CFBundleExecutable="demo", CFBundleIdentifier="dev.demo",
            CFBundlePackageType="APPL", CFBundleVersion="1.0")))
        component = self.tmp / "Sample Package.pkg"
        dist = self.tmp / "Product.pkg"
        subprocess.run(["pkgbuild", "--root", str(root), "--install-location", "/Applications",
                        "--identifier", "dev.demo", str(component)], check=True, capture_output=True)
        subprocess.run(["productbuild", "--package", str(component), str(dist)],
                       check=True, capture_output=True)
        full_root = self.tmp / "full"
        shutil.copytree(root, full_root / "Applications", symlinks=True)
        rooted = self.tmp / "Rooted.pkg"
        subprocess.run(["pkgbuild", "--root", str(full_root), "--install-location", "/",
                        "--identifier", "dev.demo", str(rooted)], check=True, capture_output=True)
        for path in (component, dist, rooted):
            result = self.extract(path.read_bytes())
            self.assertEqual((result / "Contents/Current").read_bytes(), exe.read_bytes())
            self.assertFalse(list(result.rglob("._*")))

        scripts = self.tmp / "scripts"
        scripts.mkdir()
        script = scripts / "postinstall"
        script.write_text("#!/bin/sh\nexit 0\n")
        script.chmod(0o755)
        with_scripts = self.tmp / "Scripts.pkg"
        subprocess.run(["pkgbuild", "--root", str(root), "--install-location", "/Applications",
                        "--identifier", "dev.demo", "--scripts", str(scripts), str(with_scripts)],
                       check=True, capture_output=True)
        self.reject(with_scripts.read_bytes())


if __name__ == "__main__":
    unittest.main()
