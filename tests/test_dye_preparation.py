# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Preview preparation uses disposable images and never calls the game decoder."""
import atexit
import copy
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_data = tempfile.TemporaryDirectory(prefix="atelier-dye-tests-")
os.environ["ATELIER_DATA_DIR"] = _data.name
atexit.register(_data.cleanup)
from atelier.handlers import dye as D, custom_texture as CT


class DyePreparation(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="atelier-dye-case-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(D, "_PREPARED", D.collections.OrderedDict()))
        self.stack.enter_context(patch.object(D, "_IMCACHE", D.collections.OrderedDict()))
        self.stack.enter_context(patch.object(D, "_PREPARING", {}))
        rng = np.random.default_rng(19)
        self.images = {"mask": Image.fromarray(rng.integers(0, 256, (13, 17, 4), dtype=np.uint8)),
                       "diff": Image.fromarray(rng.integers(0, 256, (15, 19, 3), dtype=np.uint8))}
        self.regions = {i: {"ColorA": [i / 4, .2, .7, 1], "ColorB": [.1, .8, .3, 1],
                            "ColorGChannel": [.3, .1, .9, 1], "ColorBChannel": [.2, .7, .1, 1]}
                        for i in range(1, 8)}
        self.stack.enter_context(patch.object(D, "dye_slots", return_value=("mask", "diff")))
        self.stack.enter_context(patch.object(D, "dye_regions", side_effect=lambda *a, **k: copy.deepcopy(self.regions)))
        self.stack.enter_context(patch.object(D, "edited_png", return_value=None))
        from atelier import import_server
        self.stack.enter_context(patch.object(import_server, "available", return_value=False))
        self.custom = self.stack.enter_context(patch.object(CT, "image_path", return_value=None))
        self.decode = self.stack.enter_context(patch.object(D, "_tex_image_uncached", side_effect=lambda gr, **kw: self.images[gr]))
        self.prepare = self.stack.enter_context(patch.object(D, "_prepare", wraps=D._prepare))

    def bake(self, name="material", **kwargs):
        path = D.dye_preview(name, size=32, out_path=str(self.root / (name + ".png")), **kwargs)
        with Image.open(path) as image:
            return np.asarray(image).copy()

    def test_two_bakes_decode_and_prepare_once_and_match_uncached_pixels(self):
        first, second = self.bake(), self.bake()
        self.assertEqual(self.decode.call_count, 2)
        self.prepare.assert_called_once()
        np.testing.assert_array_equal(first, second)
        expected = D.composite(self.images["mask"], self.images["diff"], self.regions, size=32)
        np.testing.assert_array_equal(first, np.asarray(expected))
        self.assertTrue(all(not a.flags.writeable for pair in D._PREPARED.values() for a in pair))

    def test_changed_colours_reuse_sources(self):
        first = self.bake()
        overrides = {1: {"ColorA": [.9, .1, .1, 1]}}
        second = self.bake(overrides=overrides)
        self.assertFalse(np.array_equal(first, second))
        self.prepare.assert_called_once()
        expected = copy.deepcopy(self.regions)
        expected[1].update(overrides[1])
        np.testing.assert_array_equal(second, np.asarray(D.composite(self.images["mask"], self.images["diff"], expected, 32)))

    def test_only_regions_with_colour_parameters_change_the_diffuse(self):
        mask = np.zeros((1, 5, 4), dtype=np.float32)
        mask[0, :, 3] = [0, 36, 73, 109, 145]
        diffuse = np.tile([181, 140, 65], (1, 5, 1)).astype(np.float32)
        regions = {0: {"ColorA": [1, 0, 0, 1]},
                   1: {"ColorA": [0, 1, 0, 1], "ColorB": [0, 1, 0, 1]},
                   3: {"HSV": [.3, .3, .4, 1]}, 4: {}}
        expected = diffuse.astype(np.uint8)
        expected[0, 1] = [0, 184, 0]
        np.testing.assert_array_equal(np.asarray(D._composite(mask, diffuse, regions)), expected)

    def test_stock_black_placeholder_does_not_dye_the_diffuse(self):
        placeholder = "Characters/Common/Textures/T_Common_LinearBlack"
        self.images[placeholder] = Image.new("RGBA", (8, 8), (0, 0, 0, 255))
        self.regions = {7: {"ColorA": [1, 1, 1, 1], "ColorB": [1, 1, 1, 1]}}
        expected = np.asarray(self.images["diff"].resize((32, 32), Image.BILINEAR))
        with patch.object(D, "dye_slots", return_value=(placeholder, "diff")):
            np.testing.assert_array_equal(self.bake(), expected)
            np.testing.assert_array_equal(self.bake(original=True), expected)
            self.assertEqual(D.dye_info("material")["used"], {"0": 65536})

            mask = self.root / "custom-mask.png"
            self.images[placeholder].save(mask)
            self.custom.side_effect = lambda gr, slot: str(mask) if slot == D.MASK_SLOT else None
            self.assertFalse(np.array_equal(self.bake(), expected))
            np.testing.assert_array_equal(self.bake(original=True), expected)
            self.assertEqual(D.dye_info("material")["used"], {"7": 65536})

    def test_will_of_galacta_trouser_dye_preserves_dark_diffuse_shading(self):
        mask = np.zeros((4, 4, 4), dtype=np.uint8)
        mask[:, :2, 3] = 36
        mask[:, 2:, 3] = 73
        self.images["mask"] = Image.fromarray(mask)
        self.images["diff"] = Image.new("RGB", (4, 4), (30, 36, 41))
        self.regions = {i: {"ColorA": [.24, .28, 1, 1]} for i in (1, 2)}
        material = "Characters/1022/1022102/Materials/MI_1022102_Body"
        # Keep the full material in the normal dye branch and sample the dark part of region 1.
        self.images["diff"].paste((114, 114, 114), (1, 0, 4, 4))
        generic = self.bake()
        gameplay = self.bake(material)
        lobby = self.bake(material.replace("/Materials/", "/Materials/Lobby/"), original=True)
        self.assertTrue((gameplay[0, 0] < generic[0, 0]).all())
        self.assertGreater(gameplay[0, 0, 2], gameplay[0, 0, 0])
        np.testing.assert_array_equal(gameplay[:, 16:], generic[:, 16:])
        np.testing.assert_array_equal(lobby, gameplay)

    def test_dinosaur_pyjama_lobby_applies_the_head_palette_to_the_same_region(self):
        self.images["diff"] = Image.new("RGB", (4, 4), (36, 34, 39))
        for skin, region, dye in (("1062300", 3, [.3, 1.06, 1.5, 1]),
                                  ("1062301", 6, [.525, .15, .6, 1])):
            mask = np.zeros((4, 4, 4), dtype=np.uint8)
            mask[:, :2, 3] = round(region * D.STEP)
            mask[:, 2:, 3] = round(D.STEP)
            self.images["mask"] = Image.fromarray(mask)
            self.regions = {region: {"ColorA": dye}, 1: {"ColorA": [1, .2, .1, 1]}}
            material = f"Characters/1062/{skin}/Material/MI_{skin}_Head"
            with self.subTest(skin=skin):
                D._PREPARED.clear()
                D._IMCACHE.clear()
                generic = self.bake()
                gameplay = self.bake(material)
                lobby = self.bake(material.replace("/Material/", "/Material/Lobby/"))
                self.assertGreater(int(lobby[0, 0, 2]), int(generic[0, 0, 2]) + 60)
                np.testing.assert_array_equal(lobby, gameplay)
                np.testing.assert_array_equal(lobby[:, 16:], generic[:, 16:])

    def test_jeff_dragon_chromas_normalise_only_the_primary_fur(self):
        mask = np.zeros((4, 4, 4), dtype=np.uint8)
        mask[:, :2, 3] = 36
        mask[:, 2:, 3] = 73
        self.images["mask"] = Image.fromarray(mask)
        self.images["diff"] = Image.new("RGB", (4, 4), (96, 25, 20))
        self.regions = {1: {"ColorA": [1.8, .242, .036, 1]}, 2: {"ColorA": [1, .2, .1, 1]}}
        for skin, dye in (("1047312", [1.8, .242, .036, 1]), ("1047313", [1.5, .263, .51, 1])):
            self.regions[1]["ColorA"] = dye
            generic = self.bake()
            for slot in ("01", "02", "03"):
                material = f"Characters/1047/{skin}/Materials/MI_{skin}_T_Equip_{slot}"
                with self.subTest(skin=skin, slot=slot):
                    gameplay = self.bake(material)
                    lobby = self.bake(material.replace("/Materials/", "/Materials/Lobby/"), original=True)
                    self.assertGreater(gameplay[0, 0, 0], generic[0, 0, 0] + 100)
                    np.testing.assert_array_equal(gameplay[:, 16:], generic[:, 16:])
                    np.testing.assert_array_equal(lobby, gameplay)

    def test_golden_panther_uses_lighter_shading_on_the_gold_regions(self):
        mask = np.zeros((4, 4, 4), dtype=np.uint8)
        mask[:, :2, 3] = 36
        mask[:, 2:, 3] = 73
        self.images["mask"] = Image.fromarray(mask)
        self.images["diff"] = Image.new("RGB", (4, 4), (35, 39, 37))
        self.regions = {1: {"ColorA": [5, 3.3, 1.2, 1]}, 2: {"ColorA": [6, 6, 6, 1]}}
        material = "Characters/1026/1026101/Materials/MI_1026101_Body"
        generic = self.bake()
        gameplay = self.bake(material)
        lobby = self.bake(material.replace("/Materials/", "/Materials/Lobby/"), original=True)
        self.assertGreater(gameplay[0, 0, 0], generic[0, 0, 0] + 45)
        self.assertGreater(gameplay[0, 0, 1], generic[0, 0, 1] + 35)
        np.testing.assert_array_equal(gameplay[:, 16:], generic[:, 16:])
        np.testing.assert_array_equal(lobby, gameplay)

    def test_cyclops_will_of_galacta_lifts_the_magenta_panels(self):
        mask = np.zeros((4, 4, 4), dtype=np.uint8)
        mask[:, 0, 3] = round(7 * D.STEP)
        mask[:, 1::2, 3] = round(4 * D.STEP)
        mask[:, 2, 3] = round(2 * D.STEP)
        self.images["mask"] = Image.fromarray(mask)
        self.images["diff"] = Image.new("RGB", (4, 4), (23, 56, 74))
        self.regions = {region: {"ColorA": [.68, .17, .91, 1], "ColorB": [.84, .42, 1, 1]}
                        for region in (2, 7)}
        self.regions[4] = {"ColorA": [.02, .13, .84, 1]}
        generic = self.bake()
        for slot, column in (("01", 0), ("02", 16)):
            with self.subTest(slot=slot):
                material = f"Characters/1063/1063102/Materials/MI_1063102_Equip_{slot}"
                gameplay = self.bake(material)
                lobby = self.bake(material.replace("/Materials/", "/Materials/Lobby/"), original=True)
                red, green, blue = (int(channel) for channel in gameplay[0, column])
                self.assertGreater(red, int(generic[0, column, 0]) + 60)
                self.assertGreater(red, green)
                self.assertGreater(blue, green)
                untouched = np.ones(32, dtype=bool)
                untouched[column:column + 8] = False
                np.testing.assert_array_equal(gameplay[:, untouched], generic[:, untouched])
                np.testing.assert_array_equal(lobby, gameplay)

    def test_scarlet_witch_lifts_only_the_selected_dark_costume_dyes(self):
        self.images["diff"] = Image.new("RGB", (4, 4), (23, 42, 62))
        panels = (("1038102", "01", 3, 6), ("1038102", "02", 3, 6),
                  ("1038102", "03", 3, 6), ("1038102", "04", 3, 6),
                  ("1038302", "01", 2, 1), ("1038303", "02", 4, 1),
                  ("1038504", "01", 2, 3), ("1038505", "03", 1, 4))
        for skin, slot, restored, unchanged in panels:
            with self.subTest(skin=skin, slot=slot):
                mask = np.zeros((4, 4, 4), dtype=np.uint8)
                mask[:, :2, 3] = round(restored * D.STEP)
                mask[:, 2:, 3] = round(unchanged * D.STEP)
                mask_name = f"mask-{restored}-{unchanged}"
                self.images[mask_name] = Image.fromarray(mask)
                self.regions = {
                    restored: {"ColorA": [.45, .09, .62, 1], "ColorB": [.45, .09, .62, 1]},
                    unchanged: {"ColorA": [.07, .38, 1, 1], "ColorB": [.07, .38, 1, 1]},
                }
                with patch.object(D, "dye_slots", return_value=(mask_name, "diff")):
                    generic = self.bake()
                    material = f"Characters/1038/{skin}/Materials/MI_{skin}_Equip_{slot}"
                    gameplay = self.bake(material)
                    self.assertGreater(int(gameplay[0, 0, 2]), int(generic[0, 0, 2]) + 60)
                    np.testing.assert_array_equal(gameplay[:, 16:], generic[:, 16:])
                    np.testing.assert_array_equal(
                        self.bake(material.replace("/Materials/", "/Materials/Lobby/"), original=True), gameplay
                    )

    def test_starlight_spark_coat_stays_yellow_without_lifting_the_dark_panels(self):
        self.images["diff"] = Image.new("RGB", (4, 4), (83, 52, 50))
        mask = np.zeros((4, 4, 4), dtype=np.uint8)
        mask[:, :2, 3] = round(3 * D.STEP)
        mask[:, 2:, 3] = round(5 * D.STEP)
        self.images["mask"] = Image.fromarray(mask)
        self.regions = {3: dict.fromkeys(("ColorA", "ColorB"), [1.4, .85466, .12991, 1]),
                        5: dict.fromkeys(("ColorA", "ColorB"), [.125, .10911, .11838, 1])}
        unchanged = self.bake("Characters/1064/1064005/Materials/MI_1064005_Equip_01")
        for form in ("", "Lobby/"):
            coat = self.bake(f"Characters/1064/1064006/Materials/{form}MI_1064006_Equip_01")
            self.assertGreater(int(coat[0, 0, 1]), 135)
            self.assertGreater(int(coat[0, 0, 0]), int(coat[0, 0, 1]))
            np.testing.assert_array_equal(coat[:, 16:], unchanged[:, 16:])

    def test_scarlet_snowdrop_cloth_keeps_its_dye_beside_hdr_trim(self):
        # Dark blue fabric, black trim and a separate lighter panel share each atlas.
        self.images["diff"] = Image.new("RGB", (4, 4), (26, 48, 85))
        mask = np.zeros((4, 4, 4), dtype=np.uint8)
        mask[:, :, 3] = [round(i * D.STEP) for i in (1, 6, 2, 7)]
        self.images["mask"] = Image.fromarray(mask)
        self.regions = {i: {"ColorA": rgba, "ColorB": rgba} for i, rgba in (
            (1, [.4375, .02051, .08927, 1]), (6, [.84896, .04422, .16842, 1]),
            (2, [3, 1.53126, 2.33425, 1]), (7, [4, .41716, .9364, 1]))}
        other = self.bake("Characters/1050/1050004/Material/MI_1050004_Equip_01")
        np.testing.assert_array_equal(other, self.bake())
        for slot, width in (("01", 8), ("02", 16)):
            for form in ("", "Lobby/"):
                material = f"Characters/1050/1050005/Material/{form}MI_1050005_Equip_{slot}"
                with self.subTest(material=material):
                    cloth = self.bake(material)
                    self.assertGreater(int(cloth[:, :width, 0].min()), 110)
                    np.testing.assert_array_equal(cloth[:, width:], other[:, width:])
                    np.testing.assert_array_equal(self.bake(material, original=True), cloth)
                    edit = {1: {"ColorA": [0, 1, 0, 1], "ColorB": [0, 1, 0, 1]}}
                    self.assertGreater(int(self.bake(material, overrides=edit)[0, 0, 1]), 140)

    def test_hood_cape_chromas_restore_the_cloth_regions_in_both_forms(self):
        region_ids = (1, 2, 5, 6)
        mask = np.zeros((4, 4, 4), dtype=np.uint8)
        mask[..., 3] = [round(region * D.STEP) for region in region_ids]
        self.images["mask"] = Image.fromarray(mask)
        self.images["diff"] = Image.new("RGB", (4, 4), (67, 33, 28))
        self.regions = {region: {"ColorA": [.32, .2, .6, 1]} for region in region_ids}
        ordinary = self.bake()
        for skin, slot, bright in (("1066100", "05", {1}), ("1066101", "04", {5, 6}), ("1066101", "05", {5, 6})):
            with self.subTest(skin=skin, slot=slot):
                source = f"Characters/1066/{skin}/Materials/MI_{skin}_Equip_{slot}"
                gameplay = self.bake(source)
                lobby = self.bake(source.replace("/Materials/", "/Materials/Lobby/"), original=True)
                for index, region in enumerate(region_ids):
                    if region in bright:
                        self.assertGreater(int(gameplay[0, 8 * index, 2]), int(ordinary[0, 8 * index, 2]) + 60)
                    else:
                        np.testing.assert_array_equal(gameplay[:, 8 * index:8 * (index + 1)], ordinary[:, 8 * index:8 * (index + 1)])
                np.testing.assert_array_equal(lobby, gameplay)

    def test_sublime_master_restores_neutral_suit_regions_in_both_forms(self):
        self.images['diff'] = Image.new('RGB', (4, 4), (105, 38, 45))
        self.images['diff'].paste((129, 56, 65), (0, 2, 4, 4))
        red = np.asarray(self.images['diff'].resize((32, 32), Image.BILINEAR))
        cases = (
            ('Body', 2, {'ColorA': [1, 1, 1, 1], 'ColorB': [1, 1, 1, 1]}),
            ('Equip_01', 5, {'HSV': [.06597, .06597, .06597, 0]}),
            ('Equip_02', 4, {'HSV': [.0625, .0625, .0625, 0]}),
        )
        for slot, region, dye in cases:
            with self.subTest(slot=slot):
                mask = np.zeros((4, 4, 4), dtype=np.uint8)
                mask[:, :2, 3] = round(region * D.STEP)
                mask_name = f'mask-{region}'
                self.images[mask_name] = Image.fromarray(mask)
                self.regions = {region: dye}
                material = f'Characters/1037/1037005/Materials/MI_1037005_{slot}'
                with patch.object(D, 'dye_slots', return_value=(mask_name, 'diff')):
                    gameplay = self.bake(material)
                    lobby = self.bake(material.replace('/Materials/', '/Materials/Lobby/'), original=True)
                    self.assertGreater(int(gameplay[0, 0, 0]), 150)
                    self.assertGreater(int(gameplay[-1, 0, 0]), int(gameplay[0, 0, 0]))
                    np.testing.assert_array_equal(gameplay[:, :16, 0], gameplay[:, :16, 1])
                    np.testing.assert_array_equal(gameplay[:, :16, 1], gameplay[:, :16, 2])
                    np.testing.assert_array_equal(gameplay[:, 16:], red[:, 16:])
                    np.testing.assert_array_equal(lobby, gameplay)
                    if 'HSV' in dye:
                        edited = self.bake(material, overrides={region: {'ColorA': [0, .8, 0, 1]}})
                        self.assertGreater(int(edited[0, 0, 1]), int(edited[0, 0, 0]))

    def test_sublime_herald_lifts_its_armour_regions_in_both_forms(self):
        self.images['diff'] = Image.new('RGB', (4, 4), (42, 35, 52))
        for slot, silver_region in (('01', 3), ('02_FX02', 2), ('03', 1)):
            with self.subTest(slot=slot):
                mask = np.zeros((4, 4, 4), dtype=np.uint8)
                mask[:, :2, 3] = round(silver_region * D.STEP)
                mask_name = f'mask-{silver_region}'
                self.images[mask_name] = Image.fromarray(mask)
                self.regions = {silver_region: {'ColorA': [.58, .62, .66, 1]}}
                material = f'Characters/1039/1039007/Materials/MI_1039007_Equip_{slot}'
                with patch.object(D, 'dye_slots', return_value=(mask_name, 'diff')):
                    ordinary = self.bake()
                    gameplay = self.bake(material)
                    lobby = self.bake(material.replace('/Materials/', '/Materials/Lobby/'), original=True)
                self.assertGreater(int(gameplay[0, 0, 2]), int(ordinary[0, 0, 2]) + 100)
                np.testing.assert_array_equal(gameplay[:, 16:], ordinary[:, 16:])
                np.testing.assert_array_equal(lobby, gameplay)

    def test_sublime_master_ring_keeps_its_gold_and_green_mask_regions(self):
        mask = np.zeros((4, 4, 4), dtype=np.uint8)
        mask[:, :2, 3] = round(D.STEP)
        mask[:, 2:, 3] = round(3 * D.STEP)
        self.images['mask'] = Image.fromarray(mask)
        self.images['diff'] = Image.new('RGB', (4, 4), (51, 42, 73))
        self.regions = {1: {'ColorA': [.16827, .81485, .12214, 1]},
                        3: {'ColorA': [.74479, .52614, .05431, 1]}}
        ordinary = self.bake()
        result = self.bake('Characters/1037/1037005/Weapons/Ring/Materials/MI_1037005_Ring_Weapon')
        self.assertGreater(int(result[0, 0, 1]), int(ordinary[0, 0, 1]) + 80)
        self.assertGreater(int(result[0, 0, 1]), int(result[0, 0, 0]))
        self.assertGreater(int(result[0, 24, 0]), int(ordinary[0, 24, 0]) + 80)
        self.assertGreater(int(result[0, 24, 0]), int(result[0, 24, 1]))
        self.assertGreater(int(result[0, 24, 1]), int(result[0, 24, 2]))

    def test_deadpool_spirit_squad_lifts_only_the_blue_undersuit_region(self):
        mask = np.zeros((4, 4, 4), dtype=np.uint8)
        mask[:, :2, 3] = round(2 * D.STEP)
        mask[:, 2:, 3] = round(3 * D.STEP)
        self.images['mask'] = Image.fromarray(mask)
        self.images['diff'] = Image.new('RGB', (4, 4), (31, 23, 26))
        self.regions = {2: {'ColorA': [.075, .27, .72, 1]}, 3: {'ColorA': [.3, .4, .5, 1]}}
        generic = self.bake()
        for slot in ('01', '02', '04', '05'):
            with self.subTest(slot=slot):
                material = f'Characters/1057/1057800/Materials/MI_1057800_Equip_{slot}'
                gameplay = self.bake(material)
                lobby = self.bake(material.replace('/Materials/', '/Materials/Lobby/'), original=True)
                red, green, blue = map(int, gameplay[0, 0])
                self.assertGreater(blue, int(generic[0, 0, 2]) + 70)
                self.assertGreater(blue, green)
                self.assertGreater(green, red)
                np.testing.assert_array_equal(gameplay[:, 16:], generic[:, 16:])
                np.testing.assert_array_equal(lobby, gameplay)

    def test_astral_wanderer_lifts_blue_fabric_and_preserves_cape_gradient(self):
        mask = np.zeros((4, 4, 4), dtype=np.uint8)
        mask[:, :2, 3] = round(3 * D.STEP)
        mask[:, 2:, 3] = round(4 * D.STEP)
        self.images['mask'] = Image.fromarray(mask)
        self.images['diff'] = Image.new('RGB', (4, 4), (60, 64, 72))
        self.images['diff'].paste((99, 109, 123), (0, 2, 4, 4))
        self.regions = {3: {'ColorA': [.02, .33, .79, 1]}, 4: {'ColorA': [1.1, 1.5, 2.2, 1]}}
        ordinary = self.bake()
        material = 'Characters/1018/1018101/Materials/MI_1018101_Equip_03'
        gameplay = self.bake(material)
        lobby = self.bake(material.replace('/Materials/', '/Materials/Lobby/'), original=True)
        self.assertGreater(int(gameplay[0, 0, 2]), int(ordinary[0, 0, 2]) + 10)
        self.assertGreater(int(gameplay[-1, 0, 2]), int(gameplay[0, 0, 2]))
        self.assertGreater(int(gameplay[0, 0, 2]), int(gameplay[0, 0, 1]))
        np.testing.assert_array_equal(gameplay[:, 16:], ordinary[:, 16:])
        np.testing.assert_array_equal(lobby, gameplay)

    def test_dagger_crystal_bodice_preserves_each_costumes_colour(self):
        mask = np.zeros((4, 4, 4), dtype=np.uint8)
        mask[:, :2, 3] = 109
        mask[:, 2:, 3] = 182
        self.images["mask"] = Image.fromarray(mask)
        self.images["diff"] = Image.new("RGB", (4, 4), (150, 102, 44))
        self.images["diff"].paste((225, 210, 223), (2, 0, 4, 4))
        for skin, colour, channel in (("1025004", [.05, .21, .12, 1], 1), ("1025005", [.10, .03, .03, 1], 0)):
            with self.subTest(skin=skin):
                self.regions = {3: {"ColorA": colour}, 5: {"ColorA": [2.5, 2.5, 2.5, 1]}}
                generic = self.bake()
                result = self.bake(f"Characters/1025/{skin}/Materials/10250/MI_{skin}_10250_Equip_01")
                self.assertEqual(int(np.argmax(result[0, 0])), channel)
                self.assertGreater(int(result[0, 0, channel]), int(generic[0, 0, channel]) + 50)
                np.testing.assert_array_equal(result[:, 16:], generic[:, 16:])

    def test_corporate_cruncher_brightens_silver_torso_legs_and_tail_regions(self):
        mask = np.zeros((4, 4, 4), dtype=np.uint8)
        mask[:, :, 3] = (73, 109, 255, 255)
        self.images['mask'] = Image.fromarray(mask)
        self.images['diff'] = Image.new('RGB', (4, 4), (85, 37, 39))
        self.regions = {2: {'ColorA': [.9, 1, .97, 1]}, 3: {'ColorA': [.39, .49, .56, 1]},
                        7: {'ColorA': [.22, 1.51, 1.8, 1]}}
        generic = self.bake()
        for slot in ('01', '02', '03'):
            with self.subTest(slot=slot):
                surface = self.bake(f'Characters/1062/1062101/Materials/MI_1062101_Equip_{slot}')
                self.assertGreater(int(surface[0, 0, 1]), int(generic[0, 0, 1]) + 100)
                if slot == '02':
                    np.testing.assert_array_equal(surface[:, 8:16], generic[:, 8:16])
                else:
                    self.assertGreater(int(surface[0, 12, 1]), int(generic[0, 12, 1]) + 75)
                np.testing.assert_array_equal(surface[:, 16:], generic[:, 16:])

    def test_dagger_glass_brightens_white_trim_without_changing_the_coloured_crystals(self):
        mask = np.zeros((4, 4, 4), dtype=np.uint8)
        mask[:, :2, 3] = 182
        mask[:, 2:, 3] = 36
        self.images["mask"] = Image.fromarray(mask)
        self.images["diff"] = Image.new("RGB", (4, 4), (150, 146, 150))
        self.regions = {5: {"ColorA": [.63, .53, .45, 1]}, 1: {"ColorA": [.23, .79, .25, 1]}}
        generic = self.bake()
        tinted = self.bake("Characters/1025/1025004/Materials/10250/MI_1025004_10250_Equip_03_01")
        self.assertGreater(int(tinted[0, 0, 2]), int(generic[0, 0, 2]) + 50)
        np.testing.assert_array_equal(tinted[:, 16:], generic[:, 16:])

    def test_deadpool_jersey_bakes_the_authored_centred_logo_in_both_forms(self):
        background = (45, 62, 81)
        self.images['diff'] = Image.new('RGB', (16, 16), background)
        self.images['logo'] = Image.new('RGBA', (8, 8))
        self.images['logo'].paste((255, 255, 255, 255), (2, 2, 6, 6))
        self.regions = {}
        material = 'Characters/1057/1057102/Materials/MI_1057102_Equip_07'
        authored = {'textures': {'DyeingLogo1': 'logo'}, 'colors': [
            {'name': 'DyeingLogo1_UVScaleOffet', 'rgba': [4, 4, -1, 1]},
            {'name': 'DyeingLogo1_Color', 'rgba': [.25, 1, 0, 1]},
        ]}
        with (patch.object(D.M, 'read_material', return_value=authored),
              patch.object(D.M, 'read_material_original', return_value=authored)):
            for path in (material, material.replace('1057102', '1057800')):
                with self.subTest(material=path):
                    gameplay = self.bake(path)
                    lobby = self.bake(path.replace('/Materials/', '/Materials/Lobby/'), original=True)
                    undyed = self.bake(path, dye_off=True)
                    self.assertEqual(tuple(gameplay[8, 24]), (136, 255, 0))
                    self.assertEqual(tuple(gameplay[24, 8]), background)
                    self.assertEqual(tuple(gameplay[8, 20]), background)
                    np.testing.assert_array_equal(lobby, gameplay)
                    np.testing.assert_array_equal(undyed, np.broadcast_to(background, undyed.shape))

    def test_edited_png_stamp_includes_subsecond_changes(self):
        png = self.root / "edited.png"
        png.write_bytes(b"one")
        with patch.object(D, "edited_png", side_effect=lambda gr: str(png) if gr == "diff" else None):
            self.bake()
            stamp = png.stat().st_mtime_ns
            os.utime(png, ns=(stamp, stamp + 1_000_000))
            self.bake()
        self.assertEqual(self.prepare.call_count, 2)
        self.assertEqual(self.decode.call_count, 3)
        self.assertEqual(len(D._PREPARED), 1)

    def test_custom_texture_change_and_removal_invalidate_without_affecting_original(self):
        original = self.bake(original=True)
        png = self.root / "custom.png"
        Image.new("RGB", (8, 8), (40, 80, 120)).save(png)
        self.custom.side_effect = lambda gr, slot: str(png) if slot == D.DIFF_SLOT else None
        custom = self.bake()
        self.assertFalse(np.array_equal(original, custom))
        stamp = png.stat().st_mtime_ns
        Image.new("RGB", (8, 8), (160, 100, 200)).save(png)
        os.utime(png, ns=(stamp, stamp + 1_000_000))
        changed = self.bake()
        self.assertFalse(np.array_equal(custom, changed))
        np.testing.assert_array_equal(original, self.bake(original=True))
        self.custom.side_effect = None
        np.testing.assert_array_equal(original, self.bake())
        self.assertEqual(self.prepare.call_count, 4)

    def test_cache_evicts_old_materials(self):
        for i in range(7):
            self.bake(str(i))
        self.assertEqual(len(D._PREPARED), 4)
        self.assertEqual([k[0] for k in D._PREPARED], ["3", "4", "5", "6"])

    def test_full_decoded_texture_cache_evicts_the_least_recently_used_source(self):
        self.images["new"] = Image.new("RGB", (8, 8), (10, 20, 30))
        with patch.object(D, "_IMCACHE_LIMIT", 2):
            for name in ("mask", "diff", "mask", "new", "mask"):
                self.assertIs(D._tex_image(name), self.images[name])
            self.assertEqual(self.decode.call_count, 3)
            self.assertIs(D._tex_image("diff"), self.images["diff"])
            self.assertEqual(self.decode.call_count, 4)

    def test_concurrent_bakes_share_preparation(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: D._prepared_arrays("material", "mask", "diff", 32, False), range(4)))
        self.prepare.assert_called_once()
        self.assertEqual(self.decode.call_count, 2)
        self.assertTrue(all(pair is results[0] for pair in results))

    def test_fast_encoding_only_when_requested_and_same_pixels(self):
        save = Image.Image.save
        with patch.object(Image.Image, "save", autospec=True, side_effect=save) as writer:
            normal = self.bake()
            self.assertNotIn("compress_level", writer.call_args.kwargs)
            fast = self.bake(fast_png=True)
            self.assertEqual(writer.call_args.kwargs["compress_level"], 1)
        np.testing.assert_array_equal(normal, fast)
        np.testing.assert_array_equal(self.bake(dye_off=True), np.asarray(self.images["diff"].resize((32, 32), Image.BILINEAR)))


if __name__ == "__main__":
    unittest.main()
