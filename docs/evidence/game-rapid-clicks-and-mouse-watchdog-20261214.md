# Rapid game clicks and pointer-device watchdog — 2026-12-14

The user clarified that the failing action is repeated single clicks, not a
held automatic-fire button. This supersedes the earlier interpretation in
`game-held-buttons-20261213.md`. Physical Magic Keyboard and touchscreen
acceptance must be distinguished from synthetic event delivery.

## Runtime rejection and construction invariant

Target: iPad14,5, iPadOS 16.0 / 20A8372, Ventura 13.4. The prepared optional
CS2 runtime uses the native arm64 frontend, SDL3 and its existing MoltenVK
profile. The GPU driver was not replaced in this input trial.

Runtime-confirmed via the bounded application-input trace:

```text
#### APP-INPUT GAME-BUTTONS-RX pid=71471 window=74 mask=1 sample=11 valid=YES
#### APP-INPUT GAME-BUTTONS DROP reason=event-create
#### APP-INPUT RELATIVE-CREATE pid=71471 event=1 window=74->74 delta=(0,0)->(0,0) local=(341.50,768.00)->(0.00,1024.00) equivalent=NO
```

All 25 snapshots (12 down/up pairs and a final release) arrived at the game
endpoint. The application drain ran; this trace does not support a socket
loss or CFRunLoop starvation attribution. Each Down failed the event factory's
coordinate postcondition, so the subsequent zero snapshot changed no state.
The actual window was `SDL3Window`, not an invented placeholder object:

```text
#### APP-INPUT WINDOW-METRICS pid=71471 generation=1 id=74 class=SDL3Window title=Counter-Strike 2 style=0 frame=1366.0x1024.0 min=1366.0x1024.0 max=1366.0x1024.0 resizable=NO fixed=YESxYES level=25 visible=NO transient=NO api-min=0.0x0.0 api-max=340282346638528859811704183484516925440.0x340282346638528859811704183484516925440.0 content-min=0.0x0.0 content-max=340282346638528859811704183484516925440.0x340282346638528859811704183484516925440.0 required-min=0.0x0.0 required-max=16384.0x16384.0 increments=1.0x1.0
```

A one-variable diagnostic explicitly set/read the CGEvent location. It did
not fix AppKit's conversion and was rejected:

```text
#### APP-INPUT RELATIVE-CREATE pid=71894 event=1 window=79->79 delta=(0,0)->(0,0) local=(341.50,768.00)->(-1.00,1025.00) equivalent=NO cg-initial=(341.50,256.00) cg-prepared=(341.50,256.00)
```

The CG producer already contained the requested global point. The mismatch
was in the CG-to-AppKit window conversion, not the original CG location.
Likewise a development-Mac replay passing does not establish this Ventura
conversion contract.

The final construction initializes the process-local event with window-local
coordinates and no field-51 CGS lookup, following the existing exact-window
scroll construction contract. It attaches the exact validated NSWindow and
restores the backing CGEvent's global coordinates and target fields. Both
the resulting NSEvent local point and backing CGEvent global point must
match. Raw deltas, actual button identity, click count and event ordering
remain intact. No point ivar is overwritten and no validator is weakened.

A public `mouseEventWithType:` construction was also evaluated and rejected:
on the development Mac a RightMouseDown had type 3 but both NSEvent and
CGEvent buttonNumber 0. Changing the CGEvent button number alone did not
change NSEvent's cached button number. That alternative is not in production.

## Host edges and complete optional source

Game-mode short finger taps now use independent GameButtons down/up edges.
The UIKit pointer fallback associates each button with its real UITouch and
releases it at End/Cancel, independently of a terminal buttonMask snapshot.
The captured GCMouse route continues using physical pressed/released edges.
Pointer/finger contributions remain independent; no repeat timer is added.

The recovered optional input source also restores CS2's existing exact
bundle/executable fullscreen-canvas capability. Omitting that source delta
removed the flag and Host did not select the game window. With it restored:

