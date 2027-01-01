# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Scalp hair exchange between stock costumes on the same character rig.

The project stores a small recipe and its reviewed preview. Every export
rebuilds from the original installed meshes and checks the cooked result.
"""
from collections import Counter
from dataclasses import dataclass, replace
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

import numpy as np

from atelier import config, jobs
from atelier.handlers import mesh, mesh_lods, meshedit, meshreplace, meshstudio, meshsurvey
from atelier.handlers.mesh_skin import copy_skin_rows
from atelier.handlers import hair_strands
from atelier.storage import atomic_json

_BODY = re.compile(r'Characters/(\d{4})/(\d{7})/Meshes/(?:(\d{5,6})/)?SK_(\d{4,6})_\2(_Lobby)?')
_HAIR = re.compile(r'(?:^|_)hair(?:_?(\d+))?(?:_?(?:lines?|flyaways?|strands?))?(?:_\d+)?$', re.I)
_HAIR_BONE = hair_strands.HAIR_BONE
_RIM = re.compile(r'MI_\d+(?:_\d{5,6})?(?:_MK)?_Rim_HeroDetails$', re.I)
_RIM_SLOT = re.compile(r'(?:SK_\w+_Lobby_Rim_)?MI_Rim1?$', re.I)
_DETAIL_SLOT = re.compile(r'MI_\w+_(?:Hair_?Cup|Lines)$', re.I)
_NUMBERED_HAIR = re.compile(r'MI_\w+_Hair_0([12])$', re.I)
_FACE_TAG = re.compile('睫毛|眉毛|胡须|eyelash|beard|brow', re.I)
_RETRY = 'The installed hair or mesh changed. Preview the swap again.'


def _identity(path):
    config.validate_game_rel(path)
    match = _BODY.fullmatch(path)
    if (not match or not match[2].startswith(match[1]) or not match[4].startswith(match[1])
            or (match[3] or match[1]) != match[4]):
        raise ValueError('Choose a standard character body in Gameplay or Lobby.')
    return match[1], match[2], match[4], bool(match[5])


def _pair(target, donor):
    hero, skin, rig, lobby = _identity(target)
    other_hero, other_skin, other_rig, other_lobby = _identity(donor)
    if lobby != other_lobby:
        raise ValueError('Gameplay and Lobby bodies need separate previews. Choose the same form.')
    if (hero, rig) != (other_hero, other_rig):
        raise ValueError('The body rigs do not match. Choose the same hero and body.')
    if skin == other_skin:
        raise ValueError('Choose a different costume for this body.')


def _other_form(target, donor):
    """Offer a second review only for the exact counterpart of a validated pair."""
    from atelier.index import index_lookup
    lobby = target.endswith('_Lobby')
    paths = [path.removesuffix('_Lobby') if lobby else path + '_Lobby' for path in (target, donor)]
    lookup = index_lookup()
    for path in paths:
        hit = lookup.get(path.lower() + '.uasset')
        if not hit or hit[0] != path + '.uasset':
            return None
    return {'game_rel': paths[0], 'donor': paths[1], 'form': 'Gameplay' if lobby else 'Lobby'}


def _installed_choices(target):
    """List only installed candidates with this exact rig and presentation."""
    from atelier.handlers.skinnames import skin_name
    from atelier.index import index_lookup
    from atelier.web.browse import char_skin_ids
    hero, skin, rig, lobby = _identity(target)
    _check_project(target)
    lookup = index_lookup()
    result = []
    for other in char_skin_ids(hero):
        if other == skin or not other.startswith(hero):
            continue
        path = target.replace('/' + skin + '/', '/' + other + '/').replace('_' + skin, '_' + other)
        hit = lookup.get(path.lower() + '.uasset')
        if hit and hit[0] == path + '.uasset':
            label = skin_name(other)
            result.append({'game_rel': path, 'skin_id': other, 'label': f'{label} · {other}' if label else other})
    label = skin_name(skin)
    return {'ok': True, 'candidates': result, 'form': 'Lobby' if lobby else 'Gameplay',
            'target_label':f'{label} · {skin}' if label else skin}


def _record(target):
    marker = Path(config.project_base(target) + '.mesh.json')
    if not marker.exists():
        return {}
    record = json.loads(marker.read_text(encoding='utf-8'))
    if not isinstance(record, dict):
        raise ValueError('Could not read this model’s saved edit.')
    return record


def saved(target):
    record = _record(target)
    return record if record.get('state') == 'hair-swap' else None


def _check_project(target):
    base = meshreplace.target_base(target)
    record = _record(target)
    if ((record and record.get('state') not in ('original', 'hair-swap'))
            or any(Path(base + ext).exists() for ext in ('.blend', '.graft.json', '.blend.graft.json', '.asset.json'))):
        raise ValueError('This body has its own model edit. Use a fresh project to keep the existing edit intact.')
    if Path(base+'.mesh.glb').exists() and meshreplace.digest(base+'.mesh.glb') != record.get('preview_sha256'):
        raise ValueError('The model preview has changed. Move the changed GLB aside before swapping or restoring.')
    return base


def _head(model):
    heads = [i for i, bone in enumerate(model.bones) if bone['name'].casefold() == 'head']
    if len(heads) != 1:
        raise ValueError('The head joint could not be identified uniquely.')
    return mesh._bone_world_matrices(model.bones)[0][heads[0]]


def _scalp_bones(names):
    # A material labelled Hair can also carry eyebrows, eyelashes or a beard.
    # Check the whole palette, including influences outside a preview's eight.
    return bool(names) and all(hair_strands.SUPPORT.fullmatch(name) or _HAIR_BONE.search(name) for name in names)


def _roles(model, path, levels, *, evidence=None):
    skin = _identity(path)[1]
    bindings = list(meshstudio.material_bindings(skin, [{'game_rel': path}], stock_slots=True))
    effective = {s.get('slot_index'): s for s in bindings}
    slots = meshstudio.cooked_slots(path)
    if evidence is not None:
        # Keep the original rows. Indexing by slot alone would hide duplicates.
        evidence.update(path=path, cooked=slots, bindings=bindings)
    names = mesh.material_fnames(model.materials)
    roles = {}
    mixed = []
    numbered = {}
    rim = None
    attachments = []
    sizes = {}
    has_roots = False
    for slot in slots:
        index = slot['index']
        label = slot['slot']
        name_match = _HAIR.search(label or '')
        sections = [[section for section, mapped in zip(lod['sections'], mapping) if mapped == index]
                    for lod, mapping in zip(model.lods, levels)]
        palettes = [[model.bones[b]['name'] for b in model.section_bonemap(section)]
                    for matches in sections for section in matches]
        contains_hair = any(_HAIR_BONE.search(name) for palette in palettes for name in palette)
        material = slot.get('mi')
        material_name = os.path.basename(material or '')
        binding = effective.get(index, {})
        verified = (material and slot.get('via') == 'imports' and binding.get('game_rel') == material
                    and binding.get('mapping_via') == 'imports' and not binding.get('material_set_override')
                    and not binding.get('preview_game_rel') and names[index] == label and names.count(label) == 1)
        if contains_hair and _RIM_SLOT.fullmatch(label or '') and _RIM.fullmatch(material_name):
            if (not verified or rim or not sections[0] or any(len(group) > 1 for group in sections)
                    or any(s.get('disabled') or s.get('cloth_asset', -1) >= 0 for group in sections for s in group)):
                raise ValueError('The hair outline cannot be separated safely from this costume.')
            rim = (index, material)
            continue
        if (not name_match and contains_hair and verified and (
                _DETAIL_SLOT.fullmatch(label or '') or
                (re.fullmatch(r'MI_\d+_Highpoly', label or '', re.I)
                 and all(_scalp_bones(palette) for palette in palettes)))):
            # These labels omit the role. Only use the imported hair material
            # when the effective costume binding still points to it.
            name_match = _HAIR.search(material_name)
        if not name_match:
            if contains_hair:
                if (_HAIR.search(os.path.basename(material or '')) or
                        re.search(r'hair|braid|bang|strand|ponytail|头发|发丝|_line|_rim', label or '', re.I)):
                    raise ValueError('An extra hair or outline layer has an uncertain binding. Choose another costume.')
                attachments.append(label)
            continue
        if not palettes:
            continue
        independent = all(_scalp_bones(palette) for palette in palettes)
        if not independent and not contains_hair:
            if (sections[0] and sections[0][0]['num_tris'] > 5000 and
                    any(name.casefold() == 'head' for name in palettes[0])):
                raise ValueError('A large hair layer shares its slot with facial or body details. Use Blender for this costume.')
            continue
        if not sections[0] or any(len(matches) > 1 for matches in sections):
            raise ValueError('The hair is merged, repeated or missing at a detail level.')
        if not verified or not _HAIR.search(material_name):
            raise ValueError(f'{label} has a shared, overridden or uncertain material binding.')
        if any(row.get('disabled') or row.get('cloth_asset', -1) >= 0 for matches in sections for row in matches):
            raise ValueError('The hair depends on a disabled or cloth section. Use Blender for this costume.')
        tags = slot.get('gameplay_tags') or []
        facial = any(_FACE_TAG.search(tag) for tag in tags)
        number = _NUMBERED_HAIR.fullmatch(label)
        if (not independent and not facial and number and number[1] == '1'
                and _NUMBERED_HAIR.fullmatch(material_name) and material_name.lower().endswith('_01')
                and all(len(group) == 1 for group in sections)
                and any('spine_05' in palette for palette in palettes)
                and all(any(name.lower().startswith('hari_') for name in palette) for palette in palettes)):
            independent = all(hair_strands.nape_support(_sections(model, i)[mapping.index(index)], model.bones)
                              for i, mapping in enumerate(levels))
        if not independent:
            mixed.append((index, material))
            # Some Lobby bodies share both numbered material slots with
            # facial features. Names only nominate them for the island test.
            if number and material_name.casefold() == label.casefold() and not facial:
                numbered[int(number[1])] = (index, material)
            continue
        if facial:
            if contains_hair:
                raise ValueError('A combined hair and face material cannot be separated safely.')
            continue
        # Numbered scalp roles disambiguate the occasional out-of-order slot.
        numbers = [re.search(r'\.头发(\d*)$', tag) for tag in tags]
        roles_in_tags = {int(match[1] or 1) for match in numbers if match}
        role = next(iter(roles_in_tags), int(name_match[1] or (2 if 'line' in label.lower() else 1)))
        if role in roles or len(roles_in_tags) > 1:
            raise ValueError('Several sections claim the same hair slot. Use Blender to choose the parts.')
        roles[role] = (index, material)
        sizes[role] = sections[0][0]['num_tris']
        has_roots |= contains_hair
    # Compare the size of both shared layers after removing face triangles.
    shared = not roles and len(numbered) == len(mixed) and 1 in numbered
    if shared:
        roles[1] = numbered[1]
        mixed = [numbered[2]] if 2 in numbered else []
    elif not roles or not has_roots:
        raise ValueError('No separate scalp hair was found. Face, brow and mixed sections stay on the original model.')
    if len(mixed) > 1:
        raise ValueError('Several hair layers share other body parts. Choose another costume or use Blender.')
    # Some costumes give linework its own section, occasionally present only
    # at the closest two levels. Others combine it with the brow material.
    standalone = not mixed and 1 in roles and 2 in roles and sizes[2] * 3 < sizes[1]
    detail = roles.pop(2) if standalone else mixed[0] if mixed else None
    if any(index not in mapping for index, _ in roles.values() for mapping in levels):
        raise ValueError('The scalp is missing at a lower detail level.')
    return roles, detail, standalone, attachments, rim, shared


@dataclass
class Body:
    model: mesh.Mesh
    levels: list
    roles: dict
    stamp: list
    strands: tuple | None = None
    standalone: bool = False
    attachments: tuple = ()
    masks: tuple = ()
    slot_reserved: bool = False
    rim: tuple | None = None
    rim_masks: tuple = ()
    scalp_masks: tuple = ()
    cut_only: bool = False
    evidence: dict | None = None
    hair_layers: tuple = ()

    def scalp(self, level, parts, role):
        part = parts[self.levels[level].index(self.roles[role][0])]
        if self.scalp_masks:
            return hair_strands.portion(part, self.scalp_masks[level])
        return part

    def detail_index(self, level, *, outline=False):
        layer = self.rim if outline else self.strands
        if layer and layer[0] in self.levels[level]:
            return self.levels[level].index(layer[0])
        return None


def _check_layout(report, path):
    # The general Blender preflight still excludes high-precision tangents.
    # Hair swaps can preserve that layout without changing other restrictions.
    if 'cloth' in report.get('unsupported', ()):
        raise ValueError(f'{os.path.basename(path)} uses cloth simulation. '
                         'Swapping hair could break the cloth mapping. Choose another costume.')
    tangents_only = (report.get('status') == 'unsupported'
                     and report.get('unsupported') == ['high_precision_tangent'])
    if 'bone_weight_16' in report.get('unsupported', ()):
        raise ValueError(f'{os.path.basename(path)} uses unsupported 16-bit bone weights. Choose another costume.')
    lods = report.get('lods', [])
    for level, lod in enumerate(lods):
        if lod.get('blob') == 'missing' or lod.get('cooked_out') or lod.get('index', level) != level:
            raise ValueError(f'{os.path.basename(path)} is missing LOD {level}. Choose another costume.')
    if report.get('lod_count', len(lods)) > len(lods):
        raise ValueError(f'{os.path.basename(path)} could not be read at LOD {len(lods)}. Choose another costume.')
    if report.get('status') != 'ok' and not tangents_only:
        raise ValueError(f'{os.path.basename(path)} cannot be rebuilt at every detail level. Choose another costume.')


def _load(path, *, donor=False):
    from atelier.index import index_lookup
    installed = index_lookup()

    def exact(asset):
        hit = installed.get(asset.lower() + '.uasset')
        return hit and hit[0] == asset + '.uasset' and hit[2] == 'Marvel/Content/Marvel/'

    if not exact(path):
        raise ValueError('This exact body is unavailable in the installed game files.')
    base = meshedit._resolve_base(path)
    _check_layout(meshsurvey.probe(base), path)
    try:
        model = mesh.Mesh(base)
    except NotImplementedError as error:
        raise ValueError(f'{os.path.basename(path)} has an unsupported weight layout. Use another costume.') from error
    maps = mesh_lods.load_material_maps(base)
    if maps and len(maps) != len(model.lods):
        raise ValueError(f'{os.path.basename(path)} has an incomplete LOD material map. Choose another costume.')
    levels = []
    for index, lod in enumerate(model.lods):
        rank = lod.get('layout', {}).get('source_index', index)
        if rank != index or lod.get('bone_weight_16'):
            raise ValueError('This costume has an unsupported detail or weight layout.')
        mapping = maps[rank] if rank < len(maps) else []
        slots = [mesh_lods.material_index(section, mapping) for section in lod['sections']]
        if any(slot >= len(model.materials) for slot in slots):
            raise ValueError(f'{os.path.basename(path)} LOD {index} refers to a missing material slot.')
        levels.append(slots)
    stamp = [meshreplace.digest(base + ext) for ext in ('.uasset', '.uexp', '.ubulk')]
    evidence = {}
    roles, strands, standalone, attachments, rim, shared = _roles(model, path, levels, evidence=evidence)
    for layer in (*roles.values(), strands, rim):
        if layer and not exact(layer[1]):
            raise ValueError(f'{os.path.basename(layer[1])} is missing or differs from the installed hair material.')
    body = Body(model, levels, roles, stamp, strands, standalone, tuple(attachments), rim=rim, evidence=evidence)
    body.slot_reserved = any(len(mapping) > len(model.materials) for mapping in maps)
    if shared:
        masks = []
        for level, mapping in enumerate(levels):
            jobs.checkpoint()
            cut = _sections(model, level)[mapping.index(roles[1][0])]
            masks.append(hair_strands.scalp_mask(cut, model.bones))
        body.scalp_masks = tuple(masks)
    _prepare_details(body, donor=donor)
    return body


def _prepare_details(body, *, donor):
    try:
        if body.strands and not body.standalone:
            body.masks = _strand_masks(body)
        if body.rim:
            body.rim_masks = _strand_masks(body, outline=True)
    except hair_strands.JoinedGeometry:
        # A donor can supply its independent cut without touching any of
        # its joined detail. A receiver must be able to remove old detail.
        if not donor or body.scalp_masks or set(body.roles) != {1}:
            raise
        for i in range(len(body.levels)):
            jobs.checkpoint()
            cut = body.scalp(i, _sections(body.model, i), 1)
            _, flags = hair_strands._islands(cut, body.model.bones, shared_cut=True)
            if (flags & 4).any() or not (flags & 1).any():
                raise
        body.cut_only = True


def _check_detail_seams(part, mask, level):
    owners, links, _ = hair_strands._seam_links(part['seams'], len(mask))
    if (mask[owners] != mask[links]).any():
        raise hair_strands.JoinedGeometry(f'The hair crosses a protected seam at LOD {level}.')


def _strand_masks(body, *, outline=False):
    masks = []
    for level, mapping in enumerate(body.levels):
        jobs.checkpoint()
        idx = body.detail_index(level, outline=outline)
        if idx is None:
            masks.append(None)
            continue
        parts = _sections(body.model, level)
        if level == 0:
            main = body.scalp(level, parts, min(body.roles))
            reference = hair_strands.references(main, parts[idx], body.model.bones)
        mask = hair_strands.strand_mask(parts[idx], body.model.bones, reference)
        _check_detail_seams(parts[idx], mask, level)
        if level == 0 and (not mask.any() or mask.all()):
            raise ValueError('The fine hair cannot be separated from the face or costume.')
        if level == 0 and body.scalp_masks and not outline:
            detail_count = mask[parts[idx]['triangles'][:, 0]].sum()
            if detail_count*3 >= len(main['triangles']):
                raise ValueError('The shared hair layer is too large to identify as fine strands.')
        masks.append(mask)
    return tuple(masks)


def _geometry(sections, high_precision):
    """Compare the basis at the destination's precision when Lobby formats differ."""
    digest = hashlib.sha256()
    digest.update(bytes([high_precision]))
    for section in sections:
        digest.update(section['seams'])
        for name in ('positions', 'triangles', 'uv', 'color', 'normal', 'tangent', 'tan_w', 'bonemap', 'mat'):
            values = np.asarray(section[name] if section[name] is not None else ())
            if name in ('normal', 'tangent', 'tan_w'):
                values = mesh.encode_packed_normal(values, high_precision=high_precision)
            digest.update(str(values.shape).encode())
            digest.update(values.tobytes())
    return digest.digest()


