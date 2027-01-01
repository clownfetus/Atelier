# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Exact mounted FullSkin audit provenance; all views and assets are synthetic."""
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from PIL import Image


SOURCE = Path(os.environ.get('ATELIER_CHECK_SOURCE_ROOT', Path(__file__).resolve().parents[1]))
SCRIPTS = (SOURCE / '.agents' / 'skills' / 'atelier-mod-workflows'
           / 'references' / 'hero-audit')
sys.path.insert(0, str(SCRIPTS))
import capture
import checkpoint_capture
import parity_sheets
sys.path.remove(str(SCRIPTS))

COSTUME = {'id': '1011001', 'name': 'Test suit', 'hero': 'Test hero',
           'hero_path': 'Characters/1011', 'thumbnail': '/api/catalogue/thumbnail/1011001'}
ROUTE = '/api/catalogue/fullskin/1011001'
ASSET = 'UI/Textures/Show/Skin/FullSkin/img_skin_1011001_full'


def webp(color=(140, 40, 50, 255)):
    with io.BytesIO() as data:
        image = Image.new('RGBA', (26, 46))
        image.paste(color, (3, 5, 19, 34))
        image.save(data, 'WEBP', lossless=True)
        return data.getvalue()


def response(contents):
    raw = io.BytesIO(contents)
    raw.headers = {'X-Atelier-Reference-Asset': ASSET,
                   'X-Atelier-Reference-Container': 'pakchunkCharacter-Windows.utoc'}
    return raw


def not_found():
    return HTTPError('http://localhost:8767' + ROUTE, 404, 'Missing exact costume', None, None)


