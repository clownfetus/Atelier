# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Synthetic hair-fit evidence. No game files, server or user profile."""
import atexit
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

_scratch = tempfile.TemporaryDirectory(prefix='atelier-hair-materials-')
atexit.register(_scratch.cleanup)
os.environ['ATELIER_DATA_DIR'] = _scratch.name

from atelier import asset_evidence, config, jobs, project_meta
from atelier.handlers import custom_texture, hair_swap, material, material_preview, mesh_gltf, meshfit_preview, meshreplace

TARGET = 'Characters/1015/1015502/Meshes/SK_1015_1015502'
DONOR = 'Characters/1015/1015800/Meshes/SK_1015_1015800'
CUT, FACE, STRANDS = 'MI_1015502_Hair_01', 'MI_1015502_Hair_02', 'MI_1015502_Hair_02_0'
MAIN = 'Characters/1015/1015800/Materials/MI_1015800_Hair_01'
EDGE = 'Characters/1015/1015800/Materials/MI_1015800_Hair_02'
PARENT = 'Characters/Common/Materials/MI_Common_Hair'
PAINT = 'Characters/1015/1015800/Textures/T_1015800_Hair_D'
SHADOW = 'Characters/Common/Textures/T_Common_Hair_AO'
MASK = 'Characters/1015/1015800/Textures/T_1015800_Hair_ID'
CUSTOM = 'b' * 20 + '.png'


def glb(slots, *, missing=None):
    document = {'asset': {'version': '2.0', 'extras': {'atelierPreviewVersion': mesh_gltf.PREVIEW_VERSION}},
                'materials': [{'name': slot} for slot in slots],
                'meshes': [{'primitives': [{'material': i} for i, slot in enumerate(slots) if slot != missing]}]}
    data = json.dumps(document).encode()
    data += b' ' * (-len(data) % 4)
    return struct.pack('<5I', 0x46546C67, 2, len(data) + 20, len(data), 0x4E4F534A) + data


class HairMaterialTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = folder / 'project'
        self.root.mkdir()
        self.enterContext(config.project_context(self.root))
        self.stock = self.enterContext(patch.object(asset_evidence, 'draft_revision', return_value=(1, 'build')))
        self.documents = {
            MAIN: {'colors': [{'name': 'BaseTint', 'rgba': [.7, .7, .7, 0]}],
                   'textures': {'BaseColor': PAINT, 'DyeingTexture': MASK},
                   'surface': {'parent': 'MI_Common_Hair', 'parent_path': PARENT}},
            EDGE: {'textures': {'BaseColor': PAINT}, 'surface': {'parent': 'M_Translucent'}},
            PARENT: {'textures': {'ShadowColor(UV1)': SHADOW}, 'surface': {'parent': 'M_Hair'}},
        }
        self.read = self.enterContext(patch.object(material, 'read_material', side_effect=self.read_source))
        self.enterContext(patch.object(hair_swap.meshedit, '_resolve_base', return_value=str(folder / 'body')))
        self.preview, self.recipe = folder / 'preview.glb', folder / 'recipe.json'
        self.token = self.remember()

    def remember(self, slots=(CUT, FACE, STRANDS), hair=True, missing=None):
        self.preview.write_bytes(glb(slots, missing=missing))
        validation = {'hair_swap': hair, 'material_donors': {CUT: MAIN, FACE + '__slot_2': EDGE},
                      'material_previews': [{'slot': CUT, 'texture': PAINT}, {'slot': STRANDS, 'texture': PAINT}]}
        record = {'game_rel': TARGET, 'donor': DONOR, 'state': 'hair-swap', 'version': 1,
                  'target_files': [None] * 3, 'donor_files': [None] * 3, 'reviewed_hidden': [],
                  'preview_sha256': meshreplace.digest(self.preview), 'validation': validation,
                  'strand_slot': STRANDS, 'bindings': {CUT: MAIN, STRANDS: EDGE}}
        self.recipe.write_text(json.dumps(record), encoding='utf-8')
        changes = [dict(path=TARGET + ext, before=None, source=str(path))
                   for ext, path in (('.mesh.glb', self.preview), ('.mesh.json', self.recipe))]
        token = meshfit_preview.remember(str(self.root), TARGET, str(self.preview), None, changes, validation)
        self.addCleanup(meshfit_preview._remove, token)
        return token

    def read_source(self, path, *, cache_only):
        self.assertTrue(cache_only)
        row = self.documents[path]
        if isinstance(row, Exception):
            raise row
        return row

    def resolve(self, path, params):
        row = material_preview.preview_surface(params, lambda gr: material.read_material(gr, cache_only=True),
                                              lambda _: self.fail('exact parent expected'))
        versions = {}
        sources = []
        for slot, gr in row['textures'].items():
            owner = row.get('inherited_textures', {}).get(slot, path)
            png = Path(config.project_base(gr) + '.png')
            versions[gr] = str(png.stat().st_mtime_ns) if png.exists() else '0'
            custom = custom_texture.assignments(owner).get(slot)
            sources.append({'slot': slot, 'custom': bool(custom), 'game_rel': gr,
                            'url': '/custom?v=' + custom['file'] if custom else '/image'})
        return {**row, 'game_rel': path, 'token': 'private', 'tex_ver': versions, 'texture_sources': sources,
                'dyeable': 'DyeingTexture' in row['textures']}

    def review(self, resolve=None, token=None):
        from atelier.handlers import hair_materials
        return hair_materials.review(self.token if token is None else token, resolve or self.resolve)

    def write(self, asset, suffix='.png', data=b'first'):
        path = Path(config.project_base(asset) + suffix)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def custom(self):
        path = Path(custom_texture.store_dir(), CUSTOM)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'green')
        project_meta.set_asset_opts(self.root, PARENT, {'custom_textures': {
            'ShadowColor(UV1)': {'file': CUSTOM, 'name': 'T_Green'}}})
        return path

    def assert_rejected(self):
        with self.assertRaisesRegex(ValueError, 'again'):
            meshfit_preview.accept(self.token)
        self.assertFalse(Path(config.project_base(TARGET) + '.mesh.json').exists())
        self.assertFalse(Path(config.project_base(TARGET) + '.mesh.glb').exists())

    def test_undyed_donor_matches_studio_and_cannot_change_after_the_review(self):
        from atelier.web import material_edits
        project_meta.set_asset_opts(self.root, MAIN, {'dye_off': True})
        reviewed = self.review()
        self.assertTrue(reviewed[CUT]['dye_off'])
        self.assertFalse(reviewed[STRANDS].get('dye_off'))
        studio = material_edits.read(MAIN, material.read_material)
        self.assertTrue(studio['dye_off'])
        project_meta.set_asset_opts(self.root, MAIN, {'dye_off': False})
        self.assertFalse(material_edits.read(MAIN, material.read_material).get('dye_off'))
        self.assert_rejected()

    def test_exact_review_and_unchanged_publish(self):
        self.custom()
        png = self.write(PAINT)
        review = self.review()
        self.assertEqual(set(review), {CUT, STRANDS})
        self.assertEqual(review[CUT]['colors'][0]['rgba'], [.7, .7, .7, 0])
        self.assertTrue(review[CUT]['dyeable'])
        self.assertEqual(review[CUT]['inherited_textures']['ShadowColor(UV1)'], PARENT)
        self.assertEqual(review[CUT]['texture_sources'][-1]['url'], '/custom?v=' + CUSTOM)
        for slot, path in ((CUT, MAIN), (STRANDS, EDGE)):
            row = review[slot]
            self.assertTrue(row['hair_swap'])
            self.assertEqual((row['game_rel'], row['slot_name'], row['mesh_game_rel']), (path, slot, TARGET))
            self.assertEqual(row['tex_ver'][PAINT], str(png.stat().st_mtime_ns))
            self.assertNotIn('token', row)
            self.assertNotIn('edit_revision', row)
        self.assertNotIn('private', json.dumps(review))
        self.assertFalse(Path(config.project_base(TARGET) + '.mesh.json').exists())
        saved = meshfit_preview.accept(self.token)
        self.assertEqual(saved['validation'], hair_swap.saved(TARGET)['validation'])
        self.assertEqual(hair_swap.saved(TARGET), json.loads(self.recipe.read_text()))

    def test_unavailable_slot_is_a_sanitised_geometry_only_fallback(self):
        self.documents[EDGE] = OSError('private details')
        result = self.review()
        self.assertTrue(result[STRANDS]['material_error'])
        self.assertNotIn('private', json.dumps(result))
        self.assertNotIn('material_error', result[CUT])
        self.assertTrue(meshfit_preview.accept(self.token)['ok'])

    def test_changed_paint_with_original_timestamp_is_refused(self):
        png = self.write(PAINT)
        self.review()
        stamp = png.stat().st_mtime_ns
        png.write_bytes(b'other')
        os.utime(png, ns=(stamp, stamp))
        self.assert_rejected()

    def test_new_mask_is_refused(self):
        self.review()
        self.write(MASK)
        self.assert_rejected()

    def test_changed_parent_material_is_refused(self):
        self.review()
        self.write(PARENT, '.json')
        self.assert_rejected()

    def test_changed_custom_image_is_refused(self):
        png = self.custom()
        self.review()
        stamp = png.stat().st_mtime_ns
        png.write_bytes(b'black')
        os.utime(png, ns=(stamp, stamp))
        self.assert_rejected()

    def test_changed_options_or_custom_assignment_are_refused(self):
        self.custom()
        self.review()
        project_meta.set_asset_opts(self.root, PARENT, {'custom_textures': None})
        self.assert_rejected()

    def test_material_changed_without_changing_timestamp(self):
        saved = self.write(EDGE, '.json')
        self.review()
        stamp = saved.stat().st_mtime_ns
        saved.write_bytes(b'other')
        os.utime(saved, ns=(stamp, stamp))
        self.assert_rejected()

    def test_project_switch_rejected_before_any_read_or_accept(self):
        with tempfile.TemporaryDirectory() as other, config.project_context(other), self.assertRaises(ValueError):
            self.review()
        self.read.assert_not_called()
        self.review()
        with tempfile.TemporaryDirectory() as other, config.project_context(other), self.assertRaises(ValueError):
            meshfit_preview.accept(self.token)

    def test_wrong_type_and_expired_token_cannot_read(self):
        ordinary = self.remember(hair=False)
        with self.assertRaises(ValueError):
            self.review(token=ordinary)
        meshfit_preview.discard(self.token)
        for token in (self.token, 'invalid', []):
            with self.subTest(token_type=type(token)), self.assertRaises(ValueError):
                self.review(token=token)
        self.read.assert_not_called()
        self.assertEqual(meshfit_preview.accept(ordinary)['state'], 'replacement')

    def test_swapped_binding_cannot_redirect_a_read(self):
        with meshfit_preview.use(self.token) as proof:
            recipe = Path(proof.changes[1]['source'])
            record = json.loads(recipe.read_text())
            record['bindings'] = {CUT: EDGE, STRANDS: MAIN}
            recipe.write_text(json.dumps(record))
        with self.assertRaises(ValueError):
            self.review()
        self.read.assert_not_called()

    def test_missing_or_ambiguous_emitted_name_is_rejected(self):
        for slots in ((CUT, FACE), (CUT, FACE, STRANDS, STRANDS)):
            with self.subTest(slots=slots), self.assertRaises(ValueError):
                self.review(token=self.remember(slots))
        self.read.assert_not_called()

    def test_discard_while_resolving_cannot_publish_late_result(self):
        def delayed(path, params):
            if path == EDGE:
                meshfit_preview.discard(self.token)
            return self.resolve(path, params)
        with self.assertRaises(ValueError):
            self.review(delayed)
        with self.assertRaises(ValueError):
            meshfit_preview.accept(self.token)

    def test_tampered_recipe_after_review_is_refused(self):
        self.review()
        with meshfit_preview.use(self.token) as proof:
            recipe = Path(proof.changes[1]['source'])
            record = json.loads(recipe.read_text())
            record['bindings'][STRANDS] = MAIN
            recipe.write_text(json.dumps(record))
        self.assert_rejected()

    def test_earlier_source_changed_during_later_read_is_refused(self):
        def delayed(path, params):
            if path == EDGE:
                self.write(SHADOW)
            return self.resolve(path, params)
        with self.assertRaisesRegex(ValueError, 'again'):
            self.review(delayed)
        self.assert_rejected()

    def test_reindexed_installation_is_refused(self):
        self.review()
        self.stock.return_value = (2, 'build')
        self.assert_rejected()

    def test_cancelled_resolver_does_not_downgrade_to_geometry_only(self):
        def cancel(*args):
            raise jobs.Cancelled()
        with self.assertRaises(jobs.Cancelled):
            self.review(cancel)
        self.assert_rejected()

    def test_old_hair_token_still_accepts_without_web_review(self):
        self.assertEqual(meshfit_preview.accept(self.token)['state'], 'hair-swap')

    def test_incomplete_parent_does_not_silently_lose_colour(self):
        self.documents[PARENT] = ValueError('private details')
        result = self.review()
        self.assertIn('material_error', result[CUT])
        self.assertNotIn('material_error', result[STRANDS])
        self.assertNotIn('private', json.dumps(result))

    def test_invalidated_recipe_is_refused_before_resolving_installed_meshes(self):
        self.review()
        with meshfit_preview.use(self.token) as proof:
            Path(proof.changes[1]['source']).write_bytes(b'{}')
        self.assert_rejected()
        hair_swap.meshedit._resolve_base.assert_not_called()

    def test_no_accept_until_resolver_returns(self):
        def delayed(path, params):
            if path == EDGE:
                self.assert_rejected()
            return self.resolve(path, params)
        self.review(delayed)
        self.assertTrue(meshfit_preview.accept(self.token)['ok'])

    def test_change_on_entry_to_publication_transaction_is_refused(self):
        check = hair_swap._check_project

        def change(path):
            self.write(PAINT)
            return check(path)
        self.review()
        with patch.object(hair_swap, '_check_project', side_effect=change):
            self.assert_rejected()

    def test_changing_colour_intensity_is_refused(self):
        self.review()
        project_meta.set_asset_opts(self.root, EDGE, {'color_inten': {'BaseTint': 2}})
        self.assert_rejected()

    def test_bad_texture_paths_never_reach_the_resolver(self):
        touched = []

        def tracked(path, params):
            touched.append(path)
            return self.resolve(path, params)
        self.documents[EDGE]['textures']['BaseColor'] = '../outside'
        result = self.review(tracked)
        self.assertEqual(touched, [MAIN])
        self.assertIn('material_error', result[STRANDS])

    def test_changing_hidden_stock_copy_under_custom_paint_is_irrelevant(self):
        self.custom()
        self.review()
        self.write(SHADOW)
        self.assertTrue(meshfit_preview.accept(self.token)['ok'])

    def test_changing_preview_during_review_cannot_complete(self):
        def delayed(path, params):
            if path == EDGE:
                with meshfit_preview.use(self.token) as proof:
                    Path(proof.preview).write_bytes(b'different')
            return self.resolve(path, params)
        with self.assertRaisesRegex(ValueError, 'again'):
            self.review(delayed)

    def test_unreferenced_glb_slot_cannot_substitute_for_a_fitted_strand(self):
        with self.assertRaises(ValueError):
            self.review(token=self.remember(missing=STRANDS))
        self.read.assert_not_called()


