"""Run hostd's actual path/lock code while a disposable import is paused."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import fcntl
import os
import shutil
import sys
import threading
import unittest
from unittest.mock import patch

if __package__:
    from . import test_hostd_modules as host, test_macws_apps_install as fixtures
else:
    import test_hostd_modules as host
    import test_macws_apps_install as fixtures

install, maintenance = fixtures.install, fixtures.maintenance


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang") and shutil.which("codesign"),
                     "macOS and Apple compiler required")
class ImportContention(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Reuse the real native resolver subprocess and Universal test bundle.
        class Resolver(host.ApplicationPathTests):
            pass

        class Fixture(fixtures.SignedAppInstall):
            pass

        for helper in (Resolver, Fixture):
            helper.setUpClass()
            cls.addClassCleanup(helper.doClassCleanups)
        cls.resolver = Resolver()
        cls.fixture = Fixture()

    def setUp(self):
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.root = self.fixture.root
        self.apps = self.fixture.apps
        self.resolver.root = self.root
        self.other = "/Users/mobile/Applications/Other.app"

    def unrelated_launch(self, *, allowed=True):
        target = self.other + "/" + str(self.fixture.executable)
        result = self.resolver.resolve(self.other, target if allowed else None)
        if not allowed:
            self.assertIn("正在维护", result)

    @contextmanager
    def paused(self, module, name, **options):
        entered, release = threading.Event(), threading.Event()
        original = getattr(module, name)

        def stop_once(*args, **kwargs):
            if not entered.is_set():
                entered.set()
                if not release.wait(15):
                    raise TimeoutError("test did not release importer")
            return original(*args, **kwargs)

        with patch.object(module, name, stop_once), ThreadPoolExecutor(max_workers=1) as pool:
            task = pool.submit(install.install, self.fixture.source, self.root, **options)
            try:
                if not entered.wait(5):
                    task.result(timeout=1)
                    self.fail(f"import never reached {name}")
                yield task
            finally:
                release.set()

    def test_launch_during_extract_and_preview_but_no_competing_writer(self):
        shutil.copytree(self.fixture.source, self.apps / "Other.app", symlinks=True)
        for preview in (True, False):
            with self.subTest(preview=preview), self.paused(install, "extract", preview=preview) as task:
                self.unrelated_launch()
                with self.assertRaisesRegex(ValueError, "正在安装"):
                    install.install(self.fixture.source, self.root, preview=True)
                with self.assertRaisesRegex(ValueError, "正在安装"):
                    maintenance.move(self.root, self.other, "1" * 32, restore=False)
            self.assertEqual(task.result()["installed"], not preview)
            self.assertEqual(self.fixture.target.exists(), not preview)
            self.assertFalse(list(self.apps.glob(".macpad-import-*")))

    def test_launch_racing_commit_preserves_old_app_and_cleans_receipt(self):
        first, proposal = self.fixture.prepare_update()
        with fixtures.components.directory(self.apps) as reader:
            with self.paused(maintenance, "_tree_digest", update=proposal) as task:
                self.resolver.resolve(first["path"], first["path"] + "/" + str(self.fixture.executable))
                fcntl.flock(reader, fcntl.LOCK_SH | fcntl.LOCK_NB)
            with self.assertRaisesRegex(ValueError, "正在安装"):
                task.result()
        self.fixture.verify_copy(first)
        self.assertEqual([p.name for p in (self.apps.parent / maintenance.STORE).iterdir()],
                         [first["receipt"]])
        self.assertTrue(install.install(self.fixture.source, self.root, update=proposal)["installed"])

    def test_exclusive_at_publication_and_released_afterwards(self):
        shutil.copytree(self.fixture.source, self.apps / "Other.app", symlinks=True)
        with self.paused(maintenance, "_move", offer_update=True) as task:
            self.unrelated_launch(allowed=False)
        self.assertTrue(task.result()["installed"])
        self.unrelated_launch()

    def test_replaced_directory_does_not_receive_app_or_cleanup(self):
        # After the staged bundle is open, replace its parent path. Both
        # original fds remain readable, so the final identity check matters.
        with self.paused(maintenance, "_fingerprint", offer_update=True) as task:
            stage = next(self.apps.glob(".macpad-import-*"))
            old = self.apps.with_name("Previous")
            self.apps.rename(old)
            stage.mkdir(parents=True)
            sentinel = stage / "unrelated"
            sentinel.write_bytes(b"preserve")
        with self.assertRaisesRegex(ValueError, "已变化"):
            task.result()
        self.assertEqual(list(old.iterdir()), [])
        self.assertEqual(sentinel.read_bytes(), b"preserve")
        self.assertFalse(self.fixture.target.exists())

    def test_library_swap_during_update_process_check_keeps_both_locations(self):
        first, proposal = self.fixture.prepare_update()
        old = self.apps.with_name("Previous")
        with self.paused(maintenance, "_ensure_closed", update=proposal) as task:
            self.apps.rename(old)
            self.apps.mkdir()
        with self.assertRaisesRegex(ValueError, "已变化"):
            task.result()
        self.assertEqual(list(self.apps.iterdir()), [])
        self.apps.rmdir()
        old.rename(self.apps)
        self.fixture.verify_copy(first)
        self.assertEqual(maintenance.removed(self.root), [])

    def test_source_changed_after_extract_cancels_preview_and_publication(self):
        for preview in (True, False):
            with self.subTest(preview=preview), self.paused(install, "_component_pages", preview=preview) as task:
                source = self.fixture.source
                os.utime(source, ns=(0, source.stat().st_mtime_ns + 10**9))
            with self.assertRaisesRegex(ValueError, "源文件"):
                task.result()
            self.assertEqual(list(self.apps.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
