# Native graphics, document launches and desktop services on M1, 2026-12-16

iPad13,6, iPadOS 16.3.1 (20D67), Ventura 13.4 (22F66). WindowServer
stayed at PID 45775. The iPad and workspace stayed up. The session used
the production user installer, hostd control operations and exact AppInput
targets. Physical Files picker taps and Control Center UI layout remain
untested. This report omits personal screenshots and full device logs.

| Capability | Observed result |
| --- | --- |
| Core Image on Metal | Three Gaussian radii passed numerical readback |
| IconServices | Document icon rendered, no new F11H assertion in the next 32 minutes |
| Prepared Sublime 4200 and a repackaged Ventura text editor | Visible edits survived saves, exit and a different reader |
| Fresh vendor Bean 3.7.8 | Imported, execution rejected before a window |
| Stock NSWorkspace launch | Three callers failed, including two apps usable via hostd |
| Foundation HTTPS | HTTP 200 with expected text |
| macOS Safari and separate desktop WebKit clients | Failed to display content |

## The wait before the editor appeared

Runtime-confirmed via MacWSHostd.log and the main thread of sample1.txt
(`/usr/bin/sample 18755 1 10`). Selected frames follow, with indentation removed.
At sampling time there was no editor window despite an AppKit reply.

```text
1797360234.048 open-documents app=/Users/mobile/Applications/Sublime Text (4200).app pid=18755 nonce=60c5e0ae7e26cbf3 count=1 result=appkit-accepted
84 update_title(px_window_t*)  (in sublime_text) + 168  [0x10119336c]
84 -[NSWindow _setRepresentedURL:]  (in AppKit) + 68  [0x19f65cce8]
84 -[NSWorkspace _defaultDocumentIcon]  (in AppKit) + 64  [0x19f6f2cf8]
84 -[ISIconManager _init]  (in IconServices) + 540  [0x1a94c53e0]
84 xpc_connection_send_message_with_reply_sync  (in libxpc.dylib) + 264  [0x19bf19c3c]
```

Runtime-confirmed via `launchctl print system/com.macwsguide.iconservicesagent`
in iconInspect.log, iconservicesagent.log and
iconservicesagent-2026-12-16-014751.ips. The service still appeared in the
job list. The log contained 108 occurrences of F11H. PID 8428 terminated
with SIGABRT. The crashing thread and one other thread implicated MPS
compilation and Core Image. Selected lines from the log and crash reader follow.

