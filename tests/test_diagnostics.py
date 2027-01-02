"""Session log header, 30-day retention and interface error logging."""
import datetime
import io
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atelier import diagnostics as D


class LogRetentionTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(prefix='atelier-logs-')
        self.logs = Path(self.dir.name)

    def tearDown(self):
        self.dir.cleanup()

    def make(self, name, age_days):
        path = self.logs / name
        path.write_text('log', encoding='utf-8')
        stamp = time.time() - age_days * 86400
        os.utime(path, (stamp, stamp))
        return path

    def test_removes_only_session_logs_older_than_thirty_days(self):
        old = self.make('2026-11-01_09-00-00.txt', 31)
        recent = self.make('2026-12-20_09-00-00.txt', 11)
        # A long session started more than 30 days ago but written to since then stays.
        long_session = self.make('2026-10-01_09-00-00.txt', 2)
        other = self.make('notes.txt', 90)
        report_dir = self.logs / 'review'
        report_dir.mkdir()
        nested = report_dir / '2026-01-01_00-00-00.txt'
        nested.write_text('report', encoding='utf-8')
        os.utime(nested, (0, 0))

        self.assertEqual(D.prune_logs(self.logs), 1)
        self.assertFalse(old.exists())
        for kept in (recent, long_session, other, nested):
            self.assertTrue(kept.exists(), kept.name)

    def test_missing_folder_is_not_an_error(self):
        self.assertEqual(D.prune_logs(self.logs / 'absent'), 0)

    def test_session_log_name_matches_what_is_pruned(self):
        name = D.session_log_name(datetime.datetime(2026, 12, 31, 8, 5, 9))
        self.assertEqual(name, '2026-12-31_08-05-09.txt')
        self.assertTrue(D._SESSION_LOG.fullmatch(name))


class LogHeaderTest(unittest.TestCase):
    def test_header_names_build_and_system_without_paths(self):
        with tempfile.TemporaryDirectory(prefix='atelier header ') as data:
            version = Path(data) / 'version'
            version.write_text('1.3.0\n', encoding='utf-8')
            header = D.log_header(version, data, datetime.datetime(2026, 12, 31, 8, 0, 0))
        lines = header.splitlines()
        self.assertTrue(all(line.startswith('[atelier] ') for line in lines))
        self.assertIn('[atelier] Atelier 1.3.0 · source', lines[0])
        self.assertIn('Python ', header)
        self.assertIn('Free disk on the data drive: ', header)
        self.assertNotIn(data, header)
        self.assertNotIn(os.path.expanduser('~'), header)

    def test_unreadable_or_odd_version_is_development(self):
        self.assertEqual(D.app_version('/nonexistent/version'), 'development')
        with tempfile.NamedTemporaryFile('w', delete=False, suffix='version') as source:
            source.write('not-a-version')
        try:
            self.assertEqual(D.app_version(source.name), 'development')
        finally:
            os.remove(source.name)

    def test_install_types(self):
        self.assertEqual(D.install_type(False, 'Windows', {}), 'source')
        self.assertEqual(D.install_type(True, 'Windows', {}), 'Windows app')
        self.assertEqual(D.install_type(True, 'Linux', {'APPIMAGE': '/x'}), 'Linux AppImage')
        self.assertEqual(D.install_type(True, 'Linux', {}), 'Linux build')

    def test_game_build_line_never_raises(self):
        out = io.StringIO()
        with patch('sys.stdout', out):
            D.log_game_build(lambda: 3684529)
            D.log_game_build(lambda: -1)
            D.log_game_build(lambda: 1 / 0)
        self.assertEqual(out.getvalue().splitlines(), [
            '[atelier] Game build: 3684529', '[atelier] Game build: not found',
            '[atelier] Game build: unreadable'])


class InterfaceErrorTest(unittest.TestCase):
    def setUp(self):
        D._rate_times.clear()
        D._rate_dropped = 0

    def test_formats_one_error_with_stack(self):
        text = D.format_interface_error({
            'kind': 'error', 'message': 'TypeError: x is undefined', 'source': '/static/app.js:10:4',
            'screen': 'library', 'stack': 'TypeError: x is undefined\n    at f (/static/app.js:10:4)\n',
        })
        self.assertEqual(text.splitlines(), [
            '[interface] error: TypeError: x is undefined (at /static/app.js:10:4 · screen library)',
            '[interface]   TypeError: x is undefined',
            '[interface]       at f (/static/app.js:10:4)',
        ])

    def test_control_characters_cannot_forge_log_lines(self):
        text = D.format_interface_error({'message': 'boom\n[atelier] Atelier 9.9.9\x1b[2J', 'source': 'a\rb'})
        self.assertEqual(len(text.splitlines()), 1)
        self.assertNotIn('\x1b', text)
        for line in D.format_interface_error({'message': 'm', 'stack': 'one\r\n[atelier] two'}).splitlines():
            self.assertTrue(line.startswith('[interface]'))

    def test_long_fields_are_truncated(self):
        text = D.format_interface_error({'message': 'x' * 5000, 'stack': 'y' * 9000})
        self.assertLess(len(text), 1000 + 4000 + 200)
        self.assertIn('…', text)

    def test_repeats_and_invalid_bodies(self):
        self.assertIn('repeated 4 times', D.format_interface_error({'message': 'm', 'count': 4}))
        self.assertNotIn('repeated', D.format_interface_error({'message': 'm', 'count': 'many'}))
        for body in (None, [], 'text', {}, {'message': ''}, {'message': 7}):
            self.assertIsNone(D.format_interface_error(body))

    def test_rate_limit_drops_a_flood_and_says_so(self):
        out = io.StringIO()
        logged = [D.record_interface_error({'message': f'e{i}'}, out, now=100.0)
                  for i in range(D._RATE_LIMIT + 5)]
        self.assertEqual(logged.count(True), D._RATE_LIMIT)
        self.assertTrue(D.record_interface_error({'message': 'later'}, out, now=100.0 + D._RATE_WINDOW + 1))
        self.assertIn('[interface] 5 more errors were not logged', out.getvalue())


if __name__ == '__main__':
    unittest.main()
