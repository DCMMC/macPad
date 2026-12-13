import importlib.util
import pathlib
import shutil
import tempfile
import unittest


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
