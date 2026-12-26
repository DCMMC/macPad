#ifndef MACWS_DESKTOP_SERVICES_H
#define MACWS_DESKTOP_SERVICES_H

#include "MacWSProcessEnvironment.h"
#include <stdio.h>
#include <unistd.h>

// Both dyld's bootstrap interpose and the shared-cache XPC route publish
// these exact names. Return the original pointer when a rule does not apply
// so each caller can continue with its transport-specific mappings.
static inline const char *MacWSSettingsExtensionEndpoint(
    const char *name, const char *program) {
    if (!name) return name;
    bool isExtension = MacWSIsHostedAppExtension();
    bool isHost = program && !strcmp(program, "System Settings");
    if (!isHost && !isExtension) return name;

    static const char extensionKit[] = ".extensionkit.internal";
    static const char viewBridge[] = ".viewbridge";
    size_t length = strlen(name);
    size_t suffixLength = sizeof(extensionKit) - 1;
    if (length <= suffixLength ||
        strcmp(name + length - suffixLength, extensionKit)) {
        suffixLength = sizeof(viewBridge) - 1;
        if (length <= suffixLength ||
            strcmp(name + length - suffixLength, viewBridge)) return name;
    }

    static const char prefix[] = "com.apple.";
    size_t identifierLength = length - suffixLength;
    if (identifierLength <= sizeof(prefix) - 1 ||
        strncmp(name, prefix, sizeof(prefix) - 1)) return name;
    for (size_t i = 0; i < identifierLength; ++i) {
        char c = name[i];
        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
              (c >= '0' && c <= '9') || c == '.' || c == '-')) return name;
    }

    // Keep separate storage per thread and per interpose translation unit.
    // A nested lookup through the other route must not overwrite our name.
    static __thread char rewritten[512];
    int written = snprintf(rewritten, sizeof(rewritten),
                           "com.macwsguide.settings-extension-carrier.%s", name);
    return written > 0 && (size_t)written < sizeof(rewritten) ? rewritten : name;
}

static inline const char *MacWSSystemStatusService(const char *name) {
    if (!name) return name;
    if (!strcmp(name, "com.apple.systemstatus"))
        return "com.apple.macosbooter.systemstatus";
    if (!strcmp(name, "com.apple.systemstatus.publisher"))
        return "com.apple.macosbooter.systemstatus.publisher";
    if (!strcmp(name, "com.apple.systemstatus.activityattribution"))
        return "com.apple.macosbooter.systemstatus.activityattribution";
    return name;
}

static inline const char *MacWSIconService(const char *name) {
    if (!name) return name;
    if (!strcmp(name, "com.apple.iconservices"))
        return "com.apple.macosbooter.iconservices";
    if (!strcmp(name, "com.apple.iconservices.store"))
        return "com.apple.macosbooter.iconservices.store";
    return name;
}

// Shared with the early XPC bundle and listener adapters in mac_hooks.m.
// Those call sites also choose a transport, so they need both spellings.
#define MACWS_FRONTBOARD_SYSTEM_ORIG "com.apple.frontboard.systemappservices"
#define MACWS_FRONTBOARD_SYSTEM_NEW "com.apple.macosbooter.frontboard.systemappservices"
#define MACWS_VIEWBRIDGE_AUXILIARY_ORIG "com.apple.ViewBridgeAuxiliary"
#define MACWS_VIEWBRIDGE_AUXILIARY_NEW "com.apple.macosbooter.ViewBridgeAuxiliary"
#define MACWS_EXTENSIONKIT_SERVICE_ORIG "com.apple.extensionkitservice"
#define MACWS_EXTENSIONKIT_SERVICE_NEW "com.apple.macosbooter.extensionkitservice"
#define MACWS_HISERVICES_SERVICE_ORIG "com.apple.hiservices-xpcservice"
#define MACWS_HISERVICES_SERVICE_NEW "com.apple.macosbooter.hiservices-xpcservice"
#define MACWS_QUICKLOOK_SATELLITE_ORIG "com.apple.quicklook.satellite"
#define MACWS_QUICKLOOK_SATELLITE_NEW "com.apple.macosbooter.quicklook.satellite"
#define MACWS_CSNAMEDDATA_ORIG "com.apple.carboncore.csnameddata"
#define MACWS_CSNAMEDDATA_NEW "com.apple.macosbooter.carboncore.csnameddata"
#define MACWS_DOCK_HELPER_SERVICE_ORIG "com.apple.dock.helper"
#define MACWS_DOCK_HELPER_SERVICE_NEW "com.apple.macosbooter.dock.helper"
#define MACWS_GEOD_XPC_SERVICE "com.apple.geod"
#define MACWS_GEOD_XPC_SERVICE_NEW "com.apple.macosbooter.geod"

