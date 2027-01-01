# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Resolve costume geometry and ordered material overrides from installed actor classes."""

from collections import Counter, OrderedDict, defaultdict
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass, replace
import json
import re
from pathlib import Path
import shutil
from struct import error as StructError
from subprocess import TimeoutExpired
from tempfile import TemporaryDirectory

from atelier.path_safety import ordinary_location
from atelier import config, jobs
from atelier.asset_records import Binding, Components, Issue, Snapshot
from atelier.handlers import gallery_scene
from atelier.inflight import key_lock
from atelier.unreal_refs import imported_package


_GAMEPLAY_TABLE = 'Data/DataTable/MarvelHeroSkinTable.uasset'
_MESH_FIELDS = ('SkeletalMeshAsset_SoftPtr', 'SkeletalMeshAsset', 'SkinnedAsset', 'SkeletalMesh')
_COMPONENT_TYPES = {'MarvelSkeletalMeshComponent', 'SkeletalMeshComponent'}
_FUTURE_FOUNDATION_VARIANTS = {
    '1017503': ('1017501', ''),
    '1036506': ('1036504', ''),
    '1040502': ('1040501', '10400_'),
    '1050503': ('1050501', ''),
    '1051503': ('1051501', ''),
}


def future_foundation_source(skin_id):
    """Resolve the alternate Colour ID stored inside the original costume's folder."""
    variant = _FUTURE_FOUNDATION_VARIANTS.get(skin_id)
    if not variant:
        return None
    source, rig_prefix = variant
    from atelier.index import index_lookup

    root = f'characters/{source[:4]}/{source}'
    packages = index_lookup()
    black_mask = f'black/t_{skin_id}_{rig_prefix}equip_01_colorid.uasset'
    black_material = f'{root}/materials/black/mi_{source}_{rig_prefix}equip_01.uasset'
    if black_material in packages and any(f'{root}/{folder}/{black_mask}' in packages
                                           for folder in ('textures', 'texture')):
        return source
    return None


def _gameplay_sculpts(document, *, evidence=False):
    for e, export in enumerate(document.get('Exports', ())):
        for h, hero in enumerate((export.get('Table') or {}).get('Data', ())):
            for s, spec in enumerate(gallery_scene._properties(hero.get('Value')).get('SkinSpecs', ())):
                skin = gallery_scene._properties(spec.get('Value'))
                raw_id = skin.get('SkinItemID')
                item = re.fullmatch(r'(?:ps)?([0-9]{7})', raw_id, re.I) if isinstance(raw_id, str) else None
                if not item and not evidence:
                    continue
                # The studio catalogue uses numeric IDs. True colour variants
                # keep a ps-prefixed item ID in the gameplay table. An unknown
                # item can still contradict exclusive use of an actor.
                item = item[1] if item else None
                for shape, sculpt in enumerate(skin.get('SculptSpecs', ())):
                    yield item, str(shape), sculpt.get('Value'), (e, h, s, raw_id)


def gameplay_actors(document):
    """Each sculpt declares its own gameplay ChildActor, independently of the lobby actor."""
    result = {}
    for item, shape, fields, _ in _gameplay_sculpts(document):
        actor = _actor_path(fields, 'ChildActor', exact=False)
        if actor and actor.startswith('Characters/' + item[:4] + '/'):
            result.setdefault(item, []).append({'actor': actor, 'shape': shape})
    return result


def _soft_path(value, *, exact, suffix=''):
    path = gallery_scene._game_path(gallery_scene._soft_package(value))
    if exact and path:
        if isinstance(value, list):
            value = value[0].get('Value') if len(value) == 1 else {}
        asset = value.get('AssetPath', {})
        expected = path.rsplit('/', 1)[-1] + suffix
        if (asset.get('PackageName') != '/Game/Marvel/' + path or value.get('SubPathString')
                or asset.get('AssetName', expected) != expected):
            return None
    return path


def _actor_path(properties, key, *, exact=True):
    if exact and (not isinstance(properties, list) or sum(p.get('Name') == key for p in properties) != 1):
        return None
    return _soft_path(gallery_scene._properties(properties).get(key), exact=exact, suffix='_C')


def _package(document, value, class_name, *, exact=False):
    if isinstance(value, (dict, list)):
        return _soft_path(value, exact=exact)
    entry = gallery_scene._ref(value, document.get('Imports', ()), -1)
    if entry.get('ClassName') == class_name:
        imported = imported_package(document, value)
        if imported and (not exact or entry.get('ObjectName') == imported[1].split('/')[-1]):
            return imported[1]
    return None


def _component_fields(entry):
    rows = entry.get('Data', [])
    if 'RawExport' in entry.get('$type', '') or not isinstance(rows, list):
        raise ValueError('Undecoded costume component')
    fields = gallery_scene._properties(rows)
    for key in (*_MESH_FIELDS, 'Materials_SoftPtr', 'OverrideMaterials', 'bHiddenInGame', 'bVisible',
                'AttachParent', 'AttachSocketName'):
        if key not in fields:
            continue
        matches = [row for row in rows if row.get('Name') == key]
        if len(matches) != 1:
            raise ValueError('Ambiguous costume component property')
        if key in ('Materials_SoftPtr', 'OverrideMaterials') and not isinstance(fields[key], list):
            if matches[0].get('IsZero') is not True:
                raise ValueError('Undecoded costume material overrides')
            fields[key] = []
        if key in ('bHiddenInGame', 'bVisible'):
            if matches[0].get('IsZero') is True:
                fields[key] = False
            elif type(fields[key]) is not bool:
                raise ValueError('Invalid costume visibility')
    return fields


