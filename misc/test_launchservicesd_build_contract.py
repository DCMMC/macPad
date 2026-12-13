import pathlib
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]


class LaunchServicesLoaderBuildContractTests(unittest.TestCase):
    def test_loader_avoids_new_sdk_module_map_dependency(self):
        makefile = (ROOT / "launchservicesd" / "Makefile").read_text()
        source = (ROOT / "launchservicesd" / "main.m").read_text()

        self.assertIn("launchservicesd_USE_MODULES = 0", makefile)
        self.assertNotIn("@import Darwin", source)
        self.assertNotIn("@import MachO", source)
        for header in ("<dlfcn.h>", "<mach-o/dyld.h>",
                       "<mach-o/loader.h>"):
            self.assertIn(f"#include {header}", source)

    def test_all_packaged_macos_targets_disable_incompatible_modules(self):
        targets = {
            "launchservicesd": "launchservicesd",
            "macwsinputd": "macwsinputd",
            "macwsdisplayd": "macwsdisplayd",
            "macwsinteropd": "macwsinteropd",
            "macwsworkspacectl": "macwsworkspacectl",
            "macwsneofetch": "macws-neofetch",
        }
        for directory, instance in targets.items():
            with self.subTest(target=directory):
                makefile = (ROOT / directory / "Makefile").read_text()
                self.assertIn("TARGET := macosx:", makefile)
                self.assertIn(f"{instance}_USE_MODULES = 0", makefile)


if __name__ == "__main__":
    unittest.main()
