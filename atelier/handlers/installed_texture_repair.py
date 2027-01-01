# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Backed-up repair of installed texture-only mods using reviewed stock bindings."""
from collections import defaultdict
from hashlib import file_digest, sha256
from pathlib import Path
import stat
import struct
import subprocess
import tempfile
import threading

from PIL import Image

from atelier import config, index, jobs, legacy_pak, mod_inputs, mod_sandbox, window_game
from atelier.handlers import (cooked_repair, custom_texture, material, material_rebuild, repair_history,
                              repatch, repatch_replace)
from atelier.index import _virtual_path, index_lookup
from atelier.texture_history import MOUNT, RELOCATIONS
from atelier.tools import container_retoc, uat

_REPAIR_LOCK = threading.Lock()

_MAPPING = '5.3.2-4190311+++depot_marvel+S11.5_release-Marvel.usmap'
_MAPPING_HASH = '893e3c1f2dccb1e8e4cb9c7d091c4fcbe66a5d6e4df21702043db8206c95866a'

def plan(paths, stock):
    paths = tuple(paths)
    if len({path.casefold() for path in paths}) != len(paths):
        return 'review', 'The package contains ambiguous asset paths.', {}
    absent = [path for path in paths if path not in stock and not path.startswith('Atelier/')]
    if not absent:
        return 'unchanged', 'No missing stock paths found in the package directory.', {}
    scopes = {tuple(path.split('/')[:3]) for path in absent}
    if (any(path not in RELOCATIONS for path in absent) or
            any(not Path(path).name.startswith('T_') or tuple(path.split('/')[:3]) not in scopes for path in paths)):
        return 'review', 'Some asset paths or other edits need manual review. No partial repair was made.', {}
    result = {path: RELOCATIONS[path] for path in absent}
    if any(m not in stock or target not in stock for bindings in result.values() for m, _, target in bindings):
        return 'review', 'The current stock material or its replacement texture is missing.', {}
    count = len(result)
    text = '1 texture path has known replacement slots.' if count == 1 else f'{count} texture paths have known replacement slots.'
    return 'repairable', text, result


def _installed_root(folder):
    if not folder or not Path(folder).is_dir():
        raise ValueError('Set the Marvel Rivals mods folder in Settings first.')
    root = Path(folder).resolve(strict=True)
    if config.PAKS:
        paks = Path(config.PAKS).resolve()
        if root == paks or paks.is_relative_to(root):
            raise ValueError('Choose the mods folder, not the base game folder.')
    return root


def _scan(root):
    return mod_inputs.catalog(str(root), children=[
        path for path in mod_inputs.folder_inputs(str(root))
        if Path(path).suffix.casefold() in ('.pak', '.utoc', '.ucas', '.sig')
        and not any(part.startswith('.') or part.casefold().endswith('.disabled')
                    for part in Path(path).relative_to(root).parts)])


def _directory(package):
    import io_lib
    toc = package.files.get('.utoc')
    if not toc or '.ucas' not in package.files:
        raise ValueError('This is not a complete installed IoStore package.')
    meta = Path(toc).lstat()
    if (not stat.S_ISREG(meta.st_mode) or getattr(meta, 'st_file_attributes', 0) &
            stat.FILE_ATTRIBUTE_REPARSE_POINT or meta.st_size > 64 * 1024 * 1024):
        raise ValueError('The package directory cannot be checked safely.')
    paths = []
    for raw, _ in io_lib.parse_dir_index(io_lib.parse_toc(toc)):
        if not raw.casefold().endswith('.uasset'):
            continue
        relative, mount = _virtual_path(raw)
        if mount != MOUNT or not relative:
            raise ValueError('The package contains assets outside the supported Marvel mount.')
        config.validate_game_rel(relative[:-7])
        paths.append(relative[:-7])
    if not paths:
        raise ValueError('No named assets could be verified in this package.')
    return paths


def _mapping_ready():
    if Path(config.USMAP or '').name != _MAPPING:
        return False
    try:
        with open(config.USMAP, 'rb') as stream:
            return file_digest(stream, 'sha256').hexdigest() == _MAPPING_HASH
    except OSError:
        return False


