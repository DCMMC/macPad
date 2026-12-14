# macPad application import and lifecycle, 2026-12-15

## Scope and design

The target was an iPad13,6 on iPadOS 16.3.1 (20D67), Dopamine rootless,
Ventura 13.4 (22F66), Python 3.9.9, with about 13 GiB free initially.
The workspace was stopped at entry. The test used an isolated build tree,
a backup of the five previous executables and a separate user application
library. See the [installation guide](../app-installation.md) for the UI,
format limits and build steps.

[WSM](https://github.com/mxhm11cr/WSM) and [iDroid](https://github.com/tiann/iDroid)
suggested a discoverable application library and file handoff.
[Installomator](https://github.com/Installomator/Installomator) is a useful
reference for separating distribution formats and publisher validation.
This importer checks executable code pages only. It makes no publisher
or notarization claim. Its optional DMG decoder is a separate
[7-Zip 26.06](https://github.com/ip7z/7zip/releases/tag/26.06) program.
[macos-on-ios-public](https://github.com/zorrobyte/macos-on-ios-public)
illustrates application-level API differences and visible-output smoke tests.
[The OnePlus Pad port](https://github.com/yzddmr6/onepluspad-2pro-macos) runs
its own XNU kernel. macPad keeps the iPadOS kernel, so a successful extraction
cannot supply the macOS execution policy, services or driver environment.

The Host owns confirmation, file coordination and a searchable catalog. The
installer never launches its results. Both catalog discovery and hostd check
bounded property lists through the same manifest reader. The actual command
runs with the mobile identity for the new library. Steam IPC remains on its
own route before the serialized GUI operations. The optional panel flag uses
an existing flags field and preserves the control protocol version.

## Regression witnesses

Runtime-confirmed via the pre-change Foundation resolver replay with a numeric
CFBundleExecutable. The rewritten resolver rejects malformed types, non-leaf
names, nonregular manifests, out-of-root paths and redirected user bundles.

```text
old-resolver exception=NSInvalidArgumentException reason=-[__NSCFNumber length]: unrecognized selector sent to instance 0xa453ec32fbeb6e25
```

Runtime-confirmed via MacWSHostd.log and the system document picker process.
The Installed Apps sheet showed the new library next to existing app paths.
An iOS Foundation test executable ran the same RunInstaller function under
NSFileCoordinator on local files. It imported a ZIP, APFS DMG and .app and
rejected a repeated import. A separate CLI run exercised the flat PKG path.
No manual tap sequence through a third-party Files provider was performed.

```text
1797272528.231 url-control action=install-app
27030 /System/Library/PrivateFrameworks/DocumentManagerUICore.framework/PlugIns/com.apple.DocumentManager.Service.appex/com.apple.DocumentManager.Service
{"error":"已有同名应用，已保留原版本。请先在 Finder 中移走原应用"}
```

### Package acceptance and system admission

Runtime-confirmed via installer JSON, SHA-256 and kernel oslog. The vendor
Hex Fiend 2.18.1 binary (UUID B779CB74-C88C-3F21-A4AD-5AC333AB356D) was
repackaged locally for the archive tests. The executable digest remained
`345df9c80a79161be8de7d9146017d4f1a4183afbc4d7a406689a0579646d64b`.
A local AppKit fixture also reached an execution-policy rejection.

```text
{"name": "Hex Fiend.app", "identifier": "com.ridiculousfish.HexFiend", "minimum": "11.0.0", "architecture": "arm64", "version": "2.18.1", "path": "/Users/mobile/Applications/Hex Fiend.app", "installed": true}
Sandbox: hook..execve() killing com.ridiculousfish.HexFiend[pid=19040, uid=501]: (err=1) failed to apply exec policy
Sandbox: hook..execve() killing org.macwsguide.TestPadNotes[pid=19136, uid=501]: (err=1) failed to apply exec policy
```

Sublime Text Build 4200 supplied a same-version contrast. The original
Mac vendor copy passed local codesign verification. Its executable remained
`6242c84b9f09357b60483332dda4252970a79b2974ea17c5987b3532b19a757e`
after installation. The previously provisioned iPad copy retained a different
hash, `3e4c64224623bd8a8d59904a4dd59598e98902e7554aa417323a1a892084ccbf`.
Only the latter reached the editor. These builds must not be conflated.

```text
AMFI: '/Users/mobile/Applications/Sublime Text.app/Contents/MacOS/sublime_text': unsuitable CT policy 0x20 for this platform/device, rejecting signature.
ok=no launched-pid=0 message=sublime_text 创建窗口前被系统终止（信号 9）。安装文件已保留。请检查设备执行策略和内存记录。
```

### AppKit window ownership

Runtime-confirmed via MacWSHostd.log and Host screenshots. The provisioned
Amadine 1.8.4 copy installed from ZIP preserved the executable digest
`80a58e9e1a1fcef2d3234eafdc59f9091c7a39d685b0901abddd58ebc228dc29`.
Before the change its welcome panel was visible in the full workspace but
the control transaction reported no window. The sidecar flags went from
0x0c00 to 0x2c00 in the panel trial. Ordinary visible windows take priority.
A second launch reused the same PID. The welcome screen was observed without
accepting the vendor's terms or testing editing.

```text
1797271786.467 application-reopen pid=21840 result=no-visible-window previous-generation=0 current-generation=2 exit-status=-1
1797273062.056 application-reopen pid=29706 result=window-ready previous-generation=0 current-generation=1 exit-status=-1
1797273062.056 launch-app workspace-panel id=custom-path pid=29706
1797273062.192 launch-app reuse id=custom-path pid=29706 executable=/Users/mobile/Applications/macPad Import Trial.app/Contents/MacOS/Amadine identity=proc_pidpath
```

### Loader, plugins and workspace stop

RE-confirmed via the provisioned arm64 sublime_text+0x26d3b8, UUID
4C4C44C0-5555-3144-A108-4370E23442E0. The relocated app showed plugin
exit alerts. The adapter checks the main executable identity, call site and
top-level bundle path. The image-index theory was rejected in the temporary
trace. The trace was removed before deployment.

```text
000000010026d3b8 bl 0x1004a6320 ; symbol stub for: _fork
000000010026d3b8 9408e3da 3100041f 54000160 aa0003f5
sublime-test main=0 kind=2 path=/Users/mobile/Applications/Sublime Trial.app/Contents/MacOS/sublime_text
```

Runtime-confirmed via CustomApp.host.log and sublime_text-2026-12-15-021533.ips.
An intermediate fast deployment exposed a missing thin dependency on this older
installation. Both signed macOS slices from the installed framework were
checked before the next deployment. The fast path now preflights both
dependencies before replacing libmachook.

```text
dyld[23337]: Library not loaded: @rpath/CydiaSubstrate.framework/CydiaSubstrate.arm64
```

Runtime-confirmed via ps after the previous stop reported WindowServer down.
The main process, crash reporter and both plugin hosts remained. Terminating
only the verified trial owner cleared all four in the control experiment.

```text
29727 29249 S    mobile           /Users/mobile/Applications/Sublime Trial.app/Contents/MacOS/sublime_text
29745     1 S    mobile           /Users/mobile/Applications/Sublime Trial.app/Contents/MacOS/crash_handler
29756 29727 S    mobile           /Users/mobile/Applications/Sublime Trial.app/Contents/MacOS/plugin_host-3.3
29765 29727 S    mobile           /Users/mobile/Applications/Sublime Trial.app/Contents/MacOS/plugin_host-3.8
```

Runtime-confirmed via macws_control_probe, CustomApp.host.log and MacWSHostd.log.
The final cold start showed the editor, caret and status line in the Host.
Stopping the workspace now retires tracked user applications by PID and exact
path before tearing down the desktop. A subsequent process check found no trial
owner, plugin, crash reporter or WindowServer. The earlier cold cycle also
displayed Terminal with an interactive shell prompt.

```text
ok=yes launched-pid=28395 message=已启动 terminal，AppKit 窗口已进入 DisplayStream 列表
ok=yes launched-pid=32012 message=sublime_text 窗口已就绪
[MacWSSublimeProcess] plugin spawn executable=/Users/mobile/Applications/Sublime Trial.app/Contents/MacOS/plugin_host-3.3 cwd= child=32028
[MacWSSublimeProcess] plugin spawn executable=/Users/mobile/Applications/Sublime Trial.app/Contents/MacOS/plugin_host-3.8 cwd= child=32030
steam-sem-timed-wait protocol=23 generation=17220139057060821638 immediate-error=0 immediate-ms=0.240 timeout-error=35 timeout-ms=10.316 valid=yes
1797273414.021 workspace-stop user-app pid=32012 signal=TERM errno=0
1797273414.033 launch-app reaped id=custom-path pid=32012 result=signal-15
protocol=12 rootfs=yes windowserver=no busy=no startup-retry=no startup-log-bytes=0 phase=就绪 error=
thermal-state=nominal raw=0 low-power=no battery-temp-centic=3389 virtual-temp-centic=3389 effective-temp-centic=3389 uptime=72273.866
```

## Reproduction and limits

The final local unittest runs discovered 754 cases in macPad and 758 in
MacWSBootingGuide with 14 skips in each. Both runtime-switch audits, the
C protocol validator, shell syntax and whitespace checks passed. The macOS
fixture tests use real archives, including HFS+ and APFS with 7zz on PATH,
and check the restored app with codesign. The deployment checked the installed
Host and daemon against the build, the source hashes against the local tree,
and both hook files against their chroot copies.

| Final iPad artifact | SHA-256 |
| --- | --- |
| MacWSHost | `6f3b3c783434ff1703f12c65f8781e1f481527208db9baa6e4f322f93e530975` |
| macwshostd | `15cfcae8021867ccf57acb4f02a12960f54e6d6add0aa8dfc9b09fdc4acdf39a` |
| macws_control_probe | `c46628ee270b84958f9e71615cd741b6491bc2885858a377c4d2a32ba8d4ec38` |
| macpad-7zz | `32db74af85225f51a9fe5280b106da05a7fbccb9ecbabfc497fd47bbfe4cf84b` |
| libmachook arm64e | `9af099fe626c39d4f0ad7cd94a5a5f4630da9ecd46cf6b82a62ce038066a3970` |
| libmachook arm64 | `3505a88a2986b8b41f31274e794eb49b3233df4f029c517be961321277febfbc` |

Test bundles, archives, workers and the isolated device build tree were removed.
The previous executables remain in a private rollback directory. No M2,
long-duration game, audio, physical keyboard, third-party file provider or
general-purpose application compatibility acceptance is inferred from this run.
