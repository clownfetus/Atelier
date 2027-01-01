# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Publishing binds the exact commit, platform reports and signed payload digests."""
import base64
from contextlib import redirect_stderr
import copy
import io
import json
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts'))
from atelier import update_protocol as P
import assemble_release as A
import prepare_release as R
import verify_update_results as V
import release_check_scope as S
import toolchain as TC
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


class ReleasePlanning(unittest.TestCase):
    def test_browser_scope_broadens_for_other_components_and_unknown_layouts(self):
        self.assertEqual(S.browser_mode(['gui/viewport.js'], lambda _: '', lambda _: ''), 'full')
        self.assertEqual(S.browser_mode(['atelier/handlers/mesh.py'], lambda _: '', lambda _: ''), 'full')
        self.assertEqual(S.browser_mode(['gui/app.js'], lambda _: 'unknown', lambda _: 'unknown'), 'full')
        self.assertEqual(S.browser_mode([], lambda _: '', lambda _: ''), 'full')
        self.assertEqual(S.browser_mode(['atelier/updates.py', 'scripts/build.py'], lambda _: '', lambda _: ''), 'full')
        self.assertEqual(S.browser_mode(['atelier/updates.py'], lambda _: '', lambda _: ''), 'updates')

    def test_updater_routes_do_not_hide_changes_to_other_api_functions(self):
        old = 'value = 1\n\ndef save():\n    return value\n'
        new = old + '\nfrom atelier import updates\n_updater = updates.UpdateClient()\ndef api_update_ready():\n    return True\n'
        self.assertEqual(S.routes_without_updates(old), S.routes_without_updates(new))
        self.assertNotEqual(S.routes_without_updates(old), S.routes_without_updates(new.replace('value = 1', 'value = 2')))
        self.assertNotEqual(S.routes_without_updates(old), S.routes_without_updates(old + '\ndef api_update_mesh():\n    return True\n'))

    def test_shared_interface_changes_outside_update_region_require_full_coverage(self):
        base = '// ── update check\nold\n// ── project picker\nshared\n// ── initial load\ninit\n// ── Shader Studio\n'
        new = base.replace('old', 'new')
        self.assertEqual(S.browser_mode(['gui/app.js'], lambda _: base, lambda _: new), 'updates')
        self.assertEqual(S.browser_mode(['gui/app.js'], lambda _: base, lambda _: new.replace('shared', 'changed')), 'full')
        self.assertEqual(S.browser_mode(['gui/app.js'], lambda _: base, lambda _: new.replace('\ninit\n', '\nnewStartupFeature();\n')), 'full')

    def previous(self):
        return {'tag_name': '1.1.3', 'assets': [
            {'name': name, 'size': 123, 'digest': 'sha256:' + 'a' * 64,
             'browser_download_url': 'https://github.com/clownfetus/Atelier/releases/download/1.1.3/' + name}
            for name in ['AtelierSetup.exe', 'Atelier-1.1.3-x86_64.AppImage']]}

    def test_any_update_uses_latest_release_as_its_upgrade_baseline(self):
        with patch.object(R, 'git', side_effect=['b' * 40, 'gui/app.js\natelier/catalogue.py']), \
             patch.object(R, 'native_cache_key', return_value='stable-native-key'):
            context, inputs = R.prepare('1.1.4', self.previous())
        self.assertEqual(context['previous_version'], '1.1.3')
        self.assertFalse(context['full_checks'])
        self.assertIn('/1.1.3/AtelierSetup.exe', inputs['previous_windows_url'])
        self.assertEqual(inputs['previous_linux_sha256'], 'a' * 64)

    def test_dependency_installer_and_export_changes_require_full_checks(self):
        for name in ['packaging/Atelier.iss', 'packaging/Atelier.spec', 'requirements.txt', 'native/a.cs',
                     'atelier/handlers/texture.py', 'atelier/update_protocol.py', 'packaging/linux/build_appimage.sh']:
            self.assertTrue(R.needs_full_checks([name]), name)
        self.assertTrue(R.needs_full_checks([]), 'Unknown comparison must fail closed.')
        self.assertFalse(R.needs_full_checks(['gui/style.css', 'atelier/catalogue.py']))

    def test_same_or_lower_version_is_refused_before_building(self):
        for number in ['1.1.3', '1.1.2', '0.9.9']:
            with self.subTest(number=number), self.assertRaisesRegex(ValueError, 'higher'):
                R.prepare(number, self.previous())

    def test_native_reuse_depends_on_native_sources_and_recipes(self):
        self.assertTrue(R.can_reuse_native(['gui/app.js', 'atelier/catalogue.py']))
        for name in ['native/AtelierNative/Program.cs', 'toolchain/tools.lock.json',
                     'scripts/toolchain.py', 'scripts/package_audio_tool_licences.py', 'requirements-build.txt']:
            self.assertFalse(R.can_reuse_native([name]), name)
        self.assertFalse(R.can_reuse_native([]))

    def test_generated_changelog_retains_skipped_releases_and_authored_corrections(self):
        current = '# Changelog\n\n## 1.1.3\n\nCorrected original notes\n'
        previous = '# Changelog\n\n## 1.1.4\n\nIn-app updates\n\n## 1.1.3\n\nOriginal notes\n'
        merged = R.merge_changelog_history(current, previous)
        self.assertIn('## 1.1.4', merged)
        self.assertIn('Corrected original notes', merged)
        self.assertNotIn('\nOriginal notes', merged)
        self.assertLess(merged.index('1.1.4'), merged.index('1.1.3'))

    def test_release_notes_use_merge_titles_and_omit_rehearsal_markers(self):
        log = ('oldtree\x1fMerge pull request #34\x1fAlready released\x1e\n'
               'newtree\x1fMerge pull request #35\x1fIn-app updates\n\nDetails\x1e\n'
               'othertree\x1fFix restart [verify release]\x1f\x1e\n'
               'metatree\x1fdocs: record Atelier 1.1.4 release in changelog [skip ci]\x1f\x1e\n')
        self.assertEqual(R.release_summaries(log, 'oldtree'), ['In-app updates', 'Fix restart'])

    def test_missing_published_asset_digest_is_refused(self):
        previous = self.previous()
        previous['assets'][0]['digest'] = None
        with patch.object(R, 'git', side_effect=['b' * 40, 'gui/app.js']):
            with self.assertRaises((ValueError, AttributeError)):
                R.prepare('1.1.4', previous)


