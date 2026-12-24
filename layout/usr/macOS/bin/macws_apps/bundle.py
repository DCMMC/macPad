"""Inspect one macOS main executable without loading it or editing its metadata."""
from __future__ import annotations

from pathlib import Path
import plistlib
import re
import stat
import struct

from macws_macho_dependencies import native_slices
from macws_boot_trust import InvalidMachO, read_at
from macws_verify_code_signature import verify_file
from .diagnostics import MainImports
from .tree import parts_of

INTEL = 0x01000007
INTEL_RUNTIME = "macPad Intel (x86_64)"


def intel_available(root):
    """An optional workspace component. The launcher checks again before use."""
    runtime = Path(root) / "usr/local/share/macws/intel"
    binary = runtime / "TranslatedGame.app/Contents/MacOS/ocerz"
    files = [runtime / "run.sh", binary, binary.with_name("ocerz-umbrella"),
             runtime / "libGLMetal.dylib", runtime / "libGLMetalInject.dylib"]
    try:
        for path in files + [runtime / "apis/macos", runtime / "guest/usr"]:
            st = path.lstat()
            if st.st_uid or st.st_mode & 0o022:
                return False
            if path in files:
                if not stat.S_ISREG(st.st_mode) or not st.st_size:
                    return False
                if path in files[1:3] and not st.st_mode & stat.S_IXOTH:
                    return False
            elif not stat.S_ISDIR(st.st_mode):
                return False
    except OSError:
        return False
    return True


def main_slices(stream, size, allow_intel):
    # A native slice is always preferred, independently of table order.
    native = list(native_slices(stream, size))
    if native or not allow_intel:
        return native
    return list(native_slices(stream, size, cpu_type=INTEL))


def architecture(arch):
    return "x86_64" if arch == INTEL else ("arm64e" if arch == 2 else "arm64")


def version(text):
    if not isinstance(text, str) or not re.fullmatch(r"\d{1,5}(?:\.\d{1,5}){0,2}", text):
        raise ValueError("无效的 macOS 版本号")
    return tuple(map(int, (text + ".0.0").split(".")[:3]))


