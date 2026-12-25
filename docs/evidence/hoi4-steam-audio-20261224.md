# Hearts of Iron IV in the Steam library, 24 December 2026

The test device was iPad14,5 on iPadOS 16.0 (20A8372) with the mounted
Ventura 13.4 (22F66) workspace and Dopamine. Steam's installed game was
Avalanche v1.12.14.50e7 (5555), build 12405907. Its x86_64 game executable
had UUID F08BBCC0-0BDA-3EF4-925B-A5EB216BC4FB and SHA-256
`cc4d5334d3c9784f2c4db3d2e1fe92bb16708af85a62e5aa71edf6249151564c`.
The separate x86_64 dowser had UUID 1CAA2333-B83A-37F3-AE2E-1664B969C903
and SHA-256 `f31610c3a482b4440ec95d252397aeb5feb3cd75914cc4e91325b5f614956a37`.
The game, its downloaded content and Steam installation were left in place.

## Play options and language

Runtime-confirmed via gameprocess_log.txt and steam-runtime.log. Steam's
first option started dowser. Passing a language argument reached that
process, which failed before it could present a launcher.

~~~text
[2026-12-24 05:04:50] AppID 394360 adding PID 44907 as a tracked process "'/Users/root/Library/Application Support/Steam/steamapps/common/Hearts of Iron IV/dowser' --  -language=l_simp_chinese"
[2026-12-24 05:04:53] AppID 394360 no longer tracking PID 44907, exit code 16777210
ocerz: fatal: no host base accepts the 0x301e00000-byte shadow block
ocerz: fatal: cannot map segments of /Users/root/Library/Application Support/Steam/steamapps/common/Hearts of Iron IV/dowser
~~~

**Retired experiment.** A separate small executable with a low guest
image base was tried under the translator. The iPad restarted, interrupting
an offline CS2 session. Runtime-confirmed via
`panic-full-2026-12-24-212847.000.ips` (SHA-256 prefix `cab708b5dd8abb94`).

~~~text
Panicked task 0xfffffe14e0d0b4e8: 1852 pages, 2 threads: pid 47314: ocerz-umbrella
~~~

There is a second panic report at 21:29:24 (prefix `9ae79178b508d0c6`).
Keep this test retired. No change to the address layout, translator, OS or
jailbreak is part of this solution. SSH, the workspace and Steam recovered.

The first Steam option now runs a **macPad** AppKit window as UID 501.
The regular entry keeps the shell PID for Steam, waits for the window to
close and execs the original game on Play. Cancel returns without starting
it. The second option and the Control Center shortcut go directly to the
game. This covers the local language and playset controls. It does not
install or run Paradox Launcher, manage accounts, or subscribe on a user's
behalf. Steam handles subscription, downloads and updates.

The installed settings-layout.json lists nine choices. The language record
is under System in the user's pdx_settings.txt. The previous file was empty.
After setting its value to `l_simp_chinese`, the game wrote
`language="l_simp_chinese"` in settings.txt. The first control, PID 7325
window 46, showed Chinese loading text, 单人游戏, 游戏选项 and 离开游戏.
The resulting pdx_settings.txt SHA-256 was
`eb9feb78f433775f7c95d6b1aa734ac5c46ad95f4ce32ff69d1e40309cc2e174`.

## Workshop acceptance

The original profile had no mod directory or dlc_load.json. Steam's
appworkshop_394360.acf listed four installed items. Two declared 1.12.*
and two declared 1.20.*. The launcher reads installed items only, checks
their local descriptor and ID, and shows version mismatches. A matching
version label alone cannot establish compatibility or dependency coverage.
Existing local entries, DLC exclusions and unrelated profile fields survive
the update. The mod source directory comes from Steam's known content root.

Runtime-confirmed via the actual Steam play chooser, macPad window 254,
steam-runtime.log and gameprocess_log.txt. Selecting the font and changing
language, then cancelling, left the language file hash unchanged and created
no playset. Selecting just item 2977242861 (52字体) on a second launch
added a local descriptor and enabled it. Reopening the launcher showed
the retained checkbox. Clearing it returned the game to an empty playset.

