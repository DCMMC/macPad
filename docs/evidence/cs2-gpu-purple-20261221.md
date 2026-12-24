# M2 CS2 GPU fault and purple desktop tile, 2026-12-21

Target: iPad14,5, iPadOS 16.0 / 20A8372, Ventura 13.4 guest. Private raw
screenshots, video and logs remain outside this repository because they include
Steam account and player names. The observations below use redacted excerpts
and SHA-256 identifiers for those local artifacts.

## Purple pixels and their source

A prior iPad recording showed first-person Mirage play at 416 seconds, the
game window absent at 417 seconds, and a saturated magenta rectangle over
the desktop at 419 seconds. A fresh Host UI screenshot on December 21 showed
the same rectangle without a running CS2 process. The Host's read-only
`screenshot-base`, `screenshot-rendered`, and `screenshot-layers` controls then
captured the desktop stream. On the 2732×2048 base IOSurface, the saturated
magenta pixels occupied the fixed lower-left `x=0..767, y=1536..2047` tile.
The Host's rendered drawable contained the same tile. The concurrently
captured Steam window layer contained zero pixels at the same magenta
threshold. The older 960×720 recording placed the saturated area at
`x=0..268, y=540..672`, consistent with the scaled position of that tile.

This is runtime-confirmed by the December 21 Host surface snapshots and the
recording frames at 416, 417 and 419 seconds. It locates the visible tile in
WindowServer's final composite or an input to that composite, upstream of
Host's Metal presentation. A controlled restart of the exact guest Dock PID
left the tile at `x=0..767, y=1536..2047`; it did not identify the original
producer of the pixels. No color-based frame suppression was installed.

A later snapshot after CS2 PID 69475 exited showed a different magenta tile
in the base surface at `x=256..767, y=160..511`. Its Steam exact-window
surface also contained magenta pixels across `x=0..3179, y=544..1919`.
Runtime-confirmed via the retained private base and window-layer PNGs. Thus
the earlier clean Steam layer was specific to that capture; the fault can
affect an exact window layer as well as the final desktop composite. A fresh
base snapshot after restarting WindowServer PID 72774 contained no pixels at
the same saturated-magenta threshold. That is a temporary visible recovery,
not evidence that the underlying fault has been repaired.

## Host GPU recovery contract

Before this session's deployment, Host logged the following on its own
submission and retained a bad drawable:

```text
1797786816.423 runtime-confirmed native Metal present scene=2253024f4b98bdcc frame=3180x2288 backing=2.000 drawable=3180x2288 content=(0.00,0.00 1590.00x1144.00) density=1.00 source=IOSurface status=5 error=Error Domain=MTLCommandBufferErrorDomain Code=4 "Ignored (for causing prior/excessive GPU errors) (00000004:kIOGPUCommandBufferCallbackErrorSubmissionsIgnored)"
1797786816.423 host-gpu-recovery requested domain=MTLCommandBufferErrorDomain code=4
```

RE-confirmed via `MacWSHost/MacWSControlClient.m` and `macwshostd/main.m`:
the client encoded every numeric argument except `target_pid` as XPC bool;
the daemon required `xpc_dictionary_get_int64(request, "error_code") == 4`.
A local XPC control returned `bool type=bool int64=0` and
`int type=int64 int64=4`. The client now encodes `error_code` as int64. This
repairs the exact recovery request contract, but a post-deployment Code 4
event has not yet tested the complete automatic restart. The signed Host
binary installed on the iPad has SHA-256
`80e095a302fcbb867163985d86ad15673829e31e8344312b7fc03e66b1248e6c`;
the previous binary remains in a rollback file. After a controlled Host
restart, its first present completed with `status=4 error=nil`, and a fresh
UI screenshot showed normal Steam pixels.

## Fresh CS2 device loss

The normal Control Center online-confirmation path launched CS2 PID 65908.
No accepted first-person frame or matched online map was captured in this
attempt; its window remained black in the diagnostic Host screenshot. After
about five minutes the game exited. The first logged command-buffer error
was the raw Metal page fault below, followed by MoltenVK device loss:

```text
#### IOGPU-CALLBACK-BUFFER-ERROR observation=1 commandBuffer=0x11d1a9460 submitSerial=40505 fixed=209 code=3 description=Caused GPU Address Fault Error (0000000b:kIOGPUCommandBufferCallbackErrorPageFault) start=0x606d66baec9 end=0x606d6746315
#### IOGPU-ERROR-PAYLOAD storage=0x11d19cb80 command=0x5a0780000..0x5a07e2718 commandLength=0x62718 segments=0x4d1780000..0x4d1797920 limit=0x4d17a0000 segmentLength=0x17920
[mvk-error] VK_ERROR_OUT_OF_DEVICE_MEMORY: Lost VkDevice after MTLCommandBuffer "vkQueueSubmit MTLCommandBuffer on Queue 0-0" execution failed (code 3): Caused GPU Address Fault Error (0000000b:kIOGPUCommandBufferCallbackErrorPageFault)
cs2metal: the game shows a message: Error: FATAL ERROR: Vulkan encountered unrecoverable error VK_ERROR_DEVICE_LOST.
```