def actor_record(document, actor, lobby=False, *, evidence=False):
    """Only the class default's body and its class-owned equipment templates can carry overrides."""
    exports, imports = document.get('Exports', ()), document.get('Imports', ())
    name = actor.rsplit('/', 1)[-1] + '_C'
    defaults = [(i, entry) for i, entry in enumerate(exports, 1)
                if entry.get('ObjectName') == 'Default__' + name and
                gallery_scene._ref(entry.get('ClassIndex'), exports, 1).get('ObjectName') == name]
    if len(defaults) != 1:
        return {}
    owner, default = defaults[0]
    class_index = default['ClassIndex']
    cls = exports[class_index-1]
    parent = _package(document, cls.get('SuperStruct'), 'BlueprintGeneratedClass')
    field = 'Mesh1' if lobby else 'Mesh'
    fields = gallery_scene._properties(default.get('Data'))
    if evidence:
        if ('RawExport' in default.get('$type', '') or 'RawExport' in cls.get('$type', '')
                or sum(p.get('Name') == field for p in default.get('Data', [])) > 1):
            raise ValueError('Ambiguous costume class default')
        superclass = gallery_scene._ref(cls.get('SuperStruct'), imports, -1)
        if (cls.get('SuperStruct') and not parent and superclass.get('ClassName') != 'Class'
                or parent and superclass.get('ObjectName') != parent.rsplit('/', 1)[-1] + '_C'):
            raise ValueError('Unresolved costume superclass')
        if field in fields:
            body = gallery_scene._ref(fields[field], exports, 1)
            if (type(fields[field]) is not int or body.get('OuterIndex') != owner
                    or body.get('ObjectName') != field
                    or gallery_scene._ref(body.get('ClassIndex'), imports, -1).get('ObjectName') not in _COMPONENT_TYPES):
                raise ValueError('Unresolved costume body')
    components = {}
    for i, entry in enumerate(exports, 1):
        component = entry.get('ObjectName', '')
        if gallery_scene._ref(entry.get('ClassIndex'), imports, -1).get('ObjectName') not in _COMPONENT_TYPES:
            continue
        direct = entry.get('OuterIndex') == owner and i == fields.get(component)
        is_body = direct and component == field
        properties = gallery_scene._properties(entry.get('Data'))
        # Magneto's halo and Captain America's stock shield are named body
        # components. Their ChildBPs can inherit the mesh but replace its paint.
        # The scaled Doomsday shield replaces the inherited one. Scale does not
        # change asset identity. Only the known stock mesh gets a viewer socket.
        ring = component == 'RingMesh' and actor.startswith('Characters/1037/') and 'RelativeScale3D' not in properties
        shield = component == 'Shield' and actor.startswith('Characters/1022/')
        body_gear = (not lobby and (ring or shield)
                and type(fields.get(field)) is int and properties.get('AttachParent') == fields[field]
                and not {'AttachSocketName', 'RelativeLocation', 'RelativeRotation'} & properties.keys())
        direct_weapon = direct and (re.fullmatch(r'Weapon[1-9][0-9]*', component) or body_gear)
        class_template = component.endswith('_GEN_VARIABLE') and entry.get('OuterIndex') == class_index
        if not (is_body or direct_weapon or class_template or (evidence and direct)):
            continue
        if evidence:
            properties = _component_fields(entry)
        data = {'kind': 'body' if is_body else 'weapon'}
        template = entry.get('TemplateIndex')
        if gallery_scene._ref(template, imports, -1).get('ObjectName') == component:
            package = imported_package(document, template)
            if package:
                data['template'] = package[1]
            elif evidence and parent:
                raise ValueError('Unresolved inherited component')
        authored = [properties[k] for k in _MESH_FIELDS if k in properties]
        if authored:
            meshes = {_package(document, value, 'SkeletalMesh', exact=evidence) for value in authored}
            data['mesh'] = next(iter(meshes)) if len(meshes) == 1 else None
        if not evidence and 'Materials_SoftPtr' in properties:
            data['materials'] = [_package(document, item.get('Value'), 'MaterialInstanceConstant')
                                 for item in properties['Materials_SoftPtr'] or ()]
        for field_name in ('bHiddenInGame', 'bVisible'):
            if field_name in properties:
                data[field_name] = properties[field_name]
        if evidence:
            if component in components:
                raise ValueError('Duplicate actor component')
            source = f'{actor}:Exports[{i-1}]/{component}'
            data['source'] = source
            if authored:
                data['mesh_source'] = source + '.' + '+'.join(k for k in _MESH_FIELDS if k in properties)
            if 'AttachSocketName' in properties:
                data['socket'] = properties['AttachSocketName']
            if not is_body and 'AttachParent' in properties:
                data['attached'] = direct and properties['AttachParent'] == fields.get(field)
            for prop in ('Materials_SoftPtr', 'OverrideMaterials'):
                if prop in properties:
                    data[prop] = [_override_path(document, row) for row in properties[prop] or ()]
                    data[prop + '_source'] = f'{source}.{prop}'
            if not is_body and not direct_weapon and not class_template:
                data['kind'] = 'attachment'
        if len(data) > 1:
            components[component] = data
    return {'parent': parent, 'components': components}


def _override_path(document, row):
    """None is an explicit reset. An unreadable non-null entry must never select the default."""
    value = row.get('Value')
    if (row.get('IsZero') is True or type(value) is int and value == 0
            or gallery_scene._soft_package(value) == 'None'):
        return None
    return _package(document, value, 'MaterialInstanceConstant', exact=True) or ''


def _effective_components(actor, read, installed, hero):
    chain, seen = [], set()
    while actor and actor.startswith('Characters/' + hero + '/'):
        if actor in seen or len(seen) >= 20:
            return []
        seen.add(actor)
        record = read(actor)
        if not record:
            return []
        chain.append((actor, record))
        actor = record.get('parent')

    effective = _inherit(chain)
    rows = []
    for data in effective.values():
        if data.get('bHiddenInGame') or data.get('bVisible') is False:
            continue
        mesh = installed(data.get('mesh'))
        if not mesh or not mesh.casefold().startswith('characters/' + hero + '/'):
            continue
        if (data['kind'] == 'weapon' and '/weapons/' not in mesh.casefold()
                and not re.match(r'^Characters/1037/1037003/Weapon/', mesh, re.I)):
            continue
        rows.append({'game_rel': mesh, 'kind': data['kind'], 'materials': data.get('materials', [])})
    return rows


