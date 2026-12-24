"""Resolve costume geometry and ordered material overrides from installed actor classes."""

import re
from pathlib import Path
from tempfile import TemporaryDirectory

from atelier.handlers import gallery_scene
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


def gameplay_actors(document):
    """Each sculpt declares its own gameplay ChildActor, independently of the lobby actor."""
    result = {}
    for export in document.get('Exports', ()):
        for hero in (export.get('Table') or {}).get('Data', ()):
            for spec in gallery_scene._properties(hero.get('Value')).get('SkinSpecs', ()):
                skin = gallery_scene._properties(spec.get('Value'))
                raw_id = skin.get('SkinItemID')
                item = re.fullmatch(r'(?:ps)?([0-9]{7})', raw_id, re.I) if isinstance(raw_id, str) else None
                if not item:
                    continue
                # The studio catalogue uses numeric IDs. True colour variants
                # keep a ps-prefixed item ID in the gameplay table.
                item = item[1]
                for shape, sculpt in enumerate(skin.get('SculptSpecs', ())):
                    fields = gallery_scene._properties(sculpt.get('Value'))
                    actor = gallery_scene._game_path(gallery_scene._soft_package(fields.get('ChildActor')))
                    if actor and actor.startswith('Characters/' + item[:4] + '/'):
                        result.setdefault(item, []).append({'actor': actor, 'shape': str(shape)})
    return result


def _package(document, value, class_name):
    if isinstance(value, (dict, list)):
        return gallery_scene._game_path(gallery_scene._soft_package(value))
    entry = gallery_scene._ref(value, document.get('Imports', ()), -1)
    if entry.get('ClassName') == class_name:
        imported = imported_package(document, value)
        return imported[1] if imported else None
    return None


def actor_record(document, actor, lobby=False):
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
        if not (is_body or direct_weapon or class_template):
            continue
        data = {'kind': 'body' if is_body else 'weapon'}
        template = entry.get('TemplateIndex')
        if gallery_scene._ref(template, imports, -1).get('ObjectName') == component:
            package = imported_package(document, template)
            if package:
                data['template'] = package[1]
        authored = [properties[k] for k in _MESH_FIELDS if k in properties]
        if authored:
            meshes = {_package(document, value, 'SkeletalMesh') for value in authored}
            data['mesh'] = next(iter(meshes)) if len(meshes) == 1 else None
        if 'Materials_SoftPtr' in properties:
            data['materials'] = [_package(document, item.get('Value'), 'MaterialInstanceConstant')
                                 for item in properties['Materials_SoftPtr'] or ()]
        for field_name in ('bHiddenInGame', 'bVisible'):
            if field_name in properties:
                data[field_name] = properties[field_name]
        if len(data) > 1:
            components[component] = data
    return {'parent': parent, 'components': components}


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

    effective = {}
    owners = {}
    for owner, record in reversed(chain):
        for key, data in record['components'].items():
            if data.get('template') not in owners.get(key, set()):
                effective[key] = {}
                owners[key] = set()
            effective[key].update(data)
            owners[key].add(owner)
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


def _costume_document(root, skin, path):
    """Mount once for a bounded character batch. Decode only requested, game-referenced packages."""
    from atelier.index import prefix_entries
    from atelier.inflight import key_lock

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

    def build():
        def installed(path):
            entry = packages.get(path.casefold() + '.uasset') if path else None
            return entry[0][:-7] if entry and entry[2].casefold() == 'marvel/content/marvel/' else None

        if lobby:
            skin_index = gallery_scene.installed_skin_index(root)
            source = skin_id
            if (skin_id == '1068003' and not any(key.startswith(skin_id + ':') for key in skin_index)
                    and _GAMEPLAY_TABLE.casefold() in packages):
                # Both Aurora Twilight IDs reference the same installed ChildBP.
                # The Hero Gallery table lists its show actor under the Colour ID.
                gameplay = _installed_gameplay_actors(root, skin_id)
                if ((forms := gameplay.get(skin_id)) and forms == gameplay.get('1068005')
                        and all(installed(form['actor']) for form in forms)):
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

        result = []
        for form in actors:
            actor = installed(form['actor'])
            if actor:
                for row in _effective_components(actor, read, installed, skin_id[:4]):
                    result.append({**row, 'shape': form['shape'], 'actor': actor})
        return result

    # Older lobby records may have cached no components for a colour row.
    version = 6 if lobby else (5 if skin_id.startswith(('1037', '1022')) else 3)
    return gallery_scene._cached(root, f'costume-components-v{version}:{mode}:{skin_id}', build)
