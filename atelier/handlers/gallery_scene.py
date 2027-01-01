# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Translate installed UE Hero Gallery assets to an Atelier scene bundle."""

import hashlib
import json
import math
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from threading import Lock


_GAME = '/Game/Marvel/'
_LOBBY = 'Maps/Lobby/'
_COMMON = _LOBBY + 'Lobby_HeroDetail_Common'
_PLANE = '/Engine/BasicShapes/Plane'
_TRANSFORMS = {
    'location': ('RelativeLocation', 'XYZ', (0, 0, 0)),
    'rotation': ('RelativeRotation', ('Pitch', 'Yaw', 'Roll'), (0, 0, 0)),
    'scale': ('RelativeScale3D', 'XYZ', (1, 1, 1)),
}


def _properties(rows):
    return {p['Name']: p.get('Value') for p in rows
            if isinstance(p, dict) and 'Name' in p} if isinstance(rows, list) else {}


def _soft_package(value):
    if isinstance(value, list):
        value = next(iter(_properties(value).values()), None)
    if isinstance(value, dict) and isinstance(value.get('AssetPath'), dict):
        return value['AssetPath'].get('PackageName', '')
    return ''


def _game_path(path):
    if not isinstance(path, str) or not path.casefold().startswith(_GAME.casefold()):
        return None
    relative = path[len(_GAME):]
    return relative if all(p and p not in ('.', '..') for p in relative.split('/')) and '\\' not in relative else None


def gallery_colour_id(row, actor):
    """An empty Identifier is usable only with an exact costume row and ShowBP."""
    if not isinstance(row, str):
        return None
    match = re.fullmatch(r'(10[0-9]{2})([0-9]{3})0', row)
    if not match or match[2] == '000':
        return None
    skin = row[:7]
    expected = f'Characters/{match[1]}/{skin}/{skin}_ShowBP'
    return skin if _game_path(_soft_package(actor)) == expected else None


def skin_scenes(document):
    """Index the game's actual (skin, shape) keys while retaining the catalogue item ID."""
    result = {}
    for export in document.get('Exports', ()):
        for row in (export.get('Table') or {}).get('Data', ()):
            data = _properties(row.get('Value'))
            package = _soft_package(data.get('SkinLevel'))
            level = _game_path(package)
            identifier = _properties(data.get('Identifier'))
            colour = None
            if not data.get('SkinItemID') and not any(identifier.values()):
                colour = gallery_colour_id(row.get('Name'), data.get('ShowActorClass'))
            # Some colour variants have their own ShowBP and explicitly no
            # gallery map. Keep the exact actor for opt-in Lobby forms only.
            if not level or not level.casefold().startswith(_LOBBY.casefold()):
                if not (colour and package == 'None' and data.get('LobbyID') == '00_skin'):
                    continue
            skin = str(identifier.get('HeroID', '')) + str(identifier.get('SkinID', ''))
            item = str(data.get('SkinItemID', ''))
            shape = str(identifier.get('ShapeID', '0'))
            record = {'level': level, 'lobby': data.get('LobbyID'),
                      'actor': _game_path(_soft_package(data.get('ShowActorClass')))}
            if colour:
                result.setdefault((colour, '0'), record)
            if re.fullmatch(r'[0-9]{7}', skin) and shape.isdecimal():
                result[skin, shape] = record
            if re.fullmatch(r'[0-9]{7}', item) and shape.isdecimal():
                result.setdefault((item, shape), record)
    return result


def _ref(index, values, sign):
    if isinstance(index, int) and 0 < sign * index <= len(values):
        return values[sign * index - 1]
    return {}


def _number(value, default):
    try:
        parsed = float(value)
        return parsed if math.isfinite(parsed) else default
    except (TypeError, ValueError):
        return default


