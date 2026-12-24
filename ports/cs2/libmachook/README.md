# Optional CS2 input and GPU hook

This six-file source delta covers the optional M2 game library. It includes
the ABI-10 button snapshots and fullscreen canvas identity. The ordinary
injected library has its own build. Updating it leaves this library unchanged.

For the Ventura 13.4 AGX override, the driver submits one to 32 entries
of 56 bytes each. The parser checks the count, stride and total size before
following the two callback blocks per entry. A callback owner or command
range can reside above 32 GiB of virtual address space. For such a range
the parser checks the entire span and required access against the current
Mach region. Mutable storage needs both read and write access. The older
in-range fast path and the resource and record checks remain in place.
See the [ABI observations and device trials](../../../docs/evidence/cs2-drawable-submit-20261225.md).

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

The manifest records all six before/after hashes, the prior signed artifact
and the new signed artifact. Verify those input and output hashes before
building. Do not apply individual historical GPU patches on top of this
complete profile. Additional input changes require updating this profile's
shared input files and sealed source hashes too.

`python3 -m unittest discover -s misc -p 'test_cs2_hook_profile.py'` checks
the patch inventory. With the pinned commit in local Git history it also
reconstructs and verifies each changed file. On macOS it compiles the
prepared parser and exercises real high-address mappings in an isolated
process, with synthetic compute commands and two callbacks referring to
one owner. It then reuses that owner for a wrapped render command. Both
the desktop and this optional profile must retain the second 0x18-byte
entry, finish at 0x838 and set the logical list length to 0x130. A mismatch
between the entry count and trailer size leaves both spans unchanged.
See the [device observations](../../../docs/evidence/windowserver-pf550-games-20261225.md).
The optional diagnostic `/tmp/macws_iogpu_error_diag` records bounded
mapping examples and at most one raw error snapshot per process. Keep
those files private. Production translation runs with this diagnostic off.

The tested Mac cross-build used Apple clang 17.0.0 (clang-1700.6.4.2), the
Theos iPhoneOS 16.5 SDK and Apple ld64. After building, copy the thin arm64
image to a new staging inode, run `misc/set_macos_version.py`, set its install
ID to `/usr/macOS/lib/libmachook.dylib`, and retain the baseline Substrate
load path `/Library/Frameworks/CydiaSubstrate.framework/CydiaSubstrate` for
this existing optional runtime. Preserve the installed library's identifier
and entitlement set. The December 25 M2 image uses the ad-hoc identifier
`org.macwsguide.macpad.cs2.compat`, no entitlements and 16-KiB code pages.
Verify the actual CodeDirectory page hashes. A changed compiler, revision
label or signature may change the binary hash even when the source matches.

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
