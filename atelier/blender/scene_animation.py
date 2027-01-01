# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Transfer a skeletal Action from a local .blend onto a compatible export rig."""
from array import array
from functools import lru_cache
from math import ceil, floor, hypot, isfinite
from pathlib import Path

import bpy
import numpy as np
from bpy.props import EnumProperty, FloatProperty, StringProperty
from bpy_extras.io_utils import ImportHelper
from mathutils import Matrix, Quaternion, Vector

# A baked bone frame creates up to ten Blender keyframes. Keep the temporary
# channel arrays and Action small enough to build in an interactive session.
_MAX_BONE_FRAMES = 500_000
_CHANNELS = {'location': (0.0, 0.0, 0.0), 'rotation_quaternion': (1.0, 0.0, 0.0, 0.0),
             'scale': (1.0, 1.0, 1.0)}
_SOURCE_FPS = {
    'name': 'Source FPS',
    'description': 'Frame rate of the source file. Use 0 to keep the original frame numbers',
    'default': 0.0, 'min': 0.0, 'soft_max': 120.0, 'precision': 3, 'options': {'SKIP_SAVE'},
}


def _blend_path(filename):
    path = Path(bpy.path.abspath(filename))
    if path.suffix.lower() != '.blend' or not path.is_file():
        raise ValueError('Choose an existing Blender .blend file.')
    return str(path.resolve())


@lru_cache(maxsize=8)
def _file_choices(path, modified):
    with bpy.data.libraries.load(path, link=True) as (source, _):
        def choices(names):
            return tuple((name, name, '') for name in sorted(names))
        return choices(source.armatures), choices(source.actions)


def _choices(path):
    return _file_choices(path, Path(path).stat().st_mtime_ns)


def _choice_items(path, column):
    try:
        return _choices(path)[column]
    except (OSError, RuntimeError, ValueError):
        return ()


def _name(available, selection, description):
    if selection:
        if selection in available:
            return selection
        raise ValueError(f'The source file has no {description} named {selection!r}.')
    if len(available) == 1:
        return available[0]
    raise ValueError(f'Choose a {description} from the source file.')


def _source_curves(action):
    if not getattr(action, 'is_action_layered', False):
        return action.fcurves
    if len(action.layers) != 1 or len(action.layers[0].strips) != 1:
        raise ValueError('Choose a single-layer skeletal Action.')
    strip = action.layers[0].strips[0]
    bags = [strip.channelbag(slot) for slot in action.slots if slot.target_id_type == 'OBJECT']
    channels = [bag.fcurves for bag in bags if bag and len(bag.fcurves)]
    if len(channels) != 1:
        raise ValueError('Choose an Action with one animated armature slot.')
    return channels[0]


def _tracks(source, action, target):
    paths = {
        f'pose.bones["{bpy.utils.escape_identifier(bone.name)}"].{channel}': (bone.name, channel)
        for bone in source.bones for channel in _CHANNELS
    }
    tracks = {}
    for curve in _source_curves(action):
        if curve.is_empty or curve.mute:
            continue
        match = paths.get(curve.data_path)
        if match is None:
            raise ValueError('Choose an original skeletal Action containing quaternion bone transforms.')
        name, channel = match
        src, dst = source.bones[name], target.data.bones.get(name)
        while src is not None:
            if dst is None or src.name != dst.name:
                raise ValueError(f'The selected rig has a different bone hierarchy at {name!r}.')
            if any(not bone.use_local_location or not bone.use_inherit_rotation
                   or bone.inherit_scale != 'FULL' for bone in (src, dst)):
                raise ValueError(f'The bone {src.name!r} uses unsupported transform inheritance.')
            if any(not item.mute and item.influence for item in target.pose.bones[dst.name].constraints):
                raise ValueError(f'The selected rig has an active constraint on {dst.name!r}.')
            src, dst = src.parent, dst.parent
        if dst is not None:
            raise ValueError(f'The selected rig has a different bone hierarchy at {name!r}.')
        if not 0 <= curve.array_index < len(_CHANNELS[channel]):
            raise ValueError(f'The Action has an invalid component on {name!r}.')
        tracks.setdefault(name, {})[channel, curve.array_index] = curve
    if not tracks:
        raise ValueError('The chosen Action has no skeletal keyframes.')
    return tracks


