import pathlib
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]
HOSTD_SOURCE = (ROOT / "macwshostd" / "main.m").read_text()
MACHOOK_MAKEFILE = (ROOT / "libmachook" / "Makefile").read_text()
WORKSPACE_SCRIPT = (ROOT / "layout/usr/macOS/bin/macos_gui.sh").read_text()


class GeekbenchProcessClassContractTests(unittest.TestCase):
    def test_exception_is_scoped_to_exact_official_executable(self):
        self.assertIn(
            '"/Applications/Geekbench 6.app/Contents/MacOS/Geekbench 6"',
            HOSTD_SOURCE,
        )
        # Geekbench now enters its exact dedicated launchd job before the
        # generic root-executable launcher selects the AppKit process class.
        # Keep the regression at that real boundary instead of asserting the
        # retired inline exception spelling.
        self.assertIn(
            "if ([rootPath isEqualToString:@(kGeekbenchExecutable)])\n"
            "        return LaunchGeekbench(message);",
            HOSTD_SOURCE,
        )

    def test_default_appkit_launches_keep_application_process_type(self):
        self.assertIn(
            "if (error == 0 && applicationProcessType)", HOSTD_SOURCE
        )
        self.assertIn(
            "MACWS_POSIX_SPAWN_PROC_TYPE_APP_DEFAULT", HOSTD_SOURCE
        )

    def test_no_score_or_timer_hook_is_built(self):
        self.assertNotIn("MacWSGeekbenchProcess.m", MACHOOK_MAKEFILE)
        self.assertNotIn("setScore", HOSTD_SOURCE)
        self.assertNotIn("setResult", HOSTD_SOURCE)


class CS2ProcessClassContractTests(unittest.TestCase):
    def test_control_center_uses_a_foreground_job_in_both_modes(self):
        job = HOSTD_SOURCE.split("static BOOL StartCS2InteractiveJob(", 1)[1]
        job, launch = job.split("static BOOL LaunchCS2(", 1)
        launch = launch.split("static BOOL PrepareSystemApplicationCode(", 1)[0]
        self.assertIn('@"ProcessType": @"Interactive"', job)
        self.assertIn('@"KeepAlive": @NO', job)
        self.assertIn("WaitForJobPID(label, 8.0, &jobPID)", job)
        self.assertIn("RootExecutablePathForPID(jobPID)", job)
        self.assertIn("online ? kCS2OnlineLabel : kCS2OfflineLabel", launch)
        self.assertIn('online ? NULL : "-insecure"', launch)
        self.assertIn("StartCS2InteractiveJob(jobLabel,", launch)
        self.assertNotIn("SpawnMacOSApplication(", launch)

    def test_workspace_teardown_removes_both_jobs(self):
        for mode in ("OFFLINE", "ONLINE"):
            label = f'"$CS2_{mode}_LABEL"'
            self.assertIn(f"launchctl remove {label}", WORKSPACE_SCRIPT)
            self.assertIn(f"launchctl asuser 501 launchctl remove {label}",
                          WORKSPACE_SCRIPT)


if __name__ == "__main__":
    unittest.main()
