# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Read exact weapon sockets declared by a cooked Marvel Rivals skeleton."""

from dataclasses import dataclass
import math
import os

import numpy as np

from atelier.handlers.mesh_gltf import _bone_world_matrices, _qmat
from atelier.unreal_refs import imported_package


_WEAPON_SOCKETS = {'weaponpoint_l': 'weapon_l', 'weaponpoint': 'weapon_r'}


@dataclass(frozen=True)
class AuthoredSocket:
    name: str
    bone: str
    world: np.ndarray


def _properties(rows):
    return {row['Name']: row.get('Value') for row in rows or ()}


def _reference(rows, index, sign):
    if type(index) is int and 0 < index * sign <= len(rows):
        return rows[index * sign - 1]
    return {}


def _export(document, name, kind):
    imports = document.get('Imports', ())
    matches = [(index, entry) for index, entry in enumerate(document.get('Exports', ()), 1)
               if entry.get('ObjectName') == name
               and _reference(imports, entry.get('ClassIndex'), -1).get('ObjectName') == kind]
    return matches[0] if len(matches) == 1 else (None, {})


def _skeleton_reference(document, body_name):
    _, body = _export(document, body_name, 'SkeletalMesh')
    reference = _properties(body.get('Data')).get('Skeleton')
    entry = _reference(document.get('Imports', ()), reference, -1)
    if entry.get('ClassName') != 'Skeleton':
        return None
    package = imported_package(document, reference)
    if package and package[1].rsplit('/', 1)[-1] == entry.get('ObjectName'):
        return package[1]
    return None


def _vector(data, field, axes, default):
    if field not in data:
        return default
    values = _properties(data[field])[field]
    vector = tuple(float(values[axis]) for axis in axes)
    if not all(math.isfinite(value) for value in vector):
        raise ValueError('Non-finite socket transform')
    return vector


def _offset(data):
    location = _vector(data, 'RelativeLocation', 'XYZ', (0, 0, 0))
    scale = _vector(data, 'RelativeScale', 'XYZ', (1, 1, 1))
    if 0 in scale:
        raise ValueError('Singular socket transform')
    pitch, yaw, roll = _vector(data, 'RelativeRotation', ('Pitch', 'Yaw', 'Roll'), (0, 0, 0))
    # Unreal Rotator uses positive yaw about Z and clockwise pitch/roll about Y/X.
    sp, sy, sr = (math.sin(math.radians(value) / 2) for value in (pitch, yaw, roll))
    cp, cy, cr = (math.cos(math.radians(value) / 2) for value in (pitch, yaw, roll))
    quat = (cr * sp * sy - sr * cp * cy, -cr * sp * cy - sr * cp * sy,
            cr * cp * sy - sr * sp * cy, cr * cp * cy + sr * sp * sy)
    matrix = np.eye(4)
    matrix[:3, :3] = _qmat(quat) * np.array(scale)
    matrix[:3, 3] = np.array(location) / 100
    return matrix


def read_weapon_sockets(document, skeleton_name, bones):
    """Use only unique generic sockets on the same bone as the held-weapon fallback.

    A named gun/ability socket can share a hand without being intended for the
    selected prop. Selecting that socket requires an authored component reference.
    """
    owner_index, owner = _export(document, skeleton_name, 'Skeleton')
    references = _properties(_properties(owner.get('Data')).get('Sockets')).values()
    imports, exports = document.get('Imports', ()), document.get('Exports', ())
    candidates = {}
    for reference in references:
        entry = _reference(exports, reference, 1)
        kind = _reference(imports, entry.get('ClassIndex'), -1).get('ObjectName')
        if kind != 'SkeletalMeshSocket' or entry.get('OuterIndex') != owner_index:
            continue
        properties = _properties(entry.get('Data'))
        name = properties.get('SocketName')
        anchor = _WEAPON_SOCKETS.get(name.casefold()) if isinstance(name, str) else None
        if anchor:
            candidates.setdefault(anchor, []).append(properties)
    if not candidates:
        return {}

    matrices, _ = _bone_world_matrices(bones)
    sockets = {}
    for anchor, records in candidates.items():
        indexes = [index for index, bone in enumerate(bones) if bone['name'].casefold() == anchor]
        if len(records) != 1 or len(indexes) != 1:
            continue
        row, index = records[0], indexes[0]
        if str(row.get('BoneName')).casefold() != anchor:
            continue
        try:
            matrix = matrices[index] @ _offset(row)
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        sockets[anchor] = AuthoredSocket(row['SocketName'], bones[index]['name'], matrix)
    return sockets


def load_weapon_sockets(game_rel, body_base, bones):
    """Best-effort exact lookup. Missing or unsupported metadata keeps legacy placement."""
    from atelier.handlers.meshmat import _mesh_json
    from atelier.handlers.texture import ensure_work_base
    from atelier.inflight import key_lock

    if not any(bone['name'] in _WEAPON_SOCKETS.values() for bone in bones):
        return {}
    try:
        with key_lock('blender-socket-json', game_rel):
            body_document = _mesh_json(game_rel, body_base) or {}
        skeleton = _skeleton_reference(body_document, os.path.basename(game_rel))
        if not skeleton:
            return {}
        base = ensure_work_base(skeleton, prefer_exact=True)
        if not base:
            return {}
        with key_lock('blender-socket-json', skeleton):
            document = _mesh_json(skeleton, base) or {}
        return read_weapon_sockets(document, os.path.basename(skeleton), bones)
    except (AttributeError, KeyError, OSError, RuntimeError, TypeError, ValueError):
        return {}
