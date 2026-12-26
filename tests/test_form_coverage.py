"""Form matching uses exact slot identity. Read failures are never missing counterparts."""
import sys
import json
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atelier.handlers.form_coverage import compare, coverage

BODY = 'Characters/1029/1029001/Meshes/SK_Studio'
TEX = 'Characters/1029/1029001/Texture/T_Body'
ALT = 'Characters/1029/1029001/Lobby/T_Body'
MI = 'Materials/MI_Body'


def form(path=TEX, lobby=False, **changes):
    slot = dict(kind='body', slot='MI_Body', mesh=BODY+('_Lobby' if lobby else ''),
                slotIndex=2 if lobby else 0, material=MI, shape='1' if lobby else None,
                textures={'BaseColor':path})
    return dict(slots=[{**slot, **changes}], partial=False)


class Coverage(unittest.TestCase):
    def test_shared_counts_once_and_returns_exact_slot_numbers(self):
        data = compare(form(), form(lobby=True), {TEX})
        self.assertEqual(data['covered'], [TEX])
        [row] = data['rows']
        self.assertEqual(row['status'], 'shared')
        self.assertEqual(row['gameplay'][0]['slotIndex'], 0)
        self.assertEqual(row['lobby'][0]['slotIndex'], 2)
        self.assertEqual(row['lobby'][0]['shape'], '1')

    def test_separate_untouched_and_edited_even_with_the_same_filename(self):
        for edits in ({TEX}, {TEX, ALT}):
            [row] = compare(form(), form(ALT, True), edits)['rows']
            self.assertEqual(row['status'], 'separate')
            self.assertEqual(row['lobby'][0]['gameRel'], ALT)
            self.assertEqual(row['lobby'][0]['edited'], ALT in edits)

    def test_missing_differs_from_partial_and_other_mesh(self):
        for other, status in ((form(ALT, True, textures={}), 'missing'),
                              (form(ALT, True, mesh='Other/SK_Studio_Lobby'), 'missing'),
                              (dict(slots=[], partial=True), 'unknown')):
            data = compare(form(), other, {TEX, 'Other/T_Body'})
            self.assertEqual(data['rows'][0]['status'], status)
            self.assertEqual(data['unmatched'], ['Other/T_Body'])

    def test_ambiguous_shapes_do_not_pick_a_counterpart(self):
        lobby = form(TEX, True)
        lobby['slots'].extend(form(ALT, True, shape='2')['slots'])
        [row] = compare(form(), lobby, {TEX})['rows']
        self.assertEqual(row['status'], 'unknown')
        self.assertEqual([c['shape'] for c in row['lobby']], ['1','2'])

    def test_material_edit_can_be_opened_without_a_texture(self):
        [row] = compare(form(), form(ALT, True), {MI})['rows']
        self.assertEqual(row['gameplay'][0]['fileType'], 'material')
        self.assertIsNone(row['parameter'])
        self.assertEqual(row['status'], 'shared')

    def test_renumbered_lobby_slot_needs_the_positional_material_path(self):
        base = 'Characters/1036/1036001/Materials/'
        a = form(slot='MI_1036001_Equip', slotIndex=4, material=base+'MI_1036001_Equip')
        b = form(lobby=True, slot='MI_1036001_Equip03', slotIndex=4, material=base+'Lobby/MI_1036001_Equip')
        [row] = compare(a,b,{TEX})['rows']
        self.assertEqual(row['status'], 'shared')
        self.assertEqual(row['lobby'][0]['slot'], 'MI_1036001_Equip03')
        b['slots'][0]['material'] = 'Other/Materials/Lobby/MI_1036001_Equip'
        self.assertEqual(len(compare(a,b,{TEX})['rows']), 2)

    def test_no_query_for_untrusted_ids(self):
        for skin in (None, 1234567, '1234567/', '1234'):
            with self.assertRaises(ValueError):
                coverage(skin)


