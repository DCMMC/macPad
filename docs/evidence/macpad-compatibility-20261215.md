# macPad application compatibility, 2026-12-15

Test device iPad13,6, M1, iPadOS 16.3.1 (20D67), Dopamine, Ventura 13.4
(22F66). The four phases have working code and partial device coverage.
**General application compatibility remains open.** See the
[capability matrix](../macpad-compatibility.md) and [import trials](macpad-app-install-20261215.md).
A row without a discrepancy is still untested until its real operations work.

## What worked and what failed

| Capability | Positive observation | Limit or counterexample |
| --- | --- | --- |
| Component discovery | 12 applications, 28 additional components in 0.156 s on one warm pass | All 12 had unknown runtime compatibility. Static scans missed failures exposed by real requests. |
| Opening documents | Three different editors accepted the exact document. Their contents were visible. | A stale TextEdit instance survived a previous workspace stop without its input socket. The revised shutdown has a native replay only. |
| Services | 49 Settings extensions verified against LaunchServices. Appearance rendered. | General failed during exec. Safari displayed its start page but failed navigation twice across separate launches. |
| User library | A previously provisioned editor copy opened as UID 501. | Neither newly tested vendor original produced a usable first window. |
| Input | Direct touch replay restored the prior pointer position after Dock activation. | Physical trackpad, touch and frame intervals remain unmeasured. |
| Power | Forecast and map were visible with low CPU in a subsequent idle sample. | Different views and times. No power comparison or conclusion about every Weather launch. |

### Discovery versus admission

Run the matrix as the ordinary user. It performs no installs or launches.
The bounded scan includes bundle services, plugins, nested helpers, physical
framework versions, login items, Library/LaunchServices and loose MH_EXECUTE
tools beside the main executable. It does not recursively walk all resources.
The limits are 256 visited entries, 32 components and three example issues
per app. Counts refer to files in scope, independent of use at runtime.

| Installed copy | XPC | Extensions | Helpers |
| --- | ---: | ---: | ---: |
| Visual Studio Code | 0 | 0 | 6 |
| System Settings | 1 | 2 | 0 |
| Safari | 4 | 3 | 1 |
| Weather | 0 | 3 | 0 |
| Excel | 0 | 1 | 0 |
| Finder | 0 | 1 | 0 |
| Terminal | 0 | 0 | 2 |
| Sublime Text | 0 | 0 | 4 |
| Steam, TextEdit, Preview, Calculator (each) | 0 | 0 | 0 |

Runtime-confirmed via matrix3. Each row had `preflight=unknown`,
`acceptance=untested` and no component truncation. The earlier pass found
20 components. The additional locations accounted for eight more on this
device. Mac Catalyst deployment targets have their own version scale.

These two original arm64 downloads had no reported missing direct import.
The IINA ZIP installed into the user library. The verified vendor image
was unchanged. Runtime-confirmed via oslog for these exact paths.

```text
AMFI: '/Users/mobile/Applications/IINA.app/Contents/MacOS/IINA': unsuitable CT policy 0x20 for this platform/device, rejecting signature.
AMFI: '/Applications/Sublime Text.app/Contents/MacOS/sublime_text': unsuitable CT policy 0x20 for this platform/device, rejecting signature.
```

| Main executable | SHA-256 |
| --- | --- |
| IINA 1.5.2 | d065ba39eeac7ad8d03c83a5f05554e282f43ed9573cb61de89cb892060267d4 |
| Sublime Text 4215 | 1b3821733210d98eca8f46d97d0919d6b05d5d80324854090a095298835bc66a |
| Provisioned 4200 control | 3e4c64224623bd8a8d59904a4dd59598e98902e7554aa417323a1a892084ccbf |

The positive control cannot establish vendor compatibility. No installer
policy change or elevated retry was made. A signal alone cannot establish
the reason for a different launch failure.

### Web content and service requests

