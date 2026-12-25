# CS2 frame ownership and command submission on iPad14,5, December 24–25

The device ran iPadOS 16.0 (20A8372) with the existing Dopamine and
Ventura 13.4 (22F66) workspace. The optional runtime executable retained
UUID A5DBF2C5-1F84-35CF-87B6-691580BF94B7 and SHA-256
`0bdd5e8715ee5d7a3d3f16eef325090694f8f5ce10c22697bdc955533f6db6d9`.
All new match trials used offline practice. The first online process was
already running. Keep raw logs, command bytes and captures private. Game
log hashes below are over the uncompressed streams.

## Two device losses

Runtime-confirmed via the original launch.log and MacWSHostd.log for PID
44995. The failure followed a queue submit. The initial error is insufficient
to infer RAM exhaustion or a particular offending command.

~~~text
1798117521.779 cs2-launch-profile pid=44995 size=1280x800 audio=macpad job=UIKitApplication:com.macwsguide.cs2-online
[mvk-error] VK_ERROR_OUT_OF_DEVICE_MEMORY: Lost VkDevice after MTLCommandBuffer "vkQueueSubmit MTLCommandBuffer on Queue 0-0" execution failed (code 1): Internal Error (00000103:Internal Error)
2026-12-24 05:19:56.819 cs2[44995:213643] Error:  FATAL ERROR: Vulkan encountered unrecoverable error VK_ERROR_DEVICE_LOST.
cs2metal: fatal signal 11 in guest code, address 0
1798118397.129 app-session exit id=cs2 pid=44995 witness=supervisor:path-or-process-absent
~~~

Runtime-confirmed via cs2-4988.log (SHA-256 prefix `adaa766575bd6ebb`),
gpu4988.oslog (`a87d985a736a0e77`) and MacWSHostd.log. Here the Metal
callback explicitly names a victim of recovery. The host timestamps in
these clips are 16 hours ahead of Steam and the guest. Restart and fatal
error are about 161 ms apart. This identifies a second failure path.

~~~text
2026-12-24 21:33:58.251 F  kernel[0:527] (IOGPUFamily) void IOGPUScheduler::hardware_error_interrupt(IOInterruptEventSource *, int): GPURestartBegin stampIdx=10 type=1
2026-12-24 21:33:58.253 F  kernel[0:52b] (IOGPUFamily) void IOGPUCommandQueue::retireCommandBuffer(IOGPUEventFence *): Immunity for app[WindowServer] with 2 GPURestarts in 314 submissions.
[mvk-error] VK_ERROR_OUT_OF_DEVICE_MEMORY: Lost VkDevice after MTLCommandBuffer "vkQueueSubmit MTLCommandBuffer on Queue 0-0" execution failed (code 1): Discarded (victim of GPU error/recovery) (00000005:kIOGPUCommandBufferCallbackErrorInnocentVictim)
2026-12-24 05:33:58.412 cs2[4988:22352] Error:  FATAL ERROR: Vulkan encountered unrecoverable error VK_ERROR_DEVICE_LOST.
cs2metal: fatal signal 11 in guest code, address 0
1798119239.253 app-session exit id=cs2 pid=4988 witness=supervisor:path-or-process-absent
~~~

Runtime-confirmed via gputimeline.oslog (prefix `c68614b75c9190c5`) and
gpu28343.oslog. WindowServer had restart accounting before PID 4988.
Restart events also occurred around a successful menu Quit. The filtered
archives reported partial metadata. They cannot rule out missing events.

~~~text
2026-12-24 21:32:30.235 F  kernel[0:52b] (IOGPUFamily) void IOGPUCommandQueue::retireCommandBuffer(IOGPUEventFence *): Clean slate for app[WindowServer] with 572 GPURestarts in 0 submissions.
2026-12-25 00:59:30.808 F  kernel[0:527] (IOGPUFamily) void IOGPUScheduler::hardware_error_interrupt(IOInterruptEventSource *, int): GPURestartBegin stampIdx=10 type=1
2026-12-25 00:59:30.906 F  kernel[0:527] (IOGPUFamily) void IOGPUScheduler::hardware_error_interrupt(IOInterruptEventSource *, int): GPURestartBegin stampIdx=10 type=1
2026-12-25 00:59:30.909 F  kernel[0:52b] (IOGPUFamily) void IOGPUCommandQueue::retireCommandBuffer(IOGPUEventFence *): Immunity for app[WindowServer] with 2 GPURestarts in 291 submissions.
~~~

