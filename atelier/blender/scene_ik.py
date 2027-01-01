# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Optional hand and foot IK for exported Atelier armatures.

RivalsPorting's Tasty rig is the reference for hand/foot goals and elbow/knee
poles. Connect a separate, non-deforming chain at the real joint positions:
Blender's imported display tails need not point towards the next joint.
"""
from dataclasses import dataclass

import bpy
from bpy.props import EnumProperty
from mathutils import Vector


_MARKER = 'atelier_ik_controls'
_CONTROLS = 'Atelier IK Controls'
_MECHANISM = 'Atelier IK Mechanism'


@dataclass(frozen=True)
class _Limb:
    name: str
    side: str
    upper: str
    lower: str
    end: str
    pole_label: str

    @property
    def goal(self):
        return f'Atelier {self.name} IK.{self.side.upper()}'

    @property
    def pole(self):
        return f'Atelier {self.pole_label} Pole.{self.side.upper()}'

    @property
    def joints(self):
        return tuple(f'{name}_{self.side}' for name in (self.upper, self.lower, self.end))

    def helper(self, role):
        return f'Atelier IK {self.name} {role}.{self.side.upper()}'

    @property
    def constraint(self):
        return f'Atelier IK · {self.name}.{self.side.upper()}'


_LIMBS = tuple(limb for side in ('l', 'r') for limb in (
    _Limb('Hand', side, 'upperarm', 'lowerarm', 'hand', 'Elbow'),
    _Limb('Foot', side, 'thigh', 'calf', 'foot', 'Knee'),
))


def _is_export_rig(rig):
    return (rig is not None and rig.type == 'ARMATURE' and rig.get('atelier_game_rel')
            and rig.library is None and rig.data.library is None)


def _supported_limbs(rig):
    for limb in _LIMBS:
        upper, lower, end = (rig.pose.bones.get(name) for name in limb.joints)
        if upper is None or lower is None or end is None or lower.parent != upper or end.parent != lower:
            continue
        if any(not item.mute and item.influence for bone in (upper, lower, end) for item in bone.constraints):
            continue
        start, middle, goal = (bone.bone.head_local for bone in (upper, lower, end))
        if min((middle - start).length, (goal - middle).length, (goal - start).length) > 1e-5:
            yield limb


def _constraint_slots(rig, limb):
    slots = (rig.pose.bones.get(limb.helper('Lower')), *(rig.pose.bones.get(name) for name in limb.joints))
    return [bone.constraints.get(limb.constraint) for bone in slots if bone is not None]


def _set_limb_enabled(rig, limb, enabled):
    constraints = _constraint_slots(rig, limb)
    if len(constraints) != 4 or any(getattr(constraint, 'target', None) != rig for constraint in constraints):
        return False
    for constraint in constraints:
        constraint.mute = not enabled
    return True


def set_ik_enabled(rig, enabled):
    """Switch the native pose constraints while retaining the controller poses."""
    if not _is_export_rig(rig) or not rig.get(_MARKER):
        return 0
    count = sum(_set_limb_enabled(rig, limb, enabled) for limb in _LIMBS)
    if count:
        controls = rig.data.collections.get(_CONTROLS)
        if controls is not None:
            controls.is_visible = enabled
    return count


def _add_edit_chain(edit, limb, created):
    upper, lower, end = (edit[name] for name in limb.joints)
    start, middle, wrist = (bone.head.copy() for bone in (upper, lower, end))
    chain = wrist - start
    axis = chain.normalized()
    bend = middle - start
    bend -= axis * bend.dot(axis)
    if bend.length < 1e-5:
        preferred_axis = upper.x_axis
        bend = preferred_axis - axis * preferred_axis.dot(axis)
        if bend.length < 1e-5:
            bend = axis.orthogonal()
    normal = axis.cross(bend).normalized()
    pole_position = middle + bend.normalized() * ((middle - start).length + (wrist - middle).length) * .6

    def add(name, head, tail, parent=None):
        bone = edit.new(name)
        created.append(bone.name)
        bone.head, bone.tail = head, tail
        bone.parent = parent
        bone.use_deform = False
        return bone

    chain_upper = add(limb.helper('Upper'), start, middle, upper.parent)
    chain_lower = add(limb.helper('Lower'), middle, wrist, chain_upper)
    chain_lower.use_connect = True
    for bone in (chain_upper, chain_lower):
        # Orient the helper X axes into the bend plane. The solver can then use
        # its default pole angle for both left and right limbs.
        bone.align_roll(-normal)

    for original, parent, role in ((upper, chain_upper, 'Upper Output'), (lower, chain_lower, 'Lower Output')):
        out = add(limb.helper(role), original.head, original.tail, parent)
        out.roll = original.roll
    target_size = max(.04, chain.length * .12)
    goal = add(limb.goal, end.head, end.head + end.y_axis * target_size)
    goal.roll = end.roll
    add(limb.pole, pole_position, pole_position + Vector((0, 0, target_size)))


def _add_pose_chain(rig, limb, created):
    upper, lower, end = (rig.pose.bones[name] for name in limb.joints)
    mechanism = rig.pose.bones[limb.helper('Lower')]

    def add(bone, kind, subtarget):
        constraint = bone.constraints.new(kind)
        created.append((bone, constraint))
        constraint.name = limb.constraint
        constraint.mute = True
        constraint.target = rig
        constraint.subtarget = subtarget
        return constraint

    solver = add(mechanism, 'IK', limb.goal)
    solver.chain_count = 2
    solver.use_stretch = False
    solver.pole_target = rig
    solver.pole_subtarget = limb.pole
    for bone, kind, subtarget in (
        (upper, 'COPY_TRANSFORMS', limb.helper('Upper Output')),
        (lower, 'COPY_TRANSFORMS', limb.helper('Lower Output')),
        (end, 'COPY_ROTATION', limb.goal),
    ):
        constraint = add(bone, kind, subtarget)
        constraint.target_space = constraint.owner_space = 'POSE'


def _has_active_pose(rig, limbs):
    animation = rig.animation_data
    if animation and (animation.action or animation.drivers or any(not track.mute for track in animation.nla_tracks)):
        return True
    bpy.context.view_layer.update()
    for name in (joint for limb in limbs for joint in limb.joints):
        pose = rig.pose.bones[name]
        if any(row.length > 1e-5 for row in pose.matrix - pose.bone.matrix_local):
            return True
    return False


def add_ik_controls(rig):
    """Add or leave in place a pose-only IK setup belonging to this export rig."""
    if not _is_export_rig(rig) or rig.mode != 'OBJECT' or bpy.context.view_layer.objects.active != rig:
        raise ValueError('Select an exported Atelier armature in Object Mode.')
    if not rig.visible_get():
        raise ValueError('Unhide the selected armature before adding IK controls.')
    if rig.get(_MARKER):
        return 0
    limbs = tuple(_supported_limbs(rig))
    if not limbs:
        raise ValueError('This rig has no compatible two-bone hand or foot chains.')
    names = [name for limb in limbs for name in (limb.goal, limb.pole, *(limb.helper(role) for role in (
        'Upper', 'Lower', 'Upper Output', 'Lower Output',
    )))]
    if (any(name in rig.data.bones for name in names) or any(name in rig.data.collections for name in (_CONTROLS, _MECHANISM))
            or any(item for limb in limbs for item in _constraint_slots(rig, limb))):
        raise ValueError('Names reserved for Atelier IK already exist on this rig.')
    enable = not _has_active_pose(rig, limbs)
    original = rig.data
    if original.users > 1:
        rig.data = original.copy()
    data = rig.data
    created_bones, created_constraints, collections = [], [], []
    try:
        bpy.ops.object.mode_set(mode='EDIT')
        for limb in limbs:
            _add_edit_chain(data.edit_bones, limb, created_bones)
        bpy.ops.object.mode_set(mode='OBJECT')
        controls = data.collections.new(_CONTROLS)
        collections.append(controls)
        mechanism = data.collections.new(_MECHANISM)
        collections.append(mechanism)
        visible = {name for limb in limbs for name in (limb.goal, limb.pole)}
        for name in created_bones:
            bone = data.bones[name]
            for former in tuple(bone.collections):
                former.unassign(bone)
            group = controls if name in visible else mechanism
            group.assign(bone)
            if name in visible:
                bone.color.palette = 'THEME04' if name.endswith('.L') else 'THEME03'
        mechanism.is_visible = False
        for limb in limbs:
            _add_pose_chain(rig, limb, created_constraints)
    except Exception:
        for bone, constraint in reversed(created_constraints):
            bone.constraints.remove(constraint)
        if created_bones:
            if rig.mode != 'EDIT':
                bpy.ops.object.mode_set(mode='EDIT')
            for name in reversed(created_bones):
                if (bone := data.edit_bones.get(name)) is not None:
                    data.edit_bones.remove(bone)
        if rig.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for collection in reversed(collections):
            data.collections.remove(collection)
        if data != original:
            rig.data = original
            bpy.data.armatures.remove(data)
        raise
    rig[_MARKER] = True
    set_ik_enabled(rig, enable)
    bpy.context.view_layer.update()
    return len(limbs)


class ATELIER_OT_ik_controls(bpy.types.Operator):
    bl_idname = 'atelier.ik_controls'
    bl_label = 'Atelier IK Controls'
    bl_options = {'UNDO'}

    operation: EnumProperty(items=(('ADD', 'Add IK Controls', ''),
                                   ('ENABLE', 'Enable IK Controls', ''),
                                   ('DISABLE', 'Disable IK Controls', '')))

    @classmethod
    def poll(cls, context):
        rig = context.active_object
        return bool(_is_export_rig(rig) and rig.mode in ('OBJECT', 'POSE'))

    def execute(self, context):
        rig = context.active_object
        try:
            if self.operation == 'ADD':
                count = add_ik_controls(rig)
                if not count:
                    self.report({'INFO'}, 'This armature already has Atelier IK controls.')
            elif not set_ik_enabled(rig, self.operation == 'ENABLE'):
                raise ValueError('This armature has no complete Atelier IK chains.')
        except (RuntimeError, ValueError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


class ATELIER_PT_ik_controls(bpy.types.Panel):
    bl_idname = 'ATELIER_PT_ik_controls'
    bl_label = 'IK Controls'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Atelier'

    @classmethod
    def poll(cls, context):
        return ATELIER_OT_ik_controls.poll(context)

    def draw(self, context):
        rig = context.active_object
        if not rig.get(_MARKER):
            row = self.layout.row()
            row.enabled = rig.mode == 'OBJECT'
            row.operator('atelier.ik_controls', text='Add IK Controls').operation = 'ADD'
            return
        controls = rig.data.collections.get(_CONTROLS)
        enabled = controls is not None and controls.is_visible
        text, operation = ('Disable IK Controls', 'DISABLE') if enabled else ('Enable IK Controls', 'ENABLE')
        self.layout.operator('atelier.ik_controls', text=text).operation = operation


_CLASSES = (ATELIER_OT_ik_controls, ATELIER_PT_ik_controls)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
