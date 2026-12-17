"""Scalp hair exchange between stock costumes on the same character rig.

The project stores a small recipe and its reviewed preview. Every export
rebuilds from the original installed meshes and checks the cooked result.
"""
from dataclasses import dataclass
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
_HAIR = re.compile(r'(?:^|_)hair(?:_?(\d+))?(?:_?(?:lines?|flyaways?|strands?))?$', re.I)
_HAIR_BONE = hair_strands.HAIR_BONE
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
    if skin == other_skin or (hero, rig, lobby) != (other_hero, other_rig, other_lobby):
        raise ValueError('Choose another costume for the same hero, body and form.')


def choices(target):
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
            or any(Path(base + ext).exists() for ext in ('.blend', '.blend.graft.json', '.asset.json'))):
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
    return bool(names) and all(name.casefold() == 'head' or _HAIR_BONE.search(name) for name in names)


def _roles(model, path, levels):
    skin = _identity(path)[1]
    effective = {s.get('slot_index'): s for s in meshstudio.material_bindings(
        skin, [{'game_rel': path}], stock_slots=True)}
    slots = meshstudio.cooked_slots(path)
    names = mesh.material_fnames(model.materials)
    roles = {}
    mixed = []
    for slot in slots:
        index = slot['index']
        label = slot['slot']
        name_match = _HAIR.search(label or '')
        if not name_match:
            continue
        sections = [[section for section, mapped in zip(lod['sections'], mapping) if mapped == index]
                    for lod, mapping in zip(model.lods, levels)]
        if not sections[0]:
            continue
        palettes = [[model.bones[b]['name'] for b in model.section_bonemap(section)]
                    for matches in sections for section in matches]
        contains_hair = any(_HAIR_BONE.search(name) for palette in palettes for name in palette)
        independent = all(_scalp_bones(palette) for palette in palettes)
        if not independent and not contains_hair:
            continue
        binding = effective.get(index, {})
        material = slot.get('mi')
        if (not material or not _HAIR.search(os.path.basename(material)) or slot.get('via') != 'imports'
                or binding.get('game_rel') != material or binding.get('mapping_via') != 'imports'
                or binding.get('material_set_override') or binding.get('preview_game_rel')
                or names[index] != label or names.count(label) != 1):
            raise ValueError(f'{label} has a shared, overridden or uncertain material binding.')
        if any(len(matches) != 1 for matches in sections):
            raise ValueError('The hair is merged, repeated or missing at a lower detail level.')
        if any(matches[0].get('disabled') or matches[0].get('cloth_asset', -1) >= 0 for matches in sections):
            raise ValueError('The hair depends on a disabled or cloth section. Use Blender for this costume.')
        tags = slot.get('gameplay_tags') or []
        if not independent:
            mixed.append((index, material))
            continue
        if any(re.search('睫毛|眉毛|胡须|eyelash|beard|brow', tag, re.I) for tag in tags):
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
    if not roles:
        raise ValueError('No separate scalp hair was found. Face, brow and mixed sections stay on the original model.')
    if len(mixed) > 1:
        raise ValueError('Several hair layers share other body parts. Choose another costume or use Blender.')
    return roles, mixed[0] if mixed else None


@dataclass
class Body:
    model: mesh.Mesh
    levels: list
    roles: dict
    stamp: list
    strands: tuple | None = None


def _load(path):
    from atelier.index import index_lookup
    hit = index_lookup().get(path.lower() + '.uasset')
    if not hit or hit[0] != path + '.uasset':
        raise ValueError('This exact body is unavailable in the installed game files.')
    base = meshedit._resolve_base(path)
    report = meshsurvey.probe(base)
    if report.get('status') != 'ok' or any(lod.get('blob') == 'missing' for lod in report.get('lods', [])):
        raise ValueError(f'{os.path.basename(path)} cannot be rebuilt at every detail level. Choose another costume.')
    try:
        model = mesh.Mesh(base)
    except NotImplementedError as error:
        raise ValueError(f'{os.path.basename(path)} has an unsupported weight layout. Use another costume.') from error
    maps = mesh_lods.load_material_maps(base)
    levels = []
    for index, lod in enumerate(model.lods):
        rank = lod.get('layout', {}).get('source_index', index)
        if rank != index or lod.get('hi_prec_tangent') or lod.get('bone_weight_16'):
            raise ValueError('This costume has an unsupported detail or weight layout.')
        mapping = maps[rank] if rank < len(maps) else []
        levels.append([mesh_lods.material_index(section, mapping) for section in lod['sections']])
    stamp = [meshreplace.digest(base + ext) for ext in ('.uasset', '.uexp', '.ubulk')]
    roles, strands = _roles(model, path, levels)
    if strands and any(len(mapping) > len(model.materials) for mapping in maps):
        raise ValueError('The lower detail material table reserves the next hair slot.')
    return Body(model, levels, roles, stamp, strands)


