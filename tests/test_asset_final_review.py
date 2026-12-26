"""Adversarial checks for the real paired-save and Undo routes on a synthetic stock pair."""
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from PIL import Image

import test_asset_publication_review as publication
from atelier import project_meta, storage
from atelier.handlers import custom_texture
from atelier.web.browse import all_imported


_SRC, _DST = publication._SRC, publication._DST


class UndoGuard(unittest.TestCase):
    def setUp(self):
        self.case = publication.MaterialPublication()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.root = self.case.case.project
        result = self.case.call('material_save', self.case.reviewed())
        self.assertTrue(result['ok'] and not result['partial'])
        self.key = result['undo_id']
        self.before = self.case.source.read_bytes(), self.case.target.read_bytes()

    def undo(self):
        return self.case.call('material_pair_undo', {'undo_id': self.key})

    def assert_pair_intact(self, response):
        self.assertFalse(response.get('ok'), 'Undo claimed success after a later edit')
        self.assertEqual((self.case.source.read_bytes(), self.case.target.read_bytes()), self.before)

    def test_new_texture_assignment_keeps_its_newly_created_owner(self):
        image = io.BytesIO()
        Image.new('RGBA', (32, 32), (100, 75, 33, 255)).save(image, format='PNG')
        custom_texture.assign(_DST, 'BaseColor', 'New.png', image.getvalue(), 'Test/Saved')
        self.assertIn(_DST, [item['game_rel'] for item in all_imported()])
        result = self.undo()
        self.assertIn('BaseColor', custom_texture.assignments(_DST))
        self.assertIn(_DST, [item['game_rel'] for item in all_imported()])
        self.assert_pair_intact(result)

    def test_later_split_before_first_remove_prevents_undo(self):
        # This save did not alter intensity, so project.json is an input to Undo only.
        path = self.root / '.atelier' / 'project.json'
        split = {'BaseTint': 42}
        write = storage.atomic_json

        def add_split(receipt, *args, **kwargs):
            write(receipt, *args, **kwargs)
            if Path(receipt).name == '0.pending':
                record = json.loads(path.read_bytes()) if path.exists() else {}
                record.setdefault('asset_opts', {}).setdefault(_DST, {})['color_inten'] = split
                path.write_text(json.dumps(record))

        with patch.object(storage, 'atomic_json', side_effect=add_split):
            result = self.undo()
        self.assertEqual(project_meta.get_asset_opts(self.root, _DST)['color_inten'], split)
        self.assert_pair_intact(result)

    def test_new_flat_lobby_during_undo_preserves_all_files(self):
        path = self.root / (_DST.rsplit('/', 1)[-1] + '.json')
        independent = json.dumps(publication.document(_DST, (.55, .55, .55, 0))).encode()
        replace = storage._replace_reviewed

        def add_legacy(*args, **kwargs):
            value = replace(*args, **kwargs)
            if not path.exists():
                path.write_bytes(independent)
            return value

        with patch.object(storage, '_replace_reviewed', side_effect=add_legacy):
            result = self.undo()
        self.assertEqual(path.read_bytes(), independent)
        self.assert_pair_intact(result)


if __name__ == '__main__':
    unittest.main()
