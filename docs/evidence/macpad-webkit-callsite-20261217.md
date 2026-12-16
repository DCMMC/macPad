# Native WebKit constructor trace and signing-tool audit

December 16–17, 2026. M1 iPad13,6, iPadOS 16.3.1 / 20D67,
Ventura 13.4 / 22F66. The investigation used the installed
project-owned macwsworkspacectl. It did not open personal documents.
Neither original application admission nor Safari page rendering passed
acceptance in this run.

## Signing identity

Source-confirmed via sign_installed.sh and autosignd/main.c. The repository
tools use ad-hoc signatures and Dopamine trustcache registration. The
script's signing calls are at layout/usr/macOS/bin/sign_installed.sh
lines 333, 338 and 341. Its registration call is at line 359.
autosignd/main.c names its signing function adhoc_sign at line 232.
Neither implementation selects an Apple Development identity or consumes
a provisioning profile.

A limited read-only search in the two project trees found no separate
developer-account signing flow. The Mac's default code-signing identity
query reported the following.

```text
0 valid identities found
```

This does not establish that the user lacks a certificate, an account,
another keychain or a separate signing tool. The tool's name or path was
requested. No private key was read, exported or imported, and no signing
or trust modification was performed in this investigation.

Apple's [provisioning profile explanation](https://developer.apple.com/documentation/technotes/tn3125-inside-code-signing-provisioning-profiles)
describes authorization for the signer, app, devices, validity interval
and entitlements. A developer certificate and an ad-hoc CodeDirectory are
different inputs. Preserve this distinction when recording a future
account-signing trial.

## Installed image identities

Runtime-confirmed via image list in lldb3.log, lldb4.log and lldb5.log.
The two framework UUIDs also match the local Ventura cache used for the
offline disassembly.

| Image | UUID |
| --- | --- |
| macOS WebKit | 72317905-49DA-3A07-A8C1-D93B91F653CB |
| macOS libxpc | F3F19227-FF8F-389C-A094-6F4C16E458AF |
| libmachook_arm64.dylib | C1862A92-A957-3294-8AC8-56FE43D1BF99 |

The installed CLI SHA-256 was
`2a9ece7fdcb6f8612d54ffac9398125cd7146f974b52729b1c23fcb45e7552fd`.
The installed arm64 hook SHA-256 was
`e304e73952e24f7280eff1764aae86b4cd8c89270e175408bdf61f5b963e5fc4`.

## From the HTML request to bundle activation

Use a fresh UID 501 process and the existing window-attached offline
WebKit check. The late-initialization hold and normal LLDB software
breakpoints affect only this diagnostic process. They do not change
service arguments, execution policy, framework code paths or replies.
Debugger timing is unsuitable for a latency measurement.

Runtime-confirmed via lldb3.log, PID 65179. The initial pending breakpoint
resolved when WebKit loaded. The main-thread call stack was

```text
WebKit::ProcessLauncher::launchProcess()
WebKit::ProcessLauncher::ProcessLauncher(...) + 160
WebKit::AuxiliaryProcessProxy::connect() + 112
WebKit::WebProcessProxy::create(...) + 264
WebKit::WebProcessPool::createNewWebProcess(...) + 104
WebKit::WebProcessPool::processForRegistrableDomain(...) + 844
WebKit::WebPageProxy::launchProcess(...) + 320
WebKit::WebPageProxy::loadData(...)
```

RE-confirmed via WebKit UUID above, ProcessLauncher::launchProcess
at unslid 0x1a10bf72c, and lldb3.log at slide 0x1bdd8000. The relevant
instructions select the bundle service and call the bundle constructor.
The subsequent API supplies a one-shot instance.

```text
0x1bce977dc <+176>: mov x0, x22
0x1bce977e0 <+180>: mov x1, #0x0
0x1bce977e4 <+184>: bl 0x1bd86d328 ; symbol stub for: xpc_connection_create
0x1bce97810 <+228>: bl 0x1bd86d3d8 ; symbol stub for: xpc_connection_set_oneshot_instance
```

Runtime-confirmed via lldb4.log, PID 66411. At the public constructor
entry, the name and target queue were

```text
lr = 0x00000001bce977e8 WebKit::ProcessLauncher::launchProcess() + 188
x0 = 0x00000001bd8ad8f7 "com.apple.WebKit.WebContent"
x1 = 0x0000000000000000
#### XPC-NAME xpc_service 'com.apple.WebKit.WebContent'
System Policy: macwsworkspacectl(66411) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
```

