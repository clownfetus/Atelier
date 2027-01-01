# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Small embedded binary glTF used by browser replacement tests."""
import json
import struct


def triangle_glb(*, invalid_positions=False):
    data = struct.pack('<9f', 0, 0, 0, 1, 0, 0, 0, 1, 0)
    doc = {
        'asset': {'version': '2.0'}, 'scene': 0, 'scenes': [{'nodes': [0]}],
        'nodes': [{'mesh': 0}], 'meshes': [{'primitives': [{'attributes': {'POSITION': 0}}]}],
        'buffers': [{'byteLength': len(data)}],
        'bufferViews': [{'buffer': 0, 'byteLength': len(data), 'target': 34962}],
        'accessors': [{'bufferView': 0, 'componentType': 5126,
                       'count': 4 if invalid_positions else 3, 'type': 'VEC3',
                       'min': [0, 0, 0], 'max': [1, 1, 0]}],
    }
    meta = json.dumps(doc).encode()
    meta += b' ' * (-len(meta) % 4)
    return (struct.pack('<4sIIII', b'glTF', 2, 28 + len(meta) + len(data), len(meta), 0x4E4F534A)
            + meta + struct.pack('<II', len(data), 0x004E4942) + data)


def hair_glb():
    """A retained face panel behind a cut and a duplicate-named appended strand."""
    data = bytearray()
    views, accessors, primitives = [], [], []

    def attribute(rows, kind):
        views.append({'buffer': 0, 'byteOffset': len(data), 'byteLength': len(rows) * len(rows[0]) * 4, 'target': 34962})
        for row in rows:
            data.extend(struct.pack('<' + 'f' * len(row), *row))
        accessors.append({'bufferView': len(views)-1, 'componentType': 5126, 'type': kind, 'count': len(rows),
                          'min': [min(r) for r in zip(*rows)], 'max': [max(r) for r in zip(*rows)]})
        return len(accessors)-1

    uv = attribute([(0,0),(1,0),(1,1),(0,0),(1,1),(0,1)], 'VEC2')
    normal = attribute([(0,0,1)] * 6, 'VEC3')
    for slot, (x, y, z) in enumerate([(-1.,1.,0.), (-.95,-.05,.07), (.05,.95,.07)]):
        lines = [(x,-.7,z), (y,-.7,z), (y,.7,z), (x,-.7,z), (y,.7,z), (x,.7,z)]
        pos = attribute(lines, 'VEC3')
        primitives.append({'material':slot, 'attributes':{'POSITION':pos, 'NORMAL':normal, 'TEXCOORD_0':uv, 'TEXCOORD_1':uv}})
    doc = {'asset': {'version':'2.0'}, 'scene':0, 'scenes':[{'nodes':[0]}], 'nodes':[{'mesh':0}],
           'meshes':[{'primitives':primitives}], 'buffers':[{'byteLength':len(data)}],
           'materials':[{'name':slot} for slot in ('MI_Hair_02','MI_Hair_01','MI_Hair_02_0')],
           'bufferViews':views, 'accessors':accessors}
    meta = json.dumps(doc).encode()
    meta += b' ' * (-len(meta) % 4)
    return (struct.pack('<4sIIII', b'glTF', 2, 28 + len(meta) + len(data), len(meta), 0x4E4F534A)
            + meta + struct.pack('<II', len(data), 0x004E4942) + data)
