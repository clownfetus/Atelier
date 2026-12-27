"""Review and publish an independent Texture2D and its exact material link."""
import copy
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from atelier.path_safety import ordinary_location
from atelier import added_assets, asset_evidence, asset_refs, config, jobs, material_owners, project_meta
from atelier.handlers import costume_components, custom_texture, material, meshstudio
from atelier.storage import atomic_json, project_identity

_CHANGED = 'This slot or its source changed after review. Check the private copy again.'


def _digest(path):
    if not path.is_file():
        return None
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _ordinary(path):
    if (not ordinary_location(path, host_root=config.get_import_root())
            or os.path.lexists(path) and (not path.is_file() or path.stat().st_nlink != 1)):
        raise ValueError('Use an ordinary project file without links for this private texture.')
    return path


def _source_file(game_rel, suffix):
    regular = Path(config.project_base(game_rel) + suffix)
    legacy = Path(config.project_base_legacy(game_rel) + suffix)
    if regular != legacy and os.path.lexists(legacy):
        raise ValueError('Move this older flat asset into its costume folder before linking a private texture.')
    return _ordinary(regular)


def _added_owner(marker, path, *, publish):
    """Read added imports before publication and pin all the bytes used for the check."""
    from atelier.handlers import material_pairing

    try:
        marker_hash = _digest(_ordinary(marker))
        kind = added_assets.record(path)['file_type']
        if kind == 'texture':
            return None, ()
        links = ()
        if kind == 'material' and not publish:
            # Export rebases ordinary edits on the cooked package. Its parent
            # and textures need not be the ones in the editable document.
            stamp, links = material_pairing._added_links(path, kind, None)
        else:
            stamp = material_pairing._added_revision(path, kind)
            if not publish:
                slots = meshstudio.cooked_slots(path)
                if any(entry.get('via') != 'imports' or not entry.get('mi') for entry in slots):
                    raise ValueError(_CHANGED)
                links = tuple(entry['mi'] for entry in slots)
        hashes = tuple(_digest(_ordinary(Path(stamp[1] + ext))) for ext in added_assets.PACKAGE_EXTS)
        if stamp != material_pairing._added_revision(path, kind) or marker_hash != _digest(_ordinary(marker)):
            raise ValueError(_CHANGED)
        return (marker_hash, stamp, hashes), links
    except (material_pairing._Blocked, *material_pairing._READ_ERRORS) as error:
        raise ValueError(f'Check the added package and its links for {path} before making this texture private.') from error


def _check_project_owners(owner, target, *, publish=False):
    """Account for imports created by this project after the game was installed."""
    from atelier.handlers.meshgraft import repoints_from
    from atelier.web.browse import project_edits_in_folder

    def check(reference):
        path = (reference or '').replace('\\', '/').split('.')[0].strip('/').casefold()
        path = path.removeprefix('game/marvel/')
        if path in (owner.casefold(), target.casefold()):
            raise ValueError('Another project asset uses this material. Remove its link before making this texture private.')

    def unreadable(error):
        raise ValueError('Could not inspect the other project assets. Check the project folder and try again.') from error

    root = config.get_import_root()
    added = {}
    for folder, dirs, files in os.walk(root, onerror=unreadable):
        jobs.checkpoint()
        dirs[:] = [d for d in dirs if d not in ('.atelier', '.atelier-trash')]
        if any(Path(folder, name).is_symlink() or Path(folder, name).is_junction()
               for name in [*dirs, *files]):
            raise ValueError('Check the linked files and folders in this project before making a private copy.')
        for name in files:
            if name.casefold().endswith('.asset.json'):
                jobs.checkpoint()
                marker = Path(folder, name)
                path = marker.relative_to(root).as_posix()[:-len('.asset.json')]
                revision, links = _added_owner(marker, path, publish=publish)
                if revision is not None:
                    added[path] = revision
                    for reference in links:
                        check(reference)
            elif name.casefold().endswith(('.mesh.json', '.graft.json')):
                record = json.loads(Path(folder, name).read_text('utf-8-sig'))
                for references in (record.get('bindings', {}), record.get('material_donors', {}),
                                   repoints_from(record)):
                    for path in references.values():
                        check(path)
        for path, kind, file, _ in project_edits_in_folder(root, folder, files):
            if kind == 'material' and path != owner:
                document = json.loads(Path(file).read_text('utf-8-sig'))
                check(document.get(material._PARENT_KEY))
                for reference in document.get(material._MOD_TEXTURES_KEY, {}).values():
                    check(reference)
                check((document.get(material._DIFFUSE_KEY) or {}).get('game_rel'))
                for row in document.get('Imports', []):
                    if row.get('ClassName') == 'Package':
                        check(row.get('ObjectName'))
                if document.get('Exports'):
                    check(material._instance_parent(document))
    return added