def _inherit(chain):
    """Inherit a component only through its declared template, never by label alone."""
    effective = {}
    owners = {}
    for owner, record in reversed(chain):
        for key, data in record['components'].items():
            if data.get('template') not in owners.get(key, set()):
                effective[key] = {}
                owners[key] = set()
            effective[key].update(data)
            owners[key].add(owner)
    return effective


def _costume_document(root, skin, path):
    """Mount once for a bounded character batch. Decode only requested, game-referenced packages."""
    from atelier.index import prefix_entries

    hero = skin[:4]
    paths = {p for p, _, mount in prefix_entries('Characters/' + hero + '/')
             if mount.casefold() == 'marvel/content/marvel/' and p.casefold().endswith(('_childbp.uasset', '_showbp.uasset'))}
    # Keep Windows command lines below their limit even for characters with unusually many forms.
    key = hero
    if sum(len(p) + 35 for p in paths) > 20000:
        key = skin
        paths = {p for p in paths if p.casefold().startswith('characters/' + hero + '/' + skin + '/')}
    target = root / ('actor-packages-' + key)
    with key_lock('costume-actor-packages', str(target)):
        if not target.exists():
            paths.add(path)
            if sum(len(p) + 35 for p in paths) > 21000:
                paths = {path}
            root.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(prefix='actors-', dir=root) as temporary:
                stage = Path(temporary)
                gallery_scene._extract_packages(sorted(paths), stage)
                content = stage / 'Marvel/Content/Marvel'
                if not (content / path).is_file():
                    raise RuntimeError('The installed costume package could not be extracted: ' + path)
                try:
                    content.rename(target)
                except OSError:
                    if not target.is_dir():
                        raise
    package = target / path
    if package.is_file():
        with TemporaryDirectory(prefix='atelier-costume-json-') as temporary:
            try:
                return gallery_scene._decode_package(package, Path(temporary))
            except (ValueError, OSError, RuntimeError):
                pass  # Retry from the original if this cached loose package is incomplete.
    # A parent class can live outside the regular actor folders or use a different package name.
    docs = gallery_scene._installed_documents([path])
    if path not in docs:
        raise RuntimeError('The installed costume package could not be read: ' + path)
    return docs[path]


def _installed_gameplay_actors(root, skin_id):
    def read_table():
        actors = gameplay_actors(_costume_document(root, skin_id, _GAMEPLAY_TABLE))
        if not actors:
            raise RuntimeError('The installed gameplay skin table has no costume actors.')
        return actors

    return gallery_scene._cached(root, 'gameplay-costume-actors-v2', read_table)


def _installed_package(path, packages):
    entry = packages.get(path.casefold() + '.uasset') if path else None
    return entry[0][:-7] if entry and entry[2].casefold() == 'marvel/content/marvel/' else None


def _preview_rows(skin_id, actors, read, packages):
    def installed(path):
        return _installed_package(path, packages)

    result = []
    for form in actors:
        actor = installed(form['actor'])
        if actor:
            for row in _effective_components(actor, read, installed, skin_id[:4]):
                result.append({**row, 'shape': form['shape'], 'actor': actor})
    return result


# A compact independent reading of the same installed documents. Keep just
# one binding as an identity marker. A copied or cancelled snapshot cannot
# attach its rows to a different, otherwise equal receipt.
@dataclass(frozen=True, slots=True)
class _Preview:
    revision: tuple[int, str, str]
    marker: Binding
    sources: tuple[str, ...]
    rows: bytes


_PROJECT_PREVIEW = ContextVar('project_component_preview', default=None)
_PREVIEW_ROWS = OrderedDict()


def _reader_identity():
    from atelier import asset_evidence
    try:
        return asset_evidence.reader_revision()
    except ValueError:
        return None


def _checked_preview(skin_id, form, stock):
    with key_lock('costume-preview-rows'):
        preview = _PREVIEW_ROWS.get((skin_id, form))
    if not preview or (stock is not None and not isinstance(stock, Snapshot)):
        return None
    from atelier import asset_evidence
    forms = stock.forms if stock is not None else ('gameplay', 'lobby')
    current = asset_evidence.recent_snapshot(skin_id, forms, revision=preview.revision)
    if stock is not None and stock is not current:
        return None
    stock = current
    if (isinstance(stock, Snapshot) and stock.outcome == 'complete' and stock.skin_id == skin_id and form in stock.forms
            and preview.revision[1] == stock.generation and any(b is preview.marker for b in stock.bindings)):
        return preview, stock
    return None


def _cold_gallery(root, skin_id):
    """Only loose actor folders for other heroes are known to be irrelevant."""
    try:
        for path in root.iterdir():
            actor = re.fullmatch(r'actor-packages-([0-9]{4})(?:[0-9]{3})?', path.name)
            if (not actor or actor[1] == skin_id[:4] or path.is_symlink()
                    or path.is_junction() or not path.is_dir()):
                return False
    except FileNotFoundError:
        pass
    return True


