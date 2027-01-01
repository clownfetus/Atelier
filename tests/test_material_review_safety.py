# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Review regressions with synthetic stock, a temporary project and no native calls."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import test_asset_integration_safety as fixture
from material_pair_fixture import document

from atelier import storage
from atelier.handlers import material


_SRC, _DST = fixture.stock._SRC, fixture.stock._DST


class MaterialSafety(unittest.TestCase):
    def setUp(self):
        self.case = fixture.PairedSave()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.source = self.case.project / (_SRC + '.json')
        self.target = self.case.project / (_DST + '.json')
        self.enterContext(patch.object(material, '_original_document',
                                       side_effect=lambda path: document(path)))

    def race(self, *, disk_failure):
        """A separate editor creates a Lobby document during paired publication."""
        foreign = json.dumps(document(_DST, (.2, .5, .8, 1))).encode()
        publish = storage.atomic_json
        injected = False

        def edit_lobby_after_source(path, *args, **kwargs):
            nonlocal injected
            result = publish(path, *args, **kwargs)
            if Path(path) == self.source and not injected:
                self.target.parent.mkdir(parents=True, exist_ok=True)
                self.target.write_bytes(foreign)
                injected = True
                if disk_failure:
                    raise OSError('Interrupted before second write')
            return result

        with patch.object(storage, 'atomic_json', edit_lobby_after_source):
            with self.assertRaises((OSError, RuntimeError, ValueError)):
                self.case.save(lambda *args: None)
        self.assertTrue(injected)
        self.assertFalse(self.source.exists())
        self.assertTrue(self.target.is_file(), 'Lost the independent Lobby document')
        self.assertEqual(self.target.read_bytes(), foreign)

    def test_lobby_created_during_publish_is_not_overwritten(self):
        self.race(disk_failure=False)

    def test_recovery_does_not_delete_a_lobby_file_it_never_wrote(self):
        self.race(disk_failure=True)

    def test_ordinary_save_preserves_flat_file_owned_by_another_costume(self):
        flat = self.case.project / self.source.name
        foreign = json.dumps(document('Different/Costume/' + flat.stem)).encode()
        flat.write_bytes(foreign)
        try:
            material.save_material(_SRC, self.case.colours, {})
        except (ValueError, RuntimeError):
            pass  # Refusal and saving the new document at the exact path are both safe.
        self.assertEqual(flat.read_bytes(), foreign)

    def test_ordinary_save_cannot_broadcast_one_edit_across_layers(self):
        saved = document(_SRC)
        layer = document(_SRC, (.8, .3, .2, .8))['Exports'][0]['Data'][1]['Value'][0]
        info = layer['Value'][0]['Value']
        info[1]['Value'], info[2]['Value'] = 'LayerParameter', 0
        saved['Exports'][0]['Data'][1]['Value'].append(layer)
        self.source.parent.mkdir(parents=True)
        before = json.dumps(saved).encode()
        self.source.write_bytes(before)
        with self.assertRaises((ValueError, RuntimeError)):
            material.save_material(_SRC, self.case.colours, {})
        self.assertEqual(self.source.read_bytes(), before)

    def test_ordinary_save_refuses_missing_or_invalid_fields_before_first_write(self):
        for name, red in (('Absent', 1), ('BaseTint', 1e100), ('BaseTint', False)):
            with self.subTest(name=name, red=red):
                with self.assertRaises((ValueError, RuntimeError)):
                    material.save_material(_SRC, {name: [red, .2, .3, 0]}, {})
                self.assertFalse(self.source.exists())


if __name__ == '__main__':
    unittest.main()
