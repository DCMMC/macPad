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

### Catalyst compute and Vulkan readback

The same captured kernel was loaded in three forms on the M2 iPad. Its
original iOS archive failed the Ventura library-format check. Repacking it
for `air64-apple-macosx13.0.0` admitted one function, but native AGX refused
the pipeline with `Target OS is incompatible.` The executable Catalyst
archive rebuilt for `air64-apple-ios16.0.0-macabi` satisfied both layers:

```text
AGX pipeline=created error=
AGX completion=4 readback=42 error=
```

The [Metal readback probe](metal_readback.m) dispatches the captured kernel
with one thread and checks the shared result after command-buffer completion.
The captured minimal iOS MTLB SHA-256 was
`c22389049f4c8c9c2f60f681fc8808cdbade56601008cd5de3cbef6f5a1e73c2`.
The Catalyst conversion SHA-256 was
`f44a4521c4b5def520c1330a848a7415a8ed1ea19692d3fc15e897d4bcf11ef0`.

The [Vulkan readback probe](vk_clear.c) then passed through the same released
Vulkan loader and MoltenVK. The [process-local replay](mvk_command_replay.m)
loads a Catalyst archive only for the byte-equal captured command source,
preserves the Metal method's retained return convention and forwards every
other request to the original method. The archive was rebuilt from the real
iPad compiler reply with all 30 AIR functions preserved. The iOS input and
Catalyst output SHA-256 values were
`9b6bf9d5b53e3eb0db4677d570d9af5ba6de368ad8ba9f30adaa583430447e10` and
`3ed65256ff5a8db78fa0d67912aae63392c489f6c86ef9eab71c5892099068b3`.

```text
MoltenVK command source replay: bytes=27930 functions=30 result=loaded
device=Apple M1 vendor=0x106b
vulkan buffer readback matched=1024/1024 value=0x42abf120
thermal-state=nominal raw=0 low-power=no battery-temp-centic=2919 virtual-temp-centic=2919 effective-temp-centic=2919 uptime=53744.563
```

Runtime-confirmed in `vulkan-clear-macabi-owned.log`. This exercises real
Vulkan command submission and native GPU execution. Dynamic MSL generated
from the game's shaders, image rendering, presentation, and gameplay input
still require their own witnesses.

### Source-to-Vulkan path without replay

The same Metal 3.0 source probe succeeded with the existing process-scoped
`MACWS_SYNTHETIC_MOBILE_USER=1` setting on uid 501. The source options now
carried the active MacPad `/var/folders/zz/macws_uid501` compiler cache path.
Compiler worker 67834 recorded the 28,130-byte MoltenVK request with
`cacheOffset=28056 adapted=1 cacheAdapter=1`. The unmodified compiler
reply `reply-67834-002-139995-cbf7dd92f1b6949e.bin` contained
`cmdFillBuffer31001.643.5air64-apple-ios19.0.0-macabi`. The MSL 2.3 and 2.4
controls still failed opening their separate module-cache output paths.

The original Vulkan probe was then rerun with the uid-501 setting and
stock MoltenVK source compilation, without the archive-replay code or a
compiler diagnostics marker. `vulkan-clear-synthetic-user.log` again
reported `vulkan buffer readback matched=1024/1024 value=0x42abf120`.
No change to MacPad's production compiler service was needed for this test.

To repeat either staged conversion, use `misc/repack_metallib_macabi.py`
with LLVM 15 and `--container-target macabi --target-triple
air64-apple-ios16.0.0-macabi --target-major 16 --target-minor 0`. The replay
sources are compiled with the Ventura SDK and `-mmacosx-version-min=13.0`.
For the Vulkan probe compile `vk_clear.c` with the Vulkan 1.4 headers and
`-Dmain=RunVulkanTrial`, and link its object with the Objective-C replay
under ARC and Foundation/Metal.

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

### Direct Steam CDN download on the iPad

