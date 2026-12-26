#!/usr/bin/env python3
"""Exercise the live routing functions and the isolated mobile login agent."""

from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
GUI = (ROOT / "layout/usr/macOS/bin/macos_gui.sh").read_text()
HOOKS = (ROOT / "libmachook/mac_hooks.m").read_text()
METAL_HOOKS = (ROOT / "libmachook/Metal_hooks.x").read_text()


class MobileCFPreferencesAgentTests(unittest.TestCase):
    def test_root_and_mobile_agents_publish_distinct_endpoints(self):
        self.assertIn(
            "com.apple.macosbooter.cfprefsd.agent</key><true/>", GUI
        )
        self.assertIn(
            "com.apple.macosbooter.cfprefsd.agent.501</key><true/>", GUI
        )
        self.assertIn(
            '<string>${CHROOTEXEC}</string><string>501</string><string>501</string>',
            GUI,
        )

    def test_mobile_identity_is_exactly_scoped(self):
        header = "Compatibility/MacWSLoginIdentity.h"
        identity = (ROOT / "libmachook" / header).read_text()
        self.assertIn(f'#include "{header}"', HOOKS)
        self.assertIn("geteuid() == 501", identity)
        self.assertIn("getuid() == 501", identity)
        self.assertIn('MacWSProcessMarkerIsOne(getenv("MACWS_SYNTHETIC_MOBILE_USER"))', identity)
        for symbol in ("getpwuid", "getpwnam", "getpwuid_r", "getpwnam_r"):
            self.assertIn(f"DYLD_INTERPOSE(macws_{symbol}, {symbol});", HOOKS)
        self.assertIn('.pw_dir = "/Users/mobile"', identity)
        self.assertIn('"/var/folders/zz/macws_uid501/0/"', HOOKS)
        self.assertIn('"/var/folders/zz/macws_uid501/C/"', HOOKS)
        self.assertIn('"/var/folders/zz/macws_uid501/T/"', HOOKS)

        session = HOOKS.split("static void *vproc_swap_string_new", 1)[1].split(
            "static size_t macws_confstr_new", 1
        )[0]
        self.assertIn("macws_is_private_cfprefsd_agent()", session)
        self.assertNotIn("macws_synthetic_mobile_user_enabled()", session)
        self.assertIn('strdup("Background")', session)

    def test_startup_requires_a_real_uid501_write_read_round_trip(self):
        probe = GUI.split("verify_mobile_preferences_persistence()", 1)[1].split(
            "apply_workspace_wallpaper()", 1
        )[0]
        self.assertIn("run_mobile_defaults_utility write", probe)
        self.assertIn("run_mobile_defaults_utility read", probe)
        self.assertIn("[ \"$value\" != 1 ]", probe)
        self.assertNotIn("run_mobile_defaults_utility write || true", probe)
        self.assertNotIn("run_mobile_defaults_utility read || true", probe)

    def test_atomic_write_directories_keep_per_uid_ownership(self):
        tree = GUI.split("ensure_cfprefsd_dirhelper_tree()", 1)[1].split(
            "ensure_launchservices_session_user_dir()", 1
        )[0]
        self.assertIn('root_home="$ROOTFS/private/var/root"', tree)
        self.assertIn('root_preferences="$root_library/Preferences"', tree)
        self.assertIn(
            'chown root:wheel "$temporary_root" "$temporary_user" "$temporary_leaf"',
            tree,
        )
        self.assertIn(
            'chmod 0700 "$root_home" "$root_library" "$root_preferences"',
            tree,
        )
        self.assertIn('temporary_mobile="$temporary_root/folders.501"', tree)
        self.assertIn('chown 501:501 "$temporary_mobile"', tree)
        self.assertIn('chmod 0700 "$temporary_mobile" "$temporary_mobile_leaf"', tree)
        self.assertIn('chmod 0755 "$mobile_home" "$mobile_library"', tree)
        self.assertIn('mobile_user_root="$ROOTFS/var/folders/zz/macws_uid501"', tree)
        self.assertIn('chmod 0700 "$mobile_user_root" "$mobile_user_dir"', tree)

    def test_in_place_desktop_repair_rebuilds_the_atomic_write_tree(self):
        repair = GUI.split("repair_desktop()", 1)[1].split(
            "rebuild_desktop_session()", 1
        )[0]
        self.assertIn("ensure_cfprefsd_dirhelper_tree", repair)
        self.assertLess(
            repair.index("ensure_cfprefsd_dirhelper_tree"),
            repair.index('ensure_desktop_job "$CFPREFSD_DAEMON_PLIST"'),
        )


