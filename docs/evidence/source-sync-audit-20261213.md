# Source synchronization audit — 2026-12-13

This checkpoint recovers previously uncommitted source, tests and diagnostic
utilities. Source recovery and successful compilation do not establish fresh
Settings, WeChat, MIDI or whole-game device acceptance.

## Recovered compatibility and packaging source

- Explicit C headers/module settings let the small daemons build with the
  available SDK/toolchain combination.
- Rootfs installation publishes separately signed arm64/arm64e Substrate
  dependencies and normalizes libmachook's dependency before signing.
- Settings extension preparation preserves the exact vnode path alias,
  verifies thin dependencies and refreshes live carrier hashes. The
  RunningBoard notify-state endpoint is a bounded launch diagnostic; its
  publication does not mean Settings has opened successfully.
- The exact Ventura SkyLight provider adapter uses interposition with
  UUID/instruction-checked original functions rather than shared-cache inline
  scanning. Its narrowly scoped callback repair is recovered porting work;
  new device/runtime acceptance has not been repeated during this audit.
- The exact WeChat 4.1.15 PartitionAlloc tool seals UUID, input hash, changed
  geometry and output text hash. The mmap adapter reserves real, aligned,
  non-overwriting VM intervals. Review added dyld image membership validation
  before inspecting a candidate AppEx header and removed an unused callback
  path lookup. The native regression calls the adapter with matching
  allocation shapes and unmapped candidate return-PC bases; it must reject
  them without touching those addresses.
- The signing fast path verifies executable code slots before trusting a
  stored CDHash. Runtime-only deployment now copies and compares both this
  verifier and its signing caller, avoiding a missing-helper deployment.
- Window-metrics diagnostic keys use the existing runtime-string adapter.
- The bindfs, MobileContainerManager and MIDI utilities are standalone
  diagnostics. They are not launch jobs, compatibility guarantees or fixes
  for an application merely because they compile.

## Complete optional MoltenVK source

The earlier `544aded` commit already contained the exact-source texture-view
repair and native reproducer under `docs/evidence`. That was real source,
not only a written report, but it did not capture the whole staged baseline
in one independently verifiable entry point.

[The source profile](../../ports/cs2/moltenvk/README.md) now captures all 13
modified tracked files and all three untracked shader-control headers from
the source-key runtime tree, relative to pinned upstream commit
`5189f8de86ec365860f63bf1da736815cfaea5cd`. The complete patch includes the
previous shader baseline and the lifetime/descriptor/encoder fixes. A JSON
manifest checks every before/after source hash; preparation rejects a dirty
or differently versioned upstream checkout. A fresh detached upstream
worktree accepted the complete patch and matched all 16 resulting source
hashes. One newly added log line's trailing whitespace was normalized; it
has no executable effect. The recorded deployed binary hash is provenance,
not a promise that another SDK/signature produces identical bytes.

Individual historical patches remain evidence for their respective changes.
Do not apply them on top of the complete profile. This source audit does not
add a new FPS, round-transition, official-server or cold-launch claim.

## Local validation

- Full Python suite before review: 701 tests, 14 skipped, passed.
- Final full suite including the native unknown-caller regression: 702 tests,
  14 skipped, passed.
- libmachook and MacWSCatalystLaunch: arm64 and arm64e compiled/linked using
  the local Theos/Apple linker.
- launchservicesd, macwsdisplayd, macwsinputd, macwsinteropd,
  macws-neofetch and macwsworkspacectl compiled/linked.
- Runtime-switch audit and native protocol validator passed; changed shell
  files passed `bash -n`.

Held mouse/touch shooting remains a separate follow-up. Neither this commit
nor a build pass claims that symptom is fixed.
