# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Eye colour layers and inherited opacity use generated images and isolated data."""
import atexit
import copy
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.parse import urlencode
from wsgiref.util import setup_testing_defaults

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
temporary = tempfile.TemporaryDirectory(prefix='atelier-material-preview-')
os.environ['ATELIER_DATA_DIR'] = temporary.name
from atelier.handlers.material_preview import (
    effect_surface, eye_emission, eye_emissive_mask, eye_image, eye_layers, eye_material, inherited_opacity, preview_surface,
    luna_split_eye_textures, split_eye_image, standing_body_surface,
)
from atelier.web import routes as R


def cleanup():
    R.shutdown(5)
    temporary.cleanup()


atexit.register(cleanup)


class Surface(unittest.TestCase):
    def setUp(self):
        self.child = {'colors': [], 'scalars': [], 'surface': {
            'parent': 'MI_EyeHighlight', 'blend_mode': 'BLEND_Translucent', 'opacity': 1, 'two_sided': True}}
        self.parent = {'scalars': [{'name': 'Opacity', 'value': 0}], 'surface': {'opacity': 0}}

    def test_missing_child_opacity_inherits_zero_without_adding_editable_parameters(self):
        before = copy.deepcopy(self.child)
        result = inherited_opacity(self.child, lambda path: self.parent, lambda name: ['Common/MI_EyeHighlight'])
        self.assertEqual(result['surface']['opacity'], 0)
        self.assertTrue(result['surface']['two_sided'])
        self.assertEqual(result['surface']['opacity_source'], 'Common/MI_EyeHighlight')
        self.assertEqual(result['scalars'], [])
        self.assertEqual(self.child, before)

    def test_explicit_child_opacity_takes_precedence(self):
        self.child['scalars'] = [{'name': 'Opacity', 'value': .5}]
        self.child['surface']['opacity'] = .5
        read = Mock(side_effect=AssertionError('Parent must not override explicit opacity'))
        self.assertEqual(inherited_opacity(self.child, read, lambda _: [])['surface']['opacity'], .5)

    def test_exact_parent_reference_wins_over_duplicate_names(self):
        self.child['surface']['parent_path'] = 'Correct/MI_EyeHighlight'
        read = Mock(return_value=self.parent)
        result = inherited_opacity(self.child, read, lambda _: ['Correct/MI_EyeHighlight', 'Wrong/MI_EyeHighlight'])
        self.assertEqual(result['surface']['opacity'], 0)
        read.assert_called_once_with('Correct/MI_EyeHighlight')

    def test_ambiguous_parent_does_not_guess_a_material(self):
        read = Mock(side_effect=AssertionError('Ambiguous parent must not be loaded'))
        self.assertEqual(inherited_opacity(self.child, read, lambda _: ['A/MI_EyeHighlight', 'B/MI_EyeHighlight']), self.child)

    def test_parent_chain_is_bounded_and_cycles_fail(self):
        child = copy.deepcopy(self.child)
        with self.assertRaisesRegex(ValueError, 'recursive'):
            inherited_opacity(child, lambda _: child, lambda _: ['Common/MI_EyeHighlight'])

    def test_viewport_resolves_effective_material_defaults_without_making_them_editable(self):
        child = {'colors': [{'name': 'BaseTint', 'rgba': [1, .5, .5, 1]}],
                 'textures': {'basecolor': 'Costume/Colour'},
                 'surface': {'parent': 'MI_Costume', 'parent_path': 'Costume/MI_Costume', 'two_sided': True}}
        parents = {'Costume/MI_Costume': {'colors': [{'name': 'basetint', 'rgba': [1, 1, 1, 1]},
                                                   {'name': 'MC_Shade_0', 'rgba': [.8, .8, .8, .7]}],
                                         'surface': {'parent': 'MI_Common', 'parent_path': 'Common/MI_Common'}},
                   'Common/MI_Common': {'scalars': [{'name': 'NormalIntensity', 'value': .45}],
                                        'textures': {'BaseColor': 'Common/Colour', 'Normal': 'Common/Normal'},
                                        'texture_classes': {'Normal': 'Texture2D'},
                                        'surface': {'parent': 'M_Common_Skin'}}}
        with patch.object(R, 'read_material', side_effect=lambda path, **_: parents[path]):
            result = R._preview_surface(child)
        self.assertEqual(result['surface']['shader_master'], 'M_Common_Skin')
        self.assertEqual(result['colors'], child['colors'])
        self.assertEqual(result['inherited_colors'], [{'name': 'MC_Shade_0', 'rgba': [.8, .8, .8, .7]}])
        self.assertEqual(result['inherited_scalars'], [{'name': 'NormalIntensity', 'value': .45}])
        self.assertEqual(result['textures'], {'basecolor': 'Costume/Colour', 'Normal': 'Common/Normal'})
        self.assertEqual(result['inherited_textures'], {'Normal': 'Common/MI_Common'})
        self.assertEqual(result['texture_classes'], {'Normal': 'Texture2D'})
        self.assertEqual(child['textures'], {'basecolor': 'Costume/Colour'})


