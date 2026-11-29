"""Derived viewport surfaces; authored material documents remain untouched."""
import math
import re

import numpy as np
from PIL import Image


def _instance_parent(surface, find_parent):
    name = surface.get('parent', '')
    if not name.lower().startswith('mi_'):
        return None
    exact = surface.get('parent_path')
    if exact:
        return exact
    matches = list(dict.fromkeys(find_parent(name)))
    return matches[0] if len(matches) == 1 else None


def preview_inputs(params, read_parent, find_parent):
    """Resolve instance defaults for rendering while retaining child-owned editor fields."""
    surface = params.get('surface') or {}
    current = surface
    ancestry = set()
    inherited_colors, inherited_scalars = [], []
    textures = dict(params.get('textures') or {})
    texture_classes = dict(params.get('texture_classes') or {})
    texture_owners = {}
    colours = {row['name'].casefold() for row in params.get('colors', [])}
    scalars = {row['name'].casefold() for row in params.get('scalars', [])}
    texture_names = {name.casefold() for name in textures}
    while len(ancestry) < 16:
        parent = _instance_parent(current, find_parent)
        if not parent or parent.casefold() in ancestry:
            break
        from atelier import jobs
        try:
            record = read_parent(parent)
        except jobs.Cancelled:
            raise
        except (OSError, RuntimeError, ValueError, KeyError):
            break  # The child can still render its own inputs.
        ancestry.add(parent.casefold())
        current = record.get('surface') or {}
        for key, seen, inherited in (('colors', colours, inherited_colors), ('scalars', scalars, inherited_scalars)):
            for row in record.get(key, []):
                name = row['name'].casefold()
                if name not in seen:
                    inherited.append(row)
                    seen.add(name)
        for name, path in (record.get('textures') or {}).items():
            if name.casefold() in texture_names:
                continue
            texture_names.add(name.casefold())
            textures[name] = path
            texture_owners[name] = parent
            texture_class = (record.get('texture_classes') or {}).get(name)
            if texture_class:
                texture_classes[name] = texture_class
    if not ancestry:
        return params
    master = current.get('parent', '')
    resolved_surface = ({**surface, 'shader_master': master, 'shader_master_path': current.get('parent_path')}
                        if master and not master.lower().startswith('mi_') else surface)
    return {**params, 'surface': resolved_surface, 'inherited_colors': inherited_colors, 'inherited_scalars': inherited_scalars,
            'textures': textures, 'texture_classes': texture_classes, 'inherited_textures': texture_owners}


def inherited_opacity(params, read_parent, find_parent, visited=()):
    """Resolve a missing opacity parameter through unambiguous MI parents only.

    Parameters stay owned by their original material, so inherited settings are
    never offered as new editable fields or written into a child document.
    """
    surface = params.get('surface') or {}
    if not re.search('translucent|additive|alphacomposite', surface.get('blend_mode', ''), re.I):
        return params
    if any(re.sub(r'[^a-z]', '', scalar.get('name', '').lower()) in ('opacity', 'opacitymultiplier')
           for scalar in params.get('scalars', [])):
        return params
    parent = _instance_parent(surface, find_parent)
    if not parent:
        return params
    if parent.casefold() in visited or len(visited) >= 16:
        raise ValueError('Material opacity has a recursive parent chain')
    inherited = inherited_opacity(read_parent(parent), read_parent, find_parent, (*visited, parent.casefold()))
    has_opacity = any(re.sub(r'[^a-z]', '', scalar.get('name', '').lower()) in ('opacity', 'opacitymultiplier')
                      for scalar in inherited.get('scalars', []))
    inherited_surface = inherited.get('surface') or {}
    if not has_opacity and not inherited_surface.get('opacity_source'):
        return params
    opacity = inherited_surface.get('opacity')
    if not isinstance(opacity, (int, float)) or not math.isfinite(opacity):
        raise ValueError('Inherited material opacity is invalid')
    return {**params, 'surface': {**surface, 'opacity': max(0, min(1, opacity)),
                                  'opacity_source': inherited_surface.get('opacity_source') or parent}}


def eye_material(params):
    textures = params.get('textures') or {}
    return bool(textures.get('IrisBaseColor') and textures.get('ScleraBaseColor') and not textures.get('BaseColor'))


def eye_layers(params, find_texture):
    """Supply the shared eye-master defaults already used by Blender porting.

    Resolve the exact common packages; a costume's same-named texture must never
    become the default. Derived layers do not add editable source parameters.
    """
    textures = params.get('textures') or {}
    surface = params.get('surface') or {}
    parent = surface.get('shader_master') or surface.get('parent', '')
    if textures.get('BaseColor') or not re.search(r'(?:^|_)eyes?(?:_|$)', parent, re.I):
        return params
    result, defaults = dict(textures), []
    for slot, name in (('IrisBaseColor', 'T_Common_Eyes_03_D'), ('ScleraBaseColor', 'T_EyeSclera_D')):
        expected = 'Characters/Common/Textures/Eyes/' + name
        if slot not in result:
            matches = [path for path in find_texture(name) if path.casefold() == expected.casefold()]
            if len(matches) == 1:
                result[slot] = matches[0]
                defaults.append(slot)
    return {**params, 'textures': result, 'eye_defaults': defaults} if defaults else params