class HairRouteTests(unittest.TestCase):
    """A queued fit must never escape a cancelled or failed colour review."""

    def setUp(self):
        from bottle import Bottle
        from types import SimpleNamespace
        from atelier.web import routes_mesh_blender
        from atelier.handlers import hair_materials
        self.app = Bottle()
        self.body = {'game_rel': TARGET, 'donor': DONOR, 'parts': ['hair-1', 'strands']}
        self.enterContext(patch.object(routes_mesh_blender, 'request', SimpleNamespace(json=self.body)))
        self.resolve = object()
        runtime = SimpleNamespace(_submit_job=lambda _kind, _title, job: job(None),
                                  _viewport_material_payload=self.resolve, jobs=jobs)
        routes_mesh_blender.register(self.app, runtime)
        self.preview = next(route.callback for route in self.app.routes if route.rule == '/api/hair_swap/preview')
        self.validation = {'hair_swap': True, 'lods': 4}
        result = {'ok': True, 'validation': self.validation, 'fit_token': 'test-fit', 'state': 'fit-preview'}
        self.find = self.enterContext(patch.object(hair_swap, 'find_fit', return_value=result.copy()))
        self.pick = self.enterContext(patch.object(hair_swap, 'preview_selection', return_value=result.copy()))
        self.review = self.enterContext(patch.object(hair_materials, 'review', return_value={STRANDS: {'slot_name': STRANDS}}))
        self.discard = self.enterContext(patch.object(meshfit_preview, 'discard'))

    def test_both_modes_attach_materials_separately_from_the_saved_validation(self):
        for automatic in (False, True):
            self.body['find_fit'] = automatic
            result = self.preview()
            self.assertEqual(result['hair_materials'], self.review.return_value)
            self.assertEqual(result['validation'], {'hair_swap': True, 'lods': 4})
            self.review.assert_called_once_with('test-fit', self.resolve)
            self.review.reset_mock()
        self.pick.assert_called_once_with(TARGET, DONOR, self.body['parts'])
        self.find.assert_called_once_with(TARGET)
        self.discard.assert_not_called()

    def test_blocked_fit_retains_the_exact_recovery_parts(self):
        blocked = {'ok': False, 'retry_parts': ['hair-1'], 'error': 'Unsuitable outline'}
        self.pick.return_value = blocked
        self.assertEqual(self.preview(), blocked)
        self.review.assert_not_called()
        self.discard.assert_not_called()

    def test_failed_material_review_cannot_leak_filenames_or_leave_a_usable_fit(self):
        self.review.side_effect = OSError('private local paths')
        with self.assertRaisesRegex(ValueError, 'Preview') as err:
            self.preview()
        self.assertNotIn('private', str(err.exception))
        self.discard.assert_called_once_with('test-fit')

    def test_cancel_is_preserved_even_if_an_expired_token_was_already_discarded(self):
        self.review.side_effect = jobs.Cancelled()
        self.discard.side_effect = ValueError('expired')
        with self.assertRaises(jobs.Cancelled):
            self.preview()
        self.discard.assert_called_once_with('test-fit')


if __name__ == '__main__':
    unittest.main()