class Eyes(unittest.TestCase):
    def test_pupil_shift_moves_the_pupil_within_the_authored_iris(self):
        iris = Image.new('RGB', (64, 64), 'purple')
        ImageDraw.Draw(iris).ellipse((27, 27, 37, 37), fill='black')
        sclera = Image.new('RGB', (32, 32), 'white')
        colours = {'scalars': [{'name': 'IrisUVRadius', 'value': .25}, {'name': 'PupilShiftY', 'value': -.5}]}
        image = eye_image(iris, sclera, colours, 64)
        self.assertEqual(image.getpixel((32, 24)), (0, 0, 0))
        self.assertEqual(image.getpixel((32, 32)), (128, 0, 128))
        self.assertEqual(image.getpixel((32, 12)), (255, 255, 255))

    def test_iris_radius_preserves_coloured_centre_and_tinted_sclera(self):
        params = {'scalars': [{'name': 'IrisUVRadius', 'value': .15}],
                  'colors': [{'name': 'ScleraTint', 'rgba': [0, 1, 0, 1]}]}
        image = eye_image(Image.new('RGB', (16, 32), 'red'), Image.new('RGB', (32, 16), 'white'), params, 64)
        self.assertEqual(image.getpixel((32, 32)), (255, 0, 0))
        self.assertEqual(image.getpixel((0, 0)), (0, 255, 0))
        red = sum(image.getpixel((x, y)) == (255, 0, 0) for y in range(64) for x in range(64))
        self.assertGreater(red, 200)
        self.assertLess(red, 400)

    def test_disabled_iris_and_zero_brightness_stay_disabled(self):
        iris, sclera = Image.new('RGB', (8, 8), 'red'), Image.new('RGB', (8, 8), 'white')
        self.assertEqual(eye_image(iris, sclera, {'scalars': [{'name': 'IrisUVRadius', 'value': 0}]}, 32).getpixel((16, 16)), (255, 255, 255))
        self.assertEqual(eye_image(iris, sclera, {'scalars': [{'name': 'IrisBrightness', 'value': 0}]}, 32).getpixel((16, 16)), (0, 0, 0))
        with self.assertRaises(ValueError):
            eye_image(iris, sclera, {'scalars': [{'name': 'IrisUVRadius', 'value': float('nan')}]})

    def test_luna_split_eye_preview_preserves_both_irises_and_the_mouth_tile(self):
        material = "Characters/1031/1031314/Materials/MI_1031314_Eyes_01"
        params = {'surface': {'parent': 'M_Common_DifferentEye_Opt'}, 'textures': {
            'IrisBaseColorLeft': 'left', 'IrisBaseColorRight': 'right', 'ScleraBaseColor': 'sclera'}}
        textures = luna_split_eye_textures(params, material)
        self.assertEqual(list(textures.values())[:3], ['left', 'right', 'sclera'])
        self.assertTrue(textures['ToothBaseColor'].endswith('T_Common_Tooth_D_02'))
        self.assertNotIn('ToothBaseColor', params['textures'])
        self.assertEqual(luna_split_eye_textures(params, 'Characters/1047/1047001/Materials/MI_1047001_Eyes_01'), {})
        images = [Image.new('RGB', (32, 32), colour) for colour in ('red', 'blue', 'white', 'pink')]
        atlas = split_eye_image(*images, params, size=32)
        self.assertEqual(atlas.size, (96, 32))
        self.assertEqual([atlas.getpixel((x, 16)) for x in (16, 48, 80)],
                         [(255, 0, 0), (0, 0, 255), (255, 192, 203)])

    def test_detection_requires_both_eye_layers_and_preserves_ordinary_albedo(self):
        textures = {'IrisBaseColor': 'Iris', 'ScleraBaseColor': 'Sclera'}
        self.assertTrue(eye_material({'textures': textures}))
        self.assertFalse(eye_material({'textures': {'IrisBaseColor': 'Iris'}}))
        self.assertFalse(eye_material({'textures': {**textures, 'BaseColor': 'Explicit'}}))

    def test_iris_emission_requires_shared_authored_inputs_and_no_emissive_texture(self):
        params = {
            'surface': {'parent': 'M_Common_Eye_Opt', 'parent_path': 'Characters/Common/Materials/M_Common_Eye_Opt'},
            'textures': {'IrisBaseColor': 'Iris', 'ScleraBaseColor': 'Sclera'},
            'colors': [{'name': 'EmissiveColor', 'rgba': [0, .76667, 1, 0]}],
            'inherited_scalars': [{'name': 'EmissiveStrength', 'value': 70.58184}],
        }
        self.assertTrue(eye_emission(params))
        self.assertFalse(eye_emission({**params, 'scalars': [{'name': 'EmissiveStrength', 'value': 0}]}))
        self.assertFalse(eye_emission({**params, 'colors': [{'name': 'EmissiveColor', 'rgba': [0, 0, 0, 1]}]}))
        self.assertFalse(eye_emission({**params, 'textures': {**params['textures'], 'EmissiveMap': 'Authored'}}))
        self.assertFalse(eye_emission({**params, 'textures': {**params['textures'], 'IrisBaseColorLeft': 'LeftEye'}}))
        self.assertFalse(eye_emission({**params, 'surface': {**params['surface'], 'parent_path': 'Other/M_Common_Eye_Opt'}}))

    def test_iris_emissive_mask_uses_the_diffuse_disc_and_black_edges(self):
        params = {'scalars': [{'name': 'IrisUVRadius', 'value': .23}, {'name': 'IrisBorderWidth', 'value': .05}]}
        iris = Image.new('RGB', (8, 8), 'white')
        sclera = Image.new('RGB', (8, 8), 'black')
        mask = eye_emissive_mask(params, 64)
        diffuse = eye_image(iris, sclera, params, 64)
        self.assertEqual(mask.getpixel((32, 32)), 255)
        self.assertEqual(mask.getpixel((4, 32)), 0)
        self.assertTrue(0 < mask.getpixel((46, 32)) < 255)
        for y in range(64):
            self.assertEqual(mask.getpixel((0, y)), 0)
            self.assertEqual(mask.getpixel((63, y)), 0)
            for x in range(64):
                self.assertEqual(mask.getpixel((x, y)) > 0, diffuse.getpixel((x, y))[0] > 0)

    def test_missing_eye_layers_use_exact_shared_defaults_without_changing_authored_inputs(self):
        params = {'surface': {'parent': 'M_Common_Eye_Opt'}, 'textures': {'IrisBaseColor': 'Custom/Iris'}}
        before = copy.deepcopy(params)
        result = eye_layers(params, lambda name: ['Characters/OtherSkin/Textures/' + name, 'Characters/Common/Textures/Eyes/' + name])
        self.assertEqual(result['textures'], {'IrisBaseColor': 'Custom/Iris', 'ScleraBaseColor': 'Characters/Common/Textures/Eyes/T_EyeSclera_D'})
        self.assertEqual(result['eye_defaults'], ['ScleraBaseColor'])
        self.assertTrue(eye_material(result))
        self.assertEqual(params, before)
        self.assertEqual(eye_layers(params, lambda name: ['Other/' + name]), params)
        shadow = {'surface': {'parent': 'M_Common_FakeEyeShadow'}}
        read = Mock(side_effect=AssertionError('Eye shadow is not an iris material'))
        self.assertEqual(eye_layers(shadow, read), shadow)


