# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Validate the local bridge envelope without importing Blender or executing content."""
import hashlib
import json
import math
from pathlib import Path
import re
import time

PROTOCOL = 2
# The add-on's own code. Atelier fingerprints the copy it ships the same way
# (atelier/blender_extension.py), so it can tell when Blender runs an older one.
BUILD_FILES = ('__init__.py', 'tracking.py', 'safety.py', 'material_nodes.py', 'blender_manifest.toml',
               'scene_import.py', 'scene_presentation.py', 'scene_animation.py', 'scene_ik.py',
               'scene_performance.py')


def identity(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{32}', value) is not None


def build_identity(read):
    """Fingerprint BUILD_FILES; read(name) returns a file's bytes, or None when it is missing."""
    digests = {}
    for name in BUILD_FILES:
        data = read(name)
        if data is None:
            return None
        digests[name] = hashlib.sha256(data.replace(b'\r\n', b'\n')).hexdigest()
    return hashlib.sha256(json.dumps(digests, sort_keys=True).encode('utf-8')).hexdigest()


def _valid_transform(transform):
    return (isinstance(transform, list) and len(transform) == 4
            and all(isinstance(row, list) and len(row) == 4
                    and all(not isinstance(value, bool) and isinstance(value, (int, float))
                            and abs(value) <= 1e9 and math.isfinite(value) for value in row)
                    for row in transform))


def validate_request(request, root, session):
    if not isinstance(request, dict) or request.get('protocol') != PROTOCOL:
        raise ValueError('Unsupported Atelier bridge protocol')
    job = request.get('job')
    if not identity(job) or not identity(session) or request.get('receiver') != session:
        raise ValueError('Invalid or expired Blender receiver identity')
    expires = request.get('expires')
    if not isinstance(expires, (int, float)) or not math.isfinite(expires) or not time.time() <= expires <= time.time() + 180:
        raise ValueError('Expired Blender request')
    parts = request.get('parts')
    if not isinstance(parts, list) or not 1 <= len(parts) <= 33:
        raise ValueError('Choose a valid number of Blender parts')
    root = Path(root).resolve(strict=True)
    staging = (root / 'staging').resolve(strict=True)
    stage = (staging / job).resolve(strict=True)
    if staging.parent != root or stage.parent != staging:
        raise ValueError('The Blender staging directory escapes its bridge root')
    for part in parts:
        if not isinstance(part, dict):
            raise ValueError('Invalid Blender part')
        for field in ('anchor', 'socket'):
            label = part.get(field)
            if label is not None and (not isinstance(label, str) or len(label) > 255):
                raise ValueError('Invalid Blender attachment name')
        if 'socket_offset' in part and not _valid_transform(part['socket_offset']):
            raise ValueError('Invalid Blender socket offset')
        for field, extension in [('glb', '.glb'), ('materials', '.json')]:
            path = Path(part.get(field, '')).resolve(strict=True)
            if not path.is_file() or path.suffix.lower() != extension or not path.is_relative_to(stage):
                raise ValueError('The Blender request references a file outside its staging directory')
        if not _valid_transform(part.get('transform')):
            raise ValueError('Invalid Blender part transform')
    return parts