@contextmanager
def review_components(skin_id, form, *, stock=None):
    """Share one read-only preview with a project check for this exact form."""
    active = _checked_preview(skin_id, form, stock)
    scope = None
    if active:
        preview, receipt = active
        if not _current_winners(receipt, preview.sources):
            raise ValueError('The installed actor or table is missing. Review this costume again.')
        cold = _cold_gallery(gallery_scene._cache_root(), skin_id)
        scope = skin_id, form, preview.rows
    token = _PROJECT_PREVIEW.set(scope)
    try:
        yield
        if active and (preview.revision != _reader_identity() or not _current_winners(receipt, preview.sources)
                       or cold and not _cold_gallery(gallery_scene._cache_root(), skin_id)):
            raise ValueError('The installed costume changed during the check. Review this costume again.')
    finally:
        _PROJECT_PREVIEW.reset(token)


def installed_components(skin_id, lobby=False):
    """Return per-shape canonical meshes and positional MI overrides for a costume on this build."""
    if not isinstance(skin_id, str) or not re.fullmatch(r'[0-9]{7}', skin_id):
        return []
    skin_id = future_foundation_source(skin_id) or skin_id
    from atelier.index import index_lookup

    packages = index_lookup()
    table_path = gallery_scene._SKIN_TABLE if lobby else _GAMEPLAY_TABLE
    if table_path.casefold() not in packages:
        return []
    root = gallery_scene._cache_root()
    mode = 'lobby' if lobby else 'gameplay'
    # Existing gallery data can contradict the new stock result. Preserve the
    # separate read in that case, including normal actor and table recovery.
    scope = _PROJECT_PREVIEW.get()
    preview = json.loads(scope[2]) if scope and scope[:2] == (skin_id, mode) else None
    if preview is not None and _cold_gallery(root, skin_id):
        return preview

    def build():
        if lobby:
            skin_index = gallery_scene.installed_skin_index(root)
            source = skin_id
            if (skin_id == '1068003' and not any(key.startswith(skin_id + ':') for key in skin_index)
                    and _GAMEPLAY_TABLE.casefold() in packages):
                # Both Aurora Twilight IDs reference the same installed ChildBP.
                # The Hero Gallery table lists its show actor under the Colour ID.
                gameplay = _installed_gameplay_actors(root, skin_id)
                if ((forms := gameplay.get(skin_id)) and forms == gameplay.get('1068005')
                        and all(_installed_package(form['actor'], packages) for form in forms)):
                    source = '1068005'
            actors = [{'actor': row.get('actor'), 'shape': key.split(':')[1]} for key, row in
                      skin_index.items() if key.split(':')[0] == source]
        else:
            actors = _installed_gameplay_actors(root, skin_id).get(skin_id, [])

        def read(actor):
            def read_record():
                record = actor_record(_costume_document(root, skin_id, actor + '.uasset'), actor, lobby)
                if not record:
                    raise RuntimeError('The installed costume actor has no readable class default: ' + actor)
                return record

            version = 2 if lobby else {'1037': 3, '1022': 4}.get(skin_id[:4], 2)
            return gallery_scene._cached(root, f'costume-component-v{version}:{mode}:{actor}', read_record)

        return _preview_rows(skin_id, actors, read, packages)

    # Older lobby records may have cached no components for a colour row.
    version = 6 if lobby else (5 if skin_id.startswith(('1037', '1022')) else 3)
    rows = gallery_scene._cached(root, f'costume-components-v{version}:{mode}:{skin_id}', build)
    if preview is not None and rows != preview:
        raise ValueError('The preview and the installed costume have different component assignments.')
    return rows


_TABLES = {'gameplay': _GAMEPLAY_TABLE[:-7], 'lobby': gallery_scene._SKIN_TABLE[:-7]}
_MOUNT = 'Marvel/Content/Marvel/'
_RETRY = 'Refresh the installed game files and review this costume again.'


@dataclass(frozen=True, slots=True)
class _Occurrence:
    form: str
    shape: str
    actor: str
    component: str
    data: dict
    proof: tuple[str, ...]
    ambiguous: bool


def _lobby_item_hints(fields):
    """A prefixed item or a row without a gallery level can veto ownership only."""
    for field in fields or ():
        if field.get('Name') == 'SkinItemID':
            raw = str(field.get('Value'))
        elif field.get('Name') == 'Identifier':
            values = gallery_scene._properties(field.get('Value'))
            raw = str(values.get('HeroID', '')) + str(values.get('SkinID', ''))
        else:
            continue
        if match := re.fullmatch(r'(?:ps)?([0-9]{7})', raw, re.I):
            yield match[1]


def _table_shapes(path, document, skin_id, *, foreign=None):
    """Keep matching rows and optionally index other soft uses in the same read."""
    def observe(keys, fields, prop, proof):
        items = {item for item, _ in keys}
        if foreign is None and skin_id not in items:
            return
        actor = _actor_path(fields, prop)
        for item, shape in keys:
            if item == skin_id:
                yield shape, actor, proof
        if foreign is None:
            return
        users = [(item, actor) for item, _ in keys if item != skin_id]
        if prop == 'ShowActorClass':
            users.extend((item, None) for item in _lobby_item_hints(fields) if item not in items)
        if not keys and not users:
            users.append((None, None))
        # A missing ID, mismatched object or duplicate field cannot identify
        # a binding. Its package can still veto ownership.
        for field in fields or ():
            if users and field.get('Name') == prop:
                package = _soft_path(field.get('Value'), exact=False)
                if package:
                    foreign[package.casefold()].extend((item, exact, proof) for item, exact in users)

    if path == _TABLES['gameplay']:
        for item, shape, fields, (e, h, s, raw_id) in _gameplay_sculpts(document, evidence=True):
            proof = (f'{path}:Exports[{e}].Table.Data[{h}].SkinSpecs[{s}]'
                     f'({raw_id if item else "unknown"}).SculptSpecs[{shape}].ChildActor')
            yield from observe(((item, shape),), fields, 'ChildActor', proof)
    else:
        for e, export in enumerate(document.get('Exports', ())):
            for n, row in enumerate((export.get('Table') or {}).get('Data', ())):
                single = {'Exports': [{'Table': {'Data': [row]}}]}
                proof = f'{path}:Exports[{e}].Table.Data[{n}].ShowActorClass'
                yield from observe(gallery_scene.skin_scenes(single), row.get('Value'), 'ShowActorClass', proof)


