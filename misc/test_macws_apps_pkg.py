"""App-only PKG extraction, including local Apple tool output when available."""
from __future__ import annotations

import base64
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
from macws_apps import install, maintenance, pkg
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


def package(payload, info=INFO, extra=None, distribution=None, resources=None, components=()):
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
    files = [(root if name == "Distribution" else parent, name, data)
             for name, data in entries.items()]
    for name, manifest, content in components:
        folder = ET.SubElement(root, "file")
        ET.SubElement(folder, "name").text = name
        ET.SubElement(folder, "type").text = "directory"
        files.extend(((folder, "PackageInfo", manifest), (folder, "Payload", content)))
    if resources:
        folder = ET.SubElement(root, "file")
        ET.SubElement(folder, "name").text = "Resources"
        ET.SubElement(folder, "type").text = "directory"
        for language, name, data in resources:
            loc = ET.SubElement(folder, "file")
            ET.SubElement(loc, "name").text = language + ".lproj"
            ET.SubElement(loc, "type").text = "directory"
            files.append((loc, name, data))
    chunks = bytearray()
    for parent, name, data in files:
        item = ET.SubElement(parent, "file")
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
                       b'<choice xmlns="urn:other" start_selected="false"/>',
                       b"<pkg-ref>https://example.invalid/a.pkg</pkg-ref>",
                       b'<choice customLocation="/Library"/>',
                       b'<pkg-ref active="false">#Demo.pkg</pkg-ref>',
                       b'<options require-scripts="true"/>'):
            dist = (b"<installer-gui-script><pkg-ref>#Demo.pkg</pkg-ref>" + choice +
                    b"</installer-gui-script>")
            self.reject(package(self.payload, distribution=dist))

    def test_only_unconditional_selected_and_enabled_defaults_are_supported(self):
        def product(attributes, reference=b'<pkg-ref id="dev.demo"/>'):
            dist = (b'<installer-gui-script minSpecVersion="1">'
                    b'<options customize="never" require-scripts="false"/>'
                    b'<choices-outline><line choice="dev.demo"/></choices-outline>'
                    b'<choice id="dev.demo" ' + attributes + b'>' + reference + b'</choice>'
                    b'<pkg-ref id="dev.demo">#Demo.pkg</pkg-ref></installer-gui-script>')
            return package(self.payload, distribution=dist)

        defaults = b'start_selected="true" start_enabled="true"'
        for attributes in (b'start_selected="true"', b'start_enabled="true"',
                           defaults + b' visible="false"'):
            with self.subTest(attributes=attributes):
                app = self.extract(product(attributes))
                self.assertEqual((app / "Contents/MacOS/demo").read_bytes(), b"example")
        for attributes in (b'start_selected="false"', b'start_enabled="false"',
                           b'start_selected="true || check()"', b'start_enabled="1"',
                           defaults + b' selected="false"', defaults + b' enabled="check()"',
                           defaults + b' script="check()"', defaults + b' visible="check()"',
                           defaults + b' xmlns:x="urn:other" x:selected="false"'):
            with self.subTest(attributes=attributes):
                self.reject(product(attributes))
        for reference in (b'<pkg-ref id="dev.demo" active="check()"/>',
                          b'<pkg-ref id="dev.demo" script="check()"/>',
                          b'<pkg-ref id="dev.demo" onConclusionScript="check()"/>',
                          b'<pkg-ref id="dev.demo" xmlns:x="urn:other" x:active="false"/>',
                          b'<script>check()</script>', b'<pkg-ref>https://example.invalid/a.pkg</pkg-ref>'):
            with self.subTest(reference=reference):
                self.reject(product(defaults, reference))

    def test_choice_outline_must_cover_the_declared_choices_once(self):
        dist = (b'<installer-gui-script><choices-outline>'
                b'<line choice="default"><line choice="dev.demo"/></line></choices-outline>'
                b'<choice id="default"/><choice id="dev.demo" start_selected="true">'
                b'<pkg-ref id="dev.demo"/></choice>'
                b'<pkg-ref id="dev.demo">#Demo.pkg</pkg-ref></installer-gui-script>')
        self.assertTrue(self.extract(package(self.payload, distribution=dist)).exists())
        for line in (b'', b'<line choice="unknown"/>', b'<line choice="dev.demo"/>' * 2,
                     b'<line choice="dev.demo" selected="false"/>',
                     b'<line choice="dev.demo" script="check()"/>'):
            changed = dist.replace(b'<line choice="dev.demo"/>', line)
            with self.subTest(line=line):
                self.reject(package(self.payload, distribution=changed))

    def test_explicit_choices_must_reference_exactly_the_embedded_components(self):
        # productbuild can split metadata, selection and location across
        # three records for one id. Choice ids need not equal component ids.
        def product(selected, other=b'<pkg-ref id="dev.other">#Other.pkg</pkg-ref>'):
            dist = (b'<installer-gui-script><pkg-ref id="dev.demo"><bundle-version/></pkg-ref>'
                    b'<choices-outline><line choice="apps"/></choices-outline>'
                    b'<choice id="apps"><pkg-ref id="dev.demo"/>' + selected + b'</choice>'
                    b'<pkg-ref id="dev.demo">#Demo.pkg</pkg-ref>' + other + b'</installer-gui-script>')
            return package(self.payload, distribution=dist, components=[(
                "Other.pkg", INFO.replace(b"dev.demo", b"dev.other"),
                cpio(record("./Other.app/Contents/MacOS/other", b"more")))])

        choice = b'<pkg-ref id="dev.other"/>'
        for data in (product(choice), product(b'<pkg-ref id="dev.other">#Other.pkg</pkg-ref>', b'')):
            app = self.extract(data)
            self.assertEqual((app.parent / "Other.app/Contents/MacOS/other").read_bytes(), b"more")
        for invalid in (product(b''), product(b'<pkg-ref id="missing"/>'),
                        product(choice + b'<pkg-ref id="unresolved"/>'),
                        product(choice, b'<pkg-ref id="dev.demo">#Other.pkg</pkg-ref>'),
                        product(choice, b'<pkg-ref>#Other.pkg</pkg-ref>'),
                        product(choice, b'<wrapper><pkg-ref id="dev.other">#Other.pkg</pkg-ref></wrapper>')):
            self.reject(invalid)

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

    def test_complete_shared_resources_are_independent_and_bundle_local(self):
        other = "./Demo.app/Contents/Resources/Copy"
        for newc in (False, True):
            def copy(name, data=b"shared", mode=REG, links=2):
                return record(name, data, mode, nlink=links, newc=newc)
            first = copy(EXEC)
            app = self.extract(package(cpio(first, copy(other), newc=newc)))
            resource = app / "Contents/Resources/Copy"
            self.assertEqual(resource.stat().st_nlink, 1)
            resource.write_bytes(b"changed")
            self.assertEqual((app / "Contents/MacOS/demo").read_bytes(), b"shared")
            for second in (copy(other, b""), copy(other, b"change"), copy(other, mode=REG & ~1),
                           copy(other, links=3), copy("./Other.app/Contents/Copy")):
                self.reject(package(cpio(first, second, newc=newc)))
            self.reject(package(cpio(first, copy(other), copy(other + "2"), newc=newc)))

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

        # Exercise actual productbuild packaging of the same defaults and a
        # localized license. Its final references use the encoded package name.
        distribution = self.tmp / "Distribution"
        subprocess.run(["productbuild", "--synthesize", "--package", component, distribution],
                       check=True, capture_output=True)
        xml = ET.parse(distribution)
        choice = xml.find("choice[pkg-ref]")
        choice.attrib.update(start_selected="true", start_enabled="true")
        ET.SubElement(xml.getroot(), "license", file="Terms.txt")
        xml.write(distribution, encoding="utf-8")
        terms = self.tmp / "Resources/zh-CN.lproj/Terms.txt"
        terms.parent.mkdir(parents=True)
        terms.write_text("测试条款", encoding="utf-8")
        licensed = self.tmp / "Licensed.pkg"
        subprocess.run(["productbuild", "--distribution", distribution, "--package-path", self.tmp,
                        "--resources", self.tmp / "Resources", licensed], check=True, capture_output=True)
        review = pkg.PackageReview(preview=True)
        dest = Path(tempfile.mkdtemp(dir=self.tmp))
        pkg.extract_pkg(licensed, dest, review=review)
        self.assertEqual(review.pending["language"], "zh-CN")
        self.assertEqual(base64.b64decode(review.pending["data"]), terms.read_bytes())
        self.assertEqual((dest / "Applications/Demo.app/Contents/Current").read_bytes(), exe.read_bytes())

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


