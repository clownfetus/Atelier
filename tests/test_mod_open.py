# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Open a Mod cache checks with disposable containers and fixture unpacking."""
import hashlib
import os
from pathlib import Path
from subprocess import CompletedProcess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from atelier import config
from atelier.handlers import mod_open


class ModOpenUnpackTests(unittest.TestCase):
    def test_iostore_uses_full_dependency_scan(self):
        with tempfile.TemporaryDirectory() as root, \
                patch('atelier.tools.container_retoc', return_value='retoc'), \
                patch.object(config, 'PAKS', 'game-paks'), \
                patch.object(mod_open, '_retoc', return_value=(0, 0, '')) as retoc:
            out = str(Path(root) / 'unpacked')
            self.assertEqual(mod_open._unpack('cape.utoc', out), ([], None))
        retoc.assert_called_once_with('retoc', ['unpack', 'cape.utoc', '--game-paks-dir',
                                               'game-paks', '--full-iostore-check', '-o', out])

    def test_manifest_counts_package_names_and_ignores_unavailable_tool(self):
        with patch('atelier.tools.RETOC', 'stock-retoc'), \
                patch('atelier.hostos.native_tool', return_value='stock-retoc'), \
                patch('atelier.hostos.run_exe') as run:
            def emit(args, **kwargs):
                Path(args[-1]).write_text(contents, encoding='utf-8')
                return CompletedProcess(args, 0)

            run.side_effect = emit
            contents = '{"oplog":{"entries":[{"packagestoreentry":{"packagename":"/Game/A"}}]}}'
            self.assertEqual(mod_open._manifest_package_count('mod.utoc'), 1)
            self.assertIn('manifest', run.call_args.args[0])
            contents = 'not JSON'
            self.assertIsNone(mod_open._manifest_package_count('mod.utoc'))