def _sections(model, level):
    names = mesh.material_slot_names(model.materials)
    sections = list(mesh.original_sections(model, level, set(names), all_influences=True).values())
    for data, record in zip(sections, model.lods[level]['sections'], strict=True):
        data['seams'] = hair_strands.seams(model, record)
    return sections


def _swap_part(original, part, *, strands=False):
    from scipy.spatial import cKDTree
    uv = part['uv']
    if original['uv'].shape[1:] == (4, 2) and uv.shape[1:] == (3, 2):
        # Keep the destination stride and all three donor channels. The
        # donor has no fourth set. Never truncate a wider donor layout.
        uv = np.pad(uv, ((0,0), (0,1), (0,0)))
    if original['uv'].shape[1:] != uv.shape[1:] or (original['color'] is None) != (part['color'] is None):
        raise ValueError('The hair uses different UV channels or vertex colours. Choose another costume.')
    if not len(part['positions']) or not len(part['triangles']) or part['triangles'].max() >= len(part['positions']):
        raise ValueError('The source hair has an incomplete triangle layout.')
    distance, nearest = cKDTree(original['positions']).query(part['positions'])
    if strands and (np.median(distance) > 4 or np.max(distance) > 15):
        raise ValueError('The loose strands do not follow this hair layer closely enough.')
    if not np.all(np.isfinite(distance)) or np.median(distance) > 8 or np.max(distance) > 40:
        raise ValueError('The new hair extends too far from the original rig. Choose a closer shape or fit it in Blender.')
    # Keep the destination palette. Never import the other costume's bones, morph IDs or weights.
    swapped = {key: part[key] for key in ('positions', 'normal', 'tangent', 'tan_w', 'color', 'triangles', 'seams')}
    swapped.update(uv=uv, mat=original['mat'], bonemap=original['bonemap'],
                   skin_source=original['morph_ids'][nearest],
                   morph_rest=original['morph_rest'][nearest], morph_ids=original['morph_ids'][nearest],
                   morph_lods=original['morph_lods'][nearest])
    return swapped, float(np.max(distance))


