# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Genuine OpenEXR fixtures exercised through Atelier's HDR TextureCube path."""
import atexit
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import OpenEXR

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
data = tempfile.TemporaryDirectory(prefix='atelier-exr-tests-')
atexit.register(data.cleanup)
os.environ['ATELIER_DATA_DIR'] = data.name
from atelier import config
from atelier.handlers import exr_panorama as E, hdr_texture as H


class ExrPanorama(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.rgb = np.ones((2, 4, 3), dtype=np.float32) * 2
        self.rgb[..., 0] = [2, 4, 8, 32]
        self.rgb[..., 1] = [[64], [2]]

    def write(self, pixels=None, *, header=None, rgba=False):
        pixels = self.rgb if pixels is None else pixels
        metadata = {'type': OpenEXR.scanlineimage, 'compression': OpenEXR.ZIP_COMPRESSION}
        metadata.update(header or {})
        channels = {name: np.ascontiguousarray(pixels[..., i]) for i, name in enumerate('RGB')}
        if rgba:
            channels['A'] = np.ones(pixels.shape[:2], dtype=np.float32)
        path = self.root / 'reflection.exr'
        OpenEXR.File(metadata, channels, num_threads=0).write(str(path))
        return path.read_bytes()

    def test_supported_linear_compression_preserves_rgb_and_alpha(self):
        for compression in (OpenEXR.NO_COMPRESSION, OpenEXR.ZIPS_COMPRESSION,
                            OpenEXR.ZIP_COMPRESSION, OpenEXR.PIZ_COMPRESSION):
            for dtype in (np.float16, np.float32):
                with self.subTest(compression=compression, dtype=dtype):
                    data = self.write(self.rgb.astype(dtype), header={'compression': compression})
                    decoded = E.decode(data)
                    self.assertEqual(decoded.dtype, np.float32)
                    np.testing.assert_array_equal(decoded[..., :3], self.rgb)
                    np.testing.assert_array_equal(decoded[..., 3], 1)

    def test_panorama_keeps_expected_face_directions_in_dds(self):
        with patch.object(H, '_texconv') as convert:
            cube = H.prepare(self.write(), 'Sky.EXR', 'PF_FloatRGBA', 1, self.root)
        convert.assert_not_called()
        self.assertEqual(H.read_dds(H.write_dds(cube)), cube)
        pixels = H.float_faces(cube, self.root)
        np.testing.assert_array_equal(pixels[:, 0, 0, 0], [6, 17, 6, 6, 20, 3])
        np.testing.assert_array_equal(pixels[:, 0, 0, 1], [33, 33, 64, 2, 33, 33])
        np.testing.assert_array_equal(pixels[:, 0, 0, 2], 2)
        np.testing.assert_array_equal(pixels[:, 0, 0, 3], 1)

    def test_larger_panorama_generates_linear_mips_and_tone_mapped_preview_separately(self):
        pixels = np.full((16, 32, 3), [0.25, 16, 128], dtype=np.float32)
        cube = H.prepare(self.write(pixels), 'Sky.exr', 'PF_FloatRGBA', 4, self.root)
        self.assertEqual(cube.size, 8)
        self.assertEqual(len(cube.mips), 4)
        for level, faces in enumerate(cube.mips):
            for face in faces:
                expected = np.empty((max(1, cube.size >> level) ** 2, 4), dtype=np.float16)
                expected[:] = [.25, 16, 128, 1]
                np.testing.assert_array_equal(np.frombuffer(face, dtype='<f2').reshape(-1, 4), expected)
        self.assertTrue(H.preview_png(cube, self.root).startswith(b'\x89PNG\r\n\x1a\n'))
        self.assertEqual(H.read_dds(H.write_dds(cube)), cube)

    def test_incompatible_headers_fail_before_native_decode(self):
        non_srgb = (.713, .293, .165, .830, .128, .044, .32168, .33767)
        for data in (self.write(self.rgb[:, :3]), self.write(rgba=True),
                     self.write(header={'compression': OpenEXR.DWAA_COMPRESSION}),
                     self.write(header={'chromaticities': non_srgb}),
                     self.write()[:100], b'not EXR'):
            with self.subTest(length=len(data)), patch.object(OpenEXR, 'File') as native:
                with self.assertRaises(ValueError):
                    E.decode(data)
                native.assert_not_called()

    def test_truncated_data_and_values_outside_template_range_fail(self):
        incomplete = self.write()[:-3]
        expected = {'nan': np.nan, 'inf': np.inf, 'high': 80000, 'low': -80000}
        for state, value in expected.items():
            pixels = self.rgb.copy()
            pixels[1, 0, 0] = value
            with self.subTest(state=state), self.assertRaisesRegex(ValueError, 'finite'):
                E.decode(self.write(pixels))
        with self.assertRaises(ValueError):
            E.decode(incomplete)

    def test_supported_precision_keeps_signed_values_for_float_templates(self):
        self.rgb[..., 2] = -2
        data = self.write()
        cube = H.prepare(data, 'signed.exr', 'PF_FloatRGBA', 1, self.root)
        np.testing.assert_array_equal(H.float_faces(cube, self.root)[..., 2], -2)
        with patch.object(H, '_texconv') as convert, self.assertRaisesRegex(ValueError, 'unsigned BC6H'):
            H.prepare(data, 'signed.exr', 'PF_BC6H', 1, self.root)
        convert.assert_not_called()

    def test_replacement_transaction_keeps_dds_and_preview_as_distinct_outputs(self):
        from atelier.handlers import texture
        from test_hdr_textures import pixels, template
        original, doc = template(self.root, H.from_float_faces(pixels(), 1))
        project_dir = self.root/'project'
        with config.project_context(str(project_dir)), \
             patch.object(texture, 'ensure_work_base', return_value=original), \
             patch.object(H, 'document', return_value=doc):
            gr = 'Fixtures/T_Cube'
            result = H.replace_project(gr, 'Sky.exr', self.write())
            base = Path(config.project_base(gr))
            self.assertTrue(result['hdr'])
            self.assertTrue(base.with_suffix('.png').read_bytes().startswith(b'\x89PNG'))
            cube = H.read_dds(base.with_suffix('.dds').read_bytes())
            self.assertEqual(H.float_faces(cube, self.root)[2, 0, 0, 1], 64)
            self.assertEqual(list(project_dir.rglob('*.exr')), [])

    def test_replace_endpoint_routes_exr_and_preserves_existing_preview_on_failure(self):
        from atelier.web import routes as R
        preview = self.root/'T_Cube.png'
        preview.write_bytes(b'saved preview')
        payload = self.write()
        upload = SimpleNamespace(raw_filename='Sky.EXR', filename='Sky.EXR', file=io.BytesIO(payload))
        request = SimpleNamespace(forms={'game_rel':'Fixtures/T_Cube'}, files={'file':upload})
        with patch.object(R, 'request', request), patch.object(R, '_import_base', return_value=str(preview.with_suffix(''))), \
             patch.object(H, 'replace_project', side_effect=ValueError('not a TextureCube')) as replace:
            result = json.loads(R.api_replace_texture())
        replace.assert_called_once_with('Fixtures/T_Cube', 'Sky.EXR', payload)
        self.assertFalse(result['ok'])
        self.assertEqual(preview.read_bytes(), b'saved preview')


if __name__ == '__main__':
    unittest.main()
