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
    "quicklook.satellite": None,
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
                            "-I", ROOT / "include",
                            "-x", "c", "-", "-o", program], input=source, text=True, check=True)
            subprocess.run([program], check=True, timeout=5)


    def test_native_connections_own_activation_until_consumed(self):
        with tempfile.TemporaryDirectory() as tmp:
            program = Path(tmp) / "ownership"
            compat = HOOKS / "Compatibility"
            source = (NATIVE +
                      function("mac_hooks.m", "void macws_xpc_connection_set_instance_early(") +
                      OWNERSHIP)
            subprocess.run(["clang", "-Wall", "-Wextra", "-Werror", "-fno-objc-arc",
                            "-framework", "Foundation", "-I", compat,
                            compat / "MacWSServiceConnection.m", "-x", "objective-c",
                            "-", "-o", program], input=source, text=True, check=True)
            subprocess.run([program], check=True, timeout=10)


STUBS = r'''
#include <assert.h>
#include <stdint.h>
#define getprogname() "IndependentClient"
#include "MacWSDesktopServices.h"
#include "macws_webkit_services.h"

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
#define macws_register_webkit_bundles_if_needed() ((void)0)
#define JBROOT_PATH(path) "/var/jb" path
static void xpc_add_bundle(char *path, int flags) { (void)path; (void)flags; }
#include <stdio.h>
#include <limits.h>
static xpc_connection_t MacWSCreateServiceConnection(
        const MacWSServiceRoute *route, dispatch_queue_t q,
        const char *(*create)(const char *, void *, uint64_t)) {
    assert(route->singleInstance ==
           (!strcmp(route->service, MACWS_QUICKLOOK_SATELLITE_ORIG)));
    tracked += route->singleInstance;
    return create(route->listener, q, 0);
}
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
    check("com.apple.WebKit.WebContent", "com.apple.macosbooter.WebKit.WebContent", BUNDLE);
    check(MACWS_DOCK_HELPER_SERVICE_ORIG, MACWS_DOCK_HELPER_SERVICE_NEW, BUNDLE);
    check("com.apple.WebKit.Networking", "com.apple.macosbooter.WebKit.Networking", BUNDLE);
    assert(dock == 1 && tracked == 2);
    printf("constructors=2 tracked=%d\n", tracked);
    return 0;
}
'''

NATIVE = r'''
#import "MacWSServiceConnection.h"
#include <assert.h>
#include <stdatomic.h>
static unsigned forwarded;
static unsigned char token[16];
static void macws_xpc_connection_set_instance_raw(
        xpc_connection_t connection, const unsigned char instance[16]) {
    assert(connection && instance == token);
    forwarded++;
}

static xpc_connection_t create(const char *listener, dispatch_queue_t q, uint64_t flags) {
    assert(listener && !q && !flags);
    // Real, initially suspended objects. No requests or system services.
    return xpc_connection_create_mach_service("org.macpad.test.lifecycle", NULL, 0);
}
static xpc_connection_t fail(const char *listener, dispatch_queue_t q, uint64_t flags) {
    assert(listener && !q && !flags);
    return NULL;
}
static void retire(xpc_connection_t connection) {
    xpc_connection_set_event_handler(connection, ^(xpc_object_t event){(void)event;});
    xpc_connection_cancel(connection);
    xpc_connection_activate(connection);
    xpc_release(connection);
}
'''

OWNERSHIP = r'''
int main(void) {
    @autoreleasepool {
        const MacWSServiceRoute *single = MacWSDesktopRoute(MACWS_QUICKLOOK_SATELLITE_ORIG);
        const MacWSServiceRoute *plain = MacWSDesktopRoute(MACWS_EXTENSIONKIT_SERVICE_ORIG);
        assert(single && plain && !MacWSTakeSingletonActivation(NULL));
        assert(!MacWSCreateServiceConnection(single, NULL, fail));
        xpc_connection_t connections[64];
        for (int i = 0; i < 64; i++) {
            connections[i] = MacWSCreateServiceConnection(single, NULL, create);
            xpc_connection_set_context(connections[i], &connections[i]);
        }
        for (int i = 0; i < 64; i++) {
            macws_xpc_connection_set_instance_early(connections[i], token);
            assert(forwarded == (unsigned)i);
            macws_xpc_connection_set_instance_early(connections[i], token);
            assert(forwarded == (unsigned)i + 1);
            assert(xpc_connection_get_context(connections[i]) == &connections[i]);
            retire(connections[i]);
        }
        xpc_connection_t shared = MacWSCreateServiceConnection(single, NULL, create);
        __block atomic_int consumed = 0;
        dispatch_apply(64, DISPATCH_APPLY_AUTO, ^(size_t i) {
            (void)i;
            if (MacWSTakeSingletonActivation(shared)) atomic_fetch_add(&consumed, 1);
        });
        assert(consumed == 1);
        retire(shared);
        for (int i = 0; i < 64; i++) {
            retire(MacWSCreateServiceConnection(single, NULL, create));
            xpc_connection_t c = MacWSCreateServiceConnection(plain, NULL, create);
            macws_xpc_connection_set_instance_early(c, token);
            assert(forwarded == 65 + (unsigned)i);
            retire(c);
        }
        printf("active=64 retained=64 concurrent=%d unrelated=64\n", consumed);
    }
}
'''
