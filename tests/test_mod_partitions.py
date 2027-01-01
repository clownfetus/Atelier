# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Keep IoStore payload partitions together when selecting and replacing packages."""
import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

from atelier import config, mod_inputs
from atelier.handlers import repatch_replace


def toc_header(count):
    data = bytearray(144)
    data[:16] = b'-==--==--==--==-'
    data[16] = 5
    data[52:56] = count.to_bytes(4, 'little')
    return bytes(data)


class PartitionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.source = self.root / 'source'
        self.work = self.root / 'work'
        self.backups = self.root / 'backups'
        self.source.mkdir()
        self.work.mkdir()
        self.enterContext(patch.multiple(config, DATA_ROOT=str(self.root), PAKS='', get_mods_folder=lambda: ''))

    def write_mod(self, directory, stem, count):
        files = {'.utoc': toc_header(count), '.pak': b'pak', '.ucas': b'data'}
        files.update({f'_s{i}.ucas': f'partition {i}'.encode() for i in range(1, count)})
        for suffix, contents in files.items():
            (directory / (stem + suffix)).write_bytes(contents)
        return directory / (stem + '.utoc')

    def test_catalog_orders_partitions_and_keeps_independently_named_mods(self):
        toc = self.write_mod(self.source, 'Hero', 11)
        self.write_mod(self.source, 'Hero_s12', 2)
        package, independent = mod_inputs.catalog(self.source)
        self.assertEqual(list(package.files), ['.pak', '.utoc', '.ucas'] + [f'_s{i}.ucas' for i in range(1, 11)])
        self.assertEqual(independent.name, 'Hero_s12.utoc')
        self.assertEqual(mod_inputs.catalog(self.source / 'Hero_s12_s1.ucas'), [independent])
        self.assertEqual(mod_inputs.catalog(self.source / 'Hero_s10.ucas'), [package])
        (self.source / 'Hero_s2.ucas').unlink()
        package, = mod_inputs.catalog(toc)
        with self.assertRaisesRegex(ValueError, 'partitions'):
            mod_inputs.stage(package, self.work / 'stage')
        with self.assertRaisesRegex(ValueError, 'partitions'):
            mod_inputs.iostore_outputs(self.source / 'Hero')

    def test_native_view_preserves_chunk_bytes_across_a_large_virtual_partition_gap(self):
        toc = self.write_mod(self.source, 'Hero', 2)
        data = bytearray(toc_header(2))
        stride = 2**30
        struct.pack_into('<4I', data, 20, 144, 0, 2, 12)
        struct.pack_into('<Q', data, 88, stride)
        for offset in (1, stride + 3):
            data.extend(offset.to_bytes(5, 'little') + bytes([2, 0, 0, 2, 0, 0, 0]))
        toc.write_bytes(data)
        with mod_inputs.native_input(toc) as native:
            merged = Path(native).with_suffix('.ucas').read_bytes()
            self.assertEqual(merged, b'datapartition 1')
            table = Path(native).read_bytes()[144:]
            for row, expected in ((table[:12], b'at'), (table[12:], b'ti')):
                offset = int.from_bytes(row[:5], 'little')
                self.assertEqual(merged[offset:offset + 2], expected)
        self.assertEqual(toc.read_bytes(), bytes(data))
        self.assertEqual(toc.with_suffix('.ucas').read_bytes(), b'data')

        data[80] = 4
        toc.write_bytes(data)
        with self.assertRaisesRegex(ValueError, 'signed'):
            with mod_inputs.native_input(toc):
                self.fail('A signed header was rewritten')

    def test_consolidated_replacement_removes_only_selected_partitions_and_backs_them_up(self):
        toc = self.write_mod(self.source, 'Hero', 3)
        other = self.write_mod(self.source, 'Hero_s4', 1)
        package, = mod_inputs.catalog(toc)
        self.write_mod(self.work, 'Fixed', 1)
        artifacts = mod_inputs.iostore_outputs(self.work / 'Fixed')
        snapshot = repatch_replace.capture(package)
        paths, backup = repatch_replace.publish(package, snapshot, artifacts, self.work, self.backups)
        self.assertEqual({p.name for p in paths}, {'Hero.pak', 'Hero.utoc', 'Hero.ucas'})
        self.assertEqual(toc.read_bytes(), toc_header(1))
        self.assertFalse((self.source / 'Hero_s1.ucas').exists())
        self.assertFalse((self.source / 'Hero_s2.ucas').exists())
        self.assertTrue(other.with_suffix('.ucas').exists())
        with zipfile.ZipFile(backup) as saved:
            self.assertEqual(saved.read('Hero_s2.ucas'), b'partition 2')

    def test_partitioned_zip_can_grow_and_shrink_without_changing_another_package(self):
        for before, after in ((3, 2), (1, 3)):
            with self.subTest(before=before, after=after):
                archive = self.source / f'mods{before}.zip'
                original = {'Out/Hero.utoc': toc_header(before), 'Out/Hero.ucas': b'old',
                            'Other/Hero_s1.ucas': b'unrelated'}
                original.update({f'Out/Hero_s{i}.ucas': b'old part' for i in range(1, before)})
                with zipfile.ZipFile(archive, 'w') as bundle:
                    for name, data in original.items():
                        bundle.writestr(name, data)
                chosen = next(p for p in mod_inputs.catalog(archive) if p.name == 'Out/Hero.utoc')
                work = self.work / str(before)
                work.mkdir()
                self.write_mod(work, 'Fixed', after)
                _, backup = repatch_replace.publish(chosen, repatch_replace.capture(chosen),
                                                    mod_inputs.iostore_outputs(work / 'Fixed'), work, self.backups)
                with zipfile.ZipFile(archive) as fixed, zipfile.ZipFile(backup) as saved:
                    self.assertEqual({n: saved.read(n) for n in saved.namelist()}, original)
                    self.assertEqual(fixed.read('Other/Hero_s1.ucas'), b'unrelated')
                    self.assertEqual(fixed.read('Out/Hero.utoc'), toc_header(after))
                    self.assertEqual({n for n in fixed.namelist() if n.startswith('Out/Hero_s')},
                                     {f'Out/Hero_s{i}.ucas' for i in range(1, after)})

    def test_repeated_export_removes_superseded_partitions(self):
        self.write_mod(self.source, 'Hero', 2)
        self.write_mod(self.work, 'Hero', 1)
        mod_inputs.publish_outputs(mod_inputs.iostore_outputs(self.work / 'Hero'), self.source)
        self.assertFalse((self.source / 'Hero_s1.ucas').exists())
        self.assertEqual((self.source / 'Hero.utoc').read_bytes(), toc_header(1))

    def test_recovery_restores_partitions_removed_before_an_interruption(self):
        class Interrupted(BaseException):
            pass

        toc = self.write_mod(self.source, 'Hero', 3)
        self.write_mod(self.work, 'Fixed', 1)
        package, = mod_inputs.catalog(toc)
        expected = {p.name: p.read_bytes() for p in self.source.iterdir()}
        remove = os.remove

        def interrupt(path):
            if Path(path).name == 'Hero_s2.ucas':
                raise Interrupted()
            return remove(path)

        outputs = mod_inputs.iostore_outputs(self.work / 'Fixed')
        with patch('atelier.storage.os.remove', side_effect=interrupt), self.assertRaises(Interrupted):
            repatch_replace.publish(package, repatch_replace.capture(package), outputs, self.work, self.backups)
        self.assertFalse((self.source / 'Hero_s1.ucas').exists())
        repatch_replace.recover(toc)
        self.assertEqual({p.name: p.read_bytes() for p in self.source.iterdir()}, expected)


if __name__ == '__main__':
    unittest.main()
