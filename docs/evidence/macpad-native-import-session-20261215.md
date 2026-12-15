# Native imports, document delivery and macOS web content on M1

Tests on iPad13,6, iPadOS 16.3.1 (20D67), Ventura 13.4 on December 15–16, 2026.
The workspace kept running. Host and hostd were reloaded during deployment.
No iPad reboot, VM or iPadOS web view was involved. The tests exercised the
device installer, control protocol, Host input and rendered output. Physical
taps through the new pickers, agreement sheet and self-check are pending.

| Workload | Last verified result on M1 |
| --- | --- |
| Prepared Sublime Text 4200 | Document, two plugin hosts, edit, save, visible text, clean exit |
| Original Sublime Text 4200 and VLC 3.0.24 | Previously refused at execution, no new admission result |
| Repackaged TextEdit 1.18 + test font | Import, registration, edit, save, quit, reopen, visible saved text |
| Repackaged Calculator 10.16 + test font | Import and font registration passed, no capturable window |
| Apple SF Symbols 6 | Real DMG and inner PKG preview only, agreement pending |
| Native macOS URL loading | HTTPS 200 and expected text |
| Native macOS WebKit | Both local and online checks failed before navigation progressed |
| Native macOS Safari | Window visible, no verified URL or rendered site |

## Repeat the checks without a browser dependency

With a cool, awake workspace, use **System → Compatibility Check…** in
Control Center. Local Only runs the user and local WebKit checks. Include
Network Check also runs two separate loads of `https://example.com/`.
The operator script additionally inspects address space. Run it from
a deployed source tree on the iPad. Omit `--network` for offline use.

```sh
sudo /var/jb/usr/bin/sh misc/macws_session_check.sh --network
```

Runtime-confirmed via `postsession.log` on the final device build.

```text
user-session uid=1 name=1 uid-r=1/0 name-r=1/0 home=1 dirs=1
user-session coordinated-read calls=1 matched=1 error=0
user-session standard-folders=6/6
session-check probe=verify-user-session result=0
session-check probe=inspect-address-space result=0
web-progress pid=88757 source=local last=request status=0
web-check pid=88757 source=local phase=process-terminated timeout=0 code=0
session-check probe=verify-web-content result=42
network-check pid=88766 phase=content-matched status=200 bytes=577 timeout=0 code=0
session-check probe=verify-network result=0
web-progress pid=88774 source=https last=request status=0
web-check pid=88774 source=https phase=process-terminated timeout=0 code=0
session-check probe=verify-web-network result=42
```

The UID flags above are booleans. Each guest runs under UID 501. Status 42
includes failure to start the content process. Status 124 denotes timeout.
The last observed stage in both failures was request. No response reached
the web view. A Foundation body match only establishes that separate path.
The offline check requires a visible button, a DOM click and a changed label.
The online check requires the original main-frame URL, HTTP 200, expected
title, body and nonzero layout. Both require a snapshot with contrast.
A change to the reference site can invalidate the online fixture.

Control on the development Mac using AppKit and macOS WebKit, captured
from the same checks on stdout.

```text
web-check pid=71648 source=local phase=content-rendered timeout=0 code=0
web-check pid=71653 source=https phase=content-rendered timeout=0 code=0
```

## Safari as an independent consumer

Runtime-confirmed via MacWSHostd.log and the PID-filtered system log
`safari-82409.log` for a single native Safari lifetime (UID 0, window 476).

```text
1797348501.510 launch-app window-ready id=custom-path pid=82409 path=DisplayStream
<Error>  23:29:51 kernel_task[0]: System Policy: Safari(82409) deny(1) mach-lookup com.apple.WebKit.Networking (xpc)
<Error>  23:29:51 kernel_task[0]: System Policy: Safari(82409) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
<Error>  23:29:51 Safari[82409]: 0x11a000990 - [PID=0] WebProcessProxy::didFinishLaunching: Invalid connection identifier (web process failed to launch)
1797348643.940 launch-app reaped id=custom-path pid=82409 result=exit-0
```

After Command-L and input attempts for example.com and apple.com, both
Host captures had SHA-256
`462123c24b83ac617b96f8323082ae86ad626b3856b3d3951ae483c52428af2b`.
Neither showed the site. The captures do not establish a completed
address entry. The app was closed after collection. A single CPU sample
was 34.7%. It does not measure the cost of these errors.

For a short log limited to a single PID lifetime, run
`python3 misc/macws_app_runtime.py --pid 82409 < safari-82409.log`.
The 16-second sample produced the following counts of matching lines.
Categories may overlap. They cannot be summed into a process count.

