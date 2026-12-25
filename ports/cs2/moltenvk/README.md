# Optional CS2 MoltenVK source profile

This is the complete optional CS2 driver delta for December 25. It includes
the December 12 exact-source texture-view repair, 13 changed upstream source
files in total, three shader-control headers and a CMake change. Only the
optional CS2 runtime loads this library. The system Metal driver is unchanged.

Use a clean, disposable checkout of MoltenVK commit
`5189f8de86ec365860f63bf1da736815cfaea5cd`. Obtain that commit from the
[CS2Metal source/dependency history](https://github.com/jhenrique09/cs2metal)
used by v0.1.16. CMake's `ExternalRevisions` pins the dependency revisions.
Python 3, Git, CMake >=3.21, Ninja and an Apple macOS SDK are required.

```bash
python3 ports/cs2/moltenvk/prepare.py \
  --source /path/to/clean/MoltenVK --prepare-only
# Or prepare and build in one invocation:
python3 ports/cs2/moltenvk/prepare.py \
  --source /path/to/another/clean/MoltenVK --build /path/to/build
# Verify an already prepared source tree without changing it:
python3 ports/cs2/moltenvk/prepare.py \
  --source /path/to/prepared/MoltenVK --verify-only
```

Preparation verifies the upstream commit, clean worktree, every input file,
the complete patch hash and every output file. `manifest.json` records source
hashes and both signed artifact hashes. A different SDK, compiler or signature can
change the binary hash. Source verification alone cannot establish device
acceptance. The build uses arm64 and macOS deployment target 12.0, matching
the recorded source-key build. Set `CPM_SOURCE_CACHE` in the environment to
reuse a dependency cache. Build outputs stay outside this repository.

The CMake delta pins the pipeline cache revision to the existing deployed
value `425a911`. The shader converter and serialized cache format are unchanged
from that build. Revise this value when the cache ABI changes. Always use
`base_commit` and the file hashes to identify the source.

## Graphics regressions

The December 14 delta preserves write usage across render stages, updates
the correct auxiliary size slots for partial buffer-descriptor writes and
keeps the image alive until its synchronized presentation callback finishes.
The December 25 update retains the validated texture with the drawable
at acquisition. Descriptor reads reuse this texture until reacquisition.
Presentation retains the same pair before it makes the image available
again. An immediate acquisition detaches both objects. A queued acquisition
leaves the previous render target in place until handoff to its waiter.
Run the tests with a matching build on an Apple-silicon Mac with Metal.

```bash
python3 ports/cs2/moltenvk/replay.py \
  --source /path/to/prepared/MoltenVK --build /path/to/build
```

The two native replays collect declarations passed to Metal and blit
descriptor lengths back from the actual argument buffer. To use the signed
build, add `--library-dir /path/to/directory` containing the matching
`libMoltenVK.1.dylib`. The separate C++ test extracts the completion body
from `--source` and models detachment and fence waiters. It can also run
alone with `python3 ports/cs2/moltenvk/replay_present.py --source /path/to/prepared/MoltenVK`.
The Objective-C++ replay in `replay_drawable.py` exercises the prepared
accessors with a layer that retires its texture at presentation. It checks
retries, repeated descriptor reads, replacement, cleanup, headless access,
simultaneous initial lookups and two acquisitions queued behind a pending
present. It also extracts the driver's signaling helpers and `makeAvailable`.
Over 2,048 cycles it alternates presentation and abandonment with one to
three acquisitions, checking the order and lifetime of textures, drawables,
fences and semaphores. It takes the same `--source` argument. See the
[December 25 trials](../../../docs/evidence/cs2-drawable-submit-20261225.md)
and [older driver comparison](../../../docs/evidence/cs2-render-20261214.md)
for the limits of these checks.

For a local screen of previously captured frames, run
`swift ports/cs2/moltenvk/check_magenta.swift /path/to/captures/*.jpg`.
Review the flagged regions visually. The metric can also count valid colors
in menus and cannot detect every tint or a frame between captures.

The profile includes the staged shader compatibility baseline, resource
residency/encoder table changes, buffer-address lifetime repair, descriptor
copy repair and exact-source texture-view cache repair. Diagnostic controls
remain diagnostic; do not enable them as production prerequisites. Historical
one-change patches and native regressions remain under
[the evidence directory](../../../docs/evidence/ipad14-5-cs2-native-20261206/README.md).
Do not apply those individual patches on top of this complete profile.

This tool does not install binaries, alter Steam, launch games or change
jailbreak state. Deployment still requires a signed, trusted, atomically
published optional-runtime artifact and real visible-output/input acceptance.
No game assets, accounts or proprietary framework binaries are included.