def _unpack_stock(container, paths, output):
    """Batch exact winners without publishing to the work cache or searching by basename."""
    import io_lib
    from atelier import hostos, tools
    from atelier.handlers.texture import prefers_retoc
    source = Path(config.PAKS) / container
    global_toc = source.with_name('global.utoc')
    has_global = global_toc.is_file() and global_toc.with_suffix('.ucas').is_file()
    if has_global and any(chunk[-1] == 1 for chunk in io_lib.parse_toc(global_toc).chunk_ids):
        raise ValueError('The metadata container contains asset packages.')
    if not prefers_retoc():
        # As for indexed material reads, the Windows reader gets one container
        # and optional script metadata. The input directory itself stays empty.
        empty = output / 'empty'
        empty.mkdir()
        args = ['extract_iostore_legacy', str(empty), str(output), '--mod', str(source)]
        if has_global:
            args.extend(('--global', str(global_toc)))
        for path in paths:
            args.extend(('--filter', _MOUNT + path + '.uasset'))
        result = tools.uat(args, timeout=150)
        jobs.checkpoint()
        if result.returncode:
            raise ValueError('The requested stock packages could not be extracted.')
        return

    metadata = output / 'metadata'
    metadata.mkdir()
    if has_global:
        for file in (global_toc, global_toc.with_suffix('.ucas')):
            shutil.copyfile(file, metadata / file.name)
    reader = tools.container_retoc()
    flags, env = tools.retoc_key_invocation(reader, config.get_aes_key())
    command = [reader, *flags, 'unpack', str(source)]
    for path in paths:
        command.extend(('--filter', '../../../' + _MOUNT + path + '.uasset'))
    command.extend(('--game-paks-dir', str(metadata), '-o', str(output)))
    result = hostos.run_exe(command, capture_output=True, text=True, env=env, timeout=150)
    jobs.checkpoint()
    if result.returncode or tools.retoc_unpack_failures((result.stdout or '') + (result.stderr or '')):
        raise ValueError('The requested stock packages could not be extracted.')


