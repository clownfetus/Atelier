"""Project and geometry boundaries for single-form hair exchanges."""
import atexit
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
temporary = tempfile.TemporaryDirectory(prefix='atelier-test-hair-')
atexit.register(temporary.cleanup)
os.environ['ATELIER_DATA_DIR'] = temporary.name
from atelier import config
from atelier.handlers import hair_strands, hair_swap as hair, meshfit_preview, meshreplace

TARGET = 'Characters/1015/1015502/Meshes/SK_1015_1015502'
DONOR = 'Characters/1015/1015800/Meshes/SK_1015_1015800'


def islands():
    points = np.arange(18, dtype='f4').reshape(6, 3)
    pairs = np.array([[1, 0], [1, 1], [0, 2], [1, 2], [1, 3], [0, 4]], '<u4')
    links = struct.pack('<6I', 4, 1, 0, 4, 3, 6) + pairs.tobytes()
    part = dict(positions=points, morph_rest=points, morph_ids=np.arange(6)+45, morph_lods=np.zeros(6),
                mat=1, bonemap=[0, 1, 2], triangles=np.array([[0, 1, 2], [3, 4, 5]], dtype='<u4'),
                global_idx=np.array([[0], [0], [1], [2], [1], [2]]), weight=np.ones((6, 1)),
                uv=np.zeros((6, 2, 2)), color=None, normal=points, tangent=points, tan_w=np.ones(6), seams=links)
    bones = [{'name':name} for name in ('Hair_05_L', 'head', 'L_brow_01')]
    return part, bones


