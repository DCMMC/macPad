"""Run --sync-only with native Bash and Git, replacing only network commands."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


PIPELINE = Path(__file__).with_name("device_pipeline.sh")


class ShaderTools(unittest.TestCase):
    def test_metal_and_hostd_deploy_one_coherent_tool_set(self):
        source = PIPELINE.read_text()
        self.assertIn("metal) deploy_shader_tools; build_hostd; build_libmachook", source)
        self.assertIn("hostd) deploy_runtime_assets; build_hostd", source)
        runtime = source.split("deploy_runtime_assets() {")[1].split("build_full() {")[0]
        self.assertIn("workspace) build_workspace; deploy_runtime_assets", source)
        self.assertLess(runtime.index("verify-file-icon"), runtime.index("deploy_shader_tools"))
        self.assertLess(runtime.index("verify-image-filter"), runtime.index("macos_gui.sh"))
        shaders = source.split("deploy_shader_tools() {")[1].split("deploy_runtime_assets() {")[0]
        for module in ("metal2metal_reader.py", "repack_metallib_macabi.py"):
            self.assertIn(module, shaders)
            self.assertNotIn(module, source.split("build_hostd() {")[1].split("sync_app_reader() {")[0])


@unittest.skipUnless(Path("/bin/bash").exists() and shutil.which("git"), "Bash and Git required")
class SourceMetadata(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.parent = root / "container"
        self.project = self.parent / "source archive"
        self.script = self.project / "misc/device_pipeline.sh"
        self.script.parent.mkdir(parents=True)
        shutil.copyfile(PIPELINE, self.script)
        self.marker = root / "destination/.macws-source-sync"
        self.marker.parent.mkdir()
        self.calls = root / "calls"
        self.env = dict(HOME=str(root), PATH=f"{root}:{os.environ['PATH']}",
                        GIT_CONFIG_NOSYSTEM="1", GIT_CEILING_DIRECTORIES=str(root),
                        MACWS_REMOTE_PROJECT=str(self.marker.parent), MACWS_DEVICE="offline",
                        CALLS=str(self.calls))
        for name, body in {
            "rsync": 'echo "$1" >> "$CALLS"\nif [[ "$1" == -rcln ]]; then exit "${VERIFY_RC:-0}"; fi',
            "ssh": 'echo marker >> "$CALLS"\nexec /bin/bash -c "${!#}"',
        }.items():
            tool = root / name
            tool.write_text("#!/bin/bash\nset -eu\n" + body + "\n")
            tool.chmod(0o700)

    def git(self, path, *args):
        return subprocess.run(["git", "-C", path, *args], env=self.env, check=True,
                              capture_output=True, text=True, timeout=10).stdout.strip()

    def checkout(self, path):
        self.git(path, "init", "-q")
        self.git(path, "add", ".")
        self.git(path, "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
                 "commit", "-qm", "fixture")
        return self.git(path, "rev-parse", "HEAD")

    def sync(self, head="unknown", dirty="unknown", *, fail=False):
        result = subprocess.run(["/bin/bash", self.script, "--sync-only"], cwd=self.parent,
                                env=self.env, capture_output=True, text=True, timeout=10)
        calls = self.calls.read_text().splitlines()
        if fail:
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(calls, ["-rlpc", "-rcln"])
            self.assertFalse(self.marker.exists())
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["-rlpc", "-rcln", "marker"])
        self.assertEqual(self.marker.read_text(),
                         f"schema=1\nlocal_head={head}\ndirty_paths={dirty}\n")

    def test_archive_without_git(self):
        self.sync()

    def test_archive_inside_unrelated_checkout(self):
        self.checkout(self.parent)
        self.sync()

    def test_clean_checkout(self):
        self.sync(self.checkout(self.project), 0)

    def test_no_commit_still_reads_the_index(self):
        self.git(self.project, "init", "-q")
        self.git(self.project, "add", ".")
        self.sync("unknown", 1)

    def test_nested_checkout_does_not_use_parent_git_environment(self):
        self.checkout(self.parent)
        head = self.checkout(self.project)
        self.env.update(GIT_DIR=str(self.parent / ".git"), GIT_WORK_TREE=str(self.parent))
        self.sync(head, 0)

    def test_modified_checkout(self):
        head = self.checkout(self.project)
        self.script.write_text(self.script.read_text() + "\n# local change\n")
        (self.project / "new file").write_text("untracked")
        self.sync(head, 2)

    def test_linked_worktree(self):
        repo = self.parent / "original"
        self.project.rename(repo)
        head = self.checkout(repo)
        self.git(repo, "worktree", "add", "-q", "--detach", self.project, head)
        self.assertTrue((self.project / ".git").is_file())
        self.sync(head, 0)

    def test_bad_index_fails_without_publishing_clean_status(self):
        self.checkout(self.project)
        (self.project / ".git/index").write_bytes(b"broken index")
        self.sync(fail=True)

    def test_content_check_failure_still_blocks_publication(self):
        self.env["VERIFY_RC"] = "23"
        self.sync(fail=True)
