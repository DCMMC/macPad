"""User-app admission talks to autosignd only on a live device root."""
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "layout/usr/macOS/bin"))
from macws_apps.install import _live_admission_root
sys.path.pop(0)


class UserAppAdmission(unittest.TestCase):
    def test_installer_admits_only_after_publication_on_live_roots(self):
        source = (ROOT / "layout/usr/macOS/bin/macws_apps/install.py").read_text()
        self.assertIn("_admit_published_bundle(root, result[\"path\"])", source)
        self.assertIn("_live_admission_root", source)
        self.assertIn("/private/var/mnt/rootfs", source)
        body = source.split("def install(", 1)[1]
        self.assertLess(body.index("publish("), body.index("_admit_published_bundle"))
        helper = (ROOT / "layout/usr/macOS/bin/macws_user_app_admit.py").read_text()
        self.assertIn("BUNDLE ", helper)
        daemon = (ROOT / "autosignd/main.c").read_text()
        self.assertIn('BUNDLE ', daemon)
        self.assertIn("handle_bundle_request", daemon)
        self.assertIn("CSSLOT_SIGNATURESLOT", daemon)
        self.assertIn("macho_slice_has_cms_signature", daemon)
        self.assertIn("0x10000", daemon)
        adhoc = daemon.split("static int signature_is_adhoc(", 1)[1]
        adhoc = adhoc.split("static int current_hashes_are_trusted(", 1)[0]
        self.assertNotIn("ldid", adhoc)
        self.assertNotIn("Authority=", adhoc)
        pipeline = (ROOT / "misc/device_pipeline.sh").read_text()
        self.assertIn("macws_user_app_admit.py", pipeline)
        launch = (ROOT / "launchdchrootexec/main.m").read_text()
        self.assertIn("/tmp/autosignd.sock", launch)
        self.assertIn("GIGACAGE_ENABLED", launch)

    def test_live_root_accepts_private_var_resolution(self):
        self.assertTrue(_live_admission_root("/"))
        self.assertTrue(_live_admission_root("/var/mnt/rootfs"))
        self.assertTrue(_live_admission_root("/private/var/mnt/rootfs"))
        with tempfile.TemporaryDirectory() as temporary:
            self.assertFalse(_live_admission_root(temporary))

    def test_webkit_proxies_are_in_the_aggregate_build(self):
        makefile = (ROOT / "Makefile").read_text()
        self.assertIn("WebKitChrootProxy", makefile)
        hooks = (ROOT / "libmachook/Metal_hooks.x").read_text()
        self.assertIn("WebContentProxy.xpc", hooks)
        self.assertIn("com.apple.macosbooter.WebKit.WebContent",
                      (ROOT / "libmachook/Compatibility/MacWSDesktopServices.h").read_text())
        self.assertIn("com.apple.macosbooter.Safari.SafeBrowsing.Service",
                      (ROOT / "libmachook/Compatibility/MacWSDesktopServices.h").read_text())
        gui = (ROOT / "layout/usr/macOS/bin/macos_gui.sh").read_text()
        self.assertIn("com.apple.macosbooter.Safari.SafeBrowsing.Service", gui)
        self.assertIn("SafariSafeBrowsing.framework/Versions/A/com.apple.Safari.SafeBrowsing.Service", gui)
        postinst = (ROOT / "layout/usr/macOS/bin/postinst.sh").read_text()
        self.assertIn("SafariSafeBrowsing.framework/Versions/A/com.apple.Safari.SafeBrowsing.Service", postinst)


if __name__ == "__main__":
    unittest.main()
