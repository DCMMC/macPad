# Native application sessions and package trials, 2026-12-15

Device iPad13,6, M1, iPadOS 16.3.1 (20D67), Ventura 13.4 (22F66).
The desktop remained up throughout the tests. WindowServer PID 45775 and
Dock PID 46026 did not change. Host and hostd were updated. New processes
loaded the two updated libmachook slices. Older processes may still use
the prior libraries. No virtual machine or graphics transport change.

See the [seven stages](../macpad-compatibility.md), [user instructions](../app-installation.md)
and [earlier device run](macpad-compatibility-20261215.md). The device runs
below used the installed control probe and installer. They do not establish
touch acceptance of the Files picker or Control Center maintenance sheets.

## 1. Imported bytes and execution

An original Hex Fiend 2.18.1 and a new app with one embedded XPC service
were imported without changing their main binaries. The Mac and guest
hashes matched. Runtime-confirmed via hex.log and xpc1.log.

```text
Sandbox: hook..execve() killing com.ridiculousfish.HexFiend[pid=2572, uid=501]: (err=1) failed to apply exec policy
Sandbox: hook..execve() killing Workspace Probe[pid=2650, uid=501]: (err=1) failed to apply exec policy
```

| Image | SHA-256 |
| --- | --- |
| Hex Fiend | 345df9c80a79161be8de7d9146017d4f1a4183afbc4d7a406689a0579646d64b |
| Workspace Probe | c138885b8feb210712726a37703ff04c7ab882f1f9dbf684af2b5b238ea2ec58 |
| ProbeEcho service | 3b9a3df38e6207d0051566c1f43b4b2f22cc1ad058eb3232da3f370a79147c0d |

## 2. User environment and process lifetime

Runtime-confirmed via pref-baseline and pref-session. The same UID 501,
HOME, login, temporary directory and guest defaults command were used.
Only the latter enabled the existing MACWS_SYNTHETIC_MOBILE_USER marker.
The following lines are the respective reads.

```text
The domain/default pair of (com.macwsguide.bootstrap.mobile, PersistentPreferencesReady) does not exist
1
```

The default text handler was resolved by UID 501 and launched under its
existing system profile. TextEdit showed session.txt with the expected
text. A separate explicitly selected, previously provisioned Sublime Text
4200 copy in the user library showed the same text and had two UID 501
plugin hosts. The final editor run took 2.439 and 0.459 seconds for two
control replies. These measure request completion. No first-pixel latency
or performance comparison can be inferred. Runtime-confirmed via
MacWSHostd.log and the Host captures txt.jpg and subfinal.jpg.

```text
1797312158.468 open-documents app=/System/Applications/TextEdit.app pid=7702 nonce=f9f8ca18cc9da4c7 count=1 result=appkit-accepted
1797313487.194 launch-document process-ready id=custom-path pid=12537 executable=/Users/mobile/Applications/Sublime Text (4200).app/Contents/MacOS/sublime_text endpoint=ready
1797313487.961 user-catalog pid=12537 result=0
1797313489.186 open-documents app=/Users/mobile/Applications/Sublime Text (4200).app pid=12537 nonce=ed3448948ee98033 count=1 result=appkit-accepted
1797313489.792 open-documents app=/Users/mobile/Applications/Sublime Text (4200).app pid=12537 nonce=27b6dec290c12192 count=1 result=appkit-accepted
```

Real child-process tests cover retirement, stale identities and preserving
other owners. No workspace stop or reboot was used in this pass.

## 3. LaunchServices, XPC and extension records

Two initial trials of LSRegisterURL followed by a same-process lookup still
failed after two seconds. Both the probe and editor were subsequently
visible to a new reader. With a fresh probe identity, separate commands
produced these records. The explicit registration experiment exercised
the catalog only. Hostd normally waits for the exact running instance
before scheduling catalog work. Runtime-confirmed via fresh catalog trial,
MacWSHostd.log and coldWorkspace Probe.log.

