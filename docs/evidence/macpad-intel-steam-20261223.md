# macPad Intel and Steam on iPad14,5, 2026-12-23

The device ran iPadOS 16.0 (20A8372) and the existing Ventura 13.4
(22F66) workspace. Application processes used UID 501. The first tests ran
with WindowServer 16046. Times in Steam logs use Steam's own clock. PIDs,
hashes, monotonic ordinals and window numbers identify the trials.
Account-bearing screenshots, Steam logs, dumps and customer binaries remain
private. [The earlier HOI4 record](hoi4-launch-20261222.md) covers the game
bootstrap, shaders and earlier command-stream experiments.

## Visible output

[Measurement extracts](hoi4-visible-fps-20261223.json) include the raw
snapshot hashes and direct producer/Host counters. Rates below divide distinct
completed Host presentations by the entire sample duration. Panel refresh and
submitted command buffers are separate measurements. All samples reported
nominal thermal state.

| Trial | Scene at 1366×1024 | PID | Unique frames | Seconds | Visible FPS | 1% low |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 23l-menu | Main menu | 52473 | 252 | 28.811 | 8.75 | 3.87 |
| 23l-play | Running 1936 campaign | 52473 | 503 | 61.223 | 8.22 | 0.77 |
| 23l-play2 | Same campaign | 52473 | 660 | 63.499 | 10.39 | 2.45 |

Together the two campaign intervals contain 1,163 completed visible frames
in 124.722 seconds (9.32 FPS). This is a sample of early campaign play.
The simulation, workload and cost of a frame change during a campaign.

Earlier rates (including the 22.96 and 24.55 figures) count repeated
publications. Exclude all snapshots flagged `validated_as_game_fps: false`.
Runtime-confirmed via steam-runtime.log in 23k, with a temporary observation
at each acquisition, command-buffer present and drawable present.

~~~text
MACWS-DIRECT-COUNT kind=0 n=1 ticks=632535790362 cb=0x2c9845990 drawable=0x0 sel=nextDrawable seq=0 thread=0x2cb4c7000
MACWS-DIRECT-COUNT kind=1 n=1 ticks=632535847402 cb=0x2c9a3c0e0 drawable=0x2d0152360 sel=presentDrawable: seq=0 thread=0x2cb4c7000
MACWS-DIRECT-COUNT kind=1 n=2 ticks=632535848333 cb=0x2c9a3c0e0 drawable=0x2d0152360 sel=presentDrawable: seq=1 thread=0x2cb4c7000
MACWS-DIRECT-COUNT kind=2 n=1 ticks=632535908673 cb=0x0 drawable=0x2d0152360 sel=present seq=2 thread=0x16b66b000
MACWS-DIRECT-COUNT kind=0 n=2 ticks=632539753918 cb=0x2c9845990 drawable=0x0 sel=nextDrawable seq=3 thread=0x2cb4c7000
~~~

The acquisition now resets the publication claim. Only the first presentation
takes it, even when callbacks run on different threads. All original Metal
calls still execute. The Host receives completed frames. Runtime-confirmed
via steam-runtime.log in 23l. At frame 200 both callback paths now have
the same sequence. The temporary tracing was removed after the test.

~~~text
MACWS-DIRECT-COUNT kind=1 n=400 ticks=632838969812 cb=0xb263a6370 drawable=0xb2625d6c0 sel=presentDrawable: seq=598 thread=0x2cb4c7000
MACWS-DIRECT-COUNT kind=2 n=200 ticks=632838979097 cb=0x0 drawable=0xb2625d6c0 sel=present seq=599 thread=0x16b66b000
MACWS-DIRECT-COUNT kind=1 n=400 ticks=636233830648 cb=0xb2364fc10 drawable=0xb2364d1b0 sel=presentDrawable: seq=200 thread=0x2c8fc7000
MACWS-DIRECT-COUNT kind=2 n=200 ticks=636233833619 cb=0x0 drawable=0xb2364d1b0 sel=present seq=200 thread=0x16dbbf000
~~~

### Earlier window selection trials

Runtime-confirmed via MacWSHost.log and MacWSHostd.log.

