# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Optional, per-project progress for the four-surface first recolour guide."""
import hashlib
from pathlib import Path
import re

from atelier import config, jobs, project_meta
from atelier.handlers import costume_textures, texture_recolour
from atelier.handlers.meshmat import texture_role

SKIN = '1036001'
KEY = 'first_recolour'
STEPS = ('Body', 'Head', 'Equip', 'Equip 02')


def _step(slot):
    if slot['kind'] != 'body':
        return None
    match = re.fullmatch(r'MI_1036001_(Body|Head|Equip(?:_0[12])?)', slot['slot'], re.I)
    if not match:
        return None
    key = match[1].casefold()
    return {'body':'Body', 'head':'Head', 'equip':'Equip', 'equip_01':'Equip', 'equip_02':'Equip 02'}[key]


def bindings():
    """A missing or ambiguous material cannot complete a tutorial step."""
    from atelier.handlers.form_coverage import _cell
    found = {name:[] for name in STEPS}
    for slot in costume_textures.find(SKIN, 'gameplay', project_slots=True, body_only=True)['slots']:
        name = _step(slot)
        if not name:
            continue
        for param in slot['textures']:
            if texture_role(param) == 'basecolor':
                link = _cell(slot, param, 'gameplay', set())
                if link not in found[name]:
                    found[name].append(link)
    return {name:values[0] if len(values) == 1 else None for name, values in found.items()}


def _file_version(root, path, meta):
    recipe = meta['recolours'].get(path)
    if not recipe:
        return None
    try:
        file = Path(config.project_base(path, root) + '.png')
        if not file.is_file() or not texture_recolour.is_current(file, recipe):
            return None
        with file.open('rb') as stream:
            return hashlib.file_digest(stream,'sha256').hexdigest()
    except (OSError, ValueError):
        return None


def _state(meta):
    state = meta.get(KEY)
    return state if isinstance(state, dict) else {}


def checklist(enable=True):
    root = config.get_import_root()
    if not enable:
        with project_meta._edit(root):
            meta = project_meta.load(root)
            if KEY in meta:
                jobs.begin_publication('Hiding checklist…')
                meta.pop(KEY)
                project_meta._write(root, meta)
        return {'ok':True, 'active':False}
    jobs.progress('Looking up the four costume surfaces…')
    slots = bindings()
    if not any(slots.values()):
        raise ValueError('No verified suit surfaces were found. Check the installed game in Settings or use the written guide.')
    with project_meta._edit(root):
        meta = project_meta.load(root)
        old = _state(meta)
        paths = [link['gameRel'] for link in slots.values() if link]
        receipts = {p:v for p,v in (old.get('built') or {}).items() if p in paths}
        tracking = dict(paths=paths, built=receipts)
        if old != tracking:
            jobs.begin_publication('Saving checklist…')
            meta[KEY] = tracking
            project_meta._write(root, meta)
        steps = []
        for name, link in slots.items():
            path = link and link['gameRel']
            version = path and _file_version(root, path, meta)
            selected = bool(version and path not in meta['deselected'])
            steps.append(dict(name=name, binding=link, saved=bool(version), included=selected,
                              exported=bool(version and receipts.get(path) == version)))
        return {'ok':True, 'active':True, 'steps':steps, 'skin_id':SKIN}


def versions(root):
    """Snapshot the actual saved inputs before building. An import alone is not a recolour."""
    meta = project_meta.load(root)
    paths = _state(meta).get('paths') or []
    return {path:v for path in paths[:4] if isinstance(path, str) and (v := _file_version(root, path, meta))}


def with_receipt(build, body):
    """Keep tracking optional. Failure to save progress must never change a build result."""
    root = config.get_import_root()
    try:
        before = versions(root)
    except (ValueError, OSError, TypeError, AttributeError):
        before = {}
    result = build(body)
    if before and result.get('ok') and result.get('applied_paths'):
        jobs.checkpoint()
        try:
            record(root, before, result)
        except (ValueError, OSError, TypeError, KeyError, AttributeError):
            result['checklist_warning'] = 'Could not save the first recolour checklist. Your export is available.'
    return result


def record(root, before, result):
    if not before or not result.get('ok') or not result.get('pak_path') or result.get('cancelled'):
        return
    applied = set(result.get('applied_paths') or [])
    with project_meta._edit(root):
        meta = project_meta.load(root)
        state = _state(meta)
        if not state:
            return
        receipts = dict(state.get('built') or {})
        for path, version in before.items():
            if (path in applied and path in state['paths'] and not meta['asset_opts'].get(path, {}).get('blank')
                    and version == _file_version(root, path, meta)):
                receipts[path] = version
        if receipts != state.get('built'):
            state['built'] = receipts
            project_meta._write(root, meta)
