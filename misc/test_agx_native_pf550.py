"""Run the real PF550 gates with synthetic system calls, without a GPU."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
METAL = (ROOT / 'libmachook' / 'Metal_hooks.x').read_text()


class PrivateRenderTargets(unittest.TestCase):
    def test_plain_route_keeps_original_descriptor_and_other_allocators(self):
        start = METAL.index('- (id<MTLTexture>)hooked_newTextureWithDescriptor:(MTLTextureDescriptor *)desc {')
        route = METAL[start:METAL.index('// Map MTLPixelFormat', start)]
        native = route.index('if (pf == 550)')
        for earlier in ('if (use_lease_plain_texture_pool)', 'if (mipmapLevelCount > 1)',
                        'if (storageMode == 3', 'if (texType != 2', 'if (width == 0 || height == 0)'):
            self.assertLess(route.index(earlier), native)
        branch = route[native:]
        self.assertIn('id<MTLTexture> tex = [self hooked_newTextureWithDescriptor:desc];', branch)
        self.assertIn('return tex;', branch)
        self.assertNotIn('iosurface:', branch)
        self.assertNotIn('IOSurfaceCreate', branch)
        self.assertNotIn('desc.storageMode =', branch)

    @unittest.skipUnless(shutil.which('cc'), 'requires a C compiler')
    def test_profile_and_target_gate(self):
        device = METAL.split('static BOOL macws_native_pf550_device(Class cls) {', 1)[1].split('\n}', 1)[0]
        # Exercise the acceptance expression on every input, including the
        # first two class checks. dispatch_once itself is a platform service.
        checks, body = device.split('    static dispatch_once_t once;', 1)
        body = body.split('dispatch_once(&once, ^{', 1)[1].split('    });', 1)[0]
        gate = METAL.split('BOOL native = macws_native_pf550_device(', 1)[1].split(';', 1)[0]
        src = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#define NO false
typedef const void *Class;
typedef struct { const void *dli_fbase; } Dl_info;
static const unsigned char device_class, other_class;
static const char *model = "iPad14,5", *osbuild = "20A8372";
static unsigned fail;
static Class objc_getClass(const char *name) {
    assert(!strcmp(name, "AGXG13GFamilyDevice"));
    return &device_class;
}
static bool dladdr(const void *cls, Dl_info *image) {
    assert(cls == &device_class);
    image->dli_fbase = &device_class;
    return fail != 1;
}
static bool macws_macho_has_uuid(const void *base, const uint8_t uuid[16]) {
    const uint8_t measured[] = {0x72,0x7c,0x25,0x0e,0x55,0x4d,0x39,0x21,
                                0xa5,0xb3,0x48,0xda,0xe6,0x19,0x5b,0x79};
    return base == &device_class && !memcmp(measured,uuid,16) && fail != 2;
}
static int sysctlbyname(const char *name, char *out, size_t *len, void *arg, size_t n) {
    assert(!arg && !n);
    bool machine = !strcmp(name, "hw.machine");
    assert(machine || !strcmp(name,"kern.osversion"));
    const char *value = machine ? model : osbuild;
    assert(strlen(value) + 1 < *len);
    strcpy(out, value);
    if (fail == (machine ? 3u : 4u)) return -1;
    if (fail != (machine ? 5u : 6u)) *len = strlen(value) + 1;
    return 0;
}
static bool macws_native_pf550_device(Class cls) {
    bool accepted;
""" + checks + body + """
    return accepted;
}
#define object_getClass(x) (x)
enum { MTLStorageModePrivate = 2, MTLTextureUsageShaderRead = 1,
       MTLTextureUsageRenderTarget = 4 };
typedef struct { unsigned usage, depth, arrayLength, sampleCount; } Descriptor;
static bool eligible(Class self, unsigned storageMode, unsigned mipmapLevelCount,
                     Descriptor desc) {
    return macws_native_pf550_device(""" + gate + """;
}
int main(void) {
    Descriptor d = {5,1,1,1};
    Class c = &device_class;
    assert(eligible(c,2,1,d));
    assert(!eligible(NULL,2,1,d) && !eligible(&other_class,2,1,d));
    for (fail=1; fail<=6; fail++) assert(!eligible(c,2,1,d));
    fail=0;
    model="iPad13,6"; assert(!eligible(c,2,1,d)); model="iPad14,5";
    osbuild="20D67"; assert(!eligible(c,2,1,d)); osbuild="20A8372";
    for (unsigned i=0; i<4; i++) {
        assert(eligible(c,i,1,d)==(i==2));
        assert(eligible(c,2,i,d)==(i==1));
    }
    for (unsigned i=0; i<32; i++) {
        d.usage=i;
        assert(eligible(c,2,1,d)==(i==5));
    }
    d.usage=5;
    d.depth=2; assert(!eligible(c,2,1,d)); d.depth=1;
    d.arrayLength=2; assert(!eligible(c,2,1,d)); d.arrayLength=1;
    d.sampleCount=4; assert(!eligible(c,2,1,d));
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / 'render-target'
            subprocess.run(['cc', '-x', 'c', '-std=c11', '-Wall', '-Wextra',
                            '-Werror', '-o', exe, '-'], input=src, text=True, check=True)
            subprocess.run([exe], check=True)


if __name__ == '__main__':
    unittest.main()
