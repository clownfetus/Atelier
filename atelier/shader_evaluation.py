# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Verified, pre-lighting Model Studio outputs for a selected SM6 material.

The selected permutation is explicit. Its cooked palette is a reproducible
preview input, not a capture of a running game's MaterialRuntime buffer.
"""
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
import subprocess
import threading

import numpy as np

from atelier import config, import_server, shader_code, shader_oracle, tools
from atelier.shader_preshaders import trace_preshaders
from atelier.shader_slice import Unsupported, compile_output, evaluate, glsl

# TBasePassPSFNoLightMapPolicy, TGPUSkinVertexFactoryUnlimited, standalone.
_SELECTOR = dict(quality='Num', vertex_factory='2812ce80e249a3bc',
                 shader_type='4507f03a199c6526', permutation=0, pipeline=None)
_PASSES = {
    'base': (3, (0, 1, 2), 'BaseColor'),
    'eye': (3, (0, 1, 2), 'IrisBaseColor'),
    'specular': (5, (0, 1, 2), 'SpecularTexture'),
    'glow': (0, (0, 1, 2), 'Emissive'),
    'metallic': (2, (0, 0, 0), 'ORM'),
    'specularLevel': (2, (1, 1, 1), None),
    'normal': (1, (0, 1, 2), 'Normal'),
    'roughness': (2, (2, 2, 2), 'ORM'),
    'occlusion': (3, (3, 3, 3), 'ORM'),
    'cutout': (0, (0, 1, 2), 'OpacityMask'),
}
_REFERENCE = ('normal', 'roughness')
_EYE_REFERENCES = {
    'Characters/Common/Textures/Eyes/T_Eye_N': 'Eye normal',
    'Characters/Common/Textures/Eyes/T_EyeMidPlaneDisplacement': 'Eye displacement',
}
_compile_lock = threading.Lock()


def _require(condition):
    if not condition:
        raise Unsupported('This output needs unverified material inputs')


def texture_input(texture):
    """Choose the texel sampling policy from the bound resource, including mask RGB."""
    data = texture.get('metadata') or {}
    path = texture.get('path')
    _require(path and '/'.join(config.validate_game_rel(path)) == path and texture.get('group') == 0
             and texture.get('association') == 'GlobalParameter' and texture.get('index') == -1
             and data.get('format') in ('PF_DXT1', 'PF_DXT5', 'PF_BC5', 'PF_BC7', 'PF_B8G8R8A8')
             and type(data.get('srgb')) is bool and all(type(data.get(k)) is int and 0 < data[k] <= 8192
                                                         for k in ('width', 'height')))
    if texture['sampler'] == 'SSM_FromTextureAsset':
        _require(data.get('address_x') == data.get('address_y') == 'TA_Wrap'
                 and data.get('filter') in ('TF_Nearest', 'TF_Default', 'TF_Bilinear', 'TF_Trilinear'))
        nearest = data['filter'] == 'TF_Nearest'
    else:
        _require(texture['sampler'] == 'SSM_Wrap_WorldGroupSettings')
        nearest = False
    name = texture['name']
    if name == 'None':
        _require(path == texture.get('reference') and path in _EYE_REFERENCES)
        name = _EYE_REFERENCES[path]
    return dict(name=name, path=path, srgb=data['srgb'], nearest=nearest,
                owner=texture.get('source'), format=data['format'], width=data['width'], height=data['height'])


def project_textures(revisions):
    """Bind the same image and mask options used when staging an edited material.

    The slot belongs to a specific instance in the parent chain. Do not let a
    parent assignment shadow a child override, even when both slots share a name.
    """
    from atelier.handlers import custom_texture, dye, texture
    assignments, masks = {}, set()
    for revision in revisions:
        if revision.options.get('custom_textures'):
            slots = custom_texture.assignments(revision.path)
            if slots != revision.options['custom_textures']:
                raise PreviewUnavailable('One of the saved texture assignments could not be verified.')
            assignments[revision.path] = slots
        if revision.options.get('dye_off'):
            mask = dye.dye_off_target(revision.path)
            if not mask:
                raise PreviewUnavailable('The neutral dye mask could not be verified.')
            masks.add(mask)

    def apply(binding):
        owner, slot = binding['owner'], binding['name']
        custom = assignments.get(owner, {}).get(slot)
        if custom:
            _require(not custom.get('hdr_file') and custom.get('texture_class', 'Texture2D') == 'Texture2D'
                     and custom.get('template') == binding['path']
                     and custom.get('size') == [binding['width'], binding['height']])
            path = custom_texture.package_game_rel(owner, slot, custom['name'], custom.get('folder'))
            binding.update(path=path, custom=True, version=custom['file'])
        elif binding['path'] in masks:
            _require(slot == 'DyeingTexture' and texture.format_has_alpha(binding['format'].removeprefix('PF_')))
            binding.update(neutral=True, version='neutral')
    return apply


def palette_bindings(program, runtime, direct, mask_register, candidates):
    """Identify both seven-colour banks by observing a controlled response matrix.

    Supply neutral HSV/tint and a separate one-lane change per row. Columns are
    mask centres A1..7, B1..7 and an undyed control. Demand exactly one response
    per component, no leakage and the same region for all three lanes of a slot.
    Neither the order of the cooked update set nor GPU slot numbers imply names.
    """
    _require(len(runtime) == 42 and len({key[1] for key in runtime}) == 14)
    uniforms = {}
    for key, (name, component) in direct.items():
        uniforms[key] = float(name in ('BaseTint', 'ExtraSpecularTint')
                              or name.endswith('HSV') and component == 1)
    for i, key in enumerate(runtime):
        values = np.ones((43, 1), dtype=np.float32)
        values[i+1] = .25
        uniforms[key] = values
    mask = np.zeros((1, 15, 4), dtype=np.float32)
    mask[0, :14, 3] = np.tile(np.arange(1, 8, dtype=np.float32) / 7, 2)
    mask[0, 7:14, 0] = 1
    colour = np.asarray([.2, .18, .17, 1], dtype=np.float32)
    samples = {t: mask if t == mask_register else colour for t, _ in program.samples}
    result = evaluate(program, uniforms, samples)
    _require(result.shape == (43, 15, 3))
    effects = (np.abs(result[1:] - result[:1]) > 1e-5).reshape(42, 45)
    _require(np.all(effects.sum(axis=1) == 1) and np.all(effects[:, :42].sum(axis=0) == 1))
    slots, bindings = {}, {}
    for key, column in zip(runtime, effects.argmax(axis=1), strict=True):
        bank, lane = divmod(int(column), 3)
        name = f'Region {bank % 7 + 1} - Color{"AB"[bank // 7]}'
        _require(lane == key[2] and slots.setdefault(key[1], name) == name
                 and candidates.get(name, {}).get('value') is not None)
        bindings[key] = (name, lane)
    return bindings


def normal_binding(program):
    """Identify the runtime normal strength with flat and tilted reference texels."""
    _require(len(program.uniforms) == len(program.samples) == 1)
    key, texture = program.uniforms[0], program.samples[0][0]
    samples = [[.5, .5, 1, 1], [.8, .5, 1, 1], [.5, .8, 1, 1]]
    response = evaluate(program, {key: [[0.], [1.]]}, {texture: samples})
    _require(response.shape == (2, 3, 3) and np.allclose(response[0], [.5, .5, 1], atol=1e-6)
             and np.allclose(response[1], [[.5, .5, 1], [.8, .5, .9], [.5, .8, .9]], atol=1e-6))
    return key, texture


def glow_bindings(program, runtime, direct, textures):
    """Prove the direct-emission and nonmetal base-glow controls independently."""
    _require(len(runtime) == 5 and len(direct) == 3 and set(direct.values()) ==
             {('BaseGlowColor', i) for i in range(3)})
    vector = [key for key in runtime if sum(a[:2] == key[:2] for a in runtime) == 3]
    scalars = [key for key in runtime if key not in vector]
    _require([key[2] for key in vector] == [0, 1, 2] and len(scalars) == 2)
    texels = {'Emissive': [.6, .3, .8, 1], 'BaseColor': [.3, .7, .4, 1], 'ORM': [.8, .4, .2, 1]}
    samples = {t: texels[textures[t]['name']] for t, _ in program.samples}
    tint = np.array([.25, .75, .5], dtype=np.float32)
    glow = np.array([.4, .1, .8], dtype=np.float32)
    test = {key: glow[i] for key, (_, i) in direct.items()}
    test.update({key: tint[i] for i, key in enumerate(vector)})
    test[scalars[0]] = [1, 0]
    test[scalars[1]] = [0, 1]
    response = evaluate(program, test, samples)
    expected = [tint * texels['Emissive'][:3], glow * texels['BaseColor'][:3] * .8]
    if np.allclose(response, expected[::-1], atol=1e-6):
        scalars.reverse()
    else:
        _require(np.allclose(response, expected, atol=1e-6))
    return {**{key: ('EmissiveColor', i) for i, key in enumerate(vector)},
            scalars[0]: ('EmissiveStrength', 0), scalars[1]: ('BaseGlowPower', 0)}


def bind_output(program, buffers, textures, trace, *, name='base', normal=None):
    """Build a browser recipe using only proven leaves and generated arithmetic."""
    target, _, main = _PASSES[name]
    _require(program.target == target)
    _require(all(cb < len(buffers) and buffers[cb] == 'View' for cb, _, _ in program.biases))
    registers = dict(program.samples)
    _require(len(registers) == len(program.samples) and registers.keys() <= textures.keys())
    inputs = [dict(texture_input(textures[reg]), uv=int(reg in program.uv1)) for reg in sorted(registers)]
    roles = {item['name'] for item in inputs}
    _require(set(program.uv1) <= registers.keys())
    _require(all(row['uv'] == int(row['name'] == 'ShadowColor(UV1)') for row in inputs))
    data = name in ('normal', 'metallic', 'roughness', 'specularLevel', 'occlusion', 'cutout')
    allowed = {main, 'Normal'} if name == 'roughness' else {main} if data else {main, 'DyeingTexture'}
    if name == 'base' and program.uv1:
        allowed = {'BaseColor', 'ShadowColor(UV1)'}
    _require(bool(program.mapped) == (name == 'eye'))
    if name == 'eye':
        allowed = {'ScleraBaseColor', 'IrisBaseAO', 'IrisBaseColor', 'ToothBaseColor', *_EYE_REFERENCES.values()}
        _require(roles == allowed and {reg for reg, _, _ in program.mapped} == registers.keys())
    if name == 'glow':
        allowed = {'Emissive', 'BaseColor', 'ORM'}
        _require(roles == allowed)
    _require(len(roles) == len(inputs) and (main in roles and roles <= allowed if main else not roles))
    if data and name != 'cutout':
        _require(not any(row['srgb'] for row in inputs))
    direct, runtime, transforms, constants = {}, [], {}, {}
    for key in program.uniforms:
        cb, slot, channel = key
        _require(cb < len(buffers))
        if buffers[cb] == 'MaterialRuntime':
            runtime.append(key)
        else:
            _require(buffers[cb] == 'Material' and slot in trace['sources'])
            if (slot, channel) in trace.get('constants', {}):
                constants[key] = trace['constants'][slot, channel]
                continue
            source = trace['sources'][slot][channel]
            _require(source is not None)
            direct[key] = source
            if (slot, channel) in trace.get('transforms', {}):
                transforms[key] = trace['transforms'][slot, channel]
    if constants:
        # AppendVector can put a constant beside an editable channel. Inline it
        # so it cannot show up as a control or change during an edit.
        program = replace(program, uniforms=tuple(k for k in program.uniforms if k not in constants),
                          nodes=tuple(('literal', (constants[args],)) if op == 'uniform' and args in constants
                                      else (op, args) for op, args in program.nodes))
    if name == 'cutout':
        _require(program.cutout and not program.uniforms)
        (cb, slot, lane), _ = program.cutout
        _require(cb < len(buffers) and buffers[cb] == 'Material' and slot in trace['sources']
                 and trace['sources'][slot][lane] == ('UseDitherOpacity', 0)
                 and trace['slots'][slot][lane] == 0.)
    if name == 'specularLevel':
        _require(set(direct.values()) == {('SpecularMultiplier', 0)} and not runtime)
    if name == 'occlusion':
        _require(set(direct.values()) == {('AOIntensity', 0)} and not runtime)
    if name == 'glow':
        direct.update(glow_bindings(program, runtime, direct, textures))
    elif name in _REFERENCE:
        _require(normal is not None and runtime == [normal[0]] and normal[1] in registers
                 and textures[normal[1]]['name'] == 'Normal')
        direct[normal[0]] = ('NormalIntensity', 0)
    elif runtime:
        _require('DyeingTexture' in roles)
        mask = next(t for t in registers if textures[t]['name'] == 'DyeingTexture')
        direct.update(palette_bindings(program, runtime, direct, mask, trace['runtime_candidates']))
    parameters, lanes = {}, []
    for key in program.uniforms:
        parameter, channel = direct[key]
        record = (trace['parameters'].get(parameter) or trace['runtime_candidates'].get(parameter)
                  or trace.get('runtime_scalars', {}).get(parameter))
        _require(record and record['value'] is not None)
        parameters[parameter] = {k: record[k] for k in ('value', 'source', 'origin')}
        lanes.append([parameter, channel])
    return dict(name=name, target=program.target, inputs=inputs, parameters=parameters, lanes=lanes, camera=program.camera,
                mapped=bool(program.mapped), threshold=program.cutout[1] if program.cutout else None,
                palette='DyeingTexture' in roles and bool(runtime), data=data, glsl=glsl(program, transforms))


class PreviewUnavailable(ValueError):
    """A short status intended for Model Studio."""


def _source():
    def stamp(path):
        stat = Path(path).stat()
        return str(path), stat.st_size, stat.st_mtime_ns

    dxc = Path(tools.ORACLE_DXC)
    return (import_server.source_version(), stamp(tools.SHADER_RETOC),
            stamp(dxc), stamp(dxc.with_name('dxcompiler.dll')), stamp(dxc.with_name('dxil.dll')))


@lru_cache(maxsize=32)
def _pixel(source, game_rel):
    # The source stamp includes the winning game containers and the mapping/native tools.
    return shader_oracle.lookup_pixel(game_rel, **_SELECTOR, include_depth=True)


@lru_cache(maxsize=16)
def _compiled(source, archive, library, index, size, shader_hash, depth=False):
    container, listing = shader_code.read_program(dict(shader_container=archive, library=library, index=index,
                                                       size=size, hash=shader_hash))
    passes = []
    for name, (target, channels, _) in _PASSES.items():
        if (name == 'cutout') != depth:
            continue
        try:
            reference = name in _REFERENCE or name in ('occlusion', 'eye')
            if reference:
                _require(len(container.buffers) > 1 and container.buffers[1] == 'View'
                         and container.layouts[1] == 0x1f4f1067)
            passes.append((name, compile_output(listing, target, channels, reference=reference,
                                                emission=name == 'glow', cutout=depth, mapped=name == 'eye')))
        except Unsupported:
            # Availability is per output. A scene dependency needn't hide a proven base colour.
            continue
    # Do not retain DXBC, compiler listings, or any per-project values in this cache.
    return replace(container, dxbc=b''), tuple(passes)


def _project_values(game_rel, trace):
    """Accept numeric edits only after checking the cooked permutation and texture links."""
    from atelier.handlers import material, material_rebuild as rebuild
    document = material._project_document(config.get_import_root(), game_rel, inspect=True)['data']
    _require(document is not None)
    pristine = material._original_document(game_rel)
    current = rebuild._validated(document, game_rel, config.USMAP)
    stock = rebuild._validated(pristine, game_rel, config.USMAP)
    rebuild._check_cooked_overrides(stock, current)
    before = rebuild.parameter_values(stock[1])
    after = rebuild.parameter_values(current[1])
    _require(before.keys() == after.keys())
    values = {}
    for key, value in after.items():
        if before[key] == value:
            continue
        kind, name, association, index = key
        if (association, index) != ('GlobalParameter', -1):
            continue
        source = (trace['parameters'].get(name) or trace['runtime_candidates'].get(name)
                  or trace.get('runtime_scalars', {}).get(name))
        if source is None or source['source'] != game_rel:
            continue  # Unused, or masked by an override on a child instance.
        _require(kind == ('vector' if isinstance(source['value'], list) else 'scalar') and name not in values)
        values[name] = value
    return values


def _resolve_values(pixel, revision):
    from atelier.web import material_edits
    data = pixel['preshaders'] or {}
    instances = data.get('instances')
    _require(instances and data.get('master') and instances[0] == revision.path
             and (instances + [data['master']])[:len(pixel['chain'])] == pixel['chain'])
    trace = trace_preshaders(pixel)
    revisions = [revision]
    values = {}
    for path in instances:
        if path != revision.path:
            revisions.append(material_edits.revision(path))
        current = revisions[-1]
        if current.saved:
            try:
                values.update(_project_values(path, trace))
            except ValueError as exc:
                raise PreviewUnavailable('The saved material no longer matches its original shader or texture links.') from exc
    return (trace_preshaders(pixel, values) if values else trace), revisions, values


def preview(game_rel, edit_revision):
    """Resolve one verified instance under the request's pinned project context."""
    from atelier import hostos, jobs
    from atelier.added_assets import source_base
    from atelier.handlers import material
    from atelier.web import material_edits

    material._check_material_path(game_rel)
    if (not material.is_material(game_rel) or source_base(game_rel) or not hostos.IS_WINDOWS
            or not import_server.available() or not Path(tools.SHADER_RETOC).is_file()
            or not Path(tools.ORACLE_DXC).is_file()):
        raise PreviewUnavailable('Shader Oracle needs a stock Windows material and the current Atelier tools.')
    revision = material_edits.revision(game_rel)
    stale = 'This material changed. Reload the model before inspecting it.'
    if edit_revision != revision.key:
        raise PreviewUnavailable(stale)

    source = _source()
    # The private provider is memory intensive. Serialise cold lookups across tabs.
    with _compile_lock:
        jobs.checkpoint()
        pixel = _pixel(source, game_rel)
        jobs.checkpoint()
        programs = []
        for entry in (pixel, pixel.get('depth')):
            if not entry:
                continue
            jobs.checkpoint()
            try:
                container, passes = _compiled(source, pixel['shader_container'], pixel['library'], entry['index'],
                                              entry['size'], entry['hash'], entry is not pixel)
            except (ValueError, OSError, subprocess.SubprocessError):
                if entry is pixel:
                    raise
                continue
            programs.extend((container, entry['hash'], name, program) for name, program in passes)
    jobs.checkpoint()
    trace, revisions, saved = _resolve_values(pixel, revision)
    apply_texture = project_textures(revisions)
    outputs, normal = [], None
    for container, shader_hash, name, program in programs:
        try:
            textures = container.bind_material(pixel['preshaders'], program.samples)
            if name == 'normal':
                normal = normal_binding(program)
            output = bind_output(program, container.buffers, textures, trace, name=name, normal=normal)
            for binding in output['inputs']:
                apply_texture(binding)
        except ValueError:
            continue
        for parameter in output['parameters'].keys() & saved.keys():
            output['parameters'][parameter]['origin'] = 'project'
        outputs.append(dict(output, shader=shader_hash))
    if not outputs:
        raise PreviewUnavailable('No supported surface outputs were found for this shader.')
    if _source() != source or any(material_edits.revision(item.path).key != item.key for item in revisions):
        raise PreviewUnavailable(stale)
    return dict(schema=1, game_rel=game_rel, edit_revision=revision.key, owner=pixel['owner'],
                shader=pixel['hash'], shader_map=pixel['map_hash'], outputs=outputs)