~~~text
macPad HOI4 launcher pid=12927 window=254 languages=9 installed=4 skipped=0
[2026-12-24 06:19:09] AppID 394360 no longer tracking PID 12925, exit code 0
macPad HOI4 launcher pid=13139 window=261 languages=9 installed=4 skipped=0
macPad HOI4 play version=1.12.14 language=l_simp_chinese workshop=1
[S_API] SteamAPI_Init(): Loaded '/Users/root/Library/Application Support/Steam/Steam.AppBundle/Steam/Contents/MacOS/steamclient.dylib' OK.
#### MACWS-AUDIO queue retired pid=13137 pulls=6172 short=0 errors=0
[2026-12-24 06:21:05] AppID 394360 no longer tracking PID 13137, exit code 0
macPad HOI4 launcher pid=13525 window=289 languages=9 installed=4 skipped=0
macPad HOI4 play version=1.12.14 language=l_simp_chinese workshop=0
#### MACWS-AUDIO queue retired pid=13523 pulls=6557 short=0 errors=0
[2026-12-24 06:23:19] AppID 394360 no longer tracking PID 13523, exit code 0
~~~

PID 13137 window 267 showed the 52PCGame 汉化组 mark and changed Chinese
title. The mod supplied Arial_20.fnt with lineHeight 23 and base 20, absent
from the depot. Runtime-confirmed via the mod's header and the game's
logs/error.log. There were 80 bitmapfont.cpp warnings with this mod and
zero on the next run without it. These are real font metric warnings.

~~~text
common lineHeight=23 base=20 scaleW=1024 scaleH=4096 pages=1
[06:19:49][bitmapfont.cpp:561]: lineHeight (23) in 'gfx/fonts/Arial_20.fnt' does not match previous fontfiles in font 'loadscreen_tip'
[06:19:49][bitmapfont.cpp:576]: base (20) in 'gfx/fonts/Arial_20.fnt' does not match previous fontfiles in font 'loadscreen_tip'
~~~

The private Host capture with this mod had SHA-256
`9133dd00bcd3dd03726f79d16a7145ffbeae79125afb8b8f5f9f3810896046e8`.
Both unmodified Chinese main menus, PID 12142 window 232 and PID 13523
window 295, had the same SHA-256
`ee97cce01abb78376d5a8ea73db36bc2dbb63f89daa108db0d5578c99eeb0569`.
No new subscriptions, save load, multiplayer or other mod combination was
tested. The checks above used the first panel build. The subsequent build
tightens checks on conflicting files and uses literal JSON slashes.

## AudioQueue output

Runtime-confirmed via a01.log (SHA-256 prefix `b35af8bbfac04202`),
the shared PCM header and macws-audio-output.log. The translated game
created and started an AudioQueue. The trace contained 13,469 enqueues.
The AudioUnit-only producer path did not deliver those samples. The ring
owner remained a Steam helper and the write counter stayed unchanged.

~~~text
ocerz: TRACE _AudioQueueNewOutput(0x11fae90b0, 0x301b2c1a0, 0x11fae6f00) -> 0 from 0x301b2bae8
ocerz: TRACE _AudioQueueStart(0x1c9d000, 0, 0) -> 0 from 0x301b2bdc9
audio write=15881372160 lastaudible=11646362715 callbacks=29130329 owner=1ce800000001 underruns=270669
macwsaudiooutd: output idle
~~~

Rejected trials, runtime-confirmed via a02.log, a04.log, a05.log, a06.log,
a07.log and a08.log. The post-effects tap attached after accommodating
the maximum block size, but saw no signal despite nonzero source bytes.
A direct 48 kHz offline render gave 43,979.3 output frames/s and 103
underruns in ten seconds. That trial later stopped during getaddrinfo.
The larger diagnostic allocation revealed a return of 2172 bytes for a
2048-byte request. No causal link to the getaddrinfo fault was established.
At 44.1 kHz the 441-frame requests had 1074 short reads in 5000 pulls.
The two guest buffers are 1024 frames each. With native 512-frame pulls
all 5000 were full. Rounding the output of every block independently
still yielded 47,975.3 frames/s over 42 seconds.

~~~text
#### MACWS-AUDIO playback queue pid=9269 status=0 source=44100/2 tap=44100/2 bits=32 flags=0x29 maximum=4096 attached=0
## TestAQ send=2000 size=4096 nonzero=3976 calls=1000 tapsWithSignal=0
ocerz: BRIDGE-FAULT[10572] SIGSEGV inside a bridged call, not in guest code
ocerz:   call=/usr/lib/libSystem.B.dylib:_getaddrinfo sig='i(pppp)' host_fn=0x10942dcc4 depth=1
## OFFLINE error i=13 status=0 timestamp=6144 bytes=2172 cap=16384 dest=2048
## OFFLINE counts i=5000 errors=0 short=1074
## OFFLINE counts i=5000 errors=0 short=0
~~~

