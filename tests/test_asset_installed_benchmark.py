# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Synthetic inputs only. Exercise the installed benchmark without an installation."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import benchmark_asset_installed as driver
from fake_paks import serialize_dir_index, write


class InstalledDriver(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.data, self.report = root / 'scratch', root / 'report'
        self.mods = self.data / 'test-mods'
        self.mods.mkdir(parents=True)
        game = root / 'Paks'
        game.mkdir()
        mapping = self.data / 'fixture.usmap'
        mapping.write_bytes(b'test')
        self.settings = self.data / 'mr_config.json'
        self.options = dict(mods_folder=str(self.mods), paks=str(game), usmap=str(mapping))
        self.settings.write_text(json.dumps(self.options), 'utf-8')
        self.enterContext(patch.dict(os.environ, ATELIER_DATA_DIR=str(self.data),
            APPDATA=str(root / "protected-roaming"), LOCALAPPDATA=str(root / "protected-local"),
            OneDrive=str(root / "protected-cloud"), OneDriveCommercial=str(root / "protected-business")))
        directory = serialize_dir_index([(driver.EMMA.source + '.uasset', 0)],
                                        mount='../../../Marvel/Content/Marvel')
        write(str(game / 'sample.utoc'), directory, entries=1)

    def test_checkout_under_test_wins_over_the_checkout_containing_the_driver(self):
        root = self.data.parent / 'alternate'
        (root / 'atelier').mkdir(parents=True)
        (root / 'atelier/__init__.py').write_text('MARKER = 275', 'utf-8')
        # Simulate calling an absolute driver path with a different cwd.
        program = """
import runpy, sys
driver = runpy.run_path(sys.argv[1])
assert 'atelier' not in sys.modules
import atelier
assert atelier.MARKER == 275
assert driver['native'].REPO == driver['Path'].cwd()
"""
        subprocess.run([sys.executable, '-B', '-c', program, driver.__file__], cwd=root, check=True)

    def test_preflight_requires_an_explicit_installation_and_empty_scratch(self):
        driver.preflight(self.report)
        with self.assertRaises(ValueError):
            driver.preflight(self.data.parent / 'protected-local' / 'report')
        for key in ('paks', 'mods_folder'):
            self.settings.write_text(json.dumps({**self.options, key: ''}), 'utf-8')
            with self.subTest(key=key), self.assertRaises(ValueError):
                driver.preflight(self.report)
        self.settings.write_text(json.dumps(self.options), 'utf-8')
        for child in ('_cache', 'assets/projects', 'test-mods'):
            directory = self.data / child
            directory.mkdir(parents=True, exist_ok=True)
            sentinel = directory / 'old'
            sentinel.write_bytes(b'existing')
            with self.subTest(child=child), self.assertRaises(ValueError):
                driver.preflight(self.report)
            self.assertEqual(sentinel.read_bytes(), b'existing')
            sentinel.unlink()
        self.assertFalse(self.report.exists())

    def test_requests_use_pinned_scratch_project_and_real_cancellation(self):
        driver.preflight(self.report)
        from atelier import asset_evidence, config, index, jobs
        from atelier.asset_records import Snapshot
        from atelier.handlers import asset_labels, form_coverage, material_pairing
        from atelier.web import routes

        pair = driver.EMMA
        self.assertIsNone(index._INDEX)
        self.enterContext(patch.object(asset_labels, 'get_labels', return_value={}))
        self.enterContext(patch.object(index, 'warm_views'))
        self.enterContext(patch.object(routes, 'browse_dispatch',
                                       return_value=[{'game_rel': pair.source}]))

        def read(path, *, cache_only=False):
            if not cache_only:
                target = Path(config.project_base(path) + '.json')
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text('{}', 'utf-8')
            return {'colors': [{'name': 'BaseTint', 'rgba': [0, 0, 0, 1]}]}

        def coverage(skin):
            jobs.progress('Checking Gameplay surfaces…', 0, 2)
            self.assertEqual(skin, pair.skin)
            self.assertTrue(Path(config.project_base(pair.source) + '.json').is_file())
            return dict(ok=True, covered=[pair.source], partial=[], unmatched=[],
                        rows=[dict(gameplay=[dict(gameRel=pair.source)], lobby=[dict(gameRel=pair.target)],
                                   status='separate', pair_decision=dict(action='allow', target=pair.target))])

        review = dict(ok=True, target=pair.target, review_id='private ticket', action='allow')
        self.enterContext(patch.object(routes, 'read_material', read))
        self.enterContext(patch.object(form_coverage, 'coverage', coverage))
        self.enterContext(patch.object(material_pairing, 'review', return_value=review))
        self.enterContext(patch.object(asset_evidence, 'snapshot', side_effect=lambda skin, forms, generation:
                                       Snapshot(generation, skin, forms, (), (), (), 'complete')))
        driver.trial(self.report, 1, 2, time.perf_counter_ns())
        record = (self.report / 'results.json').read_text('utf-8')
        self.assertNotIn('private ticket', record)
        self.assertNotIn(str(self.data), record)
        data = json.loads(record)
        self.assertTrue(data['ok'])
        self.assertEqual(data['cancel_state'], 'cancelled')
        self.assertTrue(data['project_unchanged'])
        self.assertTrue(data['diagnostic'])
        self.assertEqual(data['phases']['startup']['counts']['directories'], 0)
        self.assertFalse(data['startup_or_search_scan'])
        self.assertTrue(all(data['reuse'].values()))
        self.assertEqual(data['phases']['evidence_warm']['counts']['builds'], 0)
        for phase in ('search', 'inspect', 'editor', 'coverage', 'draft'):
            self.assertEqual(len(data['phases'][phase + '_warm']['ms']), 2)
        self.assertEqual(list(self.mods.iterdir()), [])

    def test_comparison_pools_samples_checks_inputs_and_keeps_the_original_budget(self):
        def run(trial, candidate):
            times = {'library': [500 + 101 * candidate], 'editor_warm': [2000 + 199 * candidate] * 20,
                     'inspect_warm': [30] * 20}
            return dict(ok=True, trial=trial, candidate=candidate, diagnostic=False, installed={'files': 123},
                        process_to_library_ms=1400 + trial, tools={}, runtime='synthetic', driver='synthetic',
                        memory={'peak_tree_bytes': 834}, cache_bytes={'warm': {'total': 23, 'evidence': 5}},
                        cancel_state='cancelled', project_unchanged=True, startup_or_search_scan=False,
                        source_sha=('f' * 40 if candidate else driver._BASELINE),
                        phases={k: {'ms': v, 'counts': {'unpack_calls': 1}} for k, v in times.items()})

        records = [run(n, candidate) for candidate in (False, True) for n in range(1, 4)]
        result = driver.compare(records)
        self.assertEqual(result['baseline']['library']['n'], 3)
        self.assertEqual(result['baseline']['process_to_library']['median'], 1402)
        self.assertEqual(result['baseline']['peak_tree_bytes']['max'], 834)
        self.assertEqual(result['counts']['candidate']['editor_warm']['unpack_calls'], 3)
        self.assertEqual(result['candidate']['editor_warm']['n'], 60)
        self.assertTrue(result['budgets']['editor_warm']['within'])
        self.assertFalse(result['budgets']['library']['within'])
        truncated = deepcopy(records)
        truncated[0]['phases']['editor_warm']['ms'].pop()
        with self.assertRaises(ValueError):
            driver.compare(truncated)
        for change in (dict(installed={}), dict(trial=1), dict(diagnostic=True), dict(ok=False),
                       dict(runtime='changed'), dict(driver='changed')):
            bad = deepcopy(records)
            bad[-1].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                driver.compare(bad)


if __name__ == '__main__':
    unittest.main()