def _geometry(sections):
    digest = hashlib.sha256()
    for section in sections:
        digest.update(section['seams'])
        for name in ('positions', 'triangles', 'uv', 'color', 'normal', 'tangent', 'tan_w', 'bonemap', 'mat'):
            values = np.asarray(section[name] if section[name] is not None else ())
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
    if original['uv'].shape[1:] != part['uv'].shape[1:] or (original['color'] is None) != (part['color'] is None):
        raise ValueError('The hair uses different UV channels or vertex colours. Choose another costume.')
    if not len(part['positions']) or not len(part['triangles']) or part['triangles'].max() >= len(part['positions']):
        raise ValueError('The source hair has an incomplete triangle layout.')
    distance, nearest = cKDTree(original['positions']).query(part['positions'])
    if strands and (np.median(distance) > 4 or np.max(distance) > 15):
        raise ValueError('The loose strands do not follow this hair layer closely enough.')
    if not np.all(np.isfinite(distance)) or np.median(distance) > 8 or np.max(distance) > 40:
        raise ValueError('The new hair extends too far from the original rig. Choose a closer shape or fit it in Blender.')
    # Keep the destination palette. Never import the other costume's bones, morph IDs or weights.
    swapped = {key: part[key] for key in ('positions', 'normal', 'tangent', 'tan_w', 'color', 'uv', 'triangles', 'seams')}
    swapped.update(mat=original['mat'], bonemap=original['bonemap'],
                   skin_source=original['morph_ids'][nearest],
                   morph_rest=original['morph_rest'][nearest], morph_ids=original['morph_ids'][nearest],
                   morph_lods=original['morph_lods'][nearest])
    return swapped, float(np.max(distance))


