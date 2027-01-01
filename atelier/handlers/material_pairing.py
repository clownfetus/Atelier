# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Pair a material by installed surface and exact authored inputs.

Only the stock reader attests to actors, slots and sections. A project or model
selection can veto that evidence, never supply it. The pure decision below is
shared by editor discovery, proposed changes, publication and Review mod.
"""
from collections import OrderedDict
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import stat
import tempfile
import threading
from time import monotonic

from atelier.path_safety import ordinary_location
from atelier import asset_evidence, config, jobs, material_owners, project_meta
from atelier.asset_records import Binding, MaterialInput, PairContext, PairDecision, Snapshot
from atelier.handlers import costume_components, costume_textures, material, material_rebuild
from atelier.inflight import key_lock
from atelier.unreal_refs import imported_package

_FORMS = ('gameplay', 'lobby')
_MOUNT = 'Marvel/Content/Marvel/'
_MASTER = 'Characters/Common/Materials/M_Common_Body'
_TINT = ('vector', 'BaseTint', 'GlobalParameter', -1)
_SEPARATE = 'Check where this file is used or inspect the Lobby material separately.'
_REFRESH = 'Refresh the game index and check both forms again.'


def _costume(path):
    parts = config.validate_game_rel(path)
    if ('\\' not in path and len(parts) >= 4 and parts[0] == 'Characters'
            and re.fullmatch('[0-9]{7}', parts[2]) and parts[1] == parts[2][:4]):
        return parts[2]
    return None


def eligible(game_rel):
    """Cheap discovery filter only. Never infer a destination from the path."""
    try:
        parts = game_rel.split('/')
        return bool(_costume(game_rel) and {'Material', 'Materials'}.intersection(parts[3:-1])
                    and parts[-1].startswith('MI_') and '.' not in parts[-1]
                    and all(p.casefold() != 'lobby' for p in parts))
    except (AttributeError, ValueError):
        return False


class _Blocked(Exception):
    def __init__(self, code, reason, recovery=_SEPARATE, target=None):
        self.decision = PairDecision('block', code, reason, target, recovery)


def _package(stock, path):
    """Require a single exact main-content winner and a current reverse record."""
    assets = [a for a in stock.assets if a.path.casefold() == path.casefold()]
    refs = [r for r in stock.references if r.path.casefold() == path.casefold()]
    if len(assets) != 1 or len(refs) != 1:
        raise _Blocked('package', 'A required package or its users could not be identified.', _REFRESH)
    asset, ref = assets[0], refs[0]
    config.validate_game_rel(path)
    if (asset.path != path or asset.mount != _MOUNT or asset.ext != '.uasset' or '\\' in path
            or len(config.validate_game_rel(asset.container)) != 1 or not asset.container.lower().endswith('.utoc')
            or not re.fullmatch('[0-9a-f]{64}', asset.digest) or not re.fullmatch('[0-9a-f]{16}', asset.package_id)
            or any(a is not asset and a.package_id == asset.package_id for a in stock.assets)):
        raise _Blocked('identity', 'The installed package identity is uncertain.', _REFRESH)
    if (ref.path != path or ref.generation != stock.generation or ref.outcome != 'complete' or ref.issues
            or any(i.path.casefold() == path.casefold() for i in stock.issues)):
        raise _Blocked('references', 'The installed package or its users could not be verified.', _REFRESH)
    return asset, ref.importers


def _visible(stock, row):
    """One named, visible imported body slot with unambiguous LOD use."""
    if (row.confidence != 'verified' or not row.proof or row.via != 'imports'
            or row.kind != 'body' or row.component != ('Mesh' if row.form == 'gameplay' else 'Mesh1')
            or not row.shape or not row.slot or row.slot.casefold() == 'none'
            or type(row.slot_index) is not int or row.slot_index < 0 or row.material != row.default
            or any(_costume(p) != stock.skin_id for p in (row.actor, row.mesh, row.material))):
        raise _Blocked('binding', 'The installed actor, material or visible slot is unverified.')
    levels = set()
    for lod, section, original, effective in row.sections:
        if (lod in levels or effective != row.slot_index
                or any(type(i) is not int or i < 0 for i in (lod, section, original, effective))):
            raise _Blocked('section', 'The same slot does not identify a unique surface at each detail level.')
        levels.add(lod)
    if 0 not in levels:
        raise _Blocked('section', 'The original surface has no visible section.')
    for other in stock.bindings:
        if other is row:
            continue
        if row.material.casefold() in (other.default.casefold(), other.material.casefold()):
            raise _Blocked('uses', 'More than one surface uses this material.')
        if other.mesh.casefold() == row.mesh.casefold() and (
                other.slot_index == row.slot_index or other.slot.casefold() == row.slot.casefold()
                or {s[:2] for s in row.sections}.intersection(s[:2] for s in other.sections)):
            raise _Blocked('ambiguous', 'The installed slot or its geometry is shared between parts.')


def _surface(stock, source, context):
    for issue in stock.issues:
        if issue.code in ('actor_shared', 'actor_unverified'):
            reason = issue.reason if issue.path in issue.reason else f'{issue.path} · {issue.reason}'
            raise _Blocked(issue.code, reason, issue.recovery)
    if (stock.outcome != 'complete' or sorted(stock.forms) != list(_FORMS)
            or not re.fullmatch('[0-9a-f]{64}', stock.generation)
            or any(i.code.startswith(('actor_', 'component_', 'form_', 'table_')) for i in stock.issues)):
        raise _Blocked('incomplete', 'Both installed forms could not be checked.', _REFRESH)
    if not eligible(source) or _costume(source) != stock.skin_id:
        raise _Blocked('source', 'Choose a Gameplay material from this costume.')
    if context.issues:
        error = context.issues[0]
        raise _Blocked(error.code, error.reason, error.recovery)
    sources = [r for r in stock.bindings if r.form == 'gameplay' and r.material == source]
    if len(sources) != 1:
        raise _Blocked('source', 'This material does not identify one installed Gameplay surface.')
    a = sources[0]
    if ((context.mesh and context.mesh != a.mesh) or (context.shape and context.shape != a.shape)
            or (context.slot_index is not None and (type(context.slot_index) is not int
                                                    or context.slot_index != a.slot_index))):
        raise _Blocked('selection', 'The selected section no longer matches this Gameplay material.',
                       'Select the visible section again.')
    # Slot numbers and section numbers can change across forms. The named
    # surface is only a candidate until *both* occurrences pass every check.
    targets = [r for r in stock.bindings if r.form == 'lobby' and r.kind == a.kind
               and r.slot == a.slot and r.mesh.removesuffix('_Lobby') == a.mesh and r.shape == a.shape]
    if len(targets) != 1:
        raise _Blocked('counterpart', 'There is no unique Lobby surface with this slot and shape.')
    b = targets[0]
    if a.material == b.material:
        raise _Blocked('shared', 'Both forms use one material.',
                       'Check the shared material before saving once.')
    if len({p.casefold() for r in (a, b) for p in (r.mesh, r.actor, r.material)}) != 6:
        raise _Blocked('alias', 'The two forms do not identify distinct packages.')
    for row in (a, b):
        _visible(stock, row)
        _package(stock, row.actor)
        _, users = _package(stock, row.material)
        _, mesh_users = _package(stock, row.mesh)
        if users != (row.mesh,) or any(_costume(p) != stock.skin_id for p in mesh_users):
            raise _Blocked('users', 'Another or unknown package may use the material or its mesh.',
                           'Check the affected users before editing one form.')
    return a, b


def resolve_pair(snapshot: Snapshot, source: str, context: PairContext, changed_keys) -> PairDecision:
    """No I/O or project reads. An allowed result alone is never a write ticket."""
    try:
        a, b = _surface(snapshot, source, context)
        for row in (a, b):
            owners = [p for p in context.owners if p[0].casefold() == row.material.casefold()]
            if owners != [(row.material, row.mesh)]:
                raise _Blocked('ownership', 'The material or mesh has unverified users.', _REFRESH)
        inputs = []
        for row in (a, b):
            records = [i for i in context.inputs if i.path.casefold() == row.material.casefold()]
            if len(records) != 1 or records[0].path != row.material or not records[0].proof:
                raise _Blocked('input', 'An original material could not be verified.', _REFRESH)
            inputs.append(records[0])
        left, right = inputs
        if left.master != _MASTER or right.master != _MASTER:
            raise _Blocked('master', 'The surfaces match, but their shader inputs cannot be transferred.',
                           target=b.material)
        if not left.base_colour or left.base_colour != right.base_colour:
            raise _Blocked('texture', 'The surfaces do not have the same verified BaseColor texture.',
                           target=b.material)
        names = {a.material.casefold(), b.material.casefold()}
        for path in (_MASTER, left.base_colour):
            _, users = _package(snapshot, path)
            if (a.material not in users or b.material not in users
                    or sum(user.casefold() in names for user in users) != 2):
                raise _Blocked('inputs', 'The installed imports do not confirm the material inputs.', _REFRESH)
        for record in inputs:
            if [key for key in record.parameters if key[1].casefold() == 'basetint'] != [_TINT]:
                raise _Blocked('parameter', 'BaseTint is missing, repeated or assigned to a different layer.',
                               target=b.material)
        if any(key != _TINT for key in changed_keys):
            raise _Blocked('unsupported', 'Only the RGB channels of BaseTint can be verified for both forms.',
                           target=b.material)
        return PairDecision('allow', 'verified', 'Both forms use the same named surface and BaseTint inputs.',
                            b.material)
    except _Blocked as error:
        return error.decision
    except (AttributeError, IndexError, TypeError, ValueError):
        return PairDecision('block', 'invalid', 'The surface evidence is incomplete.', recovery=_REFRESH)


# Only pristine, exact material documents enter this bounded memory cache.
# Drafts live in short-lived project-scoped reviews, never in the stock cache.
_DOCUMENT_LIMIT = 4 << 20
_REVISION_LIMIT = 8 << 20
_STALE = 'The material review has changed or expired. Check the Lobby material again.'
_INVALID = 'The material or its project links could not be verified.'
_READ_ERRORS = (AttributeError, IndexError, KeyError, OSError, OverflowError, RuntimeError, TypeError, ValueError)
_lock = threading.RLock()
_epoch = 0
_documents = OrderedDict()
_openings = OrderedDict()
_reviews = {}


def invalidate():
    global _epoch
    with _lock:
        _epoch += 1
        _documents.clear()
        _openings.clear()
        _reviews.clear()


def _encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(',', ':')).encode()


def _original(stock, path, epoch):
    asset, _ = _package(stock, path)
    key = (stock.generation, asset)
    with key_lock('pair-material', *key):
        with _lock:
            if epoch != _epoch:
                raise _Blocked('stale', _STALE, _REFRESH)
            if key in _documents:
                _documents.move_to_end(key)
                return _documents[key]
        jobs.checkpoint()
        data = material.read_indexed_material_document(path, asset.container, asset.mount)
        raw = _encode(data)
        if len(raw) > _DOCUMENT_LIMIT:
            raise _Blocked('size', 'This material is too large for paired review.')
        _inputs(path, data, stock=stock)
        jobs.checkpoint()
        with _lock:
            if epoch != _epoch:
                raise _Blocked('stale', _STALE, _REFRESH)
            _documents[key] = raw
            while len(_documents) > 32 or sum(map(len, _documents.values())) > 16 << 20:
                _documents.popitem(last=False)
        return raw


def _corroborate(stock, identity, values):
    """An isolated conversion can retain only the outer package of a parent.

    Require agreement with a second reader which resolves the object across
    containers. Never fall back to decoding the same isolated package again.
    """
    _, parents = _package(stock, identity.master)
    native = material._import_parameters(identity.path, original=True) or {}
    surface = native.get('surface') or {}
    if (identity.path not in parents or surface.get('parent_path') != identity.master
            or surface.get('parent') != identity.master.rsplit('/', 1)[-1]):
        raise _Blocked('parent', 'The installed reader could not confirm the exact shader parent.', _REFRESH)
    if identity.master == _MASTER:
        tint = [row['rgba'] for row in native.get('colors', ()) if row['name'].casefold() == 'basetint']
        if (not identity.base_colour or native.get('textures', {}).get('BaseColor') != identity.base_colour
                or native.get('texture_classes', {}).get('BaseColor') != 'Texture2D'
                or _TINT not in values or tint != [[round(channel, 5) for channel in values[_TINT]]]):
            raise _Blocked('inputs', 'The installed readers disagree about BaseTint or BaseColor.', _REFRESH)


def _authored_identity(entry):
    # Ordinary rebuilds can infer defaults for older layouts. A paired
    # change needs a complete authored identity on both materials.
    info = material_rebuild._field(entry['Value'], 'ParameterInfo')
    if not info or info.get('IsZero'):
        return False
    for name in ('Name', 'Association', 'Index'):
        field = material_rebuild._field(info['Value'], name)
        if not field or field.get('IsZero'):
            return False
    return True


@dataclass(frozen=True)
class _MaterialFacts:
    identity: MaterialInput
    flags: bytes
    links: tuple
    values: dict
    placeholder: bool

    def accepts(self, saved):
        # An isolated original can lack an object name only when a second
        # installed reader verified the matching object. A saved placeholder
        # cannot introduce that exception to an explicitly typed original.
        return (self.identity == saved.identity and self.flags == saved.flags and self.links == saved.links
                and (self.placeholder or not saved.placeholder))


def _inputs(path, document, *, stock=None):
    """Accept only direct, exact object links. Inherited graphs need their own rule."""
    _, export = material_rebuild._validated(document, path, config.USMAP)
    folder = document.get('FolderName')
    if (export is not document['Exports'][0]
            or folder and folder.startswith('/') and folder != '/Game/Marvel/' + path):
        raise ValueError(_INVALID)
    props = export['Data']
    parent = material_rebuild._field(props, 'Parent')
    index = (parent or {}).get('Value')
    link = imported_package(document, index)
    if not link or parent.get('IsZero'):
        raise ValueError(_INVALID)
    package, master = link
    imports = document['Imports']
    entry = imports[-index-1]
    placeholder = (entry.get('ClassName') == 'Object' and entry.get('ObjectName') == 'Export_0'
                   and entry.get('ClassPackage') == '/Script/CoreUObject')
    direct = entry.get('ClassName') == 'Material' and entry.get('ObjectName') == master.split('/')[-1]
    if (package.get('ClassName') != 'Package' or package.get('OuterIndex') != 0
            or not (direct or placeholder)
            or imports[-entry['OuterIndex']-1] is not package):
        raise _Blocked('parent', 'The installed material has no verified direct shader parent.')
    values = material_rebuild.parameter_values(export)
    if _TINT in values:
        entry, node, _ = material_rebuild._matches(export, (_TINT,), _INVALID)[_TINT]
        if not material_rebuild.editable_colour(entry, node) or not _authored_identity(entry):
            raise _Blocked('parameter', 'BaseTint has no editable authored colour.')
    slots = material.unique_texture_slots(document, path)
    array = material_rebuild._field(props, 'TextureParameterValues')
    base = slots.get('BaseColor')
    texture = ''
    if base:
        if (array.get('IsZero') or base['entry'].get('IsZero') or base['value'].get('IsZero')
                or not _authored_identity(base['entry'])
                or material_rebuild._parameter_key('texture', base['entry']['Value'])
                != ('texture', 'BaseColor', 'GlobalParameter', -1)
                or material_rebuild._field(base['entry']['Value'], 'ParameterValue') is not base['value']
                or not (texture := material.texture_slot_path(base))
                or imports[-base['import']['OuterIndex']-1] is not base['package']):
            raise _Blocked('texture_slot', 'BaseColor does not identify one global texture import.')
    flags = _encode([material_rebuild._field(props, key) for key in (
        'BasePropertyOverrides', 'StaticParametersRuntime', 'StaticParameters', 'bHasStaticPermutationResource')])
    identity = MaterialInput(path, master, texture, tuple(sorted(values)),
                             ('Exports[0].Parent', 'Exports[0].TextureParameterValues',
                              'Exports[0].VectorParameterValues'))
    if stock is not None and placeholder:
        _corroborate(stock, identity, values)
    links = tuple(sorted((name, slot['game_rel']) for name, slot in slots.items()))
    return _MaterialFacts(identity, flags, links, values, placeholder)


def _file(path, *, document=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not ordinary_location(path, host_root=config.get_import_root())
            or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise _Blocked('alias', 'A project file has another name or an unexpected location.')
    if path.suffix.casefold() == '.json':
        if info.st_size > _REVISION_LIMIT:
            raise _Blocked('size', 'A project document is too large for paired review.')
        with path.open('rb') as stream:
            raw = stream.read(_REVISION_LIMIT + 1)
        if len(raw) > _REVISION_LIMIT:
            raise _Blocked('size', 'A project document is too large for paired review.')
        return json.loads(raw) if document else sha256(raw).digest()
    # Track models and added packages even if a writer restores the mtime.
    from atelier import index
    stamp = index.file_stamp(path, info)
    if stamp[2] is not None:
        return stamp
    from atelier.handlers.meshreplace import digest
    return stamp, digest(path)


def _added_revision(path, kind):
    """Pin the project package, never an extracted same-named stock asset."""
    from atelier import added_assets
    base = added_assets.source_base(path)
    if not base:
        raise ValueError(_INVALID)
    files = tuple(_file(Path(base + suffix)) for suffix in added_assets.PACKAGE_EXTS)
    if files[0] is None:
        raise ValueError(_INVALID)
    return kind, base, files


def _package_links(document):
    for i, entry in enumerate(document['Imports'], 1):
        if entry['ClassName'] == 'Package':
            yield entry['ObjectName']
        elif entry['ClassName'] in ('MaterialInstanceConstant', 'Material', 'MaterialInterface'):
            link = imported_package(document, -i)
            if not link:
                raise ValueError(_INVALID)
            yield link[1]


def _added_links(path, kind, reviewed):
    from atelier import added_assets
    stamp = _added_revision(path, kind)
    if reviewed is not None:
        receipt = reviewed.get(path)
        if not receipt or receipt[0] != stamp:
            raise ValueError(_STALE)
        # The package still has the same imports. Recheck its relevant
        # targets without decoding it inside the publication guard.
        return receipt
    with tempfile.TemporaryDirectory(prefix='atelier-pair-imports-') as folder:
        document = added_assets._read_package(stamp[1], folder)
        added_assets._export(document, path.rsplit('/', 1)[-1], kind)
        links = tuple(_package_links(document))
    if stamp != _added_revision(path, kind):
        raise ValueError(_STALE)
    return stamp, links


def _project_use_error(path):
    return _Blocked('project_users', f'Another project asset uses {path}.',
                    'Check the linked assets in Review mod before editing either form.')


def _project_users(rows, *, reviewed=None, consumers=None):
    """Check for extra consumers on discovery and publication, never while typing.

    Re-read project links so new uses matter but unrelated edits do not.
    Changed or new added packages need review outside the write transaction.
    """
    root = Path(config.get_import_root())
    wanted = {row.material.casefold(): row.material for row in rows}
    added = {}

    def check(link):
        if not link:
            return
        package = link.strip().replace('\\', '/').casefold().removeprefix('/game/marvel/')
        folder, sep, name = package.rpartition('/')
        if match := wanted.get(folder + sep + name.partition('.')[0]):
            if consumers is None:
                raise _project_use_error(match)
            consumers.add(match)
            return match

    def unreadable(error):
        raise error

    try:
        for folder, dirs, files in os.walk(root, onerror=unreadable):
            jobs.checkpoint()
            dirs[:] = [d for d in dirs if d not in ('.atelier', '.atelier-trash')]
            if any(Path(folder, d).is_symlink() or Path(folder, d).is_junction() for d in dirs):
                raise ValueError(_INVALID)
            extra_materials = set()
            for name in files:
                if not name.casefold().endswith('.asset.json'):
                    continue
                jobs.checkpoint()
                marker = Path(folder, name)
                kind = _file(marker, document=True)['file_type']
                if kind in ('mesh', 'material'):
                    path = marker.relative_to(root).as_posix()[:-len('.asset.json')]
                    stamp, links = _added_links(path, kind, reviewed)
                    relevant = {target for link in links if (target := check(link))}
                    added[path] = stamp, tuple(sorted(relevant))
                    if kind == 'material':
                        extra_materials.add(name.casefold().removesuffix('.asset.json') + '.json')
            for name in files:
                lower = name.casefold()
                if not lower.endswith('.json') or lower.endswith(('.asset.json', '.audio.json', '.blend.mat.json')):
                    continue
                jobs.checkpoint()
                if lower.endswith(('.mesh.json', '.graft.json')):
                    from atelier.handlers import meshtextures
                    record = _file(Path(folder, name), document=True)
                    # Review mod reads mesh links and graft repoints. The
                    # private texture check considers both on either file.
                    bundled, external = meshtextures.export_links(record, record)
                    for link in (*bundled, *external):
                        check(link)
                elif lower.startswith('mi_') or lower in extra_materials:
                    saved = _file(Path(folder, name), document=True)
                    check(saved.get(material._PARENT_KEY))
                    check(saved.get(material._SOURCE_KEY))
                    if saved.get('Exports'):
                        check(material._instance_parent(saved))
                    if saved.get(material._MOD_LAYOUT_KEY):
                        for link in _package_links(saved):
                            check(link)
    except _READ_ERRORS as error:
        raise _Blocked('project_unreadable', 'The other project assets could not be checked.',
                       'Check the saved mesh and material links, then review both forms again.') from error
    return added


def _revision(rows, *, published=None):
    """Fingerprint both spellings, including absent fallbacks and project overrides."""
    root = Path(config.get_import_root())
    info = root.stat()
    paths, names = set(), set()
    for row in rows:
        jobs.checkpoint()
        for path, suffixes in ((row.material, ('.json', '.asset.json')),
                               (row.mesh, ('.mesh.json', '.asset.json', '.graft.json', '.blend.graft.json', '.blend'))):
            names.add(path)
            for stem in (path, path.rsplit('/', 1)[-1]):
                paths.update(stem + ext for ext in suffixes)
    # Resolve each parent once. Repeatedly resolving every absent file in
    # the same tree is expensive on Windows, particularly while typing.
    dirs = {'': root}
    files = {}
    paths.add('.atelier/project.json')
    for relative in sorted(paths):
        config.validate_game_rel(relative)
        folder, _, name = relative.rpartition('/')
        if folder not in dirs:
            directory = Path(config.project_base(folder))
            if not ordinary_location(directory, host_root=root):
                raise _Blocked('alias', 'A project folder has an unexpected location.')
            dirs[folder] = directory
        # Once storage has placed our files it checks their new identities
        # itself. Compare every other path, including the unused layout and
        # an unchanged Lobby document, against the original review.
        files[relative] = (published[relative] if published and relative in published
                           else _file(dirs[folder] / name))
    # Only relevant settings are part of this review. Project navigation
    # and unrelated tray choices are allowed to change independently.
    del files['.atelier/project.json']
    # Basename ownership can change even when the flat file's bytes do not.
    fallbacks = tuple(config.project_base_legacy(p) for p in sorted(names)
                      if files.get(p.rsplit('/', 1)[-1] + '.json') is not None)
    options = (project_meta._read_document(str(root)) or {}).get('asset_opts') or {}
    relevant = {p.casefold() for p in names}
    if any(p not in names and p.replace('\\', '/').casefold() in relevant for p in options):
        raise _Blocked('alias', 'A material or mesh setting uses a different path spelling.',
                       'Check the project settings and reopen the original costume.')
    if any(not isinstance(options.get(p, {}), dict) for p in names):
        raise _Blocked('metadata', 'A material or mesh setting could not be verified.')
    # Another request may rebuild identical stock after a reader replacement.
    # The old editor's one-use permission still belongs to its opening inputs.
    return (str(root), info.st_dev, info.st_ino, files, fallbacks, asset_evidence.draft_revision(),
            _encode({p: options.get(p) for p in sorted(names)}))


def _changes(rows, originals):
    changes = []
    for row, raw in zip(rows, originals):
        try:
            change = material._material_change(row.material, original=raw)
        except material._AmbiguousMaterial as error:
            raise _Blocked('ambiguous_edit', str(error),
                           'Keep one saved copy for each material, then reopen it.') from error
        if '/' not in change['path']:
            if (change['data'].get('FolderName') != '/Game/Marvel/' + row.material or
                    sum(r.material.rsplit('/', 1)[-1].casefold() == row.material.rsplit('/', 1)[-1].casefold()
                        for r in rows) != 1):
                raise _Blocked('legacy', 'The older flat file does not identify one material.')
        changes.append(change)
    if changes[0]['path'].casefold() == changes[1]['path'].casefold():
        raise _Blocked('alias', 'Both materials use the same project file.')
    return changes


def _selection(source, selection):
    if not eligible(source):
        raise _Blocked('source', 'Only a Gameplay material can be paired.')
    if selection is None:
        return PairContext((), ())
    if (not isinstance(selection, dict) or selection.keys() - {'skin_id', 'mesh', 'slot_index', 'shape'}
            or selection.get('skin_id') != _costume(source) or type(selection.get('slot_index')) is not int
            or not isinstance(selection.get('mesh'), str) or not selection['mesh']
            or not isinstance(selection.get('shape', ''), str)):
        raise _Blocked('selection', 'Choose an exact visible Gameplay surface and try again.')
    return PairContext((), (), selection['mesh'], selection.get('shape', ''), selection['slot_index'])


def _ownership_error():
    return _Blocked('ownership', 'The material or its mesh has unverified users.', _REFRESH)


def _verified_owners(rows):
    owners = []
    for row in rows:
        jobs.checkpoint()
        try:
            if not material_owners.verify(row.material, row.mesh):
                raise ValueError(_INVALID)
        except ValueError as error:
            raise _ownership_error() from error
        owners.append((row.material, row.mesh))
    return tuple(owners)


def _authority(stock, rows, hint, inputs=()):
    issues = costume_components.project_issues(stock.skin_id, rows, stock=stock)
    owners = () if issues else _verified_owners(rows)
    return PairContext(inputs, owners, hint.mesh, hint.shape, hint.slot_index, issues)


@dataclass(frozen=True)
class _Proof:
    epoch: int
    stock: Snapshot
    hint: PairContext
    context: PairContext
    rows: tuple[Binding, Binding]
    originals: tuple[bytes, bytes]
    revision: tuple
    added_packages: dict
    gameplay: dict
    lobby: dict
    stock_lobby: dict
    lobby_intensity: float | None


def _matches_coverage(binding, cell):
    return (binding.mesh == cell['mesh'] and binding.slot == cell['slot'] and binding.kind == cell['kind']
            and type(cell['slotIndex']) is int and binding.slot_index == cell['slotIndex']
            and binding.material == cell['gameRel'] and cell.get('shape') in (None, binding.shape))


def _bindings(stock, source, hint, cells):
    rows = _surface(stock, source, hint)
    if cells and not all(_matches_coverage(row, cell) for row, cell in zip(rows, cells, strict=True)):
        raise _Blocked('stale_slot', 'The project slots differ from the installed surfaces.',
                       'Reopen the original model and check the visible sections.')
    return rows


def _inspect(source, hint, *, stock=None, cells=None):
    epoch = _epoch
    skin = _costume(source)
    generation = asset_evidence.generation() if stock is None else stock.generation
    if stock is None:
        stock = asset_evidence.snapshot(skin, _FORMS, generation=generation)
    if stock.generation != generation or stock.skin_id != skin:
        raise _Blocked('stale', _STALE, _REFRESH)
    rows = _bindings(stock, source, hint, cells)
    revision = _revision(rows)
    context = _authority(stock, rows, hint)
    if context.issues:
        issue = context.issues[0]
        raise _Blocked(issue.code, issue.reason, issue.recovery)
    proof, flags = _read_pair(epoch, stock, rows, hint, context.owners, revision)
    _fresh(proof)
    return _resolve_inputs(proof, flags)


def _read_pair(epoch, stock, rows, hint, owners, revision, *, added_packages=None):
    originals = tuple(_original(stock, row.material, epoch) for row in rows)
    changes = _changes(rows, originals)
    inputs, flags, saved, initial = [], [], [], []
    for row, raw, change in zip(rows, originals, changes):
        original = _inputs(row.material, json.loads(raw))
        current = _inputs(row.material, change['data'])
        if not original.accepts(current):
            raise _Blocked('project_input', 'The saved material has different inputs from the installed material.')
        inputs.append(original.identity)
        flags.append(original.flags)
        saved.append(current.values)
        initial.append(original.values)
    context = PairContext(tuple(inputs), owners, hint.mesh, hint.shape, hint.slot_index)
    # The split is a per-form display preference outside the RGB edit. Keep
    # any existing target setting, including one on a still-absent document.
    settings = json.loads(revision[-1]).get(rows[1].material) or {}
    split = settings.get('color_inten', {})
    if not isinstance(split, dict):
        raise _Blocked('metadata', 'The saved Lobby intensity settings could not be verified.')
    intensity = split.get('BaseTint')
    if 'BaseTint' in split and (type(intensity) not in (float, int) or not 0 < intensity <= 3.4028234663852886e38):
        raise _Blocked('metadata', 'The saved Lobby BaseTint intensity could not be verified.')
    if added_packages is None:
        added_packages = _project_users(rows)
    return _Proof(epoch, stock, hint, context, rows, originals, revision, added_packages, *saved,
                  initial[1], intensity), flags


def _resolve_inputs(proof, flags):
    decision = resolve_pair(proof.stock, proof.rows[0].material, proof.context, ())
    if decision.action != 'allow':
        raise _Blocked(decision.code, decision.reason, decision.recovery, decision.target)
    if flags[0] != flags[1]:
        raise _Blocked('switches', 'The materials use different shader settings.', target=proof.rows[1].material)
    return proof


def _require_current(epoch, stock, rows, revision, *, published=None):
    jobs.checkpoint()
    if (epoch != _epoch or not asset_evidence.review_current(stock)
            or revision != _revision(rows, published=published) or epoch != _epoch):
        raise ValueError(_STALE)


def _fresh(proof, *, published=None):
    _require_current(proof.epoch, proof.stock, proof.rows, proof.revision, published=published)


@dataclass(frozen=True)
class _Proposal:
    payload: bytes
    mask: tuple[int, ...]
    game: tuple
    lobby: tuple
    conflicts: tuple[int, ...]


def _number(value):
    return material_rebuild.editor_number(value, _TINT)


def _same(left, right):
    return material_rebuild._float_bytes(left) == material_rebuild._float_bytes(right)


def _proposal(proof, colors, scalars):
    """Compare the submitted display controls to full precision saved values."""
    if not isinstance(colors, dict) or not isinstance(scalars, dict):
        raise ValueError('Choose valid material controls.')
    values = proof.gameplay
    incompatible = []
    mask = []
    game = list(values[_TINT])
    lobby = list(proof.lobby[_TINT])
    for kind, edits in (('scalar', scalars), ('vector', colors)):
        for name, value in edits.items():
            if not isinstance(name, str) or not name or len(name) > 256:
                raise ValueError('Choose named material controls.')
            keys = [k for k in values if k[:2] == (kind, name)]
            if len(keys) != 1:
                incompatible.append(name)
                continue
            key = keys[0]
            if kind == 'vector':
                if not isinstance(value, (list, tuple)) or len(value) != 4:
                    raise ValueError('Choose four finite components for each colour.')
                before, after = values[key], tuple(map(_number, value))
            else:
                before, after = (values[key],), (_number(value),)
            for index, (old, new) in enumerate(zip(before, after)):
                if new == round(old, 5) or _same(old, new):
                    continue
                if key != _TINT or index == 3:
                    incompatible.append(name + ('.A' if key == _TINT else ''))
                    break
                mask.append(index)
                game[index] = lobby[index] = new
    if incompatible:
        fields = ', '.join(sorted(set(incompatible)))
        raise _Blocked('unsupported', f'Cannot verify changes to {fields} for Lobby.',
                       target=proof.rows[1].material)
    current, original = proof.lobby[_TINT], proof.stock_lobby[_TINT]
    conflicts = tuple(i for i in mask if not _same(current[i], original[i]) and not _same(current[i], lobby[i]))
    return _Proposal(_encode((colors, scalars)), tuple(mask), tuple(game), tuple(lobby), conflicts)


@dataclass
class _Review:
    proof: _Proof
    expires: float
    version: int = 0
    ticket: str = ''
    proposal: _Proposal | None = None


def _begin(source):
    """Retire earlier discoveries and in-flight saves for this project and source."""
    handle = secrets.token_urlsafe(24)
    scope = config.get_import_root(), source
    with _lock:
        _reviews.pop(_openings.pop(scope, None), None)
        _openings[scope] = handle
        if len(_openings) > 8:
            _, old = _openings.popitem(last=False)
            _reviews.pop(old, None)
        for old, session in tuple(_reviews.items()):
            if session.expires <= monotonic():
                del _reviews[old]
    return handle


def _lookup(key, source):
    if not isinstance(key, str) or not key or not isinstance(source, str):
        raise ValueError(_STALE)
    handle = _openings.get((config.get_import_root(), source))
    session = _reviews.get(handle)
    if not session or key not in (handle, session.ticket) or session.expires <= monotonic():
        raise ValueError(_STALE)
    return handle, session


def _public(decision):
    return dict(ok=True, **asdict(decision), review_id=None, conflicts=[], preselect=False,
                inspectable=bool(decision.target))


def _describe(proof, proposal):
    decision = resolve_pair(proof.stock, proof.rows[0].material, proof.context,
                            (_TINT,) if proposal.mask else ())
    result = _public(decision)
    texture = proof.context.inputs[0].base_colour
    ref = next(r for r in proof.stock.references if r.path == texture)
    result['texture_impact'] = dict(path=texture, **costume_textures.texture_impact(
        texture, ref, proof.stock.generation, limit=32))
    if decision.action == 'allow':
        if proof.lobby_intensity is not None:
            result['keep_lobby_intensity'] = proof.lobby_intensity
        if proposal.conflicts:
            result.update(action='review', code='conflict',
                          reason='These fields already have different saved Lobby values.',
                          recovery='Keep Lobby or replace only the reviewed fields.',
                          conflicts=[dict(field='BaseTint.' + 'RGB'[i], current=proof.lobby[_TINT][i],
                                          proposed=proposal.lobby[i]) for i in proposal.conflicts])
        elif not proposal.mask and proof.lobby != proof.stock_lobby:
            result.update(code='edited', reason='Lobby already has saved changes. Check the fields before saving.')
        else:
            result['preselect'] = True
    return result


def review(game_rel, colors, scalars, *, selection=None, previous=None):
    """Review a draft using an opaque, short-lived handle for this exact project."""
    try:
        if previous is None:
            hint = _selection(game_rel, selection)
            handle = _begin(game_rel)
            proof = _inspect(game_rel, hint)
            session = _Review(proof, monotonic() + 600)
            version = 0
        else:
            with _lock:
                handle, session = _lookup(previous, game_rel)
                session.version += 1
                version = session.version
                session.ticket, session.proposal = '', None
                proof = session.proof
                if _selection(game_rel, selection) != proof.hint:
                    del _reviews[handle]
                    raise ValueError(_STALE)
            _fresh(proof)
        proposal = _proposal(proof, colors, scalars)
        result = _describe(proof, proposal)
        # A displayed colour can round to the authored value. An intensity
        # edit on black also leaves the cooked RGB unchanged. Only discovery
        # may reuse a handle without a non-empty write mask.
        if (colors or scalars) and not proposal.mask:
            result.update(action='block', code='unchanged_rgb', preselect=False,
                          reason='No BaseTint RGB components changed at game precision.',
                          recovery='Edit this file to keep its own intensity settings.')
        jobs.checkpoint()
        with _lock:
            if (proof.epoch != _epoch or version != session.version or monotonic() >= session.expires
                    or _openings.get((config.get_import_root(), game_rel)) != handle
                    or previous is not None and _reviews.get(handle) is not session):
                raise ValueError(_STALE)
            if result['action'] in ('allow', 'review'):
                if proposal.mask:
                    session.ticket, session.proposal = secrets.token_urlsafe(24), proposal
                _reviews[handle] = session
                result['review_id'] = session.ticket or handle
        return result
    except _Blocked as error:
        if previous is not None and error.decision.code != 'unsupported':
            raise ValueError(_STALE) from error
        return _public(error.decision)
    except _READ_ERRORS as error:
        if previous is not None:
            raise ValueError(_STALE) from error
        return _public(PairDecision('block', 'unavailable', _INVALID, recovery=_REFRESH))


def _saved_fields(proof):
    """Report the scope of a saved edit. A single-form export remains valid."""
    stock = material_rebuild.parameter_values(json.loads(proof.originals[0])['Exports'][0])
    unsupported = []
    for key, saved in proof.gameplay.items():
        if key == _TINT:
            if not _same(saved[3], stock[key][3]):
                unsupported.append('BaseTint.A')
        elif not _same(saved, stock[key]):
            unsupported.append(key[1])
    if unsupported:
        fields = ', '.join(sorted(set(unsupported)))
        return PairDecision('review', 'saved_fields', f'Changes to {fields} apply to Gameplay alone.',
                            proof.rows[1].material, 'Keep this form alone or check both materials separately.')
    conflicts = ['BaseTint.' + 'RGB'[i] for i in range(3)
                 if not _same(stock[_TINT][i], proof.gameplay[_TINT][i])
                 and not _same(proof.stock_lobby[_TINT][i], proof.lobby[_TINT][i])
                 and not _same(proof.gameplay[_TINT][i], proof.lobby[_TINT][i])]
    if conflicts:
        return PairDecision('review', 'conflict', 'Separate saved colours differ in ' + ', '.join(conflicts) + '.',
                            proof.rows[1].material, 'Check the saved colours or keep the forms separate.')


def _summary(outcome):
    return {k: outcome[k] for k in ('action', 'code', 'reason', 'recovery', 'target', 'inspectable')}


def _inspection(proof, coverage):
    saved = _saved_fields(proof) if coverage else None
    return _summary(_public(saved) if saved else _describe(proof, _proposal(proof, {}, {})))


def _unavailable():
    return _summary(_public(PairDecision('block', 'unavailable', _INVALID, recovery=_REFRESH)))


def check(game_rel, *, stock=None, cells=None):
    """Describe a surface for inspection or coverage without granting write access."""
    try:
        proof = _inspect(game_rel, _selection(game_rel, None), stock=stock, cells=cells)
        return _inspection(proof, cells)
    except _Blocked as error:
        return _summary(_public(error.decision))
    except _READ_ERRORS:
        return _unavailable()


def check_coverage(stock, pairs):
    """Read the project once per mesh for related rows. Never issue an editor ticket."""
    if len(pairs) < 2:
        return [check(pair[0]['gameRel'], stock=stock, cells=pair) for pair in pairs]

    hint = PairContext((), ())
    epoch = _epoch
    groups = {}
    results = [None] * len(pairs)
    for i, pair in enumerate(pairs):
        jobs.checkpoint()
        try:
            groups[i] = _bindings(stock, pair[0]['gameRel'], hint, pair)
        except _Blocked as error:
            results[i] = _summary(_public(error.decision))
        except _READ_ERRORS:
            results[i] = _unavailable()
    if not groups:
        return results

    rows = tuple(binding for group in groups.values() for binding in group)
    try:
        revision = _revision(rows)
        consumers = set()
        added = _project_users(rows, consumers=consumers)
        checks = material_owners.review_group(tuple((row.material, row.mesh) for row in rows))
        refused = {row for row, passed in zip(rows, checks, strict=True) if not passed}
        for i, group in groups.items():
            jobs.checkpoint()
            try:
                if any(row in refused for row in group):
                    raise _ownership_error()
                owners = tuple((row.material, row.mesh) for row in group)
                proof, flags = _read_pair(epoch, stock, group, hint, owners, revision, added_packages=added)
                for row in group:
                    if row.material in consumers:
                        raise _project_use_error(row.material)
                results[i] = _inspection(_resolve_inputs(proof, flags), True)
            except _Blocked as error:
                results[i] = _summary(_public(error.decision))
            except _READ_ERRORS:
                results[i] = _unavailable()

        # Resolve the final project layouts together, after the document reads.
        # Attribute an issue by binding, never by a shared mesh path.
        failed = {}
        issues = costume_components.project_issues(stock.skin_id, rows, stock=stock, by_binding=failed)
        if set(issues) != set(failed.values()):
            raise ValueError(_STALE)
        for i, group in groups.items():
            if issue := next((failed[b] for b in group if b in failed), None):
                results[i] = _summary(_public(PairDecision('block', issue.code, issue.reason, recovery=issue.recovery)))

        # An unrelated mesh can become an importer without changing a
        # selected document. Hold all targets until both checks finish.
        current = set()
        if added != _project_users(rows, reviewed=added, consumers=current) or consumers != current:
            raise ValueError(_STALE)
        _require_current(epoch, stock, rows, revision)
    except _Blocked as error:
        for i in groups:
            results[i] = _summary(_public(error.decision))
    except _READ_ERRORS:
        stale = PairDecision('block', 'stale', _STALE, recovery=_REFRESH)
        for i in groups:
            results[i] = _summary(_public(stale))
    return results


def _consume(source, colors, scalars, review_id, replace_lobby):
    with _lock:
        handle, session = _lookup(review_id, source)
        if review_id != session.ticket or session.proposal is None:
            raise ValueError(_STALE)
        del _reviews[handle]  # A rejected, interrupted or failed save also needs a fresh decision.
    proof, expected = session.proof, session.proposal
    try:
        _fresh(proof)
        actual = _proposal(proof, colors, scalars)
        if actual != expected or not actual.mask or type(replace_lobby) is not bool:
            raise ValueError(_STALE)
        if bool(actual.conflicts) != replace_lobby:
            raise ValueError(_STALE)
        current = _authority(proof.stock, proof.rows, proof.hint, proof.context.inputs)
        decision = resolve_pair(proof.stock, source, current, (_TINT,))
        if decision.action != 'allow' or decision.target != proof.rows[1].material:
            raise ValueError(_STALE)
        return handle, proof, actual
    except (_Blocked, *_READ_ERRORS) as error:
        raise ValueError(_STALE) from error


def save(game_rel, colors, scalars, *, review_id, replace_lobby, before_publish):
    """Recheck both forms before committing the proposed RGB components together."""
    from atelier import operations, storage
    root = config.get_import_root()
    with operations.project_use(root, write=True):
        handle, proof, proposed = _consume(game_rel, colors, scalars, review_id, replace_lobby)
        lobby = proof.rows[1].material
        with storage.project_transaction():
            try:
                _fresh(proof)
                gameplay, target = _changes(proof.rows, proof.originals)
            except (_Blocked, *_READ_ERRORS) as error:
                raise ValueError(_STALE) from error
            material_rebuild.transfer_components(gameplay['data']['Exports'][0], _TINT, proposed.game, proposed.mask)
            cols, numbers = material._mat_params(gameplay['data'])
            result = dict(colors=cols, scalars=numbers, lobby_skipped=0)
            changes = [gameplay]
            if _same(proposed.lobby, proof.lobby[_TINT]):
                result.update(lobby_unchanged=lobby)
            else:
                material_rebuild.transfer_components(target['data']['Exports'][0], _TINT, proposed.lobby, proposed.mask)
                changes.append(target)
                result.update(lobby_saved=lobby, lobby_colours=['BaseTint'],
                              lobby_swatches=material._mat_params(target['data'])[0])
                if proof.lobby_intensity is not None:
                    result.update(lobby_colours=[], keep_lobby_intensity=proof.lobby_intensity)
            if before_publish is not None:
                before_publish(game_rel, lobby, changes)

            published = None

            def verify():
                nonlocal published
                try:
                    # Recheck consumed stock bytes once, after staging. Check
                    # the stock receipt and project on both sides of the swaps.
                    if published is None and asset_evidence.revalidate(proof.stock) is not True:
                        raise ValueError(_STALE)
                    _project_users(proof.rows, reviewed=proof.added_packages)
                    _fresh(proof, published=published)
                    if _openings.get((root, game_rel)) != handle:
                        raise ValueError(_STALE)
                    if published is None:
                        published = {c['path']: bytes.fromhex(c['before']) if c['before'] else None
                                     for c in changes}
                except (_Blocked, *_READ_ERRORS) as error:
                    raise ValueError(_STALE) from error

            with _lock:
                jobs.checkpoint()
                if proof.epoch != _epoch or _openings.get((root, game_rel)) != handle:
                    raise ValueError(_STALE)
                storage.publish_project_json(root, changes, verify=verify)
            return result
