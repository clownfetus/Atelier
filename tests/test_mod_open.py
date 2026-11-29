"""Open a Mod cache checks with disposable containers and fixture unpacking."""
import hashlib
import os
from pathlib import Path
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


class ModOpenCacheTests(unittest.TestCase):
    def setUp(self):
        data = self.enterContext(tempfile.TemporaryDirectory(prefix='atelier-mod-open-'))
        self.root = Path(data)
        self.enterContext(patch.multiple(config, _CACHE=str(self.root / 'cache'), USMAP='fixture.usmap'))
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


if __name__ == '__main__':
    unittest.main()