Runtime-confirmed via the PID 65908 launch log, SHA-256
`2978204471e5afbe12428bc9ae1d5616ceb47701ce655f023a698513eeaeecad`.
The error-only captured KCMD and segment bytes have SHA-256
`ef1a2ffac439afbff910eda7ef7bb9b2b54d1b216c75636025ba14cff96f5dd0`
and `f7aa82bc740c5b00aef10a8fdcb3ab41f41593caf2293ed40b834e31844c3fe8`.
The 48-entry submit ring matched serial 40505 and saved the complete
403224-byte command and 96544-byte resource list. The structural decoder
found 209 records and 423 unique resource IDs. That structural validity does
not establish that every GPU address used by a shader was mapped or alive.
The faulting address has not yet been obtained, so the resource or shader
operation that triggered this fault is still unknown.

The PID 65908 page fault occurred at `2026-12-21 01:28:41.051 +0800`, about
50 ms after Host logged a `fullscreen` URL action at epoch `1797787721.000`.
The next PID 69475 run exited with the first callback reporting code 1
`InnocentVictim`, about 136 ms after another Host window-mode action at epoch
`1797790667.288`. Neither run is an accepted steady-state online-match
reproduction: the first had no visible game frame, and the second showed the
game menu but did not enter a match. The mode transitions are confounding
events, not proven causes of either GPU reset.

## Independent WindowServer faults

After PID 69475 exited, iPadOS saved GPUEvent reports naming `WindowServer`
with `restart_reason_desc: "BIF0 page fault"`, `guilty_dm: 2`, `is_read: true`,
and `sideband: 58`. The first 27 reports repeated fault addresses
`0x15285fda40` (17), `0x15285fdac0` (5) and `0x15285fdc40` (5). After a
controlled restart of the exact WindowServer process, 25 new reports repeated
the same three addresses (10, 4 and 10 respectively, plus one more report at
`0x15285fda40` with a different requestor). CS2 and Steam were no longer
running. Runtime-confirmed via the retained private GPUEvent archives, SHA-256
`37886cfde7d630a4df8870add304b3c814ff92fc1f9070678c3dba26c46d3fa9`
and `7d2447f0c9419415bdaf8bef01882a9fc02405461a7e44cfe5a5b6698e5e6884`.
These reports establish a WindowServer GPU fault path independent
of a running CS2 process; they do not yet identify the faulting resource.

The next WindowServer generation was started with the opt-in fast AGX submit
recorder. Its first raw command-buffer callback reported:

```text
#### IOGPU-CALLBACK-BUFFER-ERROR observation=1 commandBuffer=0x11de89f80 submitSerial=1 fixed=1 code=1 description=Internal Error (00000100:Internal Error) start=0x61d64b38591 end=0x61d64b385a0
```

The recorder preserved that complete 0x820-byte post-translation command and
0x130-byte direct segment list, with 23 resource IDs. Runtime-confirmed via
`/tmp/macws_fast_submit_error_72774_1` and its retained archive SHA-256
`790fd11a0b4b3252d7f987bc88140f10b53aeb6830651ef443502aab0b1edebc`.
The parser accepted its framing; this does not prove its
shader/resource references were valid. This first `0x100` callback is distinct
from the later kernel BIF0 page-fault reports and must not be assigned their
fault address without a same-submission join.

## Online menu trial without a display-mode toggle

Control Center's normal confirmation started CS2 PID 76312 with the
`cs2-online` launchd job and no `-insecure` argument. The Host's completed
direct drawable for window 39 visibly showed the Play and Deathmatch menu.
After the GO action, a targeted Host automation capture showed the game's
own `Matchmaking Failed` dialog with `Unable to fetch network configuration
by HTTPS`. No map admission or first-person online play occurred. The game
remained alive for over twelve minutes with repeated clean GPU submissions;
there was no new device-loss line in its launch log. Runtime-confirmed via
the Host direct-drawable and dialog captures and the retained private launch
log, compressed SHA-256
`fff3aee03c1e251f8aa3cd7830025d4fd1673501084fc10ecd77324e99a15148`.

A read-only request to the candidate public SDR configuration endpoint
`https://api.steampowered.com/ISteamApps/GetSDRConfig/v1?appid=730`
timed out from the iPad after 12 seconds and failed TLS from the controlling
Mac. The parallel request to `api.steamchina.com` returned HTTP 200 from the
iPad. The exact host selected by this CS2/Steam build was not traced. THEORY:
the failed global endpoint may explain the game's dialog. A same-process
request URL and failure code, or a successful retry under a known working
network path, is required to confirm it. No game authentication or server
check was bypassed.

