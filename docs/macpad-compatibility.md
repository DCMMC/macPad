# macPad 原生应用兼容性与验收

目标是让用户从“文件”选择可信的 Mac 安装包，在控制中心完成安装，打开应用和文稿，遇到问题时能自行判断下一步。**当前覆盖了部分独立应用，任意下载的软件均可运行这一目标仍未达到。**

适用范围见[安装说明](app-installation.md)。[安装包测试](evidence/macpad-app-install-20261215.md)与[本轮设备记录](evidence/macpad-compatibility-20261215.md)分别记录导入和运行结果。同版本的厂商原件与设备上预先配置的副本须分别记录来源、路径和主程序 SHA-256。

## 按能力验收

[12 月 26 日 M1 部署与网页服务对照](evidence/macpad-m1-apps-safari-20261226.md)验证了 TextEdit 和预置 Sublime Text 4200 双向编辑中文。两个原厂下载包都保持了主程序原始字节，仍在首个窗口前终止。独立的 macOS WebKit 测试中，即使进程已列出三个框架服务，WebContent 查询仍被系统拒绝。

[M1 导入完整性、文件所有者与原生服务对照](evidence/macpad-import-ownership-20261216.md)记录了原版 Sublime 4200 的 152 个文件逐一匹配后仍被拒绝启动。预置版与系统 TextEdit 已能往返编辑同一份带非英文文件名的导入文稿。原生 Safari、独立 WebKit、应用内置服务和进程内通信分别验收。

[应用包身份、XPC 与真实页面的同机对照](evidence/macpad-app-services-20261216.md)覆盖原厂 MarkEdit、带显式默认选项的 PKG 和一份可分别在包内、包外执行的原生程序。M1 上进程内消息往返成功，应用内置的独立服务未回包。WebKit 在已核对应用身份并挂到窗口后仍无法显示内容。

[原厂 DMG、应用身份和网页服务实测](evidence/macpad-import-content-20261216.md)覆盖了嵌套辅助程序、带重音字符的应用名、备份和恢复、应用间文稿读写。M1 可独立执行 JavaScript 和获取 HTTPS 正文，AppKit 导入 HTML 与 WebKit 加载网页仍分别失败。定位时要核对每个进程实际请求的服务。

[同一应用的两个副本与跨应用读写](evidence/macpad-reopen-runtime-20261216.md)验证了按完整路径重开应用。两个 TextEdit 副本同时运行时，前台和菜单都能切换到指定副本，预置 Sublime 4200 也能读取另一编辑器保存的文稿。原厂 CotEditor 导入后仍遭系统拒绝。Safari 与独立的 macOS WebKit 客户端均未显示网页，HTTPS 对照通过。自检时请分别记录本地网页、HTTPS 连接、在线网页三项结果。

[12 月 16 日的跨应用实测](evidence/macpad-native-document-routing-20261216.md)覆盖了用户应用目录、原生文稿控制器、传统应用委托、默认打开方式和多窗口排序。TextEdit 能读到预置 Sublime 4200 保存的文本，macOS“预览”能打开并缩放 PDF。Safari 虽然显示过网址，网页正文仍为空白。独立 macOS WebKit 客户端也未能渲染本地页或 HTTPS 页。

[安装包、进程复用和服务实测](evidence/macpad-package-service-runtime-20261216.md)增加了三条独立安装路径。使用工作区已有程序制作的双组件 PKG 和 APFS DMG 通过了编辑或缩放检查。原厂 Sublime Text 4200 ZIP 可以安装，启动仍遭系统拒绝。Safari 和独立 macOS WebKit 的同次进程日志均有服务查询拒绝。应用复用要同时核对进程身份、输入端点和窗口记录，退出状态只能由负责本次启动的等待者收取。

