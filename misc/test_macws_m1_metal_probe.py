"""Run the actual paired compute probe and reject stale GPU output."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SOURCE = Path(__file__).with_name('macws_m1_metal_probe.m')


@unittest.skipUnless(sys.platform == 'darwin' and shutil.which('xcrun'),
                     'requires a Mac with the Metal SDK')
class MetalProbe(unittest.TestCase):
    def run_probe(self, source):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'probe'
            subprocess.run(['xcrun', 'clang', '-O2', '-Wall', '-Wextra', '-Werror',
                            '-fobjc-arc', '-fblocks', '-framework', 'Metal',
                            '-framework', 'Foundation', '-x', 'objective-c', '-',
                            '-o', str(binary)], input=source, text=True, check=True)
            result = subprocess.run([binary], text=True, capture_output=True, timeout=15)
        if 'metal-probe: no device' in result.stderr or 'metal-probe: thermal' in result.stderr:
            self.skipTest(result.stderr.strip())
        return result

    def test_native_completion_and_readback(self):
        run = self.run_probe(SOURCE.read_text())
        self.assertEqual(run.returncode, 0, run.stderr)
        data = json.loads(run.stdout)
        self.assertEqual(data['target'], 'macOS')
        self.assertEqual(data['probe'], 'mix32-v1')
        self.assertEqual((data['words'], data['rounds'], data['group_size']),
                         (262144, 256, 128))
        self.assertEqual(data['reference_hash'], 'a3f5ce22')
        self.assertEqual(data['samples'], 24)
        self.assertEqual(data['verified_including_warmup'], 25)
        self.assertGreater(data['workload_ms'], 0)
        self.assertLess(data['workload_ms'], 1500)
        self.assertTrue(0 <= data['gpu_samples'] <= 24)
        self.assertEqual(data['gpu'] is None, data['gpu_samples'] != 24)
        for stage in ('commit_to_completion', 'gpu'):
            if stage == 'gpu' and data[stage] is None:
                continue
            self.assertGreater(data[stage]['p50_ms'], 0)
            self.assertGreaterEqual(data[stage]['p95_ms'], data[stage]['p50_ms'])

    def test_stale_warmup_result_is_rejected(self):
        # Keep the CPU validation intact and produce the warm-up words twice.
        source = SOURCE.read_text().replace('out[i] = x ^ tag;', 'out[i] = x;')
        run = self.run_probe(source)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('mismatch tag=1 word=0', run.stderr)
        self.assertEqual(run.stdout, '')


if __name__ == '__main__':
    unittest.main()