def _lines(body, level, parts, *, outline=False):
    where = body.detail_index(level, outline=outline)
    if where is None:
        return None
    if not outline and body.standalone:
        return parts[where]
    mask = (body.rim_masks if outline else body.masks)[level]
    return hair_strands.portion(parts[where], mask) if mask.any() else None


def _remove_lines(body, level, parts, *, outline=False):
    """Keep the face intact. A distant level may contain only the ink."""
    where = body.detail_index(level, outline=outline)
    if where is None:
        return
    mask = body.rim_masks[level] if outline else None if body.standalone else body.masks[level]
    if mask is None or mask.all():
        # Same convention as Hide section. Keep the section, weights and
        # morph tables valid without a visible triangle from the old style.
        parts[where] = dict(parts[where], triangles=np.zeros_like(parts[where]['triangles']))
    elif mask.any():
        parts[where] = hair_strands.portion(parts[where], ~mask)


class PartMismatch(ValueError):
    """A known layer failed geometry checks. Another selection can still be reviewed."""
    def __init__(self, error, options, key):
        name = next(row['label'] for row in options if row['id'] == key)
        super().__init__(f'{name} could not be fitted. {error}')
        self.options = options
        self.key = key


def part_choices(body, selected=None):
    """Offer independently verified surfaces only. Keys never name arbitrary mesh slots."""
    rows = [{'id': f'hair-{role}', 'label': 'Main hair' if len(body.roles) == 1 else f'Hair {role}'}
            for role in sorted(body.roles)]
    if body.strands and not body.cut_only:
        rows.append({'id':'strands', 'label':'Fine strands'})
    if body.rim and not body.cut_only:
        rows.append({'id':'outline', 'label':'Hair outline'})
    keys = [row['id'] for row in rows]
    if selected is None:
        selected = keys
    if (not isinstance(selected, list) or not selected or not all(isinstance(k, str) for k in selected)
            or len(set(selected)) != len(selected)):
        raise ValueError('Select at least one available hair part and update the preview.')
    if any(key not in keys for key in selected):
        raise ValueError('Some selected parts are unavailable on this model. Choose Preview hair to see the available parts.')
    return [dict(row, selected=row['id'] in selected) for row in rows]


