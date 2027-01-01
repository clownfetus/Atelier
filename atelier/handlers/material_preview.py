# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Derived viewport surfaces; authored material documents remain untouched."""
import math
import re

import numpy as np
from PIL import Image


_IRON_MAN_DISSOLVE_MASTERS = {
    'characters/1034/1034001/materials/m_1034001_weapon',
    'characters/1034/1034001/materials/m_1034001_weapon01',
    'characters/1034/1034501/materials/m_1034501_weapon',
    'characters/1034/1034501/materials/m_1034501_weapon01',
    'characters/1034/1034commonmaterial/m_1034502_mucusweapon',
}
# These baked arms share the weapon master and dissolve controls with ability geometry.
_IRON_MAN_ARM_MATERIALS = {
    *(f'characters/1034/{skin}/materials/{form}mi_{skin}_equip_06'
      for skin in ('1034001', '1034100') for form in ('', 'lobby/')),
    'characters/1034/1034500/materials/mi_1034500_equip_04',
    'characters/1034/1034500/materials/lobby/mi_1034500_equip_03',
}
_BIG_SHOT_HOLOGRAM_MASTERS = {
    'characters/1034/1034commonmaterial/m_1034503_weapon02',
    'characters/1034/1034commonmaterial/m_1034503_weapon03',
}
_ARCTIC_WEAPON_ICE = {
    f'characters/1034/{skin}/weapons/{part}/materials/mi_{skin}_{part}_{suffix}': f'mi_wp_1034003_{part}_01'
    for skin in ('1034003', '1034005', '1034006')
    for part, suffix in (('energybeamemitter', 'weapon_02'), ('floatinggun', 'ice_02'))
}
_HIDDEN_MATERIALS = {'characters/common/materials/m_hide', 'characters/common/materials/mi_hide'}
_LUNA_STAGE_PLATFORM = re.compile(
    r'VFX/Materials/Characters/1031/Materials/1031313/MI_1031313_Plane_30_00[12]', re.I,
)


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


_SPLIT_EYE_SLOTS = ('IrisBaseColorLeft', 'IrisBaseColorRight', 'ScleraBaseColor')
_LUNA_TOOTH = 'Characters/Common/Textures/Tooth/T_Common_Tooth_D_02'


def luna_split_eye_textures(params, game_rel):
    surface = params.get('surface') or {}
    master = surface.get('shader_master') or surface.get('parent') or ''
    textures = params.get('textures') or {}
    path = r'Characters/1031/(10313(?:09|13|14|15|17|18))/Materials/(?:Lobby/)?MI_\1_Eyes_01'
    if (master.casefold() != 'm_common_differenteye_opt' or not re.fullmatch(path, game_rel or '', re.I)
            or not all(textures.get(slot) for slot in _SPLIT_EYE_SLOTS)):
        return {}
    # Night Nebula and Jade Jewel share Disco Pop's mouth UVs and omit the tooth override.
    return {**{slot: textures[slot] for slot in _SPLIT_EYE_SLOTS},
            'ToothBaseColor': textures.get('ToothBaseColor') or _LUNA_TOOTH}


def eye_emission(params):
    """Recognise the shared iris emission when the game supplies no emissive texture."""
    from atelier.handlers.meshmat import texture_role

    surface = params.get('surface') or {}
    shader = surface.get('shader_master') or surface.get('parent', '')
    path = surface.get('shader_master_path') if surface.get('shader_master') else surface.get('parent_path')
    textures = params.get('textures') or {}
    if (shader.casefold() not in ('m_common_eye', 'm_common_eye_opt')
            or path and path.casefold() != 'characters/common/materials/' + shader.casefold()
            or not eye_material(params)
            or any(texture and (texture_role(name) == 'emissive' or name.casefold() in ('irisbasecolorleft', 'irisbasecolorright'))
                   for name, texture in textures.items())):
        return False
    scalars = _eye_inputs(params, 'scalars', 'value')
    strength = scalars.get('EmissiveStrength', 0)
    colour = _eye_inputs(params, 'colors', 'rgba').get('EmissiveColor', [])[:3]
    return (isinstance(strength, (int, float)) and math.isfinite(strength) and strength > 0
            and len(colour) == 3 and all(isinstance(value, (int, float)) and math.isfinite(value) for value in colour)
            and any(value > 0 for value in colour))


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


