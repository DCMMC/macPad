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

### Native M2 compute control and CMAA2 trial

The native iPadOS control fed the same 7,993-byte `MainCs` Metal source
(SHA-256 `7ff1061c2e34552c4f0a3d8f2fa98fd5f3161c3ffbae60386d63e645fde353fc`)
to the iPad's `AGXG14GDevice`. The first attempts without the GPU
user-client entries from the project's native probe profile did not obtain a
device. With those entries, `native-capture.log` recorded real Metal 3.0
pipelines for both threadgroup limits:

```text
device=Apple M2 GPU command_source_bytes=7993
source=moltenvk language=0x30000 library=yes functions=1 error=
pipeline maxThreads=0 result=yes domain=- code=0 description=-
pipeline maxThreads=32 result=yes domain=- code=0 description=-
```

The macOS M1 control also created both pipelines. Together with the pre-map
MacPad replay, these results locate a compatibility failure in MacPad's
Metal path on this device. They leave the cause within that path open.

With the [Metal library export probe](../../../misc/ios_metal_library_export_probe.m)
set to Metal 3.0, native Metal serialized the real one-function library to
11,552 bytes (SHA-256
`3316bb6e3ad7fee0ef6bdf10a9731ecf894e919e16863460a2ff248acd8d35e4`).
The existing iPadOS external-compute probe loaded it and returned a real
`AGXG14GFamilyComputePipeline` with `error-code=0`, without submitting work.
The same native loader rejected the archive converted to the Mac Catalyst
container and `air64-apple-ios16.0.0-macabi`, citing `This library format is
not supported on this platform (or was built with an old version of the tools)`.
MacPad's macOS Metal loader accepted that same converted archive (SHA-256
`d8908fa561a57f905cf5bd7c57ca581c6434af7cc37bee84315c81889df6f549`).
In `macpad-archive-replay.log` a private MoltenVK build used the returned
`MainCs` function to request a real compute pipeline before Vulkan device
creation finished:

```text
MacPad archive replay: load=1 domain=- code=0 error=-
MacPad archive replay: compute=0 domain=AGXMetal13_3 code=3 error=Compiler encountered an internal error
cs2metal: vkCreateDevice returned 0
```

Changing the source compiler or target version alone did not produce a
usable pipeline. The archive conversion still changes the AIR target and
container, and this experiment does not identify which MacPad codegen
input or backend behavior requires adaptation.

A second replay replaced the full game with the existing Vulkan buffer
readback probe and the installed libmachook. `macpad-archive-vulkan-probe.log`
recorded the same `MacPad archive replay: compute=0 domain=AGXMetal13_3 code=3`
failure, then `vulkan buffer readback matched=1024/1024 value=0x42abf120`.
The `macpad-compiler-new.log` trace saw the same 9,184-byte kind-1 request
enter three compiler workers (49263–49265), with request hash
`42fb4d34012984f1` and no corresponding reply in this observer. The raw
request SHA-256 was
`5e882e9bd5c5107bd2b8601eb0f5a8973174916715ccb4e0bd7fe82f245e1536`.
It contains `MainCs` AIR targeting `air64-apple-ios16.0.0-macabi`.
The absence of a reply in this observer does not distinguish a worker
failure from an unobserved reply path. The exact cached macOS images are
`AGXMetal13_3` UUID `727C250E-554D-3921-A5B3-48DAE6195B79` and
`AGXCompilerCore` UUID `06D0220B-1AAF-31C7-9336-4C6FC22A375B`.

A native iPadOS control renamed only the entry point to `MainCsControl`
so an earlier pipeline cache entry could not satisfy the request. The
native worker accepted a kind-1 input beginning
`00000086-0104c604-d0000000-24000000`, and its 5,760-byte reply began
`03000000-00000000-02000000-00000000-14080000-00000000`. The native and
MacPad request captures both contain AIR, but differ in envelope offsets
and bitcode encoding. In particular, the native payload starts with the
raw LLVM bitcode signature at `+0x118`. The replay's payload at `+0x120`
is an LLVM wrapper around that encoding. These observations are candidates
for controlled comparison, without evidence that any single field explains
the failure.

The on-device Apple LLVM reader parsed both the original AIR and the
LLVM-15-converted AIR with `status=0` and `error=nil`. The same Apple LLVM
then rewrote the original module's target to `air64-apple-ios16.0.0-macabi`.
The archive rebuilt around that module (SHA-256
`cfecab82e398b49ef784ed6b1f99049cbb2e8edfd243168775eb680540c1826d`)
also loaded, and the same Vulkan probe again returned code 3 while its
buffer readback passed. In `macpad-apple-writer-compiler.log` the request
shrank to 8,800 bytes and retained the `e0000000` envelope field. This
rules out the use of the external LLVM writer as a necessary condition for
the observed failure. The compiler's actual rejection has not been traced.

### Bit-mask iteration control

With the same MacPad Vulkan readback probe, an ordinary compute shader, a
shader using the captured CS2 argument-buffer layout, and a shader computing
only the subgroup OR and storing its mask all created real pipelines. Each
also returned a kind-1 compiler reply despite using the same `e0000000`
envelope field as the failing request. The full compute shader still failed
after initializing its two loop-carried booleans. A reduced shader retaining
the data-dependent `ctz(mask)` and `mask &= mask - 1` loop failed both with
the subgroup OR and with the original per-lane mask.

For the full `MainCs` shader, replacing only the outer bit-mask walk with
an ascending 32-bit scan succeeded (`macpad-fixed-vulkan-probe.log`):

```text
MacPad archive replay: load=1 domain=- code=0 error=-
MacPad archive replay: compute=1 domain=- code=0 error=-
vulkan buffer readback matched=1024/1024 value=0x42abf120
```

The scan visits exactly the set bits in the original order and retains the
per-bit conditions and output writes. A separate GPU readback compared both
full kernels with a CPU reference on the M2 iPad's native Metal and on the
development M1 Mac. All 32 lanes matched for each of six masks, including
zero, the high bit, a sparse combination, and all bits set. This is a
compute-output witness. The fragment variants still require visual validation.

An isolated MoltenVK build applied the scan to the exact SPIR-V/MSL pair for
`d35c14da434414f8` and to the four matching loops of fragment module
`cced53bc3a837b7a`. The stock game exercised both rewrites in
`mask-scan-game.ne81fDol`. That run logged no compute-pipeline error. It
reported four render-pipeline errors across fragment modules
`98edf34e07a7066c`, `7dcf97c5ea061d05`, and `56c208b6faf12dd5`, then
`VK_ERROR_DEVICE_LOST` with command error `00000102`. All three modules
contain four instances of the same mask iteration shape. The run stayed
nominal, from 23.79 °C to 24.59 °C. No gameplay interval was scored.

The next build also scanned those three fragment modules. The four prior
render failures disappeared from the 2× MSAA run. Vulkan then lost the
device with `00000102`, and four different fragment modules failed on
depth/stencil format 260. The identical driver with CMAA2 and FSR `2` again
passed the earlier modules. It reached four new code-3 render failures on
format 260 with one sample, followed by a guest signal 11. This makes 2× MSAA
unnecessary for the later failure. Each of the eight newly captured
fragment modules also uses the data-dependent mask walk. The endpoints
reported nominal thermal state at 25.50 °C and 26.59 °C, respectively.

### Compute resource registration abort

An isolated driver with all eight additional fragment rewrites used the
same 960×600 CMAA2 profile (`mask-late-cmaa2-submit.oxc0o3DF`). Two
more previously failing modules exercised the rewrite. Both code-3
render errors in this run named the same new fragment module,
`86ca51a3995fa024`, with vertex module `68a6bc2f4efbc8f4`, one
sample, and depth/stencil format 260. The captured fragment contains one
more data-dependent bit-mask walk.

The process then aborted with `Attempt to use unknown class`, with no
matching GPU command error captured in that run. The faulting thread in
`cs2-2026-12-06-210017.ips` went through `_objc_fatal`,
`lookUpImpOrForward`, and `_objc_msgSend_uncached` from
`AGXMetal13_3+0x2430ac` (`ContextCommon::useResourcesCommon`).
Its callers were `AGXMetal13_3+0x252fa8`
(`-[AGXG13GFamilyComputeContext useResources:count:usage:]`) and
`libMoltenVK.mask-late.dylib+0x2e178`
(`MVKMetalComputeCommandEncoderState::prepareComputeDispatch`).
This places the abort at resource registration during compute encoding.
The report does not establish where the resource became invalid. The
device was nominal at 27.59 °C at cleanup.

Keeping the same driver, the next control set
`MVK_CONFIG_DEFER_SHADER_WRITE=0`, allocating writable textures at
creation instead of replacing them on their first storage use. The
`mask-late-nodefer.MRtfK2wP` run did not reproduce the unknown-class
abort. It still logged two format-260 render pipeline errors, then
`Lost VkDevice` with `00000102` and a guest signal 11. The reported
temperature rose from 27.69 °C to 28.19 °C and remained nominal.
The control establishes that the game can lose its GPU device with
deferred shader-write allocation disabled. It does not establish the
cause of the earlier Objective-C abort.

A separate build added the exact scan rewrite for `86ca51a3995fa024`
while keeping deferred allocation disabled. `mask-final-nodefer.iwAtiCRZ`
logged the new rewrite and no further failure naming that module. Other
format-260 render pipelines still returned code 3, including fragment
modules `71132c5e8434d893` and `778d380acd4a3791`. MoltenVK again
reported `00000102`, followed by `vkAcquireNextImageKHR returned -4` and
a guest signal 11. The device stayed nominal from 28.29 °C to 28.89 °C.

With the existing IOGPU observer enabled, the same isolated driver
produced `mask-final-observed.jsiXr3Ox`. The completion callback and the
NSError getter agreed on `submitSerial=992 fixed=136 code=1` with
`Internal Error (00000102:Internal Error)`. The flight recorder saved the
complete 248,344-byte command stream and 45,568-byte segment list, with
SHA-256 hashes
`d1f4bf72f40c8be8aa2da8608e0e677c2f4448698d90f765f63c1a7f59fcff8a`
and `583a31e5de0b437e3e898fb9b536ccb3ba26947439c3602ef486cfb1d537c716`.
The decoder validated 140 vendor records and two event ranges. All 29
subtype-3 records and 107 of 111 subtype-1 records use the translated
layout. Subtype-1 records 16, 19, 20 and 21 retain the macOS
`0x818/0x7e8` layout and `+0x4d0=0xffff` seen in submit 863. No
unconverted subtype-2 record was present in this submission. The run
ended at 29.19 °C with nominal thermal state.

The next control combined the same MoltenVK build and texture setting
with the previously staged, CS2-only command-layout adapter. It kept
the observed subtype-1 payload intact while moving it from macOS
`+0x4d0` to native `+0x4b0`. In
`mask-final-normalized.d7gTl27Y`, the observer recorded successful
game command-buffer completions past the previous failure, including
`submitSerial=1001 fixed=146` and `submitSerial=1974 fixed=142`.
The game reached Vulkan present call 512 and the 190-second deadline
without another observed device loss. The real Host drawable first
showed the loading screen and later showed black, even as submissions
continued. Six render pipeline failures still reported code 3. This
run supplies a submission-side improvement, with map rendering and
input acceptance still pending. It stayed nominal from 29.00 °C to
29.29 °C and restored the staged shim and video settings on exit.

### Swapchain readback control