def _rest_alignment(source, target):
    """Fit a global similarity transform to matched joint heads, independent of bone roll."""
    matching = [(bone, target.bones[bone.name]) for bone in source.bones if bone.name in target.bones]
    src = np.array([tuple(a.head_local) for a, _ in matching], dtype=np.float64)
    dst = np.array([tuple(b.head_local) for _, b in matching], dtype=np.float64)
    if not np.isfinite(src).all() or not np.isfinite(dst).all():
        raise ValueError('The rest pose has non-finite bone positions.')
    src -= src.mean(axis=0)
    dst -= dst.mean(axis=0)
    rotation = Matrix.Identity(3)
    scale = 1.0
    energy = float(np.sum(src * src))
    extent = float(np.max(np.linalg.norm(dst, axis=1)))
    if energy > 1e-12:
        if extent < 1e-6:
            raise ValueError('The selected rig has a degenerate rest pose.')
        u, values, v = np.linalg.svd(src.T @ dst)
        if values[1] > values[0] * 1e-6:
            handedness = 1 if np.linalg.det(u @ v) > 0 else -1
            transform = u @ np.diag([1, 1, handedness]) @ v
            rotation = Matrix(transform.T.tolist())
            scale = float((values[0] + values[1] + handedness * values[2]) / energy)
        else:
            strongest = int(np.argmax(np.linalg.norm(src, axis=1)))
            rotation = Vector(src[strongest]).rotation_difference(Vector(dst[strongest])).to_matrix()
            scale = float(np.linalg.norm(dst) / np.sqrt(energy))
    residuals = src @ np.asarray(rotation).T * scale - dst
    if np.max(np.linalg.norm(residuals, axis=1)) > max(0.002 * extent, 0.0001):
        raise ValueError('The selected rig and the source do not share a compatible rest pose.')
    return rotation, scale


def _sample_frames(tracks):
    authored = {
        float(point.co.x)
        for track in tracks.values() for curve in track.values()
        for point in (curve.keyframe_points or curve.sampled_points)
    }
    if not authored or not all(isfinite(frame) for frame in authored):
        raise ValueError('The chosen Action has no usable keyframe range.')
    first, last = ceil(min(authored)), floor(max(authored))
    frame_count = last - first + 1 + sum(not frame.is_integer() for frame in authored)
    if frame_count * len(tracks) > _MAX_BONE_FRAMES:
        raise ValueError('Choose a shorter Action. This clip has too many frames to bake onto the rig.')
    return sorted(authored.union(range(first, last + 1)))


def _sample_track(frames, output_frames, curves, source, target, alignment, unit_scale):
    basis = target.bone.matrix_local.to_quaternion().inverted() @ alignment @ source.matrix_local.to_quaternion()
    inverse = basis.conjugated()
    rotation_mode = target.rotation_mode
    rotation_channel = {'QUATERNION': 'rotation_quaternion',
                        'AXIS_ANGLE': 'rotation_axis_angle'}.get(rotation_mode, 'rotation_euler')
    paths = {channel: target.path_from_id(channel) for channel in ('location', rotation_channel, 'scale')}
    previous_rotation = None
    output = {}

    def read(channel, frame):
        return tuple(curve.evaluate(frame) if (curve := curves.get((channel, index))) else default
                     for index, default in enumerate(_CHANNELS[channel]))

    for frame, output_frame in zip(frames, output_frames):
        location = unit_scale * (basis @ Vector(read('location', frame)))
        source_rotation = read('rotation_quaternion', frame)
        magnitude = hypot(*source_rotation)
        if not isfinite(magnitude) or magnitude < 1e-8:
            raise ValueError(f'The Action has an invalid quaternion on {target.name!r} at frame {frame:g}.')
        rotation = basis @ Quaternion(tuple(value / magnitude for value in source_rotation)) @ inverse
        scale = read('scale', frame)
        if max(scale) - min(scale) > 1e-6:
            matrix = basis.to_matrix()
            rotated_scale = matrix @ Matrix.Diagonal(Vector(scale)) @ matrix.transposed()
            if any(abs(rotated_scale[i][j]) > 1e-5 for i in range(3) for j in range(3) if i != j):
                raise ValueError(f'The Action needs shear on {target.name!r} with this rig.')
            scale = tuple(rotated_scale[i][i] for i in range(3))
        if rotation_mode == 'QUATERNION':
            if previous_rotation is not None and previous_rotation.dot(rotation) < 0:
                rotation.negate()
            previous_rotation = rotation
        elif rotation_mode == 'AXIS_ANGLE':
            axis, angle = rotation.to_axis_angle()
            rotation = (angle, *axis)
        else:
            rotation = (rotation.to_euler(rotation_mode, previous_rotation)
                        if previous_rotation is not None else rotation.to_euler(rotation_mode))
            previous_rotation = rotation
        for channel, values in (('location', location), (rotation_channel, rotation), ('scale', scale)):
            path = paths[channel]
            for index, value in enumerate(values):
                if not isfinite(value):
                    raise ValueError(f'The Action has a non-finite value on {target.name!r}.')
                output.setdefault((path, index), array('f')).extend((output_frame, value))
    return output