def _stdadv_preview(params):
    surface = params.get('surface') or {}
    master = surface.get('shader_master') or surface.get('parent', '')
    path = surface.get('shader_master_path') if surface.get('shader_master') else surface.get('parent_path')
    if master.casefold() != 'm_stdadv' or (path and path.casefold() != 'vfx/materials/materiallibrary/m_stdadv'):
        return False
    textures = {name.casefold(): texture for name, texture in (params.get('textures') or {}).items() if texture}
    classes = {name.casefold(): kind for name, kind in (params.get('texture_classes') or {}).items()}
    maps = {name for name in textures if classes.get(name, 'Texture2D') == 'Texture2D'}
    vectors = {row['name'].casefold() for key in ('inherited_colors', 'colors') for row in params.get(key, ())}
    return ('basecolor' not in textures and {'basetexture1', 'basetexture2'} <= maps
            and bool(maps & {'mask', 'basenoisetex01'})
            and {'uvtile_base01', 'uv_tile_base02'} <= vectors)


def effect_surface(params, read_parent, find_parent, visited=(), *, authored=None):
    """Keep inactive/unsupported animated effects from becoming opaque sheets.

    Recognised layers get a derived viewport recipe. Other animated effects can
    be omitted from the preview without hiding sections in an exported mod.
    """
    surface = params.get('surface') or {}
    if not re.search('translucent|additive|alphacomposite', surface.get('blend_mode', ''), re.I):
        return params
    # The effect's uniform switches: Alpha, and ability-scoped ones such as 102601Alpha.
    # Step1_Alpha, Smooth Alpha and the like shape the effect and are not switches.
    if not visited and _stdadv_preview(params):
        scalars = {row['name'].casefold(): row['value']
                   for key in ('inherited_scalars', 'scalars') for row in params.get(key, ())}
        if any(value == 0 for name, value in scalars.items() if re.fullmatch(r'\d*alpha', name)):
            return {**params, 'surface': {**surface, 'opacity': 0, 'preview_omitted': 'Disabled game effect'}}
        return {**params, 'surface': {**surface, 'effect_preview': 'stdAdv'}}

    # Keep the omission rules for other graphs based on their own authored inputs.
    original = params if authored is None else authored
    textures = original.get('textures') or {}
    scalars = {row['name'].casefold(): row['value'] for row in original.get('scalars', [])}
    switches = [value for name, value in scalars.items() if re.fullmatch(r'\d*alpha', name)]
    reason = None
    if not textures.get('BaseColor'):
        if any(value == 0 for value in switches):
            reason = 'Disabled game effect'
        elif ((surface.get('parent_path') or '').casefold() in (
                'characters/1022/1022commonmaterial/m_1022001_vibraniumshield_02',
                'characters/1022/1022001/materials/m_1022001_vibraniumshield')
                and textures.get('BaseTexture1') and textures.get('BaseTexture4')
                and not (params.get('textures') or {}).get('BaseColor')):
            # These two moving energy passes otherwise draw as opaque bands
            # over the star and metal rim. The painted shield is a separate slot.
            reason = 'Animated game effect'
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
    authored = inherited_opacity(params, read_parent, find_named)
    inputs = preview_inputs(authored, read_parent, find_named)
    return eye_layers(effect_surface(inputs, read_parent, find_named, authored=authored), find_named)


