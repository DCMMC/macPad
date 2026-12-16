"""Exercise DMG deployment preflight with temporary local files only."""
import hashlib
import io
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from . import macws_archive_reader as reader
else:
    import macws_archive_reader as reader


class ArchiveReaderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project = self.root / "local project"
        self.misc = self.project / "misc"
        self.misc.mkdir(parents=True)
        self.reader = self.root / "custom build"
        self.share = self.reader / "share/7zip"
        self.share.mkdir(parents=True)
        self.version, _ = reader.release()
        self.source = self.share / f"7zip-{self.version}.tar.gz"
        with tarfile.open(self.source, "w:gz") as archive:
            for name in reader.NOTICES:
                data = name.encode()
                (self.share / name).write_bytes(data)
                entry = tarfile.TarInfo(f"7zip-{self.version}/DOC/{name}")
                entry.size = len(data)
                archive.addfile(entry, io.BytesIO(data))
        (self.share / "README.txt").write_text("rebuild instructions")
        self.builder = self.misc / reader.BUILDER.name
        self.builder.write_text(f"version={self.version}\n"
                                f"digest={hashlib.sha256(self.source.read_bytes()).hexdigest()}\n")
        shutil.copy(self.builder, self.share)
        self.binary = self.reader / "bin/macpad-7zz"
        self.binary.parent.mkdir()
        self.binary.write_bytes(struct.pack("<8I6I", 0xfeedfacf, 0x0100000c, 0, 2, 1, 24, 0, 0,
                                            0x32, 24, 2, 16 << 16, 16 << 16, 0))
        builder = patch.object(reader, "BUILDER", self.builder)
        builder.start()
        self.addCleanup(builder.stop)

    def test_require_the_pinned_source_exact_notices_and_an_ios_executable(self):
        original = reader.manifest(self.reader)
        for leaf in reader.files(self.version):
            path = self.reader / leaf
            data = path.read_bytes()
            path.unlink()
            with self.subTest(missing=leaf), self.assertRaises(ValueError):
                reader.manifest(self.reader)
            path.write_bytes(data)
        for path in (self.source, self.share / "License.txt", self.share / self.builder.name):
            data = path.read_bytes()
            path.write_bytes(data + b"changed")
            with self.subTest(changed=path), self.assertRaises(ValueError):
                reader.manifest(self.reader)
            path.write_bytes(data)
        self.assertEqual(reader.manifest(self.reader), original)
        image = bytearray(self.binary.read_bytes())
        struct.pack_into("<I", image, 40, 1)  # macOS, not iPhoneOS
        self.binary.write_bytes(image)
        with self.assertRaisesRegex(ValueError, "iPhoneOS"):
            reader.manifest(self.reader)

    @patch("sys.stderr", new_callable=io.StringIO)
    def test_reader_priority_and_full_package_retention(self, diagnostics):
        probe = self.root / "7z"
        probe.write_text("#!/bin/sh\n[ \"$1\" = i ] || exit 3\n"
                         "printf 'Formats:\\n 0 .... Dmg dmg\\n .... HFS hfs\\nCodecs:\\n .... APFS apfs\\n'\n")
        probe.chmod(0o700)
        self.assertEqual(reader.formats(probe), {"HFS"})
        probe.write_text(probe.read_text().replace("Codecs:", ""))
        self.assertEqual(reader.formats(probe), {"HFS", "APFS"})
        with patch.object(reader, "ROOT", self.reader), patch.object(reader, "FALLBACK", probe):
            with self.assertRaises(ValueError):
                reader.probe(False, True)  # A broken packaged reader shadows a working fallback.
            with patch.object(reader, "formats", return_value={"HFS", "APFS"}), \
                    patch("sys.stdout", new_callable=io.StringIO) as result:
                reader.probe(True, True)
                self.assertEqual(result.getvalue().strip(), str(self.reader))
                self.source.unlink()
                with self.assertRaises(ValueError):
                    reader.probe(True, False)
            self.binary.unlink()
            reader.probe(True, True)
            probe.unlink()
            reader.probe(False, False)
            with self.assertRaises(ValueError):
                reader.probe(False, True)
        self.assertIn("declared formats none", diagnostics.getvalue())

    @unittest.skipUnless(shutil.which("7zz"), "7zz unavailable")
    def test_standalone_7zz_reports_both_supported_filesystems(self):
        self.assertEqual(reader.formats(Path(shutil.which("7zz"))), {"HFS", "APFS"})

    def pipeline(self, *options, **environment):
        # Replace the two network functions and rsync. Only the real staging
        # preflight runs. No SSH, device, download or privileged operation.
        script = Path(__file__).with_name("device_pipeline.sh").read_text()
        shutil.copyfile(Path(reader.__file__), self.misc / "macws_archive_reader.py")
        body = script[script.index("sync_app_reader() {"):script.index("deploy_app_installer() {")]
        program = r'''
set -euo pipefail
COMPONENT=app-tools
REQUIRE_DMG=0
DEVICE=offline
RSYNC_SHELL=unused
SCRIPT_DIR="$PROJECT_DIR/misc"
device_ssh() {
    if [[ "$1" == *" probe "* ]]; then printf '%s\n' "$1" >&2; return 0; fi
    python3 -IB "$SCRIPT_DIR/macws_archive_reader.py" manifest "$APP_READER_PATH"
}
rsync() {
    test "$2" = --files-from=-
    local path
    while IFS= read -r path; do
        mkdir -p "$APP_READER_PATH/$(dirname "$path")"
        cp "$5/$path" "$APP_READER_PATH/$path"
    done
    if [[ -n "${CORRUPT:-}" ]]; then echo drift >> "$APP_READER_PATH/share/7zip/README.txt"; fi
}
'''
        env = dict(PATH=os.environ["PATH"], PROJECT_DIR=str(self.project),
                   REMOTE_PROJECT=str(self.root / "remote"), **environment)
        return subprocess.run(["/bin/bash"], input=program + body + "\n" + "\n".join(options) +
                              "\nsync_app_reader\necho \"reader=$APP_READER_PATH\"\n",
                              env=env, text=True, capture_output=True, timeout=10)

    def test_explicit_and_default_discovery_and_verified_transfer(self):
        (self.reader / "unrelated").write_text("never distribute")
        output = self.root / "remote/.app-reader"
        result = self.pipeline(APP_ARCHIVE_READER=str(self.reader))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((output / "unrelated").exists())
        self.assertEqual(reader.manifest(output), reader.manifest(self.reader))
        result = self.pipeline(APP_ARCHIVE_READER=str(self.reader), CORRUPT="yes")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("differs after transfer", result.stderr)
        default = self.project / "tmp/macws-archive-reader"
        default.parent.mkdir()
        self.reader.rename(default)
        self.assertEqual(self.pipeline().returncode, 0)
        self.assertNotEqual(self.pipeline(APP_ARCHIVE_READER=str(self.reader)).returncode, 0)
        self.assertEqual(reader.manifest(output), reader.manifest(default))

    def test_no_local_build_probes_the_device_without_using_stale_overlay(self):
        result = self.pipeline("COMPONENT=full", "REQUIRE_DMG=1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("probe --required --full", result.stderr)
        self.assertEqual(result.stdout, "reader=\n")
        result = self.pipeline(MACWS_7ZIP_SOURCE=str(self.root / "missing"))
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("probe ", result.stderr)
        result = self.pipeline(APP_ARCHIVE_READER=str(self.reader), MACWS_7ZIP_SOURCE=str(self.source))
        self.assertNotEqual(result.returncode, 0)

    def test_offline_build_requires_explicit_file_and_source_option(self):
        # Stand in for the builder so this test never downloads or compiles.
        self.builder.write_text(self.builder.read_text() + r'''
set -eu
test "$#" = 2
test "$1" = --source
test "$2" = "$MACWS_7ZIP_SOURCE"
mkdir -p "$PROJECT_DIR/tmp"
cp -R "$FIXTURE" "$PROJECT_DIR/tmp/macws-archive-reader"
''')
        shutil.copy(self.builder, self.share)
        result = self.pipeline(MACWS_7ZIP_SOURCE=str(self.source), FIXTURE=str(self.reader))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("reader=" + str(self.root / "remote/.app-reader"), result.stdout)


if __name__ == "__main__":
    unittest.main()
