"""Package-store references, exact material checks and two-file publication."""
import atexit
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_data = tempfile.TemporaryDirectory(prefix='atelier-private-tests-')
os.environ['ATELIER_DATA_DIR'] = _data.name
atexit.register(_data.cleanup)

from atelier import added_assets, config, material_owners as owners, private_texture as private, storage
from atelier.handlers import custom_texture, material, meshstudio, texture
from atelier.web import browse
from added_asset_fixtures import AssetTool, decode_png, image_bytes, package

MESH = 'Characters/1234/1234001/Meshes/SK_1234_1234001'
MI = 'Characters/1234/1234001/Materials/MI_Coat'
TEX = 'Characters/1234/1234001/Textures/T_Coat_D'
PAYLOAD = dict(mesh=MESH, material=MI, gameRel=TEX, slotIndex=3, slot='MI_Coat',
               textureSlot='BaseColor', fileType='texture')


def material_doc():
    slot = {'Value': [{'Name':'ParameterInfo', 'Value':[{'Name':'Name', 'Value':'BaseColor'}]},
                      {'Name':'ParameterValue', 'Value':-2}]}
    return {'NameMap':['T_Coat_D', '/Game/Marvel/'+TEX],
            'Imports':[{'ClassName':'Package', 'ObjectName':'/Game/Marvel/'+TEX, 'OuterIndex':0},
                       {'ClassName':'Texture2D', 'ObjectName':'T_Coat_D', 'OuterIndex':-1},
                       {'ClassName':'Class', 'ObjectName':'MaterialInstanceConstant', 'OuterIndex':0}],
            'Exports':[{'ObjectName':'MI_Coat', 'ClassIndex':-3,
                        'Data':[{'Name':'TextureParameterValues', 'Value':[slot]}]}]}


KEY = b'key-----'


def header():
    # The first package has a shader containing the key as plain bytes. Only
    # the second package has a reference, starting at an unaligned offset.
    payload = struct.pack('<8I', 0, 0, 1, 24, 1, 36, 0, 0) + KEY + bytes(12) + KEY
    return struct.pack('<IIQIQQI', 0x496F436E, 3, 7, 2, 100, 101, len(payload)) + payload + bytes(20)


class PackageStore(unittest.TestCase):
    def test_only_actual_relative_imports_count(self):
        result = owners._imports(header(), 7, [100, 101], [KEY])
        self.assertEqual(result[KEY], {struct.pack('<Q', 101)})

    def test_reject_unknown_versions_truncation_foreign_exports_and_redirects(self):
        data = header()
        for block in (b'', data[:-1], data[:4]+bytes(4)+data[8:], data[:60]+bytes(4)+data[64:],
                      data[:-4]+struct.pack('<I', 1)+KEY+bytes(16), data+b'x'):
            with self.subTest(size=len(block)), self.assertRaises(ValueError):
                owners._imports(block, 7, [101], [KEY])
        for identity, exports in ((6, [101]), (7, [111])):
            with self.assertRaises(ValueError):
                owners._imports(data, identity, exports, [KEY])

    def test_owner_outside_costume_is_never_private(self):
        with self.assertRaisesRegex(ValueError, 'same costume'):
            owners.verify(MI.replace('1234001', '1234002'), MESH)