The retained path matches the translated runtime, exact game and packed
stereo 44.1 kHz output contract. It drives AudioQueueOfflineRender at the
source rate, carries the 147/160 phase between blocks, and shares the
AudioUnit producer's arbitration, pacing and native audio daemon. Native
queue creation, callback delivery, start, errors and disposal remain in
AudioToolbox. The bridge never writes input queues.

Runtime-confirmed via a09.log (SHA-256 prefix `b5bcb733bba17077`) with
translator tracing off, the shared ring header and macws-audio-output.log.
The first pair of snapshots covered 240 seconds of live output. The last
measurement is the separate Steam Workshop run. The underrun deltas cover
active playback only. The daemon also runs briefly while draining on exit.
No audio recording was retained. The physical speaker has not been judged
by a listener.

~~~text
#### MACWS-AUDIO queue started pid=12142 source=44100 output=48000 frames=512
macwsaudiooutd: output start status=0 preroll=4800
macwsaudiooutd: runtime-confirmed hardware callback count=9 read-frame=15895797180
start (0.009695833, 15896312167, 63923398835, 29159368, 271983)
finish (240.015107458, 15907832236, 69683451063, 29180040, 271983)
pid=12142 fps=47999.2 callback_hz=86.131 underrun_delta=0 lastaudible_delta=5760052228
peakL=11248 peakR=10320 nonzero=191942/192000
#### MACWS-AUDIO queue retired pid=12142 pulls=22612 short=0 errors=0
pid=13137 fps=47996.3 callback_hz=86.126 underrun_delta=0 lastaudible_delta=672153268
~~~

The two installed thin images were verified against their pre-install
entitlements and staged on fresh inodes. The signed arm64 SHA-256 was
`a4c64365cf0480d37623635bbfb19c47352ebf44c9f22c9f4948032a1a9290d5`
and arm64e was
`5403a35a6172774a15573fa9223fb6b172ebf029a2365625fc60c17bde570ce4`.
The two package and guest wrapper copies both had SHA-256
`219edf88eb9fca3ca700339aaea661eb0c68eead43a67d9fe9ba80781072632e`.

## Launcher follow-up, 25 December

Runtime-confirmed via the PID 30688 main-thread sample (SHA-256
`e1d42120e7cc7848eb670d981baa49f157c82e56352bd82b8ef506f0274668b5`).
The version warning for a mismatched Workshop item never appeared. Two
samples found the launcher waiting during NSAlert setup. Selected frames
from the first sample follow.

~~~text
48 -[HOIPanel launch:]  (in macwsworkspacectl) + 52  [0x1007e7808]
48 -[NSAlert init]  (in AppKit) + 92  [0x19e9a2cfc]
48 -[ISIconManager _init]  (in IconServices) + 540  [0x1a86e93e0]
48 __NSXPCCONNECTION_IS_WAITING_FOR_A_SYNCHRONOUS_REPLY__  (in Foundation) + 16  [0x19c413400]
~~~

The panel now asks for compatibility confirmation in its own window. In
PID 31576, selecting a 1.20.* mod on 1.12.14 disabled Play until confirmed.
Refresh kept pending language and selection edits and cleared permission.
The test deselected that item and launched the 1.12.* New East Asia mod.
The mod's own menu in Simplified Chinese was visible. A subsequent launch
through PID 32368 unchecked it and returned to the base game. Neither
trial involved subscribing, unsubscribing or downloading on the account.

Runtime-confirmed via steam-runtime.log, game.log and the live audio ring.

~~~text
macPad HOI4 launcher pid=31576 window=339 languages=9 installed=4 skipped=0
[09:10:03][gameapplication.cpp:1423]: Active Mod: New East Asia: History of China 1936-1950
pid=31574 fps=47997.4 callback_hz=86.128 underrun_delta=0 lastaudible_delta=480049129
#### MACWS-AUDIO queue retired pid=31574 pulls=8867 short=0 errors=0
macPad HOI4 launcher pid=32368 window=367 languages=9 installed=4 skipped=0
~~~

The installed DLC descriptors use both `path = "dlc/dlc032_eastern_front_planes_pack"`
and `path = dlc/dlc038_arms_against_tyranny/`. The first panel revision found
eight. Accepting the optional final slash after validating the path brought
the visible count to 26. The new pane edits the game's exclusion list.
A directory on disk does not establish ownership. Steam and the game still
decide availability. The installed controller had UUID
623932B1-3533-36EC-B8E8-11B3ED4DDA6B and SHA-256
`012f42f7875532b735169da32f09323ec0d16cea255a2d586b6b5046bf7d199d`.

### Separating asset warnings from audio delivery

