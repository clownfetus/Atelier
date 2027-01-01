# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Separate opt-in checks for a selected surface and the installed costume's effects."""
from collections import Counter, OrderedDict, defaultdict
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re
import threading

from atelier import config, jobs
from atelier.unreal_refs import imported_package

EFFECT_CLASSES = frozenset(('NiagaraSystem', 'NiagaraEmitter', 'ParticleSystem'))


def effect_references(document, source):
    """Retain class and exact package provenance from a cooked import table."""
    result = {}
    for index, record in enumerate((document or {}).get('Imports', [])):
        if not isinstance(record, dict) or record.get('ClassName') not in EFFECT_CLASSES:
            continue
        package = imported_package(document, -index-1)
        if package:
            path = package[1]
            result[path] = {'game_rel': path, 'name': path.rsplit('/', 1)[-1],
                            'class': record['ClassName'], 'source': source}
    return list(result.values())


def references(mesh_game_rel, material_game_rel):
    from atelier.handlers import material, meshmat, texture
    result, warnings = {}, []
    for path, kind in ((mesh_game_rel, 'mesh'), (material_game_rel, 'material')):
        if not path:
            continue
        config.validate_game_rel(path)
        jobs.checkpoint()
        try:
            if kind == 'material':
                document = json.loads(Path(material.mat_json(path, out_dir=config.CACHE_3DVIEW, prefer_exact=True)).read_text(encoding='utf-8-sig'))
            else:
                base = texture.ensure_work_base(path, prefer_exact=True)
                if not base:
                    raise ValueError('The mesh import table is unavailable')
                document = meshmat._mesh_json(path, base)
                if document is None:
                    raise ValueError('The mesh import table is unavailable')
            for record in effect_references(document, path):
                key = record['game_rel']
                if key in result:
                    result[key]['sources'].append(path)
                else:
                    result[key] = {**record, 'sources': [path]}
        except jobs.Cancelled:
            raise
        except Exception as error:
            warnings.append(f'{kind.capitalize()} references unavailable: {error}')
    return {'ok': True, 'effects': list(result.values()), 'warnings': warnings,
            'scope': 'Direct outgoing package references from the selected mesh and material only.'}


# Keep this inspection off the normal Assembly and surface-reference paths.
_SCOPE = ('Installed costume actors and indexed particle candidates. Direct package imports only. '
          'Runtime use and cosmetic colour channels remain unverified.')
_CONTEXTS = {
    'actor': 'The costume actor imports this package. Its cosmetic colour channels are unverified.',
    'sequence': 'A sequence imports this package. Its use on the costume is unverified.',
    'other': 'Another asset imports this package. Its use on the costume is unverified.',
    'unobserved': 'No direct importer was found in the checked packages. Runtime use remains unknown.',
    'unknown': 'The exact system or its direct importer could not be verified.',
}
_MAX_SYSTEMS = 256
_MAX_SOURCES = 24
_recent = OrderedDict()
_lock = threading.Lock()


def _actor_rows(stock, skin_id):
    """Reuse the exact stock table readers without resolving a single mesh or material."""
    from atelier.handlers.costume_components import _TABLES, _table_shapes

    tables = stock.batch(_TABLES.values(), 'table_unreadable',
                         lambda path, doc, _: list(_table_shapes(path, doc, skin_id)))
    actors = defaultdict(list)
    for form, table in _TABLES.items():
        rows = tables.get(table, ())
        if not rows:
            stock.issue('form_missing', table, f'The installed {form} actor is unknown.')
        if len(rows) > 32:
            raise ValueError('limit')
        counts = Counter(shape for shape, _, _ in rows)
        for shape, actor, proof in rows:
            if (counts[shape] != 1 or not actor or not actor.startswith('Characters/' + skin_id[:4] + '/')
                    or not stock.indexed(actor)):
                stock.issue('actor_unknown', table, f'The {form} actor for shape {shape} is missing or ambiguous.')
                continue
            actors[actor].append({'form': form, 'shape': shape, 'table': table, 'property': proof})
    if len(actors) > _MAX_SOURCES:
        raise ValueError('limit')
    return actors


@dataclass
class _Importer:
    imports: dict
    kind: str | None
    export: int | None


def _main_export(document, name, expected):
    from atelier.handlers import gallery_scene

    candidates = [(i, e) for i, e in enumerate(document['Exports'])
                  if e.get('ObjectName') == name and e.get('OuterIndex', 0) == 0]
    if len(candidates) == 1:
        i, entry = candidates[0]
        idx = entry.get('ClassIndex')
        if type(idx) is int:
            cls = gallery_scene._ref(idx, document['Imports'], -1)
            if cls.get('ClassName') == 'Class' and cls.get('ObjectName') == expected:
                return i