An eight-frame diagnostic added a Metal blit readback before presenting.
On the second sampled drawable (`mask-readback-normalized.CtsTGKgs`,
frame 2), the present command buffer completed with status 5 and all
nine output words retained the `a5a5a5a5` sentinel. The error was
`00000103` on the queue-present command buffer, with
`submitSerial=100 fixed=0`. The capture contains 816 command bytes and
288 list bytes. The leading range spans `0..0x108` and contains eleven
0x18-byte type-6 events. A macOS-layout subtype-3 record
(`0x1e8/0x1b8`) follows at `0x108..0x318`, then one type-5 event.
The runtime and offline fragment parsers currently bound any event
range to `0x30`, so neither accepted this list. The diagnostic added a
new failing submit and yielded no pixel content. The original black
frame remains unexplained by this trial.

A follow-up sampled the drawable's linear BGRA IOSurface from the CPU
after the present command completed. It added no encoder and used
`kIOSurfaceLockReadOnly | kIOSurfaceLockAvoidSync`. In
`mask-cpuread-normalized.cG0sJG7K`, frames 2, 32, 96, 232, 272 and
384 reported command status 4 and lock result `0xe00002cc`
(`kIOReturnCannotLock`). None of those samples read any pixels.
The run reached its deadline while the GPU still completed command
buffers, including `submitSerial=1957 fixed=132`. The reported
temperature stayed nominal, from 29.00 °C to 29.50 °C.

Adding exact source-checked scans for four later fragment modules
removed the reobserved failures for `421065dafe73fa38`,
`aa776fa7bf214948`, and `71132c5e8434d893` in
`mask-tail-normalized.LxuGp7qk`. Other single-sample format-260
pipelines still returned code 3. The Host displayed a very dim
first-half team overlay without a usable world view. The run later
lost the device with `00000103`, with `submitSerial=0` in both the
callback and the error getter. The captured adjacent submissions
cannot be assigned to that error. The run ended at 30.19 °C with
nominal thermal state.

The same driver using its legacy Metal argument encoders reached the
test deadline (`mask-tail-legacy.jVPTnnCt`). There were nine render
pipeline failures, zero compute pipeline failures, and no logged device
loss. The late Host drawable remained black. The endpoint stayed
nominal, 30.29 °C to 30.59 °C. This rules out the direct Metal 3
argument encoder as a necessary condition for the black output in this
profile. The readback probe was off for that run.

Keeping the same legacy-encoder build and CMAA2 profile, a follow-up
changed only `videocfg_fsr_detail` from 2 to 0
(`mask-tail-legacy-fsr-off.JuUKIgNC`). It reached the deadline with
four render pipeline failures, zero compute pipeline failures and no
logged device loss. The late capture was taken after the deadline and
showed the desktop, so it supplies no in-map rendering evidence. The
run stayed nominal from 30.09 °C to 30.39 °C. Cleanup verified the
baseline 960×600, 2× MSAA and FSR 2 profile, the original staged hook
hash, and the absence of the game process and diagnostic markers.

### Anti-aliasing control

The isolated anti-aliasing trial kept 960×600 and FSR setting `2`, changed
only the saved anti-aliasing settings from 2× MSAA to CMAA2, and restored
the original settings on exit. Vulkan traced single-sample 960×600 targets
and 643×402 copies. A fresh 1280×960 Host snapshot showed the T/CT selection
screen. The highest ten-second period in this run had 90 Vulkan presents
with a 968.3 ms p99 submit interval. Render and compute pipeline creation
still returned code 3. The engine subsequently logged
`cs2metal: fatal signal 11 in guest code`, then exited. The device stayed
nominal, from 23.29 °C at launch to 24.19 °C at cleanup. There is still no
scored gameplay interval or valid comparison with MacBook FPS.

### First-person Dust II and FEX write scopes

The target was Steam App ID `730`, using Valve's Linux
`game/bin/linuxsteamrt64/cs2`. The local practice launch selected Dust II
with `+game_type 0 +game_mode 0 +map de_dust2`.

In `map-structural.8qcwMS0l`, the IOGPU callback and error getter both
identified submit `1043` for error `00000102`. The capture contains
290,440 command bytes and 72,320 list bytes. Of 156 records, record 46
at flattened command offset `0x100f0` was the sole untranslated
macOS-layout subtype-2 record. It had span `0x418`, `+0x304 = 0x300`,
and `+0x308 = 0`, and retained the structural and zero-hole anchors
used by the existing experimental translator. The CS2 capture profile
accepted `+0x308` values 1 and 2 at this point. A staged candidate
accepted 0 under the same process, layout and field checks.

In `map-submit-1043.6weiFXLq`, the 960×600 CMAA2/FSR-off practice run
produced a fresh 1280×960 Host capture of first-person Dust II. The
buildings, floor, hands, teammate indicators and HUD were visible. The
P2000 appeared as a black silhouette. The game HUD reported about
7 average FPS. Later ten-second periods recorded 59–62 Vulkan presents.
The game subsequently lost the device with `00000103`, `submitSerial=0`.
The nearby captured submissions did not establish the failing record.
Temperature went from 28.69 °C to 29.69 °C, both nominal. The staged
subtype-2 change is an ABI experiment pending broader validation.

The optional [FEX write-scope patch](fexcore-write-scope.patch) limits
executable-memory write access to copying and flushing completed blocks
and patching resolved exit links under the existing locks. The FEX
emitter already writes to a non-executable scratch buffer. The resulting
host passed the SSE4.2 CRC/ELF probe with exit 42 on the development M1
Mac and the iPad14,5. The legacy MacPad W^X mode was retained.

With the narrower scopes, `map-write-scope.GCJHS8Yf` logged 147–155
Vulkan presents in later ten-second periods at 101–110 ms p99, then
lost the device with `00000103`, `submitSerial=0`. An additional run
(`map-write-direct.aIIMWz9L`) with the GPU callback diagnostics off
and the direct producer enabled reached 196–198 presents per ten seconds
before later periods of 162–181, followed by the same device-loss code.
The render thread reached `VKRenderThread 100%` in the later periods.
The latter run remained nominal from 27.19 °C to 28.09 °C. These are
Vulkan submission counts. Host cadence and movement remain unscored.

The `map-write-scope.GCJHS8Yf` callback dumped the failing storage
before invoking the original handler. Its `+0x28/30/38` values were
`0x787600000/0x787685420/0x787700000` and its segment list occupied
`0x1d820` bytes. That is `0x85420` command bytes in a `0x100000`
allocation. The inspector in `libmachook/mac_hooks.m` continues past
descriptors over `0x80000` before opening a recorder token or applying
translation. This accounts for the missing serial on that callback.

Turning off deferred graphics pipelines (`map-sync-pipelines.iKJzbQZg`)
gave host captures that remained on the loading screen and reached the
seven-minute deadline. The game still logged Metal render pipeline code 3.
MacPad imported 93 exact-PID direct frames in one captured interval and
submitted zero of them directly. The visible loading-screen frames cannot
be scored as gameplay, and the input broker's two W events in that interval
do not establish movement. Temperature stayed nominal.

### Larger command batches and completed game pixels

A structurally checked shader scan accepted all ten masks of the 397-KiB
fragment module `53d105079f8b4a6f` after raising the isolated converter's
input bound from 256 to 512 KiB. The driver (`map-mask-512.4VaoLj6F`)
logged the applied scan and again lost the device with `00000103` and
`submitSerial=0`. That second callback showed `0x89ef0` command bytes
in a `0x100000` allocation, with `0x1c4e0` segment bytes.

In `map-kcmd-large.JZlVXdWh`, the same driver and FEX build used a staged
inspector accepting the observed 1-MiB allocation class for the CS2 test
process. The run reached its seven-minute deadline with no IOGPU callback
errors and periods of 146–171 Vulkan presents per ten seconds. The sampled
Host frames were black. Temperature stayed nominal at 23.19 °C to 22.89 °C.

An optional forward compactor moves only each record and the intervening
bytes while applying the same size and range adjustments. The existing
23 focused ABI tests passed on the staged source. A local 360-record replay
assembled from the exact Weather fixture produced identical command bytes,
list bytes and record counts. The median in-process replay time on the
development Mac fell from 5.046 ms to 0.115 ms over 30 paired samples.
Absolute timings include the replay harness and do not measure the iPad.

The compactor with direct production enabled (`map-kcmd-linear-direct.twsgoEZW`)
reached the seven-minute deadline with no IOGPU callback errors. A completed
drawable, sequence 1225 at 1366×1024, showed first-person Dust II with a
textured P2000, hands, walls and HUD. The same run's Host captures still
showed the loading screen. Host logged `capability=NO` and
`heartbeat-window=0` with the correct producer sequence advancing. One
test interval reported two key events at the SDL pump, with 12.17 ms
event age. This did not establish on-screen movement. In the later periods,
the game recorded 184–214 Vulkan presents per ten seconds. Temperature
remained nominal from 22.59 °C to 23.69 °C. Metal pipeline errors remain.

### Visible gameplay through the exact fullscreen window

The [staged gameplay patch](cs2-gameplay-bringup.patch) adds the existing
fullscreen canvas capability for the exact `local.cs2metal.macpad` bundle
and `cs2` executable. It leaves the Host's independent focus, geometry,
heartbeat and completed-drawable requirements in force. In
`map-cs2-canvas.DcXC7Lal`, the Host recorded
`catalyst-drawable presented pid=87615 surface=258 sequence=500 size=1366x1024 status=4 error=nil`,
then `authoritative=YES` with window 87 and the matched producer size.
Two rendered Host captures before and after a 0.8-second W hold show the
player moving toward the Dust II archway. The P2000 material is visible
in both. SDL reported two key events in the corresponding run interval.

Six exact-PID Host samples at 960×600, CMAA2 and FSR off measured
16.71, 19.01, 17.69, 17.56, 17.68 and 18.44 average visible FPS.
The 19.01-FPS interval counted 255 unique presented frames over a
13.36-second span, with 108.40 ms p99 and a corresponding 9.23 FPS
1% low. The slower intervals include the initial map transition and
shader compilation. This validates first-person display and keyboard
movement in local practice. Physical mouse capture and full material
coverage still need testing. The runtime experiment remains staged.

### Queue offload and rendering profile (2026-12-07)

With the same video configuration, `MVK_CONFIG_SYNCHRONOUS_QUEUE_SUBMITS=0`
moved encoding off `VKRenderThread`. In `map-cs2-async-submit.nXHYDWr0`,
the Host scored 18.65, 17.85 and 24.59 FPS. The best interval contained
329 unique visible frames, with a 17.13 FPS 1% low by the same p99
calculation. The coincident Host capture shows Dust II mid doors, the
weapon and the HUD. Some material defects remain, including a black
section of the truck model. Temperature was nominal, 23.19–23.29 °C.
The engine later reached 278 Vulkan presents per ten seconds, without a
coincident scored Host interval at that rate.

The FSR setting 3 control reached 18.0 visible FPS in the first exact-PID
interval and 187–196 Vulkan presents per ten seconds after warm-up. Its
temperature was nominal at 23.50–23.69 °C. The separate instrumented
queue-offload run (`map-cs2-submit-profile.ycHS5mzP`) reported 21.282 ms
per Vulkan submit encoding interval and 11.839 ms per GPU command buffer.
These averages have different denominators and must not be added as a
frame time. A 16-ms guest-thread sampler attributed 22.2% of its 13,580
samples to `_kernelrpc_mach_vm_protect_trap`, mostly on `main`. Native
MoltenVK worker threads are outside that sampler. The ordinary W^X adapter
passed the CRC/ELF probe with exit 42. A separate page-fault write control
reached 34 successful write faults and 32 restores, then timed out.

A source-checked experiment relocated the final discard operation while
retaining each original predicate. The driver logged the change for four
fragment modules, including `a24f1551a7f2ffe0` and `26a34f78cc3dd1c6`.
All four still had render pipeline failures in the reported run. The
result does not support moving discard as a general shader fix.