def scene_document(document):
    """Decode placed components and retain local attachments for the Three.js scene graph."""
    imports, exports = document.get('Imports', ()), document.get('Exports', ())
    props = [_properties(export.get('Data')) for export in exports]

    def package(index):
        for _ in range(16):
            entry = _ref(index, imports, -1)
            name = entry.get('ObjectName', '')
            if name.startswith('/'):
                return _game_path(name) or (_PLANE if name == _PLANE else None)
            index = entry.get('OuterIndex')
            if not index:
                break
        return None

    nodes, cameras, lights, effects = {}, [], [], []
    for i, (export, data) in enumerate(zip(exports, props), 1):
        component = _ref(export.get('ClassIndex'), imports, -1).get('ObjectName', '')
        if not component.endswith('Component'):
            continue
        owner_index = export.get('OuterIndex')
        owner = _ref(owner_index, exports, 1)
        owner_props = props[owner_index - 1] if owner else {}
        parent = data.get('AttachParent')
        component_hidden = data.get('bHiddenInGame') or data.get('bVisible') is False
        node = {'name': export.get('ObjectName'), 'actor': owner.get('ObjectName'),
                'visible': not (owner_props.get('bHidden') or component_hidden)}
        if owner_props.get('RootComponent') == i:
            node['actor_root'] = True
        if component_hidden:
            node['component_hidden'] = True
        if _ref(parent, exports, 1) and parent != i:
            node['parent'] = str(parent)
        for key, (field, axes, defaults) in _TRANSFORMS.items():
            part = _properties(data.get(field)).get(field, {})
            if isinstance(part, dict):
                vector = [_number(part.get(axis), default) for axis, default in zip(axes, defaults)]
                if tuple(vector) != defaults:
                    node[key] = vector

        node_id = str(i)
        if component == 'StaticMeshComponent':
            mesh = package(data.get('StaticMesh'))
            if mesh:
                node['mesh'] = mesh
                node['materials'] = [package(index) for index in
                                     _properties(data.get('OverrideMaterials')).values()]
        elif component in ('CineCameraComponent', 'CameraComponent'):
            filmback = _properties(data.get('Filmback'))
            width, height = (_number(filmback.get(key), 0) for key in ('SensorWidth', 'SensorHeight'))
            fov = _number(data.get('FieldOfView'), 0)
            if 0 < fov < 180:
                cameras.append({'node': node_id, 'fov': fov,
                                'aspect': width / height if width > 0 and height > 0 else 16 / 9})
        elif component in ('DirectionalLightComponent', 'PointLightComponent', 'SpotLightComponent'):
            light = {'node': node_id, 'type': component.removesuffix('Component'),
                     'intensity': _number(data.get('Intensity'), 0)}
            colour = _properties(data.get('LightColor')).get('LightColor')
            if isinstance(colour, str):
                light['color'] = [_number(value, 255) for value in colour.split(',')][:3]
            lights.append(light)
        elif component == 'NiagaraComponent':
            if asset := package(data.get('Asset') or data.get('NiagaraSystemAsset')):
                effects.append({'node': node_id, 'asset': asset, 'type': 'niagara',
                                'auto_activate': data.get('bAutoActivate', True)})
        nodes[node_id] = node

    # Child-actor components drive the authored gallery cameras, and are retained above as parents.
    packages = {path for i, entry in enumerate(imports, 1)
                if entry.get('ClassName') == 'Package' and (path := package(-i))}
    sequences = sorted(path for path in packages if path.rsplit('/', 1)[-1].casefold().startswith('ls_'))
    bound_effects = {effect['asset'] for effect in effects}
    effect_dependencies = sorted(path for path in packages if path not in bound_effects
                                 and path.rsplit('/', 1)[-1].casefold().startswith('ns_'))
    return {'nodes': nodes, 'cameras': cameras, 'lights': lights, 'effects': effects,
            'effect_dependencies': effect_dependencies, 'sequences': sequences}


def _sequence_objects(document):
    imports, exports = document.get('Imports', ()), document.get('Exports', ())

    def kind(export):
        return _ref(export.get('ClassIndex'), imports, -1).get('ObjectName', '')

    return exports, kind


def _field(data, name):
    return _properties(data.get(name)).get(name)


def _channel_value(channel, tick, fallback):
    times = [_number(time.get('Value'), math.inf) for time in channel.get('Times', ())]
    values = channel.get('Values', ())
    if len(times) != len(values) or not times:
        return fallback if channel.get('bHasDefaultValue') is False else _number(channel.get('DefaultValue'), fallback)
    for i in range(len(times) - 1, -1, -1):
        if tick >= times[i]:
            key = values[i]
            value = _number(key.get('Value'), fallback)
            if i + 1 == len(times) or key.get('InterpMode') == 'RCIM_Constant':
                return value
            next_value = _number(values[i + 1].get('Value'), value)
            if next_value == value or times[i + 1] == times[i]:
                return value
            alpha = (tick - times[i]) / (times[i + 1] - times[i])
            return value + (next_value - value) * alpha
    return _number(values[0].get('Value'), fallback)


