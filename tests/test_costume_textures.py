# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import unittest
from unittest.mock import patch
from atelier.asset_records import References
from atelier.handlers import costume_textures as guide


class TextureImpactTests(unittest.TestCase):
    def test_installed_users_outweigh_folder_names_in_one_generation(self):
        local = 'Characters/1001/1001002/Textures/T_Fabric'
        common = 'Characters/Common/Textures/T_Shirt'
        user = 'Characters/1001/1001002/Materials/MI_Body'
        remote = 'Characters/1001/1001003/Material/MI_Outer'
        observed = {local: References(local, 'g', (user, remote), 'complete'),
                    common: References(common, 'g', (user,), 'complete')}
        with (patch('atelier.asset_evidence.generation', return_value='g'),
              patch('atelier.asset_evidence.references_many', return_value=observed) as read):
            impacts = guide.impact([local, common, local])
        read.assert_called_once_with((local, common), 'g')
        self.assertEqual(impacts[local]['ownership'], 'shared')
        self.assertEqual(impacts[local]['importers'], [user, remote])
        self.assertEqual(impacts[common]['ownership'], 'exclusive_within_scope')
        for result in impacts.values():
            self.assertTrue(result['reason'] and result['scope'] and result['recovery'])

    def test_incomplete_proof_can_only_report_observed_sharing(self):
        path = 'Characters/Common/T_Example'
        for generation, outcome, users, expected in (
                ('g', 'complete', (), 'unknown'), ('g', 'partial', ('A',), 'unknown'),
                ('g', 'partial', ('A', 'B'), 'shared'), ('g', 'partial', ('A', 'A'), 'unknown'),
                ('old', 'complete', ('A', 'B'), 'unknown'), ('g', 'stale', ('A', 'B'), 'unknown')):
            with (self.subTest(generation=generation, outcome=outcome, users=users),
                  patch('atelier.asset_evidence.generation', return_value='g'),
                  patch('atelier.asset_evidence.references_many',
                        return_value={path: References(path, generation, users, outcome)})):
                row = guide.impact([path])[path]
                self.assertEqual(row['ownership'], expected)
                self.assertTrue(row['reason'] and row['recovery'])

    def test_find_shows_measured_importers_for_local_texture_and_preserves_scan_limits(self):
        prefix = 'Characters/1001/1001002/'
        path = prefix + 'Textures/T_Test'
        owner = prefix + 'Materials/MI_Test'
        meshes = [prefix + 'Meshes/SK_Test' + str(i) for i in range(33)]
        installed = {p.lower() + '.uasset': (p + '.uasset', 'game.utoc', guide.MOUNT)
                     for p in (path, owner, *meshes)}
        with (patch('atelier.index.index_lookup', return_value=installed),
              patch.object(guide, '_meshes', return_value=[dict(kind='body', game_rel=p) for p in meshes]),
              patch('atelier.handlers.meshstudio.material_bindings',
                    return_value=[dict(mapping_via='imports', game_rel=owner)]),
              patch('atelier.handlers.material.read_material_original', return_value={'textures': {'BaseColor': path}}),
              patch('atelier.asset_evidence.generation', return_value='g'),
              patch('atelier.asset_evidence.references_many', return_value={
                  path: References(path, 'g', ('Other/Consumer', owner), 'complete')})):
            result = guide.find('1001002', 'gameplay')
        self.assertTrue(result['partial'])
        [row] = result['textures']
        self.assertTrue(row['shared'])
        self.assertEqual((row['ownership'], row['importer_count']), ('shared', 2))


