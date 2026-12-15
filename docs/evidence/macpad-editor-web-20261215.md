# macPad editor, archive and browser tests, 2026-12-15

The test device was an M1 iPad13,6 running iPadOS 16.3.1 (20D67) with
the Ventura 13.4 workspace. The editor trial used an existing application.
The two ZIP trials below used separate synthetic applications.

## Which Sublime Text build ran

The Guide's `origin/feat/window-content-rendering` branch preserves the
2026-06-16 note `misc/electron/findings/sublime-text-works.md` in commit
`22512e7d9c6863b11b12c76c92658ca65aaaa79b`. The note names the vendor
archive `sublime_text_build_4200_mac.zip` and the historical workspace
script `sign_installed.sh`. It reports PID 63170 alive for 2 minutes and
19 seconds at `/Applications/Sublime Text.app/Contents/MacOS/sublime_text`.
There is no executable digest or editor interaction trace in that note.
The link between that installation and the December copy remains unknown.

On 2026-09-03, commit `4574f73` added
[`MacWSSublimeProcess.m`](../../libmachook/Compatibility/MacWSSublimeProcess.m).
Its recorded child crash includes `KERN_PROTECTION_FAILURE pc=libxpc`
at `xpc_dictionary_apply` in the fork child handler chain. The adapter
uses `posix_spawnp` to start the plugin hosts. It checks the 4200 main
image, UUID and instruction at the plugin launch site. RE-confirmed via
arm64 `sublime_text+0x26d3b8` in the [earlier import trial](macpad-app-install-20261215.md).
The December path check also accepts top-level copies in the user library.
These checks run after the editor process has started.

For the December trial the ordinary importer copied the existing
`/Applications/Sublime Text (4200).app` into `/Users/mobile/Applications`.
The editor was opened by its user library path as UID 501. The workspace
shortcut's original target, `/Applications/Sublime Text.app`, reported
4215. The [same-build comparison](macpad-app-recovery-20261215.md)
records different whole-executable hashes for the prepared 4200 copy and
the original 4200 download. The latter was rejected before its first
window. These observations do not isolate a single preparation step or
establish that a fresh vendor download will run.

## Edit, save, quit and reopen

Runtime-confirmed via control replies, MacWSHostd.log, the saved file and
the private Host capture `reopened.png`. The first editor process opened
the test document. Window 315 received Command-A, the text
`macpad saved 4200` and Command-S. The file on disk contained 17 bytes,
SHA-256 `faf7894bd22d4e0f49d6ef22f8beef65c505da1e9012752c540901c9d15fbf33`.
The document was closed and the editor quit.

```text
ok=yes launched-pid=36882 message=sublime_text 窗口已就绪
1797327108.344 launch-app reaped id=custom-path pid=36882 result=exit-0
```

A new `open-documents` request launched another instance. Window 321
displayed the saved text in `reopened.png`. Both sessions had two plugin
hosts under UID 501. The second editor also exited normally.

```text
ok=yes launched-pid=37258 message=已由目标应用接收 1 个文稿
1797327459.027 launch-app reaped id=custom-path pid=37258 result=exit-0
```

| Editor PID | Window | Plugin host PIDs | Observation |
| --- | --- | --- | --- |
| 36882 | 315 | 36913, 36922 | Edited contents persisted on disk |
| 37258 | 321 | 37282, 37284 | New process displayed those contents |

This covers document delivery, editing and persistence for the prepared
4200 copy. It does not test third-party plugins, physical taps through
the shortcut picker or other releases.

## ZIP name handling

Runtime-confirmed via importer preview output on the iPad. Each synthetic
ZIP was previewed before and after the change to
[`archive.py`](../../layout/usr/macOS/bin/macws_apps/archive.py). Both
new previews reported `main=matched` for the main executable's code pages.
Neither preview installed or launched the fixture.

| ZIP fixture | Previous output | New preview output |
| --- | --- | --- |
| Relative paths starting with `./` | `安装包包含无效或越界路径` | `Test.app Example False` |
| Unix UTF-8 names without the UTF-8 flag | `找不到应用的主程序` | `工具演示.app 示例` |