Runtime-confirmed via MacWSHostd.log and an oslog excerpt (webLast).
The first Safari shell produced a window. Both example.com and apple.com
showed blank content with a reload error. A second launch showed Favorites.
Entering example.com in that Safari window reproduced the failure.
The screenshot read “This webpage was reloaded because a problem occurred.”

```text
1797277855.055 launch-app window-ready id=custom-path pid=50080 path=DisplayStream
1797277935.782 launch-app reaped id=custom-path pid=50080 result=exit-0
<Error>  04:17:03 kernel_task[0]: System Policy: Safari(54723) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
<Error>  04:17:03 kernel_task[0]: System Policy: Safari(54723) deny(1) mach-lookup com.apple.WebKit.Networking (xpc)
<Error>  04:17:03 Safari[54723]: 0x122008ec0 - [PID=0] WebProcessProxy::didFinishLaunching: Invalid connection identifier (web process failed to launch)
```

The bounded offline parser matched 131 XPC denial lines, 129 web-process
launch failure lines and 129 termination-or-failure lines in the nine-second
capture. These include retries and exclude duplicate-report summaries.
They do not count independent crashes. Safari was quit after each trial.
The earlier SandboxBroker error was also seen on Favorites. There is no
evidence here that the [older JavaScriptCore experiment](settings-system-apps-safari-20260913.md)
explains this failure.

### Extension discovery, launch and visible output

Runtime-confirmed via checkcatalog.log. The earlier verifier saw 48/48.
Including the containing application's PlugIns directory yielded the following
on the first read-only check without re-registration.

```text
settings-extension-verified identifier=com.apple.systempreferences.GeneralSettings platform=1 path=/System/Applications/System Settings.app/Contents/PlugIns/GeneralSettings.appex
settings-extensions-verified candidates=49 records=49
```

One prior dependency reconciliation after a runtime change took about
48.55 seconds. Keep this separate from a verified launch. The two read-only
checks now overlap for one request only. Both finish before any repair and
the catalog must be read again after a repair or failed observation.

```text
1797277183.172 state busy=YES phase=正在增量更新系统设置依赖… error=
1797277231.726 system-settings runtime result=verified action=dependency-reconcile initial_verify=1 repair=0
1797277991.549 system-settings runningboard-bridge result=verified pid=1218
1797277992.143 system-settings runtime result=verified action=reuse
1797277992.542 system-settings catalog result=verified action=reuse
1797279196.031 system-settings runningboard-bridge result=verified pid=1218
1797279196.633 system-settings runtime result=verified action=reuse
1797279196.633 system-settings catalog result=verified action=reuse
1797279197.064 launch-app id=system-settings pid=54466 executable=/System/Applications/System Settings.app/Contents/MacOS/System Settings
1797279200.870 system-settings content result=settings-extension-ready pid=54482 executable=/System/Library/ExtensionKit/Extensions/AppleIDSettings.appex/Contents/MacOS/AppleIDSettings
```

The check interval after the bridge went from 0.993 to 0.602 seconds in
these two observations. Different input routes and cache state prevent a
controlled comparison. In the second run the Dock finger tap timestamp was
1797279195.993833. At +4.30 s no shell was visible. At +4.88 s hostd logged
readiness. At +5.65 s sidebar icons were visible with a blank detail view.
At +6.98 s the Appearance pane was populated. Sparse captures only bound the
transition. Selecting General failed. Returning to Appearance worked.
Runtime-confirmed via generalLast, oslog excerpts with color removed.

```text
<Error>  04:13:58 kernel_task[0]: Sandbox: hook..execve() killing com.apple.systempreferences.GeneralSettings[pid=54596, uid=501]: (err=2) failed to set executable path
Host session request returned nil with error: Error Domain=NSCocoaErrorDomain Code=4097 "connection to service named com.apple.systempreferences.GeneralSettings.extensionkit.internal"
```

The new service check preserves an existing visible shell on extension
timeout. A Foundation replay of fresh and reused owners verifies one spawn
and zero retirements on successive extension failures. On the device the
final control requests returned in 5.215 and 1.072 s with PID 56240.
The first screenshot after the second reply still showed blank content.
The following sample showed Appearance. Runtime-confirmed via MacWSHostd.log.