Deferred Metal command buffer prefilling reached 22.00 visible FPS with
17.13 FPS 1% low at 960×600. An independent 720×480 control with queue
offload, CMAA2 and FSR disabled reached 20.95 visible FPS with 8.57 FPS
1% low. The upstream low preset at 960×600 with FSR held off reached
21.53 visible FPS in its best sampled interval. Disabling fast math did
not resolve the repeated `a24f1551a7f2ffe0` and `bfbb755363760af1`
pipeline errors. All these runs stayed in nominal thermal state.

The [MoltenVK encoding profiler](moltenvk-encode-profile.patch) adds
opt-in aggregate timing to revision `5189f8de86ec365860f63bf1da736815cfaea5cd`.
`MACWS_MVK_ENCODE_PROFILE=1` reports after 1,200 command buffers per
encoding thread. `MACWS_MVK_DRAW_STAGES=1` breaks down draw-state work
after 50,000 draws. The first profile (`map-cs2-encode-profile.EoXdjTp0`)
included the following steady interval:

```text
MacPad encode profile buffers=1200 commands=1582697 total_ms=12393.84 render_passes=55380 render_pass_ms=1061.82 draws=237956 draw_state_ms=10497.50
```

Draw-state work occupied about 85% of sampled encoding time in this
interval. Render-pass setup took about 9%. The measurement includes
clock-read overhead, and each aggregate is per encoding thread.

The next profile (`map-cs2-state-profile.0pYMNs39`) reported the following
draw-state breakdown. Fragment stage resource binding consumed about
83% of the instrumented draw-state time in this sample. Fixed-function
state and the final residency calls were each under 0.2%.

```text
MacPad draw stages draws=50000 state_ms=2.42 vertex_ms=494.22 fragment_ms=2497.07 residency_ms=3.55
```

The fast-math-off control reached 23.67 visible FPS and 19.99 FPS 1% low
over its best sampled interval.

### Repeated Metal resource residency checks

The fragment-binding breakdown in `map-cs2-resource-profile.5Q6O91Ov`
located the bulk of fragment CPU time inside the descriptor operation
loop. Neither binding the argument buffers themselves nor scanning
GPU-addressable buffers accounted for that interval:

```text
MacPad fragment bindings draws=50000 operations=241972 address_scans=0 set_ms=0.79 ops_ms=1601.69 address_ms=0.32 implicit_ms=0.90
```

The [residency patch](moltenvk-resource-residency.patch) reuses the active
Metal encoder's existing resource-usage record. It avoids reacquiring
the live-list lock only when the exact resource pointer already has
coverage for the requested stages and access. New resources and usage
upgrades still take the live-list lock before sending or upgrading the
Metal residency declaration. MoltenVK clears the record when it resets
the encoder, so subsequent encoders declare their resources again.

On Dust II with 960×600, CMAA2, FSR off and queue offload held constant,
`map-cs2-residency-covered.cZN6OLeU` recorded these Host intervals:

| Window | Visible FPS | 1% low from p99 | Unique frames |
| --- | ---: | ---: | ---: |
| 1796576737 | 15.75 | 8.00 | 262 |
| 1796576771 | 20.50 | 11.99 | 275 |
| 1796576800 | 29.48 | 19.99 | 397 |
| 1796576830 | 28.34 | 19.99 | 380 |

The run includes a Host capture of the map, a P2000, another player
model, and the HUD. The last profiles followed exact-window `W` reports
from the Host input probe. Late draw aggregates in this test included:

```text
MacPad fragment bindings draws=50000 operations=245362 address_scans=0 set_ms=0.73 ops_ms=1146.21 address_ms=0.27 implicit_ms=0.84
```

The matched operation counts provide a CPU comparison.
The instrumented runs cover different gameplay intervals, so the peak
FPS difference is only an observed improvement. The device stayed
nominal from 22.09 to 22.89 °C. No IOGPU completion error was logged
in this run. Render pipeline creation still produced Metal compiler
error 3, so full material coverage and the 40-FPS target remain open.

An encoder-local direct-mapped cache was tested separately in
`map-cs2-residency-cache.uSE1jEeM`. It memoized successful coverage
queries and fell back to the same residency map for every other query.
At the same settings, the four Host intervals averaged 28.92, 33.92,
33.19 and 24.24 FPS. The 33.92-FPS interval counted 455 unique frames
with a 26.65 FPS 1% low. A contemporaneous view toward the Terrorist
spawn clearly showed the map, weapon equipment and HUD. The device
stayed nominal from 22.19 to 23.00 °C. Different in-map views and
rounds caused different workloads. The fastest window alone does not
establish an independent cache speedup.

A descriptor-rebind control reused residency tracking only for the
same bound descriptor set and exact pipeline layout, with mutable and
push descriptors excluded and implicit-buffer invalidation preserved.
It reached 24.72 average visible FPS at best and 19.99 FPS 1% low in
`map-cs2-static-rebind.LESsKkZL`. The test stayed nominal, from
23.09 to 23.59 °C. It reproduced the material pipeline failure:

```text
MacPad MoltenVK render failure: vs=ddfa1eed31d2013a fs=a24f1551a7f2ffe0 depth=260 stencil=260 samples=1
MacPad MoltenVK render failure: vs=7e78c2da1ec4892e fs=bfbb755363760af1 depth=260 stencil=260 samples=1
```

An all-stage Metal size-optimization control aborted before map load
with `computeFunction must not be nil` in
`map-cs2-size-profile.mS0mho3X`. That result applies to the full
compile-options change.

A fragment-only control kept compute and vertex library options at their
defaults. In `map-cs2-fragment-size.XRNcRlas`, the Host recorded 781
distinct sequences at 53.79 FPS, but the matching screenshot was black.
The game log reported `fatal error: could not build module
'monolithic_metal'`. The compiler observer in
`map-cs2-fragment-cache-observe.Qgsniik0.compiler` confirmed that the
existing path translation was active and that the translated
`mkdir` for the profile leaf `1Z6MIMMV4L8LS` returned
`result=-1 errno=13`. The iOS compiler worker ran as uid 501, and
the translated cache root was `root:mobile` with mode `0755`. The
53.79-FPS counter is excluded from gameplay results.

Creating just that compiler cache leaf as `501:501` with mode `0750`
allowed the compiler to produce the 5,678,476-byte
`monolithic_metal.pcm`. The same fragment-only build then produced
visible Dust II gameplay in `map-cs2-fragment-cache-owned.gUOq0wD4`,
including the Terrorist spawn and keyboard movement, without the
library-cache error. The four Host intervals averaged 24.08, 29.55,
26.10 and 24.10 FPS. The best had 397 unique frames and a 23.99 FPS
1% low. Temperature stayed nominal from 23.00 to 23.69 °C.
Pipeline code 3 still occurred for
`a24f1551a7f2ffe0` and `bfbb755363760af1`; the cache repair resolves
the source-library failure only. The exact generated cache leaf is a
device-side repair. It is left in place for further tests.

With the cache warm, the fragment size profile and the original
residency optimization were tested with detailed timers off in
`map-cs2-fragment-size-residency.Z8273NLB`. The four Host averages
were 24.58, 29.28, 24.77 and 19.78 FPS. The run showed Dust II at CT
spawn with keyboard movement, reported no shader library failures or
IOGPU completion errors, and still logged render pipeline code 3. It
stayed nominal from 23.79 to 24.29 °C. These results did not improve
on the 33.92-FPS interval and do not justify making the size profile
the default.

Both MoltenVK patches apply with `git apply --unidiff-zero` to
`5189f8de86ec365860f63bf1da736815cfaea5cd`. The profiler can be applied
independently and `MACWS_MVK_FRAGMENT_BINDINGS=1` enables its per-stage
breakdown. These patches are for staged testing.

### 1280×800 Low comparison (2026-12-07)