The ZIP reader removes one leading `./` before path validation. For
unflagged Unix filenames it recovers the name bytes and tries strict
UTF-8, retaining the legacy decoding when those bytes are invalid UTF-8.
An ambiguous byte sequence can still represent a different legacy name.
Explicit UTF-8 and DOS names retain their original decoding. Duplicate
destinations and unsafe paths remain errors. The [local tests](../../misc/test_macws_apps_install.py)
cover these cases and archives written by the Mac's `tar` and `zip`.

## Safari

Runtime-confirmed via MacWSHostd.log, kernel oslog and the private Host
capture `safari.png`. Ventura Safari 16.5 reached a window. The
example.com navigation left a blank content area. The apple.com trial
also yielded denied lookups. A separate HTTP client returned 200 for both.

```text
1797327669.231 launch-app window-ready id=custom-path pid=38150 path=DisplayStream
System Policy: Safari(38150) deny(1) mach-lookup com.apple.WebKit.Networking (xpc)
System Policy: Safari(38150) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
```

A temporary navigation observer crashed the instrumented Safari
(`Safari-2026-12-15-182302.ips`, PID 45070, SIGTRAP). This trial is
excluded. A corrected observer saw the native request and window size.
The observer was removed from both the project and installed runtime.

```text
#### WEB-NAV pid=46176 method=_loadRequest:shouldOpenExternalURLsPolicy: window=350 rect=0,0,1194,731 scheme=http
1797330319.919 launch-app reaped id=custom-path pid=46176 result=exit-0
```

The Host catalog now reads the exact Ventura App Cryptex bundle with
its expected identifier, executable and package type. It does not follow
the alias under /Applications. This is a discovery rule. No rendering,
networking or service activation decisions depend on this app name.

## Native WebKit and Foundation

