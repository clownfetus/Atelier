# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Real review, publication and Undo routes in isolated, synthetic project data."""
import unittest
from unittest.mock import patch

import test_asset_integration_safety as fixture
import test_material_review_routes as api
from material_pair_fixture import document

from atelier import config, project_meta
from atelier.handlers import material


_SRC, _DST = fixture.stock._SRC, fixture.stock._DST


class MetadataSafety(unittest.TestCase):
    def setUp(self):
        self.case = fixture.PairedSave()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        for owner in (config, api.routes):
            self.enterContext(patch.object(owner, 'PROJECTS_ROOT', str(self.case.root)))
        self.enterContext(patch.object(material, '_original_document',
                                       side_effect=lambda path: document(path)))
        self.edit = dict(game_rel=_SRC, colors=self.case.colours, scalars={})

    def call(self, endpoint, payload):
        return api.call(endpoint, payload, project=self.case.project.name)

    def split_race(self, after):
        """Independent Lobby edits before or after its split write must survive Undo."""
        reviewed = self.call('material_pair', self.edit)
        self.assertEqual(reviewed.get('action'), 'allow')
        payload = dict(self.edit, sync_lobby=True, review_id=reviewed['review_id'],
                       inten={'BaseTint': 1.25})
        write = project_meta.set_asset_opts
        independent = {'BaseTint': 77, 'Glow': 25}
        injected = False

        def save_elsewhere(root, gr, opts, *args, **kwargs):
            nonlocal injected
            result = write(root, gr, opts, *args, **kwargs)
            if gr == after and not injected:
                write(root, _DST, {'color_inten': independent})
                injected = True
            return result

        with patch.object(project_meta, 'set_asset_opts', save_elsewhere):
            saved = self.call('material_save', payload)
        self.assertTrue(injected)
        self.assertTrue(saved.get('partial') or not saved.get('ok'),
                        'A conflicting split was reported as a clean save')
        self.assertEqual(project_meta.get_asset_opts(self.case.project, _DST)['color_inten'], independent)
        if saved.get('undo_id'):
            self.call('material_pair_undo', {'undo_id': saved['undo_id']})
            self.assertEqual(project_meta.get_asset_opts(self.case.project, _DST)['color_inten'], independent)

    def test_lobby_split_changed_before_its_write_is_preserved(self):
        self.split_race(_SRC)

    def test_undo_must_not_claim_foreign_splits_after_the_last_write(self):
        self.split_race(_DST)

    def test_positive_intensity_cannot_be_saved_as_zero(self):
        result = self.call('material_save', dict(self.edit, inten={'BaseTint': 1e-10}))
        stored = project_meta.get_asset_opts(self.case.project, _SRC).get('color_inten', {})
        if result.get('ok') and not result.get('partial'):
            self.assertGreater(stored.get('BaseTint', 0), 0)
        self.assertNotEqual(stored.get('BaseTint'), 0)

    def test_existing_lobby_split_stays_independent_and_is_shown_during_review(self):
        original = {'BaseTint': 2.75, 'Glow': 3}
        project_meta.set_asset_opts(self.case.project, _DST, {'color_inten': original})
        review = self.call('material_pair', self.edit)
        self.assertEqual(review.get('keep_lobby_intensity'), 2.75)
        saved = self.call('material_save', dict(self.edit, sync_lobby=True, review_id=review['review_id'],
                                               inten={'BaseTint': 1.25}))
        self.assertTrue(saved.get('ok') and not saved.get('partial'), saved)
        self.assertEqual(saved['keep_lobby_intensity'], 2.75)
        self.assertEqual(project_meta.get_asset_opts(self.case.project, _DST)['color_inten'], original)
        self.assertEqual(project_meta.get_asset_opts(self.case.project, _SRC)['color_inten'], {'BaseTint': 1.25})
        self.assertTrue(self.call('material_pair_undo', {'undo_id': saved['undo_id']})['ok'])
        self.assertEqual(project_meta.get_asset_opts(self.case.project, _DST)['color_inten'], original)

    def test_invalid_metadata_and_bad_request_shape_leave_both_documents_absent(self):
        for bad in ([], ['bad'], True, 'wrong', dict(self.edit, inten={'BaseTint': True}),
                    dict(self.edit, inten={'BaseTint': 1e-10}), dict(self.edit, inten='bad')):
            with self.subTest(bad=bad):
                self.assertFalse(self.call('material_save', bad)['ok'])
        self.assertFalse((self.case.project / (_SRC + '.json')).exists())
        self.assertFalse((self.case.project / (_DST + '.json')).exists())


if __name__ == '__main__':
    unittest.main()
