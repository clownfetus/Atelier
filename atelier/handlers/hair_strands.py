"""Keep the face and separate the fine strands that share a material with it.

A material name alone cannot identify a brow, a loose hair or an eyelash.
Connected pieces are classified against every actual non-zero weight. If the
new strands need another shader we append a section with a copy of the existing
hair palette. Never give the face the donor's UVs, shader or rig.
"""
import re
import struct

import numpy as np

from atelier.handlers import mesh

# The compact joint names have no separator before "hair". Match whole
# names so facial hair, decorations and control joints stay protected.
HAIR_BONE = re.compile(
    r'(?:^|_)(?:hair(?:[a-h](?=\d))?|bangs?|braids?|ponytail|fringe)(?:_|\d|$)'
    r'|^(?:hairmain\d+|longhair_\d{3}_[a-z]\d*|backhair_\d{3}_(?:[a-z]_?\d+|root))$', re.I)
SUPPORT = re.compile(r'(?:head|neck_0[12])', re.I)
_HAIR_ROOT = re.compile(r'(?:back)?hair_\d+_root', re.I)
_FIELDS = ('positions', 'uv', 'color', 'normal', 'tangent', 'tan_w', 'morph_ids',
           'morph_lods', 'morph_rest', 'global_idx', 'weight', 'skin_source')


def _islands(part, bones, *, shared_cut=False):
    """Collapse the full weight palette onto whole, disconnected pieces."""
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import connected_components
    tris = part['triangles']
    n = len(part['positions'])
    if not tris.size or np.any(tris >= n) or np.any(tris < 0):
        raise ValueError('Invalid triangles in the fine hair section.')
    start, end = tris.ravel(), np.roll(tris, 1, axis=1).ravel()
    if shared_cut:
        # A UV seam can split one surface into disconnected triangle sets.
        owners, refs, _ = _seam_links(part['seams'], n)
        start, end = np.concatenate((start, owners)), np.concatenate((end, refs))
    graph = csr_matrix((np.ones(start.size, dtype='u1'), (start, end)), shape=(n, n))
    count, labels = connected_components(graph, directed=False)
    groups = np.array([8 if _HAIR_ROOT.fullmatch(bone['name']) else
                       1 if HAIR_BONE.search(bone['name']) else
                       2 if SUPPORT.fullmatch(bone['name']) else 4 for bone in bones], dtype='u1')
    flags = np.bitwise_or.reduce(np.where(part['weight'] > 0, groups[part['global_idx']], 0), axis=1)
    if not flags.all():
        raise ValueError('The fine hair has unweighted vertices.')
    islands = np.zeros(count, dtype='u1')
    np.bitwise_or.at(islands, labels, flags)
    # Some Lobby eyelashes also follow Hair_800_Root. Protect the whole
    # island if the root is its only hair influence. Actual locks joined
    # to a face or attachment must still fail the check below.
    if not shared_cut:
        islands[(islands & 12) == 8] |= 1
    if np.any((islands & 5) == 5):
        raise ValueError('Strands share geometry with the face or another attachment. Fit this style in Blender.')
    return labels, islands


def scalp_mask(part, bones):
    """Split a shared main cut only where every island has positive evidence."""
    labels, islands = _islands(part, bones, shared_cut=True)
    # A root or the head alone can drive lashes as well as hair. Never use
    # proximity to guess which main surface to remove from a character.
    if np.any((islands & 5) == 0):
        raise ValueError('A shared scalp has pieces with no independent hair or face weights.')
    mask = (islands[labels] & 1) != 0
    triangles = mask[part['triangles'][:, 0]]
    if not triangles.any() or triangles.all() or triangles.sum()*2 < len(triangles):
        raise ValueError('A separate main cut could not be verified in this shared material.')
    return mask


def references(main, mixed, bones):
    """Keep the detailed face as a reference even when distant brows use only the head bone."""
    from scipy.spatial import cKDTree
    labels, islands = _islands(mixed, bones)
    protected = mixed['positions'][(islands[labels] & 4) != 0]
    if not len(protected):
        raise ValueError('No face reference was found for the shared hair layer.')
    return cKDTree(main['positions'].copy()), cKDTree(protected)


