# WebKit chroot launch proxies

These iOS-platform Application XPC bundles preserve launchd's one-shot
service context, enter the macOS rootfs, and `exec` the stock Ventura
WebContent, Networking, GPU and Safari SandboxBroker images.

September 2026 reached those real processes. WebContent then aborted in
`Gigacage::ensureGigacage` because this iPad cannot reserve the 128 GiB
virtual range JavaScriptCore requests. The shared proxy now exports
`GIGACAGE_ENABLED=0`, which the installed JavaScriptCore accepts, and
libmachook registers these bundles and remaps the original service names.

This is the Safari launch transport. It is not an iPadOS WebKit substitute.
