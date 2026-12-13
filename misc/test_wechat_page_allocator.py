import pathlib
import platform
import shutil
import subprocess
import tempfile
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]
ADAPTER = ROOT / "libmachook/Compatibility/MacWSWeChatPageAllocator.c"
HOOKS = ROOT / "libmachook/mac_hooks.m"
MAKEFILE = ROOT / "libmachook/Makefile"


class WeChatPageAllocatorContractTests(unittest.TestCase):
    def test_adapter_is_exact_identity_and_real_mapping_not_check_bypass(self):
        source = ADAPTER.read_text()
        self.assertIn("4C4C4440-5555-3144-A1FA-0531763C9DEB", source)
        self.assertIn("kLibMMMojoCallerOffset = 0x121258", source)
        self.assertIn("kAppExCallerOffset = 0x6369f78", source)
        self.assertIn("kAppExHelperCallerOffset = 0x1902c", source)
        self.assertIn("0x94013824", source)
        self.assertIn("0x94d4d04a", source)
        self.assertIn("0x9400c910", source)
        self.assertIn('"/Applications/WeChat.app/Contents/Frameworks/libmmmojo.dylib"', source)
        self.assertIn("size == pool_size", source)
        self.assertIn("size == pool_size + page_size", source)
        self.assertIn("protection == PROT_NONE", source)
        self.assertIn("mmap_error == 0 || mmap_error == ENOMEM", source)
        self.assertIn("mach_vm_map(", source)
        self.assertIn("VM_FLAGS_FIXED", source)
        self.assertIn("address != requested", source)
        self.assertNotIn("VM_FLAGS_OVERWRITE |", source)
        self.assertIn("mach_vm_deallocate", source)
        self.assertNotIn("MAP_FIXED |", source)
        self.assertNotIn("return (void *)0x", source)
        self.assertIn('"appex-glued"', source)
        self.assertIn("32ULL * 1024ULL * 1024ULL * 1024ULL", source)
        self.assertIn("16ULL * 1024ULL * 1024ULL * 1024ULL", source)
        self.assertIn("24ULL * 1024ULL * 1024ULL * 1024ULL", source)
        self.assertIn("const size_t pool_size = 8ULL", source)

    def test_failed_native_mapping_falls_through_to_original_allocator_error(self):
        hooks = HOOKS.read_text()
        call = hooks.index("MacWSWeChatTryAlignedReservation(")
        original = hooks.index(
            "void *result = mmap(address, size, protection, flags, fd, offset);",
            call,
        )
        jit_fallback = hooks.index("macws_jit_mprotect_compat_enabled()", call)
        self.assertLess(call, original)
        self.assertLess(original, jit_fallback)
        self.assertIn("errno = saved_error;\n    }", hooks[call:jit_fallback])
        self.assertIn(
            "Compatibility/MacWSWeChatPageAllocator.c", MAKEFILE.read_text()
        )

    @unittest.skipUnless(platform.system() == "Darwin" and shutil.which("cc"),
                         "requires Darwin Mach headers")
    def test_unknown_return_pc_with_allocator_shape_is_not_dereferenced(self):
        # Exercise the production C adapter, including its guard ordering.
        # The computed profile base for these PCs is deliberately unmapped.
        harness = r"""
#include "MacWSWeChatPageAllocator.h"
#include <stdint.h>
#include <sys/mman.h>
int main(void) {
    void *result = (void *)1;
    const uintptr_t pcs[] = {0x100000000ULL, 0x123456789ULL};
    for (unsigned i = 0; i < sizeof(pcs) / sizeof(pcs[0]); i++) {
        if (MacWSWeChatTryAlignedReservation((void *)pcs[i],
                (void *)(32ULL << 30), 16ULL << 30, PROT_NONE,
                MAP_PRIVATE | MAP_ANON, (int)0xfd000000u, 0, 0, &result))
            return 1;
        if (result != (void *)1) return 2;
    }
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            main = pathlib.Path(directory) / "main.c"
            binary = pathlib.Path(directory) / "probe"
            main.write_text(harness)
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            "-I" + str(ADAPTER.parent), str(main), str(ADAPTER),
                            "-o", str(binary)], check=True, capture_output=True)
            subprocess.run([str(binary)], check=True, capture_output=True)

    def test_appex_chained_mmap_import_uses_preinitializer_flat_bind(self):
        hooks = HOOKS.read_text()
        self.assertIn("void *mwmp(", hooks)
        self.assertIn('visibility("default")', hooks)
        self.assertIn("macws_mmap_from_caller(__builtin_return_address(0)", hooks)
        self.assertIn("already mapped before an", hooks)
        self.assertNotIn("macws_rebind_wechat_appex_mmap", hooks)


if __name__ == "__main__":
    unittest.main()