[MacGamingDB's M2 MacBook Air entry](https://macgamingdb.app/games/counter-strike-2)
reports 40 FPS at 1280×800 on Low through CrossOver and D3DMetal, on an
8-GPU-core, 8-GB M2. Its map, anti-aliasing and FSR settings are unpublished.
The iPad tested Dust II practice with the stock Low values recorded by
CS2Metal from the game: anti-aliasing disabled and FSR setting `3`.
Vulkan recorded a 755×471 copy and 1280×800 render targets. The UIKit
presentation used its own display dimensions. A 1280×800 control with
CMAA2 and FSR off was scored separately.

The [descriptor binding patch](moltenvk-descriptor-bind-fast-path.patch)
checks the encoder's existing residency bit before loading the descriptor
layout. It keeps the existing second pass so multi-planar resources
complete all their operations. The map uses `try_emplace` to avoid
allocating a node for an existing resource. Access and stage upgrades
still use the full tracking path. Apply this patch after
`moltenvk-resource-residency.patch` with `git apply --unidiff-zero`.
The optional encoding profiler can then be applied separately.

The runs used the same staged CS2 host, async Vulkan submission and
Dock/Host presentation path. Each row contains four separate 13–16-second
Host-presented intervals with the exact game PID. The
1% low is derived from p99 frame time for the highest average interval.

| iPad profile | Host FPS by interval | 1% low for best interval |
| --- | --- | ---: |
| Low quality values, CMAA2, FSR off, detailed Vulkan trace | 23.88, 19.48, 21.34, 20.94 | 17.13 |
| Stock Low, staged baseline, detailed trace | 13.73, 15.52, 15.84, 14.57 | 8.00 |
| Stock Low, residency and descriptor patches, detailed trace | 16.22, 26.14, 22.63, 22.00 | 14.99 |
| Stock Low, staged baseline, pacing trace | 21.21, 27.44, 26.49, 23.87 | 19.99 |
| Stock Low, residency and descriptor patches, pacing trace | 36.10, 37.42, 30.87, 34.89 | 23.99 |
| Stock Low, same candidate with `FEX_MAXINST=1000` | 10.26, 29.59, 27.18, 25.87 | 8.00 |
| Stock Low, same candidate with a 1,024-entry encoder coverage cache | 35.81, 35.55, 23.06, 21.01 | 23.99 |

The pacing-only baseline in `ab800-pacing-control.ixclRZBE` pooled
24.62 FPS over 55.65 sampled seconds. The candidate pooled 34.87 FPS,
an increase of about 42% in the sampled intervals. Match timing and
camera views can differ, so this does not isolate the contribution of
each patch.

The pacing-trace result comes from `ab800-stock-low-pacing.YsD7ddkQ`.
The 37.42-FPS window counted 503 unique visible frames and its snapshot
showed the CT spawn, pistol and HUD. The four windows totalled 55.78
sampled seconds. The device stayed nominal from 23.79 to 24.39 °C.
Eighteen `powermetrics` samples per pacing run reported 7.14 W CPU
and 0.54 W GPU for the baseline, and 6.23 W CPU and 0.83 W GPU for the
candidate. GPU active residency was about 45% and 59%, respectively.
These samples measure package activity across the device. The views
changed within each match, so the readings do not establish a sustained
power saving.
That run had no IOGPU completion error and still logged render pipeline
code 3. Its best verified interval was 2.58 FPS below the community
reference, and its pooled result was 5.13 FPS below it. The public
reference does not identify an exact matching camera view or FSR mode.

`ab800-fex-block-size.HfI0pDoK` pooled 22.75 FPS with the smaller
translation block limit. The default block limit is 5,000. The
extra coverage cache in `ab800-coverage-cache.ED3AvCew` pooled
28.92 FPS and finished at 25.19 °C with nominal thermal state.
Both experiments were slower than the retained candidate across
the sampled windows. The normal test runner restored the original
video settings and staged host files after each run.

## Material pipeline recovery on 2026-12-07

The control `ab800-render-control.kElRwdol` used the same 1280×800 stock
Low settings, without AA and with FSR setting `3`. It logged 47 render
pipeline failures, including:

```text
MacPad MoltenVK render failure: vs=ddfa1eed31d2013a fs=a24f1551a7f2ffe0 depth=260 stencil=260 samples=1
MacPad MoltenVK render failure: vs=3c0c91d3996f5188 fs=7c25d38edcd1c081 depth=0 stencil=0 samples=1
```

`ab800-render-air-replay.HbeUNH8H` reproduced both failures in the
game process via synchronous Metal pipeline creation. Turning blending
off preserved the failure. The first pair's two original shader stages and
captured pipeline descriptor compiled on the same iPad's native
`AGXG14GDevice`; changing the source `switch` branches to scoped `if`
chains preserved the failure in the game. On MacPad, both native
iPadOS 16 AIR libraries could be loaded after rebuilding for Catalyst,
but combining them in the original render pipeline still returned:

```text
MacPad render replay fs=a24f1551a7f2ffe0 variant=ios16-air-both state=nil domain=AGXMetal13_3 error=3 detail={
    NSLocalizedDescription = "Compiler encountered an internal error";
}
```

The vertex-only diagnostic failed for the first pair and built a pipeline
for the second. The exact first vertex MSL includes a scalar walk that
combines `spvFindLSB` with `mask & (mask - 1)` to enumerate bits. The
remaining fragment MSL does the same over two 32-bit words. The bounded
replacement enumerates the same set bits in order and keeps each branch's
shader work and outputs. The vector path keeps shifts in `0...31` even in
inactive SIMD lanes. Unmatched shapes retain their original source.

The [MoltenVK patch](moltenvk-legacy-mask-scan.patch) adds only the
vertex and two-word extensions to the staged driver. It applies to
`5189f8de86ec365860f63bf1da736815cfaea5cd` and uses `git apply --unidiff-zero` alongside
the existing residency and descriptor patches. The staged driver still
uses the previously validated compute and fragment mask handling and
legacy argument encoders. Enable the new extensions with
`MACWS_MVK_SCAN_VERTEX_MASK=1` and `MACWS_MVK_SCAN_VECTOR_MASK=1` in the
CS2 process. Each switch has its own pipeline-cache UUID bit.

| Dust II run | Render pipeline failures | Exact-window result |
| --- | ---: | --- |
| Original mask handling | 47 | Four sampled intervals pooled 30.64 FPS |
| Scalar vertex extension | 1 | Four sampled intervals pooled 33.90 FPS |
| Scalar vertex and two-word fragment extensions | 0 | CT spawn and moving camera visible, first captured interval 27.70 FPS |
| Combined extensions, second run | 0 | Four intervals pooled 32.57 FPS, best 36.27 FPS with 26.65 FPS 1% low |

The vertex-only run `ab800-render-vertex-scan.eAWNntio` retained the
failure for `7c25d38edcd1c081`. The combined run
`ab800-render-full-mask.WsvDm9o6` logged that module's vector rewrite and
had zero Metal pipeline creation or IOGPU completion errors in the
245-second run. Its matching snapshots show Dust II geometry, floor
and wall textures, shadows, the pistol and HUD before and after a routed
`W` input. The separate `ab800-render-mask-retest.Ohxlr4A6` run also
logged zero render pipeline and IOGPU completion errors. The matching
T-side images show visible storefront and street geometry, lighting,
the held C4 model and HUD through a second round. The four scored Host
windows contain 1,830 visible frames over 56.18 seconds. Both runs stayed
nominal, with thermal endpoints between 23.50 and 24.39 °C. The evidence
covers the exercised Dust II views. Different match views and rounds
prevent treating the cadence numbers as a controlled performance gain.
The original staged host executable and video settings were restored.

The highest short interval in the scalar-only control was 42.74 FPS
with a 34.26 FPS 1% low. That run still had one material pipeline failure.
The combined, visually verified run did not reach 40 FPS at these settings.

The Ventura `AGXMetalG14G` control successfully loaded the bundle and
selected `AGXG14GDevice`, but reported `00000103:Internal Error` on its
first Vulkan submissions and exited before the map. The retained CS2
path uses the existing driver and the demonstrated shader transformations.

## Reproduce the host build

Apply `fexcore-ventura.patch` after the AArchX port as pinned by
`tools/fex-build.sh` in CS2Metal v0.1.16 and apply
`cs2metal-darwin-crc.patch` to CS2Metal itself. To reproduce the JIT
write-window control, apply `fexcore-write-scope.patch` to FEX after the
Ventura patch. Build FEX with a recent CLT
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

## macPad Control Center shortcut (2026-12-08)

Steam's macOS client supplies the account session. Valve distributes CS2
for Windows and Linux, so MacPad launches the provisioned offline build
through its own **macOS Apps → Counter-Strike 2 (Offline)** shortcut.
[Steam store platform requirements](https://store.steampowered.com/app/730/CounterStrike_2/)

The button requires the iPad14,5 / 20A8372 identity and a manually provisioned
runtime under `/usr/local/share/macws/cs2` in the Ventura chroot. It uses the
signed ARM64 CS2Metal host, the scoped compatibility dylib and MoltenVK
profile described above, plus the official Linux payload and the Steam Linux
runtime. The shared path definitions are in `include/macws_cs2_runtime.h`.
The runtime also needs the matching baseline manifest, overlay, shims, and
glibc loader. The on-device installation reused same-volume links for the
existing Linux payload and runtime to avoid duplicating them. The package
contains only the launch and UI code. The existing SDL dummy audio driver is
used for this launch profile.

The first trial exceeded a 75-second AppKit readiness deadline despite
continuing to load. The shortcut now reports its exact process identity
after launch, leaving the control queue free. Host waits up to four minutes
for the existing window catalog to identify the game. The catalog wait is
bounded and changes cadence once a candidate window appears. A second tap
reuses the existing process. This path opens the game menu without a forced
map or a benchmark graphics override.

The final device run released the control queue ~0.33 seconds after
receiving the request. The real window reached the foreground ~201
seconds after launch. The game's baseline checker reported `3128 files
checked, 0 differences`. The cold and reuse runs reported:

```text
1796662402.405 launch-app accepted id=cs2 pid=29460 reused=0
1796662602.829 launch-auto-window activated-fullscreen app=cs2 pid=29460 window=58 group=58
1796662317.548 launch-app accepted id=cs2 pid=28548 reused=1
1796662320.689 launch-auto-window activated-fullscreen app=cs2 pid=28548 window=53 group=53
```

The device stayed at nominal thermal state, with observed effective
temperatures from 25.09 to 25.29 °C in the cold launch. The local suite
passed with 696 tests, including 14 skips. Runtime-switch and protocol
validation passed.

## Control Center crash follow-up (2026-12-10)

Multiple Control Center launches created a CS2 process and later reaped it
with `signal-11`. The latest original `launch.log` reported:

```text
[mvk-error] VK_ERROR_OUT_OF_DEVICE_MEMORY: Lost VkDevice after MTLCommandBuffer "vkAcquireNextImageKHR MTLCommandBuffer on Queue 0-0" execution failed (code 1): Internal Error (00000102:Internal Error)
[mvk-error] VK_ERROR_OUT_OF_DEVICE_MEMORY: Lost VkDevice after MTLCommandBuffer "vkQueueSubmit MTLCommandBuffer on Queue 0-0" execution failed (code 1): Internal Error (00000102:Internal Error)
1796829405.260 launch-app reaped id=cs2 pid=82802 result=signal-11
```

Earlier crash reports also identify the exact MoltenVK dylib UUID
`E7F4B126-21B4-32C7-987A-473A72C32791`. The report
`cs2-2026-12-08-160928.ips` faults in
`MVKImagePlane::applyImageMemoryBarrier` at `+0x711b8`. The matching
dylib disassembles that instruction as `ldr w8, [x8, #0x9c]`, following
`ldr x8, [x19, #0x8]`. The older
`cs2-2026-12-08-132025.ips` faults in `objc_retain`, through the AGX
compute `useResources:count:usage:` path. These stacks establish where
the failures surfaced. They leave the invalid resource producer and the
specific GPU command involved unconfirmed.

The installed artifacts matched the previous render experiment. The two
existing game video profiles on the device used 2× MSAA and FSR setting
`2`. Changing only `setting.msaa_samples` from `2` to `0` preceded a
successful menu run. It lasted about 300 seconds from game acceptance and
about 110 seconds after window selection, without a logged device loss.
The observer restored both original profiles. This control supports using
single-sample targets for this compatibility profile. The observation does
not identify a specific broken multisample operation.

The packaged launch preflight applies that MSAA setting to recognized
profile version `17` and the provisioned GPU identifiers
`4203:218300935`. It runs under the mobile user before a new game process,
backs up each original once and preserves the other fields. Existing
single-sample profiles and unrelated games need no migration.

The same test found an independent cold Steam start issue. The first
shortcut invocation timed out at the interactive Steam launcher's
20-second process deadline. Steam subsequently became visible, and a
second shortcut invocation started CS2. The game path now waits for the
real Steam executable with a 75-second cold-start deadline. It only needs
the main Steam process for IPC. The Steam button retains its normal window
readiness behavior.

The deployed follow-up on the same iPad used the ordinary shortcut
launch route with Steam already running. The launcher reported:

```text
MacPad CS2: MSAA disabled in 2 matching video profiles
cs2metal: 3128 files checked, 0 differences
1796832686.723 launch-app accepted id=cs2 pid=11496 reused=0
1796832878.823 launch-auto-window activated-fullscreen app=cs2 pid=11496 window=48 group=48
```

The 1280×960 Host capture after shader warm-up showed the menu, its
character and the 3D background. The observer had zero MoltenVK device
loss or pipeline failure messages through 412 seconds from its launch
request. The prior failing process lost the device about 323 seconds
after launch. Thermal state stayed nominal (25.89–26.79 °C). The
observer shut down only its test game and left Steam and WindowServer
running. This is a startup and main-menu regression, with in-match
stability, a separate Steam-cold run, and multiplayer still unverified.
The two focused profile tests and the full 698-test suite passed, with
14 skips. The runtime-switch audit and C protocol checks also passed.

## Online preview prerequisites (2026-12-10)

The provisioned client reported `ClientVersion=2000951` in its own
`steam.inf`. Steam's public common depot reports
`ClientVersion=2000952` and `SourceRevision=11314713` for build
`27215354`. The patch-version string remains `1.42.0.1` in both
builds. Using the original client version as a readiness signal would
miss the update. [Steam build 27215354](https://steamdb.info/patchnotes/27215354/)

The update downloaded the three public game depots into a copy-on-write
staging tree using their previous completed manifests. The old game
directory and original baseline remain available for rollback. The
normal integrity check on the new build printed `3128 files checked,
0 differences`. No Steam game payload is tracked in Git.

The original game log contained two
`unable to load trusted SSL root certificates` messages.
`strings` on the installed `libvideo.so` listed
`/etc/ssl/certs/ca-certificates.crt` and the same error string.
Mapping that conventional Linux path to Ventura's existing CA bundle
removed both errors on the same-build control. A verified HTTPS request
to the Steam API using that CA bundle returned HTTP/2 404 at the API
root. The next run on build 27215354 also logged zero CA errors and
successful `SteamAPI_Init()`. The local Steam client's connection log
separately recorded a successful normal logon. These checks verify
basic connectivity and initialization. They do not establish game
server admission.

Control Center now has separate **Counter-Strike 2 (Offline)** and
**Counter-Strike 2 (Online Preview)** buttons. Only the native Host can
request the preview through the launch service, after confirmation in
the UI. The preview uses normal Steam verification. The offline button
and existing URL explicitly retain `-insecure`. Switching between
modes requires exiting the running game. A command-line request for
the online preview returned `ok=no launched-pid=0` and left no game
process running.

On the iPad, both buttons appeared in Control Center and the updated
build reached the main menu through the offline entry after about 200
seconds. The bounded 267-second run reported no GPU device loss. The
menu controls and cards rendered, while the 3D background was black in
the final capture of this run. Thermal state stayed nominal
(21.89–22.09 °C). The test game stopped after capture. The runtime-switch
audit, protocol checks and 698-test suite passed (14 skips).

### Online account and menu acceptance

On iPad14,5 / 20A8372, the Control Center confirmation launched the
updated build with `online=1`. The game log recorded
`[S_API] SteamAPI_Init(): Loaded '/Users/root/.steam/sdk64/steamclient.so' OK.`
and the Steam log tracked the new process under `AppID 730`. The visible
CS2 menu showed the signed-in profile, menu cards and animated 3D scene.
Thermal state remained nominal through the menu captures.

The Host automation capture originally recorded the dimmed presenter
without the confirmation alert. Capturing the containing `UIWindow` at
its logical size preserved both the alert and the rendered game scene in
the two corresponding captures. Account details are excluded from the
published evidence.

The remote connection stopped responding after the menu captures. The
final click attempt ended at SSH connection establishment with
`port 22: Operation timed out`. No matchmaking submission or server
admission was observed in this run. The account and main menu witnesses
are separate from official matchmaking acceptance.

## Control Center audio and frame-rate retest (2026-12-11)

The runs in this section launched the installed CS2 runtime by tapping
**macOS Apps → Counter-Strike 2 (Offline)** in MacPad Control Center.
The historical 32.57 FPS pooled result used a staged launcher, Dust II
practice and 1280×800 Low with AA off and FSR `3`. It does not measure the
Control Center launch. The installed driver and FEX executor matched the
earlier combined graphics build, but both local video profiles had shadow,
texture and particle settings at `1` and FSR at `2`. The shortcut now
restores the tested preset when it recognizes the saved file schema. It
retains a backup and preserves settings outside the preset. The configured
render size and the 1366×1024 MacPad publication size are separate.

The cold Steam control showed a Steam process and the CS2 alert
`FATAL ERROR: Failed to initialize the Steamworks SDK. ConnectToGlobalUser
failed.` Steam recorded `System startup time: 67.91 seconds`. The shortcut
now checks the ordinary Steam FIFO for a live reader without sending any IPC
bytes. The subsequent warm run logged `cs2-steam-ipc reader=ready` and
`SteamAPI_Init()` succeeded. The FIFO check establishes local IPC readiness;
account logon is still owned by Steam. A Steam-cold retest remains pending.

### Audio

The bundled macOS SDL image `5402DE31-E0AD-3DAF-9A28-1C93D25440F8` calls
`AudioQueueStart` at image offset `0x710cc`. The existing MacPad AudioUnit
render hook does not capture that route. The Control Center launch forced
SDL's dummy backend, which consumed the mix without producing output.
The MacPad SDL variant adds a playback backend that lets SDL mix and convert
to the existing signed 16-bit stereo PCM ring at 48 kHz. It uses one bounded
quantum per SDL device callback and does not change voice input. The existing
iPad-native AudioQueue daemon owns hardware playback.

To build the optional variant, use macOS CMake, Ninja and `ldid` with an SDL
checkout at `release-3.4.16`:

```sh
bash docs/evidence/ipad14-5-cs2-native-20261206/build-macpad-sdl.sh /path/to/SDL /path/to/output
```

Provision the signed `SDL3.macpad` beside the existing `SDL3` executable
inside the optional CS2 runtime, owned by root and not writable by the game
user. The shortcut admits that exact image with the other pre-provisioned
libraries. The legacy runtime still launches with the dummy backend if the
audio-enabled artifact is absent.

On iPad14,5 / 20A8372 the final audio build logged `MacPad audio output
opened at 48000 Hz, 2 channels, 1024 frames per buffer`. The ring took
ownership from the stale pre-reboot producer and advanced 1,919,488 frames
over 40.9 seconds in a late sample of the final launch. The same process was
the owner at both endpoints. Native output logged `output start status=0
preroll=4800` and `runtime-confirmed hardware callback count=14`. This is
end-to-end software and device callback evidence for game audio. Physical
audibility and in-match dropout behavior need a separate witness.

### Performance and cache controls

An early Control Center menu window reported 9.81 producer frames/s and
9.83 Host callbacks/s with no missing sequence and no Metal command error.
Another run reported 3.13 producer frames/s and 3.15 Host callbacks/s, with
152 iOS Host command errors. A separate run logged `MTLCommandBufferErrorDomain
Code=4 "Ignored (for causing prior/excessive GPU errors)"` on Host's first
game drawable. The frozen Host screenshot still showed the prior Steam
window. These samples reproduce the low-rate failure, but do not measure
valid sustained onscreen game FPS. Host no longer substitutes callback time
when Metal reports a zero `presentedTime` for a dropped drawable.
[Metal presentedTime](https://developer.apple.com/documentation/metal/mtldrawable/presentedtime?language=objc)

Disabling CS2Metal's deferred pipeline creation did not produce a usable
picture and was reverted. The original path had logged `143 left to compile
in the background, 2114 draws left out meanwhile` while warming. This
explains a separate transient black scene. It does not establish the first
GPU command that caused Host's subsequent command errors.

The installed runtime retained both the game's Vulkan cache (`shaders.cache`
and `shaders.cache.blob`) and its per-bundle Metal cache (`libraries.data`,
68,075,520 bytes). The test kept both caches. The exact executor
contains FEXCore's `DiskCache::Lookup`, `DiskCache::Store`, and
`Arm64JITCore::LoadCachedCode`. The existing ELF arithmetic/CRC fixture
exited 42 with the cache disabled, on a cold cache and on a warm cache.
`FEX_DISKCACHE=1` and `FEX_DISKCACHEFILEMAPPING=0` produced two database files
of 674,666 and 63,484 bytes, and the next run left both sizes stable. This
does not establish the game's cache hit rate or a frame-rate gain. The
exact upstream host revision had already observed a cached host-address
fault and inconsistent game launches, so persistent FEX caching stays out
of the default profile. [CS2Metal FEX cache experiment](https://github.com/jhenrique09/cs2metal/blob/516a6438ac8b43d7b0ee117e909dde88d945d367/docs/NATIVE_FIRST_MEASUREMENT_2026-11-28.md)

After reloading only the native Host, another shortcut launch restored the
visible 3D menu with `status=4 error=nil` for the first game drawable.
The native audio daemon also logged hardware callback `count=81`. Reloading
the Host is a recovery witness. The trigger for the preceding GPU errors
remains open.

The next shortcut launch with that Host reached the catalog window in
200.65 seconds. It measured 1.10 onscreen FPS immediately after activation
and 6.84 FPS in a later 15-second window with the 3D menu visible. The later
window measured 7.55 delivered FPS, seven missing sequences and zero Host
Metal command errors. These corrected measurements show that the producer
can be slow even when the Host's command buffers succeed. Both measurements
are from the menu.

A separate shortcut run enabled CS2Metal's existing pacing-only Vulkan and
thread traces in a temporary launcher build. Host counted zero drawable
presentations, 2.06 received game frames/s and 117 command errors in its
15-second window. Vulkan independently recorded 50 then 27 present calls
per reporting period with individual gaps up to 4,965.2 ms. During early
startup the main thread repeatedly used 94–97% of one core. Later samples
showed substantial AudioMixer, texture and async I/O work. These samples
establish that producer stalls and Host command failures can coexist. They
do not identify the main thread's hot functions or prove that a cache miss
caused the stalls. The installed launcher was restored after spawn, so
later shortcut launches do not inherit the traces.

For a repeatable gameplay test, start from Control Center and use the same
Dust II practice location and view at 1280×800 Low. Measure at least three
15-second windows targeting the launched game's PID. Record the producer
cadence, Host presented cadence, command errors, PCM ring owner and thermal
state. Measure first and repeat launches separately. Require a visible map
and movement before assigning gameplay FPS. These runs stayed nominal, and
the launch observations do not yet establish in-match stability or 40 FPS.

### Control Center CPU placement and Dust II (2026-12-11)

The iPad14,5 ran client build `2000952` on both paths. The executor and
MoltenVK bytes match the earlier staged 1280×800 Low runs. The video file
used 1280×800 with FSR `3`, MSAA and CMAA2 off. Each run started by tapping
the offline Control Center entry. The temporary test launcher added
`+map de_dust2` to select a reproducible map and enabled aggregate Vulkan
and thread traces.

With the production direct child, the first gap between Vulkan presents was
161.10 s. The game reached its in-game state after 238 s. Its late windows
logged 45 and 47 Vulkan presents per approximately ten seconds. The Host
display stayed on Steam and recorded 105 failed command buffers with zero
unique onscreen game frames in one 15-second sample. Another direct-child
control omitted the application process-type attribute. It showed the
loading screen and recorded 18 onscreen frames over 15.12 s with zero Metal
errors. Omitting the attribute did not restore gameplay cadence. The
temporary dummy-audio control had a 164.30 s first Vulkan present gap and
similarly slow map loading.

The read-only `misc/proc_perf_levels_probe.c` measured the running game's
XNU counters. Two direct-child samples with dummy output found zero
performance-cluster instructions. Five seconds separated these snapshots:

```text
perf_level index=0 name=Performance instructions=0 cycles=0
perf_level index=1 name=Efficiency instructions=1488065719694 cycles=816764581815
perf_level index=0 name=Performance instructions=0 cycles=0
perf_level index=1 name=Efficiency instructions=1532791120453 cycles=843906587768
```

With an independent, non-restarting Interactive launchd job and the normal
MacPad audio backend, the in-match snapshot instead recorded:

```text
perf_level index=0 name=Performance instructions=3455971211477 cycles=1200998679817
perf_level index=1 name=Efficiency instructions=81672612813 cycles=71559459522
```

These are direct observations of placement under the two launch transactions.
They do not identify the internal scheduler decision. The new launcher
uses launchd's job label and exact executable PID to identify the active
mode, including after hostd reload. It keeps the game on the existing
chroot, input, video, PCM, and Steam routes. Workspace teardown removes
both job labels and neither job restarts automatically.

The dedicated-job test entered Dust II after about 67 s. UIKit screenshots
showed the first-person map, materials, shadows, HUD, and a changed position
after a routed 0.8-second W hold. Three warm, approximately 14-second Host
measurements counted 480, 517, and 539 unique onscreen frames. Full-window
rates were 34.08, 36.71, and 38.26 FPS. All three recorded zero Host Metal
errors. The fastest window's 1% low was 26.65 FPS. The PCM ring also produced
2,940,928 stereo frames across roughly 61 seconds with zero additional ring
underruns. Thermal state during these windows was nominal, 23.19–23.79 °C.
Later Vulkan-only intervals fell as low as 152–174 presents per ten
seconds, after the position and round changed. They provide no sustained
40-FPS acceptance and do not isolate whether scene load or scheduling
changed. The warm footage and counters are from the temporary map launcher.

Host snapshots now retain the first Metal command error for each measurement
generation and include failed redraws. For scored windows, use
`host_visible_measurement_fps`, which divides the frame count by the whole
window. The existing `host_visible_average_fps` remains the cadence from
first to last presentation. One direct-child sample illustrates the
difference: 18 visible frames had a 5.20 FPS first-to-last cadence over
about 3.27 s, but only 1.19 FPS across the full 15.12 s measurement.


The release binaries were installed with matching SHA-256 hashes and
exercised through the offline Control Center button without the map launch
override. The game PID matched the normal offline launchd label and the
temporary plist had already been removed. The first placement sample
recorded 618,672,641,314 performance-cluster instructions and
8,431,540,004 efficiency-cluster instructions. Host activated the fullscreen
window 58.96 s after launch acceptance. Pixels showed the animated main
menu. An early 15-second sample counted 311 unique game frames and zero
Host Metal errors. The PCM ring then advanced continuously with no
additional underruns in the captured production samples. The in-game
practice menu was reachable, but the bounded session ended without a
verified production gameplay score. During that session the last thermal
reading was nominal at 29.09 °C.

#### MoltenVK prefill and encoder CPU profile

One Dust II run enabled `MVK_CONFIG_PREFILL_METAL_COMMAND_BUFFERS=1` and
MoltenVK's performance tracking. It kept the map launch, 1280×800
Low/FSR 3 and MacPad audio settings. Three exact-PID Host samples counted
385, 248, and 233 visible frames at 27.34, 17.61, and 16.55 FPS with zero
command errors. The photographed map had textured surfaces and a HUD.
Temperature was nominal at 28.79–29.19 °C. This run does not isolate
prefill from its instrumentation or from a different scene and thermal
state. The installed configuration was restored.
[MoltenVK prefill modes](https://github.com/KhronosGroup/MoltenVK/blob/5189f8de86ec365860f63bf1da736815cfaea5cd/Docs/MoltenVK_Configuration_Parameters.md#mvk_config_prefill_metal_command_buffers)

The next run used the installed MoltenVK and collected native thread PCs
without suspending threads or subscribing to dyld notifications. At warm
cadence, the busiest thread consumed 3.28 CPU seconds over 120 samples.
The same thread appeared at `100%` of one processor in the ten-second
trace, while `VKRenderThread` used `9%`. Of its 120 PCs, 65 were inside
`libMoltenVK.dylib`. Its two most sampled address pairs were:

```text
count=14 pc=libMoltenVK+0x31a24 lr=libMoltenVK+0x30ac8
count=7  pc=libMoltenVK+0x3fbe8 lr=libMoltenVK+0x55f60
```

RE-confirmed via MoltenVK UUID `E7F4B126-21B4-32C7-987A-473A72C32791`,
SHA-256 `228fa3660ee89dd098c01429c1cf507b408f2b9fdee166cd0dd97018846b5601`.
`+0x30ac4` calls the deduplicated unordered-map lookup at `+0x31934`
from the resource coverage path. Inside that routine, `+0x31a24`
compares the hash with the bucket count and the nearby `udiv` and
`msub` reduce it to a bucket number during traversal. The second call
site is `MVKLiveList::isLive_`, whose lock remains held until its caller
finishes binding. Both native samples showed the resource-coverage lookup.
A separate coarse FEX guest sampler attributed 2,703 of 7,974 samples
to `_kernelrpc_mach_vm_protect_trap` during loading and early play. It
does not count the native MoltenVK worker's activity.

#### Contiguous encoder resource table

The [resource table patch](moltenvk-encoder-resource-table.patch) replaces
the chained per-encoder coverage map with contiguous open addressing. It
retains exact Metal resource identity, stages, write access, deferred
declarations and all live-list locking at the binding sites. The reset
advances an encoder generation. The table clears its slot generations on
wraparound and reuses its allocation across render passes. The local replay
compared 200,000 mixed lookups and insertions against the original map and
covered growth, stage and write upgrades, resets and generation wrap. The
plain and UBSan builds passed.

Apply it with `git apply --unidiff-zero` to revision
`5189f8de86ec365860f63bf1da736815cfaea5cd` after
`moltenvk-resource-residency.patch` and
`moltenvk-descriptor-bind-fast-path.patch`. The measured driver also
contains the staged compatibility and profiling changes described above.
The arm64 experiment SHA-256 was
`acc6e19b31612accf53df835110804b86340860e3b2dcb96b0ced276a156a3af`.
Its rebuild used the public MoltenVK CMake minimum of macOS 12.0, while the
installed driver declared 13.0. The run is therefore a candidate
measurement, with a matched-toolchain rebuild still needed for an
isolated driver A/B.

At 1280×800 Low, FSR 3 and AA off, the first three Dust II intervals
delivered 41.26, 47.48 and 61.32 game frames/s to Host. All three presented
zero game frames. The first interval recorded 616 native Host command
errors. The first captured error was
`MTLCommandBufferErrorDomain Code=4: Ignored (for causing prior/excessive
GPU errors) (00000004:kIOGPUCommandBufferCallbackErrorSubmissionsIgnored)`.
The native Host process predated this benchmark. Its log already had a
Code 4 witness from an earlier game PID. No first fault was captured for
the degraded Host generation.

The game continued when the existing native Host was restarted, with the
same game PID and candidate driver. The replacement Host immediately had
zero command errors. Its first transition-inclusive window presented 537
unique frames in 14.23 s, or 37.75 FPS. Two later 14.09-second windows
presented 727 and 572 unique frames, at **51.58 and 40.59 FPS**. The
corresponding 1% lows were 34.27 and 19.99 FPS. Both had zero command
errors, at nominal 29.50–29.69 °C. A contemporaneous Host capture showed
Dust II CT spawn, the visibly textured P2000 and environment, HUD and
round activity. These are in-game onscreen counts. They do not establish
sustained 40 FPS across repeat launches or a whole match. The driver
remains a staged candidate while the launch and presentation recovery
are verified.

A repeat used the same driver with a fresh native Host before the Control
Center tap. Its first target-owned drawable completed with `status=4
error=nil`. The game entered Dust II and the Host displayed the outdoor
T-spawn textures, C4, teammates and HUD. After an initial 31.31-FPS window,
five 14-second measurements counted 719, 623, 695, 602 and 587 unique
presentations, at **51.01, 44.22, 49.31, 42.71 and 41.64 FPS**. The 3,226
presentations over 70.47 scored seconds average 45.78 FPS. All five windows
recorded zero native Host command errors. Their 1% lows ranged from 17.13
to 34.27 FPS, and repeat-run thermal readings stayed nominal at
29.89–30.59 °C. The game logged the 48-kHz MacPad SDL backend, and the ring
advanced 144,384 frames over a separate three-second interval with no new
underruns. These are local Dust II measurements with the map launch
argument. They leave open the cold-launch transition and whole-match lows.

The exact driver used in both scored runs was then installed into the
optional CS2 runtime on the test iPad, with its prior signed driver retained
for rollback. The installed production hostd hash remained
`7282d5269bb9dd56d0daed690af33168cea983806858be0eca81f3198575cb8b`.
The ordinary Control Center button started the production offline job as a
direct child of launchd, with no map or tracing arguments. Host activated
the fullscreen scene after about 60 seconds and logged the game's first
presented drawable with `status=4 error=nil`. Local Practice → Deathmatch →
Dust II was selected in the game UI. Host captures showed the live
deathmatch timer, rifle, HUD, wall textures and shadows. The two scored
gameplay windows presented **571 frames in 13.09 s (43.61 FPS)** and
**704 frames in 14.10 s (49.93 FPS)**. The corresponding 1% lows were
29.98 and 34.27 FPS, with zero Host Metal command errors. The SDL log
confirmed 48-kHz output. The device reached 31.69 °C, still nominal, at
test cleanup. The release shortcut and the optimized driver remained
installed after the game and its test job exited. Whole-match cadence,
online play, physical audibility and automatic recovery of a degraded
Host session were outside the observed acceptance.

### Official online matchmaking on the M2 iPad (2026-12-11)

All four attempts used **Counter-Strike 2 (Online Preview)** in MacPad
Control Center and Valve's normal matchmaking UI. The game was client
build `2000952`, at 1280×800 Low, FSR 3, AA off. The independent online
launchd job accepted the game with `online=1`. The ordinary launch
arguments omitted `-insecure`. SteamAPI initialized and the game UI
advanced from the search timer into remote matches.

| Attempt | Driver | Visible server admission | Outcome |
| --- | --- | --- | --- |
| Official Casual, Alpha map group | Encoder-table build | Team selection listed 10 T and 9 CT players and zero game bots | A game-side Metal submit returned `00000103`, followed by `VK_ERROR_DEVICE_LOST` and a guest SIGSEGV |
| Official Casual, same map group | Encoder-table build | Mirage loading screen after matchmaking | Queue submit and acquire reported `00000103`, followed by device loss and a guest SIGSEGV |
| Official Casual, driver control | Previous full-mask build | Mirage loading screen after matchmaking | SIGSEGV at address `0x9`, in `IOSurfaceBindAccel` under AGX compute `useResources:count:usage:` |
| Official Deathmatch, Alpha map group | Encoder-table build | Team selection listed 6 T and 6 CT players and zero game bots | Queue submit and acquire reported `00000103`, followed by device loss and exit |

The game-side command error was recorded as:

```text
[mvk-error] VK_ERROR_OUT_OF_DEVICE_MEMORY: Lost VkDevice after MTLCommandBuffer "vkQueueSubmit MTLCommandBuffer on Queue 0-0" execution failed (code 1): Internal Error (00000103:Internal Error)
```

The Metal detail supports a GPU submission failure. The Vulkan label alone
does not establish memory exhaustion. The first three crash reports are `cs2-2026-12-11-024557.ips`,
`cs2-2026-12-11-024945.ips` and `cs2-2026-12-11-025255.ips`. The
Deathmatch crash report is `cs2-2026-12-11-025617.ips`.
The previous-driver result establishes that the new table is not required
to reproduce a post-matchmaking crash. The two signatures do not establish
a common root cause.

The Deathmatch run delivered 213, 429 and 256 unique Host presentations
in three approximately ten-second windows around the map and team
transition. Those counts correspond to 21.11, 42.60 and 25.30 FPS.
The 42.60-FPS window had a 4.90-FPS 1% low. These samples mix transition
and pre-failure activity and have no corresponding sustained, controllable
first-person footage. They are excluded from gameplay scoring. The test did
not obtain a reliable online ping, jitter or 1% low for active gameplay.
The device stayed nominal during these trials, with scored Deathmatch
windows at 29.79–30.19 °C.

The release encoder-table driver and production hostd were restored after
the control run. The game jobs and temporary samplers were stopped. These
tests confirm public matchmaking and server admission on this iPad for the
exercised Casual and Deathmatch sessions. Sustained online play and the
40-FPS online target remain unverified.

### Buffer device address lifetime in Metal submissions

RE-confirmed via MoltenVK full-mask UUID
`E7F4B126-21B4-32C7-987A-473A72C32791` at `+0x2e860`–`+0x2e868`.
The December 11 crash returned through the deferred compute read/write
`useResources:count:usage:` call. The December 8 crash returned through
the same call after `objc_retain` received an invalid non-null address.
Neither stack identifies a specific Vulkan buffer.

The table build registered buffer-device-address wrappers at creation, even
before they were bound to memory. It walked that registry under a mutex and
queued raw Metal pointers. An unrelated buffer could be destroyed after the
mutex was released while a command buffer still had its backing in the
residency list. The
[buffer address lifetime patch](moltenvk-buffer-address-lifetime.patch)
registers bound backings when an address is exported through Vulkan, removes
entries before buffer or memory destruction, and retains declared resources
until the Metal command buffer completes. The encoder revisits its residency
coverage when an address is first published. Prefill is kept off on devices
that enable buffer device addresses so encoding observes addresses published
between Vulkan recording and submission. The CS2 profile already leaves
prefill off.

Apply the patch using `git apply --unidiff-zero` to the pinned MoltenVK tree
after the contiguous encoder resource table and the staged CS2 compatibility
changes above. The
[native Vulkan replay](moltenvk-buffer-address-replay.cpp) requires Vulkan
headers, SPIRV-Tools and a link against the staged MoltenVK dynamic library.
Its `destroy` and `combined` modes free an unrelated backing after submit
while the shader uses a separate, valid address. Run it on Apple Silicon
with `MVK_CONFIG_USE_METAL_ARGUMENT_BUFFERS=0` to exercise explicit
resource declarations. The M1 Mac control completed 100 GPU writes for both
the ordinary and unbound-buffer cases. The destroy and combined cases returned
`00000009:kIOGPUCommandBufferCallbackErrorInvalidResource` and
`vkQueueWaitIdle` returned `-4`. The candidate validated 100 writes in each
of the ordinary, unbound, destroy, combined and free-memory-first cases.

The iPad14,5 local Mirage control used the release table driver at
1280×800 Low with FSR 3 and AA off. The engine logged
`CSGO_GAME_UI_STATE_LOADINGSCREEN -> CSGO_GAME_UI_STATE_INGAME` and the game
completed Metal submits until the 260-second deadline. The last sampled
completion had `submitSerial=43923 fixed=173`. Temperature stayed nominal
at 28.59–30.00 °C. The remote capture connection was interrupted during the
run, so this control has no scored Host FPS or interaction result. The
official-match `00000103` still requires an exact failure capture or a
successful on-device A/B before attributing it to the residency defect.

The macOS 12.0 arm64 driver signed for the device A/B has UUID
`E3BC268F-5ED8-3961-82CA-1EB02F304200` and SHA-256
`a971ac1365d17e0d01b505e012e789ee7af9fdb8640b8138562dd6d76f6a6d03`.
The M1 Mac reran all five replay cases using the exact signed device
binaries. The release table driver again failed both immediate-destroy
cases and the candidate completed all 500 checked writes.

### Official Mirage with the buffer lifetime patch

Control Center started the standard online job using the candidate and
ordinary Steam sign-in on iPad14,5 / 20A8372. Resolution and quality remained
1280×800 Low, FSR 3, AA off. Public Casual matchmaking selected Mirage.
The team screen displayed nine T and ten CT players and zero game bots.
After an initial spectator view, the Host showed live first-person T spawn
with the player's own HUD and Glock. A finite W press moved past the
painted wall toward the gate. The scene rendered textures, HUD, shadows
and the weapon. The earlier post-admission graphics crash did not recur.

Host logged the first-person capture at `1796931063.811` and the position
after W at `1796931087.091`. A Host window spanning the first capture
(`1796931054.461` through `1796931066.567`) presented 581 unique frames in
12.106 seconds, or **47.99 FPS** with a **29.98 FPS** 1% low. It recorded
zero Host command errors at nominal 26.39 °C. The app log reported 48-kHz
stereo audio output opening. The capture contains no physical audibility
measurement.

A later game dialog reported that Steam connectivity was required. A
retry returned a no-Steam-logon dialog. The game was responsive in the
menu after both dialogs. The renderer log contained zero device-loss or
fatal-signal signatures, and no new game crash report appeared. The native
Steam client process was still present. The available Steam connection
logs did not contain a contemporaneous cause for the disconnection. Host
revoked the game's relative-pointer lock at `1796931094.090`. The four
later performance windows, including the initial 47.84 and 50.46 FPS
readings, were during or after the return to the menu and are excluded
from the gameplay score. The run verifies match entry and active play through
the previous crash point. It leaves repeatability and whole-match connectivity
open.

The ordinary offline Control Center shortcut then opened Dust II
Deathmatch through the Practice menu with the same candidate and settings.
The Host showed a first-person player with a textured AK-47 and active
round timer. Three 14.1-second windows presented 620, 642 and 614 unique
frames at **43.98, 45.54 and 43.58 FPS** (44.37 FPS over 42.28 scored
seconds), with 1% lows of 29.98–34.27 FPS. All three recorded zero Host
Metal command errors and zero missing sequences. The device remained
nominal from 29.09 to 29.39 °C over the samples.

The candidate was installed afterward only into the optional CS2 runtime
on iPad14,5. The installation verified both the new file and the retained
release rollback against their SHA-256 values. The production hostd and
both Control Center shortcuts stayed in use. The game, test jobs and three
observer flags were absent at cleanup. Final thermal status was nominal
at 29.50 °C.

### Large resource lists in the first failed CS2 submission

A repeat on the installed residency driver reached official Mirage, showed
the player's first-person view and responded to W. Two confirmed in-match
and near-transition samples are distinguished by the Host input timeline.
The 12.12-second sample before the relative-pointer route was revoked
overlapped that exit by 1.1 seconds, and later samples were in the menu.
The game again displayed a Steam disconnection dialog and remained alive.
This evidence does not give a sustained match frame-rate result or a cause
for the disconnect.

Runtime-confirmed in the synchronous-submit Control Center comparison,
process 83850 entered official Dust II and the GPU callback reported
`submitSerial=13020 fixed=0 ... code=1 description=Internal Error (00000103:Internal Error)`.
The fast recorder matched serial 13020 to the same command-buffer object.
The complete command stream was 355,384 bytes (SHA-256
`4bdab7c25143c6124b4fdd9c099beebc542432acfb8e1d8b2f7ca0d526a23fbe`)
and the segment list was 139,008 bytes (SHA-256
`f469c71683f9751833560330196cf756bec96ccd7747d2fd50cad4514ca3ed8b`).
The command and list allocations fit the existing inspection limits.
The list contains a 24-byte type-6 event, 186 vendor records and a
24-byte type-5 event. Entries 26 and 42, at list offsets `0x8128` and
`0x107e8`, each contain 65 resource groups. Their per-group counts sum to
385 and 386 resources. The old `macws_agx_fragment_entry_length` rejected
the list at the first entry with more than 64 groups before translating
any of its macOS records. The sync setting therefore did not prevent the
GPU fault and was reverted.

The validator now derives the group limit from the enclosing vendor chunk's
remaining bytes after its entry header. Every group still has to fit and
report at most six valid resources. The sum must match the entry's declared
resource total. Both walkers continue to check command-range continuity
and complete consumption of the lists.

A local replay of the exact game submission with the staged CS2 profile
returned `fixed=0` with the old limit and `fixed=186` with the byte-bound
limit. The candidate normalized all 160 subtype-1 and 26 subtype-3 records.
The command stream shrank from `0x56c38` to `0x55698`. Both event commands,
their ordering and all resource payload bytes were preserved. Only the
command ranges changed in the 139,008-byte list. A synthetic regression
covers both real group totals and rejects truncation, an oversized count
and a mismatched resource total. The game-specific test artifact was built
from `f5f2267` with the staged gameplay patch and the same bounds change.

The iPad's workspace initially failed at
`AirPlay power capability configuration failed`. Its installed
`macwsworkspacectl` predated the `configure-airplay-power` subcommand
required by the installed startup script. Rebuilding the tool from the
checked-in source and installing matching copies at the host and chroot
paths restored startup. The next launch recorded
`AirPlay AWDL-Solo capability configured through Apple's settings API.`
and the Host presented the recovered desktop.

The normal offline shortcut route then launched CS2 PID 28227 on the
candidate hook. Dust II Deathmatch in Practice showed the first-person
weapon, HUD, textures and shadows. Host samples started after the game
acquired its relative-pointer route at `1796992525.703`. The existing
1280×800 Low, FSR 3 and AA-off settings were used. The three 12.1-second
windows counted 671, 629 and 734 distinct presented frames, or **55.38,
51.96 and 60.67 FPS** (**56.00 FPS** over 36.32 scored seconds). The
1% lows were 39.98, 29.98 and 34.27 FPS, with 0, 25 and 0 missing
sequences. All three windows recorded zero Host command errors. Thermal
state was nominal at 24.69–25.00 °C.

The verified arm64 hook (SHA-256
`98b99e4a8a0ddeaa1cf3397c9f6ecd4179a895b8253a155d846c350b0d6e077a`,
UUID `425D0427-3205-3689-AC31-E04C6B9061FC`) was installed in the
game-specific runtime after the trial. The previous inode was retained
and checked against the release hash. The installed MoltenVK and hostd
also matched their pretest hashes. Both GPU observer markers had been
removed before the verified installation.

### Trailerless compute records in the subsequent official match

The installed hook started through the Control Center's online confirmation
and queued official Casual. Process 29892 acquired the relative pointer at
`1796992927.845`, then hostd logged its exit at `1796992935.203`.
Launchd recorded exit status 11. Steam's latest connection state was
`Logged On`, with no new state in its connection log during this interval.

The instrumented repeat (PID 30739) reproduced the failure after match
entry. The matched Metal callback read `submitSerial=13749 fixed=170 ...
code=1 description=Internal Error (00000103:Internal Error)`. MoltenVK
reported device loss, then the guest logged `fatal signal 11 in guest code,
address 0`. The recorded command stream was 322,096 bytes (SHA-256
`e88bce9a7eb6107eb9c805b31836f01392a2c1a08b6ef1706dacf6f79e34b170`)
and the resource list was 72,192 bytes (SHA-256
`b774fcea471f530e63f8420d2e783fac2c94e17f8f1f03190f42a042e1c01768`).

The list validated with 172 vendor entries and two event commands. Entries
13 and 30 were the only vendor entries still carrying the macOS core size
(`0x1e8/0x1b8`). Each matched the known opcode-zero trailerless compute
structure, with topology pairs `9/7` and `0/0` instead of `5/1`.
Their independently validated resource lists contained 11 and 15
resources. The checked-in variant admits these pairs only when the exact
CS2 launch and opcode-zero policies are active. Local replay translates
exactly those two records, preserves the topology and resource bytes and
both event commands, and updates the ranges for the 32 bytes removed.

The device trial used the CS2-only macOS-platform arm64 hook with SHA-256
`9b46c83e5e5b9d1fc221fccd5353c8bc1b32492f639836d45497f77722027fe9`.
It launched through the normal online confirmation as PID 38339. Host
logged relative-pointer acquisition at `1796998123.236` and process exit
at `1796998128.123`. This run reported a different GPU failure:
`Caused GPU Address Fault Error (0000000b:kIOGPUCommandBufferCallbackErrorPageFault)`,
followed by device loss and guest SIGSEGV. The launch log establishes the
error category and order. It does not identify the faulting address or
prove a buffer lifetime violation. The trial restored the previously
installed group-bound hook on exit.

An instrumented official repeat with the same hook (PID 41876) held the
relative-pointer route from `1796999384.718` to `1796999452.978` and
stayed running after that interval. It logged no device loss or fatal
signal and produced no error-triggered resource dump. Host screenshots
showed the Steam workspace during this repeat, so this input timeline
alone does not establish visible gameplay, sustained gameplay FPS or the
cause of the route release. The bounded test ended and again restored
the previously installed hook.

The three successful offline frame-rate windows averaged 17.86 ms per
distinct presented frame. In the third window, the iOS Host recorded a
25.01 ms p95 presentation interval for PID 28227. The profile contained
zero input-to-visible samples. These are frame delivery measurements.
Official-match RTT and physical input-to-screen latency remain unmeasured.

### Descriptor copies and a revoked Host GPU connection (2026-12-12)

The installed MoltenVK's legacy argument-buffer path carried
`lastDstSet` from the write phase of `vkUpdateDescriptorSets` into its
copy phase. A single call that wrote set A, copied into B, then copied
into A rebound the shared Metal argument encoder to B for the first
copy. The second copy compared its destination with the still-cached A
and skipped the required rebind. CPU descriptor metadata and the GPU
argument buffer consequently described different resources.

The [native replay](moltenvk-descriptor-copy-replay.cpp) makes those legal
Vulkan updates and dispatches a shader that increments the two selected
buffers. On the exact installed driver
(`a971ac1365d17e0d01b505e012e789ee7af9fdb8640b8138562dd6d76f6a6d03`),
separate calls and copy-only calls passed 100 iterations each. The mixed
call failed immediately with `[12,22,34], expected [11,23,34]`.
The [patch](moltenvk-descriptor-copy.patch) clears the write-phase cache
before the copy loop. It applies to the same source after the retained
buffer-address lifetime patch using `git apply --unidiff-zero`.
All three scenarios then passed 100 iterations
each on native M1 Metal. Run the replay with
`MACWS_MVK_USE_LEGACY_ARGUMENT_ENCODERS=1` and
`DYLD_LIBRARY_PATH` pointing to the tested dylib under the name
`libMoltenVK.1.dylib`. The replay requires the Vulkan and SPIRV-Tools
headers and SPIRV-Tools library used by the MoltenVK build.

The corrected macOS-12.0 arm64 driver has SHA-256
`c1e188ea1282f220f1ba41f79e54163862866bdaa2f1f6209c82794844087f7f`.
This numeric regression establishes the descriptor defect. It does not
yet establish that CS2 made the same mixed call at the earlier page fault.

A separate runtime failure explained the stale Steam snapshots. The
existing Host process logged
`MTLCommandBufferErrorDomain Code=4 "Ignored (for causing prior/excessive GPU errors) (00000004:kIOGPUCommandBufferCallbackErrorSubmissionsIgnored)"`.
Three later 12-second windows received 548–557 game drawables each, while
recording zero unique visible frames and one Host command error per
submission. A readback of the game's own completed IOSurface showed a
textured Dust II Deathmatch scene. Those windows are rejected as visible
FPS measurements.

Restarting only the native Host restored its presentation at
`1797007368.523`, with `status=4 error=nil`. The Host now suspends the
failed Scene on `MTLCommandBufferErrorAccessRevoked` and asks hostd for
a process restart. The daemon requires the requesting XPC peer to be the
installed native Host, validates the Metal error domain/code, serializes
the restart and admits at most one recovery per minute. An ordinary
control-probe request was rejected with
`显示恢复请求身份或错误类型无效`. The actual revoked-connection recovery
was witnessed through the manual restart. An automatic recurrence has
not yet been accepted on the device.

Screenshot and performance-gesture URLs now honor the existing
`?pid=<target>` Scene selection. This produced a fresh first-person
game screenshot for PID 55747 through the native Host. The minimal
descriptor patch ran in that game with an otherwise game-only fatal
crash observer. Three 12.1-second Dust II Deathmatch samples presented
386, 389 and 403 unique frames at **31.79, 32.15 and 33.31 FPS**, with
**23.99 FPS** 1% lows, zero Host command errors and zero missing
sequences. Thermal state remained nominal at 29.19–29.50 °C.

The 24-click Host gesture scenario completed successfully. Seventeen
input-to-presentation pairs in the first scored window measured a
**37.54 ms** median and **51.03 ms** p95. This metric starts at Host
software input dispatch and ends at a subsequently completed target
drawable's visible callback. Physical keyboard, Bluetooth and panel
scanout latency and official-server RTT are outside that measurement.

The native Host and hostd builds and 677 local tests passed, with 13
tests skipped. A subsequent online trial lost its SSH connection before
its launch could be accepted. Its final cleanup and the final optional
game-runtime installation require a reachable device.


### Exact source identity for cached texture views (2026-12-12 evening)

The previously tested runtime changes were still being restored to older
functional artifacts by the bounded trial's cleanup. Before this evening's
repeat, the installed game hook was promoted to SHA-256
`9b46c83e5e5b9d1fc221fccd5353c8bc1b32492f639836d45497f77722027fe9`
and the descriptor-copy driver to
`c1e188ea1282f220f1ba41f79e54163862866bdaa2f1f6209c82794844087f7f`.
The current native Host and hostd were also installed and hash checked.
Trial cleanup now restores this functional baseline, removing only its own
diagnostic observer and markers. An accepted functional revision must be
installed and verified separately before calling the work deployed.

The corrected baseline still failed. PID 12783 loaded Dust II Training Day,
reported `Internal Error (00000102:Internal Error)`, lost its Vulkan device,
and raised a guest SIGSEGV at nominal thermal state near 27.2 degrees C.
The official Casual repeat, PID 15304, failed in native `objc_msgSend`:

```text
lr-base=0x2430ac symbol=_ZN3AGX13ContextCommonINS_3G138EncodersENS1_7ClassesENS1_10ObjClassesEE18useResourcesCommonEPPK18IOGPUMetalResourcej31eAGXAllocationListResourceFlagsSA_+0x70
MVKMetalComputeCommandEncoderState::prepareComputeDispatch +0x140
```

RE-confirmed in the installed minimal driver: `prepareComputeDispatch`
starts at `+0x2e758`; its `+0x2e894` call is the deferred read/write
`useResources:count:usage:` operation, immediately before return address
`+0x2e898`. This locates the native failure without attributing the earlier
0x102 to the same cause.

Read-only allocation-history instrumentation then reproduced the problem
while loading official Casual, PID 19785. It records a concrete texture
being registered, removed by the view-cache refresh, and later submitted
through the stale descriptor. Selected verbatim lines:

```text
MacPad live-history phase=descriptor-add object=0x74cd0a8b0 event=31528 kind=A list=0x136091e80 caller=0x3400773e8 image=/usr/local/share/macws/cs2/libMoltenVK.dylib offset=0x773e8 symbol=_ZN17MVKImageViewPlane13getMTLTextureEv
MacPad live-history phase=descriptor-add object=0x74cd0a8b0 event=31529 kind=R list=0x136091e80 caller=0x3400772c0 image=/usr/local/share/macws/cs2/libMoltenVK.dylib offset=0x772c0 symbol=_ZN17MVKImageViewPlane13getMTLTextureEv
MacPad resource-lifetime diagnostic phase=compute-readwrite-flush object=0x74cd0a8b0 observation=3 bufferLive=0 textureLive=0 class=0x244f13080 name=UNKNOWN storage=18446744073709551615
```

That diagnostic driver has SHA-256
`ac7d271d474268c99335a46dbe211a15a70fa06ee1441342eec5c39cd99da1f0`.
Its exact `getMTLTexture` disassembly at `+0x772bc` calls
`MVKLiveList::remove`; the following instruction at `+0x772c0` loads the
same object for release. Another captured retired object still had class
`AGXG13GFamilyTexture` and Private storage, so missing live-list membership
alone was not treated as proof that every observed object was already freed.
The game subsequently reported GPU page fault `0000000b` and device loss.

The cache inferred the view's source by walking `parentTexture` and checking
IOSurface IDs. A view of a separate heap alias does not have the original
image texture as its parent or root. That inference can therefore reject
a still-current source and destroy a view already named by a descriptor.
The [source-key patch](moltenvk-view-source-key.patch) records and retains
the exact texture passed to view creation. Cache reuse compares that source
identity directly. A genuinely changed source still invalidates the cache;
a nil view creation still fails. Releasing the view also releases its source,
which prevents pointer reuse from masquerading as the same source. The
patch adds no blanket lifetime bypass, fake resource or all-resource-live-check
workaround. Apply it after the retained earlier optional driver patches with
`git apply --unidiff-zero`.

The [native regression](moltenvk-view-source-key-replay.mm) uses the pinned
MoltenVK internal headers and Vulkan API. It creates an ordinary image view
and a real heap-backed 3D-to-2D-array view, queries each 100 times and copies
real texture bytes through a Metal blit encoder. Build it with the same
include/define flags as `MVKImage.mm`, link the tested `libMoltenVK.1.dylib`,
Foundation, Metal and IOSurface, and run with
`MVK_CONFIG_USE_METAL_HEAPS=1 MVK_CONFIG_DEFER_SHADER_WRITE=0`.
The ordinary view had zero identity changes in both versions. The old driver
recreated the heap-alias view **100/100** times; the source-key driver
recreated it **0/100** times. Both view types returned **1024/1024** expected
bytes in the GPU readback. The existing three descriptor-copy scenarios
also passed 100 iterations each on the source-key driver.

The source-key arm64 driver has SHA-256
`51da0ff0843aaa70cf3c5ae9bb14a76019964cf42e2568a293c16955b380278f`.
The first new Control Center official-Casual run (PID 20802) loaded Mirage,
acquired and released relative input, then returned to a Steam connection
error dialog. It stayed alive until the independent bounded cleanup after
about 12.4 minutes, with no logged GPU device loss or fatal signal. No
first-person interval was captured, so this is not an accepted in-match
frame-rate or all-match stability result. The driver was subsequently
promoted to the normal optional runtime and its hash was verified, with the
production hook restored to `9b46c83...`. Menu and loading time are excluded
from gameplay acceptance. Steam's client connection log remained `Logged On`;
that does not establish the state of the game's individual Steam API pipe.


The Steam-cold repeat (PID 25753) did not provide an accepted window or
interactive menu. Its first target snapshot remained dim, and Host logged
`direct-drawable-join-miss` rather than the completed fullscreen ownership
witness. The bounded run ended after about 19.6 minutes without a logged
GPU device loss or fatal signal. That uptime is rejected as stability
acceptance. Two finite native main-thread samples resumed the thread before
unwinding. In the second capture, eight of ten register witnesses returned
through `cs2metal_linux::threads::futex_neutral +0x240`, then
`threads::futex +0x1c` and `syscall::handle +0x4a8`. The actual host executable
hash was `0bdd5e8715ee5d7a3d3f16eef325090694f8f5ce10c22697bdc955533f6db6d9`.
This records a wait location, not its cause. A standalone Steam API probe
supplied no successful API endpoint and does not establish BLoggedOn state.
A subsequent game-only warm restart again showed the ordinary signed-in
menu. Native iOS HTTPS controls returned 200 for both the Steam store and
Apple; those controls do not prove the chroot game's Steam session is valid.


The next warm Control Center run, PID 31762, used one finite replay of the
observed Practice → Deathmatch → Dust II menu sequence. Host snapshots
showed first-person buildings, weapon, crosshair and HUD with normal color;
the earlier monochrome respawn frame was followed by ordinary colored
play. The round timer advanced from 8:34 through 5:34 to 0:22. A finite
W/Shift/A/D delivery completed while the game remained running. This is a
software input exercise, not a Bluetooth latency measurement.

Six exact-owner Host windows at the unchanged 1280×800 Low profile
(saved FSR setting `3`, AA off) measured:

| Period | Unique visible FPS, three 12.1-second windows | 1% low | Host errors / missing sequences | Temperature |
| --- | --- | --- | --- | --- |
| Earlier active play | 45.33 / 50.75 / 50.73 | 34.27 FPS | 0 / 0 in every window | 29.19–29.29 °C, nominal |
| Later active play | 31.15 / 30.91 / 30.83 | 23.99 FPS | 0 / 0 in every window | 30.09–30.19 °C, nominal |

The first set counted 1,777 unique presentations over 36.313 seconds
(**48.93 FPS**). The later set is also a valid gameplay observation and
prevents a sustained-40-FPS claim. Scene/view, game state and thermal history
were not held identical between those periods; this is not a controlled
performance-gain or energy comparison with the previous driver. Official
match continuity and cold startup remain separate unresolved acceptance
items.


The independent guard ended this last run at epoch `1797080889`, about
15.8 minutes after game acceptance. Its log contains no device-loss or
fatal-signal line. The last accepted first-person capture was still at
round time 0:22; the later screenshot occurred after controlled cleanup
and showed Steam. Therefore round-end and next-map pixels are **not**
accepted by this run. Cleanup restored the production hook and retained
the source-key driver, and the recorded thermal endpoint was nominal at
31.19 °C.
