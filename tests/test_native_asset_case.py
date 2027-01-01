# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Safety preconditions of the opt-in installed-data checks, with synthetic paths only."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from native_asset_case import exact_packages, scratch


class Safety(unittest.TestCase):
    def test_reopened_object_must_match_zen_name_hash_and_import_slot(self):
        from native_material_pairing import zen_imports, checked_imports
        from test_repair_import_scan import zen
        path = '/Game/Marvel/Characters/Fixture/T_Map'
        packet = bytearray(zen(path))
        packet[56:64] = b'87654321'
        proof = zen_imports(packet)
        self.assertEqual(proof['objects'], [(path, 0, '3132333435363738')])
        root = ('/Script/CoreUObject', 'Package', path)
        saved = [(root,), (root, ('/Script/Engine', 'Texture2D', 'T_Map'))]
        reopened = [(root,), (root, ('/Script/CoreUObject', 'Object', 'Export_0'))]
        self.assertEqual(checked_imports(saved, reopened, proof), saved)
        with self.assertRaises(AssertionError):
            checked_imports(saved, [(root,), (root, ('/Script/CoreUObject', 'Object', 'Export_1'))], proof)
        with self.assertRaises(AssertionError):
            checked_imports(saved, reopened[:-1], proof)
        packet[56] ^= 1
        self.assertNotEqual(zen_imports(packet), proof)
        with self.assertRaises((ValueError, AssertionError)):
            zen_imports(zen(path, path))
        with self.assertRaises((ValueError, AssertionError)):
            zen_imports(zen(path, package_index=7))

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ,
            APPDATA=str(self.root / "protected-roaming"), LOCALAPPDATA=str(self.root / "protected-local"),
            OneDrive=str(self.root / "protected-cloud"), OneDriveCommercial=str(self.root / "protected-business")))
        self.repo = self.root / 'source'
        self.game = self.root / 'game' / 'Paks'
        self.data = self.root / 'data'
        self.report = self.root / 'reports' / 'new'
        self.mods = self.data / 'test-mods'
        for folder in self.game, self.repo, self.mods:
            folder.mkdir(parents=True)
        self.config(self.mods)

    def config(self, path):
        (self.data / 'mr_config.json').write_text(json.dumps({'mods_folder': str(path)}), 'utf-8')

    def test_refuses_reuse_and_detects_live_mods(self):
        self.assertEqual(scratch(self.data, self.report, self.repo, self.game), self.report)
        self.assertFalse(self.report.exists())
        for name in ('APPDATA', 'LOCALAPPDATA', 'OneDrive', 'OneDriveCommercial'):
            with self.subTest(protected=name), self.assertRaises(ValueError):
                scratch(self.data, Path(os.environ[name]) / 'report', self.repo, self.game)
        self.report.mkdir(parents=True)
        with self.assertRaises(ValueError):
            scratch(self.data, self.report, self.repo, self.game)
        self.config(self.game / '~mods')
        with self.assertRaises(ValueError):
            scratch(self.data, self.report.parent / 'fresh', self.repo, self.game)

    def test_refuses_overlaps_and_missing_configuration(self):
        for where in self.game / 'report', self.repo / 'output', self.data / 'output', self.mods / 'test':
            with self.subTest(where=where), self.assertRaises(ValueError):
                scratch(self.data, where, self.repo, self.game)
        with self.assertRaises(ValueError):
            scratch(self.root / 'absent', self.report, self.repo, self.game)

    def test_refuses_redirected_output(self):
        try:
            (self.root / 'reports').symlink_to(self.game, target_is_directory=True)
        except OSError:
            # Unprivileged Windows CI cannot make symlinks. Simulate the
            # ancestor's junction attribute without changing host privileges.
            self.enterContext(patch.object(Path, 'is_junction', create=True,
                                           new=lambda p: p == self.root / 'reports'))
        with self.assertRaises(ValueError):
            scratch(self.data, self.report, self.repo, self.game)

    def test_exclusions_count_mount_case_extension_and_multiplicity(self):
        parent = 'Marvel/Content/Marvel/'
        expected = ['Characters/A/MI_Test']
        rows = [(expected[0] + '.uasset', parent)]
        self.assertEqual(exact_packages(rows, expected), expected)
        for other in ([], rows*2, rows + [('T_Extra.uasset', parent)],
                      [(rows[0][0], 'Marvel_LQ/Content/Marvel/')],
                      [(rows[0][0].lower(), parent)], [('Characters/A/MI_Test.umap', parent)]):
            with self.subTest(rows=other), self.assertRaises(AssertionError):
                exact_packages(other, expected)

    def test_bulk_chunks_belong_to_the_declared_owner_and_no_hidden_data(self):
        from native_asset_case import exact_directory, MOUNT
        stems = ['A/Material', 'B/Texture']
        rows = [((s + ext, MOUNT), i) for i, (s, ext) in enumerate([
            (stems[0], '.uasset'), (stems[1], '.uasset'), (stems[1], '.ubulk'), (stems[1], '.uptnl')])]
        ids = [bytes([owner])*8 + bytes([0, 0, 0, kind])
               for owner, kind in [(1, 1), (2, 1), (2, 2), (2, 3), (9, 6)]]
        bulk = {stems[1]: ['.ubulk', '.uptnl']}
        self.assertEqual(exact_directory(rows, ids, stems, bulk), stems)
        for names, chunks, claims in [(rows, ids, {}), (rows[:-1], ids, bulk),
                                      (rows, ids + [ids[1]], bulk), (rows, ids + [ids[2]], bulk),
                                      (rows, ids[:2] + [ids[0][:8] + ids[2][8:]] + ids[3:], bulk),
                                      (rows, ids[:2] + [ids[3], ids[2], ids[4]], bulk),
                                      (rows[:-1] + [(('Extra.uptnl', MOUNT), 3)], ids, bulk)]:
            with self.subTest(names=names, chunks=chunks, claims=claims), self.assertRaises(AssertionError):
                exact_directory(names, chunks, stems, claims)


if __name__ == '__main__':
    unittest.main()