class AuditFullskin(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node is unavailable')
    def test_capture_waits_for_a_draw_and_rejects_a_superseded_model(self):
        # Model and material readiness can precede the first shader/map upload.
        subprocess.run(['node', '--input-type=module', '-e', r"""
            import assert from 'node:assert/strict';
            import fs from 'node:fs';
            import vm from 'node:vm';
            let attempts = 0, reads = 0, fits = 0;
            const context = {
                window:{}, generation:1, controls:{update(){}}, performance,
                requestAnimationFrame:callback=>setImmediate(callback),
                renderer:{
                    getContext:()=>({isContextLost:()=>false}),
                    info:{render:{frame:0}},
                    domElement:{toDataURL:()=>{ reads++; return 'data:image/png;base64,'+attempts; }}
                },
                inspection:{frame(direction) { assert.equal(direction, true); fits++; }, render(){
                    if (++attempts < 3) return true;
                    context.renderer.info.render.frame++;
                    return false;
                }}
            };
            vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),context);
            const probe = context.window.atelierHeroAudit;
            assert.equal(await probe.png(),'3');
            assert.equal(fits,1,'Fit the frozen pose in the selected direction once before drawing');
            attempts = 0;
            const stale = probe.png();
            context.generation++;
            await assert.rejects(stale,/changed/);
            assert.equal(reads,1);
            assert.equal(fits,2,'A different view needs its own fit');
        """, str(SCRIPTS / 'viewport_probe.js')], check=True, timeout=15)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.folder = self.root / COSTUME['id']
        self.folder.mkdir()
        self.args = SimpleNamespace(url='http://localhost:8767', reference_dir=None,
                                    settings={}, lobby=False, refresh_reference=False)

    def test_exact_source_beats_both_catalogue_art_and_local_fallback(self):
        self.args.reference_dir = self.root
        (self.root / '1011001.webp').write_bytes(webp((25, 40, 30, 255)))
        with patch.object(capture, 'urlopen', return_value=response(webp())) as http:
            ref = capture.copy_reference(COSTUME, self.folder, self.args)
        self.assertEqual(http.call_args.args, (self.args.url + ROUTE,))
        self.assertEqual((ref['asset'], ref['container']), (ASSET, 'pakchunkCharacter-Windows.utoc'))
        self.assertEqual(ref['scope'], 'gameplay-front-appearance')
        self.assertTrue(capture.reference_is_saved(self.folder, ref, COSTUME['id']))
        with Image.open(self.folder / ref['path']) as image:
            self.assertEqual(image.getpixel((5, 7)), (140, 40, 50, 255))
            self.assertEqual(image.getchannel('A').getpixel((0, 0)), 0)
        with parity_sheets.crop_image(self.folder / ref['path'], False) as crop:
            self.assertEqual(crop.size, (16, 29), 'trim transparency without clipping the silhouette')

    def test_missing_exact_colour_never_calls_catalogue_art_or_inherits_base(self):
        self.args.reference_dir = self.root
        (self.root / '1011000.webp').write_bytes(webp())
        with patch.object(capture, 'urlopen', side_effect=not_found()) as http:
            ref = capture.copy_reference(COSTUME, self.folder, self.args)
        self.assertEqual(http.call_count, 1)
        self.assertEqual(ref['status'], 'not verified')
        self.assertNotIn('path', ref)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_invalid_response_may_use_only_the_explicit_exact_fallback(self):
        self.args.reference_dir = self.root
        (self.root / '1011001.webp').write_bytes(webp())
        with patch.object(capture, 'urlopen', return_value=response(b'<html>Not an image</html>')):
            ref = capture.copy_reference(COSTUME, self.folder, self.args)
        self.assertEqual(ref['kind'], capture.LOCAL_REFERENCE_KIND)
        self.assertEqual(ref['source'], str(self.root / '1011001.webp'))
        self.assertNotIn('asset', ref)

    def test_opaque_preview_is_not_a_fullskin_webp(self):
        with io.BytesIO() as output:
            Image.new('RGB', (8, 8), 'red').save(output, 'WEBP', lossless=True)
            invalid = output.getvalue()
        with patch.object(capture, 'urlopen', return_value=response(invalid)):
            ref = capture.copy_reference(COSTUME, self.folder, self.args)
        self.assertEqual(ref['status'], 'not verified')

    def test_resume_upgrades_old_art_and_preserves_capture_and_archives_review(self):
        checkpoint = self.folder / 'checkpoint.json'
        old = {'costume': COSTUME, 'settings': {}, 'opens': 1,
               'reference': {'kind': 'costume catalogue thumbnail', 'path': 'art.webp'},
               'forms': {'gameplay': {'views': {'front': 'front.webp'}}},
               'review': {'gameplay': {'materials': 'matched'}}}
        checkpoint.write_text(json.dumps(old), encoding='utf-8')
        with patch.object(capture, 'urlopen', return_value=response(webp())):
            record = checkpoint_capture.record_for(checkpoint, COSTUME, self.args, None)
        self.assertEqual(record['reference']['kind'], capture.FULLSKIN_KIND)
        self.assertEqual(record['forms'], old['forms'])
        self.assertEqual(record['review'], {})
        self.assertEqual(record['prior_reference_reviews'],
                         [{'reference': old['reference'], 'review': old['review']}])
        checkpoint.write_text(json.dumps(record), encoding='utf-8')
        with patch.object(capture, 'urlopen') as http:
            self.assertEqual(checkpoint_capture.record_for(checkpoint, COSTUME, self.args, None), record)
        http.assert_not_called()

    def test_refresh_invalidates_reference_based_verdict_if_reference_goes_missing(self):
        checkpoint = self.folder / 'checkpoint.json'
        with patch.object(capture, 'urlopen', return_value=response(webp())):
            original = checkpoint_capture.record_for(checkpoint, COSTUME, self.args, None)
        original['review'] = {'gameplay': {'shape': 'matched'}}
        checkpoint.write_text(json.dumps(original), encoding='utf-8')
        self.args.refresh_reference = True
        with patch.object(capture, 'urlopen', side_effect=not_found()):
            record = checkpoint_capture.record_for(checkpoint, COSTUME, self.args, None)
        self.assertEqual(record['reference']['status'], 'not verified')
        self.assertEqual(record['review'], {})
        self.assertEqual(record['prior_reference_reviews'][0]['review'], original['review'])

    def test_gallery_reserves_the_fullskin_reference_for_gameplay_front_appearance(self):
        with patch.object(capture, 'urlopen', return_value=response(webp())):
            ref = capture.copy_reference(COSTUME, self.folder, self.args)
        form = {'views': {'front': 'front.webp', 'back': 'back.webp'}, 'issues': []}
        record = {'costume': COSTUME, 'reference': ref, 'forms': {'gameplay': form, 'lobby-0': form}}
        capture.gallery(self.root, [record])
        gallery = (self.root / 'index.html').read_text(encoding='utf-8')
        self.assertEqual(gallery.count('Installed full-body render'), 2, 'one image plus its caption')
        self.assertIn('No separate form reference · not verified', gallery)
        self.assertNotIn('Costume art', gallery)
        record['reference'] = {'kind': 'costume catalogue thumbnail', 'path': 'art.webp'}
        capture.gallery(self.root, [record])
        gallery = (self.root / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn('art.webp', gallery)
        self.assertIn('Exact reference unavailable · not verified', gallery)

    def test_reviewed_gameplay_retake_keeps_its_own_reference_provenance(self):
        retake_root = self.root / 'retake'
        retake_folder = retake_root / COSTUME['id']
        retake_folder.mkdir(parents=True)
        with patch.object(capture, 'urlopen', side_effect=[
                response(webp()), response(webp((40, 60, 170, 255)))]):
            before = capture.copy_reference(COSTUME, self.folder, self.args)
            after = capture.copy_reference(COSTUME, retake_folder, self.args)
        form = {'views': {'front': 'front.webp', 'back': 'back.webp'}}
        for folder, ref in ((self.folder, before), (retake_folder, after)):
            for view in form['views'].values():
                (folder / view).write_bytes(webp())
            (folder / 'checkpoint.json').write_text(json.dumps({
                'costume': COSTUME, 'reference': ref, 'forms': {'gameplay': form},
                'review': {'gameplay': {'pose': 'not verified'}},
            }), encoding='utf-8')
        with patch.object(sys, 'argv', ['parity_sheets', str(self.root), '--after', str(retake_root)]), \
                patch.object(parity_sheets, 'sheet') as sheet:
            parity_sheets.main()
        _, records, _ = sheet.call_args.args
        _, record = records[0]
        self.assertEqual(record['reference']['sha256'], after['sha256'])
        self.assertEqual(Path(record['reference']['path']).parent, retake_folder.resolve())
        self.assertEqual(Path(record['forms']['gameplay']['views']['front']).parent, retake_folder.resolve())


if __name__ == '__main__':
    unittest.main()