~~~text
1797959334.078 direct-drawable-heartbeat pid=37490 layer=29 drawable=1366x1024 canvas=2732x2048 identity=focused-fullscreen-catalog
1797959880.994 rendered-drawable-authority target=37490 authoritative=NO final=NO capability=YES controller-identity=NO layer=NO retained=NO heartbeat-pid=37490 heartbeat-window=29 heartbeat-size=1366x1024 heartbeat-age-ms=218.1 base-stream=9 base-sequence=1194 focused-direct-sequence=1 focused-direct-size=1366x1024 focused-destination=0,0/0x0 endpoint=YES
1797962966.359 launch-app window-ready id=hoi4 pid=46444 path=DisplayStream
1797962987.060 runtime-confirmed catalyst-drawable presented pid=46444 surface=373 sequence=1 size=1366x1024 status=4 error=nil
1797963267.590 launch-app reuse id=hoi4 pid=46444 executable=/Users/root/Library/Application Support/Steam/steamapps/common/Hearts of Iron IV/hoi4.app/Contents/MacOS/hoi4 identity=proc_pidpath
~~~

The Host now accepts an exact owner-producer fullscreen canvas at the
window's physical size or its verified 2x backing relationship. Window 130
showed the main menu, then the single-player submenu following an AppInput
hover and tap at (1366,524) in a 2732×2048 canvas. A single tap without a
preceding hover failed to return from that submenu once. Keep that input
case open.

## Steam client 1797451042

Runtime-confirmed via macpad-steam-23a.dmp, SHA-256
`55fbe93e31f71fae76954299b9c7e015e157c9f5649981bbe53751d4c50919e2`.
The exception was `EXC_BAD_ACCESS (code=1, address=0x3d8)`. The PC
0x20c75ce24 and image base 0x20c455000 identify AGXMetal13_3+0x307e24.
See [the original disassembly](cs2-gpu-purple-20261221.md). SDL software
environment hints failed to prevent this crash. Runtime-confirmed via
23c.log, the input Metal library loaded but pipeline creation failed.

~~~text
#### RENDER-PIPELINE #1 variant=error device=AGXG13GFamilyDevice options=0 label=SDL primitives pipeline (blend=none) vertex=SDL_Solid_vertex fragment=SDL_Solid_fragment colors=80,0,0,0 depth=0 stencil=0 samples=1 result=0x0 class=(nil) errorDomain=AGXMetal13_3 errorCode=3 description=Target OS is incompatible. userInfo={
~~~

The installed SDL3 arm64 image contained a 38,225-byte MTLB 2.2 archive
at +0x18bd40. The exact input hash was
`d3b97331d7421ac8d7a9ee6aaa925bb7f1d3428853d514c2a5bf32c2b1fd702b`.
`misc/prepare_steam_sdl.py` checks all seven modules and their AIR triples,
adds the size records and performs the existing AIR translation. The first
2.7 attempt omitted the header ENDT and returned
`Invalid library file (unexpected end of file)`. The corrected LLVM 15.0.7
output was 44,663 bytes with SHA-256
`7a5ac439eda8fa7ade1a1aad98ad5e3be98703f0242946940091d3fceb606b88`.
Runtime-confirmed via probe-sdl-e.log.

~~~text
METAL_SOURCE_PROBE replayPipeline index=1/1 color0=80 depth=0 stencil=0 samples=1 pipeline=0x13502c400 class=AGXG13GFamilyRenderPipeline errorDomain=(nil) errorCode=0 description=(nil) userInfo=(nil)
~~~

The signed-2 installed manifest matched Steam's pending package at version
1797451042. The old manifest still said 1785799196. Steam still restarted
its browser. RE-confirmed via libtier0_s.dylib arm64
A70B515C-318C-396D-8B59-279544BD7A85+0xb6dc. Instructions at
+0xb704…+0xb710 preserve x3/x2 in x22/x21. The chdir call takes x22 at
+0xb754 and the store to environ uses x21 at +0xb764. chromehtml
942372CB-48DF-3AC7-9CF4-65BA910AC090+0x6b418…+0x6b424 passes flags 10,
envp and cwd. This build uses the existing V4 ABI. Runtime-confirmed via
steam-runtime.log, then the login, library and game detail views.

