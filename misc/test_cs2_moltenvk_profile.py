"""Portable checks for the optional CS2 Metal source and native replay inputs."""
import hashlib
import json
from pathlib import Path
import re
import runpy
import tempfile
import unittest

PROFILE = Path(__file__).resolve().parents[1] / "ports/cs2/moltenvk"


class CS2MetalProfile(unittest.TestCase):
    def test_entire_source_delta_is_accounted_for(self):
        manifest = json.loads((PROFILE / "manifest.json").read_text())
        patch = (PROFILE / "macpad-runtime.patch").read_bytes()
        self.assertEqual(hashlib.sha256(patch).hexdigest(), manifest["patch_sha256"])
        names = re.findall(r"^diff --git a/(\S+) b/\1$", patch.decode(), re.MULTILINE)
        self.assertCountEqual(names, manifest["files"])
        for hashes in manifest["files"].values():
            self.assertRegex(hashes["after_sha256"], r"^[0-9a-f]{64}$")
        self.assertNotEqual(manifest["built_artifact_sha256"], manifest["prior_artifact_sha256"])
        self.assertIn(f'+\tset(MVK_GIT_REV "{manifest["pipeline_cache_revision"]}")', patch.decode())

    def test_verify_rejects_missing_and_modified_source(self):
        verify = runpy.run_path(str(PROFILE / "prepare.py"))["verify"]
        expected = hashlib.sha256(b"original").hexdigest()
        manifest = {"files": {"file": {"after_sha256": expected}}}
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            with self.assertRaisesRegex(ValueError, "after_sha256 mismatch"):
                verify(source, manifest, "after_sha256")
            (source / "file").write_bytes(b"original")
            verify(source, manifest, "after_sha256")
            (source / "file").write_bytes(b"modified")
            with self.assertRaisesRegex(ValueError, "after_sha256 mismatch"):
                verify(source, manifest, "after_sha256")
