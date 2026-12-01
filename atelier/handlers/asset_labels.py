"""Label exact installed asset packages using cooked tables and localisation.

Table fields and localisation keys are cross-checked against RivalsPorting's
AssetLoaderService. Atelier reads the local installation with its own tools.
"""
import hashlib
import json
import logging
from pathlib import Path
import re
import struct
from threading import Lock, Thread
from time import monotonic

from atelier import config, index
from atelier.handlers.gallery_scene import _installed_documents, _properties, _soft_package
from atelier.storage import atomic_json


_TABLES = {
    'emote': 'Data/DataTable/UI/HeroSkin/UIHeroEmoteTable.uasset',
    'mvp': 'Data/DataTable/UI/HeroSkin/UIHeroMVPTable.uasset',
    'spray': 'Data/DataTable/UI/HeroSkin/UIHeroSprayTable.uasset',
    'nameplate': 'Data/DataTable/UI/HeroSkin/UIHeroNameplateTable.uasset',
    'hero': 'Data/DataTable/HeroGallery/UIHeroTable.uasset',
}
_CACHE_VERSION = 3
_LANGUAGE = 'en'
_KINDS = frozenset(('emote', 'mvp', 'spray', 'nameplate'))
_EMPTY = {}
_LOCK = Lock()
_request = None
_snapshot_key = None
_snapshot = _EMPTY
_worker = None
_failed_key = None
_retry_after = 0.0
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
    return hero + skin if len(hero) == 4 and len(skin) == 3 else skin if len(skin) == 7 else ''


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
        if isinstance(value, str) and table:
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


def _animation_refs(fields):
    for field, asset_type in (('Anim', 'AnimSequence'), ('AnimMT', 'AnimMontage')):
        package = _soft_package(fields.get(field))
        if package:
            yield package, asset_type


def _emote_variants(fields, identity):
    hero = _identifier(identity.get('HeroID'))
    shape = _identifier(identity.get('ShapeID')) or '0'
    yield fields, hero, shape
    for entry in fields.get('HeroUniversalAnims') or ():
        universal = _properties(entry.get('Value'))
        hero = _identifier(universal.get('HeroID'))
        for entry in universal.get('ShapeUniversalAnims') or ():
            variant = _properties(entry.get('Value'))
            yield variant, hero, _identifier(variant.get('ShapeID')) or '0'


def _record(label, kind, asset_id, **details):
    return {'label': label, 'kind': kind, 'asset_id': asset_id,
            **{key: value for key, value in details.items() if value}}


