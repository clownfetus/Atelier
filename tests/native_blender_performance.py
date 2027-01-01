# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Check that a costume can use a saved performance scene's timing and cameras."""
from pathlib import Path
import sys
import tempfile

import bpy
from mathutils import Matrix, Quaternion, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'atelier' / 'blender'))
from scene_performance import import_performance, register, unregister


def actor(name, scene, bind_transform):
    rig_data = bpy.data.armatures.new(name)
    rig = bpy.data.objects.new(name, rig_data)
    scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode='EDIT')
    root = rig_data.edit_bones.new('root')
    root.head = bind_transform @ Vector((0, 0, 0))
    root.tail = bind_transform @ Vector((0, 0, 1))
    for bone_name, head, tail in (
            ('arm', (0, 0, 1), (1, 0, 1)),
            ('leg', (0, 0, 0), (0, 1, 0)),
            ('knee', (0, 1, 0), (0, 1, -1))):
        bone = rig_data.edit_bones.new(bone_name)
        bone.head = bind_transform @ Vector(head)
        bone.tail = bind_transform @ Vector(tail)
        bone.parent = root
    bpy.ops.object.mode_set(mode='OBJECT')
    data = bpy.data.meshes.new(name)
    data.from_pydata([(0, 0, 1), (1, 0, 1), (0, 1, 1)], [], [(0, 1, 2)])
    data.transform(bind_transform)
    mesh = bpy.data.objects.new(name + ' Body', data)
    scene.collection.objects.link(mesh)
    mesh.parent = rig
    mesh.modifiers.new('Skinning', 'ARMATURE').object = rig
    mesh.vertex_groups.new(name='arm').add([0, 1, 2], 1, 'REPLACE')
    return rig, mesh


bpy.ops.wm.read_factory_settings(use_empty=True)
target_scene = bpy.context.scene
target, body = actor('Atelier rig', target_scene, Matrix.Identity(4))
bpy.ops.object.mode_set(mode='EDIT')
unused = target.data.edit_bones.new('Unused group')
unused.head, unused.tail = (0, 0, 0), (0, 0, 1)
bpy.ops.object.mode_set(mode='OBJECT')
body.vertex_groups.new(name='Unused group')
material = bpy.data.materials.new('Atelier costume')
body.data.materials.append(material)
target_scene.render.fps = 24

source_scene = bpy.data.scenes.new('Performance')
bpy.context.window.scene = source_scene
source_scene.render.fps = 30
bind = Matrix.Translation((2, 1, 3)) @ Matrix.Rotation(.6, 4, 'Z') @ Matrix.Scale(.5, 4)
performer, _ = actor('Performance rig', source_scene, bind)
bone = performer.pose.bones['arm']
bone.rotation_mode = 'QUATERNION'
bone.rotation_quaternion = Quaternion()
bone.keyframe_insert('rotation_quaternion', frame=1)
bone.rotation_quaternion = Quaternion((0, 0, 1), .8)
bone.keyframe_insert('rotation_quaternion', frame=10)
clip = performer.animation_data.action
track = performer.animation_data.nla_tracks.new()
track.strips.new(clip.name, 10, clip)
performer.animation_data.action = None

prop = bpy.data.objects.new('Held prop', None)
source_scene.collection.objects.link(prop)
prop.parent = performer
prop.parent_type = 'BONE'
prop.parent_bone = 'arm'
prop_data = bpy.data.meshes.new('Prop geometry')
prop_data.from_pydata([(0, 0, 1), (1, 0, 1), (0, 1, 1)], [], [(0, 1, 2)])
prop_mesh = bpy.data.objects.new('Rigged prop surface', prop_data)
source_scene.collection.objects.link(prop_mesh)
prop_mesh.parent = prop
prop_mesh.modifiers.new('Skinning', 'ARMATURE').object = performer
for time, name in ((1, 'Opening camera'), (12, 'Closing camera')):
    camera = bpy.data.objects.new(name, bpy.data.cameras.new(name))
    source_scene.collection.objects.link(camera)
    source_scene.timeline_markers.new(name, frame=time).camera = camera
source_scene.camera = source_scene.objects['Opening camera']