class _Stock:
    """One bounded read. Keep only the decoded facts needed for the requested forms."""
    def __init__(self):
        from atelier.index import index_lookup
        self.lookup = index_lookup()
        self.dependencies = set()
        self.issues = []

    def issue(self, code, path, reason):
        self.issues.append(Issue(code, path, reason, _RETRY))

    def indexed(self, path):
        if not path or not isinstance(path, str) or '\\' in path:
            return None
        try:
            config.validate_game_rel(path)
        except ValueError:
            return None
        entry = self.lookup.get(path.lower() + '.uasset')
        if entry and len(entry) == 3 and entry[0] == path + '.uasset' and entry[2] == _MOUNT:
            container = entry[1]
            try:
                parts = config.validate_game_rel(container)
            except ValueError:
                return None
            if len(parts) == 1 and container.lower().endswith('.utoc'):
                self.dependencies.add(path)
                return container
        return None

    def batch(self, paths, code, parse, *, decode_group=None):
        """Decode each winner once per batch, discarding the large documents immediately."""
        from atelier.tools import tex_semaphore
        by_container = defaultdict(list)
        result = {}
        for path in sorted(set(paths)):
            if container := self.indexed(path):
                by_container[container].append(path)
            else:
                self.issue(code, path, 'The exact package spelling or mount could not be confirmed.')
        for container, group in by_container.items():
            jobs.checkpoint()
            with jobs.cancellable_lock(tex_semaphore), TemporaryDirectory(prefix='atelier-stock-') as directory:
                root = Path(directory)
                try:
                    _unpack_stock(container, group, root)
                except (IndexError, OSError, RuntimeError, StructError, TimeoutExpired, ValueError):
                    for path in group:
                        self.issue(code, path, 'The installed package reader could not read this group.')
                    continue
                packages = {path: root / _MOUNT / (path + '.uasset') for path in group}
                decoded = decode_group(packages, root) if decode_group else {}
                for i, (path, package) in enumerate(packages.items()):
                    jobs.checkpoint()
                    try:
                        if path in decoded:
                            doc = json.loads(decoded[path].read_text(encoding='utf-8-sig'))
                        else:
                            doc = gallery_scene._decode_package(package, root / 'decoded' / str(i))
                        result[path] = parse(path, doc, str(package)[:-7])
                        del doc
                    except (AttributeError, IndexError, KeyError, OSError, RuntimeError, TypeError, ValueError):
                        self.issue(code, path, 'The installed package or its references are incomplete.')
        return result

    def occurrences(self, skin_id, forms, *, previews=None):
        foreign = defaultdict(list)
        actors, records, preview_records = {}, {}, {}

        def table_rows(path, doc, _base):
            rows = list(_table_shapes(path, doc, skin_id, foreign=foreign))
            if previews is not None:
                # Use the ordinary preview parser separately on the same bytes.
                if path == _TABLES['gameplay']:
                    view = gameplay_actors(doc).get(skin_id, [])
                else:
                    view = [{'actor': row.get('actor'), 'shape': shape}
                            for (item, shape), row in gallery_scene.skin_scenes(doc).items() if item == skin_id]
                if [(item['shape'], item['actor']) for item in view] == [(s, a) for s, a, _ in rows]:
                    actors[path] = view
            return rows

        tables = self.batch((_TABLES[f] for f in forms), 'table_unreadable', table_rows)
        selected = []
        for form in forms:
            table = _TABLES[form]
            rows = tables.get(table, ())
            if not rows:
                self.issue('form_missing', table, f'No installed {form} actor was found for {skin_id}.')
            if len(rows) > 32:
                self.issue('form_limit', table, 'There are too many costume shapes to verify in one review.')
                continue
            counts = Counter(shape for shape, _, _ in rows)
            for shape, actor, proof in rows:
                if not actor or not actor.startswith('Characters/' + skin_id[:4] + '/'):
                    self.issue('actor_missing', table, f'The actor for {form} shape {shape} is unknown.')
                    continue
                if counts[shape] != 1:
                    self.issue('form_ambiguous', table, f'Several rows declare {form} shape {shape}.')
                users = foreign.get(actor.casefold(), ())
                for item, other, location in users:
                    if item and other == actor:
                        self.issues.append(Issue('actor_shared', actor,
                            f'Costume {item} also references {actor} in {location}.',
                            'Review both costumes before editing a material on this actor.'))
                    else:
                        user = f'Costume {item}' if item else 'An unidentified costume'
                        self.issue('actor_unverified', actor,
                                   f'{user} may also use {actor}. Check the reference in {location}.')
                selected.append((form, shape, actor, proof, counts[shape] != 1 or bool(users)))

        pending = {(actor, form) for form, _, actor, _, _ in selected}
        for _ in range(20):
            if not pending:
                break
            def parse(path, doc, _base):
                rows = {form: actor_record(doc, path, form == 'lobby', evidence=True)
                        for actor, form in pending if actor == path}
                for form in rows:
                    if _TABLES[form] in actors:
                        preview_records[path, form] = actor_record(doc, path, form == 'lobby')
                return rows

            batch = self.batch((actor for actor, _ in pending), 'actor_unreadable', parse)
            for actor, form in pending:
                records[actor, form] = batch.get(actor, {}).get(form)
            parents = {(row['parent'], form) for rows in batch.values()
                       for form, row in rows.items() if row.get('parent')}
            pending = parents - records.keys()
        for form, shape, actor, table_proof, ambiguous in selected:
            chain = []
            owner = actor
            while owner:
                record = records.get((owner, form))
                if not record or len(chain) >= 20 or any(path == owner for path, _ in chain):
                    self.issue('actor_chain', owner, 'The costume actor chain is incomplete or circular.')
                    break
                chain.append((owner, record))
                owner = record.get('parent')
            else:
                for key, data in _inherit(chain).items():
                    if data.get('mesh'):
                        if data.get('template') and not any(path == data['template'] and key in row['components']
                                                            for path, row in chain[1:]):
                            self.issue('component_template', actor, f'The {key} template is outside its actor chain.')
                            continue
                        proof = (table_proof, *(path + ':SuperStruct' for path, _ in chain),
                                 data['source'], data['mesh_source'])
                        if data.get('socket'):
                            proof += ('AttachSocketName=' + str(data['socket']),)
                        yield _Occurrence(form, shape, actor, key, data, proof, ambiguous)
                    elif data['kind'] == 'body' or 'mesh' in data:
                        self.issue('component_mesh', actor, f'The installed {key} mesh could not be resolved.')
                if not any(row['components'].get('Mesh1' if form == 'lobby' else 'Mesh') for _, row in chain):
                    self.issue('component_missing', actor, 'The actor has no declared body component.')

        if previews is not None and not self.issues:
            for form in forms:
                view = actors.get(_TABLES[form])
                if view:
                    def read(path):
                        return preview_records.get((path, form))

                    rows = _preview_rows(skin_id, view, read, self.lookup)
                    bodies = [(r['shape'], r['actor']) for r in rows if r['kind'] == 'body']
                    if bodies == [(item['shape'], item['actor']) for item in view]:
                        sources = {_TABLES[form], *(p for p, role in preview_records if role == form)}
                        previews[form] = rows, sources

    def binding(self, occurrence, slot):
        form, shape, key = occurrence.form, occurrence.shape, occurrence.component
        data, source = occurrence.data, occurrence.proof
        mesh = data['mesh']
        default, idx = slot['mi'], slot['index']
        material, via = default, slot['via']
        problems = list(slot['problems'])
        overrides = set()
        for prop in ('Materials_SoftPtr', 'OverrideMaterials'):
            if idx < len(data.get(prop, ())):
                source += (f"{data[prop + '_source']}[{idx}]",)
                value = data[prop][idx]
                if value is not None:
                    overrides.add(value)
        if overrides:
            material = next(iter(overrides)) if len(overrides) == 1 else ''
            via = 'component' if material else 'unknown'
            problems.append(('slot_override', 'The actor overrides this slot or its assignment is unresolved.'))
        for path in sorted({default, *overrides} - {''}):
            if not self.indexed(path):
                problems.append(('slot_package', 'The exact material package or mount is unconfirmed.'))
        if data.get('bHiddenInGame') or data.get('bVisible') is False:
            problems.append(('slot_hidden', 'The installed actor hides this component.'))
        if data['kind'] != 'body':
            if not data.get('attached'):
                problems.append(('slot_attachment', 'The attachment to this body could not be verified.'))
            elif data.get('socket') not in (None, '', 'None'):
                # An actor's socket name alone cannot prove the skeleton anchor or its transform.
                problems.append(('slot_socket', f"The socket {data['socket']} has no verified bone transform."))
        for code, reason in problems:
            self.issue(code, material or default or mesh, f'{form} {shape}, {key} slot {idx}. {reason}')
        confidence = 'unknown' if occurrence.ambiguous or problems else 'verified'
        return Binding(form, shape, occurrence.actor, key, data['kind'], mesh, slot['slot'], idx, default, material, via,
                       slot['sections'], source + slot['proof'], confidence)

    def bindings(self, occurrences, layouts):
        rows = [self.binding(row, slot) for row in occurrences for slot in layouts.get(row.data['mesh'], ())]
        materials, usages = defaultdict(set), defaultdict(set)
        for row in rows:
            materials[row.form, row.mesh, row.slot_index].add(row.material)
            usages[row.form, row.material].add((row.mesh, row.component, row.slot_index))
        for row in rows:
            if len(materials[row.form, row.mesh, row.slot_index]) > 1:
                self.issue('slot_ambiguous', row.material or row.mesh,
                           f'Costume shapes or components disagree on {row.slot}.')
                row = replace(row, confidence='unknown')
            elif row.material and len(usages[row.form, row.material]) > 1:
                self.issue('slot_shared', row.material, 'Several parts use this material in the same form.')
                row = replace(row, confidence='unknown')
            yield row


