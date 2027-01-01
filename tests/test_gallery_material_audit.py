# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import unittest

from atelier.handlers.gallery_material_audit import check_rendered_bindings, group_materials, lobby_meshes, used_materials


class GalleryMaterialAuditTests(unittest.TestCase):
    def test_gallery_discovery_keeps_meshes_with_a_nonstandard_skin_suffix(self):
        prefix = 'Characters/1024/1024305/Meshes/'
        mount = 'Marvel/Content/Marvel/'
        entries = [(prefix + name + '.uasset', 'pak.utoc', mount) for name in (
            'SK_1024_10240305_Lobby', 'SK_1024_1024305_Lobby_PhysicsAsset',
            'SK_Shell_Lobby', 'SK_1024_1024305',
        )]
        self.assertEqual(lobby_meshes('1024', entries), [
            ('1024305', prefix + 'SK_1024_10240305_Lobby'),
        ])

    def test_used_slots_retain_each_geometry_input_layout(self):
        glb = {'materials': [{'name': 'Unused'}, {'name': 'Hair'}], 'meshes': [{'primitives': [
            {'material': 1, 'attributes': {'TEXCOORD_0': 1, 'TEXCOORD_1': 2}},
            {'material': 1, 'attributes': {'TEXCOORD_0': 1}},
        ]}]}
        used = used_materials(glb)
        self.assertEqual(list(used), [1])
        self.assertEqual(used[1]['name'], 'Hair')
        self.assertEqual(used[1]['geometry'], [['TEXCOORD_0'], ['TEXCOORD_0', 'TEXCOORD_1']])

    def test_used_slots_keep_native_identities_for_equal_display_names(self):
        glb = {'materials': [
            {'name': 'FoxTail', 'extras': {'atelier_slot_index': 6}},
            {'name': 'FoxTail', 'extras': {'atelier_slot_index': 3}},
            {'name': 'Legacy', 'extras': 'Unstructured extras'},
            {'name': 'No slot', 'extras': {'atelier_slot_index': -1}},
        ], 'meshes': [{'primitives': [{'material': index} for index in range(4)]}]}
        used = used_materials(glb)
        self.assertEqual([used[index]['cooked_slot_index'] for index in (0, 1)], [6, 3])
        self.assertNotIn('cooked_slot_index', used[2])
        self.assertEqual(used[3]['cooked_slot_index'], -1)

    def test_group_by_shader_and_input_shape_not_texture_path(self):
        def row(asset, uv, path):
            return {'skin': asset, 'slot': 'Hair', 'geometry': [uv],
                    'material': {'surface': {'parent_path': 'M_Hair', 'blend_mode': 'BLEND_Masked'},
                                 'textures': {'Base Color': path}, 'texture_classes': {'Base Color': 'Texture2D'}},
                    'preview': {'bindings': {'base colour': path}, 'findings': []}}

        groups = group_materials([row('skin-a', ['TEXCOORD_0'], 'A'),
                                  row('skin-b', ['TEXCOORD_0'], 'B'),
                                  row('skin-c', ['TEXCOORD_0', 'TEXCOORD_1'], 'C')])
        self.assertEqual(sorted(group['slot_count'] for group in groups), [1, 2])
        self.assertEqual({group['shader'] for group in groups}, {'M_Hair'})
        self.assertEqual([group['id'] for group in groups], [group['id'] for group in group_materials([
            row('skin-c', ['TEXCOORD_0', 'TEXCOORD_1'], 'C'), row('skin-b', ['TEXCOORD_0'], 'B'),
            row('skin-a', ['TEXCOORD_0'], 'A'),
        ])])

    def test_runtime_failure_needs_a_visible_member_and_a_planned_binding(self):
        row = {'mesh': 'Mesh', 'index': 1, 'preview': {
            'bindings': {'colour': 'Base', 'opacity': 'Mask', 'effect flipbook': 'Atlas', 'effect flow': 'Noise'},
            'findings': [],
        }}
        capture = {'mesh': 'Mesh', 'runtime': {'Mesh::1': [
            {'visible': False, 'colour': True, 'effects': ['flipbook']},
            {'visible': True, 'opacity_map': True, 'effects': ['flow']},
        ]}}
        check_rendered_bindings([row], [capture])
        self.assertEqual([item['code'] for item in row['preview']['findings']],
                         ['render-colour-unbound', 'render-flipbook-unbound'])

    def test_runtime_checks_generated_iris_emission_without_a_texture_package(self):
        row = {'mesh': 'Body', 'index': 3, 'preview': {'features': ['authored iris emission'],
               'bindings': {}, 'findings': []}}
        capture = {'mesh': 'Body', 'runtime': {'Body::3': [{'visible': True, 'emission': False}]}}
        check_rendered_bindings([row], [capture])
        self.assertEqual([item['code'] for item in row['preview']['findings']], ['render-iris-emission-unbound'])


if __name__ == '__main__':
    unittest.main()
