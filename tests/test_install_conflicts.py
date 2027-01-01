# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Install warnings with small real PAK and IoStore directory indexes."""
import atexit
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from threading import Barrier
import unittest
import zipfile
from unittest.mock import patch
from urllib.parse import urlencode
from wsgiref.util import setup_testing_defaults

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
data = tempfile.TemporaryDirectory(prefix='atelier-install-conflicts-')
os.environ['ATELIER_DATA_DIR'] = data.name
from atelier import config, legacy_pak
from fake_paks import serialize_dir_index
from atelier.web import routes
from fake_paks import write as write_toc
from stock_fixtures import original_packages


def cleanup():
    routes.shutdown(5)
    data.cleanup()


atexit.register(cleanup)


def write_pak(path, names=(), mount='../../../'):
    def fstring(text):
        encoded = text.encode('ascii') + b'\0'
        return struct.pack('<i', len(encoded)) + encoded

    directories = {}
    for name in names:
        folder, _, basename = name.rpartition('/')
        directories.setdefault(folder + '/' if folder else '', []).append(basename)
    index_prefix = fstring(mount) + struct.pack('<iQII', len(names), 0, 0, 1)
    index_names = struct.pack('<i', len(directories))
    for folder, basenames in directories.items():
        index_names += fstring(folder) + struct.pack('<i', len(basenames))
        index_names += b''.join(fstring(name) + struct.pack('<i', 0) for name in basenames)
    index = index_prefix + struct.pack('<qq20x', len(index_prefix) + 36, len(index_names))
    footer = struct.pack('<17xIiqq180x', legacy_pak.MAGIC, 11, 0, len(index))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(index + index_names + footer)
    return path


def write_iostore(base, names, mount='../../../', loose=()):
    pak = write_pak(base.with_suffix('.pak'), loose)
    toc = base.with_suffix('.utoc')
    write_toc(str(toc), serialize_dir_index(list(zip(names, range(len(names)))), mount=mount), entries=len(names))
    data = base.with_suffix('.ucas')
    data.write_bytes(b'Fixture payload')
    return pak, toc, data


def request(path, body=None, project='A', query=''):
    env = {}
    setup_testing_defaults(env)
    payload = json.dumps(body).encode() if body is not None else b''
    env.update(REQUEST_METHOD='POST' if body is not None else 'GET', PATH_INFO=path,
               QUERY_STRING=query, CONTENT_TYPE='application/json' if body is not None else '',
               CONTENT_LENGTH=str(len(payload)), HTTP_X_ATELIER_PROJECT=project,
               **{'wsgi.input': io.BytesIO(payload)})
    status = []
    result = routes.app(env, lambda s, h, exc_info=None: status.append(s))
    try:
        raw = b''.join(result)
    finally:
        if hasattr(result, 'close'):
            result.close()
    return int(status[0].split()[0]), json.loads(raw)


