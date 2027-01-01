# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Private, project-scoped visual references. Nothing here writes an asset or an edit."""
import base64
from datetime import datetime, timezone
import hashlib
import io
import json
import math
from pathlib import Path
import re
import uuid

from atelier import config
from atelier.storage import atomic_json, project_transaction

FOLDER = 'view-references'
_ID = re.compile('[0-9a-f]{32}')
_LIMIT = 24


def _store(root, mesh, form):
    config.validate_game_rel(mesh)
    if len(mesh) > 512 or not isinstance(form, str) or not re.fullmatch(r'gameplay|lobby-[\w.-]{1,32}', form):
        raise ValueError('Choose a valid costume and form.')
    key = hashlib.sha256((mesh + '\n' + form).encode('utf-8')).hexdigest()[:24]
    root = Path(root).resolve()
    folder = root / '.atelier' / FOLDER / key
    if folder.resolve() != folder:
        raise ValueError('Cannot use a linked folder for saved looks.')
    return folder


def _image(source):
    from PIL import Image
    if not isinstance(source, str) or len(source) > 10_000_000 or not source.startswith('data:image/png;base64,'):
        raise ValueError('Save a still from Model Viewer.')
    try:
        raw = base64.b64decode(source.partition(',')[2], validate=True)
        with Image.open(io.BytesIO(raw), formats=['PNG']) as image:
            if max(image.size) > 1280 or image.is_animated:
                raise ValueError
            buffer = io.BytesIO()
            still = image.convert('RGBA')
            still.info.clear()
            still.save(buffer, 'PNG')
            return base64.b64encode(buffer.getvalue()).decode('ascii')
    except (OSError, ValueError, Image.DecompressionBombError):
        raise ValueError('The saved look needs a single PNG up to 1280 × 1280.') from None


def _finite(number):
    return type(number) in (int, float) and -1e9 < number < 1e9 and math.isfinite(number)


def _state(state):
    def vector(value):
        return isinstance(value, list) and len(value) == 3 and all(map(_finite, value))
    try:
        if not isinstance(state, dict) or len(json.dumps(state, allow_nan=False)) > 2_000_000:
            raise ValueError
        camera, pose = state['camera'], state['pose']
        if not (all(vector(camera[k]) for k in ('position','target','up'))
                and math.dist(camera['position'],camera['target']) > 1e-6
                and math.hypot(*camera['up']) > 1e-6
                and _finite(camera['zoom']) and 0 < camera['zoom'] <= 1000
                and _finite(pose['time']) and pose['time'] >= 0 and isinstance(pose['clip'], str)
                and isinstance(state['lighting'], str) and isinstance(state['backdrop'], str)
                and isinstance(state['parts'], list) and isinstance(state['materials'], list)
                and all(re.fullmatch('[0-9a-f]{64}', state[k]) for k in ('geometry','recipe'))):
            raise ValueError
        for part in state['parts']:
            config.validate_game_rel(part['mesh'])
            if type(part['visible']) is not bool:
                raise ValueError
        for row in state['materials']:
            if not isinstance(row['name'], str) or not isinstance(row['colors'],list) or not isinstance(row['scalars'],list):
                raise ValueError
            for colour in row['colors']:
                if (not isinstance(colour['name'],str) or not isinstance(colour['rgba'],list)
                        or len(colour['rgba']) != 4 or not all(map(_finite, colour['rgba']))):
                    raise ValueError
            for scalar in row['scalars']:
                if not isinstance(scalar['name'],str) or not _finite(scalar['value']):
                    raise ValueError
    except (TypeError, KeyError, ValueError, OverflowError, RecursionError):
        raise ValueError('Could not verify this view. Save it again in Model Viewer.') from None
    return state


def _file(folder, identity):
    if not isinstance(identity, str) or not _ID.fullmatch(identity):
        raise ValueError('Choose a saved look.')
    path = folder / (identity + '.json')
    if not path.is_file() or path.is_symlink() or path.stat().st_size > 13_000_000:
        raise ValueError('This look is unavailable. Refresh the list.')
    return path


def _name(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 64 or not value.isprintable():
        raise ValueError('Give the look a name of up to 64 characters.')
    return value.strip()


def list_saved(root, mesh, form):
    folder = _store(root, mesh, form)
    items, unavailable = [], 0
    for file in folder.glob('*.json'):
        try:
            data = json.loads(_file(folder, file.stem).read_bytes())
            if data['mesh'] != mesh or data['form'] != form or not isinstance(data['saved'], str):
                raise ValueError
            items.append(dict(id=file.stem, name=_name(data['name']), saved=data['saved']))
        except (OSError, TypeError, ValueError, KeyError, RecursionError):
            unavailable += 1
    items.sort(key=lambda row: row['saved'], reverse=True)
    return dict(ok=True, looks=items, unavailable=unavailable, limit=_LIMIT)


def read(root, mesh, form, identity):
    path = _file(_store(root, mesh, form), identity)
    try:
        data = json.loads(path.read_bytes())
        if data['mesh'] != mesh or data['form'] != form or not isinstance(data['image'], str):
            raise ValueError
        return dict(ok=True, id=identity, name=_name(data['name']), state=_state(data['state']),
                    image='data:image/png;base64,' + data['image'])
    except (OSError, KeyError, ValueError, TypeError, RecursionError):
        raise ValueError('Could not open that look. Select another reference.') from None


def save(root, body):
    mesh, form = body.get('mesh'), body.get('form')
    folder = _store(root, mesh, form)
    name = _name(body.get('name'))
    state = _state(body.get('state'))
    image = _image(body.get('image'))
    with project_transaction():
        saved = list_saved(root, mesh, form)['looks']
        if any(item['name'].casefold() == name.casefold() for item in saved):
            raise ValueError('That look is already saved. Choose a different name.')
        if len(saved) >= _LIMIT:
            raise ValueError(f'This form has {_LIMIT} saved looks. Remove one to make space.')
        identity = uuid.uuid4().hex
        atomic_json(folder/(identity+'.json'), dict(mesh=mesh, form=form, name=name, state=state, image=image,
                    saved=datetime.now(timezone.utc).isoformat()))
    return dict(ok=True, id=identity)


def delete(root, body):
    folder = _store(root, body.get('mesh'), body.get('form'))
    with project_transaction():
        _file(folder, body.get('id')).unlink()
    return dict(ok=True)