class Hair(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.enterContext(config.project_context(directory.name))
        self.base = config.project_base(TARGET)
        Path(self.base).parent.mkdir(parents=True)

    def test_exact_hero_rig_form_and_paths(self):
        hair._pair(TARGET, DONOR)
        hair._pair(TARGET+'_Lobby', DONOR+'_Lobby')
        for path in (TARGET, DONOR+'_Lobby', DONOR.replace('1015', '1031'), DONOR.replace('SK_1015_', '10152/SK_10152_'),
                     DONOR.replace('Meshes/', 'Weapons/'), DONOR+'/../file', None):
            with self.subTest(path=path), self.assertRaises(ValueError):
                hair._pair(TARGET, path)

    def test_selector_uses_installed_assets_in_the_exact_form(self):
        with patch('atelier.web.browse.char_skin_ids', return_value=['1015502','1015800','1015001']), \
                patch('atelier.index.index_lookup', return_value={DONOR.lower()+'.uasset':(DONOR+'.uasset',)}):
            self.assertEqual([r['game_rel'] for r in hair.choices(TARGET)['candidates']], [DONOR])
            self.assertFalse(hair.choices(TARGET+'_Lobby')['candidates'])

    def test_other_form_requires_both_exact_installed_bodies(self):
        lobby = [path+'_Lobby' for path in (TARGET, DONOR)]
        lookup = {path.lower()+'.uasset':(path+'.uasset',) for path in (TARGET, DONOR, *lobby)}
        with patch('atelier.index.index_lookup', return_value=lookup):
            self.assertEqual(hair._other_form(TARGET, DONOR),
                             dict(game_rel=lobby[0], donor=lobby[1], form='Lobby'))
            self.assertEqual(hair._other_form(*lobby), dict(game_rel=TARGET, donor=DONOR, form='Gameplay'))
            lookup[lobby[1].lower()+'.uasset'] = (lobby[1].lower()+'.uasset',)
            self.assertIsNone(hair._other_form(TARGET, DONOR))
            del lookup[lobby[0].lower()+'.uasset']
            self.assertIsNone(hair._other_form(TARGET, DONOR))

    def test_lobby_precision_exception_does_not_enable_cloth_or_missing_data(self):
        report = dict(status='unsupported', unsupported=['high_precision_tangent'], lods=[dict(blob='uexp')])
        hair._check_layout(report, TARGET)
        for changes in (dict(unsupported=['cloth','high_precision_tangent']), dict(status='error'),
                        dict(lods=[dict(blob='missing')]), dict(unsupported=['bone_weight_16'])):
            with self.assertRaises(ValueError):
                hair._check_layout({**report, **changes}, TARGET)
        with self.assertRaisesRegex(ValueError, 'Lobby.*cloth'):
            hair._check_layout(dict(report, unsupported=['cloth']), TARGET+'_Lobby')

    def test_part_selection_cannot_target_other_slots_or_save_a_failed_fit(self):
        model = SimpleNamespace(materials=[dict(slot_name=name, slot_name_number=0)
                                          for name in ('Hair', 'Brows', 'Rim')])
        target = hair.Body(model, [[0,1,2]], {1:(0,'cut')}, [], (1,'face'), rim=(2,'body'))
        donor = hair.Body(model, [[0,1,2]], {1:(0,'cut2')}, [], (1,'ink'), rim=(2,'edge'))
        options, roles, slots, touched, layers, extras = hair._layer_plan(target, donor, None)
        self.assertTrue(all(option['selected'] for option in options))
        self.assertEqual(slots, {0:'cut2', 3:'ink', 4:'edge'})
        self.assertEqual(len(extras), 2)
        _, roles, slots, touched, layers, extras = hair._layer_plan(target, donor, ['hair-1'])
        self.assertEqual((roles, slots, touched, extras), ([1], {0:'cut2'}, {0,1,2}, []))
        self.assertEqual([layer[2] for layer in layers], [None,None])
        _, roles, slots, touched, layers, extras = hair._layer_plan(target, donor, ['outline'])
        self.assertEqual((roles, slots, touched), ([], {3:'edge'}, {2,3}))
        for invalid in ([], 'strands', ['strands']*2, ['face'], [1], [None], [['outline']]):
            with self.subTest(parts=invalid), self.assertRaises(ValueError):
                hair._layer_plan(target, donor, invalid)
        with patch.object(hair, 'prepare', side_effect=hair.PartMismatch('Too far.', options, 'hair-1')):
            result = hair.preview_selection(TARGET, DONOR)
            self.assertFalse(result['ok'])
            self.assertNotIn('fit_token', result)
            self.assertEqual(result['retry_parts'], options)

    def test_missing_layer_on_other_form_explains_how_to_preview_its_parts(self):
        lobby = SimpleNamespace(roles={1: (0, 'cut')}, strands=None, rim=(2, 'edge'))
        with self.assertRaisesRegex(ValueError, 'unavailable.*Preview hair'):
            hair.part_choices(lobby, ['hair-1', 'strands'])
        self.assertEqual([row['id'] for row in hair.part_choices(lobby)], ['hair-1', 'outline'])

    def test_graft_preserves_complex_exports_and_only_changes_the_material_address(self):
        import base64
        from subprocess import CompletedProcess
        from atelier.handlers import mesh, meshgraft
        header = Path(self.base + '.uasset')
        asset = header.with_suffix('.uexp')
        header.write_bytes(b'header')
        raw = b'morph..!' + struct.pack('<i', -2) + b'mesh' + b'\xc1\x83\x2a\x9e'
        asset.write_bytes(raw)
        doc = {'ObjectVersionUE5':'DATA_RESOURCES', 'NameMap':['None'],
               'Exports':[dict(SerialOffset=6, SerialSize=8, Data=None, CreateBeforeSerializationDependencies=[-2]),
                          dict(SerialOffset=14, SerialSize=8, Extras='invalid typed data',
                               CreateBeforeSerializationDependencies=[-2])],
               'DependsMap':[[-2], [-2]],
               'Imports':[dict(ObjectName='/Game/Marvel/A', OuterIndex=0), dict(ObjectName='A', OuterIndex=-1)]}
        output = None
        def tool(args):
            if args[0] == 'to_json':
                Path(args[3], header.stem+'.json').write_text(json.dumps(doc))
            else:
                loaded = json.loads(Path(args[1]).read_text())
                self.assertEqual(len(loaded['Imports']),4)
                self.assertEqual(loaded['Exports'][0]['CreateBeforeSerializationDependencies'], [-2])
                self.assertEqual(loaded['Exports'][1]['CreateBeforeSerializationDependencies'], [-2, -4])
                self.assertEqual(loaded['DependsMap'], [[-2], [-2, -4]])
                self.assertEqual(b''.join(base64.b64decode(e['Data']) for e in loaded['Exports']),raw[:-4])
                target = Path(args[2])
                target.write_bytes(b'new header')
                if output is not None:
                    target.with_suffix('.uexp').write_bytes(output)
            return CompletedProcess(args, 0)
        with patch.object(meshgraft, 'uat', side_effect=tool), patch.object(meshgraft, '_verify_donor'), \
                patch.object(mesh, 'find_name_table',return_value=(0,[])), \
                patch.object(mesh, 'find_extras',return_value={'materials':[]}), \
                patch.object(mesh, 'resolve_materials',return_value=[dict(slot_name='Hair',pkg_idx=-2,pkg_off=8)]):
            for output in (None, raw[:-1]+b'!'):
                with self.assertRaisesRegex(RuntimeError,'preserve'):
                    meshgraft.repoint(self.base,{'Hair':'Characters/B'},verbose=False)
                self.assertEqual(asset.read_bytes(),raw)
                self.assertEqual(header.read_bytes(),b'header')
            output = raw
            meshgraft.repoint(self.base,{'Hair':'Characters/B'},verbose=False)
            self.assertEqual(asset.read_bytes(),raw[:8]+struct.pack('<i',-4)+raw[12:])

    def test_readback_rejects_donor_linked_only_to_an_unrelated_export(self):
        from subprocess import CompletedProcess
        from atelier.handlers import mesh, meshgraft
        header = Path(self.base + '.uasset')
        header.write_bytes(b'header')
        header.with_suffix('.uexp').write_bytes(b'morph..!' + struct.pack('<i', -2) + b'mesh')
        doc = {'Exports':[dict(SerialOffset=6, SerialSize=8, CreateBeforeSerializationDependencies=[-2]),
                          dict(SerialOffset=14, SerialSize=8, CreateBeforeSerializationDependencies=[])],
               'Imports':[dict(ObjectName='/Game/Marvel/Characters/B', OuterIndex=0),
                          dict(ObjectName='B', OuterIndex=-1)]}
        def tool(args):
            Path(args[3], header.stem+'.json').write_text(json.dumps(doc))
            return CompletedProcess(args, 0)
        with patch.object(meshgraft, 'uat', side_effect=tool), \
                patch.object(mesh, 'skeletal_name_table', return_value=(0, [])), \
                patch.object(mesh, 'find_extras', return_value={'materials':[]}), \
                patch.object(mesh, 'resolve_materials',return_value=[dict(slot_name='Hair',pkg_idx=-2,pkg_off=8)]):
            with self.assertRaisesRegex(RuntimeError, 'dependenc'):
                meshgraft.verify_repoints(header, {'Hair':'Characters/B'})
            doc['Exports'][1]['CreateBeforeSerializationDependencies'].append(-2)
            meshgraft.verify_repoints(header, {'Hair':'Characters/B'})

    def test_bad_trailing_export_never_partially_rewrites_the_document(self):
        from atelier.unreal_exports import preserve_export_bytes
        header = Path(self.base + '.uasset')
        header.write_bytes(b'header')
        header.with_suffix('.uexp').write_bytes(b'abcdefgh\xc1\x83\x2a\x9e')
        doc = {'ObjectVersionUE5':'DATA_RESOURCES','Exports':[dict(SerialOffset=6,SerialSize=4),
                                                            dict(SerialOffset=10,SerialSize=5)]}
        original = json.dumps(doc)
        with self.assertRaises(RuntimeError):
            preserve_export_bytes(doc, header)
        self.assertEqual(json.dumps(doc),original)

    def test_find_a_fit_only_returns_the_first_valid_preview_and_respects_cancellation(self):
        rows = [dict(game_rel=str(i), label=str(i)) for i in range(3)]
        with patch.object(hair, 'choices', return_value=dict(candidates=rows)), patch.object(hair, '_load'), \
                patch.object(hair, 'prepare', side_effect=[ValueError('mixed'), {'fit_token':'checked'}]) as trial:
            self.assertEqual(hair.find_fit(TARGET), {'fit_token':'checked'})
            self.assertEqual(trial.call_count, 2)
            trial.side_effect = hair.jobs.Cancelled()
            with self.assertRaises(hair.jobs.Cancelled):
                hair.find_fit(TARGET)
            self.assertEqual(trial.call_count, 3)
            self.assertFalse(hair.saved(TARGET))

    def test_separates_loose_strands_without_taking_brows_or_touching_face_uvs(self):
        part, bones = islands()
        mask = hair_strands.strand_mask(part, bones)
        np.testing.assert_array_equal(mask, [True]*3+[False]*3)
        face = hair_strands.portion(part, ~mask)
        np.testing.assert_array_equal(face['triangles'], [[0, 1, 2]])
        np.testing.assert_array_equal(face['skin_source'], [48, 49, 50])
        np.testing.assert_array_equal(face['uv'], part['uv'][3:])
        pairs = np.array([[1, 0], [1, 1], [0, 2]], '<u4')
        self.assertEqual(face['seams'], struct.pack('<4I', 2, 1, 0, 3)+pairs.tobytes())
        self.assertEqual(len(part['positions']), 6)

    def test_facial_influence_outside_preview_limit_and_joined_islands_block_exchange(self):
        part, bones = islands()
        part['global_idx'] = np.repeat(part['global_idx'], 12, axis=1)
        part['weight'] = np.repeat(part['weight'], 12, axis=1)
        part['global_idx'][0, 11] = 2
        with self.assertRaisesRegex(ValueError, 'share geometry'):
            hair_strands.strand_mask(part, bones)
        part['weight'][0, 11] = 0
        self.assertEqual(hair_strands.strand_mask(part, bones).sum(), 3)
        part['triangles'][0, 1] = 3
        with self.assertRaisesRegex(ValueError, 'share geometry'):
            hair_strands.strand_mask(part, bones)

    def test_lobby_shared_hair_root_keeps_the_entire_facial_island(self):
        part, bones = islands()
        bones[1]['name'] = 'Hair_800_Root'
        bones[2]['name'] = 'FACIAL_L_EyelashesUpperA1'
        np.testing.assert_array_equal(hair_strands.strand_mask(part, bones), [True]*3+[False]*3)
        part['triangles'][0, 1] = 3
        with self.assertRaisesRegex(ValueError, 'share geometry'):
            hair_strands.strand_mask(part, bones)

    def test_head_only_ink_needs_a_full_island_near_hair_and_away_from_brows(self):
        part, bones = islands()
        main = {'positions':part['positions'][:3].copy()}
        reference = hair_strands.references(main, part, bones)
        part['global_idx'][:] = 1
        # Brow triangles can lose their original bone assignment at low detail.
        self.assertFalse(hair_strands.strand_mask(part, bones).any())
        np.testing.assert_array_equal(hair_strands.strand_mask(part, bones, reference), [True]*3+[False]*3)
        part['positions'][0] = part['positions'][-1]
        self.assertFalse(hair_strands.strand_mask(part, bones, reference).any())

    def test_neck_support_and_numbered_slots_do_not_match_facial_hair(self):
        for name in ('MI_1031313_Hair_02_1', 'MI_Hair02_3', 'MI_Hair_Line'):
            self.assertIsNotNone(hair._HAIR.search(name))
        self.assertFalse(hair._HAIR.search('MI_FacialHair_01'))
        self.assertFalse(hair._scalp_bones(['head', 'FacialHair_1011300_M01']))
        self.assertFalse(hair._scalp_bones(['head', 'Hair_301_B02', 'FACIAL_L_EyelashesUpper']))
        self.assertTrue(hair._scalp_bones(['head', 'HairA3_l', 'neck_02']))
        self.assertTrue(hair._scalp_bones(['head', 'L_HairD1_800_Jnt', 'R_HairH5_800_Jnt']))
        self.assertFalse(hair._scalp_bones(['head', 'L_HairDecoration_800_Jnt']))
        part, bones = islands()
        bones[1]['name'] = 'neck_02'
        np.testing.assert_array_equal(hair_strands.strand_mask(part, bones), [True]*3+[False]*3)

    def test_a_graft_record_is_an_existing_edit_even_without_a_blend(self):
        Path(self.base+'.graft.json').write_text('{"slots":{}}')
        with self.assertRaisesRegex(ValueError, 'own model edit'):
            hair._check_project(TARGET)

    def test_original_strands_are_removed_once_at_their_actual_levels(self):
        part, bones = islands()
        body = hair.Body(None, [[2], [1], [2]], {}, [], (2, 'MI_Lines'))
        body.masks = (hair_strands.strand_mask(part, bones), None, np.ones(6, dtype=bool))
        parts = [part]
        self.assertIsNone(hair._lines(body, 1, parts))
        taken = hair._lines(body, 0, parts)
        hair._remove_lines(body, 0, parts)
        np.testing.assert_array_equal(taken['positions'], part['positions'][:3])
        np.testing.assert_array_equal(parts[0]['positions'], part['positions'][3:])
        parts = [part]
        hair._remove_lines(body, 2, parts)
        self.assertFalse(parts[0]['triangles'].any())
        self.assertTrue(part['triangles'].any())

    def test_weight_transfer_keeps_target_source_indices_and_rejects_implausible_fits(self):
        part, bones = islands()
        surface = hair_strands.portion(part, hair_strands.strand_mask(part, bones))
        swapped, distance = hair._swap_part(surface, dict(surface, positions=surface['positions']+.02))
        self.assertLess(distance, .05)
        np.testing.assert_array_equal(swapped['skin_source'], [45, 46, 47])
        for changes in (dict(positions=surface['positions']+100), dict(uv=np.ones((3,1,2))),
                        dict(triangles=np.array([[1,2,4]])), dict(color=np.zeros((3,4)))):
            with self.assertRaises(ValueError):
                hair._swap_part(surface, dict(surface, **changes))
        with self.assertRaisesRegex(ValueError, 'loose strands'):
            hair._swap_part(surface, dict(surface, positions=surface['positions']+50), strands=True)

    def test_unverified_mesh_and_changed_blender_file_cannot_be_overwritten(self):
        for ext in ('.blend','.asset.json','.blend.graft.json'):
            path = Path(self.base+ext)
            path.write_bytes(b'other')
            with self.assertRaisesRegex(ValueError, 'model edit'):
                hair.prepare(TARGET, DONOR)
            self.assertEqual(path.read_bytes(), b'other')
            path.unlink()

    def test_ordinary_restore_never_claims_an_unrelated_preview(self):
        preview = Path(self.base+'.mesh.glb')
        preview.write_bytes(b'unrelated')
        meshreplace.revert(TARGET)
        self.assertEqual(preview.read_bytes(), b'unrelated')
        Path(self.base+'.mesh.json').write_text(json.dumps(dict(state='hair-swap', preview_sha256='old')))
        with self.assertRaisesRegex(ValueError, 'preview has changed'):
            meshreplace.revert(TARGET)
        self.assertEqual(preview.read_bytes(), b'unrelated')

    def test_hair_proof_is_private_and_expires_on_edit(self):
        with tempfile.TemporaryDirectory() as scratch:
            preview, recipe = Path(scratch,'p.glb'), Path(scratch,'r.json')
            preview.write_bytes(b'preview')
            recipe.write_text(json.dumps(dict(state='hair-swap', game_rel=TARGET, donor=DONOR, reviewed_hidden=[],
                                              preview_sha256=meshreplace.digest(preview),target_files=['old'])))
            changes = [dict(path=TARGET+ext, source=str(path), before=None)
                       for ext, path in (('.mesh.glb',preview),('.mesh.json',recipe))]
            token = meshfit_preview.remember(str(self.root), TARGET, str(preview), None, changes, {'hair_swap':True})
        self.addCleanup(meshfit_preview._remove, token)
        with self.assertRaises(ValueError):
            meshfit_preview.blender_copy(token)
        with tempfile.TemporaryDirectory() as other, config.project_context(other), self.assertRaises(ValueError):
            meshfit_preview.accept(token)
        with patch.object(hair.meshedit, '_resolve_base', return_value=self.base), self.assertRaisesRegex(ValueError, 'changed'):
            meshfit_preview.accept(token)
        with patch.object(hair,'check_proof'):
            Path(self.base+'.blend').write_bytes(b'new edit')
            with self.assertRaisesRegex(ValueError, 'model edit'):
                meshfit_preview.accept(token)
        meshfit_preview.discard(token)
        self.assertFalse(hair.saved(TARGET))
        self.assertFalse(Path(self.base+'.mesh.glb').exists())
        self.assertEqual(Path(self.base+'.blend').read_bytes(), b'new edit')


if __name__ == '__main__':
    unittest.main()
