#!/bin/bash
set -euo pipefail

if [ "$#" -ne 2 ]; then
    printf 'Usage: %s SDL_CHECKOUT BUILD_DIRECTORY\n' "$0" >&2
    exit 64
fi

evidence=$(cd -- "$(dirname -- "$0")" && pwd)
repo=$(cd -- "$evidence/../../.." && pwd)
sdl=$(cd -- "$1" && pwd)
revision=fa2c02bb6e21974a89ea9824bc53c9932abe5f9c
if [ "$(git -C "$sdl" rev-parse HEAD)" != "$revision" ]; then
    printf 'Expected SDL release-3.4.16 at %s\n' "$revision" >&2
    exit 65
fi
mkdir -p -- "$2"
build=$(cd -- "$2" && pwd)

source=$(mktemp -d "$build/sdl-src.XXXXXXXX")
trap 'rm -rf -- "$source"' EXIT
git -C "$sdl" archive "$revision" | tar -xf - -C "$source"
cp "$evidence/macpad_sdl_audio.c" "$source/src/audio/macpad_sdl_audio.inc"
cp "$repo/include/macws_audio_bridge.h" "$source/src/audio/"
python3 - "$source/src/audio/SDL_audio.c" <<'PY'
import sys
from pathlib import Path

path = Path(sys.argv[1])
text = path.read_text()
changes = {
    "// Available audio drivers\n":
        '#if defined(SDL_PLATFORM_MACOS)\n'
        'extern AudioBootStrap MACPADAUDIO_bootstrap;\n'
        '#include "macpad_sdl_audio.inc"\n#endif\n\n// Available audio drivers\n',
    "    &DUMMYAUDIO_bootstrap,\n#endif\n":
        '    &DUMMYAUDIO_bootstrap,\n#endif\n'
        '#if defined(SDL_PLATFORM_MACOS)\n    &MACPADAUDIO_bootstrap,\n#endif\n',
}
for before, after in changes.items():
    if text.count(before) != 1:
        raise SystemExit("Unexpected SDL audio driver table")
    text = text.replace(before, after, 1)
path.write_text(text)
PY

cmake -S "$source" -B "$source/build" -G Ninja \
    -DCMAKE_BUILD_TYPE=Release -DCMAKE_OSX_ARCHITECTURES=arm64 \
    -DCMAKE_OSX_DEPLOYMENT_TARGET=11.0 -DSDL_FRAMEWORK=ON -DSDL_STATIC=OFF \
    -DSDL_TEST_LIBRARY=OFF -DSDL_TESTS=OFF -DSDL_EXAMPLES=OFF
cmake --build "$source/build" --parallel 8
install -m 0755 "$source/build/SDL3.framework/Versions/A/SDL3" "$build/SDL3.macpad"
ldid -S "$build/SDL3.macpad"
