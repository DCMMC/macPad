# Application imports and native content checks, 2026-12-16

M1 iPad13,6, iPadOS 16.3.1 (20D67), Ventura 13.4 workspace.
Tests used the production importer, the same hostd requests as Control
Center and the Host input protocol. The Files picker and physical keys
were outside this trial. No VM, iPadOS web view or device reboot was used.

| Operation | Result |
| --- | --- |
| Original PeaZip 10.6.0 ARM64 disk image | Preview, install and repeat import passed. The OS refused execution. |
| Existing TextEdit imported under an accented name | Registration, exact reopen, document display, backup and restore passed. |
| Previously prepared Sublime Text 4200 | Read, edit, save, exit and read in a new process passed. An early frame lagged the file. |
| JavaScriptCore, Foundation HTTPS and Core Image | Independent controls passed. |
| AppKit HTML import | Invalid XPC connection, with the TextKit agent named in the error. |
| macOS WebKit and Safari | No rendered page. Both clients logged denied service lookups. |

## Import versus launch

The Control Center entry point in `MacWSHost/Launch/MacWSAppInspection.m`
calls `macws_install_app.py`. The UID 501 import in `macws_apps/install.py`
keeps original signatures and records `launch="untested"`. The
[workspace signing history](macpad-editor-web-20261215.md#which-sublime-text-build-ran)
does not establish which steps produced the existing Sublime copy. See the
[separate original ZIP trial](macpad-package-service-runtime-20261216.md)
for its 9/1 exit and the AMFI message. No signing workflow was changed here.

For an independent sample use the Apple silicon DMG from
[PeaZip 10.6.0](https://github.com/peazip/PeaZip/releases/tag/10.6.0).
Runtime-confirmed via shasum on the Mac and sha256sum on the iPad.
Both the original and installed main executable had the second digest.

```text
ed96ba770465d2c6718f7396803b22aa472c17c6346a1a9eb358edcf90239547  peazip.dmg
411d83055e39e40c92f2f5499e2c33f045b28d3c33b4938b3ab15563873e9d58  peazip.app/Contents/MacOS/peazip
```

Start with an empty destination, a trusted package and enough space
for extraction. Run these steps separately as mobile. Inspect the preview
and confirm the package before installing. The last step explicitly
requests the chosen copy.

```sh
bin=/var/jb/usr/macOS/bin
python3 -IB "$bin/macws_install_app.py" --preview -- "$dmg"
python3 -IB "$bin/macws_install_app.py" --offer-update -- "$dmg"
"$bin/macws_control_probe" launch-path /Users/mobile/Applications/peazip.app
```

The first preview returned `安装包包含无效或越界路径`. The directory
listing contained `b'Path = peazip.app/Icon\r'`. The Finder marker has
an empty data fork. The installer now preserves the exact leaf for that
file under an app root. It rejects executable, nonempty and conflicting
type declarations. The test covers the marker name and data fork only.
There is no claim of general resource fork preservation.

Nested tool inspection shares the existing directory, image and byte
budgets. Re-import found the same receipt. The six auxiliary candidates
included two whose pages could not be verified. Runtime-confirmed via
repeat.json, pea-runtime6.log and MacWSHostd.log. The kernel excerpts
omit timestamp prefixes and terminal colors.

```text
{'main': 'matched', 'launch': 'untested', 'components': {'matched': 4, 'failed': 0, 'unchecked': 2, 'truncated': False, 'samples': ['7z', '7zalt']}}
1797390904.567 launch-app early-exit pid=81181 status=9 namespace=9 code=8 flags=0 stage=window
1797393802.638 launch-app id=custom-path pid=90135 executable=/Users/mobile/Applications/peazip.app/Contents/MacOS/peazip
System Policy: launchdchrootexec(90135) deny(1) process-exec* /private/var/mnt/rootfs/Users/mobile/Applications/peazip.app/Contents/MacOS/peazip
Sandbox: hook..execve() killing peazip[pid=90135, uid=501]: (err=1) failed to apply exec policy
1797393802.694 launch-app early-exit pid=90135 status=9 namespace=9 code=8 flags=0 stage=window
```

These lines confirm an execution-policy failure. They do not identify
a specific CT policy or an auxiliary tool as its cause.

## Application identity, presentation and maintenance

Use a disposable copy of the workspace TextEdit bundle named `Café.app`
with the empty Finder marker. Import using the same helper. In separate
UID 501 sessions exercise `verify-user-application`,
`inspect-running-application` and `verify-reopen-application` as in the
[exact-copy trial](macpad-reopen-runtime-20261216.md#same-identifier-different-applications).
Repeat with U+00E9 and U+0065 U+0301. Check the receipt with
`--inspect-installed`, then use Move to Backup and Restore after quitting.

Runtime-confirmed via catalogOld.log and fieldFinal6.log. Before the
change one spelling failed catalog verification and the other failed
the running-app preflight. Both spelling forms resolved to the same
physical directory on the iPad. On the later run the requested editor
owned the front and the menu.

```text
user-application: exact URL not registered
running-application caller=86800 uid=501 pid=86651 owner=501 phase=verified pid-query=match bundle-query=match workspace=match frontmost=match menu=match active=yes onscreen=2
application-check caller=86810 uid=501 phase=matched pid=86651
```

A separate receipt check originally returned `NFD same True receipt False`.
Runtime-confirmed via the maintenance helper and MacWSHostd.log after the
fix. The two booleans in each move line indicate matching receipt and
expected operation result. The running guard was checked without moving
a live application.

```text
NFC same True receipt True
NFD same True receipt True
NFC guard 请先退出应用及其辅助程序，再试一次
NFD guard 请先退出应用及其辅助程序，再试一次
remove True True
offer-restore True True
restore True True
1797393684.661 open-documents app=/Users/mobile/Applications/Café.app pid=89845 nonce=48aa691321331978 count=1 result=appkit-accepted
1797393708.654 launch-app reaped id=custom-path pid=89845 result=exit-0
```

The Mac regression tests additionally exercise an accented executable
name, two live same-ID apps, an update with different canonical spelling,
restoration of the prior version and process-scoped CoreText registration.
Case changes and symbolic links remain separate negative controls.
The V2/V3 launch replay in `misc/test_app_launch_admission.py` checks that
a menu, transient or zero window number cannot satisfy ordinary window
readiness. Visible auxiliary UI can still protect its owner from automatic
windowless recovery.

## Editor round trip

The existing user-library Sublime Text 4200 executable retained SHA-256
`3e4c64224623bd8a8d59904a4dd59598e98902e7554aa417323a1a892084ccbf`.
Open a disposable plain-text document with `macws_control_probe open-documents`
and the full app path. Confirm which window contains the named file
before targeting it. A successful app reopen can focus another window.

* PID 86903 displayed `macPad reader 620`. The test activated window 883,
  selected all, entered `native editor 728` and saved. TextEdit PID 87744
  displayed the saved text in window 892. PID 89845 read it again via the
  alternate path in window 899.
* On the final library build PID 90754 with plugin hosts 90782 and 90784
  edited Final.txt in window 911. The file contained `final read 925`
  while the first Host capture still showed `fina`. The later capture
  showed the full line. PID 90948, with plugin hosts 90970 and 90972,
  displayed the same saved text in window 917. These captures establish
  eventual display only. Input-to-display latency remains unmeasured.

Runtime-confirmed via Host captures, ps, file reads and MacWSHostd.log.

```text
1797392950.434 open-documents app=/Users/mobile/Applications/Café.app pid=87744 nonce=9a641d6ebdef7b58 count=1 result=appkit-accepted
1797394108.456 open-documents app=/Users/mobile/Applications/Sublime Text (4200).app pid=90754 nonce=abbadf716f0fe4be count=1 result=appkit-accepted
1797394157.222 launch-app reaped id=custom-path pid=90754 result=exit-0
1797394158.988 open-documents app=/Users/mobile/Applications/Sublime Text (4200).app pid=90948 nonce=844b2639182ed457 count=1 result=appkit-accepted
1797394255.106 launch-app reaped id=custom-path pid=90948 result=exit-0
```

## Content controls and service activation

Use an awake, cool workspace. The network option sends requests to the
fixed example site. Without the flag the checks use local inputs.

```sh
sudo /var/jb/usr/bin/sh misc/macws_session_check.sh --network
python3 -IB misc/macws_app_matrix.py \
  --framework /System/Library/PrivateFrameworks/UIFoundation.framework/Versions/A/UIFoundation \
  --framework /System/Library/Frameworks/WebKit.framework/Versions/A/WebKit
```

Runtime-confirmed via accept6.log on M1. Each test uses a new UID 501
process. The aggregate status was 1. Both WebKit checks returned 42.

```text
user-session coordinated-read calls=1 matched=1 error=0
user-session standard-folders=6/6
content-check pid=90360 source=script step=evaluate
content-check pid=90360 source=script step=reuse
content-check pid=90360 source=script step=matched
html-import pid=90369 cocoa=1 code=4099 depth=0 service=com.apple.textkit.nsattributedstringagent
web-progress pid=90382 source=local last=request status=0
web-check pid=90382 source=local phase=process-terminated timeout=0 code=0
network-check pid=90390 phase=content-matched status=200 bytes=577 timeout=0 code=0
web-progress pid=90399 source=https last=request status=0
web-check pid=90399 source=https phase=process-terminated timeout=0 code=0
CI-PROBE blur radius=16 opaque=16384/16384 max-error=1 mean-error=0.078 red-profile=42,131,217
```

On the development Mac the corresponding native controls passed.
Runtime-confirmed via mac-ref.log.

```text
content-check pid=4450 source=script step=matched
content-check pid=4451 source=html step=matched
web-check pid=4457 source=local phase=content-rendered timeout=0 code=0
network-check pid=4462 phase=content-matched status=200 bytes=577 timeout=0 code=0
web-check pid=4463 source=https phase=content-rendered timeout=0 code=0
```

The M1 manifest inventory found the TextKit agent and both WebKit
programs with macOS arm64e images, each declaring ServiceType Application.
WebContent and Networking also declared multiple instances. Cocoa 4099
is NSXPCConnectionInvalid in the SDK's FoundationErrors.h. The import
probe found the TextKit identifier in the error. No matched kernel denial
for that agent was captured. A separate TextEdit trial declined the HTML
document. Its precise cause remains unconfirmed. The AppKit router now
retains the first managed failure's numeric Cocoa status locally without
replaying the request or putting userInfo on the wire.

Open a test webloc for `https://example.com/` using the Ventura Safari
path. Then use Command-L, type `example.com` and submit. PID 87579 used
the existing workspace profile (UID 0). Window 884 showed a browser shell
and blank content at both captures. Runtime-confirmed via safrun6.log,
contentOs6.log and MacWSHostd.log. The other two callers below are the
independent offline and online desktop WebKit trials under UID 501.

```text
1797392905.908 open-documents app=/System/Cryptexes/App/System/Applications/Safari.app pid=87579 nonce=7f58c1e5b57b4843 count=1 result=appkit-accepted
System Policy: Safari(87579) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
System Policy: Safari(87579) deny(1) mach-lookup com.apple.WebKit.Networking (xpc)
System Policy: macwsworkspacectl(83785) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
System Policy: macwsworkspacectl(83795) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
System Policy: macwsworkspacectl(83795) deny(1) mach-lookup com.apple.WebKit.Networking (xpc)
1797392946.634 launch-app reaped id=custom-path pid=87579 result=exit-0
```

Keep the app-scoped service contracts separate from desktop singleton
listeners. A passing script and HTTPS control does not prove a web process
can start. The two service denials apply to these clients and builds.
The older allocator experiment concerns a different stage of launch.

## Deployment and cleanup

Scoped deployments updated app-tools, hostd, workspace CLI and both
libmachook slices. The last library rebuild added the font identity change.
Safari's UI test preceded that rebuild. The independent web checks and
the final editor save and cold read followed it. All trial apps quit.
Both temporary imported bundles and their receipts were checked against
their original identities and digests and removed. The workspace remained
ready with nominal thermal state. No temporary screenshots are included.

The Guide and macPad regression runs reported 1,079 and 1,075 tests
respectively, each with two skips and zero failures. Both protocol
validators and runtime switch audits passed.