def _installed_binding(stamp, skin, mesh, owner, index, name):
    """Direct imports cannot see a second costume's soft reference to the actor."""
    store = material_owners.stock(stamp)
    forms = tuple(form for form, table in costume_components._TABLES.items()
                  if table.lower() + '.uasset' in store.lookup)
    unknown = 'The installed costume and slot could not be verified. Refresh the game files and try again.'
    if not store.directory_complete or not forms:
        raise ValueError(unknown)
    stock = asset_evidence.snapshot(skin, forms, generation=asset_evidence.generation())
    for issue in stock.issues:
        if issue.code in ('actor_shared', 'actor_unverified'):
            raise ValueError(f'{issue.reason} {issue.recovery}')
    matches = [row for row in stock.bindings
               if owner.casefold() in (row.material.casefold(), row.default.casefold())
               or row.mesh.casefold() == mesh.casefold() and row.slot_index == index]
    if (stock.outcome != 'complete' or stock.skin_id != skin or stock.forms != forms
            or len(matches) != 1 or material_owners.installation() != stamp):
        raise ValueError(unknown)
    row = matches[0]
    if (row.confidence != 'verified' or not row.proof or row.via != 'imports'
            or row.mesh != mesh or row.material != owner or row.default != owner
            or type(row.slot_index) is not int or row.slot_index != index or row.slot != name):
        raise ValueError(unknown)
    return stock


def _binding(mesh, owner, index, name):
    config.validate_game_rel(mesh)
    config.validate_game_rel(owner)
    match = re.match(r'^Characters/(\d{4})/(\d{7})/', mesh)
    if not match or not material.is_material(owner) or type(index) is not int or index < 0:
        raise ValueError('Select one verified costume mesh and material in Assembly.')
    if any(_source_file(mesh, ext).exists() for ext in ('.blend', '.asset.json', '.graft.json', '.blend.graft.json')):
        raise ValueError('Choose an original body or weapon with an installed material link.')
    marker = _source_file(mesh, '.mesh.json')
    if marker.is_file():
        saved = json.loads(marker.read_bytes())
        if (saved.get('state') != 'original' or saved.get('game_rel') != mesh
                or saved.get('bindings') or saved.get('material_donors')):
            raise ValueError('The mesh already has a replacement. A private link needs an original material slot.')
    slots = list(meshstudio.material_bindings(match[2], [{'game_rel':mesh}], stock_slots=True))
    matches = [s for s in slots if s.get('game_rel') == owner]
    if len(matches) != 1:
        raise ValueError('This material is missing or used by several sections of the mesh.')
    slot = matches[0]
    if (type(slot.get('slot_index')) is not int or slot['slot_index'] != index or not name
            or slot.get('slot_name') != name
            or slot.get('mapping_via') != 'imports' or slot.get('mesh_game_rel') != mesh
            or any(slot.get(key) for key in ('mapping_error', 'shared_slots', 'material_set_override',
                                            'preview_game_rel', 'preview_hidden', 'hidden'))):
        raise ValueError('Select a visible, directly imported material on the original costume.')
    stamp = material_owners.verify(owner, mesh)
    return stamp, _installed_binding(stamp, match[2], mesh, owner, index, name)


def _sources(stamp, stock, mesh, owner, source, *, publish):
    """Check the actual mesh, material and texture even if the visible stamps match."""
    try:
        store = material_owners.stock(stamp)
        if not store.directory_complete or stock.generation != asset_evidence.generation():
            raise ValueError('Refresh the game index before choosing a private texture path.')
        # Revalidate includes the package-store headers, tables, actor chain
        # and consumed packages. It never re-extracts to replace a stale proof.
        if publish and not asset_evidence.revalidate(stock):
            raise ValueError(_CHANGED)
        assets, issues = asset_evidence._read_assets(store, [mesh, owner, source])
        users = asset_evidence.references_many((mesh, owner, source), stock.generation)
        if (issues or len(assets) != 3 or material_owners.installation() != stamp
                or any(asset.mount != 'Marvel/Content/Marvel/' or users[asset.path].outcome != 'complete'
                       for asset in assets)):
            raise ValueError(_CHANGED)
        return {asset.path: dict(asdict(asset), importers=users[asset.path].importers) for asset in assets}
    except (OSError, LookupError, RuntimeError) as error:
        raise ValueError(_CHANGED) from error


def _slot(document, owner, slot, path):
    material._require_material_owner(document, owner)
    record = material.unique_texture_slots(document, owner).get(slot)
    if material.texture_slot_path(record) != path:
        raise ValueError('This slot does not point directly to the selected 2D texture.')
    return record


