# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Named project colours. Only saved, individually identified edits can join a link."""
from dataclasses import dataclass
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import re
import secrets
import tempfile

from atelier import config, jobs, project_meta
from atelier.bulk import _stored_number
from atelier.handlers import hdr_texture, material, texture_recolour as recolour, vfx
from atelier.properties import mark_changed
from atelier.storage import _digest, atomic_json, project_transaction, publish_project_files
from atelier.themes import srgb_hex_to_linear

_SECRET = secrets.token_bytes(32)
_REVIEW = 'The selection or a saved edit changed. Reopen Linked colours and review it again.'
_KEY = 'linked_colours'


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _hex(rgb):
    scale = max(1, *rgb)
    def channel(x):
        x = max(0, min(x / scale, 1))
        return round(255 * (12.92 * x if x <= .0031308 else 1.055 * x ** (1 / 2.4) - .055))
    return '#' + ''.join(f'{channel(x):02X}' for x in rgb)


@dataclass
class Asset:
    path: str
    file: Path
    kind: str
    version: str
    document: dict

    def fields(self):
        doc = self.document
        if self.kind == 'texture':
            for i, region in enumerate(doc.get('regions') or [doc]):
                label = f"Region {i+1} · {region['source']}" if 'source' in region else 'Whole texture'
                yield label, region, None
        elif self.kind == 'material':
            props = material._ex_props(doc['Exports'][0])
            for index, entry in enumerate((material._gn(props, 'VectorParameterValues') or {}).get('Value', [])):
                name, colour = material._mat_pname(entry), material._mat_color(entry)
                if name and colour:
                    yield f'{name} · {index+1}', colour, entry
        else:
            for group in doc.get('vfx_edits', []):
                if group.get('channels') != 4 or not vfx._valid_stops(group.get('stops'), 4):
                    continue
                exports = ', '.join(str(i) for i in group['export_indices'])
                for i, stop in enumerate(group['stops']):
                    yield f'Curve {exports} · point {i+1}', stop, group

    def rows(self):
        for label, value, entry in self.fields():
            if self.kind == 'texture':
                colour, peak = value['colour'], None
            else:
                rgb = [_stored_number(value[k]) for k in 'RGB'] if self.kind == 'material' else value[:3]
                if min(rgb) < 0 or not all(math.isfinite(x) for x in rgb):
                    continue
                colour = _hex(rgb)
                peak = max(rgb) if self.kind == 'vfx' or max(rgb) > 1 else None
                if peak == 0:
                    continue
            row = {'id': _hash([self.path, self.kind, label]), 'game_rel': self.path, 'kind': self.kind,
                   'label': label, 'colour': colour, 'peak': peak, 'version': self.version}
            yield row, value, entry


def _read_asset(root, path, kind, meta):
    base = config.project_base(path, root)
    file = Path(base + ('.png' if kind == 'texture' else '.json'))
    if file.is_symlink() or not file.is_file():
        return None
    if kind == 'texture':
        recipe = meta['recolours'].get(path)
        if not recipe or hdr_texture.project_info(base) or Path(base + '.dds').exists():
            return None
        if not recolour.is_current(file, recipe):
            return None
        doc = recolour.recipe(**{k: recipe[k] for k in ('colour','mode','strength','curve','regions') if k in recipe})
        version = _digest(file)
    else:
        if file.stat().st_size > 32 * 1024 * 1024:
            return None
        data = file.read_bytes()
        version = hashlib.sha256(data).hexdigest()
        doc = json.loads(data.decode('utf-8-sig'))
    return Asset(path, file, kind, version, doc)


def _links(meta):
    links = meta.get(_KEY, {})
    if not isinstance(links, dict) or not all(isinstance(item, dict) and isinstance(item.get('targets'), list)
                                             for item in links.values()):
        raise ValueError('The saved colour links are unreadable. Restore project.json from a backup.')
    return links


