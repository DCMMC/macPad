# WindowServer GPU recovery during Steam launches on December 25, 2026

The iPad14,5 ran iPadOS 16.0 (20A8372) and Ventura 13.4 (22F66).
The [CS2 game log](cs2-drawable-submit-20261225.md) for PID 4988 reported
an innocent victim during GPU recovery. To test the desktop independently,
we ran the [Hearts of Iron IV](hoi4-steam-audio-20261224.md) launcher from
the Steam library with CS2 closed. Times below are device local (UTC+8).
Steam's guest log clock was 16 hours behind. All captures stayed local.

## Two errors in separate submissions

Runtime-confirmed via WindowServer.err, PID 34201. The first submission
already reported internal status 0x100, long before any new game launch.
The observation number is a diagnostic counter, not a frame number.

~~~text
#### AGX_SUBMIT_DIAG #1 TEMP-KCMD-WRAPPED-FIX match=1 type9=0x10 subtype1@0x10 span=0x858->0x838 range=0x10..0x868->0x848 storage=0x868->0x848 flatten=iOS-direct final=0x820
#### IOGPU-CALLBACK-BUFFER-ERROR observation=1 commandBuffer=0x11306a5b0 submitSerial=1 fixed=1 code=1 description=Internal Error (00000100:Internal Error) start=0x4da3c06beb end=0x4da3c06bf4
#### IOGPU-CALLBACK-BUFFER-ERROR observation=32768 commandBuffer=0x113337a80 submitSerial=87842 fixed=1 code=1 description=Internal Error (00000100:Internal Error) start=0x5c6991d19a end=0x5c6991d19a
~~~

Runtime-confirmed via `s107291_q107305_d0_post_kcmd.bin` in the first
bounded ring. This 0x820-byte result declared 0x30 bytes at +0x24 and
two entries at +0x804. Only one 0x18-byte entry fits after +0x808.
Here is the entire remaining tail from +0x7f8.

~~~text
000007f8: 0000000000000000 0000000002000000
00000808: 0000eeee00000000 0000000000600500
00000818: 0c00000043000001
~~~

The [record replay](../../misc/test_agx_zero_depth.py) also checks a
captured second entry. For the exact 0x868-byte command, validate both
the byte count and the raw count at record +0x824 before any mutation.
Remove the two measured 0x10-byte windows and the 0x10-byte leading
wrapper. Retain all 0x838 bytes of the normalized command. Drop only the
0x18-byte segment-list prefix and update the range and storage ends.
The one-entry native control remains valid for its own geometry.

Runtime-confirmed via WindowServer.err for PID 49196. The first submit
now had both entries. No 0x100 observation appeared in this generation.
A Steam launch still produced a page fault. The corresponding game
exited with code zero. An application exit status alone missed the fault.

~~~text
#### AGX_SUBMIT_DIAG #1 TEMP-KCMD-WRAPPED-FIX match=1 type9=0x10 subtype1@0x10 span=0x858->0x838 range=0x10..0x868->0x848 storage=0x868->0x848 flatten=iOS-direct final=0x838 entries=2 last_gid=0xe
#### IOGPU-CALLBACK-BUFFER-ERROR observation=1 commandBuffer=0x10efca6c0 submitSerial=5450 fixed=1 code=3 description=Caused GPU Address Fault Error (0000000b:kIOGPUCommandBufferCallbackErrorPageFault) start=0x6d248aeddd end=0x6d248bdc1e
#### AGX_FAST_RING dumped reason=iogpu-raw-callback-page-fault commandBuffer=0x10efca6c0 requested=5450 matched=5450 entries=48 byteEntries=16 range=5405..5452 path=/tmp/macws_fast_submit_error_49196_1
~~~

Runtime-confirmed via wg01a.oslog, wg01b.oslog, wg01d.oslog and
wg02b.oslog. The first generation also logged restarts at 02:23:25,
02:29:36 and 02:32:32.

~~~text
2026-12-25 02:18:20.308 F  kernel[0:52b] (IOGPUFamily) void IOGPUCommandQueue::retireCommandBuffer(IOGPUEventFence *): Immunity for app[WindowServer] with 2 GPURestarts in 152 submissions.
2026-12-25 02:54:38.815 F  kernel[0:52b] (IOGPUFamily) void IOGPUCommandQueue::retireCommandBuffer(IOGPUEventFence *): Immunity for app[WindowServer] with 2 GPURestarts in 143 submissions.
~~~

## What the faulting commands referenced

Runtime-confirmed via the post-translation KCMD, matching resource
properties and sent request in each ring. The dimensions at +0x3b0 and
+0x670 agree. GID and VA below identify one referenced allocation.
The callback provides no fault address. It cannot identify which access
faulted.

| WS PID | Serial | KCMD SHA-256 prefix | Size | Geometry | Entry | GID | VA | Request +0x58 |
|---|---:|---|---|---|---|---|---|---|
| 34201 | 107294 | 21bc3a1176a5b5e6 | 0x850 | 2732×2104 | +0x838 | 0xd9 | 0x1519320000 | 0 |
| 49196 | 5450 | f427fe5a092e8a8e | 0x850 | 2732×2104 | +0x838 | 0x69 | 0x151d798000 | 0 |
| 53694 | 6638 | 992dd34b8b875a3d | 0x838 | 2×2 | +0x820 | 0x127 | 0x1500c78000 | 0x40000 |

