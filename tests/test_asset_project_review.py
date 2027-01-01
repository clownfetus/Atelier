# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Check competing consumers and stale source documents across review and import."""
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

import test_asset_integration_safety as fixture
import test_material_review_routes as api
from material_pair_fixture import document

from atelier import config
from atelier.handlers import material, texture


_SRC, _DST = fixture.stock._SRC, fixture.stock._DST


class ProjectConsumers(unittest.TestCase):
    def setUp(self):
        self.case = fixture.PairedSave()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        for owner in (config, api.routes):
            self.enterContext(patch.object(owner, 'PROJECTS_ROOT', str(self.case.root)))
        self.enterContext(patch.object(material, '_original_document', side_effect=document))
        self.source = self.case.project / (_SRC + '.json')
        self.target = self.case.project / (_DST + '.json')
        self.edit = dict(game_rel=_SRC, colors=self.case.colours, scalars={})
        self.independent = json.dumps(document(_SRC, (1, .375, 1, 0))).encode()

    def call(self, endpoint, body=None, **kwargs):
        return api.call(endpoint, body, project=self.case.project.name, **kwargs)

    def add_foreign_mesh(self):
        foreign = 'Characters/1002/1002001/Meshes/SK_Uniform'
        with patch.dict(fixture.stock._PKG, {foreign: 81}):
            fixture.stock._container(self.case.toc, 200, {foreign: ()})
        return foreign

    def link_foreign_mesh(self, foreign):
        base = self.case.project / foreign
        base.parent.mkdir(parents=True)
        base.with_suffix('.blend').write_bytes(b'model')
        base.with_suffix('.mesh.json').write_text(json.dumps(
            {'state': 'replacement', 'game_rel': foreign, 'material_donors': {'Coat': _DST}}))
        review = texture.review_export([foreign])
        self.assertEqual(review['action'], 'allow', review)
        self.assertIn(_DST, [dep['target'] for dep in review['dependencies']])

    def test_foreign_project_mesh_link_revokes_the_pair(self):
        foreign = self.add_foreign_mesh()
        opened = self.call('material_pair', self.edit)
        self.assertEqual(opened['action'], 'allow', opened)
        self.link_foreign_mesh(foreign)
        result = self.call('material_save', dict(self.edit, sync_lobby=True, review_id=opened['review_id']))
        self.assertFalse(result.get('ok'))
        self.assertFalse(self.source.exists())
        self.assertFalse(self.target.exists())

    def test_foreign_project_mesh_link_blocks_fresh_discovery(self):
        self.link_foreign_mesh(self.add_foreign_mesh())
        result = self.call('material_pair', self.edit)
        self.assertNotEqual(result.get('action'), 'allow')
        self.assertFalse(result.get('preselect'))

    def test_material_import_cannot_overwrite_a_save_during_cache_validation(self):
        cache = self.case.root / 'cache'
        cached = cache / (_SRC + '.json')
        cached.parent.mkdir(parents=True)
        cached.write_bytes(json.dumps(document(_SRC)).encode())
        self.source.parent.mkdir(parents=True)
        stale = material._stale_copy

        def intervene(path, **kwargs):
            result = stale(path, **kwargs)
            if Path(path) == cached:
                self.source.write_bytes(self.independent)
            return result

        with patch.object(material, 'CACHE_3DVIEW', str(cache)), patch.object(material, '_stale_copy', intervene):
            self.call('material_params', query={'game_rel': _SRC})
        self.assertEqual(self.source.read_bytes(), self.independent)

    def test_material_reset_respects_work_saved_during_stock_read(self):
        self.source.parent.mkdir(parents=True)
        self.source.write_bytes(json.dumps(document(_SRC)).encode())

        def read(path):
            self.source.write_bytes(self.independent)
            return document(path)

        with patch.object(material, '_original_document', read):
            result = self.call('material_reset', {'game_rel': _SRC})
        self.assertEqual(self.source.read_bytes(), self.independent)
        self.assertFalse(result.get('ok'))

    def test_discovery_cannot_revert_untouched_rgb_changed_since_open(self):
        self.source.parent.mkdir(parents=True)
        self.source.write_bytes(json.dumps(document(_SRC)).encode())
        opened = self.call('material_params', query={'game_rel': _SRC})
        self.assertTrue(opened['ok'], opened)
        tint = next(c['rgba'] for c in opened['colors'] if c['name'] == 'BaseTint')
        tint[0] = .25
        self.source.write_bytes(self.independent)
        initial = self.call('material_pair', {'game_rel': _SRC, 'colors': {}, 'scalars': {}})
        change = dict(self.edit, colors={'BaseTint': tint})
        if initial.get('review_id'):
            proof = self.call('material_pair', dict(change, previous=initial['review_id']))
            if proof.get('action') == 'allow' and proof.get('review_id'):
                self.call('material_save', dict(change, sync_lobby=True, review_id=proof['review_id']))
        actual = next(c['rgba'] for c in material.read_material(_SRC)['colors'] if c['name'] == 'BaseTint')
        self.assertEqual(actual[1], .375)

    def test_bare_stem_cannot_claim_a_flat_file_owned_by_a_costume(self):
        flat = self.case.project / self.source.name
        flat.write_bytes(self.independent)
        self.call('material_save', dict(self.edit, game_rel=flat.stem, sync_lobby=False))
        self.assertEqual(flat.read_bytes(), self.independent)


class ExportReceipt(fixture.IsolatedProject):
    def test_export_review_not_reusable_after_equal_size_retimed_rewrite(self):
        export = fixture.export
        for owner in (config, api.routes):
            self.enterContext(patch.object(owner, 'PROJECTS_ROOT', str(self.case.root)))
        self.enterContext(patch.object(api.routes, 'ASSETS_MODS', str(self.case.out)))
        self.case.out.mkdir()
        path = self.case.out / (export.MAGIC + '_9999999_P.pak')
        path.write_bytes(b'old')
        before = path.stat()
        review = self.case.review(export.OWNER, export.TARGET)
        self.assertEqual(review['action'], 'allow')
        prior = api.call('check_mod_conflict', query={'mod_name': export.MAGIC}, project=self.case.project.name)
        self.assertTrue(prior['default'])
        path.write_bytes(b'alt')
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        body = dict(items=[export.OWNER, export.TARGET], mod_name=export.MAGIC, copy_to_mods=False,
                    export_check=prior['export_check'], dependency_check=review['dependency_check'])
        saved = api.call('install_mod', body, project=self.case.project.name)
        self.assertEqual(path.read_bytes(), b'alt')
        self.assertFalse(saved.get('ok'))


if __name__ == '__main__':
    unittest.main()
