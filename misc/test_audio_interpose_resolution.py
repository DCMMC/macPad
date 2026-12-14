"""Exercise AudioRenderBridge's resolver and forwarding calls with injected imports."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "libmachook/AudioRenderBridge.m").read_text()

# Leave the production resolver, pthread_once and all four replacements intact.
# Inject at the import boundary, before the resolver. Stop before registering
# dyld interpositions or running the constructor in the test process.
FIXTURE = r"""
#include <assert.h>
static int calls, lookups;
#define STUBS(symbol, params, code)                                         \
    static OSStatus next##symbol params { calls++; return code; }          \
    static OSStatus native##symbol params { calls++; return 10 + code; }   \
    static MacWS##symbol##Fn bound##symbol;
STUBS(AudioUnitSetProperty, (AudioUnit u, AudioUnitPropertyID p,
       AudioUnitScope s, AudioUnitElement e, const void *d, UInt32 size), 1)
STUBS(AudioOutputUnitStart, (AudioUnit u), 2)
STUBS(AudioOutputUnitStop, (AudioUnit u), 3)
STUBS(AudioComponentInstanceDispose, (AudioComponentInstance i), 4)
#define AudioUnitSetProperty boundAudioUnitSetProperty
#define AudioOutputUnitStart boundAudioOutputUnitStart
#define AudioOutputUnitStop boundAudioOutputUnitStop
#define AudioComponentInstanceDispose boundAudioComponentInstanceDispose
static void *lookup(void *, const char *);
#define dlsym lookup
"""

PROBE = r"""
static const char *mode;
static void *lookup(void *handle, const char *name) {
    assert(handle == RTLD_NEXT);
    lookups++;
    if (!strcmp(name, "AudioUnitGetProperty")) return (void *)AudioUnitGetProperty;
#define LOOKUP(symbol)                                                      \
    if (!strcmp(name, #symbol)) {                                            \
        if (!strcmp(mode, "valid")) return (void *)next##symbol;             \
        if (!strcmp(mode, "missing")) return NULL;                           \
        return (void *)MacWS##symbol;                                        \
    }
    LOOKUP(AudioUnitSetProperty)
    LOOKUP(AudioOutputUnitStart)
    LOOKUP(AudioOutputUnitStop)
    LOOKUP(AudioComponentInstanceDispose)
    abort();
}

int main(int argc, char **argv) {
    assert(argc == 2);
    mode = argv[1];
    int self = !strcmp(mode, "both-self"), absent = !strcmp(mode, "no-import");
#define BIND(symbol) bound##symbol = self ? MacWS##symbol : absent ? NULL : native##symbol
    BIND(AudioUnitSetProperty);
    BIND(AudioOutputUnitStart);
    BIND(AudioOutputUnitStop);
    BIND(AudioComponentInstanceDispose);
    MacWSEnsureAudioSymbols();
    assert(gMacWSAudioUnitGetProperty == AudioUnitGetProperty);
    int error = self || absent;
    int base = !strcmp(mode, "valid") ? 0 : 10;
#define CHECK(symbol, code, args) do {                                      \
        assert(gMacWSOriginal##symbol != MacWS##symbol);                    \
        assert(MacWS##symbol args == (error ? kAudio_ParamError : base + code)); \
    } while (0)
    CHECK(AudioUnitSetProperty, 1, (NULL, 0, 0, 0, NULL, 0));
    CHECK(AudioOutputUnitStart, 2, (NULL));
    CHECK(AudioOutputUnitStop, 3, (NULL));
    CHECK(AudioComponentInstanceDispose, 4, (NULL));
    assert(calls == (error ? 0 : 4));
    assert(lookups == 5);
}
"""


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "AudioToolbox required")
class AudioInterposeResolution(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.runner = Path(tmp.name) / "probe"
        insert = SOURCE.index("static MacWSAudioUnitSetPropertyFn")
        end = SOURCE.index("DYLD_INTERPOSE(")
        program = SOURCE[:insert] + FIXTURE + SOURCE[insert:end] + PROBE
        subprocess.run(["clang", "-x", "objective-c", "-", "-I", ROOT, "-I", ROOT / "include",
                        "-include", "Foundation/Foundation.h", "-framework", "Foundation",
                        "-framework", "AudioToolbox", "-Wall", "-Werror", "-O2", "-o", cls.runner],
                       input=program, text=True, check=True)

    def test_next_precedes_bound_import(self):
        subprocess.run([self.runner, "valid"], check=True, timeout=5)

    def test_missing_or_recursive_next_uses_native_binding(self):
        for mode in ("missing", "self"):
            with self.subTest(mode=mode):
                subprocess.run([self.runner, mode], check=True, timeout=5)

    def test_no_safe_binding_returns_parameter_error(self):
        for mode in ("both-self", "no-import"):
            with self.subTest(mode=mode):
                subprocess.run([self.runner, mode], check=True, timeout=5)


if __name__ == "__main__":
    unittest.main()
