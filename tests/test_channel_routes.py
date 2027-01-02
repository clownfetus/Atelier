# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Experimental build routes through the real app: channel info, copying projects in and back."""
import atexit
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from wsgiref.util import setup_testing_defaults

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
data = tempfile.TemporaryDirectory(prefix='atelier-channel-routes-')
normal = tempfile.TemporaryDirectory(prefix='atelier-channel-routes-normal-')
store = tempfile.TemporaryDirectory(prefix='atelier-channel-routes-backups-')
os.environ.update(ATELIER_DATA_DIR=data.name, ATELIER_NORMAL_DATA_DIR=normal.name,
                  ATELIER_BACKUP_DIR=store.name, ATELIER_CHANNEL='experimental',
                  ATELIER_EXPERIMENT_IDEA='Bigger brushes', ATELIER_EXPERIMENT_BUILT='2020-01-01T00:00:00Z')
from atelier import backups
from atelier.web import routes as R
from atelier import features

if 'test-feature' not in features.FEATURES:  # Atelier itself has no switches at the moment.
    features.register('test-feature', 'Test feature', 'A switch for these tests.')


def cleanup():
    R.shutdown(5)
    for folder in (data, normal, store):
        folder.cleanup()


atexit.register(cleanup)


def http(path, body=None):
    env = {}
    setup_testing_defaults(env)
    payload = json.dumps(body).encode() if body is not None else b''
    env.update(PATH_INFO=path, REQUEST_METHOD='POST' if body is not None else 'GET',
               CONTENT_TYPE='application/json', CONTENT_LENGTH=str(len(payload)),
               **{'wsgi.input': io.BytesIO(payload)})
    replies = []
    result = R.app(env, lambda status, headers, exc_info=None: replies.append(int(status.split()[0])))
    try:
        raw = b''.join(result)
    finally:
        if hasattr(result, 'close'):
            result.close()
    return replies[0], json.loads(raw)


class ChannelRoutes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.normal_projects = Path(normal.name) / 'assets' / 'projects'
        (cls.normal_projects / 'Shared' / 'Characters').mkdir(parents=True)
        (cls.normal_projects / 'Shared' / 'Characters' / 'a.txt').write_text('normal', encoding='utf-8')

    def test_channel_describes_the_experiment_and_its_expiry(self):
        status, info = http('/api/channel')
        self.assertEqual(status, 200)
        self.assertEqual((info['channel'], info['title'], info['idea']), ('experimental', 'Atelier Experimental', 'Bigger brushes'))
        self.assertTrue(info['expired'])
        self.assertEqual(info['expires'], '2020-01-31T00:00:00Z')
        self.assertIn('Shared', info['normal_projects'])
        self.assertTrue(info['launch'])

    def test_copy_in_backs_up_the_copy_and_copy_back_never_overwrites(self):
        status, reply = http('/api/channel/copy_in', {'names': ['Shared']})
        self.assertTrue(reply['ok'], reply)
        copied = reply['results'][0]['copied_as']
        self.assertEqual((Path(R.PROJECTS_ROOT) / copied / 'Characters' / 'a.txt').read_text(encoding='utf-8'), 'normal')
        self.assertEqual([row['reason'] for row in backups.service().list(copied)], ['before-experiment'])
        (Path(R.PROJECTS_ROOT) / copied / 'Characters' / 'a.txt').write_text('experimental', encoding='utf-8')
        status, reply = http('/api/channel/copy_back', {'names': [copied]})
        self.assertTrue(reply['ok'], reply)
        self.assertEqual(reply['results'][0]['copied_as'], copied + ' (from experiment)')
        self.assertEqual((self.normal_projects / 'Shared' / 'Characters' / 'a.txt').read_text(encoding='utf-8'), 'normal')
        self.assertEqual([row['reason'] for row in backups.service().list(copied)], ['before-copy-back', 'before-experiment'])

    def test_features_default_from_the_channel(self):
        status, reply = http('/api/features')
        self.assertTrue(reply['ok'])
        self.assertIn('test-feature', reply['enabled'])


if __name__ == '__main__':
    unittest.main()
