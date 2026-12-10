#ifndef MACWS_CS2_RUNTIME_H
#define MACWS_CS2_RUNTIME_H

#define MACWS_CS2_ROOTFS "/var/mnt/rootfs"
#define MACWS_CS2_RUNTIME "/usr/local/share/macws/cs2"
#define MACWS_CS2_EXECUTABLE MACWS_CS2_RUNTIME "/CS2.app/Contents/MacOS/cs2"
#define MACWS_CS2_HOOK MACWS_CS2_RUNTIME "/libmachook_arm64.dylib"
#define MACWS_CS2_DRIVER MACWS_CS2_RUNTIME "/libMoltenVK.dylib"
#define MACWS_CS2_LOADER MACWS_CS2_RUNTIME "/Graphics/Contents/Frameworks/libvulkan.1.dylib"
#define MACWS_CS2_SDL MACWS_CS2_RUNTIME "/Graphics/Contents/Frameworks/SDL3.framework/Versions/A/SDL3"
#define MACWS_CS2_SDL_WITH_AUDIO MACWS_CS2_SDL ".macpad"
#define MACWS_CS2_STEAM_CLIENT "/Users/root/Library/Application Support/Steam/Steam.AppBundle/Steam/Contents/MacOS/steamclient.dylib"
#define MACWS_CS2_CA_BUNDLE "/private/etc/ssl/certs/ca-certificates.crt"

#endif
