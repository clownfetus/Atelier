"""Safety preconditions of the opt-in installed-data checks, with synthetic paths only."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from native_asset_case import exact_packages, scratch


class Safety(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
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


if __name__ == '__main__':
    unittest.main()