// A Mach listener and a bundle with the same name have different launch
// contracts. These Ventura services have dedicated Mach listeners. Resolve
// both the name and the transport before calling either libxpc constructor.
// Never infer a service from a prefix, a scanned bundle, or a failed lookup.
// Application-scoped Dock and session relays own separate activation paths.
typedef struct {
    const char *service;
    const char *listener;
    bool singleInstance; // translate the bundle's instance request once
} MacWSServiceRoute;

static inline const MacWSServiceRoute *MacWSDesktopRoute(const char *name) {
    if (!name) return NULL;
    static const MacWSServiceRoute routes[] = {
        {MACWS_FRONTBOARD_SYSTEM_ORIG, MACWS_FRONTBOARD_SYSTEM_NEW, false},
        // On 2026-08-04, ViewBridge XPC activation reported
        // "running setugid(), which is not allowed". The installed listener
        // serves the original wire protocol without a credential transition.
        {MACWS_VIEWBRIDGE_AUXILIARY_ORIG, MACWS_VIEWBRIDGE_AUXILIARY_NEW, false},
        // The iOS service returned zero records for the registered macOS
        // Appearance extension. Keep the query in Ventura's LS namespace.
        {MACWS_EXTENSIONKIT_SERVICE_ORIG, MACWS_EXTENSIONKIT_SERVICE_NEW, false},
        // HIServices needs the macOS Mach listener adapter at xpc_main.
        {MACWS_HISERVICES_SERVICE_ORIG, MACWS_HISERVICES_SERVICE_NEW, false},
        // CarbonCore's _initSeedService resolves its named-data helper by
        // bundle name. The Ventura CSSeed v0x10001 transaction is unchanged.
        {MACWS_CSNAMEDDATA_ORIG, MACWS_CSNAMEDDATA_NEW, false},
        // The iPadOS geod returned GEOErrorDomain -10 ("No resources in
        // request") to Ventura Maps. Both sides use the Ventura listener.
        {MACWS_GEOD_XPC_SERVICE, MACWS_GEOD_XPC_SERVICE_NEW, false},
        // RE-confirmed in Ventura 13.4 QuickLook UUID represented by the loaded
        // image at -[QLServerSatellite _connect]+0x68: legacy thumbnails create an
        // XPC-service connection to this exact bundle identifier. Runtime LLDB on
        // the iPad showed _connect and _sendSetupMessage... each run once while no
        // QuickLookSatellite process appeared and neither completion nor failure
        // handler fired. macos_gui.sh publishes the unchanged satellite protocol
        // as a root launchd Mach service because the chroot has no per-user XPC
        // bundle activation domain.
        {MACWS_QUICKLOOK_SATELLITE_ORIG, MACWS_QUICKLOOK_SATELLITE_NEW, true},
    };
    for (size_t i = 0; i < sizeof(routes) / sizeof(*routes); i++)
        if (!strcmp(name, routes[i].service)) return &routes[i];
    return NULL;
}