def strand_mask(part, bones, reference=None):
    """Include head-bound ink only when its entire island follows the scalp.

    The small meshes along the hairline sometimes have no hair influences.
    Compare them to the two original, full resolution surfaces, in centimetres.
    Never take a piece with any facial or other accessory influence.
    """
    labels, islands = _islands(part, bones)
    hair = (islands & 1) != 0
    neutral = islands[labels] == 2
    if reference and np.any(neutral):
        scalp, face = reference
        points = part['positions'][neutral]
        near, protected = scalp.query(points)[0], face.query(points)[0]
        # Require every vertex to be closer to hair by a clear margin, and
        # stay within 2 cm even for detached tips. Ambiguous islands stay put.
        close = (near <= 2) & (near + .25 < .75 * protected)
        qualifies = islands == 2
        np.logical_and.at(qualifies, labels[neutral], close)
        hair |= qualifies
    return hair[labels]


def portion(part, mask):
    """Keep vertex order and every attribute, including the original morph identity."""
    triangles = part['triangles']
    keep = mask[triangles]
    if np.any(keep.any(axis=1) != keep.all(axis=1)):
        raise ValueError('Hair selection crosses a triangle.')
    remap = (np.cumsum(mask) - 1).astype('<u4')
    result = dict(part, triangles=remap[triangles[keep.all(axis=1)]])
    for field in _FIELDS:
        if part.get(field) is not None:
            result[field] = part[field][mask]
    result['skin_source'] = result['morph_ids']
    result['seams'] = trim_seams(part['seams'], mask)
    if not len(result['triangles']):
        raise ValueError('The fine hair could not be separated safely from the face at every detail level.')
    return result


def extra_material(model, template, additions=()):
    """Use a distinct FName number and never duplicate the source's gameplay tags."""
    existing = set(mesh.material_fnames([*model.materials, *additions]))
    if len(model.materials) + len(additions) >= 63:
        raise ValueError('This body has no spare material capacity for loose strands.')
    base = model.materials[template]
    for number in range(1, 65):
        if mesh.fname(base['slot_name'], number) not in existing:
            return dict(base, slot_name_number=number, tag_names=[], gameplay_tags=[])
    raise ValueError('Could not assign a unique slot to the hair strands.')


def seams(model, section):
    """Read the section-local duplicate map and its length/offset pair per vertex."""
    count, n = section['n_dup'], section['n_dup_idx']
    offset = section['after'] - 12 - n * 8 - count * 4
    data = model.uexp
    if (offset <= section['num_verts_off'] or n not in (0, section['num_verts'])
            or struct.unpack_from('<I', data, offset)[0] != count
            or struct.unpack_from('<I', data, offset + 4 + count * 4)[0] != n):
        raise ValueError('The hair seam table is not aligned with its vertices.')
    return bytes(data[offset:section['after']-4])


def _seam_links(raw, vertices):
    count, = struct.unpack_from('<I', raw)
    size, = struct.unpack_from('<I', raw, 4 + 4*count)
    if not size and not count:
        return np.empty(0, dtype='u4'), np.empty(0, dtype='u4'), 0
    if vertices != size:
        raise ValueError('Invalid hair seam vertex count.')
    values = np.frombuffer(raw, '<u4', count, 4)
    rows = np.frombuffer(raw, '<u4', size*2, 8 + 4*count).reshape(-1, 2)
    lengths, offsets = rows.T
    if (np.any(lengths.astype('i8') + offsets > count) or np.any(values >= size)
            or lengths.sum() > count or not np.all((lengths == 0) | (offsets == np.cumsum(lengths) - lengths))):
        raise ValueError('Invalid duplicate references in the hair section.')
    owners = np.repeat(np.arange(size), lengths)
    refs = values[:len(owners)]
    return owners, refs, count