The [session checks](../macpad-compatibility.md#按能力定位故障) run
only on request. They use separate macOS processes. The AppKit test loads
macOS WebKit on demand with a nonpersistent store. The offline document
has a button whose text must change after a DOM click. The HTTPS check
requires the expected URL, title, body text and layout. Both require
contrast in a WebKit snapshot. The separate Foundation control checks
a bounded HTTPS response from the same URL with an ephemeral URL session.
No alternate renderer or user browser data is used.

Runtime-confirmed via stdout on the development Mac and then the M1 iPad.
The first Foundation control also required an h1 element, which rejected
a valid response. The final test checks title and body text independently
of that optional heading. The fixtures exercise missing text, uniform
images, unexpected responses, size limits and timeouts.

```text
web-check pid=39289 source=local phase=content-rendered timeout=0 code=0
web-check pid=39317 source=https phase=content-rendered timeout=0 code=0
network-check pid=44376 phase=content-matched status=200 bytes=577 timeout=0 code=0
```

On the iPad, the original and repeated AppKit trials both failed.

```text
web-check pid=52929 source=local phase=process-terminated timeout=0 code=0
web-check pid=52932 source=https phase=process-terminated timeout=0 code=0
web-check pid=56062 source=local phase=process-terminated timeout=0 code=0
session-check probe=verify-web-content result=1
network-check pid=56071 phase=content-matched status=200 bytes=577 timeout=0 code=0
session-check probe=verify-network result=0
web-check pid=56084 source=https phase=process-terminated timeout=0 code=0
session-check probe=verify-web-network result=1
```

The termination delegate supplies no NSError. Its zero code carries no
success meaning. Matching oslog records from the final run, with terminal
color sequences removed, show a failed launch with PID 0.

```text
<Error>  19:19:54 kernel_task[0]: System Policy: macwsworkspacectl(56062) deny(1) dynamic-code-generation
<Error>  19:19:54 kernel_task[0]: System Policy: macwsworkspacectl(56062) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
<Error>  19:19:55 macwsworkspacectl[56062]: 0x114001090 - [PID=0] WebProcessProxy::didFinishLaunching: Invalid connection identifier (web process failed to launch)
<Error>  19:19:58 kernel_task[0]: System Policy: macwsworkspacectl(56084) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
<Error>  19:19:58 kernel_task[0]: System Policy: macwsworkspacectl(56084) deny(1) mach-lookup com.apple.WebKit.Networking (xpc)
<Error>  19:19:58 macwsworkspacectl[56084]: 0x118001090 - [PID=0] WebProcessProxy::didFinishLaunching: Invalid connection identifier (web process failed to launch)
```

The independent client reproduces the WebContent activation failure
without Safari or an external site. The logs do not isolate the role of
the dynamic code generation denial. Neither page passed on the iPad.

## Shared services and address space

The read-only inventory found 8 records for Safari, 12 for TextEdit and
20 for the prepared editor, including directly referenced framework
services. The separate, versioned WebKit framework query found six arm64e
application services declaring multiple instances under the OS Cryptex.
The runtime summarizer correlated PID 56062 with record 5 (WebContent)
and PID 56084 with records 5 and 1 (Networking). Neither inventory nor
trace was truncated. These are identifier matches. No request was
redirected by the inventory. A separate ExtensionKit example declared
attributes but neither package type nor executable. The exact bundle
stem yielded the arm64e image with a macOS 13.4 minimum. This inference
is for inspection only.

The native recording replay in
[`test_macws_xpc_transport.py`](../../misc/test_macws_xpc_transport.py)
exercised 50 calls per revision. For six services with existing Mach
listeners, the early and shared-cache constructors used different
transports in Guide commit 72da8ae. The current constructors agree.
The other 38 calls retained their targets and transports.

```text
HEAD 72da8ae listeners=6 checks=50
cache com.apple.ViewBridgeAuxiliary BUNDLE com.apple.macosbooter.ViewBridgeAuxiliary
early com.apple.ViewBridgeAuxiliary MACH com.apple.macosbooter.ViewBridgeAuxiliary
work current listeners=6 checks=50
cache com.apple.ViewBridgeAuxiliary MACH com.apple.macosbooter.ViewBridgeAuxiliary
early com.apple.ViewBridgeAuxiliary MACH com.apple.macosbooter.ViewBridgeAuxiliary
```

This replay records constructor calls. It does not verify live replies
from all six services. Application-scoped WebKit bundles are outside this
table. On-device LaunchServices verification reported
`settings-extensions-verified candidates=49 records=49`. Interactive
Settings coverage and panel load times remain separate.

The [September experiment](https://github.com/DCMMC/MacWSBootingGuide/blob/5ef669925908cb7616315e047c6d0e4d80c584bf/docs/evidence/settings-system-apps-safari-20260913.md)
reached a real WebContent process in a retired setup. RE-confirmed via
JavaScriptCore BA8242B1-8248-3A35-93DE-F769B83B3746, unslid addresses
0x19a95a154 and 0x19a95a4dc. Gigacage initialization requested 96 GiB
plus 32 GiB for alignment. In this new trial the UID 501 arm64 workspace
tool requested anonymous PROT_NONE ranges one at a time and immediately
released successful reservations. The 1, 4, 16 and 32 GiB trials
succeeded. The 64, 96 and 128 GiB trials returned errno 12.

```text
address-space gib=32 mapped=yes errno=0 released=yes release-errno=0 aligned96=na
address-space gib=128 mapped=no errno=12 released=na release-errno=0 aligned96=na
```

The development Mac reported
`address-space gib=128 mapped=yes errno=0 released=yes release-errno=0 aligned96=yes`.
The architectures, protection and flags can differ from the WebContent
allocator. No physical memory capacity or cause of the current PID 0
failure can be inferred from these reservations.

## Login, file coordination and independent apps

Runtime-confirmed via `verify-user-session` before and after deploying
the login change. The non-reentrant lookup and coordinated read worked
in both runs. The reentrant calls previously returned success without a
record. The new path fills caller-owned storage for the existing UID 501
workspace login only after that exact libc result. Existing records and
errors remain authoritative.

```text
user-session uid=1 name=1 uid-r=0/0 name-r=0/0 home=1 dirs=1
user-session uid=1 name=1 uid-r=1/0 name-r=1/0 home=1 dirs=1
user-session coordinated-read calls=1 matched=1 error=0
```

The native thread replay covered 8,000 calls across eight threads. UBSan
passed. ASan did not complete on the host, including an empty executable.

The final editor verification again selected the user copy. Window 366
belonged to PID 54027. The 3.3 and 3.8 plugin hosts were 54044 and 54046
under UID 501. Command-Q exited successfully. Stock TextEdit used its
existing system profile (UID 0). The private capture `textedit.png`
showed `Native document round trip 2026-12-15` in read.txt in window 368.
The document ACK arrived before the metrics file became readable.

```text
user-application-verified uid=501 extensions=0 path=/Users/mobile/Applications/Sublime Text (4200).app
1797332726.826 user-catalog pid=54027 result=0
1797332743.697 launch-app reaped id=custom-path pid=54027 result=exit-0
1797333116.235 open-documents app=/System/Applications/TextEdit.app pid=54737 nonce=91e2974e20756506 count=1 result=appkit-accepted
1797333203.683 launch-app reaped id=custom-path pid=54737 result=exit-0
```

A fresh ZIP of the device's existing Amadine 1.8.4 had SHA-256
`ff94717f123acf626c4333381303ea0525d8de77512ed4aadd0663825ba8f2b6`.
The source and installed executables both had SHA-256
`80a58e9e1a1fcef2d3234eafdc59f9091c7a39d685b0901abddd58ebc228dc29`.
The welcome panel was visible in `am-open.png` (window 357). The trial
ended there without accepting any agreement or testing editing.

```text
ok=yes launched-pid=51694 message=应用面板已显示，请在完整工作区中继续
user-extensions-verified candidates=1 records=1
user-application-verified uid=501 extensions=1 path=/Users/mobile/Applications/Amadine.app
1797331649.116 user-catalog pid=51694 result=0
1797331701.390 launch-app reaped id=custom-path pid=51694 result=exit-0
```

## Fresh vendor DMG

The [VideoLAN 3.0.24 arm64 DMG](https://download.videolan.org/pub/videolan/vlc/3.0.24/macosx/vlc-3.0.24-arm64.dmg)
matched the [published SHA-256](https://download.videolan.org/pub/videolan/vlc/3.0.24/macosx/vlc-3.0.24-arm64.dmg.sha256)
`64a89d93cdd30b0e97131743e246373db82d6826ea882d265d46d74b136da2b7`
and the device copy. The HFS image preview identified arm64, minimum
macOS 11.0 and ten direct imports. The importer reported matching code
pages. The main image streamed independently from the DMG and the one in
the user library had identical SHA-256
`26a122e5b2e3b3ac31634cbfd671d7c9c4648ba0618931e75424289a9c9b42b2`.

Runtime-confirmed via MacWSHostd.log and kernel oslog for the launch.

```text
1797332961.345 launch-app id=custom-path pid=54473 executable=/Users/mobile/Applications/VLC.app/Contents/MacOS/VLC
<Notice> 19:09:21 kernel_task[0]: AMFI: '/Users/mobile/Applications/VLC.app/Contents/MacOS/VLC': unsuitable CT policy 0x20 for this platform/device, rejecting signature.
1797332961.439 launch-app early-exit pid=54473 status=9 namespace=9 code=1 flags=0x40 stage=window
```

This particular vendor app installed and failed before its first window.
The catalog and installation trials used the same helper and control
protocol as Control Center. Physical picker taps remain untested. Both
temporary trial apps were removed by their exact receipts, leaving the
original Amadine and the working editor in place. The workspace and iPad
stayed up. Final checks reported nominal temperature, 28.39 °C.

## Installed SHA-256 digests

| Artifact | SHA-256 |
| --- | --- |
| libmachook.dylib | `d77c2b7656b076383b859b4a7c6d41fd6176c6b54a75b3a3bebb2849cd0cca38` |
| libmachook_arm64.dylib | `b5bfc6cced4748e3e3ed23f537c1a139c69e7e419282f29d98f79dab5bb372a2` |
| macwsworkspacectl | `4258a0bb9a932f9161aff72375ba1e4cd668f51eab6f732899fdbfdc2299ad51` |
| MacWSHost | `8df3886b62cd54ac7d61fd6f68e22b75a9e4e024fcc5b173945ea0daa6960085` |
