# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Use Atelier geometry in an authored Blender emote or MVP scene."""
from pathlib import Path

import bpy
from bpy.props import StringProperty
from bpy_extras.io_utils import ImportHelper
from mathutils import Matrix, Vector

if __package__:
    from .scene_animation import _blend_path, _loaded_ids, _rest_alignment
else:
    from scene_animation import _blend_path, _loaded_ids, _rest_alignment


def _bone_attached(obj, rig):
    while obj is not None and obj != rig:
        if obj.parent == rig and obj.parent_type == 'BONE':
            return True
        if any(constraint.type == 'CHILD_OF' and constraint.target == rig and constraint.subtarget
               for constraint in obj.constraints):
            return True
        obj = obj.parent
    return False


def _body_meshes(objects, rig):
    return [obj for obj in objects if obj.type == 'MESH'
            and not _bone_attached(obj, rig)
            and any(mod.type == 'ARMATURE' and mod.object == rig for mod in obj.modifiers)]


def _weighted_bones(meshes, rig):
    names = set()
    for mesh in meshes:
        deform = {group.index: group.name for group in mesh.vertex_groups
                  if (bone := rig.data.bones.get(group.name)) and bone.use_deform}
        used = set()
        if deform:
            for vertex in mesh.data.vertices:
                used.update(item.group for item in vertex.groups if item.weight > 0 and item.group in deform)
                if len(used) == len(deform):
                    break
        names.update(deform[index] for index in used)
    return names


def _rig_transform(target, source, required):
    """Align the Atelier rig's mesh space to the performance rig's bind pose."""
    for name in required:
        a, b = target.bones[name], source.bones.get(name)
        while a:
            if b is None or a.name != b.name:
                raise ValueError(f'Incompatible performance bone hierarchy at {name!r}.')
            a, b = a.parent, b.parent
        if b:
            raise ValueError(f'Incompatible performance bone hierarchy at {name!r}.')

    rotation, scale = _rest_alignment(target, source)
    shared = [(bone, source.bones[bone.name]) for bone in target.bones if bone.name in source.bones]
    target_centre = sum((a.head_local for a, _ in shared), Vector()) / len(shared)
    source_centre = sum((b.head_local for _, b in shared), Vector()) / len(shared)
    offset = source_centre - scale * (rotation @ target_centre)
    return Matrix.Translation(offset) @ rotation.to_4x4() @ Matrix.Scale(scale, 4)


def _choose_rig(scene, target, required, requested):
    choices = []
    for candidate in scene.objects:
        if candidate.type != 'ARMATURE' or (requested is not None and candidate != requested):
            continue
        donor_meshes = _body_meshes(scene.objects, candidate)
        if not donor_meshes or any(obj.library for obj in donor_meshes):
            continue
        try:
            transform = _rig_transform(target.data, candidate.data, required)
        except (ValueError, ZeroDivisionError):
            continue
        choices.append((candidate, donor_meshes, transform))
    if not choices:
        raise ValueError('The performance scene needs a matching deform rig with a skinned body.')
    if len(choices) != 1:
        raise ValueError('More than one rig matches. Enter its object name from the source file in Performance rig.')
    return choices[0]


def _has_scripted_driver(animation):
    return animation is not None and any(
        curve.driver.type == 'SCRIPTED' and not curve.driver.is_simple_expression
        for curve in animation.drivers
    )


def _check_imported_drivers(before):
    for block in _loaded_ids() - before:
        if isinstance(block, bpy.types.Text) and getattr(block, 'use_module', False):
            raise ValueError('The performance scene contains an auto-run Python script.')
        for target in (block, getattr(block, 'node_tree', None), getattr(block, 'compositing_node_group', None)):
            if target is not None and _has_scripted_driver(getattr(target, 'animation_data', None)):
                raise ValueError('The performance scene uses a driver that requires a Python script.')