All three property lists say `"IOSurfaceName" => "MacWS native pf550 scratch"`.
Archive SHA-256 prefixes are `fecf949228b5c9b1`, `591f414625719963`
and `44efc36125b48228` in row order.

**Rejected experiment.** Passing the compression span in the matching
surface import did not prevent a new reset. Runtime-confirmed via
WindowServer.err PID 53694 and wg03a.oslog. The first logged victim and
the first logged page fault belong to different submissions. The final
adapter leaves the import metadata unchanged.

~~~text
#### MTL_TEX PF550-SURFACE: 2732x2104 tiles=171x132 surface=0x11d67dcc0 id=382 alloc=0x1c0dc00 actualAlloc=0x1c0dc00 rawCompressionType=0 rawHeightInTiles=0 compatibleCompressionType=3 compatibleHeightInTiles=132
#### AGXIOC type=0x82 patch #7875: scopeID=0x17e scopePlane=0 f14=0x2430 +0x30 {0,0}→{0x17e,0} +0x38 {0x17e,0}→0 +0x40 0→0 +0x50 0→0x380888300 +0x58 0x380888300→0x40000
#### IOGPU-CALLBACK-BUFFER-ERROR observation=1 commandBuffer=0x11d870950 submitSerial=6637 fixed=1 code=1 description=Discarded (victim of GPU error/recovery) (00000005:kIOGPUCommandBufferCallbackErrorInnocentVictim) start=0x714c5ef03b end=0x714c60614b
#### IOGPU-CALLBACK-BUFFER-ERROR observation=2 commandBuffer=0x11d877240 submitSerial=6638 fixed=1 code=3 description=Caused GPU Address Fault Error (0000000b:kIOGPUCommandBufferCallbackErrorPageFault) start=0x714c606288 end=0x714c60628b
2026-12-25 03:07:02.394 F  kernel[0:52b] (IOGPUFamily) void IOGPUCommandQueue::retireCommandBuffer(IOGPUEventFence *): Immunity for app[WindowServer] with 2 GPURestarts in 806 submissions.
~~~

## Matching the actual texture request

Runtime-confirmed via tview2b.out, tguest1.out, tview3.out and
tguest2ag4.out. An allocation-only UID 501 probe used the descriptor
reader in [iosclear_ref.m](../../misc/iosclear_ref.m). The application
asked for a **private** shader-readable render target. Supplying a
compressed scratch IOSurface changes the initializer and the layout.
The native explicit surface and the previous scratch path agreed with
each other. The native and guest private calls also agreed with each
other. No command buffer was submitted by these probes.

~~~text
GPU=Apple M2 GPU class=AGXG14GDevice page=16384
SURF 2732x2104 alloc=0x1c0dc00 bpr0=175104 bpr1=43776 plane0=0 plane1=0x164b000 texture=AGXG14GFamilyTexture size=0x1c0dc00
TEXTURE-DESC role=scratch texture=0x1317269a0 impl=0x131726bb0 2732x2104 pf=550 gpu40=0x1504f78000 descOff=0x190 layout=3 compressed=1 extended=1 address=0x1504f78000 extendedLow36=0x15065c3000 extendedRaw=0xaa15065c300 bytes=32b30ab6aadc200000e03d4185802a8000c36550a10a0000
HEAP 2732x2104 size=0x1b6d67c align=0x10
TEX 2732x2104 cls=AGXG14GFamilyTexture size=0x1b70000
TEXTURE-DESC role=private texture=0x131d0bdd0 impl=0x131d0ad40 2732x2104 pf=550 gpu40=0x1500028000 descOff=0x180 layout=0 compressed=0 extended=1 address=0x1500028000 extendedLow36=0x1501618000 extendedRaw=0xaa150161800 bytes=02b30ab6aadc200000a000400580aa8000181650a10a0000
GPU=Apple M1 class=AGXG13GFamilyDevice page=16384
TEX 2732x2104 cls=AGXG13GFamilyTexture size=0x1b70000
TEXTURE-DESC role=private texture=0x12e71dea0 impl=0x12e71e0b0 2732x2104 pf=550 gpu40=0x1500018000 descOff=0x190 layout=0 compressed=0 extended=1 address=0x1500018000 extendedLow36=0x1501608000 extendedRaw=0xaa150160800 bytes=02b30ab6aadc2000006000400580aa8000081650a10a0000
~~~

We compared all three 64-bit words, masking only the two address
fields (36 bits starting at bit 2 of word one and bit 0 of word two,
numbering from zero). We separately compared the distance between planes.
Every XOR was zero, including the 2×2 case with a private allocation of
0x8000 bytes. These are the comparison results for the final library with
diagnostic flags off in the probe.

