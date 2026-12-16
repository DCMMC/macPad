# Application identity, service replies and content on 2026-12-16

M1 iPad13,6 running iPadOS 16.3.1 (20D67) and the Ventura 13.4 workspace.
The reference Mac ran arm64 macOS 26.6.2. These runs used the Control Center
import helper as UID 501, the hostd document request and Host input records.
The Files picker and physical keys were outside this trial.

| Test | Observed on the M1 |
| --- | --- |
| Static PKG, existing Ventura TextEdit | Imported, displayed a document, saved edits, read a second editor's changes |
| Previously prepared Sublime Text 4200 | Both plugin hosts, displayed text, edited, saved, quit, reopened with a new PID |
| Original MarkEdit 1.20.3 DMG | Installed with identical main executable. The OS refused execution before document delivery |
| AppKit identity, local XPC round trip, JavaScriptCore, Foundation HTTPS | Passed separately |
| Embedded project XPC worker | No verified response. Cocoa 4099 |
| Ventura WebKit and Safari | Service lookup denied, no rendered page |

## Package, launch and document delivery

Copy the workspace's existing TextEdit bundle into a private empty staging
directory as `Study Editor 837.app`. Use `pkgbuild --root` with install
location `/Applications` and a unique identifier. Use
`productbuild --synthesize`, set the component choice's `start_selected`
and `start_enabled` to `true`, then build the product using that distribution.
The automated counterpart is in `misc/test_macws_apps_pkg.py`.

Runtime-confirmed via before7.json, after7.json, study.json and repeat7.json.
The same input first produced “此 PKG 需要 macOS 安装器，请下载独立的 .app 或 ZIP 版本”.
After deployment, preview reported arm64e TextEdit 1.18 and installation
published it in the user library. The final repeated import reported
`alreadyInstalled: true` with the same receipt. The installed executable
and input both hashed to
`e5f4de51484f7c2ff0477521353d37919f6df01c0f4312fd47c49f3140bbd00e`.
With the final parser, a product whose outline named a missing choice
was rejected. Another preview selected `zh-CN` and decoded “仅用于预览 837”.
No terms were accepted.

Open a new plain-text document via `open-documents`, activate the exact
PID/window, select all, type a distinct marker and save. Verify the bytes
before quitting. Start the second editor with that path and repeat.
Runtime-confirmed via MacWSHostd.log, ps, file reads and private Host frames.

```text
1797412325.840 open-documents app=/Users/mobile/Applications/Study Editor 837.app pid=19232 nonce=669b30dbc2020491 count=1 result=appkit-accepted
1797412418.771 launch-app reaped id=custom-path pid=19232 result=exit-0
1797412420.150 open-documents app=/Users/mobile/Applications/Sublime Text (4200).app pid=19462 nonce=af1ab47280101947 count=1 result=appkit-accepted
1797412466.137 launch-app reaped id=custom-path pid=19462 result=exit-0
1797412467.802 open-documents app=/Users/mobile/Applications/Sublime Text (4200).app pid=19654 nonce=73af2fd074843282 count=1 result=appkit-accepted
1797412486.998 launch-app reaped id=custom-path pid=19654 result=exit-0
1797415155.517 launch-app reaped id=custom-path pid=25342 result=exit-0
```

TextEdit window 933 displayed `guest controls 837` and saved `pkg saved 837`.
Sublime window 945 displayed that text. Its plugin hosts 3.3 and 3.8 were
PIDs 19490 and 19492. An initial file read 1.1 seconds after Command-S still
showed the old text. A later read and the rendered editor both showed
`sublime saved 837`. A fresh Sublime process displayed the edit in window
951 with plugin hosts 19675 and 19677. TextEdit window 961 also displayed
it. This is the [previously prepared copy](macpad-app-recovery-20261215.md)
with SHA-256 `3e4c64224623bd8a8d59904a4dd59598e98902e7554aa417323a1a892084ccbf`.

## Unmodified vendor control

