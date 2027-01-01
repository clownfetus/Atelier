# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Reviewed PNG placement on one unshared UV island of a diffuse texture."""
import base64
import hashlib
import hmac
from io import BytesIO
import json
import math
from pathlib import Path
import secrets
import tempfile

import numpy as np
from PIL import Image, ImageChops

from atelier import asset_refs, config, jobs, project_meta
from atelier.handlers import texture_recolour
from atelier.storage import _digest, atomic_json, project_transaction, publish_project_files

_KEY = secrets.token_bytes(32)
_RETRY = 'The texture, artwork or placement changed. Pick the surface and review it again.'
_SHARED = 'This UV island is mirrored or shares pixels with another face. Choose a separate area.'
_SIZE = 4096


def _sign(*values):
    data = json.dumps(values, sort_keys=True, allow_nan=False).encode()
    return hmac.digest(_KEY, data, 'sha256').hex()


def _decode(data, limit):
    if not isinstance(data, str) or len(data) > 4 * ((limit + 2) // 3):
        raise ValueError('The image or UV selection is too large.')
    try:
        raw = base64.b64decode(data, validate=True)
    except ValueError:
        raise ValueError('Could not read the artwork or UV selection.') from None
    if not raw or len(raw) > limit:
        raise ValueError('The artwork or UV selection has an invalid size.')
    return raw


def _png(source, *, artwork=False):
    try:
        with Image.open(source, formats=['PNG']) as img:
            if max(img.size) > _SIZE or img.is_animated or img.mode.startswith(('I', 'F')):
                raise ValueError
            result = img.convert('RGBA')
    except (Image.DecompressionBombError, OSError, ValueError):
        raise ValueError('Use a single 8-bit PNG up to 4096 by 4096 pixels.') from None
    if artwork and result.getextrema()[3][1] == 0:
        raise ValueError('The artwork is fully transparent.')
    return result


def _encode(image, limit=None, resample=Image.Resampling.LANCZOS):
    if limit and max(image.size) > limit:
        image = image.copy()
        image.thumbnail((limit, limit), resample)
    buf = BytesIO()
    image.save(buf, 'PNG', compress_level=3)
    return base64.b64encode(buf.getvalue()).decode('ascii')


def island_mask(raw, size):
    """Rasterise at destination resolution. Shared triangle edges have a single owner."""
    if not raw or len(raw) % 28 or len(raw) > 200000 * 28:
        raise ValueError('Choose a smaller, complete mesh surface.')
    data = np.frombuffer(raw, dtype='<f4').reshape(-1, 7)
    if (not np.isfinite(data).all() or data.min() < 0 or data.max() > 1
            or not np.isin(data[:, 0], (0, 1)).all() or not data[:, 0].any()):
        raise ValueError('Artwork needs one selected surface inside a single UV tile.')
    selected = data[:, 0] == 1
    points = data[:, 1:].reshape(-1, 3, 2).astype('f8') * size
    width, height = size
    owners = np.zeros((height, width), dtype=bool)
    low = np.maximum(0, np.ceil(points.min(axis=1) - .5).astype(int))
    high = np.minimum(size, np.floor(points.max(axis=1) + .5).astype(int))
    # Ignore unrelated faces outside the selected bounds, even on large models.
    overlap = ((high > low[selected].min(axis=0)) & (low < high[selected].max(axis=0))).all(axis=1)
    work = 0
    winding = 0
    for i in np.concatenate((np.flatnonzero(selected), np.flatnonzero(~selected & overlap))):
        if i % 256 == 0:
            jobs.checkpoint()
        a, b, c = points[i]
        cross = (b[0]-a[0]) * (c[1]-a[1]) - (b[1]-a[1]) * (c[0]-a[0])
        if cross == 0:
            continue
        if selected[i]:
            if winding and winding != np.sign(cross):
                raise ValueError(_SHARED)
            winding = np.sign(cross)
        if cross < 0:
            a, b = b, a
        x0, y0 = low[i]
        x1, y1 = high[i]
        if x1 <= x0 or y1 <= y0:
            continue
        work += (x1-x0) * (y1-y0)
        if work > max(8_000_000, 24 * width * height):
            raise ValueError('This surface has too much UV overlap for artwork placement.')
        xs = np.arange(x0, x1)[None, :] + .5
        for start in range(y0, y1, 128):
            stop = min(start+128, y1)
            ys = np.arange(start, stop)[:, None] + .5
            inside = np.ones((stop-start, x1-x0), dtype=bool)
            for p, q in ((a,b), (b,c), (c,a)):
                dx, dy = q - p
                edge = dx * (ys-p[1]) - dy * (xs-p[0])
                inside &= edge >= 0 if dy < 0 or (dy == 0 and dx > 0) else edge > 0
            block = owners[start:stop, x0:x1]
            if (inside & block).any():
                raise ValueError(_SHARED)
            if selected[i]:
                block |= inside
    if not owners.any():
        raise ValueError('The selected island has no visible texture pixels.')
    return Image.fromarray(owners.astype('uint8') * 255)


def _state(gr):
    from atelier.web import routes
    root = Path(config.get_import_root()).resolve()
    parts = config.validate_game_rel(gr)
    if (len(parts) < 2 or not parts[-1].lower().startswith('t_') or '/'.join(parts) != gr
            or any(p.startswith('.') for p in parts)):
        raise ValueError('Choose a game diffuse texture.')
    base = config.project_base(gr, str(root))
    target = Path(base + '.png')
    folder = root / '.atelier' / 'artwork' / hashlib.sha256(gr.encode()).hexdigest()
    layer, backup = folder / 'layer.json', folder / 'before.png'
    if (routes._import_base(gr) != base or Path(base+'.dds').exists() or
            any(p.resolve() != p for p in (target, layer, backup))):
        raise ValueError('Use a regular PNG texture in its own project folder.')
    hashes = [_digest(p) if p.is_file() else None for p in (target, layer, backup)]
    record = json.loads(layer.read_text('utf-8')) if hashes[1] else {}
    if record and (record.get('game_rel') != gr or record.get('version') != 1):
        raise ValueError('The saved artwork record is unreadable.')
    current = bool(record and hashes[0] and record.get('after') == hashes[0])
    if current and record.get('before') != hashes[2]:
        raise ValueError('The original image for this artwork changed. Restore the project backup.')
    original = backup if current else target
    if not original.is_file():
        path = routes._texture_png(gr, original=True)
        if not path:
            raise ValueError('The original diffuse texture could not be read.')
        original = Path(path)
    revision = _sign(str(root), gr, hashes, _digest(original))
    return root, target, layer, backup, original, hashes, record, current, revision


def archive_files(root, folder):
    """Include only an active layer and its editable base, never local restore leftovers."""
    layer = Path(folder, 'layer.json')
    if not layer.is_file() or layer.is_symlink():
        return []
    record = json.loads(layer.read_text('utf-8'))
    gr = record['game_rel']
    if Path(folder).name != hashlib.sha256(gr.encode()).hexdigest():
        return []
    target = Path(config.project_base(gr, root) + '.png')
    if not target.is_file() or target.is_symlink() or record.get('after') != _digest(target):
        return []
    files = ['layer.json']
    if record.get('before'):
        original = Path(folder, 'before.png')
        if original.is_symlink() or not original.is_file() or _digest(original) != record['before']:
            raise ValueError('Restore the missing original for the artwork on ' + gr + ' before sharing.')
        files.append('before.png')
    return files


def open_surface(body):
    gr = body.get('game_rel')
    root, target, layer, backup, original, hashes, record, current, revision = _state(gr)
    source = _png(original)
    jobs.progress('Checking the selected UV island for overlaps…')
    mask = island_mask(_decode(body.get('uv'), 200000 * 28), source.size)
    footprint = hashlib.sha256(mask.tobytes()).hexdigest()
    if current and record.get('footprint') != footprint:
        raise ValueError('This texture already has artwork on another island. Pick the original area to edit or remove it.')
    encoded = _encode(mask)
    shared = asset_refs.find_references(gr)
    return dict(ok=True, game_rel=gr, image=_encode(source, 896), mask=encoded,
                surface=_sign(revision, encoded), size=list(source.size),
                saved=current, detached=bool(record and not current),
                warning=shared['summary'] if shared['is_shared'] else '',
                artwork=record['artwork'] if current else None,
                placement=record['placement'] if current else None)


def _place(source, mask, art, spec, *, contact=False):
    for key, low, high in [('x',0,1), ('y',0,1), ('width',.005,1), ('angle',-180,180), ('opacity',.01,1)]:
        value = spec.get(key)
        if type(value) not in (float,int) or not low <= value <= high:
            raise ValueError('The artwork position or size is invalid.')
    # Transform into a fixed-size destination to bound memory even for a tall, thin mark.
    width, height = source.size
    scale = art.width / (width * spec['width'])
    angle = math.radians(spec['angle'])
    a, b = math.cos(angle)*scale, math.sin(angle)*scale
    x, y = width * spec['x'], height * spec['y']
    matrix = (a, b, art.width/2 - a*x - b*y, -b, a, art.height/2 + b*x - a*y)
    placed = art.transform(source.size, Image.Transform.AFFINE, matrix, Image.Resampling.BICUBIC)
    alpha = ImageChops.multiply(mask, placed.getchannel('A')).point(lambda p: round(p * spec['opacity']))
    alpha = ImageChops.multiply(alpha, source.getchannel('A').point(lambda p: 255 if p else 0))
    result = Image.composite(placed, source, alpha)
    result.putalpha(source.getchannel('A'))
    changed = ImageChops.difference(source, result)
    r, g, b, a = changed.split()
    delta = ImageChops.lighter(r, ImageChops.lighter(g, b))
    if a.getbbox() or ImageChops.multiply(delta, ImageChops.invert(mask)).getbbox():
        raise ValueError('The artwork touched pixels outside the selected area.')
    count = width * height - delta.histogram()[0]
    if not count:
        raise ValueError('No visible pixels changed. Move the artwork inside the selected area.')
    return (result, count, delta.point(lambda p: 255 if p else 0)) if contact else (result, count)


def review(body, *, apply=False):
    from atelier.web import routes
    gr = body.get('game_rel')
    root, target, layer, backup, original, hashes, record, current, revision = _state(gr)
    encoded = body.get('mask')
    if not isinstance(encoded, str) or body.get('surface') != _sign(revision, encoded):
        raise ValueError(_RETRY)
    mask = Image.open(BytesIO(_decode(encoded, 12 * 1024**2)), formats=['PNG'])
    source = _png(original)
    if mask.mode != 'L' or mask.size != source.size:
        raise ValueError(_RETRY)
    footprint = hashlib.sha256(mask.tobytes()).hexdigest()
    remove = body.get('remove') is True
    contact = not apply and not remove and body.get('contact') is True
    if remove:
        if not current:
            raise ValueError(_RETRY)
        art, spec, result, count = None, None, source, None
    else:
        art, spec = body.get('artwork'), body.get('placement')
        if not isinstance(spec, dict) or set(spec) != {'x','y','width','angle','opacity'}:
            raise ValueError('Choose the artwork position and size.')
        image = _png(BytesIO(_decode(art, 8 * 1024**2)), artwork=True)
        jobs.progress('Checking placement and untouched pixels…')
        result, count, *changed_area = _place(source, mask, image, spec, contact=contact)
    review_id = _sign(revision, footprint, remove, art, spec, hashlib.sha256(result.tobytes()).hexdigest())
    if not apply:
        reply = dict(ok=True, review=review_id, changed=count, image=_encode(result, 896))
        if contact:
            # Downsample without growing the visible footprint. The temporary preview
            # mask is not signed, stored, or used in the editable layer or export.
            reply['contact'] = _encode(changed_area[0], 896, Image.Resampling.NEAREST)
        return reply
    if body.get('review') != review_id:
        raise ValueError(_RETRY)
    if not remove:
        cooked = routes.ensure_work_base(gr, prefer_exact=True)
        if not cooked or not Path(cooked + '.uasset').is_file():
            raise ValueError('The original texture is unavailable for export.')
    changes = []
    def write(path, before, staged=None):
        item = dict(path=path.relative_to(root).as_posix(), before=before)
        item.update({'source': str(staged)} if staged else {'remove': True})
        changes.append(item)

    with tempfile.TemporaryDirectory(prefix='atelier-artwork-') as stage:
        if remove:
            write(target, hashes[0], backup if hashes[2] else None)
            write(layer, hashes[1])
            write(backup, hashes[2])
        else:
            output = Path(stage, 'result.png')
            result.save(output, 'PNG')
            prior = hashes[2] if current else hashes[0]
            saved = dict(version=1, game_rel=gr, before=prior, after=_digest(output),
                         footprint=footprint, placement=spec, artwork=art)
            if not current:
                # Stage the exact existing bytes before replacing the PNG.
                write(backup, hashes[2], target if hashes[0] else None)
            write(target, hashes[0], output)
            meta = Path(stage, 'layer.json')
            atomic_json(meta, saved, allow_nan=False)
            write(layer, hashes[1], meta)
        with project_transaction():
            if _state(gr)[-1] != revision:
                raise ValueError(_RETRY)
            # Keep a pre-existing recolour editable once the layer is removed.
            recipe = project_meta.get_recolour(str(root), gr)
            if not current and hashes[0] and recipe and texture_recolour.is_current(target, recipe):
                data = project_meta.load(str(root))
                data['recolours'][gr]['sha256'] = hashes[0]
                file = root / '.atelier' / 'project.json'
                staged = Path(stage, 'project.json')
                atomic_json(staged, data, allow_nan=False)
                write(file, _digest(file), staged)
            jobs.begin_publication('Saving the reviewed artwork…')
            publish_project_files(str(root), changes)
    try:
        Path(config.project_base(gr, routes.THUMBS_DIR) + '.png').unlink(missing_ok=True)
    except OSError:
        pass
    return {'ok': True, 'game_rel': gr, 'removed': remove, 'ver': str(target.stat().st_mtime_ns) if target.exists() else '0'}
