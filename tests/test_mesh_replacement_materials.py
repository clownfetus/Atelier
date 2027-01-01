# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Model replacement slot-map validation contracts."""
import unittest
from unittest.mock import patch

from atelier.handlers import meshreplace as replace


class MeshReplacementMaterials(unittest.TestCase):
    def test_choices_are_exact_not_position_based(self):
        options = replace.import_options({
            'material_slot_map': {'Hair donor.001': 'MI_Hair'},
            'material_donors': {'MI_Hair': '/Game/Marvel/Characters/1000/1000001/Materials/MI_Other_Hair'},
        })
        self.assertEqual(options['material_slot_map'], {'Hair donor.001': 'MI_Hair'})
        self.assertEqual(options['material_donors'],
                         {'MI_Hair': 'Characters/1000/1000001/Materials/MI_Other_Hair'})

    def test_paths_and_hostile_or_oversize_options_are_rejected(self):
        cases = ({'material_slot_map': [['Hair', 'Target']]},
                 {'material_slot_map': {'A\nB': 'Hair'}},
                 {'material_slot_map': {str(i): 'Hair' for i in range(129)}},
                 {'material_donors': {'Hair': 'Characters/../Materials/MI_Hair'}},
                 {'material_donors': {'Hair': 'Characters/Materials/T_Hair'}})
        for options in cases:
            with self.subTest(options=options), self.assertRaises(ValueError):
                replace.import_options(options)

    @patch('atelier.handlers.material._material_path', return_value='Characters/Materials/MI_Hair')
    def test_donor_is_only_allowed_on_an_imported_target_slot(self, material_path):
        donors = {'Hair': 'Characters/Materials/MI_Hair'}
        self.assertEqual(replace.validate_material_donors(
            donors, ['Body','Hair'], [{'source':'Ponytail','targets':['Hair']}]), donors)
        material_path.assert_called_once_with(donors['Hair'])
        for slot, targets in [('Body',['Hair']), ('Hair',['Body']), ('Missing',['Missing'])]:
            with self.subTest(slot=slot), self.assertRaises(ValueError):
                replace.validate_material_donors({slot: donors['Hair']},
                                                ['Body','Hair'], [{'source':'Ponytail','targets':targets}])


if __name__ == '__main__':
    unittest.main()
