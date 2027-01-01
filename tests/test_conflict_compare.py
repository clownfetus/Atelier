# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Compare full-size RGBA while producing small, read-only previews."""
import base64
import io
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atelier import conflict_compare


class Compare(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.a, self.b = (Path(root.name, side+'.png') for side in ('a','b'))

    def test_subpixel_map_catches_hidden_rgb_and_alpha_in_an_odd_sized_image(self):
        image = Image.new('RGBA',(1023,513),(17,33,89,0))
        image.save(self.a)
        image.putpixel((1022,512),(18,33,89,0))
        image.putpixel((0,0),(17,33,89,1))
        image.save(self.b)
        report = conflict_compare.compare_pngs(self.a, self.b)
        diff = report['delta']
        self.assertEqual((diff['count'], diff['alpha_count'], diff['total']), (2, 1, 1023*513))
        self.assertEqual((report['installed']['alpha_max'],report['outgoing']['alpha_max']), (0,1))
        with Image.open(io.BytesIO(base64.b64decode(diff['map'].split(',')[1]))) as marked:
            self.assertLessEqual(max(marked.size), 448)
            self.assertEqual(marked.getpixel((0,0)), marked.getpixel((marked.width-1,marked.height-1)))
            self.assertNotEqual(marked.getpixel((0,0)), marked.getpixel((1,1)))

    def test_rgb_and_equivalent_opaque_rgba_match(self):
        img = Image.new('RGB', (19,8), 'navy')
        img.save(self.a)
        img.convert('RGBA').save(self.b)
        result = conflict_compare.compare_pngs(self.a,self.b)
        self.assertEqual(result['delta']['count'], 0)
        self.assertEqual(result['installed']['alpha_min'], 255)

    def test_no_rescaling_to_imply_a_match(self):
        Image.new('RGBA',(1,2)).save(self.a)
        Image.new('RGBA',(2,1)).save(self.b)
        self.assertIsNone(conflict_compare.compare_pngs(self.a,self.b)['delta'])


if __name__ == '__main__':
    unittest.main()
