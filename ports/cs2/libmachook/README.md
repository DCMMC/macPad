# Optional CS2 input hook source

This is the complete five-file source delta for the ABI-10 game-input hook
installed in the 2026-12-14 M2 trial. The GPU compatibility code is preserved
from the verified `9b46c83e` runtime; shared input source adds exact game button
snapshots. This source profile is separate from the default injected library.
It also preserves the exact CS2 fullscreen-canvas capability; omitting it
regresses native Host window selection during an input-only upgrade.

Prepare a clean disposable checkout of MacWSBootingGuide from the
`base_repository` URL at the full commit recorded by `manifest.json`
(`f5f2267`), then apply the complete patch. The sibling macPad repository has
different commit identities; its HEAD is not this profile's source base.

```bash
python3 ports/cs2/libmachook/prepare.py \
  --source /path/to/disposable/checkout --prepare-only
THEOS=/path/to/theos gmake -C /path/to/disposable/checkout/libmachook \
  -j4 ARCHS=arm64 FINALPACKAGE=1 STRIP=0 OPTFLAG=-O2 \
  THEOS_PACKAGE_SCHEME=rootless GO_EASY_ON_ME=1
```

The manifest records all five before/after hashes, the prior signed artifact
and the new signed artifact. Verify those input and output hashes before
building. Do not apply individual historical GPU patches on top of this
complete profile. Additional input changes require updating this profile's
shared input files and sealed source hashes too.

The tested Mac cross-build used Apple clang 17.0.0 (clang-1700.6.4.2), the
Theos iPhoneOS 16.5 SDK and Apple ld64. After building, copy the thin arm64
image to a new staging inode, run `misc/set_macos_version.py`, set its install
ID to `/usr/macOS/lib/libmachook.dylib`, and retain the baseline Substrate
load path `/Library/Frameworks/CydiaSubstrate.framework/CydiaSubstrate` for
this existing optional runtime. Sign the final staged image with the project
entitlements and 16-KiB code pages, then verify its actual CodeDirectory page
hashes. A changed compiler, revision label or signature may change the binary
hash even when the source matches.

`misc/install_game_input_artifacts.py` installs a manifest-verified prebuilt
Host/broker/optional-hook set on a prepared device. It requires inventoried
baseline hashes, verifies signatures, preserves rollback copies, and atomically
replaces each signed inode before restarting the broker/Host. It does not
replace MoltenVK or restart WindowServer. A build or an installation is not
physical pointer/game acceptance; see the dated evidence for actual witnesses
and remaining cold-start/GPU limits.

The rapid-click construction and independent pointer-disconnect watchdog
evidence are in
[`game-rapid-clicks-and-mouse-watchdog-20261214.md`](../../../docs/evidence/game-rapid-clicks-and-mouse-watchdog-20261214.md).
Synthetic endpoint counts and physical weapon behavior are separate witnesses.
