# Optional CS2 MoltenVK source profile

This directory contains the complete source delta for the December 12
source-key driver, rather than only the individual patches in the evidence
notes. It includes all 13 changed upstream files and the three previously
untracked shader-control headers. The source remains an optional research
profile; it does not replace the system Metal driver.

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
hashes and the previously deployed signed artifact hash. A different SDK,
compiler, generated Git revision or signature can change the binary hash;
source verification does not claim byte-identical binaries or device
acceptance. The build uses arm64 and macOS deployment target 12.0, matching
the recorded source-key build. Set `CPM_SOURCE_CACHE` in the environment to
reuse a dependency cache. Build outputs stay outside this repository.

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
