# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Synthetic checks for the opt-in Storm comparison. No installed files or native readers."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

import native_hair_pair as pair
import native_hair_swap as single


def sample(material):
    return dict(bones=5, maps=[[], [1, 0]], loads=['Skeleton', 'Body', material],
                slots=[dict(key='Hair', name='Hair', material=material, linked=True),
                       dict(key='Skin', name='Skin', material='Body', linked=True)],
                lods=[dict(storage='ubulk', sections=[[0, 0], [1, 1]]),
                      dict(storage='uexp', sections=[[0, 1], [1, 0]])])


class StormPair(unittest.TestCase):
    def test_restore_detects_a_changed_lobby_preview_even_with_the_same_recipe(self):
        with TemporaryDirectory() as folder, patch('atelier.handlers.hair_swap.saved') as saved, \
                patch('atelier.handlers.meshreplace.is_original', return_value=True):
            case = Mock(project=Path(folder))
            lobby = pair.TARGET + '_Lobby'
            case.imported.return_value = [pair.TARGET, lobby]
            saved.side_effect = lambda path: {'donor': pair.DONOR+'_Lobby'} if path == lobby else None
            for suffix in ('.mesh.json', '.mesh.glb'):
                file = Path(folder, lobby + suffix)
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(b'unchanged')
            original = {'game_rel': pair.TARGET, 'state': 'original'}
            case.job.return_value = original
            self.assertEqual(pair.restore(case)['lobby'], 'hair-swap')

            def damage_lobby(*_):
                Path(folder, lobby + '.mesh.glb').write_bytes(b'changed')
                return original

            case.job.side_effect = damage_lobby
            with self.assertRaises(AssertionError):
                pair.restore(case)

    def test_coordinated_readback_and_restore_use_both_exact_targets_once(self):
        case = Mock()
        case.imported.return_value = []
        receipt, reopened = {}, {mesh: object() for mesh, _ in pair.FORMS.values()}
        case.export.return_value = receipt, reopened
        result = {'cases': {}}

        def review(_case, row):
            row['streamed'] = row['target'] == pair.TARGET
            case.imported.return_value.append(row['target'])

        with (patch.object(pair, 'review', side_effect=review), patch.object(pair, 'readback') as check,
              patch.object(pair, 'restore') as restore):
            pair.run(case, result)
            case.export.assert_called_once_with(list(reopened), 'pair', sidecars={pair.TARGET: ['.ubulk']})
            self.assertEqual([call.args[2] for call in check.call_args_list], list(reopened.values()))
            restore.assert_called_once_with(case)
            case.imported.return_value = []
            check.reset_mock()
            check.side_effect = [ValueError('Missing donor load edge'), None]
            result = {'cases': {}}
            with self.assertRaisesRegex(AssertionError, 'Missing donor load edge'):
                pair.run(case, result)
            self.assertEqual(check.call_count, 2)
            self.assertEqual(result['first_failure']['form'], 'gameplay')

    def test_refusal_records_both_forms_and_never_accepts_or_exports_a_preview(self):
        case = Mock()
        case.imported.return_value = []
        case.job.side_effect = [dict(checked=3, unreadable=0, candidates=[], reason='Scalp missing at LOD 2'),
                                ValueError('Missing target scalp'),
                                dict(checked=2, unreadable=0, candidates=[], reason='Cloth simulation'),
                                dict(fit_token='discard')]
        result = {'cases': {}}
        with self.assertRaisesRegex(AssertionError, 'Scalp missing at LOD 2'):
            pair.run(case, result)
        self.assertEqual(result['cases']['gameplay']['preview_refusal'], 'Missing target scalp')
        self.assertIn('disagree', result['cases']['lobby']['preview_refusal'])
        self.assertEqual([c.args[0] for c in case.job.call_args_list], ['hair_swap/choices', 'hair_swap/preview'] * 2)
        self.assertEqual(case.request.call_args_list, [call('mesh_fit_discard', {'fit_token': 'discard'})])
        case.export.assert_not_called()

    def test_a_load_edge_must_name_the_slot_object_and_the_mesh_export(self):
        doc = {'Imports': [{'ObjectName': '/Game/Marvel/New'}, {'ObjectName': 'New', 'OuterIndex': -1}],
               'Exports': [{'ObjectName': 'Body', 'SerialOffset': 10, 'SerialSize': 80,
                            'CreateBeforeSerializationDependencies': [-1], 'Data': [
                                {'Name': 'LODInfo', 'Value': [{'Value': []}]}]}]}
        slot = dict(slot_name='Hair', pkg_idx=-2, pkg_off=40)
        section = dict(mat=0, num_tris=2, num_verts=4)
        model = SimpleNamespace(uasset=bytes(10), bones=['head'], materials=[slot], base='Body',
                                lods=[dict(buf='uexp', sections=[section])])
        row = pair.layout(model, doc)
        self.assertFalse(row['slots'][0]['linked'])
        doc['Exports'][0]['CreateBeforeSerializationDependencies'] = [-2]
        self.assertTrue(pair.layout(model, doc)['slots'][0]['linked'])

    def test_preview_and_accept_failures_retain_the_first_specific_reason(self):
        failed = {'state': 'failed', 'result': {'ok': False, 'error': 'Missing LOD 3'}}
        with self.assertRaisesRegex(ValueError, 'Missing LOD 3'):
            pair.check_response('jobs/123', {'ok': True, 'job': failed})
        with self.assertRaisesRegex(ValueError, 'Dependency missing'):
            pair.check_response('install_mod', {'ok': False, 'error': 'Dependency missing'})

    def test_reopened_skin_rows_distinguish_padding_from_a_lost_influence(self):
        import numpy as np
        # A replacement can remove the only ten-influence vertex in a variable LOD.
        # The reader decodes local padding to the first section bone, here bone 7.
        def part(width):
            indices = np.full((3, width), 7, np.uint16)
            weights = np.zeros((3, width), np.float32)
            weights[:, 0] = 1
            indices[1, 0] = 9
            return dict(global_idx=indices, weight=weights, bonemap=[7, 9])

        original = part(10)
        for width in (8, 9, 10, 11):
            with self.subTest(width=width):
                actual = part(width)
                single.compare_skin(actual, original)
                single.compare_skin(original, actual, np.arange(3))
                for field in ('weight', 'global_idx'):
                    actual[field][-1, -1] += 1
                    with self.assertRaises(AssertionError):
                        single.compare_skin(actual, original)
                    with self.assertRaises(AssertionError):
                        single.compare_skin(original, actual)
                    actual[field][-1, -1] -= 1
                with self.assertRaises(AssertionError):
                    single.compare_skin(actual, original, np.zeros(3, dtype=int))
        with self.assertRaises(AssertionError):
            single.compare_skin(part(7), original)
        with self.assertRaises(AssertionError):
            single.compare_skin(dict(part(9), bonemap=[7, 10]), original)
        with self.assertRaises(AssertionError):
            single.compare_skin(dict(part(9), weight=part(10)['weight']), original)

    def test_reopened_geometry_is_compared_to_the_donor_and_original(self):
        from atelier.handlers import hair_swap
        import numpy as np

        def part(x):
            return dict(positions=np.array([[x, 0, 0]]), triangles=np.zeros((1, 3)), color=None,
                        uv=np.zeros((1, 3, 2)), normal=None, tangent=None, tan_w=None, seams=b'',
                        bonemap=[2], weight=[255], global_idx=[2])

        def model(x):
            return SimpleNamespace(lods=[dict(hi_prec_tangent=False, num_tex_coords=3)],
                                   bones=['head'], parts=[part(x), part(8)])

        def body(x):
            return SimpleNamespace(model=model(x), levels=[[0, 1]], roles={1: (0, 'MI_Hair')},
                                   scalp_masks=(), hair_layers=(), detail_index=lambda *a, **k: None)

        before, donor = body(1), body(2)
        with patch.object(hair_swap, '_sections', side_effect=lambda m, level: m.parts):
            single.compare_geometry(before, donor, model(2), {'hair-1'}, {}, {})
            for changed in (0, 1):
                cooked = model(2)
                cooked.parts[changed] = part(999)
                with self.subTest(section=changed), self.assertRaises(AssertionError):
                    single.compare_geometry(before, donor, cooked, {'hair-1'}, {}, {})

    def test_requested_donor_refusal_survives_other_candidates(self):
        response = dict(candidates=[dict(game_rel='other', parts=None)],
                        blocked=[dict(game_rel='wrong', reason='Other refusal'),
                                 dict(game_rel='exact', reason='Hair outline failed at LOD 2')])
        with self.assertRaisesRegex(ValueError, 'Hair outline failed at LOD 2'):
            pair.chosen_parts(response, 'exact')
        self.assertIsNone(pair.chosen_parts(response, 'other'))

    def test_both_existing_and_new_load_dependencies_are_required(self):
        target, donor, cooked = sample('Old'), sample('New'), sample('New')
        cooked['loads'].append('Old')
        repoints = {'Hair': 'New'}
        pair.compare_layout(target, donor, cooked, repoints)
        for broken in ('Old', 'New', 'Body', 'Skeleton'):
            with self.subTest(broken=broken), self.assertRaisesRegex(AssertionError, 'dependencies'):
                pair.compare_layout(target, donor, dict(cooked, loads=[p for p in cooked['loads'] if p != broken]),
                                    repoints)
        cooked['slots'][0]['linked'] = False
        with self.assertRaisesRegex(AssertionError, 'Hair'):
            pair.compare_layout(target, donor, cooked, repoints)

    def test_wrong_form_missing_lod_changed_remap_and_hidden_substitution_fail(self):
        target, donor, cooked = sample('Old'), sample('New'), sample('New')
        cooked['loads'].append('Old')
        for problem in ('form', 'bones', 'maps', 'missing', 'raw', 'effective', 'untouched', 'storage', 'disabled'):
            row = deepcopy(cooked)
            if problem == 'form':
                row['slots'][0]['material'] = 'New_Lobby'
            elif problem == 'bones':
                row['bones'] += 1
            elif problem == 'maps':
                row['maps'][1].reverse()
            elif problem == 'missing':
                row['lods'].pop()
            elif problem == 'untouched':
                row['slots'][1]['material'] = 'New'
            elif problem == 'storage':
                row['lods'][0]['storage'] = 'uexp'
            elif problem == 'disabled':
                row['lods'][0]['disabled'] = [1]
            else:
                row['lods'][1]['sections'][0][int(problem == 'effective')] ^= 1
            with self.subTest(problem=problem), self.assertRaises(AssertionError):
                pair.compare_layout(target, donor, row, {'Hair': 'New'})

    def test_new_section_must_address_a_verified_donor_slot(self):
        target, donor, cooked = sample('Old'), sample('New'), sample('Old')
        cooked['slots'].append(dict(key='Cut', name='Cut', material='New', linked=True))
        cooked['loads'].append('New')
        cooked['lods'][0]['sections'].append([2, 2])
        pair.compare_layout(target, donor, cooked, {'Cut': 'New'})
        for bad in ([2, 1], [1, 2], [3, 3]):
            cooked['lods'][0]['sections'][-1] = bad
            with self.subTest(bad=bad), self.assertRaises(AssertionError):
                pair.compare_layout(target, donor, cooked, {'Cut': 'New'})


if __name__ == '__main__':
    unittest.main()
