# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Generated scene test for Blender attachments and reversible face visibility.

Run with Blender --background --factory-startup --python-exit-code 1 --python
tests/native_blender_scene_presentation.py.
"""
from pathlib import Path
import sys

import bpy
from mathutils import Euler, Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'atelier' / 'blender'))
from scene_presentation import add_visibility_modifier, attach_part


def assert_matrix(actual, expected):
    error = max(abs(a - b) for a_row, b_row in zip(actual, expected) for a, b in zip(a_row, b_row))
    assert error < 1e-5, (actual, expected, error)


def make_rig(collection):
    rig = bpy.data.objects.new('Fixture body', bpy.data.armatures.new('Fixture bones'))
    collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    for suffix, x in (('l', 2), ('r', -2)):
        bone = rig.data.edit_bones.new('weapon_' + suffix)
        bone.head = (x, 3, 4)
        bone.tail = (x + 1, 3, 4)
    bpy.ops.object.mode_set(mode='OBJECT')
    rig.matrix_world = Matrix.Translation(Vector((3, 7, 2))) @ Euler((0.3, 0.5, 0.2)).to_matrix().to_4x4()
    rig.data.bones['weapon_r'].use_relative_parent = True
    return rig


def make_prop(collection, name, x):
    root = bpy.data.objects.new(name, None)
    child = bpy.data.objects.new(name + ' child', None)
    for obj in (root, child):
        collection.objects.link(obj)
    root.matrix_world = Matrix.Translation(Vector((x, 2, 3))) @ Euler((0.3, -0.1, 0.7)).to_matrix().to_4x4()
    child.parent = root
    child.location = (0.25, 0.5, 0.75)
    return root, child


def test_attachments(collection):
    rig = make_rig(collection)
    left = make_prop(collection, 'Left prop', 6)
    right = make_prop(collection, 'Right prop', -6)
    bpy.context.view_layer.update()
    left_before = [obj.matrix_world.copy() for obj in left]
    right_before = [obj.matrix_world.copy() for obj in right]

    assert attach_part([rig], left, 'missing', collection) is None
    assert left[0].parent is None
    left_socket = attach_part([rig], left, 'weapon_l', collection)
    right_socket = attach_part([rig], right, 'weapon_r', collection)
    bpy.context.view_layer.update()
    assert left_socket != right_socket
    for socket, prop, before, anchor in ((left_socket, left, left_before, 'weapon_l'),
                                         (right_socket, right, right_before, 'weapon_r')):
        assert socket.parent == rig and socket.parent_type == 'BONE' and socket.parent_bone == anchor
        assert prop[0].parent == socket and prop[1].parent == prop[0]
        assert_matrix(socket.matrix_world, rig.matrix_world @ rig.data.bones[anchor].matrix_local)
        for obj, matrix in zip(prop, before):
            assert_matrix(obj.matrix_world, matrix)

    hand = rig.pose.bones['weapon_l']
    hand.rotation_mode = 'XYZ'
    hand.rotation_euler.x = 0.8
    hand.location.z = 1.4
    bpy.context.view_layer.update()
    world_before = rig.matrix_world @ rig.data.bones['weapon_l'].matrix_local
    world_after = rig.matrix_world @ hand.matrix
    movement = world_after @ world_before.inverted()
    for obj, matrix in zip(left, left_before):
        assert_matrix(obj.matrix_world, movement @ matrix)
    for obj, matrix in zip(right, right_before):
        assert_matrix(obj.matrix_world, matrix)

    hand = rig.pose.bones['weapon_r']
    hand.rotation_mode = 'XYZ'
    hand.rotation_euler.z = -0.4
    bpy.context.view_layer.update()
    world_before = rig.matrix_world @ rig.data.bones['weapon_r'].matrix_local
    world_after = rig.matrix_world @ hand.matrix
    movement = world_after @ world_before.inverted()
    for obj, matrix in zip(right, right_before):
        assert_matrix(obj.matrix_world, movement @ matrix)


def test_authored_socket(collection):
    rig = make_rig(collection)
    part = make_prop(collection, 'Authored socket prop', 4)
    bpy.context.view_layer.update()
    before = [obj.matrix_world.copy() for obj in part]
    bone_world = rig.matrix_world @ rig.data.bones['weapon_l'].matrix_local
    offset = (Matrix.Translation((0.15, -0.2, 0.8)) @ Euler((0.2, -0.4, 0.1)).to_matrix().to_4x4()
              @ Matrix.Diagonal((1.2, 0.8, 1.1, 1)))
    socket = attach_part([rig], part, 'weapon_l', collection, socket_name='WeaponPoint_L', socket_offset=offset)
    bpy.context.view_layer.update()
    assert socket.name.endswith('WeaponPoint_L')
    assert_matrix(socket.matrix_world, offset @ bone_world)
    for obj, matrix in zip(part, before):
        assert_matrix(obj.matrix_world, matrix)

    hand = rig.pose.bones['weapon_l']
    hand.rotation_mode = 'XYZ'
    hand.rotation_euler.x = -0.5
    bpy.context.view_layer.update()
    movement = rig.matrix_world @ hand.matrix @ bone_world.inverted()
    assert_matrix(socket.matrix_world, movement @ offset @ bone_world)
    for obj, matrix in zip(part, before):
        assert_matrix(obj.matrix_world, movement @ matrix)


def test_visibility(collection):
    mesh = bpy.data.meshes.new('Slotted faces')
    mesh.from_pydata([(0, 0, 0), (0, 1, 0), (0, 0, 1), (1, 0, 0), (1, 1, 0), (1, 0, 1),
                      (2, 0, 0), (2, 1, 0), (2, 0, 1)], [], [(0, 1, 2), (3, 4, 5), (6, 7, 8)])
    obj = bpy.data.objects.new('Visibility fixture', mesh)
    collection.objects.link(obj)
    shared = bpy.data.materials.new('Shared slot material')
    mesh.materials.append(shared)
    mesh.materials.append(shared)
    mesh.materials.append(bpy.data.materials.new('Another material'))
    for index, polygon in enumerate(mesh.polygons):
        polygon.material_index = index

    assert add_visibility_modifier(obj, []) is None
    modifier = add_visibility_modifier(obj, [0, 2])
    bpy.context.view_layer.update()
    assert [poly.material_index for poly in mesh.polygons] == [0, 1, 2]
    assert [slot.material for slot in obj.material_slots][:2] == [shared, shared]
    evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    assert [poly.material_index for poly in evaluated.data.polygons] == [1]
    modifier.show_viewport = False
    bpy.context.view_layer.update()
    evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    assert [poly.material_index for poly in evaluated.data.polygons] == [0, 1, 2]


bpy.ops.wm.read_factory_settings(use_empty=True)
collection = bpy.context.scene.collection
test_attachments(collection)
test_authored_socket(collection)
test_visibility(collection)
print('ATELIER_SCENE_PRESENTATION_NATIVE_OK')
