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
    + b"".join(b'\t"%s"\t"%s"\r\n' % item for item in profile["LOW_PRESET"].items())
    + b'\t"setting.r_low_latency"\t"1"\r\n}\r\n'
)
RESTORED_PROFILE = (
    PROVISIONED_PROFILE.replace(b'samples"\t"0"', b'samples"\t"2"')
    .replace(b'fsr_detail"\t"3"', b'fsr_detail"\t"2"')
    .replace(b'shadow_quality"\t"0"', b'shadow_quality"\t"1"')
    .replace(b'texture_detail"\t"0"', b'texture_detail"\t"1"')
)


class TestCS2VideoProfile(unittest.TestCase):
    def test_only_video_preset_changes_and_backup_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cs2_video.txt"
            path.write_bytes(RESTORED_PROFILE)
            backup = path.with_name(path.name + profile["BACKUP_SUFFIX"])
            self.assertTrue(normalize(path))
            self.assertEqual(path.read_bytes(), PROVISIONED_PROFILE)
            self.assertEqual(backup.read_bytes(), RESTORED_PROFILE)
            self.assertFalse(normalize(path))
            path.write_bytes(PROVISIONED_PROFILE.replace(b'samples"\t"0"', b'samples"\t"4"'))
            self.assertTrue(normalize(path))
            self.assertEqual(path.read_bytes(), PROVISIONED_PROFILE)
            self.assertEqual(backup.read_bytes(), RESTORED_PROFILE)

    def test_missing_other_gpu_and_ambiguous_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cs2_video.txt"
            self.assertFalse(normalize(path))
            for original in (
                RESTORED_PROFILE.replace(b"218300935", b"1"),
                RESTORED_PROFILE.replace(b"}", b'"setting.msaa_samples" "4"\r\n}'),
                RESTORED_PROFILE.replace(b'\t"setting.videocfg_fsr_detail"\t"2"\r\n', b""),
            ):
                path.write_bytes(original)
                self.assertFalse(normalize(path))
                self.assertEqual(path.read_bytes(), original)
            self.assertFalse(path.with_name(path.name + profile["BACKUP_SUFFIX"]).exists())