class Effects(unittest.TestCase):
    def test_iron_man_standing_arms_keep_their_authored_materials(self):
        specs = (
            ('1034001', '', '1034001', '06'),
            ('1034001', '_Lobby', '1034001', '06'),
            ('1034100', '', '1034100', '06'),
            ('1034001', '_Lobby', '1034100', '06'),
            ('1034500', '', '1034500', '04'),
        )
        master = 'Characters/1034/1034001/Materials/M_1034001_Weapon'
        for body, form, skin, slot in specs:
            with self.subTest(body=body, form=form, skin=skin):
                mesh = f'Characters/1034/{body}/Meshes/SK_1034_{body}{form}'
                material_dir = 'Materials/Lobby' if form else 'Materials'
                material = f'Characters/1034/{skin}/{material_dir}/MI_{skin}_Equip_{slot}'
                params = {'game_rel': material,
                          'surface': {'blend_mode': 'BLEND_Masked', 'opacity': 1, 'parent_path': master},
                          'scalars': [{'name': 'DissolveProcess', 'value': 1}]}
                self.assertIs(standing_body_surface(params, mesh), params)
        shell = {**params, 'game_rel': 'Characters/1034/1034501/Weapons/EnergyBeamEmitter/Materials/MI_1034501_EnergyBeamEmitter_Weapon_03'}
        body = 'Characters/1034/1034501/Meshes/SK_1034_1034501'
        self.assertIs(standing_body_surface(shell, body)['preview_ability_weapon'], True)
        cuffs = {**params, 'game_rel': 'Characters/1034/1034500/Materials/Lobby/MI_1034500_Equip_03'}
        self.assertIs(standing_body_surface(cuffs, 'Characters/1034/1034500/Meshes/SK_1034_1034500_Lobby'), cuffs)

    def test_arctic_armour_ice_panels_follow_their_ability_weapons(self):
        body = 'Characters/1034/1034003/Meshes/SK_1034_1034003'
        master = 'Characters/1034/1034CommonMaterial/M_1034003_Weapon01'
        for skin in ('1034003', '1034005', '1034006'):
            for piece, suffix in (('EnergyBeamEmitter', 'Weapon_02'), ('FloatingGun', 'Ice_02')):
                with self.subTest(skin=skin, piece=piece):
                    path = f'Characters/1034/{skin}/Weapons/{piece}/Materials/MI_{skin}_{piece}_{suffix}'
                    params = {'game_rel': path, 'slot_name': f'MI_WP_1034003_{piece}_01',
                              'slot_index': 12, 'surface': {'blend_mode': 'BLEND_Masked', 'parent_path': master},
                              'scalars': [{'name': 'DissolveProcess' if skin == '1034003' else 'Opacity', 'value': 1}]}
                    self.assertTrue(standing_body_surface(params, body).get('preview_ability_weapon'))
                    self.assertIs(standing_body_surface(params, body + '_Lobby'), params)
                    for change in ({'shared_slots': [12, 14]}, {'slot_name': 'MI_1034003_Equip_01'},
                                   {'game_rel': path.replace('/Weapons/', '/Effects/')},
                                   {'surface': {'blend_mode': 'BLEND_Masked', 'parent_path': 'M_Other'}}):
                        unrelated = {**params, **change}
                        self.assertIs(standing_body_surface(unrelated, body), unrelated)

    def test_iron_man_lobby_hides_the_cooked_placeholders(self):
        mesh = 'Characters/1034/1034001/Meshes/SK_1034_1034001_Lobby'
        for name in ('M_Hide', 'MI_Hide'):
            with self.subTest(name=name):
                material = {'game_rel': f'Characters/Common/Materials/{name}', 'slot_index': 14}
                self.assertEqual(standing_body_surface(material, mesh), {**material, 'preview_hidden': True})
                other = {**material, 'game_rel': f'Custom/{name}'}
                self.assertIs(standing_body_surface(other, mesh), other)

    def test_spider_man_punch_is_an_ability_section_over_a_complete_glove(self):
        # Winter Neighbor uses a local MI_Hide instance in the Lobby. The
        # Future Foundation alternate shares the 1036504 body, with different indices.
        punch = 'VFX/Materials/Characters/1036/Materials/MI_Punches_2_005'
        hidden = 'Environment/5020/50200010/CustomProps/Materials/Activity_10152/Emote_10550012800/MI_Hide'
        for skin, suffix, index, path in (('1036002', '', 5, punch), ('1036002', '_Lobby', 5, hidden),
                                          ('1036504', '', 0, punch), ('1036504', '_Lobby', 4, punch)):
            mesh = f'Characters/1036/{skin}/Meshes/SK_1036_{skin}{suffix}'
            params = {'game_rel': path, 'slot_index': index, 'slot_name': 'MI_1036001_Punches',
                      'surface': {'parent_path': 'Characters/Common/Materials/M_Hide'} if path == hidden else {}}
            with self.subTest(mesh=mesh):
                flag = 'preview_hidden' if path == hidden else 'preview_ability_weapon'
                self.assertEqual(standing_body_surface(params, mesh), {**params, flag: True})
                for other in ({'slot_name': 'MI_Glove'}, {'mapping_error': 'unresolved'},
                              {'shared_slots': [1, 5]}, {'preview_game_rel': 'Custom/MI_Punches_2_005'},
                              {'game_rel': 'Custom/MI_Hide', 'surface': {}}):
                    changed = {**params, **other}
                    self.assertIs(standing_body_surface(changed, mesh), changed)
                self.assertIs(standing_body_surface(params, mesh + '_Extra'), params)

    def test_vibranium_shield_animated_rim_does_not_cover_painted_shield(self):
        for path in ('Characters/1022/1022CommonMaterial/M_1022001_VibraniumShield_02',
                     'Characters/1022/1022001/Materials/M_1022001_VibraniumShield'):
            for blend in ('BLEND_Additive', 'BLEND_TranslucentGreyTransmittance'):
                surface = {'blend_mode': blend, 'opacity': 1, 'parent_path': path, 'parent': path.split('/')[-1]}
                inputs = {'surface': surface, 'textures': {'BaseTexture1': 'Glow', 'BaseTexture4': 'Noise'}}
                with self.subTest(path=path, blend=blend):
                    result = effect_surface(inputs, None, None)
                    self.assertEqual(result['surface']['opacity'], 0)
                    self.assertEqual(result['surface']['preview_omitted'], 'Animated game effect')
                    self.assertEqual(surface['opacity'], 1)
                    for override in ({'surface': {**surface, 'parent_path': 'Custom/' + surface['parent']}},
                                     {'textures': {**inputs['textures'], 'BaseColor': 'Star'}},
                                     {'textures': {'Normal': 'Metal'}},
                                     {'surface': {**surface, 'blend_mode': 'BLEND_Masked'}}):
                        other = {**inputs, **override}
                        self.assertIs(effect_surface(other, None, None), other)

    def test_spider_man_hides_cooked_placeholders_on_the_two_limb_costumes(self):
        for skin in ('1036505', '1036800'):
            mesh = f'Characters/1036/{skin}/Meshes/SK_1036_{skin}_Lobby'
            for name in ('M_Hide', 'MI_Hide'):
                with self.subTest(skin=skin, name=name):
                    hidden = {'game_rel': f'Characters/Common/Materials/{name}'}
                    self.assertEqual(standing_body_surface(hidden, mesh), {**hidden, 'preview_hidden': True})
                    paint = {'game_rel': f'Characters/1036/{skin}/Materials/MI_{skin}_Body'}
                    self.assertIs(standing_body_surface(paint, mesh), paint)

    def test_big_shot_holograms_use_cooked_weapon_slots_and_preserve_the_shared_coat_material(self):
        costume = 'Characters/1034/1034503'
        for form, slots in (('', ((12, 'Railgun_E', '03', 0), (18, 'FloatingGun_02', '02', 1))),
                            ('_Lobby', ((15, 'Railgun_E', '03', 0), (14, 'FloatingGun_02', '02', 0)))):
            for index, slot, master, dissolve in slots:
                with self.subTest(form=form, slot=slot):
                    mesh = f'{costume}/Meshes/SK_1034_1034503{form}'
                    ability = {'slot_index': index, 'slot_name': f'MI_1034503_{slot}',
                               'surface': {'blend_mode': 'BLEND_TranslucentGreyTransmittance', 'opacity': .7,
                                           'parent_path': f'Characters/1034/1034CommonMaterial/M_1034503_Weapon{master}'},
                               'textures': {'BaseColorTex': 'Hologram/Paint', 'FadeTex': 'Hologram/Fade'},
                               'scalars': [{'name': 'DissolveProcess', 'value': dissolve}]}
                    self.assertEqual(standing_body_surface(ability, mesh), {**ability, 'preview_ability_weapon': True})
                    coat = {**ability, 'slot_index': 3 if form else 9, 'slot_name': 'MI_1034503_Equip_01_F'}
                    self.assertIs(standing_body_surface(coat, mesh), coat)
                    shared = {**ability, 'slot_index': None, 'shared_slots': [coat, ability]}
                    self.assertIs(standing_body_surface(shared, mesh), shared)
                    prop = f'{costume}/Weapons/Railgun01/Meshes/SK_WP_1034503_Railgun001'
                    self.assertIs(standing_body_surface(ability, prop), ability)

    def test_iron_man_costume_specific_weapon_masters_use_authored_dissolve(self):
        specs = (
            ('1034501', '1034501/Materials/M_1034501_Weapon'),
            ('1034501', '1034501/Materials/M_1034501_Weapon01'),
            ('1034502', '1034CommonMaterial/M_1034502_MucusWeapon'),
        )
        for skin, master in specs:
            with self.subTest(master=master):
                body = f'Characters/1034/{skin}/Meshes/SK_1034_{skin}_Lobby'
                params = {
                    'surface': {'blend_mode': 'BLEND_Masked', 'opacity': 1,
                                'parent_path': 'Characters/1034/' + master},
                    'scalars': [{'name': 'DissolveProcess', 'value': 1}],
                }
                result = standing_body_surface(params, body)
                self.assertIs(result['preview_ability_weapon'], True)
                self.assertEqual(result['surface'], params['surface'])
                partial = {**params, 'scalars': [{'name': 'DissolveProcess', 'value': .5}]}
                self.assertIs(standing_body_surface(partial, body), partial)

    def test_peni_hides_only_the_spider_nest_deployment_shell(self):
        base = 'Characters/1042/1042001/Weapons/'
        shell = {'game_rel': 'VFX/Materials/Characters/1042/Materials/MI_VertexAnimation_6_501'}
        painted = {'game_rel': base + 'SpiderNest/Materials/MI_1042001_Equip'}
        nest = base + 'SpiderNest/Meshes/SK_1042001_SpiderNest'
        mine = base + 'SpiderMine/Meshes/SK_1042001_SpiderMine'
        self.assertEqual(standing_body_surface(shell, nest), {**shell, 'preview_hidden': True})
        self.assertIs(standing_body_surface(shell, mine), shell)
        self.assertIs(standing_body_surface(painted, nest), painted)

    def test_will_of_galacta_keeps_the_second_cape_behind_the_ability_toggle(self):
        mesh = 'Characters/1030/1030001/Meshes/SK_1030_1030001'
        cape = {
            'game_rel': 'Characters/1030/1030004/Materials/MI_1030004_Equip_04',
            'slot_name': 'MI_1030001_Equip_04',
        }
        self.assertEqual(standing_body_surface(cape, mesh), {**cape, 'preview_ability_weapon': True})
        main = {**cape, 'slot_name': 'MI_1030001_Equip_03'}
        other_costume = {**cape, 'game_rel': cape['game_rel'].replace('1030004', '1030001')}
        self.assertIs(standing_body_surface(main, mesh), main)
        self.assertIs(standing_body_surface(other_costume, mesh), other_costume)
        self.assertIs(standing_body_surface(cape, mesh + '_Lobby'), cape)

    def test_star_lord_respects_the_hidden_helmet_layer(self):
        hide = {'game_rel': 'Characters/Common/Materials/MI_Hide'}
        lobby = 'Characters/1043/1043001/Meshes/SK_1043_1043001_Lobby'
        self.assertTrue(standing_body_surface(hide, lobby)['preview_hidden'])
        starlit_outlaw = 'Characters/1043/1043502/Meshes/SK_1043_1043502'
        self.assertTrue(standing_body_surface(hide, starlit_outlaw)['preview_hidden'])
        paint = {'game_rel': 'Characters/1043/1043001/Materials/Lobby/MI_1043001_Equip_04'}
        self.assertEqual(standing_body_surface(paint, lobby), paint)

    def test_punisher_turret_uses_the_resolved_ability_material(self):
        mesh = 'Characters/1014/1014302/Meshes/SK_1014_1014302'
        turret = {'slot_name': 'MI_1014000_GatlingGun8',
                  'game_rel': 'Characters/1014/1014302/Materials/MI_1014302_GatlingGun_Weapon_01'}
        hidden = {**turret, 'preview_game_rel': 'Characters/Common/Materials/MI_Hide'}
        self.assertTrue(standing_body_surface(turret, mesh)['preview_ability_weapon'])
        self.assertTrue(standing_body_surface(hidden, mesh + '_Lobby')['preview_hidden'])
        self.assertIs(standing_body_surface(turret, mesh.replace('Meshes/SK_1014_', 'Weapons/GatlingGun/Meshes/SK_WP_')), turret)

    def test_fleeting_butterfly_keeps_the_drawn_blade_behind_the_ability_toggle(self):
        for suffix in ('', '_Lobby'):
            mesh = f'Characters/1048/1048301/Meshes/SK_1048_1048301{suffix}'
            for skin in ('1048301', '1048305', '1048306'):
                params = {
                    'slot_name': 'MI_1048301_Weapon_02',
                    'game_rel': f'Characters/1048/{skin}/Weapons/Materials/MI_{skin}_Weapon_02',
                }
                self.assertTrue(standing_body_surface(params, mesh)['preview_ability_weapon'])
                sheathed = {**params, 'slot_name': 'MI_1048301_Weapon_01',
                            'game_rel': params['game_rel'].replace('Weapon_02', 'Weapon_01')}
                self.assertEqual(standing_body_surface(sheathed, mesh), sheathed)

    def test_winter_soldier_hides_inactive_arm_and_tentacle_sections(self):
        for suffix in ('', '_Lobby'):
            body = f'Characters/1041/1041306/Meshes/SK_1041_1041306{suffix}'
            for material in ('Characters/Common/Materials/MI_Hide',
                             'Environment/5020/50200010/CustomProps/Materials/Activity_191/Emote_1041001217/M_Hide'):
                hidden = {'game_rel': material}
                self.assertTrue(standing_body_surface(hidden, body)['preview_hidden'])
            arm = {'game_rel': 'Characters/1041/1041306/Materials/MI_1041306_Arm_01'}
            self.assertIs(standing_body_surface(arm, body), arm)

    def test_white_fox_uses_tail_switches_for_the_human_body_and_hides_authored_placeholders(self):
        human = 'Characters/1060/1060002/Meshes/10600/SK_10600_1060002_Lobby'
        fox = 'Characters/1060/1060002/Meshes/10601/SK_10601_1060002'
        active = {'name': 'Open_FX_1060', 'value': 1}
        disabled = {**active, 'value': 0}
        for master in ('M_1060FoxTail', 'M_1060001_FoxTail_4_001', 'M_1060002_Crystal_02'):
            with self.subTest(master=master):
                tail = {'surface': {'shader_master': master}, 'slot_name': 'MI_10600_1060002_Tail_01',
                        'scalars': [disabled], 'inherited_scalars': [active]}
                self.assertTrue(standing_body_surface(tail, human)['preview_hidden'])
                self.assertIs(standing_body_surface(tail, fox), tail)
                shown = {**tail, 'scalars': [active]}
                self.assertIs(standing_body_surface(shown, human), shown)
        hide = {'game_rel': 'Characters/Common/Materials/MI_Hide'}
        self.assertTrue(standing_body_surface(hide, fox)['preview_hidden'])
        local = {'game_rel': 'Characters/1060/1060002/Materials/10601/MI_Hide',
                 'surface': {'parent_path': 'Characters/Common/Materials/M_Hide'}}
        self.assertTrue(standing_body_surface(local, fox)['preview_hidden'])

    def test_wolverine_lobby_respects_the_invisible_hair_binding(self):
        body = 'Characters/1049/1049001/Meshes/SK_1049_1049001_Lobby'
        hidden = {'slot_name': 'MI_1049001_Hair_01', 'game_rel': 'Characters/Common/Materials/MI_Hide'}
        hair = {**hidden, 'game_rel': 'Characters/1049/1049001/Materials/Lobby/MI_1049001_Hair_2'}
        self.assertTrue(standing_body_surface(hidden, body)['preview_hidden'])
        self.assertIs(standing_body_surface(hair, body), hair)

    def test_wolverine_standing_pose_omits_only_the_rage_hair_layer(self):
        body = 'Characters/1049/1049001/Meshes/SK_1049_1049001'
        rage = {'slot_name': 'MI_1049001_Hair_01_AngerHair',
                'game_rel': 'Characters/1049/1049001/Materials/MI_1049001_Hair_1'}
        self.assertTrue(standing_body_surface(rage, body)['preview_hidden'])
        lobby_rage = {'slot_name': 'MI_1049001_Hair_01',
                      'game_rel': 'Characters/1049/1049001/Materials/Lobby/MI_1049001_Hair_1'}
        self.assertTrue(standing_body_surface(lobby_rage, body + '_Lobby')['preview_hidden'])
        forearms = {**rage, 'slot_name': 'MI_1049001_Equip_05'}
        self.assertIs(standing_body_surface(forearms, body), forearms)

    def test_adam_lobby_respects_the_invisible_facial_slot(self):
        body = 'Characters/1046/1046001/Meshes/SK_1046_1046001'
        face = {'slot_name': 'MI_Facial_BS', 'game_rel': 'Characters/Common/Materials/M_Hide'}
        self.assertTrue(standing_body_surface(face, body + '_Lobby')['preview_hidden'])
        self.assertIs(standing_body_surface(face, body), face)

    def test_luna_ice_stage_is_preview_hidden_on_gameplay_lobby_and_shared_bodies(self):
        ice = {'surface': {'parent': 'M_1031001_1031_IceStage_FX'}, 'game_rel': 'Characters/1031/1031001/Materials/MI_Ice'}
        floor = {'preview_game_rel': 'VFX/Materials/Characters/1031/Materials/1031313/MI_1031313_Plane_30_002'}
        cake = {'surface': {'parent': 'M_1031_91_001'}, 'game_rel': 'VFX/Materials/Characters/1031/Materials/1031308/MI_1031308_Cake_91_004'}
        for body in ('1031001/Meshes/SK_1031_1031001', '1031309/Meshs/SK_1031_1031309',
                     '1031313/Meshes/SK_1031_1031313_Lobby'):
            mesh = 'Characters/1031/' + body
            with self.subTest(mesh=mesh):
                self.assertEqual(standing_body_surface(ice, mesh), {**ice, 'preview_hidden': True})
                self.assertEqual(standing_body_surface(floor, mesh), {**floor, 'preview_hidden': True})
                for hidden in ('M_Hide', 'MI_Hide'):
                    lobby_ice = {'game_rel': f'Characters/Common/Materials/{hidden}'}
                    self.assertEqual(standing_body_surface(lobby_ice, mesh), {**lobby_ice, 'preview_hidden': True})
                self.assertIs(standing_body_surface(cake, mesh), cake)
        self.assertIs(standing_body_surface(ice, 'Characters/1037/1037001/Meshes/SK_1037_1037001'), ice)

    def test_stdadv_preview_uses_inherited_recipe_and_keeps_authored_opacity(self):
        parent = {'surface': {'parent': 'M_StdAdv', 'parent_path': 'VFX/Materials/MaterialLibrary/M_StdAdv',
                              'blend_mode': 'BLEND_TranslucentGreyTransmittance', 'opacity': .4},
                  'textures': {'BaseTexture1': 'VFX/Water', 'BaseTexture2': 'VFX/Foam', 'Mask': 'VFX/Coverage'},
                  'colors': [{'name': 'UVTile_Base01', 'rgba': [.832, 1.7, 90, 0]},
                             {'name': 'UV_Tile_Base02', 'rgba': [1, .8, 0, 0]}],
                  'scalars': [{'name': 'Opacity', 'value': .4}]}
        child = {'surface': {'parent': 'MI_WaterR', 'parent_path': 'VFX/MI_WaterR',
                             'blend_mode': 'BLEND_TranslucentGreyTransmittance', 'opacity': 1}}
        before = copy.deepcopy(child)
        result = preview_surface(child, lambda _: parent, lambda _: [])
        self.assertEqual(result['surface']['effect_preview'], 'stdAdv')
        self.assertEqual(result['surface']['opacity'], .4)
        self.assertNotIn('preview_omitted', result['surface'])
        self.assertEqual(result['inherited_textures']['BaseTexture1'], 'VFX/MI_WaterR')
        self.assertEqual(child, before)

        parent['scalars'].append({'name': 'Alpha', 'value': 0})
        self.assertEqual(preview_surface(child, lambda _: parent, lambda _: [])['surface']['preview_omitted'],
                         'Disabled game effect')
        child['scalars'] = [{'name': 'Alpha', 'value': .5}]
        self.assertEqual(preview_surface(child, lambda _: parent, lambda _: [])['surface']['effect_preview'], 'stdAdv')

    def test_stdadv_preview_requires_supported_texture_and_uv_inputs(self):
        surface = {'parent': 'M_StdAdv', 'parent_path': 'VFX/Materials/MaterialLibrary/M_StdAdv',
                   'blend_mode': 'BLEND_TranslucentGreyTransmittance', 'opacity': 1}
        params = {'surface': surface,
                  'textures': {'BaseTexture1': 'VFX/Noise', 'BaseTexture2': 'VFX/NoiseTwo', 'BaseNoiseTex01': 'VFX/Warp'},
                  'colors': [{'name': 'UVTile_Base01', 'rgba': [1, 1, 0, 0]},
                             {'name': 'UV_Tile_Base02', 'rgba': [1, 1, 0, 0]}]}
        self.assertEqual(effect_surface(params, None, None)['surface']['effect_preview'], 'stdAdv')
        for unsupported in ({**params, 'colors': params['colors'][:1]},
                            {**params, 'texture_classes': {'BaseTexture2': 'TextureCube'}},
                            {**params, 'surface': {**surface, 'parent_path': 'Custom/M_StdAdv'}}):
            self.assertEqual(effect_surface(unsupported, None, None)['surface']['preview_omitted'],
                             'Animated game effect')

    def test_animated_effects_are_omitted_without_hiding_project_sections(self):
        parent = {'surface': {'parent': 'M_BPStdMoAni', 'blend_mode': 'BLEND_Translucent'},
                  'textures': {'SequencesTex': 'VFX/Sequence'}}
        child = {'surface': {'parent': 'MI_Fire', 'blend_mode': 'BLEND_Translucent', 'opacity': 1}, 'colors': []}
        before = copy.deepcopy(child)
        result = effect_surface(child, lambda _: parent, lambda _: ['VFX/MI_Fire'])
        self.assertEqual(result['surface']['opacity'], 0)
        self.assertEqual(result['surface']['preview_omitted'], 'Animated game effect')
        self.assertNotIn('hidden', result)
        self.assertEqual(child, before)
        child['surface']['parent_path'] = 'VFX/Correct/MI_Fire'
        read = Mock(return_value=parent)
        result = effect_surface(child, read, lambda _: ['VFX/Correct/MI_Fire', 'VFX/Wrong/MI_Fire'])
        self.assertEqual(result['surface']['preview_omitted'], 'Animated game effect')
        read.assert_called_once_with('VFX/Correct/MI_Fire')

    def test_disabled_alpha_stays_off_but_ordinary_surfaces_stay_visible(self):
        effect = {'surface': {'parent': 'M_Energy', 'blend_mode': 'BLEND_Translucent', 'opacity': 1},
                  'scalars': [{'name': 'Alpha', 'value': 0}]}
        self.assertEqual(effect_surface(effect, None, None)['surface']['opacity'], 0)
        opaque = {**effect, 'surface': {**effect['surface'], 'blend_mode': 'BLEND_Masked'}}
        self.assertEqual(effect_surface(opaque, None, None), opaque)
        textured = {**effect, 'textures': {'BaseColor': 'Body'}}
        self.assertEqual(effect_surface(textured, None, None), textured)
        enabled = {**effect, 'scalars': [{'name': 'Alpha', 'value': 1}]}
        self.assertEqual(effect_surface(enabled, None, None), enabled)

    def test_ability_scoped_alpha_switch_disables_an_effect(self):
        # Black Panther 1026301's armour overlay: no base colour, switched off by 102601Alpha.
        overlay = {'surface': {'parent': 'M_1026301_Armour_01', 'blend_mode': 'BLEND_TranslucentGreyTransmittance', 'opacity': 1},
                   'scalars': [{'name': 'Step1_Alpha', 'value': 2.0}, {'name': '102601Alpha', 'value': 0.0},
                               {'name': 'Smooth Alpha', 'value': 3.0}]}
        self.assertEqual(effect_surface(overlay, None, None)['surface']['preview_omitted'], 'Disabled game effect')
        shaping = {**overlay, 'scalars': [{'name': 'Step1_Alpha', 'value': 0.0}, {'name': 'Smooth Alpha', 'value': 0.0}]}
        self.assertEqual(effect_surface(shaping, None, None), shaping)
        on = {**overlay, 'scalars': [{'name': '102601Alpha', 'value': 1.0}]}
        self.assertEqual(effect_surface(on, None, None), on)
        # A child switching its parent's ability alpha on stays visible.
        parent = {'surface': {'blend_mode': 'BLEND_Translucent', 'parent': 'M_Armour'}, 'scalars': [{'name': 'Alpha', 'value': 0}]}
        child = {'surface': {'parent': 'MI_Armour', 'blend_mode': 'BLEND_Translucent'}, 'scalars': [{'name': '102601Alpha', 'value': 1}]}
        self.assertEqual(effect_surface(child, lambda _: parent, lambda _: ['Armour/MI_Armour']), child)