class Private(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.project = self.root/'project'
        self.project.mkdir()
        self.enterContext(config.project_context(str(self.project)))
        self.owner = Path(config.project_base(MI)+'.json')
        self.source = Path(config.project_base(TEX)+'.png')
        self.template = package(self.root/'fixture'/'T_Coat_D.uasset', 'texture')
        tool = AssetTool()
        for module in (added_assets, texture, custom_texture, material):
            self.enterContext(patch.object(module, 'uat', tool))
        for module in ('atelier.index', 'atelier.added_assets', 'atelier.web.browse'):
            self.enterContext(patch(module+'.ensure_index', return_value=[]))
        self.enterContext(patch.object(texture, 'ensure_work_base', return_value=str(self.template.with_suffix(''))))
        self.enterContext(patch.object(texture, 'decode_to_png', side_effect=decode_png))
        self.enterContext(patch.object(material, '_original_document', side_effect=lambda *_: material_doc()))
        self.verify = self.enterContext(patch.object(owners, 'verify', return_value=('verified',)))
        self.readback = self.enterContext(patch.object(private, '_verify_link'))
        self.slot = dict(game_rel=MI, slot_name='MI_Coat', mesh_game_rel=MESH, slot_index=3, mapping_via='imports')
        self.enterContext(patch.object(meshstudio, 'material_bindings', return_value=[self.slot]))

    def plan(self):
        return private.review(PAYLOAD)['review']

    def test_review_is_read_only_and_changes_only_one_texture_reference_on_confirm(self):
        review = self.plan()
        self.assertFalse(list(self.project.rglob('*')))
        target = private.create(review)['asset']['game_rel']
        self.assertEqual(target, review['target'])
        self.readback.assert_called_once()
        self.assertEqual(material.export_texture_links(MI), [target])
        self.assertEqual(set(r['game_rel'] for r in browse.all_imported()), {MI, target})
        doc = json.loads(self.owner.read_text('utf-8'))
        self.assertEqual(material._mat_textures(doc), {'BaseColor':target})
        private.verify_export(MI, material_doc(), doc[material._PRIVATE_KEY], doc[material._MOD_TEXTURES_KEY], {})
        self.verify.side_effect = ValueError('shared')
        with self.assertRaisesRegex(ValueError, 'shared'):
            private.verify_export(MI, material_doc(), doc[material._PRIVATE_KEY], doc[material._MOD_TEXTURES_KEY], {})

    def test_stale_and_mismatched_requests_create_nothing(self):
        review = self.plan()
        self.source.parent.mkdir(parents=True)
        self.source.write_bytes(image_bytes())
        with self.assertRaisesRegex(ValueError, 'changed'):
            private.create(review)
        for override in (dict(slotIndex=True), dict(textureSlot='Other'), dict(gameRel=TEX+'1'), dict(slot='Missing')):
            with self.subTest(override=override), self.assertRaises(ValueError):
                private.review({**PAYLOAD, **override})
        self.assertFalse(self.owner.exists())
        self.assertFalse((self.project/'Atelier').exists())

    def test_mesh_recipe_and_graft_are_also_owners(self):
        for suffix, data in (('.mesh.json', {'bindings':{'Coat':MI}}),
                             ('.mesh.json', {'material_donors':{'Helmet':MI}}),
                             ('.graft.json', {'slots':{'Slot':{'repoint':'/Game/Marvel/'+MI}}})):
            path = self.project/('SK_Other'+suffix)
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'Another project'):
                self.plan()
            path.unlink()

    def test_failure_after_adding_package_restores_previous_material_and_removes_copy(self):
        self.owner.parent.mkdir(parents=True)
        self.owner.write_text(json.dumps(material_doc()))
        before = self.owner.read_bytes()
        review = self.plan()
        write = storage._atomic_bytes
        def fail_once(path, payload):
            if Path(path) == self.owner and payload != before:
                raise OSError('link failed')
            write(path, payload)
        with patch.object(storage, '_atomic_bytes', side_effect=fail_once), self.assertRaisesRegex(OSError, 'link failed'):
            private.create(review)
        self.assertEqual(self.owner.read_bytes(), before)
        self.assertFalse(added_assets.added_items())
        self.assertEqual([p for p in self.project.resolve().rglob('*') if p.is_file()], [self.owner])

    def test_unverified_binding_or_readback_never_publishes(self):
        self.slot['mapping_via'] = 'guess'
        with self.assertRaises(ValueError):
            self.plan()
        self.slot['mapping_via'] = 'imports'
        self.readback.side_effect = ValueError('readback')
        with self.assertRaisesRegex(ValueError, 'readback'):
            private.create(self.plan())
        self.assertFalse(browse.all_imported())


if __name__ == '__main__':
    unittest.main()