## Following the installed compatibility hook

The public libxpc entry has a project-installed trampoline. Static
source inspection alone cannot establish which implementation actually
received the request. Runtime-confirmed via lldb5.log, PID 66998.
Two instruction steps from the entry reached the following address.

```text
0x0000000100bc2298 libmachook_arm64.dylib`hooked_xpc_connection_create
Address: libmachook_arm64.dylib[0x0000000000082298]
```

After that wrapper, a breakpoint in the original libxpc internal
constructor captured

```text
pc = 0x000000019bf28ef8 libxpc.dylib`_xpc_connection_create
lr = 0x000000019bf188d4 libxpc.dylib`xpc_connection_create + 40
x0 = 0x0000000000000000
x1 = 0x00000001bd8ad8f7 "com.apple.WebKit.WebContent"
x2 = 0x0000000000000000
System Policy: macwsworkspacectl(66998) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
```

RE-confirmed via libxpc UUID above, public xpc_connection_create
at unslid 0x1801408ac. The original constructor moves the caller's queue
to x2 and name to x1, sets w0 from whether the name is NULL, then calls
the internal constructor. The captured arguments match this case.
The WebContent request did not change name or become a Mach-service
constructor request at this wrapper boundary. This agrees with the
final passthrough in libmachook/Metal_hooks.x:24398 and the exact-name
desktop service table. It does not establish successful XPC activation.

In both of these lifetimes the debugger detached before the ordinary
WebKit check reported

```text
web-progress source=local last=request status=0
web-check source=local phase=process-terminated timeout=0 code=0
```

The records above omit the PID in these final two lines for comparison.
They do not mean success. An independent ordinary run, without the
debugger, also terminated at request. Its Foundation network control
reported

```text
network-check pid=64346 phase=content-matched status=200 bytes=577 timeout=0 code=0
```

The current trace establishes the entry path and the rejection after
the wrapper. It does not identify the precise system authorization
decision behind that rejection. Do not attribute it to the retired
Gigacage experiment, a download, a specific developer certificate,
the nil queue or an ordinary AppKit window setup without further
evidence. The previous visible Safari trials remain recorded in
[the M1 import and service evidence](macpad-import-ownership-20261216.md).

## Activation return

Runtime-confirmed via lldb6.log, PID 67608, and its filtered kernel log.
After the same WebKit launcher entered, a breakpoint caught the slow
lookup on the main thread. The stack was

```text
_xpc_connection_bootstrap_look_up_slow
_xpc_connection_init + 1004
_xpc_connection_activate_if_needed + 296
xpc_connection_resume + 92
WebKit::ProcessLauncher::launchProcess() + 2292
```

The debugger stepped out of that function without changing registers
or forcing a return. It stopped immediately at the call's return site.

```text
pc = 0x000000019bf190e4 libxpc.dylib`_xpc_connection_init + 1004
w0 = 0x0000009f
System Policy: macwsworkspacectl(67608) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
```

The return site is unslid 0x1801410e4 in the libxpc image above.
The value is recorded as a raw result. It has not been established as a
POSIX errno, bootstrap constant, or the application-scoped fixture's
earlier lookup error 3. The ordinary check again reported termination
at request after the debugger detached. No DOM or snapshot completed.

## Trial limits

The user requested an attempt ceiling of 10,000 for the resumed work.
This is an upper limit, not a requirement to repeat an unchanged failing
launch. No unattended retry loop was installed. The first two attach
attempts did not reach the debugger because the diagnostic waiter was
abandoned before its late hold. A separate foreground late-hold check
expired under its timeout. The next four sessions captured the stack,
constructors and activation return above. The independent ordinary run
is separate.
Each launched diagnostic was bounded, and temporary observers were
checked before cleanup.

The late hold is useful only in the process being debugged. A background
sudo invocation must be noninteractive, and the launcher must start from
a directory that exists inside the guest. Do not leave a stopped
process as a substitute for a captured stack.

The source changes in this run are limited to this evidence file and
the corresponding project-memory entry. The memory contract passed all
12 tests in each repository. No runtime artifact was replaced. The
workspace retained WindowServer PID 45775. The prepared editor kept its
previous main-image digest. At cleanup the workspace was ready, thermal
state was nominal and reported battery temperature was 34.89 °C. The
temporary processes had exited and the diagnostic directory was removed.
