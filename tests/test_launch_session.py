# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Exercise the same network boundary as the source and desktop launchers."""
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import build_opener, HTTPCookieProcessor, Request
from wsgiref.simple_server import WSGIRequestHandler

from dev_session import open_api

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atelier.web import app as web


class Quiet(WSGIRequestHandler):
    def log_message(self, *args):
        pass


class Network(unittest.TestCase):
    def setUp(self):
        def handler(env, start):
            start("200 OK", [("Content-Type", "text/plain")])
            return [b"normal"]

        self.server = web.local_server(handler, Quiet)
        self.session = self.server.session
        self.root = f"http://127.0.0.1:{self.server.server_port}"
        self.client = build_opener(HTTPCookieProcessor(CookieJar()))
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.shutdown)

    def status(self, path, **headers):
        try:
            with self.client.open(Request(self.root + path, headers=headers), timeout=3) as reply:
                return reply.status
        except HTTPError as error:
            error.close()
            return error.code

    def test_unauthorised_clients_and_replay(self):
        for endpoint in ("/api/setup_status", "/api/events", "/api/jobs", "/api/preview"):
            self.assertEqual(self.status(endpoint), 403)
        launch = self.session.launch_path
        self.assertEqual(self.status(launch, **{"Sec-Fetch-Site": "cross-site"}), 403)
        self.assertEqual(self.status(launch + "?ui=abc"), 200)
        self.assertEqual(self.status(launch), 403)
        self.assertEqual(self.status("/api/app_info"), 200)
        for headers in ({"Host": "127.0.0.1:1"}, {"Host": "localhost:bad"},
                        {"Origin": "null"}, {"Sec-Fetch-Site": "same-site"}):
            self.assertEqual(self.status("/api/app_info", **headers), 403)
        self.assertEqual(self.status("/api/app_info", Origin=self.root), 200)
        self.assertEqual(self.status("/api/app_info", Cookie="other=1"), 403)
        self.assertNotEqual(launch, web.LaunchSession().launch_path)

    def test_scratch_client_only_attaches_cookie_to_its_own_api(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "session.json"
            path.write_text(json.dumps(dict(origin=self.root, token=self.session.token)))
            with patch.dict(os.environ, ATELIER_DEV_SESSION=str(path)):
                with open_api(Request(self.root + "/api/jobs"), timeout=3) as result:
                    self.assertEqual(result.read(), b"normal")
                for url in (self.root + "/static/index.html", "http://127.0.0.1:1/api/jobs", "https://example.org/api/jobs"):
                    with self.assertRaises(ValueError):
                        open_api(Request(url), timeout=3)

    def test_private_parent_handshake(self):
        reader, writer = os.pipe()
        with os.fdopen(reader, "rb") as pipe, patch.dict(os.environ, ATELIER_SESSION_FD=str(writer)):
            with patch.object(os, "name", "posix"):
                self.session.notify_parent()
            self.assertNotIn("ATELIER_SESSION_FD", os.environ)
            from linux_appimage_smoke import session_headers
            with patch('linux_appimage_smoke.select.select', return_value=([pipe], [], [])):
                headers = session_headers(pipe, self.server.server_port, previous=False)
                self.assertEqual(self.status("/api/app_info", **headers), 200)
                self.assertEqual(session_headers(pipe, self.server.server_port, previous=True), {})
                with self.assertRaises(RuntimeError):
                    session_headers(pipe, self.server.server_port, previous=False)


if __name__ == "__main__":
    unittest.main()
