# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Assemble a portable costume scene from staged geometry in one Blender run."""
import json
from pathlib import Path
import sys

import bpy
import numpy as np

scripts = Path(__file__).resolve().parent
sys.path[:0] = [str(scripts), str(scripts / 'atelier_live_bridge')]
from scene_import import apply_visibility, attach_parts, import_part


def _positions(mesh):
    coordinates = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
    mesh.vertices.foreach_get('co', coordinates)
    return coordinates.reshape(-1, 3)


def _mesh_audit(obj, depsgraph):
    base = obj.data
    evaluated = obj.evaluated_get(depsgraph)
    try:
        rested = evaluated.to_mesh()
        if len(base.vertices) != len(rested.vertices):
            raise RuntimeError('The Blender bind pose changed the vertex count: ' + obj.name)
        error = float(np.linalg.norm(_positions(base) - _positions(rested), axis=1).max(initial=0))
        if not np.isfinite(error) or error > 1e-4:
            raise RuntimeError('The Blender bind pose changed the resting surface: ' + obj.name)
    finally:
        evaluated.to_mesh_clear()
    return {'name': obj.name, 'game_rel': obj['atelier_game_rel'], 'vertices': len(base.vertices),
            'materials': [slot.material.name if slot.material else None for slot in obj.material_slots],
            'deformation_rig': any(mod.type == 'ARMATURE' and mod.object for mod in obj.modifiers),
            'rest_deformation_error': error}


def assemble(manifest_path):
    manifest_path = Path(manifest_path).resolve()
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    imports, hidden, material_reports, meshes, rigs = [], [], [], [], []
    for part in manifest['parts']:
        objects, collection, report, slots, _ = import_part(part, manifest_path.parent)
        part_rigs = {obj for obj in objects if obj.type == 'ARMATURE' and obj.data.bones}
        for obj in objects:
            if obj.type == 'MESH' and not any(mod.type == 'ARMATURE' and mod.object in part_rigs
                                              for mod in obj.modifiers):
                raise ValueError('Portable Blender export requires a deformation rig for ' + part['game_rel'])
        if report['missing_images']:
            raise ValueError('Blender export could not build every material: ' +
                             '; '.join(report['missing_images']))
        if not report['materials']:
            raise ValueError('No Blender material graph was generated for ' + part['game_rel'])
        material_reports.append(report)
        hidden.extend(slots)
        imports.append((part, objects, collection))
        for obj in objects:
            obj.name = collection.name + ' · ' + obj.name
            if obj.type == 'MESH':
                meshes.append(obj)
                obj.hide_viewport = obj.hide_render = obj.hide_select = False
            if obj.type == 'ARMATURE':
                rigs.append({'name': obj.name, 'bones': len(obj.data.bones), 'reference_only': False,
                             'nonzero_bone_heads': sum(bone.head_local.length > 1e-6 for bone in obj.data.bones)})

    warnings = attach_parts(imports)
    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    mesh_reports = [_mesh_audit(obj, depsgraph) for obj in meshes]
    apply_visibility(hidden)

    bpy.ops.file.pack_all()
    images = [{'name': image.name, 'packed': bool(image.packed_file), 'size': list(image.size)}
              for image in bpy.data.images if image.source == 'FILE']
    unconnected = [material.name + ': ' + node.label for material in bpy.data.materials
                   if material.node_tree is not None for node in material.node_tree.nodes
                   if node.type == 'TEX_IMAGE' and node.image and not any(socket.links for socket in node.outputs)]
    if unconnected or any(not image['packed'] or min(image['size']) <= 0 for image in images):
        raise RuntimeError('Portable scene has disconnected, missing or unpacked textures')
    for area in bpy.context.screen.areas if bpy.context.screen else []:
        if area.type == 'VIEW_3D':
            area.spaces.active.shading.type = 'MATERIAL'
    bpy.ops.wm.save_as_mainfile(filepath=manifest['output'])

    report = {'blender': bpy.app.version_string, 'meshes': mesh_reports, 'images': images,
              'unconnected_textures': unconnected, 'armatures': rigs, 'materials': material_reports,
              'warnings': warnings, 'game_physics_simulated': False}
    Path(manifest['report']).write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(f'PORT_OK {len(mesh_reports)} meshes, {len(images)} packed textures')


if __name__ == '__main__':
    assemble(sys.argv[sys.argv.index('--') + 1])