def _system_imports(path, document, _base, *, actor=False):
    """Keep the object, package and exported sequence distinct, including their exact indices."""
    from atelier.handlers import gallery_scene

    imports = document['Imports']
    name = path.rsplit('/', 1)[-1]
    expected = 'BlueprintGeneratedClass' if actor else 'LevelSequence'
    export = _main_export(document, name + '_C' if actor else name, expected)
    if actor and export is None:
        raise ValueError('The declared actor class is missing or ambiguous.')
    result = {}
    for i, entry in enumerate(imports):
        cls, obj = entry.get('ClassName'), entry.get('ObjectName')
        if cls not in ('NiagaraSystem', 'Object') or not isinstance(obj, str) or not obj:
            continue
        package = imported_package(document, -i-1)
        if (not package or package[0].get('ClassName') != 'Package'
                or gallery_scene._ref(entry.get('OuterIndex'), imports, -1) is not package[0]):
            continue
        target = package[1]
        if (cls == 'NiagaraSystem' and obj != target.rsplit('/', 1)[-1]
                or target.casefold().startswith('projectgalacta/')):
            continue
        # Cooked actors can expose only a generic object (e.g. Export_17).
        # Preserve its package link without guessing the object's type.
        result.setdefault(target, []).append({'object': obj, 'class': cls, 'property': f'Imports[{i}]',
                                              'package': f"Imports[{-entry['OuterIndex']-1}]"})
    return _Importer(result, expected if export is not None else None, export)


def _candidate_systems(skin_id, documents):
    """The folder and NS_ prefix discover candidates only. Actors may import outside either."""
    from atelier import index
    from atelier.handlers.costume_components import _MOUNT

    paths = {path for doc in documents.values() for path, rows in doc.imports.items()
             if any(row['class'] == 'NiagaraSystem' for row in rows)}
    prefix = 'VFX/Particles/Characters/' + skin_id[:4] + '/'
    entries = index.prefix_entries(prefix)
    if len(entries) > 16384:
        raise ValueError('limit')
    for name, _, mount in entries:
        parts = name.split('/')
        if (mount == _MOUNT and name.startswith(prefix) and name.endswith('.uasset')
                and skin_id in parts[4:-1] and parts[-1].lower().startswith('ns_')):
            paths.add(name[:-7])
    if len(paths) > _MAX_SYSTEMS:
        raise ValueError('limit')
    return sorted(paths)


def _group_systems(stock, paths, references, assets, actors, documents):
    verified = {a.path for a in assets}
    groups = {}
    for path in paths:
        jobs.checkpoint()
        ref = references[path]
        stock.issues.extend(ref.issues)
        by_context = defaultdict(list)
        # A reverse entry may come from a shadowed package. Require the winning
        # document to import this exact Niagara object before assigning context.
        observed = {s for s in actors if s in documents and path in documents[s].imports}
        mismatch = observed - set(ref.importers)
        if mismatch:
            stock.issue('effect_mismatch', path, 'The actor imports and package records disagree.')
        for source in sorted(set(ref.importers) | observed):
            doc = documents.get(source)
            rows = actors.get(source, ())
            exact = (source in verified and path in verified and doc and path in doc.imports and source not in mismatch
                     and all(row['table'] in verified for row in rows))
            if not exact:
                context = 'unknown'
                stock.issue('effect_import', path, f'The exact system import in {source} is unverified.')
            elif rows:
                context = 'actor'
            elif doc.kind == 'LevelSequence':
                context = 'sequence'
            else:
                context = 'other'
            by_context[context].append(source)
        if not by_context:
            observed = ref.outcome == 'complete' and path in verified
            by_context['unobserved' if observed else 'unknown'] = []
        for context, sources in by_context.items():
            forms = sorted({row['form'] for s in sources for row in actors[s]}) if context == 'actor' else []
            reason = _CONTEXTS[context]
            key = (context, tuple(sources))
            group = groups.setdefault(key, dict(context=context, forms=forms, sources=sources, effects=[], reason=reason))
            exact = context not in ('unknown', 'unobserved')
            proof = []
            if exact:
                for source in sources:
                    doc = documents[source]
                    proof.append(dict(source=source, imports=doc.imports[path], actors=actors.get(source, []),
                                      source_class=doc.kind, source_export=doc.export))
            confidence = 'verified' if exact else ('candidate' if context == 'unobserved' else 'unknown')
            named = exact and all(i['class'] == 'NiagaraSystem' for p in proof for i in p['imports'])
            group['effects'].append({
                'game_rel': path, 'name': path.rsplit('/', 1)[-1], 'class': 'NiagaraSystem' if named else None,
                'object_confidence': 'verified' if named else 'unknown', 'ownership_scope': 'direct_packages',
                'sources': sources, 'proof': proof, 'confidence': confidence,
                'outcome': 'partial' if mismatch or 'unknown' in by_context else ref.outcome,
                'ownership': 'shared' if len(ref.importers) > 1 else 'unknown',
                'action': 'block', 'reason': reason,
            })
    return [groups[key] for key in sorted(groups, key=lambda k: (tuple(_CONTEXTS).index(k[0]), k[1]))]


