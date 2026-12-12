import unittest
from unittest.mock import patch
from atelier.handlers import costume_textures as guide


class CostumeTextureTests(unittest.TestCase):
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