def rebuild(target, donor, stage, expected=None):
    """Reconstruct only the verified parts, keeping all target rig and non-hair data."""
    _pair(target, donor)
    _check_project(target)
    jobs.progress('Checking the original hair, skeleton and material slots…')
    base = _load(target)
    jobs.checkpoint()
    jobs.progress('Checking the other costume’s scalp and hair sections…')
    other = _load(donor)
    model = base.model
    if len(model.lods) != len(other.model.lods) or base.roles.keys() != other.roles.keys():
        raise ValueError('The hairstyles have different scalp sections or detail levels. Choose another costume.')
    if not np.allclose(_head(model), _head(other.model), rtol=0, atol=.002):
        raise ValueError('The head joints do not line up. Fit this model in Blender.')
    if bool(base.strands) != bool(other.strands):
        raise ValueError('These costumes use different layers for the fine hairs. Choose another style.')
    materials = list(model.materials)
    if base.strands:
        materials.append(hair_strands.extra_material(model, base.strands[0]))
    names = mesh.material_slot_names(materials)
    preview_names = mesh.material_fnames(materials)
    target_slots = {index for index, path in base.roles.values()}
    donors = {names[index]: other.roles[role][1] for role, (index, _) in base.roles.items()}
    bindings = {preview_names[index]: other.roles[role][1] for role, (index, _) in base.roles.items()}
    if base.strands:
        donors[names[-1]] = other.strands[1]
        bindings[preview_names[-1]] = other.strands[1]
        target_slots.update((base.strands[0], len(names)-1))
    identity = {'game_rel':target, 'donor':donor, 'target_files':base.stamp,
                'donor_files':other.stamp, 'bindings':bindings,
                'strand_slot':preview_names[-1] if base.strands else None}
    if expected and any(expected.get(key) != value for key, value in identity.items()):
        raise ValueError(_RETRY)
    from atelier.handlers.meshvisibility import hidden_sections
    if any(row.get('slot_index') in target_slots for row in hidden_sections(target)):
        raise ValueError('Show the target hair sections before swapping them.')
    checks, applied, transferred, max_distance = [], [], 0, 0
    splits, strand_triangles, seam_tables = [], [], []
    for level, lod in enumerate(model.lods):
        jobs.checkpoint()
        jobs.progress(f'Fitting hair · detail level {level+1} of {len(model.lods)}…')
        parts = _sections(model, level)
        source = _sections(other.model, level)
        for role, (index, _) in base.roles.items():
            here = base.levels[level].index(index)
            there = other.levels[level].index(other.roles[role][0])
            parts[here], distance = _swap_part(parts[here], source[there])
            transferred += len(parts[here]['positions'])
            max_distance = max(max_distance, distance)
        split = None
        source_layout = lod
        if base.strands:
            mixed = base.levels[level].index(base.strands[0])
            original = parts[mixed]
            donor_part = source[other.levels[level].index(other.strands[0])]
            before = hair_strands.strand_mask(original, model.bones)
            after = hair_strands.strand_mask(donor_part, other.model.bones)
            parts[mixed] = hair_strands.portion(original, ~before)
            # A flyaway should move with the lock beside it. Use the already
            # fitted donor surface, never the face or a distant old flyaway.
            split = base.levels[level].index(base.roles[min(base.roles)][0])
            strands, distance = _swap_part(parts[split], hair_strands.portion(donor_part, after), strands=True)
            strands['mat'] = len(names)-1
            parts.append(strands)
            transferred += len(strands['positions'])
            max_distance = max(max_distance, distance)
            strand_triangles.append(len(strands['triangles']))
            source_layout = dict(lod, sections=[*lod['sections'], lod['sections'][split]])
        seam_tables.append({j:parts[j]['seams'] for j, index in enumerate(base.levels[level]) if index in target_slots})
        weights = copy_skin_rows(model, source_layout, parts)
        checks.append((_geometry(parts), hashlib.sha256(weights.encode()).digest()))
        stats = model.rebuild_lod(level, parts, copy_skin=True, split_palette=split)
        if split is not None:
            splits.append(dict(stats.pop('split'), seams=parts[-1]['seams']))
        applied.append({'lod': level, 'method': 'hair-swap', **stats})
    hair_strands.finish_tables(model, materials[-1] if splits else None, splits, seam_tables)
    jobs.checkpoint()
    jobs.progress('Verifying hair materials, untouched geometry and original weights…')
    result = meshedit.finish_mesh(target, stage, model, applied, {}, donors, apply_visibility=False)
    rebuilt_base = result['uasset'][:-7]
    if meshsurvey.probe(rebuilt_base)['status'] != 'ok':
        raise ValueError('The rebuilt hair did not pass the cooked mesh checks.')
    verified = mesh.Mesh(rebuilt_base)
    if (verified.bones != model.bones or mesh.material_fnames(verified.materials) != preview_names
            or len(verified.lods) != len(checks)):
        raise ValueError('The rebuilt mesh changed the target skeleton, slots or detail count.')
    for level, (geometry, weights) in enumerate(checks):
        jobs.checkpoint()
        parts = _sections(verified, level)
        skin = copy_skin_rows(verified, verified.lods[level], parts)
        if geometry != _geometry(parts) or hashlib.sha256(skin.encode()).digest() != weights:
            raise ValueError(f'The saved mesh did not preserve geometry and weights at detail level {level+1}.')
    from atelier.handlers.meshvisibility import apply_to_staged
    result['visibility'] = apply_to_staged(target, result['uasset'])
    if result['visibility']:
        verified = mesh.Mesh(rebuilt_base)
    warnings = []
    if max_distance > 10:
        warnings.append('Long strands extend beyond the original hairstyle. Check them in motion.')
    info = {'hair_swap':True, 'lods':len(applied), 'skeleton_preserved':True, 'rig_bones':len(verified.bones),
            'transferred_weight_vertices':transferred, 'material_donors':donors,
            'preserved_parts':[name for i, name in enumerate(preview_names) if i not in target_slots],
            'strand_triangles':strand_triangles, 'warnings':warnings}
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
    for path, key in ((target, 'target_files'), (donor, 'donor_files')):
        jobs.checkpoint()
        source = meshedit._resolve_base(path)
        if [meshreplace.digest(source + ext) for ext in ('.uasset', '.uexp', '.ubulk')] != record[key]:
            raise ValueError(_RETRY)


