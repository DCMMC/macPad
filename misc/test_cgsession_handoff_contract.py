from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "libmachook" / "Metal_hooks.x").read_text()


class CGSessionHandoffContractTests(unittest.TestCase):
    def test_exact_skylight_identity_and_entries_fail_closed(self):
        start = SOURCE.index(
            "static const struct mach_header *macws_cgsession_skylight_image")
        end = SOURCE.index(
            "// Focused Launchpad source-import diagnostic", start)
        block = SOURCE[start:end]
        self.assertIn("0x96, 0x67, 0x6a, 0x53", block)
        self.assertIn("header + 0xa0074", block)
        self.assertIn("entry[0] != 0x1408f6bb", block)
        self.assertIn("header + 0x13b660", block)
        self.assertIn("publicEntry[0] != 0xd503237f", block)
        self.assertIn("memcmp(code + 0xec / 4, callbackWindow", block)

    def test_both_consumers_use_exact_resolved_originals(self):
        start = SOURCE.index("static CFDictionaryRef macws_cgsession_private_compat")
        end = SOURCE.index(
            "static const struct mach_header *macws_cgsession_skylight_image", start)
        block = SOURCE[start:end]
        self.assertIn("macws_cgsession_private_orig()", block)
        self.assertIn("macws_cgsession_public_orig()", block)
        self.assertIn("DYLD_INTERPOSE(macws_cgsession_private_compat", block)
        self.assertIn("DYLD_INTERPOSE(macws_cgsession_public_compat", block)
        self.assertNotIn("MSHookFunction", block)

    def test_uninitialized_provider_table_retries_without_disabling_original(self):
        start = SOURCE.index(
            "static void macws_repair_cgsession_provider_table_if_needed(void) {")
        end = SOURCE.index(
            "static void macws_install_cgsession_login_handoff_compatibility", start)
        block = SOURCE[start:end]
        assignment = block.index("macws_cgsession_private_orig = signedProvider")
        nil_table = block.index("if (!table) {")
        self.assertLess(assignment, nil_table)
        self.assertIn("pending=nil-table", block)
        self.assertNotIn("dispatch_once(&once", block)
        self.assertIn("macws_cgsession_callback_validated", block)


if __name__ == "__main__":
    unittest.main()