```text
1797279696.452 system-settings extension owner=56240 result=process-observed pid=56253 executable=/System/Library/ExtensionKit/Extensions/AppleIDSettings.appex/Contents/MacOS/AppleIDSettings content=unverified
1797279697.637 system-settings extension owner=56240 result=process-observed pid=56269 executable=/System/Library/ExtensionKit/Extensions/HeadphoneSettingsExtension.appex/Contents/MacOS/HeadphoneSettingsExtension content=unverified
```

A local MacBookAir10,1 running macOS 26.6.2 (25G83) showed
`request=0.094 pid=8796 error=0` and `first-layer0=1.092` using NSWorkspace
activation and its first matching layer-zero window over 300 by 200 points.
Two background opens had preceded this observation. It measures neither pane
content nor the same OS, launch path or cold state. Speed parity is unverified.

### Application identity, document delivery and workspace reuse

Control Center has Apps, Controls and System pages in one Scene. The launch
service resolves a canonical executable, tracks its owner and can deliver
a document before a window exists. Private request and reply files must
match the endpoint owner and transaction. The native file-provider replay
changed from `provider-batch=UUID old-offer=0` to
`provider-batch=UUID offer=1 invalid-paths=rejected`. Explicit Open With ranks
file types but preserves other candidates. The picker still needs an actual
Files share and manual choice on iPad.

Runtime-confirmed via MacWSHostd.log. The first two excerpts omit the
temporary bundle prefix. Results are from separate attempts.

```text
pid=40266 nonce=82be1a748487c129 count=1 result=ack-timeout
pid=41465 nonce=58fcb5644aa5f62d count=1 result=appkit-accepted
1797276355.156 launch-document reuse id=vscode pid=42183 endpoint=ready
1797276355.187 open-documents app=/Applications/Visual Studio Code.app pid=42183 nonce=84c4d50578de9639 count=1 result=appkit-accepted
1797276378.120 open-documents app=/System/Applications/TextEdit.app pid=41728 nonce=c7cb4dfcf857c973 count=1 result=appkit-accepted
1797276802.894 workspace-start action=reuse windowserver=45775 input=45759 display=45902 dock=46026
1797277083.647 launch-document reuse pid=41728 executable=/System/Applications/TextEdit.app/Contents/MacOS/TextEdit result=no-appinput-endpoint
1797277155.232 open-documents app=/System/Applications/TextEdit.app pid=47309 nonce=e9ac7128512901a1 count=1 result=appkit-accepted
```

Two same-owner document requests took 0.193/0.735 s for the provisioned
editor, 0.269/0.591 s for VS Code and 0.136/0.145 s for TextEdit. The sample
text appeared. After the workspace restart the old TextEdit test process
had no endpoint. It was closed separately. A new launch then accepted
three deliveries. The new stop transaction covers standalone custom-path
owners as well as the user library. The native child replay reported
`workspace-stop catalog=retired unrelated=preserved timeout=refused`.
The final stop path still needs a future saved workspace trial.

Terminal returned the same PID 46312 in 4.96/0.122 s with a visible prompt.
Three repeat workspace START requests returned in 0.121/0.107/0.113 s.
A full start took about 101 s versus an earlier 94 s with different file
counts. Batching SQLite reads preserves fresh file checks. No cold speedup
is established. One workspace restart occurred. The iPad was never rebooted.

### Input and frame delivery

With magnification enabled and tiles at 64/128, a global hover at (2006,310)
and a Terminal click at (1264,1582) targeted Dock PID 46026 at 2388 by 1668.
After 0.7 s the legacy click had left an enlarged icon and label. Two direct
finger replays returned the original position and left neither. The broker
only restores an actual previous position when the two system hit tests
establish separate owners. No new per-frame work or frame cap was added.

A Dock sample placed 71 samples at image E77C04CB-564E-33CC-BFCD-06903E789579
+79196 on a worker. RE-confirmed via the matching libmachook at +0x13558,
`bl 0xb3eb4 ; symbol stub for: _xpc_connection_send_message_with_reply_sync`.
This does not establish a synchronous main-thread wait. No animation FPS
or physical-input acceptance is claimed.

