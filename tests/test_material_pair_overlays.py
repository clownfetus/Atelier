# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Synthetic project consumers and races at the paired editor's write boundary."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from material_pair_fixture import StockPair, document
from test_asset_contract import _BODY, _DST, _SRC, _WRONG
from atelier import config, project_meta, storage
from atelier.handlers import material, material_pairing


_FOREIGN = 'Characters/1002/1002001/Meshes/SK_Uniform'


class PairOverlays(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(config.project_context(self.root))
        self.stock = self.enterContext(StockPair())
        self.colours = {'BaseTint': [.25, .5, 1, 0]}
        self.source = self.root / (_SRC + '.json')
        self.target = self.root / (_DST + '.json')

    def write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding='utf-8')
        return path.read_bytes()

    def reviewed(self):
        result = material_pairing.review(_SRC, self.colours, {})
        self.assertEqual(result['action'], 'allow', result)
        return result['review_id']

    def save(self, ticket):
        return material.save_material(_SRC, self.colours, {}, sync_lobby=True, review_id=ticket)

    def intervene(self, ticket, change, *, after=True):
        """Run an independent edit after staging or after placing Gameplay."""
        write = storage.atomic_json

        def competing_write(path, *args, **kwargs):
            if Path(path) == self.source:
                if after:
                    write(path, *args, **kwargs)
                    change()
                    return
                publish = kwargs['_publish']

                def before_first_swap(staged):
                    change()
                    publish(staged)

                kwargs['_publish'] = before_first_swap
            write(path, *args, **kwargs)

        with patch.object(storage, 'atomic_json', competing_write):
            return self.save(ticket)

    def test_duplicate_material_cannot_be_approved_or_written_even_with_identical_bytes(self):
        from atelier.web import material_edits
        flat = self.root / self.source.name
        before = self.write(self.source, document(_SRC))
        flat.write_bytes(before)
        for action in (lambda: material_edits.revision(_SRC), lambda: material.mat_json(_SRC),
                       lambda: material.save_material(_SRC, self.colours, {})):
            with self.subTest(action=action), self.assertRaisesRegex(ValueError, 'two project files'):
                action()
            self.assertEqual(self.source.read_bytes(), before)
            self.assertEqual(flat.read_bytes(), before)
        self.assertEqual(material_pairing.check(_SRC)['code'], 'ambiguous_edit')

    def test_distinct_flat_owner_does_not_block_the_exact_material(self):
        flat = self.root / self.source.name
        foreign = self.write(flat, document(_WRONG))
        self.write(self.source, document(_SRC))
        with patch('atelier.asset_cache.by_name', return_value=_WRONG):
            self.save(self.reviewed())
        self.assertEqual(flat.read_bytes(), foreign)
        self.assertEqual(json.loads(self.source.read_bytes()), document(_SRC, (.25, .5, 1, 0)))
        self.assertTrue(self.target.is_file())

    def test_competing_flat_copy_after_an_existing_single_save_rolls_back(self):
        before = self.write(self.source, document(_SRC))
        flat = self.root / self.source.name
        intervening = json.dumps(document(_SRC, scalar=2)).encode()
        write = storage.atomic_json

        def second_edit(path, *args, **kwargs):
            write(path, *args, **kwargs)
            if Path(path) == self.source:
                flat.write_bytes(intervening)

        with patch.object(storage, 'atomic_json', second_edit), self.assertRaisesRegex(RuntimeError, 'changed'):
            material.save_material(_SRC, self.colours, {})
        self.assertEqual(flat.read_bytes(), intervening)
        self.assertEqual(self.source.read_bytes(), before)

    def test_recheck_staged_pair_before_publishing_either_file(self):
        ticket = self.reviewed()
        mesh = self.root / (_BODY + '.graft.json')
        swaps = []
        place = storage._place

        def observe(staged, target):
            swaps.append(target)
            place(staged, target)

        with patch.object(storage, '_place', observe), self.assertRaises(ValueError):
            self.intervene(ticket, lambda: self.write(mesh, {'slots': {}}), after=False)
        self.assertEqual(swaps, [])
        self.assertTrue(mesh.exists())
        self.assertFalse(self.source.exists() or self.target.exists())

    def test_late_flat_document_survives_and_prior_gameplay_is_restored(self):
        before = self.write(self.source, document(_SRC, scalar=3.125))
        flat = self.root / self.target.name
        independent = document(_DST, scalar=7.5)
        with self.assertRaises(ValueError):
            self.intervene(self.reviewed(), lambda: self.write(flat, independent))
        self.assertEqual(json.loads(flat.read_bytes()), independent)
        self.assertEqual(self.source.read_bytes(), before)
        self.assertFalse(self.target.exists())

    def test_unwritten_matching_lobby_is_still_a_dependency_until_commit(self):
        self.write(self.target, document(_DST, (.25, .5, 1, .25)))
        edit = document(_DST, (.25, .5, .75, .25))
        ticket = self.reviewed()
        with self.assertRaises(ValueError):
            self.intervene(ticket, lambda: self.write(self.target, edit))
        self.assertEqual(json.loads(self.target.read_bytes()), edit)
        self.assertFalse(self.source.exists())
        with self.assertRaises(ValueError):
            self.save(ticket)

    def test_changed_stock_receipt_after_gameplay_aborts_the_pair(self):
        def reset_stock():
            self.stock.generation.return_value = '0' * 64

        with self.assertRaises(ValueError):
            self.intervene(self.reviewed(), reset_stock)
        self.assertFalse(self.source.exists() or self.target.exists())

    def test_late_mesh_settings_survive_rollback(self):
        hidden = [{'slot_index': 3, 'slot_name': 'Outer_fabric'}]

        def hide_slot():
            self.write(self.root / '.atelier/project.json',
                       {'asset_opts': {_BODY: {'hidden_sections': hidden}}})

        with self.assertRaises(ValueError):
            self.intervene(self.reviewed(), hide_slot)
        self.assertEqual(project_meta.get_asset_opts(self.root, _BODY)['hidden_sections'], hidden)
        self.assertFalse(self.source.exists() or self.target.exists())

    def assert_blocked(self):
        result = material_pairing.review(_SRC, self.colours, {})
        self.assertEqual(result['action'], 'block', result['reason'])
        self.assertFalse(result['preselect'] or result['review_id'] or result['inspectable'])
        self.assertTrue(result['reason'] and result['recovery'])
        self.assertEqual(material_pairing.check(_SRC)['action'], 'block')

    def test_foreign_mesh_and_graft_links_block_both_forms(self):
        for suffix, record in (
                ('.mesh.json', {'material_donors': {'Cuff': _SRC}}),
                ('.mesh.json', {'state': 'hair-swap', 'bindings': {'Coat': _DST}}),
                ('.mesh.json', {'bundle': {'material': _SRC}}),
                ('.graft.json', {'slots': {'Slot': {'repoint': '/Game/Marvel/' + _DST + '.uasset'}}}),
                ('.blend.graft.json', {'slots': {'Slot': {'repoint': _SRC.replace('/', '\\').upper()}}})):
            with self.subTest(suffix=suffix, record=record):
                path = self.root / (_FOREIGN + suffix)
                self.write(path, record)
                self.assert_blocked()
                self.write(path, {})

    def test_foreign_material_links_are_also_project_consumers(self):
        child = document(_WRONG, master=_DST)
        child['Imports'][2]['ClassName'] = 'MaterialInstanceConstant'
        imported = dict(document(_WRONG), _atelier_mod_layout=True)
        imported['Imports'].append({'ClassName': 'Package', 'ObjectName': '/Game/Marvel/' + _SRC})
        for record in (child, imported, {material._PARENT_KEY: _SRC},
                       {material._SOURCE_KEY: '/Game/Marvel/' + _DST + '.MI_Cloth'}):
            with self.subTest(record=record.keys()):
                self.write(self.root / (_WRONG + '.json'), record)
                self.assert_blocked()

    def test_late_repoint_with_restored_timestamp_revokes_the_pair(self):
        marker = self.root / (_FOREIGN + '.mesh.json')
        old = {'material_donors': {'Cuff': _DST.replace('1001', '2001')}}
        new = {'material_donors': {'Cuff': _DST}}
        self.write(marker, old)
        stamp = marker.stat()

        def repoint():
            self.write(marker, new)
            os.utime(marker, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))

        with self.assertRaises(ValueError):
            self.intervene(self.reviewed(), repoint)
        self.assertEqual(marker.stat().st_size, stamp.st_size)
        self.assertEqual(json.loads(marker.read_bytes()), new)
        self.assertFalse(self.source.exists() or self.target.exists())

    def test_new_graft_directory_after_gameplay_revokes_both_writes(self):
        marker = self.root / (_FOREIGN + '.graft.json')
        link = {'slots': {'New': {'repoint': _SRC}}}
        with self.assertRaises(ValueError):
            self.intervene(self.reviewed(), lambda: self.write(marker, link))
        self.assertEqual(json.loads(marker.read_bytes()), link)
        self.assertFalse(self.source.exists() or self.target.exists())

    def test_independent_edits_and_same_basename_do_not_block_a_pair(self):
        marker = self.root / (_FOREIGN + '.mesh.json')
        self.write(marker, {'bindings': {'Other': _WRONG}})
        self.write(self.root / (_WRONG + '.json'), document(_WRONG))
        self.write(self.root / '.atelier-trash/SK_Old.mesh.json', {'bindings': {'Cuff': _DST}})
        self.write(self.root / '.atelier/backups/MI_Stale.json', {material._PARENT_KEY: _SRC})
        other = {'bindings': {'New': _DST.replace('1001', '2001')}}

        def unrelated():
            self.write(marker, other)
            self.write(self.root / (_WRONG + '.json'), document(_WRONG, scalar=4.75))

        result = self.intervene(self.reviewed(), unrelated)
        self.assertEqual(result['lobby_saved'], _DST)
        self.assertEqual(json.loads(marker.read_bytes()), other)
        self.assertTrue(self.source.exists() and self.target.exists())

    def test_unreadable_project_links_cannot_establish_exclusivity(self):
        self.write(self.root / (_FOREIGN + '.mesh.json'), {'bindings': ['unresolved']})
        self.assert_blocked()

    def test_added_mesh_imports_must_be_known_and_unchanged(self):
        from atelier import added_assets

        identity = 'a' * 32
        base = self.root / '.atelier/added-assets' / identity / 'SK_Uniform'
        base.parent.mkdir(parents=True)
        base.with_suffix('.uasset').write_bytes(b'imports')
        payload = base.with_suffix('.uexp')
        payload.write_bytes(b'original')
        self.write(self.root / (_FOREIGN + '.asset.json'), dict(id=identity, file_type='mesh', version=1))
        self.write(self.root / (_FOREIGN + '.mesh.json'), dict(game_rel=_FOREIGN, state='original'))

        def package(path):
            return {'Exports': [{'ObjectName': 'SK_Uniform', 'ClassIndex': -1}],
                    'Imports': [{'ClassName': 'Class', 'ObjectName': 'SkeletalMesh'},
                                {'ClassName': 'Package', 'ObjectName': '/Game/Marvel/' + path},
                                {'ClassName': 'MaterialInstanceConstant', 'ObjectName': path.rsplit('/', 1)[1],
                                 'OuterIndex': -2}]}

        with patch.object(added_assets, '_read_package', return_value=package(_DST)) as read:
            self.assert_blocked()
            read.return_value = package(_WRONG)
            read.return_value['Imports'][-1]['OuterIndex'] = -99
            self.assert_blocked()
            read.return_value = package(_WRONG)
            opened = material_pairing.review(_SRC, {}, {})
            self.assertEqual(opened['action'], 'allow', opened)
            read.side_effect = AssertionError('A draft change or save repeated the package conversion.')
            draft = material_pairing.review(_SRC, self.colours, {}, previous=opened['review_id'])
            self.assertEqual(draft['action'], 'allow', draft)
            with self.assertRaises(ValueError):
                self.intervene(draft['review_id'], lambda: payload.write_bytes(b'modified'))
        self.assertEqual(payload.read_bytes(), b'modified')
        self.assertFalse(self.source.exists() or self.target.exists())

    def test_added_material_parent_can_differ_from_the_editor_copy(self):
        from atelier import added_assets

        identity = 'e' * 32
        base = self.root / '.atelier/added-assets' / identity / 'MI_Outer'
        base.parent.mkdir(parents=True)
        base.with_suffix('.uasset').write_bytes(b'imports')
        base.with_suffix('.uexp').write_bytes(b'payload')
        self.write(self.root / (_WRONG + '.asset.json'), dict(id=identity, file_type='material', version=1))
        self.write(self.root / (_WRONG + '.json'), document(_WRONG))
        source = document(_WRONG, master=_SRC)
        source['Imports'][2]['ClassName'] = 'MaterialInstanceConstant'
        with patch.object(added_assets, '_read_package', return_value=source):
            self.assert_blocked()


if __name__ == '__main__':
    unittest.main()
