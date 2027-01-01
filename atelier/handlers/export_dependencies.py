# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Resolve the selected saved edits, their required packages and their review identity.

On demand only. The Mod tray keeps its cheap hints. No proof, classification
or write destination from a client is trusted by the builder.
"""
from hashlib import sha256
import json
import os
from pathlib import Path
from struct import error as StructError
from subprocess import SubprocessError

from atelier import added_assets, asset_cache, asset_evidence, config, index, jobs, material_owners, project_meta
from atelier.handlers import custom_texture, material, meshtextures


_STALE = 'The selected edits or game files changed. Review the mod again.'
_READ_ERRORS = (OSError, ValueError, TypeError, LookupError, AttributeError, RuntimeError, OverflowError)
_SUFFIXES = {'material': ('.json',), 'mesh': ('.mesh.json', '.blend', '.graft.json'),
             'texture': ('.png', '.dds'), 'audio': ('.audio.json', '.wav')}


def _project_identity(root):
    try:
        info = os.stat(root)
    except OSError as error:
        raise ValueError(_STALE) from error
    return info.st_dev, info.st_ino


def _path(value):
    parts = config.validate_game_rel(value)
    if parts[0].casefold() in ('.atelier', '.atelier-trash') or '\\' in value:
        raise ValueError('Choose an exact asset path in the Mod tray.')
    return value


def _identity(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                             separators=(',', ':')).encode()).hexdigest()


def _generation():
    # The portable generation does not contain the machine-local change ID.
    # Also catch an in-place rewrite that restores both byte size and mtime.
    if not config.PAKS or not os.path.isdir(config.PAKS):
        return None
    try:
        return _identity((asset_evidence.generation(), index.stock_signature()[1]))
    except OSError:
        return None


def _occupied(root, target):
    """Check only the destination's ancestors and siblings, including case aliases."""
    directory = Path(root)
    *parents, name = target.casefold().split('/')
    for parent in parents:
        matches = [p for p in directory.iterdir() if p.name.casefold() == parent]
        if not matches:
            return False
        if len(matches) != 1:
            return True
        directory = matches[0]
        if directory.is_symlink() or directory.is_junction() or not directory.is_dir():
            return True
    extensions = ('.mesh.json', '.asset.json', '.json', '.blend', '.png', '.dds', *added_assets.PACKAGE_EXTS)
    filenames = {name + ext for ext in extensions}
    return any(p.name.casefold() in filenames for p in directory.iterdir())


def _custom_claims(options):
    """Find owners of reserved package names in the same metadata snapshot."""
    claims = {}
    for owner, opts in options.items():
        raw = opts.get('custom_textures') if isinstance(opts, dict) else None
        if not isinstance(raw, dict):
            continue
        for slot, info in raw.items():
            if not isinstance(info, dict):
                continue
            try:
                target = custom_texture.package_game_rel(owner, slot, info.get('name'), info.get('folder'))
            except ValueError:
                continue
            claims.setdefault(target.casefold(), set()).add((owner, slot))
    return claims


def _hair_parent(document, saved):
    """Only an exact imported material instance can supply inherited parameters."""
    override = saved.get(material._PARENT_KEY)
    if override:
        document = saved
    parent = material._instance_parent(document)
    if override and material._material_path(override, allow_base=True) != parent:
        raise ValueError('Unresolved replacement parent')
    prop = material._gn(material._ex_props(document['Exports'][0]), 'Parent')
    if not prop:
        return None
    parent = _path(parent)
    imports = document['Imports']
    entry = imports[-prop['Value'] - 1]
    outer = entry.get('OuterIndex')
    if (entry.get('ObjectName') != parent.rsplit('/', 1)[-1] or type(outer) is not int or
            not -len(imports) <= outer < 0 or imports[-outer-1].get('ClassName') != 'Package'
            or imports[-outer-1].get('OuterIndex') != 0):
        raise ValueError('Unresolved material parent')
    if entry.get('ClassName') == 'Material':
        return None
    if entry.get('ClassName') != 'MaterialInstanceConstant':
        raise ValueError('Unsupported material parent')
    return parent


