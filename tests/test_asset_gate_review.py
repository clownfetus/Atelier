"""Independent safety checks for the pilot with synthetic package stores."""
import json
import unittest
from unittest.mock import patch

import test_private_texture as fixture
from atelier import added_assets, private_texture, storage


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


if __name__ == '__main__':
    unittest.main()
