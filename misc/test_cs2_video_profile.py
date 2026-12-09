from pathlib import Path
import runpy
import tempfile
import unittest


profile = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "layout/usr/macOS/bin/macws_cs2_video_profile.py")
)
normalize = profile["normalize"]
PROVISIONED_PROFILE = (
    b'"video.cfg"\r\n{\r\n'
    b'\t"Version" "17"\r\n\t"VendorID" "4203"\r\n\t"DeviceID" "218300935"\r\n'
    b'\t"setting.msaa_samples"\t"2"\r\n\t"setting.videocfg_fsr_detail" "2"\r\n}\r\n'
)


class TestCS2VideoProfile(unittest.TestCase):
    def test_only_msaa_changes_and_backup_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cs2_video.txt"
            path.write_bytes(PROVISIONED_PROFILE)
            backup = path.with_name(path.name + profile["BACKUP_SUFFIX"])
            self.assertTrue(normalize(path))
            updated = PROVISIONED_PROFILE.replace(b'samples"\t"2"', b'samples"\t"0"')
            self.assertEqual(path.read_bytes(), updated)
            self.assertEqual(backup.read_bytes(), PROVISIONED_PROFILE)
            self.assertFalse(normalize(path))
            path.write_bytes(updated.replace(b'samples"\t"0"', b'samples"\t"4"'))
            self.assertTrue(normalize(path))
            self.assertEqual(path.read_bytes(), updated)
            self.assertEqual(backup.read_bytes(), PROVISIONED_PROFILE)

    def test_missing_other_gpu_and_ambiguous_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cs2_video.txt"
            self.assertFalse(normalize(path))
            for original in (
                PROVISIONED_PROFILE.replace(b"218300935", b"1"),
                PROVISIONED_PROFILE.replace(b"}", b'"setting.msaa_samples" "4"\r\n}'),
            ):
                path.write_bytes(original)
                self.assertFalse(normalize(path))
                self.assertEqual(path.read_bytes(), original)
            self.assertFalse(path.with_name(path.name + profile["BACKUP_SUFFIX"]).exists())