def _layer_plan(base, other, selected):
    """Choose which anchors to keep and reserve unique material slots for isolated details."""
    model = base.model
    options = part_choices(other, selected)
    chosen = [row['id'] for row in options if row['selected']]
    roles = sorted(role for role in base.roles if f'hair-{role}' in chosen)
    slots = {base.roles[role][0]: other.roles[role][1] for role in roles}
    touched = set(slots)
    extras = []
    if base.scalp_masks and roles:
        # The original material must stay on the face. Reserve the first
        # appended slot for the new cut before allocating fine layers.
        if base.slot_reserved:
            raise ValueError('The lower detail material table reserves the next hair slot.')
        index = base.roles[1][0]
        slots[len(model.materials)] = slots.pop(index)
        extras.append(hair_strands.extra_material(model, index))
    layers = []
    for key, outline in [('strands', False), ('outline', True)]:
        current = base.rim if outline else base.strands
        source = other.rim if outline else other.strands
        # When changing the main cut, old detail must not float over the new
        # hair. A detail-only swap leaves all other original layers untouched.
        if not roles and key not in chosen:
            continue
        if current:
            touched.add(current[0])
        if key not in chosen:
            if current:
                layers.append((key, outline, None, False))
            continue
        # A standalone slot can be reused only where it exists at every
        # level required by the donor. A shared slot can never be repointed.
        append = outline or not base.standalone or any(
            other.detail_index(i) is not None and base.detail_index(i) is None for i in range(len(base.levels)))
        if append:
            if base.slot_reserved:
                raise ValueError('The lower detail material table reserves the next hair slot.')
            template = current or base.roles[min(base.roles)]
            destination = len(model.materials) + len(extras)
            extras.append(hair_strands.extra_material(model, template[0], extras))
        else:
            destination = current[0]
        slots[destination] = source[1]
        touched.add(destination)
        layers.append((key, outline, destination, append))
    return options, roles, slots, touched, layers, extras


def _layer_aliases(body, layers):
    """Require unique, exact cooked and effective imports, including retained aliases."""
    if not body.evidence:
        raise ValueError('The original hair material bindings could not be checked.')
    slots, bindings = body.evidence['cooked'], body.evidence['bindings']
    names = mesh.material_fnames(body.model.materials)
    wanted = dict(layers)
    paths = {path.casefold() for _, path in layers}
    effective = {b.get('slot_index'): b for b in bindings}
    indices = set(range(len(names)))
    if (len(wanted) != len(layers) or len(paths) != len(layers)
            or len(bindings) != len(names) or set(effective) != indices
            or any(type(i) is not int for i in effective)
            or len(slots) != len(names) or {s['index'] for s in slots} != indices
            or not set(wanted) <= indices):
        raise ValueError('The costume needs distinct hair layers and material slots.')
    imports = {body.model.materials[i].get('pkg_idx'): path for i, path in layers}
    if len(imports) != len(layers) or any(type(index) is not int or index >= 0 for index in imports):
        raise ValueError('The hair layers need distinct original material imports.')
    aliases = set()
    for slot in slots:
        index, path = slot['index'], slot.get('mi')
        package = body.model.materials[index].get('pkg_idx')
        active = effective[index]
        if (package not in imports and (path or '').casefold() not in paths
                and (active.get('game_rel') or '').casefold() not in paths):
            continue
        tags = [*(slot.get('gameplay_tags') or ()), *(active.get('gameplay_tags') or ())]
        name = names[index]
        if (not path or path != imports.get(package, path) or path not in wanted.values()
                or slot.get('via') != 'imports' or slot.get('slot') != name or not name
                or sum(n.casefold() == name.casefold() for n in names) != 1
                or slot.get('pkg_idx') != package or type(package) is not int or package >= 0
                or active.get('slot_name') != name or active.get('mesh_game_rel') != body.evidence['path']
                or active.get('game_rel') != path or active.get('mapping_via') != 'imports'
                or any(active.get(key) for key in ('mapping_error', 'shared_slots', 'material_warning',
                                                    'material_set_override', 'preview_game_rel', 'preview_hidden'))
                or any(not tag or _FACE_TAG.search(tag) or re.search('face|面部|脸部', tag, re.I) for tag in tags)):
            raise ValueError('The original hair material or its shared slots could not be verified.')
        if index not in wanted:
            aliases.add(index)
    return aliases


def _layer_weights(body, part, label, level, *, whole=True):
    """Check every positive influence, including rows outside the preview limit."""
    bones = body.model.bones
    try:
        _, flags = hair_strands._islands(part, bones, shared_cut=True)
    except ValueError as error:
        raise ValueError(f'The {label} failed at LOD {level}. {error}') from error
    # Unreferenced vertices can supply a spurious hair joint and can also
    # win the nearest-vertex search when fitting a different cut.
    drawn = np.zeros(len(part['positions']), dtype=bool)
    drawn[part['triangles']] = True
    if (not drawn.all() or (flags & 4).any() or not (flags & 1).any()
            or (whole and not _scalp_bones([bones[i]['name'] for i in part['bonemap']]))
            or not all(np.isfinite(part[key]).all() for key in ('positions', 'uv', 'weight'))):
        raise ValueError(f'The {label} needs independent scalp weights at LOD {level}.')
    active = set(np.unique(part['global_idx'][part['weight'] > 0]))
    support = {i for i in active if hair_strands.SUPPORT.fullmatch(bones[i]['name'])}
    locks = {i for i in active - support if not hair_strands._HAIR_ROOT.fullmatch(bones[i]['name'])}
    return support, locks


def _independent_layers(base):
    aliases = _layer_aliases(base, list(base.roles.values()))
    order = None
    for level, mapping in enumerate(base.levels):
        jobs.checkpoint()
        parts = _sections(base.model, level)
        if any(mapping.count(index) != 1 for index, _ in base.roles.values()):
            raise ValueError(f'The hair layers need separate sections at LOD {level}.')
        for index, part in zip(mapping, parts, strict=True):
            if index in aliases:
                _, flags = hair_strands._islands(part, base.model.bones, shared_cut=True)
                if (flags & 1).any():
                    raise ValueError(f'Another section uses the same hair material and locks at LOD {level}.')
        layers = {key: parts[mapping.index(index)] for key, (index, _) in base.roles.items()}
        big, small = sorted(layers, key=lambda k: -len(layers[k]['triangles']))
        main, detail = layers[big], layers[small]
        support, locks = _layer_weights(base, main, 'original cut', level)
        fine_support, fine_locks = _layer_weights(base, detail, 'original strands', level)
        if (order and order != (big, small) or len(detail['triangles']) * 3 >= len(main['triangles'])
                or support != fine_support or not fine_locks <= locks
                or detail['uv'].shape[1:] != main['uv'].shape[1:]):
            raise ValueError(f'The cut and fine strands cannot be identified separately at LOD {level}.')
        try:
            _swap_part(main, detail, strands=True)
        except ValueError as error:
            raise ValueError(f'The original fine strands failed at LOD {level}. {error}') from error
        order = big, small
    return base.roles[order[0]], base.roles[order[1]]


def _check_donor_layers(other, levels):
    _layer_aliases(other, [other.roles[1], other.strands] + ([other.rim] if other.rim else []))
    for level in range(levels):
        jobs.checkpoint()
        parts = _sections(other.model, level)
        _layer_weights(other, other.scalp(level, parts, 1), 'donor cut', level)
        for outline in (False, True):
            index = other.detail_index(level, outline=outline)
            if index is None:
                if not level and (not outline or other.rim):
                    raise ValueError('The donor is missing a full-resolution detail section.')
                continue
            whole = other.standalone and not outline
            if not whole:
                mask = (other.rim_masks if outline else other.masks)[level]
                part = parts[index]
                if mask is None or mask.shape != (len(part['positions']),) or (not level and mask.all()):
                    raise ValueError(f'The donor has an incomplete detail mask at LOD {level}.')
                _check_detail_seams(part, mask, level)
            detail = _lines(other, level, parts, outline=outline)
            if detail is not None:
                _layer_weights(other, detail, 'donor outline' if outline else 'donor strands', level, whole=whole)
            elif not level:
                raise ValueError('The full-resolution detail could not be separated.')


