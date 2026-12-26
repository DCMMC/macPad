"""WebKit compiled sandboxes use sandbox_apply, then sandbox-style quarantine."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
HOOKS = (ROOT / "libmachook/mac_hooks.m").read_text()


class WebKitSandboxApplyCompat(unittest.TestCase):
    def test_compiled_sandbox_apply_shares_the_sandbox_init_boundary(self):
        self.assertIn("int sandbox_apply_new(const void *profile)", HOOKS)
        self.assertIn(
            "extern int sandbox_apply(const void *profile) __attribute__((weak_import));",
            HOOKS)
        self.assertIn("DYLD_INTERPOSE(sandbox_apply_new, sandbox_apply);", HOOKS)
        body = HOOKS.split("int sandbox_apply_new(const void *profile)", 1)[1]
        body = body.split("extern int _qtn_proc_init_with_self", 1)[0]
        self.assertIn("return 0;", body)
        self.assertIn("SANDBOX-COMPAT sandbox_apply", body)
        self.assertIn("Could not apply compiled sandbox", body)
        self.assertNotIn("sandbox_apply(profile)", body)
        init = HOOKS.split("int sandbox_init_new(", 1)[1]
        init = init.split("extern int sandbox_apply", 1)[0]
        self.assertIn("return 0;", init)
        self.assertIn(
            "DYLD_INTERPOSE(sandbox_init_new, sandbox_init);", HOOKS)

    def test_webkit_sandbox_quarantine_accepts_only_enopolicy_flags_2(self):
        self.assertIn(
            "extern int _qtn_proc_apply_to_self(void *process) __attribute__((weak_import));",
            HOOKS)
        self.assertIn(
            "extern uint32_t _qtn_proc_get_flags(void *process) __attribute__((weak_import));",
            HOOKS)
        self.assertIn(
            "DYLD_INTERPOSE(macws_qtn_proc_apply_to_self, _qtn_proc_apply_to_self);",
            HOOKS)
        body = HOOKS.split("int macws_qtn_proc_apply_to_self(void *process)", 1)[1]
        body = body.split("static BOOL macws_rebind_safebrowsing_qtn_authenticated_import", 1)[0]
        self.assertIn("result == -2 && savedError == 103 /* ENOPOLICY */ && flags == 2", body)
        self.assertIn("Couldn't enable sandbox style file quarantine", body)
        self.assertIn("flags=0x2 apply=-2 errno=103", body)
        self.assertIn("return 0;", body)
        self.assertNotIn("flags == 0x6", body)
        self.assertIn("return result;", body)

    def test_safebrowsing_init_with_self_translates_only_enopolicy(self):
        self.assertIn(
            "extern int _qtn_proc_init_with_self(void *process) __attribute__((weak_import));",
            HOOKS)
        self.assertIn(
            "DYLD_INTERPOSE(macws_qtn_proc_init_with_self, _qtn_proc_init_with_self);",
            HOOKS)
        body = HOOKS.split("int macws_qtn_proc_init_with_self(void *process)", 1)[1]
        body = body.split("int macws_qtn_proc_apply_to_self(void *process)", 1)[0]
        self.assertIn("result != 0 && originalError == 103 /* ENOPOLICY */", body)
        self.assertIn("errno = 93; /* ENOATTR */", body)
        self.assertIn("return result;", body)
        self.assertNotIn("return 0;", body)
        self.assertIn("0x1000029c4", body)
        self.assertIn("0x5d", body)
        rebind = HOOKS.split(
            "static void macws_install_safebrowsing_quarantine_imports(void)", 1)[1]
        rebind = rebind.split("extern int fileport_makefd", 1)[0]
        self.assertIn("0x18, 0x40, 0x06, 0x20, 0x6c, 0x3a, 0x3a, 0x53", rebind)
        self.assertIn("authGotSize != 0xe8", HOOKS)
        self.assertIn("slotOffset != 0x30 && slotOffset != 0x48", HOOKS)
        self.assertIn("_qtn_proc_init_with_self", rebind)
        self.assertIn("_qtn_proc_apply_to_self", rebind)
        self.assertIn("macws_pac_sign(replacementTarget, modifier, 0)", HOOKS)
        self.assertIn("/libquarantine.dylib", HOOKS)


if __name__ == "__main__":
    unittest.main()
