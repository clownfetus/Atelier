# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Synthetic cooked import identities. No installed assets or project required."""
from copy import deepcopy
import json
import struct
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atelier import tools
from atelier.handlers import material_imports as mi


SOURCE = 'Characters/Fixture/Materials/MI_Swatch'
PARENT = 'Characters/Fixture/Materials/M_Surface'
CUBE = 'Characters/Fixture/Textures/T_Sky_7'
ORIGIN = ('fixture.utoc', 'Marvel/Content/Marvel/', '1' * 16, 'a' * 64)
TARGETS = {PARENT: 0, CUBE: 3}
VERIFIED = {PARENT: ('Material', 'M_Surface'), CUBE: ('TextureCube', 'T_Sky_7')}


def entry(kind, name, outer=0):
    return dict(ClassPackage='/Script/CoreUObject', ClassName=kind, ObjectName=name, OuterIndex=outer)


def document(path=SOURCE, kind='MaterialInstanceConstant'):
    folder = '/Game/Marvel/' + path
    name = path.rsplit('/', 1)[-1]
    return dict(FolderName=folder, NameMap=[folder, name, kind, '/Script/Engine'],
                Imports=[entry('Package', '/Script/Engine'), entry('Class', kind, -1)],
                Exports=[dict(ObjectName=name, OuterIndex=0, ClassIndex=-2, Data=[])])


def placeholders():
    doc = document()
    for path, ordinal in TARGETS.items():
        package = '/Game/Marvel/' + path
        doc['Imports'].append(entry('Package', package))
        doc['Imports'].append(entry('Object', f'Export_{ordinal}', -len(doc['Imports'])))
        doc['NameMap'].extend([package, f'Export_{ordinal}'])
    doc['Exports'][0]['Data'] = [dict(Name='Parent', Value=-4), dict(Name='Map', Value=-6)]
    doc['DependsMap'] = [[-4, -6]]
    return doc


class MaterialImports(unittest.TestCase):
    def test_restores_exact_objects_in_place_and_keeps_indices_and_dependencies(self):
        doc = placeholders()
        expected = deepcopy(doc)
        for index, (kind, name) in zip((3, 5), VERIFIED.values()):
            expected['Imports'][index].update(ClassName=kind, ObjectName=name, ClassPackage='/Script/Engine')
        with patch.object(mi, '_verify', return_value=VERIFIED) as verify:
            mi.restore(doc, SOURCE, ORIGIN)
        verify.assert_called_once_with(SOURCE, ORIGIN, TARGETS, verified=None)
        old = expected['NameMap']
        self.assertEqual(doc['NameMap'][:len(old)], old)
        for name in ('Material', 'M_Surface', 'TextureCube', 'T_Sky_7', 'T_Sky'):
            self.assertIn(name, doc['NameMap'])
        self.assertEqual(doc, dict(expected, NameMap=doc['NameMap']))

    def test_no_partial_repair_if_second_target_cannot_be_verified(self):
        doc = placeholders()
        before = deepcopy(doc)
        with patch.object(mi, '_verify', side_effect=ValueError('unknown target')):
            with self.assertRaises(ValueError):
                mi.restore(doc, SOURCE, ORIGIN)
        self.assertEqual(doc, before)

    def refuse(self, doc):
        before = deepcopy(doc)
        with patch.object(mi, '_verify', return_value=VERIFIED):
            with self.assertRaises(ValueError):
                mi.restore(doc, SOURCE, ORIGIN)
        self.assertEqual(doc, before)

    def test_rejects_noncanonical_placeholders_and_invalid_outers(self):
        for value in ('Export_03', 'Export_-1', 'Export_3.0', 'Export_3x', 'export_3', 'Other'):
            with self.subTest(name=value):
                doc = placeholders()
                doc['Imports'][5]['ObjectName'] = value
                self.refuse(doc)
        for outer in (0, True, -99, -6, -4):
            with self.subTest(outer=outer):
                doc = placeholders()
                doc['Imports'][5]['OuterIndex'] = outer
                self.refuse(doc)

    def test_rejects_duplicate_or_shared_package_imports(self):
        for extra in (entry('Object', 'Export_3', -5), entry('Object', 'Export_4', -5),
                      entry('Texture2D', 'Other', -5)):
            with self.subTest(extra=extra):
                doc = placeholders()
                doc['Imports'].append(extra)
                self.refuse(doc)
        doc = placeholders()
        doc['Imports'][4]['ObjectName'] = '/Game/Marvel/' + PARENT
        self.refuse(doc)