def _inspect_slice(stream, start, length, *, allow_catalyst=False, plugin=False,
                   allow_intel=False):
    """Only static plug-in diagnostics accept MH_BUNDLE and MH_DYLIB."""
    end = start + length
    header = read_at(stream, start, 32, start, end)
    magic, cpu, subtype, kind, count, size, _, _ = struct.unpack("<8I", header)
    if magic != 0xfeedfacf:
        raise ValueError("主程序不是 64 位 Mach-O 应用，请选择原生 macOS 版本")
    intel = cpu == INTEL and allow_intel and not plugin
    if cpu != 0x0100000c and not intel:
        return None
    if not intel and (subtype & 0xffffff) not in (0, 1, 2):
        raise ValueError("无法识别此 arm64 主程序的处理器类型")
    if kind not in ((6, 8) if plugin else (2,)) or count > 4096 or size > 4 << 20:
        raise ValueError("主程序不是有效的 Mac 可执行文件")
    commands = read_at(stream, start + 32, size, start, end)
    offset = 0
    minimum = 0
    platform = None
    short_encryption_info = False
    imports = MainImports()
    for _ in range(count):
        if offset + 8 > size:
            raise ValueError("主程序的加载命令不完整")
        tag, n = struct.unpack_from("<II", commands, offset)
        if n < 8 or n % 8 or offset + n > size:
            raise ValueError("主程序的加载命令长度无效")
        if tag == 0x32:  # LC_BUILD_VERSION
            if n < 24:
                raise ValueError("此程序面向其他平台，请选择 macOS 版")
            target, minimum, _, tools = struct.unpack_from("<4I", commands, offset + 8)
            if intel and (platform or tools > (n - 24) // 8):
                raise ValueError("Intel 主程序的目标平台信息无效")
            if target == 6 and allow_catalyst and not intel:  # PLATFORM_MACCATALYST
                if platform is not None or not minimum or tools > (n - 24) // 8:
                    raise ValueError("Mac Catalyst 目标信息无效")
                platform = "Mac Catalyst"
            elif target == 1 and platform != "Mac Catalyst":  # PLATFORM_MACOS
                platform = "macOS"
            else:
                raise ValueError("此程序面向其他平台，请选择 macOS 版")
        elif tag == 0x24:  # LC_VERSION_MIN_MACOSX
            if intel and (platform or n < 16):
                raise ValueError("Intel 主程序的系统版本信息无效")
            if platform == "Mac Catalyst":
                raise ValueError("Mac Catalyst 与 macOS 目标信息冲突")
            platform = "macOS"
            if n >= 16:
                minimum = struct.unpack_from("<I", commands, offset + 8)[0]
        elif tag in (0x25, 0x2f, 0x30) or (intel and tag == 0x21):
            raise ValueError("程序并非 macOS 版本")
        elif tag == 0x2c:  # LC_ENCRYPTION_INFO_64 can precede LC_BUILD_VERSION.
            if n < 24:
                short_encryption_info = True
            elif struct.unpack_from("<I", commands, offset + 16)[0]:
                raise ValueError("此应用要求商店授权，请下载厂商提供的独立版本")
        imports.record(tag, commands, offset, n)
        offset += n
    if offset != size or not minimum:
        raise ValueError("无法识别主程序要求的 macOS 版本")
    if (platform == "Mac Catalyst" or intel) and short_encryption_info:
        raise ValueError("Mac Catalyst 加密信息不完整")
    required = minimum >> 16, minimum >> 8 & 255, minimum & 255
    return (INTEL if intel else subtype & 0xffffff), (platform, required, imports)


def inspect(app: Path, guest_version: str, *, allow_intel=False):
    info_path = app / "Contents/Info.plist"
    if (app.is_symlink() or (app / "Contents").is_symlink() or info_path.is_symlink()
            or not info_path.is_file() or not 0 < info_path.stat().st_size <= 4 << 20):
        raise ValueError("找不到有效的 Contents/Info.plist")
    info = plistlib.loads(info_path.read_bytes())
    if not isinstance(info, dict) or info.get("CFBundlePackageType", "APPL") != "APPL":
        raise ValueError("此目录不是 macOS 应用")
    name = info.get("CFBundleExecutable")
    if not isinstance(name, str) or len(parts_of(name)) != 1:
        raise ValueError("应用的主程序名称无效")
    binary = app / "Contents/MacOS" / name
    if binary.parent.is_symlink() or binary.is_symlink() or not binary.is_file():
        raise ValueError("找不到应用的主程序")
    size = binary.stat().st_size
    with binary.open("rb") as stream:
        if stream.read(2) == b"#!":
            raise ValueError("主程序是启动脚本，请选择原生 macOS 应用")
        try:
            candidates = [_inspect_slice(stream, pos, length, allow_intel=allow_intel)
                          for pos, length in main_slices(stream, size, allow_intel)]
        except InvalidMachO as exc:
            raise ValueError("无法读取 Mach-O 主程序，请检查安装包是否完整") from exc
    slices = dict(c for c in candidates if c)
    if not slices:
        raise ValueError("未找到兼容的主程序。请选择 arm64 或 Universal 版，Intel 64 位版需要 macPad Intel 运行组件")
    arch = 0 if 0 in slices else next(iter(slices))
    _, minimum, imports = slices[arch]
    by_arch = info.get("LSMinimumSystemVersionByArchitecture", {})
    if not isinstance(by_arch, dict):
        raise ValueError("应用系统版本信息有误")
    declared = by_arch.get(architecture(arch), info.get("LSMinimumSystemVersion"))
    if declared:
        minimum = max(minimum, version(declared))
    needed = ".".join(map(str, minimum))
    if minimum > version(guest_version):
        raise ValueError(f"需要 macOS {needed} 或以上，当前为 {guest_version}。请下载兼容旧系统的版本")
    if size > 384 << 20:
        raise ValueError("主程序过大，无法完成内存受限的代码页检查")
    if not verify_file(binary):
        raise ValueError("主程序代码页校验失败，请重新下载已签名的独立版本")
    if not binary.stat().st_mode & stat.S_IXUSR:
        binary.chmod(0o755)  # ZIP creators on non-Unix systems may lose the mode.
    identifier = info.get("CFBundleIdentifier", "")
    if not isinstance(identifier, str) or len(identifier) > 255:
        raise ValueError("应用标识符无效")
    report = imports.report(app)
    if arch == INTEL:
        report["runtime"] = INTEL_RUNTIME
    return dict(name=app.name, executable=name, identifier=identifier, minimum=needed,
                diagnostics=report,
                architecture=architecture(arch),
                version=str(info.get("CFBundleShortVersionString", ""))[:80])
