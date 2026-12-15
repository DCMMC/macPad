# Application copy selection, launch and recovery on 2026-12-15

On iPad13,6 running iPadOS 16.3.1 (20D67) with a Ventura 13.4 (22F66)
workspace, a copy of the existing Sublime Text 4200 from `/Applications`
opened five times from the user library. The vendor download of 4200
still failed before its first window. The importer preserves both inputs.
There is no general admission fix in this change.

## Two applications reporting the same build

Both Info.plists identify `com.sublimetext.4`. The other workspace
`Sublime Text.app` reports 4215 and was excluded. These are SHA-256 digests
of the **entire universal main executable** and the identifiers from
`codesign -d`, which can differ from the bundle identifier.

| 4200 source | SHA-256 | Signing identifier |
| --- | --- | --- |
| Original vendor ZIP | `6242c84b9f09357b60483332dda4252970a79b2974ea17c5987b3532b19a757e` | `com.sublimetext.4` |
| Existing `/Applications/Sublime Text (4200).app` | `3e4c64224623bd8a8d59904a4dd59598e98902e7554aa417323a1a892084ccbf` | `sublime_text` |

The vendor app passed `codesign --verify --deep --strict` on the Mac. Its
main executable digest was unchanged after import. RE-confirmed via
`sublime_text` arm64 slice +0x13e8 in both files. `lipo -detailed_info` and
`otool -arch arm64 -l` locate the section relative to the slice. The
`dwarfdump --uuid` and section digest results match.

```text
UUID: 4C4C44C0-5555-3144-A108-4370E23442E0 (arm64)
arm64 __text 4867412 1fd96a24483059349398c4182932b0954d7ef35216473b91d07c1e58dd470579
```

This comparison covers the instruction section. Other sections, helpers,
resources and the preparation history of the existing copy remain separate
variables. See the [earlier import tests](macpad-app-install-20261215.md).
VS Code also has an exact configured workspace route in `ShortcutForGuestExecutable`
and `LaunchVSCode` in `macwshostd/main.m`. Its success gives no admission
guarantee for other downloads. The catalog uses matching bundle IDs for
discovery only. The user selects the path explicitly.

## Early exit and launch timing

Runtime-confirmed via MacWSHostd.log and the corresponding filtered
kernel log. The first two child launches below were the vendor
build. PID 28577 was a separate Workspace Probe fixture.

```text
1797320697.624 launch-app id=custom-path pid=25368 executable=/Users/mobile/Applications/Sublime Text.app/Contents/MacOS/sublime_text
AMFI: '/Users/mobile/Applications/Sublime Text.app/Contents/MacOS/sublime_text': unsuitable CT policy 0x20 for this platform/device, rejecting signature.
1797320697.714 launch-app early-exit pid=25368 status=9 namespace=9 code=1 flags=0x40 stage=window
1797321932.983 launch-app early-exit pid=28569 status=9 namespace=9 code=1 flags=0x40 stage=window
1797321933.242 launch-app early-exit pid=28577 status=9 namespace=9 code=8 flags=0 stage=window
```

