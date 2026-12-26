"""Review and publish an independent Texture2D and its exact material link."""
import copy
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import re

from atelier import added_assets, asset_evidence, asset_refs, config, jobs, material_owners
from atelier.handlers import custom_texture, material, meshstudio
from atelier.storage import atomic_json

_CHANGED = 'This slot or its source changed after review. Check the private copy again.'


def _digest(path):
    if not path.is_file():
        return None
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _source_file(game_rel, suffix):
    regular = Path(config.project_base(game_rel) + suffix)
    legacy = Path(config.project_base_legacy(game_rel) + suffix)
    if regular != legacy and os.path.lexists(legacy):
        raise ValueError('Move this older flat asset into its costume folder before linking a private texture.')
    if regular.resolve() != regular or (os.path.lexists(regular) and
                                        (not regular.is_file() or regular.stat().st_nlink != 1)):
        raise ValueError('Use an ordinary project file without links for this private texture.')
    return regular


def _check_project_owners(owner, target=None):
    """Account for imports created by this project after the game was installed."""
    from atelier.handlers.meshgraft import repoints_from
    from atelier.web.browse import project_edits_in_folder

    def check(reference):
        path = (reference or '').replace('\\', '/').split('.')[0].strip('/').casefold()
        path = path.removeprefix('game/marvel/')
        if path == owner.casefold() or (target and path == target.casefold()):
            raise ValueError('Another project asset uses this material. Remove its link before making this texture private.')

    def unreadable(error):
        raise ValueError('Could not inspect the other project assets. Check the project folder and try again.') from error

    root = config.get_import_root()
    for folder, dirs, files in os.walk(root, onerror=unreadable):
        jobs.checkpoint()
        dirs[:] = [d for d in dirs if d not in ('.atelier', '.atelier-trash')]
        if any(Path(folder, name).is_symlink() or Path(folder, name).is_junction()
               for name in [*dirs, *files]):
            raise ValueError('Check the linked files and folders in this project before making a private copy.')
        for name in files:
            if name.endswith(('.mesh.json', '.graft.json')):
                record = json.loads(Path(folder, name).read_text('utf-8-sig'))
                for references in (record.get('bindings', {}), record.get('material_donors', {}),
                                   repoints_from(record)):
                    for path in references.values():
                        check(path)
        for path, kind, file, _ in project_edits_in_folder(root, folder, files):
            if kind == 'material' and path != owner:
                document = json.loads(Path(file).read_text('utf-8-sig'))
                check(document.get(material._PARENT_KEY))
                if target:
                    for reference in document.get(material._MOD_TEXTURES_KEY, {}).values():
                        check(reference)
                    check((document.get(material._DIFFUSE_KEY) or {}).get('game_rel'))
                    for row in document.get('Imports', []):
                        if row.get('ClassName') == 'Package':
                            check(row.get('ObjectName'))
                if document.get('Exports'):
                    check(material._instance_parent(document))
            if kind == 'mesh' and added_assets.recorded_file_type(path):
                for entry in meshstudio.cooked_slots(path):
                    if entry.get('via') != 'imports':
                        raise ValueError('An added mesh has unresolved material links. Check it before making this texture private.')
                    check(entry.get('mi'))


def _binding(mesh, owner, index, name, *, target=None):
    config.validate_game_rel(mesh)
    config.validate_game_rel(owner)
    match = re.match(r'^Characters/(\d{4})/(\d{7})/', mesh)
    if not match or not material.is_material(owner) or type(index) is not int or index < 0:
        raise ValueError('Select one verified costume mesh and material in Assembly.')
    if any(_source_file(mesh, ext).exists() for ext in ('.blend', '.asset.json', '.graft.json')):
        raise ValueError('Choose an original body or weapon with an installed material link.')
    marker = _source_file(mesh, '.mesh.json')
    if marker.is_file() and json.loads(marker.read_text('utf-8')).get('state') != 'original':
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
    _check_project_owners(owner, target)
    return material_owners.verify(owner, mesh)


def _sources(stamp, mesh, owner, source, *, publish):
    """Check the actual mesh, material and texture even if the visible stamps match."""
    try:
        store = material_owners.stock(stamp)
        if not store.directory_complete:
            raise ValueError('Refresh the game index before choosing a private texture path.')
        if publish and not store.unchanged():
            asset_evidence.invalidate()
            raise ValueError(_CHANGED)
        assets, issues = asset_evidence._read_assets(store, [mesh, owner, source])
        users = asset_evidence.references_many((mesh, owner, source), asset_evidence.generation())
        if (issues or len(assets) != 3 or material_owners.installation() != stamp
                or any(asset.mount != 'Marvel/Content/Marvel/' or users[asset.path].outcome != 'complete'
                       for asset in assets)):
            raise ValueError(_CHANGED)
        return {asset.path: dict(asdict(asset), importers=users[asset.path].importers) for asset in assets}
    except (OSError, LookupError, RuntimeError) as error:
        raise ValueError(_CHANGED) from error


def _slot(document, owner, slot, path):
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


def _plan(data, *, publish=False):
    mesh, owner, source = (data.get(key, '') for key in ('mesh', 'material', 'gameRel'))
    name, index, slot = (data.get(key) for key in ('slot', 'slotIndex', 'textureSlot'))
    if not isinstance(slot, str) or not slot or data.get('fileType') != 'texture':
        raise ValueError('Select an exact texture slot in Assembly.')
    config.validate_game_rel(source)
    if any(added_assets.recorded_file_type(path) for path in (source, owner)):
        raise ValueError('This slot already uses a project package.')
    jobs.progress('Checking the selected surface…')
    stamp = _binding(mesh, owner, index, name)
    if slot in custom_texture.assignments(owner):
        raise ValueError('This slot already has a custom texture.')
    sources = _sources(stamp, mesh, owner, source, publish=publish)
    file = _source_file(owner, '.json')
    existing = file.read_bytes() if file.is_file() else None
    # At commit the hashes bind both documents. Do not launch another native
    # conversion under the project transaction.
    document = None
    if not publish:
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
    image = _source_file(source, '.png')
    target = _destination(source, mesh, stamp)
    review = dict(mesh=mesh, material=owner, slot=name, slotIndex=index, textureSlot=slot, fileType='texture',
                  gameRel=source, target=target, copy_source='Saved PNG' if image.is_file() else 'Game original')
    material_before = hashlib.sha256(existing).hexdigest() if existing is not None else None
    state = (review, asset_evidence.generation(), sources, os.path.realpath(config.get_import_root()),
             material_before, _digest(image))
    review['version'] = hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()
    return review, document, material_before, image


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
    details, document, before, image = _plan(data)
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

    def verify():
        if _plan(data, publish=True)[0]['version'] != details['version']:
            raise ValueError(_CHANGED)

    asset = added_assets.add('texture', folder, name, source=source, files=[image] if image.is_file() else [],
                             prepare_link=link, before_publish=verify)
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
        stamp = _binding(mesh, owner, record['index'], record['name'], target=target)
        proof[slot] = _sources(stamp, mesh, owner, record['original'], publish=publish)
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
        _binding(record['mesh'], owner, record['index'], record['name'], target=record['target'])
        _slot(document, owner, slot, record['original'])
