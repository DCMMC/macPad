import pathlib
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]


class ChrootSubstrateSliceContractTests(unittest.TestCase):
    def test_package_splits_substrate_for_both_macos_subtypes(self):
        postinst = (ROOT / "layout" / "DEBIAN" / "postinst").read_text()
        self.assertIn('CHROOT_SUBSTRATE_ARM64E=', postinst)
        self.assertIn('CHROOT_SUBSTRATE_ARM64=', postinst)
        self.assertIn('-thin arm64e', postinst)
        self.assertIn('-thin arm64', postinst)
        self.assertIn('LC_VERSION_MIN_MACOSX', postinst)
        self.assertIn('CydiaSubstrate.arm64', postinst)
        self.assertIn('trust_installed_macho "$CHROOT_SUBSTRATE_ARM64E"',
                      postinst)
        self.assertIn('trust_installed_macho "$CHROOT_SUBSTRATE_ARM64"',
                      postinst)

    def test_settings_extensions_never_embed_fat_substrate(self):
        runtime = (ROOT / "layout" / "usr" / "macOS" / "bin" /
                   "ensure_settings_extensions_runtime.sh").read_text()
        self.assertIn('substrate_is_thin_arm64e_macos()', runtime)
        self.assertIn('install_thin_arm64e_substrate()', runtime)
        self.assertIn('$LIPO "$SUBSTRATE" -thin arm64e', runtime)
        self.assertIn('local destination="$1" temporary\n', runtime)
        self.assertIn('temporary="${destination}.new-$$"', runtime)
        self.assertNotIn(
            'local destination="$1" temporary="${destination}.new-$$"',
            runtime,
        )
        self.assertIn(
            'carrier_hash=$(selected_cdhash "$carrier_executable")',
            runtime,
        )
        self.assertIn(
            'for hash in "$executable_hash" "$carrier_hash"',
            runtime,
        )

    def test_fast_install_preserves_per_subtype_dependency(self):
        build = (ROOT / "misc" / "build_on_ios.sh").read_text()
        self.assertIn('CydiaSubstrate.arm64', build)
        self.assertIn('[ "$lib" = "$LIB_ARM64" ]', build)


if __name__ == "__main__":
    unittest.main()
