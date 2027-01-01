# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Exact stock cut-out metadata and preview cache, using generated images."""
import atexit
import json
from io import BytesIO
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from wsgiref.util import setup_testing_defaults

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_data = tempfile.TemporaryDirectory(prefix='atelier-fullskin-tests-')
os.environ['ATELIER_DATA_DIR'] = _data.name
from atelier import config, fullskin
from atelier.catalogue import Catalogue
from atelier.web import routes
atexit.register(lambda: (routes._observer.stop(), routes._observer.join(), _data.cleanup()))

SKIN = '1067300'
ASSET = 'UI/Textures/Show/Skin/FullSkin/img_skin_1067300_full.uasset'
CONTAINER = 'pakchunkUI-Windows.utoc'
URL = '/api/catalogue/fullskin/' + SKIN


def entry(path=ASSET, container=CONTAINER):
    return (path, container, 'Marvel/Content/Marvel/')


def request(url):
    env = {}
    setup_testing_defaults(env)
    path, _, query = url.partition('?')
    env.update(PATH_INFO=path, QUERY_STRING=query, REQUEST_METHOD='GET')
    received = []
    response = routes.app(env, lambda status, headers, exc_info=None: received.append((status, dict(headers))))
    try:
        data = b''.join(response)
    finally:
        if hasattr(response, 'close'):
            response.close()
    status, headers = received[0]
    return int(status.split()[0]), headers, data


def decode_fixture(game_rel, _container, scratch):
    assert game_rel == ASSET[:-7]
    png = scratch / 'original.png'
    image = Image.new('RGBA', (240, 360), (20, 30, 40, 127))
    image.putpixel((0, 0), (0, 0, 0, 0))
    image.save(png)
    return png


