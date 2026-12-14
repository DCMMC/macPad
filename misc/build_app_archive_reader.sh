#!/bin/bash
# Build the optional standalone iOS reader. The package target never downloads.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
version=26.06
url="https://codeload.github.com/ip7z/7zip/tar.gz/refs/tags/$version"
digest=63bbf0ede83e4286ec8a2905ed732a12acc36dd4771984d870b054240ce761fa
source_file=
sdk="${THEOS:-$HOME/theos}/sdks/iPhoneOS16.5.sdk"
while (( $# )); do
    case "$1" in
        --source) source_file="${2:?Expected a source archive}"; shift 2 ;;
        --sdk) sdk="${2:?Expected an iPhoneOS SDK directory}"; shift 2 ;;
        *) echo "Usage: $0 [--source 7zip-$version.tar.gz] [--sdk /path/to/iPhoneOS.sdk]" >&2; exit 64 ;;
    esac
done
if [[ ! -d "$sdk/usr" ]]; then
    echo "Missing iPhoneOS SDK at $sdk" >&2
    exit 1
fi
sdk="$(cd "$sdk" && pwd)"
for tool in clang clang++ codesign gmake shasum tar; do
    command -v "$tool" >/dev/null || { echo "Missing build tool $tool" >&2; exit 1; }
done

out="$root/tmp/macws-archive-reader"
mkdir -p "$root/tmp"
work="$(mktemp -d "$root/tmp/.reader.XXXXXXXX")"
trap 'rm -rf "$work"' EXIT
share="$work/result/share/7zip"
reader="$work/result/bin/macpad-7zz"
mkdir -p "$share" "$work/result/bin"
archive="$share/7zip-$version.tar.gz"
if [[ -n "$source_file" ]]; then
    cp "$source_file" "$archive"
else
    curl --proto '=https' --proto-redir '=https' --retry 2 -fsSL "$url" -o "$archive"
fi
if [[ "$(shasum -a 256 <"$archive" | awk '{print $1}')" != "$digest" ]]; then
    echo "7-Zip source SHA-256 mismatch. Refusing to unpack." >&2
    exit 1
fi
tar -xzf "$archive" -C "$work"
src="$work/7zip-$version"
project="$src/CPP/7zip/Bundles/Alone2"
gmake -s -j4 -C "$project" -f ../../cmpl_mac_arm64.mak \
    MY_ARCH="-target arm64-apple-ios16.0 -isysroot \"$sdk\"" \
    O=b/ios CFLAGS_WARN_WALL="-Wall" CFLAGS_WARN=
install -m 0755 "$project/b/ios/7zz" "$reader"
codesign -f -s - --timestamp=none --pagesize 16384 \
    --identifier org.macwsguide.archive "$reader"
codesign --verify --strict "$reader"

# Ship the exact upstream source, all notices and our build instructions
# together with the independently executable reader.
cp "$src/DOC/"{License.txt,copying.txt,unRarLicense.txt} "$share/"
cp "$0" "$share/build_app_archive_reader.sh"
cat >"$share/README.txt" <<EOF
macpad-7zz is the standalone 7-Zip $version command line program built for iOS.
7-Zip Copyright (C) 1999-2026 Igor Pavlov.
See License.txt, copying.txt and unRarLicense.txt for distribution terms.
The unRAR code may not be used to develop a RAR (WinRAR) compatible archiver.

Unmodified source and SHA-256
$url
$digest  7zip-$version.tar.gz

To rebuild on macOS, copy this directory to a writable folder named misc.
With Apple clang, GNU make (gmake) and an iPhoneOS SDK, run from its parent

    bash misc/build_app_archive_reader.sh --source misc/7zip-$version.tar.gz --sdk /path/to/iPhoneOS.sdk

The output is tmp/macws-archive-reader alongside misc.
EOF

# Keep the previous build available until the complete replacement is ready.
if [[ -e "$out" ]]; then mv "$out" "$work/previous"; fi
if ! mv "$work/result" "$out"; then
    if [[ -d "$work/previous" ]]; then mv "$work/previous" "$out"; fi
    exit 1
fi
shasum -a 256 "$out/bin/macpad-7zz"
