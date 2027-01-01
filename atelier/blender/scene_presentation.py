# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Blender-only presentation for assembled costume scenes."""

import bpy
from mathutils import Matrix


def attach_part(body_objects, part_objects, anchor, collection, *, socket_name=None, socket_offset=None):
    """Attach an already positioned part to a body bone without moving its rest pose.

    RivalsPorting's UEFormat socket import is the reference for a named,
    bone-parented attachment. An Empty keeps the original armatures intact.
    """
    rig = next((obj for obj in body_objects
                if obj.type == 'ARMATURE' and anchor in obj.data.bones), None)
    roots = [obj for obj in part_objects if obj.parent is None]
    if rig is None or not roots:
        return None

    bpy.context.view_layer.update()
    bone = rig.data.bones[anchor]
    rest_bone_world = rig.matrix_world @ bone.matrix_local
    rest_socket_world = rest_bone_world if socket_offset is None else socket_offset @ rest_bone_world
    socket = bpy.data.objects.new(f'Atelier Socket · {socket_name or anchor}', None)
    collection.objects.link(socket)
    socket.empty_display_type = 'ARROWS'
    socket.empty_display_size = 0.06
    socket.parent = rig
    socket.parent_type = 'BONE'
    socket.parent_bone = anchor
    if bone.use_relative_parent:
        # Relative parenting supplies the pose delta, so provide the rest frame.
        parent_adjustment = bone.matrix_local
    else:
        # Blender places a bone-parented object at the tail by default.
        head_tail = getattr(socket, 'parent_bone_head_tail_factor', 1.0)
        parent_adjustment = Matrix.Translation((0, -bone.length * head_tail, 0))
    if socket_offset is not None:
        # The full matrix retains offsets even when rotation and scale create shear.
        parent_adjustment = parent_adjustment @ rest_bone_world.inverted() @ rest_socket_world
    socket.matrix_parent_inverse = parent_adjustment

    rest_inverse = rest_socket_world.inverted()
    for obj in roots:
        obj.parent = socket
        # Leave the root's transform channels alone and cancel the parent only at rest.
        obj.matrix_parent_inverse = rest_inverse
    return socket


def add_visibility_modifier(obj, hidden_materials):
    """Hide evaluated faces by zero-based material slot, leaving source data intact."""
    indices = sorted(set(hidden_materials))
    if not indices:
        return None

    name = 'Atelier · Hidden Sections'
    group = bpy.data.node_groups.new(name, 'GeometryNodeTree')
    group.interface.new_socket(name='Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
    group.interface.new_socket(name='Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
    geometry = group.nodes.new('NodeGroupInput')
    geometry.location = (-540, 160)
    material_index = group.nodes.new('GeometryNodeInputMaterialIndex')
    material_index.location = (-540, -40)
    delete = group.nodes.new('GeometryNodeDeleteGeometry')
    delete.domain = 'FACE'
    delete.location = (180, 160)
    output = group.nodes.new('NodeGroupOutput')
    output.location = (400, 160)
    group.links.new(geometry.outputs['Geometry'], delete.inputs['Geometry'])
    group.links.new(delete.outputs['Geometry'], output.inputs['Geometry'])

    selection = None
    for position, index in enumerate(indices):
        line = -position * 180
        compare = group.nodes.new('FunctionNodeCompare')
        compare.data_type = 'INT'
        compare.operation = 'EQUAL'
        compare.label = f'Material Slot {index + 1}'
        compare.location = (-340, line)
        actual, wanted = (socket for socket in compare.inputs if socket.enabled)
        group.links.new(material_index.outputs['Material Index'], actual)
        wanted.default_value = index
        if selection is None:
            selection = compare.outputs['Result']
        else:
            either = group.nodes.new('FunctionNodeBooleanMath')
            either.operation = 'OR'
            either.location = (-120, line)
            group.links.new(selection, either.inputs[0])
            group.links.new(compare.outputs['Result'], either.inputs[1])
            selection = either.outputs['Boolean']
    group.links.new(selection, delete.inputs['Selection'])

    modifier = obj.modifiers.new(name, 'NODES')
    modifier.node_group = group
    return modifier
