# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Import the same staged scene into a running or background Blender."""
import json
import math
from pathlib import Path

import bpy
from mathutils import Matrix

if __package__:
    from .material_nodes import wire_material
    from .scene_presentation import add_visibility_modifier, attach_part
    from .tracking import restore_tracking, strip_tracking
else:
    from material_nodes import wire_material
    from scene_presentation import add_visibility_modifier, attach_part
    from tracking import restore_tracking, strip_tracking


def _wire_materials(objects, path, stage):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    slots = data.get('slots', {})
    reports, warnings, hidden = [], [], []
    wired, images = set(), set()
    for obj in objects:
        if obj.type != 'MESH':
            continue
        hidden_slots = []
        for index, slot in enumerate(obj.material_slots):
            material = slot.material
            if material is None:
                warnings.append(f'{obj.name}: material slot {index + 1} is empty')
                continue
            name = material.name
            key = material.get('atelier_slot', name)
            row = slots.get(key)
            # Older GLBs have no slot metadata. Blender may suffix repeated import names.
            if row is None and 'atelier_slot' not in material:
                suffix = name.rsplit('.', 1)
                if len(suffix) == 2 and suffix[1].isdigit():
                    row = slots.get(suffix[0])
            if not row:
                warnings.append(name + ': no matching material manifest entry')
                continue
            presentation_hidden = row.get('presentation_only_hidden')
            if presentation_hidden:
                hidden_slots.append(index)
            if material in wired:
                continue
            wired.add(material)
            allowed = []
            for entry in row.get('maps', []):
                filename = entry.get('path')
                if not filename or not Path(filename).is_file() or not Path(filename).resolve().is_relative_to(stage):
                    warnings.append(f"{name}: unavailable texture {entry.get('param')}")
                    continue
                allowed.append(entry)
            try:
                report = wire_material(material, {
                    **row, 'maps': allowed,
                    'hidden': bool(row.get('hidden') and not presentation_hidden),
                })
            except Exception as error:
                warnings.append(name + ': material graph could not be built: ' + str(error))
                continue
            report['slot'] = key
            if presentation_hidden:
                report['hidden'] = True
            reports.append(report)
            images.update(node.image for node in material.node_tree.nodes
                          if node.type == 'TEX_IMAGE' and node.image)
        if hidden_slots:
            hidden.append((obj, hidden_slots))
    return {'materials': reports, 'images': sum(row['textures'] for row in reports),
            'blender': bpy.app.version_string, 'missing_images': warnings}, hidden, images


def import_part(part, stage):
    before = set(bpy.data.objects)
    path = part['glb']
    prepared_path, tracking = strip_tracking(path)
    try:
        options = {}
        if 'disable_bone_shape' in bpy.ops.import_scene.gltf.get_rna_type().properties.keys():
            options['disable_bone_shape'] = True
        bpy.ops.import_scene.gltf(filepath=prepared_path, **options)
    finally:
        if prepared_path != path:
            Path(prepared_path).unlink(missing_ok=True)
    added = set(bpy.data.objects) - before
    # Some importers create a shared hidden display shape for bones.
    shapes = {bone.custom_shape for obj in added if obj.type == 'ARMATURE' and obj.pose
              for bone in obj.pose.bones if bone.custom_shape is not None}
    objects = sorted(added - shapes, key=lambda obj: obj.name)
    meshes = [obj for obj in objects if obj.type == 'MESH']
    if not meshes:
        raise RuntimeError('Imported GLB contained no usable mesh')
    if tracking is not None:
        for obj in meshes:
            restore_tracking(obj.data, tracking)

    label = str(part.get('name') or 'Atelier part')[:100]
    collection = bpy.data.collections.new(label)
    bpy.context.scene.collection.children.link(collection)
    rotation = Matrix.Rotation(math.pi / 2, 4, 'X')
    transform = rotation @ Matrix(part['transform']) @ rotation.inverted()
    for obj in objects:
        for owner in list(obj.users_collection):
            owner.objects.unlink(obj)
        collection.objects.link(obj)
        obj['atelier_game_rel'] = part.get('game_rel', '')
        if obj.parent is None:
            obj.matrix_world = transform @ obj.matrix_world

    report, hidden, images = _wire_materials(objects, part['materials'], stage)
    return objects, collection, report, hidden, images


def attach_parts(imports):
    """Link props to the body within this import, even in a populated live scene."""
    body = next((objects for part, objects, _ in imports if part.get('anchor') == 'body'), None)
    if body is None:
        return []
    warnings = []
    rotation = Matrix.Rotation(math.pi / 2, 4, 'X')
    for part, objects, collection in imports:
        anchor = part.get('anchor')
        if not anchor or anchor == 'body':
            continue
        offset = part.get('socket_offset')
        if offset is not None:
            offset = rotation @ Matrix(offset) @ rotation.inverted()
        socket = attach_part(body, objects, anchor, collection,
                             socket_name=part.get('socket'), socket_offset=offset)
        if socket is None:
            warnings.append(f"{collection.name}: could not attach to Blender bone {anchor}")
    return warnings


def apply_visibility(hidden):
    for obj, hidden_slots in hidden:
        add_visibility_modifier(obj, hidden_slots)
