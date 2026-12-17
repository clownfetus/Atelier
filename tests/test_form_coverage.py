"""Form matching uses exact slot identity. Read failures are never missing counterparts."""
import sys
from pathlib import Path
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atelier.handlers.form_coverage import compare, coverage

BODY = 'Characters/1029/1029001/Meshes/SK_Studio'
TEX = 'Characters/1029/1029001/Texture/T_Body'
ALT = 'Characters/1029/1029001/Lobby/T_Body'
MI = 'Materials/MI_Body'


def form(path=TEX, lobby=False, **changes):
    slot = dict(kind='body', slot='MI_Body', mesh=BODY+('_Lobby' if lobby else ''),
                slotIndex=2 if lobby else 0, material=MI, shape='1' if lobby else None,
                textures={'BaseColor':path})
    return dict(slots=[{**slot, **changes}], partial=False)


class Coverage(unittest.TestCase):
    def test_shared_counts_once_and_returns_exact_slot_numbers(self):
        data = compare(form(), form(lobby=True), {TEX})
        self.assertEqual(data['covered'], [TEX])
        [row] = data['rows']
        self.assertEqual(row['status'], 'shared')
        self.assertEqual(row['gameplay'][0]['slotIndex'], 0)
        self.assertEqual(row['lobby'][0]['slotIndex'], 2)
        self.assertEqual(row['lobby'][0]['shape'], '1')

    def test_separate_untouched_and_edited_even_with_the_same_filename(self):
        for edits in ({TEX}, {TEX, ALT}):
            [row] = compare(form(), form(ALT, True), edits)['rows']
            self.assertEqual(row['status'], 'separate')
            self.assertEqual(row['lobby'][0]['gameRel'], ALT)
            self.assertEqual(row['lobby'][0]['edited'], ALT in edits)

    def test_missing_differs_from_partial_and_other_mesh(self):
        for other, status in ((form(ALT, True, textures={}), 'missing'),
                              (form(ALT, True, mesh='Other/SK_Studio_Lobby'), 'missing'),
                              (dict(slots=[], partial=True), 'unknown')):
            data = compare(form(), other, {TEX, 'Other/T_Body'})
            self.assertEqual(data['rows'][0]['status'], status)
            self.assertEqual(data['unmatched'], ['Other/T_Body'])

    def test_ambiguous_shapes_do_not_pick_a_counterpart(self):
        lobby = form(TEX, True)
        lobby['slots'].extend(form(ALT, True, shape='2')['slots'])
        [row] = compare(form(), lobby, {TEX})['rows']
        self.assertEqual(row['status'], 'unknown')
        self.assertEqual([c['shape'] for c in row['lobby']], ['1','2'])

    def test_material_edit_can_be_opened_without_a_texture(self):
        [row] = compare(form(), form(ALT, True), {MI})['rows']
        self.assertEqual(row['gameplay'][0]['fileType'], 'material')
        self.assertIsNone(row['parameter'])
        self.assertEqual(row['status'], 'shared')

    def test_renumbered_lobby_slot_needs_the_positional_material_path(self):
        base = 'Characters/1036/1036001/Materials/'
        a = form(slot='MI_1036001_Equip', slotIndex=4, material=base+'MI_1036001_Equip')
        b = form(lobby=True, slot='MI_1036001_Equip03', slotIndex=4, material=base+'Lobby/MI_1036001_Equip')
        [row] = compare(a,b,{TEX})['rows']
        self.assertEqual(row['status'], 'shared')
        self.assertEqual(row['lobby'][0]['slot'], 'MI_1036001_Equip03')
        b['slots'][0]['material'] = 'Other/Materials/Lobby/MI_1036001_Equip'
        self.assertEqual(len(compare(a,b,{TEX})['rows']), 2)

    def test_no_query_for_untrusted_ids(self):
        for skin in (None, 1234567, '1234567/', '1234'):
            with self.assertRaises(ValueError):
                coverage(skin)


if __name__ == '__main__':
    unittest.main()
