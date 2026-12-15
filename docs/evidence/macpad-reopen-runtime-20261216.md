# Importing applications and reopening an exact copy on M1, 2026-12-16

The device was an iPad13,6 on iPadOS 16.3.1 (20D67) running the Ventura
13.4 workspace (22F66). WindowServer stayed at PID 45775. The iPad and
workspace stayed up. The native Host was refreshed. The trial used the
production installer helper, Control Center service operations and the
rendered Host output. Manual Files picker and touchscreen acceptance
remain open. Personal screenshots and complete logs are excluded.

| Question | Result |
| --- | --- |
| Can the user library import one editor from a multi-app ZIP? | Yes, including a choice beginning with a dash. |
| Do two registered copies with the same bundle ID activate independently? | Yes, for an explicit reopen of a running application. |
| Can the prepared Sublime 4200 and TextEdit edit and exchange documents? | Yes, including fresh processes reading each other's saves. |
| Can an unchanged CotEditor DMG be installed and used? | Imported. Execution was rejected before a window. |
| Does desktop WebKit render local and online documents? | Both checks failed. Safari showed no page content. |

## Package and document round trip

Use an empty test location and unique names. The user library also
supports updates, so stop if a test name would collide with real data.
The following describes the M1 input set.

1. Copy the workspace's existing Ventura TextEdit bundle as `TextEdit.app`.
   Build a second archive `Editors.zip` with that same bundle under
   `--tools/-Notes.app` and Calculator under `Bundle/Calculator.app`.
   This trial used Python ZIP_DEFLATED at level 1 with Unix file modes.
   These applications were already available in the guest.
2. Use **Apps → Install App** for each input. Select `--tools/-Notes.app`
   in the ZIP. The ordinary user helper returned the choices below. The
   second invocation used `--select=--tools/-Notes.app` as one argument.
   Both installed TextEdit main images had SHA-256
   `e5f4de51484f7c2ff0477521353d37919f6df01c0f4312fd47c49f3140bbd00e`.
3. Create three private test documents. Open one with each explicit
   application path through `open-documents`. Type a unique marker through
   the exact Host keyboard endpoint, save and read the file back. Quit
   only the test PID with Command-Q. Open another editor's document in a
   fresh process and inspect the actual rendered text.

```json
{"choices": ["--tools/-Notes.app", "Bundle/Calculator.app"]}
```

For simple multi-app ZIPs, preview checks the archive budget, names,
directory conflicts, modes and local headers without extracting payloads.
Selection reads the chosen subtree with CRC checks. Skipped payloads
are not certified. Links and mixed layouts keep the full validation path.
The native file coordinator checks the reviewed archive across prompts.
Staging shares the application directory with launchers. Publication
requires an exclusive lock and fresh source, receipt and directory checks.
The regression tests in `misc/test_macws_apps_contention.py` cover a
launch racing publication, directory replacement and cleanup. The other
installer cases live in `test_macws_apps_zip_choices.py` and
`test_macws_install_source.py`.

| Initial process | Window | Saved file | Exact bytes, no newline | Later visible reader |
| --- | --- | --- | --- | --- |
| TextEdit 33784 | 786 | Alpha.txt | `macpad text 416` | TextEdit 44749, window 833 |
| Prepared Sublime 34110 | 797 | Beta.txt | `macpad sublime 752` | TextEdit 42841, window 820 |
| Second copy 38916 | 805 | Gamma.txt | `macpad gamma 192` | Sublime 42817 and 45032, windows 818 and 851 |