~~~text
[MacWSSteamProcess] resolved Valve implementation=0x11d4376dc offset=0xb6dc abi=4 image=/Users/root/Library/Application Support/Steam/Steam.AppBundle/Steam/Contents/MacOS/libtier0_s.dylib
~~~

## Steam to Intel game

The library's second launch option selects the publisher's hoi4.app.
The first translated attempt had spawn-error=0 but an empty running-app
object. Runtime-confirmed via steam-runtime.log and jit-game-fault23.log.

~~~text
ocerz: guest crash[0xbd56] cpu#0x0 SIGBUS host_addr=0x28117eadc host_pc=0x102a666d4 host_insn=0xb8004509 host_lr=0x102afbaf0 slide=0x109770000 ocerz_base=0x109770000
ocerz: guest crash[0xbe10] cpu#0x0 SIGBUS host_addr=0x28118a83c host_pc=0x1006166d4 host_insn=0xb8004509 host_lr=0x1006abaf0 slide=0x1071f8000 ocerz_base=0x1071f8000
~~~

In two otherwise identical guest launches, setting Steam CEF's
`MACWS_JIT_FAULT_WRITE_COMPAT=1` reproduced that store fault. Removing
only this key reached the game loading screen. The translator retains its
explicit write/execute transitions. Runtime-confirmed via jit-game-normal23.log.

~~~text
#### MACWS-CATALYST-DRAWABLE send pid=48680 owner=48680 producer=48680 sequence=1 service=70403 surface-port=57863 result=0
~~~

Steam tracked PID 48886 but the Host retained the launcher instead of
showing the game. The direct probe reported 65,445 nonzero samples out of
65,536 at sequence 1690. The full composite was black. Re-entering the
workspace once revealed the menu. The catalog showed Steam had lost its
on-screen flag. Runtime-confirmed via MacWSHost.log.

~~~text
1797963945.419 fullscreen-input-target retained-live-endpoint pid=47396 rejected-catalog-fallback-pid=0
1797963954.343 direct-drawable-heartbeat pid=48886 layer=198 drawable=1366x1024 canvas=2732x2048 identity=focused-fullscreen-catalog
1797964116.784 fullscreen-target-candidates final=YES catalog=[48886/198/0xd42/endpoint=YES,16309/23/0xd/endpoint=YES,47396/159/0xd/endpoint=YES] layers=[48886/198/0x11]
~~~

The handoff now re-evaluates the sole eligible completed canvas after its
first frame. It preserves active input transactions. A second launch accepts
the same focused fullscreen metrics as displayd. The earlier request to reuse
PID 48886 logged `application-reopen pid=48886 result=no-visible-window previous-generation=2 current-generation=3 exit-status=-1`.

## Steam IPC and receive-right lifetime

Steam remained in the running state after PID 48886 disappeared. Neither
the system nor user/501 domain listed Valve's IPC job. Starting the packaged
job as UID 501 gave the following runtime evidence in gameprocess_log.txt.
The green Play button returned. A subsequent cold launch logged
`Steam runtime preflight: ipcserver ready pid=50285`.

~~~text
[2026-12-22 10:32:18] AppID 394360 no longer tracking PID 48886, exit code -1
[2026-12-22 10:32:18] Remove 394360 from running list
~~~

