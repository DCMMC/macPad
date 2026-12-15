# Native application and document routing on M1

December 16, 2026. iPad13,6 on iPadOS 16.3.1 (20D67), Ventura 13.4
(22F66). The device installer ran under UID 501. The probe used the
Control Center protocol. The tests used exact AppInput targets and
inspected the rendered Host captures privately. Physical taps in Files
and windowed Stage Manager remain untested in this run. Host and hostd
were reloaded. WindowServer stayed at PID 45775. No workspace or iPad
reboot was needed. The thermal samples were nominal.

| Consumer | Actual result |
| --- | --- |
| Imported TextEdit 1.18 | A mixed-case bundle published its endpoint, edited and saved text, reused its PID, then presented the requested document on four fresh launches |
| Prepared Sublime Text 4200 | Both plugin hosts, edit, save, clean quit and cross-editor read passed. One early capture lagged the saved bytes |
| Ventura Preview | Explicit and default PDF opens displayed the text, and zoom changed the visible document |
| Ventura Safari | The URL appeared in one address-bar capture. Neither the website nor a separate local page rendered |
| Independent macOS WebKit | Both loads terminated at request. Foundation matched the HTTPS body |

## Reproduction

Use a disposable workspace document with no open editor instance. Import
a copy of the workspace TextEdit.app named TextEdit.App into the user
library. Do not rename the system app. From Apps → Open Document choose
the imported editor by its full path. Edit a unique line and save, quit,
then open the same workspace file once. Check the actual front window
and file bytes. Repeat with a second editor. A new import of the original
file from Files creates a separate copy.

For automated reproduction use the following on a cool, awake iPad with
the documented fixtures already present. Each command is a separate
trial. Replace the document names with real guest paths. The default
resolver requires the path of an existing imported copy.

```sh
probe=/var/jb/usr/macOS/bin/macws_control_probe
"$probe" open-documents /Users/mobile/Applications/TextEdit.App /Users/mobile/Documents/Native.txt
"$probe" open-documents '/Users/mobile/Applications/Sublime Text (4200).app' /Users/mobile/Documents/Native.txt
"$probe" open-documents /System/Applications/Preview.app /Users/mobile/Documents/Native.pdf
"$probe" open-documents --default '/Users/Shared/MacWS Imports/<import-id>/Native.pdf'
"$probe" open-documents /System/Cryptexes/App/System/Applications/Safari.app /Users/mobile/Documents/Native.webloc
```

Use a webloc plist with URL set to `https://example.com/`. The explicit
browser trial avoids the existing default web link route. For the separate
local and remote framework checks use the [session procedure](macpad-native-import-session-20261215.md).
No iPadOS web view or alternative browser supplied any result here.

## Bundle identity and lifecycle

The installed TextEdit main executable had SHA-256
`e5f4de51484f7c2ff0477521353d37919f6df01c0f4312fd47c49f3140bbd00e`.
Runtime-confirmed via MacWSHostd.log, text0.txt and CustomApp.host.log.
The same installation first lacked the document endpoint. The first
process was stopped after checking its path and UID. After deployment
it accepted the first document and reused the same process on an explicit
second open.

```text
1797351724.977 launch-app id=custom-path pid=90807 executable=/Users/mobile/Applications/TextEdit.App/Contents/MacOS/TextEdit
ok=no launched-pid=0 message=目标应用已启动，但文稿投递端点未就绪
1797352838.486 launch-document process-ready id=custom-path pid=94820 executable=/Users/mobile/Applications/TextEdit.App/Contents/MacOS/TextEdit endpoint=ready
1797352843.131 open-documents app=/Users/mobile/Applications/TextEdit.App pid=94820 nonce=745a6950803791de count=1 result=appkit-accepted
1797352845.129 launch-document reuse id=custom-path pid=94820 executable=/Users/mobile/Applications/TextEdit.App/Contents/MacOS/TextEdit endpoint=ready
#### APP-INPUT OPEN-DOCUMENTS pid=94820 nonce=4944b7480d4c7352 count=1 urls=1 handler=NSDocumentController status=0 activation=requested ack=written
1797352849.002 launch-app reaped id=custom-path pid=94820 result=exit-0
```

The compiled path replay on the Mac returned `input=0 seed=0` before
and `input=1 seed=1` after for the same top-level Editor.App path.
Only the suffix ignores case. Keep the path, UID, executable and version
checks at each consumer. A native Mac replay with a simulated guest path
and an actual NSApplication also produced `actual app=1 eligible=0` for
HTML Renderer before the role correction. The current APPL main returned
`actual app=1 eligible=1`. Child role, different executable, nested helper
and background-only cases stayed ineligible. That name collision has no
equivalent device app in this run.

## Window order and document completion

Runtime-confirmed via MacWSHost.log and MacWSHostd.log. The earlier
fullscreen Host sent an activation for a new window without key status
just before the document reply. The rendered front window was Untitled
in two single-open trials. The first saved text had SHA-256
`3abf0185504bf3c18cbad3d5f9b3b6e4bcb42c3d34a5cb73260c3c3776d13a5a`.

