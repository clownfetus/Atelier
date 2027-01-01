# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Regression checks for ZIP and upload handling. All quotas use tiny fixtures."""
import atexit
from io import BytesIO
import os
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
scratch = TemporaryDirectory(prefix='atelier-archive-checks-')
os.environ['ATELIER_DATA_DIR'] = scratch.name
atexit.register(scratch.cleanup)
from atelier import mod_archive, mod_inputs
from atelier.handlers import audio_tools, modlock, repatch


def archive(*entries, method=zipfile.ZIP_STORED):
    stream = BytesIO()
    with zipfile.ZipFile(stream, 'w', compression=method) as output:
        for name, data in entries:
            output.writestr(name, data)
    return stream.getvalue()


def upload(name, data):
    return SimpleNamespace(raw_filename=name, filename=name, file=BytesIO(data))


class ArchiveLimits(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(dir=scratch.name)))
        self.source = self.root / 'test.zip'
        self.enterContext(patch.object(audio_tools, 'available', return_value=True))
        self.enterContext(patch.object(audio_tools, '_settings', return_value={}))
        self.native = self.enterContext(patch.object(audio_tools, '_native', return_value={}))
        self.enterContext(patch.object(audio_tools.tempfile, 'tempdir', str(self.root)))

    def reject_audio(self, **uploads):
        with self.assertRaises(ValueError):
            audio_tools.run('merge', {}, uploads)
        self.native.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_audio_refuses_unsafe_entries_including_ignored_members_before_read(self):
        link = zipfile.ZipInfo('link.wem')
        link.external_attr = stat.S_IFLNK << 16
        reparse = zipfile.ZipInfo('link.txt')
        reparse.external_attr = stat.FILE_ATTRIBUTE_REPARSE_POINT
        for name in ('Folder/CLIP.wem', 'CON.dat', 'bad/../other.txt', '/absolute.wav',
                     'deep/' * 33 + 'clip.wem', link, reparse):
            with self.subTest(name=name):
                payload = archive(('folder/clip.wem', b'valid'), (name, b'bad'))
                with patch.object(zipfile.ZipFile, 'open', side_effect=AssertionError('read a member')):
                    self.reject_audio(priority=[upload('set.zip', payload)])

    def test_encrypted_member_is_rejected_even_in_an_ignored_format(self):
        payload = archive(('clip.wem', b'voice'), ('art.png', b'ignored'))
        entries = zipfile.ZipFile.infolist

        def flagged(archive):
            members = entries(archive)
            members[-1].flag_bits |= 1
            return members

        with patch.object(zipfile.ZipFile, 'infolist', flagged):
            self.reject_audio(priority=[upload('set.zip', payload)])

    def test_overlapping_upload_and_archive_paths_are_rejected_on_all_hosts(self):
        payload = archive(('EN/clip.wem', b'first'))
        self.reject_audio(priority=[upload('set.zip', payload), upload('SET/en/CLIP.wem', b'second')])

    def test_unsupported_compression_and_broken_archives_return_input_errors(self):
        for payload in (archive(('clip.wem', b'voice'), method=zipfile.ZIP_BZIP2), b'incomplete'):
            with self.subTest(size=len(payload)):
                self.reject_audio(priority=[upload('set.zip', payload)])

    def test_upload_bytes_are_shared_across_groups_and_authoring_fields(self):
        with patch.object(audio_tools, 'MAX_UPLOAD_BYTES', 6, create=True):
            self.reject_audio(priority=[upload('a.pak', b'1234')], secondary=[upload('b.pak', b'567')])
            with self.assertRaises(ValueError):
                audio_tools.run('stage_authoring', {'layers': [{}], 'voices': [{}]},
                                {'audio': [upload('x.wav', b'1234')]})
            self.native.assert_not_called()

    def test_member_and_byte_limits_are_shared_across_archives(self):
        first = upload('first.zip', archive(('A.wem', b'1234')))
        second = upload('second.zip', archive(('B.wem', b'5678')))
        with patch.object(mod_archive, 'MAX_ENTRIES', 1):
            self.reject_audio(priority=[first], secondary=[second])
        with patch.object(audio_tools, 'MAX_EXPANDED_BYTES', 7, create=True):
            self.reject_audio(priority=[first], secondary=[second])

    def test_valid_audio_zip_preserves_nested_names_and_skips_unrelated_files(self):
        def native(request, work):
            self.assertEqual(Path(request['priority']).read_bytes(), b'voice')
            self.assertEqual(Path(request['priority']).relative_to(work).as_posix(), 'priority/set/en/clip.wem')
            self.assertFalse(list(work.rglob('*.png')))
            return {}

        self.native.side_effect = native
        payload = archive(('en/', b''), ('en/clip.wem', b'voice'), ('art.png', b'image'),
                          method=zipfile.ZIP_DEFLATED)
        result = audio_tools.run('merge', {}, {'priority': [upload('set.zip', payload)]})
        self.assertTrue(result['ok'])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_stream_exceeding_declared_size_discards_audio_and_repatch_work(self):
        payload = archive(('one.pak', b'first'), ('two.pak', b'last'))
        with patch.object(zipfile.ZipFile, 'open', side_effect=lambda *args: BytesIO(b'first')):
            self.reject_audio(priority=[upload('set.zip', payload)])
            self.source.write_bytes(payload)
            with self.assertRaises(ValueError):
                repatch._resolve_source(str(self.source), str(self.root))
        self.assertFalse((self.root / 'src').exists())

    def test_truncated_archive_stream_is_not_passed_to_native_tools(self):
        payload = archive(('one.pak', b'first'))
        with patch.object(zipfile.ZipFile, 'open', return_value=BytesIO(b'abc')):
            self.reject_audio(priority=[upload('set.zip', payload)])

    def test_invalid_container_is_reported_by_the_package_reader(self):
        self.source.write_bytes(archive(('one.pak', b'first')))
        package, = mod_inputs.catalog(str(self.source))
        with patch.object(zipfile.ZipFile, 'open', side_effect=zipfile.BadZipFile('missing data')):
            with self.assertRaises(ValueError):
                mod_inputs.stage(package, str(self.root / 'stage'))

    def test_selected_package_quota_failure_removes_partial_stage(self):
        self.source.write_bytes(archive(('one.pak', b'a')))
        work = self.root / 'work'
        with patch.object(zipfile.ZipFile, 'open', return_value=BytesIO(b'long')):
            result = repatch.repatch_mod(str(self.source), str(self.root / 'out'),
                                         cooked_repair={}, work_dir=str(work))
        self.assertFalse(result['ok'])
        self.assertIn('size', result['error'])
        self.assertFalse((work / 'src').exists())

    def test_zip_limits_cover_audio_scan_repatch_and_package_discovery(self):
        payload = archive(('a.pak', b'a' * 500), ('b.ucas', b'12345'), method=zipfile.ZIP_DEFLATED)
        for limit, value in (('MAX_ENTRIES', 1), ('MAX_COMPRESSION_RATIO', 2), ('MAX_MEMBER_BYTES', 499)):
            with self.subTest(limit=limit), patch.object(mod_archive, limit, value, create=True):
                self.source.unlink(missing_ok=True)
                self.reject_audio(priority=[upload('set.zip', payload)])
                self.source.write_bytes(payload)
                for reader in (modlock.lock_code, mod_inputs.catalog):
                    with self.subTest(reader=reader), self.assertRaises(ValueError):
                        reader(str(self.source))
                with self.assertRaises(ValueError):
                    repatch._resolve_source(str(self.source), str(self.root))
                self.assertFalse((self.root / 'src').exists())

    def test_repatch_counts_all_zips_in_a_folder_and_removes_partial_extraction(self):
        folder = self.root / 'in'
        folder.mkdir()
        (folder / 'a.zip').write_bytes(archive(('a.utoc', b'1234')))
        (folder / 'b.zip').write_bytes(archive(('b.utoc', b'5678')))
        with patch.object(repatch, '_MAX_ZIP_BYTES', 6):
            with self.assertRaises(ValueError):
                repatch._resolve_source(str(folder), str(self.root))
        self.assertFalse((self.root / 'src').exists())

    def test_marker_scan_handles_both_tags_split_across_chunks(self):
        data = b'12345' + modlock.TAG + b'terces' + modlock.TAG + b'trailing'
        self.source.write_bytes(archive(('mod.ucas', data)))
        with patch.object(mod_archive, '_BLOCK', 7), patch.object(zipfile.ZipFile, 'read',
                                                                  side_effect=AssertionError('whole member')):
            self.assertEqual(modlock.lock_code(str(self.source)), 'terces')
            self.assertTrue(modlock.unlock(str(self.source), 'secret'))


if __name__ == '__main__':
    unittest.main()
