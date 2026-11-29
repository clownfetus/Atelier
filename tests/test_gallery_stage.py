import unittest

from atelier.handlers.gallery_stage import lobby_environment, theme_assets, stage_recipe


THEME = 'UI/Materials/HeroDetail/2014/2014001/'
HERO = THEME + 'Logo/1033/'


class GalleryStageTests(unittest.TestCase):
    def test_legendary_stage_requires_its_authored_base_plate(self):
        base = 'Environment/Lobby/2048/2048001405/Texture/T_2048001405_Tex_14'
        self.assertEqual(lobby_environment('1059503', lambda _: False), {})
        result = lobby_environment('1059503', lambda path: path in (base, base.removesuffix('Tex_14') + 'BG_6'))
        self.assertEqual(result['level'], 'Maps/Lobby/2048/Lobby_2048001405')
        self.assertEqual(result['environment'][0]['texture'], base)
        self.assertEqual(len(result['environment']), 2)
        self.assertEqual(lobby_environment('1059502', lambda _: True), {})

    def test_costume_overrides_hero_emblem_and_keeps_its_own_theme(self):
        paths = [THEME + 'MI_Background_2014001401.uasset', THEME + 'MI_Floor_2014001401.uasset',
                 HERO + 'MI_MeshMat_2014001401_1033logo.uasset', HERO + 'MI_MeshMat_20141033503logo.uasset',
                 HERO + 'MI_MeshMat_20141033503bg.uasset', HERO + 'MI_MeshMat_20141033503logo1.uasset']
        selected = theme_assets('1033503', reversed(paths))
        self.assertEqual(selected['emblem'], HERO + 'MI_MeshMat_20141033503logo')
        self.assertEqual(selected['art'], HERO + 'MI_MeshMat_20141033503bg')
        self.assertEqual(selected['floor'], THEME + 'MI_Floor_2014001401')
        self.assertEqual(theme_assets('1033999', paths)['emblem'], HERO + 'MI_MeshMat_2014001401_1033logo')
        self.assertNotIn('emblem', theme_assets('1099999', paths))
        art_only = HERO + 'MI_MeshMat_20141033504bg'
        partial = theme_assets('1033504', [*paths, art_only + '.uasset'])
        self.assertEqual(partial['art'], art_only)
        self.assertEqual(partial['emblem'], HERO + 'MI_MeshMat_2014001401_1033logo')

    def test_cooked_materials_supply_palette_packed_mask_and_floor(self):
        materials = {
            'wall': {'colors': [{'name': 'Base_Color_Up', 'rgba': [.25, .25, .25, 1]}]},
            'floor': {'colors': [{'name': 'Color', 'rgba': [.03, .03, .03, 1]}],
                      'textures': {'Base01Tex': 'UI/Texture/FloorMask'},
                      'scalars': [{'name': 'Base01_Opacity', 'value': .05}]},
            'mark': {'colors': [{'name': 'Color', 'rgba': [.02, .04, .08, 1]}],
                     'textures': {'BaseTex': 'UI/Texture/PackedMark', 'Mask': 'UI/Texture/PackedMark'}},
        }
        stage = stage_recipe({'background': 'wall', 'floor': 'floor', 'emblem': 'mark'}, materials.__getitem__)
        self.assertEqual(stage['top'], '#898989')
        self.assertEqual(stage['emblem']['texture'], 'UI/Texture/PackedMark')
        self.assertEqual(stage['emblem']['channel'], 'red')
        self.assertEqual(stage['floor']['opacity'], .05)

    def test_common_gallery_uses_hero_silhouette_when_no_costume_override_exists(self):
        root = 'UI/Materials/HeroDetail/'
        silhouette = root + 'MI_Herodetail_Character_1068'
        assets = theme_assets('1068001', [silhouette + '.uasset', root + 'MI_Herodetail_BG.uasset'])
        self.assertEqual(assets['background'], root + 'MI_Herodetail_BG')
        self.assertEqual(assets['emblem'], silhouette)
        stage = stage_recipe(assets, lambda path: {'textures': {'MaskTex': 'Silhouette', 'MainTex': 'Theme'}}
                             if path == silhouette else {'colors': [{'name': 'ColorA', 'rgba': [.25, .25, .25, 1]}]})
        self.assertEqual(stage['emblem']['texture'], 'Silhouette')
        self.assertEqual(stage['art']['texture'], 'Theme')


if __name__ == '__main__':
    unittest.main()