// macOS and iOS publish several identically named bootstrap services with
// different protocol/data contracts. Runtime-confirmed on iPadOS 16.3:
// SystemStatus's three original names remain active in user/501, and
// LaunchServices has the same collision: lsregister runtime-confirmed that a
// chroot client opened iOS's container csstore, whose Bundle table was empty,
// instead of a macOS database. Both chroot server listeners (flags=0x1) and
// clients enter this hook, so isolate their names symmetrically.
static inline const char *MacWSLaunchServicesEndpoint(const char *name) {
    if (!name) return name;
    static const char lsdPrefix[] = "com.apple.lsd.";
    bool isLsdService = !strncmp(name, lsdPrefix, sizeof(lsdPrefix) - 1);
    bool isTranslocation = !strcmp(name, "com.apple.security.translocation");
    if (!isLsdService && !isTranslocation) return name;

    // Ventura publishes two lsd jobs in different bootstrap domains.  The
    // system daemon owns the durable store and the session agent owns the
    // application-facing catalog.  iPadOS gives MacWS only one usable launchd
    // domain, so preserve that split with two private name families.  The
    // session agent is the sole client of the system dissemination/encryption
    // endpoints; ordinary GUI clients always stay on the session family.
    const char *role = getenv("MACWS_LSD_ROLE");
    bool systemFamily = role && !strcmp(role, "system");
    const char *suffix = isLsdService
        ? name + sizeof(lsdPrefix) - 1 : "security.translocation";
    if (role && !strcmp(role, "session") &&
        (!strcmp(suffix, "dissemination") || !strcmp(suffix, "encryption")))
        systemFamily = true;
    if (isTranslocation && !systemFamily)
        return "com.apple.macosbooter.security.translocation";

    // The two interposers can nest on one thread. As for Settings above,
    // keep distinct storage for each thread and each translation unit.
    static __thread char rewritten[192];
    int length = snprintf(rewritten, sizeof(rewritten),
                          systemFamily
                              ? "com.apple.macosbooter.lsd.system.%s"
                              : "com.apple.macosbooter.lsd.%s",
                          suffix);
    return length > 0 && (size_t)length < sizeof(rewritten)
        ? rewritten : name;
}