def apply_entry_pose(world, level, sequence):
    """Resolve the terminal pose of directly bound gallery actors in the standard entry sequence."""
    exports, kind = _sequence_objects(sequence)
    sequence_data = next((_properties(e.get('Data')) for e in exports if kind(e) == 'LevelSequence'), {})
    movie = next((_properties(e.get('Data')) for e in exports if kind(e) == 'MovieScene'), {})
    playback = _field(movie, 'PlaybackRange') or {}
    last_tick = _number(playback.get('UpperBound', {}).get('Value', {}).get('Value'), 0)
    bindings = _properties(sequence_data.get('BindingReferences')).get('BindingIdToReferences', ())
    targets = {}
    for pair in bindings:
        if not isinstance(pair, list) or len(pair) != 2:
            continue
        key, entry = (_properties(value.get('Value')) for value in pair)
        guid = key.get('BindingIdToReferences')
        for binding in _properties(entry.get('References')).values():
            external = _field(_properties(binding), 'ExternalObjectPath')
            if not isinstance(external, dict) or (_game_path(_soft_package(external)) or '').casefold() != level.casefold():
                continue
            path = external.get('SubPathString') or ''
            if guid and path.startswith('PersistentLevel.'):
                targets[guid] = path.removeprefix('PersistentLevel.').split('.')

    nodes_by_actor = {}
    for node in world['nodes'].values():
        nodes_by_actor.setdefault(node.get('actor'), []).append(node)
    changed = set()
    for binding in _properties(movie.get('ObjectBindings')).values():
        fields = _properties(binding)
        target = targets.get(_field(fields, 'ObjectGuid'))
        if not target or len(target) > 2:
            continue
        actor = target[0]
        nodes = nodes_by_actor.get(actor, ())
        if len(target) == 2:
            nodes = [node for node in nodes if node['name'] == target[1]]
        for index in _properties(fields.get('Tracks')).values():
            track = _ref(index, exports, 1)
            track_type = kind(track)
            data = _properties(track.get('Data'))
            for section_ref in _properties(data.get('Sections')).values():
                section = _ref(section_ref, exports, 1).get('Data')
                fields = _properties(section)
                span = _field(fields, 'SectionRange') or {}
                start = span.get('LowerBound', {})
                end = span.get('UpperBound', {})
                if (fields.get('bIsActive') is False
                    or (start.get('Type') not in (None, 'Open')
                        and _number(start.get('Value', {}).get('Value'), 0) > last_tick)):
                    continue
                tick = last_tick if end.get('Type') in (None, 'Open') else min(
                    last_tick, _number(end.get('Value', {}).get('Value'), last_tick))
                if track_type == 'MovieSceneVisibilityTrack':
                    curve = _properties(fields.get('BoolCurve'))
                    if not (curve.get('Values') or curve.get('bHasDefaultValue') or 'DefaultValue' in curve):
                        continue
                    hidden = curve.get('DefaultValue', False)
                    for time, value in zip(_properties(curve.get('Times')).values(),
                                           _properties(curve.get('Values')).values()):
                        frame = next(iter(_properties(time).values()), {})
                        if _number(frame.get('Value'), math.inf) <= tick:
                            hidden = value
                    for node in nodes:
                        node['visible'] = not (hidden or node.get('component_hidden'))
                        changed.add(actor)
                elif track_type == 'MovieScene3DTransformTrack':
                    root = next((node for node in nodes if node.get('actor_root') or len(target) == 2), None)
                    if root is None:
                        continue
                    for label, key, order, default in (
                        ('Translation', 'location', (0, 1, 2), 0),
                        ('Rotation', 'rotation', (1, 2, 0), 0),
                        ('Scale', 'scale', (0, 1, 2), 1),
                    ):
                        values = list(root.get(key, [default] * 3))
                        for prop in section:
                            if not isinstance(prop, dict) or prop.get('Name') != label:
                                continue
                            curve = _field({label: prop.get('Value')}, label)
                            if isinstance(curve, dict) and prop.get('ArrayIndex') in order:
                                axis = order.index(prop['ArrayIndex'])
                                values[axis] = _channel_value(curve, tick, values[axis])
                        if values != [default] * 3 or key in root:
                            root[key] = values
                    changed.add(actor)
    animated_camera = [camera['node'] for camera in world.get('cameras', ())
                       if world['nodes'][camera['node']]['actor'] in changed]
    if len(animated_camera) == 1:
        world['entry_camera'] = animated_camera[0]
    return len(changed)


