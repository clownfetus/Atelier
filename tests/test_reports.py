"""Problem report bundles: names and home folders removed, limits, and exactly what is sent.

Every name and path here is invented.
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atelier import reports as R

WIN_HOME = 'C:\\Users\\Alex Example'
WIN = dict(home=WIN_HOME, username='Alex Example', hostname='DESKTOP-TEST01',
           data_root=WIN_HOME + '\\AppData\\Local\\Atelier')


class RedactorTest(unittest.TestCase):
    def test_windows_home_in_every_spelling(self):
        clean = R.Redactor(**WIN)
        samples = {
            'C:\\Users\\Alex Example\\Desktop\\mod.pak': '<home>\\Desktop\\mod.pak',
            'c:/users/alex example/Desktop': '<home>/Desktop',
            '"C:\\\\Users\\\\Alex Example\\\\Downloads"': '"<home>\\\\Downloads"',
            'file:///C:/Users/Alex%20Example/a.png': 'file:///<home>/a.png',
            'C:\\Users\\Alex Example\\AppData\\Local\\Atelier\\_cache\\x': '<data>\\_cache\\x',
        }
        for raw, expected in samples.items():
            self.assertEqual(clean(raw), expected, raw)

    def test_username_and_computer_elsewhere(self):
        clean = R.Redactor(**WIN)
        text = clean('D:\\Games\\Users\\Alex Example\\x  owner=alex example  host DESKTOP-TEST01 ok')
        self.assertNotIn('Alex', text)
        self.assertNotIn('TEST01', text)
        self.assertIn('<computer>', text)
        self.assertEqual(clean('C:\\PROGRA~1\\ALEXEX~1\\file'), 'C:\\PROGRA~1\\<user>\\file')

    def test_linux_and_wine_paths(self):
        clean = R.Redactor(home='/home/samplename', username='samplename', hostname='box')
        self.assertEqual(clean('/home/samplename/.local/x'), '<home>/.local/x')
        self.assertEqual(clean('Z:\\home\\samplename\\x'), '<home>\\x')
        self.assertEqual(clean('/mnt/data/samplename/mods'), '/mnt/data/<user>/mods')
        # A host name under four letters would match ordinary words, so it is left alone.
        self.assertEqual(clean('box of tools'), 'box of tools')

    def test_short_usernames_only_in_profile_paths(self):
        clean = R.Redactor(home='C:\\Users\\al', username='al', hostname='')
        self.assertEqual(clean('D:\\Users\\al\\x final total'), 'D:\\Users\\<user>\\x final total')
        self.assertEqual(clean('C:\\Users\\al\\x'), '<home>\\x')

    def test_keys_are_removed(self):
        key = 'ab' * 32
        clean = R.Redactor(home='/home/x1y2', username='x1y2', hostname='', secrets_=[key])
        self.assertEqual(clean(f'key {key} and 0x{"CD" * 32}'), 'key <removed> and <removed key>')

    def test_username_facts(self):
        facts = R.username_facts('José María', 'C:\\Users\\José María')
        self.assertEqual(facts, {'length': 10, 'has_spaces': True, 'has_accents': True,
                                 'has_non_latin': False, 'home_folder_length': 19})
        self.assertTrue(R.username_facts('Ηλίας', '/home/x')['has_non_latin'])
        self.assertEqual(R.path_facts(['a' * 10, 'b' * 270, None]),
                         {'longest_path_length': 270, 'paths_over_260': 1})


class RequestTest(unittest.TestCase):
    def test_validation(self):
        ok = R.clean_request({'what_happened': '  Export failed ', 'log_days': 3, 'projects': ['A', 'A']})
        self.assertEqual((ok['kind'], ok['what_happened'], ok['projects']), ('problem', 'Export failed', ['A']))
        for body, message in [
            (None, 'empty'), ({'what_happened': ''}, 'Say what happened'),
            ({'kind': 'idea', 'what_happened': ''}, 'Describe your idea'),
            ({'kind': 'spam', 'what_happened': 'x'}, 'Unknown'),
            ({'what_happened': 'x', 'log_days': 31}, '0 and 30'),
            ({'what_happened': 'x', 'log_days': True}, '0 and 30'),
            ({'what_happened': 'x', 'projects': 'A'}, 'list'),
            ({'kind': 'idea', 'what_happened': 'x', 'log_days': 1}, "Ideas don't"),
        ]:
            with self.assertRaisesRegex(ValueError, message):
                R.clean_request(body)


class BundleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='atelier-report-')
        self.root = Path(self.tmp.name)
        self.logs = self.root / '_logs'
        self.logs.mkdir()
        now = time.time()
        for name, age, text in [('2026-12-30_10-00-00.txt', 1, 'opened C:\\Users\\Alex Example\\mods\n'),
                                ('2026-12-01_10-00-00.txt', 29, 'old session\n'),
                                ('notes.txt', 0, 'not a session log\n')]:
            path = self.logs / name
            path.write_text(text, encoding='utf-8', newline='\n')
            os.utime(path, (now - age * 86400, now - age * 86400))
        self.project_zip = self.root / 'export.zip'
        with zipfile.ZipFile(self.project_zip, 'w') as z:
            z.writestr('project.json', '{}')
            z.writestr('sub/mr_config.json', '{"aes": "secret"}')
        self.out = self.root / 'bundles'

    def tearDown(self):
        self.tmp.cleanup()

    def build(self, **request):
        body = {'what_happened': 'Export failed in C:\\Users\\Alex Example\\x', **request}
        return R.build_bundle(self.out, R.clean_request(body), system={'atelier_version': '1.3.0'},
                              redactor=R.Redactor(**WIN), logs_dir=self.logs,
                              project_archive=lambda name: str(self.project_zip),
                              facts={'username': {'length': 12}})

    def test_bundle_holds_exactly_the_previewed_files(self):
        manifest = self.build(log_days=3, projects=['My Mod'], name='Tester',
                              context={'screen': 'library', 'error': 'boom', 'job': 'export'})
        paths = [f['path'] for f in manifest['files']]
        self.assertEqual(paths, ['logs/2026-12-30_10-00-00.txt', 'projects/My Mod.zip', 'report.json'])
        self.assertFalse(manifest['over_limit'])
        zip_path, _ = R.bundle_path(self.out, manifest['id'])
        with zipfile.ZipFile(zip_path) as z:
            self.assertEqual(sorted(z.namelist()), sorted(paths))
            for rel in paths:
                file_path, _entry = R.bundle_path(self.out, manifest['id'], rel)
                self.assertEqual(z.read(rel), Path(file_path).read_bytes(), rel)
            log = z.read(paths[0]).decode()
            report = json.loads(z.read('report.json'))
            with zipfile.ZipFile(z.open('projects/My Mod.zip')) as project:
                self.assertEqual(project.namelist(), ['project.json'])
        self.assertEqual(log, 'opened <home>\\mods\n')
        self.assertEqual(report['what_happened'], 'Export failed in <home>\\x')
        self.assertEqual(report['attachments'], {'log_days': 3, 'logs': ['2026-12-30_10-00-00.txt'],
                                                 'projects': ['My Mod'], 'screenshots': []})
        self.assertEqual(report['context'], {'screen': 'library', 'error': 'boom', 'job': 'export'})
        self.assertNotIn('Alex', json.dumps(report))

    def test_nothing_is_attached_unless_asked(self):
        manifest = self.build()
        self.assertEqual([f['path'] for f in manifest['files']], ['report.json'])

    def test_wider_log_window_and_long_logs(self):
        self.assertEqual(len(self.build(log_days=30)['files']), 3)
        big = self.logs / '2026-12-31_10-00-00.txt'
        big.write_bytes(b'H' * 100 + b'x' * (R.MAX_LOG_BYTES * 2) + b'END')
        name, text = R.recent_logs(self.logs, 1)[-1]
        self.assertEqual(name, big.name)
        self.assertTrue(text.startswith('H' * 100) and text.endswith('END'))
        self.assertIn('bytes left out of the middle', text)
        self.assertLess(len(text), R.MAX_LOG_BYTES + 200)

    def test_bad_bundle_references_are_refused(self):
        manifest = self.build()
        for bundle_id, rel in [('../etc', None), ('x' * 20, None), (manifest['id'], '../manifest.json'),
                               (manifest['id'], 'logs/other.txt')]:
            with self.assertRaises(ValueError):
                R.bundle_path(self.out, bundle_id, rel)

    def test_stale_bundles_are_pruned(self):
        first = self.build()['id']
        old = time.time() - 2 * 3600
        os.utime(self.out / first, (old, old))
        self.build()
        self.assertFalse((self.out / first).exists())


if __name__ == '__main__':
    unittest.main()
