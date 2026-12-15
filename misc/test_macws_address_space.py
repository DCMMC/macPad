"""Replay the workspace capacity probe without reserving virtual memory."""
import errno
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


HEADERS = Path(__file__).resolve().parents[1] / "macwsworkspacectl"
SIZES = (1, 4, 16, 32, 64, 96, 128)
REPLAY = r"""
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

#define GIB(n) (UINT64_C(n) << 30)
static const char *mode;
static size_t live, calls;
static void *address;

static void *reserve(void *hint, size_t length, int protection, int flags, int fd, off_t offset) {
    assert(!live && ++calls <= 7);
    assert(!hint && protection == PROT_NONE && flags == (MAP_PRIVATE | MAP_ANON));
    assert(fd == -1 && !offset && length && length <= GIB(128));
    if (!strcmp(mode, "deny") || (!strcmp(mode, "partial") && length == GIB(32))) {
        errno = ENOMEM;
        return MAP_FAILED;
    }
    live = length;
    // NULL is a valid return. Other synthetic addresses must never be read.
    address = length == GIB(1) ? NULL : (void *)(uintptr_t)0x4000;
    errno = EBUSY;
    return address;
}

static int release(void *base, size_t length) {
    assert(live && length == live && base == address);
    if (!strcmp(mode, "release-error") && length == GIB(16)) {
        errno = EINVAL;
        return -1;
    }
    live = 0;
    errno = EBUSY;
    return 0;
}

#define mmap reserve
#define munmap release
#include "MacWSAddressSpace.h"

int main(int argc, char **argv) {
    assert(argc == 2);
    mode = argv[1];
    if (!strcmp(mode, "math")) {
        const uintptr_t top = UINTPTR_MAX - (GIB(128) - 1);
        assert(!MacWSFitsAligned96GiB(0, 0));
        assert(!MacWSFitsAligned96GiB(0, GIB(96) - 1));
        assert(MacWSFitsAligned96GiB(GIB(32), GIB(96)));
        assert(!MacWSFitsAligned96GiB(1, GIB(128) - 2));
        assert(MacWSFitsAligned96GiB(1, GIB(128) - 1));
        assert(MacWSFitsAligned96GiB(top, GIB(128)));
        assert(!MacWSFitsAligned96GiB(top + 1, GIB(128)));
        assert(!MacWSFitsAligned96GiB(UINTPTR_MAX, GIB(96)));
        return 0;
    }
    if (!strcmp(mode, "output-error")) assert(close(STDOUT_FILENO) == 0);
    int result = MacWSInspectAddressSpace();
    if (!strcmp(mode, "release-error")) assert(calls == 3 && live == GIB(16));
    else if (!strcmp(mode, "output-error")) assert(calls == 1 && !live);
    else assert(calls == 7 && !live);
    return result;
}
"""


@unittest.skipUnless(shutil.which("cc") and sys.maxsize > 2**32, "requires 64-bit C compiler")
class AddressSpaceReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.program = Path(directory.name) / "replay"
        subprocess.run(["cc", "-std=c11", "-D_DEFAULT_SOURCE", "-Wall", "-Wextra", "-Werror",
                        "-I", HEADERS, "-x", "c", "-", "-o", cls.program],
                       input=REPLAY, text=True, check=True)

    def replay(self, mode, status=0):
        result = subprocess.run([self.program, mode], capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, status, result.stderr)
        self.assertEqual(result.stderr, "")
        return result.stdout.splitlines()

    def test_exact_sizes_single_live_reservation_and_anonymous_output(self):
        for mode in ("success", "partial", "deny"):
            with self.subTest(mode=mode):
                expected = []
                for gib in SIZES:
                    if mode == "deny" or (mode == "partial" and gib == 32):
                        fields = f"mapped=no errno={errno.ENOMEM} released=na release-errno=0 aligned96=na"
                    else:
                        aligned = "yes" if gib == 128 else "na"
                        fields = f"mapped=yes errno=0 released=yes release-errno=0 aligned96={aligned}"
                    expected.append(f"address-space gib={gib} {fields}")
                self.assertEqual(self.replay(mode), expected)

    def test_failed_release_is_reported_and_stops_immediately(self):
        rows = self.replay("release-error", 1)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[-1], "address-space gib=16 mapped=yes errno=0 released=no "
                         f"release-errno={errno.EINVAL} aligned96=na")

    def test_failed_output_stops_after_release(self):
        self.assertEqual(self.replay("output-error", 1), [])

    def test_aligned_subrange_boundaries_and_address_overflow(self):
        self.assertEqual(self.replay("math"), [])


if __name__ == "__main__":
    unittest.main()