def _read_slots(asset, game_rel, scratch):
    doc, _ = material_rebuild._decode(str(asset), game_rel, config.USMAP, str(scratch), uat)
    return material._mat_textures(doc)


def _image_size(path):
    with Image.open(path) as image:
        size = image.size
        image.verify()
        return size


def _decoded_pixels(asset, destination):
    from atelier.handlers.texture import decode_to_png

    decoded = decode_to_png(str(destination), str(asset.with_suffix('')))
    if not decoded:
        raise ValueError('Texture could not be decoded for read-back: ' + asset.name)
    with Image.open(decoded) as image:
        return image.size, sha256(image.convert('RGBA').tobytes()).hexdigest()


def _check_companion(package):
    companion = package.files.get('.pak')
    if companion:
        pak = legacy_pak.Pak(companion, index_limit=1024 * 1024)
        if not (pak.count == 0 or (pak.count == 1 and pak.names == ['chunknames'])):
            raise ValueError('The companion PAK contains files that may still use the old paths.')


def _check_writable(root):
    if window_game._game_running():
        raise ValueError('Close Marvel Rivals before fixing installed mods.')
    if mod_sandbox.clean_test_active(root):
        raise ValueError('Exit Clean Test mode before fixing installed mods.')


def _replace(root, package, paths, recipes, expected, history):
    from atelier import import_server

    if repatch_replace.capture(package) != expected:
        raise ValueError('The mod changed since it was scanned. Check the installed mods again.')
    _check_companion(package)
    with tempfile.TemporaryDirectory(prefix='atelier-installed-repair-') as directory:
        work = Path(directory)
        project, unpacked, output = (work / x for x in ('project', 'original', 'verified'))
        for x in (project, unpacked, output):
            x.mkdir()
        reader = container_retoc()
        aes = '0x' + config.get_aes_key()
        files = mod_inputs.stage(package, str(work / 'source'))
        if mod_inputs.password_problem(files, None):
            raise ValueError('This mod is locked. It was left unchanged.')
        staged_toc = next(path for path in files if path.casefold().endswith('.utoc'))
        repatch._unpack(reader, staged_toc, unpacked, aes)
        expected_assets = {MOUNT + p + '.uasset' for p in paths}
        actual = {p.relative_to(unpacked).as_posix() for p in unpacked.rglob('*.uasset')}
        if expected_assets != actual:
            raise ValueError('Unpacked assets did not match the original package directory.')
        material_expected = defaultdict(dict)
        private = {}
        with config.project_context(str(project)):
            # Resolve every scoped material against stock again immediately before staging.
            for old, bindings in recipes.items():
                old_ua = unpacked / (MOUNT + old + '.uasset')
                png = work / (Path(old).name + '.png')
                result = uat(['extract_texture', str(old_ua), str(png), '--usmap', config.USMAP])
                if result.returncode != 0 or not png.is_file():
                    raise ValueError('The old edited texture could not be decoded: ' + Path(old).name)
                encoded = png.read_bytes()
                size = _image_size(png)
                for owner, slot, template in bindings:
                    original = material.read_material_original(owner).get('textures') or {}
                    if original.get(slot) != template:
                        raise ValueError('A game material binding changed: ' + Path(owner).name + ' / ' + slot)
                    stock_size = _image_size(import_server.texture(template))
                    if stock_size != size:
                        raise ValueError(f'{Path(old).name}: edited texture is {size[0]}×{size[1]}; '
                                         f'current stock is {stock_size[0]}×{stock_size[1]}. No automatic resize.')
                    name = 'T_Repair_' + sha256((old + sha256(encoded).hexdigest()).encode()).hexdigest()[:16]
                    custom_texture.assign(owner, slot, png.name, encoded, template, str(project), name=name)
                    target = custom_texture.package_game_rel(owner, slot, name)
                    if target.casefold() in {p.casefold() for p in paths}:
                        raise ValueError('A private texture path is already present in this mod.')
                    private[target] = size
                    material_expected[owner][slot] = target
            for owner, changes in material_expected.items():
                material.stage_material(str(unpacked), owner, {}, {})
            # Remove only replaced texture package sets, from the disposable unpack directory.
            for old in recipes:
                dead = unpacked / (MOUNT + old + '.uasset')
                for ext in ('.uasset', '.uexp', '.ubulk', '.uptnl'):
                    dead.with_suffix(ext).unlink(missing_ok=True)

        out_base = output / Path(package.files['.utoc']).stem
        # Build a fresh companion as well: the old chunknames describe the removed packages.
        def pack(src, dst):
            dst.mkdir()
            result = uat(['create_mod_iostore', str(dst / out_base.name), str(src), '--usmap', config.USMAP])
            if result.returncode != 0:
                raise RuntimeError((result.stderr or result.stdout or 'Could not build the repaired package.')[-500:])

        cooked_repair.publish(unpacked, None, str(out_base), str(work), pack,
                              lambda src, dst: repatch._unpack(reader, src, dst, aes))
        readback = work / 'read-back'
        for owner, changes in material_expected.items():
            expected_slots = dict(material.read_material_original(owner).get('textures') or {})
            expected_slots.update(changes)
            checked = _read_slots(readback / (MOUNT + owner + '.uasset'), owner, work)
            if checked != expected_slots:
                raise ValueError('Material read-back did not preserve all intended links: ' + Path(owner).name)
        preserved = set(paths) - recipes.keys()
        for target in sorted(private.keys() | preserved):
            jobs.checkpoint()
            key = sha256(target.encode()).hexdigest()[:16]
            relative = MOUNT + target + '.uasset'
            before = _decoded_pixels(unpacked / relative, work / ('staged-' + key))
            after = _decoded_pixels(readback / relative, work / ('packed-' + key))
            if after != before or (target in private and after[0] != private[target]):
                raise ValueError('Texture pixels did not survive packing: ' + Path(target).name)
        def check_session():
            if _installed_root(config.get_mods_folder()) != root:
                raise ValueError('The configured mods folder changed during repair.')
            _check_writable(root)

        _, backup = repatch_replace.publish(
            package, expected, mod_inputs.iostore_outputs(str(out_base)), work,
            Path(config.ASSETS, 'repatch-backups'), check_session=check_session, history=history)
        return backup


