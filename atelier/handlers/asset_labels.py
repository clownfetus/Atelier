# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Label exact installed asset packages using cooked tables and localisation.

Table fields and localisation keys are cross-checked against RivalsPorting's
AssetLoaderService. Atelier reads the local installation with its own tools.
"""
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import struct
import zlib
from subprocess import TimeoutExpired
from tempfile import TemporaryDirectory
from threading import Lock, Thread
from time import monotonic
from typing import NamedTuple

from atelier import config, index
from atelier.handlers.gallery_scene import _installed_documents, _properties, _soft_package, gallery_colour_id
from atelier.storage import atomic_json


_TABLES = {
    'emote': 'Data/DataTable/UI/HeroSkin/UIHeroEmoteTable.uasset',
    'mvp': 'Data/DataTable/UI/HeroSkin/UIHeroMVPTable.uasset',
    'spray': 'Data/DataTable/UI/HeroSkin/UIHeroSprayTable.uasset',
    'nameplate': 'Data/DataTable/UI/HeroSkin/UIHeroNameplateTable.uasset',
    'accessory': 'Data/DataTable/MarvelItemTable.uasset',
    'mood': 'Data/DataTable/MarvelMoodTable.uasset',
    'skin': 'Data/DataTable/HeroGallery/UISkinTable.uasset',
    'hero': 'Data/DataTable/HeroGallery/UIHeroTable.uasset',
}
_CACHE_VERSION = 8
_LANGUAGE = 'en'
_RETRY_MIN = 30.0
_RETRY_MAX = 300.0
_KINDS = frozenset(('emote', 'mvp', 'spray', 'nameplate', 'accessory', 'mood'))
_ITEM_MESH_SUFFIXES = {'slot_03810300001': ('_Spring_02',)}
_EMPTY = {}
_LOCK = Lock()
_request = None
_snapshot_key = None
_snapshot = _EMPTY
_inventory = _EMPTY
_snapshot_complete = False
_worker = None
_failed_key = None
_retry_after = 0.0
_retry_delay = 0.0
_LOG = logging.getLogger(__name__)


def asset_key(path):
    """Normalise package paths, keeping high- and low-resolution mounts distinct."""
    if not isinstance(path, str):
        return ''
    path = path.strip().replace('\\', '/').casefold()
    if "'" in path and path.endswith("'"):
        path = path.split("'", 1)[1][:-1]
    mounted = path.removeprefix('../../../')
    for prefix, mount in (
        ('/game/marvel/', ''), ('marvel/content/marvel/', ''),
        ('/game/marvel_lq/', 'marvel_lq/'), ('marvel/content/marvel_lq/', 'marvel_lq/'),
    ):
        if mounted.startswith(prefix):
            path = mount + mounted[len(prefix):]
            break
    folder, separator, name = path.rpartition('/')
    name = name.split('.', 1)[0]
    path = folder + separator + name
    if name == 'none' or not all(part and part not in ('.', '..') and ':' not in part for part in path.split('/')):
        return ''
    return path


def indexed_main_package(path, indexed):
    key = asset_key(path)
    entry = indexed.get(key + '.uasset') if key else None
    if entry and entry[2].replace(chr(92), '/').rstrip('/').casefold() == 'marvel/content/marvel':
        return entry[0]
    return None


def _rows(document):
    for export in document.get('Exports', ()):
        for row in (export.get('Table') or {}).get('Data', ()):
            if isinstance(row, dict) and isinstance(row.get('Name'), str):
                yield row['Name'], row.get('Value') or []


def _field(fields, name):
    return next((field for field in fields if isinstance(field, dict)
                 and (field.get('Name') == name or str(field.get('Name')).startswith(name + '_'))), {})


def _identifier(value):
    return str(value) if type(value) in (str, int) and re.fullmatch(r'[0-9]+', str(value)) else ''


def _skin_id(hero, skin):
    if len(hero) == 4 and len(skin) == 3:
        return '' if skin == '000' else hero + skin
    if len(skin) == 7:
        if skin.endswith('000') or (len(hero) == 4 and not skin.startswith(hero)):
            return ''
        return skin
    return ''


def _label(value):
    if not isinstance(value, str):
        return ''
    value = value.strip()
    if len(value) > 300 or value.casefold() in ('none', 'null'):
        return ''
    if value.lower().startswith('0x'):
        try:
            decoded = bytes.fromhex(value[2:]).decode('ascii')
        except ValueError:
            return ''
        return decoded.replace('_', ' ').title() if decoded.isprintable() else ''
    return value


class _Names:
    def __init__(self, tables):
        self.tables = {namespace.casefold(): entries for namespace, entries in tables.items()}
        self.cosmetics = dict(self.tables.get('123_customize_st', {}))
        for namespace, entries in self.tables.items():
            if namespace.startswith('123_customize_') and namespace.endswith('_st'):
                for key, text in entries.items():
                    self.cosmetics.setdefault(key, text)

    def text(self, field):
        value = field.get('Value')
        table = field.get('TableId') or field.get('Namespace') or ''
        if isinstance(value, str) and (table or field.get('HistoryType') == 'Base'):
            namespace = table.rsplit('/', 1)[-1].rsplit('.', 1)[-1].casefold()
            localised = _label(self.tables.get(namespace, {}).get(value))
            if localised:
                return localised
        if field.get('HistoryType') == 'StringTableEntry':
            return _label(self.cosmetics.get(value)) if isinstance(value, str) else ''
        return _label(field.get('CultureInvariantString') or field.get('SourceValue') or value)

    def cosmetic(self, asset_id):
        return _label(self.cosmetics.get(f'MarvelItemTable_{asset_id}_ItemName'))

    def table_name(self, table, asset_id):
        return _label(self.cosmetics.get(f'{table}_{asset_id}_Name'))


def _hero_names(document, names):
    heroes = {}
    for _, fields in _rows(document):
        hero = _identifier(_field(fields, 'HeroID').get('Value'))
        shape = _identifier(_field(fields, 'ShapeID').get('Value')) or '0'
        basic = _field(fields, 'HeroBasic').get('Value') or []
        name = names.text(_field(basic, 'TName'))
        if hero and name:
            heroes[hero, shape] = name
    return heroes


def _inventory_names(documents, localisation, indexed):
    names = _Names(localisation)
    hero_forms, skin_forms = {}, {}
    # An exact cooked identifier should name an actual installed folder.
    # Strip only after checking the Characters hierarchy, with no ID by basename.
    folders = set()
    for path in indexed:
        if path.startswith('characters/'):
            parts = path.split('/', 3)
            if len(parts) == 4 and re.fullmatch(r'[0-9]{4}', parts[1]) and re.fullmatch(parts[1] + r'[0-9]{3}', parts[2]):
                folders.update(parts[1:3])

    for (hero_id, shape), title in _hero_names(documents.get('hero', {}), names).items():
        if hero_id in folders:
            hero_forms.setdefault(hero_id, {})[shape] = title
    for row, fields in _rows(documents.get('skin', {})):
        identity = _properties(_field(fields, 'Identifier').get('Value'))
        hero_id = _identifier(identity.get('HeroID'))
        costume = _skin_id(hero_id, _identifier(identity.get('SkinID')))
        raw_item = _field(fields, 'SkinItemID').get('Value')
        item = _identifier(raw_item)
        shape = _identifier(identity.get('ShapeID')) or '0'
        title = (names.cosmetic(item) if item else '') or names.text(_field(fields, 'SkinName'))
        if not raw_item and not any(identity.values()):
            if colour := gallery_colour_id(row, _field(fields, 'ShowActorClass').get('Value')):
                hero_id, costume = colour[:4], colour
        if not title and costume and raw_item in (None, '', costume, 'ps' + costume):
            title = names.cosmetic('ps' + costume)
        if not title or not re.fullmatch(r'[0-9]{4}', hero_id):
            continue
        for key in dict.fromkeys((costume, item)):
            if key in folders and re.fullmatch(hero_id + r'[0-9]{3}', key):
                forms = skin_forms.setdefault(key, {})
                forms[shape] = title if shape not in forms or forms[shape] == title else ''

    result = {}
    for kind, grouped in (('hero', hero_forms), ('skin', skin_forms)):
        for key, candidate in grouped.items():
            forms = {shape: name for shape, name in candidate.items() if name}
            variants = set(forms.values())
            default = forms.get('0') or (next(iter(variants)) if len(variants) == 1 else None)
            if forms:
                result[key] = {'kind': kind, 'hero': key[:4], 'name': default, 'forms': forms}
                if kind == 'skin' and f'ui/textures/show/skin/img_skin_{key}.uasset' in indexed:
                    result[key]['installed_portrait'] = True
    return result


def _animation_refs(fields):
    for field, asset_type in (('Anim', 'AnimSequence'), ('AnimMT', 'AnimMontage')):
        package = _soft_package(fields.get(field))
        if package:
            yield package, asset_type


def _emote_variants(fields, identity):
    hero = _identifier(identity.get('HeroID'))
    shape = _identifier(identity.get('ShapeID')) or '0'
    skin = _identifier(identity.get('SkinID'))
    yield fields, hero, shape, skin
    for entry in fields.get('HeroUniversalAnims') or ():
        universal = _properties(entry.get('Value'))
        hero = _identifier(universal.get('HeroID'))
        for entry in universal.get('ShapeUniversalAnims') or ():
            variant = _properties(entry.get('Value'))
            yield variant, hero, _identifier(variant.get('ShapeID')) or '0', ''


def _record(label, kind, asset_id, **details):
    return {'label': label, 'kind': kind, 'asset_id': asset_id,
            **{key: value for key, value in details.items() if value}}


def _accessory_assets(row, indexed):
    item_id, index_id = row.get('item_id', ''), row.get('index_id', '')
    index_id = _identifier(index_id)
    if len(index_id) < 7:
        return
    hero_id = index_id[2:6]
    mesh_dir = f'Characters/{hero_id}/{hero_id}001/Slots/Accessories/{index_id}/Meshes'
    stem = f'SK_Slot_{index_id[:-4]}_{index_id[-4:]}'
    for suffix in ('', *_ITEM_MESH_SUFFIXES.get(item_id.casefold(), ())):
        path = f'{mesh_dir}/{stem}{suffix}'
        if asset_key(path) + '.uasset' in indexed:
            yield path, 'SkeletalMesh', hero_id
    icon_paths = row.get('icons') or ()
    numeric_id = _identifier(item_id[5:] if item_id.casefold().startswith('slot_') else item_id)
    high_res = f'UI/Textures/Mall/PendantCard/img_mall_{numeric_id}_pendant' if numeric_id else ''
    for path in (*icon_paths, high_res):
        key = asset_key(path)
        if key and key + '.uasset' in indexed:
            yield path, 'Texture2D', hero_id


def _collect_labels(documents, localisation, *, accessories=(), indexed=None):
    indexed = indexed or {}
    names = _Names(localisation)
    heroes = _hero_names(documents.get('hero', {}), names)
    labels, ambiguous = {}, set()

    def add(path, record):
        key = asset_key(path)
        if not key or not record['label'] or key in ambiguous:
            return
        previous = labels.get(key)
        if previous and (previous['kind'], previous['label']) != (record['kind'], record['label']):
            # The game can reuse a presentation texture for several catalogue
            # items. An ambiguous link should leave the raw asset name visible.
            del labels[key]
            ambiguous.add(key)
        elif previous is None:
            labels[key] = record
        else:
            labels[key] = {field: value for field, value in previous.items() if record.get(field) == value}

    for asset_id, fields in _rows(documents.get('emote', {})):
        row = _properties(fields)
        identity = _properties(row.get('EmoteIdentifier'))
        emote_id = _identifier(identity.get('EmoteID'))
        item_id = ''.join(_identifier(identity.get(part)) for part in ('HeroID', 'SkinID', 'EmoteID'))
        label = names.text(_field(fields, 'EmoteName')) or names.cosmetic(item_id)
        for variant, hero, shape, skin in _emote_variants(row, identity):
            display = label
            if emote_id == '201':
                hero_name = heroes.get((hero, shape)) or heroes.get((hero, '0'))
                display = f'{hero_name} · Lobby' if hero_name else label
            props = [str(item.get('WeaponName')) for entry in (variant.get('WeaponAnim') or ())
                     if (item := _properties(entry.get('Value'))).get('WeaponName')]
            for package, asset_type in _animation_refs(variant):
                add(package, _record(display, 'emote', asset_id, hero_id=hero, shape_id=shape,
                                     skin_id=_skin_id(hero, skin),
                                     animation_group='lobby' if emote_id == '201' else 'emote',
                                     asset_type=asset_type, prop_names=props))

    for asset_id, fields in _rows(documents.get('mvp', {})):
        row = _properties(fields)
        identity = _properties(row.get('Identifier'))
        hero = _identifier(identity.get('HeroID'))
        shape = _identifier(identity.get('ShapeID')) or '0'
        # Some rows' MVPName points to a shared placeholder string table key.
        # Prefer the localisation keyed by this exact MVP item or row.
        label = names.cosmetic(asset_id) or names.table_name('UIHeroMVPTable', asset_id)
        mvp_name = _field(fields, 'MVPName')
        if not label and mvp_name.get('HistoryType') != 'StringTableEntry':
            label = names.text(mvp_name)
        if not label and (hero_name := heroes.get((hero, shape)) or heroes.get((hero, '0'))):
            label = f'{hero_name} MVP'
        for entry in row.get('SkinBindList') or ():
            binding = _properties(entry.get('Value'))
            add(_soft_package(binding.get('LevelSequencePlayStyle')), _record(
                label, 'mvp', asset_id, asset_type='LevelSequence', hero_id=hero,
                skin_id=_skin_id(hero, _identifier(binding.get('SkinItemID')))
                        or _skin_id(hero, _identifier(identity.get('SkinID'))),
                shape_id=_identifier(binding.get('HeroShapeID')) or shape,
            ))

    for kind, table, links in (
        ('spray', 'UIHeroSprayTable', ('Spray',)),
        ('nameplate', 'UIHeroNameplateTable', ('SlimTexture', 'Avatar')),
    ):
        for asset_id, fields in _rows(documents.get(kind, {})):
            row = _properties(fields)
            label = names.cosmetic(asset_id) or names.table_name(table, asset_id) or names.text(_field(fields, 'Name'))
            record = _record(label, kind, asset_id, asset_type='Texture2D')
            for field in links:
                package = _soft_package(row.get(field))
                if kind == 'nameplate' and field == 'SlimTexture' and row.get('Type') == 'DYNAMIC':
                    source = _properties(row.get('DynamicCardSpine'))
                    atlas_ref = _soft_package(source.get('altas') or source.get('Atlas'))
                    atlas = (indexed_main_package(atlas_ref, indexed)
                             if asset_key(atlas_ref).startswith('ui/spineanimation/') else None)
                    fallback = {**record, 'label': label or f'Nameplate {asset_id}',
                                'nameplate_role': 'static_fallback'}
                    if atlas:
                        fallback['nameplate_atlas'] = atlas
                    add(package, fallback)
                else:
                    add(package, record)

    for asset_id, fields in _rows(documents.get('mood', {})):
        path = _soft_package(_field(fields, 'Icon').get('Value'))
        key = asset_key(path)
        if key and key + '.uasset' in indexed:
            label = (_label(names.cosmetics.get(f'MarvelMoodTable_{asset_id}_MoodName'))
                     or names.text(_field(fields, 'MoodName')))
            add(path, _record(label, 'mood', asset_id, asset_type='Texture2D'))

    for row in accessories:
        item_id = row['item_id']
        key = row.get('name_key') or ''
        table = row.get('table_id') or ''
        label = names.cosmetic(item_id)
        if not label and isinstance(key, str) and key:
            namespace = table.rsplit('/', 1)[-1].rsplit('.', 1)[-1].casefold()
            label = _label(names.tables.get(namespace, {}).get(key)) or _label(names.cosmetics.get(key))
        if not label:
            label = _label(row.get('source_name'))
        if label:
            for path, asset_type, hero_id in _accessory_assets(row, indexed):
                add(path, _record(label, 'accessory', item_id, asset_type=asset_type, hero_id=hero_id))
    return labels


def _read_localisation(paks, language):
    from atelier.handlers import audio_subtitles, wwise_pak
    from atelier.legacy_pak import PakError

    locales = dict.fromkeys(('en', language.split('-', 1)[0], language))
    by_language = {code: {} for code in locales}
    complete = True
    for path in paks:
        try:
            reader = wwise_pak.PakReader(path)
        except PakError:
            # Skip non-readable or IoStore stub paks without poisoning cacheability.
            _LOG.debug('Skipping unreadable pak %s', path.name, exc_info=True)
            continue
        except (OSError, ValueError, RuntimeError, struct.error, zlib.error):
            complete = False
            _LOG.debug('Could not open pak %s for localisation', path.name, exc_info=True)
            continue
        try:
            for name in reader.names:
                mounted = (reader.mount.rstrip('/') + '/' + name.lstrip('/')).replace('\\', '/').casefold()
                mounted = mounted.removeprefix('../../../').lstrip('/')
                for code in locales:
                    if mounted == f'marvel/content/localization/game/{code}/game.locres':
                        for namespace, values in audio_subtitles.parse_locres(reader.read_file(name)).items():
                            by_language[code].setdefault(namespace, {}).update(values)
        except (OSError, PakError, ValueError, RuntimeError, struct.error, zlib.error):
            complete = False
            _LOG.debug('Could not read localisation from %s', path.name, exc_info=True)
    tables = {}
    for resource in by_language.values():
        for namespace, values in resource.items():
            tables.setdefault(namespace, {}).update(values)
    return tables, complete


def _accessory_tool():
    from atelier import hostos
    from atelier.tools import NATIVE
    return hostos.installed_tool(NATIVE)


def _read_accessories():
    from atelier import hostos
    from atelier.tools import NATIVE, _aes_hex

    binary = _accessory_tool()
    if not binary:
        return []
    with TemporaryDirectory(prefix='atelier-accessory-labels-') as directory:
        target = Path(directory) / 'accessories.json'
        process = hostos.run_exe([NATIVE, 'accessory-labels', '--paks', os.path.abspath(config.PAKS),
                                 '--aes', _aes_hex(), '--usmap', os.path.abspath(config.USMAP),
                                 '--out', os.path.abspath(str(target))],
                                cwd=str(Path(binary).parent), capture_output=True, text=True, timeout=100)
        if process.returncode == 2 and 'Unknown command: accessory-labels' in process.stderr:
            # Earlier native builds cannot decode this table. Tool upgrades
            # change the label fingerprint, so accessories will be tried again.
            return []
        if process.returncode or not target.is_file():
            raise RuntimeError('The installed accessory table could not be decoded.')
        rows = json.loads(target.read_text(encoding='utf-8'))
        if not isinstance(rows, list) or any(not isinstance(row, dict) or
                not isinstance(row.get('item_id'), str) or not isinstance(row.get('index_id'), str) or
                not isinstance(row.get('icons', []), list) or
                not all(isinstance(icon, str) for icon in row.get('icons', [])) for row in rows):
            raise ValueError('The native accessory table format is invalid.')
        return rows


def _source(language):
    try:
        if not config.PAKS or not config.USMAP:
            return None, []
        root, mapping = Path(config.PAKS), Path(config.USMAP)
        stamp = mapping.stat()
        if not root.is_dir() or not config.has_pak_files(root):
            return None, []
        paks = sorted(
            (path for path in root.glob('*.pak')
             if path.is_file() and path.stem.lower() not in config.MODLOADER_STEMS),
            key=lambda path: (path.stem.lower().endswith('_p'), path.name.casefold()),
        )
        archive_stamps = [(pak.name, (stat := pak.stat()).st_mtime_ns, stat.st_size) for pak in paks]
        binary = _accessory_tool()
        try:
            native = Path(binary).stat() if binary else None
        except OSError:
            native = None
        native_stamp = (str(binary), native.st_mtime_ns, native.st_size) if native else None
        source = (str(root.resolve()), index._utoc_key(), str(mapping.resolve()), stamp.st_mtime_ns,
                  stamp.st_size, archive_stamps, language, native_stamp)
        return hashlib.sha256(repr(source).encode()).hexdigest()[:32], paks
    except OSError:
        return None, []


class _BuildResult(NamedTuple):
    labels: dict
    complete: bool
    inventory: dict | None = None


def _table_readable(document):
    exports = document.get('Exports') if isinstance(document, dict) else None
    return isinstance(exports, list) and any(
        isinstance(export, dict) and isinstance(export.get('Table'), dict) and
        isinstance(export['Table'].get('Data'), list) for export in exports
    )


def _build(ident, paks, language):
    cache = Path(config._CACHE) / 'asset-labels' / f'v{_CACHE_VERSION}-{ident}.json'
    try:
        cached = json.loads(cache.read_text(encoding='utf-8'))
        labels, inventory = cached.get('labels'), cached.get('inventory')
        if (isinstance(labels, dict) and isinstance(inventory, dict)
                and all(isinstance(row, dict) and row.get('kind') in _KINDS
                        and isinstance(row.get('label'), str) for row in labels.values())
                and all(re.fullmatch(r'[0-9]{4}(?:[0-9]{3})?', key) and isinstance(row, dict)
                        and row.get('kind') in ('hero', 'skin')
                        and (row.get('name') is None or isinstance(row['name'], str))
                        and isinstance(row.get('forms', {}), dict)
                        and all(isinstance(value, str) for value in row.get('forms', {}).values())
                        for key, row in inventory.items())):
            return _BuildResult(labels, True, inventory)
    except (OSError, ValueError, AttributeError):
        pass

    indexed = index.index_lookup()
    expected = tuple(path for path in _TABLES.values()
                     if (entry := indexed.get(path.casefold())) and
                     entry[2].replace('\\', '/').rstrip('/').casefold() == 'marvel/content/marvel')
    # A broken index may hide tables. An older, fully indexed install can
    # legitimately lack a category, so that absence is otherwise settled.
    complete = len(expected) == len(_TABLES) or not index.index_warnings()
    labels, inventory, decoded, accessories = {}, {}, {}, []
    accessory_table = _TABLES['accessory']
    cooked_paths = tuple(path for path in expected if path != accessory_table)
    if cooked_paths:
        installed = _installed_documents((), cooked_paths)
        decoded = {kind: installed[path] for kind, path in _TABLES.items()
                   if _table_readable(installed.get(path))}
        if any(kind not in decoded for kind, path in _TABLES.items() if path in cooked_paths):
            complete = False
    if accessory_table in expected:
        try:
            accessories = _read_accessories()
        except (OSError, RuntimeError, ValueError, TimeoutExpired) as error:
            _LOG.debug('Could not read accessory metadata: %s', error)
            complete = False
    if decoded or accessories:
        localised, locale_complete = _read_localisation(paks, language)
        labels = _collect_labels(decoded, localised, accessories=accessories, indexed=indexed)
        inventory = _inventory_names(decoded, localised, indexed)
        complete = complete and locale_complete

    if complete and ident == _source(language)[0]:
        try:
            atomic_json(cache, {'labels': labels, 'inventory': inventory}, ensure_ascii=False)
        except OSError:
            pass
    return _BuildResult(labels, complete, inventory)


def _load(ident, paks, language):
    global _snapshot_key, _snapshot, _snapshot_complete, _inventory, _worker, _failed_key, _retry_after, _retry_delay
    try:
        result = _build(ident, paks, language)
    except Exception:
        # Asset names are optional. Keep the browser usable and allow a retry.
        _LOG.debug('Could not build installed asset labels', exc_info=True)
        result = None
    with _LOCK:
        if ident == _request:
            if result is not None and (result.complete or result.labels or result.inventory or _snapshot_key != ident):
                if _snapshot_key != ident or result.labels != _snapshot:
                    _snapshot = result.labels or _EMPTY
                if _snapshot_key != ident or (result.inventory or {}) != _inventory:
                    _inventory = result.inventory or _EMPTY
                _snapshot_key, _snapshot_complete = ident, result.complete
            if result is None or not result.complete:
                _retry_delay = min(_RETRY_MAX, _retry_delay * 2) if _failed_key == ident else _RETRY_MIN
                _failed_key, _retry_after = ident, monotonic() + _retry_delay
            else:
                _failed_key, _retry_after, _retry_delay = None, 0.0, 0.0
        _worker = None


def _current_snapshot():
    return _snapshot if _request is not None and _request == _snapshot_key else _EMPTY


def get_labels(*, wait=False):
    """Return the usable snapshot immediately, or wait for the current attempt."""
    global _request, _worker
    while True:
        ident, paks = _source(_LANGUAGE)
        with _LOCK:
            _request = ident
            if _labels_ready():
                return _current_snapshot()
            if _worker is None:
                _worker = Thread(target=_load, args=(ident, paks, _LANGUAGE), name='Atelier asset labels', daemon=True)
                _worker.start()
            worker = _worker
            if not wait:
                return _current_snapshot()
        worker.join()


def installed_identities():
    """Get published cooked hero and costume names without touching the filesystem."""
    with _LOCK:
        return _inventory if _request is not None and _request == _snapshot_key else _EMPTY


def _labels_ready():
    return (_request is None or (_request == _snapshot_key and _snapshot_complete)
            or (_request == _failed_key and monotonic() < _retry_after))


def labels_ready():
    """Whether this attempt finished, including a partial result in retry backoff."""
    with _LOCK:
        return _labels_ready()


def labels_building():
    """Whether the latest request still has a label snapshot pending."""
    return not labels_ready()


def labels_pending_for(snapshot):
    """A lookup needs a refresh if a new snapshot appeared while it was in use."""
    with _LOCK:
        return not _labels_ready() or snapshot is not _current_snapshot()


def reset():
    """Clear published in-memory labels so wiped or changed data is not reused."""
    global _request, _snapshot_key, _snapshot, _snapshot_complete, _inventory
    global _failed_key, _retry_after, _retry_delay
    with _LOCK:
        _request = None
        _snapshot_key = None
        _snapshot = _EMPTY
        _snapshot_complete = False
        _inventory = _EMPTY
        _failed_key = None
        _retry_after = 0.0
        _retry_delay = 0.0