```json
{"acceptance": "untested", "counts": {"xpc-lookup-denied": 265, "web-process-launch-failed": 264, "web-process-termination-or-launch-failure": 264}, "truncated": false}
```

The [earlier independent WebKit run](macpad-editor-web-20261215.md) also
records a denial outside Safari. The [older allocator experiment](settings-system-apps-safari-20260913.md)
was a different configuration. No diagnosis about allocation, GPU
presentation or a particular entitlement follows from the current traces.
A future pass still needs a real page and interaction in Safari itself.

## Import coverage

Use **Apps → Install App…** for a trusted package. For a reproducible
read-only comparison run the same helper on the device as mobile, with
a local path to the sample. Keep previews private as they can contain terms.

```sh
bin=/var/jb/usr/macOS/bin
python3 -IB "$bin/macws_install_app.py" --preview --license-language zh -- "$sample"
```

Apple's [SF Symbols 6 image](https://devimages-cdn.apple.com/design/resources/download/SF-Symbols-6.dmg)
had SHA-256 `846e90ca274d56d234a573baf7ca0656c1b86b0cbc5d6af6ee713261250c84fa`.
The package inside had SHA-256
`043b1b869f6aa61e945f43e04d9d1fd80e4f20c2ca723494aa6c60166a58ba69`.
On the Mac, `pkgutil --check-signature` reported `Status: signed Apple Software`.
This check says nothing about whether the app can execute on the iPad.

The original importer returned `此 PKG 需要 macOS 安装器，请下载独立的 .app 或 ZIP 版本`.
After recognition of the entire minimum-version template, staging returned
`此 PKG 需要安装应用以外的文件，请改用独立的 .app 版本`. The payload contained
81 OTF and 4 TTF files totaling 514,003,464 bytes. The final M1 preview
returned the following selected fields and the zh_CN license in RTF.

```text
{'name': 'SF Symbols.app', 'version': '6.0', 'executable': 'SF Symbols', 'architecture': 'arm64', 'privateFonts': 85, 'installed': False, 'error': None}
```

The parsed minimum was 13.0. Only a fully recognized version predicate
is evaluated as data. Package scripts are never evaluated. The install
request presents terms before unpacking the payload. Confirmation binds
the exact package bytes, terms, format and language. The preview used
temporary extraction. No agreement, installation or launch took place.

Other checks exercised different inputs.

- An Info-ZIP Unicode path (0x7075) fixture previously returned
  `找不到应用的主程序`. With the legacy-name CRC and alternate path validated,
  the device reported `'executable': '示例', 'architecture': 'arm64'`.
  This was a synthetic preview.
- The same seven Ventura Photos extension manifests were read on the Mac
  by the catalog test. Independent EX and NS declarations yielded
  `mode=old rc=1 rows= 0` and `mode=new rc=0 rows= 7`. Activation is untested.
- The Calculator package previously returned
  `此 PKG 含硬链接、特殊权限或非应用文件，请改用独立的 .app 版本`.
  Inspection of its ODC payload showed three full copies of CodeResources
  (inode 013, 747 bytes each) and two of version.plist (0166, 461 bytes).
  The importer requires a complete group of identical nonempty copies,
  matching mode, device and inode within the same app. It writes independent
  files. It does not create hard links.
- Both Calculator plugins have BNDL metadata and NSPrincipalClass.
  `otool -hv` showed `MH_MAGIC_64 ARM64 E USR00 DYLIB`. Device inspection
  now counted two plugins and 19 linked imports. Neither executing a plugin
  nor changing executable permissions was part of this inspection.

## Exercise a package through opening a document

These fixtures used copies of the device's already prepared system apps.
Keep the original apps intact. On the Mac, put a copy of TextEdit.app in
an otherwise empty `$payload/Applications` and leave the output outside
that directory. Use a separate directory and identifier for Calculator.

```sh
mkdir -p "$payload/Library/Fonts"
python3 -B -c 'from misc.test_package_fonts import make_font; import sys; make_font(sys.argv[1])' \
  "$payload/Library/Fonts/MacPadTestFace.ttf"
pkgbuild --root "$payload" --install-location / --identifier org.macpad.trial.editor \
  --version 1 "$trial/editor.pkg"
```

Use a test library without a conflicting copy. Transfer the package to
Files, review the import, then use **Open Document…** for a disposable
text file. The device run used the equivalent helper `--offer-update`
operation and `macws_control_probe open-documents` with explicit guest
app and document paths. Compare the app executable digest with the source.
TextEdit matched `e5f4de51484f7c2ff0477521353d37919f6df01c0f4312fd47c49f3140bbd00e`
and Calculator matched
`7ae6fdedb67c1562f5b8613893dbc7139fb6a04e86df166fb7e9b365230f0d0f`.