RE-confirmed via Chrome 158.0.8127.109 arm64 framework UUID
4C4C4496-5555-3144-A1C3-394AAE0D5F9B, baseMethods +0xe433670,
`-scrollWheel:` implementation +0x6a74d40. A local 100-event replay covers
renderer and gesture ownership. Hardware scroll and momentum still need
confirmation on a Chromium app and native controls.

### Audio, resource use and final device state

Runtime-confirmed via weather.spin on PID 33930 at 99.8% CPU.
`Total CPU Time:   0.682s (2.1G cycles, 7.3G instructions, 0.29c/i)`.
One Swift task accumulated `cpu time 0.681s`. 21 of 35 samples were in
the prior arm64e libmachook B5973801-E9FC-3B51-9213-B882E6256B26 at
MacWSAudioUnitSetProperty +0x610b8…0x61254 (image offsets).
RE-confirmed at +0x610c8, `bl 0xb3ae4 ; symbol stub for: _pthread_once`,
and +0x61258, `braaz x6`. Self-resolution is a theory. A target pointer
capture during recurrence would test it. Four audio forwarding functions
now reject self references and check their bound imports. Native M1
AudioToolbox returned `audio set=0 get=0 wanted=512 got=512 dispose=0`.

A populated forecast on PID 38950 sampled 8.0%, 6.4% and 0.8% at 49, 69
and 204 seconds. The Host update closed Weather. It was reopened as PID
56521. Initially the sidebar populated but the body contained dashes.
Selecting a listed city produced a forecast and map. With Terminal back
in front the final samples were Weather 0.8%, WindowServer 1.5% and
`thermal-state=nominal raw=0 low-power=no battery-temp-centic=3039`.
This is not a matched thermal comparison. Maps, iconservicesagent and
chrome_crashpad_handler incident files during this session remain outside
the verified scope.

A short arithmetic loop yielded the same checksum 0x2bebb9d998aa541d at
346.725/351.614/350.385 Miter/s on the Air and 355.123/355.086/355.187
on the iPad. Separate binaries and a single loop do not establish CPU
parity. The native Metal probe verified readback on the Air. The iPad
attempt exited with status 9. No GPU score or Geekbench comparison.

### Deployed artifacts

The targeted pipeline compared synchronized source and installed outputs.
The existing device workspace scripts were preserved. The newest Host and
daemon replaced the intermediate builds without restarting WindowServer or
Dock. Checksums are SHA-256 of the installed files.

```text
f8ea75aa1a81fedb63609aee724258d504b3e5647e99028f44af4fc29dd44749  MacWSHost
b1796dd81550b86f84ecd20b7f256cd64144f29a0a1937ed7af570a967541145  macwshostd
f11bbdb9fb0f1a3258392a67d3526dd83fcf1fe4e952e959b5dffc099d36fbde  macwsinputd
dfec15f22cf2505862b7220491280e69399ded110a7f3713cf93c1eda8ca7b55  macwsworkspacectl
c7b9670e3c4893f721d8bf0d7b913c6fb5301f84e2941e9e8a9bfc9b559ccd6d  macws_control_probe
e1b23c61a18cdf4d750dbb07f81139c0b1eaa0957dec13598c65c522759c9bd7  macws_boot_trust.py
57368257ec9a9d5c1ed34e79ae1dfe000084835757e6be38e887c97cce4a26a2  libmachook.dylib
559a0af8311938551eb480f95dba7f5f2f79064d3b6d1a7f42344efa2eebf7da  libmachook_arm64.dylib
```

Full local discovery ran 833 tests in the guide and 829 in macPad. Two
fixtures were absent in each suite, a private Office sample and a WeChat
runtime image. The other tests passed, including the Debian archive tests.
Both protocol binaries, switch audits, background power and scroll boundary
checks passed. No device screenshots or raw user logs are published.
