"""Read-only preview data for the game's Hero Detail backdrop materials."""

import math
import re


_THEMES = 'UI/Materials/HeroDetail/'
_COMMON_THEME = _THEMES + '2014/2014001/'
_LOGO = re.compile(r'MI_MeshMat_(?P<identity>[\d_]+?)(?P<layer>logo1|logo|bg)\.uasset$', re.I)

# The skin IDs are verified against the lobby level's own costume references.
# Layer bounds place the original texture cards in a fixed viewport composition.
_ENVIRONMENTS = {
    '1059503': ('2048001405', (
        ('Tex_14', (0, 0, 1, 1)),
        ('Tex_2', (.05, .65, .90, .35)),
        ('BG_8', (-.06, -.06, .47, .73)),
        ('BG_3', (.72, -.06, .32, .61)),
        ('BG_6', (-.04, .46, .67, .57)),
        ('BG_1', (.43, .45, .61, .57)),
    ), 'VFX/Textures/Characters/1059/1059503/T_Logo_1059503_46_802_D'),
}


def lobby_environment(skin_id, exists):
    recipe = _ENVIRONMENTS.get(skin_id)
    if not recipe:
        return {}
    level, layout, mark = recipe
    stem = f'Environment/Lobby/{level[:4]}/{level}/Texture/T_{level}_'
    if not exists(stem + layout[0][0]):
        return {}
    result = {'level': f'Maps/Lobby/{level[:4]}/Lobby_{level}', 'environment': [
        {'texture': stem + name, 'bounds': rect, 'cover': index == 0}
        for index, (name, rect) in enumerate(layout) if exists(stem + name)
    ]}
    for layer in result['environment']:
        if layer['texture'] == stem + 'Tex_2':
            # The floor plane samples the sand region of a shared, packed texture.
            layer.update(crop=(.21, .625, .51, .235), feather=.16)
    if exists(mark):
        result['emblem'] = {'texture': mark, 'opacity': .88}
        result['emblem_light'] = None
    return result


def theme_assets(skin_id, entries):
    """Prefer exact costume art and use the hero's common-stage set for other costumes."""
    hero = skin_id[:4]
    paths = sorted(set(entries), key=str.casefold)
    matches = {}
    for path in paths:
        parts = path.split('/')
        if len(parts) < 8 or parts[5].casefold() != 'logo' or parts[6] != hero:
            continue
        logo = _LOGO.fullmatch(parts[-1])
        if not logo:
            continue
        identity = logo['identity'].rstrip('_').rsplit('_', 1)[-1]
        exact = identity.endswith(skin_id)
        if not exact and identity != hero:
            continue
        theme = '/'.join(parts[:5]) + '/'
        layers = matches.setdefault((exact, theme, logo['identity'].rstrip('_')), {})
        layers.setdefault(logo['layer'].casefold(), path[:-7])

    paired = list(matches.items())
    indexed = {path.casefold(): path[:-7] for path in paths}
    silhouette = indexed.get((_THEMES + f'MI_Herodetail_Character_{hero}.uasset').casefold())
    if silhouette and not any(identity[0] for identity, _ in paired):
        common = {
            'background': indexed.get((_THEMES + 'MI_Herodetail_BG.uasset').casefold()),
            'floor': indexed.get((_THEMES + f'HeroGallery_Config_FR/MI_Dimian_{hero}.uasset').casefold()),
            'accent': indexed.get((_THEMES + f'MI_Herodetail_ColorOffset_{hero}.uasset').casefold()),
            'art': silhouette, 'emblem': silhouette,
        }
        return {role: path for role, path in common.items() if path}
    if paired:
        (exact, theme, _), marks = max(paired, key=lambda item: (
            item[0][0], item[0][1].casefold() == _COMMON_THEME.casefold(), len(item[1])))
        if exact and not marks.keys() & {'logo', 'logo1'}:
            inherited = next((layers for (specific, root, _), layers in paired
                              if not specific and root == theme and layers.keys() & {'logo', 'logo1'}), {})
            marks = {**inherited, **marks}
    else:
        theme, marks = _COMMON_THEME, {}
    result = {}
    for kind in ('background', 'floor'):
        prefix = f'mi_{kind}_'
        candidates = (path for path in paths if path.casefold().startswith(theme.casefold())
                      and path.rsplit('/', 1)[-1].casefold().startswith(prefix))
        material = min(candidates, key=lambda path: path.count('/'), default=None)
        if material:
            result[kind] = material[:-7]
    for layer, role in (('logo', 'emblem'), ('logo1', 'emblem_light'), ('bg', 'art')):
        if layer in marks:
            result[role] = marks[layer]
    if 'emblem' not in result and 'emblem_light' in result:
        result['emblem'] = result.pop('emblem_light')
    return result


def _names(material, rows, field):
    return {row['name'].casefold(): row[field]
            for kind in ('inherited_' + rows, rows) for row in material.get(kind, ())}


def _colour(rgb):
    if not rgb or len(rgb) < 3 or not all(isinstance(x, (int, float)) and math.isfinite(x) for x in rgb[:3]):
        return None
    def srgb(value):
        value = max(0, min(1, value))
        return round(255 * (12.92 * value if value <= .0031308 else 1.055 * value ** (1 / 2.4) - .055))
    return '#' + ''.join(f'{srgb(value):02x}' for value in rgb[:3])


def _opacity(value):
    return max(0, min(1, value)) if isinstance(value, (int, float)) and math.isfinite(value) else 1


def stage_recipe(assets, read):
    """Pass authored colours, image references and mask channels to the compositor."""
    from atelier import jobs

    stage = {}
    for kind, path in assets.items():
        try:
            material = read(path)
        except jobs.Cancelled:
            raise
        except (OSError, RuntimeError, ValueError, KeyError):
            continue
        colors = _names(material, 'colors', 'rgba')
        scalars = _names(material, 'scalars', 'value')
        textures = {name.casefold(): value for name, value in material.get('textures', {}).items() if value}
        if kind == 'background':
            for key, param, common in (('top', 'base_color_up', 'colora'), ('bottom', 'base_color_down', 'colorb')):
                value = _colour(colors.get(param) or colors.get(common))
                if value:
                    stage[key] = value
        elif kind == 'accent':
            if color := _colour(colors.get('color')):
                stage['bottom'] = color
        elif kind == 'floor':
            color = _colour(colors.get('color') or colors.get('colora'))
            texture = textures.get('base01tex') or textures.get('masktex')
            if color or texture:
                stage[kind] = {'color': color, 'texture': texture, 'channel': 'red',
                               'opacity': _opacity(scalars.get('base01_opacity', .1))}
        elif kind == 'art':
            if texture := textures.get('basetex') or textures.get('maintex'):
                stage[kind] = {'texture': texture, 'opacity': _opacity(scalars.get('opacity', 1))}
        elif kind in ('emblem', 'emblem_light'):
            if texture := textures.get('mask') or textures.get('masktex') or textures.get('basetex'):
                tone = _colour(colors.get('color')) or ('#edf2ff' if 'masktex' in textures else None)
                stage[kind] = {'texture': texture, 'channel': 'red', 'color': tone,
                               'opacity': _opacity(scalars.get('opacity', 1))}
    return stage