def catalogue():
    """Use only project files. Browsing never decodes a game package or imports an asset."""
    from atelier.web.browse import project_edits_in_folder
    root = config.get_import_root()
    meta = project_meta.load(root)
    links = _links(meta)
    rows, skipped = [], []
    for directory, folders, files in os.walk(root):
        folders[:] = [d for d in folders if not d.startswith('.')]
        for path, kind, file, _ in project_edits_in_folder(root, directory, files):
            if '/' not in path or kind not in ('texture', 'material', 'vfx') or (kind == 'texture' and path not in meta['recolours']):
                continue
            jobs.checkpoint()
            try:
                asset = _read_asset(root, path, kind, meta)
                if asset and asset.file == Path(file):
                    rows.extend([row for row, *_ in asset.rows()])
                elif path in meta['recolours']:
                    skipped.append(path)
            except (KeyError, IndexError, TypeError, ValueError, AttributeError, OSError):
                skipped.append(path)
    return {'ok': True, 'revision': _hash(links), 'links': links, 'palette': meta['palette'],
            'targets': sorted(rows, key=lambda row: row['game_rel'].casefold()), 'skipped': skipped}


def _set_colour(asset, field, colour):
    row, value, entry = field
    if asset.kind == 'texture':
        value['colour'] = colour
        return colour
    rgb = srgb_hex_to_linear(colour)
    if row['peak'] is not None:
        peak = max(rgb)
        if not peak:
            raise ValueError('Choose a non-black colour to keep the intensity of HDR and effect points.')
        rgb = [x / peak * row['peak'] for x in rgb]
    if asset.kind == 'material':
        mark_changed(entry, material._gn(entry['Value'], 'ParameterValue'))
        value.update(zip('RGB', rgb))
    else:
        value[:3] = rgb
    return _hex(rgb)


def _validate_vfx(asset):
    # Only for manually selected saved points. The inferred kind here cannot
    # authorise an automatic costume edit.
    current = vfx.read_vfx(asset.path, original=True)['groups']
    vfx._clean_vfx_groups(asset.document['vfx_edits'], current)
    vfx.verify_vfx_luts(asset.path, asset.document, current)
    return {tuple(sorted(group['export_indices'])) for group in current
            if group.get('kind') in ('color', 'emission') and group.get('channels') == 4}, current


