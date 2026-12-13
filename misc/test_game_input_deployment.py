"""Exercise byte validation and signed-vnode replacement on real temp files."""
import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
SPEC=importlib.util.spec_from_file_location('game_installer',ROOT/'misc/install_game_input_artifacts.py')
INSTALLER=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(INSTALLER)


class GameInputDeploymentTests(unittest.TestCase):
    def test_publish_keeps_the_preexisting_signed_inode_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            target=Path(directory)/'signed';candidate=Path(directory)/'candidate'
            target.write_bytes(b'old signed image');candidate.write_bytes(b'new signed image')
            old_inode=target.stat().st_ino
            with target.open('rb') as live:
                INSTALLER.publish_file(candidate,target,INSTALLER.sha(candidate),owner=None)
                self.assertNotEqual(old_inode,target.stat().st_ino)
                self.assertEqual(live.read(),b'old signed image')
            self.assertEqual(target.read_bytes(),b'new signed image')

    def test_hash_failure_preserves_original_and_cleans_staged_inode(self):
        with tempfile.TemporaryDirectory() as directory:
            target=Path(directory)/'signed';candidate=Path(directory)/'candidate'
            target.write_bytes(b'old');candidate.write_bytes(b'wrong bytes')
            with self.assertRaises(RuntimeError):
                INSTALLER.publish_file(candidate,target,hashlib.sha256(b'expected').hexdigest(),owner=None)
            self.assertEqual(target.read_bytes(),b'old')
            self.assertEqual(list(Path(directory).glob('signed.next.*')),[])


if __name__=='__main__':unittest.main()
