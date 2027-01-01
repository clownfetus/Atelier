# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Lossless copies of skin-weight rows for section-local substitutions.

The regular Blender import can author new weights. A swap only needs existing
weights, including any ninth and later influences on untouched geometry.
"""
from dataclasses import dataclass
import struct

import numpy as np


@dataclass(frozen=True)
class SkinRows:
    metadata: tuple
    weights: bytes
    lookup: bytes

    def encode(self):
        return (b'\x01\x00' + struct.pack('<6I', *self.metadata[:6])
                + struct.pack('<II', 1, len(self.weights)) + self.weights
                + b'\x01\x00' + struct.pack('<III', self.metadata[6], 4, len(self.lookup) // 4)
                + self.lookup)


def copy_skin_rows(model, lod, sections):
    """Select original vertices inside each target palette and rebuild the offset table."""
    indices = []
    for source, dest in zip(lod['sections'], sections, strict=True):
        start, count = source['base_vertex'], source['num_verts']
        rows = np.asarray(dest.get('skin_source', np.arange(start, start + count)))
        if (rows.dtype.kind not in 'iu' or rows.shape != (len(dest['positions']),)
                or np.any(rows < start) or np.any(rows >= start + count)
                or dest['bonemap'] != model.section_bonemap(source)):
            raise ValueError('Skin weights must come from the same original section.')
        indices.append(rows.astype('i8'))
    order = np.concatenate(indices)
    blob = model._blob(lod)
    n, limit = lod['num_verts'], lod['max_bone_influences']
    variable, wide = int(lod['variable_bones']), int(lod['bone_index_16'])
    if lod['bone_weight_16'] or lod['sw_esz'] != 1:
        raise ValueError('Unsupported skin-weight precision for a section swap.')
    raw = np.frombuffer(blob, 'u1', lod['sw_cnt'], lod['sw_off'])
    stride = 2 + wide  # index bytes and one weight per influence
    if not variable:
        if len(raw) != n * limit * stride or lod['lookup_cnt']:
            raise ValueError('Unexpected fixed skin-weight size.')
        data = raw.reshape(n, limit * stride)[order].tobytes()
        lookup = b''
    else:
        if lod['lookup_cnt'] != n or lod['lookup_esz'] != 4:
            raise ValueError('Invalid skin-weight lookup table.')
        packed = np.frombuffer(blob, '<u4', n, lod['lookup_off'])[order]
        offsets = (packed >> 8).astype('i8')
        counts = (packed & 255).astype('i8')
        sizes = counts * stride
        if (np.any(counts < 1) or np.any(counts > limit)
                or np.any(offsets + sizes > len(raw)) or sizes.sum() > 1 << 24):
            raise ValueError('The selected skin rows exceed the weight buffer or its offset range.')
        starts = np.cumsum(sizes) - sizes
        lookup = ((starts << 8) | counts).astype('<u4').tobytes()
        # Group by row width so variable rows stay packed, including every influence.
        data = np.empty(int(sizes.sum()), dtype='u1')
        for size in np.unique(sizes):
            chosen = sizes == size
            columns = np.arange(size)
            data[starts[chosen, None] + columns] = raw[offsets[chosen, None] + columns]
        data = data.tobytes()
    return SkinRows((variable, limit, len(data) // stride, len(order), wide, 0, len(lookup) // 4),
                    data, lookup)