class CostumeTextureTests(unittest.TestCase):
    def test_colour_id_checks_full_current_slot_paths_in_both_views(self):
        root = "Characters/1038/1038806/"
        mask = root + "Textures/T_1038806_Equip_01_ColorID"
        game = root + "Materials/MI_Equip_02"
        lobby = root + "Materials/Lobby/MI_Equip_02"
        wrong = root + "Materials/MI_1038806_Equip_01"
        shared = "Characters/Common/Materials/MI_Other"
        saved = "Atelier/Private/MI_Private"
        entries = [(path + ".uasset", "character.utoc", guide.MOUNT) for path in (game, lobby, wrong, shared)]
        installed = {row[0].lower(): row for row in entries}
        def read(path, *, cache_only):
            self.assertTrue(cache_only)
            return {"textures": {"BaseColor": mask, "DyeingTexture":
                    "Other/" + mask.split("/")[-1] if path in (wrong, shared) else mask.lower()}}
        with (patch("atelier.index.prefix_entries", return_value=entries[:3]) as search,
              patch("atelier.index.index_lookup", return_value=installed),
              patch("atelier.texture_history.material_candidates", return_value=[shared, game]),
              patch("atelier.handlers.material.read_material", side_effect=read)):
            self.assertEqual(guide.colour_id_materials(mask, [saved, game]), [saved, game, lobby])
            search.assert_called_once_with(root)
            with self.assertRaises(ValueError):
                guide.colour_id_materials(root + "Textures/T_1038806_D", [])

    def test_shared_colour_id_uses_moved_owners_and_checks_new_lobby_links(self):
        mask = "Characters/Common/Textures/CommonDedup/T_Common_Arm_01_ColorID"
        a, b = "Characters/1042/1042308/", "Characters/1042/1042309/"
        game, lobby = a + "Materials/MI_Arm", a + "Materials/Lobby/MI_Arm"
        stale = b + "Materials/MI_Arm"
        moves = {"old": [(game, "DyeingTexture", mask), (stale, "DyeingTexture", mask)]}
        entries = [(path + ".uasset", "character.utoc", guide.MOUNT) for path in (game, lobby, stale)]
        installed = {row[0].lower(): row for row in entries}
        with (patch("atelier.index.prefix_entries", side_effect=lambda prefix: [r for r in entries if r[0].startswith(prefix)]),
              patch("atelier.index.index_lookup", return_value=installed),
              patch("atelier.texture_history._moves", return_value=moves),
              patch("atelier.texture_history._path") as history,
              patch("atelier.handlers.dye.dye_off_target", side_effect=lambda p: mask if p != stale else None)):
            history.return_value.is_file.return_value = False
            self.assertEqual(guide.colour_id_materials(mask, []), [game, lobby])

    def test_shared_map_is_grouped_and_deduplicated_with_exact_spelling(self):
        path = "Characters/Common/Textures/T_Common_Body_D_1028"
        indexed = {path.lower() + ".uasset": (path + ".uasset", "character.utoc", guide.MOUNT)}
        materials = [
            ("Body", "Materials/body", {"textures": {"BaseColor": path.lower(), "Emissive": path}}),
            ("Body", "Materials/second", {"textures": {"BaseColor": path}}),
        ]
        rows = guide.collect(materials, indexed)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["path"], path)
        self.assertTrue(rows[0]["shared"])
        self.assertEqual(rows[0]["roles"], ["Base colour", "Emissive"])

    def test_nothing_is_guessed_from_file_name_or_wrong_mount(self):
        path = "Characters/Common/Textures/T_Body_D"
        materials = [("Equipment", "owner", {"textures": {"BaseColor": path}})]
        self.assertFalse(guide.collect(materials, {}))
        self.assertFalse(guide.collect(materials, {path.lower()+".uasset":(path+".uasset","c","Engine/Content/")}))

    def test_group_labels(self):
        self.assertEqual(guide.group("body", "MI_1234567_Hair_01"), "Head")
        self.assertEqual(guide.group("body", "MI_1234567_Equip_01"), "Equipment")
        self.assertEqual(guide.group("weapon", "MI_1234567_Body_01"), "Equipment")
        self.assertEqual(guide.group("body", "MI_1234567_Body_01"), "Body")

    def test_validates_request_before_native_reads(self):
        for skin, mode in (("bad", "gameplay"), ("1028500", "unexpected")):
            with self.assertRaises(ValueError):
                guide.find(skin, mode)


    def test_cubemap_reference_is_preserved_without_a_library_action(self):
        path = "Environment/Common/LightingRes/X20_Hdri/Circus_Maximus"
        ordinary = "Characters/1029/1029002/Weapons/Demon/Texture/T_1029002_Demon_Body_D"
        indexed = {p.lower()+".uasset": (p+".uasset", "c", guide.MOUNT) for p in (path, ordinary)}
        rows = guide.collect([("Ability equipment", "MI_Demon",
                               {"textures": {"CubeMap": path, "BaseColor": ordinary}})], indexed)
        self.assertEqual({r["path"]: r["library_link"] for r in rows}, {path: False, ordinary: True})
        self.assertTrue(all(r["group"] == "Ability equipment" for r in rows))

    @patch("atelier.handlers.meshstudio.skin_meshes", return_value=[])
    @patch("atelier.handlers.costume_components.installed_components", return_value=[])
    @patch("atelier.paths.skin_entries")
    def test_ability_discovery_uses_costume_local_gameplay_mesh_not_helpers(self, entries, components, meshes):
        demon = "Characters/1029/1029002/Weapons/Demon/Meshes/SK_WP_1029002_Demon"
        entries.return_value = [(p+".uasset", "character.utoc") for p in (
            demon, demon+"_Anim", demon+"_PhysicsAsset", demon.replace("1029002", "1029003"),
            demon.replace("/Demon/", "/Emote/"), demon.replace("/Meshes/", "/Lobby/Meshes/"),
        )]
        self.assertEqual([(row["game_rel"], guide.group(row["kind"], "MI_Demon"))
                          for row in guide._meshes("1029002", "gameplay")], [(demon, "Ability equipment")])
        self.assertFalse(guide._meshes("1029002", "lobby"))
        entries.assert_called_once_with("1029002")


