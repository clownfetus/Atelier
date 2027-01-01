# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Mapping age checks use filenames only, without reading game containers."""
import atexit
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
data = tempfile.TemporaryDirectory(prefix='atelier-mapping-builds-')
os.environ['ATELIER_DATA_DIR'] = data.name
from atelier import config as C
from atelier.web import routes as R
atexit.register(lambda: (R.shutdown(5), data.cleanup()))


class MappingBuilds(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='atelier-paks-')
        self.addCleanup(temporary.cleanup)
        self.paks = Path(temporary.name) / '[Game]'
        self.paks.mkdir()
        for name in ('PAKS', 'USMAP'):
            patcher = patch.object(C, name, str(self.paks) if name == 'PAKS' else '5.3.2-3962284+++Marvel.usmap')
            patcher.start(); self.addCleanup(patcher.stop)

    def container(self, name):
        (self.paks / name).touch()

    def test_container_names_parse_only_versioned_game_utocs(self):
        for name, expected in (
            ('Patch_-Windows_1.1.3984769_P.utoc', 3984769),
            ('pakchunkCharacter-Windows_1.2.4000000.utoc', 4000000),
            ('PATCH_-WINDOWS_1.1.3984769_P.UTOC', 3984769),
            ('C:\\Game\\Patch_-Windows_1.1.3984769_P.utoc', 3984769),
            ('pakchunkCharacter-Windows.utoc', -1),
            ('Patch_-Windows_20261029_P.utoc', -1),
            ('Patch_-Windows_1.1.bad_P.utoc', -1),
            ('Patch_-Windows_1.1.3984769_P.ucas', -1),
            ('!ProjectGalacta_9999999_P.utoc', -1),
            ('MyMod-Windows_1.1.9999999_P.utoc', -1),
        ):
            with self.subTest(name=name): self.assertEqual(C._pak_build(name), expected)

    def test_highest_build_is_numeric_and_ignores_mods_and_directories(self):
        for name in ('Patch_-Windows_1.1.999999_P.utoc', 'Patch_-Windows_1.1.1000000_P.utoc',
                     '!ProjectGalacta_9999999_P.utoc'):
            self.container(name)
        (self.paks / 'Patch_-Windows_1.1.99999999_P.utoc').mkdir()
        mods = self.paks / '~mods'; mods.mkdir()
        (mods / 'Patch_-Windows_1.1.9999999_P.utoc').touch()
        self.assertEqual(C._game_build(), 1000000)

    def test_mapping_build_parser(self):
        self.assertEqual(C._usmap_build('5.3.2-3984769+++Marvel.usmap'), 3984769)
        for name in ('', 'latest.usmap', '5.3.2-bad+++Marvel.usmap'):
            with self.subTest(name=name): self.assertEqual(C._usmap_build(name), -1)

    def test_stale_mapping_warns_without_blocking_other_work(self):
        self.container('Patch_-Windows_1.1.3984769_P.utoc')
        warnings = [(level, message) for level, message in C._prereq_issues(False) if 'mapping file is for' in message]
        self.assertEqual(len(warnings), 1)
        level, message = warnings[0]
        self.assertEqual(level, 'warning')
        self.assertIn('3962284', message); self.assertIn('3984769', message)
        self.assertIn("Colour edits can't be saved", message)
        self.assertIn('Restart Atelier', message)

    def test_missing_equal_newer_and_unparseable_builds_do_not_warn(self):
        self.assertIsNone(C._stale_usmap_builds())
        self.container('Patch_-Windows_1.1.3984769_P.utoc')
        for mapping in ('', 'latest.usmap', '5.3.2-3984769+++Marvel.usmap', '5.3.2-4000000+++Marvel.usmap'):
            with self.subTest(mapping=mapping), patch.object(C, 'USMAP', mapping):
                self.assertIsNone(C._stale_usmap_builds())
                self.assertFalse(any('mapping file is for' in msg for _, msg in C._prereq_issues(False)))
        with patch.object(C, 'PAKS', str(self.paks / 'missing')):
            self.assertEqual(C._game_build(), -1)

    def check_update(self, stale, running=False):
        with patch.object(C, 'get_usmap_checked_at', return_value=time.time()), \
             patch.object(C, '_stale_usmap_builds', return_value=(3962284, 3984769) if stale else None), \
             patch.object(R, '_usmap_check_running', running), patch.object(R.threading, 'Thread') as thread:
            result = json.loads(R.api_usmap_update_check())
            return result, thread.call_count

    def test_stale_mapping_bypasses_recent_check(self):
        result, threads = self.check_update(True)
        self.assertTrue(result['checking']); self.assertEqual(threads, 1)

    def test_current_mapping_keeps_recent_check(self):
        result, threads = self.check_update(False)
        self.assertFalse(result['updated']); self.assertEqual(threads, 0)


    def test_full_game_update_bypasses_recent_check_without_numbered_utoc(self):
        self.container('pakchunkCharacter-Windows.utoc')
        self.assertEqual(C._game_build(), -1)
        with patch.object(C, 'CONFIG_FILE', str(self.paks.parent / 'settings.json')):
            C._save_config(usmap_checked_at=time.time(), usmap_checked_game='previous-game')
            with patch.object(R, '_usmap_check_running', False), patch.object(R.threading, 'Thread') as thread:
                self.assertTrue(json.loads(R.api_usmap_update_check()).get('checking'))
                thread.assert_called_once()

    def test_legacy_recent_check_without_game_fingerprint_refreshes_once(self):
        self.container('pakchunkCharacter-Windows.utoc')
        with patch.object(C, 'CONFIG_FILE', str(self.paks.parent / 'settings.json')):
            C.save_usmap_checked_at(time.time())
            with patch.object(R, '_usmap_check_running', False), patch.object(R.threading, 'Thread') as thread:
                self.assertTrue(json.loads(R.api_usmap_update_check()).get('checking'))
                thread.assert_called_once()

    def test_preview_cache_cannot_reuse_materials_from_before_a_game_or_mapping_change(self):
        stock = self.paks / 'pakchunkCharacter-Windows.utoc'
        stock.write_bytes(b'old')
        mapping = self.paks.parent / 'fixture.usmap'
        mapping.write_bytes(b'old')
        with patch.object(C, 'USMAP', str(mapping)), patch.object(C, '_CACHE', str(self.paks.parent / 'cache')):
            previous = Path(C._viewport_cache_dir())
            previous.mkdir(parents=True)
            (previous / 'MI_Head.json').write_bytes(b'old')
            self.container('MyMod.utoc')
            self.assertEqual(Path(C._viewport_cache_dir()), previous)
            stock.write_bytes(b'new container')
            current = Path(C._viewport_cache_dir())
            self.assertFalse((current / 'MI_Head.json').exists())
            mapping.write_bytes(b'new schema')
            self.assertNotEqual(Path(C._viewport_cache_dir()), current)

    def test_fingerprint_tracks_stock_replacements_not_nested_or_mod_containers(self):
        self.container('pakchunkCharacter-Windows.utoc')
        start = C.usmap_game_fingerprint()
        self.assertIsNotNone(start)
        self.container('!ProjectGalacta_9999999_P.utoc')
        self.container('SomeMod-Windows.utoc')
        (self.paks / '~mods').mkdir()
        (self.paks / '~mods' / 'pakchunkCharacter-Windows.utoc').touch()
        (self.paks / 'pakchunkFake-Windows.utoc').mkdir()
        self.assertEqual(C.usmap_game_fingerprint(), start)
        (self.paks / 'pakchunkCharacter-Windows.utoc').write_bytes(b'new toc')
        self.assertNotEqual(C.usmap_game_fingerprint(), start)

    def run_worker(self):
        result = json.loads(R.api_usmap_update_check())
        deadline = time.monotonic() + 3
        while R._usmap_check_running and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertFalse(R._usmap_check_running)
        return result

    def setup_refresh(self, active='5.3.2-4159728+++depot_marvel+S11.0_release-Marvel.usmap',
                      latest='5.3.2-4190311+++depot_marvel+S11.5_release-Marvel.usmap',
                      during_download=None, download_error=None):
        self.container('pakchunkCharacter-Windows.utoc')
        self.paks.joinpath('pakchunkCharacter-Windows.utoc').write_bytes(b'previous game')
        cfg_path = self.paks.parent / 'settings.json'
        tools = self.paks.parent / 'tools'
        path = tools / 'Mappings' / active
        path.parent.mkdir(parents=True)
        path.write_bytes(b'active mapping')
        for name, value in [('CONFIG_FILE', str(cfg_path)), ('TOOLS', str(tools)), ('USMAP', str(path))]:
            patcher = patch.object(C, name, value)
            patcher.start(); self.addCleanup(patcher.stop)
        C._save_config(paks=self.paks.as_posix(), usmap=path.as_posix(), usmap_checked_at=time.time(),
                       usmap_checked_game=C.usmap_game_fingerprint(), unrelated='preserved')
        self.paks.joinpath('pakchunkCharacter-Windows.utoc').write_bytes(b'an updated game')
        initial = C._load_config()
        def download(_url, target):
            if download_error:
                raise download_error
            Path(target).write_bytes(b'restart mapping')
            if during_download:
                during_download(initial)
        for name, kwargs in (
            ('_get_latest_usmap_from_github', {'return_value': {'name': latest, 'download_url': 'fixture'}}),
            ('_download_usmap_file', {'side_effect': download}), ('_push_sse', {}),
        ):
            patcher = patch.object(R, name, **kwargs)
            patcher.start(); self.addCleanup(patcher.stop)
        return initial, tools / 'Mappings' / latest

    def test_full_game_refresh_pins_once_without_activating_mapping_until_restart(self):
        initial, latest = self.setup_refresh()
        self.assertTrue(self.run_worker()['checking'])
        saved = C._load_config()
        self.assertEqual(C.USMAP, os.path.normpath(initial['usmap']))
        self.assertEqual(saved['usmap'], latest.as_posix())
        self.assertEqual(saved['unrelated'], 'preserved')
        self.assertEqual(saved['usmap_checked_game'], C.usmap_game_fingerprint())
        self.assertEqual(latest.read_bytes(), b'restart mapping')
        self.assertEqual(Path(C.USMAP).read_bytes(), b'active mapping')
        R._push_sse.assert_called_once_with({'usmap_updated': True, 'name': latest.name})
        self.assertFalse(self.run_worker()['updated'])
        R._get_latest_usmap_from_github.assert_called_once()


    def test_changed_mount_can_pick_up_a_mapping_published_after_the_first_check(self):
        initial, latest = self.setup_refresh()
        start = time.time()
        R._get_latest_usmap_from_github.return_value = {
            'name': Path(initial['usmap']).name, 'download_url': 'fixture',
        }
        with patch.object(time, 'time', return_value=start):
            self.assertTrue(self.run_worker().get('checking'))
            self.assertFalse(self.run_worker()['updated'])
        R._download_usmap_file.assert_not_called()
        R._get_latest_usmap_from_github.assert_called_once()

        R._get_latest_usmap_from_github.return_value = {'name': latest.name, 'download_url': 'fixture'}
        with patch.object(time, 'time', return_value=start + 31 * 60):
            self.assertTrue(self.run_worker().get('checking'))
            self.assertEqual(C._load_config()['usmap'], latest.as_posix())
            self.assertEqual(Path(C.USMAP).read_bytes(), b'active mapping')
        with patch.object(time, 'time', return_value=start + 62 * 60):
            self.assertFalse(self.run_worker()['updated'])
        R._download_usmap_file.assert_called_once()
        R._push_sse.assert_called_once_with({'usmap_updated': True, 'name': latest.name})

    def test_delayed_mapping_retry_does_not_extend_the_changed_mount_window(self):
        initial, _latest = self.setup_refresh()
        original = Path(initial['usmap']).name
        R._get_latest_usmap_from_github.return_value = {'name': original, 'download_url': 'fixture'}
        start = time.time()
        with patch.object(time, 'time', return_value=start):
            self.assertTrue(self.run_worker().get('checking'))
        with patch.object(time, 'time', return_value=start + 23 * 60 * 60):
            self.assertTrue(self.run_worker().get('checking'))
        with patch.object(time, 'time', return_value=start + 25 * 60 * 60):
            self.assertFalse(self.run_worker()['updated'])
        self.assertEqual(R._get_latest_usmap_from_github.call_count, 2)
        R._download_usmap_file.assert_not_called()

    def test_custom_mapping_does_not_enter_the_delayed_mapping_retry_window(self):
        initial, _latest = self.setup_refresh(active='local-custom.usmap')
        start = time.time()
        with patch.object(time, 'time', return_value=start):
            self.assertTrue(self.run_worker().get('checking'))
        with patch.object(time, 'time', return_value=start + 31 * 60):
            self.assertFalse(self.run_worker()['updated'])
        self.assertEqual(C._load_config()['usmap'], initial['usmap'])
        R._download_usmap_file.assert_not_called()

    def test_failed_download_does_not_mark_changed_game_checked(self):
        initial, latest = self.setup_refresh(download_error=OSError('download interrupted'))
        self.assertTrue(self.run_worker()['checking'])
        self.assertEqual(C._load_config(), initial)
        self.assertFalse(latest.exists())
        R._push_sse.assert_not_called()
        self.assertTrue(self.run_worker()['checking'])
        self.assertEqual(R._download_usmap_file.call_count, 2)

    def test_refresh_does_not_pin_an_older_depot_mapping(self):
        initial, _latest = self.setup_refresh(latest='5.3.2-4117081+++depot_marvel+S11.0_release-Marvel.usmap')
        self.assertTrue(self.run_worker()['checking'])
        self.assertEqual(C._load_config()['usmap'], initial['usmap'])
        R._download_usmap_file.assert_not_called()
        R._push_sse.assert_not_called()
        self.assertFalse(self.run_worker()['updated'])

    def test_refresh_keeps_an_explicit_custom_mapping(self):
        initial, _latest = self.setup_refresh(active='local-custom.usmap')
        self.assertTrue(self.run_worker()['checking'])
        self.assertEqual(C._load_config()['usmap'], initial['usmap'])
        R._download_usmap_file.assert_not_called()
        R._push_sse.assert_not_called()

    def test_manual_settings_saved_during_download_are_not_overwritten(self):
        def save_manual(_initial):
            C._save_config(usmap='chosen-in-settings.usmap', unrelated='new value')
        initial, _latest = self.setup_refresh(during_download=save_manual)
        self.assertTrue(self.run_worker()['checking'])
        saved = C._load_config()
        self.assertEqual(saved['usmap'], 'chosen-in-settings.usmap')
        self.assertEqual(saved['unrelated'], 'new value')
        self.assertEqual(saved['usmap_checked_game'], initial['usmap_checked_game'])
        R._push_sse.assert_not_called()

    def test_stale_mapping_does_not_start_duplicate_worker(self):
        result, threads = self.check_update(True, running=True)
        self.assertTrue(result['checking']); self.assertEqual(threads, 0)


if __name__ == '__main__':
    unittest.main()
