#!/var/jb/usr/bin/sh
# On-demand native Ventura session checks. Each probe runs in a fresh
# process and exits before the next one. No changes to workspace startup.
set -eu
export PATH=/var/jb/usr/bin:/var/jb/bin:/usr/bin:/bin
bin=/var/jb/usr/macOS/bin
root=/var/mnt/rootfs
case "$#:${1-}" in
    0:) online=no ;;
    1:--network) online=yes ;;
    *) echo 'usage: macws_session_check.sh [--network]' >&2; exit 64 ;;
esac
if [ "$(id -u)" != 0 ]; then
    echo 'The chroot launcher requires sudo. Each probe runs as 501:501.' >&2
    exit 77
fi
cd /

ready() {
    [ ! -e "$root/private/tmp/macws_workspace_sleeping" ] || return 1
    thermal=$(timeout -k 1 3 "$bin/macwsthermal") || return 1
    case "$thermal" in
        'thermal-state=nominal '*) ;;
        *) return 1 ;;
    esac
    state=$(timeout -k 1 3 "$bin/macws_control_probe" status) || return 1
    case "$state" in
        'ok=yes '*" rootfs=yes windowserver=yes busy=no startup-retry=no "*) ;;
        *) return 1 ;;
    esac
}

failed=0
host_timeout=$(command -v timeout)
probe() {
    if ! ready; then
        echo 'Requires a cool, awake and ready workspace. No repair attempted.' >&2
        exit 75
    fi
    status=0
    # Match MacWSUserEnvironment without changing PATH for iPadOS tools.
    env -i PATH=/usr/bin:/bin:/usr/sbin:/sbin HOME=/Users/mobile USER=mobile LOGNAME=mobile \
        TMPDIR=/var/folders/zz/macws_uid501/T/ MACWS_APP_MOUNT_COMPAT=1 \
        MACWS_SYNTHETIC_MOBILE_USER=1 "$host_timeout" -k 2 15 \
        "$bin/launchdchrootexec" 501 501 "$root" /usr/local/bin/macwsworkspacectl "$@" ||
        status=$?
    printf 'session-check probe=%s result=%s\n' "$1" "$status"
    if [ "$status" != 0 ]; then failed=1; fi
}

probe verify-user-session
probe inspect-address-space
probe verify-script-engine
probe verify-html-import
probe verify-web-content
if [ "$online" = yes ]; then
    probe verify-network
    probe verify-web-network
fi
probe verify-image-filter 16
exit "$failed"