```text
1797191907.528 launch-auto-window candidate app=cs2 pid=70894 window=69 score=13 state=new
1797191909.756 launch-auto-window app=cs2 pid=70894 window=69 group=69
1797191909.757 launch-auto-window activated-fullscreen app=cs2 pid=70894 window=69 group=69
```

A native Host screenshot then showed the normal CS2 main menu. The earlier
claim that the old baseline also stalled was rejected after checking the full
timeline: PID 68904 was accepted at `1797190455.986` and selected its real
window at `1797190514.914` (58.928 seconds).

`ports/cs2/libmachook/` preserves the complete five-file optional source
profile, its pinned base commit, patch hash and before/after file hashes.
Prepare/verify it as a whole; updating only the ordinary injected dylib does
not update this optional runtime. The prebuilt installer validates all
baselines and signatures before publication, copies/hashes rollback files
across APFS mounts, and atomically replaces signed inodes. A mismatched
baseline was rejected before any replacement in the actual trial.

## Independent Host stability defect

Runtime-confirmed via `MacWSHost-2026-12-13-223214.ips`: SIGKILL,
FRONTBOARD `0x8BADF00D`, a 10-second background scene-update watchdog. Main
was synchronously enumerating mice inside a disconnect notification:

```text
__ulock_wait
_dlock_wait
_dispatch_thread_event_wait_slow
__DISPATCH_WAIT_FOR_QUEUE__
_dispatch_sync_f_slow
-[GCKeyboardAndMouseManager mice] + 180
+[GCMouse mice] + 56
-[MacWSMetalView refreshGamePointerDevice] + 236
-[GCKeyboardAndMouseManager setCurrentMouse:] + 208
-[GCKeyboardAndMouseManager updateCurrentMouseAfterDisconnecting:] + 324
-[GCKeyboardAndMouseManager updateCurrentDeviceAfterDisconnecting:] + 72
```

The device-removal queue was simultaneously waiting on main, including
`-[GCController(Legacy) removeServiceRef:]`. The notification callback now
always defers enumeration to a subsequent main-queue turn, and inactive
Scenes do not enumerate mice. The native queue-cycle replay fails with the
old inline callback and completes with the production callback. This proves
the observed queue invariant; physical Bluetooth disconnect acceptance is a
separate remaining witness.

An old-hook diagnostic game run independently ended with:

```text
[mvk-error] VK_ERROR_OUT_OF_DEVICE_MEMORY: Lost VkDevice after MTLCommandBuffer "vkQueueSubmit MTLCommandBuffer on Queue 0-0" execution failed (code 1): Discarded (victim of GPU error/recovery) (00000005:kIOGPUCommandBufferCallbackErrorInnocentVictim)
cs2metal: the game shows a message: Error: FATAL ERROR: Vulkan encountered unrecoverable error VK_ERROR_DEVICE_LOST.
```

This GPU failure is unresolved and must not be relabeled as the mouse
watchdog or claimed fixed by the input change. Native futex waits alone were
also insufficient to diagnose a deadlock: the trace run advanced wake counts
and later displayed the normal menu.

## Local validation

- MacWSHost and macwsinputd arm64, optional game hook arm64, and ordinary
  libmachook arm64/arm64e built with Apple clang/ld64.
- Native replay executes the production factory and dispatch blocks against
  actual CGEvent/NSEvent objects, both ordered and never-ordered windows.
  Per run: 120 pointer and 120 finger click pairs, no duplicate edges,
  clickCount 1, valid right-button identity, global/local coordinates and
  120 held motion samples. This is not physical iPad/game acceptance.
- Native disconnect queue-cycle regression, C contact/held-state and ABI
  tests, probe C-decoder, atomic-publication rollback tests and protocol
  validator pass.
