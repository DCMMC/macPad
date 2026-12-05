# Counter-Strike 2 MacPad launch investigation (2026-12-06)

Target: iPad14,5 (M2, 16 GiB class), iPadOS 16.0 / 20A8372 and a
macOS Ventura 13.4 / 22F66 MacPad chroot. The device has a Dopamine
`jbctl` link and had approximately 883 GiB available. Scope was the
local MacPad workspace.

## Steam library and execution evidence

The installed App 730 manifest reported `name = Counter-Strike 2`,
`buildid = 27045800`, `SizeOnDisk = 69135552840` and
`BetaKey = csgo_legacy`. The content directory contained game data and
signature files, but neither the Windows `game/bin/win64/cs2.exe` nor a
Linux `cs2` executable was present in the installed tree. The only game
launch executable found was `csgo_legacy_app_osx64`, the legacy-branch
bootstrap, with the following identity:

```text
Mach-O magic=0xfeedfacf cputype=0x01000007 filetype=2
LC_UUID=53e7fb70-3075-380e-8be3-5677e1a298e4
SHA-256=30d62aa7d2d993da338dc465459320dac6b9bca81006ad4d5b033947d209a90e
```

The Steam game process log recorded repeated failed launches of this
bootstrap. The console log showed the same App 730 action reaching process
creation and failing:

```text
[2026-12-04 20:49:10] GameAction [AppID 730, ActionID 2] : LaunchApp continues with user response "CreatingProcess"
[2026-12-04 20:49:10] GameAction [AppID 730, ActionID 2] : LaunchApp failed with AppError_46 with "OS Error 0"
```

A fresh MacPad `launchdchrootexec` control ran `arch -arm64 /usr/bin/uname -m`
and printed `iPad14,5` with status 0. The x86_64 control returned status 1:

```text
arch: posix_spawnp: /usr/bin/uname: Bad CPU type in executable
```

The same test targeting the on-disk Intel legacy bootstrap returned
`Bad CPU type in executable` and status 1. This is a process creation
failure. See the [earlier translated-task kernel investigation](ipad14-5-ios16-rosetta-7dtd-20260925.md)
for the independent Rosetta AOT and exec tests.

## Local compatibility options

Valve's shipping CS2 platforms are Windows and SteamOS/Linux. An App 730
display name, installed content size, or legacy bootstrap is insufficient
to identify a runnable CS2 installation.
[Valve Steam listing](https://store.steampowered.com/app/730/CounterStrike2/)

The standalone ARM64 MetalSharp Wine 12.0 package is a candidate for a
source port. A read-only ZIP range inspection of the published arm64
release found these platform-1 (macOS) `LC_BUILD_VERSION` minimums:

| Image | UUID | Minimum macOS |
|---|---|---|
| `wine` | `7a6cb31f-d47d-36bb-af51-842f3624d2fb` | 15.0 |
| `wineserver` | `3ce489e0-c2d5-38bf-b077-dcea00307e05` | 15.0 |
| `ntdll.so` | `4bd14b8d-3097-33ba-b7c5-21ba91cddc5c` | 15.0 |
| `winemac.so` | `24075a40-7dc8-3342-adb9-f94e39de3809` | 15.0 |
| `winemetal.so` | `a2af30a2-ba00-3c40-b7f2-2b2a9d816bd2` | 15.0 |

GitHub's release metadata reports SHA-256
`ee8077e267d49e2d3cd55ef7dbf9225d1880d4c7bc02fc38316de4a32102058b`
for the whole asset. This metadata-only inspection did not hash the full
asset or execute its code. Its published build procedure also uses a
macOS 15 SDK to check the payload dependencies. An older build named by a
Ventura media player's optional-engine manifest, MetalSharp Wine 6.0,
also explicitly requires macOS 15 in its own release notes.
[MetalSharp 12.0 release](https://github.com/metalsharp/MetalSharp-Wine/releases/tag/v12.0)
· [Build requirements](https://github.com/metalsharp/MetalSharp-Wine/blob/v12.0/docs/BUILDING.md)
· [MetalSharp 6.0 release](https://github.com/metalsharp/MetalSharp-Wine/releases/tag/v6.0)

Other examined packages have higher floors. The CrossOver ARM64 Preview
announcement specifies macOS 26.5 for its FEX components and uses the
Intel/Rosetta path on older macOS. Mach9 v0.5.0 pins macOS 27.0 and ties the
floor to its loader's 8 GiB page-zero layout. The Protium release requires
macOS 27. These observations establish the limits of the inspected
packages. A source-level Ventura/iPadOS port remains untested.
[CrossOver ARM64 Preview](https://www.codeweavers.com/blog/mjohnson/2026/7/31/crossover-preview-the-right-to-bear-arm64-on-mac)
· [Mach9 build profile](https://github.com/athei/mach9/blob/v0.5.0/bin/lib/profile.sh)
· [Protium requirements](https://github.com/0xLeathery/protium#install)

## Acceptance status

The [native host follow-up](ipad14-5-cs2-native-20261206/README.md) records an
on-device x86-64 ELF pass, execution of Valve's Linux launcher, and the
separate Metal shader and full-depot installation blockers.

The MacPad session did not start CS2. No frame, input delivery, or
in-match timing was measured. This investigation left the Steam library and
device runtime in place. A future local compatibility port needs a stable
64-bit Windows test program through ARM64 Wine/FEX on this exact chroot,
followed by a complete Direct3D 11 hardware-rendered frame through MacPad.
Those are the prerequisites for a meaningful full-game install and an
offline practice-map check of rendering and relative mouse/keyboard input.