The iOS touch observer mapped an injected raw point `(0.25, 0.65)` to UIKit
`(1033.5, 894.0)` in the 1590×1192 Host Scene. A later touch on the game's
visible dialog was routed as `fullscreen-direct-pointer-map pid=76312
window=39 source=(1846.43,1217.57)/2732x2048 ... route=exact-app-input`,
yet the dialog stayed visible. A separate exact AppInput tap and Return key
also left it visible. This is a concrete input acceptance gap; the routing
log alone does not establish that CS2 consumed the click or key.

An offline PID 77595 started with the narrow AppInput diagnostic marker.
The exact `SDL3Window` was window 54 with frame `(0,0 1366x1024)`. A trial
tap on the visible Play tab produced a successful native system post and
AppKit down/up delivery:

```text
#### APP-INPUT SYSTEM-POINTER pid=77595 window=54 kind=6 buttons=0/0 appkit=(705.00,992.50) quartz=(705.00,31.50) exact-start=YES exact-continuation=NO result=0/0
#### APP-INPUT MOUSE-EVENT pid=77595 serial=1 type=1 window=54 clicks=1 local=(705.00,993.00) pressed=0 at=281958.588239
#### APP-INPUT MOUSE-RETURN pid=77595 serial=1 type=1 pressed=0 elapsed=0.610ms at=281958.588849
```

The Play page did not visibly open in the targeted direct-drawable capture.
This narrows the missing acceptance beyond Host routing and AppKit event
dispatch, but the Linux game's SDL event receipt remains unobserved. The
trial launch log is retained privately with compressed SHA-256
`423a9dbd8e7069934dec4ab2aab6cf830007aaa750e1c467a01acbbe6b4f6fc1`.

The user-reported mid-match crash is also supported by the prior recording's
game-to-desktop transition. The December 21 attempt confirms a GPU page-fault
route to device loss, but does not yet prove that the earlier match crash had
the same first error. The purple tile and device loss can occur close together;
their exact causal relationship remains a theory pending a same-run source
trace across the first fault.

## December 22 return after HOI4: Steam startup blocker

The first new offline CS2 launch, PID 20088, never reached a game frame. Its
launch log ended with the game's `Failed to connect with local Steam Client
process` dialog; the rendered Host drawable was entirely black. The Steam
outer bootstrapper PID 18300 had created `/private/tmp/steam.pipe`, but its
own log reported `Failed to load steamui.dylib` from the outer
`/Applications/Steam.app`. That FIFO existence alone did not prove a usable
Steam IPC server. The newer pending update manifest remained from the
earlier official Steam update trial, so the ordinary launcher selected the
outer bootstrapper instead of the installed client.

A controlled diagnostic held that pending manifest under a reversible
`.macws-held-20261222` name and allowed the installed client path in a
temporary copy of the guest Steam launcher. The installed client logged
`Steam installed client version 1785799196; pending version none`, then
exited after `CGpuTopology: failed to run gpu topology query`. The subsequent
CS2 PID 21931 again showed the local Steam IPC error. The installed Steam
trial was repeated with the original global libmachook SHA-256
`9f3550a5d59f95f1ff26ade8a570088c4808660bb9fae2092d896ff2d9f328e6`
instead of the HOI4 candidate. It reached the same AGX crash. Thus this
failure was not caused by the candidate's high-address AGX translator change.
The temporary Steam launcher and pending manifest were restored to their
original bytes/names; the verified HOI4 libmachook candidate was reinstalled.

The original-hook Steam PID 22228 produced a Breakpad minidump with SHA-256
`f5afbfb8849a36c3597c50b0e88ec2d224cc154a4dd971736947402ef984d8f4`.
Its exception thread PC was `AGXMetal13_3+0x307e24`, with fault address
`0x3d8`. RE-confirmed via the exact Ventura AGXMetal13_3 shared-cache text
and the minidump register context:

```text
AGXMetal13_3+0x307e18  mov w8, #0xac30
AGXMetal13_3+0x307e1c  add x22, x0, x8
AGXMetal13_3+0x307e20  ldr x8, [x22]
AGXMetal13_3+0x307e24  ldr x9, [x8, #0x3d8]
```

The context records `x0=0x1700f8000`, `x8=0`, and `pc=0x1f1768e24`;
the loaded AGX image base was `0x1f1461000`. The `x0+0xac30` field was null
at this call. Several AGX routines dereference that field; the one at
`+0x31c8b8` checks for null before use. The required initializer and the
reason it did not fill the field remain unknown. No constant return, stub
object or skipped AGX call was installed. This Steam startup failure prevents
a new accepted CS2 match reproduction at present; it is separate from the
earlier CS2 GPU page fault and the purple WindowServer tile.

One further bounded trial set SDL's documented `SDL_RENDER_DRIVER=software`
for Steam alone, while preserving CS2's graphics configuration. Steam PID
28817 still exited immediately after the same `CGpuTopology` line; the
software-renderer hint did not avoid this AGX call. The guest Steam launcher
and pending manifest were restored again. This is a rejected diagnostic,
not an installed workaround.