def surface_recipe(params):
    """Interpret common lobby plate and scrolling-overlay material inputs."""
    surface = params.get('surface', {})
    textures = {name.casefold(): path for name, path in params.get('textures', {}).items() if path}
    values = {row['name'].casefold(): row['value']
              for key in ('inherited_scalars', 'scalars') for row in params.get(key, ())}
    colours = {row['name'].casefold(): row['rgba']
               for key in ('inherited_colors', 'colors') for row in params.get(key, ())}
    blend = surface.get('blend_mode', '').casefold()
    masked = 'masked' in blend
    transparent = 'translucen' in blend or 'additive' in blend

    def vector(name, default):
        row = colours.get(name)
        if not isinstance(row, list) or len(row) < len(default):
            return default
        return [_number(value, fallback) for value, fallback in zip(row, default)]

    if texture := textures.get('tonemappertex'):
        return {'texture': texture, 'opacity': 1, 'alpha_test': _number(surface.get('mask_clip'), .33) if masked else 0,
                'transparent': transparent, 'tint': vector('tint', [1, 1, 1]),
                'two_sided': bool(surface.get('two_sided'))}
    parent = str(surface.get('shader_master') or surface.get('parent', '')).casefold()
    if parent == 'm_stdadv' and transparent and textures.get('basetexture1') and textures.get('mask'):
        if values.get('alpha') == 0:
            return None
        # This family uses the unscrolled mask and a separately scrolling first texture.
        return {'texture': textures['basetexture1'], 'mask': textures['mask'],
                'tint': vector('basecolor', [1, 1, 1]), 'opacity': _number(values.get('base01_strength'), 1),
                'transparent': True, 'two_sided': bool(surface.get('two_sided')),
                'uv_tile': vector('uvtile_base01', [1, 1]),
                'uv_motion': vector('uvspeedoffset_base01', [0, 0, 0, 0])}
    return None


_SKIN_TABLE = 'Data/DataTable/HeroGallery/UISkinTable.uasset'
_BUNDLE_VERSION = 1
_CACHE_VERSION = 3
_PACKAGE_READ = Lock()


def _cache_root():
    from atelier import config, index
    mapping = Path(config.USMAP)
    stamp = mapping.stat()
    key = (str(Path(config.PAKS).resolve()), index._utoc_key(), str(mapping), stamp.st_mtime_ns, stamp.st_size)
    digest = hashlib.sha256(repr(key).encode()).hexdigest()[:24]
    return Path(config._CACHE) / 'gallery-scenes' / f'v{_CACHE_VERSION}' / digest


def _cached(root, key, build):
    from atelier.inflight import key_lock
    path = root / (hashlib.sha256(key.encode()).hexdigest() + '.json')
    with key_lock('gallery-scene', str(path)):
        try:
            return json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            result = build()
            root.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=root, suffix='.tmp', delete=False, mode='w', encoding='utf-8') as stream:
                tmp = Path(stream.name)
            try:
                tmp.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False), encoding='utf-8')
                os.replace(tmp, path)
            finally:
                tmp.unlink(missing_ok=True)
            return result


def _extract_packages(paths, directory):
    from atelier import config, jobs
    from atelier.tools import uat
    args = ['extract_iostore_legacy', config.PAKS, str(directory)]
    for path in paths:
        config.validate_game_rel(path)
        args.extend(('--filter', 'Marvel/Content/Marvel/' + path))
    with jobs.cancellable_lock(_PACKAGE_READ):
        result = uat(args, timeout=80)
    jobs.checkpoint()
    if result.returncode != 0:
        raise RuntimeError('The installed game packages could not be read.')


