# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Test the fixture and oracle report parser without downloading or running texdiag."""
import atexit
import os
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from windows_dds_oracle import _metadata, _mse, make_cases


class OracleFixture(unittest.TestCase):
    def test_fixture_payloads_are_valid_and_distinct(self):
        environment = tempfile.TemporaryDirectory(prefix='atelier-dds-oracle-tests-')
        atexit.register(environment.cleanup)
        original_data = os.environ.get('ATELIER_DATA_DIR')
        try:
            os.environ['ATELIER_DATA_DIR'] = str(Path(environment.name)/'app-data')
            directory = Path(environment.name)
            cases = make_cases(directory)
        finally:
            if original_data is None:
                os.environ.pop('ATELIER_DATA_DIR', None)
            else:
                os.environ['ATELIER_DATA_DIR'] = original_data
        palettes = {'top': ((16, 8), (208, 36, 94, 78)),
                    'stripped': ((8, 4), (208, 36, 94, 78)),
                    'wrong-level': ((4, 2), (166, 72, 32, 132)),
                    'swapped-red-blue': ((8, 4), (94, 36, 208, 78)),
                    'opaque-alpha': ((8, 4), (208, 36, 94, 254))}
        for name, dds in cases.items():
            with self.subTest(name=name), Image.open(dds) as image:
                size, first = palettes[name]
                self.assertEqual(image.size, size)
                self.assertEqual(image.getpixel((0, 0)), first)
                if name in ('top', 'stripped'):
                    with Image.open(directory/f'{name}-reference.dds') as reference:
                        self.assertEqual(image.tobytes(), reference.tobytes())
                        self.assertEqual(image.getpixel((4, 0)), (20, 176, 110, 194))

    def test_output_parser_requires_each_field_and_channels(self):
        info = '''fixture.dds
        width = 8
       height = 4
        depth = 1
    mipLevels = 1
    arraySize = 1
       format = BC7_UNORM
    dimension = 2D
   alpha mode = Unknown
'''
        self.assertEqual(_metadata(info)['mipLevels'], 1)
        self.assertEqual(_metadata(info)['format'], 'BC7_UNORM')
        for incomplete in (info.replace('mipLevels = 1', ''), '', 'ERROR'):
            with self.assertRaises(ValueError):
                _metadata(incomplete)
        self.assertEqual(_mse('Result: 0.032920 (0.000000 0.000000 0.000000 0.032920) PSNR inf dB'),
                         [0., 0., 0., .032920])
        with self.assertRaises(ValueError):
            _mse('Result: 0.0')


if __name__ == '__main__':
    unittest.main(verbosity=2)