def effect_surface(params, read_parent, find_parent, visited=()):
    """Keep inactive/unsupported animated effects from becoming opaque sheets.

    Flipbooks and layered VFX need the game's animated shader. Omitting their
    preview is explicit metadata; it never hides a section in an exported mod.
    """
    surface = params.get('surface') or {}
    if not re.search('translucent|additive|alphacomposite', surface.get('blend_mode', ''), re.I):
        return params
    textures = params.get('textures') or {}
    scalars = {row['name'].casefold(): row['value'] for row in params.get('scalars', [])}
    # The effect's uniform switches: Alpha, and ability-scoped ones such as 102601Alpha.
    # Step1_Alpha, Smooth Alpha and the like shape the effect and are not switches.
    switches = [value for name, value in scalars.items() if re.fullmatch(r'\d*alpha', name)]
    reason = None
    if not textures.get('BaseColor'):
        if any(value == 0 for value in switches):
            reason = 'Disabled game effect'
        elif surface.get('parent', '').casefold() in ('m_bpstdmoani', 'm_stdadv'):
            reason = 'Animated game effect'
        elif surface.get('parent', '').lower().startswith('mi_'):
            matches = [surface['parent_path']] if surface.get('parent_path') else list(dict.fromkeys(find_parent(surface['parent'])))
            if len(matches) == 1 and matches[0].casefold() not in visited and len(visited) < 16:
                parent = effect_surface(read_parent(matches[0]), read_parent, find_parent, (*visited, matches[0].casefold()))
                reason = (parent.get('surface') or {}).get('preview_omitted')
                # A child can explicitly turn its parent's uniform alpha on.
                if reason == 'Disabled game effect' and switches and all(value != 0 for value in switches):
                    reason = None
    return {**params, 'surface': {**surface, 'opacity': 0, 'preview_omitted': reason}} if reason else params


def preview_surface(params, read_parent, find_named):
    """Resolve the same game material inputs for Model Studio and read-only audits."""
    surface = effect_surface(inherited_opacity(params, read_parent, find_named), read_parent, find_named)
    return eye_layers(preview_inputs(surface, read_parent, find_named), find_named)


def eye_image(iris, sclera, params, size=512):
    """Static eye colour preview using the authored iris radius and sclera tint.

    The game adds view-dependent refraction and parallax; this composite supplies
    the missing colour layers without replacing the original editable textures.
    """
    if type(size) is not int or not 8 <= size <= 1024:
        raise ValueError('Eye preview size must be between 8 and 1024')
    scalars = {item['name']: item['value'] for key in ('inherited_scalars', 'scalars') for item in params.get(key, [])}
    colors = {item['name']: item['rgba'] for key in ('inherited_colors', 'colors') for item in params.get(key, [])}
    radius = scalars.get('IrisUVRadius', .12)
    brightness = scalars.get('IrisBrightness', 1)
    border = scalars.get('IrisBorderWidth', 0)
    pupil_scale = scalars.get('PupilScale', 1)
    shift_x, shift_y = scalars.get('PupilShiftX', 0), scalars.get('PupilShiftY', 0)
    tint = colors.get('ScleraTint', [1, 1, 1, 1])[:3]
    if not all(isinstance(value, (int, float)) and math.isfinite(value) for value in
               [radius, brightness, border, pupil_scale, shift_x, shift_y, *tint]):
        raise ValueError('Eye material contains invalid colour parameters')
    radius = max(0, min(.5, radius))
    def linear(pixels):
        return np.where(pixels <= .04045, pixels / 12.92, ((pixels + .055) / 1.055) ** 2.4)
    def srgb(pixels):
        pixels = np.clip(pixels, 0, 1)
        return np.where(pixels <= .0031308, pixels * 12.92, 1.055 * pixels ** (1 / 2.4) - .055)
    base = linear(np.asarray(sclera.convert('RGB').resize((size, size), Image.Resampling.BILINEAR), dtype=np.float64) / 255)
    base *= np.maximum(tint, 0)
    source = linear(np.asarray(iris.convert('RGB'), dtype=np.float64) / 255)
    uv = (np.arange(size) + .5) / size
    u, v = np.meshgrid(uv, uv)
    # Fit the complete iris image inside its authored small circle. Sampling it
    # with unmodified globe UVs displays just its dark central pupil instead.
    pupil_scale = max(.05, min(pupil_scale, 4))
    scale = max(2 * radius, 1e-6)
    x = np.clip((((u - .5) / scale - shift_x * .5) / pupil_scale + .5) * source.shape[1] - .5, 0, source.shape[1] - 1)
    y = np.clip((((v - .5) / scale - shift_y * .5) / pupil_scale + .5) * source.shape[0] - .5, 0, source.shape[0] - 1)
    x0, y0 = x.astype(int), y.astype(int)
    x1, y1 = np.minimum(x0 + 1, source.shape[1] - 1), np.minimum(y0 + 1, source.shape[0] - 1)
    fx, fy = (x - x0)[..., None], (y - y0)[..., None]
    sample = (source[y0, x0] * (1 - fx) + source[y0, x1] * fx) * (1 - fy) + (source[y1, x0] * (1 - fx) + source[y1, x1] * fx) * fy
    feather = max(1 / size, min(border, radius))
    mask = np.clip((radius - np.hypot(u - .5, v - .5)) / feather + .5, 0, 1)[..., None] if radius else np.zeros((size, size, 1))
    pixels = base * (1 - mask) + sample * max(0, brightness) * mask
    return Image.fromarray(np.rint(srgb(pixels) * 255).astype('uint8'), 'RGB')
