"""Synthetic stock directory and publication checks at the paired-save boundary."""
import unittest

import test_asset_integration_safety as boundary
from test_asset_integration_safety import asset_evidence, material_pairing, stock
from atelier import material_owners


class Directory(unittest.TestCase):
    def setUp(self):
        self.case = boundary.PairedSave()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.toc = self.case.toc

    def test_unlisted_patch_export_cannot_hide_a_replacement_of_the_lobby_package(self):
        # Valid directory and header, except the patch omits the name of a
        # real export with the same ID as an indexed package in the base.
        stock._container(self.toc, 200, {stock._OTHER: (stock._MASTER,), stock._DST: (stock._MASTER,)},
                         unlisted=stock._DST)
        data = self.toc.with_suffix('.ucas')
        data.write_bytes(data.read_bytes().replace(stock._DST.encode(), b'!' * len(stock._DST)))
        store = material_owners.stock(material_owners.installation())
        with self.subTest('directory'):
            self.assertFalse(store.directory_complete)
        with self.subTest('ownership'):
            users = asset_evidence.references(stock._DST, asset_evidence.generation())
            self.assertNotEqual(users.outcome, 'complete')
        with self.subTest('editor'):
            proposal = material_pairing.review(stock._SRC, self.case.colours, {})
            self.assertEqual(proposal['action'], 'block')
            self.assertFalse(proposal.get('preselect'))

    def test_mounted_map_does_not_block_an_unrelated_verified_material(self):
        # Maps also have export chunks. The two additional stem characters
        # keep the binary directory's string length unchanged.
        stock._container(self.toc, 200, {stock._OTHER: ()})
        before = (stock._OTHER.rsplit('/', 1)[1] + '.uasset').encode()
        after = before.removesuffix(b'.uasset') + b'XX.umap'
        raw = self.toc.read_bytes()
        self.assertEqual(raw.count(before), 1)
        self.toc.write_bytes(raw.replace(before, after))
        self.assertTrue(material_owners.stock(material_owners.installation()).directory_complete)
        result = self.case.save(lambda *args: None)
        self.assertEqual(result['lobby_saved'], stock._DST)


if __name__ == '__main__':
    unittest.main()
