# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""On-demand, immutable evidence from the stock package store.

Direct imports are a limit on ownership claims, not an assertion about what
an actor wears. Only the component reader can supply the latter. No project
document or assertion from a client contributes to a stock record.
"""
from collections import OrderedDict, defaultdict
from dataclasses import asdict, replace
from functools import lru_cache
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import struct
import sys
import tempfile
import threading

from atelier import config, hostos, index, jobs, material_owners, storage
from atelier.asset_records import Asset, Binding, Issue, References, Snapshot
from atelier.inflight import key_lock
from atelier.path_safety import ordinary_location
import io_lib


_SCHEMA = 'atelier-asset-evidence-v1'
_REVISION = 'NoExportInfo-3/components-1/material-imports-1/readers-2'
_TOOLS = ('AtelierNative/AtelierNative.exe', 'AtelierNative/AtelierNative.dll',
          'AtelierNative/CUE4Parse.dll', 'AtelierNative/oo2core_9_win64.dll',
          'libooz.so', 'liboo2corelinux64.so.9', 'liboo2corelinux64.so',
          'UAssetTool.exe', 'UAssetTool.dll',
          'retoc/retoc-rivals-cli.exe', 'shaders/retoc-rivals-cli.exe', 'tools.json')
_JSON = dict(ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(',', ':'))
_MAX_PATHS = 2048
_MAX_RECORD = 8 << 20
_MEMORY_BUDGET = 32 << 20
_READ_ERRORS = (OSError, ValueError, LookupError, RuntimeError, OverflowError, struct.error)
_lock = threading.Lock()
_epoch = 0
_trusted = OrderedDict()
_recent = OrderedDict()


def _digest(data):
    return sha256(json.dumps(data, **_JSON).encode()).hexdigest()


def _file_hash(path):
    digest = sha256()
    with open(path, 'rb') as f:
        while chunk := f.read(1 << 20):
            jobs.checkpoint()
            digest.update(chunk)
    return digest.hexdigest()


@lru_cache(maxsize=32)
def _input_hash(path, stamp):
    return _file_hash(path)


@lru_cache(maxsize=1)
def _reader_hash():
    if getattr(sys, 'frozen', False):
        return _file_hash(sys.executable)
    root = Path(__file__).parent
    sources = ('asset_evidence.py', 'asset_records.py', 'index.py', 'material_owners.py', 'path_safety.py',
               'handlers/costume_components.py', 'handlers/meshstudio.py',
               'handlers/mesh_lods.py', 'handlers/lobby_forms.py', '../io_lib.py')
    return _digest([(name, _file_hash(root/name)) for name in sources])


@lru_cache(maxsize=4)
def _versions(path, digest):
    try:
        with path.open('rb') as f:
            raw = f.read((1 << 20)+1)
        if len(raw) <= 1 << 20 and sha256(raw).hexdigest() == digest:
            tools = json.loads(raw)['tools']
            return {name: version for name in ('AtelierNative', 'UAssetTool', 'retoc', 'retoc-shaders')
                    if isinstance(version := tools.get(name, {}).get('version'), str)
                    and re.fullmatch('[A-Za-z0-9.+_-]{1,100}', version)}
    except (KeyError, ValueError, TypeError, AttributeError, RecursionError):
        pass
    return {}


def _reader_path(name):
    path = Path(config.USMAP or '') if name == 'mapping' else Path(config.TOOLS)/name
    return Path(hostos.installed_tool(path) or path) if name.endswith('.exe') else path


def _reader_stamps():
    """Local only. A reinstalled tool can have identical contents but a new file identity."""
    tools = []
    for name in ('mapping', *_TOOLS):
        path = _reader_path(name)
        tools.append((name, str(path), index.file_stamp(path, path.stat()) if path.is_file() else None))
    return tuple(tools)


def draft_revision() -> tuple[int, str]:
    """Identify the stock that supplied an open colour draft without opening any package."""
    jobs.checkpoint()
    epoch = _epoch
    try:
        signature = index.stock_signature()
    except FileNotFoundError:
        # An offline cached preview has no live package source. Installing or
        # refreshing the game must still retire its draft.
        if os.path.isdir(index.PAKS):
            raise ValueError("The installed packages changed. Reopen the material.") from None
        signature = None
    tools = _reader_stamps()
    if _epoch != epoch:
        raise ValueError("The installed packages changed. Reopen the material.")
    return epoch, _digest((signature, tools))


def _manifest(stamp, readers=None, *, fresh=False):
    # No key fingerprints, user directories or project state in the manifest.
    _, ordered, containers = stamp
    inputs, versions = {}, {}
    if readers is None:
        readers = _reader_stamps()
    for name, filename, signature in readers:
        if signature is None:
            inputs[name] = None
            continue
        path = Path(filename)
        value = _file_hash(path) if fresh or signature[2] is None else _input_hash(path, signature)
        # A fresh extraction changes the modification time of the same signed tool.
        # Preserve the full stamp in local receipts and only the bytes in this digest.
        inputs[name] = (signature[0], value)
        if name == 'tools.json':
            versions = _versions(path, value)
    commit = os.environ.get('ATELIER_SOURCE_SHA', '')
    return dict(schema=_SCHEMA, parser=_REVISION, reader_sha256=_reader_hash(),
                source_sha=commit if re.fullmatch('[a-f0-9]{40}', commit) else _reader_hash(),
                game_build=max(map(config._pak_build, ordered), default=-1),
                mapping_build=config._usmap_build(config.USMAP or ''),
                inputs=inputs, versions=versions, index=index._CACHE_VER, mounts=index._CONTENT_PREFIXES,
                excluded=sorted(config.MODLOADER_STEMS), containers=[row[:3] for row in containers],
                priority=[os.path.basename(p) for p in ordered],
                capture='IoStore directory, package-store imports and winning export bytes')


def generation() -> str:
    """Cheap selection identity. Actual package bytes are checked again on save."""
    jobs.checkpoint()
    try:
        return _digest(_manifest(material_owners.installation()))
    except _READ_ERRORS:
        return _digest((_SCHEMA, _REVISION, 'unavailable'))


def reader_revision() -> tuple[int, str, str]:
    """In-memory cache identity for compact, read-only slot and parameter projections.

    A refresh supersedes the result even when the public generation is unchanged.
    Keep the local file identity digest out of portable records.
    """
    jobs.checkpoint()
    epoch = _epoch
    try:
        stamp = material_owners.installation()
        if not stamp[1] or not stamp[2] or any(row[-1] is None for row in stamp[2]):
            raise ValueError("Missing installed package identities.")
        readers = _reader_stamps()
        identity = (epoch, _digest(_manifest(stamp, readers)), _digest((stamp, readers)))
    except _READ_ERRORS as error:
        raise ValueError("The installed packages could not be checked.") from error
    if epoch != _epoch:
        raise ValueError("The installed packages changed. Refresh this review.")
    return identity


def invalidate() -> None:
    """Invalidate pending builders as well as completed records."""
    global _epoch
    with _lock:
        _epoch += 1
        _trusted.clear()
        _recent.clear()
        _input_hash.cache_clear()
        material_owners.invalidate()


_REASONS = {
    'invalid': 'Choose an exact indexed asset path.',
    'stale': 'The installed assets changed during the check.',
    'missing': 'The package is missing from the installed index.',
    'spelling': 'The path spelling differs from the mounted package.',
    'winner': 'The indexed package does not match the winning container.',
    'collision': 'The package identity is ambiguous.',
    'unresolved': 'A package ID has no exact indexed path.',
    'redirect': 'The package has a redirect or a localised reference.',
    'limit': 'This selection exceeds the size of a single check.',
    'unavailable': 'Some installed package references could not be checked.',
    'components': 'The installed costume components could not be read.',
    'bytes': 'The exact installed package could not be read.',
    'cache': 'The stock check could not be retained for verification on save.',
}


def _issue(code, path):
    recovery = {'limit': 'Check a smaller selection.',
                'cache': 'Check cache access and free space, then refresh this check.'}
    return Issue(code, path, _REASONS[code], recovery.get(code, 'Refresh the game index and check again.'))


def _valid(path):
    try:
        config.validate_game_rel(path)
        return len(path) <= io_lib.MAX_PATH_CHARS and '\\' not in path and '.' not in path.rsplit('/', 1)[-1]
    except ValueError:
        return False


def _unverified(path, gen, code):
    state = {'stale': 'stale', 'unavailable': 'failed'}.get(code, 'unverified')
    return References(path, gen, (), state, (_issue(code, path),))


def _reference(store, path, gen):
    if not _valid(path):
        return _unverified(path, gen, 'invalid')
    try:
        pid, *_ = store.package(path)
        users = store.importers(pid)
    except LookupError as error:
        return _unverified(path, gen, error.args[0])
    reasons = set()
    if store.failed:
        reasons.add('unavailable')
    if store.redirected(pid):
        reasons.add('redirect')
    names = []
    for user in users:
        try:
            names.append(store.name(user)[0])
            if store.redirected(user):
                reasons.add('redirect')
        except LookupError as error:
            reasons.add(error.args[0])
    issues = tuple(_issue(code, path) for code in sorted(reasons))
    return References(path, gen, tuple(sorted(names)), 'partial' if issues else 'complete', issues)


def _current(gen, epoch, stamp=None, readers=None):
    jobs.checkpoint()
    try:
        now = material_owners.installation()
        files = _reader_stamps()
        return ((stamp is None or stamp == now) and (readers is None or readers == files)
                and _digest(_manifest(now, files)) == gen and epoch == _epoch)
    except _READ_ERRORS:
        return stamp is None and epoch == _epoch and gen == _digest((_SCHEMA, _REVISION, 'unavailable'))


def references_many(paths, generation) -> dict[str, References]:
    """Resolve all requested paths against a single, bounded reverse pass."""
    epoch = _epoch
    paths = tuple(dict.fromkeys(paths))
    if not paths:
        return {}

    def failure(code):
        return {p: _unverified(p, generation, code) for p in paths}

    if len(paths) > _MAX_PATHS:
        return failure('limit')
    if not any(map(_valid, paths)):
        return failure('invalid')
    try:
        stamp = material_owners.installation()
        readers = _reader_stamps()
        if _digest(_manifest(stamp, readers)) != generation:
            return failure('stale')
        store = material_owners.stock(stamp)
        result = {r.path: r for r in _batch(store, paths, generation)}
    except _READ_ERRORS:
        return failure('unavailable' if _current(generation, epoch) else 'stale')
    return result if _current(generation, epoch, stamp, readers) else failure('stale')


def references(asset, generation) -> References:
    return references_many((asset,), generation)[asset]


def _batch(store, paths, generation):
    remaining = 250_000
    for path in paths:
        jobs.checkpoint()
        if remaining <= 0:
            yield _unverified(path, generation, 'limit')
            continue
        row = _reference(store, path, generation)
        remaining -= len(row.importers)
        yield row


def _dependencies(store, components):
    """Follow *winning* material imports. Include mesh defaults and overrides.

    This records package identities, not shader roles. Consumers still need
    the exact decoded object and parameter links before offering an action.
    """
    roots = set(components.dependencies)
    materials = set()
    for row in components.bindings:
        roots.update((row.actor, row.mesh))
        materials.update(p for p in (row.material, row.default) if p)
    pending = set(materials)
    # Record all dependency bytes, but enumerate users only for component
    # sources, materials and immediate material inputs. The thousands of users
    # of a transitive shader function are available separately via references().
    requested = roots | materials
    seen = set()
    issues = set()
    while pending:
        jobs.checkpoint()
        path = pending.pop()
        if path in seen:
            continue
        seen.add(path)
        if len(seen) + len(pending) > _MAX_PATHS:
            raise ValueError('limit')
        try:
            pid, _, container, _ = store.package(path)
            imports = store.headers[container].imports(pid)
        except LookupError as error:
            issues.add(_issue(error.args[0], path))
            continue
        if len(imports) > _MAX_PATHS:
            raise ValueError('limit')
        for key in imports:
            try:
                target, _ = store.name(int(key))
                if path in materials:
                    requested.add(target)
                if target not in seen:
                    pending.add(target)
            except LookupError as error:
                issues.add(_issue(error.args[0], path))
    paths = roots | seen
    if len(paths) > _MAX_PATHS:
        raise ValueError('limit')
    return sorted(paths), sorted(requested), sorted(issues, key=lambda i: (i.path, i.code))


def _read_assets(store, paths, *, inspect=None):
    """Hash each exact Zen export once, grouped by winning TOC.

    An optional inspector can read the same immutable bytes before release.
    Only use its observations if all requested assets and digests pass.
    """
    sources = {os.path.basename(p): (p, digest) for p, digest, _, _ in store.sources}
    groups = defaultdict(list)
    issues = []
    for path in paths:
        if not _valid(path):
            issues.append(_issue('invalid', path))
            continue
        try:
            pid, pos, container, mount = store.package(path)
            groups[container].append((path, pid, pos, mount))
        except LookupError as error:
            issues.append(_issue(error.args[0], path))
    assets = []
    total = 0
    for container, items in groups.items():
        jobs.checkpoint()
        source, digest = sources[container]
        toc = io_lib.parse_toc(source)
        if sha256(toc.buf).digest() != digest:
            raise ValueError('stale')
        ucas = str(Path(source).with_suffix('.ucas'))
        for path, pid, pos, mount in items:
            jobs.checkpoint()
            _, size = toc.offlen[pos]
            total += size
            if total > 1 << 30:
                raise ValueError('limit')
            if not 0 < size <= 128 << 20:
                issues.append(_issue('limit', path))
                continue
            try:
                data = io_lib.read_chunk(toc, ucas, pos)
                if len(data) != size:
                    raise ValueError('bytes')
                if inspect is not None:
                    inspect(path, data)
                assets.append(Asset(path, mount, container, f'{pid:016x}', sha256(data).hexdigest()))
                del data
            except _READ_ERRORS:
                issues.append(_issue('bytes', path))
        del toc
    return tuple(sorted(assets, key=lambda a: a.path)), issues


def _collect(skin_id, forms, gen, store):
    from atelier.handlers import costume_components

    jobs.progress('Checking installed costume components…')
    # A fresh empty root keeps the activated project and legacy fallbacks out
    # of this read, even when the caller is already inside project_context.
    with tempfile.TemporaryDirectory(prefix='atelier-stock-') as scratch, config.project_context(scratch):
        components = costume_components.stock_evidence(skin_id, forms)
    jobs.checkpoint()
    paths, requested, issues = _dependencies(store, components)
    assets, unreadable = _read_assets(store, paths)
    issues.extend(unreadable)
    refs = tuple(_batch(store, requested, gen))
    # A local slot limitation cannot hide unrelated observed occurrences.
    # Missing form/actor evidence or a partial package store affects the
    # entire scan. Each path still needs its own checked asset and references.
    local = ('slot_', 'mesh_')
    missing_form = set(forms) != {b.form for b in components.bindings}
    incomplete = (store.failed or missing_form or
                  any(not i.code.startswith(local) for i in components.issues))
    if missing_form:
        issues.append(_issue('components', skin_id))
    if store.failed:
        issues.append(_issue('unavailable', skin_id))
    per_slot = {p for b in components.bindings for p in (b.mesh, b.default, b.material)}
    per_slot.update(i.path for i in components.issues if i.code.startswith(local))
    required = set(components.dependencies) - per_slot
    required.update(b.actor for b in components.bindings)
    available = {a.path for a in assets}
    if required - available:
        incomplete = True
    # A verified occurrence is contradicted if its exact export could not
    # be read. Keep unrelated occurrences, but do not silently lose the last
    # verified binding of a requested form. Ownership is a separate predicate.
    bindings = []
    contradicted = set()
    for row in components.bindings:
        if row.confidence == 'verified' and {row.actor, row.mesh, row.material, row.default} - available:
            contradicted.add(row.form)
            row = replace(row, confidence='unknown')
        bindings.append(row)
    if contradicted - {b.form for b in bindings if b.confidence == 'verified'}:
        incomplete = True
    issues.extend(components.issues)
    return Snapshot(gen, skin_id, forms, tuple(bindings), assets, refs,
                    'partial' if incomplete else 'complete', tuple(dict.fromkeys(issues)))


def _scope(gen, skin_id, forms):
    folder = Path(config._CACHE).absolute()/'asset-evidence'/'v1'/gen
    return folder/(_digest([skin_id, forms])+'.json')


def _contained(path):
    # The only variable filenames are local digests. Also refuse redirection
    # via a pre-existing symlink or junction anywhere below the data root.
    return ordinary_location(path, exact=False, host_root=config._CACHE)


def _valid_manifest(folder, generation=None):
    marker = folder/'manifest.json'
    if not _contained(marker) or not marker.is_file() or marker.stat().st_size > 1 << 20:
        return False
    with marker.open('rb') as stream:
        raw = stream.read((1 << 20)+1)
    if sha256(raw).hexdigest() != (generation or folder.name):
        return False
    try:
        manifest = json.loads(raw)
        return (manifest['schema'] == _SCHEMA and isinstance(manifest['inputs'], dict)
                and isinstance(manifest['priority'], list))
    except (KeyError, TypeError, ValueError, RecursionError):
        return False


def _decode(data):
    def problems(items):
        return tuple(Issue(**item) for item in items)

    def binding(item):
        item['sections'] = tuple(tuple(s) for s in item['sections'])
        item['proof'] = tuple(item['proof'])
        return Binding(**item)

    def references(item):
        item['issues'] = problems(item['issues'])
        item['importers'] = tuple(item['importers'])
        return References(**item)

    return Snapshot(data['generation'], data['skin_id'], tuple(data['forms']),
                    tuple(map(binding, data['bindings'])), tuple(Asset(**a) for a in data['assets']),
                    tuple(map(references, data['references'])), data['outcome'], problems(data['issues']))


def _cache_key(path, stamp, readers, store=None):
    if all(row[3] is not None for row in stamp[2]):
        return path, stamp, readers
    # The fallback owner check may have rebuilt a changed store with the
    # same coarse timestamps. Bind the scope to its actual reverse inputs.
    store = store or material_owners.stock(stamp)
    return path, stamp, readers, tuple((toc, header) for _, toc, _, header in store.sources)


def _cached(path, stamp, readers):
    # Authenticate against the in-process receipt, never a hash supplied by
    # the cache itself. A new process must establish its own stock evidence.
    key = _cache_key(path, stamp, readers)
    with _lock:
        receipt = _trusted.get(key)
        recent = _recent.get(key)
        if recent:
            _recent.move_to_end(key)
    if not receipt and not recent:
        return None
    try:
        if not _contained(path) or not _valid_manifest(path.parent):
            return None
        if not receipt:
            return recent[0]
        if path.stat().st_size > _MAX_RECORD:
            return None
        with path.open('rb') as stream:
            raw = stream.read(_MAX_RECORD+1)
        if sha256(raw).digest() != receipt:
            return None
        if recent:
            return recent[0]
        record = json.loads(raw)
        if record['schema'] == _SCHEMA and record['snapshot']['generation'] == path.parent.name:
            return _decode(record['snapshot'])
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        pass
    return None


def recent_snapshot(skin_id, forms, *, revision=None) -> Snapshot | None:
    """Reuse a live slot table for the same scope. Never build or trust a disk-only record."""
    jobs.checkpoint()
    forms = tuple(forms)
    with _lock:
        epoch = _epoch
        for key, (item, _) in reversed(_recent.items()):
            if item.skin_id == skin_id and item.forms == forms:
                break
        else:
            return None

    path, stamp, readers, *weak_sources = key
    if weak_sources or not stamp[1] or not stamp[2] or item.outcome != 'complete':
        return None
    # Match the preview to this exact private receipt. _current checks the
    # same stamp and readers against live files after verifying the record.
    if revision is not None and revision != (epoch, item.generation, _digest((stamp, readers))):
        return None
    if (_cached(path, stamp, readers) is not item
            or not _current(item.generation, epoch, stamp, readers)):
        return None
    with _lock:
        row = _recent.get(key)
        return item if epoch == _epoch and row and row[0] is item else None


def review_current(snapshot: Snapshot) -> bool:
    """Check a draft against the private source identity, including re-timed writes."""
    jobs.checkpoint()
    if not isinstance(snapshot, Snapshot) or snapshot.outcome != 'complete':
        return False
    try:
        stamp = material_owners.installation()
        if any(row[3] is None for row in stamp[2]):
            return revalidate(snapshot)
        readers = _reader_stamps()
        if _digest(_manifest(stamp, readers)) != snapshot.generation:
            return False
        path = _scope(snapshot.generation, snapshot.skin_id, snapshot.forms)
        key = _cache_key(path, stamp, readers)
        with _lock:
            recent = _recent.get(key)
            if recent and recent[0] is snapshot:
                return True
        return _cached(path, stamp, readers) == snapshot
    except _READ_ERRORS:
        return False


def _owned(path):
    try:
        if not _contained(path) or path.stat().st_size > _MAX_RECORD:
            return False
        with path.open('rb') as f:
            record = json.loads(f.read(_MAX_RECORD+1))
        data = record['snapshot']
        return (record['schema'] == _SCHEMA and data['generation'] == path.parent.name
                and _scope(data['generation'], data['skin_id'], data['forms']) == path)
    except (KeyError, ValueError, TypeError, OSError, RecursionError):
        return False


def _drop_empty(folder):
    """Never remove a sibling, a foreign marker or a recently cached scope."""
    marker = folder/'manifest.json'
    if any(key[0].parent == folder for key in _recent):
        return
    if list(folder.iterdir()) == [marker] and _valid_manifest(folder):
        marker.unlink()
        folder.rmdir()


def _expire(root):
    """Bound owned records, including markers for evicted memory-only scopes."""
    files = []
    active = {key[0] for key in _recent}
    for folder in root.iterdir():
        if not re.fullmatch('[0-9a-f]{64}', folder.name) or not _contained(folder):
            continue
        if not _valid_manifest(folder):
            continue
        entries = list(folder.iterdir())
        if len(entries) == 1:
            _drop_empty(folder)
            continue
        for f in entries:
            if re.fullmatch(r'[0-9a-f]{64}\.json', f.name) and _contained(f) and f.is_file():
                st = f.stat()
                files.append((f in active, st.st_mtime_ns, f, st.st_size))
    total = 0
    for i, (_, _, path, size) in enumerate(sorted(files, reverse=True)):
        total += size
        if (i >= 64 or total > 32 << 20) and _owned(path):
            path.unlink(missing_ok=True)
            _drop_empty(path.parent)


def _publish(path, stamp, readers, manifest, result, epoch, store):
    """Return a reason if the result cannot receive a verifiable receipt."""
    record = dict(schema=_SCHEMA, snapshot=asdict(result))
    raw = json.dumps(record, **_JSON).encode()
    if len(raw) > _MEMORY_BUDGET:
        return 'limit'
    marker = path.parent/'manifest.json'
    root = path.parent.parent
    on_disk = len(raw) <= _MAX_RECORD
    try:
        if not _contained(path) or not _contained(marker):
            return 'cache'
        root.mkdir(parents=True, exist_ok=True)
        # Builders stage outside all generation folders. An interrupted build
        # never strands a marker and expiry cannot remove a pending writer.
        with tempfile.TemporaryDirectory(prefix='.stock-', dir=root) as temporary:
            stage = Path(temporary)
            storage.atomic_json(stage/marker.name, manifest, **_JSON)
            jobs.checkpoint()
            if not _valid_manifest(stage, result.generation):
                return 'cache'
            if on_disk:
                storage.atomic_json(stage/path.name, record, **_JSON)
                jobs.checkpoint()
                digest = sha256(raw).digest()
                if _file_hash(stage/path.name) != digest.hex():
                    return 'cache'
            with _lock:
                if not _current(result.generation, epoch, stamp, readers):
                    return 'stale'
                if not _contained(path) or not _contained(marker):
                    return 'cache'
                jobs.checkpoint()
                key = _cache_key(path, stamp, readers, store)
                created = not path.parent.exists()
                path.parent.mkdir(exist_ok=True)
                try:
                    if not _valid_manifest(path.parent):
                        os.replace(stage/marker.name, marker)
                        if not _current(result.generation, epoch, stamp, readers):
                            _drop_empty(path.parent)
                            return 'stale'
                    jobs.checkpoint()
                    if on_disk:
                        written = (stage/path.name).stat()
                        os.replace(stage/path.name, path)
                        # The rename can wait for the filesystem. Neither a
                        # cancellation nor a patch during it earns a receipt.
                        accepted = False
                        try:
                            accepted = _current(result.generation, epoch, stamp, readers)
                        finally:
                            if not accepted:
                                _trusted.pop(key, None)
                                _recent.pop(key, None)
                                if (_contained(path) and path.is_file()
                                        and os.path.samestat(written, path.stat())):
                                    path.unlink()
                        if not accepted:
                            _drop_empty(path.parent)
                            return 'stale'
                        _trusted[key] = digest
                        while len(_trusted) > 64:
                            _trusted.popitem(last=False)
                    else:
                        _trusted.pop(key, None)
                except (OSError, jobs.Cancelled, jobs.ModSkipped):
                    if created and not any(path.parent.iterdir()):
                        path.parent.rmdir()
                    else:
                        _drop_empty(path.parent)
                    raise
                _recent[key] = result, len(raw)
                _recent.move_to_end(key)
                while len(_recent) > 4 or sum(size for _, size in _recent.values()) > _MEMORY_BUDGET:
                    _recent.popitem(last=False)
                _expire(root)
    except (OSError, RuntimeError):
        return 'cache'
    return None


def snapshot(skin_id, forms, *, generation) -> Snapshot:
    """Read the requested stock forms together. Cancellation propagates to jobs."""
    epoch = _epoch
    forms = tuple(forms)

    def failure(code):
        return Snapshot(generation, skin_id, forms, (), (), (),
                        'stale' if code == 'stale' else 'failed', (_issue(code, skin_id),))

    if (not isinstance(skin_id, str) or not re.fullmatch('[0-9]{7}', skin_id)
            or not forms or any(f not in ('gameplay', 'lobby') for f in forms)
            or len(set(forms)) != len(forms)):
        return failure('invalid')
    if not isinstance(generation, str) or not re.fullmatch('[0-9a-f]{64}', generation):
        return failure('stale')
    path = _scope(generation, skin_id, forms)
    with key_lock('stock-costume-evidence', path):
        try:
            stamp = material_owners.installation()
            readers = _reader_stamps()
            manifest = _manifest(stamp, readers)
            if epoch != _epoch or generation != _digest(manifest):
                return failure('stale')
            hit = _cached(path, stamp, readers)
            weak = any(row[3] is None for row in stamp[2])
            if hit is not None:
                if weak and not revalidate(hit):
                    return failure('stale')
                return hit if _current(generation, epoch, stamp, readers) else failure('stale')
            store = material_owners.stock(stamp)
            result = _collect(skin_id, forms, generation, store)
            jobs.checkpoint()
            if not _current(generation, epoch, stamp, readers):
                return failure('stale')
            if result.outcome == 'complete':
                if any(i.code == 'bytes' for i in result.issues):
                    return replace(result, outcome='partial')
                if weak:
                    # A file without a change counter can change after its
                    # component decode but before we hash it. Confirm the
                    # same immutable facts and consumed bytes on both sides.
                    if (not store.unchanged() or _collect(skin_id, forms, generation, store) != result
                            or not store.unchanged() or not _current(generation, epoch, stamp, readers)):
                        return failure('stale')
                error = _publish(path, stamp, readers, manifest, result, epoch, store)
                if error == 'stale':
                    return failure('stale')
                if error:
                    result = replace(result, outcome='partial', issues=(*result.issues, _issue(error, skin_id)))
            return result if _current(generation, epoch, stamp, readers) else failure('stale')
        except _READ_ERRORS as error:
            if not _current(generation, epoch) or str(error) == 'stale':
                return failure('stale')
            return failure('limit' if str(error) == 'limit' else 'unavailable')


def revalidate(snapshot: Snapshot) -> bool:
    """At publication verify the stock receipt, reverse inputs and all consumed bytes."""
    if not isinstance(snapshot, Snapshot) or snapshot.outcome != 'complete':
        return False
    epoch = _epoch
    gen = snapshot.generation
    try:
        stamp = material_owners.installation()
        # Never rebuild and silently bless an old review on a new private
        # identity, even when all portable size and mtime stamps match.
        readers = _reader_stamps()
        if _digest(_manifest(stamp, readers)) != gen:
            return False
        path = _scope(gen, snapshot.skin_id, snapshot.forms)
        if _cached(path, stamp, readers) != snapshot:
            return False
        store = material_owners.stock(stamp)
        if store.unchanged() and _digest(_manifest(stamp, fresh=True)) == gen:
            assets, errors = _read_assets(store, [a.path for a in snapshot.assets])
            if not errors and assets == snapshot.assets:
                return _current(gen, epoch, stamp, readers)
    except _READ_ERRORS:
        pass
    invalidate()
    return False