def standing_body_surface(params, mesh_game_rel):
    """Identify integrated props and ability sections for the standing preview."""
    mesh_game_rel = mesh_game_rel or ''
    surface = params.get('surface') or {}
    material = params.get('preview_game_rel') or params.get('game_rel') or ''
    if (re.fullmatch(r'Characters/1048/1048301/Meshes/SK_1048_1048301(?:_Lobby)?', mesh_game_rel, re.I)
            and re.fullmatch(r'Characters/1048/(104830[156])/(?:Weapons/)?Materials/(?:Lobby/)?MI_\1_Weapon_02', material, re.I)
            and (params.get('slot_name') or '').casefold() == 'mi_1048301_weapon_02'):
        # This is the drawn blade. Its dissolve normally leaves the sheathed
        # sword visible on its separate slot in the standing preview.
        return {**params, 'preview_ability_weapon': True}
    if (material.casefold() == 'vfx/materials/characters/1042/materials/mi_vertexanimation_6_501'
            and re.fullmatch(r'Characters/1042/1042\d{3}/Weapons/SpiderNest/Meshes/SK_[^/]+', mesh_game_rel, re.I)):
        # This deployment effect duplicates the complete nest surface. It is
        # enabled by the vertex animation and otherwise washes out the paint.
        return {**params, 'preview_hidden': True}
    if (mesh_game_rel.casefold() == 'characters/1030/1030001/meshes/sk_1030_1030001'
            and material.casefold() == 'characters/1030/1030004/materials/mi_1030004_equip_04'
            and (params.get('slot_name') or '').casefold() == 'mi_1030001_equip_04'
            and not params.get('shared_slots') and not params.get('mapping_error')):
        # The standing show mesh hides this second cape. Keep the gameplay
        # section available to inspect with the ability toggle.
        return {**params, 'preview_ability_weapon': True}
    if material.casefold() in _HIDDEN_MATERIALS and re.fullmatch(
        r'Characters/1030/1030\d{3}/Mesh(?:e)?s/SK_[^/]+', mesh_game_rel, re.I
    ):
        return {**params, 'preview_hidden': True}
    if material.casefold() in _HIDDEN_MATERIALS and re.fullmatch(
        r'Characters/1036/(1036505|1036800)/Meshes/SK_1036_\1(?:_Lobby)?', mesh_game_rel, re.I
    ):
        return {**params, 'preview_hidden': True}
    if (re.fullmatch(r'Characters/1036/(1036002|1036504)/Meshes/SK_1036_\1(?:_Lobby)?', mesh_game_rel, re.I)
            and (params.get('slot_name') or '').casefold() == 'mi_1036001_punches'
            and not params.get('shared_slots') and not params.get('mapping_error')):
        # The web punch covers the gloved forearm only during the attack.
        # The winter Lobby mesh assigns a local instance of the common hide master.
        if material.casefold() == 'vfx/materials/characters/1036/materials/mi_punches_2_005':
            return {**params, 'preview_ability_weapon': True}
        if (material.casefold() in _HIDDEN_MATERIALS or
                (material.casefold().endswith('/mi_hide')
                 and (surface.get('parent_path') or '').casefold() == 'characters/common/materials/m_hide')):
            return {**params, 'preview_hidden': True}
    if material.casefold() in _HIDDEN_MATERIALS and re.fullmatch(
        r'Characters/(?:(1039|1043|1066)/\1\d{3}/Meshes/SK_\1_\1\d{3}_Lobby|1043/1043502/Meshes/SK_1043_1043502)',
        mesh_game_rel, re.I,
    ):
        return {**params, 'preview_hidden': True}
    if (re.fullmatch(r'Characters/1041/(1041\d{3})/Meshes/SK_1041_\1(?:_Lobby)?', mesh_game_rel, re.I)
            and material.rsplit('/', 1)[-1].casefold() in {'m_hide', 'mi_hide'}):
        # The active arm uses a different slot. Some costumes author their
        # hidden arm or tentacle sections with a local copy of M_Hide.
        return {**params, 'preview_hidden': True}
    if re.fullmatch(r'Characters/1049/(1049\d{3})/Meshes/SK_1049_\1(?:_Lobby)?', mesh_game_rel, re.I):
        if material.casefold() in _HIDDEN_MATERIALS:
            return {**params, 'preview_hidden': True}
        if (mesh_game_rel.casefold() in (
                'characters/1049/1049001/meshes/sk_1049_1049001',
                'characters/1049/1049001/meshes/sk_1049_1049001_lobby',
            )
                and (params.get('slot_name') or '').casefold() in ('mi_1049001_hair_01_angerhair', 'mi_1049001_hair_01')
                and re.fullmatch(r'Characters/1049/1049001/Materials/(?:Lobby/)?MI_1049001_Hair_1', material, re.I)
                and not params.get('shared_slots') and not params.get('mapping_error')):
            # The standing idle uses the regular hair beneath the rage layer.
            return {**params, 'preview_hidden': True}
    if (mesh_game_rel.casefold() == 'characters/1046/1046001/meshes/sk_1046_1046001_lobby'
            and material.casefold() in _HIDDEN_MATERIALS
            and (params.get('slot_name') or '').casefold() == 'mi_facial_bs'):
        return {**params, 'preview_hidden': True}
    if re.fullmatch(r'Characters/1014/(1014\d{3})/Meshes/SK_1014_\1(?:_Lobby)?', mesh_game_rel, re.I):
        if material.casefold() in _HIDDEN_MATERIALS:
            return {**params, 'preview_hidden': True}
        if (not mesh_game_rel.casefold().endswith('_lobby') and re.fullmatch(
                r'Characters/1014/1014\d{3}/.+/MI_(?:WP_)?1014\d{3}_GatlingGun_(?:Weapon_)?\d+', material, re.I)):
            # The deployed turret shares the gameplay rig's mesh and has dedicated slots.
            return {**params, 'preview_ability_weapon': True}
    if re.fullmatch(r'Characters/1060/1060\d{3}/Meshes/(10600|10601)/SK_\1_[^/]+', mesh_game_rel, re.I):
        master_path = surface.get('shader_master_path') or surface.get('parent_path') or ''
        if material.casefold() in _HIDDEN_MATERIALS or master_path.casefold() in _HIDDEN_MATERIALS:
            return {**params, 'preview_hidden': True}
        if '/meshes/10600/' in mesh_game_rel.casefold():
            master = (surface.get('shader_master') or surface.get('parent') or '').casefold()
            if (mesh_game_rel.casefold() == 'characters/1060/1060302/meshes/10600/sk_10600_1060302_lobby'
                    and material.casefold() == 'characters/1060/1060302/materials/lobby/mi_1060302_tail_01'
                    and master == 'm_1060302_crystal'):
                # The standing Lobby uses the single spectral tail. The
                # crystal meshes are used by the other forms.
                return {**params, 'preview_hidden': True}
            spectral = master in ('m_1060foxtail', 'm_1060001_foxtail_4_001')
            crystal = master == 'm_1060002_crystal_02' and '_tail_' in (params.get('slot_name') or '').casefold()
            switches = (row['value'] for group in ('scalars', 'inherited_scalars') for row in params.get(group, ())
                        if row['name'].casefold() == 'open_fx_1060')
            # The fur is for the transformation. The Lobby MI's switch keeps
            # its side tails inactive, including on the crystal costumes.
            if master == 'm_1060_tailhair' or ((spectral or crystal) and next(switches, None) == 0):
                return {**params, 'preview_hidden': True}

    if re.fullmatch(r'Characters/1031/1031\d{3}/Mesh(?:e)?s/SK_[^/]+', mesh_game_rel, re.I):
        master = surface.get('shader_master') or surface.get('parent') or ''
        if (master.casefold() == 'm_1031001_1031_icestage_fx' or material.casefold() in _HIDDEN_MATERIALS
                or _LUNA_STAGE_PLATFORM.fullmatch(material)):
            return {**params, 'preview_hidden': True}

    mesh = re.fullmatch(r'Characters/1034/(1034[0-9]{3})/Meshes/SK_1034_\1(?:_Lobby)?', mesh_game_rel, re.I)
    if not mesh:
        return params
    material = (params.get('game_rel') or '').casefold()
    if material in _HIDDEN_MATERIALS:
        if params.get('preview_game_rel') and not params.get('material_error'):
            return {**params, 'preview_ability_weapon': True, 'token': None}
        return {**params, 'preview_hidden': True}
    master = surface.get('shader_master_path') if surface.get('shader_master') else surface.get('parent_path')
    master = (master or '').casefold()
    blend = surface.get('blend_mode', '').casefold()
    # The emitter and floating gun each have a separate layer of ice. The
    # recolours use Opacity instead of DissolveProcess on that layer.
    if (mesh_game_rel.casefold() == 'characters/1034/1034003/meshes/sk_1034_1034003'
            and master == 'characters/1034/1034commonmaterial/m_1034003_weapon01'
            and blend == 'blend_masked' and not params.get('shared_slots')
            and _ARCTIC_WEAPON_ICE.get(material) == (params.get('slot_name') or '').casefold()):
        return {**params, 'preview_ability_weapon': True}
    if mesh[1] == '1034503' and master in _BIG_SHOT_HOLOGRAM_MASTERS and blend == 'blend_translucentgreytransmittance':
        # Equip_01_F can share the railgun material. Keep the coat binding and
        # any material shared with an unresolved section outside the toggle.
        index = params.get('slot_index')
        if type(index) is int and index >= 0 and not params.get('shared_slots') and re.fullmatch(
                r'MI_1034503_(?:FloatingGun|Railgun)_(?:01|02|E)', params.get('slot_name') or '', re.I):
            return {**params, 'preview_ability_weapon': True}
        return params
    if (blend != 'blend_masked' or master not in _IRON_MAN_DISSOLVE_MASTERS
            or material in _IRON_MAN_ARM_MATERIALS):
        return params
    scalars = {row['name'].casefold(): row['value']
               for key in ('inherited_scalars', 'scalars') for row in params.get(key, ())}
    dissolve = scalars.get('dissolveprocess')
    if type(dissolve) not in (int, float) or dissolve != 1:
        return params
    return {**params, 'preview_ability_weapon': True}


