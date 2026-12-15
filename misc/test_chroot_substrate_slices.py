import os
import pathlib
import subprocess
import tempfile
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
        preflight = build.index('bash "$SCRIPT_DIR/ensure_chroot_substrate.sh"')
        self.assertLess(build.index('FAST: built libmachook not found'), preflight)
        self.assertLess(preflight, build.index('sudo rm -f /var/jb/usr/macOS/lib/libmachook.dylib'))

    def test_check_both_slices_before_any_install(self):
        build = (ROOT / "misc/build_on_ios.sh").read_text()
        start = build.index("check_guest_imports() {")
        check = build[start:build.index("\n}", start) + 2]
        for arch, filename in [("arm64", "libmachook_arm64"), ("arm64e", "libmachook")]:
            self.assertLess(build.index(f'check_guest_imports "$BUILT" {arch}\n'),
                            build.index('bash "$SCRIPT_DIR/ensure_chroot_substrate.sh"'))
            staged = f".theos/_/var/jb/usr/macOS/lib/{filename}.dylib"
            self.assertLess(build.index(f"check_guest_imports {staged} {arch}"),
                            build.index("==> Verified package candidate"))
            # Exercise nm failure, missing slice, and both common nm formats.
            for output, expected in [
                ("return 1", 1), ("return 0", 1),
                ("echo ___isPlatformVersionAtLeast", 1),
                ("echo '    U ___isPlatformVersionAtLeast'", 1),
                ("echo _objc_msgSend", 0),
            ]:
                nm = 'nm() { [[ "$*" == "-arch ' + arch + ' -u dylib" ]] || return 2; ' + output + '; }'
                result = subprocess.run(["bash", "-c", check + "\n" + nm +
                                         "\ncheck_guest_imports dylib " + arch], capture_output=True)
                self.assertEqual(result.returncode, expected, result.stderr)


class FastLoaderPreflightTests(unittest.TestCase):
    """Exercise the real transaction in a temporary tree, without privileges."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = pathlib.Path(temporary.name)
        self.root = self.base / "rootfs"
        self.lib = self.root / "usr/local/lib"
        self.lib.mkdir(parents=True)
        self.dest = self.lib / ".jbroot/Library/Frameworks/CydiaSubstrate.framework"
        self.source = self.root / "System/Library/Frameworks/CydiaSubstrate.framework/CydiaSubstrate"
        self.source.parent.mkdir(parents=True)
        self.source.write_text("fat")
        script = (ROOT / "misc/ensure_chroot_substrate.sh").read_text()
        self.assertIn("root=/var/mnt/rootfs", script)
        self.helper = self.base / "helper.sh"
        self.helper.write_text(script.replace("root=/var/mnt/rootfs", f'root="{self.root}"'))
        for name, body in {
            "sudo": 'exec "$@"',
            "otool": 'echo "platform 1"',
            "lipo": 'if [ "$1" = -archs ]; then cat "$2"; else echo "$3" > "$5"; fi',
            "python3": 'if [ "$3" = -c ]; then exec "$REAL_PYTHON" "$@"; fi\n'
                       'test "$(cat "$4")" != "$BAD_ARCH"',
        }.items():
            command = self.base / name
            command.write_text("#!/bin/bash\n" + body + "\n")
            command.chmod(0o755)

    def run_helper(self, *, fail=False, bad_arch=""):
        import sys
        env = dict(os.environ, PATH=f"{self.base}:{os.environ['PATH']}",
                   REAL_PYTHON=sys.executable, BAD_ARCH=bad_arch)
        run = subprocess.run(["bash", self.helper], env=env, capture_output=True, text=True)
        self.assertEqual(bool(run.returncode), fail, run.stderr)

    def test_missing_slices_are_restored_once(self):
        self.run_helper()
        files = sorted(self.dest.iterdir())
        self.assertEqual([f.read_text().strip() for f in files], ["arm64e", "arm64"])
        ids = [f.stat().st_ino for f in files]
        self.source.unlink()
        self.run_helper()
        self.assertEqual(ids, [f.stat().st_ino for f in files])

    def test_second_failure_publishes_neither_slice(self):
        self.run_helper(fail=True, bad_arch="arm64")
        self.assertFalse(self.dest.exists())

    def test_rejects_linked_framework_ancestors_and_leaf(self):
        outside = self.base / "outside"
        outside.mkdir()
        link = self.lib / ".jbroot"
        link.symlink_to(outside)
        self.run_helper(fail=True)
        self.assertEqual(list(outside.iterdir()), [])
        link.unlink()
        self.source.parent.rename(outside / "framework")
        self.source.parent.symlink_to(outside / "framework")
        self.run_helper(fail=True)
        self.assertFalse(self.dest.exists())
        self.source.parent.unlink()
        (outside / "framework").rename(self.source.parent)
        self.dest.mkdir(parents=True)
        (self.dest / "CydiaSubstrate").symlink_to(outside / "missing")
        self.run_helper(fail=True)
        self.assertFalse((outside / "missing").exists())


if __name__ == "__main__":
    unittest.main()