def _hair_slots(document, source, owner, saved, custom, confirmed=None):
    """Mirror stage_material's precedence, including overrides of a retained diffuse."""
    from atelier.handlers import material_rebuild
    material._require_decoded(document, source)
    material._require_material_owner(document, source)
    slots = material.unique_texture_slots(document, source)
    raw = material_rebuild._field(material._ex_props(document['Exports'][0]), 'TextureParameterValues') or {}
    links = saved.get(material._MOD_TEXTURES_KEY, {})
    if raw.get('IsZero') or not (links.keys() | custom.keys()) <= slots.keys():
        raise ValueError('Unresolved texture parameter')
    incomplete = len(raw.get('Value') or ()) != len(slots)
    diffuse = saved.get(material._DIFFUSE_KEY) if source != owner else None
    if diffuse and (diffuse['slot'] not in slots or diffuse['object'] != _path(diffuse['game_rel']).rsplit('/', 1)[-1]):
        raise ValueError('Unresolved retained diffuse')
    result = {}
    for name, slot in slots.items():
        _, _, association, index = material_rebuild._parameter_key('texture', slot['entry']['Value'])
        path = material.texture_slot_path(slot)
        if not path and slot['class'] == 'Object' and confirmed and confirmed.get(name) == slot['game_rel']:
            path = slot['game_rel']
        if (slot['entry'].get('IsZero') or slot['value'].get('IsZero') or
                (not path and not (name in custom and slot['class'] == 'TextureCube'))):
            incomplete = True
            continue
        if name in custom:
            record = custom[name]
            path = custom_texture.package_game_rel(owner, name, record['name'], record.get('folder'))
        elif name in links:
            path = links[name]
        elif diffuse and name == diffuse['slot']:
            path = diffuse['game_rel']
        result[name.casefold(), association, index] = (_path(path), name in custom)
    return result, incomplete