def _destination(source, mesh, stamp):
    store = material_owners.stock(stamp)
    folder = 'Atelier/Private/' + mesh.split('/')[2]
    stem = asset_refs.suggest_fork_target(source, 'texture')['name']
    for i in range(1, 21):
        name = stem if i == 1 else f'{stem}_{i}'
        target = added_assets.asset_path('texture', folder, name)
        if store.map_conflict(target):
            continue
        try:
            added_assets._available(target)
            custom_texture.check_slot_collision(target, config.get_import_root())
            return target
        except ValueError:
            continue
    raise ValueError('No free name was found in the private texture folder.')


def _project():
    root = config.get_import_root()
    return root, project_identity(root)


def _project_inputs(mesh, owner, source, target):
    """Only independent inputs. Storage checks the actual output revisions."""
    root = config.get_import_root()
    _source_file(owner, '.json')  # A new alias is unsafe even after we move the new document.
    _ordinary(Path(config.project_base('.atelier/project.json')))
    for path, suffixes in ((mesh, ('.blend', '.asset.json', '.graft.json', '.blend.graft.json')),
                           (owner, ('.asset.json',)), (source, ('.asset.json', '.dds')),
                           (target, ('.dds', '.json', '.blend', '.mesh.json'))):
        if any(_source_file(path, suffix).exists() for suffix in suffixes):
            raise ValueError(_CHANGED)
    names = {mesh, owner, source, target}
    options = (project_meta._read_document(root) or {}).get('asset_opts') or {}
    folded = {name.casefold() for name in names}
    if (any(key not in names and key.replace('\\', '/').casefold() in folded for key in options)
            or any(not isinstance(options.get(key, {}), dict) for key in names)):
        raise ValueError(_CHANGED)
    custom_texture.check_slot_collision(target, root)
    return dict(mesh=_digest(_source_file(mesh, '.mesh.json')), png=_digest(_source_file(source, '.png')),
                options={key: options.get(key) for key in names})


def _plan(data):
    project = _project()
    mesh, owner, source = (data.get(key, '') for key in ('mesh', 'material', 'gameRel'))
    name, index, slot = (data.get(key) for key in ('slot', 'slotIndex', 'textureSlot'))
    if not isinstance(slot, str) or not slot or data.get('fileType') != 'texture':
        raise ValueError('Select an exact texture slot in Assembly.')
    config.validate_game_rel(source)
    if any(_source_file(path, '.asset.json').exists() for path in (source, owner)):
        raise ValueError('This slot already uses a project package.')
    jobs.progress('Checking the selected surface…')
    stamp, stock = _binding(mesh, owner, index, name)
    if slot in custom_texture.assignments(owner):
        raise ValueError('This slot already has a custom texture.')
    sources = _sources(stamp, stock, mesh, owner, source, publish=False)
    target = _destination(source, mesh, stamp)
    added = _check_project_owners(owner, target)
    file = _source_file(owner, '.json')
    existing = file.read_bytes() if file.is_file() else None
    original = material.read_indexed_material_document(owner, sources[owner]['container'], sources[owner]['mount'])
    _slot(original, owner, slot, source)
    document = json.loads(existing) if existing is not None else copy.deepcopy(original)
    if any(document.get(key) for key in (material._MOD_LAYOUT_KEY, material._SOURCE_KEY, material._PARENT_KEY)):
        raise ValueError('This material already uses another shader or a replacement.')
    if slot in document.get(material._MOD_TEXTURES_KEY, {}):
        raise ValueError('This slot already has a linked texture.')
    _slot(document, owner, slot, source)
    if _source_file(source, '.dds').exists():
        raise ValueError('The texture uses authored DDS data. Use Safe Fork to preserve that edit separately.')
    inputs = _project_inputs(mesh, owner, source, target)
    png = inputs['png']
    review = dict(mesh=mesh, material=owner, slot=name, slotIndex=index, textureSlot=slot, fileType='texture',
                  gameRel=source, target=target, copy_source='Saved PNG' if png else 'Game original')
    material_before = hashlib.sha256(existing).hexdigest() if existing is not None else None
    if (_project() != project or material_owners.installation() != stamp
            or asset_evidence.generation() != stock.generation):
        raise ValueError(_CHANGED)
    state = (review, asdict(stock), sources, project, material_before, inputs, added)
    review['version'] = asset_evidence._digest(state)

    def before_publish():
        if _project() != project:
            raise ValueError(_CHANGED)

    def verify():
        # Called before the first replacement and again while rollback is possible.
        # Re-read the original inputs without converting assets or re-electing the
        # destination, which now contains our own private package.
        if (_project() != project or material_owners.installation() != stamp
                or _sources(stamp, stock, mesh, owner, source, publish=True) != sources):
            raise ValueError(_CHANGED)
        if _check_project_owners(owner, target, publish=True) != added:
            raise ValueError(_CHANGED)
        if _project_inputs(mesh, owner, source, target) != inputs or _project() != project:
            raise ValueError(_CHANGED)

    return review, document, material_before, png, before_publish, verify


