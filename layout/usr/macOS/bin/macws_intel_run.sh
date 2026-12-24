#!/bin/bash
# Guest entry, always launched with /bin/bash -p as the workspace user.
# The parent supplies an absolute executable, never a shell command.
set -eu
if [ "$UID" != 501 ] || [ "$EUID" != 501 ] || [ "$#" -lt 2 ]; then
    echo 'macPad Intel requires an unprivileged workspace session and a target' >&2
    exit 64
fi
runtime=/usr/local/share/macws/intel
mode=$1
target=$2
shift 2
case "$target" in
    /*) ;;
    *) exit 64 ;;
esac
check_target() {
    if [ ! -f "$target" ] || [ ! -r "$target" ] || [ ! -x "$target" ] ||
       [ -u "$target" ] || [ -g "$target" ]; then
        echo 'macPad Intel cannot open this executable' >&2
        exit 66
    fi
}
check_target
# Steam's first play option starts the separate x86_64 dowser. Use a
# short-lived native window here, before setting up the translated process.
# Steam continues tracking this shell and the exec of the actual game.
hoi4="/Users/root/Library/Application Support/Steam/steamapps/common/Hearts of Iron IV"
if [ "$target" = "$hoi4/dowser" ]; then
    case "$mode" in native|gl) ;; *) exit 64 ;; esac
    cd -- "$hoi4"
    unset CFProcessPath
    export HOME=/Users/mobile
    /usr/local/bin/macwsworkspacectl hoi4-launcher || {
        result=$?
        if [ "$result" = 2 ]; then exit 0; fi
        exit "$result"
    }
    target="$hoi4/hoi4.app/Contents/MacOS/hoi4"
    [ ! -L "$target" ] || exit 66
    check_target
    mode=gl
    if [ "${1:-}" = -- ]; then shift; fi
    # The chosen language is now stored in the game's System settings.
    for arg in "$@"; do
        shift
        case "$arg" in -language=l_*|--language=l_*) continue ;; esac
        set -- "$@" "$arg"
    done
    set -- -gdpr-compliant "$@"
fi
export OCERZ_APIDB="$runtime/apis"
export OCERZ_GUEST_ROOT="$runtime/guest"
export CFProcessPath="$target"
# Chromium uses first-write faults to track dirty code pages. The translator
# owns its own guest signal handlers. Use its explicit write/execute scopes
# and keep Chromium's signal policy in the parent process.
unset MACWS_JIT_FAULT_WRITE_COMPAT
export MACWS_SYNTHETIC_MOBILE_USER=1 MACWS_JIT_MPROTECT_COMPAT=1
unset MACWS_GLMETAL_INJECT_PATH GLMETAL_PATH MACWS_GLMETAL_OBJC_SUPERCLASS_COMPAT MACWS_GLMETAL_BRIDGE
case "$mode" in
    gl)
        export MACWS_GLMETAL_INJECT_PATH="$runtime/libGLMetalInject.dylib"
        export GLMETAL_PATH="$runtime/libGLMetal.dylib"
        export MACWS_GLMETAL_OBJC_SUPERCLASS_COMPAT=1 MACWS_GLMETAL_BRIDGE=1
        export MACWS_CATALYST_DIRECT_DRAWABLE=1 ;;
    native) ;;
    *) exit 64 ;;
esac
# Clausewitz locates map and localisation data relative to the depot root.
# Preserve Steam's working directory, IDs and argument vector for other games.
case "$target" in
    "$hoi4/hoi4.app/Contents/MacOS/hoi4")
        cd -- "${target%/hoi4.app/Contents/MacOS/hoi4}"
        export SteamAppId="${SteamAppId:-394360}" SteamGameId="${SteamGameId:-394360}" ;;
esac
exec "$runtime/TranslatedGame.app/Contents/MacOS/ocerz" -native "$target" "$@"
