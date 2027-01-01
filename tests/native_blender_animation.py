# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Native Action transfer probe for Blender 4.2 and newer.

Run with blender --background --factory-startup --disable-autoexec
--python-exit-code 1 --python tests/native_blender_animation.py.
"""
from math import floor, isclose
from pathlib import Path
import sys
import tempfile

import bpy
from mathutils import Matrix, Quaternion, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'atelier/blender'))


def create_rig(name, align, roll):
    data = bpy.data.armatures.new(name)
    obj = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    points = (
        ('Root', (0, 0, 0), (0, 1, 0), None),
        ('Arm', (0, 1, 0), (0, 2, 0), 'Root'),
        ('Leg', (1, 0, 0), (1, 0, 1), 'Root'),
        ('Hand', (0, 2, 0), (0, 2, 1), 'Arm'),
    )
    for name, head, tail, parent in points:
        bone = data.edit_bones.new(name)
        bone.head = align @ Vector(head)
        bone.tail = align @ Vector(tail)
        bone.roll = roll
        bone.parent = data.edit_bones[parent] if parent else None
    bpy.ops.object.mode_set(mode='OBJECT')
    return obj


def pose_delta(obj, name):
    return obj.pose.bones[name].matrix @ obj.data.bones[name].matrix_local.inverted()


def matrices_close(actual, expected, tolerance=1e-4):
    return max(abs(actual[row][col] - expected[row][col]) for row in range(4) for col in range(4)) < tolerance


with tempfile.TemporaryDirectory(prefix='atelier-blender-animation-') as directory:
    source_path = str(Path(directory) / 'porting-scene.blend')
    align = Matrix.Translation(Vector((3, -2, 1))) @ Matrix.Rotation(.7, 4, 'Z') @ Matrix.Scale(.5, 4)
    source = create_rig('RivalsPorting source skeleton', Matrix.Identity(4), .2)
    for name in ('Root', 'Arm'):
        bone = source.pose.bones[name]
        for frame, offset, angle in ((1, (0, 0, 0), 0), (9, (.1, .4, 0), .9)):
            bone.location = offset
            bone.rotation_quaternion = Quaternion(Vector((1, 0, 0)), angle)
            bone.keyframe_insert(data_path='location', frame=frame)
            bone.keyframe_insert(data_path='rotation_quaternion', frame=frame)
    source.animation_data.action.name = 'Captured game move'
    bpy.context.scene.render.fps = 30
    expected = {}
    for frame in (1, 5, 9):
        bpy.context.scene.frame_set(frame)
        expected[frame] = align @ pose_delta(source, 'Hand') @ align.inverted()
    bpy.ops.wm.save_as_mainfile(filepath=source_path)
    multi_action_path = str(Path(directory) / 'multi-action.blend')
    second_action = source.animation_data.action.copy()
    second_action.name = 'Second move'
    second_action.use_fake_user = True
    bpy.ops.wm.save_as_mainfile(filepath=multi_action_path)
    bpy.data.actions.remove(second_action)
    broken_path = str(Path(directory) / 'invalid-quaternion.blend')
    bone = source.pose.bones['Root']
    bone.rotation_quaternion = (0, 0, 0, 0)
    bone.keyframe_insert(data_path='rotation_quaternion', frame=5)
    bpy.ops.wm.save_as_mainfile(filepath=broken_path)
    long_path = str(Path(directory) / 'excessive-clip.blend')
    bone.keyframe_insert(data_path='location', frame=900_000)
    bpy.ops.wm.save_as_mainfile(filepath=long_path)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    target = create_rig('Atelier exported skeleton', align, 1.2)
    target['atelier_game_rel'] = 'Game/SK_Test'
    target.pose.bones['Arm'].rotation_mode = 'XYZ'
    target.pose.bones['Arm'].keyframe_insert(data_path='rotation_euler', frame=1)
    previous = target.animation_data.action
    previous.name = 'Unrelated local action'
    objects = set(bpy.data.objects)
    bpy.context.scene.frame_set(4)

    from scene_animation import _choice_items, register, transfer_action, unregister
    assert _choice_items(str(Path(directory) / 'deleted-source.blend'), 0) == ()
    register()
    try:
        outcome = bpy.ops.atelier.import_game_animation(filepath=source_path)
        assert outcome == {'FINISHED'}, outcome
    finally:
        unregister()

    imported = target.animation_data.action
    assert imported != previous and imported.name.startswith('Captured game move')
    assert previous.use_fake_user and previous in bpy.data.actions.values()
    assert bpy.context.scene.frame_current == 4
    assert target.pose.bones['Arm'].rotation_mode == 'XYZ'
    assert target['atelier_game_rel'] == 'Game/SK_Test'
    assert set(bpy.data.objects) == objects and not bpy.data.libraries
    assert set(bpy.data.actions) == {previous, imported}
    assert len(bpy.data.armatures) == 1
    assert (imported.frame_range[0], imported.frame_range[1]) == (1, 9)

    for frame, matrix in expected.items():
        bpy.context.scene.frame_set(frame)
        actual = pose_delta(target, 'Hand')
        assert matrices_close(actual, matrix), (frame, actual, matrix)

    for invalid, message in ((broken_path, 'invalid quaternion'), (long_path, 'shorter Action')):
        try:
            transfer_action(invalid, target)
        except ValueError as error:
            assert message in str(error), str(error)
        else:
            raise AssertionError(f'An invalid Action was accepted from {invalid}.')
        assert target.animation_data.action == imported and not bpy.data.libraries

    target.data.bones['Arm'].name = 'Incompatible arm'
    try:
        transfer_action(source_path, target)
    except ValueError as error:
        assert 'Arm' in str(error), str(error)
    else:
        raise AssertionError('An incompatible skeleton was accepted.')
    assert target.animation_data.action == imported and not bpy.data.libraries
    assert set(bpy.data.actions) == {previous, imported}
    assert len(bpy.data.armatures) == 1

    target.data.bones['Incompatible arm'].name = 'Arm'
    scene = bpy.context.scene
    scene.render.fps = 24
    scene.render.fps_base = 1.001
    scene.frame_start, scene.frame_end = 1, 222
    scene.frame_set(4)
    timeline = (scene.render.fps, scene.render.fps_base, scene.frame_start, scene.frame_end, scene.frame_current)
    fps_ratio = scene.render.fps / scene.render.fps_base / 30
    register()
    try:
        outcome = bpy.ops.atelier.import_game_animation(filepath=source_path, source_fps=30.0)
        assert outcome == {'FINISHED'}, outcome
    finally:
        unregister()
    retimed = target.animation_data.action
    assert imported.use_fake_user and retimed != imported
    assert timeline == (scene.render.fps, scene.render.fps_base, scene.frame_start, scene.frame_end, scene.frame_current)
    assert retimed.frame_range[0] == 1 and isclose(retimed.frame_range[1], 1 + 8 * fps_ratio, abs_tol=1e-5)
    for source_frame, matrix in expected.items():
        frame = 1 + (source_frame - 1) * fps_ratio
        scene.frame_set(floor(frame), subframe=frame % 1)
        actual = pose_delta(target, 'Hand')
        assert matrices_close(actual, matrix), (frame, actual, matrix)

    # Partial operator arguments (action_name only on a single-armature file) must apply directly.
    register()
    try:
        outcome = bpy.ops.atelier.import_game_animation(filepath=multi_action_path, action_name='Second move')
        assert outcome == {'FINISHED'}, outcome
    finally:
        unregister()
    assert target.animation_data.action.name.startswith('Second move')

print('ATELIER_ANIMATION_NATIVE_OK', bpy.app.version_string)