## Command buffer lifetime and range checks

RE-confirmed via the installed Ventura IOGPU (CE2B5551-857F-3EDD-9E4F-435215CC8C27)
at base 0x19d140000 and AGXMetal13_3 (727C250E-554D-3921-A5B3-48DAE6195B79)
at base 0x1e53dd000. The generic 40-byte value at IOGPU+0x9074 is overridden
by the 56-byte AGX method at AGXMetal13_3+0x3798c4. The submit loop caps
each batch at 32, fills the two completion fields at +16 and +24 and
advances by the reported stride. The driver passes the product to selector
30. These are the relevant instructions from submit, fill, cmdsize,
agxsize and driver_submit.

~~~text
19d145f68 mov w23, #32
19d145ffc bl 0x19d176de0 cmdBufArgsSize
19d146058 bl 0x19d177460 fillCommandBufferArgs:commandQueue:
19d1460dc add x24, x24, x21
19d143d94 str x0, [x20, #16]
19d143dec str x0, [x20, #24]
19d149074 mov w0, #40
1e57568c4 mov w0, #56
1e57568c8 ret
19d155ca0 stp x8, x22, [sp, #40]
19d155ca8 mul x5, x8, x22
19d155cb4 mov w1, #30
~~~

The original installed game hook (UUID 72A5C6E5-36AE-3A40-B174-F711F46BFD6E,
SHA-256 prefix `cf2c79ffaa9728a4`) already included an experimental
range change. A reconstruction matched all 35 file-backed sections.
Runtime-confirmed via c13961.gz (prefix `6ffa4834cf7cae38`) on the old
MoltenVK. A live callback owner was above the former 0x800000000 cutoff.
Its serial matched a successful completion.

~~~text
#### AGX-SPAN mapped n=19 sequence=132968 slot=0 descriptor=0x5aaabb030 self=0x805c620c0 storage=0x5c426d170 command=0x539414000 bytes=0x494f8 segments=0x443090000 list=0x135c0 serial=256839 fixed=160
#### IOGPU-CALLBACK-BUFFER-CLEAN commandBuffer=0x805c620c0 class=AGXG13GFamilyCommandBuffer submitSerial=256839 fixed=160 target=0x0 start=0x1b2ef4910f end=0x1b2efa43f3 pipelineMapped=NO
~~~

The new [optional hook](../../ports/cs2/libmachook/README.md) validates
mapped spans above the cutoff and rejects inconsistent counts, strides
and byte totals **before** editing the first entry. The prepared parser
previously modified the 55-byte truncated fixture. The new fixture leaves
its storage and command intact. In a private high-address replay of four
archived buffers the old range cutoff skipped both untranslated streams.
The mapped-range implementation normalized 252 and 200 records respectively
(0x7b6b8 to 0x79878 bytes and 0x5e318 to 0x5cbb8 bytes). The two normalized
streams stayed unchanged. This tests translation, not GPU execution.

A counterexample to assigning all crashes to the former range limit is
the December 23 c003/launch.log. The recorded owner was below the limit
and the descriptor address is unknown.

~~~text
#### IOGPU-CALLBACK-BUFFER-ERROR observation=1 commandBuffer=0x758813010 submitSerial=0 fixed=0 code=1 description=Internal Error (00000103:Internal Error) start=0xa4d424a5f9 end=0xa4d424a604
~~~

The new signed arm64 hook is 0434B836-FD05-354F-8184-F6EE84895D67,
SHA-256 `2b78780f0e4694792a3e9a82824b9651b63e55af292a21622013c0d25bb11e44`.
The arm64e build was checked separately. Only arm64 is used by this
optional runtime. The AGX diagnostic and capture markers default off.

## Late texture reads and queued presents

The original MoltenVK was 16275AFD-ED53-3AD8-9720-F83D30C8D4D3,
SHA-256 `da2e2d529807ec5d1b51aeaac3753b8b1a43908dab928af84256fae957bb511f`.
Its 2,765,376-byte __text matched the local control (SHA-256 prefix
`70e3cdcce34a1200`). RE-confirmed via QuartzCore CF853BBD-01B6-3F46-ADA1-EC70FD2DC9DC
+0x149dc. The getter tests the private pointer at +8 before loading the
cached texture at +16. The nil path goes through the warning logic.

~~~text
1879d29f0 ldr x8, [x0, #8]
1879d29f4 cbnz x8, 0x1879d2a08
1879d2a08 ldr x0, [x19, #16]
~~~

Runtime-confirmed via c27340.gz (`46476d5f73836edf`) with the temporary
observation hook. Five calls reached the getter with this pointer cleared.
RE-confirmed via libMoltenVK.dylib+0x76bac (`blr x8`) in
MVKImageViewPlane::getMTLTexture and +0x75cc8 (`bl 0x75b20`) followed by
+0x75cd0 (`b 0x2abd00`) in the drawable accessor. The return PCs below
symbolize to an image-view lookup during a descriptor update.

~~~text
2026-12-24 08:36:38.316 cs2[27340:129412] [CAMetalLayerDrawable texture] should not be called after already presenting this drawable. Get a nextDrawable instead.
#### CS2-TEXTURE priv=0 drawable=0x4581a01e0 caller=libMoltenVK.dylib+0x76bb0
#### CS2-TEX-STACK 1 libMoltenVK.dylib+0x76bb0
#### CS2-TEX-STACK 2 libMoltenVK.dylib+0x4ac9c
#### CS2-TEX-STACK 3 libMoltenVK.dylib+0x49384
#### CS2-TEX-STACK 4 libMoltenVK.dylib+0x4843c
#### CS2-TEX-STACK 5 libMoltenVK.dylib+0xff028
~~~

Keeping that same observer and changing only MoltenVK to EA081F7A-5AF8-3604-9A0B-F87EE83FD18B
(prefix `8e4a4dfe35c0114c`) kept the validated texture and drawable
together. PID 28343 completed Nuke, reached the podium and a new team
selection, played Cobblestone and quit. The observer logged zero late
reads. This was insufficient. After a desktop restart and removal of the
observer, PID 37031 produced a different sequence in c37031.gz.

~~~text
2026-12-24 09:27:09.844 cs2[37031:165303] addPresentedHandler cannot be called after drawable has been presented
2026-12-24 09:27:09.844 cs2[37031:165303] [CAMetalLayerDrawable texture] should not be called after already presenting this drawable. Get a nextDrawable instead.
2026-12-24 09:27:09.844 cs2[37031:165303] addPresentedHandler cannot be called after drawable has been presented
2026-12-24 09:27:09.844 cs2[37031:165303] Each CAMetalLayerDrawable can only be presented once!
~~~

A temporary event recorder in PID 37964 on Anubis did not reproduce this
sequence. It is absent from the deployed driver. The separate replay in
`ports/cs2/moltenvk/replay_drawable.py` uses the prepared acquisition,
accessor, handoff and release implementations. It holds one rendered
texture and queues two acquisitions before the first handoff. The old
implementation lost the rendered texture and returned the replacement
more than once. The revision releases the prior pair when ownership
actually passes to a waiter. It retains the drawable for presentation
before making it available and preserves the original signaling order.

Runtime-confirmed via the local Objective-C++ replay, in order from the
December 14 control to the first revision to the queued-acquire revision.
The callback, buffer-size and render-stage replays also passed against
the final signed build and independently prepared sources.

~~~text
retired reads=21 late=16 attempts=4 live=0 FAIL
retired reads=3 late=0 attempts=4 live=0 PASS
queued first=0 distinct=0 attempts=3 live=0 FAIL
queued first=1 distinct=1 attempts=4 live=0 PASS
~~~

The signed [MoltenVK profile](../../ports/cs2/moltenvk/README.md) produced
EB7D232F-83BA-391B-AAE2-69289EF6545B, SHA-256
`f785a467c08b97b5d0fd1bb1a1ccd4b0c2c398fad584f395162072d3477f83af`,
using the same build and code page settings as the
[December 14 driver](cs2-render-20261214.md). Both installed images were
verified, backed up and replaced on fresh inodes. The shader cache
revision is unchanged.

**THEORY** A queued acquisition could explain the duplicate presentation
in PID 37031. A same-frame trace is still required to assign that warning
to this interleaving. Neither this replay nor the high-address control
alone explains the original GPU resets. No Metal or Vulkan error is
reclassified, suppressed or retried.

## Offline observations

These counts come from the optional game hook. A clean callback count is
not a frame rate. The game, its Host and WindowServer have independent
streams. Each row below ended with `CSteam3Client::Shutdown`. No game
callback error or Vulkan device loss was observed in these rows.

| PID | Game log SHA-256 prefix | Clean callbacks | Visible evidence |
|---|---|---:|---|
| 13961 | `6ffa4834cf7cae38` | 334268 | Dust II through results, Ancient, Inferno and Mirage. Includes time waiting at team selection. |
| 27340 | `46476d5f73836edf` | 14271 | Nuke with the original driver and getter observer. |
| 28343 | `1410744c64d3c976` | 47962 | Nuke podium and Cobblestone, same observer, first driver change. |
| 37031 | `2f5d45f7a1afbceb` | 7519 | Nuke, movement and return to menu with the new hook. Duplicate warning above. |
| 37964 | `656e523ea5a0317f` | 11187 | Anubis with the temporary event recorder. |
| 39085 | `191b2087eab2070a` | 36862 | Final paired builds. Full Nuke deathmatch through the podium, next round and Dust II. No duplicate present message. |

Runtime-confirmed via macwshostd, the focused Host stream and launch.log
for PID 39085. Over approximately 17 minutes, the visible CT ammo counter
changed from 10 to 9 and from 50 to 49. The next team selection and map
were responsive. Thirty-four sampled frames showed no large magenta
region. This sampling cannot exclude a one-frame artifact.

~~~text
1798133856.936 cs2-launch-profile pid=39085 size=1280x800 audio=macpad job=UIKitApplication:com.macwsguide.cs2-offline
1798133915.952 direct-drawable-heartbeat pid=39085 layer=51 drawable=1366x1024 canvas=2732x2048 identity=focused-fullscreen-catalog
CSteam3Client::Shutdown
1798134882.826 app-session exit id=cs2 pid=39085 witness=supervisor:path-or-process-absent
~~~

The available unified logs from 01:20 to 01:54:56 on 25 December contained
no matching GPU restart for that trial. The archive warned of incomplete
metadata. WindowServer did report fresh resets later during Steam launches
of another game, with CS2 closed. Keep the shared desktop diagnosis open.

## Planting C4 in offline practice

The user reported a correlation with planting C4. The older device-loss
excerpts do not identify the match event. This test used a real plant in
competitive practice on Dust II after changing maps from Overpass and
Train deathmatch. Only local practice settings and the game's own console
were used to choose sides, remove bots and add a T bot. No public server
was joined. The test did not modify game content or save files.

Runtime-confirmed via MacWSHostd.log, MacWSHost.log and launch.log
(SHA-256 `5bd7de53f1d7a679f6ff0cec162e2f585bb3804bf320678474bca7897596a7d7`).
Game PID 64029 used the 0434B836 hook and EB7D232F driver above with
[WindowServer PID 60421](windowserver-pf550-games-20261225.md). No game
callback error, duplicate presentation warning or device loss appeared
among 119,092 clean callback records. Both the game and the desktop
diagnostics were on. The game exited from its menu after 38 min 53 s.

~~~text
1798142005.733 cs2-launch-profile pid=64029 size=1280x800 audio=macpad job=UIKitApplication:com.macwsguide.cs2-offline
1798142068.151 direct-drawable-heartbeat pid=64029 layer=181 drawable=1366x1024 canvas=2732x2048 identity=retained-live-fullscreen-canvas
CSteam3Client::Shutdown
1798144338.617 app-session exit id=cs2 pid=64029 witness=supervisor:path-or-process-absent
~~~

| Device time | Visible evidence in the exact window | Result |
|---|---|---|
| 03:56 | Overpass T side, motion and primary button. Ammo changed from 35 to 34. Train then loaded on CT side. | Both returned to menu. |
| 04:09–04:10 | Held E at B, C4 on the ground, $800 to $1100, red timer, flash, round win, next spawn. | Completed. |
| 04:15:22–04:16:41 | Released E during keypad input at B, resumed with E. Keypad frames at 04:15:55 and 04:15:57, $4600 to $4900, timer and explosion. | Completed. |
| 04:23:21–04:24:09 | At A, held the finger route, released during keypad input, then held the indirect pointer route. $8400 to $8700, red timer, round win. | Completed. |
| 04:25–04:29 | CT view, clock switched to planted indicator while covered, round transition. Planted indicator also visible in later rounds. | Continued. |

These are Host input records and captured pixels. The held button tests
used version 10 kind 28 with a full button mask and explicit release.
An earlier ordinary touch down and up did not give visual evidence of
a sustained hold and is excluded. The times are screenshot samples,
not exact server event timestamps. The first run could not reproduce
a crash simply by planting or observing a plant. It cannot establish
which event preceded either earlier device loss.

## Two-entry render commands in the pinned game profile

The game hook builds from a separate source snapshot. The same leading
wrapper code existed in that snapshot. The [local submit replay](../../ports/cs2/libmachook/submit-replay.c)
now feeds the desktop's two-entry fixture through the complete prepared
game parser. It verifies both logical ends, guard bytes, a second pass and
the count-mismatch case. The replay uses a test allocation in its own
macOS process. Runtime-confirmed via the December 25 local comparison
of the former profile and the revised one. The output columns are
source directory, exit code, stderr, byte count and exact output match.

~~~text
hook-final 1 line 2756 failed !inspect(sizeof(args), 1).fixed 1296 False
pinned 0  3704 True
~~~

The updated signed arm64 game hook has UUID
E1D11A46-2B0C-3EB9-A89A-FA58765169DF and SHA-256
`2977e9727a50f26c6dbfd6ebf8b04e010a1b9aa34d23b7749fe487314587de5a`.
The 17-path driver is unchanged. The measured PF550 allocator profile
applies to the desktop build. A command length alone cannot prove that
the optional game library encountered the same wrapper during a plant.

## Mirage A with the revised game hook

Runtime-confirmed via MacWSHostd.log, MacWSHost.log, launch.log
(SHA-256 `e35d1948f8633d23074ea9090f6931654537558db23f49c6aefea6d75862f2e2`)
and sampled pixels of window 153. PID 76536 used the E1D11A46 hook,
the EB7D232F driver and [desktop 73026](windowserver-pf550-games-20261225.md).
The trial used offline competitive practice and the same input routes
as the Dust II test. The local server had no bots for the plant. A later
CT round included bots.

~~~text
1798145597.099 cs2-launch-profile pid=76536 size=1280x800 audio=macpad job=UIKitApplication:com.macwsguide.cs2-offline
1798145662.659 direct-drawable-heartbeat pid=76536 layer=153 drawable=1366x1024 canvas=2732x2048 identity=retained-live-fullscreen-canvas
CSteam3Client::Shutdown
1798146273.550 app-session exit id=cs2 pid=76536 witness=supervisor:path-or-process-absent
~~~

| Device time | Visible in the T player's window |
|---|---|
| 05:00:07.926 to 05:00:09.927 | The keypad appeared during a held primary button. Releasing early interrupted the plant. |
| 05:00:16.084 to 05:00:22.239 | An interrupted use-key attempt and a new hold showed keypad entry, the reward from $800 to $1100, red timer, then C4 on the site. |
| 05:00:59.757 to 05:01:06.490 | The site showed a blast mark. The round win appeared and play continued into another round. |

The 704,428 bytes of launch.log starting at byte 3,968,398 (one-based)
covered the sampled planting interval. They contained 3,758 clean GPU
callbacks and zero missing-span, callback error or Vulkan error records.
The complete run contained 33,181 clean callbacks, no callback error,
no observed duplicate presentation warning and no device loss.

Five descriptor inspections outside this interval reported missing spans,
at sequence 300 during startup and 67390–67393 during shutdown. They
remain outside the parser's accepted set. A clean callback count cannot
confirm inspection of a skipped descriptor.

~~~text
#### AGX-SPAN missing n=1 sequence=300 inspected=0 entries=1 bytes=56 rejected=0x10 first=0x4f1959af0,0x44ff74410
#### AGX-SPAN missing n=2 sequence=67390 inspected=0 entries=1 bytes=56 rejected=0x10 first=0x169f703f0,0x169f2aa40
~~~

### Repeated acquisition and cancellation on the Mac

Runtime-confirmed via the local [Objective-C++ replay](../../ports/cs2/moltenvk/replay_drawable.py).
The replay now extracts the signaling helpers and `makeAvailable` from
the same verified source as the acquisition and texture methods. It
alternates normal presentation with returning an image when pending
acquisitions are abandoned. Each cycle acquires the image one to three
times, then checks a second cleanup, ownership of fences and semaphores,
and the count of live textures and drawables.

~~~text
queued first=0 distinct=0 attempts=3 live=0 FAIL
queued first=1 distinct=1 attempts=4 live=0 PASS
reuse cycles=2048 live=0 drawables=0 late=0 PASS
~~~

The first line is the earlier MVKImage.mm control (SHA-256 prefix
`9f50b019ae32b164`). The next two use the final file
(`78901f3f9486c863`). The final source passed both lifetime replays
under LLVM 23.1.8 with AddressSanitizer and UndefinedBehaviorSanitizer,
and again in a separate build with ThreadSanitizer.
Apple clang 17 also passed with UndefinedBehaviorSanitizer, malloc
scribbling and guard edges. Its combined sanitizer attempt timed out
during startup and is excluded. The native Metal stage and descriptor
tests used the signed EB7D232F library separately. The lifetime tests
model the layer and completion interleavings locally. They cannot
measure frequency in a match.

### Empty command and invalid range controls

RE-confirmed via game libmachook E1D11A46 +0x1e108, +0x1e204,
+0x1e264 and +0x20788. The signed arm64 image loads start and cursor
from storage +0x28 and +0x30, strips their upper bits and checks their
difference. A nonpositive length sets the same 0x10 bit as an end
outside the allocation. With span tracing active, equal addresses skip
the additional `invalid-command` message. The later `missing` message
uses the same trace flag at stack offset 0x29c.

~~~text
000000000001e108	ldp	x20, x10, [x9, #0x28]
000000000001e204	subs	x22, x27, x6
000000000001e208	b.ls	0x1e264
000000000001e264	cmp	x27, x6
000000000001e268	ldr	w8, [sp, #0x29c]
000000000001e26c	csel	w8, wzr, w8, eq
000000000001e274	b.ne	0x1e2a0
000000000001e2a4	orr	w19, w19, #0x10
0000000000020788	ldr	w8, [sp, #0x29c]
~~~

Runtime-confirmed via [the pinned parser replay](../../ports/cs2/libmachook/submit-replay.c).
These inputs contain the same old bytes under both cursors. Neither
input moved the cursor, altered a command or rewrote its segment list.
The subsequent valid controls matched all 3,704 expected output bytes.

~~~text
#### AGX-SPAN missing n=1 sequence=1 inspected=0 entries=1 bytes=56 rejected=0x10 first=0xc00000000,0xc00000030
#### AGX-SPAN invalid-command sequence=2 slot=0 self=0xc00004000 range=0xc0000c000..0xc00010001 limit=0xc00010000
#### AGX-SPAN missing n=2 sequence=2 inspected=0 entries=1 bytes=56 rejected=0x10 first=0xc00000000,0xc00000030
~~~

**THEORY** The five isolated 0x10 records in the Mirage log are consistent
with empty commands. There was no accompanying `invalid-command` line.
Direct start and cursor samples on those submissions would discriminate
between an empty command and lost log output. Keep both rejection checks.
