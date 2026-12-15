import importlib.util
import hashlib
import os
import pathlib
import shutil
import struct
import tempfile
import unittest
from unittest.mock import patch


ROOT = pathlib.Path(__file__).resolve().parents[1]
VERIFIER_PATH = (
    ROOT / "layout/usr/macOS/bin/macws_verify_code_signature.py"
)
SIGN_INSTALLED = ROOT / "layout/usr/macOS/bin/sign_installed.sh"

SPEC = importlib.util.spec_from_file_location("macws_signature", VERIFIER_PATH)
assert SPEC and SPEC.loader
VERIFIER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(VERIFIER)


class CodeSignatureVerifierTests(unittest.TestCase):
    @staticmethod
    def sample(shift=12, kind=2):
        """Non-runnable parser fixture with a partial final page."""
        algorithm, width = {1: (hashlib.sha1, 20), 2: (hashlib.sha256, 32),
                            3: (hashlib.sha256, 20), 4: (hashlib.sha384, 48)}[kind]
        length = (1 << 20) + 123
        page = 1 << shift if shift else length
        slots = (length + page - 1) // page
        directory = struct.pack(">9I4B", 0xfade0c02, 48 + slots * width, 0x20001,
                                0, 48, 44, 0, slots, length, width, kind, 0, shift) + bytes(8)
        size = 20 + len(directory) + slots * width
        image = struct.pack("<8I4I", 0xfeedfacf, 0x0100000c, 0, 2, 1, 16, 0, 0,
                            0x1d, 16, length, size).ljust(length, b"\0")
        slots = b"".join(algorithm(image[i:i + page]).digest()[:width]
                         for i in range(0, length, page))
        return image + struct.pack(">5I", 0xfade0cc0, size, 1, 0, 20) + directory + slots

    def test_reader_bounds_all_hash_types_partial_pages_and_large_slots(self):
        with tempfile.TemporaryFile() as stream:
            for shift in (0, 12, 20):
                for kind in (1, 2, 3, 4):
                    with self.subTest(shift=shift, kind=kind):
                        data = self.sample(shift, kind)
                        stream.seek(0)
                        stream.write(data)
                        stream.truncate()
                        stream.flush()
                        with patch.object(stream, "read", wraps=stream.read) as reader:
                            self.assertIs(VERIFIER.verify_stream(stream, os.fstat(stream.fileno())), True)
                            self.assertTrue(all(0 < c.args[0] <= 256 << 10
                                                for c in reader.call_args_list))
                        stream.seek(1 << 20)
                        stream.write(b"x")
                        stream.flush()
                        self.assertIs(VERIFIER.verify_stream(stream, os.fstat(stream.fileno())), False)

    def test_unknown_input_changed_descriptor_and_cancellation(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "image"
            data = self.sample()
            for incomplete in (data[:5], data[:-1], bytes(32)):
                path.write_bytes(incomplete)
                with path.open("rb") as stream:
                    self.assertIsNone(VERIFIER.verify_stream(stream, path.stat()))
                self.assertFalse(VERIFIER.verify_file(path))
            path.write_bytes(data)
            before = path.stat()
            with path.open("ab") as out:
                out.write(b"x")
            with path.open("rb") as stream:
                self.assertIsNone(VERIFIER.verify_stream(stream, before))
            with patch.object(VERIFIER, "verify_stream", side_effect=InterruptedError):
                with self.assertRaises(InterruptedError):
                    VERIFIER.verify_file(path)

    def test_universal_rejects_a_damaged_second_slice(self):
        data = self.sample()
        header = struct.pack(">II", 0xcafebabe, 2)
        for index in range(2):
            header += struct.pack(">5I", 0x0100000c, index, 48 + index * len(data), len(data), 0)
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "universal"
            path.write_bytes(header + data + data)
            self.assertTrue(VERIFIER.verify_file(path))
            with path.open("r+b") as stream:
                stream.seek(48 + len(data) + 12345)
                stream.write(b"x")
            self.assertFalse(VERIFIER.verify_file(path))

    def test_real_signed_thin_image_and_code_mutation(self):
        fixture = pathlib.Path("/tmp/wechat-appex-arm64-100121.bin")
        if not fixture.exists():
            self.skipTest("runtime WeChat fixture is not present")
        self.assertTrue(VERIFIER.verify_file(fixture))
        with tempfile.TemporaryDirectory() as directory:
            changed = pathlib.Path(directory) / "changed"
            shutil.copyfile(fixture, changed)
            with changed.open("r+b") as stream:
                stream.seek(0x10000)
                original = stream.read(1)
                self.assertEqual(len(original), 1)
                stream.seek(0x10000)
                stream.write(bytes([original[0] ^ 1]))
            self.assertFalse(VERIFIER.verify_file(changed))

    def test_signing_fast_path_requires_code_page_validation(self):
        script = SIGN_INSTALLED.read_text()
        function = script[
            script.index("current_file_is_trusted()"):
            script.index("executable_has_compat_profile()")
        ]
        self.assertIn("macws_verify_code_signature.py", script)
        self.assertIn('"$PYTHON" "$SIGNATURE_VERIFIER" "$f"', function)
        self.assertLess(
            function.index('"$SIGNATURE_VERIFIER"'),
            function.index('"$LDID" -arch'),
        )


if __name__ == "__main__":
    unittest.main()
