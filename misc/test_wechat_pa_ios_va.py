from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PATCHER = ROOT / "misc/patch_wechat_pa_ios_va.py"


class WeChatPartitionAllocPortTests(unittest.TestCase):
    def test_profiles_lock_exact_binary_geometry_and_do_not_bypass_checks(self):
        source = PATCHER.read_text()
        self.assertIn("4c4c4440-5555-3144-a1fa-0531763c9deb", source)
        self.assertIn("4c4c44da-5555-3144-a1bd-eaed57c34496", source)
        self.assertIn("4c4c44e0-5555-3144-a1ef-34db4930ec1d", source)
        self.assertIn("e70449f249cb316a8569686b7b7ee67ea5155d19c94e20bed322e8a9a21193bc", source)
        self.assertIn("597c01fa2a3917379c62d34fdc48b9ea3e3ef175dbb45496ff5e987c109a8ef6", source)
        self.assertIn("157a471a4af338cc5b08287f5d296e8e841e29ac20696f82f0b6bbac87a54139", source)
        self.assertIn("0x00121A4C: (16 << 30, 8 << 30)", source)
        self.assertIn("0x0636A3BC: (32 << 30, 16 << 30)", source)
        self.assertIn("0x0636A464: (16 << 30, 8 << 30)", source)
        self.assertIn("0x0636A3B8: (0xD2800000, 0xD2C00100)", source)
        self.assertIn("0x000197D4: (32 << 30, 16 << 30)", source)
        self.assertIn("0x00019850: (16 << 30, 8 << 30)", source)
        self.assertIn('"text_vm_bias": 0x100000000', source)
        self.assertIn('"import_index": 0x172', source)
        self.assertIn('"import_index": 0x82', source)
        self.assertIn('"old_entry": 0x0089E042', source)
        self.assertIn('"new_entry": 0x0089E0FE', source)
        self.assertIn('"old_name": b"_mmap\\0"', source)
        self.assertIn('"new_name": b"_mwmp\\0"', source)
        self.assertIn('"entry_offset": 0x030D', source)
        self.assertIn("72b0022012405f6d6d6170009000", source)
        self.assertIn("72b0023e405f6d776d7000900000", source)
        self.assertIn("0x0636CCE8: (0xD3558408, 0xD3558008)", source)
        self.assertIn("0x000182AC: (0xD3558408, 0xD3558008)", source)
        self.assertIn(
            "0x0636DBD0: (OLD_GLUE_BASE_MASK, NEW_GLUE_BASE_MASK)", source
        )
        self.assertIn(
            "0x0637B5E8: (OLD_GLUE_BASE_MASK, NEW_GLUE_BASE_MASK)", source
        )
        self.assertIn("every 0x7ffffffff AND is a non-PA bit operation", source)
        self.assertNotIn("nop", source.lower())
        self.assertNotIn("return true", source.lower())

    def test_chained_import_transform_is_exact_and_fail_closed(self):
        source = PATCHER.read_text()
        self.assertIn("LC_DYLD_CHAINED_FIXUPS = 0x80000034", source)
        self.assertIn("commands != [expected_command]", source)
        self.assertIn("header != expected_header", source)
        self.assertIn("actual_entry != expected_entry", source)
        self.assertIn("actual_entry >> 9 != spec[\"name_offset\"]", source)
        self.assertIn("chained_mmap_import_offsets(data, profile, patched=True)", source)
        self.assertIn("lazy_mmap_import_offset(data, profile, patched=True)", source)

    def test_unknown_input_fails_without_creating_output(self):
        with tempfile.TemporaryDirectory(prefix="macws-wechat-pa-") as tmp:
            source = Path(tmp) / "unknown.bin"
            output = Path(tmp) / "patched.bin"
            source.write_bytes(b"not a supported Mach-O")
            result = subprocess.run(
                [sys.executable, str(PATCHER), str(source), str(output)],
                text=True, capture_output=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(output.exists())
            self.assertIn("unsupported input SHA-256", result.stderr)

    def test_profiles_seal_the_complete_patched_text(self):
        source = PATCHER.read_text()
        self.assertNotIn('"patched_text_sha256": None', source)
        self.assertIn(
            "77310d71194ccd18714c3d64ff0dc0d5195435f2534f24c8752a061cad6413b4",
            source,
        )
        self.assertIn(
            "fd9d5b814b591fe9370ca3bf5fa0a5f2fcdaabeb762061d7c5aaa44a029626b1",
            source,
        )
        self.assertIn(
            "77fc34856549bcfcff08ca4b85b50fe4134881823a297b93b8ef187a5275c0bf",
            source,
        )
        self.assertIn("profile output hash is not sealed", source)


if __name__ == "__main__":
    unittest.main()