~~~text
1140 798 private 0x37c000 XOR 0x0 0x0 0x0 0x0
2732 2048 private 0x1558000 XOR 0x0 0x0 0x0 0x0
2732 2104 private 0x15f0000 XOR 0x0 0x0 0x0 0x0
2 2 private 0x4000 XOR 0x0 0x0 0x0 0x0
2732 1868 private 0x1378000 XOR 0x0 0x0 0x0 0x0
2388 1668 private 0xf34000 XOR 0x0 0x0 0x0 0x0
2732 2080 private 0x15b0000 XOR 0x0 0x0 0x0 0x0
~~~

The final route requires iPad14,5, build 20A8372, AGXG13GFamilyDevice
and guest AGXMetal13_3 UUID 727C250E-554D-3921-A5B3-48DAE6195B79.
It passes the private 2D PF550 descriptor to the original allocator
with usage 0x5, one level, one sample, depth and array length one.
It propagates a failed allocation. Explicit surface imports, memoryless
textures, other formats and unmeasured device profiles keep their own
paths. No new runtime switch is needed.

## Desktop and game trials

Runtime-confirmed via WindowServer.err PID 60421, gameprocess_log.txt
and steam-runtime.log. This first candidate also allowed shared storage.
All 40 logged targets used private storage. The production version narrows
eligibility to that observed mode. Five launches went through Steam's
first option and the macPad panel. The base game ran in PIDs 61488, 62019
and 63452. New East Asia ran in 62478 and 63066. All five showed the
Chinese menu and exited with code 0. PID 62478 also had bridge tracing.
The empty playset was restored before launching CS2.

~~~text
#### MTL_TEX PF550-PLAIN #9 2732x2104 storage=2 usage=0x5 device=AGXG13GFamilyDevice native=1
#### MTL_TEX PF550-PLAIN #10 2x2 storage=2 usage=0x5 device=AGXG13GFamilyDevice native=1
#### AGX_SUBMIT_DIAG #92647 TEMP-KCMD-WRAPPED-FIX match=32768 type9=0x10 subtype1@0x10 span=0x858->0x838 range=0x10..0x868->0x848 storage=0x868->0x848 flatten=iOS-direct final=0x838 entries=2 last_gid=0x162
#### MACWS-AUDIO queue retired pid=62478 pulls=7529 short=0 errors=0
#### MACWS-AUDIO queue retired pid=63452 pulls=15758 short=0 errors=0
[2026-12-24 11:53:11] AppID 394360 no longer tracking PID 63452, exit code 0
~~~

There was no logged desktop callback error in this generation, including
the following 39-minute [offline CS2 trial](cs2-drawable-submit-20261225.md).
Filtering available unified logs from 03:35:36 through 04:32:27
(wg04f.oslog and wg04cs1–3.oslog) found no matching restart. The archive
warned of partial or missing metadata. The page-fault hypothesis concerns
the previous substitution of an external surface for a private texture.
The exact faulting address and the first online failure remain unproven.

The two signed general libraries were installed on fresh inodes after
the desktop stopped. The package and guest digests matched.

| Slice | UUID | SHA-256 |
|---|---|---|
| arm64 | 40FA0E21-EB57-3D74-90CC-D84B15938DE7 | `0ef6f96635f2206dc64ae4afea9946149013c516c45f3c95815630c774160032` |
| arm64e | 5EF55088-8745-33D1-B8E7-DF1D4651462B | `cd8d41d5047c2050d82ba2a675da702b2d7dda5d9ed8a6312f09e3215e508ae1` |

Runtime-confirmed via WindowServer.err PID 73026 and gameprocess_log.txt.
The restricted build reached the New East Asia menu on PIDs 74098, 74883
and 75498, followed by the base game on 76006. PID 74098 had the separate
[mutex failure](hoi4-steam-audio-20261224.md) on exit. This did not
generate a desktop callback error. Both Steam entries still used the stock
game files.

~~~text
#### MTL_TEX PF550-PLAIN #10 2732x2104 storage=2 usage=0x5 device=AGXG13GFamilyDevice native=1
#### MTL_TEX PF550-PLAIN #11 2x2 storage=2 usage=0x5 device=AGXG13GFamilyDevice native=1
[2026-12-24 12:53:08] AppID 394360 no longer tracking PID 76006, exit code 0
~~~

### Further use of the signed desktop

Runtime-confirmed via WindowServer.err, generation 73026. The first
35 logged PF550 allocations through the [Mirage trial](cs2-drawable-submit-20261225.md#mirage-a-with-the-revised-game-hook)
had `native=1`. At the 05:18:47 sample after additional Steam launches,
64 of 64 reported `native=1`. The generation then included 225 clean
callback samples and no callback error record. These sampled desktop
records have different coverage from the game's per-callback log.

~~~text
#### IOGPU-CALLBACK-BUFFER-CLEAN commandBuffer=0x15600ab20 class=AGXG13GFamilyCommandBuffer submitSerial=69148 fixed=26 target=0x0 start=0x98d9a663fe end=0x98d9a72ae8 pipelineMapped=NO
~~~

Filtered unified logs for 04:34:50–05:05:12 on December 25 returned no
matching kernel restart or ReportCrash GPU events. Each query reported
`log: warning: The log archive contains partial or missing metadata`.
The observation cannot exclude an unrecorded event.