static inline const char *MacWSDesktopServiceName(const char *name, const char *program) {
    if (!name) return name;
    // The settings-extension launch proxy is the first iOS image submitted to
    // RunningBoard, so launchd allocates its managed endpoints under the proxy
    // unique bundle identifier. Ventura derives each peer name from the real
    // pane's LSApplicationExtensionRecord. Runtime `launchctl procinfo` showed
    // the corresponding carrier endpoint pair; map names only, preserving the
    // original managed ports and ExtensionKit/ViewBridge wire protocols.
    const char *settingsEndpoint =
        MacWSSettingsExtensionEndpoint(name, program);
    if (settingsEndpoint != name) return settingsEndpoint;
    // Keep the static-interpose route complete.  Most clients also pass
    // through Metal_hooks.x's libxpc hooks, but hosted ExtensionKit processes
    // deliberately cannot dirty libxpc text after their sandbox is installed.
    // Runtime-confirmed by appearance-debug-marker-oslog.txt (2026-08-04):
    // Appearance issued 243 lookups for com.apple.lsd.modifydb which the
    // extension sandbox rejected with error 159, followed by
    // +[LSBundleRecord bundleRecordForCurrentProcess] returning nil.  These
    // names are the exact MachServices published by MacWS's Ventura daemons;
    // rewriting at dyld's bootstrap/xpc interpose boundary keeps the stock LS,
    // preferences, IconServices and SystemStatus protocols intact.
    const char *statusEndpoint = MacWSSystemStatusService(name);
    if (statusEndpoint != name) return statusEndpoint;
    if (!strcmp(name, "com.apple.coreservices.launchservicesd"))
        return "com.apple.macosbooter.coreservices.launchservicesd";
    bool daemon = !strcmp(name, "com.apple.cfprefsd.daemon");
    if (daemon || !strcmp(name, "com.apple.cfprefsd.agent")) {
        // A real macOS login session owns one cfprefsd agent per uid.  iOS
        // has no user launchd domains, so MacWS publishes uid 0 and uid 501
        // agents under distinct outer-bootstrap names.  Route only processes
        // carrying the explicit synthetic uid-501 identity contract; root
        // desktop clients retain the established endpoint.
        if (geteuid() == 501 &&
            MacWSProcessMarkerIsOne(getenv("MACWS_SYNTHETIC_MOBILE_USER")))
            return "com.apple.macosbooter.cfprefsd.agent.501";
        return daemon ? "com.apple.macosbooter.cfprefsd.daemon"
                      : "com.apple.macosbooter.cfprefsd.agent";
    }
    // iPadOS publishes the AudioComponentRegistrar protocol from
    // mediaserverd.  Runtime-confirmed on 2026-09-15: an unisolated Ventura
    // AudioComponentFindNext request was serviced by mediaserverd pid 380 and
    // returned the iOS component catalog; DefaultOutput was absent even
    // though Ventura coreaudiod exposed a live Loopback output stream.  Keep
    // the unchanged Ventura registrar and all chroot clients on their own
    // bootstrap endpoint so AudioToolbox receives the matching macOS catalog.
    if (!strcmp(name, "com.apple.audio.AudioComponentRegistrar"))
        return "com.apple.macosbooter.audio.AudioComponentRegistrar";
    const char *iconEndpoint = MacWSIconService(name);
    if (iconEndpoint != name) return iconEndpoint;
    // Ventura Quick Look discovers both modern preview/thumbnail extensions
    // through pkd. Runtime oslog on the target showed those requests reaching
    // the iPadOS pkd (pid 1836), whose LaunchServices store has neither macOS
    // extension point. Keep PluginKit's protocol intact and isolate only the
    // colliding bootstrap name so clients and the stock Ventura pkd share the
    // same macOS LaunchServices database.
    if (!strcmp(name, "com.apple.pluginkit.pkd"))
        return "com.apple.macosbooter.pluginkit.pkd";
    // Runtime-confirmed via the target process image UUID and crash report:
    // Finder's public lookup activated iPadOS's uid-501 thumbnail agent
    // (BA2DE509-...), not the installed Ventura agent (6FF47A91-...). Keep the
    // stock QuickLookThumbnailing protocol and isolate only its two bootstrap
    // names so the Ventura client and listener meet in the same namespace.
    if (!strcmp(name, "com.apple.quicklook.ThumbnailsAgent"))
        return "com.apple.macosbooter.quicklook.ThumbnailsAgent";
    if (!strcmp(name, "com.apple.quicklook.ThumbnailsAgent.CacheDelete"))
        return "com.apple.macosbooter.quicklook.ThumbnailsAgent.CacheDelete";
    if (!strcmp(name, "com.apple.quicklook"))
        return "com.apple.macosbooter.quicklook";
    if (!strcmp(name, "com.apple.quicklookd.xpc"))
        return "com.apple.macosbooter.quicklookd.xpc";
    if (!strcmp(name, "com.apple.CoreServices.coreservicesd"))
        return "com.apple.macosbooter.CoreServices.coreservicesd";
    if (!strcmp(name, MACWS_DOCK_HELPER_SERVICE_ORIG))
        return MACWS_DOCK_HELPER_SERVICE_NEW;
    const char *lsdEndpoint = MacWSLaunchServicesEndpoint(name);
    if (lsdEndpoint != name) return lsdEndpoint;
    // Ventura's four desktop CoreLocation endpoints are a different protocol
    // surface from iPadOS 16's similarly named services.  Runtime logs on the
    // target first showed `getLocationServicesCapableWithReplyBlock:` rejected
    // by the iOS synchronous NSXPC interface.  A subsequent run of Ventura's
    // real locationd reached CLLocationController only after its uid-205
    // cache tree existed, but then exited cleanly because this interposer also
    // rewrote the daemon's own desktop check-ins to the already-owned iOS
    // names.  Give all four desktop endpoints collision-free names and apply
    // the mapping symmetrically to the stock daemon and its stock clients.
    if (!strcmp(name, "com.apple.locationd.desktop.agent"))
        return "com.apple.macosbooter.locationd.desktop.agent";
    if (!strcmp(name, "com.apple.locationd.desktop.registration"))
        return "com.apple.macosbooter.locationd.desktop.registration";
    if (!strcmp(name, "com.apple.locationd.desktop.spi"))
        return "com.apple.macosbooter.locationd.desktop.spi";
    if (!strcmp(name, "com.apple.locationd.desktop.synchronous"))
        return "com.apple.macosbooter.locationd.desktop.synchronous";
    // Ventura's simulation controller is the stock, typed ingestion point for
    // CLLocation objects.  Keep it separate from iPadOS locationd's endpoint
    // so the native MacWS provider can feed the real iPad location into the
    // Ventura provider graph without replacing CLLocationManager results.
    if (!strcmp(name, "com.apple.locationd.simulation"))
        return "com.apple.macosbooter.locationd.simulation";
    // FrontBoard's BSServiceConnection resolves its domain endpoint with raw
    // bootstrap_look_up rather than xpc_connection_create_mach_service.
    // Mac Catalyst clients and Ventura's UIKitSystem publish the same
    // FrontBoard workspace Mach service name that iPadOS SpringBoard owns.
    // Runtime-confirmed on 2026-08-03: an unisolated chroot Maps request went
    // to SpringBoard, which rejected it with "requested scene creation but is
    // not a daemon or lacks the entitlement".  Ventura's stock
    // com.apple.uikitsystemapp.plist identifies UIKitSystem as the owner of
    // this exact service.  Rewrite both the UIKitSystem listener and chroot
    // clients symmetrically to the private launchd endpoint; the real
    // FrontBoard workspace protocol remains unchanged.  RunningBoard is
    // deliberately *not* isolated: a runtime sample of Maps on 2026-08-03
    // showed UIApplication waiting in RBSConnection's synchronous handshake,
    // while Ventura runningboardd repeatedly asserted in
    // -[RBSEmbeddedAppProcessIdentity _initEmbeddedAppWithBundleID:] when it
    // inspected the surrounding iOS launchd namespace.  iOS runningboardd
    // already owns the real process identity; only the scene workspace needs
    // to cross into Ventura UIKitSystem.
    const MacWSServiceRoute *route = MacWSDesktopRoute(name);
    if (route) return route->listener;
    // Application-scoped WebKit/Safari helpers cannot activate the copied
    // macOS XPC bundles in this launchd domain. Keep the original per-instance
    // protocol and remap only the service identifier to the registered proxy.
    if (!strcmp(name, "com.apple.WebKit.WebContent"))
        return "com.apple.macosbooter.WebKit.WebContent";
    if (!strcmp(name, "com.apple.WebKit.Networking"))
        return "com.apple.macosbooter.WebKit.Networking";
    if (!strcmp(name, "com.apple.WebKit.GPU"))
        return "com.apple.macosbooter.WebKit.GPU";
    if (!strcmp(name, "com.apple.Safari.SandboxBroker"))
        return "com.apple.macosbooter.Safari.SandboxBroker";
    // Ventura SafariSafeBrowsing UUID 6A89EF01-C784-3B39-B585-04E41A143B84
    // creates its listener at Service::main+0x40 with
    // xpc_connection_create_mach_service("com.apple.Safari.SafeBrowsing.Service",
    // main queue, LISTENER). LookupContext::ensureConnection uses the same
    // public name. Runtime on iPadOS 16.3.1: that lookup reached the iPadOS
    // user/501 service, whose message 8 is ClientInUse and does not reply,
    // while Ventura message 8 is GetSafeBrowsingEnabledState. Keep the stock
    // Ventura service and its clients on a private bootstrap name; leave the
    // iPadOS service and its public name untouched.
    if (!strcmp(name, "com.apple.Safari.SafeBrowsing.Service"))
        return "com.apple.macosbooter.Safari.SafeBrowsing.Service";
    return name;
}

#endif