Only the kernel message identifies this specific CT decision. The two
exit codes represent EXEC/BAD_MACHO and EXEC/SECURITY_POLICY respectively.
See Apple's [XNU reason definitions](https://github.com/apple-oss-distributions/xnu/blob/xnu-8792.81.2/bsd/sys/reason.h)
and [basic reason record](https://github.com/apple-oss-distributions/xnu/blob/xnu-8792.81.2/bsd/sys/proc_info.h).
The launcher reads the basic record for its exact child before reaping it.
It uses the wait status alone if the reason is unavailable.

Runtime-confirmed via MacWSHostd.log and the window metrics reader, before
the timing change. The existing 4200 copy started with two plugin hosts.
The first reopen started at generation zero and timed out. A separate
request also missed its deadline. A visible window appeared later.

```text
1797320708.852 application-reopen pid=25404 sent=YES errno=0
1797320738.476 application-reopen pid=25404 result=no-visible-window previous-generation=0 current-generation=2 exit-status=-1
1797320752.571 application-reopen pid=25404 result=no-visible-window previous-generation=2 current-generation=2 exit-status=-1
4 [(269, ['visible', 'has_shadow', 'resizable', 'focused'])]
```

Another pre-change launch succeeded in 6.17 seconds. PID 26362 overlapped
a hostd redeploy and was excluded. THEORY: a socket-only reopen can reach
the app too early. The logs establish the order of publication, but do
not identify which callback the app handled internally.

For new user-library launches, a visible window or workspace panel takes
priority. Otherwise the launcher waits for the first valid AppKit metrics
generation and the input endpoint before sending one reopen. A document
can itself create the first window, so document delivery remains separate.

Runtime-confirmed via MacWSHostd.log and macws_control_probe after the change.

```text
1797321005.405 launch-app id=custom-path pid=26721 executable=/Users/mobile/Applications/Sublime Text (4200).app/Contents/MacOS/sublime_text
1797321007.864 launch-app lifecycle-ready pid=26721 route=appkit-ready-reopen
1797321010.583 application-reopen pid=26721 result=window-ready previous-generation=1 current-generation=2 exit-status=-1
1797321011.373 user-catalog pid=26721 result=0
ok=yes launched-pid=26721 message=sublime_text 已在运行，正在打开现有窗口
```

Each trial started a fresh process in the same running workspace. Endpoint
and generation times are first external observations, subject to sampling.
The last column measures hostd launch to window-ready. All five windows
were visible and focused and each catalog result was zero. The last trial
used a fresh import and receipt.

| PID | Window | AppInput observed (s) | First empty generation observed (s) | Window ready (s) |
| --- | --- | ---: | ---: | ---: |
| 26721 | 284 | 0.320 | 2.508 | 5.178 |
| 26883 | 289 | 0.324 | 2.675 | 5.459 |
| 26956 | 294 | 0.326 | 2.172 | 4.744 |
| 27058 | 299 | 0.320 | 2.434 | 4.912 |
| 28241 | 309 | 0.322 | 3.094 | 7.058 |

Host captures `gate1.jpg`, `typed4.jpg` and `undo4.jpg` showed the editor,
the text `macpadcheck` delivered to the exact PID/window and the blank
untitled buffer following Command-Z. Plugin hosts 26737 and 26739 ran as
UID 501. A second open returned the existing PID. Captures stayed private.

Amadine 1.8.4 reached its welcome screen in `ama.jpg` without an extra
reopen. MacWSHostd.log recorded the panel route.

```text
1797321308.613 launch-app workspace-panel id=custom-path pid=27455
```

No terms were accepted. Editing in Amadine, physical taps through the
picker, a cold workspace boot and other hardware remain unverified.

## Import and rollback

The device installer returned `"installed": false, "alreadyInstalled": true`
on the second import of Workspace Probe 1.0. After updating it to 2.0 the
restore preview returned `"version": "1.0", "vacant": false, "previous": "2.0"`.
Confirmation restored 1.0 with its original receipt and backed up 2.0.
The running Sublime trial refused replacement with
`请先退出应用及其辅助程序，再试一次`. Its active receipt stayed unchanged.
Tests cover changed resources, stale confirmations and failed publication.
Whole-tree checks run during maintenance and duplicate detection. Ordinary
launches do not hash the entire bundle.

## Deployment and test limits

The apps component and then hostd were installed without restarting the
iPad or the workspace. WindowServer 45775 and Dock 46026 persisted.
The final status read `protocol=12 rootfs=yes windowserver=yes busy=no startup-retry=no startup-log-bytes=0 phase=就绪 error=`.
The sampled thermal state remained nominal. The final sample was 28.39 °C.
No new .ips reports appeared in the checked mobile CrashReporter directory.
The test imports, backups of those imports and temporary archives were
removed. The pre-deployment component backup was retained.

| Installed artifact | Verified SHA-256 |
| --- | --- |
| MacWSHost | `73128bdfc3cb5dd49b7e11510670fea85ef7ed3f3c996019f00d8f6747fdba9a` |
| macwshostd | `46efc5876f71f850f0701abaaf46aac5cfb6c89fb87d54c15666d27f32a0bae5` |
| macws_control_probe | `a93f78a133cc9ecd8daf2fe2aa982bee85a95b8e6be042c0f11d503a9e9d118a` |
| macws_install_app.py | `cda99bc994eb1d35085ad80d52ccfe065bff8347a05b2f5924e2886bd74dde4a` |
| macws_apps/maintenance.py | `763cb413f2d0d0264c5faedc4833d14c62da1261c5807407e79f394053f0d981` |

Local suites ran 873 tests in MacWSBootingGuide and 869 in macPad with
zero failures. Each skipped two tests requiring private WeChat and Office
fixtures. The [installation guide](../app-installation.md) gives the
Control Center steps and the boundaries of local recovery.
