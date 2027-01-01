# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""KTX2 preview containers preserve the original shipped colour blocks."""
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

from atelier.preview_texture import read_colour_mips, wrap_colour_mips


class ShowcaseTextureTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.source = Path(self.directory.name) / 'costume'

    def test_streamed_blocks_keep_base_dimensions_and_original_mips(self):
        # The declared 4096 mip is absent. The optional sidecar starts at 2048,
        # with two smaller contiguous levels in the streamed bulk sidecar.
        levels = (b'a' * 2097152, b'b' * 524288, b'c' * 131072)
        self.source.with_suffix('.uptnl').write_bytes(levels[0])
        self.source.with_suffix('.ubulk').write_bytes(b''.join(levels[1:]))
        result = read_colour_mips(self.source, 4096, 4096, 'DXT1', {'s3tc'})
        self.assertEqual(result, (2048, 2048, levels))
        container = wrap_colour_mips(2048, 2048, 'DXT1', levels)
        self.assertEqual(container[:12], b'\xabKTX 20\xbb\r\n\x1a\n')
        self.assertEqual(struct.unpack_from('<9I', container, 12), (134, 1, 2048, 2048, 0, 0, 1, 3, 0))
        for level, original in enumerate(levels):
            offset, size, uncompressed = struct.unpack_from('<3Q', container, 80 + level * 24)
            self.assertEqual((offset % 8, size, uncompressed), (0, len(original), len(original)))
            self.assertEqual(container[offset:offset + size], original)

    def test_original_bc3_bulk_can_start_at_the_first_available_mip(self):
        # The exact rectangular mip series survives without a separate top mip.
        widths = (2097152, 524288, 131072)
        levels = tuple(b'x' * count for count in widths)
        self.source.with_suffix('.ubulk').write_bytes(b''.join(levels))
        self.assertEqual(read_colour_mips(self.source, 4096, 2048, 'DXT5', {'s3tc'}), (2048, 1024, levels))
        self.assertEqual(struct.unpack_from('<I', wrap_colour_mips(2048, 1024, 'DXT5', levels), 12)[0], 138)

    def test_skip_unsupported_formats_small_maps_and_incomplete_chains(self):
        self.source.with_suffix('.uptnl').write_bytes(b'x' * 2097152)
        self.source.with_suffix('.ubulk').write_bytes(b'x' * 524289)
        for w, h, fmt, support in ((2048, 2048, 'DXT1', {'bptc'}),
                                   (2048, 2048, 'BC4', {'s3tc'}),
                                   (1024, 1024, 'DXT1', {'s3tc'}),
                                   (2048, 2048, 'DXT1', {'s3tc'})):
            with self.subTest(fmt=fmt, support=support, width=w):
                self.assertIsNone(read_colour_mips(self.source, w, h, fmt, support))


@unittest.skipUnless(shutil.which('node'), 'Node is unavailable')
class ShowcaseTextureFrontendTests(unittest.TestCase):
    def test_comparison_texture_lifecycle(self):
        result = subprocess.run(
            ['node', '--test', str(Path(__file__).with_suffix('.mjs').resolve())],
            capture_output=True, text=True, encoding='utf-8', timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