def _verify_layers(main, detail):
    from atelier.handlers import hair_layers
    return hair_layers.verify(main, detail)


def _check_layers(proof):
    from atelier.handlers import hair_layers
    hair_layers.check(proof)


def _distinct_layer_paths(pairs):
    """The material verifier requires four different packages, including across roles."""
    return len({path.casefold() for pair in pairs for path in pair[:2]}) == 4


def _fit_receiver(base, other):
    """Interpret two independent receiver layers only for this otherwise unmatched pair."""
    if (base.roles.keys() == other.roles.keys() or len(base.roles) != 2 or set(other.roles) != {1}
            or base.strands or base.standalone or base.masks or base.rim or base.rim_masks
            or base.scalp_masks or other.scalp_masks or base.cut_only or other.cut_only or not other.strands
            or not base.levels or not other.levels
            or len(base.levels) != len(other.levels) and len(base.levels) != 1
            or not other.standalone and len(other.masks) != len(other.levels)
            or other.rim and len(other.rim_masks) != len(other.levels)):
        return base
    main, detail = _independent_layers(base)
    _check_donor_layers(other, len(base.levels))
    pairs = [(main[1], detail[1]), (other.roles[1][1], other.strands[1])]
    if not _distinct_layer_paths(pairs):
        raise ValueError('The original and donor layers need four separate hair materials.')
    proof = []
    for cut, fine in pairs:
        jobs.checkpoint()
        digest = _verify_layers(cut, fine)
        if not isinstance(digest, str) or not re.fullmatch('[a-f0-9]{64}', digest):
            raise ValueError('The hair materials could not be verified.')
        proof.append((cut, fine, digest))
    return replace(base, roles={1:main}, strands=detail, standalone=True, hair_layers=tuple(proof))


def _fit_plan(base, other, selected, hidden):
    model = base.model
    if base.cut_only or (other.cut_only and selected != ['hair-1']):
        raise ValueError('This costume can only supply the main cut. Its other layers share geometry.')
    # Single-level Lobby models use only the full resolution donor. Never
    # invent a missing LOD, or change the receiver's detail table.
    same_levels = len(model.lods) == len(other.model.lods)
    full_only = len(model.lods) == 1 and len(other.model.lods) > 1
    if not (same_levels or full_only):
        raise ValueError(f'The detail levels do not match. The target has {len(model.lods)} '
                         f'and the donor has {len(other.model.lods)}. Choose another costume.')
    if base.roles.keys() != other.roles.keys():
        raise ValueError('The scalp sections do not match. Choose another costume.')
    if not np.allclose(_head(model), _head(other.model), rtol=0, atol=.002):
        raise ValueError('The head joints do not line up. Fit this model in Blender.')
    plan = _layer_plan(base, other, selected)
    _, roles, _, target_slots, _, _ = plan
    if base.hair_layers and not roles:
        raise ValueError('Select the main hair to fit this costume’s separate strand layer.')
    if any(row.get('slot_index') in target_slots for row in hidden):
        raise ValueError('Show the target hair sections before swapping them.')
    return plan


def _fit_level(base, other, level, options, roles, layers, *, fallback=False):
    """Run the same geometry and weight checks for the picker and the actual rebuild."""
    model = base.model
    lod = model.lods[level]
    transferred, max_distance, counts = 0, 0, {}

    def fit_part(key, original, part, *, strands=False):
        try:
            return _swap_part(original, part, strands=strands)
        except ValueError as error:
            if len(options) < 2:
                raise ValueError(f"{options[0]['label']} could not be fitted at LOD {level}. {error}") from error
            recovery = (' Try selecting the main hair with the strands and update the preview.'
                        if not roles and key == 'strands' else '')
            raise PartMismatch(f'LOD {level}. {error}{recovery}', options, key) from error

    parts = _sections(model, level)
    source = _sections(other.model, level)
    palettes = []
    template = base.levels[level].index(base.roles[min(base.roles)][0])
    anchor = base.scalp(level, parts, min(base.roles))
    for role in roles:
        index = base.roles[role][0]
        here = base.levels[level].index(index)
        original = anchor if here == template else parts[here]
        cut, distance = fit_part(f'hair-{role}', original, other.scalp(level, source, role))
        if here == template:
            anchor = cut
        if base.scalp_masks:
            parts[here] = hair_strands.portion(parts[here], ~base.scalp_masks[level])
            cut['mat'] = len(model.materials)
            parts.append(cut)
            palettes.append(here)
        else:
            parts[here] = cut
        transferred += len(cut['positions'])
        max_distance = max(max_distance, distance)
    for key, outline, destination, append in layers:
        detail = _lines(other, level, source, outline=outline) if destination is not None else None
        if append or detail is None:
            _remove_lines(base, level, parts, outline=outline)
        counts[key] = len(detail['triangles']) if detail is not None else 0
        if detail is None:
            continue
        if append:
            # Copy skin weights from the nearest lock of the fitted scalp.
            piece, distance = fit_part(key, anchor, detail, strands=True)
            piece['mat'] = destination
            parts.append(piece)
            palettes.append(template)
        else:
            where = base.detail_index(level)
            # Only recommend keeping strands after an outline fails if they
            # follow both the fitted cut and the original strand palette.
            fine = bool(base.hair_layers) or (fallback and key == 'strands')
            if fine:
                fit_part(key, anchor, detail, strands=True)
            piece, distance = fit_part(key, parts[where], detail, strands=fine)
            parts[where] = piece
        transferred += len(piece['positions'])
        max_distance = max(max_distance, distance)
    source_layout = dict(lod, sections=[*lod['sections'], *(lod['sections'][i] for i in palettes)])
    weights = copy_skin_rows(model, source_layout, parts)
    return parts, palettes, weights, transferred, max_distance, counts


def _check_fit(base, other, selected, hidden, *, fallback=False):
    base = _fit_receiver(base, other)
    options, roles, _, _, layers, _ = _fit_plan(base, other, selected, hidden)
    for level in range(len(base.model.lods)):
        jobs.checkpoint()
        _fit_level(base, other, level, options, roles, layers, fallback=fallback)


def _suggest_parts(base, other, hidden, selected=None):
    """Prefer the whole style and recheck the remaining parts after each failed detail."""
    if other.cut_only and selected is None:
        selected = ['hair-1']
    if selected is not None:
        # The matching form may request just the strands from a cut that does not fit.
        _check_fit(base, other, selected, hidden)
        return selected
    removable = {'strands', 'outline'}
    while True:
        try:
            _check_fit(base, other, selected, hidden, fallback=selected is not None)
            return selected
        except PartMismatch as error:
            if error.key not in removable:
                raise
            removable.remove(error.key)
            selected = [row['id'] for row in error.options if row['selected'] and row['id'] != error.key]


def _fitted_choice(base, other, hidden, requested):
    # A null selection still has specific fitted layers. Show them without
    # changing what the user requested or keeping the donor mesh in memory.
    base = _fit_receiver(base, other)
    parts = _suggest_parts(base, other, hidden, requested)
    layers = [p['id'] for p in part_choices(other, parts) if p['selected']]
    removes = bool(base.strands and 'strands' not in layers and any(k.startswith('hair-') for k in layers))
    return parts, layers, removes