class Scan(unittest.TestCase):
    def setUp(self):
        self.workspace = tempfile.TemporaryDirectory(dir=data.name)
        self.addCleanup(self.workspace.cleanup)
        self.root = Path(self.workspace.name)
        self.mods = self.root / 'mods'
        self.src = self.root / 'exported'

    def scan(self, sources):
        from atelier.install_conflicts import scan
        return scan(sources, self.mods)

    def test_cross_format_matches_keep_export_spelling_and_collapse_package_companions(self):
        target = write_pak(self.src / 'My Mod.pak', ['Marvel/MI_Body.uasset', 'Marvel/MI_Body.uexp'],
                           mount='../../../Marvel/Content/')
        write_iostore(self.mods / 'Skins' / 'Existing', ['marvel/mi_body.ubulk'], mount='//GAME/./')
        result = self.scan([target])
        self.assertEqual(result['conflicts'], [{
            'mod': 'Skins/Existing.pak', 'paths': ['../../../Marvel/Content/Marvel/MI_Body.uasset'],
        }])
        self.assertEqual(result['unreadable'], [])

    def test_disabled_and_replaced_bundles_are_excluded_but_nested_names_are_distinct(self):
        entries = ['Marvel/Content/Marvel/T_Body.uasset']
        target = write_iostore(self.src / 'New', entries, loose=['patched_files', 'chunknames'])
        write_iostore(self.mods / 'New', entries)
        write_iostore(self.mods / 'Nested' / 'New', entries)
        for index, suffix in enumerate(('.bak_repak', '.PAK_DISABLED', '.pak.disabled')):
            pak, _, _ = write_iostore(self.mods / f'Disabled {index}', entries)
            pak.rename(pak.with_suffix(suffix))
        write_pak(self.mods / 'Metadata only.pak', ['PATCHED_FILES', 'CHUNKNAMES'])
        result = self.scan(target)
        self.assertEqual([item['mod'] for item in result['conflicts']], ['Nested/New.pak'])
        self.assertEqual(result['unreadable'], [])

    def test_loose_files_in_a_pak_companion_are_checked_even_when_the_toc_is_unreadable(self):
        target = write_pak(self.src / 'New.pak', ['Marvel/Content/Marvel/Audio/Voice.wem'])
        _, toc, _ = write_iostore(self.mods / 'Hybrid', ['Content/Unused.uasset'],
                                  loose=['Game/Marvel/Audio/voice.WEM'])
        toc.write_bytes(b'Invalid toc')
        result = self.scan([target])
        self.assertEqual([item['mod'] for item in result['conflicts']], ['Hybrid.pak'])
        self.assertEqual([item['file'] for item in result['unreadable']], ['Hybrid.utoc'])

    def test_plugin_and_game_mounts_keep_their_own_packages(self):
        target = write_pak(self.src / 'New.pak', ['Marvel/Plugins/MarvelGAS/Content/UI/T_A.uasset'])
        write_pak(self.mods / 'Game mount.pak', ['Marvel/Content/UI/T_A.uasset'])
        write_iostore(self.mods / 'Plugin mount', ['UI/T_A.uasset'], mount='/MarvelGAS/')
        self.assertEqual([item['mod'] for item in self.scan([target])['conflicts']], ['Plugin mount.pak'])

    def test_truncated_iostore_table_cannot_be_reported_as_an_empty_read(self):
        target = write_pak(self.src / 'New.pak', ['Marvel/Content/Marvel/T_Body.uasset'])
        toc = self.mods / 'Truncated.utoc'
        self.mods.mkdir()
        write_toc(str(toc), b'')
        corrupt = bytearray(toc.read_bytes())
        struct.pack_into('<I', corrupt, 36, 5)  # advertised compression-method table is absent
        toc.write_bytes(corrupt)
        self.assertEqual([item['file'] for item in self.scan([target])['unreadable']], ['Truncated.utoc'])

    def test_reader_loads_the_configured_tools_key_on_a_cold_import(self):
        tools = self.root / 'Tools'
        tools.mkdir()
        (tools / 'AES_KEY.txt').write_text('ab' * 32, encoding='ascii')
        env = dict(os.environ, ATELIER_DATA_DIR=str(self.root))
        env.pop('MR_TOOLS', None)
        check = subprocess.run([sys.executable, '-B', '-c',
                                'from atelier import install_conflicts; import io_lib; '
                                'assert io_lib.AES_KEY == b"\\xab" * 32'],
                               env=env, cwd=Path(__file__).resolve().parents[1],
                               capture_output=True, text=True, timeout=10)
        self.assertEqual(check.returncode, 0, check.stderr)