def _remember_previews(skin_id, revision, previews, bindings):
    for form, (rows, sources) in previews.items():
        jobs.checkpoint()
        bodies = [b for b in bindings if b.form == form and b.kind == 'body']
        marker = next((b for b in bodies if b.confidence == 'verified'), None)
        if not marker or any(row['kind'] != 'body' for row in rows):
            continue
        # The ordinary reader may omit OverrideMaterials. Keep its independent
        # path for any override, even one equal to the mesh default.
        if any(b.via != 'imports' or not b.default or b.material != b.default for b in bodies):
            continue
        if {(r['shape'], r['actor'], r['game_rel']) for r in rows} != {
                (b.shape, b.actor, b.mesh) for b in bodies}:
            continue
        raw = json.dumps(rows, ensure_ascii=False, allow_nan=False).encode()
        packages = tuple(sorted(sources | {path for b in bodies for path in (b.mesh, b.default)}))
        if len(raw) + sum(len(p.encode()) for p in packages) <= 64 * 1024:
            with key_lock('costume-preview-rows'):
                _PREVIEW_ROWS[skin_id, form] = _Preview(revision, marker, packages, raw)
                _PREVIEW_ROWS.move_to_end((skin_id, form))
                while len(_PREVIEW_ROWS) > 8:
                    _PREVIEW_ROWS.popitem(last=False)


def stock_evidence(skin_id, forms) -> Components:
    """Trace requested installed components without consulting project files or preview substitutions."""
    from atelier.handlers.meshstudio import stock_slot_layout
    forms = tuple(forms or ())
    if (not isinstance(skin_id, str) or not re.fullmatch('[0-9]{7}', skin_id)
            or not forms or any(form not in _TABLES for form in forms)):
        raise ValueError('Choose a costume and an installed form.')
    jobs.checkpoint()
    stock = _Stock()
    revision = _reader_identity()
    previews = {} if revision else None
    occurrences = list(stock.occurrences(skin_id, tuple(dict.fromkeys(forms)), previews=previews))
    meshes = sorted({row.data['mesh'] for row in occurrences})
    if len(meshes) > 32:
        stock.issue('component_limit', skin_id, 'More than 32 meshes were found. This review is incomplete.')
    layouts = stock.batch(meshes[:32], 'mesh_layout',
                          lambda path, doc, base: stock_slot_layout(path, base, doc))
    bindings = tuple(stock.bindings(occurrences, layouts))
    jobs.checkpoint()
    if previews and _reader_identity() == revision:
        _remember_previews(skin_id, revision, previews, bindings)
    return Components(bindings, tuple(dict.fromkeys(stock.issues)), tuple(sorted(stock.dependencies)))


def _project_file(base, suffix):
    path = Path(base + suffix)
    if not ordinary_location(path, exact=False, host_root=config.get_import_root()) or (path.exists() and not path.is_file()):
        raise ValueError('The project asset has an unexpected location.')
    return path if path.is_file() else None


def _mesh_change(mesh):
    from atelier.handlers.meshreplace import digest

    for base in dict.fromkeys((config.project_base(mesh), config.project_base_legacy(mesh))):
        if any(_project_file(base, ext) for ext in ('.asset.json', '.graft.json', '.blend.graft.json')):
            return 'An added or modified mesh can change the installed slot assignments.'
        marker = _project_file(base, '.mesh.json')
        saved = json.loads(marker.read_bytes()) if marker else {}
        if marker and saved.get('state') == 'hair-swap':
            return 'A saved hair swap can split or replace the installed sections.'
        if marker and (saved.get('state') != 'original' or saved.get('game_rel') != mesh
                       or saved.get('material_donors') or saved.get('bindings')):
            return 'This project uses a replacement or an unrecognised mesh record.'
        blend = _project_file(base, '.blend')
        if blend and saved.get('original_blend_sha256') != digest(blend):
            return 'The project has an edited Blender model.'
    return None


def _material_change(path):
    from atelier import project_meta
    from atelier.handlers import material

    options = project_meta.get_asset_opts(config.get_import_root(), path)
    if options.get('custom_textures'):
        return 'This material has custom texture assignments.'
    if _project_file(config.project_base(path), '.asset.json'):
        return 'An added material takes the place of this installed material.'
    for base in dict.fromkeys((config.project_base(path), config.project_base_legacy(path))):
        if file := _project_file(base, '.json'):
            doc = json.loads(file.read_bytes())
            if any(doc.get(key) for key in (material._SOURCE_KEY, material._PARENT_KEY, material._DIFFUSE_KEY,
                                            material._MOD_LAYOUT_KEY, material._MOD_TEXTURES_KEY, material._PRIVATE_KEY)):
                return 'This material uses a replacement, a custom parent or linked project textures.'
    return None


