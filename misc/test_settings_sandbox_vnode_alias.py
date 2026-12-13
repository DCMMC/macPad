from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "layout/usr/macOS/bin/ensure_settings_extensions_runtime.sh"


class SettingsSandboxVnodeAliasTests(unittest.TestCase):
    def test_exact_system_alias_is_created_before_fast_verification(self):
        source = SCRIPT.read_text()
        alias_call = source.index("ensure_sandbox_system_vnode_alias || exit 1")
        verifier = source.index("# Single-process complete verifier")
        self.assertLess(alias_call, verifier)
        self.assertIn(
            'SANDBOX_VNODE_ROOT="$ROOTFS/private/var/mnt/rootfs"', source
        )
        self.assertIn(
            'SANDBOX_SYSTEM_ALIAS="$SANDBOX_VNODE_ROOT/System"', source
        )
        self.assertIn('ln -s /System "$temporary"', source)

    def test_existing_namespace_path_is_fail_closed(self):
        source = SCRIPT.read_text()
        function = source.split(
            "ensure_sandbox_system_vnode_alias() {", 1
        )[1].split("\n}\n", 1)[0]
        self.assertIn('[ -L "$SANDBOX_SYSTEM_ALIAS" ]', function)
        self.assertIn('readlink "$SANDBOX_SYSTEM_ALIAS"', function)
        self.assertIn('= /System', function)
        self.assertIn('[ -e "$SANDBOX_SYSTEM_ALIAS" ]', function)
        self.assertIn("Refusing to replace Settings vnode path", function)
        self.assertNotIn("rm -rf", function)


if __name__ == "__main__":
    unittest.main()