def choices(target, *, limit=None, preferred=None, selected=None, match_first=False):
    """Screen one form, retaining only the target and one donor at a time."""
    from atelier.handlers.meshvisibility import hidden_sections
    from atelier.handlers.texture import prefetch_exact
    result = _installed_choices(target)
    installed = result['candidates']
    result['candidates'] = []
    result['blocked'] = []
    result['checked'] = 0
    result['unreadable'] = 0
    if not installed:
        return result
    jobs.progress('Checking the selected body and its hair sections…')
    hidden = hidden_sections(target)
    try:
        base = _load(target)
    except ValueError as error:
        return dict(result, reason=str(error))
    scalp = {index for index, _ in base.roles.values()}
    if selected is None and any(row.get('slot_index') in scalp for row in hidden):
        return dict(result, reason='Show the target hair sections before swapping them.')
    # The second review follows one exact style. Screen that installed
    # member first without fetching any other meshes. On refusal continue
    # with the full list, keeping the reason and the other choices.
    first = bool(match_first and preferred and selected and
                 sum(row['game_rel'] == preferred for row in installed) == 1)
    if first:
        installed = sorted(installed, key=lambda row: row['game_rel'] != preferred)
    for i, row in enumerate(installed):
        jobs.checkpoint()
        if first and not i:
            prefetch_exact([row['game_rel']])
        elif (i - int(first)) % 6 == 0:
            prefetch_exact([item['game_rel'] for item in installed[i:i+6]])
        jobs.progress(f"Checking {row['label']} · {i+1} of {len(installed)}…", i+1, len(installed))
        result['checked'] += 1
        try:
            requested = selected if row['game_rel'] == preferred else None
            parts, layers, removes = _fitted_choice(base, _load(row['game_rel'], donor=True), hidden, requested)
        except (ValueError, RuntimeError, OSError) as error:
            if isinstance(error, ValueError):
                reason = str(error)
            else:
                result['unreadable'] += 1
                reason = 'The donor mesh could not be read. Refresh the installed files and try again.'
            result['blocked'].append({'game_rel': row['game_rel'], 'reason': reason})
            if row['game_rel'] == preferred:
                result['reason'] = reason
            continue
        result['candidates'].append(dict(row, parts=parts, layers=layers, removes_strands=removes))
        if first and not i:
            result['more_styles'] = len(installed) > 1
            break
        if limit and len(result['candidates']) >= limit:
            break
    if not result['candidates'] and result['blocked'] and 'reason' not in result:
        first = result['blocked'][0]
        result['reason'] = f"No compatible styles. {os.path.basename(first['game_rel'])} · {first['reason']}"
    return result


def _matching_form(target, donor, selected):
    """Only suggest the same selection when it also fits the other original body."""
    from atelier.handlers.meshvisibility import hidden_sections
    other = _other_form(target, donor)
    if not other:
        return None
    path = other['game_rel']
    try:
        _check_project(path)
        jobs.progress(f"Checking the matching {other['form']} hairstyle…")
        base = _load(path)
        jobs.checkpoint()
        _check_fit(base, _load(other['donor'], donor=True), selected, hidden_sections(path))
    except (ValueError, RuntimeError, OSError):
        return None
    return other


def _layer_stamp(record, slots):
    """Bind both material proofs to the actual reuse of two original receiver slots."""
    fields = ('game_rel', 'donor', 'target_files', 'donor_files', 'parts', 'bindings',
              'strand_fit', 'strand_slot', 'rim_slot', 'hair_layers')
    values = [record.get(k) for k in fields]
    return hashlib.sha256(json.dumps([values, slots], sort_keys=True).encode()).hexdigest()


def _reviewed_layers(record, validation=None):
    """Validate the saved layer identity without re-reading materials for each viewport."""
    review = record.get('validation') or {}
    if not isinstance(review, dict):
        raise ValueError(_RETRY)
    stamp = review.get('layer_stamp')
    if validation is not None and validation.get('layer_stamp') != stamp:
        raise ValueError(_RETRY)
    if ('hair_layers' not in record and record.get('strand_fit') != 3
            and 'layer_stamp' not in review and 'layer_slots' not in review):
        return
    layers, slots = record.get('hair_layers'), review.get('layer_slots')
    if (record.get('strand_fit') != 3 or record.get('strand_slot') or record.get('cut_slot')
            or not isinstance(layers, list) or len(layers) != 2
            or not isinstance(slots, list) or len(slots) != 2 or stamp != _layer_stamp(record, slots)):
        raise ValueError(_RETRY)
    for layer, slot in zip(layers, slots):
        if (not isinstance(layer, list) or len(layer) != 3 or not all(isinstance(v, str) for v in layer)
                or not re.fullmatch('[a-f0-9]{64}', layer[2])
                or not isinstance(slot, list) or len(slot) != 2 or type(slot[0]) is not int
                or slot[0] < 0 or not isinstance(slot[1], str) or not slot[1]):
            raise ValueError(_RETRY)
        for path in layer[:2]:
            config.validate_game_rel(path)
    selected, links, rim = record.get('parts'), record.get('bindings'), record.get('rim_slot')
    if (not _distinct_layer_paths(layers) or not isinstance(links, dict) or not isinstance(selected, list)
            or slots[0][0] == slots[1][0] or slots[0][1] == slots[1][1]):
        raise ValueError(_RETRY)
    expected, parts = {slots[0][1]: layers[1][0]}, ['hair-1']
    if 'strands' in selected:
        expected[slots[1][1]] = layers[1][1]
        parts.append('strands')
    if rim is not None:
        if (not isinstance(rim, str) or rim in expected or not isinstance(links.get(rim), str)
                or not _RIM.fullmatch(os.path.basename(links[rim]))):
            raise ValueError(_RETRY)
        expected[rim] = links[rim]
        parts.append('outline')
    choices = review.get('parts')
    previews = review.get('material_previews')
    if (selected != parts or links != expected or not isinstance(choices, list) or not isinstance(previews, list)
            or [p.get('id') for p in choices if isinstance(p, dict) and p.get('selected') is True] != parts
            or [p.get('slot') for p in previews if isinstance(p, dict)] != list(expected)
            or ('strands' in parts and not review.get('strand_triangles'))):
        raise ValueError(_RETRY)
    return layers