def _same_slot(binding, slots):
    # Reject aliases before checking exact spelling. A second occurrence
    # can have another index in the preview and still name the same asset.
    matches = [row for row in slots if row.get('slot_index') == binding.slot_index
               or (row.get('slot_name') or '').casefold() == binding.slot.casefold()
               or (row.get('game_rel') or '').replace('\\', '/').casefold() == binding.material.casefold()]
    if len(matches) != 1:
        return False
    row = matches[0]
    return (type(row.get('slot_index')) is int and row['slot_index'] == binding.slot_index
            and row.get('slot_name') == binding.slot and row.get('mesh_game_rel') == binding.mesh
            and row.get('game_rel') == binding.material and row.get('mapping_via') == 'imports'
            and not any(row.get(k) for k in ('mapping_error', 'material_warning', 'material_set_override',
                                             'shared_slots', 'preview_game_rel', 'preview_hidden', 'hidden',
                                             'preview_ability_weapon', 'hair_swap')))


def _current_winners(stock, paths):
    paths = set(paths)
    assets = [asset for asset in stock.assets if asset.path in paths]
    if len(assets) != len(paths) or {asset.path for asset in assets} != paths:
        return False
    current = _Stock()
    for asset in assets:
        if asset.mount != _MOUNT or asset.ext != '.uasset' or current.indexed(asset.path) != asset.container:
            raise ValueError('The installed package winner changed. Review this costume again.')
    return True


def _cooked_defaults(stock, selected):
    """Reuse only a complete table of indexed defaults for one installed occurrence.

    Keep every slot, including hidden geometry and repeated materials. A selected
    subset, a missing import or an override must use the regular reader instead.
    """
    if not stock or selected.kind != 'body':
        return ()
    rows = [row for row in stock.bindings if row.mesh == selected.mesh]
    if not 0 < len(rows) <= 256:
        return ()
    count = f'{selected.mesh}.uexp:Materials.Num={len(rows)}'
    defaults = []
    for i, row in enumerate(rows):
        if (row.form != selected.form or row.shape != selected.shape or row.actor != selected.actor
                or row.component != selected.component or row.kind != selected.kind
                or type(row.slot_index) is not int or row.slot_index != i or not row.slot
                or not row.default or row.via != 'imports' or row.material != row.default or count not in row.proof):
            return ()
        defaults.append(dict(index=i, slot=row.slot, mi=row.default, via='imports'))
    paths = {selected.actor, selected.mesh, *(row.default for row in rows)}
    return tuple(defaults) if _current_winners(stock, paths) else ()


def project_issues(skin_id, bindings, *, stock: Snapshot | None = None, by_binding=None) -> tuple[Issue, ...]:
    """Recheck only the selected occurrences in the caller's pinned project. Never cache the result."""
    from atelier.handlers import meshstudio, meshvisibility
    issues = []
    meshes, materials, layouts = {}, {}, {}
    recovery = 'Review the project changes or choose a single form.'
    jobs.checkpoint()
    bindings = tuple(bindings)
    if not bindings:
        return (Issue('project_unverified', skin_id, 'No installed material slots were selected.', recovery),)
    if stock is not None:
        from atelier import asset_evidence
        if (not isinstance(stock, Snapshot) or stock.skin_id != skin_id or stock.outcome != 'complete'
                or stock.generation != asset_evidence.generation()
                or any(row.form not in stock.forms or not any(row is item for item in stock.bindings)
                       for row in bindings)):
            return (Issue('project_stale', skin_id, 'The installed slots have changed.', _RETRY),)

    def record_issue(binding, issue):
        # An issue may name the mesh even when only one slot is affected.
        # Keep exact attribution for this request without caching any overlay.
        if by_binding is not None:
            by_binding[binding] = issue
        issues.append(issue)

    for binding in bindings:
        jobs.checkpoint()
        path, mesh = binding.material, binding.mesh
        if (binding.confidence != 'verified' or binding.via != 'imports' or not path
                or binding.default != path or binding.form not in _TABLES):
            record_issue(binding, Issue('project_unverified', path or mesh, 'The installed slot is unverified.', recovery))
            continue
        try:
            if mesh not in meshes:
                meshes[mesh] = _mesh_change(mesh)
            if meshes[mesh]:
                record_issue(binding, Issue('project_mesh', mesh, meshes[mesh], recovery))
                continue
            if path not in materials:
                materials[path] = _material_change(path)
            if materials[path]:
                record_issue(binding, Issue('project_material', path, materials[path], recovery))
                continue
            key = mesh, binding.form, binding.shape
            if key not in layouts:
                record = {'game_rel': mesh}
                if binding.form == 'lobby':
                    record['lobby_shape'] = binding.shape
                # Only this server-side check can pass defaults. Never read
                # them from a preview record supplied by a client.
                kwargs = {'stock_slots': True}
                if defaults := _cooked_defaults(stock, binding):
                    kwargs['cooked_defaults'] = defaults
                with review_components(skin_id, binding.form, stock=stock) if defaults else nullcontext():
                    layouts[key] = (meshvisibility.hidden_sections(mesh),
                                    tuple(meshstudio.material_bindings(skin_id, [record], **kwargs)))
            hidden, slots = layouts[key]
            if any(type(row.get('slot_index')) is not int or row['slot_index'] < 0
                   or not isinstance(row.get('slot_name'), str) or not row['slot_name'].strip() for row in hidden):
                record_issue(binding, Issue('project_visibility', mesh, 'The saved section visibility is unreadable.',
                                    'Review hidden sections and reopen the original model.'))
            elif any(row.get('slot_index') == binding.slot_index for row in hidden):
                record_issue(binding, Issue('project_hidden', mesh, f'{binding.slot} is hidden or its visibility is stale.',
                                    'Show this section and reopen the model.'))
            elif not _same_slot(binding, slots):
                record_issue(binding, Issue('project_slot', path, f'{binding.slot} does not match one visible imported slot.',
                                    'Reopen the original costume and check the selected section.'))
        except (AttributeError, IndexError, KeyError, OSError, RuntimeError, TypeError, ValueError):
            record_issue(binding, Issue('project_unreadable', path, 'The project binding could not be checked.',
                                'Check the project files and reopen the model.'))
    return tuple(dict.fromkeys(issues))