class ExportIdentity(unittest.TestCase):
    def test_decode_requires_the_only_direct_export_and_exact_engine_class(self):
        for kind in ('TextureCube', 'Texture2D'):
            with self.subTest(kind=kind):
                self.assertEqual(mi._decode(CUBE, document(CUBE, kind), None), (kind, 'T_Sky_7'))
        self.assertEqual(mi._decode(PARENT, document(PARENT, 'Material'), None), VERIFIED[PARENT])
        for change in (
                lambda d: d.update(FolderName='/Game/Marvel/Elsewhere/T_Sky_7'),
                lambda d: d['Exports'][0].update(ObjectName='T_Sky_07'),
                lambda d: d['Exports'][0].update(OuterIndex=-1),
                lambda d: d['Exports'].append(dict(d['Exports'][0])),
                lambda d: d['Exports'][0].update(ClassIndex=1),
                lambda d: d['Imports'][1].update(ClassName='Object'),
                lambda d: d['Imports'][1].update(OuterIndex=-2),
                lambda d: d['Imports'][0].update(ObjectName='/Script/Foreign'),
                lambda d: d['Imports'][0].update(OuterIndex=-1)):
            with self.subTest(change=change):
                doc = document(CUBE, 'TextureCube')
                change(doc)
                with self.assertRaises(ValueError):
                    mi._decode(CUBE, doc, None)

    @staticmethod
    def zen(*, count=1, outer=0xffffffffffffffff, public=0x123456789abcdef0):
        # One export per 72-byte entry. The hash is distinct from all adjacent fields.
        exports = 56
        bundles = exports + 72 * count
        dependencies = bundles + 16 * count
        names = dependencies + 20 * count
        data = bytearray(names + 4)
        struct.pack_into('<13I', data, 0, 0, len(data), 0, 0, 0, 120,
                         exports, exports, exports, bundles, dependencies, names, names)
        for i in range(count):
            struct.pack_into('<5Q', data, exports + 72 * i + 24,
                             outer, 1 << 62, 0xffffffffffffffff, 0xffffffffffffffff, public)
        return bytes(data)

    def test_public_hash_requires_one_complete_top_level_record(self):
        self.assertEqual(mi._public_hash(self.zen()), 0x123456789abcdef0)
        for data in (self.zen(count=0), self.zen(count=2), self.zen(outer=0), self.zen(public=0),
                     self.zen()[:120], self.zen()[:32]):
            with self.subTest(length=len(data), record=data[80:120]), self.assertRaises(ValueError):
                mi._public_hash(data)


class ExportConversions(unittest.TestCase):
    def test_reuse_only_for_single_json_conversions_in_scope(self):
        with (patch.object(tools.hostos, 'run_exe') as cli,
              patch.object(tools, 'uat_pooled', return_value={'success': True}) as worker):
            read = ['to_json', 'folder/asset.uasset', 'map.usmap', 'decoded']
            with tools.reuse_json_worker():
                self.assertEqual(tools.uat(read, timeout=55).returncode, 0)
                worker.assert_called_once_with(dict(action='to_json', file_path=read[1],
                    usmap_path=read[2], output_path=str(Path('decoded', 'asset.json'))), timeout=55)
                worker.return_value = {'success': False, 'message': 'bad material'}
                result = tools.uat(['from_json', 'a.json', 'a.uasset', 'map.usmap'])
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('bad material', result.stderr)
                self.assertEqual(worker.call_args.args[0], dict(action='from_json', file_path='a.json',
                    usmap_path='map.usmap', output_path='a.uasset'))
                cli.assert_not_called()
                worker.return_value = None
                tools.uat(read)
                tools.uat(['extract_iostore_legacy', 'pak', 'out', 'filter'])
            tools.uat(read)
            self.assertEqual(worker.call_count, 3)
            self.assertEqual(cli.call_count, 3)

    def test_reference_batches_preserve_paths_and_reject_partial_output(self):
        paths = ['A/T_Shared', 'B/T_Shared']
        lookup = {p.lower()+'.uasset': (p+'.uasset', ORIGIN[0], ORIGIN[1]) for p in paths}

        def unpack(container, group, root):
            for path in group:
                package = root / ORIGIN[1] / (path + '.uasset')
                package.parent.mkdir(parents=True, exist_ok=True)
                package.write_bytes(b'asset')

        def convert(request):
            self.assertEqual(request['action'], 'batch_to_json')
            self.assertEqual(len(request['file_paths']), 2)
            for path, package in zip(paths, request['file_paths']):
                target = Path(request['output_path']) / Path(package).relative_to(request['base_path'])
                target.parent.mkdir(parents=True, exist_ok=True)
                if not partial or path == paths[0]:
                    target.with_suffix('.json').write_text(json.dumps(document(path, 'Texture2D')))
            return dict(success=True, data=dict(success_count=2, fail_count=0))

        for partial in (False, True):
            with (self.subTest(partial=partial), patch.object(mi.index, 'index_lookup', return_value=lookup),
                  patch.object(mi.costume_components, '_unpack_stock', unpack),
                  patch.object(tools, 'uat_json', side_effect=convert) as worker,
                  patch.object(mi.costume_components.gallery_scene, '_decode_package',
                               side_effect=RuntimeError('cannot decode')) as single):
                reader = mi.costume_components._Stock()
                result = reader.batch(paths, 'material_import', mi._decode, decode_group=mi._decode_group)
                worker.assert_called_once()
                self.assertEqual(single.call_count, 2 if partial else 0)
                self.assertEqual(len(reader.issues), 2 if partial else 0)
                self.assertEqual(result, {} if partial else {p: ('Texture2D', 'T_Shared') for p in paths})


