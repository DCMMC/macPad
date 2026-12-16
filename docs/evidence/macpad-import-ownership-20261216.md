# Imports, document ownership and native services on M1

December 16, 2026. iPad13,6 on iPadOS 16.3.1 (20D67), Ventura 13.4
(22F66). The reference Mac ran arm64 macOS 26.6.2. Device runs used
the Control Center installation helper as mobile, the control request
protocol and the Host input path with exact PID and window IDs. They
did not exercise the Files picker, physical keyboard or every app.

| Trial | Result |
| --- | --- |
| [Original Sublime Text 4200 ZIP](https://download.sublimetext.com/sublime_text_build_4200_mac.zip) | All 152 ordinary files matched after import. System rejected the main executable before a window |
| Existing prepared 4200 copy | Read, changed and saved the document from TextEdit. Both plugin hosts ran |
| System TextEdit | Default open, save as mobile and cold readback after the other editor exited |
| New APFS DMG using existing Ventura Preview | Imported and displayed multilingual PDF content. Zoom changed the page |
| Private message round trip | Passed on M1 and Mac |
| Application-scoped XPC, HTML import, native macOS WebKit | Mac passed. M1 failed at different boundaries |
| Ventura Safari | Blank body for local HTML, example.com and apple.com |

## Original download and prepared application

Use a clean destination in the user library. Save and quit any existing
editor first. The [previous comparison](macpad-app-recovery-20261215.md)
records the signing identifiers, matching arm64 instruction section and
the limits of that evidence. The historical note about sign_installed.sh
does not identify a reproducible chain of preparation for today's copy.

Runtime-confirmed via the vendor ZIP, vp.json, v10.json, vp11.json, v11.json,
v12.json and the two on-device tree comparisons. The download contained
42,153,495 bytes. After extraction with ditto on the Mac, strict deep
codesign verification reported the following.

```text
reference11/Sublime Text.app: valid on disk
reference11/Sublime Text.app: satisfies its Designated Requirement
Identifier=com.sublimetext.4
Format=app bundle with Mach-O universal (x86_64 arm64)
```

Compare SHA-256 for each ordinary ZIP member relative to the app root
against the same name in the installed bundle. Include hidden files. No
symlinks occurred in this sample. The previous importer excluded any leaf
beginning with `._`. All 69 missing members had AppleDouble headers.
Preserve ordinary non-executable files inside the selected bundle with
the ordinary staging and collision checks. Do not interpret metadata,
apply extended attributes, or import the separate `__MACOSX` tree. This
is a file content comparison. It does not cover extended attributes,
ownership or mode equality.

```text
4835eb2a5d3f2b223ce93a27149f360ef158af9f8dd708b6f501d708c081d319  vendor.zip
6242c84b9f09357b60483332dda4252970a79b2974ea17c5987b3532b19a757e  vendor sublime_text
3e4c64224623bd8a8d59904a4dd59598e98902e7554aa417323a1a892084ccbf  prepared sublime_text
vendor same= 83 mismatch= 0 missing= 69 absent-sidecars= 69 other-missing= 0
vendor same= 152 mismatch= 0 missing= 0 absent-sidecars= 0 other-missing= 0
prepared same= 143 mismatch= 9 missing= 0 absent-sidecars= 0 other-missing= 0
```

The nine differences were the main program, crash_handler, two plugin
hosts, update_installer, three dylibs and SharedSupport/bin/subl.
The original launch and the new launch used the same control action.
The 69 additional files did not change the execution result. With the
final inspector the repeat import reported the same receipt, five matched
auxiliary images instead of four, zero unchecked candidates and
`launch=untested`. The inspector now covers loose native tools in
`Contents/SharedSupport/bin` under the existing caps. It does not count
all libraries or infer runtime dependency coverage from those five files.

```sh
bin=/var/jb/usr/macOS/bin
python3 -IB "$bin/macws_install_app.py" --preview -- "$archive"
# Review the preview before confirming this separate installation.
python3 -IB "$bin/macws_install_app.py" --offer-update -- "$archive"
"$bin/macws_control_probe" launch-path '/Users/mobile/Applications/Sublime Text.app'
```

Runtime-confirmed via vtrial10.log and vtrial11.log. The AMFI lines
identify paths, and the hostd records identify process lifetimes.
Terminal color codes have been removed.

```text
1797418718.364 launch-app id=custom-path pid=32947 executable=/Users/mobile/Applications/Sublime Text.app/Contents/MacOS/sublime_text
<Notice> 18:58:38 kernel_task[0]: AMFI: '/Users/mobile/Applications/Sublime Text.app/Contents/MacOS/sublime_text': unsuitable CT policy 0x20 for this platform/device, rejecting signature.
1797418718.420 launch-app early-exit pid=32947 status=9 namespace=9 code=1 flags=0x40 stage=window
1797419101.687 launch-app id=custom-path pid=33734 executable=/Users/mobile/Applications/Sublime Text.app/Contents/MacOS/sublime_text
<Notice> 19:05:01 kernel_task[0]: AMFI: '/Users/mobile/Applications/Sublime Text.app/Contents/MacOS/sublime_text': unsuitable CT policy 0x20 for this platform/device, rejecting signature.
1797419101.738 launch-app early-exit pid=33734 status=9 namespace=9 code=1 flags=0x40 stage=window
```

Runtime-confirmed via the daemon health probe (exit 0) and autosignd.log.
The available log had zero entries containing the original download's
user library path. Its entries for the prepared app included these lines.

```text
[18:52:39] preserved already-trusted signature: /var/mnt/rootfs/Users/mobile/Applications/Sublime Text (4200).app/Contents/MacOS/crash_handler
[18:52:42] preserved already-trusted signature: /var/mnt/rootfs/Users/mobile/Applications/Sublime Text (4200).app/Contents/MacOS/plugin_host-3.3
[18:52:42] preserved already-trusted signature: /var/mnt/rootfs/Users/mobile/Applications/Sublime Text (4200).app/Contents/MacOS/plugin_host-3.8
```

The existing guest exec client in libmachook/exec_hooks.c and the
first launch from macwshostd are separate paths. The original installer
preserves executable bytes. A health check confirms a reply. It cannot
show that the daemon processed a specific file, changed it or caused a
successful launch. These trials did not re-sign the vendor app or change
the system's admission policy.

## Same-build binary comparison

On December 16, a fresh archive from the vendor matched the ZIP digest
above. The workspace and user-library copies of the prepared main executable
both had the earlier `3e4c6422…` digest. A read-only comparison covered
**all nine** differing files, including the command-line tool in
`Contents/SharedSupport/bin`. Each file contained x86_64 and arm64.

RE-confirmed via arm64 `sublime_text+0x13e8` and the per-slice records
in final_compare.log. For each architecture, use `lipo -detailed_info`
for the slice range, `otool -arch <arch> -l` for the UUID and section
ranges, and `otool -arch <arch> -L` for the ordered dependencies.
Compare file-backed sections using their segment and section names,
offsets relative to the slice, lengths and SHA-256 digests. Exclude empty
and zero-fill ranges. Count each pair once.

| Architecture | Files | Matching sections | Bytes compared in sections |
| --- | ---: | ---: | ---: |
| arm64 | 9 | 189 | 28,192,751 |
| x86_64 | 9 | 189 | 29,162,712 |

The UUID and library list matched for every pair. An independent byte
comparison within each slice also covered the header, load commands,
padding and link-edit data outside the named sections. Only the embedded
signature and its size metadata differed. The comparison excludes the
outer universal container and filesystem metadata. No application file
was edited. This strengthens the historical evidence for a difference in
signing. It does not identify who prepared the installed copy, establish
what system state it depended on, or demonstrate sufficiency of a script.

Runtime-confirmed via new.json, native.log, direct.log and MacWSHostd.log.
The new user-library installation again matched all 152 regular files,
including the 69 sidecars read directly from the ZIP. The input was the
original ZIP throughout. With the application closed, request the
[stock NSWorkspace check](macpad-air-runtime-20261216.md#native-application-activation-and-web-clients)
for that precise path as UID 501. The same error chain previously occurred
for the working prepared editor and TextEdit. After confirming no live
editor, the separate Control Center launch request reached the exact
vendor image. Only the latter trial has the path-specific kernel message.
The kernel log prefix and terminal colors are omitted here.

```text
application-check caller=38054 uid=501 phase=failed
application-error depth=0 domain=NSCocoaErrorDomain code=256
application-error depth=1 domain=RBSRequestErrorDomain code=5
application-error depth=2 domain=RBSAssertionErrorDomain code=2
1797421112.844 launch-app id=custom-path pid=38432 executable=/Users/mobile/Applications/Sublime Text.app/Contents/MacOS/sublime_text
AMFI: '/Users/mobile/Applications/Sublime Text.app/Contents/MacOS/sublime_text': unsuitable CT policy 0x20 for this platform/device, rejecting signature.
1797421112.899 launch-app early-exit pid=38432 status=9 namespace=9 code=1 flags=0x40 stage=window
```

After the trial the temporary app and its receipt were removed following
identity, process and tree checks. The prepared editor remained in place.

## Imported documents shared between editors

In a fresh private batch in MacWS Imports, create Café.txt and 한글.txt
with precomposed names. Run `resolve-document` in the guest, inspect
the binary plist and compare the path bytes with the request. Then run
`open-documents --default` for one file. Runtime-confirmed via resolve10.log,
the saved handler plists, before-log and after-log. Both replies named
TextEdit. The reported names contained `Cafe\u0301` and
`\u1112\u1161\u11ab\u1100\u1173\u11af`. The first attempt and the
same request after checking both names against the regular file returned

```text
ok=no launched-pid=0 message=macOS 没有找到此文件的打开方式；导入副本仍保留在 MacWS Imports 中
ok=yes launched-pid=29596 message=已由目标应用接收 1 个文稿
```

The first save showed a second problem. TextEdit PID 29596 ran as
UID 0 and the saved file had owner root and mode 0600. The mobile
read of Café.txt reported `Permission denied`. For the next fresh
generic system handler the launcher used the login of the single
validated mobile-owned import. The deployed root copy fallback also
hands off its own verified private destination by descriptor. That
fallback was tested with a simulated transfer in test_file_import.py.
No historical document was reassigned. Fixed profiles and reused
processes keep their existing login.

Runtime-confirmed via MacWSHostd.log, ps and private captures korean10,
sub10, sub10later and reopen10. TextEdit window 977 showed
`Korean test 482`. Select all, type `user login 821`, save, wait for
the exact bytes and quit. The file was mode 0600 with UID and GID 501.
Open the same file through the prepared application. Window 989 showed
the saved text. Children 32059 and 32061 ran plugin_host-3.3 and
plugin_host-3.8. Select all, type `sublime edit 981` and save. An early
capture showed a partial edit. The later view and all 16 bytes agreed.
Quit and use the default handler again. Window 991 showed the full edit.

```text
1797418324.176 app-session track id=custom-path pid=31902 executable=/System/Applications/TextEdit.app/Contents/MacOS/TextEdit uid=501
1797418329.083 open-documents app=/System/Applications/TextEdit.app pid=31902 nonce=90f0271de14a34fb count=1 result=appkit-accepted
1797418360.154 open-documents app=/Users/mobile/Applications/Sublime Text (4200).app pid=32029 nonce=0c344ef8022f2492 count=1 result=appkit-accepted
1797418403.401 open-documents app=/System/Applications/TextEdit.app pid=32227 nonce=830cbecd8d65d5cc count=1 result=appkit-accepted
```

## APFS and a second application

The reader probe on the device found the installed reader with its
matching source and notices. The deployment ran the narrow app-tools
path. The full-package preflight was also checked separately without
installing a full package. Prepare a private copy of the workspace
Preview bundle named `Éditeur 402.App` in an empty directory. Build a
compressed APFS DMG using hdiutil, verify the image, preview and install
it. Deliver a PDF named `Résumé.pdf` with a distinct title and colored
multilingual text. Runtime-confirmed via apps11.log, rp11.json, r11.json,
MacWSHostd.log and private captures prezoom11 and zoom11. Window 1014
showed “Native reader 402”, “Résumé”, “한국어” and “中文”. Command-= visibly
enlarged the page. The main executable SHA-256 remained
`429a422c9e5b68aba8132d84113d28434c2732128688708130295b5f3fe1faa1`.

```text
DMG reader /var/jb/usr/macOS/bin/macpad-7zz: declared formats APFS,HFS
1797419431.363 user-catalog pid=34500 result=0
1797419431.742 open-documents app=/Users/mobile/Applications/Éditeur 402.App pid=34500 nonce=941d405051460a7d count=1 result=appkit-accepted
```

## Same client, different service boundaries

Build and install the [project service fixture](../macpad-compatibility.md#按能力验收)
with the device build of macwsworkspacectl. The installed client and
workspace tool both had SHA-256
`2a9ece7fdcb6f8612d54ffac9398125cd7146f974b52729b1c23fcb45e7552fd`.
Register and verify it from separate UID 501 processes. Run the commands
in the linked instructions in fresh processes. Add `verify-network` and
`verify-web-network window` for HTTPS. On the Mac, build the same sources
locally against the Mac SDK and make a distinct probe bundle.

Runtime-confirmed via the Mac reference run. The offline control checked
the button event and snapshot. The online control required a matching
response body, DOM and snapshot. A successful command alone would not
establish interactive Safari content.

```text
loopback-check pid=87567 phase=reply self=87567 code=0 cocoa=0
service-app pid=87568 uid=501 identity=matched launched=1 attached=0
service-check pid=87568 phase=reply worker=87569 code=0 cocoa=0
content-check pid=87570 source=html step=matched
web-check pid=87576 source=local phase=content-rendered timeout=0 code=0
web-check pid=87558 source=https phase=content-rendered timeout=0 code=0
```

Runtime-confirmed via probe10.log on the iPad. Waiting for the actual
AppKit notification did not change the embedded service lookup result.
The opt-in classifier records a bounded number from the project's own
connection error and omits the raw error description.

```text
service-lookup pid=31223 error=3
service-check pid=31223 phase=error worker=0 code=4099 cocoa=1
service-app pid=31244 uid=501 identity=matched launched=1 attached=0
service-lookup pid=31244 error=3
service-check pid=31244 phase=error worker=0 code=4099 cocoa=1
loopback-app pid=31256 uid=501 identity=matched launched=1 attached=0
loopback-check pid=31256 phase=reply self=31256 code=0 cocoa=0
html-app pid=31272 uid=501 identity=matched launched=1 attached=0
html-import pid=31272 cocoa=1 code=4099 depth=0 service=com.apple.textkit.nsattributedstringagent
network-check pid=31282 phase=content-matched status=200 bytes=577 timeout=0 code=0
web-app pid=31233 uid=501 identity=matched launched=1 attached=1
web-progress pid=31233 source=local last=request status=0
web-check pid=31233 source=local phase=process-terminated timeout=0 code=0
web-app pid=31293 uid=501 identity=matched launched=1 attached=1
web-progress pid=31293 source=https last=request status=0
web-check pid=31293 source=https phase=process-terminated timeout=0 code=0
System Policy: macwsworkspacectl(31233) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
System Policy: macwsworkspacectl(31293) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
System Policy: macwsworkspacectl(31293) deny(1) mach-lookup com.apple.WebKit.Networking (xpc)
```

Replay only records from the lifetime of the process being investigated
with `python3 -IB misc/macws_app_runtime.py --pid 31244 < probe10.log`,
substituting the actual PID and trace. This PID had one matched identity,
one lookup error 3 and one invalid connection. The response does not
establish why the worker was unavailable. Do not treat an HTML import
error or this lookup result as a WebKit policy log.

The later standalone check used the same workspace CLI digest. Under
UID 501 the window-attached WebKit checks exited 42 in separate processes.
Runtime-confirmed via check.log, webtest.log and the filtered kernel log.
The network response belongs to a Foundation client. No WebKit DOM or
snapshot was observed. These processes were independent of the three
Safari windows below.

```text
network-check pid=37544 phase=content-matched status=200 bytes=577 timeout=0 code=0
web-app pid=38320 uid=501 identity=standalone launched=1 attached=1
web-progress pid=38320 source=local last=request status=0
web-check pid=38320 source=local phase=process-terminated timeout=0 code=0
web-app pid=38330 uid=501 identity=standalone launched=1 attached=1
web-progress pid=38330 source=https last=request status=0
web-check pid=38330 source=https phase=process-terminated timeout=0 code=0
System Policy: macwsworkspacectl(38320) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
System Policy: macwsworkspacectl(38330) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
System Policy: macwsworkspacectl(38330) deny(1) mach-lookup com.apple.WebKit.Networking (xpc)
```

## Native Safari

Runtime-confirmed via MacWSHostd.log, safari10.log, sflocal11.log,
apple11.log and the private Host captures. In three separate UID 501
launches, use the exact Ventura Safari path with `open-documents` and
a mobile-owned import. For the network trials, open a test webloc and
submit the HTTPS address separately with Command-L and Return. For the
local trial, open an HTML file containing the title “Native document 732”
and a button whose label should change from “Start” to “Completed 827”.
Do not treat receipt of the document as a page load.

Window 997 showed example.com with a blank body. Window 1004 had no
local page content or button. Window 1016 showed apple.com but no
page content in either capture. All three processes exited normally
after Command-Q. Each lifetime included the following policy messages.
The short clips contain repeated lookups. They do not assign individual
messages to a particular navigation within that lifetime.

```text
System Policy: Safari(32326) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
System Policy: Safari(32326) deny(1) mach-lookup com.apple.WebKit.Networking (xpc)
System Policy: Safari(33867) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
System Policy: Safari(33867) deny(1) mach-lookup com.apple.WebKit.Networking (xpc)
System Policy: Safari(34858) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
System Policy: Safari(34858) deny(1) mach-lookup com.apple.WebKit.Networking (xpc)
```

## Regression and cleanup

The intermediate Guide suite ran 1,105 tests and macPad ran 1,101, each
with two skips and no failures. A later AGENTS.md edit displaced the
initial signing summary. On both committed trees the memory contract
then failed its 14 subtests for that summary. The follow-up restored the
ordering and added coverage for the two-architecture comparison. Both
C protocol suites and runtime-switch audits passed. Final review kept
the existing helper queue ahead of the extra
tool directory, continued skipping Finder's companion to the empty
Icon marker and added account advice to the document response. The
167 focused tests then passed in each repository. Installed archive.py
and components.py matched local SHA-256. The final preview still reported
five matches for the original editor. A new default open of Résumé.txt
showed “Final document 812” in TextEdit window 1024 under UID 501.

```text
1797420168.206 open-documents app=/System/Applications/TextEdit.app pid=36571 nonce=7e523933dfc8cc1b count=1 result=appkit-accepted
1797420180.557 launch-app reaped id=custom-path pid=36571 result=exit-0
```

The deployment updated the catalog utility, hostd and installer tools.
The initial Host header refactor was compiled and tested locally. The
later Host deployment is recorded below. No iPad or workspace restart
was required. The prepared editor remained intact. Temporary apps were
removed after checking their receipts and tree digests. Test documents
were checked and removed. No desktop screenshots are published.

Thermal state was nominal at the sampled points (27.39–27.69 °C reported
battery temperature during the comparisons). These short operations
do not measure sustained performance or energy use.

## Retiring a resolved launch error in Control Center

Runtime-confirmed via MacWSHost.log, MacWSHostd.log and private captures
editor1, editor3, editor4, editor5 and editor6. After the original editor
failed, a fresh document open in the prepared user-library copy succeeded.
The panel still displayed the earlier orange launch failure 11 seconds
after its log reported an empty error. The status handler forwarded only
nonempty errors. The label had no record of which message came from the
service.

```text
1797421490.654 open-documents app=/Users/mobile/Applications/Sublime Text (4200).app pid=39107 nonce=55d988177c535dda count=1 result=appkit-accepted
1797421493.156 control-status connected=YES busy=NO rootfs=YES ws=YES input=YES system-input=YES/46026 frame=NO phase=就绪 error=
1797421504.557 ui-snapshot written=YES bytes=2039744 scale=1.0 path=/var/mobile/Library/Logs/MacWSHost-ui.png
keys=17 records=34 pid=39107 window=1044
1797421677.462 launch-app reaped id=custom-path pid=39107 result=exit-0
1797421691.454 open-documents app=/Users/mobile/Applications/Sublime Text (4200).app pid=39636 nonce=4bf5213c398c8c73 count=1 result=appkit-accepted
1797421827.996 launch-app reaped id=custom-path pid=39636 result=exit-0
```

Window 1044 showed “Review 8162”. Select all, type “macpad saved 8162”
and save. The first check, 1.3 seconds after the save request, still read
the old text. The later capture and on-disk bytes agreed on the edit.
The 17 bytes hashed to
`2a986c9d87ec804140e879fbf454a60bab75165887003b634ef97545dd7f9946`.
A new PID showed the edit in window 1050. Both sessions had the two
plugin hosts. This was an interaction test of the previously prepared
copy. The delay between key delivery and saved output remains unprofiled.

Control Center now tracks ownership of the displayed error. An explicit
empty error from a connected service retires only that notice. Newer local
messages survive. Repeated polls cannot replace them with a stale error.
The Foundation replay in `misc/test_app_inspection_host.py` covers missing
and partial replies, identical text from different sources, another failed
operation and a repeated safety notification.

Both repositories built the arm64 Host. The normal Host-only pipeline
restarted the iPad client. The built and installed executable both hashed
to `e677123a6db2f8b628ad7f7fe0a54cb830b7422b00a6425bde8da83d916503a7`.
WindowServer stayed at PID 45775 and its published sequence advanced from
94487 to 95364. Runtime-confirmed via MacWSHost.log, MacWSHostd.log, the
screen captures editor7 through editor11 and the PID-filtered Safari trace.
The missing test path produced an orange error. Opening a local HTML file
in macOS Safari cleared the old error and left the newer window message
visible. No local heading or button appeared. Submitting example.com in
window 1051 produced a reload warning and a blank body. Command-L showed
the requested domain. The following errors occurred in this same Safari
process. Prefixes and color codes are omitted.

```text
1797423082.507 control-status connected=YES busy=NO rootfs=YES ws=YES input=YES system-input=YES/46026 frame=NO phase=操作失败 error=路径不存在
1797423103.830 open-documents app=/System/Cryptexes/App/System/Applications/Safari.app pid=42378 nonce=5726bebd3938be88 count=1 result=appkit-accepted
1797423104.612 control-status connected=YES busy=NO rootfs=YES ws=YES input=YES system-input=YES/46026 frame=NO phase=就绪 error=
System Policy: Safari(42378) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
System Policy: Safari(42378) deny(1) mach-lookup com.apple.WebKit.Networking (xpc)
0x11b005440 - [PID=0] WebProcessProxy::didFinishLaunching: Invalid connection identifier (web process failed to launch)
1797423292.299 launch-app reaped id=custom-path pid=42378 result=exit-0
```

The final suites ran 1,107 tests in the Guide and 1,103 in macPad.
Each skipped the two private fixtures for WeChat and Office. All other
tests passed. The temporary app, documents, captures and device build
directory were removed. The workspace remained ready and thermal state
was nominal at the last check.
