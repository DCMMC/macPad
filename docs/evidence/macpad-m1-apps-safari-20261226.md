# M1 上的 macPad 更新、应用导入与 Safari 验证

2026 年 12 月 26 日在 iPad13,6、iPadOS 16.3.1（20D67）、Ventura 13.4（22F66）上测试。**这台设备能运行部分 Mac 应用。导入成功不能保证首次运行。Safari 16.5 的网页显示仍未通过。**

## 更新与回退材料

从 macPad 的 `ccb38ba` 构建，随后单独更新控制中心的自检提示。更新前后的包版本号都是 0.3.4。通过 SSH 使用已配置的密钥，在新建的产品源码目录编译，保留原有的 Guide 工作树。升级前单独归档了 203 个文件或链接，并校验了常规文件摘要。旧目录里的历史安装包不能代表所有运行文件。

Runtime-confirmed via `install.log` and `configure.log`

```text
[ERROR] Refusing to replace Settings vnode path: /var/mnt/rootfs/private/var/mnt/rootfs/System
Synchronized package runtime into the mounted macOS rootfs.
Status: install ok installed
Version: 0.3.4
```

第一次配置遇到旧目录。核对冲突路径后，确认只有五级空目录，末端为 `Library/ExtensionKit/Extensions/Appearance.appex`，没有文件、链接或挂载点。将整棵空树改名保留在同一父目录，重新执行包配置。保留了安装器拒绝覆盖现有路径的检查。未重启 iPad 或 SpringBoard。

| 项目 | 更新前 | 更新后 |
| --- | --- | --- |
| 控制中心主程序 SHA-256 前 16 位 | `e677123a6db2f8b6` | 首包 `18e9f5270c6c172c`，自检提示更新后 `5f74c3f5c64ebab2` |
| macwshostd | PID 36325，`361e376475a00f7d` | PID 58969，`9aa4b60ca33e773f` |
| macwsworkspacectl | `2a9ece7fdcb6f861` | `55ecc4b73b19e384` |
| WindowServer | PID 39939 | PID 59789 |
| 磁盘上的 MacWSWindowing | `bc9db9d8590d09cf` | `7cf593cb42277ab3` |

Runtime-confirmed via `macws_control_probe` and `macws_final_composite.state`

```text
windowing ready=yes abi=1 pid=1219 capabilities=0x7f
protocol=12 rootfs=yes windowserver=yes busy=no startup-retry=no startup-log-bytes=0 phase=就绪 error=
state=ready
producer=59789
sequence=2760
updated=1798220559.318756
reason=validated-final-composite
```

控制中心换到 PID 66488 后，同一 WindowServer 的序号从 2564 增至 2610，再到 2760。实际 Metal 输出显示了再次打开的中文文稿。窗口协议握手来自原有的 SpringBoard 进程，磁盘上的新组件需下次 SpringBoard 正常重启后加载。

| SHA-256 | 用途 |
| --- | --- |
| `caf8afcd1d9bba3d91ee1199be1440d2955dede1c48950dfb61e788a9f4b9f19` | 完整安装使用的首包 |
| `d48c6bf0d7bae617f7899481c899ed8949fa49aec2f96f3c4391331d56d87826` | 含自检提示的最终重建包，已校验，未二次整包安装 |

最终包通过项目的选择器和产物检查。解包后 `macwshostd`、`MacWSWindowing.dylib` 和 `macwsworkspacectl` 与设备使用的文件完全一致。控制中心两个构建的 UUID 都是 `027C4E53-F9D5-3A39-B97E-A0E24B81B084`。逐一比较 25 个有文件内容的 Mach-O 节，全部相同。496 个差异字节中，50 个位于 25 条 `N_OSO` 的时间戳字段，446 个位于 `LC_CODE_SIGNATURE` 指定的区域。

## 真实安装与首次运行

在 UID 501 下使用产品导入器预览、安装、按回执检查。使用控制服务按完整路径打开，保留源程序本身的签名。三种来源的主程序均与源文件逐字节相同。DMG 比较使用数据分支，排除 HFS 附加流。