```text
user-application: exact URL not registered
user-application-submitted uid=501 extensions=0 path=/Users/mobile/Applications/Workspace Probe.app
user-application-verified uid=501 extensions=0 path=/Users/mobile/Applications/Workspace Probe.app
Sandbox: hook..execve() killing Workspace Probe[pid=11013, uid=501]: (err=1) failed to apply exec policy
user-application-submitted uid=501 extensions=0 path=/Users/mobile/Applications/Sublime Text (4200).app
user-application-verified uid=501 extensions=0 path=/Users/mobile/Applications/Sublime Text (4200).app
```

On the Mac, one suite invocation returned `workspace-probe open-error=256`.
Cause undetermined. The standalone run and both final suites passed. The
probe requires matching challenge responses, identity and teardown.

```text
{"generation": 1, "phase": "reply", "sequence": 1, "worker": 61495, "uid": 501, "client": 61493, "code": 0}
{"generation": 1, "phase": "reply", "sequence": 2, "worker": 61495, "uid": 501, "client": 61493, "code": 0}
{"generation": 1, "teardown": "observed"}
{"generation": 2, "phase": "reply", "sequence": 1, "worker": 61510, "uid": 501, "client": 61506, "code": 0}
{"generation": 2, "phase": "reply", "sequence": 2, "worker": 61510, "uid": 501, "client": 61506, "code": 0}
{"generation": 2, "teardown": "observed"}
```

System Settings showed Appearance with populated controls and sidebar
icons. Its first post-deployment dependency reconciliation took 43.259 s.
On the second launch both checks reused existing state. Process creation
to window-ready still took 3.889 s. Other panels, third-party extension
invocation and interactive response times remain open. Runtime-confirmed
via verify-settings, MacWSHostd.log and settings.jpg.

```text
settings-extensions-verified candidates=49 records=49
1797312372.223 state busy=YES phase=正在增量更新系统设置依赖… error=
1797312415.482 system-settings runtime result=verified action=dependency-reconcile initial_verify=1 repair=0
1797312482.709 system-settings runtime result=verified action=reuse
1797312482.709 system-settings catalog result=verified action=reuse
1797312483.118 launch-app id=system-settings pid=9606 executable=/System/Applications/System Settings.app/Contents/MacOS/System Settings
1797312487.007 launch-app window-ready id=system-settings pid=9606 path=DisplayStream
```

In the macOS Safari window the address-bar input replay for example.com
left a blank page. Runtime-confirmed via saf-dose.log and safnav.jpg.

```text
System Policy: Safari(9855) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
System Policy: Safari(9855) deny(1) mach-lookup com.apple.WebKit.Networking (xpc)
```

## 4. Files, components and devices

The installed-app inspector checked four Sublime helpers with 69 imports,
and nine iTerm components with 52 imports. Component scans have a shared
path lookup budget. They cannot establish run-time loadability. A native
helper fixture exercised a missing and restored loader-relative library.

The same PDF was tested under a system path and as a user-owned copy.
Both thumbnail requests returned `GSLibraryErrorDomain Code=7` (file-thumbnail
and ql-mobile). Native preview tests cover first-page rotation and crop,
image decode, text bounds, file replacement and rejected links. The
independent iPadOS preview UI remains to be tested by hand.

Geekbench 6.7.1 listed Metal and Apple M1. Its CLI reported
`Geekbench 6 requires an active internet connection and automatically uploads`
and `benchmark results to the Geekbench Browser.` No benchmark was submitted.
CPU, GPU, energy and frame pacing parity with the M1 Air remain unmeasured.

## 5. Maintenance

The ordinary iPad helper imported the probe through ZIP, HFS+ DMG, APFS
DMG and an app-only flat PKG. The main executable matched the hash above
for each format. Separate receipts tracked a 1.0 to 2.0 manifest update.
Identical re-import and a restore over the occupied path were rejected.
After moving 2.0 to backups, restoring 1.0 returned the original receipt.
The live editor removal trial returned `请先退出应用及其辅助程序，再试一次`
and preserved the copy. The editor and helpers exited before cleanup.

