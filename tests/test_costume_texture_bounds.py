# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Synthetic costume reads. No reader process, installed packages or user projects."""
from hashlib import sha256
import json
from pathlib import Path
import struct
from subprocess import TimeoutExpired
import tempfile
import unittest
from unittest.mock import patch

from atelier import config, import_server, jobs
from atelier.handlers import costume_components, costume_textures, meshstudio, texture
from material_pair_fixture import document


SKIN = '1001002'
ROOT = 'Characters/1001/1001002/'
MESH = ROOT + 'Meshes/SK_1001_1001002'
SECOND = ROOT + 'Meshes/SK_Second'
MATERIAL = ROOT + 'Materials/MI_Coat'
OTHER = ROOT + 'Materials/MI_Lining'
TEXTURE = ROOT + 'Textures/T_Cloth'
MOUNT = 'Marvel/Content/Marvel/'


class CostumeReads(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        project = self.root / 'project'
        project.mkdir()
        self.enterContext(config.project_context(project))
        self.index = {}
        self.install(MESH, SECOND, MATERIAL, OTHER, TEXTURE)
        self.components = [dict(kind='body', game_rel=MESH, shape='0', materials=[])]
        self.enterContext(patch('atelier.index.index_lookup', return_value=self.index))
        self.enterContext(patch('atelier.paths.skin_entries', return_value=[]))
        self.enterContext(patch.object(costume_components, 'installed_components', return_value=self.components))
        self.enterContext(patch.object(meshstudio, 'skin_meshes', return_value=[]))
        self.broad = self.enterContext(patch.object(texture, 'ensure_work_base', side_effect=RuntimeError('broad')))
        self.prefetch = self.enterContext(patch.object(texture, 'prefetch_exact', side_effect=RuntimeError('broad')))
        self.native = self.enterContext(patch.object(import_server, 'available', return_value=True))
        self.enterContext(patch.object(import_server, '_asset', side_effect=lambda path: MOUNT + path))
        self.enterContext(patch.object(import_server, '_source', return_value=('g', self.root, {})))
        self.request = self.enterContext(patch.object(import_server, '_request', side_effect=self.import_mesh))
        self.unpack = self.enterContext(patch.object(costume_components, '_unpack_stock',
                                                     side_effect=ValueError('unsupported')))
        self.revision = self.enterContext(patch('atelier.asset_evidence.reader_revision',
                                               return_value=(1, 'fixture', self.root.name)))
        self.parameters = self.enterContext(patch('atelier.handlers.material._import_parameters',
                                                 return_value={'textures': {'BaseColor': TEXTURE}}))
        self.exact = self.enterContext(patch('atelier.handlers.material.read_indexed_material_document',
                                            side_effect=ValueError('missing fixture')))
        self.enterContext(patch.object(costume_textures, 'impact',
                                       side_effect=lambda paths, **_: {p: {'ownership': 'unknown'} for p in paths}))

    def install(self, *paths, container='A.utoc'):
        for path in paths:
            self.index[path.lower() + '.uasset'] = (path + '.uasset', container, MOUNT)

    def import_mesh(self, action, values, source):
        self.assertEqual(action, 'mesh')
        asset = values['asset']
        glb = self.root / 'gltf' / (asset + '.glb')
        glb.parent.mkdir(parents=True, exist_ok=True)
        glb.write_bytes(struct.pack('<4sIII4s', b'glTF', 2, 24, 4, b'JSON') + b'{}  ')
        metadata = self.root / 'meshes' / (asset + '.json')
        metadata.parent.mkdir(parents=True, exist_ok=True)
        slots = [dict(index=0, slot='Empty', mi=None, via='empty'),
                 dict(index=1, slot='Outer_1', mi=MATERIAL, via='imports')]
        metadata.write_text(json.dumps(dict(version=1, asset=asset, slots=slots,
                                             gltf_materials=[dict(name='MI_Coat', slot_index=1)])), encoding='utf-8')
        return dict(path=str(glb))

    def unsupported_second_mesh(self):
        self.components.append(dict(kind='body', game_rel=SECOND, shape='0', materials=[]))

        def read(action, values, source):
            if values['asset'] == MOUNT + SECOND:
                raise import_server.AssetError('synthetic reader detail')
            return self.import_mesh(action, values, source)

        self.request.side_effect = read

    def test_cold_project_then_original_use_one_native_import_and_the_cooked_slot(self):
        project = costume_textures.find(SKIN, 'gameplay', project_slots=True)
        original = costume_textures.find(SKIN, 'gameplay')
        self.assertFalse(self.broad.call_count, 'Coverage opened the unrestricted work extractor')
        self.assertFalse(project['partial'], project)
        self.assertFalse(original['partial'], original)
        self.assertEqual(project['slots'], [dict(kind='body', mesh=MESH, shape=None, slot='Outer_1',
                                                 slotIndex=1, material=MATERIAL, textures={'BaseColor': TEXTURE})])
        self.assertEqual([row['path'] for row in original['textures']], [TEXTURE])
        self.assertEqual(self.request.call_count, 1)
        self.assertEqual(self.request.call_args.args[1], {'asset': MOUNT + MESH})
        self.unpack.assert_not_called()
        self.exact.assert_not_called()

    def test_saved_links_take_priority_over_bounded_original_without_crossing_project_contexts(self):
        original = ROOT + 'Textures/T_Original'
        self.install(original)
        saved = Path(config.project_base(MATERIAL) + '.json')
        saved.parent.mkdir(parents=True)
        saved.write_text(json.dumps(document(MATERIAL, texture=TEXTURE)), encoding='utf-8')
        self.parameters.return_value = None
        self.exact.side_effect = None
        self.exact.return_value = document(MATERIAL, texture=original)
        for _ in range(2):
            project = costume_textures.find(SKIN, 'gameplay', project_slots=True)
            self.assertEqual(project['slots'][0]['textures'], {'BaseColor': TEXTURE})
            stock = costume_textures.find(SKIN, 'gameplay')
            self.assertEqual([row['path'] for row in stock['textures']], [original])
        self.exact.assert_called_once_with(MATERIAL, 'A.utoc', MOUNT)
        self.broad.assert_not_called()

    def test_unsupported_mesh_does_not_hide_a_readable_mesh_or_claim_complete(self):
        self.unsupported_second_mesh()
        for project in (False, True):
            result = costume_textures.find(SKIN, 'gameplay', project_slots=project)
            self.assertTrue(result['partial'], result)
            self.assertEqual(len(result['slots' if project else 'textures']), 1)
            [issue] = result['issues']
            self.assertEqual(issue['path'], SECOND)
            self.assertTrue(issue['code'] and issue['reason'] and issue['recovery'])
            self.assertNotIn('synthetic reader detail', json.dumps(issue))
        self.broad.assert_not_called()
        self.request.side_effect = self.import_mesh
        self.assertFalse(costume_textures.find(SKIN, 'gameplay')['partial'])

    def test_missing_native_reads_the_exact_winners_in_groups_and_reuses_success_only(self):
        self.native.return_value = False
        self.components.append(dict(kind='body', game_rel=SECOND, shape='0', materials=[]))
        self.unpack.side_effect = None
        slots = [dict(index=0, slot='Armour', mi=OTHER, via='imports', problems=[])]
        with (patch.object(costume_components.gallery_scene, '_decode_package', return_value={}),
              patch.object(meshstudio, 'stock_slot_layout', return_value=slots)):
            for _ in range(2):
                result = costume_textures.find(SKIN, 'gameplay', project_slots=True)
                self.assertFalse(result['partial'], result)
                self.assertEqual([(r['mesh'], r['material']) for r in result['slots']], [(MESH, OTHER), (SECOND, OTHER)])
            self.assertEqual([(c.args[0], c.args[1]) for c in self.unpack.call_args_list],
                             [('A.utoc', [MESH, SECOND])])
            self.install(SECOND, container='Patch.utoc')
            self.unpack.side_effect = ValueError('reader failed')
            failed = costume_textures.find(SKIN, 'gameplay', project_slots=True)
            self.assertTrue(failed['partial'])
            self.assertEqual([r['mesh'] for r in failed['slots']], [MESH])
            self.assertEqual(self.unpack.call_args.args[:2], ('Patch.utoc', [SECOND]))
            self.unpack.side_effect = None
            self.assertFalse(costume_textures.find(SKIN, 'gameplay')['partial'])
        self.request.assert_not_called()
        self.prefetch.assert_not_called()
        self.broad.assert_not_called()

    def test_cancellation_does_not_fall_through_to_a_second_reader(self):
        self.request.side_effect = jobs.Cancelled
        with self.assertRaises(jobs.Cancelled):
            costume_textures.find(SKIN, 'gameplay')
        self.unpack.assert_not_called()
        self.broad.assert_not_called()

    def test_successful_exact_read_after_a_failed_import_is_reused_until_native_slots_exist(self):
        self.request.side_effect = import_server.AssetError('unsupported')
        self.unpack.side_effect = None
        slots = [dict(index=0, slot='Lining', mi=OTHER, via='imports', problems=[])]
        with (patch.object(costume_components.gallery_scene, '_decode_package', return_value={}),
              patch.object(meshstudio, 'stock_slot_layout', return_value=slots)):
            for _ in range(2):
                [slot] = costume_textures.find(SKIN, 'gameplay', project_slots=True)['slots']
                self.assertEqual(slot['material'], OTHER)
            self.import_mesh('mesh', {'asset': MOUNT + MESH}, None)
            [slot] = costume_textures.find(SKIN, 'gameplay', project_slots=True)['slots']
            self.assertEqual(slot['material'], MATERIAL)
        self.assertEqual((self.request.call_count, self.unpack.call_count), (1, 1))

    def test_reset_during_cooked_read_abstains_and_retries_on_the_current_source(self):
        self.native.return_value = False
        self.unpack.side_effect = None
        first = self.revision.return_value
        second = (2, *first[1:])
        self.revision.side_effect = [first, second]
        slots = [dict(index=0, slot='Coat', mi=MATERIAL, via='imports', problems=[])]
        with (patch.object(costume_components.gallery_scene, '_decode_package', return_value={}),
              patch.object(meshstudio, 'stock_slot_layout', return_value=slots)):
            stale = costume_textures.find(SKIN, 'gameplay', project_slots=True)
            self.assertTrue(stale['partial'])
            self.assertFalse(stale['slots'])
            self.revision.side_effect = None
            self.revision.return_value = second
            self.assertFalse(costume_textures.find(SKIN, 'gameplay')['partial'])
            self.assertEqual(self.unpack.call_count, 2)
            self.revision.return_value = (2, 'fixture', self.root.name + '-changed')
            self.assertFalse(costume_textures.find(SKIN, 'gameplay')['partial'])
            self.assertEqual(self.unpack.call_count, 3)

    def test_damaged_native_record_cannot_hide_siblings(self):
        self.components.append(dict(kind='body', game_rel=SECOND, shape='0', materials=[]))
        # Keep a valid GLB so the native import cache cannot regenerate its sidecar.
        self.import_mesh('mesh', {'asset': MOUNT + SECOND}, None)
        old = self.root / 'meshes' / (MOUNT + SECOND + '.json')
        old.write_text('[]', encoding='utf-8')
        result = costume_textures.find(SKIN, 'gameplay', project_slots=True)
        self.assertTrue(result['partial'])
        self.assertEqual([s['mesh'] for s in result['slots']], [MESH])
        self.assertEqual({i['path'] for i in result['issues']}, {SECOND})
        self.broad.assert_not_called()

    def test_lobby_shapes_keep_different_component_overrides_out_of_project_coverage(self):
        self.components.append(dict(kind='body', game_rel=MESH, shape='1', materials=[None, OTHER]))
        project = costume_textures.find(SKIN, 'lobby', project_slots=True)
        self.assertEqual([(s['shape'], s['material']) for s in project['slots']], [('0', MATERIAL)])
        self.assertTrue(project['partial'])
        self.assertEqual(project['issues'][0]['path'], MESH)
        original = costume_textures.find(SKIN, 'lobby')
        self.assertFalse(original['partial'], original)
        self.assertEqual(original['textures'][0]['materials'], ['MI_Coat', 'MI_Lining'])
        self.assertEqual(self.request.call_count, 1)

    def test_saved_hair_applies_only_to_project_and_a_changed_preview_abstains(self):
        donor = 'Characters/1001/1001003/Meshes/SK_1001_1001003'
        hair = 'Characters/1001/1001003/Materials/MI_1001003_Hair_01'
        self.install(hair, donor)
        base = config.project_base(MESH)
        preview = Path(base + '.mesh.glb')
        preview.parent.mkdir(parents=True)
        header = b'{"asset":{"extras":{"atelierPreviewVersion":2}}}'
        preview.write_bytes(struct.pack('<4sIII4s', b'glTF', 2, 20 + len(header), len(header), b'JSON') + header)
        record = dict(state='hair-swap', game_rel=MESH, donor=donor, bindings={'Outer_1': hair},
                      preview_sha256=sha256(preview.read_bytes()).hexdigest())
        Path(base + '.mesh.json').write_text(json.dumps(record), encoding='utf-8')
        project = costume_textures.find(SKIN, 'gameplay', project_slots=True)
        self.assertEqual([s['material'] for s in project['slots']], [hair])
        original = costume_textures.find(SKIN, 'gameplay')
        self.assertEqual(original['textures'][0]['materials'], ['MI_Coat'])
        preview.write_bytes(b'stale')
        changed = costume_textures.find(SKIN, 'gameplay', project_slots=True)
        self.assertTrue(changed['partial'])
        self.assertFalse(changed['slots'])
        self.assertEqual(changed['issues'][0]['path'], MESH)

    def test_project_marks_only_the_added_hair_layer_outside_installed_slot_coverage(self):
        from atelier.handlers import form_coverage

        donor = 'Characters/1001/1001003/Meshes/SK_1001_1001003'
        hair = 'Characters/1001/1001003/Materials/MI_1001003_Hair_02'
        self.install(hair, donor)
        added = 'MI_1001002_Hair_02_0'
        base = config.project_base(MESH)
        preview = Path(base + '.mesh.glb')
        preview.parent.mkdir(parents=True)
        header = json.dumps(dict(asset={'extras': {'atelierPreviewVersion': 2}},
                                 materials=[dict(name=n) for n in ('Empty', 'Outer_1', added)],
                                 meshes=[dict(primitives=[dict(material=1), dict(material=2)])])).encode()
        header += b' ' * (-len(header) % 4)
        preview.write_bytes(struct.pack('<4sIII4s', b'glTF', 2, 20 + len(header), len(header), b'JSON') + header)
        record = dict(state='hair-swap', game_rel=MESH, donor=donor, bindings={added: hair}, strand_slot=added,
                      preview_sha256=sha256(preview.read_bytes()).hexdigest())
        Path(base + '.mesh.json').write_text(json.dumps(record), encoding='utf-8')
        project = costume_textures.find(SKIN, 'gameplay', project_slots=True)
        self.assertTrue(project['partial'])
        self.assertEqual([(s['slotIndex'], s['material']) for s in project['slots']], [(1, MATERIAL)])
        self.assertEqual(len(project['issues']), 1)
        issue = project['issues'][0]
        self.assertEqual((issue['code'], issue['path']), ('project_hair', MESH))
        self.assertIn('strands', issue['reason'])
        self.assertIn('Model Studio', issue['recovery'])
        # A surface seen only in the opposite view cannot be declared missing here.
        other = dict(project['slots'][0], mesh=MESH + '_Lobby', slot=added, material=hair, slotIndex=3)
        comparison = form_coverage.compare(project, dict(slots=[other], partial=False), {hair})
        self.assertEqual([row['status'] for row in comparison['rows']], ['unknown'])
        original = costume_textures.find(SKIN, 'gameplay')
        self.assertFalse(original['partial'], original)
        self.assertEqual(original['textures'][0]['materials'], ['MI_Coat'])
        self.assertEqual(self.request.call_count, 1)
        self.broad.assert_not_called()

    def test_incomplete_parent_keeps_local_inputs_but_does_not_claim_completeness(self):
        child = dict(textures={'BaseColor': TEXTURE}, surface={'parent': 'MI_Lining', 'parent_path': OTHER})
        self.parameters.side_effect = [child, ValueError('unsupported')]
        result = costume_textures.find(SKIN, 'gameplay', project_slots=True)
        self.assertEqual(result['slots'][0]['textures'], {'BaseColor': TEXTURE})
        self.assertTrue(result['partial'])
        self.assertEqual(result['issues'][0]['path'], OTHER)
        self.broad.assert_not_called()

    def test_wrong_case_or_mount_cannot_promote_a_missing_mesh_or_material(self):
        self.components.append(dict(kind='body', game_rel=SECOND.upper(), shape='0', materials=[]))
        self.index[MATERIAL.lower() + '.uasset'] = (MATERIAL + '.uasset', 'B.utoc', 'Other/')
        result = costume_textures.find(SKIN, 'gameplay', project_slots=True)
        self.assertTrue(result['partial'])
        self.assertFalse(result['slots'])
        self.assertEqual({i['path'] for i in result['issues']}, {MESH, SECOND.upper()})
        self.assertEqual(self.request.call_count, 1)
        self.parameters.assert_not_called()

    def test_unreadable_fallback_group_cannot_erase_a_successful_cold_native_mesh(self):
        self.unsupported_second_mesh()
        self.unpack.side_effect = None
        with patch.object(costume_components.gallery_scene, '_decode_package',
                          side_effect=TimeoutExpired('reader', 1)):
            result = costume_textures.find(SKIN, 'gameplay', project_slots=True)
        self.assertEqual([s['mesh'] for s in result['slots']], [MESH])
        self.assertEqual({i['path'] for i in result['issues']}, {SECOND})

    def test_an_unsupported_component_is_reported_alongside_the_readable_body(self):
        self.components.append(dict(kind='attachment', game_rel=SECOND, shape='0', materials=[]))
        result = costume_textures.find(SKIN, 'gameplay', project_slots=True)
        self.assertTrue(result['partial'])
        self.assertEqual([s['mesh'] for s in result['slots']], [MESH])
        self.assertEqual([i['path'] for i in result['issues']], [SECOND])
        self.assertFalse(costume_textures.find(SKIN, 'gameplay', project_slots=True, body_only=True)['partial'])

    def test_texture_case_alias_is_not_returned_as_an_exact_package(self):
        self.parameters.return_value = dict(textures={'BaseColor': TEXTURE.upper()})
        project = costume_textures.find(SKIN, 'gameplay', project_slots=True)
        self.assertTrue(project['partial'])
        self.assertFalse(project['slots'][0]['textures'])
        stock = costume_textures.find(SKIN, 'gameplay')
        self.assertTrue(stock['partial'])
        self.assertFalse(stock['textures'])

    def test_both_limits_are_applied_before_reading_the_extra_mesh_or_material(self):
        meshes = [ROOT + 'Meshes/SK_%03d' % i for i in range(33)]
        materials = [ROOT + 'Materials/MI_%03d' % i for i in range(129)]
        self.install(*meshes, *materials)
        self.components[:] = [dict(kind='body', game_rel=p, shape='0', materials=[]) for p in meshes]

        def slots(path):
            paths = materials if path == meshes[0] else materials[:1]
            return [dict(index=i, slot='Slot_%d' % i, mi=p, via='imports') for i, p in enumerate(paths)]

        with patch.object(import_server, 'mesh_slots', side_effect=slots) as read:
            result = costume_textures.find(SKIN, 'gameplay', project_slots=True)
        self.assertEqual([c.args[0] for c in read.call_args_list], meshes[:32])
        self.assertCountEqual([c.args[0] for c in self.parameters.call_args_list], materials[:128])
        self.assertTrue(result['partial'])
        self.assertEqual({i['code'] for i in result['issues']}, {'mesh_limit', 'material_limit'})


if __name__ == '__main__':
    unittest.main()