def trim_seams(raw, mask):
    """Remap duplicate indices when an island moves into a different section."""
    owners, refs, count = _seam_links(raw, len(mask))
    size = len(mask)
    if not count and len(raw) == 8:
        return raw
    take = mask[owners] & mask[refs]
    indices = (np.cumsum(mask) - 1).astype('<u4')
    links = indices[refs[take]]
    totals = np.bincount(owners[take], minlength=size)[mask]
    pairs = np.stack([totals, np.cumsum(totals)-totals], axis=1).astype('<u4')
    if not len(links) and count:
        links = np.zeros(1, dtype='<u4')
    return (struct.pack('<I', len(links)) + links.tobytes() +
            struct.pack('<I', len(pairs)) + pairs.tobytes())


def finish_tables(model, extras, splits, seam_tables):
    """Update seam maps and append the selected fine hair slots in one pass.

    Only the final skeletal export grows here. Splice in descending file order,
    checking every table boundary and count first. The usual mesh reader then
    verifies the complete package, including the original sections and weights.
    """
    if (len(seam_tables) != len(model.lods) or len(model.lods) != len(model._layout)
            or len(model.lods) != len(splits)):
        raise ValueError('Missing a section table for a detail level.')
    changes = []
    for lod, tables in zip(model.lods, seam_tables, strict=True):
        for idx, payload in tables.items():
            original = lod['sections'][idx]
            end = original['after'] - 4
            start = end - (8 + 4 * original['n_dup'] + 8 * original['n_dup_idx'])
            changes.append((start, end, payload))
    if extras:
        changes.extend(_extra_records(model, extras, splits))
    elif any(splits):
        raise ValueError('A separated detail has no material slot.')
    delta = 0
    for start, end, payload in sorted(changes, reverse=True):
        model.uexp[start:end] = payload
        delta += len(payload) - (end-start)
    for offset in (model._export_ss_off, model._bulk_start_off):
        size, = struct.unpack_from('<q', model.uasset, offset)
        struct.pack_into('<q', model.uasset, offset, size + delta)


def _extra_records(model, extras, splits):
    blob = model.uexp
    table = mesh.find_extras(bytes(blob))
    count = len(model.materials)
    start = table['materials'][0]['pkg_off'] - 4
    if (len(table['materials']) != count or struct.unpack_from('<I', blob, start)[0] != count
            or count + len(extras) > 63):
        raise ValueError('The original material table changed.')
    material = bytearray()
    for extra in extras:
        # FSkeletalMaterial's fixed fields precede the optional gameplay-tag array.
        entry = bytearray(blob[extra['pkg_off']:extra['pkg_off'] + 40]) + bytearray(4)
        struct.pack_into('<i', entry, 8, extra['slot_name_number'])
        struct.pack_into('<ii', entry, 12, extra['slot_name_idx'], extra['slot_name_number'])
        material.extend(entry)
    additions = [(table['bones_off'] - 4, table['bones_off'] - 4, material)]
    counts = [(start, count + len(extras))]
    for lod, level in zip(model.lods, splits, strict=True):
        if not level:
            continue  # The source may drop a detail layer at distance.
        sections = lod['sections']
        pos = sections[0]['off'] - 4
        if not lod.get('layout') or struct.unpack_from('<I', blob, pos)[0] != len(sections):
            raise ValueError('Cannot verify the original sections for this detail level.')
        payload = bytearray()
        seen = set()
        for split in level:
            source = sections[split['source']]
            if (not count <= split['mat'] < count + len(extras) or split['mat'] in seen
                    or source.get('unified_bonemap') or source.get('cloth_lods') or source.get('disabled')
                    or model.section_bonemap(source) != split['bonemap']):
                raise ValueError('Cannot safely separate strands in this section layout.')
            seen.add(split['mat'])
            record = blob[source['off']:source['after']]
            struct.pack_into('<HII', record, 2, split['mat'], split['base_index'], split['num_tris'])
            struct.pack_into('<I', record, 25, split['base_vertex'])
            struct.pack_into('<II', record, source['num_verts_off'] - source['off'],
                             split['num_verts'], split['max_infl'])
            seam_start = len(record) - 12 - source['n_dup']*4 - source['n_dup_idx']*8
            record[seam_start:-4] = split['seams']
            payload.extend(record)
        additions.append((sections[-1]['after'], sections[-1]['after'], payload))
        counts.append((pos, len(sections)+len(level)))
    for offset, n in counts:
        struct.pack_into('<I', blob, offset, n)
    return additions
