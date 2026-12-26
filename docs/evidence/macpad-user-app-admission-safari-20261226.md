# M1 用户应用自动准入与 Safari 网页显示

2026 年 12 月 26 日在 iPad13,6、iPadOS 16.3.1（20D67）、Ventura 13.4（22F66）上继续验证。上午的 [部署记录](macpad-m1-apps-safari-20261226.md) 里，原厂 Hex Fiend 2.18.1 和 Sublime Text 4200 在首个窗口前被执行策略拒绝，Safari 地址栏有网址但没有正文。本次先补上导入后的自动重签名和 Dopamine trustcache，再追查 Safari 远程加载停在策略决定的原因。

这不是任意软件都已兼容的结论。只覆盖这两份原厂样本的首次窗口，以及 Safari 打开 `http://example.com/` 和 `https://www.apple.com/` 的可见正文。

## 用户应用自动准入

Control Center 导入仍由 UID 501 的 `macws_install_app.py` 发布厂商树。发布完成后，安装器在真实 rootfs 上调用 `macws_user_app_admit.py`，由 iOS 侧 `autosignd` 对尚未准入的 Mach-O 做项目的 ad-hoc 重签名，并把新的 CDHash 写入 Dopamine trustcache。首次启动若主程序仍未准入，hostd 再走同一条路径。临时测试根目录不会连接该守护进程。

Runtime-confirmed via `install.py`。`Path("/var/mnt/rootfs").resolve()` 得到 `/private/var/mnt/rootfs`。只比较字面量 `/var/mnt/rootfs` 时，Hex Fiend 发布成功后没有进入准入。改为同时接受 `/`、`/var/mnt/rootfs` 和 `/private/var/mnt/rootfs` 之后，同一发布路径才开始请求守护进程。

`autosignd` 日志：

```text
[02:52:22] bundle admission begin: /var/mnt/rootfs/Users/mobile/Applications/Hex Fiend.app
[02:52:24] signed+trusted (2 slices): /var/mnt/rootfs/Users/mobile/Applications/Hex Fiend.app/Contents/MacOS/Hex Fiend
[02:52:24] bundle admission end: /var/mnt/rootfs/Users/mobile/Applications/Hex Fiend.app visited=425
[02:54:27] bundle admission begin: /var/mnt/rootfs/Users/mobile/Applications/Sublime Text.app
[02:54:28] signed+trusted (2 slices): /var/mnt/rootfs/Users/mobile/Applications/Sublime Text.app/Contents/MacOS/sublime_text
[02:54:30] bundle admission end: /var/mnt/rootfs/Users/mobile/Applications/Sublime Text.app visited=164
```

准入后主程序 SHA-256 变为 `d0a1c19a779f4c76ae91377ef2c748f885e599e1fff3d0750fe6dae126f7147c`（Hex Fiend）和 `b84c4c683057c9aa06cdf3a850ebe5835ba96e4c7686488c72c4ac5691a69361`（Sublime Text 4200）。这与上午保留厂商签名时的 `345df9c80a79161b`、`6242c84b9f09357b` 不同，因为重签名改写了签名区和相关长度字段。回执在准入后重写。

`MacWSHostd.log` 首次启动：

```text
1798224840.237 launch-app user-admission bundle=/Users/mobile/Applications/Hex Fiend.app result=0 seconds=0.968
1798224840.239 launch-app id=custom-path pid=7766 executable=/Users/mobile/Applications/Hex Fiend.app/Contents/MacOS/Hex Fiend
1798224841.467 launch-app window-ready id=custom-path pid=7766 path=DisplayStream
1798224876.833 launch-app user-admission bundle=/Users/mobile/Applications/Sublime Text.app result=0 seconds=0.997
1798224876.839 launch-app id=custom-path pid=8179 executable=/Users/mobile/Applications/Sublime Text.app/Contents/MacOS/sublime_text
1798224881.011 launch-app window-ready id=custom-path pid=8179 path=DisplayStream
```

02:54 的 Host 画面里，Hex Fiend 出现 Untitled 十六进制窗口，Sublime 出现 untitled 编辑窗口，状态栏为 `Line 1, Column 1`、`Tab Size: 4`、`Plain Text`，两个 plugin host 进程都在。

Safari 验证之后，这两个进程仍在，但 `list-windows` 计数为 0。按可执行路径核对后结束这些无窗口进程，再按原路径启动。已准入映像走守护进程的 trusted-hash 快路径。

```text
1798232069.987 launch-app user-admission bundle=/Users/mobile/Applications/Hex Fiend.app result=0 seconds=1.377
1798232073.130 launch-app window-ready id=custom-path pid=38040 path=DisplayStream
1798232080.013 launch-app user-admission bundle=/Users/mobile/Applications/Sublime Text.app result=0 seconds=1.642
1798232087.083 launch-app window-ready id=custom-path pid=38156 path=DisplayStream
window pid=38040 id=53 layer=0 onscreen=yes alpha=1 name=Untitled bounds={ Height = 448; Width = 383; X = 268; Y = 183; }
window pid=38156 id=55 layer=0 onscreen=yes alpha=1 name=untitled bounds={ Height = 628; Width = 800; X = 226; Y = 94; }
```