Runtime-confirmed via the game's error.log, steam-runtime.log, gameprocess_log.txt
and the live shared ring. All rows used the same game build with no mods.
Each reached a menu and closed with game exit code 0. The counts are lines
matching `Missing sound effect:`, including repeated names.

| Game PID | DLC disabled for the trial | Lines | error.log SHA-256 prefix |
|---|---|---:|---|
| 32366 | none | 319 | `69c466fe3e371422` |
| 33063 | 038, 040, 043, 046, 047 via skip launcher | 0 | |
| 42201 | 043 | 8 | `749f06d2b0c3506a` |
| 44903 | 040, 043, 047 | 0 | `9f277d88a59854d1` |
| 46532 | none, restored | 319 | |

~~~text
[09:13:01][pdx_audio.cpp:1039]: Missing sound effect: infantry_mg_attack_long
pid=42201 fps=47997.2 callback_hz=86.128 underrun_delta=0 lastaudible_delta=288159725
peakL=2268 peakR=2173 nonzero=191661/192000
#### MACWS-AUDIO queue retired pid=42201 pulls=7083 short=0 errors=0
macPad HOI4 launcher pid=44905 window=85 languages=9 installed=4 skipped=0
macPad HOI4 play version=1.12.14 language=l_simp_chinese workshop=0
macPad HOI4 DLC changes=2
pid=44903 fps=47996.4 callback_hz=86.126 underrun_delta=0 lastaudible_delta=288133656
peakL=4393 peakR=4729 nonzero=191756/192000
#### MACWS-AUDIO queue retired pid=44903 pulls=5774 short=0 errors=0
[10:33:15][gameapplication.cpp:1414]: Active Mod Count: 0
pid=46532 fps=48021.4 callback_hz=86.171 underrun_delta=0 lastaudible_delta=216204564
peakL=11217 peakR=10843 nonzero=191934/192000
#### MACWS-AUDIO queue retired pid=46532 pulls=22353 short=0 errors=0
[2026-12-24 10:37:03] AppID 394360 no longer tracking PID 46532, exit code 0
~~~

Excluding Trial of Allegiance, Götterdämmerung and Prototype Vehicles
changes available content and may affect saves. No exclusion is forced.
The restored empty lists had SHA-256
`57e34e0f363cf0b9030fa3e8f1be1039939049d816bd0fa4231ce09dcb838d3b`.
The Chinese setting remained in effect. Audible output at the speaker
and each individual game effect still require a listening test.

### Separate translated game failures

Runtime-confirmed via steam-runtime.log and gameprocess_log.txt. In the
New East Asia trials an explicit menu quit on PIDs 31574 and 45981 reached
the audio retirement message and then an uncaught exception. The sequence
does not identify the mutex owner. The intervening PID 45589 failed during
loading. These observations concern three different processes.

~~~text
[2026-12-24 09:11:14] AppID 394360 no longer tracking PID 31574, exit code 134
ocerz: guest crash[0xb215] cpu#0x0 SIGBUS host_addr=0x2801c09b8 host_pc=0x2801c09b8 host_insn=0x5800034f host_lr=0x280ea2a14 slide=0x1075a4000 ocerz_base=0x1075a4000
  fault-page: outside-arena si_code=ADRALN host_prot=0x703 region=[0x280000000,0x288000000)
pid=45981 fps=48043.2 callback_hz=86.210 underrun_delta=0 lastaudible_delta=288371572
#### MACWS-AUDIO queue retired pid=45981 pulls=7374 short=0 errors=0
libc++abi: terminating due to uncaught exception of type std::__1::system_error: mutex lock failed: Invalid argument
ocerz: bridge: the guest called abort
~~~

### Subsequent desktop trials

Runtime-confirmed via gameprocess_log.txt, steam-runtime.log and bounded
hardware ring measurements on [desktop PID 73026](windowserver-pf550-games-20261225.md).
PID 74098 reached the localized New East Asia menu. The audio queue
retired without a short read before the same quit failure. The subsequent
two runs enabled narrow bridge tracing and reached normal shutdown.
No cause is assigned to the audio bridge, the mod or the desktop from
this ordering. The uninstrumented base game returned to an empty playset.

