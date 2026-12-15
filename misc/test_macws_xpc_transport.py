"""Replay both real connection constructors against recording transports."""

from pathlib import Path
import plistlib
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HOOKS = ROOT / "libmachook"
JOBS = ROOT / "layout/usr/macOS/LaunchDaemons"
LISTENERS = {
    "frontboard.systemappservices": "com.apple.uikitsystemapp",
    "ViewBridgeAuxiliary": "com.macwsguide.viewbridge",
    "extensionkitservice": "com.macwsguide.extensionkit",
    "hiservices-xpcservice": "com.macwsguide.hiservices",
    "geod": "com.macwsguide.geod",
    "carboncore.csnameddata": None,
}


def function(file, start):
    text = (HOOKS / file).read_text()
    pos = text.index(start)
    return text[pos:text.index("\n}", pos) + 2] + "\n"


class XPCTransport(unittest.TestCase):
    def test_declared_mach_listeners_and_both_callers(self):
        cases = []
        for name, job in LISTENERS.items():
            listener = "com.apple.macosbooter." + name
            if job:
                plist = plistlib.loads((JOBS / (job + ".plist")).read_bytes())
                self.assertIs(plist["MachServices"][listener], True)
            else:
                gui = (ROOT / "layout/usr/macOS/bin/macos_gui.sh").read_text()
                self.assertIn(f"<key>{listener}</key><true/>", gui)
            cases.append(f'check("com.apple.{name}", "{listener}", MACH);')
            cases.append(f'check("{listener}", "{listener}", BUNDLE);')
            cases.append(f'check("com.apple.{name}.other", "com.apple.{name}.other", BUNDLE);')
        with tempfile.TemporaryDirectory() as tmp:
            program = Path(tmp) / "replay"
            source = (STUBS +
                      function("Metal_hooks.x", "static const char *macws_private_chroot_service_name(") +
                      function("mac_hooks.m", "xpc_connection_t macws_xpc_connection_create_early(") +
                      function("Metal_hooks.x", "xpc_connection_t hooked_xpc_connection_create(") +
                      PROBE.replace("/* cases */", "\n".join(cases)))
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            "-D_POSIX_C_SOURCE=200809L", "-I", HOOKS / "Compatibility",
                            "-x", "c", "-", "-o", program], input=source, text=True, check=True)
            subprocess.run([program], check=True, timeout=5)


STUBS = r'''
#include <assert.h>
#include <stdint.h>
#define getprogname() "IndependentClient"
#include "MacWSDesktopServices.h"

typedef void *dispatch_queue_t;
typedef const char *xpc_connection_t;
enum Transport { MACH, BUNDLE };
static int queue, calls, tracked, dock;
static enum Transport transport;
static const char *mach(const char *name, void *q, uint64_t flags) {
    assert(q == &queue && !flags);
    calls++;
    transport = MACH;
    return name;
}
static const char *bundle(const char *name, void *q) {
    assert(q == &queue);
    calls++;
    transport = BUNDLE;
    return name;
}
#define AUTHD_SERVICE_ORIG "com.apple.authd"
#define AUTHD_SERVICE_NEW "com.apple.macosbooter.authd"
#define macws_trace_xpc_name(a,b) ((void)0)
#define macws_register_dock_helper_bundle_if_needed() (++dock)
#define macws_track_quicklook_satellite_connection(c) (++tracked)
#define macws_xpc_connection_create_mach_service_raw mach
#define orig_xpc_connection_create_mach_service mach
#define xpc_connection_create bundle
#define orig_xpc_connection_create bundle
'''

PROBE = r'''
static void check(const char *name, const char *expected, enum Transport target) {
    for (int early = 0; early <= 1; early++) {
        calls = 0;
        const char *value = early ? macws_xpc_connection_create_early(name, &queue)
                                  : hooked_xpc_connection_create(name, &queue);
        assert(calls == 1 && transport == target);
        assert(expected ? (value && !strcmp(value, expected)) : !value);
    }
}
int main(void) {
    /* cases */
    check(NULL, NULL, BUNDLE);
    check("org.example.Echo", "org.example.Echo", BUNDLE);
    check("com.apple.FileCoordination", "com.apple.FileCoordination", BUNDLE);
    check("com.apple.ProgressReporting", "com.apple.ProgressReporting", BUNDLE);
    check("com.apple.WebKit.WebContent", "com.apple.WebKit.WebContent", BUNDLE);
    check(MACWS_DOCK_HELPER_SERVICE_ORIG, MACWS_DOCK_HELPER_SERVICE_NEW, BUNDLE);
    check(MACWS_QUICKLOOK_SATELLITE_ORIG, MACWS_QUICKLOOK_SATELLITE_NEW, MACH);
    assert(dock == 1 && tracked == 1);
    return 0;
}
'''