def _costume_groups(skin_id, generation, stamp):
    from atelier import asset_evidence, material_owners
    from atelier.handlers.costume_components import _Stock

    jobs.progress('Checking installed costume actors…')
    stock = _Stock()
    actors = _actor_rows(stock, skin_id)
    documents = stock.batch(actors, 'actor_unreadable', lambda *args: _system_imports(*args, actor=True))
    paths = _candidate_systems(skin_id, documents)
    references = asset_evidence.references_many(paths, generation)
    jobs.checkpoint()
    if any(row.path != path or row.generation != generation or row.outcome == 'stale'
           for path, row in references.items()):
        raise ValueError('stale')
    others = {source for row in references.values() for source in row.importers} - actors.keys()
    if len(others) > _MAX_SOURCES:
        raise ValueError('limit')
    jobs.progress('Checking direct system imports…')
    permitted = [s for s in others if not s.casefold().startswith('projectgalacta/')]
    documents.update(stock.batch(permitted, 'source_unreadable', _system_imports))
    for path in paths:
        if not stock.indexed(path):
            stock.issue('effect_package', path, 'The system spelling or mount could not be verified.')
    assets, issues = asset_evidence._read_assets(material_owners.stock(stamp), sorted(stock.dependencies))
    stock.issues.extend(issues)
    groups = _group_systems(stock, paths, references, assets, actors, documents)
    complete = not stock.issues and all(row.outcome == 'complete' for row in references.values())
    return dict(groups=groups, total=len(paths), assets=[asdict(a) for a in assets],
                issues=[asdict(i) for i in dict.fromkeys(stock.issues)], outcome='complete' if complete else 'partial')


def _stock_result(key, build):
    """Bounded process cache. Never retain project sidecars, partial checks or decoded packages."""
    from atelier import asset_evidence
    from atelier.inflight import key_lock

    gen, epoch, stamp, *selection = key
    with key_lock('costume-effects', *selection):
        with _lock:
            saved = _recent.get(key)
        if saved is None:
            result = build()
            saved = json.dumps(result, allow_nan=False, separators=(',', ':')).encode()
            if len(saved) > 2 << 20:
                raise ValueError('limit')
            if not asset_evidence._current(gen, epoch, stamp):
                raise ValueError('stale')
            if result['outcome'] == 'complete' and all(row[3] is not None for row in stamp[2]):
                with _lock:
                    _recent[key] = saved
                    while len(_recent) > 8:
                        _recent.popitem(last=False)
        return json.loads(saved)


def _inspect_system(path):
    from atelier.handlers import vfx
    from atelier.handlers.costume_components import _Stock

    jobs.progress('Checking the original effect curves…')
    stock = _Stock()
    def read(game_rel, document, base):
        export = _main_export(document, game_rel.rsplit('/', 1)[-1], 'NiagaraSystem')
        if export is None:
            raise ValueError('Missing or ambiguous Niagara system.')
        detail = vfx.inspect_bindings(game_rel, document, base)
        return {**detail, 'class': 'NiagaraSystem', 'system_export': export}

    result = stock.batch([path], 'effect_unreadable', read)
    if path not in result:
        raise ValueError('unavailable')
    return result[path]


def costume_effects(skin_id, *, inspect=None):
    """An explicit stock check. The optional selection can only narrow a verified actor group."""
    from atelier import asset_evidence, material_owners

    if not isinstance(skin_id, str) or not re.fullmatch('[0-9]{7}', skin_id):
        raise ValueError('Choose an installed costume.')
    if inspect is not None:
        config.validate_game_rel(inspect)
    epoch = asset_evidence._epoch
    gen = asset_evidence.generation()
    base = dict(skin_id=skin_id, generation=gen, eligible=0, scope=_SCOPE)
    try:
        stamp = material_owners.installation()
        key = (gen, epoch, stamp, skin_id)
        result = _stock_result(key, lambda: _costume_groups(skin_id, gen, stamp))
        if inspect is not None:
            from atelier.handlers import vfx
            if not any(e['game_rel'] == inspect and e['outcome'] == 'complete'
                       for g in result['groups'] if g['context'] == 'actor' for e in g['effects']):
                raise ValueError('invalid selection')
            detail = _stock_result((*key, inspect), lambda: _inspect_system(inspect))
            result['inspection'] = vfx.inspect_sidecar(detail)
            if result['inspection']['outcome'] != 'complete':
                result['outcome'] = 'partial'
        if not asset_evidence._current(gen, epoch, stamp):
            raise ValueError('stale')
    except (OSError, LookupError, RuntimeError, ValueError) as error:
        if str(error) == 'invalid selection':
            raise ValueError('Choose an exact verified actor system from this costume.') from None
        code = str(error) if str(error) in ('stale', 'limit') else 'unavailable'
        issue = asset_evidence._issue(code, inspect or skin_id)
        return dict(base, ok=False, error=issue.reason+' '+issue.recovery, total=0, groups=[], assets=[],
                    outcome='stale' if code == 'stale' else 'failed',
                    issues=[asdict(issue)])
    return dict(base, ok=True, **result)