def native_route(source, function, wrapper):
    """Use separate translation units just as the interposers do in libmachook."""
    signature = f"static const char *{function}(const char *name) {{"
    start = source.index(signature)
    body = source[start:source.index("\n}", start) + 2]
    # The early bootstrap adapter names its transport-specific endpoints
    # with local constants. Bring along their real definitions.
    macros = re.findall(r'^#define (?:CARENDER|DISKARBITRATIOND_SERVICE|AUTHD_SERVICE|'
                        r'DESKTOP_SERVICES_HELPER)_\w+ +".*"$',
                        source.replace("\\\n", ""), re.MULTILINE)
    return r"""
#include <sys/types.h>
#include <unistd.h>
extern uid_t effective_uid;
extern const char *program;
#define geteuid() effective_uid
#define getprogname() program
#include "MacWSDesktopServices.h"
""" + "\n".join(macros) + "\n" + body + f"""
const char *{wrapper}(const char *name) {{ return {function}(name); }}
"""


class DesktopServiceRouting(unittest.TestCase):
    def test_bootstrap_and_shared_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            app = Path(folder) / "routes"
            bootstrap = Path(folder) / "bootstrap.c"
            cache = Path(folder) / "cache.c"
            bootstrap.write_text(native_route(
                HOOKS, "macws_private_bootstrap_service_name", "bootstrap"))
            cache.write_text(native_route(
                METAL_HOOKS, "macws_private_chroot_service_name", "cache"))
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            "-D_POSIX_C_SOURCE=200809L", "-pthread",
                            "-I", ROOT / "libmachook/Compatibility",
                            bootstrap, cache, "-x", "c", "-", "-o", app],
                           input=ROUTES, text=True, check=True)
            subprocess.run([app], check=True, timeout=5)


