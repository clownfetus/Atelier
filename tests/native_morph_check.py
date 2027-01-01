# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Exercise the built AtelierNative morph-check reader with synthetic buffers."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest


def buffer(*, elements=2, starts=(0, 1), counts=(1, 0), batches=1):
    # Two known deltas with index residuals 0, 2 and X residuals 0, 3.
    bits = 2 | (2 << 5) | (elements << 21)
    header = struct.pack('<III3iI3i', batches * 40, bits, 5, -2, 0, 0, 0, 0, 0, 0)
    packed = header * batches + struct.pack('<I', 0xe0) + bytes(28)
    bounds = struct.pack('<i', len(starts)) + bytes(len(starts) * 16)
    return (struct.pack('<i', len(packed) // 4) + packed + bounds * 2
            + struct.pack(f'<i{len(starts)}I', len(starts), *starts)
            + struct.pack(f'<i{len(counts)}I', len(counts), *counts)
            + struct.pack('<iff', batches, .5, .25))


class MorphCheck(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.source = Path(temp.name) / 'buffer.bin'
        self.output = self.source.with_suffix('.json')

    def check_buffer(self, data):
        self.source.write_bytes(data)
        return subprocess.run([NATIVE, 'morph-check', self.source, self.output],
                              capture_output=True, text=True, timeout=75)

    def test_decodes_known_deltas_and_empty_target(self):
        data = buffer()
        result = self.check_buffer(data)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('CUE4PARSE_MORPH_OK targets=2 batches=1', result.stdout)
        self.assertEqual(json.loads(self.output.read_bytes()), {
            'targets': [{'indices': [5, 8], 'deltas': [[-1, 0, 0, 0, 0, 0], [.5, 0, 0, 0, 0, 0]]},
                        {'indices': [], 'deltas': []}],
            'position_precision': .5, 'tangent_precision': .25, 'consumed': len(data)})

    def test_rejects_invalid_sizes_and_ranges_without_replacing_output(self):
        self.output.write_bytes(b'previous result')
        for data in (buffer()[:-1], buffer() + b'x', buffer(counts=(1,)),
                     buffer(starts=(1, 1)), buffer(elements=65),
                     buffer()[:-4] + struct.pack('<f', float('nan')),
                     buffer(starts=(0,) * 4097, counts=(0,) * 4097),
                     buffer(elements=64, batches=15626, starts=(0,), counts=(15626,)),
                     struct.pack('<i', 0x40000000) + bytes(28)):
            with self.subTest(size=len(data)):
                result = self.check_buffer(data)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertEqual(self.output.read_bytes(), b'previous result')
                self.assertEqual(set(self.output.parent.iterdir()), {self.source, self.output})

    def test_streams_across_report_chunks(self):
        result = self.check_buffer(buffer(elements=64, batches=256, starts=(0,), counts=(256,)))
        self.assertEqual(result.returncode, 0, result.stderr)
        target, = json.loads(self.output.read_bytes())['targets']
        self.assertEqual(len(target['indices']), 16384)
        self.assertEqual(len(target['deltas']), 16384)
        self.assertEqual(target['indices'][-1], 68)
        self.assertEqual(target['deltas'][-1], [-1, 0, 0, 0, 0, 0])

    def test_counts_reused_batch_ranges_against_the_aggregate_budget(self):
        result = self.check_buffer(buffer(elements=64, batches=11000, starts=(0,) * 3, counts=(11000,) * 3))
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertFalse(self.output.exists())

    def test_rejects_overlarge_file_before_parsing(self):
        with self.source.open('wb') as handle:
            handle.truncate(64 * 1024 * 1024 + 1)
        result = subprocess.run([NATIVE, 'morph-check', self.source, self.output],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('64 MiB', result.stderr)
        self.assertFalse(self.output.exists())


if __name__ == '__main__':
    NATIVE = Path(sys.argv.pop(1)).resolve()
    unittest.main(verbosity=2)