def run(folder, *, replace=False):
    from atelier.handlers.texture import _build_lock

    with jobs.cancellable_lock(_REPAIR_LOCK):
        if replace:
            with jobs.cancellable_lock(_build_lock):
                return _run(folder, replace=True)
        return _run(folder, replace=False)


# Bound the number of repeated path strings saved in a job and sent to Activity.
_MAX_INLINE_CONFLICT_PATHS = 1024


class _ConflictReport:
    """Group shared assets once. Only the server decides which repairs to block."""

    def __init__(self, rows, owners):
        self.rows = rows
        self.owners = owners
        self.numbers = {row['name']: number for number, row in enumerate(rows)}
        self.assets = []
        self.asset_ids = {}
        self.indexed = sum(len(group) * (len(group) - 1) for group in owners.values()) > _MAX_INLINE_CONFLICT_PATHS

    def _asset(self, path, changed):
        # A planned path is relevant only if this repair also changes it. A
        # package that merely contains the asset sees the installed owners.
        key = path.casefold(), changed
        if key not in self.asset_ids:
            asset = {'path': path, 'installed': [], 'planned': []}
            for name, source in self.owners[key[0]].items():
                if source == 'installed' or changed:
                    asset[source].append(self.numbers[name])
            # The current mod itself is always one of these owners.
            if len(asset['installed']) + len(asset['planned']) > 1:
                self.asset_ids[key] = len(self.assets)
                self.assets.append(asset)
            else:
                self.asset_ids[key] = None
        return self.asset_ids[key]

    def record(self, row, paths, touched):
        conflicts = {}
        blocked = False
        shared = {path for path in paths if len(self.owners[path.casefold()]) > 1}
        for path in sorted(touched | shared, key=str.casefold):
            changed = path in touched
            number = self._asset(path, changed)
            if number is None:
                continue
            blocked |= changed
            asset = self.assets[number]
            if self.indexed:
                # Only store a second spelling when a mod differs in case.
                ref = number if asset['path'] == path else [number, path]
                row.setdefault('conflict_refs', []).append(ref)
                continue
            for source in ('installed', 'planned'):
                for owner in asset[source]:
                    other = self.rows[owner]['name']
                    if other == row['name']:
                        continue
                    match = conflicts.setdefault(other, {'name': other, 'paths': []})
                    match['paths'].append(path)
                    if source == 'planned':
                        match.setdefault('planned_paths', []).append(path)
        if conflicts:
            row['conflicts'] = [conflicts[key] for key in sorted(conflicts, key=str.casefold)]
        return blocked