class Selection:
    def __init__(self, items, *, imported=None, kinds=None, publish=False):
        if not isinstance(items, (list, tuple)) or not items:
            raise ValueError('Choose at least one saved edit in the Mod tray.')
        self.selected = sorted(_path(p) for p in items)
        self.reviewed = kinds is None
        if len({p.casefold() for p in self.selected}) != len(items):
            raise ValueError('Choose each exact asset once in the Mod tray.')
        self.root = os.path.realpath(config.get_import_root())
        directory = _project_identity(self.root)
        self.options = project_meta.get_asset_opts(self.root)
        self.files = {}
        self.file_owners = {}
        self.stock = {}
        self.material_bases = set()
        self.material_inputs = {}
        self.hair_donors = set()
        self.hair_materials = {}
        self.hair_edits = []
        self.externals = []
        self.destinations = set()
        self.private = {}
        self.issues = []
        self.dependencies = []
        self.bundled = set()
        self.custom = {}
        self.critical = set()
        self.required = set()
        self.publish = publish
        self.kinds = {}
        self.tray = None
        if imported is not None:
            self.tray = {}
            for row in imported:
                path = row['game_rel']
                self.tray[path] = row['file_type'] if path not in self.tray else None
        generation = _generation()
        from atelier.web.browse import project_file_type
        for path in self.selected:
            kind = kinds[path] if kinds is not None else project_file_type(path)
            if kind == 'other':
                kind = 'texture'
            self.kinds[path] = kind
        # Models come first, since their bundled material can introduce a
        # second required edge even when its own checkbox was unticked.
        for path in self.selected:
            if self.kinds[path] == 'mesh':
                self.inspect(path, 'mesh', mandatory=kinds is None)
        for path in sorted(set(self.selected) | self.bundled):
            kind = self.kinds.setdefault(path, 'material')
            if kind != 'mesh':
                self.inspect(path, kind, mandatory=kinds is None or path in self.bundled)
        self.check_packages(generation)
        if generation != _generation():
            self.problem('stale', '', '', 'Game files changed during review.', 'Review the mod again.')
        # A blocked review must never become a valid receipt simply because
        # a collision, missing reader or other transient problem disappeared.
        if directory != _project_identity(self.root):
            raise ValueError(_STALE)
        self.check = _identity((self.root, directory, self.selected, self.kinds, self.files, generation,
                                self.dependencies, self.stock, self.private, self.issues,
                                {p: self.options.get(p) for p in self.kinds}))
        if self.hair_edits:
            self.check = _identity((self.check, self.hair_edits))

    def problem(self, code, owner, path, reason, recovery):
        self.issues.append(dict(code=code, owner=owner, path=path, action='block',
                                reason=reason, recovery=recovery))

    def file(self, path, *, document=False):
        """Pin presence *and* contents. A later DDS, flat edit or added source matters."""
        path = Path(path)
        key = path.relative_to(self.root).as_posix()
        if str(path.resolve()) != str(path):
            raise ValueError('Linked project file')
        try:
            stat = path.lstat()
        except FileNotFoundError:
            self.files[key] = None
            return None
        if not path.is_file() or stat.st_nlink != 1:
            raise ValueError('Invalid project file')
        digest = sha256()
        with path.open('rb') as stream:
            if document:
                raw = stream.read()
                digest.update(raw)
            else:
                while chunk := stream.read(1 << 20):
                    jobs.checkpoint()
                    digest.update(chunk)
        self.files[key] = digest.hexdigest()
        if not document:
            return True
        data = json.loads(raw.decode('utf-8-sig'))
        if not isinstance(data, dict):
            raise ValueError('Invalid project document')
        return data

    def added_source(self, path, kind):
        if not self.file(config.project_base(path)+'.asset.json'):
            return False
        if added_assets.record(path)['file_type'] != kind:
            raise ValueError('Invalid added package')
        self.destinations.add((path, path, ''))
        source = added_assets.source_base(path)
        for suffix in added_assets.PACKAGE_EXTS:
            self.file(source + suffix)
        return True

    def inspect(self, path, kind, *, mandatory):
        jobs.checkpoint()
        try:
            if self.tray is not None and self.tray.get(path) != kind:
                raise ValueError('Missing or ambiguous selection')
            base = config.project_base(path)
            bases = [base]
            if kind in ('material', 'texture', 'curve', 'vfx', 'widget'):
                legacy = config.project_base_legacy(path)
                if legacy != base:
                    bases.append(legacy)
            saved = {}
            location = None
            for stem in bases:
                for ext in _SUFFIXES.get(kind, ('.json',)):
                    data = self.file(stem + ext, document=ext.endswith('.json'))
                    if data is not None:
                        if ((location and location != stem)
                                or self.file_owners.setdefault(stem + ext, path) != path):
                            self.problem('ambiguous_edit', path, path, 'Two edits use conflicting project files.',
                                         'Move each saved edit and its companion files into its own project folder.')
                            return
                        location = stem
                        saved[ext] = data
            if mandatory and (not saved or (kind == 'mesh' and not (saved.keys() & {'.mesh.json', '.blend'}))):
                raise ValueError('Missing project file')
            if mandatory and kind == 'audio' and (not saved.get('.audio.json') or '.wav' not in saved):
                self.problem('audio_source', path, path, 'The saved audio needs both a WAV file and its edit details.',
                             'Save the replacement in Audio & Voice Studio, then review the mod again.')
            added = self.added_source(path, kind)
            if kind == 'mesh':
                record = saved.get('.mesh.json', {})
                if record.get('state') == 'replacement' and '.blend' not in saved:
                    self.problem('missing_model', path, path, 'The saved replacement model is missing.',
                                 'Restore its Blender file or choose the replacement again in Model Studio.')
                if record.get('state') == 'hair-swap':
                    from atelier.handlers import hair_swap
                    if self.file(base + '.mesh.glb') is None:
                        self.problem('missing_model', path, path, 'The saved hairstyle preview is missing.',
                                     'Preview and save the hairstyle again in Hair Swapper.')
                        return
                    hair_swap._check_project(path)
                    hair_swap._reviewed_layers(record)
                    bindings = record.get('bindings', {})
                    self.hair_donors.update({(path, _path(v)) for v in bindings.values()})
                bundled, external = meshtextures.export_links(record, saved.get('.graft.json', {}))
                for target in bundled:
                    self.bundled.add(_path(target))
                    self.link(path, target, 'bundle', Path(config.project_base(target)+'.json').is_file())
                for target in external:
                    self.external(path, target)
            if kind == 'material':
                # A normal edit replaces an existing package, even if a donor
                # supplies its layout. A mirrored project path is not proof.
                if not added:
                    self.material_bases.add(path)
                self.critical.add(path)
                self.material(path, saved.get('.json', {}))
        except _READ_ERRORS:
            self.problem('unreadable', path, path, 'The saved edit or its links could not be verified.',
                         'Check this file in the project, then review the mod again.')

    def link(self, owner, target, kind, available):
        _path(target)
        selected = target in self.selected
        self.dependencies.append(dict(owner=owner, target=target, kind=kind,
                                      available=available, selected=selected))
        self.critical.add(owner)
        if kind == 'custom':
            self.custom.setdefault(owner, set()).add(target)
        elif kind != 'stock':
            self.required.add(target)
            self.critical.add(target)
        if available is None:
            self.problem('unknown_stock', owner, target, 'The installed package check is incomplete.',
                         'Refresh the game index, then review the mod again.')
        elif not available:
            self.problem('missing_'+kind, owner, target, 'A required package or source is missing.',
                         'Check the exact installed path and refresh the index.' if kind == 'stock' else
                         'Restore the missing file or relink it in the editor, then review the mod again.')
        elif not selected and kind not in ('bundle', 'custom', 'stock'):
            self.problem('omitted_'+kind, owner, target, 'A required edit is unticked.',
                         'Choose Include linked textures, then review the mod again.' if kind == 'texture' else
                         'Tick the required edit in the Mod tray, then review the mod again.')

    def external(self, owner, target):
        self.externals.append((owner, _path(target)))

    def check_packages(self, generation):
        """Resolve all mandatory stock links and newly claimed names in one directory."""
        paths = sorted(self.material_bases | {path for _, path in self.externals})
        if not paths and not self.destinations:
            return
        try:
            if generation is None:
                raise ValueError('Unavailable game directory')
            stamp = material_owners.installation()
            store = material_owners.stock(stamp)
            if not store.directory_complete or index.index_warnings():
                raise ValueError('Incomplete directory')
            if self.publish and not store.unchanged():
                asset_evidence.invalidate()
                raise ValueError('Changed directory')
            lookup = store.lookup
            if paths:
                refs = asset_evidence.references_many(paths, asset_evidence.generation())
                exact = [p for p in paths if refs[p].outcome == 'complete' and not store.map_conflict(p)]
                assets, _ = asset_evidence._read_assets(store, exact)
                self.stock = {a.path: (a.container, a.mount, a.package_id, a.digest) for a in assets
                              if a.mount == 'Marvel/Content/Marvel/' or
                              (a.path in self.material_bases and index.virtual_root(a.mount)
                               and a.path.startswith(index.virtual_root(a.mount) + '/'))}
            if stamp != material_owners.installation() or lookup is not index.index_lookup():
                raise ValueError('Changed directory')
        except _READ_ERRORS:
            lookup = None
        # These are the selected destinations themselves. Do not invent
        # self-dependencies or put an extra material into the Mod tray.
        for path in sorted(self.material_bases):
            if lookup is not None and path in self.stock:
                continue
            if lookup is not None and path.lower()+'.uasset' not in lookup:
                self.problem('missing_stock', path, path, 'The original material is missing from the game.',
                             'Refresh the game index and check this material in Library before exporting.')
            else:
                self.problem('unknown_stock', path, path, 'The original material could not be verified.',
                             'Check the exact installed path, refresh the index and review the mod again.')
        for owner, target in self.externals:
            available = None
            if lookup is not None:
                if target in self.stock and self.stock[target][1] == 'Marvel/Content/Marvel/':
                    available = True
                elif target.lower()+'.uasset' not in lookup:
                    available = False
            self.link(owner, target, 'stock', available)
        if self.hair_donors:
            self.hair_notices(store if lookup is not None else None)
            self.hair_materials.clear()
        if not self.destinations:
            return
        claims = _custom_claims(self.options)
        for owner, target, slot in sorted(self.destinations):
            if lookup is None:
                self.problem('unknown_stock', owner, target, 'The installed package check is incomplete.',
                             'Refresh the game index, then review the mod again.')
                continue
            try:
                occupied = (target.lower()+'.uasset' in lookup or store.map_conflict(target)
                            or claims.get(target.casefold(), set()) - {(owner, slot)}
                            or (slot and _occupied(self.root, target)))
            except _READ_ERRORS:
                self.problem('unreadable', owner, target, 'The destination folder could not be checked.',
                             'Check the folder or choose a new location, then review the mod again.')
                continue
            if occupied:
                self.problem('collision', owner, target, 'An installed or project asset already uses this path.',
                             'Choose a free path for the custom texture in Material Editor.' if slot else
                             'Choose a free path for the added asset and relink it.')

    def material(self, owner, saved):
        try:
            material._require_material_owner(saved, owner)
        except ValueError:
            self.problem('material_owner', owner, owner, 'The saved material belongs to a different package.',
                         'Check its project path and restore the matching material before exporting.')
            return
        custom = custom_texture.assignments(owner, self.root)
        raw = self.options.get(owner, {}).get('custom_textures') or {}
        if raw != custom:
            raise ValueError('Unreadable custom texture assignment')
        links = saved.get(material._MOD_TEXTURES_KEY, {})
        private = saved.get(material._PRIVATE_KEY, {})
        if not isinstance(links, dict) or not isinstance(private, dict) or material._holds_nothing(saved):
            raise ValueError('Unreadable material')
        for slot, target in sorted(links.items()):
            if slot in custom:
                continue
            _path(target)
            if not slot:
                raise ValueError('Missing texture slot')
            available = (added_assets.recorded_file_type(target) == 'texture'
                         and Path(config.project_base(target)+'.png').is_file()
                         and (self.tray is None or self.tray.get(target) == 'texture'))
            self.link(owner, target, 'texture', available)
        for slot, info in sorted(custom.items()):
            target = custom_texture.package_game_rel(owner, slot, info['name'], info.get('folder'))
            self.destinations.add((owner, _path(target), slot))
            file = Path(custom_texture.store_dir(self.root)) / (info.get('hdr_file') or info['file'])
            self.link(owner, target, 'custom', bool(self.file(file)))
        if private:
            from atelier.private_texture import saved_proof
            try:
                self.private[owner] = saved_proof(owner, saved, custom, publish=self.publish)
            except _READ_ERRORS:
                self.problem('private_owner', owner, owner, 'The private texture link or its ownership changed.',
                             'Check the original surface and private texture in Assembly, then review the mod again.')
        source = owner
        for key in (material._PARENT_KEY, material._SOURCE_KEY):
            if saved.get(key):
                target = material._material_path(saved[key], allow_base=key == material._PARENT_KEY)
                if key == material._SOURCE_KEY:
                    source = target
                if not self.added_source(target, 'material'):
                    self.external(owner, target)
                elif key == material._PARENT_KEY:
                    self.link(owner, target, 'material', True)
        if saved.get(material._DIFFUSE_KEY):
            target = _path(saved[material._DIFFUSE_KEY]['game_rel'])
            if added_assets.recorded_file_type(target):
                self.link(owner, target, 'texture', added_assets.recorded_file_type(target) == 'texture')
            else:
                self.external(owner, target)
        self.material_inputs[owner] = None if saved.get(material._MOD_LAYOUT_KEY) else source
        if self.hair_donors:
            self.hair_materials[owner] = (saved, custom)
        if saved.get(material._MOD_LAYOUT_KEY):
            for row in saved['Imports']:
                package = row['ObjectName']
                if row.get('ClassName') != 'Package' or package.startswith('/Script/'):
                    continue
                target = package.removeprefix('/Game/Marvel/')
                if target not in links.values():
                    self.external(owner, target)

    def hair_edit(self, path, kind):
        """Count an exact saved edit. A same-named flat file alone has no proven owner."""
        if path in self.kinds:
            return self.kinds[path] == kind and path in self.file_owners.values()
        base = config.project_base(path)
        legacy = config.project_base_legacy(path)
        location = None
        for stem in dict.fromkeys((base, legacy)):
            for suffix in _SUFFIXES[kind]:
                file = Path(stem + suffix)
                if not material._ordinary_file(file):
                    continue
                if location and location != stem:
                    raise ValueError('Ambiguous donor edit')
                location = stem
        if not location:
            return False
        # Match the tray's ownership check for flat files. The basename
        # fallback used by older previews is insufficient on its own.
        name = path.rsplit('/', 1)[-1]
        if location != base and asset_cache.by_name(name) != path:
            raise ValueError('Unknown donor edit')
        if kind == 'material':
            saved = json.loads(Path(location + '.json').read_bytes())
            material._require_material_owner(saved, path)
            if location != base and (saved.get('FolderName') in (None, '', 'None')
                                     or saved['Exports'][0].get('ObjectName') != name):
                raise ValueError('Unverified donor document')
            return not material._holds_nothing(saved)
        return True

    def hair_notices(self, store):
        """Observe only these donors and their exact MI parents. Never select another edit."""
        cache = {}
        bundled = {(d['owner'], d['target']) for d in self.dependencies
                   if d['kind'] == 'custom' and d['available']}
        project_links = {(d['owner'], d['target']) for d in self.dependencies
                         if d['kind'] == 'texture' and d['available']}

        def exact_stock(path):
            pid, _, _, mount = store.package(path)
            if mount != 'Marvel/Content/Marvel/' or store.redirected(pid) or store.map_conflict(path):
                raise ValueError('Unverified hair input')

        def inputs(path):
            from atelier.handlers import hair_layers
            jobs.checkpoint()
            saved, custom = self.hair_materials.get(path, ({}, {}))
            source = self.material_inputs.get(path, path)
            if source is None:
                document = saved
            else:
                origin = self.stock.get(source)
                if origin is None:
                    # Inherited stock instances need not appear as direct mesh dependencies.
                    exact_stock(source)
                    assets, _ = asset_evidence._read_assets(store, [source])
                    asset, = assets
                    origin = asset.container, asset.mount, asset.package_id, asset.digest
                if path == source and not saved and not custom:
                    try:
                        verified = hair_layers.fitted_inputs(store, source, origin)
                    except _READ_ERRORS + (StructError, SubprocessError):
                        # A stale placeholder must not hide a separate, explicitly
                        # typed texture. Trust no cached links or inherited slots.
                        document = material.read_indexed_material_document(source, *origin[:2], expected=origin[2:])
                        direct, _ = _hair_slots(document, source, path, saved, custom)
                        return direct, True, None
                    if verified is not None:
                        textures, parent = verified
                        slots = {(name.casefold(), 'GlobalParameter', -1): (_path(target), False)
                                 for name, target, _ in textures}
                        return slots, False, parent
                document = material.read_indexed_material_document(source, *origin[:2], expected=origin[2:])
            slots, incomplete = _hair_slots(document, source or path, path, saved, custom)
            # A single-container read can miss a cross-container import's class.
            # Keep existing notices, even if the independent check fails.
            if source and any(item.get('ClassName') == 'Object' for item in document['Imports']):
                try:
                    maps, parent = hair_layers.advisory_links(store, source, document, origin)
                    slots, incomplete = _hair_slots(document, source, path, saved, custom, maps)
                    if not saved.get(material._PARENT_KEY):
                        return slots, incomplete, parent
                except _READ_ERRORS + (StructError, SubprocessError):
                    pass
            try:
                return slots, incomplete, _hair_parent(document, saved)
            except _READ_ERRORS:
                return slots, True, None

        rows = {}
        for owner, donor in sorted(self.hair_donors):
            def note(path, kind, *, included=False):
                row = dict(owner=owner, donor=donor, path=path, kind=kind, selected=included or path in self.selected)
                if included:
                    row['bundled'] = True
                rows[owner, donor, path, kind] = row

            current, seen, overridden = donor, set(), set()
            while current:
                try:
                    if store is None or donor not in self.stock or current in seen or len(seen) >= 16:
                        raise ValueError('Unverified hair material')
                    seen.add(current)
                    if current not in self.stock and current not in self.hair_materials:
                        exact_stock(current)
                    try:
                        if self.hair_edit(current, 'material'):
                            note(current, 'material', included=current in self.bundled and current not in self.selected)
                    except _READ_ERRORS:
                        # An unreadable omitted edit does not shadow the installed material.
                        note(current, 'unknown')
                    if current not in cache:
                        cache[current] = inputs(current)
                    slots, incomplete, parent = cache[current]
                    for slot, (target, custom) in slots.items():
                        if slot in overridden:
                            continue
                        if custom:
                            if (current, target) in bundled:
                                note(target, 'texture', included=True)
                            continue
                        try:
                            if self.hair_edit(target, 'texture'):
                                if (current, target) not in project_links:
                                    exact_stock(target)
                                note(target, 'texture')
                        except _READ_ERRORS + (StructError, SubprocessError):
                            # The slot still overrides its parent. Keep checking the other images.
                            note(current, 'unknown')
                    if incomplete:
                        # Preserve known direct inputs. Do not infer what the unreadable slot overrides.
                        note(current, 'unknown')
                        break
                    overridden.update(slots)
                    current = parent
                except _READ_ERRORS + (StructError, SubprocessError):
                    note(current, 'unknown')
                    break
        self.hair_edits = [rows[key] for key in sorted(rows)]

    def material_origin(self, owner, source):
        """Bind staging to the reviewed layout, added source or exact stock winner."""
        if owner not in self.material_inputs or self.material_inputs[owner] != source:
            raise ValueError(_STALE)
        if source is None or (source, source, '') in self.destinations:
            return None
        if source not in self.stock:
            raise ValueError(_STALE)
        return self.stock[source]

    def report(self):
        codes = {p['code'] for p in self.issues}
        partial = codes & {'unreadable', 'private_owner', 'unknown_stock'}
        outcome = 'stale' if 'stale' in codes else 'partial' if partial else 'complete'
        return dict(ok=True, selected=self.selected, required=sorted(self.required),
                    dependencies=self.dependencies, issues=self.issues, outcome=outcome,
                    action='block' if self.issues else 'allow', dependency_check=self.check,
                    **({'hair_edits': self.hair_edits} if self.hair_edits else {}))

    def require(self, check):
        if self.issues:
            issue = self.issues[0]
            paths = dict.fromkeys(filter(None, (issue['owner'], issue['path'])))
            raise ValueError(' '.join([*paths, issue['reason'], issue['recovery']]))
        if check != self.check:
            raise ValueError(_STALE)

    def recheck(self):
        kinds = None if self.reviewed else {p: self.kinds[p] for p in self.selected}
        Selection(self.selected, kinds=kinds, publish=True).require(self.check)