[同一会话的命令与启动对照](evidence/macpad-package-service-runtime-20261216.md#guest-command-lookup)发现，用户应用按名称调用系统命令时可能选中 iPadOS 管理工具。用户应用、文稿服务和会话检查现使用 Ventura 命令路径。直接调用 `NSWorkspace` 启动应用仍会失败。检查 `macws_app_runtime.py` 的 `launchservices-open-failed` 和 `launchservices-missing-attribute` 时，传入请求进程的 PID。前者记录特定的启动失败，后者要求同一调用方实际输出属性缺失信息。两者均按日志行计数。

[图形库与应用冷启动对照](evidence/macpad-air-runtime-20261216.md)记录了一次文稿已经送达、窗口仍迟迟不出现的故障。修复共享图像处理链路后，图标服务恢复，预置 Sublime 和通过 ZIP 内 APFS 映像安装的 TextEdit 能互相读写同一文稿。原厂 Bean 在首窗前退出。Safari 和独立 macOS WebKit 仍未显示正文。

维护时先问“哪个跨进程操作没有完成”。Safari、系统设置、Dock 和第三方安装包是复现场景。修复要在共享模块中检验同一能力的正例和反例，再选第二个独立使用者交叉验证。仅有某个版本的特例时，要保留具体适用范围和撤销条件。

| 能力 | 必须同时观察 | 要排除的误判 |
| --- | --- | --- |
| 包导入与身份 | 选中的副本、来源、文件内容、目标 UID 和最终路径 | 同名预装版代替原件，或者解包成功就算能运行 |
| 启动与依赖 | 主程序、实际调用的工具或扩展、服务请求和响应 | 文件存在就算能启动，查到目录记录就算连通 |
| 显示与输入 | 正确窗口的新画面、真实正文、交互导致的内容变化和反馈时间 | 有窗口、空白页仍在刷新、无关扩展存在就算可用 |
| 复用与退出 | 首次启动、关窗、重开、文稿投递、退出后的所有者和资源状态 | 进程存活就算响应成功，丢失回包就重复投递 |
| 资源与恢复 | 同工作量下的 CPU、内存、可见帧、温度，锁屏后停止工作、唤醒可交互 | 不同温度或不同画面做性能对照，后台积压被忽略 |

## 七个阶段的实现与缺口

沿用 iPadOS 内核、原生 arm64、AGX、IOSurface 和 Metal。窗口、输入和电源管理继续由 iPadOS 负责。以下按用户执行一次安装与打开时经过的环节列出。[本次真机记录](evidence/macpad-native-session-20261215.md)包含版本、哈希、用时和失败日志。

| 阶段 | 当前实现 | 仍需验证或扩展 |
| --- | --- | --- |
| 1. 厂商原件 | 从安装包到落盘主程序逐一比对哈希，再看实际启动结果。 | M1 上 Hex Fiend、iTerm2、Moonlight 均未获准执行。不能承诺任意软件可用。 |
| 2. 登录会话与进程 | `macwshostd/Applications/` 共用 UID 501 的偏好设置和临时目录。文稿、重开、回收都核对可执行文件、PID、有效 UID 和进程出生时间。 | 覆盖更多应用的辅助进程、系统睡眠和工作区重建。 |
| 3. 服务和扩展 | `MacWSDesktopServices.h` 统一两条查询路径。`macwsworkspacectl/` 在登记后由新进程核对具体副本及扩展，保留系统设置独立流程。 | Mac 上的 XPC 往返已通过。M1 最初的 GUI 测试包未进入主程序。后续测试包已发出请求，返回 Cocoa 4099。Safari 的两个 WebKit 服务仍被拒绝。 |
| 4. 文件、框架和设备 | `macws_apps/` 检查应用和组件的必需依赖。Host 支持从“文件”选择文稿、指定打开应用和预览副本。继续使用现有 Metal 和音频路径。 | 组件检查有读取上限。动态加载、驱动、设备访问、内容缩略图和媒体处理需实际工作负载。 |
| 5. 安装与维护 | `MacWSHost/Launch/` 和 `maintenance.py` 提供许可确认、私有字体、安装记录、更新确认、移至备份、恢复和运行中保护。 | 可恢复移除保留磁盘占用。仅支持独立应用及其离线包，尚未验收每一步实体触控。 |
| 6. 合并重复适配 | 通用打开流程按路径选择。桌面服务使用相同规则并保留各入口特有行为。 | 已有 JIT、游戏、Catalyst 等专用实现继续保留。迁移前需有同能力消费者和反例。 |
| 7. 陌生样本与回归 | 在原有样本外，新增原厂 VLC ARM64 DMG、已有 Amadine 副本及两款编辑器的[对照记录](evidence/macpad-editor-web-20261215.md)。 | 原厂 VLC 在首窗前被系统拒绝。尚无端到端物理输入、长时稳定性和同画面 M1 Air 性能对照。 |

在已登录的 Apple 芯片 Mac 上用普通账户运行以下命令。第一条构建临时应用，连续两轮通过 NSWorkspace 启动、重开、校验 XPC 回包并核对退出。第二条生成用于 iPad 导入的独立测试包，输出目录须不存在。

```sh
python3 -I -B misc/macws_xpc_probe.py run
python3 -I -B misc/macws_xpc_probe.py build /tmp/WorkspaceProbeTrial
```

需要排查启动和消息投递的区别时，使用同一次构建的项目工具制作独立测试包。只在普通 macOS 用户会话运行。下列操作不联网。

```sh
python3 -I -B misc/macws_xpc_probe.py build /tmp/WorkspaceServiceTrial --control "$CTL"
client="/tmp/WorkspaceServiceTrial/Workspace Service Check.app/Contents/MacOS/macwsworkspacectl"
"$client" verify-probe-loopback
"$client" verify-probe-service
"$client" verify-probe-loopback appkit
"$client" verify-probe-service appkit
"$client" verify-html-import appkit
"$client" verify-web-content appkit
"$client" verify-web-content window
```

`appkit` 会等待同一进程的 AppKit 启动通知。`service-lookup` 仅记录项目自有服务查询返回的错误号。要判断 WebKit 是否遭拒，需在同一次启动中另查对应进程的系统日志。

`CTL` 指向当前构建的 macOS 版 `macwsworkspacectl`。在 iPad 上应先安装这个新生成的测试 ZIP，再用用户应用库内的路径运行。逐项检查退出码。进程内回包应显示 `self`。独立服务应显示另一个进程的 `worker`，同时核对随机请求值、UID、实际服务文件。用 `appkit` 检查启动完成通知，再用 `window` 把同一个视图装入未显示的窗口。两个模式都需要 DOM 交互和快照通过。联网对照使用 `verify-web-network window`。以上结果与 Safari 窗口里实际看到、能操作的网页分开记录。

### 安装后的恢复与重开

验证已运行的应用时，先用 `verify-native-reopen` 记录原生结果，再用 `verify-reopen-application` 测试兼容路径，最后用 `inspect-running-application` 核对前台、菜单与可见窗口。三条命令都接收完整应用路径和目标 PID。仅当原生返回特定的 `-600` 错误且目标进程在请求前已经存在时，兼容层才尝试一次重开。冷启动、新实例、打开文稿和自定义事件仍需独立验收。[复现命令和结果](evidence/macpad-reopen-runtime-20261216.md#same-identifier-different-applications)包含同标识副本的对照。

[同版应用对照与回归](evidence/macpad-app-recovery-20261215.md)记录了两种不同的启动失败。同为信号 9，原版 Sublime 的退出原因是 `9/1`，同次系统日志给出 CT 拒绝。自建测试程序的退出原因是 `9/8`。保留具体 PID 和阶段，不能根据一个代码推断所有拒绝都有同一原因。

对已经进入 AppKit 的用户应用，先等真实窗口或首份窗口状态，再按需发送一次重开请求。文稿仍走单独的投递流程。预置 4200 副本在 UID 501 下五次获得窗口，原件的拒绝仍单列。应用库允许按版本切换、确认从工作区复制和恢复旧版，仍需要用户选择和核对来源。

## 可复现的验收流程

### 1. 在 Mac 仓库根目录运行回归

```sh
python3 -m unittest discover -s misc -p 'test_*.py'
python3 misc/audit_runtime_switches.py
git diff --check
```

记录跳过的测试和原因。对照 `misc/test_chromium_scroll_policy.py`、`misc/test_document_launch.py`、`misc/test_user_app_stop.py` 和 `misc/test_macws_app_matrix.py` 定位对应的回归。设备端使用同一批源码构建的 Host、服务、应用工具和两种架构的 libmachook。

### 2. 在 iPad 检查一组已有应用

在 iPad 的项目目录下以普通用户执行。先确认工作区就绪，温度状态为 `nominal`。以下路径均为 macOS 工作区内的路径。按实际安装情况替换或删去样本。

```sh
bin=/var/jb/usr/macOS/bin
"$bin/macwsthermal"
"$bin/macws_control_probe" status
python3 -I -B misc/macws_app_matrix.py \
  '/System/Applications/TextEdit.app' \
  '/Applications/Visual Studio Code.app' \
  '/System/Applications/Weather.app'
```

每次最多检查 16 个路径。结果中的 `unsupported` 表示发现明确限制，`attention` 表示需要检查，`unavailable` 表示无法完成检查，`unknown` 表示本次未发现明确问题。四种结果都保留 `acceptance=untested`。Mac Catalyst 的部署目标与 macOS 最低版本分开判断。

#### 在控制中心检查当前工作区

在 **系统 → 兼容性自检…** 选择 **仅检查本地**，先验证 UID 501 的用户信息、文件协调读取和六个标准目录，再让独立的 macOS WebKit 进程加载本地页面、点击按钮并验证截图。选择 **包含联网检查** 才会访问 `https://example.com/`。普通 HTTPS 请求要读到预期正文。网页渲染还要核对最终地址、HTTP 200、标题、正文、布局和截图。

新版自检还会让 macOS Core Image 用 Metal 模糊一张测试图，逐像素对照计算结果。旧版服务可能没有这一项。图像通过后，网页和应用交互仍须各自验收。

两次启动自检至少间隔 30 秒。工作区休眠、忙碌或设备温度状态异常时暂停测试。自检不修改应用、不重启工作区。

本次 M1 的用户会话和网络正文通过。两个 macOS WebKit 测试都停在 `last=request`，返回 42，表示收到内容进程终止通知，其中包括未成功启动的情况。124 表示超时。Safari 还需独立验证页面内容和操作。详见[真机记录和复测步骤](evidence/macpad-native-import-session-20261215.md)。

若临时需要查看公开测试页，可在预置 VS Code 中按 ⌘⇧P，选择 `Simple Browser: Show` 后输入 `https://example.com/`。遇到通知暂停提示时，等通知消失后再看正文。[同机验证](evidence/macpad-m1-apps-safari-20261226.md#另测工作区内浏览网页)只覆盖此页及翻页。此设备的 VS Code 以 root 运行，避免在其中登录账号。Safari 仍须单独验收。

桌面图标异常时，显式“修复桌面”会先检查图形库和模糊结果，再检查图标服务进程是否稳定、能否实际渲染系统文稿图标。仅在手动修复中检查图标，不会打开个人文稿。文稿缩略图仍需单独验收。

#### 按能力定位故障

在 iPad 项目目录运行下列检查。进入工作区需要管理员权限，实际测试进程使用 UID 和 GID 501。每一项都在独立进程中执行。脚本会在下一项开始前检查睡眠标记、忙碌状态和温度。无需重启工作区。

```sh
sudo /var/jb/usr/bin/sh misc/macws_session_check.sh
```

命令行脚本在本地自检的基础上增加了虚拟地址预留、脚本执行和富文本导入检查。需要联网时，在命令末尾加 `--network`，再分别用 Foundation 和 macOS WebKit 打开固定的 `https://example.com/`。这些检查不会在应用启动或每帧显示时运行。

| 检查 | 如何读结果 |
| --- | --- |
| `verify-user-session` | 普通及可重入查询应返回相同的用户名、UID、GID 和主目录。文件协调读取须回调一次且字节相符，六个标准目录须归当前用户所有且可写。 |
| `inspect-address-space` | 逐档查看 `mapped` 和 `released`。退出 0 表示采样完成。未触碰预留页，不能据此估算可用物理内存。 |
| `verify-script-engine` | 在独立 JavaScriptCore 上下文里计算并再次修改类型化数组，核对两次结果。 |
| `verify-html-import` | 通过 AppKit 解析固定的离线 HTML，核对实体和中文正文。遇到 Cocoa 4099 时，记录错误中可识别的 Apple 服务名。 |
| `verify-image-filter 16` | 在独立进程检查 128×128 图像的不透明像素数和颜色误差。也可用半径 2 或 8 单独复测。 |
| `verify-web-content` | 在本地页面触发按钮，检查文字变化和快照。 |
| `verify-network` | HTTP 200 且匹配标题和正文才通过。不能由此推断网页已经渲染。 |
| `verify-web-network` | 同时验证页面地址、正文、布局和快照。仍须单独核对应用窗口和用户交互。 |

每项以 `session-check probe=… result=…` 为准。只要有一项失败，整轮返回非零。WebKit 的 `code=0` 只表示回调没有提供错误码。`phase=process-terminated` 即失败。先确认是哪一步失败，再用两个独立消费者复测同一能力。[M1 设备记录](evidence/macpad-editor-web-20261215.md#native-webkit-and-foundation)保留了正例和反例。

### 3. 验证文稿路径、画面和输入

在“文件”新建或选用含唯一标记的测试文本，从控制中心的 **应用 → 打开文稿…** 选择它，或共享给 macPad。用 Finder 在 `/Users/Shared/MacWS Imports` 确认副本所在的 UUID 子目录。把下方示例路径替换为实际副本，再在同一个 iPad 终端执行。

```sh
doc='/Users/Shared/MacWS Imports/<UUID>/sample.txt'
"$bin/macws_control_probe" open-documents --default "$doc"
python3 -I -B misc/macws_app_lifecycle_check.py \
  --app '/System/Applications/TextEdit.app' --document "$doc" --run
```

- 核对默认应用及指定应用。脚本仅在带 `--run` 时发出两次请求。检查 `result=same-pid` 和 `MacWSHostd.log` 中相应的 `result=appkit-accepted`。两次计时包含控制请求和回包，首个请求可能已复用进程。
- 在目标窗口确认唯一标记，输入中文并滚动。切换窗口模式和完整工作区，检查焦点和内容。脚本的 `pixel_check=pending` 需要独立的画面记录。
- 使用默认处理失败的测试文稿，分两次分享。第一次取消，核对没有自动重发。第二次点“选择其他应用…”，核对新选择的应用收到本次分享生成的副本，无额外复制，系统默认打开方式保持不变。
- 仅在文稿已保存且可以中断会话时，停止并重新启动 **macPad 工作区**。确认旧应用的 PID 和接收端点均已退出，再次打开同一文稿并确认内容。无需重启 iPad。

### 4. 按进程核对运行时证据

从自己保存的短日志中截取一次操作，只选目标进程本次生存期的记录。用实际 PID 替换示例值。若服务由另一个进程承载，对那个进程另做一次核对。不能只根据时间接近就合并两个进程的结果。

```sh
python3 -I -B misc/macws_app_runtime.py --pid 123 < launch.log
```

脚本从标准输入识别部分 oslog、`log show --style compact` 和 MacWSHostd.log 记录，输出事件类别和行数。默认不采集日志。最多读取 4 MiB 或 2 万行，单行限制 4096 字节，等待输入最多 10 秒。检查 `truncated`。拒绝、网页进程启动失败、扩展被观察到、窗口就绪和文稿回执分别计数。重试会产生多行，不能用这些行数推算用户点击次数或崩溃次数。无匹配记录也不能推断成功。原始日志和截图可能含私人资料，请勿提交。

对紧凑格式，`services` 仍统计内核的 XPC 查询拒绝。`launchd` 分组仅在提供清单且识别到进程域与请求方一致的记录时出现。其中 `launchd-lookup-failed-3` 表示找不到服务进程，`launchd-lookup-denied-159` 表示日志明确写出了沙盒限制。同一请求可能同时出现在内核和 launchd 日志中，不能把两组相加。

#### 将服务请求与实际文件对应

在 iPad 上以普通用户生成一次清单。应用内的服务、私有框架版本、主程序直接加载的系统框架分别记录所属路径。按需动态加载的框架可用 `--framework` 单独检查。以下两条命令分别对应应用与独立框架。

```sh
umask 077
python3 -I -B misc/macws_app_matrix.py --services /System/Applications/TextEdit.app > editor.json
python3 -I -B misc/macws_app_matrix.py --framework /System/Library/Frameworks/WebKit.framework/Versions/A/WebKit > framework.json
python3 -I -B misc/macws_app_runtime.py --pid 123 --services-from framework.json < launch.log
```

最后一条用实际进程号和同次启动的日志。可同时查询一个应用及多个框架。输出只列计数和从零开始的下标。`app` 对应 `apps[i].services.records[j]`，`framework` 对应独立的 `frameworks[i].records[j]`。`unmatched` 表示清单中找不到该名称，`ambiguous` 表示多个实际路径声明同名服务，均按日志行数计算。顶层与 `services` 内的 `truncated` 分别报告日志和清单截断。服务声明、系统允许启动、收到有效回复、用户能操作要分开验收。

### 5. 逐项进行真机验收

以下四项是额外的抽样验收。每轮还要按上表选择跨应用对照和负例。记录每项的设备、系统和应用版本、工作区模式、开始与结束温度、操作结果及证据。缺少画面或交互证据的项目标为待验，观察到失败时保留原始日志。温度升高时暂停，冷却后再测。

#### macOS Safari 正常浏览网页

1. 在 macPad 控制中心搜索 Safari。若应用列表没有显示，先核对工作区内的实际安装路径，再在搜索框中输入绝对路径。也可在 iPad 端使用 `macws_control_probe launch-path`。当前 `open-web-url` 会转给 VS Code Simple Browser，不能用来验证 Safari。
2. 确认窗口属于 macOS Safari。用 ⌘L 在地址栏分别打开 `https://example.com/` 和 `https://www.apple.com/`。核对最终地址、正文及图片，滚动页面，点开站内链接，再返回和刷新。分别在窗口模式、完整工作区验证。只出现地址栏、空白页、错误页或跳到 iPadOS 浏览器均不通过。
3. 保存包含地址栏与正文的前后画面，核对 WebContent、Networking、GPU 的进程归属和同期崩溃记录。若网络异常，在同网络下用另一台设备打开同一地址作对照。历史问题见 [Safari 进程启动实验](https://github.com/DCMMC/MacWSBootingGuide/blob/9a8dca1f2000b65e0879f39a891ff000173e8018/docs/evidence/settings-system-apps-safari-20260913.md)。新版本须重新取证。

#### macOS Dock 快速动画与单击

在完整工作区启用 Dock 图标放大。分别用触控和触控板快速横扫图标、折返、离开 Dock，随后短按一个未激活的应用，再点桌面空白处。补测短滑后立即单击、切换应用后再次单击。记录点击目标、实际激活窗口、图标与指针恢复原状的时间。

正常悬停应保留放大动画，快速扫动时放大中心跟随输入。一次单击只激活一次目标。手指抬起或真实指针移出后，图标、标签和指针应恢复正常，无滞留放大、拖动或残影。用连续录像对照离开前、离开时及动画结束后的画面，同时检查 Host 可见帧间隔和最长停顿。保留[短滑后点按的回归场景](https://github.com/DCMMC/MacWSBootingGuide/blob/9a8dca1f2000b65e0879f39a891ff000173e8018/docs/evidence/dock-touch-hover-20260920.md)。

#### 系统设置与 M1 MacBook Air 对照

两端使用相同语言、初始面板、相近窗口大小和同一种输入方式，记录系统构建、是否充电和录制帧率。分别测量工作区就绪后首次打开系统设置、退出应用后再次打开、保留进程只关窗再打开。逐次核对 PID，记录实际发生的情况。两端都从 Dock 单击图标开始计时，macPad 控制中心入口另列。

| 录屏时间点 | 判定 |
| --- | --- |
| 点击 | 单击释放的画面，作为共同起点 |
| 图标就绪 | 可见侧栏图标齐全且与条目对应，无占位或错图 |
| 内容就绪 | 预先选定面板的标题、内容和控件完整显示 |
| 可操作 | 点击另一个面板后，选中状态与右侧内容均正确更新，返回也能响应 |

按录屏逐帧计算各项相对点击的耗时，另记切换面板的点击到响应耗时。保留首次原值和每次重复值，列出重复次数、中位数、最慢值及两端差值。标出人工操作等待和系统版本差异。若面板始终空白或点击无响应，报告对应失败，不把窗口出现或控制服务回包当作可操作时间。缺少实测对照时，性能结论保持待定。

#### 从新下载的软件验证通用兼容性

先选定尚未适配的厂商原版，记录下载来源、版本、架构和摘要。按[安装说明](app-installation.md)从“文件”导入，一次只保留一个新样本。轮换测试独立应用、ZIP、DMG、支持的离线平面 PKG（可带应用专用字体），优先选有辅助进程、插件或媒体框架的应用。常规使用流程只允许用户在界面完成，任何额外的逐应用修改、终端操作或人工适配都单列为需干预。

依次记录导入、列表发现、首次打开、核心操作、退出、重开结果。编辑器要保存测试副本并重读，播放器要核对音画、拖动进度和恢复播放。另查重复安装保留旧版、点 ⓘ 不启动应用。按所选样本总数报告直接可用、需干预、失败及未测的数量，保留不支持的格式与架构。仅收到信号 9 时保留原因未定。有限样本仅支持对应版本的结论。

测试结束后退出测试应用，关闭测试网页和采样器。仅清理本次创建且确认未修改的副本。保留用户已有版本和文稿。

## 下一批优先级

1. 优先验证跨进程服务的实际启动和应答，包括网页进程与含嵌套扩展的应用。保留 Dock 动画、系统设置可操作时间及厂商原件复测。同步完成“文件”实际分享、选择其他应用、跨工作区重开和同名副本的真机回归。
2. 按失败阶段汇总样本。区分安装包结构、系统拒绝执行、依赖加载、服务连接和首窗交互。对能复现的共同原因增加模块测试，再验证另一款使用相同能力的应用。
3. 兼容性回归后再比较 macPad 工作区冷启动和热启动。最终性能验收只在设备已冷却且无其他测试负载时进行，记录 Geekbench 版本、CPU 和 GPU 测试项目、温度及同版本 M1 MacBook Air 对照。