class PairCoverage(unittest.TestCase):
    def setUp(self):
        from atelier import config
        from material_pair_fixture import StockPair
        from test_asset_contract import _SRC, _DST, _SKIN
        self.skin, self.game, self.lobby = _SKIN, _SRC, _DST
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(config.project_context(str(self.root)))
        self.pair = self.enterContext(StockPair())
        a, b = self.pair.stock.bindings

        def side(row):
            return form(mesh=row.mesh, slot=row.slot, slotIndex=row.slot_index, material=row.material,
                        shape=row.shape if row.form == 'lobby' else None)

        self.sides = [side(a), side(b)]
        self.enterContext(patch('atelier.handlers.costume_textures.find',
                                side_effect=lambda _, side, **kw: self.sides[side == 'lobby']))
        self.enterContext(patch('atelier.web.browse.all_imported', return_value=[
            dict(game_rel=self.game, file_type='material'), dict(game_rel='Other/Texture', file_type='texture')]))
        self.file = self.root / (self.game + '.json')
        self.file.parent.mkdir(parents=True)
        self.file.write_text(json.dumps(self.pair.documents[self.game]), encoding='utf-8')

    def test_coverage_agrees_with_editor_and_keeps_untouched_lobby_and_unmatched_paths(self):
        from atelier.handlers import material_pairing
        result = coverage(self.skin)
        self.assertEqual(result['unmatched'], ['Other/Texture'])
        [row] = result['rows']
        self.assertEqual(row['status'], 'separate')
        self.assertFalse(row['lobby'][0]['edited'])
        decision = row['pair_decision']
        self.assertNotIn('review_id', decision)
        self.assertFalse((self.root / (self.lobby + '.json')).exists())
        self.assertEqual((decision['action'], decision['target']), ('allow', self.lobby))
        review = material_pairing.review(self.game, {}, {})
        self.assertEqual((decision['target'], decision['code']), (review['target'], review['code']))
        self.assertEqual(self.pair.read.call_count, 2)

    def test_multiple_named_rows_use_one_live_receipt_but_each_checks_its_own_surface(self):
        from atelier.handlers import material_pairing
        for side in self.sides:
            original, = side['slots']
            side['slots'].append(dict(original, slot='Other', slotIndex=8, material=original['material']+'_Other'))
        edits = [dict(game_rel=slot['material'], file_type='material') for slot in self.sides[0]['slots']]
        with (patch('atelier.web.browse.all_imported', return_value=edits),
              patch('atelier.asset_evidence.recent_snapshot', return_value=self.pair.stock) as recent,
              patch.object(material_pairing, 'check', wraps=material_pairing.check) as checks):
            result = coverage(self.skin)
            recent.assert_called_once_with(self.skin, ('gameplay', 'lobby'))
            self.pair.snapshot.assert_not_called()
            self.assertEqual(checks.call_count, 2)
            self.assertEqual({r['slot']: r['pair_decision']['action'] for r in result['rows']},
                             {'Outer_fabric': 'allow', 'Other': 'block'})
            self.assertEqual(self.pair.owners.call_count, 2)
            recent.return_value = None
            self.assertEqual(coverage(self.skin), result)
            self.pair.snapshot.assert_called_once_with(self.skin, ('gameplay', 'lobby'),
                                                       generation=self.pair.stock.generation)
            self.assertEqual(self.pair.owners.call_count, 4)

    def test_stale_or_positional_row_never_identifies_a_write_partner(self):
        slot = self.sides[1]['slots'][0]
        slot['slotIndex'] = 8
        [row] = coverage(self.skin)['rows']
        self.assertEqual((row['status'], row['pair_decision']['action']), ('unknown', 'block'))
        slot.update(slot='Elsewhere', slotIndex=3, material=self.game.replace('Materials/', 'Materials/Lobby/'))
        [row] = coverage(self.skin)['rows']
        self.assertEqual((row['status'], row['pair_decision']['action']), ('unknown', 'block'))
        self.assertFalse(row['pair_decision']['target'])

    def test_partial_issues_retain_the_form_path_and_recovery(self):
        issues = []
        for view, side in zip(('gameplay', 'lobby'), self.sides):
            issue = dict(code='mesh_layout', path=side['slots'][0]['mesh'],
                         reason='The material slots could not be read.', recovery='Check the installed files.')
            side.update(partial=True, issues=[issue])
            issues.append(dict(issue, view=view))
        result = coverage(self.skin)
        self.assertEqual(result['partial'], ['gameplay', 'lobby'])
        self.assertEqual(result.get('issues'), issues)

    def test_partial_and_missing_are_separate_and_do_not_start_stock_inspection(self):
        self.sides[1]['slots'] = []
        for partial, status in ((True, 'unknown'), (False, 'missing')):
            self.sides[1]['partial'] = partial
            result = coverage(self.skin)
            [row] = result['rows']
            self.assertEqual(row['status'], status)
            self.assertEqual(row['pair_decision']['action'], 'block')
            self.assertEqual(result['partial'], ['lobby'] if partial else [])
        self.assertFalse(self.pair.snapshot.called)

    def test_incompatible_saved_controls_are_named_without_demanding_a_lobby_edit(self):
        from material_pair_fixture import document
        self.file.write_text(json.dumps(document(self.game, scalar=.2)), encoding='utf-8')
        [row] = coverage(self.skin)['rows']
        decision = row['pair_decision']
        self.assertNotEqual(decision['action'], 'allow')
        self.assertIn('Speed', decision['reason'])
        self.assertEqual(row['status'], 'separate')


if __name__ == '__main__':
    unittest.main()
