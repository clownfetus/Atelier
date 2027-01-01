# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Synthetic cooked import identities. No installed assets or project required."""
from copy import deepcopy
import struct
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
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
        verify.assert_called_once_with(SOURCE, ORIGIN, TARGETS)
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


class ImportVerification(unittest.TestCase):
    def check_reference(self, *, changed=None):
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

            def batch(paths, code, decode):
                self.assertEqual(set(paths), {CUBE})
                if changed == 'stale':
                    with toc.with_suffix('.ucas').open('r+b') as stream:
                        stream.seek(len(owner))
                        stream.write(b'X')
                return {CUBE:decode(CUBE, document(CUBE, 'TextureCube'), None)}

            reader = SimpleNamespace(batch=batch, issues=[])
            with (patch.object(mi.material_owners, 'installation', return_value=()),
                  patch.object(mi.material_owners, 'stock', return_value=store),
                  patch.object(mi.index, 'index_lookup', return_value=lookup),
                  patch.object(mi.index, 'index_warnings', return_value=[]),
                  patch.object(mi.costume_components, '_Stock', return_value=reader)):
                return mi._verify(SOURCE, origin, {CUBE: 0 if changed == 'ordinal' else 1})

    def test_one_public_object_at_a_nonzero_owner_ordinal(self):
        self.assertEqual(self.check_reference(), {CUBE: VERIFIED[CUBE]})

    def test_reject_changed_or_ambiguous_public_object(self):
        for changed in ('hash', 'ordinal', 'origin', 'missing', 'stale', 'duplicate', 'redirect'):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                self.check_reference(changed=changed)


if __name__ == '__main__':
    unittest.main()
