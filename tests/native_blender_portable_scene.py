# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Exercise the single-pass Blender assembler on a staged body and two prop instances."""
import json
from pathlib import Path
import sys
import tempfile

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'atelier/blender'))
from assemble_studio import assemble


def export_part(path, side_bones, names):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig_data = bpy.data.armatures.new('Rig')
    rig = bpy.data.objects.new('Rig', rig_data)
    bpy.context.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode='EDIT')
    root = rig_data.edit_bones.new('root')
    root.head, root.tail = (0, 0, 0), (0, 0, 1)
    for side, x in side_bones:
        socket = rig_data.edit_bones.new(side)
        socket.head, socket.tail = (x, 0, 1), (x, 0, 2)
        socket.parent = root
    bpy.ops.object.mode_set(mode='OBJECT')

    mesh = bpy.data.meshes.new('Mesh')
    mesh.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0),
                      (2, 0, 0), (3, 0, 0), (2, 1, 0)], [], [(0, 1, 2), (3, 4, 5)])
    mesh.attributes.new('_ATELIER_MORPH_ID', 'FLOAT', 'POINT').data.foreach_set('value', list(range(6)))
    rest = [value for vert in mesh.vertices for value in vert.co]
    mesh.attributes.new('_ATELIER_MORPH_REST', 'FLOAT_VECTOR', 'POINT').data.foreach_set('vector', rest)
    mesh.attributes.new('_ATELIER_MORPH_LOD', 'FLOAT', 'POINT').data.foreach_set('value', [3] * 6)
    for name in names:
        material = bpy.data.materials.new(name)
        material['atelier_slot'] = name
        mesh.materials.append(material)
    mesh.polygons[1].material_index = len(names) - 1
    obj = bpy.data.objects.new('Geometry', mesh)
    bpy.context.collection.objects.link(obj)
    obj.parent = rig
    obj.modifiers.new('Armature', 'ARMATURE').object = rig
    obj.vertex_groups.new(name='root').add(list(range(6)), 1.0, 'REPLACE')
    bpy.ops.export_scene.gltf(filepath=str(path), export_format='GLB',
                              export_extras=True, export_attributes=True)


def evaluated_faces(obj):
    evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    try:
        return len(evaluated.to_mesh().polygons)
    finally:
        evaluated.to_mesh_clear()


with tempfile.TemporaryDirectory(prefix='atelier-native-portable-') as scratch:
    work = Path(scratch)
    body, prop, png = work / 'body.glb', work / 'prop.glb', work / 'diffuse.png'
    export_part(body, [('weapon_r', 1), ('weapon_l', -1)], ['Shared', 'Shared.001'])
    export_part(prop, [], ['Shared'])
    image = bpy.data.images.new('Fixture', 8, 8)
    image.generated_color = (.25, .5, .75, 1)
    image.filepath_raw = str(png)
    image.file_format = 'PNG'
    image.save()
    textures = [{'param': 'BaseColor', 'role': 'basecolor', 'path': str(png)}]
    body_mats, prop_mats = work / 'body.json', work / 'prop.json'
    body_mats.write_text(json.dumps({'slots': {
        'Shared': {'maps': textures, 'mi': 'body'},
        'Shared.001': {'maps': textures, 'mi': 'embedded', 'hidden': True,
                       'presentation_only_hidden': True},
    }}), encoding='utf-8')
    prop_mats.write_text(json.dumps({'slots': {'Shared': {'maps': textures, 'mi': 'prop'}}}),
                         encoding='utf-8')
    parts = [{'name': label, 'game_rel': key, 'glb': str(path), 'materials': str(materials),
              'transform': [list(row) for row in matrix], 'anchor': anchor}
             for label, key, path, materials, matrix, anchor in (
                 ('Body', 'Meshes/Body', body, body_mats, Matrix.Identity(4), 'body'),
                 ('Prop right', 'Meshes/Prop', prop, prop_mats, Matrix.Translation((1, .3, 0)), 'weapon_r'),
                 ('Prop left', 'Meshes/Prop', prop, prop_mats, Matrix.Translation((-1, 0, 0)), 'weapon_l'),
             )]
    parts[1].update(socket='WeaponPoint',
                    socket_offset=[list(row) for row in Matrix.Translation((0, .3, 0))])
    path, report, output = work / 'manifest.json', work / 'report.json', work / 'scene.blend'
    path.write_text(json.dumps({'parts': parts, 'report': str(report), 'output': str(output)}),
                    encoding='utf-8')
    assemble(path)
    audit = json.loads(report.read_text(encoding='utf-8'))
    assert len(audit['meshes']) == 3 and len(audit['armatures']) == 3
    assert all(row['deformation_rig'] and row['rest_deformation_error'] < 1e-4 for row in audit['meshes'])
    assert not audit['warnings'], audit
    assert [[row['slot'] for row in part['materials']] for part in audit['materials']] == [
        ['Shared', 'Shared.001'], ['Shared'], ['Shared'],
    ]
    assert len(audit['images']) == 1 and audit['images'][0]['packed'], audit
    png.unlink()
    bpy.ops.wm.open_mainfile(filepath=str(output), use_scripts=False)
    body_objects = bpy.data.collections['Body'].objects
    rig = next(obj for obj in body_objects if obj.type == 'ARMATURE')
    body_mesh = next(obj for obj in body_objects if obj.type == 'MESH')
    assert len(body_mesh.data.attributes['_ATELIER_MORPH_REST'].data) == len(body_mesh.data.vertices)
    assert {row.value for row in body_mesh.data.attributes['_ATELIER_MORPH_LOD'].data} == {3}
    assert len(body_mesh.data.polygons) == 2 and evaluated_faces(body_mesh) == 1
    visibility = next(modifier for modifier in body_mesh.modifiers if modifier.type == 'NODES')
    visibility.show_viewport = False
    bpy.context.view_layer.update()
    assert evaluated_faces(body_mesh) == 2
    assert all(image.packed_file is not None for image in bpy.data.images if image.source == 'FILE')

    right, left = (next(obj for obj in bpy.data.collections[part].objects if obj.type == 'ARMATURE')
                   for part in ('Prop right', 'Prop left'))
    assert right.parent.parent_bone == 'weapon_r' and left.parent.parent_bone == 'weapon_l'
    assert right.parent.name == 'Atelier Socket · WeaponPoint'
    rest_left = left.matrix_world.translation.copy()
    rest_right = right.matrix_world.translation.copy()
    rig.pose.bones['weapon_r'].location = (0, 0.25, 0)
    bpy.context.view_layer.update()
    assert (right.matrix_world.translation - rest_right).length > .2
    assert (left.matrix_world.translation - rest_left).length < 1e-5
    assert (rest_right - Vector((1, 0, .3))).length < 1e-5
    assert (rest_left - Vector((-1, 0, 0))).length < 1e-5
    print('ATELIER_PORTABLE_SCENE_NATIVE_OK')