class EyeRoutes(unittest.TestCase):
    def call(self, original=False, body=None, layer='', size=None, material='Characters/Test/MI_Eye'):
        env = {}
        setup_testing_defaults(env)
        env.update(REQUEST_METHOD='GET' if body is None else 'POST',
                   PATH_INFO='/api/eye_texture' if body is None else '/api/eye_preview',
                   QUERY_STRING=urlencode({'game_rel': material, 'original': '1' if original else '0', 'layer': layer,
                                           **({'size': size} if size is not None else {})}))
        if body is not None:
            encoded = json.dumps(body).encode()
            env.update(CONTENT_TYPE='application/json', CONTENT_LENGTH=str(len(encoded)), **{'wsgi.input': io.BytesIO(encoded)})
        statuses = []
        def start(status, headers, exc_info=None):
            statuses.append(status)
            self.response_headers = dict(headers)
        response = R.app(env, start)
        try:
            data = b''.join(response)
        finally:
            if hasattr(response, 'close'):
                response.close()
        return int(statuses[0].split()[0]), data

    def test_eye_detail_keeps_stock_draft_and_mask_resolution_separate_in_cache(self):
        root = Path(temporary.name) / 'eye-detail'
        root.mkdir()
        iris, sclera = root / 'iris.png', root / 'sclera.png'
        Image.new('RGB', (64, 64), 'red').save(iris)
        Image.new('RGB', (64, 64), 'blue').save(sclera)
        params = {'surface': {'parent': 'M_Common_Eye_Opt'},
                  'textures': {'IrisBaseColor': 'Iris', 'ScleraBaseColor': 'Sclera'},
                  'colors': [{'name': 'EmissiveColor', 'rgba': [0, .7, 1, 0]},
                             {'name': 'ScleraTint', 'rgba': [1, 1, 1, 1]}],
                  'scalars': [{'name': 'EmissiveStrength', 'value': 2}]}
        with patch.object(R, 'CACHE_3DVIEW', str(root / 'cache')), \
             patch.object(R, 'read_material', return_value=params), patch.object(R, 'read_material_original', return_value=params), \
             patch.object(R, '_texture_png', side_effect=lambda name, **_: str(iris if name == 'Iris' else sclera)), \
             patch.object(R._custom_tex, 'image_path', return_value=None):
            for kwargs, size in (({}, 512), ({'original': True, 'size': '1024'}, 1024),
                                 ({'size': 1024}, 1024), ({'size': 512}, 512),
                                 ({'body': {'size': 1024, 'overrides': {'ScleraTint': [1, 0, 0, 1]}}}, 1024),
                                 ({'layer': 'emissive'}, 512), ({'layer': 'emissive', 'size': 1024}, 1024)):
                with self.subTest(kwargs=kwargs):
                    status, data = self.call(**kwargs)
                    self.assertEqual(status, 200)
                    with Image.open(io.BytesIO(data)) as image:
                        self.assertEqual(image.size, (size, size))
                        if 'layer' in kwargs:
                            self.assertEqual(image.getpixel((0, 0)), 0)
                            self.assertEqual(image.getpixel((size // 2, size // 2)), 255)
                        else:
                            self.assertEqual(image.getpixel((0, 0)), (0, 0, 0 if 'body' in kwargs else 255))
                            self.assertEqual(image.getpixel((size // 2, size // 2)), (255, 0, 0))
            self.assertEqual(len(list((root / 'cache' / 'eyes').glob('*.png'))), 5)

    def test_split_eyes_preserve_both_irises_and_teeth_on_cache_miss_and_hit(self):
        material = "Characters/1031/1031314/Materials/MI_1031314_Eyes_01"
        params = {'surface': {'parent': 'M_Common_DifferentEye_Opt'}, 'textures': {
            'IrisBaseColorLeft': 'left', 'IrisBaseColorRight': 'right', 'ScleraBaseColor': 'sclera'}}
        root = Path(temporary.name) / 'split-eyes'
        root.mkdir()
        paths = {}
        for idx, (slot, colour) in enumerate(zip(luna_split_eye_textures(params, material).values(),
                                                ('red', 'blue', 'white', 'pink'), strict=True)):
            paths[slot] = str(root / f'{idx}.png')
            Image.new('RGB', (32, 32), colour).save(paths[slot])
        with patch.object(R, 'CACHE_3DVIEW', str(root)), patch.object(R, 'read_material', return_value=params), \
             patch.object(R, 'read_material_original', return_value=params), \
             patch.object(R, '_texture_png', side_effect=lambda name, **_: paths[name]), \
             patch.object(R._custom_tex, 'image_path', return_value=None):
            for size, original in ((512, True), (1024, False), (512, False), (1024, True)):
                status, data = self.call(material=material, size=size, original=original)
                self.assertEqual(status, 200)
                self.assertEqual(self.response_headers['Cache-Control'], 'no-store')
                with Image.open(io.BytesIO(data)) as image:
                    self.assertEqual(image.size, (3 * size, size))
                    self.assertEqual([image.getpixel((x * size // 2, size // 2)) for x in (1, 3, 5)],
                                     [(255, 0, 0), (0, 0, 255), (255, 192, 203)])
            self.assertEqual(len(list((root / 'eyes').glob('*.png'))), 2)
            self.assertEqual(self.call(material=material, layer='emissive', size=1024)[0], 400)

    def test_eye_detail_rejects_unbounded_or_malformed_sizes_before_material_reads(self):
        with patch.object(R, 'read_material', side_effect=AssertionError('Invalid size reached a material read')):
            for value in (True, 0, 1, -512, 1024.0, 999999, [1024], {}, '1e3', ' 512', None):
                with self.subTest(value=value):
                    self.assertEqual(self.call(body={'size': value})[0], 400)
            for value in ('', '0512', '-1', '1024.0', '2048'):
                self.assertEqual(self.call(size=value)[0], 400)

    def test_iris_emission_mask_uses_the_requested_original_or_edited_radius(self):
        params = {'surface': {'parent': 'M_Common_Eye_Opt'},
                  'textures': {'IrisBaseColor': 'Iris', 'ScleraBaseColor': 'Sclera'},
                  'colors': [{'name': 'EmissiveColor', 'rgba': [0, .7, 1, 0]}],
                  'scalars': [{'name': 'EmissiveStrength', 'value': 2}]}
        edited = {**params, 'scalars': [*params['scalars'], {'name': 'IrisUVRadius', 'value': .3}]}
        with patch.object(R, 'CACHE_3DVIEW', str(Path(temporary.name) / 'eye-emission')), \
             patch.object(R, 'read_material', return_value=edited), patch.object(R, 'read_material_original', return_value=params), \
             patch.object(R, '_texture_png', side_effect=AssertionError('The procedural iris mask needs no source texture')):
            status, data = self.call(original=True, layer='emissive')
            self.assertEqual(status, 200)
            with Image.open(io.BytesIO(data)) as image:
                self.assertEqual(image.getpixel((384, 256)), 0)
            status, data = self.call(layer='emissive')
            self.assertEqual(status, 200)
            with Image.open(io.BytesIO(data)) as image:
                self.assertEqual(image.getpixel((384, 256)), 255)

    def test_original_ignores_custom_images_and_drafts_and_versions_the_cache(self):
        root = Path(temporary.name)
        iris, sclera, custom = [root / name for name in ('iris.png', 'sclera.png', 'custom.png')]
        Image.new('RGB', (16, 16), 'red').save(iris)
        Image.new('RGB', (16, 16), 'blue').save(sclera)
        Image.new('RGB', (16, 16), 'green').save(custom)
        params = {'textures': {'IrisBaseColor': 'Iris', 'ScleraBaseColor': 'Sclera'},
                  'colors': [{'name': 'ScleraTint', 'rgba': [1, 1, 1, 1]}], 'scalars': []}
        before = copy.deepcopy(params)
        with patch.object(R, 'CACHE_3DVIEW', str(root / 'cache')), \
             patch.object(R, 'read_material', return_value=params), patch.object(R, 'read_material_original', return_value=params), \
             patch.object(R, '_texture_png', side_effect=lambda name, **_: str(iris if name == 'Iris' else sclera)), \
             patch.object(R._custom_tex, 'image_path', side_effect=lambda _gr, slot: str(custom) if slot == 'ScleraBaseColor' else None):
            status, data = self.call(original=True)
            self.assertEqual(status, 200)
            with Image.open(io.BytesIO(data)) as image:
                self.assertEqual(image.getpixel((0, 0)), (0, 0, 255))
            status, data = self.call(original=True, body={'game_rel': 'Characters/Test/MI_Eye', 'overrides': {'ScleraTint': [1, 0, 0, 1]}})
            self.assertEqual(status, 200)
            with Image.open(io.BytesIO(data)) as image:
                self.assertEqual(image.getpixel((0, 0)), (0, 0, 255))
            status, data = self.call(body={'game_rel': 'Characters/Test/MI_Eye', 'overrides': {'ScleraTint': [1, 0, 0, 1]}})
            self.assertEqual(status, 200)
            with Image.open(io.BytesIO(data)) as image:
                self.assertEqual(image.getpixel((0, 0)), (0, 0, 0))
            self.assertEqual(params, before)
            status, data = self.call(original=True)
            self.assertEqual(status, 200)
            with Image.open(io.BytesIO(data)) as image:
                self.assertEqual(image.getpixel((0, 0)), (0, 0, 255))
            status, _ = self.call(body={'game_rel': 'Characters/Test/MI_Eye', 'overrides': {'ScleraTint': [1, 2]}})
            self.assertEqual(status, 400)


class MaterialBallSpringBehavior(unittest.TestCase):
    def test_interpolate_draft_clamps_overshoot_and_light_sweep_decays_smoothly(self):
        import subprocess
        ui_path = json.dumps(str(ROOT / 'gui/material-ball-ui.js'))
        springs_path = json.dumps(str(ROOT / 'gui/motion/springs.js'))
        script = (
            "const fs=require('fs'),vm=require('vm'),assert=require('assert');"
            "const state={mode:'full',palette:'studio',hidden:false,reduced:false,forced:false};"
            "const w={AtelierMotion:{},"
            "AtelierMotionPolicy:{mode:()=>state.mode,query:()=>({matches:false,addEventListener(){}})},"
            "matchMedia:()=>({matches:false,addEventListener(){}}),"
            "document:{get hidden(){return state.hidden;},documentElement:{dataset:{get palette(){return state.palette;},get motionMode(){return state.mode;}}},addEventListener(){},querySelectorAll:()=>[]},"
            "addEventListener(){},MutationObserver:class{observe(){}}};"
            "w.window=w;vm.createContext(w);"
            f"vm.runInContext(fs.readFileSync({springs_path},'utf8'),w);"
            f"const ui=fs.readFileSync({ui_path},'utf8');"
            "const helpers=ui.slice(ui.indexOf('const paramKey ='),ui.indexOf('function liveSignature('));"
            "const interp=ui.slice(ui.indexOf('function interpolateDraft('),ui.indexOf('function schedule('));"
            "const sweepStart=ui.indexOf('light = t < 0.5');"
            "const sweepExpr=ui.slice(sweepStart,ui.indexOf(';',sweepStart));"
            "vm.runInContext(helpers+interp,w);"
            "const tintRow={name:'BaseColorTint',rgba:[8,0,1,1]};"
            "const roughRow={name:'Roughness',value:1};"
            "const metalRow={name:'Metallic',value:0};"
            "const normRow={name:'NormalIntensity',value:2};"
            "const target={colors:[tintRow],scalars:[roughRow,metalRow,normRow]};"
            "const changed={tint:[[0,1,0],[8,0,1]],roughness:[0,1],metallic:[1,0],normalIntensity:[0,2]};"
            "const overshoot=w.AtelierMotion.springs.solve(0.24,0.62,17);"
            "assert(overshoot>1.07,'expected overshoot, got '+overshoot);"
            "const mid=w.interpolateDraft(target,changed,overshoot);"
            "assert.strictEqual(mid.colors[0].rgba[0],8);"
            "assert.strictEqual(mid.colors[0].rgba[1],0);"
            "assert.strictEqual(mid.scalars[0].value,1);"
            "assert.strictEqual(mid.scalars[1].value,0);"
            "assert.strictEqual(mid.scalars[2].value,2);"
            "const settled=w.interpolateDraft(target,changed,1);"
            "assert.deepStrictEqual([...settled.colors[0].rgba],[8,0,1,1]);"
            "assert.deepStrictEqual(Array.from(settled.scalars,s=>s.value),[1,0,2]);"
            # NormalIntensityB is a real alternate authored parameter; it must
            # interpolate as well as clamp the same spring overshoot.
            "const alternate={...target,scalars:[roughRow,metalRow,{name:'NormalIntensityB',value:2}]};"
            "assert.strictEqual(w.interpolateDraft(alternate,changed,0.5).scalars[2].value,1);"
            "assert.strictEqual(w.interpolateDraft(alternate,changed,overshoot).scalars[2].value,2);"
            # Evaluate the actual lightSweep formula across t in [0, 1].
            "const evalLight=new Function('t','springSolve','let light=0;'+sweepExpr+';return light;');"
            "const solve=w.AtelierMotion.springs.solve;"
            "let risePeak=0,prevFall=Infinity;"
            "for(let i=1;i<=100;i++){"
            "  const t=i/100;"
            "  if(t>=1){assert.strictEqual(evalLight(1,solve),0);continue;}"
            "  const v=evalLight(t,solve);"
            "  if(t<0.5){risePeak=Math.max(risePeak,v);assert(v>=0 && v<=1);}"
            "  else{assert(v>0,'falling half clamped to 0 early at t='+t);assert(v<prevFall,'falling half not monotonic at t='+t);prevFall=v;}"
            "}"
            "assert(risePeak>0.99 && risePeak<=1.0,'risePeak '+risePeak);"
            "assert(Math.abs(evalLight(0.5,solve)-0.92)<1e-6);"
        )
        result = subprocess.run(['node', '-e', script], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
