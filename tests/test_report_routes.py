"""Report preview routes: build a bundle from real logs and a real project export."""
import atexit
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import quote
from wsgiref.util import setup_testing_defaults
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
data = tempfile.TemporaryDirectory(prefix='atelier-report-routes-')
os.environ['ATELIER_DATA_DIR'] = data.name
from atelier import reports
from atelier.web import routes as R


def cleanup():
    R.shutdown(5)
    data.cleanup()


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
    status, headers = replies[0]
    return status, headers, raw


SYSTEM = {'atelier_version': '1.3.0', 'graphics': ['Test GPU'], 'blender': 'not found'}


class ReportRoutes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        status, _, raw = http('/api/project/create', {'name': 'Report Fixture'})
        assert status == 200, raw
        root = Path(R._c.project_dir('Report Fixture', R.PROJECTS_ROOT))
        (root / 'notes.txt').write_text('fixture', encoding='utf-8')
        logs = Path(data.name) / '_logs'
        logs.mkdir(exist_ok=True)
        log = logs / '2026-12-31_09-00-00.txt'
        log.write_text(f'[atelier] Atelier 1.3.0\nloaded {data.name}{os.sep}assets\n', encoding='utf-8')
        os.utime(log, (time.time(), time.time()))

    def setUp(self):
        patcher = patch.object(reports, 'cached_system_details', lambda *args: dict(SYSTEM))
        patcher.start()
        self.addCleanup(patcher.stop)

    def preview(self, **body):
        status, _, raw = http('/api/report/preview', {'what_happened': 'Export failed', **body})
        return status, json.loads(raw)

    def test_preview_lists_files_and_serves_them_as_sent(self):
        status, manifest = self.preview(log_days=2, projects=['Report Fixture'], context={'screen': 'library'})
        self.assertEqual(status, 200, manifest)
        paths = [f['path'] for f in manifest['files']]
        self.assertEqual(paths, ['logs/2026-12-31_09-00-00.txt', 'projects/Report Fixture.zip', 'report.json'])

        status, headers, raw = http(f"/api/report/bundle/{manifest['id']}/file", query='path=' + quote(paths[0]))
        self.assertEqual(status, 200)
        self.assertIn('text/plain', headers['Content-Type'])
        self.assertIn('loaded <data>', raw.decode())
        self.assertNotIn(data.name, raw.decode())

        status, _, raw = http(f"/api/report/bundle/{manifest['id']}/file", query='path=' + quote(paths[1]))
        entries = [e['path'] for e in json.loads(raw)['entries']]
        self.assertIn('notes.txt', entries)

        report = json.loads(http(f"/api/report/bundle/{manifest['id']}/file", query='path=report.json')[2])
        self.assertEqual(report['system'], SYSTEM)
        self.assertEqual(set(report['facts']['username']),
                         {'length', 'has_spaces', 'has_accents', 'has_non_latin', 'home_folder_length'})

        status, headers, raw = http(f"/api/report/bundle/{manifest['id']}/download")
        self.assertEqual(status, 200)
        self.assertIn('atelier-report.zip', headers['Content-Disposition'])
        with zipfile.ZipFile(io.BytesIO(raw)) as bundle:
            self.assertEqual(sorted(bundle.namelist()), sorted(paths))

    def test_mistakes_get_a_message(self):
        status, reply = self.preview(projects=['No Such Project'])
        self.assertEqual((status, reply['ok']), (400, False))
        self.assertIn('No Such Project', reply['error'])
        status, reply = self.preview(kind='idea', log_days=3)
        self.assertEqual(status, 400)
        status, _, raw = http('/api/report/bundle/not-a-real-bundle-id/file', query='path=report.json')
        self.assertEqual(status, 404)
        self.assertIn('expired', json.loads(raw)['error'])


if __name__ == '__main__':
    unittest.main()
