# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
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
    import test_asset_publication_review as publication
from atelier.handlers import custom_texture, material, material_pairing, texture_recolour
from atelier import added_assets, asset_evidence, config, private_texture, project_meta, storage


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
        case.synthetic_actor = False  # This fixture supplies its own table and component reader.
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


class DuplicateMaterial(unittest.TestCase):
    """Two ordinary saves for one package disagree about its current values."""

    def check_ambiguous(self, path):
        case = publication.MaterialPublication()
        self.addCleanup(case.doCleanups)
        case.setUp()
        nested = case.case.project / (path + '.json')
        nested.parent.mkdir(parents=True, exist_ok=True)
        nested.write_bytes(json.dumps(publication.document(path)).encode())
        flat = case.case.project / nested.name
        flat.write_bytes(json.dumps(publication.document(path, (.1, .9, .8, 0))).encode())
        self.assertEqual(Path(config.project_base_legacy(path) + '.json'), flat)
        self.assertNotEqual(flat.read_bytes(), nested.read_bytes())
        export = fixture.texture.review_export([path])
        self.assertTrue(any(issue['code'] == 'ambiguous_edit' for issue in export['issues']))
        review = material_pairing.review(publication._SRC, case.edit['colors'], {})
        self.assertEqual(review['action'], 'block', 'Pairing accepted files that the exporter rejects')
        self.assertFalse(review.get('preselect'))
        self.assertFalse(review.get('review_id'))
        self.assertEqual(material_pairing.check(publication._SRC)['action'], 'block')

    def test_dual_gameplay_layout_cannot_offer_a_pair(self):
        self.check_ambiguous(publication._SRC)

    def test_dual_lobby_layout_cannot_offer_a_pair(self):
        self.check_ambiguous(publication._DST)


class MaterialReset(unittest.TestCase):
    def setUp(self):
        self.case = publication.MaterialPublication()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.root = self.case.case.project
        self.owner = publication._SRC

    def reset(self, draft):
        return self.case.call('material_reset', dict(game_rel=self.owner, edit_revision=draft['edit_revision']))

    def test_reset_cannot_delete_a_new_assignment_and_its_only_saved_image(self):
        draft = self.case.open_saved()
        custom_texture.assign(self.owner, 'BaseColor', 'New.png', fixture.image_bytes(), 'Test/Saved')
        assigned = custom_texture.assignments(self.owner)
        file = Path(custom_texture.store_dir(self.root)) / assigned['BaseColor']['file']
        image = file.read_bytes()
        response = self.reset(draft)
        self.assertEqual(custom_texture.assignments(self.owner), assigned)
        self.assertEqual(file.read_bytes(), image)
        self.assertFalse(response.get('ok'))

    def test_reset_cannot_clear_a_later_colour_id_change(self):
        from atelier.handlers.dye import MASK_SLOT

        stock = json.loads(json.dumps(publication.document(self.owner)).replace('"BaseColor"', json.dumps(MASK_SLOT)))
        self.case.source.parent.mkdir(parents=True, exist_ok=True)
        self.case.source.write_bytes(json.dumps(stock).encode())
        draft = publication.api.call('material_params', project=self.root.name,
                                     query={'game_rel': self.owner, 'inspect': '1'})
        self.assertTrue(draft['ok'])
        project_meta.set_asset_opts(self.root, self.owner, {'dye_off': True})
        with patch.object(material, '_original_document', return_value=stock):
            response = self.reset(draft)
        self.assertTrue(project_meta.get_asset_opts(self.root, self.owner).get('dye_off'))
        self.assertFalse(response.get('ok'))

    def reset_across_change(self, change):
        draft = self.case.open_saved()
        original = publication.api.routes.reset_material

        def intervene(*args, **kwargs):
            change()
            return original(*args, **kwargs)

        with patch.object(publication.api.routes, 'reset_material', side_effect=intervene):
            return self.reset(draft)

    def test_reset_guard_survives_a_new_document_before_the_stock_read(self):
        later = json.dumps(publication.document(self.owner, (.25, .8, 1, 0))).encode()
        response = self.reset_across_change(lambda: self.case.source.write_bytes(later))
        self.assertEqual(self.case.source.read_bytes(), later)
        self.assertFalse(response.get('ok'))

    def test_reset_guard_survives_a_project_recreated_before_the_stock_read(self):
        def change():
            self.root.rename(self.root.with_name('previous'))
            self.root.mkdir()

        response = self.reset_across_change(change)
        self.assertFalse(self.case.source.exists())
        self.assertFalse(response.get('ok'))


if __name__ == '__main__':
    unittest.main()