class MovedTextureTests(unittest.TestCase):
    def test_renamed_effects_follow_the_same_slot_and_removed_masks_stay_unlinked(self):
        folder = 'VFX/Textures/Characters/1024/1024304'
        old, new = folder + '/T_Fire_FP_M', folder + '/T_Fire_FlowBase_M'
        owner = 'Characters/1024/1024304/Materials/MI_Equip_05'
        lookup = {(p + '.uasset').lower(): (p + '.uasset', 'game', guide.MOUNT) for p in (new, owner)}
        with (patch('atelier.index.index_lookup', return_value=lookup),
              patch('atelier.texture_history.stock_bindings', return_value={
                  old: [(owner, 'SequencesTex')], old + '_MRO': [(owner, 'MROMap')]}),
              patch('atelier.import_server.material', return_value={'textures': {'SequencesTex': new}})):
            self.assertEqual(guide.moved_textures(folder), [{'previous': old, 'path': new}])

    def test_nested_and_retired_paths_roll_up_only_when_their_folder_is_gone(self):
        parent = 'Characters/1031/1031308/Weapons/Chair'
        missing = parent + '/MergeTexture/T_Old'
        present = parent + '/Texturex/1031/T_Other'
        current = 'Characters/Common/Textures/CommonDedup/T_Chair'
        owner = 'Characters/1031/1031311/Materials/MI_Chair'
        lookup = {(p + '.uasset').lower(): (p + '.uasset', 'game', guide.MOUNT)
                  for p in (owner, current)}
        visible = {parent.lower(), present.rpartition('/')[0].lower()}
        with (patch('atelier.index.index_lookup', return_value=lookup),
              patch('atelier.texture_history.stock_bindings', return_value={}),
              patch('atelier.texture_history.verified_moves', return_value={}),
              patch('atelier.texture_history.retired', return_value={
                  missing: [(owner, 'BaseColor')], present: [(owner, 'BaseColor')]}),
              patch('atelier.import_server.material', return_value={'textures': {'BaseColor': current}})):
            self.assertEqual(guide.moved_textures(parent, visible), [{'previous': missing, 'path': current}])
            self.assertEqual(guide.moved_textures(present.rpartition('/')[0], visible),
                             [{'previous': present, 'path': current}])

    def test_move_table_checks_the_exact_current_slot_even_when_the_old_path_remains(self):
        folder = 'Characters/Common/Transformation/1040/Skins/1040100/Forms/10401/MergeTexture'
        old = folder + '/T_Old'
        owner = 'Characters/1040/1040100/Materials/MI_Lobby'
        current = 'Characters/Common/Textures/T_New'
        wrong = 'Characters/Common/Textures/T_Wrong'
        lookup = {(p + '.uasset').lower(): (p + '.uasset', 'game', guide.MOUNT)
                  for p in (old, owner, current, wrong)}
        with (patch('atelier.index.index_lookup', return_value=lookup),
              patch('atelier.texture_history.stock_bindings', return_value={}),
              patch('atelier.texture_history.verified_moves', return_value={old: [(owner, 'A', current)]}),
              patch('atelier.import_server.material', return_value={'textures': {'A': current}}) as read):
            self.assertEqual(guide.moved_textures(folder), [{'previous': old, 'path': current}])
            read.return_value = {'textures': {'B': current, 'A': wrong}}
            self.assertEqual(guide.moved_textures(folder), [])

    def test_former_names_follow_the_installed_slot_only(self):
        folder = 'Characters/1031/1031311/Texture'
        old = folder + '/T_1031311_Equip_02_D'
        owner = 'Characters/1031/1031311/Materials/MI_1031311_Equip_02'
        lobby = owner.replace('Materials/', 'Materials/Lobby/')
        current = 'Characters/Common/Textures/T_Common_Equip_02_D_1031'
        stale = 'Characters/Common/Textures/T_Old'
        stock = {old: [(owner, 'BaseColor'), (lobby, 'BaseColor')],
                 old + '_StillHere': [(owner, 'BaseColor')],
                 old + '_Unused': [(owner, 'Gone')],
                 old + '_Other': [('Characters/1031/1031308/Materials/MI_Equip', 'BaseColor')]}
        lookup = {(p + '.uasset').lower(): (p + '.uasset', 'game', guide.MOUNT)
                  for p in (owner, lobby, current, stale, old + '_StillHere')}
        with (patch('atelier.index.index_lookup', return_value=lookup),
              patch('atelier.texture_history.stock_bindings', return_value=stock),
              patch('atelier.texture_history.verified_moves', return_value={}),
              patch('atelier.import_server.material', return_value={'textures': {'BaseColor': current.lower()}}) as read):
            self.assertEqual(guide.moved_textures(folder), [{'previous': old, 'path': current}])
            self.assertEqual({c.args[0] for c in read.call_args_list}, {owner, lobby})
            self.assertEqual(read.call_count, 2)
            read.reset_mock()
            read.side_effect = RuntimeError('Material could not be read')
            self.assertEqual(guide.moved_textures(folder), [])
            read.side_effect = None
            read.return_value = {'textures': {'BaseColor': 'Characters/Common/Textures/T_NotInstalled'}}
            self.assertEqual(guide.moved_textures(folder), [])
            for invalid in ('', 'Other/Textures', 'Characters/1028/1031311/Texture', folder + '/../Textures'):
                with self.assertRaises(ValueError):
                    guide.moved_textures(invalid)

    def test_luna_shared_equipment_works_across_the_three_costume_folders(self):
        current = 'Characters/Common/Textures/T_Common_Equip_02_D_1031'
        for skin in ('1031308', '1031310', '1031311'):
            root = 'Characters/1031/' + skin
            owner = root + '/Materials/MI_' + skin + '_Equip_02'
            old = root + '/Texture/T_' + skin + '_Equip_02_D'
            lookup = {(p + '.uasset').lower(): (p + '.uasset', 'game', guide.MOUNT) for p in (owner, current)}
            with (patch('atelier.index.index_lookup', return_value=lookup),
                  patch('atelier.import_server.material', return_value={'textures': {'BaseColor': current}})):
                self.assertIn({'previous': old, 'path': current}, guide.moved_textures(root + '/Texture'))


if __name__ == "__main__":
    unittest.main()
