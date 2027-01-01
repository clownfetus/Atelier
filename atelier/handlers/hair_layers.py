# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Confirm two independently drawn hair layers when their slot numbers disagree.

Used for exceptional fits and donor advisories. Authored links come from indexed
packages. The mounted reader must independently resolve their classes, masks
and parent paths. No project edit can supply a missing stock relationship.
"""
from collections import OrderedDict
from dataclasses import dataclass
from hashlib import sha256
import json
import re
import struct
import threading

from atelier import asset_evidence, config, index, jobs, material_owners
from atelier.handlers import costume_components, material, material_rebuild as fields
from atelier.handlers.meshmat import texture_role
from atelier.inflight import key_lock

_MOUNT = 'Marvel/Content/Marvel/'
_INSTANCE = 'MaterialInstanceConstant'
_REVIEW = 'Cannot verify the original cut and strand materials. Refresh the game index or choose another hairstyle.'
_STALE = 'The original hair materials changed. Preview the hairstyle again.'
_READ_ERRORS = (AttributeError, LookupError, OSError, RuntimeError, TypeError, OverflowError, struct.error)
_lock = threading.Lock()
_recent = OrderedDict()
_notices = OrderedDict()
_epoch = 0


def invalidate():
    global _epoch
    with _lock:
        _epoch += 1
        _recent.clear()
        _notices.clear()


def _require(valid):
    if not valid:
        raise ValueError(_REVIEW)


@dataclass(frozen=True, slots=True)
class _Package:
    kind: str
    parent: str = ''
    parent_class: str = ''
    blend: str = ''
    textures: tuple = ()


def _entry(imports, index):
    _require(type(index) is int and -len(imports) <= index < 0)
    return imports[-index-1]


def _link(imports, index, path, parent=False):
    """A single-container conversion can leave a numbered object placeholder."""
    config.validate_game_rel(path)
    item = _entry(imports, index)
    outer = _entry(imports, item.get('OuterIndex'))
    _require(outer.get('ObjectName') == '/Game/Marvel/' + path
             and outer.get('ClassName') == 'Package' and outer.get('OuterIndex') == 0)
    name, kind = item.get('ObjectName'), item.get('ClassName')
    if kind == 'Object':
        _require(item.get('ClassPackage') == '/Script/CoreUObject' and
                 (name == 'Export_0' if parent else re.fullmatch(r'Export_(?:0|[1-9]\d{0,3})', name)))
    else:
        _require(name == path.rsplit('/', 1)[-1] and
                 (kind in (_INSTANCE, 'Material') if parent else kind == 'Texture2D'))
    return kind


def _value(props, key):
    item = fields._field(props, key)
    _require(item and not item.get('IsZero'))
    return item['Value']


def _decode(path, doc, _base):
    """Check the actual exported class, including the target of each placeholder."""
    _require(doc.get('FolderName') == '/Game/Marvel/' + path and len(doc['Exports']) == 1)
    main = doc['Exports'][0]
    _require(main['ObjectName'] == path.rsplit('/', 1)[-1] and main['OuterIndex'] == 0)
    imports = doc['Imports']
    cls = _entry(imports, main['ClassIndex'])
    script = _entry(imports, cls['OuterIndex'])
    _require(cls['ClassName'] == 'Class' and script['ClassName'] == 'Package'
             and script['ObjectName'] == '/Script/Engine' and script['OuterIndex'] == 0)
    if cls['ObjectName'] != _INSTANCE:
        _require(cls['ObjectName'] in ('Texture2D', 'Material'))
        return _Package(cls['ObjectName'])

    material._require_decoded(doc, path)
    props = material._ex_props(main)
    parent = material._instance_parent(doc)
    _require(parent)
    kind = _link(imports, _value(props, 'Parent'), parent, True)
    blend = _value(_value(props, 'BasePropertyOverrides'), 'BlendMode')
    _require(isinstance(blend, str) and re.fullmatch(r'(?:EBlendMode::)?BLEND_\w+', blend))
    slots = material.unique_texture_slots(doc, path)
    _require(len(slots) == len(_value(props, 'TextureParameterValues')) <= 64)
    textures = []
    for name, slot in slots.items():
        row = slot['entry']
        target = slot['game_rel']
        params = row['Value']
        _require(not row.get('IsZero') and _value(params, 'ParameterInfo') and
                 fields._parameter_key('texture', params) == ('texture', name, 'GlobalParameter', -1))
        link = _link(imports, _value(params, 'ParameterValue'), target)
        if texture_role(name) in ('basecolor', 'opacity'):
            # The two primary maps need explicit classes in both decoders.
            # No additional diffuse or opacity alias may compete with them.
            _require(name in ('BaseColor', 'OpacityMask') and link == 'Texture2D')
        textures.append((name, target, link))
    return _Package(_INSTANCE, parent, kind, blend.split('::')[-1], tuple(sorted(textures)))


def _mounted(path, package):
    native = material._import_parameters(path, original=True) or {}
    surface = native.get('surface') or {}
    _require(surface.get('parent_path') == package.parent
             and surface.get('parent') == package.parent.rsplit('/', 1)[-1]
             and surface.get('blend_mode') == package.blend
             and native.get('textures') == {name:target for name,target,_ in package.textures}
             and native.get('texture_classes') == {name:'Texture2D' for name,_,_ in package.textures})


def _assets(store, paths):
    assets, issues = asset_evidence._read_assets(store, paths)
    _require(not issues and len(assets) == len(paths) and {a.path for a in assets} == set(paths))
    for asset in assets:
        pid, _, container, mount = store.package(asset.path)
        _require(mount == asset.mount == _MOUNT and asset.package_id == f'{pid:016x}'
                 and asset.container == container and not store.redirected(pid) and not store.map_conflict(asset.path))
    return {a.path:a for a in assets}


def _validate_links(store, records, path):
    row = records[path]
    if row.kind != _INSTANCE:
        return
    owner, _, container, _ = store.package(path)
    imported = set(map(int, store.headers[container].imports(owner)))
    parent = records[row.parent].kind
    _require(parent in ('Material', _INSTANCE) and row.parent_class in (parent, 'Object')
             and store.package(row.parent)[0] in imported)
    for _, target, kind in row.textures:
        _require(store.package(target)[0] in imported)
        if kind == 'Object':
            _require(records[target].kind == 'Texture2D')


def fitted_inputs(store, path, origin):
    """Recheck the stock links observed during a fit or an earlier donor review."""
    with _lock:
        if not _recent and not _notices:
            return None
        epoch = _epoch
    revision = asset_evidence.reader_revision()
    with _lock:
        hit = _recent.get((revision, path))
        if hit and hit[0].kind == _INSTANCE:
            row, source = hit
            records, expected = {path: row}, {path: source}
            for key in {row.parent} | {target for _, target, kind in row.textures if kind == 'Object'}:
                link = _recent.get((revision, key))
                if not link:
                    return None
                records[key], expected[key] = link
        else:
            notice = _notices.get((revision, path))
            if not notice:
                return None
            records, expected = notice
            row, source = records[path], expected[path]
    _require(store.directory_complete and store.lookup is index.index_lookup() and not index.index_warnings()
             and (source.container, source.mount, source.package_id, source.digest) == origin)
    _mounted(path, row)
    _validate_links(store, records, path)
    _require(_assets(store, expected.keys()) == expected and store.lookup is index.index_lookup()
             and asset_evidence.reader_revision() == revision)
    jobs.checkpoint()
    with _lock:
        _require(epoch == _epoch)
    # _decode requires unique global parameters, with no zero or missing entries.
    return row.textures, row.parent if records[row.parent].kind == _INSTANCE else None


def advisory_links(store, path, document, origin):
    """Resolve a numbered object for donor notices only. Never make a slot writable."""
    jobs.checkpoint()
    with _lock:
        epoch = _epoch
    revision = asset_evidence.reader_revision()
    row = _decode(path, document, None)
    _require(row.kind == _INSTANCE and store.directory_complete and not index.index_warnings()
             and store.lookup is index.index_lookup())
    placeholders = {name: target for name, target, kind in row.textures if kind == 'Object'}
    _require(placeholders or row.parent_class == 'Object')
    needed = set(placeholders.values()) | {row.parent}
    _require(path not in needed and len(needed) <= 32)
    stamp = material_owners.installation()
    before = _assets(store, needed | {path})
    source = before[path]
    _require((source.container, source.mount, source.package_id, source.digest) == origin)
    _mounted(path, row)
    records = costume_components._Stock().batch(needed, 'hair_notice', _decode)
    _require(records.keys() == needed)
    records = {path: row, **records}
    _validate_links(store, records, path)
    jobs.checkpoint()
    _require(before == _assets(store, before.keys()) and stamp == material_owners.installation()
             and store.lookup is index.index_lookup() and asset_evidence.reader_revision() == revision)
    # Reviews can run without a prior fit after reopening a project. Keep these
    # direct links separate so they can never supply evidence for a new fit.
    jobs.checkpoint()
    with _lock:
        _require(epoch == _epoch)
        _notices[revision, path] = records, before
        _notices.move_to_end((revision, path))
        while len(_notices) > 32:
            _notices.popitem(last=False)
    return placeholders, row.parent if records[row.parent].kind == _INSTANCE else None


def _surface(records, path):
    row = records[path]
    _require(row.kind == _INSTANCE)
    textures = {name:target for name,target,_ in row.textures}
    image = (textures['BaseColor'], textures['OpacityMask'])
    _require(image[0] != image[1])
    seen = set()
    master = path
    while records[master].kind == _INSTANCE:
        _require(master not in seen and len(seen) < 8)
        seen.add(master)
        master = records[master].parent
    return row.blend, master, image


def _read(paths, revision, epoch):
    lookup = index.index_lookup()
    stamp = material_owners.installation()
    store = material_owners.stock(stamp)
    _require(store.lookup is lookup and store.directory_complete and not index.index_warnings())
    reader = costume_components._Stock()
    records, assets = {}, {}
    wanted = set(paths)
    while wanted:
        jobs.checkpoint()
        _require(len(wanted) + len(records) <= 96)
        missing = set()
        with _lock:
            for path in wanted:
                hit = _recent.get((revision, path))
                if hit:
                    records[path], assets[path] = hit
                else:
                    missing.add(path)
        if missing:
            assets.update(_assets(store, missing))
            values = reader.batch(missing, 'hair_layer', _decode)
            _require(values.keys() == missing)
            for path, package in values.items():
                if package.kind == _INSTANCE:
                    _mounted(path, package)
            records.update(values)
        more = set()
        for path in wanted:
            row = records[path]
            if row.kind == _INSTANCE:
                more.add(row.parent)
                more.update(target for _,target,kind in row.textures if kind == 'Object')
        wanted = more - records.keys()

    for path in records:
        _validate_links(store, records, path)
    main, detail = (_surface(records, p) for p in paths)
    _require(main[0] == 'BLEND_Masked' and detail[0] in ('BLEND_TranslucentGreyTransmittance','BLEND_Translucent')
             and main[1] != detail[1] and main[2] == detail[2])
    # Re-read the complete winning packages at the point of use. Hold back
    # partially resolved graphs and any mixed or cancelled generation.
    all_paths = records.keys() | {t for row in records.values() for _,t,_ in row.textures}
    _require(len(all_paths) <= 192)
    checked = _assets(store, all_paths)
    if (any(checked[p] != asset for p,asset in assets.items()) or material_owners.installation() != stamp
            or index.index_lookup() is not lookup or asset_evidence.reader_revision() != revision):
        raise ValueError(_STALE)
    facts = [(p, a.mount, a.container, a.package_id, a.digest) for p,a in sorted(checked.items())]
    digest = sha256(json.dumps(['hair-layers-1', paths, main, detail, facts],
                               separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()
    jobs.checkpoint()
    with _lock:
        if epoch != _epoch:
            raise ValueError(_STALE)
        for path, record in records.items():
            _recent[revision, path] = record, assets[path]
            _recent.move_to_end((revision, path))
        while len(_recent) > 128:
            _recent.popitem(last=False)
    return digest


def verify(main, detail):
    """Bind the semantic roles and source hashes, without assigning a slot by name."""
    try:
        for path in (main, detail):
            _require(isinstance(path, str) and path.startswith('Characters/') and
                     path.rsplit('/',1)[-1].startswith('MI_') and '\\' not in path)
            config.validate_game_rel(path)
        _require(main != detail and main.rsplit('/',1)[0] == detail.rsplit('/',1)[0])
        with key_lock('hair-layer-inputs'):
            epoch = _epoch
            return _read((main, detail), asset_evidence.reader_revision(), epoch)
    except (_READ_ERRORS + (ValueError,)) as error:
        if isinstance(error, ValueError) and str(error) == _STALE:
            raise
        raise ValueError(_REVIEW) from error


def check(record):
    """Recheck the two sides of a reviewed fit before accepting it."""
    _require(isinstance(record, list) and len(record) == 2)
    for entry in record:
        _require(isinstance(entry, list) and len(entry) == 3 and all(isinstance(p,str) for p in entry)
                 and re.fullmatch('[0-9a-f]{64}',entry[2]))
    _require(set(record[0][:2]).isdisjoint(record[1][:2]))
    revision = asset_evidence.reader_revision()
    for main, detail, proof in record:
        if verify(main, detail) != proof:
            raise ValueError(_STALE)
    if revision != asset_evidence.reader_revision():
        raise ValueError(_STALE)