04:55 的画面同时看到 Hex Fiend 菜单栏、它的 “Check for updates automatically?” 对话框，以及 Sublime 的 untitled 编辑窗口。没有在这次重开里做编辑保存。

## Safari 先恢复本地页，远程页停在策略决定

WebKit UUID `72317905-49DA-3A07-A8C1-D93B91F653CB` 的 compiled sandbox 走 `sandbox_apply`。既有的 `sandbox_init` 兼容不能覆盖这条路径。补上 `sandbox_apply` 之后，WebContent 和 Networking 仍在启用 sandbox-style file quarantine 时退出。

RE-confirmed via 该 WebKit 映像：`initializeSandbox` 在 `sandbox_apply` 成功后调用 `_qtn_proc_alloc`、`_qtn_proc_init_with_self`，失败则 `_qtn_proc_init`，再 `_qtn_proc_set_flags(..., 2)` 和 `_qtn_proc_apply_to_self`。apply 失败会记录 `Couldn't enable sandbox style file quarantine` 并以 77 退出。launchd 等待状态 19712 等于 `77 << 8`。

chroot 探针在修复前记录 `flags=0x2 apply=-2 errno=103`。`apply_to_pid` 把 errno 103（`ENOPOLICY`）映射为 -2。兼容路径只接受这一组 flags 和 errno，不宣称已经装上 macOS Quarantine 策略。`sandbox_apply` 和 quarantine 符号使用 `weak_import`，避免未导入这些符号的进程在 flat namespace 里启动失败。

此后 Safari 启动页和本地 `file:///Users/mobile/Documents/macpad-local.html` 能显示正文。`http://example.com/` 仍停在 Favorites，地址栏已是该网址。

LLDB 与反汇编把这次停顿定位到 `WebFramePolicyListenerProxy::use`。Safe Browsing 结果字节尚未就绪时，Use 决定被排队。`SSBLookupContext` 非空，`lookUpURL` 已执行，`ssb_isSafeURL` 对 example.com 返回 0，随后 `getSafeBrowsingEnabledState` 向 `com.apple.Safari.SafeBrowsing.Service` 发送 Ventura 消息 8。

Runtime-confirmed via `lsmp`：当时 iPadOS `user/501` 持有该公共 Mach 名。Ventura 消息 8 是 `GetSafeBrowsingEnabledState`。同一编号在 iPadOS 服务里进入 `ClientInUse`，不创建回复。没有把 Ventura 消息 8 改写成 iPadOS 消息 10，也没有关闭 Safe Browsing 或伪造查找结果。

## 私有 Safe Browsing 服务与 quarantine 回退

`MacWSDesktopServiceName` 把 `com.apple.Safari.SafeBrowsing.Service` 改写为 `com.apple.macosbooter.Safari.SafeBrowsing.Service`。bootstrap 和 shared-cache 两条查找都走这个名字。工作区发布 Ventura 服务：

`/System/Library/PrivateFrameworks/SafariSafeBrowsing.framework/Versions/A/com.apple.Safari.SafeBrowsing.Service`

该 fat 映像的 arm64e UUID 是 `18400620-6C3A-3A53-B60E-727E08BEAA57`。iPadOS 公共名及其服务保持不动。

服务进程在进入 `Service::main` 之前自己做 quarantine 初始化。RE-confirmed via 该 arm64e stub：`_qtn_proc_init_with_self` 在 `0x1000029b4`，失败后在 `0x1000029c4` 把 errno 与 `0x5d`（`ENOATTR`）比较，只有这一项才调用 `_qtn_proc_init`。探针当时记录 `init_self=-2 errno=103`。103 不是 93，所以原二进制走失败日志并退出，launchd 作业反复拉起。

兼容层只在 `init_with_self` 失败且 errno 为 103 时把 errno 改成 93，并原样返回失败值。原二进制自己的 `_qtn_proc_init` 回退仍然负责后续步骤。这不是把 quarantine 调用改成成功。该预编译 arm64e 可执行文件的 authenticated GOT 不会因为普通 `DYLD_INTERPOSE` 就改到替换函数，因此只对这一 UUID 重绑 `__auth_got` 的 `+0x48` 和 `+0x30`。

部署后的探针：

```text
want=0x2 used=init init_self=-2 errno=93 init=0 errno=0 set_flags=0 errno=0 flags=0x2 apply=0 errno=0
want=0x6 used=init init_self=-2 errno=93 init=0 errno=0 set_flags=0 errno=0 flags=0x6 apply=-2 errno=103
```

安装后的 libmachook SHA-256：

```text
e78864794fd2f8b875e6ecd490c00d42fbce8e2d66fd1238998423fd8a6ed004  libmachook.dylib
80db689128f7b5610583ed7953d8d57cec6aed2f4020c798997b800e7c2dcee8  libmachook_arm64.dylib
```