The [official Ventura download](https://github.com/MarkEdit-app/MarkEdit/releases/tag/macos-13)
was MarkEdit 1.20.3. The 2,421,969-byte DMG had SHA-256
`01481346f1e9388b2180fc24cd469cd41ee76c5d760ad4b99bbf8c8459e9225a`.
On the Mac, `hdiutil verify` and strict deep codesign verification passed.
The arm64 image linked WebKit. Preview reported 26 direct imports and no
missing or unresolved entries. Code pages matched for the main image and
one auxiliary component. The vendor and installed main image both hashed
to `7ff1e47015473ed5b822561bc7f07e3e8e0ca995f7ddd1d9c70372f3659ee264`.

Runtime-confirmed via MacWSHostd.log and mark-oslog during the single
attempt to open Study.md. The AMFI record identifies the path without a PID.

```text
1797414521.754 launch-app id=custom-path pid=23995 executable=/Users/mobile/Applications/MarkEdit.app/Contents/MacOS/MarkEdit
AMFI: '/Users/mobile/Applications/MarkEdit.app/Contents/MacOS/MarkEdit': unsuitable CT policy 0x20 for this platform/device, rejecting signature.
1797414521.809 launch-app early-exit pid=23995 status=9 namespace=9 code=1 flags=0x40 stage=document
```

The [original Sublime download](macpad-package-service-runtime-20261216.md)
had the same policy message. MarkEdit did not reach a web content test.
Do not attribute a CT decision to a PID using signal 9 or the exit code alone.

The Host invokes the unprivileged importer in `MacWSAppInspection.m`.
The separate hostd first launch uses `LaunchRootExecutable` and
`launchdchrootexec`. The exec client in `libmachook/exec_hooks.c` runs
inside an existing guest process. Its read discards the response bytes.
In `autosignd/main.c` the ordinary path handler returns void and the
response does not attest to the target's successful execution. The
historical script reference lacks a reproducible artifact comparison.
The import trials preserved the original images.

## Safari before and after correcting the command search path

Open an Example.webloc in the exact Ventura Safari bundle. Use Command-L
and Return with `https://example.com/` and inspect the rendered window.
Runtime-confirmed via the selected PATH fields in safprof7.log and
safprof7new.log, sf-stock, sf-new and Host captures. Both showed the
requested domain and a blank body. HOME and TMPDIR did not change.

```text
17754  /var/jb/usr/bin:/var/jb/usr/sbin:/usr/bin:/bin:/usr/sbin:/sbin
18724  /usr/bin:/bin:/usr/sbin:/sbin
System Policy: Safari(17754) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
System Policy: Safari(17754) deny(1) mach-lookup com.apple.WebKit.Networking (xpc)
System Policy: Safari(18724) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
System Policy: Safari(18724) deny(1) mach-lookup com.apple.WebKit.Networking (xpc)
```

The [earlier guest stat comparison](macpad-package-service-runtime-20261216.md#guest-command-lookup)
explains why ordinary Ventura consumers need the guest command path. This
change did not restore WebKit. Both Safari processes exited normally.

## Desktop application and service controls

Use the [fixture instructions](../macpad-compatibility.md) with a matching
build of the project's own macOS CLI. Run each check in a fresh ordinary
user process. On the iPad, use the UID 501 environment from
`misc/macws_session_check.sh`. Register the installed fixture with
`register-user-application` and verify the exact URL in another process
with `verify-user-application`. These direct launches separately exercise
the application bundle and the AppKit lifecycle. A cold NSWorkspace open
of the first content fixture and the imported editor returned Cocoa 256,
RBSRequestErrorDomain 5 and RBSAssertionErrorDomain 2 (open7.log).

Runtime-confirmed via case8.log. Each pair used identical executable bytes
inside and outside the app bundle. The `appkit` mode waited for the actual
launch notification. The `window` mode additionally attached the view to
an NSWindow without ordering it onscreen. The original probe is unchanged.

| Mode | Standalone PID | Matched bundle PID | Mac | M1 workspace |
| --- | --- | --- | --- | --- |
| Offline appkit | 21734 | 21771 | Both rendered | Both exited 42 |
| Offline window | 21744 | 21788 | Both rendered | Both exited 42 |
| Online window | 21760 | 21799 | Both rendered | Both exited 42 |

Desktop passes required layout, a DOM event for the offline button or
HTTP 200 and matching title/body for HTTPS, and a nonuniform snapshot.
The two native Safari trials were separate. A snapshot from this fixture
cannot establish visible, interactive Safari content.

The final service fixture used the same protocol and listener for a
private loopback and an application-scoped service. The named test uses
only its declared fixture service. It checks the UUID, peer UID, two
distinct process IDs and the service image path and file identity.
Runtime-confirmed on the Mac and via svc9.log on the M1.

```text
loopback-check pid=55001 phase=reply self=55001 code=0 cocoa=0
service-check pid=54995 phase=reply worker=55006 code=0 cocoa=0

loopback-check pid=25090 phase=reply self=25090 code=0 cocoa=0
service-check pid=25107 phase=error worker=0 code=4099 cocoa=1
web-app pid=25117 uid=501 identity=matched launched=1 attached=1
web-progress pid=25117 source=local last=request status=0
web-check pid=25117 source=local phase=process-terminated timeout=0 code=0
service-check pid=25128 phase=error worker=0 code=4099 cocoa=1
loopback-check pid=25138 phase=reply self=25138 code=0 cocoa=0
network-check pid=25153 phase=content-matched status=200 bytes=577 timeout=0 code=0
web-app pid=25164 uid=501 identity=matched launched=1 attached=1
web-progress pid=25164 source=https last=request status=0
web-check pid=25164 source=https phase=process-terminated timeout=0 code=0
System Policy: macwsworkspacectl(25117) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
System Policy: macwsworkspacectl(25164) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
System Policy: macwsworkspacectl(25164) deny(1) mach-lookup com.apple.WebKit.Networking (xpc)
```

The independent session run (post7.log) reported the following.

```text
content-check pid=21954 source=script step=matched
html-import pid=21962 cocoa=1 code=4099 depth=0 service=com.apple.textkit.nsattributedstringagent
session-check probe=verify-image-filter result=0
```

No matching access denial was captured for Echo or the HTML agent. A
shared cause with WebKit is unproven. The loopback verifies message and
reply handling within a process. It does not exercise launch of a service.
Only explicitly requested checks exercise these paths.

## Regression and cleanup

The Guide ran 1,088 tests and macPad ran 1,084. Each reported two skips
and zero failures. Both protocol checks and runtime switch audits passed.
Deployment covered hostd, the workspace CLI and the app importer. All six
temporary installations were removed after checking their receipt and
tree digest. Test documents were checked and removed. The original
Sublime image remained unchanged. The workspace was ready and thermal
state was nominal. No iPad reboot, alternate renderer or VM was used.