~~~text
macPad HOI4 launcher pid=74100 window=42 languages=9 installed=4 skipped=0
macPad HOI4 play version=1.12.14 language=l_simp_chinese workshop=1
#### MACWS-AUDIO queue started pid=74098 source=44100 output=48000 frames=512
pid=74098 fps=47998.9 callback_hz=86.131 underrun_delta=0 lastaudible_delta=288115037
#### MACWS-AUDIO queue retired pid=74098 pulls=7538 short=0 errors=0
libc++abi: terminating due to uncaught exception of type std::__1::system_error: mutex lock failed: Invalid argument
[2026-12-24 12:40:29] AppID 394360 no longer tracking PID 74098, exit code 134
[2026-12-24 12:46:57] AppID 394360 no longer tracking PID 74883, exit code 0
[2026-12-24 12:49:13] AppID 394360 no longer tracking PID 75498, exit code 0
pid=76006 fps=48004.4 callback_hz=86.141 underrun_delta=0 lastaudible_delta=768250135
#### MACWS-AUDIO queue retired pid=76006 pulls=10710 short=0 errors=0
[2026-12-24 12:53:08] AppID 394360 no longer tracking PID 76006, exit code 0
~~~

### Repeated menu exits with New East Asia

Runtime-confirmed via steam-runtime.log and gameprocess_log.txt. These
trials used the same Steam option and playset. Diagnostic variants ran
only for individual launches. The ordinary library was restored on disk
immediately after each exec. On PID 80055 the observer did not intercept
any lock. The path guard declined the running umbrella image. The game
reached the menu, then failed on exit again.

~~~text
[2026-12-24 13:11:35] AppID 394360 no longer tracking PID 79264, exit code 0
HOI-QUEUE-OBS check pid=80055 got=77 main=0 umbrella=1
#### MACWS-AUDIO queue retired pid=80055 pulls=5033 short=0 errors=0
libc++abi: terminating due to uncaught exception of type std::__1::system_error: mutex lock failed: Invalid argument
ocerz: bridge: the guest called abort
[2026-12-24 13:14:07] AppID 394360 no longer tracking PID 80055, exit code 134
[2026-12-24 13:15:43] AppID 394360 no longer tracking PID 80481, exit code 0
~~~

RE-confirmed via the installed `ocerz-umbrella` arm64 image, UUID
D3B730E5-F60F-30C3-877D-62DA3FDB5DA1, SHA-256
`b311cd85e2079ceefefc63818eb29254e57be61625f7a447b83f8ee4f6d006cc`.
The translator's guest abort path logs the message and exits with 134.
RE-confirmed via the guest x86_64 libc++.1.dylib, UUID
AE27DCFE-6126-377E-9AE9-61119FA626DE, SHA-256
`70875f88abc9355fd9535d94d84b65112b0199910e662349baf92ea2bebd1867`.
The lock call at +0x2e934 leads to the error string at +0x2e93f and
the system error throw at +0x2e948 on failure. This identifies the
error path only. It does not identify the mutex owner.

~~~text
0000000100015514 add x0, x0, #0xebc
0000000100015538 mov w0, #0x86
000000010001553c bl 0x10027a3ac
~~~

Runtime-confirmed via the diagnostic log for PID 80883. The image
containing the main executable's guest register accessor differed from
dyld index zero. Matching the owner via dladdr and its full UUID enabled
a bounded observer for lock failures and successful destroys. The
observer preserved native return values. These two runs exited cleanly.

~~~text
HOI-QUEUE-OBS fn=1 module=1 zeroMatches=0
HOI-QUEUE-OBS uuid d3b730e5 filetype=2 match=1
HOI-QUEUE-OBS scoped pid=80883 available=1
#### MACWS-AUDIO queue retired pid=80883 pulls=6444 short=0 errors=0
[2026-12-24 13:17:38] AppID 394360 no longer tracking PID 80883, exit code 0
#### MACWS-AUDIO queue retired pid=81280 pulls=4986 short=0 errors=0
[2026-12-24 13:19:19] AppID 394360 no longer tracking PID 81280, exit code 0
~~~

### Local retirement control

Runtime-confirmed via [the AudioQueue fixture](../../misc/test_hoi4_audio_queue.py)
on the arm64 Mac. The software cadence thread now runs a blocked in-memory
pull in the test. The callback attempts to dispose its own queue. A
different thread requests disposal, and a third attempts start and
disposal while the owner waits for the pull to finish. The test requires
a run-state error on each conflicting operation and verifies that the
native disposal has not yet been called. The first simulated native
disposal returns -33. The original producer restarts and completes a
second pull before successful disposal.

~~~text
passed 12 runs address,undefined
#### MACWS-AUDIO queue retired pid=81951 pulls=2 short=0 errors=0
passed 5 runs thread
#### MACWS-AUDIO queue retired pid=81975 pulls=2 short=0 errors=0
~~~

These runs used LLVM 23.1.8. AudioToolbox entry points were test doubles.
The test exercises macPad's own start, join, retry and release code. It
does not run a translated guest or establish a cause for exit 134.