签名后的服务 CDHash：arm64e `908ec064a02a00bb28d76d37c5c87395d56ecc3a`，x86_64 `6032fc6fdc71abe6cec845a14aa244221f545b07`。`launchctl print user/501/com.macwsguide.safari-safebrowsing` 显示 `state = running`、`pid = 36632`，endpoint `com.apple.macosbooter.Safari.SafeBrowsing.Service` 的 `port = 0xb250f`、`active = 1`。`proc_pidpath` 为 `/private/var/mnt/rootfs/System/Library/PrivateFrameworks/SafariSafeBrowsing.framework/Versions/A/com.apple.Safari.SafeBrowsing.Service`。

## Safari 远程正文

Safari PID 36824 由 Cryptex 路径启动。`open-documents` 分别递交 `ExampleHTTP.webloc` 和 `AppleHTTPS.webloc`。

example.com 日志：

```text
Safari[36824]: Failed to set up all website policies before timeout
Safari[36824]: ... listener called: frameID=4, isMainFrame=1, navigationID=2, policyAction=0, safeBrowsingWarning=0, isAppBoundDomain=0
com.apple.WebKit.Networking[36831]: ... NetworkResourceLoader::didReceiveResponse: (httpStatusCode=200, MIMEType=text/html, expectedContentLength=-1, hasCachedEntryForValidation=0, hasNetworkLoadChecker=1)
com.apple.WebKit.Networking[36831]: ... NetworkResourceLoader::didFinishLoading: (numBytesReceived=577, hasCacheEntryForValidation=0)
Safari[36824]: ... WebPageProxy::didFinishLoadForFrame: frameID=4, isMainFrame=1
```

Host 画面标题为 `Not Secure — example.com`，正文包含 `This domain is for use in documentation examples without needing permission.` 以及对应的中文段落。website policies 超时日志仍在，但这次主框已经完成加载。

apple.com 日志：

```text
mDNSResponder[1311]: [R73493] getaddrinfo start -- flags: 0xC000D000, ifindex: 0, protocols: 0, hostname: www.apple.com, options: 0xC {in-app-browser, use-failover}, client pid: 36831 (com.apple.WebKi), delegator pid: 36824 (Safari)
com.apple.WebKit.Networking[36831]: boringssl_context_certificate_verify_callback(1797) [C2.1.1:2][0x153926b30] Certificate verification result: OK
com.apple.WebKit.Networking[36831]: nw_protocol_boringssl_signal_connected(738) [C2.1.1:2][0x153926b30] TLS connected [version(0x0304) ciphersuite(TLS_AES_128_GCM_SHA256) group(0x001d) signature_alg(0x0804) alpn(h2) resumed(0) offered_ticket(0) false_started(0) ocsp_received(0) sct_received(0) connect_time(56ms) flight_time(20ms) rtt(19ms) write_stalls(0) read_stalls(6)]
Safari[36824]: 0x12cbbd018 - [pageProxyID=329, webPageID=330, PID=36943] WebPageProxy::decidePolicyForNavigationAction: listener called: frameID=4, isMainFrame=1, navigationID=1, policyAction=0, safeBrowsingWarning=0, isAppBoundDomain=0
com.apple.WebKit.Networking[36831]: 0x11500d330 - [pageProxyID=329, webPageID=330, frameID=4, resourceID=21, isMainResource=1, destination=3, isSynchronous=0] NetworkResourceLoader::didReceiveResponse: (httpStatusCode=200, MIMEType=text/html, expectedContentLength=-1, hasCachedEntryForValidation=0, hasNetworkLoadChecker=1)
Safari[36824]: 0x12cbbd018 - [pageProxyID=329, webPageID=330, PID=36943] WebPageProxy::didFinishLoadForFrame: frameID=4, isMainFrame=1
```

Host 画面地址栏为 `apple.com`，正文可见 Apple 标志、`Last-minute gifts they'll love.`、`There's still time to find something perfect this holiday.` 和 `Shop gifts`。CSS、脚本、图片、字体返回 200，页面视频返回 206，并出现 WebKit GPU 进程 37118。没有点击链接、后退或刷新。

验收后 `macos_gui.sh status` 记录 `thermal-state=nominal`。成功打开之后没有新的 Safari 或 WebContent 崩溃报告。最近的报告仍是 04:36 的 `macwsworkspacectl` ExcUserFault 和 04:22 的 launchctl ips。

## 仍分开记录的结果

- 这次只重新打开了已准入的 Hex Fiend 2.18.1 和 Sublime Text 4200。其他原厂包仍要单独做首次窗口见证。
- 独立 WebKit 客户端此前的 lookup 159 与这次 Safari 路径不是同一次试验。
- website policies 超时和缺失的 downloaded plist 没有阻止这两页显示，原因仍未单独结案。
- 没有把 VS Code Simple Browser 或 iPadOS WebKit 记作 Safari 结果。