class CorrespondingSources(unittest.TestCase):
    def test_git_source_archive_uses_the_exact_pin_and_excludes_unused_resources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'upstream'
            source.mkdir()
            for name, content in [('Logic/Engine.cs', 'original code'), ('LICENSE', 'licence'),
                                  ('vendor/voices.wav', 'unused recording')]:
                path = source / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding='utf-8')
            subprocess.run(['git', 'init', '-q', str(source)], check=True)
            subprocess.run(['git', '-C', str(source), 'add', '.'], check=True)
            git_commit = ['git', '-C', str(source), '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                          'commit', '-qm']
            subprocess.run([*git_commit, 'original'], check=True)
            commit = subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip()
            (source / 'Logic/Engine.cs').write_text('new revision', encoding='utf-8')
            subprocess.run(['git', '-C', str(source), 'add', '.'], check=True)
            subprocess.run([*git_commit, 'later revision'], check=True)
            lock = {'sources': {'upstream': {'repo': source.as_posix(), 'commit': commit}},
                    'tools': [{'name': 'companion', 'source_archives': [
                        {'name': 'companion-source.zip', 'git_source': 'upstream', 'paths': ['LICENSE', 'Logic']},
                    ]}]}
            with patch.object(TC, 'CACHE', root / 'toolchain'):
                (archive_path, release_path), = TC.corresponding_sources(lock)
            self.assertEqual(release_path, 'Atelier-source/third_party/companion/companion-source.zip')
            with zipfile.ZipFile(archive_path) as archive:
                self.assertEqual(sorted(name for name in archive.namelist() if not name.endswith('/')),
                                 ['companion-source/LICENSE', 'companion-source/Logic/Engine.cs'])
                self.assertEqual(archive.read('companion-source/Logic/Engine.cs'), b'original code')


class Assembly(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='atelier-release-pipeline-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'source'
        self.root.mkdir()
        self.artifacts = Path(self.temp.name) / 'artifacts'
        self.output = Path(self.temp.name) / 'release'
        self.private = Ed25519PrivateKey.generate()
        self.secret = base64.b64encode(self.private.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())).decode()
        public = self.private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        import hashlib
        self.key_id = hashlib.sha256(public).hexdigest()[:16]
        self.keys = {self.key_id: base64.b64encode(public).decode()}
        self.write(self.root / 'update_keys.json', self.keys)
        self.write(self.root / 'version', b'1.1.3\n')
        self.write(self.root / 'CHANGELOG.md', b'# Changelog\n\n## 1.1.3\n\nPrevious release\n')
        self.external_source = self.root.parent / 'decoder-source.tar.gz'
        self.write(self.external_source, b'corresponding source fixture')
        self.channel_tool = {'name': 'retoc', 'version': '4.3.0', 'probe': {'args': ['--help'], 'expect': ['pack']},
                             'assets': {'windows': {'url': 'https://example.invalid/retoc.exe',
                                                    'to': 'retoc/retoc.exe', 'sha256': 'c' * 64}}}
        self.write(self.root / 'toolchain/tools.lock.json', {'tools': [self.channel_tool | {'updatable': True},
                   {'name': 'decoder', 'source_archives': [
            {'name': self.external_source.name, 'url': self.external_source.as_uri(),
             'sha256': P.digest(self.external_source)}]}]})
        subprocess.run(['git', 'init', '-q', str(self.root)], check=True, capture_output=True)
        subprocess.run(['git', 'add', '.'], cwd=self.root, check=True, capture_output=True)
        subprocess.run(['git', '-c', 'user.name=Update tests', '-c', 'user.email=tests@example.invalid',
                        'commit', '-qm', 'Original source'], cwd=self.root, check=True, capture_output=True)
        self.commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=self.root, text=True).strip()
        self.write(self.root / 'version', b'1.1.4\n')
        self.write(self.root / 'CHANGELOG.md', b'# Changelog\n\n## 1.1.4\n\n- Fixture improvement\n')
        self.write(self.root / '_release/inputs.json', {'previous_windows_sha256': 'd' * 64, 'previous_linux_sha256': 'e' * 64})
        self.context = {'version': '1.1.4', 'source_commit': self.commit, 'full_checks': False,
                        'browser_mode': 'full', 'changed': ['gui/app.js']}
        self.windows = self.artifacts / 'release-windows'
        payload = Path(self.temp.name) / 'payload'
        self.write(payload / 'Atelier.exe', b'new executable')
        self.write(payload / '_internal/version', b'1.1.4')
        inventory = P.make_inventory(payload, '1.1.4', self.commit)
        self.write(self.windows / 'Atelier-Windows-1.1.4-inventory.json', inventory)
        self.full = self.windows / 'Atelier-Windows-1.1.4.zip'
        with zipfile.ZipFile(self.full, 'w') as archive:
            for path in payload.rglob('*'):
                if path.is_file():
                    archive.write(path, 'Atelier/' + path.relative_to(payload).as_posix())
        self.write(self.windows / 'AtelierSetup.exe', b'installer')
        self.manifest = {'source_commit': self.commit, 'application_version': '1.1.4',
                         'installer_sha256': P.digest(self.windows / 'AtelierSetup.exe'),
                         'files': [P.file_record(path) | {'path': path.relative_to(payload).as_posix()}
                                   for path in payload.rglob('*') if path.is_file()]}
        self.write(self.windows / 'installer-manifest.json', self.manifest)
        self.write(self.windows / 'windows-update.json', {'full': P.file_record(self.full), 'patches': [],
                   'runtime_id': inventory['runtime_id'], 'installer': P.file_record(self.windows / 'AtelierSetup.exe')})
        self.image = self.artifacts / 'release-linux/Atelier-1.1.4-x86_64.AppImage'
        self.write(self.image, b'\x7fELF appimage fixture')
        backend = {'results': [{'suite': 'test_updates.py', 'exit_code': 0}], 'source_commit': self.commit}
        browser = {'checks': ['real UI loaded'], 'page_errors': [], 'exe_sha256': P.digest(payload / 'Atelier.exe'),
                   'source_commit': self.commit, 'selection': 'full', 'suites': ['full', 'workspace']}
        for name in ('windows', 'linux'):
            self.write(self.artifacts / f'release-{name}-reports/backend/results.json', backend)
            self.write(self.artifacts / f'release-browser-{name}/results.json', browser)
        self.write(self.artifacts / 'release-windows-reports/frozen/results.json', browser)
        self.write(self.artifacts / 'release-linux-reports/appimage/results.json',
                   {'ok': True, 'appimage_sha256': P.digest(self.image), 'previous_appimage_sha256': 'e' * 64})

    def write(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(P.canonical(value) if isinstance(value, dict) else value)

    def assemble(self):
        with patch.object(A, 'ROOT', self.root), patch.object(TC, 'CACHE', self.root.parent / 'toolchain-cache'):
            A.assemble(self.artifacts, self.output, self.context, self.secret)

    def test_complete_release_has_verified_signed_updates_and_matching_source_metadata(self):
        self.assemble()
        envelope = json.loads((self.output / P.FEED).read_bytes())
        data = P.verify_feed(envelope, self.keys)
        self.assertEqual(data['version'], '1.1.4')
        self.assertEqual(data.get('tool_channel'), {'schema': 1, 'tools': [self.channel_tool]})
        for platform in data['platforms'].values():
            row = platform['full']
            self.assertEqual(P.digest(self.output / row['name']), row['sha256'])
        for line in (self.output / 'SHA256SUMS.txt').read_text().splitlines():
            checksum, name = line.split('  ')
            self.assertEqual(P.digest(self.output / name), checksum)
        with zipfile.ZipFile(self.output / 'Atelier-1.1.4-source.zip') as archive:
            self.assertEqual(archive.read('Atelier-source/version'), b'1.1.4\n')
            self.assertIn(b'Fixture improvement', archive.read('Atelier-source/CHANGELOG.md'))
            member = 'Atelier-source/third_party/decoder/decoder-source.tar.gz'
            self.assertIn(member, archive.namelist())
            self.assertEqual(archive.read(member), self.external_source.read_bytes())

    def test_unverified_corresponding_source_prevents_release_assembly(self):
        self.external_source.write_bytes(b'unexpected source bytes')
        with self.assertRaisesRegex(RuntimeError, 'Hash mismatch'):
            self.assemble()
        self.assertFalse(self.output.exists())

    def test_tampered_installer_prevents_assembly(self):
        self.write(self.windows / 'AtelierSetup.exe', b'tampered')
        with self.assertRaisesRegex(ValueError, 'Installer differs'):
            self.assemble()
        self.assertFalse(self.output.exists())

    def test_windows_report_must_match_actual_executable(self):
        report = self.artifacts / 'release-windows-reports/frozen/results.json'
        data = json.loads(report.read_bytes())
        data['exe_sha256'] = '0' * 64
        self.write(report, data)
        with self.assertRaisesRegex(ValueError, 'Windows application gate'):
            self.assemble()

    def test_failed_or_missing_suite_blocks_publication(self):
        for results in ([], [{'suite': 'failed.py', 'exit_code': 1}]):
            self.write(self.artifacts / 'release-linux-reports/backend/results.json', {'results': results})
            with self.assertRaisesRegex(ValueError, 'backend gate'):
                self.assemble()

    def test_linux_report_must_match_both_images(self):
        self.write(self.artifacts / 'release-linux-reports/appimage/results.json',
                   {'ok': True, 'appimage_sha256': P.digest(self.image), 'previous_appimage_sha256': '0' * 64})
        with self.assertRaisesRegex(ValueError, 'Linux application/upgrade'):
            self.assemble()

    def test_full_gate_cannot_publish_without_installer_reports(self):
        self.context['full_checks'] = True
        with self.assertRaises(FileNotFoundError):
            self.assemble()
        self.assertFalse(self.output.exists())

    def test_another_commits_build_is_rejected(self):
        self.manifest['source_commit'] = 'f' * 40
        self.write(self.windows / 'installer-manifest.json', self.manifest)
        with self.assertRaisesRegex(ValueError, 'another source commit'):
            self.assemble()

    def test_changed_update_archive_is_rejected(self):
        self.full.write_bytes(b'wrong portable zip')
        with self.assertRaisesRegex(ValueError, 'Update package differs'):
            self.assemble()

    def test_full_browser_reports_are_required_for_both_platforms(self):
        mismatches = (
            {'selection': 'ui', 'suites': ['updates', 'workspace']},
            {'source_commit': '0' * 40},
        )
        for platform in ('windows', 'linux'):
            with self.subTest(platform=platform):
                report = self.artifacts / f'release-browser-{platform}/results.json'
                original = json.loads(report.read_bytes())
                report.unlink()
                with self.assertRaises(FileNotFoundError) as missing:
                    self.assemble()
                self.assertEqual(Path(missing.exception.filename), report)
                for mismatch in mismatches:
                    self.write(report, original | mismatch)
                    with self.assertRaisesRegex(ValueError, platform + ' browser gate'):
                        self.assemble()
                self.write(report, original)

    def test_reused_backend_report_must_match_this_source_commit(self):
        report = self.artifacts / 'release-windows-reports/backend/results.json'
        data = json.loads(report.read_bytes())
        data['source_commit'] = '0' * 40
        self.write(report, data)
        with self.assertRaisesRegex(ValueError, 'backend report belongs'):
            self.assemble()

    def native_results(self):
        feed = json.loads((self.output / P.FEED).read_bytes())['signed']
        reports = Path(self.temp.name) / 'native-results'
        for runner, platform in [('windows-2022', 'windows-x64'), ('ubuntu-24.04', 'linux-x64')]:
            self.write(reports / f'in-app-update-{runner}/results.json', {'ok': True, 'platform': platform,
                       'version': '1.1.4', 'source_commit': self.commit,
                       'package_sha256': feed['platforms'][platform]['full']['sha256']})
        return reports

    def test_native_handoff_results_are_bound_to_this_exact_release(self):
        self.assemble()
        reports = self.native_results()
        with patch.object(V, 'ROOT', self.root):
            V.verify(self.output, reports)
        receipt = json.loads((self.output / 'VERIFICATION.json').read_bytes())
        self.assertTrue(receipt['checks']['windows-x64_in_app_update']['ok'])
        self.assertTrue(receipt['checks']['linux-x64_in_app_update']['ok'])

    def test_handoff_report_from_another_binary_is_rejected(self):
        self.assemble()
        reports = self.native_results()
        path = reports / 'in-app-update-windows-2022/results.json'
        data = json.loads(path.read_bytes())
        data['package_sha256'] = '0' * 64
        self.write(path, data)
        with patch.object(V, 'ROOT', self.root), self.assertRaisesRegex(ValueError, 'does not match'):
            V.verify(self.output, reports)


if __name__ == '__main__':
    unittest.main()
