# CS2 native host bring-up on iPad14,5

2026-12-06 • iPadOS 16.0 (20A8372), Dopamine rootless, Ventura 13.4 (22F66).
The experiment used the existing MacPad chroot and app admission pipeline.
All experimental binaries and Wine state were staged separately from the
production runtime, existing Steam library and application preferences.

## Linux x86-64 execution

The standalone ARM64 host from [CS2Metal v0.1.16](https://github.com/jhenrique09/cs2metal/releases/tag/v0.1.16)
(source `516a6438ac8b43d7b0ee117e909dde88d945d367`) has Mach-O minimum
macOS 11.0. The release host UUID is `C92CA578-3F59-36EA-BA1F-4DE5A57F22B7`.
Target dyld nevertheless rejected its libc++ import
`__ZTINSt3__13pmr15memory_resourceE`, with the expected Ventura provider UUID
`54E8FBE1-DF0D-33A2-B8FA-356565C12929`.

The working source build uses FEX
`1c4f04b71a4d33091183fd7e1a2c09e6823d27fd` with CS2Metal's pinned AArchX
patch and [a downstream FEX compatibility patch](fexcore-ventura.patch).
The latter provides allocator-resource support for older libc++, Darwin
compare-and-wait and an anonymous zero-fill fallback for the macOS FEX port's
writable cache ranges. It is an experimental patch for this upstream revision.

The target passed a position-independent x86-64 Linux ELF that performed
arithmetic and a Linux `write` call, then exited 42. The unmodified launch
environment trapped in `pthread_jit_write_protect_np` during
`FEXCore::CPU::Dispatcher::EmitDispatcher()` in
`cs2metal-2026-12-06-024128.000.ips`. Enabling the MacPad fault-writing
variant along with the ordinary JIT adapter timed out. Enabling just the
ordinary adapter completed the guest:

```text
cs2metal: memory order: FEXCore's, in software
macws x86-64 ELF arithmetic and Linux write passed
ELF legacy JIT rc=42
```

These were process-scoped launches with `MACWS_JIT_MPROTECT_COMPAT=1` on
the successful run. The production runtime policy was left in place.

### Official executable and CRC capability

Valve permitted anonymous access to Linux depot 2347773, public manifest
`4380993310429599899`, from the development Mac. The downloaded official
`game/bin/linuxsteamrt64/cs2` was 155,548 bytes and matched the Valve manifest
SHA-1 `17bbe7faccf14a0b22497a6d34df9776c6567d61` on the iPad.
The rebuilt host inspected it successfully, then ran it through FEX. The
launcher printed:

```text
Launcher Error: A CPU that supports the SSE4.2 processor feature is required.
```

RE-confirmed in this ELF by its CPUID instruction sequence around `0xb900`
and in FEX `CPUID.cpp` where leaf 1 ECX bit 20 is derived from `SupportsCRC`.
Target inventory established the first key was missing and the legacy key
advertised CRC32:

```text
hw.optional.arm.FEAT_CRC32: unknown oid
hw.optional.armv8_crc32: 1
```

The [source change](cs2metal-darwin-crc.patch) consults the older key only when
the newer key does not exist. The [updated ELF probe](elf_probe.S) checks the
reported CPUID bit, executes an x86 CRC32C instruction, and checks the
independently computed result `0x09c50b11`. The rebuilt host ran this probe
on the development Mac and the target iPad, returning 42 on both. The
target's official CS2 executable then advanced past the CPU check and
produced the following expected error for the staged executable-only control:

```text
Launcher Error: Failed to load tier0
```

Its preceding dynamic-loader error was `libtier0.so` missing from the
probe directory. The production Steam library was not used by this run.

## Vulkan and Metal

The verified CS2Metal v0.1.16 ZIP supplied MoltenVK 1.4.3
(`E43B3B01-4D4F-3EF2-A5A1-87E54CE15D77`) and the Vulkan loader. Target
`vulkaninfo --summary` completed with `DRIVER_ID_MOLTENVK`. The guest-facing
device string was `Apple M1`. The physical device remains iPad14,5.

A separate Vulkan buffer-fill and readback control reached Metal pipeline
creation and failed before submission:

```text
[mvk-error] Could not compile command shaders (Error code 1):
This library format is not supported on this platform (or was built with an old version of the tools)
-[MTLComputePipelineDescriptorInternal setComputeFunction:withType:]:692: failed assertion `computeFunction must not be nil.'
```

RE-confirmed at MoltenVK revision
`5189f8de86ec365860f63bf1da736815cfaea5cd`,
`MVKCommandResourceFactory.mm` in `initMTLLibrary`. The failing operation
passes `_MVKStaticCmdShaderSource` to `newLibraryWithSource:options:error:`.
The reconstructed command source was 27,930 bytes, SHA-256
`0bf3563aa019c5399a27b088971028e3698c0ec185f7295dcd8e41011ea562de`.
The same library-format error occurred for that source and a minimal kernel
at Metal language versions 2.3, 2.4 and 3.0. The compiler separately rejected
language versions 3.1 and 3.2 as unknown.

Runtime-confirmed by compiler worker 62981. The kind-0xd requests for both
sources reached the service with a macOS Metal language setting but only a
working-directory option under the private probe directory. For example,
the minimal Metal 2.3 request's argument string was:

```text
-ffast-math -std=macos-metal2.3 --driver-mode=metal -x metal -working-directory "<private probe directory>"
```

The six successful compilation replies all contained an iOS archive header
`4d544c42010002000700008210000000` and target `air64-apple-ios16.0.0`.
The two source request sizes were 251 and 28,063 bytes when using the
`macos-metal2.x` token. The compatibility adapter's ordinary source route
requires a chroot module-cache argument, which was absent in these requests.
The observed compiler outputs locate the mismatch before Vulkan submission.
The session cleared its compiler diagnostics marker at the end of capture.

## Alternative Wine route and depot access

The Irz-Z Wine v0.1.0 Darwin library failed to load
`_os_sync_wait_on_address`. Building its ARM64 Mach-O components on the
Ventura SDK selected the source's existing ulock implementation. `wine
--version` printed `wine-11.10`. An isolated `en_US.UTF-8` run advanced past
the CoreFoundation locale crash. A separately started wineserver completed
the first file/mapping RPCs. Copying executable PE sections into anonymous
file-view pages and retaining the ordinary final RX transition removed the
file-backed protection errors. The next matched crash reports,
`wine-2026-12-06-023521.ips` and its `.000` pair, recorded
`EXC_GUARD / ILLEGAL_MOVE` in `server_init_process_done` → `mach_msg_send`.
Windows PE entry and x64 FEX through Wine remain unverified.

Valve's universal SteamCMD was obtained through its public package manifest.
The ARM64 client ran and rejected the staging filesystem as case-sensitive.
An isolated case-insensitive APFS sparse-image attach was attempted through
the chroot's hdiutil and returned `Device not configured`. It produced no mount.
The standalone ARM64 DepotDownloader got as far as creating its SteamKit
client on the iPad, where .NET failed with an access violation. On the
development Mac the same release acquired the official Linux depot manifest
and successfully fetched the selected executable. The full installation
requires the platform depot, shared content depots and Steam Linux Runtime
libraries.

Thermal samples during bounded probes showed nominal thermal state. The
latest sample during the official launcher and Metal-source controls was
29.50 °C. No game frame, gameplay input or performance result was recorded.

## Reproduce the host build

Apply `fexcore-ventura.patch` after the AArchX port as pinned by
`tools/fex-build.sh` in CS2Metal v0.1.16 and apply
`cs2metal-darwin-crc.patch` to CS2Metal itself. Build FEX with a recent CLT
SDK and `CMAKE_OSX_DEPLOYMENT_TARGET=13.0`, then set
`MACOSX_DEPLOYMENT_TARGET=13.0` and point `CS2METAL_FEX_DIR` at the root
holding `FEX/` and `build/` for `cargo build --release --locked -p
cs2metal`. Build the position-independent probe with:

```sh
clang --target=x86_64-unknown-linux-gnu -c elf_probe.S -o elf_probe.o
ld.lld -pie --no-dynamic-linker -z max-page-size=16384 -o elf_probe elf_probe.o
```

Use the normal MacPad application admission and `launchdchrootexec` for the
private staged host. Reuse the released guest glibc bundle and run
`cs2metal exec --glibc <guest-glibc> <elf-probe>` with the process-scoped
JIT setting above. The final device acceptance is a normal local practice
match with visible frames and input delivery.