ROUTES = r"""
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>

uid_t effective_uid;
const char *program;
const char *bootstrap(const char *name);
const char *cache(const char *name);
#define PUBLIC "com.apple."
#define PRIVATE "com.apple.macosbooter."
#define COUNT(x) (sizeof(x) / sizeof((x)[0]))

static void both(const char *name, const char *expected) {
    assert(!strcmp(bootstrap(name), expected));
    assert(!strcmp(cache(name), expected));
    assert(bootstrap(expected) == expected && cache(expected) == expected);
}

static void unchanged(const char *name) {
    assert(bootstrap(name) == name && cache(name) == name);
}

static void preferences(void) {
    const uid_t users[] = {0, 501, 502};
    const char *markers[] = {NULL, "", "0", "01", "1", "1 ", "true"};
    for (size_t i = 0; i < COUNT(users); ++i) {
        effective_uid = users[i];
        for (size_t j = 0; j < COUNT(markers); ++j) {
            const char *marker = markers[j];
            const char *key = "MACWS_SYNTHETIC_MOBILE_USER";
            assert((marker ? setenv(key, marker, 1) : unsetenv(key)) == 0);
            int mobile = effective_uid == 501 && marker && !strcmp(marker, "1");
            both(PUBLIC "cfprefsd.agent", mobile ? PRIVATE "cfprefsd.agent.501" : PRIVATE "cfprefsd.agent");
            both(PUBLIC "cfprefsd.daemon", mobile ? PRIVATE "cfprefsd.agent.501" : PRIVATE "cfprefsd.daemon");
            unchanged(PUBLIC "cfprefsd.agent.501");
        }
    }
}

static void *thread_route(void *context) {
    both(PUBLIC "lsd.mapdb", PRIVATE "lsd.mapdb");
    return context;
}

static void launch_services(void) {
    const char *key = "MACWS_LSD_ROLE";
    assert(!unsetenv(key));
    both(PUBLIC "lsd.dissemination", PRIVATE "lsd.dissemination");
    both(PUBLIC "security.translocation", PRIVATE "security.translocation");
    assert(!setenv(key, "session", 1));
    both(PUBLIC "lsd.dissemination", PRIVATE "lsd.system.dissemination");
    both(PUBLIC "lsd.encryption", PRIVATE "lsd.system.encryption");
    both(PUBLIC "lsd.encryption.other", PRIVATE "lsd.encryption.other");
    both(PUBLIC "lsd.modifydb", PRIVATE "lsd.modifydb");
    both(PUBLIC "security.translocation", PRIVATE "security.translocation");
    assert(!setenv(key, "system", 1));
    both(PUBLIC "lsd.modifydb", PRIVATE "lsd.system.modifydb");
    both(PUBLIC "security.translocation", PRIVATE "lsd.system.security.translocation");
    assert(!setenv(key, "System", 1));
    const char *outer = bootstrap(PUBLIC "lsd.modifydb");
    const char *inner = cache(PUBLIC "lsd.encryption");
    pthread_t thread;
    assert(!pthread_create(&thread, NULL, thread_route, NULL));
    assert(!pthread_join(thread, NULL));
    assert(!strcmp(outer, PRIVATE "lsd.modifydb") && !strcmp(inner, PRIVATE "lsd.encryption"));

    char name[512] = PUBLIC "lsd.";
    char expected[512] = PRIVATE "lsd.";
    size_t fit = 191 - strlen(expected);
    memset(name + strlen(name), 'a', fit);
    memset(expected + strlen(expected), 'a', fit);
    both(name, expected);
    strcat(name, "x");
    unchanged(name);
    memset(name + strlen(PUBLIC "lsd."), 'z', sizeof(name) - sizeof(PUBLIC "lsd."));
    unchanged(name);
}

int main(void) {
    assert(!unsetenv("MACWS_APP_EXTENSION"));
    assert(!unsetenv("MACWS_SYNTHETIC_MOBILE_USER"));
    const char *common[] = {
        "systemstatus", "systemstatus.publisher", "systemstatus.activityattribution",
        "coreservices.launchservicesd", "audio.AudioComponentRegistrar",
        "iconservices", "iconservices.store", "pluginkit.pkd",
        "quicklook.ThumbnailsAgent", "quicklook.ThumbnailsAgent.CacheDelete",
        "quicklook", "quicklookd.xpc", "quicklook.satellite",
        "carboncore.csnameddata", "CoreServices.coreservicesd", "dock.helper",
        "locationd.desktop.agent", "locationd.desktop.registration", "locationd.desktop.spi",
        "locationd.desktop.synchronous", "locationd.simulation", "geod",
        "frontboard.systemappservices", "ViewBridgeAuxiliary", "extensionkitservice",
        "hiservices-xpcservice", "Safari.SafeBrowsing.Service",
    };
    for (size_t i = 0; i < COUNT(common); ++i) {
        char name[128], expected[128];
        snprintf(name, sizeof(name), PUBLIC "%s", common[i]);
        snprintf(expected, sizeof(expected), PRIVATE "%s", common[i]);
        both(name, expected);
        strcat(name, ".other");
        unchanged(name);
    }
    const char *unknown[] = {NULL, "", PUBLIC "lsd", PUBLIC "lsdX.test",
        PUBLIC "security.translocation.other", PUBLIC "runningboard",
        PUBLIC "FileCoordination.other", PUBLIC "progressreporting", "org.other.service"};
    for (size_t i = 0; i < COUNT(unknown); ++i) unchanged(unknown[i]);
    const char *bootstrap_only[] = {"CARenderServer", "authd", "DesktopServicesHelper",
                                    "DiskArbitration.diskarbitrationd"};
    const char *cache_only[] = {"FileCoordination", "FileCoordination.kernel.ipc", "ProgressReporting"};
    for (size_t i = 0; i < COUNT(bootstrap_only) + COUNT(cache_only); ++i) {
        int early = i < COUNT(bootstrap_only);
        const char *suffix = early ? bootstrap_only[i] : cache_only[i - COUNT(bootstrap_only)];
        char name[128], expected[128];
        snprintf(name, sizeof(name), PUBLIC "%s", suffix);
        snprintf(expected, sizeof(expected), PRIVATE "%s", suffix);
        assert(!strcmp(early ? bootstrap(name) : cache(name), expected));
        assert((early ? cache(name) : bootstrap(name)) == name);
    }
    preferences();
    launch_services();
    const char *pane = PUBLIC "SomePane.viewbridge";
    const char *carrier = "com.macwsguide.settings-extension-carrier." PUBLIC "SomePane.viewbridge";
    unchanged(pane);
    program = "System Settings";
    both(pane, carrier);
    program = "System Settings Helper";
    unchanged(pane);
    assert(!setenv("MACWS_APP_EXTENSION", "1", 1));
    both(pane, carrier);
    puts("desktop endpoints boot-only=4 cache-only=3 tls=distinct uid+marker=exact");
}
"""


if __name__ == "__main__":
    unittest.main()