def _loaded_ids():
    return set(bpy.data.user_map()) | set(bpy.data.libraries)


def _read_clip(path, target, source_armature, action_name, frame_scale):
    before = _loaded_ids()
    try:
        with bpy.data.libraries.load(path, link=True) as (available, loaded):
            source_armature = _name(available.armatures, source_armature, 'source armature')
            action_name = _name(available.actions, action_name, 'Action')
            loaded.armatures = [source_armature]
            loaded.actions = [action_name]
        source, action = loaded.armatures[0], loaded.actions[0]
        if source is None or action is None:
            raise ValueError('Blender could not read the selected armature and Action.')
        tracks = _tracks(source, action, target)
        if target.animation_data and any(curve.data_path.startswith('pose.bones[')
                                         for curve in target.animation_data.drivers if not curve.mute):
            raise ValueError('The selected armature has active bone drivers.')
        alignment, unit_scale = _rest_alignment(source, target.data)
        frames = _sample_frames(tracks)
        first = frames[0]
        output_frames = frames if frame_scale == 1 else [first + (frame - first) * frame_scale for frame in frames]
        if not isfinite(output_frames[-1]) or abs(output_frames[-1]) > 3.4e38:
            raise ValueError('The source frame rate puts the Action outside the supported frame range.')
        samples = {}
        for name, curves in tracks.items():
            samples.update(_sample_track(frames, output_frames, curves, source.bones[name], target.pose.bones[name],
                                         alignment.to_quaternion(), unit_scale))
        return action_name, samples
    finally:
        added = _loaded_ids() - before
        if added:
            bpy.data.batch_remove(ids=added)


