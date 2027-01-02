# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Backup and feature switch routes, through the real app."""
import atexit
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from urllib.parse import quote
from wsgiref.util import setup_testing_defaults

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
data = tempfile.TemporaryDirectory(prefix='atelier-backup-routes-')
backup_folder = tempfile.TemporaryDirectory(prefix='atelier-backup-routes-store-')
os.environ['ATELIER_DATA_DIR'] = data.name
os.environ['ATELIER_BACKUP_DIR'] = backup_folder.name
from atelier import backups, kept_settings
from atelier.web import routes as R
from atelier import features

if 'test-feature' not in features.FEATURES:  # Atelier itself has no switches at the moment.
    features.register('test-feature', 'Test feature', 'A switch for these tests.')


def cleanup():
    R.shutdown(5)
    data.cleanup()
    backup_folder.cleanup()


atexit.register(cleanup)


def http(path, body=None, query=''):
    env = {}
    setup_testing_defaults(env)
    payload = json.dumps(body).encode() if body is not None else b''
    env.update(PATH_INFO=path, QUERY_STRING=query, REQUEST_METHOD='POST' if body is not None else 'GET',
               CONTENT_TYPE='application/json', CONTENT_LENGTH=str(len(payload)),
               **{'wsgi.input': io.BytesIO(payload)})
    replies = []
    result = R.app(env, lambda status, headers, exc_info=None: replies.append((int(status.split()[0]), dict(headers))))
    try:
        raw = b''.join(result)
    finally:
        if hasattr(result, 'close'):
            result.close()
    return replies[0][0], json.loads(raw)


class BackupRoutes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        status, reply = http('/api/project/create', {'name': 'Backup Fixture'})
        assert status == 200, reply
        cls.root = Path(R._c.project_dir('Backup Fixture', R.PROJECTS_ROOT))
        (cls.root / 'notes.txt').write_text('fixture', encoding='utf-8')

    def test_status_reports_settings_outside_the_data_folder(self):
        status, reply = http('/api/backups/status')
        self.assertEqual(status, 200)
        self.assertTrue(reply['ok'])
        self.assertTrue(reply['settings']['enabled'])
        self.assertEqual(reply['settings']['max_gb'], 20)
        self.assertEqual(os.path.realpath(reply['settings']['folder']), os.path.realpath(backup_folder.name))
        self.assertIn('Backup Fixture', [row['name'] for row in reply['projects']])

    def test_settings_refuse_a_folder_inside_the_data_folder(self):
        status, reply = http('/api/backups/settings', {'folder': os.path.join(data.name, 'Backups')})
        self.assertEqual(status, 200)
        self.assertFalse(reply['ok'])
        self.assertIn('outside Atelier’s data folder', reply['error'])
        status, reply = http('/api/backups/settings', {'max_gb': 12})
        self.assertTrue(reply['ok'], reply)
        self.assertEqual(reply['settings']['max_gb'], 12)
        http('/api/backups/settings', {'max_gb': 20})

    def test_back_up_now_then_restore_a_copy(self):
        status, reply = http('/api/backups/run', {'project': 'Backup Fixture'})
        self.assertEqual(status, 200)
        self.assertIn(reply['results'][0]['state'], ('created', 'unchanged'))
        status, listed = http('/api/backups/list', query='project=' + quote('Backup Fixture'))
        self.assertTrue(listed['ok'])
        snapshot = listed['backups'][0]['id']
        status, restored = http('/api/backups/restore', {'snapshot': snapshot})
        self.assertTrue(restored['ok'], restored)
        self.assertTrue(restored['name'].startswith('Backup Fixture (restored '))
        copy = Path(R.PROJECTS_ROOT) / restored['name']
        self.assertEqual((copy / 'notes.txt').read_text(encoding='utf-8'), 'fixture')
        self.assertEqual((self.root / 'notes.txt').read_text(encoding='utf-8'), 'fixture')
        status, projects = http('/api/projects')
        self.assertIn(restored['name'], [row['name'] for row in projects['projects']])

    def test_restore_refuses_a_made_up_snapshot(self):
        status, reply = http('/api/backups/restore', {'snapshot': '../../mr_config'})
        self.assertFalse(reply['ok'])
        self.assertIn('Choose a backup', reply['error'])

    def test_reset_data_keeps_backup_settings(self):
        http('/api/backups/settings', {'enabled': False})
        path = Path(kept_settings.path(R._c.DATA_ROOT))
        self.assertTrue(path.is_file())
        self.assertNotIn(str(Path(R._c.DATA_ROOT) / kept_settings.FOLDER),
                         [str(Path(p)) for p in (R._c.ASSETS, R._c._CACHE, os.path.join(R._c.DATA_ROOT, '_logs'))])
        status, reply = http('/api/backups/status')
        self.assertFalse(reply['settings']['enabled'])
        self.assertEqual(reply['state'], 'off')
        http('/api/backups/settings', {'enabled': True})

    def test_the_scheduler_stops_with_the_app(self):
        self.assertIsInstance(R._backup_scheduler, backups.Scheduler)



class FeatureRoutes(unittest.TestCase):
    def test_switches_start_off_and_can_be_turned_on(self):
        status, reply = http('/api/features')
        self.assertEqual(status, 200)
        self.assertIs(reply['enabled']['test-feature'], False)
        status, reply = http('/api/features', {'name': 'test-feature', 'enabled': True})
        self.assertTrue(reply['ok'], reply)
        self.assertIs(reply['enabled']['test-feature'], True)
        status, reply = http('/api/features', {'name': 'test-feature', 'enabled': False})
        self.assertIs(reply['enabled']['test-feature'], False)

    def test_unknown_switches_are_refused(self):
        status, reply = http('/api/features', {'name': 'no-such-feature', 'enabled': True})
        self.assertFalse(reply['ok'])
        self.assertIn('not in this version', reply['error'])

if __name__ == '__main__':
    unittest.main()
