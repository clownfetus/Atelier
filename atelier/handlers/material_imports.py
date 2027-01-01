# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Resolve object identities lost in isolated stock material conversions.

A converter can use Object/Export_N for an object outside its container.
The packer treats that temporary label as a real object name. Before compiling
a reviewed stock material, match each such slot to its original public export.
"""
from collections import Counter
import re
import struct

from atelier import asset_evidence, config, index, jobs, material_owners
from atelier.handlers import costume_components, repair_import_scan
from atelier.unreal_names import add_names
from atelier.unreal_refs import imported_package


_GAME = '/Game/Marvel/'
_ENGINE = '/Script/Engine'
_TYPES = {'Material', 'MaterialInstanceConstant', 'Texture2D', 'TextureCube'}
_MISSING = 'Could not confirm the original material references. Refresh the game index and review the mod again.'


def _require(condition):
    if not condition:
        raise ValueError(_MISSING)


def _public_hash(data):
    """One top-level export in the same 72-byte Zen layout as the import scan."""
    _require(len(data) >= 52)
    version, header = struct.unpack_from('<II', data)
    start, end = struct.unpack_from('<II', data, 32)
    _require(version in (0, 1) and 52 <= start < end <= header <= len(data) and end-start == 72)
    outer, public = struct.unpack_from('<Q24xQ', data, start+24)
    _require(outer == 0xffffffffffffffff and public not in (0, 0xffffffffffffffff))
    return public


def _decode(path, doc, _base):
    """Read the object's real name and Engine class from the winning package."""
    def entry(row, field):
        pos = row.get(field)
        _require(type(pos) is int and -len(doc['Imports']) <= pos < 0)
        return doc['Imports'][-pos-1]

    _require(doc.get('FolderName') == _GAME + path and len(doc['Exports']) == 1)
    obj = doc['Exports'][0]
    cls = entry(obj, 'ClassIndex')
    outer = entry(cls, 'OuterIndex')
    _require(obj.get('OuterIndex') == 0 and obj.get('ObjectName') == path.rsplit('/', 1)[-1]
             and cls.get('ClassName') == 'Class' and cls.get('ObjectName') in _TYPES
             and outer.get('ClassName') == 'Package' and outer.get('OuterIndex') == 0
             and outer.get('ObjectName') == _ENGINE)
    return cls['ObjectName'], obj['ObjectName']


def _decode_group(packages, root):
    """Share mapping reads within one container. Retry incomplete groups individually."""
    from atelier.handlers.material_rebuild import _batch
    decoded = {}
    # Texture packages can be much larger than material instances. Limit the
    # number in the parallel converter, then read only one document at a time.
    paths = list(packages)
    for start in range(0, len(paths), 4):
        chunk = {path: packages[path] for path in paths[start:start+4]}
        if len(chunk) > 1:
            decoded.update(_batch('batch_to_json', chunk, config.USMAP, root / f'batch-{start}'))
    return decoded


def _verify(source, origin, targets, *, verified=None):
    stamp = material_owners.installation()
    store = material_owners.stock(stamp)
    _require(store.directory_complete and not index.index_warnings() and store.lookup is index.index_lookup())
    paths = set(targets) | {source}
    owner, _, container, _ = store.package(source)
    imported = set(store.headers[container].imports(owner))
    for path in paths:
        pid, _, _, mount = store.package(path)
        _require(mount == 'Marvel/Content/Marvel/' and (path == source or pid in imported)
                 and not store.redirected(pid) and not store.map_conflict(path))

    # The suffix is the index into the owner's imported public export hash
    # table. The referenced package must itself export that exact object.
    links, public = {}, {}

    def inspect(path, data):
        if path == source:
            for package, ordinal, key in repair_import_scan.import_objects(data):
                if package.startswith(_GAME) and (target := package[len(_GAME):]) in targets:
                    _require(target not in links and targets[target] == ordinal)
                    links[target] = key
        else:
            public[path] = _public_hash(data)

    assets, errors = asset_evidence._read_assets(store, paths, inspect=inspect)
    _require(not errors and {a.path for a in assets} == paths and links == public and links.keys() == targets.keys())
    original = next(a for a in assets if a.path == source)
    _require((original.container, original.mount, original.package_id, original.digest) == origin)
    jobs.checkpoint()
    reader = costume_components._Stock()
    # Many materials share the same parent and textures. Reuse only the class
    # and name for identical bytes, package ID, mount, path and container.
    # Each owner still needs its own import proof and both reads of the assets.
    names = {}
    if verified is not None:
        for asset in assets:
            if asset.path != source and (stamp, asset) in verified:
                _require(reader.indexed(asset.path) == asset.container)
                names[asset.path] = verified[stamp, asset]
    missing = targets.keys() - names.keys()
    if missing:
        names.update(reader.batch(missing, 'material_import', _decode, decode_group=_decode_group))
    _require(not reader.issues and names.keys() == targets.keys())
    _require(asset_evidence._read_assets(store, paths) == (assets, []) and stamp == material_owners.installation()
             and store.lookup is index.index_lookup())
    if verified is not None:
        for asset in assets:
            if asset.path in missing:
                verified[stamp, asset] = names[asset.path]
    return names


def restore(document, source, origin, *, verified=None):
    """Correct only the temporary compile document. Preserve every index and outer."""
    imports = document.get('Imports', [])
    candidates = [row for row in imports if row.get('ClassName') == 'Object']
    if not candidates:
        return
    # Only a directly referenced, single-export package under the game
    # mount is supported. An ambiguous object must never become a name guess.
    _require(len(candidates) <= 64 and document.get('FolderName') == _GAME + source)
    uses = Counter(row.get('OuterIndex') for row in imports)
    packages = Counter(row.get('ObjectName') for row in imports if row.get('ClassName') == 'Package')
    targets, rows = {}, {}
    for row in candidates:
        number = re.fullmatch(r'Export_(0|[1-9][0-9]{0,8})', row.get('ObjectName') or '')
        outer = row.get('OuterIndex')
        link = imported_package(document, outer)
        _require(row.get('ClassPackage') == '/Script/CoreUObject' and number and link and uses[outer] == 1)
        package, path = link
        _require(imports[-outer-1] is package and package.get('ClassName') == 'Package'
                 and package.get('OuterIndex') == 0 and packages[package['ObjectName']] == 1
                 and path != source and path not in targets)
        targets[path] = int(number[1])
        rows[path] = row

    names = _verify(source, origin, targets, verified=verified)
    for path, row in rows.items():
        kind, name = names[path]
        add_names(document, _ENGINE, kind, name)
        row.update(ClassPackage=_ENGINE, ClassName=kind, ObjectName=name)
