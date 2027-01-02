# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Feature switches: off by default, kept through Reset data, one registry."""
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from atelier import features, kept_settings  # noqa: E402


class FeatureSwitches(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='atelier-features-')
        self.addCleanup(self.temp.cleanup)
        self.data = self.temp.name

    def test_every_switch_is_off_in_normal_atelier(self):
        self.assertIn('report-screenshots-annotate', features.FEATURES)
        for row in features.states(self.data):
            self.assertFalse(row['default'], row['name'])
            self.assertFalse(row['enabled'], row['name'])
            self.assertTrue(row['title'] and row['description'])

    def test_turning_a_switch_on_is_kept_in_the_settings_reset_leaves(self):
        features.set_enabled('report-screenshots-annotate', True, self.data)
        self.assertTrue(features.enabled('report-screenshots-annotate', self.data))
        stored = json.loads(Path(kept_settings.path(self.data)).read_text(encoding='utf-8'))
        self.assertEqual(stored['features'], {'report-screenshots-annotate': True})
        self.assertEqual(Path(kept_settings.path(self.data)).parent.name, '_preferences')
        features.set_enabled('report-screenshots-annotate', False, self.data)
        self.assertFalse(features.enabled('report-screenshots-annotate', self.data))

    def test_backup_settings_and_switches_share_the_file_without_clobbering(self):
        kept_settings.write(self.data, 'backups', {'max_gb': 9})
        features.set_enabled('report-screenshots-annotate', True, self.data)
        self.assertEqual(kept_settings.read(self.data, 'backups'), {'max_gb': 9})

    def test_unknown_names_and_values_are_refused(self):
        with self.assertRaises(KeyError):
            features.set_enabled('not-a-feature', True, self.data)
        with self.assertRaises(ValueError):
            features.set_enabled('report-screenshots-annotate', 'yes', self.data)
        self.assertFalse(features.enabled('not-a-feature', self.data))
        kept_settings.write(self.data, 'features', {'retired-feature': True, 'report-screenshots-annotate': 'on'})
        self.assertEqual([row['enabled'] for row in features.states(self.data)], [False] * len(features.FEATURES))

    def test_an_experimental_build_can_default_its_own_feature_on(self):
        defaults = ('report-screenshots-annotate',)
        self.assertTrue(features.enabled('report-screenshots-annotate', self.data, defaults))
        features.set_enabled('report-screenshots-annotate', False, self.data)
        self.assertFalse(features.enabled('report-screenshots-annotate', self.data, defaults))

    def test_registration_checks_names(self):
        for bad in ('Has Spaces', 'UPPER', 'trailing-', ''):
            with self.assertRaises(ValueError):
                features.register(bad, 'Title', 'Description')
        with self.assertRaises(ValueError):
            features.register('report-screenshots-annotate', 'Again', 'Duplicate')

    def test_interface_helper_and_settings_group_are_wired(self):
        html = (ROOT / 'gui/index.html').read_text(encoding='utf-8')
        head = html.split('</head>', 1)[0]
        self.assertIn('<script src="/static/features.js"></script>', head)
        self.assertIn('id="features-list"', html)
        script = (ROOT / 'gui/features.js').read_text(encoding='utf-8')
        self.assertRegex(script, r"window\.atelierFeature = name => startup\[name\] === true")
        self.assertTrue(re.search(r"fetch\('/api/features'", script))


if __name__ == '__main__':
    unittest.main()
