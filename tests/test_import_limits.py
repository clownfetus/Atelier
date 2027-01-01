# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Exercise body, image and preview limits using small local fixtures."""
import atexit
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from wsgiref.util import setup_testing_defaults

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
scratch = tempfile.TemporaryDirectory(prefix='atelier-import-limits-')
os.environ['ATELIER_DATA_DIR'] = scratch.name
atexit.register(scratch.cleanup)
from atelier.handlers import dye
from atelier.web import routes
atexit.register(routes.shutdown, 5)


def http(path, body=None, *, query='', content_type='application/json', **options):
    env = {}
    setup_testing_defaults(env)
    stream = io.BytesIO(body or b'')
    env.update(PATH_INFO='/api/' + path, QUERY_STRING=query, **{'wsgi.input': stream})
    if body is not None:
        env.update(REQUEST_METHOD='POST', CONTENT_LENGTH=str(len(body)), CONTENT_TYPE=content_type)
    env.update(options)
    replies = []
    result = routes.app(env, lambda status, headers, exc_info=None: replies.append(int(status.split()[0])))
    try:
        return replies[0], b''.join(result), stream.tell()
    finally:
        if hasattr(result, 'close'):
            result.close()


class ImportLimits(unittest.TestCase):
    def test_large_or_indeterminate_uploads_are_refused_before_multipart_parsing(self):
        for path in ('audio/tools/run', 'replace_texture', 'private_texture/create'):
            for headers, expected in (({'CONTENT_LENGTH': str(6 * 1024**3)}, 413),
                                      ({'HTTP_TRANSFER_ENCODING': 'chunked'}, 411),
                                      ({'CONTENT_LENGTH': ''}, 411)):
                with self.subTest(path=path, headers=headers):
                    status, _, read = http(path, b'do not read', content_type='multipart/form-data; boundary=test',
                                           **headers)
                    self.assertEqual((status, read), (expected, 0))

    def test_private_upload_survives_until_job_completion_only(self):
        from atelier import private_texture
        payload = dict(gameRel='Characters/Common/Textures/T_Coat', replacement=True, bothForms=True, version='scope')
        body = (b'--test\r\nContent-Disposition: form-data; name="review"\r\n\r\n' + json.dumps(payload).encode()
                + b'\r\n--test\r\nContent-Disposition: form-data; name="file"; filename="new.png"\r\n'
                  b'Content-Type: image/png\r\n\r\nselected bytes\r\n--test--\r\n')
        with patch.object(routes, '_submit_job', return_value={'ok':True}) as job:
            status, response, _ = http('private_texture/create', body, content_type='multipart/form-data; boundary=test')
            self.assertEqual(status, 200, response)
            kind, _, work, cleanup = job.call_args.args
            self.assertEqual(kind, 'asset-add')
        with patch.object(private_texture, 'create') as create:
            try:
                work(None)
                image = create.call_args.kwargs['image']
                self.assertEqual(image.read_bytes(), b'selected bytes')
                create.assert_called_once_with(payload, image=image)
            finally:
                cleanup()
            self.assertFalse(image.exists())

    def test_multipart_whitespace_does_not_skip_the_size_limit(self):
        status, _, read = http('replace_texture', b'do not read', content_type=' multipart/form-data; boundary=test',
                               CONTENT_LENGTH=str(6 * 1024**3))
        self.assertEqual((status, read), (413, 0))

    def test_all_dye_routes_check_dimensions_before_decoding(self):
        with patch.object(dye, 'dye_slots', side_effect=AssertionError('read material')) as slots:
            for size in ('0', '-1', '2049', 'large', '', '1.5'):
                for route in ('dye_texture', 'dye_overlay'):
                    with self.subTest(route=route, size=size):
                        self.assertEqual(http(route, query='game_rel=Fixtures/MI&size=' + size)[0], 400)
            for size in (0, -1, 2049, 1.5, True, None):
                body = json.dumps({'game_rel': 'Fixtures/MI', 'size': size}).encode()
                for route in ('dye_preview', 'dye_download', 'mat_textures_download'):
                    with self.subTest(route=route, size=size):
                        self.assertEqual(http(route, body)[0], 400)
            slots.assert_not_called()

    def test_renderer_also_rejects_invalid_dimensions(self):
        with patch.object(dye, 'dye_slots', return_value=(None, None)) as slots:
            for render in (dye.dye_preview, dye.region_overlay):
                for size in (0, 2049):
                    with self.subTest(render=render, size=size), self.assertRaises(ValueError):
                        render('Fixtures/MI', size=size)
            slots.assert_not_called()

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=scratch.name)))
        self.target = self.root / 'Texture.png'
        self.target.write_bytes(b'original')
        self.enterContext(patch.object(routes, '_import_base', return_value=str(self.root / 'Texture')))

    def replace(self, size):
        png = io.BytesIO()
        Image.new('RGB', size, 'yellow').save(png, 'PNG')
        body = (b'--test\r\nContent-Disposition: form-data; name="game_rel"\r\n\r\nFixtures/Texture\r\n'
                b'--test\r\nContent-Disposition: form-data; name="file"; filename="new.png"\r\n'
                b'Content-Type: image/png\r\n\r\n' + png.getvalue() + b'\r\n--test--\r\n')
        _, payload, _ = http('replace_texture', body, content_type='multipart/form-data; boundary=test')
        return json.loads(payload)

    def test_png_replacement_preserves_alpha_channel_and_dimensions(self):
        self.assertTrue(self.replace((4, 3))['ok'])
        with Image.open(self.target) as image:
            self.assertEqual((image.size, image.mode, image.getpixel((0, 0))), ((4, 3), 'RGBA', (255, 255, 0, 255)))

    def test_oversized_side_is_refused_before_conversion(self):
        with patch.object(Image.Image, 'convert', side_effect=AssertionError('decoded')) as decode:
            self.assertFalse(self.replace((8193, 1))['ok'])
            decode.assert_not_called()
        self.assertEqual(self.target.read_bytes(), b'original')

    def test_pillow_bomb_warning_is_fatal(self):
        with patch.object(Image, 'MAX_IMAGE_PIXELS', 12):
            self.assertFalse(self.replace((4, 4))['ok'])
        self.assertEqual(self.target.read_bytes(), b'original')

    def test_encoded_pixel_and_output_limits_leave_no_partial_file(self):
        for limit in ('_MAX_REPLACEMENT_BYTES', '_MAX_REPLACEMENT_PIXELS', '_MAX_REPLACEMENT_PNG'):
            with self.subTest(limit=limit), patch.object(routes, limit, 8, create=True):
                self.assertFalse(self.replace((4, 4))['ok'])
                self.assertEqual(self.target.read_bytes(), b'original')
                self.assertEqual(list(self.root.iterdir()), [self.target])


if __name__ == '__main__':
    unittest.main()