- Full suite: 708 tests, 14 skipped, passing with Node 24.14.0. The default
  Homebrew Node could not load its missing ICU 79 dylib; its three webview
  failures were rerun successfully using the installed Node 24 runtime.
- Runtime-switch inventory is unchanged: 291 env names, 85 flag files,
  448 entries. No global render/JIT diagnostics were enabled. Per-game input
  and futex diagnostic jobs are temporary and must be removed after trials.

## Installed endpoint acceptance

The final signed set was atomically installed and hash verified:

| Artifact | SHA-256 |
| --- | --- |
| Native Host | `e1d3eec92e921be10aa68cb0caca6f774413443d7590aeb2435a0cba965eb0a5` |
| Input broker, outer/chroot | `c7263cc3320a938fe72c0f8c6e6eb6fdb32e240bc73698348f6621cb9a7c45d4` |
| Optional game hook | `484ba9822a0d3f5a1d8453215704ef951b36ab1410f14f584274bb524f931af4` |
| Unchanged MoltenVK | `51da0ff0843aaa70cf3c5ae9bb14a76019964cf42e2568a293c16955b380278f` |

The prepared source profile also matched all 97 other tracked staged build
inputs; no additional staged source delta was omitted.

On game PID 72444 / exact window 84, the finite pointer burst sent 12 clicks
at 8 Hz and the finger-source burst sent 12 at 20 Hz. Both completed all
24 Down/Up transitions. The two extra final-release snapshots were received
and added no edges. There were zero event-create drops, device-loss messages
or fatal signals in that scored application section. Verbatim witnesses:

```text
#### APP-INPUT RELATIVE-CREATE pid=72444 event=1 window=84->84 delta=(0,0)->(0,0) local=(341.50,768.00)->(341.50,768.00) equivalent=YES
#### APP-INPUT GAME-BUTTONS pid=72444 window=84 mask=1 changed=1 sample=1
#### APP-INPUT GAME-BUTTONS pid=72444 window=84 mask=0 changed=1 sample=2
#### APP-INPUT GAME-BUTTONS pid=72444 window=84 mask=0 changed=0 sample=25
```

A subsequent single exact button pair reached the same SDL window at
local `(709,990)`, with AppInput sendEvent intervals of 0.203 ms Down and
0.039 ms Up. These are dispatch intervals, not Bluetooth, panel or shot
latency. Temperature during the scored bursts was 26.89 °C, nominal.

This accepts the repaired application event-construction/delivery boundary.
It does not measure weapon ammo, physical Magic Keyboard taps, touchscreen
hardware or whole-match stability. Those must not be inferred from these
counts. The independent GPU failure above remains open.

## Normal launcher and cleanup

After removing the diagnostic job, the ordinary Control Center shortcut
launched PID 72897. Its actual process environment contained neither
`MACWS_APP_INPUT_DIAGNOSTICS` nor `CS2METAL_FUTEX_TRACE`; all five installed
Host/broker/hook/driver paths still matched the hashes above. The temporary
job files were removed. Host's normal startup witnesses were:

```text
1797193093.096 cs2-launch-profile pid=72897 size=1280x800 audio=macpad job=UIKitApplication:com.macwsguide.cs2-offline
1797193152.500 launch-auto-window activated-fullscreen app=cs2 pid=72897 window=89 group=89
```

The native screenshot showed the normal CS2 main menu; JPEG SHA-256
`37c38b0725477536cec028694c9e41a09de9117a3aa0b7c3464c2f59f54edf69`.
The personal Steam profile pixels are not committed. This was a warm-Steam
startup and does not resolve the separately documented Steam-cold limitation.

Cleanup stopped only this trial's game, Steam instance and inventoried CEF
children. The preexisting Terminal and preexisting pointer-diagnostic marker
were preserved. No finite sampler was left resident. Final thermal witness:

```text
thermal-state=nominal raw=0 low-power=no battery-temp-centic=2850 virtual-temp-centic=2850 effective-temp-centic=2850 uptime=107421.506
```