class ImportVerification(unittest.TestCase):
    def check_reference(self, *, changed=None, verified=None, expect_decode=True):
        from hashlib import sha256
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from test_repair_import_scan import package, zen

        # Exercise the real TOC and Zen readers. Export_1 refers to the second
        # public hash in the owner, while the target package has one export.
        owner = bytearray(zen('/Game/Marvel/'+CUBE))
        extra = 16 if changed == 'duplicate' else 8
        owner[64:64] = bytes(extra)
        for offset in (4, 32, 36, 40, 44, 48):
            struct.pack_into('<I', owner, offset, struct.unpack_from('<I', owner, offset)[0]+extra)
        struct.pack_into('<I', owner, 28, 72)
        key = 0x123456789abcdef0
        struct.pack_into('<QQ', owner, 64, key, (2 << 62) | 1)
        if changed == 'duplicate':
            struct.pack_into('<Q', owner, 80, (2 << 62) | 1)
        target = ExportIdentity.zen(public=key+(changed == 'hash'))
        if changed == 'content':
            target += b'other payload'
        with TemporaryDirectory() as root:
            toc = package(Path(root), [(SOURCE, owner), (CUBE, target)])
            lookup = {}
            header = SimpleNamespace(imports=lambda pid: [] if changed == 'missing' else [1])
            store = SimpleNamespace(
                directory_complete=True, lookup=lookup,
                sources=[(str(toc), sha256(toc.read_bytes()).digest(), (), None)],
                headers={toc.name:header}, map_conflict=lambda path: False,
                redirected=lambda pid: pid == 1 and changed == 'redirect',
                package=lambda path: (int(path == CUBE), int(path == CUBE), toc.name, ORIGIN[1]))
            digest = '0'*64 if changed == 'origin' else sha256(owner).hexdigest()
            origin = (toc.name, ORIGIN[1], '0'*16, digest)

            decoded = []

            def batch(paths, code, decode, *, decode_group):
                self.assertEqual(set(paths), {CUBE})
                decoded.append(CUBE)
                if changed == 'stale':
                    with toc.with_suffix('.ucas').open('r+b') as stream:
                        stream.seek(len(owner))
                        stream.write(b'X')
                return {CUBE:decode(CUBE, document(CUBE, 'TextureCube'), None)}

            reader = SimpleNamespace(batch=batch, issues=[], indexed=lambda p: toc.name)
            with (patch.object(mi.material_owners, 'installation', return_value=()),
                  patch.object(mi.material_owners, 'stock', return_value=store),
                  patch.object(mi.index, 'index_lookup', return_value=lookup),
                  patch.object(mi.index, 'index_warnings', return_value=[]),
                  patch.object(mi.costume_components, '_Stock', return_value=reader)):
                result = mi._verify(SOURCE, origin, {CUBE: 0 if changed == 'ordinal' else 1}, verified=verified)
                self.assertEqual(decoded, [CUBE] if expect_decode else [])
                return result

    def test_one_public_object_at_a_nonzero_owner_ordinal(self):
        self.assertEqual(self.check_reference(), {CUBE: VERIFIED[CUBE]})

    def test_only_reuse_exact_verified_dependencies_within_one_build(self):
        verified = {}
        with self.assertRaises(ValueError):
            self.check_reference(changed='stale', verified=verified)
        self.assertFalse(verified)
        self.check_reference(verified=verified)
        self.assertEqual(self.check_reference(verified=verified, expect_decode=False), {CUBE: VERIFIED[CUBE]})
        for change in ('ordinal', 'missing', 'redirect', 'hash', 'origin'):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.check_reference(changed=change, verified=verified)
        self.check_reference(changed='content', verified=verified)
        self.check_reference(verified={})

    def test_reject_changed_or_ambiguous_public_object(self):
        for changed in ('hash', 'ordinal', 'origin', 'missing', 'stale', 'duplicate', 'redirect'):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                self.check_reference(changed=changed)


if __name__ == '__main__':
    unittest.main()
