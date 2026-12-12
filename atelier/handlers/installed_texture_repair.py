"""Backed-up repair of installed texture-only mods using reviewed stock bindings."""
from collections import Counter, defaultdict
from hashlib import file_digest, sha256
import os
from pathlib import Path
import shutil
import stat
import struct
import subprocess
import tempfile
import threading

from PIL import Image

from atelier import config, jobs, legacy_pak, mod_inputs, mod_sandbox, window_game
from atelier.handlers import cooked_repair, custom_texture, material, material_rebuild, repatch, repatch_replace
from atelier.index import _virtual_path, index_lookup
from atelier.tools import container_retoc, uat

_REPAIR_LOCK = threading.Lock()

MOUNT = 'Marvel/Content/Marvel/'
_ULTRON = 'Characters/1028/1028500/'
_SHARED = 'Characters/Common/Textures/'
_MAPPING = '5.3.2-4190311+++depot_marvel+S11.5_release-Marvel.usmap'
_MAPPING_HASH = '893e3c1f2dccb1e8e4cb9c7d091c4fcbe66a5d6e4df21702043db8206c95866a'

# 4159728 stock path -> 4190311 Gameplay/Lobby material, parameter and live stock input.
# These are exact bindings checked against the installed S11.5 game, not basename guesses.
# Never retarget the shared input itself, even if a recipe has only one material.
RELOCATIONS = {
    _ULTRON + 'Textures/T_1028500_' + old: tuple(
        (_ULTRON + 'Materials/' + form + 'MI_1028500_' + owner, slot, _SHARED + new)
        for form in ('', 'Lobby/'))
    for old, owner, slot, new in (
        ('Body_D', 'Body', 'BaseColor', 'T_Common_Body_D_1028'),
        ('Equip_01_D', 'Equip_01', 'BaseColor', 'T_Common_Equip_01_D_1028'),
        ('Equip_02_D', 'Equip_02', 'BaseColor', 'T_Common_Equip_02_D_1028_1037'),
        ('Equip_03_D', 'Equip_03', 'BaseColor', 'T_Common_Equip_03_D_1028'),
        ('Equip_03_S', 'Equip_03', 'SpecularTexture', 'CommonDedup/T_Common_Equip_03_S_1028'),
        ('Equip_04_D', 'Equip_04', 'BaseColor', 'CommonDedup/T_Common_Equip_04_D_1028'),
        ('Head_D', 'Head', 'BaseColor', 'T_Common_Head_D_1028_1037'),
    )
}
for size in ('Giant', 'Micro'):
    folder = _ULTRON + f'Weapons/SK_EQPT_1028500_{size}UAV/'
    stem = f'1028500_{size}UAV_Weapon'
    RELOCATIONS[folder + f'Textures/T_{stem}_D'] = (
        (folder + f'Materials/MI_{stem}', 'BaseColor', _SHARED + 'CommonDedup/T_Common_GiantUAV_Weapon_D_2'),
    )


# Exact old paths from standalone pre-11.5 packages and current stock slot bindings.
# A recipe is only a candidate: dimensions and package read-back still gate replacement.
for old, owner, slot, new in (
    ('1058/1058001/Textures/T_1058001_Head_D', 'Head', 'BaseColor', 'T_Common_Head_D_1058'),
    ('1055/1055001/Texture/T_1055001_Head_N', 'Head', 'Normal', 'T_Common_Head_N_1055'),
    ('1048/1048304/Textures/T_1048304_Body_D', 'Body', 'BaseColor', 'T_Common_Body_D_1048_312'),
    ('1063/1063001/Textures/T_1063001_Equip_01_D', 'Equip_01', 'BaseColor', 'T_Common_Equip_01_D_1063'),
    ('1063/1063001/Textures/T_1063001_Equip_02_D', 'Equip_02', 'BaseColor', 'CommonDedup/T_Common_Equip_02_D_1063'),
    ('1063/1063001/Textures/T_1063001_Equip_03_D', 'Equip_03', 'BaseColor', 'T_Common_Equip_03_D_1063'),
):
    hero, costume, *_ = old.split('/')
    RELOCATIONS['Characters/' + old] = tuple(
        (f'Characters/{hero}/{costume}/Materials/{form}MI_{costume}_{owner}', slot, _SHARED + new)
        for form in ('', 'Lobby/')
    )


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


def _replace(root, package, paths, recipes, expected):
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
        if Path(config.get_mods_folder() or '.').resolve() != root:
            raise ValueError('The configured mods folder changed during repair.')
        _, backup = repatch_replace.publish(
            package, expected, mod_inputs.iostore_outputs(str(out_base)), work,
            Path(config.ASSETS, 'repatch-backups'))
        return backup.name


def run(folder, *, replace=False):
    from atelier.handlers.texture import _build_lock

    with jobs.cancellable_lock(_REPAIR_LOCK):
        if replace:
            with jobs.cancellable_lock(_build_lock):
                return _run(folder, replace=True)
        return _run(folder, replace=False)


def _run(folder, *, replace):
    try:
        root = _installed_root(folder)
        if replace and window_game._game_running():
            raise ValueError('Close Marvel Rivals before fixing installed mods.')
        if replace and mod_sandbox.scan_installed_mods(root).get('clean_test'):
            raise ValueError('Exit Clean Test mode before fixing installed mods.')
        if replace:
            repatch_replace.recover(root)
        packages = _scan(root)
        stock = {virtual[:-7] for virtual, _, mount in index_lookup().values()
                 if mount == MOUNT and virtual.endswith('.uasset')}
        if not stock:
            raise ValueError('Atelier could not read the stock asset index.')
        ready = _mapping_ready()
        staged, rows, counts = [], [], Counter()
        errors = (OSError, ValueError, RuntimeError, IndexError, KeyError, struct.error, subprocess.SubprocessError)
        for i, package in enumerate(packages):
            jobs.progress('Checking ' + package.name, i, len(packages))
            row = {'name': package.name}
            rows.append(row)
            try:
                paths = _directory(package)
                counts.update(p.casefold() for p in paths)
                status, reason, recipes = plan(paths, stock)
                row.update(status=status, reason=reason)
                if status == 'repairable':
                    if not ready:
                        raise ValueError('Select the S11.5 (4190311) mapping and restart Atelier.')
                    if package.signed:
                        raise ValueError('A repair would invalidate the companion signature.')
                    _check_companion(package)
                    touched = {m.casefold() for bindings in recipes.values() for m, _, _ in bindings}
                    touched.update(p.casefold() for p in recipes)
                    snapshot = repatch_replace.capture(package) if replace else None
                    staged.append((package, paths, recipes, touched, snapshot, row))
            except errors as exc:
                row.update(status='review', reason=str(exc))
        planned_targets = Counter(key for _, _, _, touched, _, _ in staged for key in touched)
        for package, paths, recipes, touched, snapshot, row in staged:
            other_paths = counts - Counter(p.casefold() for p in paths)
            if any(other_paths[key] or planned_targets[key] > 1 for key in touched):
                row.update(status='review', reason='Another installed mod overlaps these assets.')
                continue
            if replace:
                try:
                    row.update(status='repaired', backup=_replace(root, package, paths, recipes, snapshot),
                               reason='Verified and replaced. Original backed up.')
                except errors as exc:
                    row.update(status='review', reason=str(exc))
        return {'ok': True, 'mods': rows, 'checked': len(rows)}
    except (OSError, ValueError, RuntimeError) as exc:
        return {'ok': False, 'error': str(exc)}