def _collect_labels(documents, localisation):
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
        for variant, hero, shape in _emote_variants(row, identity):
            display = label
            if emote_id == '201':
                hero_name = heroes.get((hero, shape)) or heroes.get((hero, '0'))
                display = f'{hero_name} · Lobby' if hero_name else label
            props = [str(item.get('WeaponName')) for entry in (variant.get('WeaponAnim') or ())
                     if (item := _properties(entry.get('Value'))).get('WeaponName')]
            for package, asset_type in _animation_refs(variant):
                add(package, _record(display, 'emote', asset_id, hero_id=hero, shape_id=shape,
                                     skin_id=_skin_id(hero, _identifier(identity.get('SkinID'))),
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
                skin_id=_skin_id(hero, _identifier(binding.get('SkinItemID') or identity.get('SkinID'))),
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
                add(_soft_package(row.get(field)), record)
    return labels


def _read_localisation(paks, language):
    from atelier.handlers import audio_subtitles, wwise_pak
    from atelier.legacy_pak import PakError

    locales = dict.fromkeys(('en', language.split('-', 1)[0], language))
    by_language = {code: {} for code in locales}
    for path in paks:
        try:
            reader = wwise_pak.PakReader(path)
            for name in reader.names:
                mounted = (reader.mount.rstrip('/') + '/' + name.lstrip('/')).replace('\\', '/').casefold()
                mounted = mounted.removeprefix('../../../').lstrip('/')
                for code in locales:
                    if mounted == f'marvel/content/localization/game/{code}/game.locres':
                        for namespace, values in audio_subtitles.parse_locres(reader.read_file(name)).items():
                            by_language[code].setdefault(namespace, {}).update(values)
        except (OSError, PakError, ValueError, struct.error):
            continue
    tables = {}
    for resource in by_language.values():
        for namespace, values in resource.items():
            tables.setdefault(namespace, {}).update(values)
    return tables


def _source(language):
    try:
        if not config.PAKS or not config.USMAP:
            return None, []
        root, mapping = Path(config.PAKS), Path(config.USMAP)
        stamp = mapping.stat()
        if not root.is_dir() or not config.has_pak_files(root):
            return None, []
        paks = sorted(root.glob('*.pak'), key=lambda path: (path.stem.lower().endswith('_p'), path.name.casefold()))
        archive_stamps = [(pak.name, (stat := pak.stat()).st_mtime_ns, stat.st_size) for pak in paks]
        source = (str(root.resolve()), index._utoc_key(), str(mapping.resolve()), stamp.st_mtime_ns,
                  stamp.st_size, archive_stamps, language)
        return hashlib.sha256(repr(source).encode()).hexdigest()[:32], paks
    except OSError:
        return None, []


def _build(ident, paks, language):
    cache = Path(config._CACHE) / 'asset-labels' / f'v{_CACHE_VERSION}-{ident}.json'
    try:
        cached = json.loads(cache.read_text(encoding='utf-8'))
        if isinstance(cached, dict) and all(isinstance(row, dict) and row.get('kind') in _KINDS
                                            and isinstance(row.get('label'), str) for row in cached.values()):
            return cached
    except (OSError, ValueError):
        pass
    installed = _installed_documents((), tuple(_TABLES.values()))
    if not any(_TABLES[kind] in installed for kind in _KINDS):
        raise RuntimeError('Installed asset labelling tables could not be read.')
    labels = _collect_labels({kind: installed.get(path, {}) for kind, path in _TABLES.items()},
                             _read_localisation(paks, language))
    if ident == _source(language)[0]:
        try:
            atomic_json(cache, labels, ensure_ascii=False)
        except OSError:
            pass
    return labels


def _load(ident, paks, language):
    global _snapshot_key, _snapshot, _worker, _failed_key, _retry_after
    try:
        labels = _build(ident, paks, language)
    except Exception:
        # Asset names are optional. Keep the browser usable and allow a retry.
        _LOG.debug('Could not build installed asset labels', exc_info=True)
        labels = None
    with _LOCK:
        if labels is None:
            _failed_key, _retry_after = ident, monotonic() + 30
        elif ident == _request:
            _snapshot_key, _snapshot = ident, labels or _EMPTY
        _worker = None


def get_labels(*, wait=False):
    """Return a stable read-only-by-convention snapshot, building it in the background."""
    global _request, _worker
    while True:
        ident, paks = _source(_LANGUAGE)
        with _LOCK:
            _request = ident
            if ident is None:
                return _EMPTY
            if ident == _snapshot_key:
                return _snapshot
            if ident == _failed_key and monotonic() < _retry_after:
                return _EMPTY
            if _worker is None:
                _worker = Thread(target=_load, args=(ident, paks, _LANGUAGE), name='Atelier asset labels', daemon=True)
                _worker.start()
            worker = _worker
        if not wait:
            return _EMPTY
        worker.join()


def _labels_ready():
    return (_request is None or _request == _snapshot_key
            or (_request == _failed_key and monotonic() < _retry_after))


def labels_ready():
    """Whether the last lookup's label snapshot has settled."""
    with _LOCK:
        return _labels_ready()


def labels_building():
    """Whether the latest request still has a label snapshot pending."""
    return not labels_ready()


def labels_pending_for(snapshot):
    """A lookup needs a refresh if a new snapshot appeared while it was in use."""
    with _LOCK:
        return (not _labels_ready()
                or (_request is not None and _request == _snapshot_key and snapshot is not _snapshot))