with tempfile.TemporaryDirectory(prefix='atelier-performance-') as folder:
    path = Path(folder) / 'Authored performance.blend'
    bpy.data.libraries.write(str(path), {source_scene})
    bpy.context.window.scene = target_scene
    bpy.context.view_layer.update()
    imported = import_performance(str(path), target, target_scene)
    assert imported != target_scene and bpy.context.scene == target_scene
    assert len(target_scene.objects) == 2 and body.parent == target and target_scene.render.fps == 24
    assert imported.render.fps == 30 and len(imported.timeline_markers) == 2
    assert all(marker.camera.type == 'CAMERA' for marker in imported.timeline_markers)
    costume = next(obj for obj in imported.objects if obj.name.startswith('Atelier rig Body'))
    assert costume.data is not body.data and costume.data.materials[0] != material
    source_rig = costume.modifiers[0].object
    assert len(source_rig.animation_data.nla_tracks[0].strips) == 1
    prop = next(obj for obj in imported.objects if obj.name.startswith('Held prop'))
    assert (prop.parent, prop.parent_bone) == (source_rig, 'arm')
    prop_mesh = next(obj for obj in imported.objects if obj.name.startswith('Rigged prop surface'))
    assert prop_mesh.parent == prop and not prop_mesh.hide_render
    donors = [obj for obj in imported.objects if obj.name.startswith('Performance rig Body')]
    assert len(donors) == 1 and donors[0].hide_render
    assert max(abs(costume.matrix_basis[i][j] - bind[i][j]) for i in range(4) for j in range(4)) < 1e-4

    bpy.context.window.scene = imported
    bpy.context.view_layer.update()
    imported.frame_set(10)
    initial = prop.matrix_world.copy()
    imported.frame_set(19)
    assert imported.camera.name.startswith('Closing camera')
    assert max(abs(initial[i][j] - prop.matrix_world[i][j]) for i in range(4) for j in range(4)) > .1

    bpy.context.window.scene = target_scene
    register()
    try:
        props = bpy.ops.atelier.import_performance.get_rna_type().properties
        assert props['scene_name'].is_skip_save and props['rig_name'].is_skip_save
        assert bpy.ops.atelier.import_performance(filepath=str(path), rig_name=performer.name) == {'FINISHED'}
        assert bpy.context.scene != target_scene
    finally:
        unregister()

    # Scripted drivers inside embedded shader node trees must be rejected and rolled back.
    bpy.context.window.scene = source_scene
    scripted_mat = bpy.data.materials.new('Scripted Shader')
    scripted_mat.use_nodes = True
    val_node = scripted_mat.node_tree.nodes.new('ShaderNodeValue')
    driver = val_node.outputs[0].driver_add('default_value').driver
    driver.type = 'SCRIPTED'
    driver.expression = "__import__('os').name"
    source_scene.objects['Rigged prop surface'].data.materials.append(scripted_mat)
    scripted_path = Path(folder) / 'Scripted node driver.blend'
    bpy.data.libraries.write(str(scripted_path), {source_scene})
    bpy.context.window.scene = target_scene
    scenes = set(bpy.data.scenes)
    try:
        import_performance(str(scripted_path), target, target_scene)
    except ValueError as error:
        assert 'Python script' in str(error), str(error)
        assert set(bpy.data.scenes) == scenes
    else:
        raise AssertionError('A scripted shader node-tree driver was accepted')

    # An incompatible weighted bone fails after append and rolls back the new scene.
    bpy.context.window.scene = target_scene
    bpy.context.view_layer.objects.active = target
    bpy.ops.object.mode_set(mode='EDIT')
    missing = target.data.edit_bones.new('missing')
    missing.head, missing.tail = (0, 0, 0), (0, 0, 1)
    bpy.ops.object.mode_set(mode='OBJECT')
    body.vertex_groups.new(name='missing').add([0], 1, 'REPLACE')
    scenes = set(bpy.data.scenes)
    try:
        import_performance(str(path), target, target_scene)
    except ValueError:
        assert set(bpy.data.scenes) == scenes
    else:
        raise AssertionError('An incompatible costume was accepted')
    print('ATELIER_PERFORMANCE_NATIVE_OK')