def rebuild(target, donor, stage, expected=None, *, selected=None):
    """Reconstruct only the verified parts, keeping all target rig and non-hair data."""
    _pair(target, donor)
    _check_project(target)
    jobs.progress('Checking the original hair, skeleton and material slots…')
    base = _load(target)
    jobs.checkpoint()
    jobs.progress('Checking the other costume’s scalp and hair sections…')
    other = _load(donor, donor=True)
    base = _fit_receiver(base, other)
    model = base.model
    from atelier.handlers.meshvisibility import hidden_sections
    selected = expected.get('parts') if expected else selected
    options, roles, slots, target_slots, layers, extras = _fit_plan(base, other, selected, hidden_sections(target))
    chosen = [row['id'] for row in options if row['selected']]

    materials = [*model.materials, *extras]
    names = mesh.material_slot_names(materials)
    preview_names = mesh.material_fnames(materials)
    donors = {names[i]: path for i,path in slots.items()}
    bindings = {preview_names[i]: path for i,path in slots.items()}
    added = {key:preview_names[index] for key,_,index,new in layers if new}
    identity = {'game_rel':target, 'donor':donor, 'target_files':base.stamp,
                'donor_files':other.stamp, 'bindings':bindings, 'strand_slot':added.get('strands'),
                'rim_slot':added.get('outline'), 'strand_fit':2}
    if base.scalp_masks and roles and (not expected or 'cut_slot' in expected):
        identity['cut_slot'] = preview_names[len(model.materials)]
    if base.hair_layers:
        identity.update(strand_fit=3, hair_layers=[list(row) for row in base.hair_layers])
        layer_slots = [[index, preview_names[index]] for index, _ in (base.roles[1], base.strands)]
    if base.hair_layers or not expected or 'parts' in expected:
        identity['parts'] = chosen
    if expected and (('hair_layers' in expected) != bool(base.hair_layers)
                     or any(expected.get(key) != value for key, value in identity.items())):
        raise ValueError(_RETRY)
    if expected and base.hair_layers:
        _reviewed_layers(expected)
        if expected['validation']['layer_slots'] != layer_slots:
            raise ValueError(_RETRY)
    checks, applied, transferred, max_distance = [], [], 0, 0
    splits, seam_tables = [], []
    counts = {'strands':[], 'outline':[]}
    for level, lod in enumerate(model.lods):
        jobs.checkpoint()
        jobs.progress(f'Fitting hair · detail level {level+1} of {len(model.lods)}…')
        parts, palettes, weights, vertices, distance, details = _fit_level(base, other, level, options, roles, layers)
        transferred += vertices
        max_distance = max(max_distance, distance)
        for key, count in details.items():
            counts[key].append(count)
        seam_tables.append({j:parts[j]['seams'] for j, index in enumerate(base.levels[level]) if index in target_slots})
        checks.append((_geometry(parts, lod['hi_prec_tangent']), hashlib.sha256(weights.encode()).digest()))
        stats = model.rebuild_lod(level, parts, copy_skin=True, split_palettes=palettes)
        splits.append([dict(result, seams=parts[len(lod['sections']) + i]['seams'])
                       for i, result in enumerate(stats.pop('splits', ()))])
        applied.append({'lod': level, 'method': 'hair-swap', **stats})
    hair_strands.finish_tables(model, extras, splits, seam_tables)
    jobs.checkpoint()
    jobs.progress('Verifying hair materials, untouched geometry and original weights…')
    result = meshedit.finish_mesh(target, stage, model, applied, {}, donors, apply_visibility=False)
    rebuilt_base = result['uasset'][:-7]
    _check_layout(meshsurvey.probe(rebuilt_base), target)
    verified = mesh.Mesh(rebuilt_base)
    if (verified.bones != model.bones or mesh.material_fnames(verified.materials) != preview_names
            or len(verified.lods) != len(checks)):
        raise ValueError('The rebuilt mesh changed the target skeleton, slots or detail count.')
    for level, (geometry, weights) in enumerate(checks):
        jobs.checkpoint()
        parts = _sections(verified, level)
        skin = copy_skin_rows(verified, verified.lods[level], parts)
        if (geometry != _geometry(parts, verified.lods[level]['hi_prec_tangent'])
                or hashlib.sha256(skin.encode()).digest() != weights):
            raise ValueError(f'The saved mesh did not preserve geometry and weights at detail level {level+1}.')
    from atelier.handlers.meshvisibility import apply_to_staged
    result['visibility'] = apply_to_staged(target, result['uasset'])
    if result['visibility']:
        verified = mesh.Mesh(rebuilt_base)
    warnings = []
    if other.cut_only:
        warnings.append('Only the main cut is available. The donor’s fine details are joined to the face or costume.')
    if roles and base.strands and 'strands' not in chosen:
        warnings.append('This cut removes the original loose strands. No separate donor strands are included.')
    if base.scalp_masks or other.scalp_masks:
        warnings.append('This style shares a material with other features. Check the hairline and brows in the preview.')
    if base.attachments or other.attachments:
        warnings.append('Some accessories follow hair joints. They stay with their original costume. Check for floating pieces.')
    if max_distance > 10:
        warnings.append('Long strands extend beyond the original hairstyle. Check them in motion.')
    info = {'hair_swap':True, 'lods':len(applied), 'skeleton_preserved':True, 'rig_bones':len(verified.bones),
            'transferred_weight_vertices':transferred, 'material_donors':donors,
            'preserved_parts':[name for i, name in enumerate(preview_names) if i not in target_slots],
            'parts':options, 'cut_only':other.cut_only, 'strand_triangles':counts['strands'] if 'strands' in chosen else [],
            'outline_triangles':counts['outline'] if 'outline' in chosen else [], 'warnings':warnings,
            'kept_accessories':list(base.attachments), 'excluded_accessories':list(other.attachments)}
    if base.hair_layers:
        info.update(layer_slots=layer_slots, layer_stamp=_layer_stamp(identity, layer_slots))
    return result, identity, info, verified


def check_proof(proof):
    from atelier.handlers.meshvisibility import hidden_sections
    with open(proof.changes[1]['source'], encoding='utf-8') as stream:
        record = json.load(stream)
    target, donor = proof.game_rel, record['donor']
    _pair(target, donor)
    if (record.get('game_rel') != target or record['preview_sha256'] != meshreplace.digest(proof.preview)
            or hidden_sections(target) != record['reviewed_hidden']):
        raise ValueError('The reviewed model changed. Preview the hair swap again.')
    if layers := _reviewed_layers(record, proof.validation):
        _check_layers(layers)
    for path, key in ((target, 'target_files'), (donor, 'donor_files')):
        jobs.checkpoint()
        source = meshedit._resolve_base(path)
        if [meshreplace.digest(source + ext) for ext in ('.uasset', '.uexp', '.ubulk')] != record[key]:
            raise ValueError(_RETRY)


def prepare(target, donor, selected=None):
    from atelier.handlers.meshfit_preview import remember
    from atelier.handlers.meshvisibility import hidden_sections
    root = config.get_import_root()
    _pair(target, donor)
    base = _check_project(target)
    hidden = hidden_sections(target)
    suffixes = ('.mesh.glb', '.mesh.json')
    before = {ext:meshreplace.digest(base + ext) for ext in suffixes}
    with tempfile.TemporaryDirectory(prefix='atelier-hair-') as folder:
        _, identity, info, verified = rebuild(target, donor, folder, selected=selected)
        info['material_previews'] = meshreplace.donor_previews(verified, info['material_donors'])
        preview = str(Path(folder, 'hair.glb'))
        mesh.export_glb(verified, 0, preview, with_morphs=True, for_preview=True)
        record = str(Path(folder, 'hair.json'))
        atomic_json(record, {'version':1, 'state':'hair-swap', **identity, 'reviewed_hidden':hidden,
                             'preview_sha256':meshreplace.digest(preview), 'validation':info})
        changes = [{'path':os.path.relpath(base + ext, root), 'before':before[ext], 'source':source}
                   for ext, source in zip(suffixes, (preview, record))]
        jobs.checkpoint()
        del verified
        # A complete cut on one form may have fewer or different layers on
        # the other. Forward the reviewed list even when every part was ticked.
        other_form = _matching_form(target, donor, identity['parts'])
        token = remember(root, target, preview, None, changes, info)
        return {'ok':True, 'game_rel':target, 'donor':donor, 'state':'fit-preview', 'fit_token':token,
                'validation':info, 'other_form':other_form}


def preview_selection(target, donor, selected=None):
    """A failed fit can offer verified alternatives, never a token for saving."""
    try:
        return prepare(target, donor, selected)
    except PartMismatch as error:
        return {'ok': False, 'error': str(error), 'retry_parts': error.options}


def find_fit(target):
    """Try up to three compatible previews, including checked main cuts."""
    screened = choices(target, limit=3)
    candidates = screened['candidates']
    first_failure = screened.get('reason')
    for index, row in enumerate(candidates, 1):
        jobs.checkpoint()
        jobs.progress(f"Checking {row['label']}…", index, len(candidates))
        try:
            return prepare(target, row['game_rel'], row['parts'])
        except ValueError as error:
            first_failure = first_failure or f"{row['label']} · {error}"
    raise ValueError(first_failure or 'None of the suggested styles passed the fit checks. Pick another costume to preview.')


def stage_saved(target, stage, record):
    return rebuild(target, record.get('donor', ''), stage, expected=record)[0]


def preview(target, record):
    _pair(target, record.get('donor', ''))
    _reviewed_layers(record)
    path = _check_project(target) + '.mesh.glb'
    if (not mesh.is_current_preview(path) or meshreplace.digest(path) != record.get('preview_sha256')
            or record.get('game_rel') != target):
        raise ValueError('This hair preview is missing or has changed. Preview the swap again.')
    return path