class ModOpenCacheTests(unittest.TestCase):
    def setUp(self):
        data = self.enterContext(tempfile.TemporaryDirectory(prefix='atelier-mod-open-'))
        self.root = Path(data)
        self.enterContext(patch.multiple(config, _CACHE=str(self.root / 'cache'), USMAP='fixture.usmap',
                                         PAKS=str(self.root / 'game')))
        self.enterContext(patch('atelier.index.index_lookup', return_value={}))
        self.enterContext(patch('atelier.handlers.modlock.is_locked', return_value=False))
        self.enterContext(patch.object(mod_open, '_unpack', side_effect=self.unpack_fixture))

    @staticmethod
    def unpack_fixture(container, out):
        container = Path(container)
        if container.suffix == '.pak' and container.with_suffix('.utoc').is_file():
            return [], None
        payload = container.with_suffix('.ucas') if container.suffix == '.utoc' else container
        if not payload.is_file():
            return [], 'Missing fixture companion'
        target = Path(out, 'readme.txt')
        target.parent.mkdir(parents=True)
        target.write_bytes(payload.read_bytes())
        return [str(target)], None

    def inspect(self, source):
        result = mod_open.read_mod(str(source))
        self.assertTrue(result['ok'], result)
        return mod_open.present(result['manifest'])

    def test_reopening_loose_mod_reads_changed_companion_with_same_selected_file(self):
        selected = self.root / 'loose.pak'
        selected.write_bytes(b'unchanged selected pak')
        selected.with_suffix('.utoc').write_bytes(b'fixture container index')
        data = selected.with_suffix('.ucas')
        data.write_bytes(b'original data')
        before = self.inspect(selected)
        self.assertEqual(before['assets'][0]['size'], len(b'original data'))
        self.assertEqual(self.inspect(selected), before)

        updated = b'changed companion payload'
        data.write_bytes(updated)
        after = self.inspect(selected)
        self.assertNotEqual(after['key'], before['key'])
        self.assertEqual(after['assets'][0]['size'], len(updated))
        destination = self.root / 'saved'
        destination.mkdir()
        exported = mod_open.save_json(after['key'], str(destination), [after['assets'][0]['id']])
        self.assertEqual(Path(exported['path']).read_bytes(), updated)

    def test_numbered_payloads_remain_with_their_toc_and_invalidate_cached_reads(self):
        source = self.root / 'mod'
        source.mkdir()
        members = {'Skin.utoc': b'toc', 'Skin.ucas': b'first', 'SKIN_S1.UCAS': b'second'}
        for name, content in members.items():
            (source / name).write_bytes(content)
        archive = self.root / 'bundle.zip'
        with zipfile.ZipFile(archive, 'w') as package:
            for name, content in reversed(list(members.items())):
                package.writestr('folder/' + name, content)

        def unpack(toc, out):
            target = Path(out, 'partition.txt')
            target.parent.mkdir(parents=True)
            target.write_bytes(Path(toc).with_name('package_s1.ucas').read_bytes())
            return [str(target)], None

        with patch.object(mod_open, '_unpack', side_effect=unpack):
            for picked in (source, source / 'Skin.utoc', source / 'SKIN_S1.UCAS', archive):
                with self.subTest(picked=picked):
                    result = self.inspect(picked)
                    self.assertEqual(result['assets'][0]['size'], len(b'second'))
            before = self.inspect(source / 'Skin.utoc')
            (source / 'SKIN_S1.UCAS').write_bytes(b'changed secondary partition')
            after = self.inspect(source / 'Skin.utoc')
            self.assertNotEqual(before['key'], after['key'])
            self.assertEqual(after['assets'][0]['size'], len(b'changed secondary partition'))

    def test_zip_and_standalone_pak_keep_existing_cache_identities_and_reopen(self):
        pak = self.root / 'legacy.pak'
        pak.write_bytes(b'legacy fixture')
        archive = self.root / 'archived.zip'
        with zipfile.ZipFile(archive, 'w') as package:
            package.writestr('folder/legacy.pak', b'standalone in archive')
        for path, size in ((pak, len(b'legacy fixture')), (archive, len(b'standalone in archive'))):
            with self.subTest(path=path.name):
                stat = path.stat()
                seed = '\n'.join((str(mod_open.VERSION), os.path.normcase(os.path.realpath(path)), str(stat.st_size),
                                  str(stat.st_mtime_ns), 'fixture.usmap'))
                legacy_key = hashlib.sha256(seed.encode()).hexdigest()[:24]
                opened = self.inspect(path)
                self.assertEqual(opened['key'], legacy_key)
                self.assertEqual(opened['assets'][0]['size'], size)
                with patch.object(mod_open, '_unpack', side_effect=AssertionError('Cache was bypassed')):
                    self.assertEqual(self.inspect(path), opened)

    def test_reopen_after_game_or_mapping_update_refreshes_the_manifest(self):
        pak = self.root / 'old.pak'
        pak.write_bytes(b'mod')
        mapping = self.root / 'local.usmap'
        mapping.write_bytes(b'first')
        with patch.object(config, 'USMAP', str(mapping)):
            first = self.inspect(pak)
            mapping.write_bytes(b'replacement')
            second = self.inspect(pak)
            self.assertNotEqual(first['key'], second['key'])
            with patch.object(config, 'usmap_game_fingerprint', return_value='updated'):
                self.assertNotEqual(second['key'], self.inspect(pak)['key'])

    def test_only_unconnected_historical_textures_suggest_repair(self):
        old = 'Characters/1001/Textures/T_Old'
        asset = {'kind': 'texture', 'how': 'add', 'game_rel': old}
        material = {'kind': 'material', 'game_rel': 'Characters/1001/MI_Head',
                    'references': [{'where': 'mod', 'path': '/Game/Marvel/' + old}]}
        with patch('atelier.handlers.texture_repair._history', return_value={old: []}):
            def shown(*assets):
                return mod_open.present({'assets': list(assets)})['assets'][0].get('repair_suggested')
            self.assertTrue(shown(asset))
            self.assertFalse(shown(asset, material))
            self.assertFalse(shown({**asset, 'game_rel': 'Atelier/Custom/T_User'}))

    def test_mixed_folder_offers_each_package_with_distinct_cache_identity(self):
        folder = self.root / 'Mixed.Mods'
        folder.mkdir()
        archive = folder / 'archived.zip'
        with zipfile.ZipFile(archive, 'w') as package:
            package.writestr('sub/item.pak', b'archived')
        (folder / 'loose.pak').write_bytes(b'loose')
        picker = mod_open.read_mod(str(folder))
        self.assertEqual([item['name'] for item in picker['choices']],
                         ['archived.zip / sub/item.pak', 'loose.pak'])
        keys = set()
        for item, expected in zip(picker['choices'], (len(b'archived'), len(b'loose'))):
            opened = mod_open.read_mod(str(folder), selection=item['id'])['manifest']
            self.assertEqual(opened['assets'][0]['size'], expected)
            keys.add(opened['key'])
        self.assertEqual(len(keys), 2)

    def test_read_rejects_an_archive_over_the_expanded_limit(self):
        archive = self.root / 'large.zip'
        with zipfile.ZipFile(archive, 'w') as package:
            package.writestr('content/item.pak', b'large fixture')
        with patch('atelier.mod_archive.MAX_EXPANDED_BYTES', 3):
            result = mod_open.read_mod(str(archive))
        self.assertFalse(result['ok'])
        self.assertIn('limit', result['error'])

    def test_selected_package_keeps_its_own_legacy_password(self):
        archive = self.root / 'locked.zip'
        with zipfile.ZipFile(archive, 'w') as package:
            package.writestr('public.pak', b'ordinary fixture')
            package.writestr('private.pak', b'mod fixtureUE5SCOtercesUE5SCO')
        result = mod_open.read_mod(str(archive))
        private, public = [choice['id'] for choice in result['choices']]
        self.assertTrue(mod_open.read_mod(str(archive), selection=public)['ok'])
        self.assertTrue(mod_open.read_mod(str(archive), selection=private)['locked'])
        self.assertTrue(mod_open.read_mod(str(archive), 'secret', private)['ok'])
        self.assertTrue(mod_open.read_mod(str(archive), selection=private)['locked'])


if __name__ == '__main__':
    unittest.main()
