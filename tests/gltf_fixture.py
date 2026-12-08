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