def _appended_materials(path, added):
    """Return only uniquely named, drawn materials appended in _layer_plan order."""
    from atelier.handlers.mesh_gltf import _glb_document

    document = _glb_document(path)
    materials, meshes = document.get('materials'), document.get('meshes')
    if (not isinstance(materials, list) or not isinstance(meshes, list)
            or len(meshes) != 1 or not isinstance(meshes[0], dict)):
        return {}
    names = [m.get('name') if isinstance(m, dict) else None for m in materials]
    first = len(names) - len(added)
    primitives = meshes[0].get('primitives')
    if first <= 0 or names[first:] != list(added) or not isinstance(primitives, list):
        return {}
    used = {p['material'] for p in primitives if isinstance(p, dict) and type(p.get('material')) is int}
    counts = Counter(name.casefold() for name in names if isinstance(name, str))
    return {name: (first, index) for index, name in enumerate(added, first)
            if index in used and counts[name.casefold()] == 1}


_ADDED_LAYERS = {'cut_slot': 'cut', 'strand_slot': 'strands', 'rim_slot': 'outline'}


def _stock_hair_part(record, name):
    """A reused slot can carry strands even when it has an ordinary hair name."""
    if record.get('strand_slot'):
        return 'cut'  # The only strand layer is already accounted for.
    review = record.get('validation')
    if not isinstance(review, dict) or not isinstance(review.get('parts'), list):
        return 'hair'
    selected = [p.get('id') for p in review['parts'] if isinstance(p, dict) and p.get('selected') is True]
    if not selected or selected != record.get('parts') or len(selected) != len(record['bindings']):
        return 'hair'
    if 'strands' not in selected:
        return 'cut'
    # _layer_plan and donor_previews emit the selected cuts, strands and outline
    # in that order. Require the complete reviewed list, independent of GLB order.
    previews = review.get('material_previews')
    if not isinstance(previews, list) or not review.get('strand_triangles'):
        return 'hair'
    slots = [p.get('slot') for p in previews if isinstance(p, dict)]
    if (len(slots) != len(selected) or selected.count('strands') != 1
            or any(slots.count(slot) != 1 for slot in record['bindings'])):
        return 'hair'
    return 'strands' if slots[selected.index('strands')] == name else 'cut'


def _saved_bindings(path):
    record = saved(path)
    if not record:
        return {}, {}, {}
    glb = preview(path, record)
    links = record.get('bindings')
    if not isinstance(links, dict):
        raise ValueError(_RETRY)
    added = {}
    for key, role in _ADDED_LAYERS.items():
        slot = record.get(key)
        if slot is not None:
            if not isinstance(slot, str) or not slot or slot in added or slot not in links:
                raise ValueError(_RETRY)
            added[slot] = role
    return record, added, _appended_materials(glb, added) if added else {}


def _reject_preview_slot(binding):
    binding.setdefault('mapping_error', 'The hair slot has changed. Preview the swap again.')
    for key in ('game_rel', 'slot_index', 'mapping_via'):
        binding.pop(key, None)


def _original_hair_identity(binding, donor, layouts):
    """Prove a native GLB's alternate material name for one reviewed stock slot."""
    from atelier import import_server

    path, index, name = binding['mesh_game_rel'], binding['slot_index'], binding['slot_name']
    stock = binding['game_rel']
    material = os.path.basename(stock)
    if material.casefold() == name.casefold() or binding.get('preview_hidden'):
        return
    if path not in layouts:
        try:
            layouts[path] = import_server.mesh_material_layout(path)
        except (OSError, RuntimeError, ValueError, TypeError, AttributeError):
            layouts[path] = None  # Optional cached metadata must not prevent a saved preview.
    layout = layouts[path]
    if not isinstance(layout, tuple) or len(layout) != 2:
        return
    slots, emitted = layout
    if not isinstance(slots, list) or not isinstance(emitted, list) or index >= len(slots):
        return
    slot = slots[index]
    if (any(not isinstance(s, dict) or type(s.get('index')) is not int or s['index'] != i
            for i, s in enumerate(slots)) or slot.get('slot') != name
            or slot.get('via') != 'imports' or slot.get('mi') != stock
            or sum(str(s.get('slot')).casefold() == name.casefold() for s in slots) != 1):
        return
    # Other slots (including a retained face) can share the same imported MI.
    matches = [(i, row) for i, row in enumerate(emitted) if isinstance(row, dict) and row.get('slot_index') == index]
    if len(matches) == 1:
        ordinal, entry = matches[0]
        if type(entry['slot_index']) is int and entry.get('name') == material:
            return dict(mesh=path, slot_index=index, slot_name=name, stock=stock,
                        donor=donor, material_index=ordinal, name=material)


def preview_bindings(bindings):
    """Apply saved donor links and report layers outside installed-slot coverage."""
    records = {}
    layouts = {}
    # Rejected rows can lose their indices during this pass. Count them first.
    indices = Counter((row.get('mesh_game_rel'), row['slot_index']) for row in bindings
                      if isinstance(row.get('slot_index'), int))
    folded = Counter((row.get('mesh_game_rel'), str(row.get('slot_name')).casefold()) for row in bindings)
    keys = Counter(row['key'] for row in bindings if 'key' in row)
    names = Counter((row.get('mesh_game_rel'), row.get('slot_name')) for row in bindings)
    for binding in bindings:
        missing = binding.pop('_missing_stock_slot', None)
        different = binding.pop('_different_preview_slot', False)
        path, name = binding.get('mesh_game_rel'), binding.get('slot_name')
        if not path or binding.get('hair_swap'):
            continue
        binding.pop('hair_stock_identity', None)
        if path not in records:
            records[path] = _saved_bindings(path)
        record, added, appended = records[path]
        donor = record.get('bindings', {}).get(name)
        if (record and keys[binding.get('key')] > 1) or (donor and (different or names[path, name] != 1)):
            _reject_preview_slot(binding)
            continue
        if (not donor or binding.get('shared_slots') or binding.get('material_set_override')
                or binding.get('preview_game_rel') or binding.get('material_warning')):
            continue
        if name in added:
            # Only a missing stock name can be resolved from the reviewed GLB.
            # A native caller may omit the index and rely on the unique FName.
            if not missing or name not in appended or 'slot_index' in binding:
                _reject_preview_slot(binding)
                continue
            count, index = appended[name]
            if missing not in ((count, index), (count, None)):
                continue
        elif (binding.get('mapping_error') or binding.get('mapping_via') != 'imports'
              or type(binding.get('slot_index')) is not int or binding['slot_index'] < 0 or not binding.get('game_rel')):
            continue
        elif layers := record.get('hair_layers'):
            slots = record['validation']['layer_slots']
            role = 1 if name == slots[1][1] else 0
            if ([binding['slot_index'], name] != slots[role] or binding['game_rel'] != layers[0][role]
                    or donor != layers[1][role]):
                _reject_preview_slot(binding)
                continue
        config.validate_game_rel(donor)
        outline = added.get(name) == 'outline'
        valid = _RIM.fullmatch(os.path.basename(donor)) if outline else _HAIR.search(os.path.basename(donor))
        if not valid:
            raise ValueError('The hair material reference has changed. Preview the swap again.')
        if name in added:
            binding.pop('mapping_error', None)
            binding['hair_added'] = True
            if added[name] == 'cut':
                binding.update(visibility_warning='The main hair follows the saved hair swap.')
            else:
                binding.update(hair_strands=True, visibility_warning='Loose strands follow the saved hair swap.')
        else:
            binding['hair_stock_game_rel'] = binding['game_rel']
            if (record.get('hair_layers') and not missing and indices[path, binding['slot_index']] == 1
                    and folded[path, name.casefold()] == 1):
                identity = _original_hair_identity(binding, donor, layouts)
                if identity:
                    binding['hair_stock_identity'] = identity
        binding.update(game_rel=donor, mapping_via='imports', hair_swap=True,
                       hair_part=added.get(name) or _stock_hair_part(record, name))
    labels = {'cut': 'main cut', 'strands': 'loose strands', 'outline': 'outline'}
    return sorted({labels[part] for _, added, _ in records.values() for part in added.values()})
