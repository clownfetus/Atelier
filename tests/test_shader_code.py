# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Unreal shader resource table fixtures. No game bytes are used."""
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_data = tempfile.TemporaryDirectory(prefix='shader-code-')
os.environ['ATELIER_DATA_DIR'] = _data.name
from atelier import shader_code as code


def array(*items):
    return struct.pack('<' + 'I' * (len(items)+1), len(items), *items)


def fixture(*, register=7, duplicate=False, layout=0x3456, kind=0, names=('View', 'Material'), dx=None):
    end = 0xffffffff
    prefix = struct.pack('<I', 2) + array(0, 0, end) * 3 + array(0, layout)
    table = [0, 2, 0x01000200 | register]
    if duplicate:
        table.append(0x01000000 | register)
    prefix += array(*table, end)
    if dx is None:
        ir = struct.pack('<II4sIII', (kind << 16) | 0x66, 7, b'DXIL', 0x106, 16, 4) + b'BC\xc0\xde'
        dx = b'DXBC' + bytes(16) + struct.pack('<IIII4sI', 1, 44 + len(ir), 1, 36, b'DXIL', len(ir)) + ir
    labels = struct.pack('<I', len(names))
    for name in names:
        labels += struct.pack('<I', len(name)+1) + name.encode('ascii') + b'\0'
    extra = b'u' + struct.pack('<I', len(labels)) + labels
    return prefix + dx + extra + struct.pack('<I', len(extra)+4)


def bindings():
    return {
        'layout': {'name': 'Material', 'hash': '00003456', 'constant_buffer_size': 96,
                   'resources': [{'member_offset': 64+n*8, 'member_type': 'UBMT_SAMPLER' if n%2 else 'UBMT_TEXTURE'}
                                 for n in range(4)]},
        'size': 4,
        'textures': [{'name': 'BaseColor', 'member_index': 0}, {'name': 'DyeingTexture', 'member_index': 2}],
    }


class ShaderCode(unittest.TestCase):
    def test_register_lookup_uses_resource_member_not_texture_order(self):
        item = code.parse(fixture())
        self.assertTrue(item.dxbc.startswith(b'DXBC'))
        self.assertEqual(item.buffers, ('View', 'Material'))
        self.assertEqual(item.bind_material(bindings())[7]['name'], 'DyeingTexture')

    def test_refuse_layout_and_member_mismatch(self):
        for payload in (fixture(names=('Material', 'View')), fixture(layout=4)):
            with self.assertRaises(ValueError):
                code.parse(payload).bind_material(bindings())
        for field, value in [('member_offset', 65), ('member_type', 'UBMT_SAMPLER')]:
            evidence = bindings()
            evidence['layout']['resources'][2][field] = value
            with self.assertRaises(ValueError):
                code.parse(fixture()).bind_material(evidence)

    def test_no_guess_on_shifted_wrapper_missing_data_or_wrong_stage(self):
        original = fixture()
        malformed = [b'', original[:9], original[:-1], b'\x00'+original, original[:16]+b'DXBC'+original[16:],
                     fixture(kind=1), fixture(duplicate=True), fixture(names=('Material', 'Material'))]
        for payload in malformed:
            with self.subTest(size=len(payload)), self.assertRaises(ValueError):
                code.parse(payload)


if __name__ == '__main__':
    unittest.main()