def _new_action(name, target, samples):
    action = bpy.data.actions.new(name)
    slot = None
    try:
        if bpy.app.version >= (4, 4, 0):
            slot = action.slots.new(id_type='OBJECT', name=target.name)
            layer = action.layers.new('Skeletal motion')
            strip = layer.strips.new(type='KEYFRAME')
            curves = strip.channelbag(slot, ensure=True).fcurves
        else:
            curves = action.fcurves
        for (path, index), coordinates in samples.items():
            curve = curves.new(path, index=index)
            curve.keyframe_points.add(len(coordinates) // 2)
            curve.keyframe_points.foreach_set('co', coordinates)
            for point in curve.keyframe_points:
                point.interpolation = 'LINEAR'
            curve.update()
    except Exception:
        bpy.data.actions.remove(action)
        raise
    return action, slot


def transfer_action(filepath, target, *, source_armature='', action_name='', source_fps=0.0):
    """Copy validated, sampled bone motion without opening the source scene."""
    if target is None or target.type != 'ARMATURE' or target.mode != 'OBJECT' or target.library:
        raise ValueError('Select a local armature in Object Mode.')
    data = target.animation_data
    if data and (data.use_tweak_mode or (data.use_nla and any(
            not track.mute and len(track.strips) for track in data.nla_tracks))):
        raise ValueError('Mute active NLA tracks before importing an Action.')
    if not isfinite(source_fps) or source_fps < 0:
        raise ValueError('Enter a positive source frame rate or use 0 to keep the frame numbers.')
    render = bpy.context.scene.render
    frame_scale = (render.fps / render.fps_base) / source_fps if source_fps else 1.0
    name, samples = _read_clip(_blend_path(filepath), target, source_armature, action_name, frame_scale)
    action, slot = _new_action(name, target, samples)
    previous = data.action if data else None
    previous_slot = getattr(data, 'action_slot', None)
    data = target.animation_data_create()
    try:
        data.action = action
        if slot is not None:
            data.action_slot = slot
        if previous and not previous.library:
            previous.use_fake_user = True
    except Exception:
        data.action = previous
        if previous_slot is not None:
            data.action_slot = previous_slot
        bpy.data.actions.remove(action)
        raise
    target.update_tag()
    return action


class _ImportAnimation:
    @classmethod
    def poll(cls, context):
        selected = context.active_object
        return selected is not None and selected.type == 'ARMATURE' and selected.mode == 'OBJECT'

    def apply(self, context, source_armature='', action_name=''):
        try:
            action = transfer_action(self.filepath, context.active_object,
                                     source_armature=source_armature, action_name=action_name,
                                     source_fps=self.source_fps)
        except (OSError, RuntimeError, ValueError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        self.report({'INFO'}, f'Applied {action.name}')
        return {'FINISHED'}


class ATELIER_OT_choose_game_animation(_ImportAnimation, bpy.types.Operator):
    bl_idname = 'atelier.choose_game_animation'
    bl_label = 'Choose Game Animation'
    bl_options = {'INTERNAL', 'UNDO'}

    filepath: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    source_armature: EnumProperty(name='Source armature', items=lambda self, _: _choice_items(self.filepath, 0))
    action_name: EnumProperty(name='Action', items=lambda self, _: _choice_items(self.filepath, 1))
    source_fps: FloatProperty(**_SOURCE_FPS)

    def invoke(self, context, _event):
        armatures, actions = (_choice_items(self.filepath, column) for column in (0, 1))
        if not (armatures and actions):
            self.report({'ERROR'}, 'The source file or its animation is unavailable.')
            return {'CANCELLED'}
        self.source_armature, self.action_name = armatures[0][0], actions[0][0]
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, _context):
        self.layout.prop(self, 'source_armature')
        self.layout.prop(self, 'action_name')
        self.layout.prop(self, 'source_fps')

    def execute(self, context):
        return self.apply(context, self.source_armature, self.action_name)


class ATELIER_OT_import_game_animation(_ImportAnimation, bpy.types.Operator, ImportHelper):
    bl_idname = 'atelier.import_game_animation'
    bl_label = 'Import Atelier Game Animation'
    bl_description = 'Apply an Action from a local Blender file to the selected armature'
    bl_options = {'UNDO'}
    filename_ext = '.blend'
    filter_glob: StringProperty(default='*.blend', options={'HIDDEN'})
    source_armature: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    action_name: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    source_fps: FloatProperty(**_SOURCE_FPS)

    def draw(self, _context):
        self.layout.prop(self, 'source_fps')

    def execute(self, context):
        if self.source_armature or self.action_name:
            return self.apply(context, self.source_armature, self.action_name)
        try:
            location = _blend_path(self.filepath)
            armatures, actions = _choices(location)
        except (OSError, RuntimeError, ValueError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        if not (armatures and actions):
            self.report({'ERROR'}, 'The source file needs an armature and a saved Action.')
            return {'CANCELLED'}
        if len(armatures) == len(actions) == 1:
            return self.apply(context, armatures[0][0], actions[0][0])
        bpy.ops.atelier.choose_game_animation('INVOKE_DEFAULT', filepath=location, source_fps=self.source_fps)
        return {'FINISHED'}


_CLASSES = (ATELIER_OT_choose_game_animation, ATELIER_OT_import_game_animation)


def _menu(self, _context):
    self.layout.operator(ATELIER_OT_import_game_animation.bl_idname, text='Atelier Game Animation (.blend)')


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.TOPBAR_MT_file_import.append(_menu)


def unregister():
    bpy.types.TOPBAR_MT_file_import.remove(_menu)
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
    _file_choices.cache_clear()
