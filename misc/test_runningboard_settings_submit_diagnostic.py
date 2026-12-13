from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class RunningBoardSettingsSubmitDiagnosticTests(unittest.TestCase):
    def test_submit_diagnostic_is_observational(self):
        source = (ROOT / "MacWSCatalystLaunch" / "Tweak.x").read_text()
        self.assertIn('"com.macwsguide.settings-submit-diagnostic.v1"', source)
        self.assertIn("notify_set_state(token, state)", source)
        self.assertIn("notify_post(MACWS_SETTINGS_SUBMIT_DIAG_NAME)", source)
        self.assertNotIn("macws-runningboard-settings.log", source)
        self.assertNotIn("MacWSSettingsSubmitDiagnostic", source)

    def test_submit_records_exact_abi_and_result_without_bypassing_original(self):
        source = (ROOT / "MacWSCatalystLaunch" / "Tweak.x").read_text()
        hook = source.split("%hook RBLaunchdInterface", 1)[1].split("%end", 1)[0]
        self.assertIn("MacWSSettingsSubmitEventEnter", hook)
        self.assertIn("MacWSSettingsSubmitEventPrepare", hook)
        self.assertIn("MacWSSettingsSubmitEventReturn", hook)
        self.assertIn("OSLaunchdErrorDomain", hook)
        self.assertNotIn('@"OSLaunchdErrorDomain"', hook)
        self.assertIn("NSError *launchError = error ? *error : nil", hook)
        self.assertGreaterEqual(hook.count("%orig("), 3)
        constructor = source.split("%ctor {", 1)[1]
        self.assertIn("method_getTypeEncoding(method)", constructor)
        self.assertIn("MacWSSettingsSubmitEventHookReady", constructor)

    def test_submit_does_not_rewrite_runningboard_identity(self):
        source = (ROOT / "MacWSCatalystLaunch" / "Tweak.x").read_text()
        self.assertNotIn("MacWSRequiresSettingsCarrierLaunchIdentity", source)
        self.assertNotIn("MacWSMainImageHasUUID", source)
        self.assertNotIn(
            'xpc_dictionary_set_string(launchedIdentity, "i", carrierIdentifier)',
            source,
        )


if __name__ == "__main__":
    unittest.main()