```text
1797352890.806 window-auto-scene activated-fullscreen-catalog pid=95054 window=509 group=509 score=3
1797352890.819 open-documents app=/Users/mobile/Applications/TextEdit.App pid=95054 nonce=4f3e065efc68ec5f count=1 result=appkit-accepted
1797352890.921 fullscreen-input-target pid=95054 window=509 source=frontmost-presented-layer title=Untitled
1797353380.071 window-auto-scene activated-fullscreen-catalog pid=95974 window=528 group=528 score=3
1797353380.184 open-documents app=/Users/mobile/Applications/TextEdit.App pid=95974 nonce=beba98fb0b43a508 count=1 result=appkit-accepted
1797353380.195 fullscreen-input-target pid=95974 window=528 source=frontmost-presented-layer title=Untitled
```

With native ordering for multiple new unfocused groups, single opens
showed Native.txt over the untitled window. The first two contained
`native document 582`, the next two contained `native sublime 817` and
`native cross-app 933` respectively. The latter two were saved in Sublime.
No second delivery was used to bring the document forward.

```text
1797353899.683 window-auto-scene native-order pid=97732 reason=multiple-new-unfocused
1797353900.295 fullscreen-input-target pid=97732 window=548 source=frontmost-presented-layer title=Native.txt
1797353925.264 fullscreen-input-target pid=97898 window=554 source=frontmost-presented-layer title=Native.txt
1797354238.490 fullscreen-input-target pid=560 window=571 source=frontmost-presented-layer title=Native.txt
1797355390.111 fullscreen-input-target pid=4204 window=657 source=frontmost-presented-layer title=Native.txt
```

On the development Mac, the AppKit open-event control with one declared
plain-text class returned these lines for the URL and legacy file
delegates respectively.

```text
shared=1 type=public.plain-text class=TestDocument NSDocumentController display=1
shared=1 type=public.plain-text class=TestDocument delegate.openFile
```

The new route waits for all managed completions. A void delegate only
confirms dispatch. A declined batch may already have opened some files.
No failed batch is retried automatically. The native replays cover reordered
and duplicate callbacks, cancellation, stale endpoints, expiry during
activation or flush and a reply in the last poll interval. A missing
display blocks spawning. A live child that loses its display stays tracked
without being published as active. The late-window replay now reports
`late-window polls=20 extra=1 presented=42 pending=0`.

## Other consumers

Sublime's main SHA-256 remained
`3e4c64224623bd8a8d59904a4dd59598e98902e7554aa417323a1a892084ccbf`.
See [the original vendor comparison](macpad-app-recovery-20261215.md).
This is the existing prepared copy. There is no new evidence of admission
for an original download. Runtime-confirmed via ps, CustomApp.host.log
and MacWSHostd.log.

```text
501 4473 4390 (4200).app/Contents/MacOS/plugin_host-3.3
501 4475 4390 (4200).app/Contents/MacOS/plugin_host-3.8
#### APP-INPUT OPEN-DOCUMENTS pid=4390 nonce=75e520a8ab189a2f count=1 urls=1 handler=delegate.application:openFiles: status=0 activation=requested ack=written
1797355426.625 launch-app reaped id=custom-path pid=4390 result=exit-0
```

PID 4034 saved the full 20 bytes of `native cross-app 933` (SHA-256
`b8cf0ecb692580d6d82a5b298acdf16bca54631b18b353bf8057f7edabd23f46`).
Capture sub2-after showed just the initial n. The subsequent TextEdit
read confirmed the full text. On the next trial, PID 4390 window 667,
two captures after saving showed `native save 217`. The first showed
the Saved status. This leaves the earlier presentation delay unexplained.

Ventura Preview displayed `Native PDF 941` and `macOS document from macPad`
in window 580. Command-= enlarged the document. The default request for
the same PDF bytes under MacWS Imports showed both lines in window 593.

```text
1797354785.660 open-documents app=/System/Applications/Preview.app pid=1896 nonce=dd07cc39fe0e1f10 count=1 result=appkit-accepted
1797354791.994 launch-app reaped id=custom-path pid=1896 result=exit-0
1797355001.943 open-documents app=/System/Applications/Preview.app pid=2510 nonce=c94286d8e62bc138 count=1 result=appkit-accepted
1797355004.824 launch-app reaped id=custom-path pid=2510 result=exit-0
```

## Web content remains open

Runtime-confirmed via CustomApp.host.log and sessionfinal.log. Safari
PID 98284 window 565 showed the example.com URL with a blank page.
PID 2087 window 583 showed neither the local HTML heading nor its button.
Both exited normally. The independent client terminated before the first
navigation callback for local and HTTPS content. [Earlier kernel and
WebKit traces](macpad-native-import-session-20261215.md#safari-as-an-independent-consumer)
record denied service lookups on this device. The current timestamps
alone do not assign a specific cause to either new PID.

```text
#### APP-INPUT OPEN-DOCUMENTS pid=98284 nonce=3335fc12fc1e0e84 count=1 urls=1 handler=delegate.application:openFile: status=0 activation=requested ack=written
#### APP-INPUT OPEN-DOCUMENTS pid=2087 nonce=d95de2c3ad6ecfeb count=1 urls=1 handler=delegate.application:openFile: status=0 activation=requested ack=written
web-progress pid=98454 source=local last=request status=0
web-check pid=98454 source=local phase=process-terminated timeout=0 code=0
network-check pid=98463 phase=content-matched status=200 bytes=577 timeout=0 code=0
web-progress pid=98471 source=https last=request status=0
web-check pid=98471 source=https phase=process-terminated timeout=0 code=0
```

The final additional process-name change concerns top-level UID 501 apps
with ambiguous names. Sublime and TextEdit were repeated after that build.
The Safari and Preview observations above precede that last change.
