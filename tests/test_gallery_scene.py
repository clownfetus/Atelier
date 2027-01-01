# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import unittest
from unittest.mock import patch

from atelier.handlers.gallery_scene import apply_entry_pose, skin_scenes, scene_document, surface_recipe


def prop(name, value):
    return {'Name': name, 'Value': value}


def object_path(path):
    return {'AssetPath': {'PackageName': '/Game/Marvel/' + path}}


def skin_row(item, hero, skin, shape, level):
    return {'Name': hero + skin + shape, 'Value': [
        prop('SkinItemID', item), prop('LobbyID', 'skin_' + item),
        prop('Identifier', [prop('HeroID', hero), prop('SkinID', skin), prop('ShapeID', shape)]),
        prop('SkinLevel', [prop('SkinLevel', object_path(level))]),
    ]}


class GallerySceneTests(unittest.TestCase):
    def test_colour_show_actor_without_a_scene_still_has_a_lobby_body(self):
        from atelier.handlers import gallery_scene

        def colour(key, level):
            return {'Name': key + '0', 'Value': [
                prop('SkinItemID', None), prop('LobbyID', '00_skin'),
                prop('Identifier', [prop(name, None) for name in ('HeroID', 'SkinID', 'ShapeID')]),
                prop('SkinLevel', [prop('SkinLevel', {'AssetPath': {'PackageName': level}})]),
                prop('ShowActorClass', object_path(f'Characters/1034/{key}/{key}_ShowBP')),
            ]}

        rows = [colour('1034005', 'None'), colour('1034006', '/Game/Marvel/Maps/Other')]
        result = skin_scenes({'Exports': [{'Table': {'Data': rows}}]})
        self.assertEqual(set(result), {('1034005', '0')})
        actor = result['1034005', '0']
        self.assertEqual(actor['actor'], 'Characters/1034/1034005/1034005_ShowBP')
        self.assertIsNone(actor['level'])
        with (patch.object(gallery_scene, '_cache_root'),
              patch.object(gallery_scene, 'installed_skin_index', return_value={'1034005:0': actor})):
            self.assertIsNone(gallery_scene.installed_bundle('1034005'))

    def test_colour_with_an_empty_identifier_requires_the_exact_gallery_actor(self):
        def colour(key, actor):
            return {'Name':key+'0', 'Value':[
                prop('Identifier', [prop('HeroID',None),prop('SkinID',None),prop('ShapeID',None)]),
                prop('SkinLevel', [prop('SkinLevel', object_path('Maps/Lobby/Level'))]),
                prop('ShowActorClass', object_path(f'Characters/1034/{actor}/{actor}_ShowBP')),
            ]}

        malformed = {**colour('1034007', '1034007'), 'Name': 10340070}
        rows = [colour('1034005', '1034005'), colour('1034006', '1034003'),
                colour('1053006', '1053006'), malformed]
        result = skin_scenes({'Exports':[{'Table':{'Data':rows}}]})
        self.assertEqual(set(result), {('1034005','0')})
        self.assertEqual(result['1034005','0']['actor'],'Characters/1034/1034005/1034005_ShowBP')

    def test_skin_table_resolves_shape_and_ignores_non_lobby_levels(self):
        rows = [
            skin_row('1025303', '1025', '303', '1', 'Maps/Lobby/Lobby_HeroDetail_Common'),
            skin_row('1025303', '1025', '303', '0', 'Maps/Lobby/2032/Lobby_2032001404'),
            skin_row('1025303', '1025', '303', '2', 'Maps/Battle/Unrelated'),
        ]
        result = skin_scenes({'Exports': [{'Table': {'Data': rows}}]})
        self.assertEqual(result['1025303', '0']['level'], 'Maps/Lobby/2032/Lobby_2032001404')
        self.assertEqual(result['1025303', '1']['level'], 'Maps/Lobby/Lobby_HeroDetail_Common')
        self.assertNotIn(('1025303', '2'), result)

    def test_scene_resolves_package_imports_transform_chain_and_visibility(self):
        imports = [
            {'ObjectName': 'StaticMeshComponent'}, {'ObjectName': 'SceneComponent'},
            {'ObjectName': 'CineCameraComponent'},
            {'ObjectName': '/Game/Marvel/Environment/Lobby/Stage/SM_Stage', 'ClassName': 'Package'},
            {'ObjectName': 'SM_Stage', 'OuterIndex': -4},
            {'ObjectName': '/Game/Marvel/Environment/Lobby/Stage/MI_Stage', 'ClassName': 'Package'},
            {'ObjectName': 'MI_Stage', 'OuterIndex': -6},
        ]
        exports = [
            {'ObjectName': 'Wall', 'ClassIndex': 0, 'Data': [prop('bHidden', True)]},
            {'ObjectName': 'Root', 'ClassIndex': -2, 'Data': [
                prop('RelativeLocation', [prop('RelativeLocation', {'X': '+0', 'Y': 150, 'Z': 0})])
            ]},
            {'ObjectName': 'WallMesh', 'OuterIndex': 1, 'ClassIndex': -1, 'Data': [
                prop('StaticMesh', -5), prop('OverrideMaterials', [prop('0', -7)]), prop('AttachParent', 2)
            ]},
            {'ObjectName': 'CameraComponent', 'ClassIndex': -3, 'Data': [
                prop('FieldOfView', 60), prop('Filmback', [prop('SensorWidth', 48), prop('SensorHeight', 27)]),
                prop('AttachParent', 2)
            ]},
        ]
        scene = scene_document({'Imports': imports, 'Exports': exports})
        self.assertEqual(scene['nodes']['2']['location'], [0, 150, 0])
        mesh = scene['nodes']['3']
        self.assertEqual(mesh['mesh'], 'Environment/Lobby/Stage/SM_Stage')
        self.assertEqual(mesh['materials'], ['Environment/Lobby/Stage/MI_Stage'])
        self.assertEqual(mesh['parent'], '2')
        self.assertFalse(mesh['visible'])
        self.assertEqual(scene['cameras'][0], {'node': '4', 'fov': 60, 'aspect': 48 / 27})

    def test_entry_pose_uses_exact_level_binding_and_cooked_visibility_keys(self):
        level = 'Maps/Lobby/2032/Lobby_2032001404'
        external = {'AssetPath': {'PackageName': '/Game/Marvel/' + level},
                    'SubPathString': 'PersistentLevel.Foreground'}
        binding = [[prop('BindingIdToReferences', [prop('BindingIdToReferences', 'guid')]),
                    prop('BindingIdToReferences', [prop('References', [
                        prop('0', [prop('ExternalObjectPath', [prop('ExternalObjectPath', external)])])
                    ])])]]
        imports = [{'ObjectName': name} for name in ('LevelSequence', 'MovieScene', 'MovieSceneVisibilityTrack')]
        exports = [
            {'ClassIndex': -1, 'Data': [prop('BindingReferences', [prop('BindingIdToReferences', binding)])]},
            {'ClassIndex': -2, 'Data': [
                prop('PlaybackRange', [prop('PlaybackRange', {'UpperBound': {'Value': {'Value': 100}}})]),
                prop('ObjectBindings', [prop('0', [prop('ObjectGuid', [prop('ObjectGuid', 'guid')]),
                                                   prop('Tracks', [prop('0', 3)])])]),
            ]},
            {'ClassIndex': -3, 'Data': [prop('Sections', [prop('0', 4)])]},
            {'Data': [prop('BoolCurve', [
                prop('Times', [prop('0', [prop('0', {'Value': 0})]), prop('1', [prop('1', {'Value': 80})])]),
                prop('Values', [prop('0', True), prop('1', False)]),
            ])]},
        ]
        world = {'nodes': {'2': {'actor': 'Foreground', 'actor_root': True, 'visible': False}}}
        document = {'Imports': imports, 'Exports': exports}
        self.assertEqual(apply_entry_pose(world, level + '_Other', document), 0)
        self.assertFalse(world['nodes']['2']['visible'])
        self.assertEqual(apply_entry_pose(world, level, document), 1)
        self.assertTrue(world['nodes']['2']['visible'])

    def test_scrolling_overlay_retains_the_authored_mask_and_motion(self):
        params = {
            'surface': {'parent': 'M_StdAdv', 'blend_mode': 'BLEND_TranslucentGreyTransmittance'},
            'textures': {'BaseTexture1': 'Noise', 'Mask': 'EffectMask'},
            'colors': [{'name': 'UVSpeedOffset_Base01', 'rgba': [0, -.15, 0, .5]}],
        }
        recipe = surface_recipe(params)
        self.assertEqual(recipe['uv_motion'], [0, -.15, 0, .5])
        self.assertEqual(recipe['mask'], 'EffectMask')


if __name__ == '__main__':
    unittest.main()
