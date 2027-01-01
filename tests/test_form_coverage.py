# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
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
        self.enterContext(patch('atelier.material_owners.installation', return_value=(
            'synthetic', ('Test.utoc',), (('Test.utoc', 1, 2, (3, 4)),))))
        self.enterContext(patch('atelier.index.index_lookup', return_value={}))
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
              patch.object(material_pairing, '_bindings', wraps=material_pairing._bindings) as checks):
            result = coverage(self.skin)
            recent.assert_called_once_with(self.skin, ('gameplay', 'lobby'))
            self.pair.snapshot.assert_not_called()
            self.assertCountEqual([call.args[1] for call in checks.call_args_list],
                                  [edit['game_rel'] for edit in edits])
            self.assertEqual({r['slot']: r['pair_decision']['action'] for r in result['rows']},
                             {'Outer_fabric': 'allow', 'Other': 'block'})
            self.assertEqual(self.pair.owners.call_count, 2)
            recent.return_value = None
            self.assertEqual(coverage(self.skin), result)
            self.pair.snapshot.assert_called_once_with(self.skin, ('gameplay', 'lobby'),
                                                       generation=self.pair.stock.generation)
            self.assertEqual(self.pair.owners.call_count, 4)

    def two_surfaces(self, *, unsupported=False):
        from dataclasses import replace
        from material_pair_fixture import document
        from test_asset_contract import _MASTER, _TEXTURE
        stock = self.pair.stock
        assets = list(stock.assets)
        refs = list(stock.references)
        extra = []
        for n, (row, side) in enumerate(zip(stock.bindings, self.sides)):
            other = row.material + '_Trim'
            position = row.slot_index + 1
            extra.append(replace(row, material=other, default=other, slot='Trim', slot_index=position,
                                 sections=((0, position, position, position),)))
            assets.append(replace(next(a for a in stock.assets if a.path == row.material),
                                  path=other, package_id=f'{100+n:016x}', digest=str(n+1)*64))
            refs.append(replace(next(r for r in stock.references if r.path == row.material), path=other))
            self.pair.documents[other] = document(other, master='Other/M_Trim' if unsupported else _MASTER)
            side['slots'].append(dict(side['slots'][0], slot='Trim', slotIndex=position, material=other))
        refs = tuple(replace(r, importers=r.importers + tuple(b.material for b in extra))
                     if r.path in (_MASTER, _TEXTURE) else r for r in refs)
        stock = replace(stock, bindings=(*stock.bindings, *extra), assets=tuple(assets), references=refs)
        self.pair.stock = self.pair.snapshot.return_value = stock
        self.enterContext(patch('atelier.web.browse.all_imported', return_value=[
            dict(game_rel=row.material, file_type='material') for row in stock.bindings if row.form == 'gameplay']))
        self.trim = self.root / (extra[0].material + '.json')
        self.trim.write_text(json.dumps(self.pair.documents[extra[0].material]), encoding='utf-8')
        return stock

    def test_read_only_batch_rechecks_one_union_and_every_owner(self):
        from atelier.handlers import costume_components, material_pairing
        stock = self.two_surfaces()
        before = self.file.read_bytes(), self.trim.read_bytes()
        with (patch.object(costume_components, 'project_issues', wraps=costume_components.project_issues) as layouts,
              patch.object(material_pairing, '_revision', wraps=material_pairing._revision) as revisions,
              patch.object(material_pairing, '_project_users', wraps=material_pairing._project_users) as users):
            rows = coverage(self.skin)['rows']
            self.assertEqual(len(rows), 2)
            self.assertEqual([r['pair_decision']['action'] for r in rows], ['allow', 'allow'])
            self.assertEqual(layouts.call_count, 1)
            self.assertCountEqual(layouts.call_args.args[1], stock.bindings)
            for calls in revisions, users:
                self.assertEqual(calls.call_count, 2)
                for call in calls.call_args_list:
                    self.assertCountEqual(call.args[0], stock.bindings)
            self.assertCountEqual([call.args for call in self.pair.owners.call_args_list],
                                  [(b.material, b.mesh) for b in stock.bindings])
        for row in rows:
            self.assertNotIn('review_id', row['pair_decision'])
            cells = row['gameplay'][0], row['lobby'][0]
            expected = material_pairing.check(cells[0]['gameRel'], stock=stock, cells=cells)
            self.assertEqual(row['pair_decision'], expected)
        self.assertFalse(material_pairing._reviews)
        self.assertEqual(before, (self.file.read_bytes(), self.trim.read_bytes()))

    def test_replacing_the_store_during_the_last_check_withholds_both_pairs(self):
        from atelier import material_owners
        self.two_surfaces()
        seen = []
        def reset(material, mesh, **kwargs):
            seen.append((material, mesh))
            if len(seen) == 4:
                material_owners.invalidate()
            return True
        self.pair.owners.side_effect = reset
        decisions = [r['pair_decision'] for r in coverage(self.skin)['rows']]
        self.assertEqual(len(seen), 4)
        self.assertEqual(len(decisions), 2)
        self.assertTrue(all(d['action'] == 'block' and not d['target'] and d['recovery'] for d in decisions))

    def test_a_failed_surface_check_is_not_retried_inside_the_same_review(self):
        from atelier.handlers import material_pairing
        self.two_surfaces()
        real = material_pairing._bindings
        seen = []
        def read(stock, source, hint, cells):
            seen.append(source)
            if seen == [self.game]:
                raise OSError('first read failed')
            return real(stock, source, hint, cells)
        with patch.object(material_pairing, '_bindings', side_effect=read):
            rows = coverage(self.skin)['rows']
        self.assertEqual([r['pair_decision']['code'] for r in rows], ['unavailable', 'verified'])
        self.assertEqual(seen, [self.game, self.game + '_Trim'])
        self.assertFalse(rows[0]['pair_decision']['target'])

    def test_unreadable_project_keeps_the_reason_and_no_target(self):
        self.two_surfaces()
        (self.root / 'MI_Extra.json').write_text('{bad json')
        decisions = [r['pair_decision'] for r in coverage(self.skin)['rows']]
        self.assertEqual([d['code'] for d in decisions], ['project_unreadable'] * 2)
        self.assertTrue(all(d['action'] == 'block' and d['recovery'] and not d['target'] for d in decisions))

    def test_batch_rechecks_the_first_pair_after_the_second_material_read(self):
        self.two_surfaces(unsupported=True)
        def change(path, *args):
            if path == self.lobby + '_Trim':
                self.file.write_text(json.dumps(self.pair.documents[self.game], indent=2), encoding='utf-8')
            return self.pair.original(path, *args)
        self.pair.read.side_effect = change
        decisions = [r['pair_decision'] for r in coverage(self.skin)['rows']]
        self.assertEqual(len(decisions), 2)
        self.assertTrue(all(d['action'] == 'block' and not d['target'] and d['recovery'] for d in decisions))

    def test_batch_checks_new_mesh_or_material_users_outside_the_selected_scope(self):
        from atelier.handlers import material
        self.two_surfaces()
        def link(path, *args):
            if path == self.lobby + '_Trim':
                (self.root / 'MI_Extra.json').write_text(json.dumps({material._SOURCE_KEY: self.game}))
            return self.pair.original(path, *args)
        self.pair.read.side_effect = link
        rows = coverage(self.skin)['rows']
        self.assertTrue((self.root / 'MI_Extra.json').exists())
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r['pair_decision']['action'] == 'block' and not r['pair_decision']['target']
                            for r in rows))

    def added_mesh(self):
        from atelier import added_assets
        owner = 'Characters/1000/1000001/Meshes/SK_Extra'
        identity = 'd' * 32
        base = self.root / '.atelier/added-assets' / identity / 'SK_Extra'
        base.parent.mkdir(parents=True)
        base.with_suffix('.uasset').write_bytes(b'imports')
        payload = base.with_suffix('.uexp')
        payload.write_bytes(b'original')
        marker = self.root / (owner + '.asset.json')
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps(dict(id=identity, file_type='mesh', version=1)))
        target = self.game + '_Trim'
        cooked = {'Exports': [{'ObjectName': 'SK_Extra', 'ClassIndex': -1}],
                  'Imports': [{'ClassName': 'Class', 'ObjectName': 'SkeletalMesh'},
                              {'ClassName': 'Package', 'ObjectName': '/Game/Marvel/' + target},
                              {'ClassName': 'MaterialInstanceConstant', 'ObjectName': target.rsplit('/', 1)[1],
                               'OuterIndex': -2}]}
        return payload, self.enterContext(patch.object(added_assets, '_read_package', return_value=cooked))

    def test_unchanged_cooked_mesh_import_only_blocks_the_surface_it_references(self):
        from atelier.handlers import material_pairing
        stock = self.two_surfaces()
        payload, read = self.added_mesh()
        rows = coverage(self.skin)['rows']
        read.assert_called_once()
        self.assertEqual([r['pair_decision']['code'] for r in rows], ['verified', 'project_users'])
        for row in rows:
            pair = row['gameplay'][0], row['lobby'][0]
            exact = material_pairing.check(pair[0]['gameRel'], stock=stock, cells=pair)
            self.assertEqual(row['pair_decision'], exact)
        self.assertEqual(payload.read_bytes(), b'original')

    def test_replacing_the_added_mesh_during_coverage_revokes_all_earlier_targets(self):
        self.two_surfaces()
        payload, read = self.added_mesh()
        def change(path, *args):
            if path == self.lobby + '_Trim':
                payload.write_bytes(b'modified')
            return self.pair.original(path, *args)
        self.pair.read.side_effect = change
        decisions = [r['pair_decision'] for r in coverage(self.skin)['rows']]
        self.assertEqual(payload.read_bytes(), b'modified')
        read.assert_called_once()
        self.assertEqual(len(decisions), 2)
        self.assertTrue(all(d['action'] == 'block' and not d['target'] and d['recovery'] for d in decisions))

    def test_one_hidden_slot_does_not_reassign_or_hide_a_verified_neighbour(self):
        self.two_surfaces()
        def hidden(mesh):
            return [] if mesh.endswith('_Lobby') else [dict(slot_index=4, slot_name='Trim')]
        with patch('atelier.handlers.meshvisibility.hidden_sections', side_effect=hidden):
            rows = coverage(self.skin)['rows']
            self.assertEqual([r['pair_decision']['code'] for r in rows], ['verified', 'project_hidden'])
            self.assertFalse(rows[1]['pair_decision']['inspectable'])

    def test_blocked_trim_does_not_hide_valid_colour_or_gain_a_write_ticket(self):
        from atelier.handlers import material_pairing
        self.two_surfaces(unsupported=True)
        rows = coverage(self.skin)['rows']
        self.assertEqual([r['pair_decision']['code'] for r in rows], ['verified', 'master'])
        self.assertEqual([r['pair_decision']['target'] for r in rows], [self.lobby, self.lobby + '_Trim'])
        self.assertFalse(material_pairing._reviews)

    def test_cancellation_during_batch_cannot_return_earlier_decisions(self):
        from atelier import jobs
        from atelier.handlers import material_pairing
        self.two_surfaces()
        def cancel(path, *args):
            if path == self.lobby + '_Trim':
                raise jobs.Cancelled
            return self.pair.original(path, *args)
        self.pair.read.side_effect = cancel
        with self.assertRaises(jobs.Cancelled):
            coverage(self.skin)
        self.assertFalse(material_pairing._reviews)

    def test_a_bad_slot_cannot_bypass_final_validation_for_other_pairs(self):
        self.two_surfaces()
        for side in self.sides:
            first = side['slots'][0]
            side['slots'].append(dict(first, slot='Orphan', slotIndex=9,
                                      material=first['material'] + '_Orphan'))
        edits = [dict(game_rel=x['material'], file_type='material') for x in self.sides[0]['slots']]
        def edit(path, *args):
            if path == self.lobby + '_Trim':
                self.file.write_bytes(self.file.read_bytes() + b' ')
            return self.pair.original(path, *args)
        self.pair.read.side_effect = edit
        with patch('atelier.web.browse.all_imported', return_value=edits):
            rows = coverage(self.skin)['rows']
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(r['pair_decision']['action'] == 'block' for r in rows))

    def test_owner_failure_cannot_be_dismissed_by_a_different_slots_visibility_issue(self):
        self.two_surfaces()
        self.pair.owners.side_effect = [True, None] + [True] * 10
        def hidden(mesh):
            return [] if mesh.endswith('_Lobby') else [dict(slot_index=4, slot_name='Trim')]
        with patch('atelier.handlers.meshvisibility.hidden_sections', side_effect=hidden):
            rows = coverage(self.skin)['rows']
        self.assertEqual([r['pair_decision']['code'] for r in rows], ['ownership', 'project_hidden'])
        self.assertTrue(all(r['pair_decision']['target'] is None for r in rows))

    def test_mixed_shared_project_use_does_not_bypass_the_final_input_check(self):
        from atelier.handlers import material
        self.two_surfaces()
        (self.root / 'MI_Extra.json').write_text(json.dumps({material._SOURCE_KEY: self.game + '_Trim'}))
        def change(path, *args):
            if path == self.lobby + '_Trim':
                self.file.write_bytes(self.file.read_bytes() + b' ')
            return self.pair.original(path, *args)
        self.pair.read.side_effect = change
        self.assertTrue(all(r['pair_decision']['action'] == 'block' for r in coverage(self.skin)['rows']))

    def test_a_new_reader_revokes_inspectable_and_eligible_targets_together(self):
        from atelier.handlers import material_pairing
        self.two_surfaces(unsupported=True)
        def invalidate(path, *args):
            if path == self.lobby + '_Trim':
                material_pairing.invalidate()
            return self.pair.original(path, *args)
        self.pair.read.side_effect = invalidate
        rows = coverage(self.skin)['rows']
        self.assertEqual([r['status'] for r in rows], ['unknown', 'unknown'])
        self.assertTrue(all(not r['pair_decision']['target'] for r in rows))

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