def review(body, *, apply=False):
    from atelier.web import routes
    root = config.get_import_root()
    meta_file = Path(config.project_base('.atelier/project.json', root))
    with project_transaction():
        before = _digest(meta_file) if meta_file.is_file() else None
        meta = project_meta.load(root)
    links = _links(meta)
    key, name, colour = body.get('id'), body.get('name'), body.get('colour')
    selected = body.get('targets')
    if not isinstance(key, str) or (key and key not in links) or body.get('revision') != _hash(links):
        raise ValueError(_REVIEW)
    if (not isinstance(selected, list) or len(selected) > 128 or not all(isinstance(t, dict) for t in selected)
            or (not key and not selected)):
        raise ValueError('Choose up to 128 saved colours for the link.')
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 48 or not name.isprintable():
        raise ValueError('Give the colour a name of up to 48 characters.')
    name = name.strip()
    if not isinstance(colour, str) or not re.fullmatch('#[0-9a-fA-F]{6}', colour):
        raise ValueError('Choose a colour using six hexadecimal digits.')
    colour = colour.upper()
    if not key and len(links) >= 16:
        raise ValueError('This project has 16 linked colours. Unlink one to make room.')
    owners = {t['id'] for other, item in links.items() if other != key for t in item['targets']}
    if any(item['name'].casefold() == name.casefold() for other, item in links.items() if other != key):
        raise ValueError('That name already belongs to another linked colour.')
    old = {t['id']: t for t in links.get(key, {}).get('targets', [])}
    assets, fields, sources, permitted = {}, {}, {}, {}
    vfx_layouts = {}
    rows, targets, seen = [], [], set()
    for item in selected:
        jobs.checkpoint()
        path, kind, field_id = item.get('game_rel'), item.get('kind'), item.get('id')
        parts = config.validate_game_rel(path)
        if (len(parts) < 2 or path != '/'.join(parts) or any(p.startswith('.') for p in parts)
                or not isinstance(field_id, str) or field_id in seen or field_id in owners
                or not (kind == 'material' and material.is_material(path)
                        or kind == 'vfx' and vfx.is_vfx(path) and not vfx.is_mpc(path)
                        or kind == 'texture' and path in meta['recolours'])):
            raise ValueError(_REVIEW)
        seen.add(field_id)
        if path not in assets:
            jobs.progress('Checking ' + parts[-1])
            asset = _read_asset(root, path, kind, meta)
            if not asset:
                raise ValueError(_REVIEW)
            assets[path] = asset
            fields[path] = {field[0]['id']: field for field in asset.rows()}
            if kind == 'texture':
                source = routes._texture_png(path, original=True)
                if not source or not os.path.isfile(source):
                    raise ValueError('The original texture is unavailable. Open it again in Model Studio.')
                sources[path] = (source, _digest(source))
            elif kind == 'vfx':
                permitted[path], vfx_layouts[path] = _validate_vfx(asset)
        asset = assets[path]
        field = fields[path].get(field_id)
        if (not field or asset.kind != kind or asset.version != item.get('version') or
                (field_id in old and old[field_id]['version'] != asset.version)):
            raise ValueError(_REVIEW)
        if kind == 'vfx' and tuple(sorted(field[2]['export_indices'])) not in permitted[path]:
            raise ValueError('This effect point is not a verified colour. Untick it before continuing.')
        row = field[0]
        after = _set_colour(asset, field, colour)
        rows.append({**row, 'after': after})
        targets.append({k: row[k] for k in ('id', 'game_rel', 'kind', 'label', 'version')})
    removed = [t for identifier, t in old.items() if identifier not in seen]
    for path, layout in vfx_layouts.items():
        vfx.protect_vfx_luts(path, assets[path].document, layout)
    proof = _hash([str(root), key, name, colour, targets, removed, links, sources,
                   {p: assets[p].document for p in assets}])
    signature = hmac.digest(_SECRET, proof.encode(), 'sha256').hex()
    if not apply:
        return {'ok': True, 'review': signature, 'rows': rows, 'removed': removed}
    if body.get('review') != signature:
        raise ValueError(_REVIEW)
    if targets:
        links[key or secrets.token_hex(12)] = {'name': name, 'colour': colour, 'targets': targets}
    else:
        del links[key]
    meta[_KEY] = links
    with tempfile.TemporaryDirectory(prefix='atelier-colours-') as stage:
        changes = []
        for i, (path, asset) in enumerate(assets.items()):
            jobs.checkpoint()
            jobs.progress('Preparing ' + os.path.basename(path), i, len(assets))
            dest = Path(stage, str(i) + asset.file.suffix)
            if asset.kind == 'texture':
                source, source_hash = sources[path]
                recolour.save(source, dest, asset.document)
                if source_hash != _digest(source):
                    raise ValueError(_REVIEW)
            else:
                atomic_json(dest, asset.document, allow_nan=False)
                meta['asset_opts'].get(path, {}).pop('color_inten', None)
            latest = _digest(dest)
            if asset.kind == 'texture':
                meta['recolours'][path] = {**asset.document, 'sha256': latest}
            for link in links.values():
                for t in link['targets']:
                    if t['game_rel'] == path and t['version'] == asset.version:
                        t['version'] = latest
            changes.append(dict(path=asset.file.relative_to(root).as_posix(), before=asset.version, source=str(dest)))
        staged_meta = Path(stage, 'project.json')
        atomic_json(staged_meta, meta, allow_nan=False)
        changes.append(dict(path='.atelier/project.json', before=before, source=str(staged_meta)))
        jobs.begin_publication('Saving linked colours…')
        publish_project_files(root, changes)
    for path in sources:
        try:
            Path(config.project_base(path, routes.THUMBS_DIR) + '.png').unlink(missing_ok=True)
        except OSError:
            pass
    return {'ok': True, 'saved': len(targets), 'removed': len(removed)}
