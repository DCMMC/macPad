"""Check translated Metal libraries with the deployment device's LLVM reader.

The translator's IR can look identical in a newer disassembler even when a
device cannot decode the underlying records. Run this only at provisioning,
in the verifier subprocess, after checking both library identities.
"""

from __future__ import annotations

import ctypes as c
import hashlib
from pathlib import Path
from typing import Callable

from metal2metal_profiles import get_profile
from repack_metallib_macabi import parse_function_records, u64


class AppleAIRReader:
    """One reader per verification, one isolated LLVM context per module."""

    def __init__(self) -> None:
        self.lib = c.CDLL("/usr/lib/libLLVM.dylib")
        pointer = c.c_void_p
        out = c.POINTER(pointer)
        for name, result, args in (
            ("LLVMContextCreate", pointer, []),
            ("LLVMContextDispose", None, [pointer]),
            ("LLVMCreateMemoryBufferWithMemoryRangeCopy", pointer,
             [c.c_char_p, c.c_size_t, c.c_char_p]),
            ("LLVMDisposeMemoryBuffer", None, [pointer]),
            ("LLVMParseBitcodeInContext", c.c_int, [pointer, pointer, out, out]),
            ("LLVMDisposeMessage", None, [pointer]),
            ("LLVMDisposeModule", None, [pointer]),
            ("LLVMGetTarget", c.c_char_p, [pointer]),
        ):
            function = getattr(self.lib, name)
            function.argtypes = args
            function.restype = result

    def __call__(self, data: bytes) -> str:
        lib = self.lib
        context = lib.LLVMContextCreate()
        if not context:
            raise MemoryError("cannot allocate LLVM context")
        module, error = c.c_void_p(), c.c_void_p()
        buffer = None
        try:
            buffer = lib.LLVMCreateMemoryBufferWithMemoryRangeCopy(data, len(data), b"air")
            if not buffer:
                raise MemoryError("cannot allocate LLVM memory buffer")
            if lib.LLVMParseBitcodeInContext(context, buffer, c.byref(module),
                                           c.byref(error)) or not module:
                detail = c.string_at(error).decode("utf-8", "replace") if error else "invalid bitcode"
                raise ValueError(detail[:256])
            return (lib.LLVMGetTarget(module) or b"").decode("ascii")
        finally:
            if error:
                lib.LLVMDisposeMessage(error)
            if module:
                lib.LLVMDisposeModule(module)
            if buffer:
                lib.LLVMDisposeMemoryBuffer(buffer)
            lib.LLVMContextDispose(context)


def verify_air_modules(output: Path, manifest: dict, reader: Callable[[bytes], str]) -> int:
    """Require every declared module, including all constant specializations."""
    target = get_profile(manifest["profile"]).target_triple
    library = output.read_bytes()
    if hashlib.sha256(library).hexdigest() != manifest["output"]["sha256"]:
        raise ValueError("output changed during verification")
    if len(library) < 88 or library[:4] != b"MTLB":
        raise ValueError("invalid MTLB header")
    offset, size = u64(library, 72), u64(library, 80)
    if offset < 88 or offset + size > len(library):
        raise ValueError("invalid bitcode region")
    records = parse_function_records(library)
    functions = manifest["translated_functions"]
    if not records or len(records) != len(functions) or {r["name"] for r in records} != set(functions):
        raise ValueError("library and manifest function sets differ")
    for record in records:
        name = record["name"]
        start, length = record["bitcode_offset"], record["bitcode_size"]
        if not 0 < length <= 16 * 1024 * 1024 or start + length > size:
            raise ValueError(f"{name}: invalid bitcode bounds")
        data = library[offset + start:offset + start + length]
        digest = hashlib.sha256(data).digest()
        tag, _ = record["tags"]["HASH"]
        if digest != library[tag:tag + 32] or digest.hex() != functions[name]["output_sha256"]:
            raise ValueError(f"{name}: bitcode hash mismatch")
        try:
            actual = reader(data)
        except ValueError as exc:
            raise ValueError(f"{name}: device LLVM rejected AIR: {exc}") from exc
        if actual != target:
            raise ValueError(f"{name}: expected target {target}, got {actual!r}")
    return len(records)