Runtime-confirmed via the guest log, hostd and the control probe.

```text
#### PACKAGE-FONTS pid=77770 registered=1 expected=1
1797346882.999 application-reopen pid=77770 result=no-visible-window previous-generation=1 current-generation=2 exit-status=-1
ok=no launched-pid=0 message=custom-path 已启动，但 30 秒内没有发布可捕获的 AppKit 窗口
```

Calculator required stopping that test process. The missing window is
unresolved. Its font registration alone does not establish UI success.

```text
#### PACKAGE-FONTS pid=79303 registered=1 expected=1
user-application-verified uid=501 extensions=0 path=/Users/mobile/Applications/TextEdit.app
1797347240.213 open-documents app=/Users/mobile/Applications/TextEdit.app pid=79303 nonce=e39efa486d1563c6 count=1 result=appkit-accepted
1797347346.234 app-session exit id=custom-path pid=79303 witness=waitpid:exit-0
ok=yes launched-pid=79656 message=已由目标应用接收 1 个文稿
#### PACKAGE-FONTS pid=79656 registered=1 expected=1
1797347432.698 launch-app reaped id=custom-path pid=79656 result=exit-0
```

In TextEdit window 463, Host input selected all, entered `native macpad 2026`
and saved. Check the bytes after the save completes, quit, and reopen.
Window 470 showed the saved text again. The 2389×1668 Host capture after
reopening had SHA-256
`4f5abddfdb9662a0237e320c0fbda3eb5627b318b1ddd27c5d69e3c1562412d2`.
The app was also moved to backup, restored and removed again.
During a later identical import, the session probe changed from
`user-session standard-folders=0/6` to `user-session standard-folders=6/6`.
TextEdit had already worked with a file in the home directory.

## Sublime Text 4200 in the user library

The [same-version comparison](macpad-app-recovery-20261215.md) and
[editor history](macpad-editor-web-20261215.md) separate the prepared
copy from the vendor download. Historical commit
`22512e7d9c6863b11b12c76c92658ca65aaaa79b` mentions `sign_installed.sh`.
Commit `4574f73` covers process launch. Neither traces the full preparation
of this particular executable. Do not infer a repeatable conversion.

Runtime-confirmed via MacWSHostd.log before the final font suffix and UI wording changes.

```text
1797349775.336 open-documents app=/Users/mobile/Applications/Sublime Text (4200).app pid=85678 nonce=c5f757b27e1285a5 count=1 result=appkit-accepted
1797349877.923 launch-app reaped id=custom-path pid=85678 result=exit-0
```

UID 501 plugin_host-3.3 (85696) and plugin_host-3.8 (85698) were present.
Window 488 showed `sublime native 4200` after editing a file in Documents.
The immediate read was too early. A later read matched the saved text.
The Host capture had SHA-256
`4cec16c51a0d9f3333e01e44048e4078b1f9d122869997e7aded45e979fdd2de`.
Both children were gone after exit. The pre-existing editor was retained.

## Build and regression record

The device pipeline deployed hooks-only, catalog and apps. After the
interactive trials, the font registrar was changed to accept mixed-case
bundle suffixes while retaining the exact receipt name. The package
summary now uses neutral wording for pending updates. The native CoreText
test checks mismatched and matching receipt names. After deploying these changes, we repeated the session probes.
The installed artifacts had the following SHA-256 values.

| Artifact | SHA-256 |
| --- | --- |
| MacWSHost | `3312eb497d9b92033288209c2558134efd76b7eda5643e3566d48a7df6872229` |
| macwshostd | `57bf21cefbd0a47519e3ba2831c3286238dae14ba93bbdc63d28b034bb82be63` |
| macwsworkspacectl | `9a5e17075c4cb20a6d53acb0052059e0ae212ead3c75a0a077522e8d9c8da611` |
| libmachook.dylib | `15c238c9f5de4797ffdaa9548cb84a116c3855db3aaf0ab268e18f2e2ea82537` |
| libmachook_arm64.dylib | `a418782585faf039b1bb33cf8e756ae343492b95e198aed235dc9087cb4a4efe` |

`python3 -B -m unittest discover -s misc -p 'test_*.py'` ran 979 tests in
the guide and 975 in macPad, each with two private fixture skips and no
failures. Protocol tests and runtime switch audits passed in both trees.
Sampled thermal state was nominal, with battery readings from 27.89 to
32.69 °C. These were separate interactive runs, unsuitable for energy
or throughput comparisons.