```text
check-line=state = spawn scheduled
check-line=runs = 108
check-line=last terminating signal = Abort trap: 6
MPSLibrary.mm:485: failed assertion `MPSLibrary::MPSKey_Create internal error: Unable to get MPS kernel F11H. Error: Compiler encountered an internal error
check-coalitionName com.macwsguide.iconservicesagent
check-frame MPSCore 0x599f4 MPSLibrary::MPSKey_Compile(MPSKey_data*)
check-image MPSCore 315e13c7-26d8-3553-b717-53ac0d0551ba
check-thread 1  MPSLibrary::MPSKey_Compile(MPSKey_data*) +[CIBlurProcessor processWithInputs:arguments:output:error:]
```

The original editor eventually appeared. Its saved text changed from
`session 129` to `session 731` (savedSub2.png). That observation excludes
a permanent launch failure for this prepared copy.

## Decoding and running the complete library

On the same device, use `parse_function_records` in
`misc/repack_metallib_macabi.py`. For each MTLB, extract F11H starting at
`u64(data, 72) + record["bitcode_offset"]` for `record["bitcode_size"]`
bytes. SHA-256 values identify the exact inputs.

| Artifact | SHA-256 |
| --- | --- |
| MPSImage default | `376ded7ee154429f6950656eb668b26af27fc6149b734b11dd48a33d68fe4285` |
| Original F11H, 6944 bytes | `0fa8f789101d5c7d9f292e0ccc068950d7495a2a853588b4067ccdd873778e2c` |
| Previous translated MPSImage | `342738608c912eab663879868288299e38147ea64d45b74f57bc0dd12761b2de` |
| Previous translated F11H, 7392 bytes | `6aeb00477fa3ca6ab59a9a125d22e2c6a3791fb3ff6873a890703871bc9f28f7` |
| Device-produced MPSImage | `84973060c51620471389178f7f00d6bde68f3fdf1609cda48072db46f7663916` |
| Previous MetalFX | `4c3e414af3269420ac240e75254898e8ec0d247e861cb562adffa9bb20df4264` |
| Device-produced MetalFX | `ca3704b6902985b228d658185272b05af60e319dd9d4b7c5196ca64d1030a668` |

LLVM 16 could disassemble both F11H modules. The textual difference was
the module path and the change from `air64-apple-macosx13.4.0` to
`air64-apple-ios19.0.0-macabi`. The device reader rejected the serialized
attributes in the old translation. MetalFX MFX_Scale also failed to decode.
Runtime-confirmed via the installed macws-llvm-dis and blurA2.log. The
radius 2 process timed out after 16 seconds.

```text
macws-llvm-dis: output.bc: Unknown attribute kind (71) (Producer: 'LLVM16.0.0' Reader: 'LLVM ')
#### METAL2METAL accepted-manifest path=/usr/local/share/macws/metal2metal/routes/mpsimage-default.route.plist sourceFunctions=1825 translated=1825
#### MACWS-METAL-TARGET specialization-internal-failed selector=newSpecializedFunctionWithDescriptor:destinationArchive:functionCache:error: name=F13H descriptor=0x14ee941f0 error=Compiler encountered an internal error; preserving original function path
probe-rc=124
```

Repeat in separate UID 501 Ventura processes using the same controller and
environment as [the manual session check](../../misc/macws_session_check.sh).
The paired trial enabled `MACWS_RUNTIME_DIAGNOSTICS=1` and `CI_PRINT_TREE=4`
only for these clients. Only the MPSImage route and its paired library
changed between the radius 2 samples. The later MetalFX replacement was
independent. Runtime-confirmed via blurB2.log and blurB816.log.

```text
#### MACWS-METAL-TARGET specialized-internal selector=newSpecializedFunctionWithDescriptor:destinationArchive:functionCache:error: name=F13H descriptor=0x1217043f0 archive=0x0 cache=0x0 function=0x126753ee0
#### MACWS-METAL-TARGET specialized-internal selector=newSpecializedFunctionWithDescriptor:destinationArchive:functionCache:error: name=F11H descriptor=0x1246aa9d0 archive=0x0 cache=0x0 function=0x12484eff0
CI-PROBE blur radius=2 opaque=16384/16384 max-error=1 mean-error=0.031 red-profile=58,153,228
CI-PROBE blur radius=8 opaque=16384/16384 max-error=1 mean-error=0.032 red-profile=44,134,218
CI-PROBE blur radius=16 opaque=16384/16384 max-error=1 mean-error=0.078 red-profile=42,131,217
```

The test compares all RGB channels to discrete Gaussian weights across
horizontal, vertical and quadrant edges in linear space. It requires
16,384 opaque pixels, a maximum channel error of 12 and mean error at most
2 on a 0–255 scale. The Mac control measured means of 0.031, 0.019 and
0.073. This is a correctness test. It measures neither throughput nor power.

The former deep install separately translated MPSImage with LLVM 16.
Deep install, preflight and explicit repair now use the same provisioner.
Keep the [historical iPadOS 16.2 identities](ios16-2-mps-native-llvm-identities-20260929.md)
subject to reader checks on that device. The M1 result does not establish
M2 compatibility. No M2 was retested. See [deployment and reader checks](../metal2metal.md).

The installed tools checked 6,333 modules across MetalFX (31), MPSCore
(4,119), MPSImage (1,825), MPSNDArray (148), Office (28), QuartzCore
(128) and SkyLight (54). This covers decoding. Only the exercised
functions have specialization or pixel evidence. Repeating the preflight
reported `[INFO] complete metal2metal runtime verification reused for this bootsession`.

## Service recovery and explicit repair

Only the inactive Ventura iconservicesagent job was reloaded after checking
its plist, arguments and state. Its new PID was 25312. The other agent
remained at PID 47003. The rendered icon was a normal document icon
(iconB2.log and fi2.png). The historical F11H count remained 108 after
32 minutes. This is separate from Quick Look thumbnail generation.

```text
file-icon-ready path=/Users/mobile/Documents/macpad-activation.3sEaTsc4/Workspace.txt output=/Users/mobile/Documents/macpad-activation.3sEaTsc4/file2.png points=32x32 pixels=1024x1024 bytes=194502 representations=32
```

Explicit Repair Desktop checks the shared Metal routes and radius 16 before
retiring the icon jobs. After reload, it requests the system version
document's icon with NSWorkspace and draws it into memory. It requires
visible, nonuniform pixels and the same live guest job PID across the call.
No private document is selected. A failure returns 1 and cannot request
a desktop session rebuild. The two new stages ran in isolation on the
device. The complete repair transaction ran only in the test harness.
Runtime-confirmed via probeIconG2.log.

```text
CI-PROBE blur radius=16 opaque=16384/16384 max-error=1 mean-error=0.078 red-profile=42,131,217
file-icon-check visible=2573 different=2573 total=4096
check-macOS document icon rendered with a live IconServices agent (pid=25312).
```

## Installer and document round trip

Follow [the paired Sublime comparison](macpad-app-recovery-20261215.md)
and [the historical launch notes](macpad-editor-web-20261215.md#which-sublime-text-build-ran).
The prepared user-library copy still had main SHA-256
`3e4c64224623bd8a8d59904a4dd59598e98902e7554aa417323a1a892084ccbf`.
The download with the same version string had a different executable.
The June note mentions `sign_installed.sh`. There is no continuous
artifact history from that run to this copy. The plugin-host spawn
adapter runs only after process startup. The Control Center importer
retains vendor signatures.

On a Mac, create a disposable `nested` folder containing a copy of the
workspace's Ventura TextEdit.app named `Workspace Notes.app`. Leave the
original intact. In the parent directory run the following commands.

```sh
hdiutil create -fs APFS -srcfolder nested -volname "Notes Installer" -format UDZO Editor.dmg
zip -q -0 Wrapped.zip Editor.dmg
```

This DMG had SHA-256 `c755ceaba12b085775f80ff611ba5d741eee79508667e9cf99cefd309b4580e7`.
Wrapped.zip had SHA-256 `cc9d5bb547551a49eb92d8943ff5e9864f0eca49913b3158a0be1f42e6d146d1`.
Rebuilding an image can change its metadata. The executable on both sides
had SHA-256 `e5f4de51484f7c2ff0477521353d37919f6df01c0f4312fd47c49f3140bbd00e`.

In Control Center choose Apps → Install App, preview Wrapped.zip and
confirm the intended copy. The old preview returned
`未找到独立的 Mac 应用，请选择包含 .app 的安装包`. The new device helper's
`--preview` and `--offer-update` handled the ZIP as UID 501. A second
import returned `installed=False` and `alreadyInstalled=True` with the
same receipt. The test used the helper directly. The wrapper changes
neither application selection nor package agreement handling.

Open a disposable plain-text document from the user library, alternating
editors. To reproduce the control requests on an existing test copy,
substitute its actual guest document path. Close each editor after
checking the saved text and before proceeding to the next one.

```sh
probe=/var/jb/usr/macOS/bin/macws_control_probe
library=/Users/mobile/Applications
doc=/Users/mobile/Documents/Workspace.txt
"$probe" open-documents "$library/Sublime Text (4200).app" "$doc"
# Select all, enter the new marker, save, check the document, close and quit.
"$probe" open-documents "$library/Workspace Notes.app" "$doc"
# Check the first marker and repeat with a different marker.
"$probe" open-documents "$library/Sublime Text (4200).app" "$doc"
```

| PID | Actual observation |
| --- | --- |
| 25406 | Windows 763/764 and plugin hosts 25446/25448. Read `session 731`, changed to `session 917`. The first frame after saving was stale. A later frame and the file agreed (subB1.png and savedB2.png). |
| 28994 | TextEdit window 773 read `session 917`. Select All, new input and Command-S changed the file and pixels to `session 826` (notesB1.png and notesB2.png). |
| 29409 | After Host update, windows 783/784 and plugin hosts 29445/29448. The new editor displayed `session 826` (finalSub.png). |

Two fresh Sublime launches returned the document reply after 2.261 s
and 2.265 s. The first observed window metrics were at 4.758 s and
4.463 s. These include control and sampling time. They do not establish
first-pixel latency. Runtime-confirmed via MacWSHostd.log.

```text
1797361196.924 open-documents app=/Users/mobile/Applications/Sublime Text (4200).app pid=25406 nonce=4aba22c171685b2a count=1 result=appkit-accepted
1797361254.778 launch-app reaped id=custom-path pid=25406 result=exit-0
1797362023.624 open-documents app=/Users/mobile/Applications/Workspace Notes.app pid=28994 nonce=e61619f50b8a8006 count=1 result=appkit-accepted
1797362077.108 launch-app reaped id=custom-path pid=28994 result=exit-0
1797362143.317 open-documents app=/Users/mobile/Applications/Sublime Text (4200).app pid=29409 nonce=7b5ead70a93010fb count=1 result=appkit-accepted
1797362170.214 launch-app reaped id=custom-path pid=29409 result=exit-0
```

## Fresh vendor trial

The [Bean 3.7.8 release](https://www.bean-osx.com/Bean.html)
[ZIP](https://www.bean-osx.com/releases/Bean-Install-3-7-8.zip) had
SHA-256 `1283262944ce064d9f966643c84d1f78e9ab18243727a4ddc3e6253b5db35d8c`.
The Mac verification `codesign --verify --deep --strict` passed. The M1
user-library importer preserved the main SHA-256
`7aaf2467c1b84893b523778e885a8119ae691961fb7481cc23de3b0736c983f4`
and arm64 UUID EE882A95-07C2-3522-B36D-9ECCE397289E. The process never
produced a window. Runtime-confirmed via beanRun.log and MacWSHostd.log.

```text
1797360087.490 launch-app id=custom-path pid=18514 executable=/Users/mobile/Applications/Bean.app/Contents/MacOS/Bean
AMFI: '/Users/mobile/Applications/Bean.app/Contents/MacOS/Bean': unsuitable CT policy 0x20 for this platform/device, rejecting signature.
1797360087.545 launch-app early-exit pid=18514 status=9 namespace=9 code=1 flags=0x40 stage=window
```

The test copies and receipts were retired after comparison with the
source trees (300 entries for Bean, 112 for the editor). The original
workspace apps and the existing prepared Sublime copy were left in place.

## Native application activation and web clients

The same-path update test on the Mac changes declared document types
without changing the bundle timestamp. User-library registration now
requests a refresh of that specific URL. A separate opt-in
`macwsworkspacectl verify-open-application /absolute/App.app` runs the
modern NSWorkspace API. It may launch a real app. It checks identity
without substituting another app, requesting recent items or retrying.
It does not claim window readiness. Use only with a closed test target.

On M1 the three cold requests for TextEdit, Safari and prepared Sublime
(caller PIDs 26658, 26664 and 26670) all failed with the same chain.
Runtime-confirmed via newNS1.log. Compare [legacy LaunchServices](macpad-package-service-runtime-20261216.md#independent-application-activation).

```text
application-check caller=26658 uid=501 phase=failed
application-error depth=0 domain=NSCocoaErrorDomain code=256
application-error depth=1 domain=RBSRequestErrorDomain code=5
application-error depth=2 domain=RBSAssertionErrorDomain code=2
```

The hostd document path opened Ventura Safari with an Example.webloc
file. Command-L, `example.com` and Return in window 765 showed the typed
address and then a blank page (urlB.png and pageB.png). Runtime-confirmed
via safariB1.log, wkB1.log and MacWSHostd.log. Selected kernel messages
omit the log prefix and terminal coloring.

```text
System Policy: Safari(26856) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
System Policy: Safari(26856) deny(1) mach-lookup com.apple.WebKit.Networking (xpc)
System Policy: macwsworkspacectl(26749) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
System Policy: macwsworkspacectl(26756) deny(1) mach-lookup com.apple.WebKit.Networking (xpc)
1797361555.959 launch-app reaped id=custom-path pid=26856 result=exit-0
```

On a cool, awake device run `sudo /var/jb/usr/bin/sh misc/macws_session_check.sh --network`
from the checkout. The script isolates the clients as UID 501. The
independent desktop WebKit client checks local interaction and a real
HTTPS document. The controls use no iPadOS web view. Runtime-confirmed
via finalSession4.log after the final workspace tool deployment. The
overall check failed.

```text
session-check probe=verify-user-session result=0
session-check probe=inspect-address-space result=0
web-check pid=31949 source=local phase=process-terminated timeout=0 code=0
session-check probe=verify-web-content result=42
network-check pid=31963 phase=content-matched status=200 bytes=577 timeout=0 code=0
session-check probe=verify-network result=0
web-check pid=31971 source=https phase=process-terminated timeout=0 code=0
session-check probe=verify-web-network result=42
CI-PROBE blur radius=16 opaque=16384/16384 max-error=1 mean-error=0.078 red-profile=42,131,217
session-check probe=verify-image-filter result=0
check-summary=1
```

## Deployment limits

The source archive flow and scoped `shaders`, `catalog` and `apps` updates
were used on the M1. The GUI and deep install scripts were replaced only
after matching their old and new digests. No deep installation, full
package upgrade, destructive recovery, new system policy, or hardware
input trial took place. Final installed SHA-256 digests follow.

```text
c89db7f7b64b7a53c0275a7e355df17912db0104712960e112b85abaeec63fd3  macwsworkspacectl
d18c20132c6bd69f8b553d59240834457a9dae2c2d43fb5e6900fe7cf32b1031  macwshostd
579c0031d691f11543b75bb43535c2f202abcd9448560acdd8a8cc592bb703bd  MacWSHost
43f3f450a28bc72115cb929f5fa8ae5029df3b009af61c40e7fa8562a6054e08  macos_gui.sh
991205a5169b0b6ad95952a41922ae8c2ad2e4668f5a63b2335b8863e4c02ec6  postinst.sh
```
