# Installing Mac applications on iPad

## 从控制中心安装

安装成功表示文件已进入应用库。请另点 **打开应用**，检查真实内容和操作。原版 Sublime 4200 的 152 个文件全部匹配后仍遇到系统拒绝，详见[同一安装包的前后对照](evidence/macpad-import-ownership-20261216.md)。

1. 从可信来源下载支持 Apple 芯片和当前 macOS 版本的独立应用。优先选择厂商的 ZIP 或未加密 DMG。
2. 在 macPad 控制中心的 **应用** 页选 **安装应用…**，从“文件”选择安装包，再选 **检查并安装**。一个包里有多个应用时，选择其中一个。共享 ZIP 也可以选 **作为文稿打开**。遇到许可协议时，请阅读条款并自行决定是否同意。取消后不会安装。
3. 看到 **已安装** 后，点 **打开应用**。重复导入时，若安装记录和整个应用目录内容一致，直接点 **打开应用** 即可。核对过程仍需要临时解包空间。
4. 在 **已安装应用** 按名称、版本或标识符搜索。重名时核对完整路径。对于 Sublime Text、VS Code、Steam、Amadine、Word、Excel 和 PowerPoint，如果工作区已有对应应用，用户目录也有同名或同标识符的副本，点控制中心的快捷按钮就能选择要打开的副本。工作区原版排在首位，保留原有启动配置。选择用户副本会按所选路径打开。
5. **更新**前保存文稿并退出应用及其辅助程序。选择同名、同标识符的新包，核对来源和版本，点 **备份并安装**。应用主程序和清单都相同但资源不同的包仍会保留原副本。
6. **移除**时，点应用右侧的 **ⓘ → 移至备份**。需要回退时，直接在 **备份** 里选择旧版。目标位置空闲时点 **恢复**，已有匹配的受管副本时点 **备份并恢复**。文稿和偏好设置会保留。手动复制和旧版安装器留下的应用仍需在 Finder 中管理。

部分离线 PKG 可以包含应用专用字体。应用和字体可以分装成同一个产品内的不同组件，详情见[双组件安装实测](evidence/macpad-package-service-runtime-20261216.md)。纯字体安装包不受支持。字体随对应版本一起备份和恢复，只在这个应用进程中注册。安装器不会执行安装脚本、安装驱动或向系统字体目录写入文件。预览仍然需要临时解包空间。确认导入后，安装器还会尝试在用户主目录补齐缺少的桌面、文稿、下载、影片、音乐和图片文件夹。

离线 PKG 可以明确写出“默认选中且启用”的组件。需要根据条件选择组件或运行脚本的包仍需使用 macOS 安装器。预览可识别更多中英文地区目录及 Base 目录。请核对实际显示的条款。更换安装包或条款版本后要重新确认。

**如何看安装结果**　“代码页一致”表示程序内容与包内记录相符，无法证明发布者身份或保证 iPadOS 允许启动。安装器还会检查常见位置的辅助程序、XPC 服务和扩展。如果提示“不一致”，请先向发布者重新获取完整安装包。标为“未核对”的组件可能超出检查范围或使用了无法识别的格式。

控制中心导入时保留厂商签名，不调用工作区的自动签名工具。带有 Finder 自定义图标标记的包和辅助程序放在多层子目录的包都可以检查。应用名带重音字符时，macPad 会核实两种 Unicode 写法是否指向同一个应用，再读取安装记录。见 [PeaZip 原厂包和带重音字符的应用实测](evidence/macpad-import-content-20261216.md)。

