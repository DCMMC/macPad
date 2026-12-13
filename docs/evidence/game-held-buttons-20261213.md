# Game Camera held-button route — 2026-12-13

The user reports that both physical pointer and touchscreen input can click
but cannot sustain firing. No target-device acceptance is claimed here: SSH
via direct transport and the Tailscale proxy timed out during this change.
The proxy produced the following exact, host-independent stderr:

```text
Connection timed out during banner exchange
Connection to UNKNOWN port 65535 timed out
```

## Source audit and hypothesis

Source observations at the recovered-source checkpoint (`2fc375a`):

- Game Camera bound GCMouse motion but no pressed/released button handlers.
- The trackpad-style long-press branch explicitly excluded Game Camera.
- Ordinary exact-window TouchDown enters the deferred AppKit control tracker;
  relative movement takes its separate early-return path.
- The mouse-state bridge ordinarily scoped its button mask to one synchronous
  sendEvent interval.

THEORY: combining those paths can explain missing sustained game input.
They are not a runtime trace from the affected M2. A real-device trace must
still show the physical/finger edge, exact game window, immediate down,
intervening camera motion without release, and matching physical up. Visible
ammo use and cessation after release are the game acceptance witnesses.

## Implementation

ABI 10 adds GameButtons (kind 28), an exact PID/window primary/secondary
snapshot. The packed record stays 84 bytes. Old kinds keep their previous
wire dialects, including ABI 9 for relative movement; v9 remains accepted.
Old receivers reject the new kind rather than interpreting it as a global
click. Broker and application share the record-shape validator. No global
cursor fallback, bundle-ID exception, click-repeat timer or game-action call
is introduced.

After confirmed UIKit pointer lock, the owning GCMouse supplies actual
primary/secondary button edges. UIKit's duplicate pointer touches do not
create atomic clicks on that captured route. Before GCMouse capture, UIKit's
button mask can provide the same game-button snapshots. The existing
unbounded relative-motion route is retained.

A stationary direct finger press starts a held primary button after 350 ms;
subsequent movement still aims through the relative route. Swiping before
that threshold remains camera motion, and short taps keep their existing
semantics. Independent pointer/finger contributions are combined, so releasing
one does not release a primary button still held by the other. A short tap
cannot inject an atomic up while a physical primary button remains held.

Host saves the original exact route for release. Mode/target/window/geometry
changes, input disable, pointer disconnect/transfer, pointer-lock loss and
view retirement balance or retire the appropriate held state. Reapplying an
unchanged input mode does not cancel a held contact.

The application creates real, validated CG-backed NSEvent button edges before
committing their state, dispatches them before the ordinary desktop buffering
branch, and retains real held state through relative-motion dispatch and
asynchronous pressedMouseButtons polling. The normal desktop control/tap
tracker is unchanged. Diagnostic logging uses the existing default-off game
pointer switch and is edge-only for buttons.

## Validation

- arm64 MacWSHost and macwsinputd built and linked successfully.
- libmachook arm64 and arm64e built and linked successfully.
- Full Python suite: 704 tests passed, 14 skipped.
- Native protocol validator and runtime-switch audit passed.
- The compiled production shared ledger/validator regression covers 10,000
  held samples, simultaneous sources, right/left combinations, balanced
  release, unknown source, invalid mask/window/coordinates and ABI rollover.
- `python3 misc/replay_game_buttons_native.py` executed the production event
  factory, send-state bridge and relative/button dispatch blocks against real
  development-Mac CGEvent/NSEvent objects. Its bounded observer output was:

```text
GAME-BUTTON-REPLAY primary=2/2 secondary=1/1 motion=120 held-through-motion=YES final-mask=0 PASS
```

That replay opens/closes one temporary window and leaves no resident sampler.
It validates this native event boundary, not the iPad's physical input or
CS2's own event loop. No game, benchmark, audio or other workload was started
on the unreachable target, and no installed artifact was replaced there.

## Deployment and acceptance still required

Upgrade Host, macwsinputd and the injected AppInputBridge together, through
the verified pipeline (a full package upgrade is appropriate for this wire
change). Relaunch target macOS applications so they map the new bridge.
The optional CS2 runtime has its own libmachook artifact; rebuild it with this
AppInputBridge, `macws_host_protocol.h` and `macws_game_buttons.h` while retaining
its verified game/GPU profile. Replacing only the default chroot dylib does
not update an already mapped optional game hook.

On the target, first inventory the active optional runtime and temperature.
Run one bounded physical hold, release, hold-with-motion and secondary-button
combination, then the same direct-touch hold/move/cancel sequence. Require
normal pixels, continued firing while held, immediate stop after release,
no stuck state after focus/mode changes, and no new crash report. Use a fully
automatic weapon for the firing witness. Semi-automatic weapons legitimately
require separate presses. Close only test workloads created for this trial.
