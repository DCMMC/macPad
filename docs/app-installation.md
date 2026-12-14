# Installing Mac applications on iPad

## 从控制中心安装

1. 从可信来源下载支持 Apple 芯片和当前 macOS 版本的独立应用。优先选择厂商的 ZIP 或未加密 DMG。
2. 在 macPad 控制中心选 **安装应用…**，从“文件”选择安装包，再选 **检查并安装**。一个包里有多个应用时，选择其中一个。共享 ZIP 也可以选 **作为文稿打开**。
3. 看到 **已安装** 后，点 **打开应用**。安装和运行是两个步骤。系统拒绝执行时会保留文件，方便在 Finder 中移走。请勿重复安装或把应用移到系统目录重试。
4. 以后从 **已安装应用** 搜索名称或标识符。重名时查看完整路径。普通应用使用独立窗口，只有欢迎面板时进入完整工作区。
5. 更新前先退出应用，在 macOS Finder 中前往 `/Users/mobile/Applications`，把旧版移到备份文件夹。安装器不会覆盖已有应用。停止工作区之前请保存文稿。

原版 macOS 签名、代码页完整、Apple 芯片版本和满足最低系统版本都不能保证 iPadOS 允许启动。请查看[真机对照](evidence/macpad-app-install-20261215.md)。

## Install from Control Center

Download the standalone Apple silicon or Universal release from a trusted publisher.
Choose **Install App…**, select it in Files and confirm **Check and Install**.
Pick one app if the archive contains several. Choose **Open App** to start it,
or find it later by name or bundle ID in **Installed Apps**. Refresh after
moving a bundle in Finder. Check the path if two apps have the same name.

The importer writes one bundle to `/Users/mobile/Applications`. Quit and move
an old version elsewhere before updating. Existing files are preserved.
Save work before stopping the workspace. The app library lists top-level
bundles in that directory, `/Applications` and `/Users/root/Applications`.
Installed apps can still fail at launch. The library is a file inventory.

| Download | Accepted subset |
| --- | --- |
| .app | Local macOS application bundle with a native main executable |
| ZIP | Unencrypted archive with one or more apps, or a single flat package |
| DMG | Supported unencrypted HFS+ or APFS image with the same payload choices |
| PKG | Flat, offline app-only packages under Applications, including supported component and product archives |

The importer never runs package code, installs drivers or services, creates
Installer receipts, rewrites app signatures or changes system execution
policy. Scripted installers, online components, Intel-only apps, encrypted
executables and main programs requiring newer macOS releases are unsupported.
Use the vendor's compatible standalone download if one exists.

Only use software from trusted sources. Reading Mach-O headers and validating
the main executable's CodeDirectory pages does **not** authenticate the publisher,
verify the whole bundle, or provide macOS Gatekeeper. The kernel can still refuse
execution. A signal alone cannot distinguish a policy rejection from memory
pressure. Preserve the exact device log before diagnosing it.

The installer uses private staging, checks links before creating them, locks
the destination, and publishes by exclusive rename. The current budgets are
8 GiB per archive and extracted tree, 100,000 entries, a 384 MiB main executable
and at least 512 MiB of free space in addition to the import. Allow extra
space for the Files copy, staging and any embedded package. Keep macPad in
the foreground until results appear.

## Build or update a prepared test device

The app component needs the project's Ventura root, a writable mobile home,
Python 3.9+ with the standard compression and XML modules and the packaged
Mach-O helpers. For APFS build the optional standalone reader on the Mac
before packaging or deploying. It uses Apple clang, GNU make as `gmake` and
an iPhoneOS SDK. The script verifies the pinned [7-Zip source](https://github.com/ip7z/7zip/releases/tag/26.06)
and stages the matching source, notices and rebuild instructions together
with the executable. Normal package builds do not download it.

```bash
bash misc/build_app_archive_reader.sh --sdk /path/to/iPhoneOS16.5.sdk
export MACWS_DEVICE='mobile@<device>'
bash misc/device_pipeline.sh --component apps
bash misc/device_pipeline.sh --component libmachook
```

The first deployment updates the Host, hostd, probe and import modules. The
second supplies the AppKit workspace-panel flag and the relocated Sublime
adapter. Reopen applications to load the new libraries. Without the optional
reader the installer can use an existing system reader for formats it supports.

For a non-installing inspection as the ordinary iPad user, run

```bash
python3 -I -B /var/jb/usr/macOS/bin/macws_install_app.py --preview -- /path/to/Example.dmg
```

Use `--select 'relative/path/Example.app'` before `--` if prompted for a choice.
Preview still needs space to decode and inspect the payload. Review
[device results and implementation boundaries](evidence/macpad-app-install-20261215.md)
before claiming support for a new application.
