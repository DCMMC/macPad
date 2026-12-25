"""Verify the separate, pinned game hook and exercise its submit parser on macOS."""
from pathlib import Path
import hashlib
import json
import re
import runpy
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "ports/cs2/libmachook"
PATCH = PROFILE / "game-input-runtime.patch"
MANIFEST = json.loads((PROFILE / "manifest.json").read_text())


def implementation(source):
    """Compile unchanged prepared code, excluding file I/O and the submit recorders."""
    text = (source / "libmachook/mac_hooks.m").read_text()
    parts = []
    for start, stop in (
        ("static bool macws_cs2_command_profile_enabled(", "static bool macws_jit_trace_enabled("),
        ("struct macws_submit_diag_result {", "// Completion errors are asynchronous"),
        ("#define MACWS_AGX_KCMD_INSPECT_MAX", "#define MACWS_FAST_SUBMIT_RING_COUNT"),
        ("static uint64_t macws_strip_user_pointer(", "static void macws_submit_hex("),
        ("static int macws_submit_bytes_are_zero(", "// DIAGNOSTIC-ONLY semantic-field"),
        ("static unsigned macws_translate_agx_wrapped_single_subtype1(",
         "// macOS 13.4 and iOS 16.3 use different IOSurface"),
    ):
        first = text.index(start)
        parts.append(text[first:text.index(stop, first)])
    harness = (PROFILE / "submit-replay.c").read_text()
    return harness.replace("/* PREPARED_SUBMIT_IMPLEMENTATION */", "\n".join(parts))


def fixtures():
    framing = runpy.run_path(str(ROOT / "misc/test_agx_trailerless_compute.py"))
    command, segments = framing["record"](), framing["segments"](2)
    before = command * 2 + segments
    expected = command[:0x1d0] + command[0x1e0:]
    for off, value in ((4, 0x1e0), (0x28, 0x1d8), (0x2c, 0x1a8)):
        struct.pack_into("<I", expected, off, value)
    for i in range(2):
        struct.pack_into("<II", segments, 0x18 + i * 0xa0, i * 0x1e0, (i + 1) * 0x1e0)
    wrapped = runpy.run_path(str(ROOT / "misc/test_agx_zero_depth.py"))
    command, nested, direct, direct_list = wrapped["wrapped_fixture"]()
    return before + command + nested, expected * 2 + segments + direct + direct_list


class CS2HookProfile(unittest.TestCase):
    def test_profile(self):
        patch = PATCH.read_bytes()
        self.assertEqual(hashlib.sha256(patch).hexdigest(), MANIFEST["patch_sha256"])
        names = re.findall(r"^diff --git a/(\S+) b/\1$", patch.decode(), re.MULTILINE)
        self.assertCountEqual(names, MANIFEST["files"])
        self.assertIn("libmachook/Metal_hooks.x", names)
        self.assertNotEqual(MANIFEST["prior_game_hook_sha256"], MANIFEST["game_input_hook_sha256"])
        self.assertNotIn("CS2-TEXTURE", patch.decode())

    def test_prepare_and_submit(self):
        if not shutil.which("git"):
            self.skipTest("requires Git and the pinned source commit")
        base = MANIFEST["base_commit"]
        rev = subprocess.run(["git", "cat-file", "-e", base + "^{commit}"], cwd=ROOT,
                             stderr=subprocess.DEVNULL)
        if rev.returncode:
            self.skipTest("pinned upstream commit absent in this checkout")
        verify = runpy.run_path(str(PROFILE / "prepare.py"))["verify"]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for path, info in MANIFEST["files"].items():
                if info["before_sha256"] is None:
                    continue
                data = subprocess.check_output(["git", "show", base + ":" + path], cwd=ROOT)
                (root / path).parent.mkdir(exist_ok=True)
                (root / path).write_bytes(data)
            verify(root, MANIFEST, "before_sha256")
            subprocess.run(["git", "apply", "--unidiff-zero", str(PATCH)], cwd=root, check=True)
            verify(root, MANIFEST, "after_sha256")
            if sys.platform == "darwin":
                exe = root / "submit"
                subprocess.run(["clang", "-O2", "-Wall", "-Werror", "-Wno-unused-variable",
                                "-Wno-unused-function", "-Wno-unused-but-set-variable", "-Iinclude",
                                "-x", "c", "-", "-o", str(exe)], cwd=root,
                               input=implementation(root), text=True, check=True)
                before, expected = fixtures()
                run = subprocess.run([str(exe)], input=before, capture_output=True, timeout=20)
                self.assertEqual(run.returncode, 0, run.stderr.decode())
                self.assertEqual(run.stdout, expected)
                trace = run.stderr.decode().splitlines()
                missing = [line for line in trace if "AGX-SPAN missing" in line]
                self.assertEqual(len(missing), 2, trace)
                for seq, line in enumerate(missing, 1):
                    self.assertIn(f"sequence={seq} inspected=0 entries=1 bytes=56 rejected=0x10 ", line)
                invalid = [line for line in trace if "AGX-SPAN invalid-command" in line]
                self.assertEqual(len(invalid), 1, trace)
                self.assertIn("sequence=2 ", invalid[0])
            (root / "libmachook/mac_hooks.m").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "after_sha256 mismatch"):
                verify(root, MANIFEST, "after_sha256")