def _decode_package(package, directory):
    from atelier import config, jobs
    from atelier.tools import uat
    directory.mkdir(parents=True, exist_ok=True)
    result = uat(['to_json', str(package), config.USMAP, str(directory)], timeout=55)
    jobs.checkpoint()
    decoded = directory / (package.stem + '.json')
    if result.returncode != 0 or not decoded.is_file():
        raise RuntimeError('The installed gallery package could not be decoded.')
    return json.loads(decoded.read_text(encoding='utf-8-sig'))


def _installed_documents(paths, optional=()):
    with TemporaryDirectory(prefix='atelier-gallery-') as directory:
        root = Path(directory)
        selected = [*paths, *optional]
        _extract_packages(selected, directory)
        documents = {}
        for path in selected:
            package = root / 'Marvel/Content/Marvel' / path
            if not package.is_file() and path in optional:
                continue
            try:
                documents[path] = _decode_package(package, root / 'decoded' / package.stem)
            except RuntimeError:
                if path in optional:
                    continue
                raise
        return documents


def installed_skin_index(root):
    """Share the installed skin/shape actor references with Model Studio."""
    def build():
        rows = skin_scenes(_installed_documents([_SKIN_TABLE])[_SKIN_TABLE])
        if not rows:
            raise RuntimeError('The installed skin table has no gallery levels.')
        return {f'{skin}:{variant}': row for (skin, variant), row in rows.items()}

    return _cached(root, 'skin-levels-v3', build)


def installed_bundle(skin_id, shape='0'):
    """Resolve a gallery source and cache the derived preview data."""
    from functools import cache

    from atelier import jobs
    from atelier.handlers.material import read_material_original
    from atelier.handlers.material_preview import preview_inputs
    from atelier.index import by_basename, prefix_entries

    root = _cache_root()

    selection = installed_skin_index(root).get(f'{skin_id}:{shape}')
    if not selection or not selection.get('level'):
        return None
    level = selection['level']
    actor_root = selection['actor'].rsplit('/', 1)[0] if selection.get('actor') else None
    tracks = []
    if actor_root:
        tracks = [path.removesuffix('.uasset') for path, _, mount in prefix_entries(actor_root + '/Animations/Camera/')
                  if mount.casefold() == 'marvel/content/marvel/' and '/ls_' in path.casefold()
                  and path.endswith('.uasset')]
    entry = None
    if level != _COMMON:
        entry = next((path for path in tracks if path.rsplit('/', 1)[-1].casefold() == 'ls_hovertofull'), None)

    def build_level():
        base = level + '.umap'
        config = (level.removesuffix('_Common') if level == _COMMON else level) + '_Config.umap'
        entry_path = entry + '.uasset' if entry else None
        optional = [config, *([entry_path] if entry_path else [])]
        docs = _installed_documents([base], optional)
        world = scene_document(docs[base])
        settings = scene_document(docs[config]) if config in docs else None
        applied = apply_entry_pose(world, level, docs[entry_path]) if entry_path in docs else 0
        materials = {}
        read = cache(read_material_original)
        for path in sorted({path for node in world['nodes'].values() if node['visible']
                            for path in node.get('materials', ()) if path}):
            # HeroDetail UI materials are composited with the selected skin's emblem by the gallery.
            if path.casefold().startswith('ui/materials/herodetail/'):
                continue
            try:
                recipe = surface_recipe(preview_inputs(read(path), read, by_basename))
                if recipe:
                    materials[path] = recipe
            except jobs.Cancelled:
                raise
            except (OSError, RuntimeError, ValueError, KeyError):
                continue
        return {'world': world, 'config': settings, 'materials': materials, 'entry_pose_actors': applied}

    bundle = _cached(root, level.casefold() + '\n' + (entry or ''), build_level)
    emblems = set()
    if bundle['materials']:
        for path, _, mount in prefix_entries(f'VFX/Textures/Characters/{skin_id[:4]}/{skin_id}/'):
            if (mount.casefold() == 'marvel/content/marvel/'
                    and re.search(r'(?:^|_)logo(?:_|\d)', path.rsplit('/', 1)[-1], re.I)
                    and path.casefold().endswith('_d.uasset')):
                emblems.add(path[:-7])
    return {'schema': _BUNDLE_VERSION, **selection, 'shape': shape, 'costume_sequences': sorted(tracks),
            'emblem': next(iter(emblems)) if len(emblems) == 1 else None, **bundle}
