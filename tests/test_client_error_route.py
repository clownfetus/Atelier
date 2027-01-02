"""The interface error route writes to the session log and accepts no project scope."""
import atexit
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from wsgiref.util import setup_testing_defaults

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
data = tempfile.TemporaryDirectory(prefix='atelier-client-error-')
os.environ['ATELIER_DATA_DIR'] = data.name
from atelier import diagnostics as D
from atelier.web import routes as R


def cleanup():
    R.shutdown(5)
    data.cleanup()


atexit.register(cleanup)


def http(path, payload, content_type='application/json', headers=None):
    env = {}
    setup_testing_defaults(env)
    env.update(PATH_INFO=path, REQUEST_METHOD='POST', CONTENT_TYPE=content_type,
               CONTENT_LENGTH=str(len(payload)), **{'wsgi.input': io.BytesIO(payload)}, **(headers or {}))
    replies = []
    result = R.app(env, lambda status, headers, exc_info=None: replies.append(int(status.split()[0])))
    try:
        body = b''.join(result)
    finally:
        if hasattr(result, 'close'):
            result.close()
    return replies[0], json.loads(body)


class ClientErrorRoute(unittest.TestCase):
    def setUp(self):
        D._rate_times.clear()
        D._rate_dropped = 0

    def test_logs_an_interface_error_even_for_a_missing_project(self):
        err = io.StringIO()
        body = json.dumps({'kind': 'error', 'message': 'TypeError: boom', 'screen': 'library'}).encode()
        with patch('sys.stderr', err):
            status, reply = http('/api/client_error', body,
                                 headers={'HTTP_X_ATELIER_PROJECT': 'no-such-project'})
        self.assertEqual((status, reply), (200, {'ok': True, 'logged': True}))
        self.assertIn('[interface] error: TypeError: boom (screen library)', err.getvalue())

    def test_an_empty_report_is_accepted_but_not_logged(self):
        err = io.StringIO()
        with patch('sys.stderr', err):
            status, reply = http('/api/client_error', b'{}')
        self.assertEqual((status, reply), (200, {'ok': True, 'logged': False}))
        self.assertEqual(err.getvalue(), '')

    def test_other_websites_and_non_json_bodies_are_refused(self):
        body = json.dumps({'message': 'x'}).encode()
        status, _ = http('/api/client_error', body, headers={'HTTP_SEC_FETCH_SITE': 'cross-site'})
        self.assertEqual(status, 403)
        status, _ = http('/api/client_error', b'message=x', content_type='text/plain')
        self.assertEqual(status, 415)


if __name__ == '__main__':
    unittest.main()