def _run(folder, *, replace):
    try:
        root = _installed_root(folder)
        if replace:
            _check_writable(root)
        stock = {virtual[:-7] for virtual, _, mount in index_lookup().values()
                 if mount == MOUNT and virtual.endswith('.uasset')}
        if not stock or index.index_warnings():
            raise ValueError('The game index is incomplete. Check the game files in Settings.')
        if replace:
            repatch_replace.recover(root)
        packages = _scan(root)
        ready = _mapping_ready()
        history = repair_history.History()
        rows, owners, directories, staged = [], defaultdict(dict), {}, {}
        errors = (OSError, ValueError, RuntimeError, IndexError, KeyError, struct.error, subprocess.SubprocessError)
        for i, package in enumerate(packages):
            jobs.progress('Checking ' + package.name, i, len(packages))
            row = {'name': package.name}
            rows.append(row)
            try:
                paths = _directory(package)
                directories[package.name] = paths
                for path in paths:
                    owners[path.casefold()][package.name] = 'installed'
                if history.matches(package):
                    row.update(status='unchanged', already_fixed=True, reason='Already fixed. The mod files are unchanged.')
                    continue
                status, reason, recipes = plan(paths, stock)
                row.update(status=status, reason=reason)
                if status == 'repairable':
                    if not ready:
                        raise ValueError('Select the S11.5 (4190311) mapping and restart Atelier.')
                    if package.signed:
                        raise ValueError('A repair would invalidate the companion signature.')
                    _check_companion(package)
                    touched = {m for bindings in recipes.values() for m, _, _ in bindings}
                    touched.update(recipes)
                    snapshot = repatch_replace.capture(package) if replace else None
                    for path in touched:
                        owners[path.casefold()].setdefault(package.name, 'planned')
                    staged[package.name] = (recipes, touched, snapshot)
            except errors as exc:
                row.update(status='review', reason=str(exc))
        report = _ConflictReport(rows, owners)
        for package, row in zip(packages, rows):
            jobs.checkpoint()
            paths = directories.get(package.name, ())
            recipes, touched, snapshot = staged.get(package.name, (None, set(), None))
            blocked = report.record(row, paths, touched)
            if blocked:
                row.update(status='review', reason='This repair overlaps another installed mod.')
            elif row['status'] == 'unchanged' and (row.get('conflicts') or row.get('conflict_refs')):
                row.pop('already_fixed', None)
                row.update(status='review', reason='Another active mod uses the same assets.')
            if replace and recipes and not blocked:
                try:
                    backup = _replace(root, package, paths, recipes, snapshot, history)
                    row.update(status='repaired', backup=backup.name, backup_path=backup.as_posix(),
                               original_folder=(root / package.name).parent.as_posix(),
                               reason='Verified and replaced. Original backed up.')
                except errors as exc:
                    row.update(status='review', reason=str(exc))
        result = {'ok': True, 'mods': rows, 'checked': len(rows), 'replace': replace}
        if report.indexed:
            result['conflict_assets'] = report.assets
        return result
    except (OSError, ValueError, RuntimeError) as exc:
        return {'ok': False, 'error': str(exc)}