Runtime-confirmed via MacWSHostd.log, freshAB5.log, wireA5.log, wireS5.log
and rendered output. In the last run the second copy displayed Gamma.txt
in window 840. Both plugin hosts were children of PID 45032, PIDs 45049
and 45051 for versions 3.3 and 3.8. The prepared main executable at
`/Users/mobile/Applications/Sublime Text (4200).app/Contents/MacOS/sublime_text`
still had SHA-256 `3e4c64224623bd8a8d59904a4dd59598e98902e7554aa417323a1a892084ccbf`.
The [historical installation note and plugin launch adapter](macpad-editor-web-20261215.md#which-sublime-text-build-ran)
explain what is known about this copy. The June note records a script
but no digest linking those bytes to the December installation. The plugin
adapter operates after the main program starts. The [vendor copy with
the same version](macpad-app-recovery-20261215.md) remains a separate test.

```text
1797366235.686 open-documents app=/Users/mobile/Applications/Sublime Text (4200).app pid=42817 nonce=59f4b106395bf33e count=1 result=appkit-accepted
1797366240.515 open-documents app=/Users/mobile/Applications/TextEdit.app pid=42841 nonce=9b38b95e450cd691 count=1 result=appkit-accepted
1797366747.117 launch-app reaped id=custom-path pid=44796 result=exit-0
1797366759.177 launch-app reaped id=custom-path pid=44749 result=exit-0
1797366791.317 launch-app reaped id=custom-path pid=45032 result=exit-0
```

## Same identifier, different applications

Verify the record for the requested path even if another registered copy
is preferred. In separate guest processes as the ordinary logged-in user,
substitute the exact app path and PID from the control reply. Run the
native control first. Repeat with the second path, then inspect both.
Swapping the PIDs must fail preflight. Never select another running copy
just because its bundle identifier matches.

```sh
ctl=/usr/local/bin/macwsworkspacectl
"$ctl" verify-user-application "$app"
"$ctl" verify-native-reopen "$app" "$pid"
"$ctl" verify-reopen-application "$app" "$pid"
"$ctl" inspect-running-application "$app" "$pid"
```

Runtime-confirmed via onWire5.log and wireS5.log. The unmodified
NSWorkspace request failed. After the adapted calls the requested PID
owned the foreground and the menu. The first copy lost focus when the
second gained it.

```text
application-check caller=44867 uid=501 phase=failed
application-error depth=0 domain=NSCocoaErrorDomain code=256
application-error depth=1 domain=NSOSStatusErrorDomain code=-600
application-check caller=44873 uid=501 phase=matched pid=44749
running-application caller=44881 uid=501 pid=44749 owner=501 phase=verified pid-query=match bundle-query=match workspace=match frontmost=match menu=match active=yes onscreen=2
application-check caller=44887 uid=501 phase=matched pid=44796
running-application caller=44894 uid=501 pid=44749 owner=501 phase=verified pid-query=match bundle-query=match workspace=match frontmost=other menu=other active=no onscreen=2
running-application caller=44900 uid=501 pid=44796 owner=501 phase=verified pid-query=match bundle-query=match workspace=match frontmost=match menu=match active=yes onscreen=2
application-check caller=45100 uid=501 phase=matched pid=45032
running-application caller=45111 uid=501 pid=45032 owner=501 phase=verified pid-query=match bundle-query=match workspace=match frontmost=match menu=match active=yes onscreen=2
```

The GUI bridge tries the native call first. Recovery is limited to
ordinary local activation with a completion handler and the exact -600
error, optionally wrapped by Cocoa 256. The same user must already own a
unique matching instance created before the call. One version-5 AppInput
reopen is allowed after checking the executable, process generation,
socket and window publication. A newer visible, focused window record
and matching frontmost application are required within two seconds.
No documents, custom events or launches of new instances are replayed.
This proves application focus. An app-only request does not select a
particular document. The test CLI opts in explicitly. Independent
cold launch through stock NSWorkspace remains open.

An isolated AppleEvents service trial was discarded. Runtime-confirmed
via eaLoad.log and eaStop.log. These observations do not establish the
cause of -600.

```text
application-check caller=35816 uid=501 phase=timeout
runs = 2
last exit reason = OS_REASON_EXEC
trial-stop=cleared
```

## Fresh vendor control

The [official CotEditor archive](https://coteditor.com/archives) supplied
the non-Store 4.8.7 DMG, 15,403,841 bytes, SHA-256
`9c439ace99d6b74cf94738d24368ccc39c579902c7062f8e107c596061a58dda`.
The Mac's `codesign --verify --deep --strict` check passed. The main
image on the mounted DMG and the imported copy both had SHA-256
`52b251777d128268b6f8adafa9d44ea0fb92639416e89ebf7b4817027068a289`.
The ordinary UID 501 import succeeded. Runtime-confirmed via MacWSHostd.log
and cotTrace2.log on a subsequent launch of the same path. The kernel
excerpt omits logging prefixes and color.

```text
1797365872.373 launch-app id=custom-path pid=40051 executable=/Users/mobile/Applications/CotEditor.app/Contents/MacOS/CotEditor
1797365872.429 launch-app early-exit pid=40051 status=9 namespace=9 code=1 flags=0x40 stage=window
AMFI: '/Users/mobile/Applications/CotEditor.app/Contents/MacOS/CotEditor': unsuitable CT policy 0x20 for this platform/device, rejecting signature.
```

## Native browser and independent client

Safari PID 43102 opened window 826. The rendered Host view remained
blank after Command-L and submission of `https://example.com/`. A
separate macOS WebKit consumer in the ordinary user session failed too.
Runtime-confirmed via safLast.log, cotTrace2.log and MacWSHostd.log.
The following excerpts omit logging prefixes and color.

```text
System Policy: Safari(43102) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
System Policy: Safari(43102) deny(1) mach-lookup com.apple.WebKit.Networking (xpc)
System Policy: macwsworkspacectl(40191) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
System Policy: macwsworkspacectl(40191) deny(1) mach-lookup com.apple.WebKit.Networking (xpc)
1797366342.604 launch-app reaped id=custom-path pid=43102 result=exit-0
```

From an awake, cool iPad checkout, run
`sudo /var/jb/usr/bin/sh misc/macws_session_check.sh --network`.
The desktop WebKit probes require a local DOM interaction or real remote
content, plus nonuniform snapshot pixels. There is no iPadOS web view
in these checks. Runtime-confirmed via postflight5.log. Foundation HTTPS
matched the expected text while both web probes ended before a response.
The control and browser observations do not establish what would happen
after an authorized connection to those macOS services.

```text
session-check probe=verify-user-session result=0
session-check probe=inspect-address-space result=0
web-progress pid=43729 source=local last=request status=0
web-check pid=43729 source=local phase=process-terminated timeout=0 code=0
session-check probe=verify-web-content result=42
network-check pid=43742 phase=content-matched status=200 bytes=577 timeout=0 code=0
session-check probe=verify-network result=0
web-progress pid=43750 source=https last=request status=0
web-check pid=43750 source=https phase=process-terminated timeout=0 code=0
session-check probe=verify-web-network result=42
session-check probe=verify-image-filter result=0
```

For a Mac control, compile the same desktop consumer in a logged-in
ordinary user's Aqua session. Use a fresh process for each content type.
The HTTPS probe requests the fixed public test page at example.com.
Neither run uses the user's stored website data.

```sh
(
  set -eu
  scratch=$(mktemp -d)
  trap 'if [ -f "$scratch/check" ]; then unlink "$scratch/check"; fi; rmdir "$scratch"' EXIT
  xcrun clang -fobjc-arc -Wno-deprecated-declarations -framework AppKit \
    -framework CoreGraphics -I macwsworkspacectl \
    macwsworkspacectl/MacWSWebContent.m -x objective-c - -o "$scratch/check" <<'EOF'
#import "MacWSWebContent.h"
#include <string.h>
int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc != 2 || (strcmp(argv[1], "local") && strcmp(argv[1], "https"))) return 64;
        return MacWSVerifyWebContent(!strcmp(argv[1], "https"));
    }
}
EOF
  "$scratch/check" local
  "$scratch/check" https
)
```

Runtime-confirmed via ref-local.log and ref-https.log on an arm64 Mac
running macOS 26.6.2. The same source passed both checks. This control
uses a different OS build and cannot isolate the effect of any one
framework version.

```text
web-check pid=85556 source=local phase=content-rendered timeout=0 code=0
web-check pid=85579 source=https phase=content-rendered timeout=0 code=0
```

## Deployment and cleanup

A rejected intermediate build introduced a compiler runtime import in
both architectures. Runtime-confirmed via finalAB5.log.

```text
dyld[41223]: symbol not found in flat namespace '___isPlatformVersionAtLeast'
```

The original libraries were restored during diagnosis. The final source
looks up the loaded Foundation error key and preserves the original
failure when it is absent. The build checks both architectures before
installing. The exact earlier objects failed the new import check.
After the final wire version change, the scoped library deployment and
`verify_runtime_artifacts` passed. The final two-copy and Sublime runs
above used the following installed binaries.

| File | SHA-256 |
| --- | --- |
| libmachook.dylib (arm64e) | `e760af4d3c08b54866e232d9463cd9a2fc786674a02797e4e0127660533cd5df` |
| libmachook_arm64.dylib | `d0cb2c1567fff7b49a81233b5ea38e2b77ce0bdc07a341b064056dc1eaf9dcf4` |
| macwsworkspacectl | `f9cb4169a8c472717badc31afbfdecada0b0a18b4c788f242057cc9225df10a3` |
| MacWSHost | `4964e468cc61222462f243752db2141d620f6feac9c90bf53691025751bae449` |

The test processes exited. The three newly imported copies and their
receipts were removed after matching the trial IDs and tree digests.
The four trial documents were checked and removed along with the staging
directory. The pre-existing Sublime installation was preserved. The last
device sample was nominal at 30.09 °C. The CrashReporter check after
04:31:30 found no new reports for the workspace CLI, TextEdit, Sublime,
Host, Safari or WindowServer during the final editor trial. Earlier
04:20 reports for the CLI include the dyld failure above. There was no
sustained performance or battery comparison.
