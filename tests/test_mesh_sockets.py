# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Exact cooked references and Unreal socket transforms for Blender export."""
import unittest
from types import SimpleNamespace

import numpy as np

from atelier.handlers.mesh_sockets import _skeleton_reference, read_weapon_sockets
from atelier.handlers.meshport import attachment_transform


def fields(**values):
    return [{'Name': name, 'Value': value} for name, value in values.items()]


def body_document():
    return {'Imports': [{'ObjectName': 'SkeletalMesh'},
                        {'ObjectName': '/Game/Marvel/Characters/Fix/Body_Skeleton'},
                        {'ObjectName': 'Body_Skeleton', 'OuterIndex': -2, 'ClassName': 'Skeleton'}],
            'Exports': [{'ObjectName': 'Body', 'ClassIndex': -1, 'Data': fields(Skeleton=-3)}]}


def skeleton_document():
    return {'Imports': [{'ObjectName': 'Skeleton'}, {'ObjectName': 'SkeletalMeshSocket'}],
            'Exports': [
                {'ClassIndex': -2, 'OuterIndex': 4,
                 'Data': fields(SocketName='WeaponPoint_L', BoneName='weapon_l')},
                {'ClassIndex': -2, 'OuterIndex': 4,
                 'Data': fields(SocketName='WeaponPoint', BoneName='weapon_r',
                                RelativeLocation=fields(RelativeLocation={'X': 100, 'Y': 20, 'Z': 30}),
                                RelativeRotation=fields(RelativeRotation={'Pitch': 0, 'Yaw': 90, 'Roll': 0}),
                                RelativeScale=fields(RelativeScale={'X': 2, 'Y': 1, 'Z': 1}))},
                {'ClassIndex': -2, 'OuterIndex': 4,
                 'Data': fields(SocketName='WeaponPoint_Gun_R', BoneName='hand_r')},
                {'ObjectName': 'Body_Skeleton', 'ClassIndex': -1,
                 'Data': fields(Sockets=fields(**{'0': 1, '1': 2, '2': 3}))},
            ]}


def bones():
    result = []
    for name, parent in [('root', -1), ('weapon_l', 0), ('weapon_r', 0), ('hand_r', 0)]:
        result.append({'name': name, 'parent': parent, 'translation': (0, 0, 0),
                       'rotation': (0, 0, 0, 1), 'scale': (1, 1, 1)})
    return result


class WeaponSockets(unittest.TestCase):
    def test_skeleton_uses_exact_skeletal_mesh_property(self):
        self.assertEqual(_skeleton_reference(body_document(), 'Body'), 'Characters/Fix/Body_Skeleton')
        self.assertIsNone(_skeleton_reference(body_document(), 'Another'))

    def test_named_sockets_read_their_bone_relative_placement(self):
        sockets = read_weapon_sockets(skeleton_document(), 'Body_Skeleton', bones())
        self.assertEqual(set(sockets), {'weapon_l', 'weapon_r'})
        right = sockets['weapon_r']
        self.assertEqual((right.name, right.bone), ('WeaponPoint', 'weapon_r'))
        # glTF editing uses a root X-axis rotation. Authored X and Y map to X and -Z.
        np.testing.assert_allclose(right.world[:3, 3], (1, .3, -.2), atol=1e-8)
        np.testing.assert_allclose(right.world[:3, 0], (0, 0, -2), atol=1e-8)
        np.testing.assert_allclose(right.world[:3, 1], (-1, 0, 0), atol=1e-8)

    def test_ambiguous_or_mismatched_socket_does_not_override_the_inferred_bone(self):
        document = skeleton_document()
        rows = document['Exports']
        rows.append({'ClassIndex': -2, 'OuterIndex': 4,
                     'Data': fields(SocketName='WeaponPoint', BoneName='weapon_r')})
        rows[3]['Data'][0]['Value'].append({'Name': '3', 'Value': 5})
        rows[0]['Data'][1]['Value'] = 'weapon_r'
        self.assertEqual(read_weapon_sockets(document, 'Body_Skeleton', bones()), {})

    def test_explicit_mismatched_attachment_cannot_fall_back_to_another_hand(self):
        body = SimpleNamespace(bones=bones())
        weapon = SimpleNamespace(bones=bones())
        for socket, anchor in (('missing_hand', 'root'), ('weapon_r', 'missing_grip')):
            with self.subTest(socket=socket, anchor=anchor), self.assertRaisesRegex(ValueError, socket):
                attachment_transform(body, weapon, attachment={'socket': socket, 'anchor': anchor})


if __name__ == '__main__':
    unittest.main()
