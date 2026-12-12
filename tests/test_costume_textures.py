import unittest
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