class PackageReviewTests(unittest.TestCase):
    """Synthetic distributions only. Never load a font or launch any payload."""
    terms = "测试许可文本".encode()
    license = '<license file="Terms.txt"/>'
    resources = (("zh_CN", "Terms.txt", terms), ("English", "Terms.txt", b"Example terms"))

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.home = self.root / "Users/mobile"
        self.apps = self.home / "Applications"
        self.apps.mkdir(parents=True)
        version = self.root / "System/Library/CoreServices/SystemVersion.plist"
        version.parent.mkdir(parents=True)
        version.write_bytes(plistlib.dumps({"ProductVersion": "13.4"}))
        self.source = self.root / "Example.pkg"

    def build(self, *items, declaration=license, resources=resources, main=b"example", components=()):
        references = "".join(f"<pkg-ref>#{name}</pkg-ref>" for name, *_ in components)
        dist = (f"<installer-gui-script>{declaration}<pkg-ref>#Demo.pkg</pkg-ref>"
                f"{references}</installer-gui-script>")
        plist = plistlib.dumps(dict(CFBundleExecutable="demo", CFBundleIdentifier="dev.demo",
                                    CFBundleShortVersionString="1"))
        payload = cpio(record("./Applications/Demo.app/Contents/Info.plist", plist),
                       record("./Applications/Demo.app/Contents/MacOS/demo", main), *items)
        self.source.write_bytes(package(payload, INFO.replace(b"/Applications", b"/"),
                                        distribution=dist.encode(), resources=resources, components=components))

    def run_import(self, **options):
        # Only the synthetic executable is a placeholder. Exercise real
        # archive parsing, manifest checks, staging and receipt publication.
        metadata = dict(identifier="dev.demo", executable="demo", version="1")
        with patch.object(install.bundle, "inspect", return_value=metadata):
            return install.install(self.source, self.root, **options)

    def unpublished(self):
        self.assertEqual(list(self.apps.iterdir()), [])
        self.assertFalse((self.home / maintenance.STORE).exists())

    def test_review_is_localized_and_cancel_has_no_side_effects(self):
        self.build()
        for language, (code, _, data) in zip(("zh", "en"), self.resources):
            result = self.run_import(language=language)
            self.assertEqual(set(result), {"installed", "licenseReview"})
            self.assertFalse(result["installed"])
            review = result["licenseReview"]
            self.assertEqual((review["language"], review["format"]), (code, "txt"))
            self.assertEqual(base64.b64decode(review["data"]), data)
            preview = self.run_import(preview=True, language=language)
            self.assertEqual(preview["licenseReview"], review)
            self.assertFalse(preview["installed"])
            self.assertEqual(preview["executable"], "demo")
            self.unpublished()

    def test_confirmation_binds_package_language_and_declaration(self):
        self.build()
        token = self.run_import(language="zh")["licenseReview"]["token"]
        for options in (dict(language="en"), dict(preview=True)):
            with self.assertRaises(ValueError):
                self.run_import(accepted_license=token, **options)
        for changes in (dict(main=b"changed"), dict(declaration="")):
            self.build(**changes)
            with self.assertRaisesRegex(ValueError, "变化"):
                self.run_import(language="zh", accepted_license=token)
            self.unpublished()
        self.build(declaration="", resources=())
        result = self.run_import()
        self.assertNotIn("licenseReview", result)
        self.assertTrue(result["installed"])

    def test_license_variant_selection_is_stable_and_confirmation_is_locale_bound(self):
        for code, language in (("zh-CN", "zh"), ("zh-Hans-CN", "zh"), ("zh_Hans_CN", "zh"),
                               ("en-GB", "en"), ("en_GB", "en"), ("Base", "zh")):
            with self.subTest(code=code):
                self.build(resources=((code, "Terms.txt", self.terms),))
                review = self.run_import(preview=True, language=language)["licenseReview"]
                self.assertEqual(review["language"], code)
                self.assertEqual(base64.b64decode(review["data"]), self.terms)
                self.assertEqual(self.run_import(language=language)["licenseReview"], review)
                self.unpublished()

        # Even identical translations cannot share a confirmation token.
        resources = tuple((code, "Terms.txt", self.terms) for code in ("Base", "en-GB", "zh-CN"))
        for order in (resources, resources[::-1]):
            self.build(resources=order)
            zh = self.run_import(language="zh", preview=True)["licenseReview"]
            en = self.run_import(language="en")["licenseReview"]
            self.assertEqual((zh["language"], en["language"]), ("zh-CN", "en-GB"))
            with self.assertRaisesRegex(ValueError, "变化"):
                self.run_import(language="en", accepted_license=zh["token"])
            self.unpublished()
        self.assertTrue(self.run_import(language="zh", accepted_license=zh["token"])["installed"])

    def test_control_center_prefers_existing_terms_before_new_region_fallbacks(self):
        # Control Center requests a language, without a region. Keep existing
        # language defaults even if other localizations occur first in XAR.
        for language, default, regional in (("zh", "zh-Hans", "zh-CN"), ("zh", "zh", "zh-Hans-CN"),
                                             ("en", "English", "en-US"), ("en", "en", "en-GB")):
            with self.subTest(default=default, regional=regional):
                specific = (regional, "Terms.txt", b"Regional terms")
                generic = (default, "Terms.txt", b"Default terms")
                for resources in ((specific, generic), (generic, specific)):
                    self.build(resources=resources)
                    review = self.run_import(language=language, offer_update=True)["licenseReview"]
                    self.assertEqual(review["language"], default)
                    self.assertEqual(base64.b64decode(review["data"]), b"Default terms")
                    self.unpublished()
        self.build(resources=(("en-US", "Terms.txt", b"Terms"),))
        token = self.run_import(language="en", offer_update=True)["licenseReview"]["token"]
        self.build(resources=(("en-GB", "Terms.txt", b"Terms"),))
        with self.assertRaisesRegex(ValueError, "变化"):
            self.run_import(language="en", offer_update=True, accepted_license=token)
        self.unpublished()

    def test_unsupported_or_missing_license_never_skips_review(self):
        for declaration, resources in (
                (self.license, ()), (self.license * 2, self.resources),
                (self.license, (("en-GB-extra", "Terms.txt", b"Misleading prefix"),)),
                (self.license, (("zh-CN", "Terms.txt", b""), ("Base", "Terms.txt", b"Fallback"))),
                ('<license file="../Terms.txt"/>', self.resources),
                ('<license file="Terms.pdf"/>', (("English", "Terms.pdf", b"PDF"),)),
                (self.license, (("English", "Terms.txt", b""),)),
                (self.license, (("English", "Terms.txt", bytes(256 * 1024 + 1)),))):
            self.build(declaration=declaration, resources=resources)
            with self.subTest(declaration=declaration), self.assertRaises(ValueError):
                self.run_import()
            self.unpublished()

    def test_confirmed_package_keeps_flat_fonts_private(self):
        # Minimal sfnt offsets and one table, sufficient for header validation.
        table = struct.pack(">HHHH4sIII", 1, 16, 0, 0, b"name", 0, 28, 8) + bytes(8)
        fonts = {"Demo.otf": b"OTTO" + table, "Latin.ttf": b"\0\1\0\0" + table,
                 "Classic.ttf": b"true" + table}
        self.build(record("./Library", mode=DIR), record("./Library/Fonts", mode=DIR),
                   *(record("./Library/Fonts/" + name, data, stat.S_IFREG | 0o644)
                     for name, data in fonts.items()))
        token = self.run_import(language="zh")["licenseReview"]["token"]
        self.assertEqual(self.run_import(preview=True)["privateFonts"], len(fonts))
        self.unpublished()
        result = self.run_import(language="zh", accepted_license=token)
        self.assertTrue(result["installed"])
        self.assertNotIn("licenseReview", result)
        self.assertEqual(result["privateFonts"], len(fonts))
        folder = self.home / maintenance.STORE / result["receipt"] / "Fonts"
        self.assertEqual({p.name: p.read_bytes() for p in folder.iterdir()}, fonts)
        self.assertFalse((self.root / "Library").exists())
        self.assertFalse((self.home / "Library/Fonts").exists())

    def test_reject_non_font_files_and_non_flat_layouts(self):
        name = "./Library/Fonts/Demo.otf"
        data = b"OTTO" + bytes(48)
        for item in (record(name, b"Other.otf", LINK), record(name, data, nlink=2),
                     record(name, mode=stat.S_IFIFO | 0o644), record(name, b"not a font at all"),
                     record(name, b"OTTO"), record(name, data, mode=REG | stat.S_ISUID),
                     record(name, b"true" + data), record(name[:-3] + "ttf", data),
                     record(name[:-3] + "txt", data), record("./Library/Fonts/sub/Demo.otf", data),
                     record("./Library/Other/Demo.otf", data), record("./System/Library/Fonts/Demo.otf", data)):
            self.build(item, declaration="", resources=())
            with self.subTest(item=item[:130]), self.assertRaises(ValueError):
                self.run_import()
            self.unpublished()

    def test_split_fonts_keep_private_receipt_and_require_review_for_the_whole_product(self):
        def build(first):
            # Exercise both possible component orders and both payload roots.
            self.build(components=[
                ("Before.pkg", INFO.replace(b"/Applications", b"/Library/Fonts"),
                 cpio(record("./One.otf", first))),
                ("Last.pkg", INFO.replace(b"/Applications", b"/"),
                 cpio(record("./Library/Fonts/Two.ttf", b"true" + bytes(16))))])

        build(b"OTTO" + bytes(16))
        stale = self.run_import()["licenseReview"]["token"]
        one = b"OTTO" + bytes(32)
        build(one)
        with self.assertRaisesRegex(ValueError, "变化"):
            self.run_import(accepted_license=stale)
        self.unpublished()
        preview = self.run_import(preview=True)
        self.assertEqual(preview["privateFonts"], 2)
        self.unpublished()
        result = self.run_import(accepted_license=preview["licenseReview"]["token"])
        self.assertTrue(result["installed"])
        folder = self.home / maintenance.STORE / result["receipt"] / "Fonts"
        self.assertEqual({p.name: p.read_bytes() for p in folder.iterdir()},
                         {"One.otf": one, "Two.ttf": b"true" + bytes(16)})
        self.assertFalse((self.root / "Library").exists())
        self.assertFalse((self.home / "Library/Fonts").exists())

    def test_split_components_cannot_add_unrelated_files_or_reset_limits(self):
        font_info = INFO.replace(b"/Applications", b"/Library/Fonts")
        data = b"OTTO" + bytes(16)
        valid = cpio(record("One.otf", data))
        other = cpio(record("Two.otf", data))
        self.source.write_bytes(package(valid, font_info))
        with self.assertRaisesRegex(ValueError, "没有独立"):
            self.run_import()
        self.unpublished()
        first = ("A.pkg", font_info, valid)
        for manifest, payload in (
                (font_info, valid), (font_info, cpio(record("one.otf", data))),
                (font_info, cpio(record(".", mode=DIR))),
                (font_info, cpio(record("Sub/Two.otf", data))),
                (font_info, cpio(record("../Two.otf", data))),
                (font_info, cpio(record("Two.otf", b"One.otf", LINK))),
                (font_info, cpio(record("Two.otf", data), record("README.txt", b"text"))),
                (font_info.replace(b"/Fonts", b"/Fonts/Nested"), other),
                (font_info.replace(b"/Fonts", b"/FontsExtra"), other),
                (font_info.replace(b"/Fonts", b"/Other"), other),
                (font_info.replace(b"<payload/>", b"<scripts/>"), other)):
            with self.subTest(manifest=manifest, payload=payload[:120]):
                self.build(declaration="", resources=(), components=[first, ("B.pkg", manifest, payload)])
                with self.assertRaises(ValueError):
                    self.run_import()
                self.unpublished()
        second = ("B.pkg", font_info, other)
        self.build(declaration="", resources=(), components=[first, second])
        for name, maximum in (("MAX_FONTS", 1), ("MAX_TOTAL_FONT_BYTES", len(data)), ("MAX_ENTRIES", 3)):
            with self.subTest(limit=name), patch.object(pkg, name, maximum), self.assertRaises(ValueError):
                self.run_import()
            self.unpublished()

    @unittest.skipUnless(shutil.which("pkgbuild") and shutil.which("productbuild"),
                         "Apple package tools unavailable")
    def test_apple_productbuild_separate_font_component(self):
        applications = self.root / "app-source"
        contents = applications / "Demo.app/Contents"
        (contents / "MacOS").mkdir(parents=True)
        (contents / "MacOS/demo").write_bytes(b"example")
        (contents / "Info.plist").write_bytes(plistlib.dumps(dict(
            CFBundleExecutable="demo", CFBundleIdentifier="dev.demo", CFBundleVersion="1")))
        fonts = self.root / "font-source"
        fonts.mkdir()
        (fonts / "Demo.otf").write_bytes(b"OTTO" + bytes(16))
        packages = []
        for source, location in ((fonts, "/Library/Fonts"), (applications, "/Applications/Tools")):
            filename = self.root / (source.name + ".pkg")
            subprocess.run(["pkgbuild", "--root", source, "--install-location", location,
                            "--identifier", "dev.demo." + source.name, filename],
                           check=True, capture_output=True)
            packages.extend(["--package", filename])
        subprocess.run(["productbuild", *packages, self.source], check=True, capture_output=True)
        result = self.run_import(preview=True)
        self.assertEqual(result["privateFonts"], 1)
        self.assertEqual(result["path"], "/Users/mobile/Applications/Demo.app")
        self.unpublished()


if __name__ == "__main__":
    unittest.main()
