"""Independent safety checks for the pilot with synthetic package stores."""
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

import test_private_texture as fixture
import test_costume_components as components
with patch.dict(os.environ):
    import test_texture_review_safety as direct
from atelier.handlers import texture_recolour
from atelier import added_assets, asset_evidence, config, private_texture, storage


class PrivatePublication(unittest.TestCase):
    def setUp(self):
        self.case = fixture.Private()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.project = self.case.project

    def assert_no_private_asset(self, review):
        self.assertFalse(self.case.owner.exists())
        self.assertEqual(added_assets.added_items(), [])
        self.assertFalse((self.project / (review['target'] + '.png')).exists())

    def test_recreated_project_cannot_inherit_private_approval(self):
        review = self.case.plan()
        old_identity = self.project.stat().st_ino
        self.project.rename(self.project.with_name('previous'))
        self.project.mkdir()
        self.assertNotEqual(self.project.stat().st_ino, old_identity)
        with self.assertRaises((ValueError, RuntimeError)):
            private_texture.create(review)
        self.assert_no_private_asset(review)

    def test_mirrored_material_with_wrong_package_cannot_claim_a_private_slot(self):
        other = fixture.MI.replace('/Materials/', '/Materials/Lobby/')
        raw = json.dumps(dict(fixture.material_doc(), FolderName='/Game/Marvel/' + other)).encode()
        self.case.owner.parent.mkdir(parents=True)
        self.case.owner.write_bytes(raw)
        with self.assertRaises((ValueError, RuntimeError)):
            self.case.plan()
        self.assertEqual(self.case.owner.read_bytes(), raw)
        self.assertEqual(added_assets.added_items(), [])

    def change_after_first_move(self, path, payload):
        review = self.case.plan()
        replace = storage._replace_reviewed

        def change(folder, index, *args, **kwargs):
            result = replace(folder, index, *args, **kwargs)
            if index == 0:
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_bytes(payload)
            return result

        with patch.object(storage, '_replace_reviewed', side_effect=change):
            with self.assertRaises((ValueError, RuntimeError)):
                private_texture.create(review)
        self.assertEqual(path.read_bytes(), payload)
        self.assert_no_private_asset(review)

    def test_new_use_of_owner_during_publication_preserves_graft_and_aborts_copy(self):
        graft = {'slots': {'Coat': {'repoint': fixture.MI}}}
        self.change_after_first_move(self.project / 'SK_Extra.graft.json', json.dumps(graft).encode())

    def test_new_saved_png_during_publication_invalidates_game_original_choice(self):
        self.change_after_first_move(self.case.source, fixture.image_bytes())


class DirectRecolour(unittest.TestCase):
    def setUp(self):
        self.case = direct.DirectTextureSafety()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.project = Path(self.case.case.root)
        self.case.preview()

    def replace_project(self):
        old_identity = self.project.stat().st_ino
        self.project.rename(self.project.with_name('previous'))
        self.project.mkdir()
        self.assertNotEqual(self.project.stat().st_ino, old_identity)

    def assert_rejected(self, response):
        self.assertFalse(response.get('ok'), 'A previous project authorised recolouring this one')
        self.assertFalse(self.case.target.exists())
        self.assertIsNone(self.case.saved_recipe())

    def test_recreated_project_cannot_inherit_a_displayed_texture_preview(self):
        self.replace_project()
        self.assert_rejected(self.case.save(review=self.case.review))

    def test_recreated_project_during_bake_cannot_receive_png_and_recipe(self):
        bake = texture_recolour.bake

        def change(*args, **kwargs):
            result = bake(*args, **kwargs)
            self.replace_project()
            return result

        with patch.object(texture_recolour, 'bake', change):
            response = self.case.save(review=self.case.review)
        self.assertTrue(self.project.with_name('previous').is_dir())
        self.assert_rejected(response)


class PrivateActor(unittest.TestCase):
    """A second costume can reach the same material through a soft actor reference."""
    actor = 'Characters/1234/1234001/Child'

    def setUp(self):
        self.reader = reader = components.StockEvidence()
        self.addCleanup(reader.doCleanups)
        reader.setUp()
        self.case = case = fixture.Private()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.specs = [reader.gameplay_spec('ps1234001', self.actor)]
        reader.docs[reader.gameplay]['Exports'][0]['Table']['Data'] = [
            {'Value': [components.field('SkinSpecs', self.specs)]}]
        reader.docs[self.actor] = components.actor_document(self.actor, mesh=fixture.MESH)
        reader.add_mesh(fixture.MESH, fixture.MI)
        trim = fixture.MI.replace('Coat', 'Trim')
        reader.docs[fixture.MESH]['Imports'] += [
            {'ObjectName': 'MI_Trim', 'ClassName': 'MaterialInstanceConstant', 'OuterIndex': -5},
            {'ObjectName': '/Game/Marvel/' + trim, 'ClassName': 'Package'}]
        reader.slots[fixture.MESH][1]['pkg_idx'] = -4
        rows = [(1, fixture.MESH, (2, 8)), *case.stock[1:],
                (5, reader.gameplay, ()), (6, self.actor, ()), (8, trim, ())]
        fixture._utoc(case.toc, rows)
        reader.lookup.clear()
        reader.lookup.update({path.lower() + '.uasset': (path + '.uasset', case.toc.name, 'Marvel/Content/Marvel/')
                              for _, path, _ in rows})
        case.slot.update(slot_name='MI_Fabric', slot_index=0)
        self.payload = dict(fixture.PAYLOAD, slot='MI_Fabric', slotIndex=0)
        before = self.snapshot()
        self.assertEqual(before.outcome, 'complete')
        self.assertEqual(before.issues, ())
        self.assertTrue(any(row.mesh == fixture.MESH and row.material == fixture.MI and
                            row.slot_index == 0 and row.confidence == 'verified' for row in before.bindings))

    def snapshot(self):
        return asset_evidence.snapshot('1234001', ('gameplay',), generation=asset_evidence.generation())

    def share_actor(self):
        self.specs.append(self.reader.gameplay_spec('ps1234002', self.actor))
        # Change only the synthetic table bytes. The direct importer graph stays the same.
        ucas = self.case.toc.with_suffix('.ucas')
        data = ucas.read_bytes()
        self.assertIn(b'base:5', data)
        ucas.write_bytes(data.replace(b'base:5', b'edit:5'))
        config.invalidate_index()
        snapshot = self.snapshot()
        self.assertEqual([issue.code for issue in snapshot.issues], ['actor_shared'])
        self.assertIn('1234002', snapshot.issues[0].reason)

    def test_shared_actor_vetoes_private_review(self):
        self.share_actor()
        with self.assertRaises((ValueError, RuntimeError)):
            private_texture.review(self.payload)

    def test_new_actor_user_vetoes_export_of_a_saved_private_link(self):
        review = private_texture.review(self.payload)['review']
        target = private_texture.create(review)['asset']['game_rel']
        selection = [fixture.MI, target]
        self.assertEqual(fixture.texture.review_export(selection)['action'], 'allow')
        self.share_actor()
        self.assertEqual(fixture.texture.review_export(selection)['action'], 'block')


if __name__ == '__main__':
    unittest.main()
