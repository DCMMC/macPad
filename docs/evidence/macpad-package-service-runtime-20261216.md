# Package, launch and service trials on M1

December 16, 2026. iPad13,6 on iPadOS 16.3.1 (20D67), Ventura 13.4
(22F66). These trials used the UID 501 installation helper, the installed
Control Center protocol and exact AppInput PID/window targets. Captures
were inspected privately. Physical Files picker and Stage Manager taps,
sustained power and comparative MacBook performance were outside this run.

| Artifact | Import | Visible result on this device |
| --- | --- | --- |
| Two-component PKG using workspace TextEdit 1.18 | App plus one private font, repeated import recognized the same receipt | Open, reuse, edit, save and quit |
| APFS DMG using workspace Preview 11.0 | App and 44 direct imports inspected | PDF rendered, zoom changed the content, quit |
| [Original Sublime Text 4200 ZIP](https://download.sublimetext.com/sublime_text_build_4200_mac.zip) | Main and four auxiliary code-page checks matched | Denied before the first window, also after restore |
| Previously prepared Sublime Text 4200 | Existing user library copy retained | Both plugin hosts, cross-editor read and write, quit |
| macOS Safari and independent macOS WebKit | Already present | No page accepted. Both callers recorded denied lookups |

## Reproduce the package trials

Use the [ordinary installation flow](../app-installation.md). Build the
fixtures on a Mac with a temporary directory outside the source tree. Use
copies of the workspace's existing applications, preserving the executable
bytes. Keep the system copies and any user versions intact. Set the two
source variables to the respective copies. Run from the project root.

```sh
trial=$(mktemp -d)
mkdir "$trial/fonts" "$trial/dmg"
ditto "$editor_copy" "$trial/Native Document Trial.App"
ditto "$viewer_copy" "$trial/dmg/Document Viewer Trial.app"
python3 -B -c 'from misc.test_package_fonts import make_font
import sys
make_font(sys.argv[1], "MacPadServiceFace")' "$trial/fonts/MacPadServiceFace.ttf"
pkgbuild --component "$trial/Native Document Trial.App" --install-location /Applications "$trial/App.pkg"
pkgbuild --root "$trial/fonts" --identifier org.macpad.demo.fonts --install-location /Library/Fonts "$trial/Fonts.pkg"
productbuild --package "$trial/App.pkg" --package "$trial/Fonts.pkg" "$trial/Combined.pkg"
hdiutil create -fs APFS -srcfolder "$trial/dmg" -format UDZO -volname 'Document Viewer Trial' "$trial/document-viewer.dmg"
```

The build tools can vary container metadata. This run used these SHA-256
values. Recheck the extracted main images and font independently.

```text
60fe8be5abf38f9de472c9921c1180be0ddf327e7c6fdc1fe2f77cbd88da9646  Combined.pkg
e5f4de51484f7c2ff0477521353d37919f6df01c0f4312fd47c49f3140bbd00e  TextEdit
18e70e63c87b71c019d17eefc66ebf9c4f10f432b96bec8ff9713390c3357c73  MacPadServiceFace.ttf
fbc6bfda82c5dfaf554a62fea78fe4e7c6dc4a6ef94fa9db25ce6561bcb4b5b5  document-viewer.dmg
429a422c9e5b68aba8132d84113d28434c2732128688708130295b5f3fe1faa1  Preview
4835eb2a5d3f2b223ce93a27149f360ef158af9f8dd708b6f501d708c081d319  sublime_text_build_4200_mac.zip
6242c84b9f09357b60483332dda4252970a79b2974ea17c5987b3532b19a757e  vendor sublime_text
3e4c64224623bd8a8d59904a4dd59598e98902e7554aa417323a1a892084ccbf  prepared sublime_text
```

On-device automation ran the following commands as mobile on a trusted
sample with an unused destination. The second helper call publishes a
new import. Review the preview first. Opening is a separate action. Use a
disposable document already inside the workspace for each appropriate app.

```sh
bin=/var/jb/usr/macOS/bin
python3 -IB "$bin/macws_install_app.py" --preview -- "$sample"
python3 -IB "$bin/macws_install_app.py" --offer-update -- "$sample"
"$bin/macws_control_probe" open-documents "$guest_app" "$guest_document"
```

Runtime-confirmed via pretrial.json, installed.json and CustomApp.host.log.
The same Combined.pkg originally returned `此 PKG 需要写入系统目录，请改用独立的 .app 版本`.
After the change `"privateFonts": 1` and `"installed": true` were returned.
Repeat import reported `"alreadyInstalled": true` under the same receipt.
The font was present there and absent from both system and user Fonts.
The complete product must supply app files. Unsupported locations, scripts,
font-only products, excess aggregate resources and changed reviewed content
remain negative cases in `misc/test_macws_apps_pkg.py`.

## Document and editor results

Runtime-confirmed via MacWSHostd.log, CustomApp.host.log and ps.

```text
#### PACKAGE-FONTS pid=11678 registered=1 expected=1
1797357472.288 user-catalog pid=11678 result=0
1797357477.281 launch-document reuse id=custom-path pid=11678 executable=/Users/mobile/Applications/Native Document Trial.App/Contents/MacOS/TextEdit endpoint=ready
#### APP-INPUT OPEN-DOCUMENTS pid=11678 nonce=c89a30a8c50b3f2a count=1 urls=1 handler=NSDocumentController status=0 activation=requested ack=written
1797357481.669 launch-app reaped id=custom-path pid=11678 result=exit-0
1797357506.760 user-catalog pid=11879 result=0
501 11962 11879 (4200).app/Contents/MacOS/plugin_host-3.3
501 11965 11879 (4200).app/Contents/MacOS/plugin_host-3.8
#### APP-INPUT OPEN-DOCUMENTS pid=11879 nonce=3376b3f976982489 count=1 urls=1 handler=AppKit.odoc.openFiles: status=0 activation=requested ack=written
1797357522.147 launch-app reaped id=custom-path pid=11879 result=exit-0
user-application-verified uid=501 extensions=0 path=/Users/mobile/Applications/Document Viewer Trial.app
#### APP-INPUT OPEN-DOCUMENTS pid=14000 nonce=c9b72d06feab327d count=1 urls=1 handler=AppKit.odoc.openFiles: status=0 activation=requested ack=written
1797358301.814 launch-app reaped id=custom-path pid=14000 result=exit-0
```

Window 720 displayed the preceding editor's saved text `native editor 625`.
The second open reused TextEdit PID 11678. Select All, text and Save changed
the bytes to `native cross app 362`. Sublime window 731 displayed that line,
then `native test 728` after the same editing sequence. Final file SHA-256
was `5358b3b26d0f67ff3c70ccac793728053ac73bab31019d270fed1be3edd5f4c2`.
An earlier capture on PID 8103 still showed partial text after saving.
Do not infer display latency from the save time alone. Preview window 736
showed both `Native PDF 941` and `macOS document from macPad`. Command-=
enlarged both lines. Captured frame digests follow.

```text
b645da2afdf7630c3cb6af25029aa31bc8892f3cdba73a5e3d1c864a856d31dd  sub8.png
b6e009807b86ea8eb741834894e50dc9bd5868528578bb82444cdd712b26d7f5  sub8-saved.png
5deb2ce085f7ca7a50f94cc2900505b960017568d8803ee37d5dd3bc77a8c4f8  viewer10.png
a3c09cf62f8ed3d21d40a4ba9ecfd8b2c93045d64f9ae5fdd4e814110c7c0002  viewer10-zoom.png
```

The native AppKit replay in `misc/test_appkit_document_open.py` checks
inline cancellation (-128), failure (-10000), nested events, missing and
late replies and launch before handler registration. Previously calling
the void openFiles delegate directly reported acceptance for all three
inline results. The new path dispatches one local open-documents event
through the registered Cocoa handler. A missing inline reply confirms
delivery only. No retry is made after dispatch.

The [4200 history](macpad-editor-web-20261215.md) and [two image
comparison](macpad-app-recovery-20261215.md) remain relevant. The
prepared workspace and user library executables had the same digest.
The fresh vendor ZIP passed strict deep codesign verification on the Mac.
On the iPad the main image matched the ZIP before and after backup and
restore. Runtime-confirmed via MacWSHostd.log and vendorlogs10.log during
the second launch. The AMFI line identifies a path, without a PID.

```text
1797357988.922 launch-app early-exit pid=13199 status=9 namespace=9 code=1 flags=0x40 stage=window
1797358031.980 launch-app id=custom-path pid=13329 executable=/Users/mobile/Applications/Sublime Text.app/Contents/MacOS/sublime_text
<Notice> 02:07:12 kernel_task[0]: AMFI: '/Users/mobile/Applications/Sublime Text.app/Contents/MacOS/sublime_text': unsuitable CT policy 0x20 for this platform/device, rejecting signature.
1797358032.035 launch-app early-exit pid=13329 status=9 namespace=9 code=1 flags=0x40 stage=window
```

The June note names a preparation script without an artifact hash. The
September plugin-host adapter runs after admission. These observations
do not establish a reproducible preparation method for the vendor ZIP.

## PID reuse and stale publications

Runtime-confirmed via MacWSHostd.log and sub4.txt before the hostd changes.

```text
1797312157.226 app-session track id=custom-path pid=7702 executable=/System/Applications/TextEdit.app/Contents/MacOS/TextEdit uid=0
1797312195.170 launch-app reaped id=custom-path pid=7702 result=exit-0
1797356519.053 launch-app id=custom-path pid=7702 executable=/Users/mobile/Applications/Sublime Text (4200).app/Contents/MacOS/sublime_text
ok=no launched-pid=0 message=应用进程身份已变化或无法确认，已取消本次打开操作。
```

ps showed the second process running as UID 501. The old files remained
under the sticky workspace temp directory. The request failed, the bytes
did not change and the isolated test process was terminated. No global
cleanup ran. The exact timing of the first identity check was not captured.

```text
srw------- 1 root wheel   0 2026-12-15 13:22:37.216250479 +0800 /var/mnt/rootfs/private/tmp/macws_app_input.7702.sock
-rw-r--r-- 1 root wheel 136 2026-12-15 13:22:41.629342386 +0800 /var/mnt/rootfs/private/tmp/macws_window_metrics.7702.bin
```

The macOS native spawn replay inserts records for the actual suspended
child. The iPad replay used the production header in a separate sticky
directory with a copy of the old metrics and a newly created root-owned
test socket. Runtime-confirmed via suite-guide10.log and artifactverify9.log.

```text
recycled=ready invalid=5 reaped=5 neighbor=intact
sticky=1777 uid501-unlink=denied socket=0 metrics=0
fresh isolated namespace rc=0
rebind uid=501 republish uid=501 neighbor=untouched
```

These cover the two invariants separately. The final device run did not
force iPadOS to allocate the same PID again. Only fresh, suspended GUI
children use this preparation. Existing applications use read-only
ownership and timestamp checks. The native reaper tests also leave the
status of a reused child for its original waiter.

## Shared services

The original service constructor replay and 64-live-connection replay
reported the first two lines. The updated native tests and an iPad
UID 501 run using anonymous XPC objects reported the rest.

```text
constructors=2 tracked=1
active=64 retained=32
constructors=2 tracked=2
active=64 retained=64 concurrent=1 unrelated=64
uid=501 active=64 retained=64 concurrent=1 unrelated=64
```

The shared route describes the dedicated listener and its instance
contract together. Each marked connection can consume its own metadata
once. The client context, queue and other services are untouched. This
does not establish thumbnail generation. Only the idle Ventura satellite
and thumbnail jobs were refreshed after checking the job, path, arguments,
PID, group and owner. The iPadOS thumbnail agent stayed at PID 3552.
Runtime-confirmed via qlrefresh9.log, with the same failed result codes
before refresh in thumbpre.log.

```text
satellite new 12380
thumbnails new 12391
thumbnail updated pdf rc=1
thumbnail updated icns rc=1
thumbnail updated txt rc=1
```

The final PDF and ICNS errors included `GSLibraryErrorDomain Code=7`.
The final text request included `GSLibraryErrorDomain Code=3 "Generation not found"`.
See the [earlier controls](finder-icon-acceptance-20260919.md) for why
these errors do not isolate a storage service or generator.

The new SharedFileList step of explicit repair was run in isolation with
healthy services. The complete repair action was exercised in controlled
shell tests only. Runtime-confirmed via filecheck7.log and userlist10.log.

```text
before=45775 45665 45707
[macos_gui] macOS SharedFileList snapshot round-trip ready.
after=45775 45665 45707
shared-file-list-ready items=10 seed=2962842771
shared-file-list-ready items=10 seed=2374840607
uid501 shared-file-list-ready rc=0
```

## macOS WebKit remains unavailable

The [Safari procedure](macpad-native-document-routing-20261216.md)
used a webloc followed by Command-L, example.com and Return. Window
712 showed the typed domain and then a progress bar over an empty area.
Safari was closed after capture. Runtime-confirmed via sf7logs.log and
MacWSHostd.log with terminal color codes removed. This preceded the last
hostd changes to waiter ownership and freshness.

```text
<Error>  01:52:14 kernel_task[0]: System Policy: Safari(10364) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
<Error>  01:52:14 kernel_task[0]: System Policy: Safari(10364) deny(1) mach-lookup com.apple.WebKit.Networking (xpc)
1797357143.851 launch-app reaped id=custom-path pid=10364 result=exit-0
```

The final independent check ran `misc/macws_session_check.sh --network`.
Runtime-confirmed via lastsession11.log and userweb11.log.

```text
user-session coordinated-read calls=1 matched=1 error=0
user-session standard-folders=6/6
<Error>  02:09:12 kernel_task[0]: System Policy: macwsworkspacectl(13662) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
web-progress pid=13662 source=local last=request status=0
web-check pid=13662 source=local phase=process-terminated timeout=0 code=0
session-check probe=verify-web-content result=42
network-check pid=13676 phase=content-matched status=200 bytes=577 timeout=0 code=0
<Error>  02:09:15 kernel_task[0]: System Policy: macwsworkspacectl(13684) deny(1) mach-lookup com.apple.WebKit.Networking (xpc)
web-progress pid=13684 source=https last=request status=0
web-check pid=13684 source=https phase=process-terminated timeout=0 code=0
session-check probe=verify-web-network result=42
```

Foundation's body match applies only to that request. Neither local
interaction nor real website content rendered. There was no browser
substitution, WebKit service remap or app-specific web change. The old
[allocator experiment](settings-system-apps-safari-20260913.md) concerns
a later stage in a different configuration.

## Deployed files and limits

```text
9a8470fa384bab361801940eeca20d0c65b7729b9d9ff00d3a53c58d1cd04aaf  macws_apps/pkg.py
9124bb0399b390f3cbc9b597776539246dbea30e9eee394f9157938da01380ff  macos_gui.sh
36e852d31b1007a22ee5995c55cec70c1bc38e1859b06fa50a3a5cb7afd3f93b  libmachook.dylib
1c4fd4fc1476d6ff3d2deaa28d67be5d2f0685982a87581b2ea08830693f80fe  libmachook_arm64.dylib
9d092c7519782b7304352391d307776f2e602d46fb8fcc7c244b247059378587  macwshostd
f58820808ff6dfaaae7914246af4f5b569aa4bd89c20adc045c4726da43ef409  macws_control_probe
```

The guide ran 1,000 tests and macPad ran 996. Both suites passed with
two skips for unavailable private WeChat and Office fixtures. Native
protocol and runtime switch audits passed. The host's separate ASan
experiment timed out even for an empty AppKit control. No ASan acceptance
is claimed. The workspace and iPad did not restart. WindowServer remained
45775, Finder remained 3056 and sampled thermal state was nominal. The
temporary packages, their three receipts and disposable documents were
checked against their sources before removal. The preexisting prepared
editor and its receipt remain in place.

## Guest command lookup

The later hostd build separates iPadOS maintenance tools from command
lookup by UID 501 applications, their helpers and user workspace tasks.
The independent session check resolves its outer timeout before changing
PATH. The Terminal shell and installer retain their own environments.

For the A/B, use the same UID 501 Ventura login as the session check,
starting a fresh /bin/sh with each PATH below. Use command -v to observe
the selected tool. The device trial ran the following read-only check on
the guest system version file. The explicit path is the control.

```sh
command -v stat
stat -f '%z' /System/Library/CoreServices/SystemVersion.plist
/usr/bin/stat -f '%z' /System/Library/CoreServices/SystemVersion.plist
```

Runtime-confirmed via guestpath12.log, selected lines.

```text
guest-path=/var/jb/usr/bin:/var/jb/usr/sbin:/usr/bin:/bin:/usr/sbin:/sbin
guest-tool=stat result=/var/jb/usr/bin/stat
dyld[15001]: Library not loaded: @rpath/libiosexec.1.dylib
guest-stat=134 value=
guest-control=0 value=599
guest-path=/usr/bin:/bin:/usr/sbin:/sbin
guest-tool=stat result=/usr/bin/stat
guest-stat=0 value=599
guest-control=0 value=599
```

The deployment used the hostd-only component. The user-library editor
was closed beforehand. The same prepared 4200 main image started with
two plugin hosts. The three PATH records below are the only environment
field retained from ps. Runtime-confirmed via ps and MacWSHostd.log.

```text
15892 PATH=/usr/bin:/bin:/usr/sbin:/sbin
15932 PATH=/usr/bin:/bin:/usr/sbin:/sbin
15934 PATH=/usr/bin:/bin:/usr/sbin:/sbin
1797358863.046 user-catalog pid=15892 result=0
1797358864.467 open-documents app=/Users/mobile/Applications/Sublime Text (4200).app pid=15892 nonce=60e5bb6cc35e77f2 count=1 result=appkit-accepted
1797358905.528 open-documents app=/Users/mobile/Applications/Sublime Text (4200).app pid=15892 nonce=a49b47799a008cb2 count=1 result=appkit-accepted
1797358960.329 launch-app reaped id=custom-path pid=15892 result=exit-0
```

The first metrics generation contained zero windows even though document
acceptance was reported. The later generation contained two editors and
an update dialog. Escape dismissed that dialog. A second explicit open
focused window 751. Private captures sub12b.png and sub12check.png showed
`guest tools 124` and `guest tools 731` respectively. An initial read
about 1.2 s after Command-S still saw the old digest. A later read
confirmed the new 15 bytes with SHA-256
`339ebcf869160848f01648bf14bbf6177c144e7c8f7cefc6f3f1db96de7d6b4e`.
Wait for the actual bytes before reporting a save. The editor closed
and the test document was removed. No upgrade was requested.

## Independent application activation

After the editor exited, three fresh UID 501 macwsworkspacectl processes
ran `open-application` with the exact paths below. This invokes the stock
NSWorkspace launch API. No target was already open. Runtime-confirmed via
ls-clients14.log, with terminal color codes removed.

```text
<Error>  02:31:11 runningboardd[1218]: Could not find attribute name LaunchRoleUserInteractive in domain plist com.apple.launchservicesd
<Error>  02:31:11 macwsworkspacectl[17362]: Launch Services, forced to convert an NSError to an OSStatus, came up with kLSUnknownError for Error Domain=RBSAssertionErrorDomain Code=2 "Could not find attribute name in domain plist" UserInfo={NSLocalizedFailureReason=Could not find attribute name in domain plist}
<Error>  02:31:11 macwsworkspacectl[17362]: LAUNCH: Launch failure with -10810/kLSUnknownErr <FSNode 0x142f08250> { isDir = y, path = '/Users/mobile/Applications/Sublime Text (4200).app' }
<Error>  02:31:11 macwsworkspacectl[17365]: LAUNCH: Launch failure with -10810/kLSUnknownErr <FSNode 0x135e19ee0> { isDir = y, path = '/System/Applications/TextEdit.app' }
<Error>  02:31:11 macwsworkspacectl[17368]: LAUNCH: Launch failure with -10810/kLSUnknownErr <FSNode 0x144805140> { isDir = y, path = '/System/Cryptexes/App/System/Applications/Safari.app' }
```

The client errors report RBSAssertionErrorDomain Code=2. The daemon
identified the missing attribute in the same sample. This agrees with
the [Finder observation](finder-document-open-20260907.md). A generic
-10810 alone cannot identify the missing attribute. The runtime reader
now counts those records separately. Replaying each of 17362, 17365 and
17368 as the requesting PID yielded the following result for each.

```json
{"acceptance": "untested", "counts": {"launchservices-missing-attribute": 2, "launchservices-open-failed": 1}, "truncated": false}
```

These are log lines for one request per client. The system launch failure
also occurred with applications that opened via Control Center. It does
not explain the separate vendor launch rejection or prove why a running
browser failed to render. Runtime-confirmed via path-session12.log after
the PATH change, with the same user session and network checks.

```text
session-check probe=verify-user-session result=0
web-check pid=16341 source=local phase=process-terminated timeout=0 code=0
network-check pid=16355 phase=content-matched status=200 bytes=577 timeout=0 code=0
web-check pid=16363 source=https phase=process-terminated timeout=0 code=0
```

Final installed SHA-256 values for the two rebuilt outputs follow.

```text
d08a5d7d949c1dd900e015d7911f5d27fcae817e1ece64411f3e20b46581d308  macwshostd
6cd9d9f8e879e742cc5e435bbf360ca50ebfa5aee2c538707453df14d298548f  macws_control_probe
```

The two environment tests failed on the previous code. With the fix,
the Guide ran 1,001 tests and macPad ran 997, each with two skips. After
adding the offline log classification, all 12 runtime reader tests passed
in each repository. The protocol validators and runtime switch audits
passed in both. The device stayed nominal at 33.00–33.09 °C in follow-up
samples. WindowServer, Finder and the workspace stayed up.