def import_performance(filepath, target, target_scene, *, scene_name='', rig_name=''):
    """Append a performance as a new scene and substitute compatible Atelier meshes."""
    if target is None or target.type != 'ARMATURE' or target.library or target.mode != 'OBJECT':
        raise ValueError('Select a local deform rig in Object Mode.')
    target_meshes = _body_meshes(target_scene.objects, target)
    names = _weighted_bones(target_meshes, target)
    if not names:
        raise ValueError('The selected rig needs at least one weighted body mesh.')
    path = _blend_path(filepath)
    existing = _loaded_ids()
    try:
        with bpy.data.libraries.load(path, link=False) as (available, appended):
            names_in_file = tuple(available.scenes)
            if not scene_name and len(names_in_file) == 1:
                scene_name = names_in_file[0]
            if scene_name not in names_in_file:
                raise ValueError('Enter the source scene name. Available: ' + ', '.join(names_in_file))
            appended.scenes = [scene_name]
            if rig_name:
                if rig_name not in available.objects:
                    raise ValueError(f'The source file has no object named {rig_name!r}.')
                appended.objects = [rig_name]
        scene = appended.scenes[0]
        if scene is None:
            raise ValueError('Blender could not append the source scene.')
        _check_imported_drivers(existing)

        requested = appended.objects[0] if rig_name else None
        if rig_name and requested is None:
            raise ValueError('Blender could not append the selected performance rig.')
        source, donor_meshes, alignment = _choose_rig(scene, target, names, requested)
        if source in existing or any(obj in existing for obj in donor_meshes):
            raise ValueError('Choose a performance file with a local character and body meshes.')
        costumes = bpy.data.collections.new('Atelier Costume')
        scene.collection.children.link(costumes)
        materials = {}
        target_inverse = target.matrix_world.inverted()
        for original in target_meshes:
            clone = original.copy()
            clone.data = original.data.copy()
            costumes.objects.link(clone)
            clone.animation_data_clear()
            clone.constraints.clear()
            clone.parent = source
            clone.parent_type = 'OBJECT'
            clone.matrix_parent_inverse = Matrix.Identity(4)
            clone.matrix_basis = alignment @ target_inverse @ original.matrix_world
            clone.hide_viewport = clone.hide_render = False
            for mod in clone.modifiers:
                if mod.type == 'ARMATURE' and mod.object == target:
                    mod.object = source
            for slot in clone.material_slots:
                if slot.material:
                    if slot.material not in materials:
                        materials[slot.material] = slot.material.copy()
                    slot.material = materials[slot.material]
        donor_collection = bpy.data.collections.new('Original Performance Body')
        donor_collection.hide_render = donor_collection.hide_viewport = True
        scene.collection.children.link(donor_collection)
        for obj in donor_meshes:
            for owner in tuple(obj.users_collection):
                owner.objects.unlink(obj)
            donor_collection.objects.link(obj)
            obj.hide_viewport = obj.hide_render = True
        scene.name = Path(path).stem + ' · Atelier Performance'
    except Exception:
        appended_ids = _loaded_ids() - existing
        if appended_ids:
            bpy.data.batch_remove(ids=appended_ids)
        raise
    return scene


class ATELIER_OT_import_performance(bpy.types.Operator, ImportHelper):
    bl_idname = 'atelier.import_performance'
    bl_label = 'Import Atelier Performance'
    bl_description = 'Use the selected character in a saved Blender scene with its animation, props and cameras'
    bl_options = {'UNDO'}
    filename_ext = '.blend'
    filter_glob: StringProperty(default='*.blend', options={'HIDDEN'})
    scene_name: StringProperty(name='Source scene', description='Leave blank for files with one scene',
                               options={'SKIP_SAVE'})
    rig_name: StringProperty(name='Performance rig', description='Leave blank to match the rig automatically',
                             options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        target = context.active_object
        return (context.window is not None and target is not None
                and target.type == 'ARMATURE' and target.mode == 'OBJECT')

    def draw(self, _context):
        self.layout.prop(self, 'scene_name')
        self.layout.prop(self, 'rig_name')

    def execute(self, context):
        try:
            scene = import_performance(self.filepath, context.active_object, context.scene,
                                       scene_name=self.scene_name, rig_name=self.rig_name)
        except (OSError, RuntimeError, ValueError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        context.window.scene = scene
        context.view_layer.update()
        self.report({'INFO'}, f'Opened {scene.name}')
        return {'FINISHED'}


def _menu(self, _context):
    self.layout.operator(ATELIER_OT_import_performance.bl_idname, text='Atelier Performance (.blend)')


def register():
    bpy.utils.register_class(ATELIER_OT_import_performance)
    bpy.types.TOPBAR_MT_file_import.append(_menu)


def unregister():
    bpy.types.TOPBAR_MT_file_import.remove(_menu)
    bpy.utils.unregister_class(ATELIER_OT_import_performance)