def prepare(target, donor):
    from atelier.handlers.meshfit_preview import remember
    from atelier.handlers.meshvisibility import hidden_sections
    root = config.get_import_root()
    _pair(target, donor)
    base = _check_project(target)
    hidden = hidden_sections(target)
    suffixes = ('.mesh.glb', '.mesh.json')
    before = {ext:meshreplace.digest(base + ext) for ext in suffixes}
    with tempfile.TemporaryDirectory(prefix='atelier-hair-') as folder:
        _, identity, info, verified = rebuild(target, donor, folder)
        info['material_previews'] = meshreplace.donor_previews(verified, info['material_donors'])
        preview = str(Path(folder, 'hair.glb'))
        mesh.export_glb(verified, 0, preview, with_morphs=True, for_preview=True)
        record = str(Path(folder, 'hair.json'))
        atomic_json(record, {'version':1, 'state':'hair-swap', **identity, 'reviewed_hidden':hidden,
                             'preview_sha256':meshreplace.digest(preview), 'validation':info})
        changes = [{'path':os.path.relpath(base + ext, root), 'before':before[ext], 'source':source}
                   for ext, source in zip(suffixes, (preview, record))]
        jobs.checkpoint()
        token = remember(root, target, preview, None, changes, info)
        return {'ok':True, 'game_rel':target, 'donor':donor, 'state':'fit-preview', 'fit_token':token, 'validation':info}


def find_fit(target):
    """Try installed costumes in a stable order, returning only a checked preview."""
    candidates = choices(target)['candidates']
    jobs.progress('Checking the selected body and its hair sections…')
    _load(target)  # Stop on unsupported targets before extracting another costume.
    for index, row in enumerate(candidates, 1):
        jobs.checkpoint()
        jobs.progress(f"Checking {row['label']}…", index, len(candidates))
        try:
            return prepare(target, row['game_rel'])
        except ValueError:
            continue
    raise ValueError('No installed hairstyle passed every fit check for this body. Try another form or fit it in Blender.')


def stage_saved(target, stage, record):
    return rebuild(target, record.get('donor', ''), stage, expected=record)[0]


def preview(target, record):
    _pair(target, record.get('donor', ''))
    path = _check_project(target) + '.mesh.glb'
    if (not mesh.is_current_preview(path) or meshreplace.digest(path) != record.get('preview_sha256')
            or record.get('game_rel') != target):
        raise ValueError('This hair preview is missing or has changed. Preview the swap again.')
    return path


def preview_bindings(bindings):
    """Apply a reviewed donor only to its exact edited GLB slot. Stock queries stay original."""
    records = {}
    for binding in bindings:
        path = binding.get('mesh_game_rel')
        if not path or binding.get('shared_slots') or binding.get('material_set_override'):
            continue
        if path not in records:
            records[path] = saved(path) or {}
            if records[path]:
                preview(path, records[path])
        record = records[path]
        donor = (record.get('bindings') or {}).get(binding.get('slot_name'))
        if donor and record.get('game_rel') == path:
            strands = binding.get('slot_name') == record.get('strand_slot')
            if binding.get('mapping_error') and not strands:
                continue
            config.validate_game_rel(donor)
            _pair(path, record['donor'])
            if not _HAIR.search(os.path.basename(donor)):
                raise ValueError('The hair material reference has changed. Preview the swap again.')
            if strands:
                binding.pop('mapping_error', None)
                binding.update(hair_strands=True, visibility_warning='Loose strands follow the saved hair swap.')
            binding.update(game_rel=donor, mapping_via='imports', hair_swap=True)
