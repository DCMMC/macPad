#!/bin/bash
# Launch the locally installed, legally owned Mac x86_64 HOI4 under AArchX.
# Run on the iPad host as root; the translated game itself runs as UID 501.
set -eu

if [ "$(id -u)" -ne 0 ]; then
    echo 'macws_hoi4_aarchx_launch.sh must run as root on the iPad host' >&2
    exit 1
fi

guest=/var/mnt/rootfs
runner=/Users/mobile/macpad-aarchx-20261222-v33/run-hoi4-cf.sh
inject=/Users/mobile/macpad-glmetal-20261222/libGLMetalInject.dylib
glmetal=/Users/mobile/macpad-glmetal-20261222-v22/libGLMetal.dylib
for required in "$guest$runner" "$guest$inject" "$guest$glmetal"; do
    if [ ! -f "$required" ]; then
        echo "Missing HOI4 runtime component: $required" >&2
        exit 1
    fi
done

log="$guest/private/tmp/macpad-hoi4-aarchx-$(date +%Y%m%d-%H%M%S).log"
echo "HOI4 log: $log"
cd /
exec env \
    MACWS_SYNTHETIC_MOBILE_USER=1 \
    MACWS_JIT_MPROTECT_COMPAT=1 \
    MACWS_GLMETAL_INJECT_PATH="$inject" \
    GLMETAL_PATH="$glmetal" \
    MACWS_GLMETAL_OBJC_SUPERCLASS_COMPAT=1 \
    MACWS_GLMETAL_BRIDGE=1 \
    MACWS_CATALYST_DIRECT_DRAWABLE=1 \
    /var/jb/usr/macOS/bin/launchdchrootexec 501 501 "$guest" \
    /bin/bash "$runner" > "$log" 2>&1
