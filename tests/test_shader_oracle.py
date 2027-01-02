# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import copy
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
data = tempfile.TemporaryDirectory(prefix='atelier-oracle-')
os.environ['ATELIER_DATA_DIR'] = data.name
from atelier import shader_oracle as oracle


class ShaderIdentity(unittest.TestCase):
    def setUp(self):
        self.selection = dict(quality='High', vertex_factory='1'*16, shader_type='2'*16, permutation=0)
        self.slot = dict(resource_index=1, frequency=3, pipeline=None,
                         vertex_factory='1'*16, shader_type='2'*16, permutation=0)
        self.resource = dict(quality='High', platform='SP_PCD3D_SM6', feature='SM6', map_hash='a'*40,
                             pixels=[self.slot])
        self.material = dict(schema=1, owner='Characters/Hero/M_Body', package_id='3'*16, resources=[self.resource])
        self.package = dict(schema=1, package=self.material['owner'], package_id='3'*16, map_hashes=['a'*40])
        self.archive = dict(schema=1, library=oracle.LIBRARY, map_hash='a'*40, count=2,
                            map_index=7, shaders=[
                                dict(resource_index=0, index=16, frequency=0, hash='b'*40, size=123),
                                dict(resource_index=1, index=49, frequency=3, hash='c'*40, size=234)])

    def resolve(self):
        return oracle.resolve_pixel(self.material, self.package, self.archive, **self.selection)

    def test_uses_ordered_index_in_exact_map(self):
        self.resource['pixels'].insert(0, dict(self.slot, permutation=3))
        self.material['resources'].insert(0, dict(self.resource, quality='Low'))
        result = self.resolve()
        self.assertEqual(result['index'], 49)
        self.assertEqual(result['hash'], 'c'*40)
        self.assertEqual(result['resource_index'], 1)
        self.assertEqual(result['map_hash'], 'a'*40)

    def test_unlisted_map_requires_the_full_cooked_stage_table(self):
        self.package['map_hashes'] = []
        for table in (None, [], [0], [3, 0], [0, 3, 3], [0, True]):
            with self.subTest(table=table), patch.dict(self.resource, stages=table), self.assertRaises(ValueError):
                self.resolve()
        self.resource['stages'] = [0, 3]
        self.assertEqual(self.resolve()['index'], 49)
        self.package['map_hashes'] = ['b'*40]
        with self.assertRaises(ValueError):
            self.resolve()

    def test_patch_library_search_preserves_the_selected_container(self):
        with (patch.object(oracle.index, '_index_utocs', return_value=[
                'pakchunkCharacter-Windows.utoc', 'Patch_Old_P.utoc', 'Patch_New_P.utoc']),
              patch.object(oracle, '_query', side_effect=[oracle.MissingMap(), self.archive]) as query):
            archive, name = oracle._archive(self.resource['map_hash'])
            self.assertEqual(archive, self.archive)
            self.assertEqual(name, 'Patch_Old_P.utoc')
            self.assertEqual(query.call_args_list[0].args[1].name, 'Patch_New_P.utoc')
        with (patch.object(oracle.index, '_index_utocs', return_value=['Patch_ABC_P.utoc']),
              patch.object(oracle, '_query', side_effect=ValueError('ambiguous')) as query,
              self.assertRaises(ValueError)):
            oracle._archive(self.resource['map_hash'])
        self.assertEqual(query.call_count, 1)

    def test_does_not_guess_across_permutations_or_stages(self):
        for key, value in dict(resource_index=-1, frequency=0, vertex_factory='3'*16,
                               shader_type='4'*16, permutation=2, pipeline='5'*16).items():
            with self.subTest(key=key), patch.dict(self.slot, {key:value}), self.assertRaises(ValueError):
                self.resolve()
        for key, value in dict(platform='SP_PCD3D_SM5', feature='SM5', quality='Epic', map_hash=None).items():
            with self.subTest(key=key), patch.dict(self.resource, {key:value}), self.assertRaises(ValueError):
                self.resolve()

    def test_no_inference_from_ambiguous_resources_or_slots(self):
        for items in (self.material['resources'], self.resource['pixels']):
            items.append(copy.deepcopy(items[0]))
            with self.assertRaises(ValueError):
                self.resolve()
            items.pop()

    def test_rejects_wrong_owner_map_library_or_corrupt_members(self):
        for obj, fields in [
            (self.package, dict(package='Characters/Other', package_id='4'*16, map_hashes=['b'*40])),
            (self.archive, dict(schema=2, library='other', map_hash='c'*40, count=1)),
            (self.archive['shaders'][1], dict(frequency=1, hash='bad', resource_index=0, index=-1, size=0)),
        ]:
            for key, value in fields.items():
                with self.subTest(key=key), patch.dict(obj, {key:value}), self.assertRaises(ValueError):
                    self.resolve()

    def test_stock_chain_cross_checks_winner_and_installation(self):
        asset = 'Characters/Hero/MI_Test'
        owner = self.material['owner']
        container = 'Stock.utoc'
        self.material.update(chain=[asset, owner], container=container)
        key = owner + '.uasset'
        winner = {key.lower(): (key, container, 'Marvel/Content/Marvel/')}
        with (patch.object(oracle.import_server, 'shader_resources', return_value=self.material),
              patch.object(oracle.index, 'index_lookup', return_value=winner),
              patch.object(oracle.import_server, 'source_version', return_value='a') as version,
              patch.object(oracle, '_query', side_effect=[self.package, self.archive]) as query):
            self.assertEqual(oracle.lookup_pixel(asset, **self.selection)['index'], 49)
            self.assertEqual(query.call_args_list[0].args[-1], owner)
            self.assertEqual(query.call_args_list[1].args[-1], self.resource['map_hash'])
            query.reset_mock(side_effect=True)
            with patch.dict(self.material, container='Old.utoc'), self.assertRaises(ValueError):
                oracle.inspect_material(asset)
            with patch.dict(self.material, chain=[owner]), self.assertRaises(ValueError):
                oracle.inspect_material(asset)
            query.assert_not_called()
            version.side_effect = ['a', 'b']
            query.return_value = self.package
            with self.assertRaises(ValueError):
                oracle.inspect_material(asset)


if __name__ == '__main__':
    unittest.main()