The experimental downloader was built on the iPad from
[fresh-steamer](https://github.com/itchio/fresh-steamer) revision
`384b262158c8424e74f2ff4888b66effdd9272b2`, with anonymous login to the
public depots and per-endpoint connection retries. The Go 1.26.11 ARM64
toolchain and module archives were fetched by the iPad. The pinned module
checksums were retained. The available iOS installer and the previous
Steam library were left untouched.

Runtime-confirmed in `device-manifest-go.log`: the MacPad process timed out
in the HTTPS handshake for the Steam connection-manager list. Native iOS
curl also timed out on this API in a separate trial, while the Steam
content servers and Valve's runtime mirror remained reachable. The
development Mac obtained public depot manifests through Steam, and the
iPad ran a private cache reader that requested the actual game chunks
directly from the Steam CDN and checked each chunk's SHA-1 and checksum
before committing it to the download journal.

```text
cached depot 2347773 manifest 4380993310429599899
81/81 files, 100.0%
done, 0 bytes skipped as unchanged, 0 bytes reused from old files
```

The three public manifests together reported 71,088,487,146 uncompressed
bytes (about 66.2 GiB). The 305,704,048-byte Valve Steam Linux Runtime
archive also downloaded directly to the iPad, matched SHA-256
`12bbd6bbeab9749e6f147848cc7b7d745c308fa80d1a8835ca134ac4dcefb6d0`,
and supplied all 25 required runtime libraries.
Shared depot `2347774` also completed, at 12 of 12 files. The iPad
retrieved the much larger `2347770` manifest itself using a short-lived
request code obtained from Steam through the anonymous public session.
The downloader saved a resumable journal while that depot was in flight.

The CS2 ELF and `libtier0.so` from that device download matched the
manifest SHA-1 values independently. Runtime-confirmed in
`cs2-full-linux-depot-launch.log` with the same rebuilt ARM64 host:

```text
Loaded <game bin>/libengine2.so, got 0x280027b90
Loaded <game bin>/libvconcomm.so, got 0x28006c5e0
Loaded <game bin>/libtier0.so, got 0x280012490
Loaded libSDL3.so.0, got (nil)
Error: FATAL ERROR: Application unable to load gameinfo.gi file from directory "csgo"
Can't read 'csgo/gameinfo.gi'
cs2metal: fatal signal 11 in guest code, address 0
```

The paths are abbreviated. This was a raw ELF launch with the Linux
program depot alone. The shared content depot was still missing and the
upstream full-install launcher had not yet constructed its SDL shims.
The subsequent canonical `cs2metal shims` command generated the SDL,
Vulkan and Steam bridges with 1,302, seven and 41 exported functions,
respectively, against the downloaded Linux build and installed Steam.

### Guest SDL window creation

The x86-64 Linux [SDL guest probe](sdl_guest_probe.c) with its
[ELF entry point](sdl_guest_start.S) used the generated SDL shim to
initialize video and create an AppKit-backed window through the bundled
host SDL. The plain
400×240 window succeeded. The same probe with `SDL_WINDOW_VULKAN` initially
returned `SDL_CreateWindow: Failed to load Vulkan Portability library`.
The bundled SDL's executable contains the `SDL_VULKAN_LIBRARY` setting.
Setting it to the same absolute loader path as `CS2METAL_VULKAN_LOADER`
allowed SDL's internal Vulkan load to complete in the same process.

```text
SDL guest status=42
cs2metal: SDL bridge bound 1270 of 1302 functions
SDL_WINDOW ready 400x240
```

Runtime-confirmed in `sdl-guest-probe-vulkan-explicit.log`. The probe
verified the requested drawable size and pumped SDL events briefly before
destroying the window. The game can still exercise missing SDL functions,
dynamic renderer shaders and separate input paths.

The separate [Vulkan presentation guest](sdl_vulkan_guest.c) used
`SDL_CreateWindowWithProperties`, the same bridge entry as the game.
Runtime-confirmed in `sdl-vulkan-guest-v4.log`:

```text
cs2metal: vkCreateSwapchainKHR returned 0 (call 1)
cs2metal: swapchain made: window 400x240 points, 400x240 pixels, layer drawable 400x240 gravity resize filters nearest/nearest
cs2metal: vkAcquireNextImageKHR returned 0 (call 1)
cs2metal: vkQueueSubmit returned 0 (call 1)
cs2metal: vkQueuePresentKHR returned 0 (call 1)
cs2metal: vkQueueWaitIdle returned 0 (call 1)
SDL_VULKAN presented 400x240 image=0
```

The fullscreen MacPad workspace showed the entire green client area inside
the titled `MacPad Vulkan presentation control` window. The separate Host
capture was runtime-confirmed in `MacWSHost.log`:

```text
1796501909.882 rendered-drawable-snapshot written=YES bytes=11690968 size=2732x2048 pixel-format=80 status=4
```

The recovered 1280×960 JPEG decoded through its end marker and displayed
the expected green rectangle. This verifies the actual Host drawable for
the probe. The game's own rendering and physical input require separate
acceptance.

Thermal samples during bounded probes showed nominal thermal state. The
samples during early direct downloads and in the native Vulkan control
were 29.79 °C and 29.19 °C, respectively.

### Full installation and the first real graphics failure

After depot `2347770` returned `3035/3035 files, 100.0%`, the CS2Metal
installation baseline recorded 3,128 files and 71.1 GB in 21 seconds.
The iPad's thermal reader reported 35.50 °C and nominal state at the end
of hashing. The full launcher verified the baseline, created the real
game's SDL window and Vulkan swapchain, and acquired an image. The normal
local practice launch then lost the GPU device. Runtime-confirmed in
`cs2-offline-first.log`:

```text
cs2metal: vkCreateSwapchainKHR returned 0 (call 1)
cs2metal: vkAcquireNextImageKHR returned 0 (call 1)
[mvk-error] VK_ERROR_OUT_OF_DEVICE_MEMORY: Lost VkDevice after MTLCommandBuffer "vkQueueSubmit MTLCommandBuffer on Queue 0-0" execution failed (code 1): Internal Error (00000103:Internal Error)
cs2metal: vkAcquireNextImageKHR returned -4 (call 2)
```

The same Metal error reproduced with asynchronous pipelines disabled.
The command-buffer observer in `cs2-offline-agx.log` matched submit serial
2 to `MTLCommandBufferErrorDomain`, code 1, detail `00000103`.
The 1,344-byte command stream and 424-byte segment list had one translated
subtype-3 range at `0..0x338`, one unchanged range at `0x338..0x528`, and
the trailing type-5 signal. Their SHA-256 values, respectively, were
`722cad0faf7fbdc6b554ac9bb546df662435a9d0fe6e230d716c7e7fd3f5d84d`
and `0fab96263863f0b3da6fc9438227bbce67bdd05bf9fc8ec4a33d4ce7d7b6b0f1`.

The untouched range was a `0x1f0`-byte trailerless compute record with
opcode zero, core `0x1e8/0x1b8`, topology words `5/1`, zero bytes
`[0x1c8,0x1e0)`, and the three all-ones words at `0x1e0`.
The installed trailerless compute adapter admits opcode `4`; preserving
the opcode-zero record explains why only one of the two ranges was
translated. Whether this alone explains the hardware error requires a
scoped A/B run.

Three iOS-native controls on the same iPad used `AGXG14GDevice` and
completed with `status=4 error=nil`: regular compute, concurrent compute
and texture blit. Their subtype-3 cores all used `0x1d8/0x1a8` and put
the all-ones words at `0x1d0`. These controls corroborate the narrow core
layout adaptation. Each reference used a resource trailer and opcode `4`.

An isolated arm64 libmachook rebuilt from the checked-in source admitted only
the captured `5/1` opcode-zero trailerless topology when explicitly opted
into the existing opcode-zero policy. At the selector-0x1a adapter it used
the existing validated list walk and the existing `[0x1d0,0x1e0)` shrink,
retaining the opcode, every resource entry and the signal command. The
experimental host used its own staged loader and did not replace a shared
dylib. `cs2-offline-kcmd-b.log` then reported
`cs2metal: vkQueuePresentKHR returned 0 (call 1)` and loaded `libserver.so`
and `libclient.so`. Host snapshots before and after the first presentation
were entirely black and byte-identical. The 210-second run stopped at its
timeout with nominal temperature, approximately 29.4 °C.

The stalled process's two-second sample contained bundled SDL 3.4.16 UUID
`5402DE31-E0AD-3DAF-9A28-1C93D25440F8`, with frames at `+0x15e160`,
`+0x15d398`, `+0x15d7a8`, `+0x7086c`, `+0x6fa34`, and `+0x1692c8`.
Disassembly of this exact SDL image resolves the final call at `+0x1692c4`
to `_pthread_cond_wait`. As an audio isolation control, SDL's dummy driver
yielded `Sound Initialization: Finish, Device Sampling Rate: 44100`, then
the engine reported `Cannot create IPC pipe to Steam client process`.
This driver served only to measure the audio initialization boundary.

The MacPad Steam launcher started the real local Steam process. Launching
the isolated CS2 bundle with its Steam home then passed the IPC boundary
and reached app-730 networking and later texture allocation. The bundled
test used the ordinary Steam session and a local `-insecure` game launch.
`cs2-offline-steam-control.log` later aborted in
`_mtlValidateStrideTextureParameters:1843`:

```text
IOSurface texture: bytesPerRow (3840) must be greater or equal to (7680) bytes
```

The following bounded allocation trace matched the assertion to the plain
`MTLPixelFormatRG32Float` target. The relevant `cs2-offline-stride-control.log`
line was:

```text
#### MTL_TEX STRIDE-DIAG #6 desc=(pf=105 type=2 w=960 h=600 d=1 mips=1 arr=1 samples=1 storage=2 usage=0x5) selected=(bpe=4 fcc=0x42475241) surface=(0x16eead9d0 id=267 w=960 h=600 bpr=3840 bpe=4 fcc=0x42475241 planes=0 alloc=2310144)
```

The compatible allocator now uses CoreVideo's `2C0f` two-component float
layout and eight bytes per element for Metal format 105. This preserves the
render target's original descriptor and gives the surface the stride Metal
requires. No usable map pixels, gameplay input or physical sound had been
accepted at this point.

The corrected allocation reached local `de_dust2`. The engine logged
`Loading map "de_dust2"`, `CL:  Connected to 'loopback:1'` and
`CNetworkGameClient::OnSwitchLoopModeFinished( game : success )`.
The active scene showed two distinct Host drawable screenshots: the CS2
loading screen and the T/CT selection screen. Vulkan logged successful
present calls at least through call 128. The highest two loading intervals
contained 84 and 97 presents per ten-second reporting period, with
73.8 ms and 61.4 ms median intervals. These are loading measurements.

The window catalog matched the 1366×1024 `Counter-Strike 2` window to the
bundled process and its live AppInput socket. Host probes sent Return and
W and a pointer hover to that exact window. `SDL_PeepEvents` recorded mouse
motion (`0x400`), but the run supplied no key-dispatch or character-movement
acceptance. At map initialization, MoltenVK began reporting
`VK_ERROR_INITIALIZATION_FAILED` for render and compute pipelines with
`Compiler encountered an internal error.` The engine logged
`vkCreateGraphicsPipelines failed after 10 retries. Giving up.` The scoped
210-second test ended by timeout at 29.29 °C with nominal thermal state.

### Map pipeline controls

The low-quality control with Metal argument buffers disabled failed during
shader conversion. The fragment shader required arrays of 65,536 textures
and 2,048 samplers that could not be assigned direct Metal resource slots.
MoltenVK's argument-buffer path is required for this game workload.

The run with argument buffers retained, fast math disabled and shader
diagnostics enabled still failed. The source-stage compiler observer recorded
successful kind-13 Catalyst AIR replies, including the
`air64-apple-ios19.0.0-macabi` target. The later kind-1 reply
`reply-78404-030` began with `02000000-00000000-05000000`. A subsequent
run with the released driver and its ordinary fast-math setting reproduced
the following errors in `cs2-offline-pipeline-control.log`:

```text
[mvk-error] VK_ERROR_INITIALIZATION_FAILED: Compute pipeline compile failed (Error code 3):
Compiler encountered an internal error.
[mvk-error] VK_ERROR_INITIALIZATION_FAILED: Render pipeline compile failed (Error code 3):
Compiler encountered an internal error.
[mvk-error] VK_ERROR_OUT_OF_DEVICE_MEMORY: Lost VkDevice after MTLCommandBuffer "vkQueueSubmit MTLCommandBuffer on Queue 0-0" execution failed (code 1): Internal Error (00000102:Internal Error)
```

The final temperature of that run was 30.09 °C with nominal thermal state.
The compiler's error does not identify an unsupported instruction or
descriptor. Treat a GPU backend problem and a descriptor-encoding mismatch
as separate hypotheses until isolated controls distinguish them.

The pinned MoltenVK source already has two argument-buffer encoders.
`MVKDevice.mm` selects the Metal 3 path when its OS and GPU capability
checks pass. `MVKDescriptorSet.mm` otherwise uses a Metal argument encoder
and keeps argument buffers enabled. The rebuilt control selects the latter
path in one process and gives it a distinct Vulkan pipeline-cache UUID.
The Metal compiler on the development M1 Mac compiled a standalone compute
shader that dynamically indexes arrays of the same sizes used by the game.
The corresponding standalone iPad probes exited 137 before printing a
compiler result. They cannot establish support or rejection on the device.

The actual game did start with the rebuilt driver, and
`cs2-offline-encoder-control.log` confirmed both the selected encoder
and `vkCreateDevice returned 0`. The 1280×960 Host drawable showed CS2
loading. Three depth-only render pipelines failed with
`errorDomain=AGXMetal13_3 errorCode=3`. Pipelines 40 and 41 both used
`MainVs/MainPs`, zero color formats, Metal depth format 250, stencil
format 0, and one sample. Pipeline 40 failed and pipeline 41 returned a
real pipeline, so those descriptor fields and display names alone do not
distinguish the failing shaders. A compute pipeline also failed, followed
by GPU command error `00000102` and a guest signal 11. Temperature at the
end was 26.19 °C with nominal thermal state. Retaining the legacy encoder
therefore did not make this map playable.

The exact shader observer in `cs2-offline-exact-shader.log` identified the
compute module `d35c14da434414f8` with an `8×4×1` threadgroup, and
reproduced the first shadow pipeline failure with vertex module
`8a8651a55bd30a9b` and fragment module `cced53bc3a837b7a`. All three
private captures passed SPIRV-Tools validation for Vulkan 1.3 with
scalar block layout. The exact compute MSL also compiled into a real
pipeline on the development Mac. The failing compute and fragment modules
both contain `OpGroupNonUniformBitwiseOr`, translated to `simd_or` in
their captured MSL. This is a shared operation, not a confirmed cause.

A scoped MoltenVK build selected Depth32Float backing for Vulkan
`VK_FORMAT_D16_UNORM` across Metal descriptors. This reproduced the same
compute error and failed the same shader pair at depth format 252 instead
of 250. The driver also correctly rejected buffer-to-image copies whose
element width had changed. Runtime-confirmed in
`cs2-offline-depth32-control.log`; the run again ended at
`VK_ERROR_DEVICE_LOST`. This trial did not establish any valid format
substitution.

A second scoped driver lowered unsigned `simd_or` into per-bit
`simd_any` votes in three identified modules. The development M1 Mac
returned `ffffffff` for both implementations in two real 32-lane
subgroups, and compiled both forms of the game's compute MSL. On the M2
iPad, `cs2-offline-simd-or-control.log` confirmed that the driver rewrote
one reduction in the compute module and four each in two fragment
modules. The original compute module still failed, another rewritten
fragment module still failed, and the run again reached command error
`00000102`. The reduction alone does not explain the failures.

### GPU submission after the pipeline errors

The full IOGPU observer separately matched the command-buffer callback and
the error getter to submit serial 863, which reported
`MTLCommandBufferErrorDomain` code 1, detail `00000102`. The flight recorder
saved the complete 254,512-byte command stream and 44,288-byte list.
Their SHA-256 values are, respectively,
`cd1ddf0eb4ff13cb5de062c92601bc93f2229cd624c88fc990b2b2ae199e9376`
and `5d230fbf5e8bccf03cd6f5ee77a944199c7a62e891d1d387496d185e7f9ee6ec`.

The offline decoder validated one fragment with 142 vendor records and
two event ranges. Of the 142 vendor records, 137 had been translated.
Untranslated subtype-1 records 16, 19, 20 and 21 retained the macOS
`0x818/0x7e8` core and the preserved payload `+0x4d0=0xffff` covered by
the existing Stray-only rule. Record 40 retained the macOS subtype-2
`0x3f0/0x3c0` core. It passed the other subtype-2 anchors but had payload
words `+0x304=0x300` and `+0x308=2`. This is a submission-side
compatibility candidate alongside the earlier shader compile errors.

The next isolated arm64 candidate used the existing anchored layout
conversions for those observations while preserving the payload fields.
The actual game again reached local sign-on. The callback matched a new
error to serial 931. Its full 254,408-byte command stream held 141
normalized vendor records and one still-macOS subtype-2 record. The
remaining record again had `+0x304=0x300`, but now `+0x308=1`. All four
subtype-1 records missing in the earlier trial were accounted for. The
command error remained `00000102`, and the previously identified shader
compile failures were still present. The unmodified shared runtime was
used outside the isolated game.

The follow-up admitted both observed `+0x308` values with all other
subtype-2 checks unchanged. With this isolated candidate, the local
server sign-on succeeded and the game kept presenting after the earlier
failure point. The 1280×960 Host capture showed the Dust II Deathmatch
loading screen. A later capture was black even though the renderer still
reported presents. Sent Return and W records to the catalog-matched
window, without a visible movement or key-dispatch witness.

The run still failed. It contained repeated code-3 compute and render
pipeline errors and ended with `VK_ERROR_DEVICE_LOST` after
`00000103` and a guest signal 11. The callback for that final error had
`submitSerial=0`; the capture supplied no matching command payload.
Do not attribute the new error to a specific outstanding command record.
The endpoint reported nominal thermal state at 27.69 °C. The runner
restored the original staged hook and removed its diagnostic sentinel.

The repeated standalone probe exited 137 before reaching its output.
The known source-only control still compiled the exact 7,993-byte
compute source into a one-function Metal library on the iPad. A scoped
MoltenVK replay then compiled that source and called Metal's compute
pipeline API before returning the Vulkan device to CS2. The library
loaded with fast math enabled and disabled. Both fast-math-enabled
pipeline requests returned `AGXMetal13_3` code 3, with the default
threadgroup limit and with the game's limit of 32. Disabling fast math
still returned code 3 with the default limit. The deadline ended before
a fourth result. This independently reproduces the compute error before
map rendering, input, or a GPU command from the game can be involved.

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