def review(data):
    details, *_ = _plan(data)
    return {'ok': True, 'review': details}


def _verify_link(document, owner, slot, target, work):
    from atelier.handlers.material_rebuild import _decode
    clean = {k:v for k,v in document.items() if not k.startswith('_atelier_')}
    name = owner.rsplit('/', 1)[-1]
    compiled = str(work / 'material' / (name+'.uasset'))
    material._compile_material(clean, str(work/'link.json'), compiled, config.USMAP)
    rebuilt, _ = _decode(compiled, owner, config.USMAP, str(work), material.uat)
    _slot(rebuilt, owner, slot, target)
    if (material._mat_textures(clean) != material._mat_textures(rebuilt)
            or material._instance_parent(clean) != material._instance_parent(rebuilt)):
        raise ValueError('The linked material failed its readback. Nothing was added.')


def create(data):
    details, document, before, png, before_publish, verify = _plan(data)
    if not data.get('version') or details['version'] != data['version']:
        raise ValueError(_CHANGED)
    source, target = details['gameRel'], details['target']
    owner, slot = details['material'], details['textureSlot']
    folder, name = target.rsplit('/', 1)

    def link(work, destination):
        jobs.checkpoint()
        if destination != target:
            raise ValueError(_CHANGED)
        jobs.progress('Reading back the private material link…')
        info = _slot(document, owner, slot, source)
        material.repoint_texture(document, info, dict(game_rel=target, object=name))
        document.setdefault(material._MOD_TEXTURES_KEY, {})[slot] = target
        document.setdefault(material._PRIVATE_KEY, {})[slot] = {
            'mesh':details['mesh'], 'index':details['slotIndex'], 'name':details['slot'],
            'original':source, 'target':target}
        _verify_link(document, owner, slot, target, work)
        path = work / 'linked.json'
        atomic_json(str(path), document, allow_nan=False)
        return [dict(path=owner+'.json', source=str(path), before=before)]

    with tempfile.TemporaryDirectory(prefix='atelier-private-') as directory:
        files = []
        if png:
            image = Path(directory) / 'source.png'
            shutil.copyfile(_source_file(source, '.png'), image)
            if _digest(image) != png:
                raise ValueError(_CHANGED)
            files.append(image)
        asset = added_assets.add('texture', folder, name, source=source, files=files,
                                 prepare_link=link, before_publish=before_publish, verify=verify)
    return {'ok': True, 'asset': asset, 'material': owner, 'slot': slot}


def saved_proof(owner, document, custom, *, publish=False):
    """Check persisted ownership against the selected project and current stock."""
    if any(document.get(key) for key in (material._MOD_LAYOUT_KEY, material._SOURCE_KEY, material._PARENT_KEY)):
        raise ValueError('A replacement cannot confirm a private texture link.')
    links = document.get(material._MOD_TEXTURES_KEY, {})
    proof = {}
    for slot, record in document[material._PRIVATE_KEY].items():
        if slot in custom:
            continue
        target = record['target']
        mesh = record['mesh']
        _slot(document, owner, slot, target)
        source = added_assets.record(target)
        if (target != links.get(slot) or not source or source['file_type'] != 'texture'
                or source.get('source') != record['original']):
            raise ValueError(_CHANGED)
        stamp, stock = _binding(mesh, owner, record['index'], record['name'])
        # The export receipt covers unselected project consumers too. Its
        # publication guard compares revisions without converting packages.
        added = _check_project_owners(owner, target, publish=publish)
        proof[slot] = dict(actor=asset_evidence._digest(asdict(stock)), added=asset_evidence._digest(added),
                           sources=_sources(stamp, stock, mesh, owner, record['original'], publish=publish))
    return proof


def verify_export(owner, document, private, links, custom):
    """Refuse changed owners and recheck the fresh game slot before repointing."""
    if not isinstance(private, dict):
        raise ValueError('Invalid private texture links.')
    for slot, record in private.items():
        if slot in custom:
            continue
        if not isinstance(record, dict) or not record.get('target') or record['target'] != links.get(slot):
            raise ValueError('A private texture link has changed. Check '+slot+' in Assembly.')
        _binding(record['mesh'], owner, record['index'], record['name'])
        _check_project_owners(owner, record['target'])
        _slot(document, owner, slot, record['original'])