class FullSkin(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.find = self.enterContext(patch.object(fullskin.index, 'index_lookup',
                                    return_value={ASSET.lower(): entry()}))
        self.stamp = self.enterContext(patch.object(fullskin.asset_cache, 'source_stamp',
                                     return_value=[[51, 123], [96, 123]]))
        self.native = self.enterContext(patch.object(fullskin, '_native_preview', return_value=None))
        self.decode = self.enterContext(patch.object(fullskin, '_decode_original', side_effect=decode_fixture))
        self.enterContext(patch.object(config, '_CACHE', str(self.root)))

    def test_installed_skins_fill_missing_chooser_tiles_without_replacing_the_catalogue(self):
        from atelier.handlers import asset_labels
        portrait = 'UI/Textures/Show/Skin/img_skin_' + SKIN + '.uasset'
        self.find.return_value[portrait.lower()] = entry(portrait, 'Patch_-Windows_1.1.4265000_P.utoc')
        entries = {'1067':{'name':'Hero', 'kind':'hero', 'image':'hero'},
                   '1067001':{'name':'Catalogue name', 'kind':'skin', 'hero':'1067', 'image':'base'}}
        local = {key:{'name':name, 'kind':'skin', 'hero':'1067'} for key,name in (
            (SKIN,'New Costume'), ('1067001','Duplicate'), ('1059001','Wrong hero'), ('1067301',None))}
        local[SKIN]['installed_portrait'] = True
        with (patch.object(routes.catalogue, 'data', {'entries':entries}),
              patch.object(routes.catalogue, 'rivalskins', {}),
              patch.object(asset_labels, 'get_labels', return_value={}),
              patch.object(asset_labels, 'installed_identities', return_value=local)):
            result = json.loads(request('/api/catalogue/library')[2])
            tiles = result['heroes'][0]['skins']
            self.assertEqual([tile['name'] for tile in tiles], ['Catalogue name','New Costume'])
            self.assertEqual(tiles[-1]['path'], 'Characters/1067/'+SKIN)
            self.assertEqual(tiles[-1]['fullskin'], URL)
            self.assertEqual(tiles[-1]['thumbnail'], result['identities'][SKIN]['thumbnail'])
            self.assertNotIn('banner', tiles[-1])
            self.native.assert_not_called()
            self.decode.assert_not_called()
            self.native.return_value = Image.new('RGBA',(64,64),'blue')
            self.assertEqual(request(tiles[-1]['icon'])[0], 200)
            self.native.assert_called_once_with(portrait[:-7])
            self.assertEqual(request(URL)[1]['X-Atelier-Reference-Asset'], ASSET[:-7])
            self.assertNotIn(SKIN, entries)

    def test_exact_case_insensitive_hq_then_lq_never_base_skin(self):
        lq = 'Marvel_LQ/' + ASSET
        self.find.return_value[lq.lower()] = entry(lq)
        self.assertEqual(fullskin.source(SKIN), entry())
        del self.find.return_value[ASSET.lower()]
        self.assertEqual(fullskin.source(SKIN), entry(lq))
        self.assertIsNone(fullskin.source('1067301'))
        self.find.reset_mock()
        for invalid in ('../../..', '１０６７３００', '1067', None):
            self.assertIsNone(fullskin.source(invalid))
        self.find.assert_not_called()

    def test_pak_root_cosmetic_override_is_not_called_a_stock_image(self):
        self.find.return_value[ASSET.lower()] = entry(container='MyCostume_9999999_P.utoc')
        self.assertIsNone(fullskin.source(SKIN))
        self.assertEqual(request(URL)[0], 404)
        self.decode.assert_not_called()

    def test_known_stock_placeholder_is_not_advertised_as_a_costume_render(self):
        # These pairs ship the same unrelated suit in the 4265000 patch.
        release = 'Patch_-Windows_1.1.4265000_P.utoc'
        for skin in ('1034005', '1034006', '1053006', '1053007'):
            cutout = ASSET.replace(SKIN, skin)
            portrait = f'UI/Textures/Show/Skin/img_skin_{skin}.uasset'
            self.find.return_value[cutout.lower()] = entry(cutout, release)
            self.find.return_value[portrait.lower()] = entry(portrait, release)
            self.assertIsNone(fullskin.url(skin))
            self.assertIsNone(fullskin.render(skin, framed=True))
            self.assertEqual(fullskin.source(skin, portrait=True), entry(portrait, release))
            self.find.return_value[cutout.lower()] = entry(cutout, 'Patch_-Windows_1.1.4265001_P.utoc')
            self.assertEqual(fullskin.url(skin), '/api/catalogue/fullskin/' + skin)
        self.assertIsNotNone(fullskin.url(SKIN))

    def test_transparent_placeholder_does_not_replace_existing_art(self):
        def blank(_asset, _container, scratch):
            path = scratch / 'blank.png'
            Image.new('RGBA', (4, 4), (0, 0, 0, 0)).save(path)
            return path
        self.decode.side_effect = blank
        self.assertEqual(request(URL)[0], 404)
        self.assertFalse(list(self.root.rglob('*.webp')))

    def test_missing_cutout_is_a_non_cacheable_404_and_never_decodes(self):
        status, headers, body = request('/api/catalogue/fullskin/1067301')
        self.assertEqual((status, headers['Cache-Control'], body), (404, 'no-store', b''))
        self.decode.assert_not_called()

    def test_webp_keeps_transparency_and_provenance_and_reuses_disk_cache(self):
        status, headers, body = request(URL)
        self.assertEqual(status, 200)
        self.assertEqual(headers['Content-Type'], 'image/webp')
        self.assertEqual(headers['X-Atelier-Reference-Asset'], ASSET[:-7])
        self.assertEqual(headers['X-Atelier-Reference-Container'], CONTAINER)
        with Image.open(BytesIO(body)) as image:
            self.assertEqual((image.format, image.size, image.mode), ('WEBP', (240, 360), 'RGBA'))
            self.assertEqual(image.getpixel((0, 0))[3], 0)
            self.assertEqual(image.getpixel((9, 9)), (20, 30, 40, 127))
        self.assertEqual(request(URL)[2], body)
        self.decode.assert_called_once()
        self.stamp.return_value = [[51, 124], [96, 124]]
        self.assertEqual(request(URL)[0], 200)
        self.assertEqual(self.decode.call_count, 2)
        self.assertEqual(len(list(self.root.rglob('*.webp'))), 1)

    def test_framed_ui_trims_transparent_padding_but_preserves_the_reference(self):
        def padded_decode(_asset, _container, scratch):
            path = scratch / 'padded.png'
            image = Image.new('RGBA', (256, 256), (0, 0, 0, 0))
            image.putpixel((0, 0), (30, 40, 50, 1))
            image.paste((30, 40, 50, 255), (120, 65, 150, 150))
            image.paste((30, 40, 50, 180), (70, 110, 120, 120))  # off-centre prop
            image.save(path)
            return path
        self.decode.side_effect = padded_decode
        with patch.object(fullskin.Image, 'open', wraps=Image.open) as image_open:
            status, headers, framed = request(URL + '?framing=subject')
        self.assertEqual(image_open.call_count, 1)  # No reread of the just-encoded audit WebP.
        self.assertEqual(status, 200)
        self.assertEqual(headers['X-Atelier-Reference-Asset'], ASSET[:-7])
        self.assertEqual(headers['X-Atelier-Reference-Container'], CONTAINER)
        with Image.open(BytesIO(framed)) as image:
            self.assertEqual(image.size, (88, 93))
            self.assertEqual(image.getchannel('A').getbbox(), (4, 4, 84, 89))
            self.assertEqual(image.getpixel((4, 49)), (30, 40, 50, 180))
        raw = request(URL)[2]
        expected = BytesIO()
        with Image.open(BytesIO(raw)) as reference:
            self.assertEqual(reference.size, (256, 256))
            self.assertEqual(reference.getpixel((0, 0))[3], 1)
            reference.save(expected, format='WEBP', lossless=True)
        self.assertEqual(raw, expected.getvalue())
        self.assertEqual(request(URL + '?framing=subject')[2], framed)
        self.decode.assert_called_once()

    def test_cold_framed_path_uses_stock_native_without_writing_an_audit_image(self):
        image = Image.new('RGBA', (240, 240))
        image.paste((30, 40, 50, 255), (80, 60, 180, 200))
        self.native.return_value = image
        framed = request(URL + '?framing=subject')
        self.assertEqual(framed[0], 200)
        self.assertEqual(framed[1]['X-Atelier-Reference-Asset'], ASSET[:-7])
        self.assertEqual(framed[1]['X-Atelier-Reference-Container'], CONTAINER)
        self.assertEqual(Image.open(BytesIO(framed[2])).getchannel('A').getbbox(), (6, 6, 106, 146))
        self.assertEqual(request(URL + '?framing=subject')[2], framed[2])
        self.native.assert_called_once_with(ASSET[:-7])
        self.decode.assert_not_called()
        self.assertFalse(list((self.root/'fullskin-v1').glob('*.webp')))
        self.assertEqual(request(URL)[0], 200)
        self.decode.assert_called_once()
        self.assertEqual(request(URL + '?framing=subject')[2], framed[2])

    def test_source_change_during_native_read_leaves_no_framed_art(self):
        self.native.return_value = Image.new('RGBA', (240, 240), (1, 2, 3, 255))
        self.stamp.side_effect = ([[1, 2], None], [[1, 3], None])
        self.assertIsNone(fullskin.render(SKIN, framed=True))
        self.assertFalse(list(self.root.rglob('*.webp')))
        self.decode.assert_not_called()

    def test_source_change_during_decode_does_not_publish_stale_pixels(self):
        self.stamp.side_effect = ([[1, 2], None], [[1, 3], None])
        self.assertIsNone(fullskin.render(SKIN))
        self.assertFalse(list(self.root.rglob('*.webp')))

    def test_mesh_cover_keeps_old_art_separate_and_never_decodes(self):
        catalogue = Catalogue(self.root / 'catalogue.json', self.root / 'art')
        with patch.object(catalogue, 'display_entries', return_value={}):
            exact = {'type': 'folder', 'rel_path': 'Characters/1067/1067300/Meshes',
                     'thumbnail': '/old.webp'}
            self.assertEqual(catalogue.decorate(exact)['fullskin'], URL)
            self.assertEqual(catalogue.decorate(exact)['thumbnail'], '/old.webp')
            for path in ('Characters/1067/1067300/Textures', 'Characters/1067/1067301/Meshes',
                         'Characters/1066/1067300/Meshes'):
                self.assertNotIn('fullskin', catalogue.decorate({**exact, 'rel_path': path}))
        self.decode.assert_not_called()


if __name__ == '__main__':
    unittest.main()