## 6. Shared policy and integration

Both service callers passed the same native endpoint tests before and
after extraction, including unknown names, long names, concurrent lookups,
and the intentionally different transport-specific names. Generic app launch
uses the resolved path. Dedicated system, game and other special profiles
remain. No Metal presentation or frame-rate policy changed.

On the final deployment, a fullscreen hover and one direct-touch tap at
(1264,1582) on the 2388×1668 desktop activated Terminal. Runtime-confirmed
via MacWSHostd.log and dock2.jpg. One Terminal was present with a shell
prompt. No lingering magnification was visible in the subsequent frames.
This is a protocol replay. Physical touch, pointer and animation timing
still require measurement.

```text
1797313711.575 launch-app id=terminal pid=13022 executable=/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal
1797313714.749 launch-app window-ready id=terminal pid=13022 path=DisplayStream
```

## 7. Unadapted applications and regression

Two existing local vendor copies passed Mac codesign verification with
deep and strict checks, were archived individually and imported without
per-app changes on the same build. Both main hashes matched on the iPad.
No direct imports were reported missing. Both launches failed before a
window. The later catalog follow-up concerns already running owners.
The two originals were not rerun after that follow-up.

| Vendor version | Main executable SHA-256 | Outcome |
| --- | --- | --- |
| iTerm2 3.7.9 | 8d7926c217330d89bbf33828eb6b66dd06e80fd49e68555b897684241407099a | Refused |
| Moonlight 6.1.0 | 95a3a1d0fe56f3e1fccea5f7fb9a2ab951ef3da970f3e1b486fbf42dae347a91 | Refused |

Runtime-confirmed via coldiTerm.log and coldMoonlight.log.

```text
AMFI: '/Users/mobile/Applications/iTerm.app/Contents/MacOS/iTerm2': unsuitable CT policy 0x20 for this platform/device, rejecting signature.
AMFI: '/Users/mobile/Applications/Moonlight.app/Contents/MacOS/Moonlight': unsuitable CT policy 0x20 for this platform/device, rejecting signature.
```

Final local suites ran 860 tests in the guide and 856 in macPad. Each
skipped the private WeChat and Office fixtures. Both passed the runtime
switch audit, 18 background-power checks, scroll boundary check, protocol
validators and shell syntax checks.

Installed copies were compared byte for byte with their build products
or packaged peers. The final SHA-256 values follow.

| Component | SHA-256 |
| --- | --- |
| MacWSHost | 5150ae9bd47c9180faebb5ef68fa01fd9ccca1b43224ae4cc78848cd8a76c366 |
| macwshostd | 25d54fcd14b9660df39b62bb69a0835b81654324650334e8dc3f7e0cdc7285f9 |
| macwsworkspacectl | e62afa41a3ec3beff519dd4616cf6199772d429ca9ef918d3c0db2871914c0d7 |
| libmachook arm64e | dc1f2411ff295ac727ae624453d623939d5529bf61c6d0d042cc464beb11a812 |
| libmachook arm64 | cb4e85e48567b869ae6727ef082259db7401411e987640dfa4f9e44293e683dc |
| macws_control_probe | d642be265dadf614f0794b48f38da604d0e840a9c61bb2f0bc3e3dbf4d42fa46 |
| maintenance.py | fb60a484e3296f10b458d95fb5d05747bae9ce9d946173d0bc59a58bd5bf7da0 |

Test applications were closed. Trial bundles, archives, test receipts,
temporary documents, screenshots and observers were removed. The device
retained 4.8 MiB of rollback files and about 13 GiB free. No newer IPS
files appeared under the inspected mobile CrashReporter directory.
Temperature samples remained nominal, ending at 28.59 °C. This short
functional trial does not establish long-run stability.