class Install(unittest.TestCase):
    def setUp(self):
        self.workspace = tempfile.TemporaryDirectory(dir=data.name)
        self.addCleanup(self.workspace.cleanup)
        self.root = Path(self.workspace.name)
        self.export = self.root / 'exported'
        self.mods = self.root / 'mods'
        self.current_mods = self.mods
        self.projects = self.root / 'projects'
        for project in ('A', 'B'):
            (self.projects / project).mkdir(parents=True)
        settings = patch.multiple(routes, ASSETS_MODS=str(self.export), PROJECTS_ROOT=str(self.projects),
                                  get_mods_folder=lambda: str(self.current_mods))
        settings.start()
        self.addCleanup(settings.stop)
        context = patch.object(config, 'PROJECTS_ROOT', str(self.projects))
        context.start()
        self.addCleanup(context.stop)
        self.entries = ['Marvel/Content/Marvel/MI_Chest.uasset']
        self.files = write_iostore(self.export / 'Demo_9999999_P', self.entries)
        build = patch.object(routes, 'build_mod', return_value={
            'ok': True, 'pak': str(self.files[0]), 'artifacts': list(map(str, self.files)),
            'applied': ['Chest material'], 'skipped': ['Skipped fixture edit'],
        })
        self.build = build.start()
        self.addCleanup(build.stop)

    def build_request(self, **extra):
        return request('/api/install_mod', {'mod_name': 'Demo', 'items': ['Characters/MI_Chest'],
                                            'copy_to_mods': True, **extra})[1]

    def decide(self, token, install=True, project='A', **extra):
        return request('/api/install_mod/confirm', {'token': token, 'install': install, **extra}, project)[1]

    def interrupted_install(self, entries):
        from atelier.storage import atomic_json

        folder = self.mods / '.atelier-publish-interrupted'
        (folder / 'backup').mkdir(parents=True)
        (folder / 'new').mkdir()
        atomic_json(folder / 'journal.json', {'state': 'publishing', 'entries': entries})
        return folder

    def test_missing_backup_for_unrelated_install_does_not_block_copy(self):
        old = write_pak(self.mods / 'Unrelated_9999999_P.pak', ['Elsewhere/Other.uasset'])
        journal = self.interrupted_install([{'name': old.name, 'had_old': True}])
        original = old.read_bytes()
        exported = {p.name: p.read_bytes() for p in self.files}
        result = self.build_request()
        self.assertTrue(result['ok'], result)
        self.assertIn('installed_dir', result)
        self.assertEqual(old.read_bytes(), original)
        self.assertTrue((journal / 'journal.json').is_file())
        self.assertEqual({p.name: (self.mods / p.name).read_bytes() for p in self.files}, exported)

    def test_unrelated_backup_does_not_bypass_confirmed_conflict_review(self):
        old = write_pak(self.mods / 'Other.pak', self.entries)
        self.interrupted_install([{'name': old.name, 'had_old': True}])
        result = self.build_request()
        self.assertTrue(result.get('install_token'), result)
        self.assertFalse((self.mods / self.files[0].name).exists())
        finished = self.decide(result['install_token'])
        self.assertTrue(finished['ok'], finished)
        self.assertIn('installed_dir', finished)

    def test_missing_backup_for_same_container_family_blocks_copy_without_partial_restore(self):
        stem = 'Demo_9999999_P'
        pak = write_pak(self.mods / (stem + '.pak'), ['Elsewhere/Old.uasset'])
        old = pak.read_bytes()
        partition = stem.upper() + '_S1.UCAS'
        journal = self.interrupted_install([
            {'name': pak.name, 'had_old': True}, {'name': partition, 'had_old': True},
        ])
        (journal / 'backup' / pak.name).write_bytes(b'not yet restored')
        result = self.build_request()
        self.assertFalse(result['ok'], result)
        self.assertTrue(result['built'])
        self.assertIn('Missing publication backup', result['error'])
        self.assertIn('Use a clean mods folder', result['error'])
        self.assertEqual(pak.read_bytes(), old)
        self.assertTrue((journal / 'journal.json').is_file())

    def test_invalid_recovery_journal_is_not_treated_as_unrelated(self):
        journal = self.interrupted_install([{'name': '../Elsewhere.pak', 'had_old': True}])
        result = self.build_request()
        self.assertFalse(result['ok'], result)
        self.assertTrue(result['built'])
        self.assertIn('Invalid publication journal', result['error'])
        self.assertFalse((self.mods / self.files[0].name).exists())
        self.assertTrue((journal / 'journal.json').is_file())

    def pending_result(self):
        write_pak(self.mods / 'Other.pak', self.entries)
        result = self.build_request()
        self.assertTrue(result['ok'], result)
        self.assertFalse((self.mods / self.files[0].name).exists())
        self.assertEqual(result['install_warning']['conflicts'][0]['mod'], 'Other.pak')
        return result

    def test_accept_resumes_the_built_export_in_the_owning_project_and_consumes_the_token(self):
        result = self.pending_result()
        token = result['install_token']
        self.assertFalse(self.decide(token, project='B')['ok'])
        self.assertFalse((self.mods / self.files[0].name).exists())
        installed = self.decide(token, artifacts=['other.pak'], destination='Unconfigured')
        self.assertTrue(installed['ok'], installed)
        self.assertEqual(installed['applied'], ['Chest material'])
        self.assertEqual(installed['skipped'], ['Skipped fixture edit'])
        for source in self.files:
            self.assertEqual((self.mods / source.name).read_bytes(), source.read_bytes())
        self.assertFalse(self.decide(token)['ok'])
        self.build.assert_called_once()

    def test_keep_export_only_disarms_the_pending_install(self):
        result = self.pending_result()
        self.assertTrue(self.decide(result['install_token'], install=False)['ok'])
        self.assertFalse(self.decide(result['install_token'])['ok'])
        self.assertFalse((self.mods / self.files[0].name).exists())
        self.assertTrue(all(source.exists() for source in self.files))
        self.build.assert_called_once()

    def test_compare_is_scoped_read_only_and_images_are_never_stored_in_job_results(self):
        from atelier import conflict_compare
        result = self.pending_result()
        body = dict(token=result['install_token'], conflict=0, path_index=0,
                    source='untrusted', destination='ignored', path='Fake.uasset')
        with patch.object(conflict_compare, 'compare', return_value={'installed':'image'}) as compare:
            with config.project_context(str(self.projects / 'B')):
                with self.assertRaisesRegex(ValueError, 'no longer'):
                    routes._compare_install(body)
            with config.project_context(str(self.projects / 'A')):
                for invalid in (dict(conflict=-1), dict(path_index=True), dict(conflict=1), dict(path_index='0')):
                    with self.assertRaises(ValueError):
                        routes._compare_install({**body, **invalid})
                receipt = routes._compare_install(body)
        self.assertEqual(set(receipt), {'ok', 'comparison_id'})
        compare.assert_called_once()
        left, right, key = compare.call_args.args
        self.assertEqual(Path(left.files['.pak']), (self.mods/'Other.pak').resolve())
        self.assertEqual(Path(right.files['.utoc']), self.files[1].resolve())
        self.assertEqual(key, ('package','game/marvel/mi_chest'))
        response = lambda: request('/api/install_mod/comparison', {**receipt, **body})[1]
        self.assertEqual(response()['installed'], 'image')
        self.assertFalse(response()['ok'])
        self.assertFalse((self.mods / self.files[0].name).exists())
        self.assertTrue(self.decide(body['token'], install=False)['kept_export'])

    def test_compare_rechecks_installed_and_exported_companions_even_during_read(self):
        from atelier import conflict_compare
        body = dict(token=self.pending_result()['install_token'], conflict=0, path_index=0)
        with config.project_context(str(self.projects/'A')):
            def change(*args):
                (self.mods/'Other.ucas').write_bytes(b'Late payload')
                return {'outgoing':'stale'}
            with patch.object(conflict_compare, 'compare', side_effect=change) as compare:
                with self.assertRaisesRegex(ValueError, 'changed'):
                    routes._compare_install(body)
                with self.assertRaisesRegex(ValueError, 'changed'):
                    routes._compare_install(body)
                compare.assert_called_once()
            (self.mods/'Other.ucas').unlink()
            self.files[2].write_bytes(b'New payload')
            with self.assertRaisesRegex(ValueError, 'changed'):
                routes._compare_install(body)
        self.assertTrue(self.decide(body['token'], install=False)['kept_export'])

    def test_compare_cannot_add_an_unreviewed_export_payload(self):
        body = dict(token=self.pending_result()['install_token'], conflict=0, path_index=0)
        self.files[0].with_name(self.files[0].stem+'_s1.ucas').write_bytes(b'Extra')
        with config.project_context(str(self.projects/'A')), self.assertRaisesRegex(ValueError, 'changed'):
            routes._compare_install(body)

    def test_compare_rechecks_replaced_mod_even_when_package_list_is_the_same(self):
        result = self.pending_result()
        write_pak(self.mods / 'Other.pak', self.entries + ['Another.uasset'])
        updated = self.decide(result['install_token'])
        self.assertNotEqual(result['install_token'], updated['install_token'])
        self.assertFalse((self.mods/self.files[0].name).exists())
        self.assertTrue(self.decide(updated['install_token'], install=False)['kept_export'])

    def test_concurrent_approvals_publish_once(self):
        token = self.pending_result()['install_token']
        ready = Barrier(2, timeout=5)

        def approve():
            ready.wait()
            return self.decide(token)

        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = [pool.submit(approve) for _ in range(2)]
            results = [reply.result(timeout=15) for reply in replies]
        self.assertEqual(sum(bool(result.get('installed_dir')) for result in results), 1)
        self.assertEqual(sum(result['ok'] for result in results), 1)
        self.build.assert_called_once()

    def test_a_new_conflicting_mod_requires_updated_confirmation(self):
        result = self.pending_result()
        write_pak(self.mods / 'Added while waiting.pak', self.entries)
        rescanned = self.decide(result['install_token'])
        self.assertTrue(rescanned['ok'], rescanned)
        self.assertNotEqual(rescanned['install_token'], result['install_token'])
        self.assertEqual([m['mod'] for m in rescanned['install_warning']['conflicts']],
                         ['Added while waiting.pak', 'Other.pak'])
        self.assertFalse((self.mods / self.files[0].name).exists())
        self.assertIn('installed_dir', self.decide(rescanned['install_token']))
        self.build.assert_called_once()

    def test_pending_install_cannot_use_changed_destination_or_export_files(self):
        for changed in ('mods folder', 'export files'):
            with self.subTest(changed=changed):
                result = self.pending_result()
                if changed == 'mods folder':
                    self.current_mods = self.root / 'New folder'
                else:
                    self.files[2].write_bytes(b'Replaced file after review')
                response = self.decide(result['install_token'])
                self.assertFalse(response['ok'])
                self.assertFalse((self.current_mods / self.files[0].name).exists())
                self.current_mods = self.mods

    def test_unreadable_bundles_require_consent_and_export_only_never_copies(self):
        self.mods.mkdir()
        (self.mods / 'Unreadable.pak').write_bytes(b'Broken pak')
        result = self.build_request(copy_to_mods=False)
        self.assertNotIn('install_token', result)
        result = self.build_request()
        self.assertEqual(result['install_warning']['unreadable'][0]['file'], 'Unreadable.pak')
        self.assertFalse((self.mods / self.files[0].name).exists())

    def test_an_approved_filename_replacement_does_not_raise_an_overlap_warning(self):
        write_iostore(self.mods / 'Demo_9999999_P', self.entries)
        _, preflight = request('/api/check_mod_conflict', query='mod_name=Demo&copy_to_mods=1')
        self.assertTrue(preflight['default'])
        self.assertTrue(preflight['mods'])
        result = self.build_request(replacement_check=preflight['replacement_check'])
        self.assertTrue(result['ok'], result)
        self.assertIn('installed_dir', result)
        self.assertNotIn('install_token', result)

    def test_reviewed_audio_only_export_replaces_the_entire_visual_set(self):
        from atelier.handlers import audio, texture, wwise_pak
        stem = 'Demo_9999999_P'
        clip = 'Audio/Streams/123'
        meta = self.projects/'A'/(clip+'.audio.json')
        meta.parent.mkdir(parents=True)
        meta.write_text('{}')
        write_iostore(self.mods/stem, self.entries)
        for folder in (self.mods, self.export):
            (folder/(stem+'_s1.ucas')).write_bytes(b'old partition')
            write_iostore(folder/(stem+'_s2'), self.entries)
            write_iostore(folder/'Other', ['Unrelated.uasset'])
            (folder/'Other.ucas').write_bytes(b'other')
        def build(items, destination):
            pak = wwise_pak.write_loose_pak(destination, {'Marvel/Content/WwiseAudio/123.wem': b'synthetic'})
            return {'ok': True, 'pak': str(pak), 'applied': ['audio:123'], 'applied_paths': items, 'skipped': []}
        with patch.object(audio, 'build_audio_pak', build), patch.object(routes, 'build_mod', texture.build_mod):
            _, preflight = request('/api/check_mod_conflict', query='mod_name=Demo&copy_to_mods=1')
            self.assertEqual(set(preflight['companions']), {stem+ext for ext in ('.utoc', '.ucas', '_s1.ucas')})
            result = self.build_request(items=[clip], export_check=preflight['export_check'],
                                        replacement_check=preflight['replacement_check'])
            self.assertTrue(result['ok'], result)
            self.assertIn('installed_dir', result)
            self.assertEqual(len(result['artifacts']), 1)
            for folder in (self.export, self.mods):
                for ext in ('.utoc', '.ucas', '_s1.ucas'):
                    self.assertFalse((folder/(stem+ext)).exists())
                self.assertTrue((folder/(stem+'_s2.ucas')).exists())
                self.assertEqual((folder/'Other.ucas').read_bytes(), b'other')
                self.assertEqual(wwise_pak.PakReader(folder/(stem+'.pak')).read_file('Marvel/Content/WwiseAudio/123.wem'),
                                 b'synthetic')

    def test_export_guard_rejects_in_place_change_with_restored_size_and_time(self):
        name = 'Reviewed.pak'
        target = self.export / name
        target.write_bytes(b'original')
        stamp = target.stat()
        with patch.object(routes, 'ASSETS_MODS', str(self.export)), \
             patch('atelier.index.file_stamp', return_value=(stamp.st_size, stamp.st_mtime_ns, ('fixed',))):
            review = routes._replacement_stamps(str(self.export), [name])
            guard = routes._export_guard({'export_check': routes._replacement_check(str(self.export), review)}, [name])
            guard()
            target.write_bytes(b'preserve')
            os.utime(target, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            self.assertEqual(target.stat().st_mtime_ns, stamp.st_mtime_ns)
            with self.assertRaisesRegex(ValueError, 'changed'):
                guard()
            self.assertEqual(target.read_bytes(), b'preserve')

    def test_unreviewed_or_changed_companions_are_never_removed(self):
        from atelier.mod_inputs import publish_mod
        pak, toc, payload = self.files
        existing = write_iostore(self.mods/pak.stem, self.entries)
        with self.assertRaisesRegex(ValueError, 'separate filename'):
            publish_mod([pak], self.mods)
        reviewed = routes._replacement_stamps(str(self.mods), [pak.name])
        existing[2].write_bytes(b'later changes')
        result = routes._install_to_mods('Demo', str(self.export), [pak], destination=str(self.mods), reviewed=reviewed)
        self.assertFalse(result[0])
        self.assertEqual(existing[2].read_bytes(), b'later changes')
        self.assertTrue(existing[1].exists())

    def test_unexpected_companion_during_publish_rolls_back_the_output(self):
        from atelier import storage
        from atelier.mod_inputs import publish_mod
        pak = self.files[0]
        self.mods.mkdir(exist_ok=True)
        other = self.mods / (pak.stem + '_s2.ucas')
        def inject(move):
            def publish(source, target):
                result = move(source, target)
                if Path(target) == self.mods / pak.name:
                    other.write_bytes(b'late')
                return result
            return publish
        with (patch.object(storage.os, 'replace', inject(os.replace)),
              patch.object(storage.os, 'rename', inject(os.rename)),
              patch.object(storage.os, 'link', inject(os.link))):
            with self.assertRaisesRegex(ValueError, 'companion'):
                publish_mod(self.files, self.mods)
        self.assertEqual(other.read_bytes(), b'late')
        self.assertFalse(any((self.mods / path.name).exists() for path in self.files))

    def test_recover_reviewed_output_after_an_interrupted_replacement(self):
        from atelier import storage
        from atelier.mod_inputs import publish_mod
        class Interrupted(BaseException):
            pass

        old = write_iostore(self.mods / self.files[0].stem, ['Old.uasset'])
        before = {path: path.read_bytes() for path in old}
        place = storage._place
        def stop_after_first(staged, target):
            place(staged, target)
            raise Interrupted()
        with patch.object(storage, '_place', stop_after_first), self.assertRaises(Interrupted):
            publish_mod(self.files, self.mods, before_replace=lambda: None)
        self.assertEqual(old[0].read_bytes(), self.files[0].read_bytes())
        old[1].write_bytes(b'changed independently')
        storage.recover_publications(self.mods)
        self.assertEqual(old[0].read_bytes(), before[old[0]])
        self.assertEqual(old[1].read_bytes(), b'changed independently')
        self.assertEqual(old[2].read_bytes(), before[old[2]])
        self.assertFalse(list(self.mods.glob('.atelier-publish-*')))

    def test_audio_replacement_rolls_back_all_old_files_on_a_locked_payload(self):
        from atelier.mod_inputs import publish_mod
        pak = self.files[0]
        old = write_iostore(self.mods/pak.stem, ['Old.uasset'])
        before = {path: path.read_bytes() for path in old}
        rename = os.rename
        def locked(path, *args, **kwargs):
            if Path(path) == old[2]:
                raise PermissionError('locked')
            return rename(path, *args, **kwargs)
        with patch.object(os, 'rename', locked), self.assertRaisesRegex(PermissionError, 'locked'):
            publish_mod([pak], self.mods, before_replace=lambda: None)
        self.assertEqual(before, {path: path.read_bytes() for path in old})

    def test_keep_both_searches_relevant_folders_and_companions_without_writes(self):
        self.mods.mkdir()
        (self.export / 'Demo_2_9999999_P.utoc').touch()
        (self.mods / 'Demo_3_9999999_P.ucas').touch()
        (self.mods / 'Demo_4_9999999_P_s1.ucas').touch()
        (self.export / 'Demo_5_Audio_9999999_P.pak').touch()
        (self.export / 'Demo_6_ReleaseKit').mkdir()
        for options, name in (('', 'Demo_3'), ('&copy_to_mods=1', 'Demo_5'),
                              ('&copy_to_mods=1&mixed_audio=1&release_kit=1', 'Demo_7')):
            _, result = request('/api/check_mod_conflict', query='mod_name=Demo' + options)
            self.assertEqual(result['suggested_name'], name)
        _, result = request('/api/check_mod_conflict', query='mod_name=Demo_2')
        self.assertEqual(result['suggested_name'], 'Demo_3')
        self.assertEqual(len(list(self.export.iterdir())), 6)
        self.build.assert_not_called()

    def test_keep_both_suffix_fits_both_editors_and_unicode(self):
        for name, limit in [('a' * 80, 80), ('é' * 77 + '🌙z', 80), ('A' * 48, 48)]:
            (self.export / (name + '_9999999_P.pak')).touch()
            query = urlencode({'mod_name': name, 'skin_swapper': int(limit == 48)})
            _, result = request('/api/check_mod_conflict', query=query)
            proposal = result['suggested_name']
            self.assertTrue(proposal.endswith('_2'))
            self.assertLessEqual(len(proposal.encode('utf-16-le')), limit * 2)
            self.assertTrue(name.startswith(proposal[:-2]))

    def test_late_export_collision_preserves_the_new_file_and_existing_mod(self):
        from atelier.handlers import texture
        _, preflight = request('/api/check_mod_conflict', query='mod_name=Demo_2')
        original = [path.read_bytes() for path in self.files]
        late = self.export / 'Demo_2_9999999_P.ucas'

        def staged(name, textures, materials, out, *args, **kwargs):
            built = write_iostore(Path(out) / (name + '_9999999_P'), self.entries)
            late.write_bytes(b'appeared during build')
            return {'ok': True, 'pak': str(built[0])}

        self.enterContext(original_packages('Characters/MI_Chest'))
        with patch.object(routes, 'build_mod', texture.build_mod), patch.object(texture, '_build_mod_staged', staged):
            result = self.build_request(mod_name='Demo_2', export_check=preflight['export_check'])
        self.assertFalse(result['ok'])
        self.assertIn('export files changed', result['error'])
        self.assertEqual(late.read_bytes(), b'appeared during build')
        self.assertFalse(late.with_suffix('.pak').exists())
        self.assertEqual([path.read_bytes() for path in self.files], original)
        self.assertFalse(self.mods.exists())

    def test_keep_both_publishes_a_separate_container_and_preserves_the_original(self):
        from atelier.handlers import texture
        _, first = request('/api/check_mod_conflict', query='mod_name=Demo')
        name = first['suggested_name']
        _, preflight = request('/api/check_mod_conflict', query='mod_name=' + name)
        original = [path.read_bytes() for path in self.files]

        def staged(stem, textures, materials, out, *args, **kwargs):
            built = write_iostore(Path(out) / (stem + '_9999999_P'), self.entries)
            return {'ok': True, 'pak': str(built[0])}

        self.enterContext(original_packages('Characters/MI_Chest'))
        with patch.object(routes, 'build_mod', texture.build_mod), patch.object(texture, '_build_mod_staged', staged):
            result = self.build_request(mod_name=name, copy_to_mods=False, export_check=preflight['export_check'])
        self.assertTrue(result['ok'], result)
        self.assertEqual([path.read_bytes() for path in self.files], original)
        self.assertEqual({Path(path).name for path in result['artifacts']},
                         {name + '_9999999_P' + ext for ext in ('.pak', '.ucas', '.utoc')})
        self.assertTrue(all(Path(path).exists() for path in result['artifacts']))
        self.assertFalse(self.mods.exists())

    def test_approval_is_not_reused_if_export_companions_change(self):
        _, approved = request('/api/check_mod_conflict', query='mod_name=Demo')
        self.files[-1].write_bytes(b'changed while prompt was open')
        result = self.build_request(export_check=approved['export_check'])
        self.assertFalse(result['ok'])
        self.build.assert_not_called()
        self.assertEqual(self.files[-1].read_bytes(), b'changed while prompt was open')

    def test_existing_release_kit_edits_invalidate_overwrite_consent(self):
        kit = self.export / 'Demo_ReleaseKit'
        kit.mkdir()
        readme, archive = kit / 'README.md', kit / 'Demo.zip'
        readme.write_bytes(b'original')
        archive.write_bytes(b'original')
        _, approved = request('/api/check_mod_conflict', query='mod_name=Demo&release_kit=1')
        readme.write_bytes(b'edited during review')
        result = self.build_request(release_kit=True, export_check=approved['export_check'])
        self.assertFalse(result['ok'])
        self.build.assert_not_called()

        def changed_during_build(*args, **kwargs):
            archive.write_bytes(b'edited during build')
            return self.build.return_value

        self.build.side_effect = changed_during_build
        _, approved = request('/api/check_mod_conflict', query='mod_name=Demo&release_kit=1')
        result = self.build_request(release_kit=True, export_check=approved['export_check'])
        self.assertFalse(result['ok'])
        self.assertTrue(result['built'])
        self.assertEqual(archive.read_bytes(), b'edited during build')
        self.assertEqual(readme.read_bytes(), b'edited during review')

    def test_keep_both_kit_only_contains_the_new_build_artifacts(self):
        from atelier.handlers import texture
        for name in ('Demo_2.pak', 'Demo_2_P.utoc', 'Demo_2.ucas'):
            (self.export / name).write_bytes(b'unrelated mod')
        _, first = request('/api/check_mod_conflict', query='mod_name=Demo&release_kit=1')
        name = first['suggested_name']
        self.assertEqual(name, 'Demo_2')
        query = 'mod_name=' + name + '&release_kit=1'
        _, preflight = request('/api/check_mod_conflict', query=query)

        def staged(stem, textures, materials, out, *args, **kwargs):
            built = write_iostore(Path(out) / (stem + '_9999999_P'), self.entries)
            return {'ok': True, 'pak': str(built[0])}

        self.enterContext(original_packages('Characters/MI_Chest'))
        with patch.object(routes, 'build_mod', texture.build_mod), patch.object(texture, '_build_mod_staged', staged):
            result = self.build_request(mod_name=name, copy_to_mods=False, release_kit=True,
                                        export_check=preflight['export_check'])
        self.assertTrue(result['ok'], result)
        kit = result['release_kit']
        self.assertEqual(kit['zips'], [kit['variants'][0]['zip_path']])
        self.assertTrue(Path(kit['readme_path']).is_file())
        with zipfile.ZipFile(kit['zips'][0]) as archive:
            self.assertCountEqual(archive.namelist(), [Path(p).name for p in result['artifacts']])

    def test_release_kit_rechecks_saved_files_after_compression(self):
        from atelier import release_kit
        kit = self.export / 'Demo_ReleaseKit'
        kit.mkdir()
        readme, archive = kit / 'README.md', kit / 'Demo.zip'
        readme.write_bytes(b'original')
        archive.write_bytes(b'original')
        package = release_kit.package_variant_zip

        def edit_while_compressing(*args, **kwargs):
            readme.write_bytes(b'edited while compressing')
            return package(*args, **kwargs)

        def export_kit():
            _, approved = request('/api/check_mod_conflict', query='mod_name=Demo&release_kit=1')
            return self.build_request(release_kit=True, export_check=approved['export_check'])

        with patch.object(release_kit, 'package_variant_zip', edit_while_compressing):
            result = export_kit()
        self.assertFalse(result['ok'])
        self.assertTrue(result['built'])
        self.assertTrue(result['kit_failed'])
        self.assertEqual(readme.read_bytes(), b'edited while compressing')
        self.assertEqual(archive.read_bytes(), b'original')
        self.assertFalse(self.mods.exists())
        publish = routes.publish_files

        def edit_before_publication(*args, **kwargs):
            archive.write_bytes(b'edited after compression')
            return publish(*args, **kwargs)

        with patch.object(routes, 'publish_files', edit_before_publication):
            result = export_kit()
        self.assertTrue(result['kit_failed'])
        self.assertEqual(readme.read_bytes(), b'edited while compressing')
        self.assertEqual(archive.read_bytes(), b'edited after compression')
        self.assertFalse(self.mods.exists())
        # Staging inside this same directory changes its timestamps. A fresh
        # confirmation must still allow replacing both files in an unchanged kit.
        result = export_kit()
        self.assertTrue(result['ok'], result)
        self.assertTrue(zipfile.is_zipfile(archive))
        self.assertIn('# Demo', readme.read_text(encoding='utf-8'))

    def test_late_install_collision_requires_another_review(self):
        late = self.mods / self.files[0].name
        publish = routes.publish_mod

        def racing_publish(*args, **kwargs):
            late.write_bytes(b'appeared after scanning')
            return publish(*args, **kwargs)

        with patch.object(routes, 'publish_mod', racing_publish):
            result = self.build_request()
        self.assertFalse(result['ok'])
        self.assertTrue(result['built'])
        self.assertEqual(late.read_bytes(), b'appeared after scanning')
        self.assertFalse(late.with_suffix('.utoc').exists())

    def test_a_filename_collision_appearing_after_preflight_also_requires_consent(self):
        _, preflight = request('/api/check_mod_conflict', query='mod_name=Demo&copy_to_mods=1')
        self.assertFalse(preflight['mods'])
        write_iostore(self.mods / 'Demo_9999999_P', self.entries)
        result = self.build_request()
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['install_warning']['replacements'], sorted(p.name for p in self.files))
        self.assertEqual(result['install_warning']['conflicts'], [])

    def test_an_existing_replacement_changed_while_waiting_requires_new_consent(self):
        original = write_iostore(self.mods / 'Demo_9999999_P', self.entries)
        result = self.build_request()
        original[2].write_bytes(b'Another installed revision')
        refreshed = self.decide(result['install_token'])
        self.assertNotEqual(refreshed['install_token'], result['install_token'])
        self.assertEqual(original[2].read_bytes(), b'Another installed revision')
        self.assertEqual(refreshed['install_warning']['replacements'], result['install_warning']['replacements'])
        self.assertIn('installed_dir', self.decide(refreshed['install_token']))


if __name__ == '__main__':
    unittest.main(verbosity=2)
