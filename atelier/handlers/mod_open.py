# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Open a mod: read a cooked mod into assets you can understand and keep.

The mod's containers are discovered in a loose package, archive or folder, unpacked with retoc, and
every package is decoded to JSON with UAssetTool. Each asset is described by what it really is (its
top-level export's class, not its filename prefix), where it lives in the game, whether the game has
it, and which packages it references. Textures and material instances can then be added to the Mod
tray: one that overrides a game asset becomes an ordinary edit of it, and one that is new in the mod
becomes an added asset at the same path. Everything else is read only for now, with its JSON
available to save.

A read is cached by the selected file, the loose containers beside it, the installed game and the
mapping used to decode it. Reopening an unchanged mod and adding its assets reuse the decoded files. Only add_to_tray
writes the project, and it runs as a project job like any other import.
"""
import contextvars
from concurrent.futures import ThreadPoolExecutor
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile

from atelier import config, hostos, jobs, mod_archive, mod_inputs
from atelier.storage import atomic_json
from atelier.tools import retoc_key_invocation, retoc_unpack_failures, uat

VERSION = 4
_KEEP = 8                  # cached reads; older ones are removed when another mod is read
_DECODERS = 4              # UAssetTool processes decoding at once
_CONTAINERS = mod_inputs.CONTAINERS
_COMPANIONS = ('.uasset', '.uexp', '.ubulk', '.uptnl')

CLASS_KINDS = {
    'Texture2D': 'texture', 'TextureCube': 'texture', 'TextureRenderTarget2D': 'texture',
    'MaterialInstanceConstant': 'material', 'Material': 'material', 'MaterialFunction': 'material',
    'SkeletalMesh': 'mesh', 'StaticMesh': 'mesh', 'Skeleton': 'mesh', 'PhysicsAsset': 'mesh',
    'AnimSequence': 'animation', 'AnimMontage': 'animation', 'BlendSpace': 'animation',
    'BlendSpace1D': 'animation', 'AnimBlueprintGeneratedClass': 'animation',
    'AkAudioEvent': 'sound', 'AkAudioBank': 'sound', 'AkMediaAsset': 'sound',
    'SoundWave': 'sound', 'SoundCue': 'sound',
    'NiagaraSystem': 'effect', 'NiagaraEmitter': 'effect', 'ParticleSystem': 'effect',
    'CurveFloat': 'data', 'CurveLinearColor': 'data', 'CurveVector': 'data', 'DataTable': 'data',
    'StringTable': 'data', 'MaterialParameterCollection': 'data',
}
FILE_KINDS = {'.bnk': 'sound', '.wem': 'sound', '.ini': 'config', '.json': 'data', '.locres': 'data'}
_TEXT_FILES = ('.ini', '.json', '.txt')
# Bookkeeping that packers and mod managers leave in a pak's root; not part of the mod's content.
_ARTIFACTS = {'chunknames', 'patched_files'}
WHERE_LABELS = {'mod': 'in this mod', 'game': 'in the game', 'missing': 'not found in the game'}


# ── cache ────────────────────────────────────────────────────────────────────────────────────────

def mod_key(path, children=None, selection=None):
    """Include the same loose companions that the unpacker will copy."""
    st = os.stat(path)
    parts = [str(VERSION), os.path.normcase(os.path.realpath(path)), str(st.st_size),
             str(st.st_mtime_ns), str(config.USMAP or '')]
    if revision := config.asset_cache_revision():
        parts.append(revision)
    if children is not None or path.lower().endswith(_CONTAINERS):
        selected = os.path.normcase(os.path.abspath(path))
        for companion in children if children is not None else mod_inputs.loose_files(path):
            if os.path.normcase(os.path.abspath(companion)) == selected:
                continue
            info = os.stat(companion)
            parts.extend((os.path.normcase(companion), str(info.st_dev), str(info.st_ino),
                          str(info.st_size), str(info.st_mtime_ns), str(info.st_ctime_ns)))
    if selection:
        parts.append(selection)
    seed = '\n'.join(parts)
    return hashlib.sha256(seed.encode('utf-8')).hexdigest()[:24]


def _long(path):
    """Windows' verbatim form, so deep game paths inside the cache never hit the 260-character
    limit: retoc otherwise writes only the files whose paths happen to fit, and says nothing."""
    path = os.path.abspath(path)
    return '\\\\?\\' + path if hostos.IS_WINDOWS and not path.startswith('\\\\') else path


def _root():
    return _long(os.path.join(config._CACHE, 'mod-open'))


def _work(key):
    if not isinstance(key, str) or not re.fullmatch(r'[0-9a-f]{24}', key):
        raise ValueError('Open the mod again.')
    return os.path.join(_root(), key)


def load(key):
    """The saved read for key, or ValueError when it is gone (a cleared cache, a newer read)."""
    path = os.path.join(_work(key), 'manifest.json')
    try:
        with open(path, encoding='utf-8') as stream:
            manifest = json.load(stream)
    except (OSError, ValueError):
        raise ValueError('Open the mod again; Atelier no longer has this read.') from None
    if manifest.get('version') != VERSION or manifest.get('key') != key:
        raise ValueError('Open the mod again; Atelier no longer has this read.')
    return manifest


def _prune(keep):
    root = _root()
    try:
        entries = [os.path.join(root, name) for name in os.listdir(root) if name != keep]
    except OSError:
        return
    entries = sorted((p for p in entries if os.path.isdir(p)), key=os.path.getmtime, reverse=True)
    for path in entries[_KEEP - 1:]:
        shutil.rmtree(path, ignore_errors=True)


# ── reading ──────────────────────────────────────────────────────────────────────────────────────

def _walk(folder):
    return [os.path.join(d, name) for d, _dirs, names in os.walk(folder) for name in names]


def _retoc(tool, args):
    key_args, env = retoc_key_invocation(tool, config.get_aes_key())
    kwargs = {"capture_output": True, "timeout": 900}
    if env is not None:
        kwargs["env"] = env
    result = hostos.run_exe([tool, *key_args, *args], **kwargs)
    text = b'\n'.join(x for x in (result.stdout, result.stderr) if x).decode('utf-8', 'replace')
    return result.returncode, retoc_unpack_failures(text), text.strip()[-400:]


def _manifest_package_count(container):
    """Read the stock upstream CLI's IoStore inventory when available, independently of unpacking."""
    from atelier import tools
    tool = hostos.installed_tool(tools.RETOC)
    if not tool:
        return None
    try:
        with tempfile.TemporaryDirectory(prefix='atelier-mod-manifest-') as scratch:
            output = os.path.join(scratch, 'manifest.json')
            key_args, _ = retoc_key_invocation(tool, config.get_aes_key())
            result = hostos.run_exe([tool, *key_args,
                                     'manifest', container, '-o', output],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
            if result.returncode or os.path.getsize(output) > 16 * 1024**2:
                return None
            with open(output, encoding='utf-8') as stream:
                entries = json.load(stream)['oplog']['entries']
            return len({entry['packagestoreentry']['packagename'] for entry in entries})
    except (OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired):
        return None


def _unpack(container, out):
    """(files, problem). IoStore goes through Atelier's hardened retoc. A legacy pak is listed
    first and extracted only when every name stays inside out; whatever it writes must match."""
    os.makedirs(out, exist_ok=True)
    if container.lower().endswith('.utoc'):
        from atelier.tools import container_retoc
        code, failed, detail = _retoc(container_retoc(), [
            'unpack', container, '--game-paks-dir', config.PAKS, '--full-iostore-check', '-o', out,
        ])
        files = _walk(out)
        if code:
            return files, 'retoc could not unpack it: ' + (detail.splitlines()[-1] if detail else 'no details')
        if failed:
            return files, '%d files could not be unpacked.' % failed
        return files, None
    from atelier import legacy_pak, tools
    try:
        names, problem = legacy_pak.check(container)
    except legacy_pak.PakError as exc:
        return [], str(exc)
    if problem or not names:
        return [], problem
    # Legacy .pak extraction uses upstream retoc; IoStore extraction uses container_retoc().
    tool = hostos.installed_tool(tools.RETOC)
    if not tool:
        return [], 'The pak reader is missing. Repair the container tool in Settings → Tools.'
    code, failed, detail = _retoc(tool, ['unpack', container, '-o', out])
    files = _walk(out)
    expected = {'/'.join(legacy_pak.safe_parts(n)).lower() for n in names}
    written = {os.path.relpath(p, out).replace('\\', '/').lower() for p in files}
    if written - expected:
        for path in files:
            os.remove(path)
        return [], 'The pak wrote files its index does not list, so Atelier removed them.'
    if code or len(written) < len(expected):
        return files, '%d of %d files could not be unpacked.' % (len(expected) - len(written), len(expected))
    return files, None


def package_path(raw):
    """Unpacked path (from its mount) to its Unreal package path, the path FModel and the JSON use."""
    raw = raw.replace('\\', '/')
    stem = re.sub(r'\.[^./]+$', '', raw)
    low = stem.lower()
    if low.startswith('marvel/content/'):
        return '/Game/' + stem[len('marvel/content/'):]
    plugin = re.match(r'(?i)marvel/plugins/(?:.+/)?([^/]+)/content/(.*)$', stem)
    if plugin:
        return '/' + plugin.group(1) + '/' + plugin.group(2)
    if low.startswith('engine/content/'):
        return '/Engine/' + stem[len('engine/content/'):]
    return '/' + stem


def _virtual(raw):
    from atelier.index import _virtual_path
    vp, _prefix = _virtual_path(raw)
    return vp


def _game_rel_of(path):
    """Unreal package path to the index's virtual path (no extension), or None outside /Game/."""
    if path.startswith('/Game/'):
        vp = _virtual('Marvel/Content/' + path[len('/Game/'):] + '.uasset')
    elif path.startswith('/Engine/'):
        vp = _virtual('Engine/Content/' + path[len('/Engine/'):] + '.uasset')
    else:
        return None
    return vp[:-len('.uasset')] if vp and vp.lower().endswith('.uasset') else None


def describe_package(doc, name):
    """(class, references, parent) from a package's UAssetTool JSON."""
    imports = doc.get('Imports') or []
    exports = doc.get('Exports') or []

    def imported(index):
        return imports[-index - 1] if isinstance(index, int) and index < 0 and -index <= len(imports) else None

    def package_of(index):
        for _ in range(64):
            entry = imported(index)
            if entry is None:
                return None
            if not entry.get('OuterIndex'):
                return entry.get('ObjectName')
            index = entry['OuterIndex']
        return None

    tops = [e for e in exports if not e.get('OuterIndex')]
    main = next((e for e in tops if e.get('ObjectName') == name), tops[0] if tops else None)
    cls = None
    if main:
        index = main.get('ClassIndex')
        entry = imported(index)
        if entry:
            cls = entry.get('ObjectName')
        elif isinstance(index, int) and 0 < index <= len(exports):
            cls = exports[index - 1].get('ObjectName')
    references = []
    for entry in imports:
        path = entry.get('ObjectName') or ''
        if (entry.get('ClassName') == 'Package' and not entry.get('OuterIndex') and path.startswith('/')
                and not path.startswith('/Script/') and path not in references):
            references.append(path)
    parent = None
    for prop in (main or {}).get('Data') or []:
        if isinstance(prop, dict) and prop.get('Name') == 'Parent' and isinstance(prop.get('Value'), int):
            parent = package_of(prop['Value'])
    return cls, references, parent


def _editability(kind, cls, game_rel, in_game):
    """(editable, how, reason). how is 'edit' (overrides a game asset) or 'add' (new at its path)."""
    if kind == 'texture' and cls != 'Texture2D':
        return False, None, 'Only 2D textures can be added. Cubemaps and render targets stay read only.'
    if kind == 'material' and cls != 'MaterialInstanceConstant':
        return False, None, 'Only material instances can be added. Base materials and functions stay read only.'
    if kind not in ('texture', 'material'):
        return False, None, None
    if not game_rel:
        return False, None, 'This asset is outside the game content Atelier edits.'
    if in_game:
        return True, 'edit', None
    from atelier import added_assets
    folder, name = game_rel.rsplit('/', 1) if '/' in game_rel else ('', game_rel)
    try:
        added_assets.asset_path(kind, folder, name, exact_name=True)
    except ValueError as exc:
        return False, None, 'New in this mod, at a path Atelier cannot add assets to: ' + str(exc)
    return True, 'add', None


def _project_zip_inventory(source):
    """Inspect names only. Never unpack, parse or trust a project received as a ZIP."""
    if not source.lower().endswith('.zip') or not os.path.isfile(source):
        return None
    projects, sample, count = 0, [], 0
    # Apply the same archive limits and regular-file checks as cooked mods.
    for name, _size, regular, _blocks in mod_archive.entries(source):
        if not regular:
            continue
        parts = name.replace('\\', '/').split('/')
        if any(part in ('', '.', '..') or ':' in part or any(ord(c) < 32 for c in part) for part in parts):
            continue
        if len(parts) in (2, 3) and parts[-2:] == ['.atelier', 'project.json']:
            projects += 1
        count += 1
        if len(sample) < 100:
            sample.append('/'.join(parts)[:512])
    return {'projects': projects, 'files': count, 'sample': sample} if projects else None


def read_mod(source, unlock=None, selection=None):
    """Read one package, or return the available choices for a mixed input."""
    from atelier.inflight import key_lock
    if not source or not os.path.exists(source):
        return {'ok': False, 'error': 'Choose a mod file or folder first.'}
    if not os.path.isdir(source) and not source.lower().endswith(mod_inputs.INPUTS):
        return {'ok': False, 'error': 'Choose a .pak, .utoc, .ucas, .zip, .7z, .rar or mod folder.'}
    if selection is not None and (not isinstance(selection, str) or not re.fullmatch(r'[0-9a-f]{24}', selection)):
        return {'ok': False, 'error': 'Choose a package from the mod again.'}
    try:
        children = mod_inputs.folder_inputs(source) if os.path.isdir(source) else None
        key = mod_key(source, children, selection)
        work = _work(key)
        src = os.path.join(work, 'src')
        with key_lock('mod-open', key):
            try:
                manifest = load(key)
            except ValueError:
                manifest = None
            if manifest is not None and os.path.isdir(src):
                problem = mod_inputs.password_problem(_walk(src), unlock)
                if problem:
                    return {'ok': False, 'locked': True, 'error': problem}
                return {'ok': True, 'manifest': manifest}

            jobs.progress('Finding mod packages…')
            packages = mod_inputs.catalog(source, children)
            if not packages:
                inventory = _project_zip_inventory(source) if selection is None else None
                if inventory:
                    return {'ok': True, 'project_archive': inventory}
                return {'ok': False, 'error': 'There is no .pak, .ucas or .utoc in this selection.'}
            if len(packages) > 1 and selection is None:
                return {'ok': True, 'choices': [{'id': p.id, 'name': p.name} for p in packages]}
            package = packages[0] if selection is None else next((p for p in packages if p.id == selection), None)
            if package is None:
                return {'ok': False, 'error': 'The chosen package changed. Choose the mod again.'}

            shutil.rmtree(work, ignore_errors=True)
            os.makedirs(work)
            _prune(key)
            try:
                jobs.progress('Preparing the selected package…')
                containers = mod_inputs.stage(package, src)
                problem = mod_inputs.password_problem(containers, unlock)
                if problem:
                    return {'ok': False, 'locked': True, 'error': problem}
                manifest = _read_into(source, key, work, package, containers)
                atomic_json(os.path.join(work, 'manifest.json'), manifest)
            finally:
                if not os.path.isfile(os.path.join(work, 'manifest.json')):
                    shutil.rmtree(work, ignore_errors=True)
            return {'ok': True, 'manifest': manifest}
    except (OSError, ValueError, RuntimeError) as error:
        return {'ok': False, 'error': str(error)}


def _unpack_files(work, package, containers, *, strict=False):
    jobs.progress('Unpacking the mod…')
    stems = {c.rsplit('.', 1)[0].lower() for c in containers if c.lower().endswith('.utoc')}
    targets = [c for c in containers if c.lower().endswith('.utoc') or
               (c.lower().endswith('.pak') and c.rsplit('.', 1)[0].lower() not in stems)]
    # An IoStore mod's .pak is usually a stub, but unpack it too: it can carry loose files.
    targets += [c for c in containers if c.lower().endswith('.pak') and c not in targets]
    report, files = [], {}
    for n, container in enumerate(targets):
        jobs.checkpoint()
        out = os.path.join(work, 'unpacked', str(n))
        extension = os.path.splitext(container)[1].lower()
        with mod_inputs.native_input(container) as native:
            count = _manifest_package_count(native) if extension == '.utoc' else None
            if count:
                jobs.progress('Unpacking %d indexed packages…' % count)
            found, problem = _unpack(native, out)
        stub = container.lower().endswith('.pak') and container.rsplit('.', 1)[0].lower() in stems
        found = [p for p in found if os.path.relpath(p, out).replace('\\', '/').lower() not in _ARTIFACTS]
        package_stem, package_extension = os.path.splitext(package.name)
        name = package.name if extension == package_extension.lower() else package_stem + extension
        entry = {'name': name, 'files': len(found)}
        if count is not None:
            entry['indexed_packages'] = count
        if problem and not (stub and not found):
            entry['problem'] = problem
        elif not found and not stub:
            entry['problem'] = 'This container lists no files. Its author may have protected it.'
        report.append(entry)
        for path in found:
            raw = os.path.relpath(path, out).replace('\\', '/')
            if strict and raw.lower() in files:
                raise ValueError('A package appears more than once in this mod. The comparison would be ambiguous.')
            files[raw.lower()] = (raw, path)          # a later container wins, as in the game
    if not targets:
        report.append({'name': package.name, 'files': 0, 'problem': 'This .ucas needs a matching .utoc file.'})
    return report, files


def read_one_texture(package, work, matches):
    """Use the Open Mod readers in a private directory, without replacing any saved reads."""
    containers = mod_inputs.stage(package, os.path.join(work, 'src'))
    if mod_inputs.password_problem(containers, None):
        raise ValueError('This mod is locked. Open Mod can inspect it with its password.')
    report, files = _unpack_files(work, package, containers, strict=True)
    candidates = [(raw, path) for key, (raw, path) in files.items()
                  if key.endswith('.uasset') and matches(raw)]
    if len(candidates) != 1 or any(row.get('problem') for row in report):
        raise ValueError('Could not read one unambiguous texture from this mod.')
    raw, path = candidates[0]
    name = os.path.basename(raw)[:-len('.uasset')]
    doc, _ = _decode(path, name, os.path.join(work, 'decode'))
    if not doc or describe_package(doc, name)[0] != 'Texture2D':
        raise ValueError('Only readable 2D textures can be compared.')
    asset = {'name': name, 'files': [os.path.relpath(path, work).replace('\\', '/')]}
    return _decode_png(work, asset, work)


def _read_into(source, key, work, package, containers):
    report, files = _unpack_files(work, package, containers)

    packages, loose = {}, []
    for low, (raw, path) in files.items():
        stem, ext = os.path.splitext(low)
        if ext in _COMPANIONS:
            packages.setdefault(stem, {})[ext] = (raw, path)
        else:
            loose.append((raw, path))

    from atelier.index import index_lookup
    lookup = index_lookup()
    mod_paths = {package_path(parts['.uasset'][0]).lower() for parts in packages.values() if '.uasset' in parts}
    assets, decode = [], []
    for stem in sorted(packages, key=lambda s: s.rsplit('/', 1)[-1]):
        parts = packages[stem]
        if '.uasset' not in parts:
            continue
        raw, path = parts['.uasset']
        vp = _virtual(raw)
        game_rel = vp[:-len('.uasset')] if vp and vp.lower().endswith('.uasset') else None
        asset = {'id': 'a%d' % len(assets), 'name': os.path.basename(raw)[:-len('.uasset')],
                 'path': package_path(raw), 'game_rel': game_rel,
                 'in_game': bool(vp and vp.lower() in lookup),
                 'files': [os.path.relpath(p, work).replace('\\', '/') for _r, p in parts.values()],
                 'size': sum(os.path.getsize(p) for _r, p in parts.values())}
        assets.append(asset)
        decode.append((asset, path))
    for raw, path in sorted(loose):
        ext = os.path.splitext(raw)[1].lower()
        vp = _virtual(raw)
        assets.append({'id': 'a%d' % len(assets), 'name': os.path.basename(raw), 'path': '/' + raw,
                       'game_rel': None, 'in_game': bool(vp and vp.lower() in lookup), 'kind': FILE_KINDS.get(ext, 'other'),
                       'class': ext.lstrip('.').upper() + ' file' if ext else 'File', 'references': [],
                       'parent': None, 'editable': False, 'how': None, 'reason': None, 'json': False,
                       'text': ext in _TEXT_FILES and os.path.getsize(path) <= 4 * 1024 * 1024,
                       'files': [os.path.relpath(path, work).replace('\\', '/')], 'size': os.path.getsize(path)})

    os.makedirs(os.path.join(work, 'json'))
    done = 0
    jobs.progress('Reading assets…', 0, len(decode))

    def task(item):
        asset, path = item
        return asset, _decode(path, asset['name'], os.path.join(work, 'decode', asset['id']))

    with ThreadPoolExecutor(max_workers=_DECODERS) as pool:
        # Each task runs in a copy of this context, so cancelling the job stops its tools too.
        futures = [pool.submit(contextvars.copy_context().run, task, item) for item in decode]
        for future in futures:
            asset, (doc, error) = future.result()
            done += 1
            jobs.checkpoint()
            jobs.progress('Reading ' + asset['name'], done, len(decode))
            _describe(asset, doc, error, work, mod_paths, lookup)
    shutil.rmtree(os.path.join(work, 'decode'), ignore_errors=True)
    return {'version': VERSION, 'key': key, 'name': os.path.splitext(os.path.basename(package.name))[0],
            'source': source.replace('\\', '/'), 'read_at': datetime.datetime.now().isoformat(timespec='seconds'),
            'containers': report, 'assets': assets}


def _decode(uasset, name, out):
    os.makedirs(out, exist_ok=True)
    result = uat(['to_json', os.path.abspath(uasset), config.USMAP, os.path.abspath(out)])
    path = os.path.join(out, name + '.json')
    if not os.path.isfile(path):
        return None, (result.stderr or result.stdout or 'UAssetTool produced no JSON').strip()[-300:]
    try:
        with open(path, encoding='utf-8-sig') as stream:
            return json.load(stream), None
    except ValueError as exc:
        return None, 'UAssetTool wrote JSON Atelier could not read: ' + str(exc)


def _describe(asset, doc, error, work, mod_paths, lookup):
    if doc is None:
        asset.update(kind='other', **{'class': None}, references=[], parent=None, editable=False,
                     how=None, json=False, reason='Atelier could not read this package: ' + error)
        return
    atomic_json(os.path.join(work, 'json', asset['id'] + '.json'), doc)
    cls, references, parent = describe_package(doc, asset['name'])
    if isinstance(doc.get('FolderName'), str) and doc['FolderName'].startswith('/'):
        asset['path'] = doc['FolderName']
    kind = CLASS_KINDS.get(cls, 'other')
    refs = []
    for path in references:
        game_rel = _game_rel_of(path)
        where = ('mod' if path.lower() in mod_paths else
                 'game' if game_rel and (game_rel + '.uasset').lower() in lookup else
                 'missing' if game_rel else None)
        refs.append({'path': path, 'where': where})
    editable, how, reason = _editability(kind, cls, asset['game_rel'], asset['in_game'])
    asset.update(kind=kind, **{'class': cls}, references=refs, parent=parent, editable=editable,
                 how=how, reason=reason, json=True)


def present(manifest):
    """The read as the page shows it: no cache paths, plus whether each asset is in the Mod tray."""
    def in_tray(game_rel):
        if not game_rel:
            return False
        try:
            bases = (config.project_base(game_rel), config.project_base_legacy(game_rel))
        except ValueError:
            return False
        return any(os.path.exists(base + ext) for base in bases for ext in ('.png', '.json', '.asset.json'))
    assets = [{**{k: v for k, v in asset.items() if k != 'files'}, 'in_tray': in_tray(asset['game_rel'])}
              for asset in manifest['assets']]
    # A missing texture may be an intentional addition, or the old half of a
    # game move. Don't suggest repair when this package already connects it.
    from atelier import texture_history
    from atelier.handlers.texture_repair import _history
    connected = {ref['path'].removeprefix('/Game/Marvel/') for asset in assets if asset['kind'] == 'material'
                 for ref in asset.get('references', ()) if ref['where'] == 'mod'}
    unlinked = [asset for asset in assets if asset['kind'] == 'texture' and asset.get('how') == 'add'
                and asset['game_rel'] not in connected]
    if unlinked:
        retired = texture_history.retired()
        for asset in unlinked:
            path = asset['game_rel']
            if path in texture_history.RELOCATIONS or path in retired or path in _history() or texture_history.moves_for(path):
                asset['repair_suggested'] = True
    return {**{k: v for k, v in manifest.items() if k != 'assets'}, 'assets': assets}


# ── adding to the Mod tray ───────────────────────────────────────────────────────────────────────

def _package_base(work, asset):
    uasset = next(f for f in asset['files'] if f.lower().endswith('.uasset'))
    return os.path.join(work, *uasset.split('/'))[:-len('.uasset')]


def _project_target(game_rel, ext):
    """The project file to write: an existing legacy flat file keeps its place, as _import_base does."""
    new, legacy = config.project_base(game_rel), config.project_base_legacy(game_rel)
    return legacy + ext if os.path.exists(legacy + ext) and not os.path.exists(new + ext) else new + ext


def _decode_png(work, asset, temporary):
    base = _package_base(work, asset)
    png = os.path.join(temporary, asset['name'] + '.png')
    result = uat(['extract_texture', base + '.uasset', png, '--usmap', config.USMAP])
    if not os.path.isfile(png):
        raise ValueError('Atelier could not decode this texture: ' +
                         (result.stderr or result.stdout or 'no image was written').strip()[-300:])
    return png


def _add_texture(work, asset):
    with tempfile.TemporaryDirectory(prefix='mod-texture-', dir=work) as temporary:
        png = _decode_png(work, asset, temporary)
        target = _project_target(asset['game_rel'], '.png')
        os.makedirs(os.path.dirname(target), exist_ok=True)
        staged = target + '.mod-open.tmp'
        shutil.copyfile(png, staged)
        os.replace(staged, target)
    return None


def _template(name):
    """The game texture a new mod texture was most likely made from: its name with trailing parts
    removed one at a time (T_X_D_Brown, then T_X_D), in the main game content."""
    from atelier.index import by_basename
    parts = name.split('_')
    for end in range(len(parts) - 1, 1, -1):
        found = [gr for gr in by_basename('_'.join(parts[:end]))
                 if not gr.lower().startswith(('marvel_lq/', 'plugins/'))]
        if found:
            return found[0]
    return None


def _add_material(work, asset, new_textures, imported_textures):
    from atelier.handlers.material import import_mod_material, texture_slot_path, unique_texture_slots
    with open(os.path.join(work, 'json', asset['id'] + '.json'), encoding='utf-8') as stream:
        doc = json.load(stream)
    # Stock overrides already have a working game path. Only newly added
    # textures need a project link, regardless of their filename prefix.
    bundled = new_textures & {ref['path'].removeprefix('/Game/Marvel/')
                              for ref in asset['references'] if ref['where'] == 'mod'}
    selected = imported_textures & bundled
    links = {}
    if selected:
        for name, slot in unique_texture_slots(doc, asset['game_rel']).items():
            if (path := texture_slot_path(slot, unresolved=True)) in selected:
                links[name] = path
    missing = any(ref['where'] == 'missing' for ref in asset['references'])
    complete = not missing and not (bundled - set(links.values()))
    import_mod_material(asset['game_rel'], doc, links, complete=complete)
    if missing:
        return 'Some references are missing. Only matching settings were added. Try Repatch a mod and open the repaired copy.'
    if bundled - set(links.values()):
        return 'Some texture links were left unchanged. Select the material and its new textures together.'
    if links:
        return 'Kept the links to the imported textures. Include them when exporting this material.'
    return None


def _add_new(work, asset):
    from atelier import added_assets
    base = _package_base(work, asset)
    folder, name = asset['game_rel'].rsplit('/', 1) if '/' in asset['game_rel'] else ('', asset['game_rel'])
    files = [base + ext for ext in _COMPANIONS if os.path.isfile(base + ext)]
    try:
        added_assets.add(asset['kind'], folder, name, files=files, exact_name=True)
        return 'New in this mod, so it was added as your own asset at the same path.'
    except (ValueError, RuntimeError) as exc:
        template = _template(name) if asset['kind'] == 'texture' else None
        if not template:
            raise ValueError('New in this mod, and Atelier could not add it as your own asset: ' + str(exc)) from None
    # Some cooked textures can't be copied as they are; their image can be, on the game texture
    # they were made from.
    with tempfile.TemporaryDirectory(prefix='mod-texture-', dir=work) as temporary:
        png = _decode_png(work, asset, temporary)
        added_assets.add('texture', folder, name, source=template, files=[png], exact_name=True)
    return ('New in this mod, so it was added as your own asset at the same path, from its image '
            'on the game texture %s.' % template.rsplit('/', 1)[-1])


def add_to_tray(key, ids):
    """Add the chosen assets to the active project. Returns {ok, added, skipped}."""
    manifest = load(key)
    work = _work(key)
    wanted = set(ids or ())
    chosen = [a for a in manifest['assets'] if a['id'] in wanted]
    if not chosen:
        return {'ok': False, 'error': 'Choose at least one asset to add.', 'added': [], 'skipped': []}
    # The asset list is alphabetical. Import textures before deciding which
    # material links can safely survive a project edit and another export.
    chosen.sort(key=lambda asset: asset['kind'] != 'texture')
    new_textures = {a['game_rel'] for a in manifest['assets']
                    if a['kind'] == 'texture' and a.get('how') == 'add'}
    imported_textures = set()
    added, skipped = [], []
    for n, asset in enumerate(chosen):
        jobs.checkpoint()
        jobs.progress('Adding ' + asset['name'], n, len(chosen))
        row = {'id': asset['id'], 'name': asset['name'], 'kind': asset['kind'], 'game_rel': asset['game_rel']}
        if not asset.get('editable'):
            skipped.append({**row, 'reason': asset.get('reason') or 'Atelier cannot add this kind of asset yet.'})
            continue
        try:
            if asset['how'] == 'add':
                note = _add_new(work, asset)
                if asset['kind'] == 'texture':
                    imported_textures.add(asset['game_rel'])
            elif asset['kind'] == 'texture':
                note = _add_texture(work, asset)
            else:
                note = _add_material(work, asset, new_textures, imported_textures)
            added.append({**row, **({'note': note} if note else {})})
        except jobs.Cancelled:
            raise
        except Exception as exc:
            skipped.append({**row, 'reason': str(exc) or exc.__class__.__name__})
    jobs.progress('Finished', len(chosen), len(chosen))
    result = {'ok': bool(added), 'added': added, 'skipped': skipped, 'mod': manifest['name']}
    if not added:
        result['error'] = 'Nothing was added to the Mod tray.'
    return result


# ── saving JSON ──────────────────────────────────────────────────────────────────────────────────

def _safe(name):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).strip(' .') or 'mod'


def _unique(path):
    stem, ext = os.path.splitext(path)
    n = 2
    while os.path.exists(path):
        path = '%s (%d)%s' % (stem, n, ext)
        n += 1
    return path


def summary(manifest, assets):
    """A Markdown guide to the saved files: what each asset is and what it references."""
    lines = ['# ' + manifest['name'], '',
             'Read by Atelier from `%s` on %s.' % (os.path.basename(manifest['source']), manifest['read_at'][:10]),
             '', 'Paths are Unreal package paths. In FModel, `/Game/` is `Marvel/Content/` and each '
             'JSON file is the package as UAssetTool reads it.', '',
             '| Asset | Class | Path | In the game |', '| --- | --- | --- | --- |']
    for a in assets:
        lines.append('| %s | %s | `%s` | %s |' % (a['name'], a.get('class') or a['kind'], a['path'],
                                                  'yes, this mod replaces it' if a['in_game'] else 'no, new in this mod'))
    for a in assets:
        lines += ['', '## ' + a['name'], '', '- Class: ' + (a.get('class') or a['kind']), '- Path: `%s`' % a['path']]
        if a.get('parent'):
            lines.append('- Parent material: `%s`' % a['parent'])
        if a.get('references'):
            lines.append('- References:')
            lines += ['  - `%s` (%s)' % (r['path'], WHERE_LABELS.get(r['where'], 'outside the game content'))
                      for r in a['references']]
    return '\n'.join(lines) + '\n'


def save_json(key, dest, ids=None):
    """Save JSON for the chosen assets (all when ids is None) under dest. One asset saves one file;
    several save a folder mirroring the game paths, with a summary and the mod's text files."""
    manifest = load(key)
    work = _work(key)
    if not dest or not os.path.isdir(dest):
        raise ValueError('Choose a folder to save into.')
    wanted = None if ids is None else set(ids)
    assets = [a for a in manifest['assets'] if (wanted is None or a['id'] in wanted) and (a.get('json') or a.get('text'))]
    if not assets:
        raise ValueError('There is nothing to save as JSON.')

    def source(asset):
        if asset.get('json'):
            return os.path.join(work, 'json', asset['id'] + '.json'), '.json'
        return os.path.join(work, *asset['files'][0].split('/')), ''

    if wanted is not None and len(assets) == 1:
        path, ext = source(assets[0])
        target = _unique(os.path.join(dest, _safe(assets[0]['name']) + ext))
        shutil.copyfile(path, target)
        return {'ok': True, 'path': target, 'saved': 1}
    folder = _unique(os.path.join(dest, _safe(manifest['name']) + ' (JSON)'))
    os.makedirs(folder)
    for asset in assets:
        path, ext = source(asset)
        parts = [_safe(p) for p in asset['path'].strip('/').split('/') if p not in ('', '.', '..')]
        target = _long(os.path.join(folder, *parts) + ext)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(path, target)
    with open(os.path.join(folder, 'README.md'), 'w', encoding='utf-8') as stream:
        stream.write(summary(manifest, [a for a in assets if a.get('json')]))
    return {'ok': True, 'path': folder, 'saved': len(assets)}
