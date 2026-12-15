# Import integrity and ZIP helper permissions, 2026-12-15

## Which path was exercised

The older workspace has a deployment script, an installed-software signing
script and an on-demand service. Their scope and historical witnesses are
summarized in [project memory](../../AGENTS.md). The Control Center installer
uses the user library and retains the supplied signatures. Its read-only
code-page check is shared with workspace maintenance. The installer never
invokes the signing tools or changes the device's execution policy.

A separate [paired Sublime trial](macpad-app-recovery-20261215.md) recorded
an AMFI rejection of the original 4200 download. In that message, 0x20
corresponds to the Developer ID policy in the [XNU header](https://github.com/apple-oss-distributions/xnu/blob/xnu-8792.81.2/EXTERNAL_HEADERS/coretrust/CTEvaluate.h#L182).
There is no complete preparation history for the copy that opened. The
ZIP repair below applies to missing file permissions only.

## Device comparison

iPad13,6 with iPadOS 16.3.1 (20D67), Ventura 13.4 (22F66), Python 3.9.9.
Used the app-tools and host components of the project pipeline. The active
Host restarted. WindowServer 45775, Dock 46026 and hostd 26600 remained
in place. No workspace or device reboot was involved.

Runtime-confirmed via device-before and acceptance, using the same test
ZIP, SHA-256 `5bd1190a52d3fbed0c9a3031e8fa16d7832b7cc9360a160a97a3bcdfea5db4bf`.
The test used the installed Python modules as mobile in a disposable
library. A small native macOS fixture appeared twice in the ZIP, once as
the main program and once as a helper. Both members had DOS attributes
and no Unix permission metadata. Nothing inside the ZIP was launched.

Before the change the installed-app inspector recorded the missing bit.

```text
{'count': 1, 'kinds': {'xpc': 0, 'extension': 0, 'helper': 1}, 'attention': 1, 'samples': [{'kind': 'helper', 'name': 'Service', 'reason': 'missing-execute-bit'}], 'truncated': False}
Example 0o755 17c09c4000cc57059e68a6734581949d24046d7ff544907a36ea57b13b6ea922
Service 0o644 17c09c4000cc57059e68a6734581949d24046d7ff544907a36ea57b13b6ea922
```

After the change only the helper's owner execute permission differed.

```text
installed True {'main': 'matched', 'launch': 'untested', 'components': {'matched': 1, 'failed': 0, 'unchecked': 0, 'truncated': False, 'samples': []}} 1
{'count': 1, 'kinds': {'xpc': 0, 'extension': 0, 'helper': 1}, 'attention': 0, 'samples': [], 'truncated': False, 'imports': {'checked': 1, 'linked': 1}}
Example 0o755 17c09c4000cc57059e68a6734581949d24046d7ff544907a36ea57b13b6ea922
Service 0o744 17c09c4000cc57059e68a6734581949d24046d7ff544907a36ea57b13b6ea922
```

Two production previews on the iPad returned this same field for the
existing Sublime 4200 and 4215. Both returned `"installed": false`.
The user library was empty before and after. This run checked neither
launch nor the physical picker UI. The Foundation tests exercise the
production summary in both languages.

```json
{"main": "matched", "launch": "untested", "components": {"matched": 4, "failed": 0, "unchecked": 0, "truncated": false, "samples": []}}
```

## Scope and cost

The installer uses the existing component locations and descriptors in
the selected staged app. It limits the inventory to 256 directory entries,
32 component executables and 64 MiB of aggregate component file sizes.
Oversized entries are unchecked. Stable traversal prevents directory order
from changing which helper receives the remaining budget. A directory too
large to order within that budget yields a partial report. This inventory
does not cover arbitrary dylibs, plug-in bundles, scripts or resource seals.

Only matching native tools and declared bundle executables from DOS ZIP
entries with absent Unix modes are eligible for owner execute restoration.
The tests also exercise explicit non-executable permissions, aliases, a
resource containing an image, changed pages, missing coverage and cleanup
on cancellation. A main executable must still pass the original import gate.
An optional component mismatch is reported separately. Reacquire a clean
copy before opening. No extra component hashing runs on ordinary launches.

Runtime-confirmed via ipad_perf, alternating two fresh processes per
implementation, with the same five files from the existing 4200 copy.
Each used the installed verifier or its saved predecessor. The files were
the main program, crash handler, two plugin hosts and update installer.
All samples reported nominal thermal state and 28.29 °C.

```text
before
matched=5/5 seconds=0.114 maxrss=55705600
after
matched=5/5 seconds=0.106 maxrss=14204928
after
matched=5/5 seconds=0.106 maxrss=14188544
before
matched=5/5 seconds=0.114 maxrss=55623680
```

Peak resident memory of the Python process fell from about 53 MiB to
13.5 MiB. Individual reads are capped at 256 KiB. The interval excludes
archive extraction and app launch. The comparison measures the same file
set, while actual new imports also check helpers. It does not establish
an end-to-end installation speedup or a battery-life improvement.

No new .ips files appeared under the checked mobile CrashReporter directory.
The final control probe returned the following status.

```text
protocol=12 rootfs=yes windowserver=yes busy=no startup-retry=no startup-log-bytes=0 phase=就绪 error=
```

## Installed artifacts

The installed Host was compared to its built executable, and the helper
files to the synchronized source. These are SHA-256 digests.

| File | Digest |
| --- | --- |
| MacWSHost | `9d01327aee0be137e1d7a48bc8a2f6291d0933a879b596a395781c59fc5fd819` |
| macws_apps/archive.py | `3864ff26b55134fe2f774317c15be8ad8ef950aa738c0654d796c3bfd1b4135b` |
| macws_apps/install.py | `bae60bfaa08894ec9c853ae33655ba62a18e8a8170e83c2835bb0feb175ed709` |
| macws_apps/components.py | `03511c57599405a728d6a776b76604f85f51ac69efb9afebe8f2908fcedf84cd` |
| macws_apps/inspection.py | `9e5856994f619fa012cbe21a7bbd446bd2596e7ed08801eebe38be54a345e0e6` |
| macws_verify_code_signature.py | `8cd3a0e978f0c37bde40c52dfb3d957d8042518597d22465bba55530be335ba3` |

## Local verification

The local suites ran 884 tests in MacWSBootingGuide and 880 in macPad
with no failures. Each skipped two tests requiring private WeChat and
Office fixtures. Runtime switch audits and native protocol checks passed
in both repositories.