With the service available, two runs hit the same guard. Runtime-confirmed
via ocerz-umbrella-2026-12-23-023607.ips (PID 50526, SHA-256
`0de225381746bd431ca50d20de9adadc9553eacdbacc89470e112178b12f8175`)
and 023738.ips (PID 50693, SHA-256
`2401ab906d55b064498461d4b5e60fa7dc8a729eb73ec69ed3af7bd7638dadd2`).
Both reported EXC_GUARD, GUARD_TYPE_MACH_PORT, INVALID_RIGHT through
mach_port_deallocate and ocerz_abi_call_native. RE-confirmed via the
installed libsteam_api.dylib x86_64 UUID 72B8FAC0-C067-3BC6-804D-FDAB68296E4E.
The lookup at +0x54fc stores the service send right at +8. Allocation at
+0x5520 stores a receive right at +4. The destructor at +0x5380 calls
mach_port_deallocate for +8 at +0x5399, then for +4 at +0x53b5.
The [Mach API](https://web.mit.edu/darwin/src/modules/xnu/osfmk/man/mach_port_deallocate.html)
distinguishes send-right deallocation from releasing a receive right.

AArchX now checks the guest UUID, allocation and destructor instruction
sequences, caller offset, current task and live receive-only right. That
one release calls mach_port_mod_refs on the receive right and propagates
the kernel result. Runtime-confirmed via steam-guard-b.log, SHA-256
`858135cb468dc5abc6a4a9a85f2283f6d36b4056a48e8d3ab20355ccf704b4e2`.

~~~text
ocerz: TRACE _mach_port_allocate(0x203, 0x1, 0x34341e8e4) -> 0 from 0x340005525
ocerz: TRACE _mach_port_deallocate(0x203, 0x9d03, 0x52) -> 0 from 0x34000539e
ocerz: IPC-RIGHT reply site=0x53b5 type=0x20000 release=0
ocerz: TRACE _mach_port_deallocate(0x203, 0x6103, 0x52) -> 0 from 0x3400053ba
[S_API] SteamAPI_Init(): Loaded '/Users/root/Library/Application Support/Steam/Steam.AppBundle/Steam/Contents/MacOS/steamclient.dylib' OK.
~~~

PID 50923 reached the main menu and exited via Quit. The actual library
trial with diagnostics off follows separately.

## Private evidence digests through trial 23h

* host-through-23h.log.gz `a2b66b00e77f9a1d1ba5a9fa66644dc061e3643bdfbc200156768b316330ebaf`
* hostd-through-23h.log.gz `63dd8cdfd4ce0185070e4b279f3acf1049834b6bbdc02780c09201065681dbdb`
* steam-23g-through-h.log.gz `9a424473d37ac0548ab57b109cf605097f02c7bd7231df44091a63d802ca2ff4`

## Steam library and shortcut

Steam PID 50102, its IPC server 50285 and the web helper 50363 remained
live across trials 23j, 23k and 23l. The normal library Play action followed
by the game's "Launch game (skip launcher)" choice ran the macOS game
as PIDs 51229, 52186 and 52473. Quit in the game returned the green Play
button. The shortcut used an existing translated process in 23j.
Runtime-confirmed via MacWSHost.log and MacWSHostd.log.

~~~text
1797964952.092 fullscreen-canvas handoff previous=50363 next=51229 window=272 flags=0x14a
1797964952.103 runtime-confirmed direct-drawable fullscreen-present pid=51229 layer=272 drawable=1366x1024 authority=controller-validated-canvas-plus-live-endpoint-plus-completed-drawable
1797965287.545 launch-app reuse id=hoi4 pid=51229 executable=/Users/root/Library/Application Support/Steam/steamapps/common/Hearts of Iron IV/hoi4.app/Contents/MacOS/hoi4 identity=proc_pidpath
~~~

## Independent Intel app

The local x86_64 AppKit fixture in ../../misc/macws_intel_app_probe.m
went through the ordinary UID 501 preview and installation path. Its
executable SHA-256 was unchanged at
`854dbb20adfd4aaecc42c8df923e2585776ce2f63b040deb1fbda558e7a4fa5a`.
The custom path launched 53197. Executing the binary by relative path with
a spaced argument launched 53504. The guest's plain open command for the
imported bundle launched 54312. The installed-apps list launched 54684.
Tapping the app's button changed Ready to 1 clicks in window 364. The
temporary fixture was removed using its receipt after the trials.

Runtime-confirmed via the running-application probe and MacWSHostd.log.

~~~text
1797966525.155 launch-app reuse id=custom-path pid=54312 executable=/Users/mobile/Applications/Intel Sample.app/Contents/MacOS/IntelSample identity=proc_pidpath
running-application caller=54731 uid=501 pid=54684 owner=501 phase=verified pid-query=match bundle-query=match workspace=match frontmost=match menu=match active=yes onscreen=1
1797966654.193 user-catalog pid=54684 result=0
1797966778.887 app-session exit id=custom-path pid=54684 witness=waitpid:exit-0
~~~

This covers one Intel AppKit fixture and the named Steam game. Binary
selection depends on a supported macOS x86_64 slice and a provisioned
runtime. APIs, helper processes, instructions, OS admission and rendering
need per-application validation.