def _eye_inputs(params, group, field):
    return {item['name']: item[field] for key in ('inherited_' + group, group) for item in params.get(key, [])}


def _iris_coverage(u, v, radius, border, size):
    feather = max(1 / size, min(border, radius))
    return np.clip((radius - np.hypot(u - .5, v - .5)) / feather + .5, 0, 1) if radius else np.zeros_like(u)


def eye_emissive_mask(params, size=512):
    scalars = _eye_inputs(params, 'scalars', 'value')
    radius, border = scalars.get('IrisUVRadius', .12), scalars.get('IrisBorderWidth', 0)
    if not all(isinstance(value, (int, float)) and math.isfinite(value) for value in (radius, border)):
        raise ValueError('Eye material contains invalid iris mask parameters')
    uv = (np.arange(size) + .5) / size
    u, v = np.meshgrid(uv, uv)
    mask = _iris_coverage(u, v, max(0, min(.5, radius)), border, size)
    # With clamped sampling, UVs in the mouth tile read these unlit edge texels.
    mask[:, [0, -1]] = 0
    mask[[0, -1], :] = 0
    return Image.fromarray(np.rint(mask * 255).astype('uint8'))


def eye_image(iris, sclera, params, size=512):
    """Static eye colour preview using the authored iris radius and sclera tint.

    The game adds view-dependent refraction and parallax; this composite supplies
    the missing colour layers without replacing the original editable textures.
    """
    if type(size) is not int or not 8 <= size <= 1024:
        raise ValueError('Eye preview size must be between 8 and 1024')
    scalars = _eye_inputs(params, 'scalars', 'value')
    colors = _eye_inputs(params, 'colors', 'rgba')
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
    # Keep source layers in bytes. Interpolate in linear light a strip at a time
    # so the larger close-up doesn't need full-frame floating-point working maps.
    decode = linear(np.arange(256, dtype=np.float64) / 255)
    sclera_layer = sclera.convert('RGB').resize((size, size), Image.Resampling.BILINEAR)
    # A per-channel lookup tints the entire sclera once. Only pixels within
    # the feathered iris can require the more expensive bilinear sampling.
    palette = np.rint(255 * srgb(np.maximum(tint, 0)[:, None] * decode)).astype('uint8')
    output = np.array(sclera_layer.point(palette.ravel().tolist()))
    uv = (np.arange(size) + .5) / size
    covered = np.flatnonzero(_iris_coverage(uv, .5, radius, border, size))
    if not len(covered):
        return Image.fromarray(output)
    area = slice(covered[0], covered[-1] + 1)
    u = uv[None, area]
    base = np.asarray(sclera_layer)
    source = np.asarray(iris.convert('RGB'))
    # Fit the complete iris image inside its authored small circle. Sampling it
    # with unmodified globe UVs displays just its dark central pupil instead.
    pupil_scale = max(.05, min(pupil_scale, 4))
    scale = max(2 * radius, 1e-6)
    x = np.clip((((u - .5) / scale - shift_x * .5) / pupil_scale + .5) * source.shape[1] - .5, 0, source.shape[1] - 1)
    x0 = x.astype(int)
    x1 = np.minimum(x0 + 1, source.shape[1] - 1)
    fx = (x - x0)[..., None]
    for start in range(area.start, area.stop, 128):
        rows = slice(start, min(area.stop, start + 128))
        v = uv[rows, None]
        y = np.clip((((v - .5) / scale - shift_y * .5) / pupil_scale + .5) * source.shape[0] - .5, 0, source.shape[0] - 1)
        y0 = y.astype(int)
        y1 = np.minimum(y0 + 1, source.shape[0] - 1)
        fy = (y - y0)[..., None]
        top = decode[source[y0, x0]] * (1 - fx) + decode[source[y0, x1]] * fx
        bottom = decode[source[y1, x0]] * (1 - fx) + decode[source[y1, x1]] * fx
        sample = top * (1 - fy) + bottom * fy
        mask = _iris_coverage(u, v, radius, border, size)[..., None]
        sclera_rgb = decode[base[rows, area]] * np.maximum(tint, 0)
        pixels = sclera_rgb * (1 - mask) + sample * max(0, brightness) * mask
        output[rows, area] = np.rint(srgb(pixels) * 255).astype('uint8')
    return Image.fromarray(output)


def split_eye_image(left, right, sclera, teeth, params, size=512):
    atlas = Image.new('RGB', (3 * size, size))
    atlas.paste(eye_image(left, sclera, params, size), (0, 0))
    atlas.paste(eye_image(right, sclera, params, size), (size, 0))
    atlas.paste(teeth.convert('RGB').resize((size, size), Image.Resampling.BILINEAR), (2 * size, 0))
    return atlas
