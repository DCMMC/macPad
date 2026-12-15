"""Replay the on-device reader boundary with small in-memory MTLB records."""
import hashlib
import plistlib
import subprocess
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parent))
from metal2metal_manifest import build_runtime_manifest
from metal2metal_profiles import DEFAULT_PROFILE, get_profile
from metal2metal_reader import verify_air_modules
sys.path.pop(0)

TARGET = get_profile(DEFAULT_PROFILE).target_triple


def tag(key, value):
    return key + struct.pack("<H", len(value)) + value


def fixture(entries, offset_delta=0, bad_digest=False):
    modules = bytearray()
    groups = bytearray()
    reports = []
    for name, data in entries:
        digest = hashlib.sha256(data).digest()
        fields = b"".join([
            tag(b"NAME", name.encode() + b"\0"),
            tag(b"HASH", bytes(32) if bad_digest else digest),
            tag(b"OFFT", struct.pack("<QQQ", 0, 0, len(modules) + offset_delta)),
            tag(b"MDSZ", struct.pack("<Q", len(data))), b"ENDT",
        ])
        groups += struct.pack("<I", len(fields) + 4) + fields
        modules += data
        reports.append(dict(name=name, selected=True, input_sha256=digest.hex(),
                            output_sha256=digest.hex(), function_constants=[{"index": 0}]))
    blob = bytearray(88)
    blob[:4] = b"MTLB"
    struct.pack_into("<QQ", blob, 24, 88, len(groups))
    blob.extend(struct.pack("<I", len(entries)) + groups)
    struct.pack_into("<QQ", blob, 72, len(blob), len(modules))
    blob.extend(modules)
    manifest = build_runtime_manifest(source=b"original", output=bytes(blob),
        source_runtime_path="/System/original", output_runtime_path="/usr/local/share/output",
        profile=DEFAULT_PROFILE, function_reports=reports)
    return bytes(blob), manifest


class ReaderChecks(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.output = Path(folder.name) / "output.metallib"
        self.entries = [("first", b"one"), ("final", b"two")]
        self.blob, self.meta = fixture(self.entries)
        self.output.write_bytes(self.blob)

    def test_guest_paths_are_checked_for_staged_files(self):
        source = self.output.with_name("source.backup")
        source.write_bytes(b"original")
        route = self.output.with_name("manifest.new")
        command = [sys.executable, "-B", Path(__file__).with_name("metal2metal.py"),
                   "verify-runtime-manifest", route, "--source", source, "--output", self.output,
                   "--runtime-source-path", "/System/original",
                   "--runtime-output-path", "/usr/local/share/output"]
        route.write_bytes(plistlib.dumps(self.meta))
        subprocess.run(command, check=True, capture_output=True, timeout=10)
        for label in ("source", "output"):
            meta = dict(self.meta)
            meta[label] = dict(meta[label], runtime_path="/absent/stale")
            route.write_bytes(plistlib.dumps(meta))
            result = subprocess.run(command, capture_output=True, timeout=10, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(label + " runtime path", result.stderr)

    def test_reads_each_module_and_rejects_wrong_dialect_even_at_end(self):
        seen = []
        def read(data):
            seen.append(data)
            return TARGET
        self.assertEqual(verify_air_modules(self.output, self.meta, read), 2)
        self.assertEqual(seen, [b"one", b"two"])

        def reject(data):
            if data == b"two":
                raise ValueError("Unknown attribute kind (71)")
            return TARGET
        with self.assertRaisesRegex(ValueError, r"final: device LLVM rejected AIR: Unknown attribute kind"):
            verify_air_modules(self.output, self.meta, reject)

    def test_rejects_replacement_and_invalid_identity_before_parsing(self):
        for blob, meta in [(self.blob + b"!", self.meta),
                           fixture(self.entries, bad_digest=True),
                           fixture(self.entries, offset_delta=100)]:
            self.output.write_bytes(blob)
            with self.assertRaises(ValueError):
                verify_air_modules(self.output, meta, self.fail)

    def test_rejects_wrong_target_or_incomplete_manifest(self):
        with self.assertRaisesRegex(ValueError, "expected target"):
            verify_air_modules(self.output, self.meta, lambda data: "air64-apple-macosx13.4.0")
        self.meta["translated_functions"]["first"]["output_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "bitcode hash mismatch"):
            verify_air_modules(self.output, self.meta, self.fail)
        del self.meta["translated_functions"]["first"]
        with self.assertRaisesRegex(ValueError, "function sets differ"):
            verify_air_modules(self.output, self.meta, self.fail)


if __name__ == "__main__":
    unittest.main()