普通的多应用 ZIP 可先列出选项，选定后只解压对应的应用。含符号链接或混合安装内容的包仍可能需要完整解压。选择应用、阅读许可或确认更新期间，如果安装包发生变化，请重新选择文件。解压期间可以打开其他已安装的应用。最后写入时若提示应用库正忙，请稍后重试。[查看两个副本的真机测试](evidence/macpad-reopen-runtime-20261216.md#package-and-document-round-trip)。

ZIP 中若只有一个安装用的 DMG，可以直接选择整个 ZIP。支持未加密的 HFS+ 或 APFS 映像。安装器优先读取 ZIP 内直接提供的应用或安装包。含多个映像时，请先解压，再选择所需的 DMG。临时空间要能容纳映像和解出的内容。[查看真机安装和文稿往返测试](evidence/macpad-air-runtime-20261216.md#installer-and-document-round-trip)。

部分 ZIP 缺少 Unix 权限信息。导入时，macPad 会为符合条件的原生辅助程序补回当前用户的执行权限。原 ZIP 和程序签名保持不变。这个修复不改变系统对 Developer ID 签名的判断。详见[真机对照和检查范围](evidence/macpad-import-integrity-20261215.md)。

安装器也能识别以 `./` 开头的 ZIP 路径、通过原文件名 CRC 校验的 Info-ZIP Unicode 路径，以及部分没有标记 UTF-8 的 Unix ZIP 中文文件名。若预览中的应用名称有乱码，请先核对来源和文件名。详见[两种 ZIP 的预览对照](evidence/macpad-editor-web-20261215.md#zip-name-handling)。

**如果打开失败**，先看提示里的路径。有匹配的本地副本时，点 **选择其他副本…**。用户目录的副本可以直接点选打开。工作区 `/Applications` 下的副本可通过 **复制到我的应用…** 导入，检查来源并确认安装，再单独点 **打开应用**。也可以从 **已安装应用 → ⓘ** 进入复制流程。版本和标识符相同不能证明发布者身份或可用性。若刚更新过，可从失败提示进入 **查看此应用的备份…**。

例如，测试设备上原有 `/Applications/Sublime Text (4200).app`。选中它并复制到用户目录后，打开 `/Users/mobile/Applications/Sublime Text (4200).app`，实测可以输入、撤销、保存，退出后重新打开文稿也能看到修改。原厂同版本的下载件仍被系统拒绝。此流程需要已有可用副本或备份。详见[同版本对照](evidence/macpad-app-recovery-20261215.md)和[保存后重新打开的记录](evidence/macpad-editor-web-20261215.md#edit-save-quit-and-reopen)。

备份位于 `/Users/mobile/.macpad-library`，仍占用储存空间。空间紧张时请先检查可用容量。

点应用右侧的 **ⓘ** 可以检查那个版本的架构、系统要求、运行框架、直接依赖以及常见位置的辅助程序、XPC 服务和扩展。组件数只表示检查到的文件数。检查只读取文件，不启动应用。打开失败时，请同时查看实际错误。收到信号 9 可能有多种原因。单凭这个信号无法确定系统拒绝的原因。

在 **应用 → 打开文稿…** 选取一个文件，点 **用默认应用** 或 **选择打开方式…** 打开副本。编辑后请在工作区中查看保存的文件。原文件保持不变。若提示超时或部分文稿未打开，先查看应用中已打开的窗口，再决定是否重试。详见[跨应用编辑与 PDF 打开记录](evidence/macpad-native-document-routing-20261216.md)。

从“文件”共享文稿时，macPad 会导入一份副本。默认应用打不开时，选择 **选择其他应用…**，再从列表选一个编辑器。声明支持该文件类型的应用优先显示，其他候选项仍可选。只有你选择后才会再次投递。这个选择只针对当前副本，不修改系统默认打开方式。也可以点 **预览** 查看纯文本、图片或 PDF 首页，不会再发一次打开请求。

原版 macOS 签名、代码页完整、Apple 芯片版本和满足最低系统版本都不能保证 iPadOS 允许启动。请查看[真机对照](evidence/macpad-app-install-20261215.md)。

## Install from Control Center

Download the standalone Apple silicon or Universal release from a trusted publisher.
Choose **Install App…**, select it in Files and confirm **Check and Install**.
Pick one app if the archive contains several. Choose **Open App** to start it,
or find it by name, version or bundle ID in **Installed Apps**. Refresh after
moving a bundle in Finder. Check the path if two apps have the same name.

For Sublime Text, VS Code, Steam, Amadine, Word, Excel and PowerPoint,
tap the Control Center shortcut to choose between an existing workspace
app and user copies with the same bundle filename or bundle ID. The
workspace entry appears first and keeps its original launch profile.
Choose a user copy to open that exact path. The [editor trial](evidence/macpad-editor-web-20261215.md#edit-save-quit-and-reopen)
used the previously prepared 4200 copy in the user library.

The importer writes one bundle to `/Users/mobile/Applications`. Save your
work and quit the app and its helpers. Select a new package with the same
bundle name and identifier. Check its source before choosing **Back Up and
Install**. Matching identifiers do not authenticate the publisher.

If launch fails, check the exact path. **Other Copies…** lists local
alternatives with the same declared bundle ID where available. Choose a
user copy to open it. For a workspace bundle under `/Applications`, choose
**Copy to My Apps…** and confirm the normal import. This option is also in
the workspace entry's **ⓘ** sheet. Open the imported copy separately. If its
receipt and contents already match, the installer leaves it in place.
Re-import still needs temporary space.

Choose **ⓘ → Move to Backups** to remove a managed copy. To roll back an
update, open **Backups** and select a version. **Back Up and Restore** saves
the current managed copy before restoring the selected one. When the target
is empty, use **Restore**. Backups in `/Users/mobile/.macpad-library` still
use storage. Documents and preferences stay in place. Use Finder for
older or manually copied apps without a receipt.

Save work before stopping the workspace. The app library lists top-level
bundles in that directory, `/Applications`, `/Users/root/Applications`,
`/System/Applications` and `/System/Applications/Utilities`.
The library also checks the exact Ventura Safari bundle in the mounted
Cryptex. A catalog entry alone says nothing about webpage rendering.
Installed apps can still fail at launch. The library is a file inventory.

| Download | Accepted subset |
| --- | --- |
| .app | Local macOS application bundle with a native main executable |
| ZIP | Unencrypted archive with apps, a single flat package or one supported DMG |
| DMG | Supported unencrypted HFS+ or APFS image with the same payload choices |
| PKG | Offline flat component or product packages with apps under Applications and optional private fonts |

Static choices may explicitly specify `start_selected="true"` and
`start_enabled="true"`. A choice outline must account for all local
components. Conditional selections still need macOS Installer. The
[M1 trial](evidence/macpad-app-services-20261216.md) covers a working
editor package and a vendor DMG that installed but failed to launch.

Review any license presented before installation. Cancelling leaves the
package uninstalled. A change to the package or localized license requires
a fresh decision. No agreement is saved. The importer can read a supported
minimum macOS version condition as data. Preview needs temporary disk space.

An eligible package may include up to 128 single-face OTF or TTF files
directly under Library/Fonts (32 MiB each, 512 MiB combined). A flat product
can ship the fonts separately from the app in a second component. The limits
apply to the whole product. A font-only product is unsupported. Fonts stay
with the private backup of that version. Only the owning app registers
them, using process scope. A confirmed import also checks for missing
standard folders under the user's home and tries to create them.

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

During import the installer checks up to 32 helpers, XPC services, plugins and app
extensions across 256 directory entries. It budgets 64 MiB of component
file sizes. A mismatch means the bytes differ from the stored page hashes.
Get a fresh copy before opening it. Unsupported or over-budget components
remain unchecked. The inspector can also skip a directory that exceeds the
remaining entry budget. A partial scan is labeled explicitly.

The same limits cover tools in nested helper directories and
`Contents/SharedSupport/bin`. ZIP imports keep ordinary non-executable
`._` files inside the chosen bundle as data. The installer does not apply
their extended attributes or import the separate `__MACOSX` tree. If a
previous import omitted files, the two trees differ. Save your work and
use the library's backup action before a fresh install. The installer
preserves Finder's empty custom-icon marker at the root of an app. If a
file provider and LaunchServices spell an accented name differently,
macPad checks the directory identity before using a receipt.
See the [import and restore trial](evidence/macpad-import-content-20261216.md).

For a plain ZIP containing several apps, choose an app before extraction.
Only the selected app is extracted. Links or mixed package contents can
still require space for a full extraction. If the archive changes during
selection, license review or update confirmation, choose the file again.
You can open other installed apps during extraction. If the library is
busy during the final move, retry once the other operation finishes.
See the [two-copy trial](evidence/macpad-reopen-runtime-20261216.md#package-and-document-round-trip).

Direct apps or packages in a ZIP take precedence over disk images. If the
ZIP wraps one supported DMG, select the ZIP itself. The installer reads
one image layer and offers the same app choices and license review as a
direct DMG. The wrapper, image contents and optional package payload share
expansion limits. Allow temporary space for the image and the extracted
files. See the [on-device trial](evidence/macpad-air-runtime-20261216.md#installer-and-document-round-trip).

If a DOS ZIP member lacks Unix mode metadata, the importer can restore
owner execute permission on a matching native helper in the staged copy.
Explicit helper permissions stay intact. The original ZIP and signatures
are unchanged. See the [device comparison](evidence/macpad-import-integrity-20261215.md).

ZIP paths can start with `./`. The importer also recognizes valid UTF-8
names in Unix ZIPs missing the encoding flag. If a name looks garbled in
the preview, check the source and filename before installing. See the
[ZIP preview comparison](evidence/macpad-editor-web-20261215.md#zip-name-handling).

The installer uses private staging, checks links before creating them, locks
the destination, and publishes by exclusive rename. The current budgets are
8 GiB per archive and extracted tree, 100,000 entries, a 384 MiB main executable
and at least 512 MiB of free space in addition to the import. Allow extra
space for the Files copy, staging and any embedded package. Keep macPad in
the foreground until results appear.

## Check an installed app or open a document

Use **ⓘ** on a specific row for a read-only report. This checks the native
main image, the workspace version and bounded direct imports. Missing
in-bundle files and unresolved paths have separate labels. The report also inspects common locations for
helpers, XPC services, app extensions and login items, including physical
framework versions. It visits up to 256 entries and 32 components, with up
to three examples. It does not follow aliases. A loose tool must have a
recognized executable header. A count of zero does not exclude other code.
For user and local applications, child images share a budget of 256 local
dependency probes. Unknown inherited paths remain inconclusive. Only a real
request can exercise a service, dynamic load or execution policy.
See the [compatibility checks](macpad-compatibility.md).
Mac Catalyst deployment versions and macOS minima use different numbering.

In **Apps → Open Document…**, select a file in Files. Choose **Use Default
App** or **Open With…**. Edits apply to the workspace copy. Check the
saved file after closing and reopening it. After a timeout or partial
failure, check the open windows before retrying. See the
[editor and PDF results](evidence/macpad-native-document-routing-20261216.md).

For one mobile-owned file in MacWS Imports, a new generic system document
handler opens in the mobile session so a save can stay readable by other
user apps. Fixed shortcuts and running instances keep their original
accounts. This does not change ownership of earlier documents.

If the default handler fails after sharing a document from Files, select
**Open With…** to choose an app for the imported copy. The library lists
all candidates, ranking declared file types and their families first.
An app can still decline the document. This
choice leaves the original and the system default association unchanged.

**Preview** reads the existing imported copy on iPadOS. It supports a first
PDF page or image up to 16 MiB and plain text up to 256 KiB. This action
does not send the file to another app or change its default handler.

See the [device matrix and test commands](evidence/macpad-native-session-20261215.md)
for the difference between a catalog entry, a launch and a confirmed document.

The [M1 package and service trials](evidence/macpad-package-service-runtime-20261216.md)
compare an original editor ZIP with a split PKG and an APFS DMG built from
existing workspace apps. The editor's original download still failed to launch.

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
bash misc/device_pipeline.sh --component hooks-only
bash misc/device_pipeline.sh --component catalog
bash misc/device_pipeline.sh --component shaders
bash misc/device_pipeline.sh --component apps
```

These steps update both hook slices, the guest catalog utility, Metal routes and the
Host, hostd, probe and app modules. Reopen apps to load the new libraries. Without the optional
reader the installer can use an existing system reader for formats it supports.

For a deployment that needs both HFS+ and APFS, add `--require-dmg` to
`--component apps`, `app-tools`, `runtime` or `full`. The pipeline uses
`APP_ARCHIVE_READER` for a complete local build, otherwise it checks
`tmp/macws-archive-reader` and the installed reader. To build from a
local source archive instead, set `MACWS_7ZIP_SOURCE` to the pinned
`7zip-26.06.tar.gz`. Use only one of these two variables. The pipeline
does not download a missing dependency. A full reinstall can reuse a
packaged reader only with the matching source, notices and rebuild script.

For a non-installing inspection as the ordinary iPad user, run

```bash
python3 -I -B /var/jb/usr/macOS/bin/macws_install_app.py --preview -- /path/to/Example.dmg
```

Use `--select 'relative/path/Example.app'` before `--` if prompted for a choice.
Preview still needs space to decode and inspect the payload. Review
[device results and implementation boundaries](evidence/macpad-app-install-20261215.md)
before claiming support for a new application.