| 样本 | 导入后主程序 SHA-256 前 16 位 | 运行和操作 |
| --- | --- | --- |
| 设备已有的 Ventura TextEdit 1.18，复制到用户应用目录 | `e5f4de51484f7c2f` | 实际窗口、中文输入、保存、退出及重开通过 |
| [Hex Fiend 2.18.1 原厂 DMG](https://github.com/HexFiend/HexFiend/releases/tag/v2.18.1) | `345df9c80a79161b` | PID 60353 首个窗口前被执行策略拒绝 |
| [Sublime Text 4200 原厂 ZIP](https://download.sublimetext.com/sublime_text_build_4200_mac.zip) | `6242c84b9f09357b` | PID 60358 首个窗口前退出。同次唯一启动的完整路径有签名策略拒绝记录 |
| 原有的 Sublime Text (4200).app | `3e4c64224623bd8a` | 原地使用，编辑、保存和跨应用读取通过。两个插件进程均可见 |

Runtime-confirmed via `MacWSHostd.log` and the filtered system log

```text
1798217919.908 launch-app early-exit pid=60353 status=9 namespace=9 code=8 flags=0 stage=window
1798217920.136 launch-app early-exit pid=60358 status=9 namespace=9 code=1 flags=0x40 stage=window
2026-12-26 00:58:39.953 E  kernel[0:4852ff] (Sandbox) Sandbox: hook..execve() killing com.ridiculousfish.HexFiend[pid=60353, uid=501]: (err=1) failed to apply exec policy
2026-12-26 00:58:40.181 Df kernel[0:48530c] (AppleMobileFileIntegrity) AMFI: '/Users/mobile/Applications/Sublime Text.app/Contents/MacOS/sublime_text': unsuitable CT policy 0x20 for this platform/device, rejecting signature.
```

AMFI 这一行只包含路径。不要根据退出码 9/1 推断其他应用的具体原因。

TextEdit PID 60291 窗口 30 收到真实 AppInput 键盘事件，保存 `macpad 1226 文稿保存成功`。磁盘文件 SHA-256 为 `2dc442b1a1452f96cc72a7d41ac838fe51753786dcc6e6a2a24e9c1f8ad07a21`。预置 Sublime PID 60607 窗口 37 显示该文本，随后保存 `macpad 1226 跨应用重开`，SHA-256 为 `e232cb592c1807f24b071448eaf341e890d44e4d9996b8392f462d6953315ba7`。新启动的 TextEdit PID 60967 和 66533 都显示了第二段文字。清理后预置 Sublime PID 66995 窗口 96 也显示了同一内容，父程序摘要保持不变。

## Safari 与网络对照

Runtime-confirmed via `baseline.log` and `upgraded.log`. 从同一个就绪桌面条件出发，每项使用新的 UID 501 进程，运行 `misc/macws_session_check.sh --network`。

```text
web-check pid=53628 source=local phase=process-terminated timeout=0 code=0
network-check pid=53642 phase=content-matched status=200 bytes=577 timeout=0 code=0
web-check pid=53652 source=https phase=process-terminated timeout=0 code=0
web-progress pid=60221 source=local last=request status=0
web-check pid=60221 source=local phase=process-terminated timeout=0 code=0
network-check pid=60232 phase=content-matched status=200 bytes=577 timeout=0 code=0
web-progress pid=60245 source=https last=request status=0
web-check pid=60245 source=https phase=process-terminated timeout=0 code=0
```

登录、独立 JavaScriptCore 和图像模糊通过。HTML 富文本导入另报 NSCocoaErrorDomain 4099，指向 TextKit agent。WebKit 两次退出码均为 42。该值代表收到内容进程终止回调，不能断言服务曾成功启动。参见 [Apple 对回调的说明](https://developer.apple.com/documentation/webkit/wknavigationdelegate/webviewwebcontentprocessdidterminate%28_%3A%29)。

实际 Safari 使用单独样本。PID 61097 通过 macPad 接收本地 HTML 和指向 `https://example.com/` 的 webloc。地址栏显示了网址，Metal 输出中没有正文，离线按钮和脚本结果也没有出现。普通用户另启 Safari PID 62225 时观察到一次信号 11，未找到对应的新崩溃报告。第二次调试运行 PID 62638 报告网页重新载入，手动退出状态为 0。没有证据能把信号 11 归因于下述服务错误。

Runtime-confirmed via `s-lldb2.log`, `sfwindow.log` and `sfull.log`. Safari 主程序 UUID 为 `04F8EDA2-840F-32A6-811C-90D229EFAD79`，WebKit 为 `72317905-49DA-3A07-A8C1-D93B91F653CB`。

```text
2026-12-26 01:03:30.815 E  kernel[0:485f6c] (Sandbox) System Policy: Safari(61097) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
2026-12-26 01:03:31.100 E  kernel[0:485f6c] (Sandbox) System Policy: Safari(61097) deny(1) mach-lookup com.apple.WebKit.Networking (xpc)
2026-12-26 01:03:33.823 Df launchd[1:485f6c] [pid/61097 [Safari]:] failed lookup: name = com.apple.Safari.SandboxBroker, requestor = Safari[61097], error = 3: No such process
2026-12-26 01:17:15.976 Df launchd[1:488164] [pid/62638 [Safari]:] failed lookup: name = com.apple.Safari.SandboxBroker, requestor = Safari[62638], error = 3: No such process
```

原生 LaunchServices 目录里已经有 Safari 的实际 Cryptex 路径。另做一次 `NSWorkspace` 冷启动时，应用尚未进入网页测试。Runtime-confirmed via `nsopen.log`

```text
application-check caller=63006 uid=501 phase=failed
application-error depth=0 domain=NSCocoaErrorDomain code=256
application-error depth=1 domain=RBSRequestErrorDomain code=5
application-error depth=2 domain=RBSAssertionErrorDomain code=2
```

## 服务是否已登记与能否应答

开发 Mac 上，项目自带的回显服务连续两轮各收到两次回复，并各观察到一次服务退出。在 iPad 上使用相同类型的应用内置服务。先通过正常的用户应用注册流程，再在不同进程中验证。下列记录来自 `mac-svc.log` 和 `control.log`。

```text
{"generation": 1, "teardown": "observed"}
{"generation": 2, "teardown": "observed"}
loopback-check pid=61775 phase=reply self=61775 code=0 cocoa=0
service-lookup pid=61783 error=3
service-check pid=61783 phase=error worker=0 code=4099 cocoa=1
web-app pid=61786 uid=501 identity=matched launched=1 attached=1
web-check pid=61786 source=local phase=process-terminated timeout=0 code=0
web-check pid=61790 source=https phase=process-terminated timeout=0 code=0
```

进程内往返成功。内置回显服务没有回包。离线和在线网页都没显示。另用一次性测试程序，保持回显客户端、服务和用户身份相同，仅改变提供给系统的应用位置。用新进程在请求前观察其服务清单。默认情况和工作区内的路径都返回 3。使用设备上的实际路径后，能看到登记项，仍未收到回显。

Runtime-confirmed via `pair-control.log`, `pair-guest.log`, `pair-physical.log` and the filtered system log

```text
service-lookup pid=64885 error=3
service-lookup pid=64910 error=3
service-check pid=64939 phase=error worker=0 code=4097 cocoa=1
2026-12-26 01:29:16.675 Df launchd[1:489f4b] xpcproxy.64961 sent an invalid request
2026-12-26 01:29:16.676 E  kernel[0:48a545] (Sandbox) System Policy: xpcproxy(64961) deny(1) process-exec* /private/var/mnt/rootfs/Users/mobile/Applications/Workspace Service Pair.app/Contents/XPCServices/ProbeEcho.xpc/Contents/MacOS/ProbeEcho
```

这次执行拒绝的对象为测试用的 ProbeEcho。Safari 的服务查询单独取证。

## 原生 WebKit 对照与修复边界

在独立测试窗口中，用同一份 UID 501 客户端加载离线网页。每次使用新的进程，先查看该进程自己的服务域，再发出同一个网页请求。保留原始的框架、服务标识和实例语义。下表记录请求前的 `launchctl print pid/<PID>` 和请求后的系统日志。

| WebKit 服务位置 | PID | 服务总数 | WebContent 查询 | 离线页面 |
| --- | --- | --- | --- | --- |
| 默认 | 65480 | 7 | 拒绝，159 | 未显示 |
| 工作区内路径 | 65510 | 7 | 拒绝，159 | 未显示 |
| 设备上原框架的实际路径 | 65541 | 10，含 WebContent、Networking、GPU | 拒绝，159 | 未显示 |

Runtime-confirmed via `web-physical.log` and `log show --style compact`

```text
web-bundle pid=65541 mode=physical phase=observe
web-app pid=65541 uid=501 identity=matched launched=1 attached=1
web-progress pid=65541 source=local last=request status=0
web-check pid=65541 source=local phase=process-terminated timeout=0 code=0
2026-12-26 01:31:49.366 E  kernel[0:48ac26] (Sandbox) System Policy: macwsworkspacectl(65541) deny(1) mach-lookup com.apple.WebKit.WebContent (xpc)
2026-12-26 01:31:49.366 Df launchd[1:48ac26] [pid/65541 [macwsworkspacec]:] denied lookup: name = com.apple.WebKit.WebContent, instance = FFB16192-2221-43EA-9971-E3765FF394C5, flags = 0x20, requestor = macwsworkspacec[65541], error = 159: Sandbox restriction
```

以上结果排除了只补齐服务登记就能让此客户端显示网页的解释。生产包不包含这些实验。若目标平台能提供受支持的应用级服务启动方式，应先核对服务归属、每个实例的启动和实际应答，再验证本地网页的脚本、按钮、DOM 和截图，最后独立验证 macOS Safari 的在线正文、链接、后退和刷新。保持系统隔离规则。不能把另一种浏览器的测试结果记作 Safari 通过。

### 跟踪和回归

将同一生命周期内的紧凑日志交给 `misc/macws_app_runtime.py --pid 61097 --services-from safari-matrix.json`。清单使用 Safari 实际文件及 WebKit 的版本化框架路径生成。在 `safarifirst.log` 的 11 秒样本中，内核 XPC 拒绝 4 行，launchd 的 159 有 4 行，两者均对应框架记录 5 和 1。错误 3 有 2 行，对应应用记录 2。另有文稿接收 1 行。日志行数包含重试，内核和 launchd 的记录不能相加。工具不输出服务名、实例或路径。

控制中心的「系统 → 兼容性自检 → 包含联网检查」现在会区分 HTTPS 正文获取和网页显示。提示只比较同一份完整回执。没有用离线失败推断网络状态，也没有用回调推断服务已经启动。提示已在本机用回执测试，设备上已验证更新后的主程序与工作区画面，未直接点按 iPad 上的自检对话框。

Runtime-confirmed via `final.log` after the Host update

```text
web-check pid=78333 source=local phase=process-terminated timeout=0 code=0
session-check probe=verify-web-content result=42
network-check pid=78347 phase=content-matched status=200 bytes=577 timeout=0 code=0
session-check probe=verify-network result=0
web-check pid=78355 source=https phase=process-terminated timeout=0 code=0
session-check probe=verify-web-network result=42
```

## 另测工作区内浏览网页

设备自带 VS Code 的 Simple Browser 能在同一桌面显示 `https://example.com/`。可在 VS Code 按 ⌘⇧P，选择 `Simple Browser: Show` 并输入网址。已从这台设备的内置扩展 `package.json` 核对命令名称。实测通过 macPad 的 `open-web-url` 调用同一个 `simpleBrowser.show`，未手动操作命令面板。该配置的 VS Code 以 UID 0 运行，本次只用公开测试页，没有使用账号或输入凭据。

Runtime-confirmed via `MacWSHostd.log` and `macws_vscode_webview_lifecycle.json`

```text
1798221315.958 app-session track id=vscode pid=78933 executable=/Applications/Visual Studio Code.app/Contents/MacOS/Electron uid=0
1798221324.216 launch-app window-ready id=vscode pid=78933 path=DisplayStream
1798221324.289 open-web-url target=vscode pid=78933 result=simple-browser-accepted errno=0 scheme=https host=example.com
{"schema":"macws-vscode-webview-lifecycle-v1","requests":2,"openedTabs":1,"closedTabs":1,"event":"close","timestamp":"2026-12-25T17:57:05.203Z","ownedTabs":0,"visibleAquariumTabs":0}
1798221437.384 app-session exit id=vscode pid=78933 witness=supervisor:path-or-process-absent
```

第一帧是通知暂停提示。通知消失后，渲染画面能读到标题、网址和多语种正文。对 PID 78933 窗口 102 发送 Page Down 时底部的 Learn more 出现，Page Up 后回到原处。三次截屏在相同识别区域测得首行中心纵坐标为 0.62、0.85、0.62。只验证了这个网站的显示和翻页。已用项目的关闭操作回收一个测试页，并正常退出此次启动的 VS Code。

本次导入的八份测试副本均已按回执核对并移除。测试文稿已清理，原有应用保留。未更改 DNS、证书或系统安全设置。
