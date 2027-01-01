# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Blender add-on: staged Atelier scenes import on Blender's MAIN thread.

No server, arbitrary-script execution, network calls or game file writes.
Install this directory as a Blender extension, enable it, and leave Blender open.
"""
import json
import os
from pathlib import Path
import sys
import time
import uuid
import shutil

import bpy
from . import scene_animation, scene_ik, scene_performance
from .scene_import import apply_visibility, attach_parts, import_part
from .safety import PROTOCOL, build_identity, identity, validate_request

bl_info = {
    'name': 'Atelier Live Bridge', 'author': 'Atelier contributors',
    'version': (0, 2, 0), 'blender': (4, 2, 0), 'category': 'Import-Export',
    'description': 'Receive staged GLB models and their material parameters from Atelier',
}

_RUNNING = False
_SESSION = None
_BUILD = None


def _own_build():
    here = Path(__file__).resolve().parent
    def read(name):
        try:
            return (here / name).read_bytes()
        except OSError:
            return None
    return build_identity(read)


def bridge_root():
    if os.name == 'nt':
        parent = Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local')
    else:
        parent = Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local' / 'state')
    return parent / 'Atelier' / 'BlenderBridge'


def _atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    stage = path.with_name('.' + path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        stage.write_text(json.dumps(value), encoding='utf-8')
        os.replace(stage, path)
    finally:
        stage.unlink(missing_ok=True)


def receive(request, root):
    parts = validate_request(request, root, _SESSION)
    existing_objects = set(bpy.data.objects)
    existing_collections = set(bpy.data.collections)
    data_blocks = (bpy.data.meshes, bpy.data.armatures, bpy.data.shape_keys,
                   bpy.data.materials, bpy.data.images, bpy.data.node_groups)
    existing_data = {item for collection in data_blocks for item in collection}
    active = bpy.context.view_layer.objects.active
    selected = set(bpy.context.selected_objects)
    imports, warnings, hidden, images = [], [], [], set()
    stage = (root / 'staging' / request['job']).resolve()
    try:
        for part in parts:
            objects, collection, report, slots, used_images = import_part(part, stage)
            imports.append((part, objects, collection))
            warnings.extend(report['missing_images'])
            hidden.extend(slots)
            images.update(used_images)
        warnings.extend(attach_parts(imports))
        apply_visibility(hidden)
        for image in images:
            if not image.packed_file:
                image.pack()
        for obj in set(bpy.data.objects) - existing_objects:
            if obj.name in bpy.context.view_layer.objects:
                obj.select_set(False)
        meshes = [obj for _, objects, _ in imports for obj in objects if obj.type == 'MESH']
        for obj in meshes:
            obj.select_set(True)
        return {'meshes': len(meshes), 'warnings': warnings[:24],
                'note': 'Imported into the open Blender scene. Save the Blender file to keep your edits.'}
    except Exception:
        for obj in set(bpy.data.objects) - existing_objects:
            bpy.data.objects.remove(obj, do_unlink=True)
        for collection in set(bpy.data.collections) - existing_collections:
            bpy.data.collections.remove(collection)
        added_data = {item for collection in data_blocks for item in collection} - existing_data
        if added_data:
            bpy.data.batch_remove(ids=added_data)
        for obj in selected:
            obj.select_set(True)
        bpy.context.view_layer.objects.active = active
        raise


def tick():
    if not _RUNNING:
        return None
    root = bridge_root()
    try:
        # Only the advertised session accepts jobs. Another enabled Blender
        # waits while that session is active; requests are bound to its identity.
        try:
            active = json.loads((root / 'receiver.json').read_text())
        except (OSError, ValueError):
            active = {}
        if active.get('receiver') != _SESSION and abs(time.time() - active.get('time', 0)) < 8:
            return .5
        _atomic_json(root / 'receiver.json', {'protocol': PROTOCOL, 'time': time.time(),
                                              'receiver': _SESSION, 'blender': bpy.app.version_string,
                                              'build': _BUILD})
        valid_requests = [p for p in sorted((root / 'requests').glob('*.json')) if identity(p.stem)]
        for path in valid_requests[:1]:
            # Atomic claim: two open Blender instances must not import the same request.
            claimed = path.with_suffix('.processing')
            try:
                os.replace(path, claimed)
            except FileNotFoundError:
                continue
            try:
                request = json.loads(claimed.read_text(encoding='utf-8'))
                if request.get('job') != path.stem:
                    raise ValueError('Request filename and job identity differ')
                result = receive(request, root)
                receipt = {'protocol': PROTOCOL, 'job': request['job'], 'receiver': _SESSION, 'ok': True, **result}
            except Exception as error:
                receipt = {'protocol': PROTOCOL, 'job': path.stem, 'receiver': _SESSION, 'ok': False,
                           'error': str(error)}
                print('[Atelier Live Bridge]', error, file=sys.stderr)
            _atomic_json(root / 'receipts' / (path.stem + '.json'), receipt)
            claimed.unlink(missing_ok=True)
            stage = root / 'staging' / path.stem
            if stage.exists() and stage.resolve().parent == (root.resolve() / 'staging'):
                shutil.rmtree(stage)
    except Exception as error:
        print('[Atelier Live Bridge] poll error:', error, file=sys.stderr)
    return .5


def register():
    global _RUNNING, _SESSION, _BUILD
    scene_animation.register()
    scene_ik.register()
    scene_performance.register()
    _SESSION = uuid.uuid4().hex
    _BUILD = _own_build()
    _RUNNING = True
    if not bpy.app.timers.is_registered(tick):
        bpy.app.timers.register(tick, first_interval=0.5, persistent=True)


def unregister():
    global _RUNNING
    scene_performance.unregister()
    scene_ik.unregister()
    scene_animation.unregister()
    _RUNNING = False
    if bpy.app.timers.is_registered(tick): bpy.app.timers.unregister(tick)
    try:
        path = bridge_root() / 'receiver.json'
        if json.loads(path.read_text()).get('receiver') == _SESSION:
            path.unlink(missing_ok=True)
    except (OSError, ValueError):
        pass
