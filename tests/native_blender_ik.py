# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Native tests for posing exported rigs whose display tails do not align with joints.

Run with blender --background --factory-startup --disable-autoexec
--python-exit-code 1 --python tests/native_blender_ik.py.
"""
from pathlib import Path
import sys

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'atelier/blender'))
from scene_ik import add_ik_controls, register, set_ik_enabled, unregister


def create_rig():
    bones = bpy.data.armatures.new('Cooked Rig')
    rig = bpy.data.objects.new('Atelier Costume', bones)
    bpy.context.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    rig['atelier_game_rel'] = 'Characters/1029/1029001/Meshes/10290/SK_10290_1029001'
    bpy.ops.object.mode_set(mode='EDIT')
    root = bones.edit_bones.new('pelvis')
    root.head, root.tail = (0, 0, 0), (0, 0, 1)
    chains = {
        'arm': (('upperarm', (1, 0, 2.5)), ('lowerarm', (1.5, .2, 2.2)), ('hand', (2, 0, 2))),
        'leg': (('thigh', (.2, 0, 2)), ('calf', (.2, .2, 1)), ('foot', (.2, 0, 0))),
    }
    for side, sign in (('l', 1), ('r', -1)):
        for chain in chains.values():
            parent = root
            for joint, (x, y, z) in chain:
                bone = bones.edit_bones.new(f'{joint}_{side}')
                bone.head = (sign * x, y, z)
                bone.tail = bone.head + Vector((0, .09, -.01))
                bone.roll = .4
                bone.parent = parent
                parent = bone
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.context.view_layer.update()
    return rig


def close(left, right, tolerance=1e-4):
    return max(abs(a - b) for row_l, row_r in zip(left, right) for a, b in zip(row_l, row_r)) < tolerance


def pose_snapshot(rig, original):
    return {name: rig.pose.bones[name].matrix.copy() for name in original}


rig = create_rig()
original = {bone.name: (bone.matrix_local.copy(), bone.parent.name if bone.parent else None, bone.use_deform)
            for bone in rig.data.bones}
before = pose_snapshot(rig, original)
register()
try:
    assert bpy.ops.atelier.ik_controls(operation='ADD') == {'FINISHED'}
finally:
    unregister()

for name, (matrix, parent, deform) in original.items():
    bone = rig.data.bones[name]
    assert close(bone.matrix_local, matrix)
    assert (bone.parent.name if bone.parent else None) == parent and bone.use_deform == deform
added = [bone for bone in rig.data.bones if bone.name not in original]
assert added and not any(bone.use_deform for bone in added)
assert len(rig.data.collections['Atelier IK Controls'].bones) == 8
for name, pose in pose_snapshot(rig, original).items():
    assert close(before[name], pose), (name, before[name], pose)

for target_name, original_name in (('Atelier Hand IK.L', 'hand_l'), ('Atelier Foot IK.R', 'foot_r')):
    control = rig.pose.bones[target_name]
    initial = rig.pose.bones[original_name].head.copy()
    transform = control.matrix.copy()
    transform.translation.y += .11
    control.matrix = transform
    bpy.context.view_layer.update()
    moved = rig.pose.bones[original_name].head.copy()
    assert (moved - initial).length > .05, (target_name, initial, moved)
    assert (moved - control.head).length < .002, (target_name, moved, control.head)

pole = rig.pose.bones['Atelier Elbow Pole.L']
elbow = rig.pose.bones['lowerarm_l'].head.copy()
transform = pole.matrix.copy()
transform.translation.z += .35
pole.matrix = transform
bpy.context.view_layer.update()
assert (elbow - rig.pose.bones['lowerarm_l'].head).length > .03
assert (rig.pose.bones['hand_l'].head - rig.pose.bones['Atelier Hand IK.L'].head).length < .002

assert set_ik_enabled(rig, False) == 4
bpy.context.view_layer.update()
for name, pose in pose_snapshot(rig, original).items():
    assert close(before[name], pose), (name, before[name], pose)
assert set_ik_enabled(rig, True) == 4
bpy.context.view_layer.update()
assert (rig.pose.bones['hand_l'].head - rig.pose.bones['Atelier Hand IK.L'].head).length < .002
assert add_ik_controls(rig) == 0
assert len(rig.data.bones) == len(original) + len(added)

other = create_rig()
other.pose.bones['upperarm_l'].rotation_mode = 'XYZ'
other.pose.bones['upperarm_l'].rotation_euler.z = .5
bpy.context.view_layer.update()
scene_pose = pose_snapshot(other, original)
assert add_ik_controls(other) == 4
assert not other.data.collections['Atelier IK Controls'].is_visible
for name, pose in pose_snapshot(other, original).items():
    assert close(scene_pose[name], pose), (name, scene_pose[name], pose)

# Broken IK chains must not flip collection visibility when set_ik_enabled fails.
for bone in other.pose.bones:
    for item in list(bone.constraints):
        bone.constraints.remove(item)
assert set_ik_enabled(other, True) == 0
assert not other.data.collections['Atelier IK Controls'].is_visible

# A hidden active rig with shared armature data must fail cleanly without leaking a copy.
hidden = create_rig()
shared_copy = bpy.data.objects.new('Linked Copy', hidden.data)
bpy.context.collection.objects.link(shared_copy)
original_data = hidden.data
armature_count = len(bpy.data.armatures)
hidden.hide_set(True)
try:
    add_ik_controls(hidden)
except ValueError as error:
    assert 'Unhide' in str(error), str(error)
    assert hidden.data is original_data and len(bpy.data.armatures) == armature_count
else:
    raise AssertionError('Adding IK to a hidden rig should fail cleanly')
print('ATELIER_IK_NATIVE_OK', bpy.app.version_string, len(added))
