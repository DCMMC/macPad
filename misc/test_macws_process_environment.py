"""Native checks for the constructor markers and both desktop service routes."""

from pathlib import Path
import subprocess
import tempfile
import unittest

HOOKS = Path(__file__).resolve().parents[1] / 'libmachook'


class ProcessEnvironment(unittest.TestCase):
    def test_constructor_gates_stay_at_their_original_stages(self):
        for file in ('AppInputBridge.m', 'QuartzCore_hooks.x',
                     'mac_hooks.m', 'Metal_hooks.x'):
            with self.subTest(file=file):
                source = (HOOKS / file).read_text()
                utility = source.index('if (MacWSIsUtilityProcess()) return;')
                shell = source.index('if (MacWSIsResolvingShellEnvironment())')
                self.assertLess(utility, shell)
                if file == 'Metal_hooks.x':
                    self.assertIn('macws_record_xpc_service_context_if_requested();',
                                  source[utility:shell])
                if file == 'mac_hooks.m':
                    self.assertIn('VSCODE-SHELL-ENV minimal compatibility mode',
                                  source[shell:shell + 250])

    def test_exact_markers_and_service_names(self):
        with tempfile.TemporaryDirectory() as directory:
            route = Path(directory) / 'second_route.c'
            route.write_text('''
#include "MacWSDesktopServices.h"
const char *second_route(const char *name) {
    return MacWSSettingsExtensionEndpoint(name, "System Settings");
}
''')
            binary = Path(directory) / 'test'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                            '-D_POSIX_C_SOURCE=200809L', '-I', str(HOOKS / 'Compatibility'),
                            str(route), '-x', 'c', '-', '-o', str(binary)],
                           input=PROBE, text=True, check=True)
            subprocess.run([str(binary)], check=True)


PROBE = r'''
#include "MacWSDesktopServices.h"
#include <assert.h>

const char *second_route(const char *);

static void marker(const char *key, bool (*enabled)(void)) {
    assert(unsetenv(key) == 0 && !enabled());
    assert(setenv(key, "1", 1) == 0 && enabled());
    const char *invalid[] = {"", "true", "01", "1 ", "0"};
    for (size_t i = 0; i < sizeof(invalid) / sizeof(*invalid); ++i)
        assert(setenv(key, invalid[i], 1) == 0 && !enabled());
    assert(unsetenv(key) == 0);
}

#define CARRIER "com.macwsguide.settings-extension-carrier."
#define HOST "System Settings"
#define PANE "com.apple.A-b.42.extensionkit.internal"
#define VIEW "com.apple.B.viewbridge"

int main(void) {
    marker("MACWS_UTILITY_PROCESS", MacWSIsUtilityProcess);
    marker("VSCODE_RESOLVING_ENVIRONMENT", MacWSIsResolvingShellEnvironment);
    marker("MACWS_APP_EXTENSION", MacWSIsHostedAppExtension);

    const char *pane = PANE;
    assert(MacWSSettingsExtensionEndpoint(pane, NULL) == pane);
    assert(MacWSSettingsExtensionEndpoint(pane, HOST " Helper") == pane);
    const char *first = MacWSSettingsExtensionEndpoint(pane, HOST);
    assert(!strcmp(second_route(VIEW), CARRIER VIEW));
    assert(!strcmp(first, CARRIER PANE));  // nested XPC lookup kept caller storage
    assert(setenv("MACWS_APP_EXTENSION", "1", 1) == 0);
    assert(!strcmp(MacWSSettingsExtensionEndpoint(VIEW, NULL), CARRIER VIEW));

    const char *invalid[] = {NULL, "", "com.apple..viewbridge", "org.foo.viewbridge",
                             "com.apple.a/b.viewbridge", "com.apple._.viewbridge",
                             "com.apple.A.ViewBridge", PANE ".extra"};
    for (size_t i = 0; i < sizeof(invalid) / sizeof(*invalid); ++i)
        assert(MacWSSettingsExtensionEndpoint(invalid[i], HOST) == invalid[i]);

    char long_name[512] = "com.apple.";
    size_t fit = sizeof(long_name) - sizeof(CARRIER);
    memset(long_name + strlen(long_name), 'x', fit - strlen(long_name));
    char *suffix = long_name + fit - strlen(".viewbridge");
    strcpy(suffix, ".viewbridge");
    assert(strlen(MacWSSettingsExtensionEndpoint(long_name, HOST)) == 511);
    strcpy(suffix, "x.viewbridge");
    assert(MacWSSettingsExtensionEndpoint(long_name, HOST) == long_name);

    assert(!strcmp(MacWSIconService("com.apple.iconservices"),
                   "com.apple.macosbooter.iconservices"));
    assert(!strcmp(MacWSIconService("com.apple.iconservices.store"),
                   "com.apple.macosbooter.iconservices.store"));
    assert(!strcmp(MacWSSystemStatusService("com.apple.systemstatus"),
                   "com.apple.macosbooter.systemstatus"));
    assert(!strcmp(MacWSSystemStatusService("com.apple.systemstatus.publisher"),
                   "com.apple.macosbooter.systemstatus.publisher"));
    assert(!strcmp(MacWSSystemStatusService("com.apple.systemstatus.activityattribution"),
                   "com.apple.macosbooter.systemstatus.activityattribution"));
    const char *other = "com.apple.systemstatus.other";
    assert(MacWSSystemStatusService(other) == other);
    other = "com.apple.iconservices.store.other";
    assert(MacWSIconService(other) == other);
    return 0;
}
'''


if __name__ == '__main__':
    unittest.main()
