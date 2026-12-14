#!/usr/bin/env bash
# FAST deploys use the packaged layout even on a pre-split Ventura installation.
# Extract only the two already-signed macOS slices. Never replace an existing
# file, convert a platform, change a signature or edit the source framework.
set -euo pipefail
root=/var/mnt/rootfs
framework=CydiaSubstrate.framework
local_lib="$root/usr/local/lib/.jbroot/Library/Frameworks/$framework"
source_image="$root/System/Library/Frameworks/$framework/CydiaSubstrate"
verifier="$(cd "$(dirname "$0")/.." && pwd)/layout/usr/macOS/bin/macws_verify_code_signature.py"
check_parents() {
    local dir="$1"
    while :; do
        if [ -L "$dir" ] || { [ -e "$dir" ] && [ ! -d "$dir" ]; }; then
            echo "Invalid framework directory $dir. Repair the full package first." >&2
            return 1
        fi
        [ "$dir" != "$root" ] || break
        dir=${dir%/*}
    done
}
check_slice() {
    [ -f "$1" ] && [ ! -L "$1" ] && [ "$(lipo -archs "$1")" = "$2" ] &&
        otool -l "$1" | awk '/LC_VERSION_MIN_MACOSX/ || ($1 == "platform" && $2 == "1") {ok=1} END {exit !ok}' &&
        python3 -I -B "$verifier" "$1"
}
check_parents "$local_lib"
[ -d "$root/usr/local/lib" ] || { echo 'Missing macOS library directory.' >&2; exit 1; }
work=$(mktemp -d)
trap 'rm -f "$work/CydiaSubstrate" "$work/CydiaSubstrate.arm64"; rmdir "$work"' EXIT
for arch in arm64e arm64; do
    file=CydiaSubstrate
    if [ "$arch" = arm64 ]; then file=CydiaSubstrate.arm64; fi
    if [ -e "$local_lib/$file" ] || [ -L "$local_lib/$file" ]; then
        check_slice "$local_lib/$file" "$arch" || {
            echo "Invalid $file. Repair the full package first." >&2
            exit 1
        }
    else
        check_parents "${source_image%/*}"
        [ -f "$source_image" ] && [ ! -L "$source_image" ] &&
            lipo "$source_image" -thin "$arch" -output "$work/$file" &&
            check_slice "$work/$file" "$arch" || {
                echo "Missing signed macOS $arch dependency. Repair the full package first." >&2
                exit 1
            }
    fi
done
for file in CydiaSubstrate CydiaSubstrate.arm64; do
    if [ -f "$work/$file" ]; then
        # Reopen each ancestor without following links at the privileged
        # write boundary. Only create private loader directories. link(2)
        # publishes a complete file exclusively, even if the name races us.
        digest=$(sha256sum < "$work/$file" | awk '{print $1}')
        sudo python3 -I -B -c '
import hashlib, os, secrets, sys
root, name, expected = sys.argv[1:]
os.umask(0o022)
required = (root, "usr", "local", "lib")
private = (".jbroot", "Library", "Frameworks", "CydiaSubstrate.framework")
for component in required + private:
    if component in private:
        try:
            os.mkdir(component, 0o755)
        except FileExistsError:
            pass
    fd = os.open(component, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    os.fchdir(fd)
    os.close(fd)
temporary = ".substrate-" + secrets.token_hex(12)
fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
try:
    digest = hashlib.sha256()
    with os.fdopen(fd, "wb") as output:
        for chunk in iter(lambda: sys.stdin.buffer.read(65536), b""):
            output.write(chunk)
            digest.update(chunk)
        if digest.hexdigest() != expected:
            raise ValueError("Incomplete loader dependency")
        output.flush()
        os.fchmod(output.fileno(), 0o755)
    os.link(temporary, name)
finally:
    os.unlink(temporary)
' "$root" "$file" "$digest" < "$work/$file"
        cmp -s "$work/$file" "$local_lib/$file"
        echo "Restored packaged macOS dependency $file from the installed framework"
    fi
done
