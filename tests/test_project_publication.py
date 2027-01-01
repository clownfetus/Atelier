# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""A later edit never belongs to an earlier writer's rollback."""
import hashlib
import json
import sys
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atelier import storage


class ProjectPublication(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.first, self.second = (self.root / (n + '.json') for n in ('A', 'B'))
        self.first.write_bytes(b'original')
        self.before = hashlib.sha256(b'original').hexdigest()

    def test_project_identity_tracks_the_directory_not_its_contents_or_name(self):
        project = self.root / 'one'
        project.mkdir()
        identity = storage.project_identity(project)
        (project / 'edit').touch()
        self.assertEqual(storage.project_identity(project), identity)
        project.rename(self.root / 'previous')
        with self.assertRaises(OSError):
            storage.project_identity(project)
        project.mkdir()
        self.assertNotEqual(storage.project_identity(project), identity)
        with self.assertRaises(ValueError):
            storage.project_identity(self.first)

    def batch(self, *, existing=False):
        return [{'path': p.name, 'before': self.before if p == self.first or existing else None,
                 'data': {'version': 2}} for p in (self.first, self.second)]

    def _interrupted_commit(self):
        write = storage.atomic_json

        def interrupt(path, data, *args, **kwargs):
            if Path(path).name == 'journal.json' and data['state'] == 'committed':
                raise KeyboardInterrupt()
            write(path, data, *args, **kwargs)

        with patch.object(storage, 'atomic_json', interrupt), self.assertRaises(KeyboardInterrupt):
            storage.publish_project_json(self.root, self.batch())
        return next((self.root / '.atelier/transactions').iterdir())

    def _displaced_edit(self, index, target):
        folder = self._interrupted_commit()
        displaced = folder / f'{index}.rollback'
        rename = storage.os.rename

        def replace_during_rollback(source, dest):
            if Path(dest) == displaced:
                writer = self.root / 'other'
                writer.write_bytes(b'independent')
                writer.replace(target)
                rename(source, dest)
                raise PermissionError('temporary lock on displaced file')
            rename(source, dest)

        with patch.object(storage.os, 'rename', replace_during_rollback), self.assertRaises(PermissionError):
            storage.recover_project_writes(self.root)
        version = storage._revision(displaced)
        self.assertEqual(displaced.read_bytes(), b'independent')
        with self.assertRaises(storage.PublicationRecoveryError):
            storage.recover_project_writes(self.root)
        self.assertEqual(storage._revision(displaced), version)
        self.assertTrue((folder / 'journal.json').exists())
        self.assertFalse(target.exists())

    def test_retry_preserves_displaced_edit_to_existing_file(self):
        self._displaced_edit(0, self.first)

    def test_retry_preserves_displaced_edit_to_new_file(self):
        self._displaced_edit(1, self.second)

    def test_recheck_backup_after_displacement_before_restoring(self):
        folder = self._interrupted_commit()
        backup = folder / '0.bak'
        rename = storage.os.rename

        def change_after_move(source, dest):
            rename(source, dest)
            if Path(dest) == folder / '0.rollback':
                backup.write_bytes(b'changed')

        with patch.object(storage.os, 'rename', change_after_move), self.assertRaises(storage.PublicationRecoveryError):
            storage.recover_project_writes(self.root)
        self.assertFalse(self.first.exists())
        self.assertTrue((folder / '0.rollback').exists())
        backup.write_bytes(b'original')
        storage.recover_project_writes(self.root)
        self.assertEqual(self.first.read_bytes(), b'original')
        self.assertFalse(self.second.exists())

    def test_restore_that_cannot_be_verified_stays_blocked_on_restart(self):
        folder = self._interrupted_commit()
        place = storage._place

        def change_during_restore(source, target):
            if Path(source) == folder / '0.bak':
                Path(source).write_bytes(b'changed')
            place(source, target)

        with patch.object(storage, '_place', change_during_restore), self.assertRaises(storage.PublicationRecoveryError):
            storage.recover_project_writes(self.root)
        with self.assertRaises(storage.PublicationRecoveryError):
            storage.recover_project_writes(self.root)
        self.assertTrue((folder / '0.rollback').is_file())
        self.assertTrue((folder / 'journal.json').is_file())

    def test_later_change_after_first_write_aborts_the_entire_batch(self):
        write = storage.atomic_json
        def edit_after_first(path, *args, **kwargs):
            write(path, *args, **kwargs)
            if Path(path) == self.first:
                self.first.write_bytes(b'later')
        with patch.object(storage, 'atomic_json', edit_after_first), self.assertRaises(RuntimeError):
            storage.publish_project_json(self.root, self.batch())
        self.assertEqual(self.first.read_bytes(), b'later')
        self.assertFalse(self.second.exists())

    def test_conflicting_old_target_is_preserved(self):
        self.second.write_bytes(b'original')
        write = storage.atomic_json
        def another_writer(path, *args, **kwargs):
            if Path(path) == self.second:
                self.second.write_bytes(b'new owner')
            write(path, *args, **kwargs)
        with patch.object(storage, 'atomic_json', another_writer), self.assertRaises(RuntimeError):
            storage.publish_project_json(self.root, self.batch(existing=True))
        self.assertEqual(self.first.read_bytes(), b'original')
        self.assertEqual(self.second.read_bytes(), b'new owner')

    def test_late_creator_that_matches_planned_bytes_is_not_a_rolled_back_write(self):
        write = storage.atomic_json
        def fail(path, *args, **kwargs):
            write(path, *args, **kwargs)
            if Path(path) == self.first:
                self.second.write_bytes(self.first.read_bytes())
                raise OSError('other operation')
        with patch.object(storage, 'atomic_json', fail), self.assertRaises(OSError):
            storage.publish_project_json(self.root, self.batch())
        self.assertEqual(self.first.read_bytes(), b'original')
        self.assertEqual(json.loads(self.second.read_bytes()), {'version': 2})

    def test_restart_preserves_replaced_and_unwritten_files(self):
        write = storage.atomic_json
        def crash(path, *args, **kwargs):
            write(path, *args, **kwargs)
            if Path(path) == self.first:
                raise KeyboardInterrupt()
        with patch.object(storage, 'atomic_json', crash), self.assertRaises(KeyboardInterrupt):
            storage.publish_project_json(self.root, self.batch())
        self.first.write_bytes(b'edited after restart')
        self.second.write_bytes(b'independent')
        storage.recover_project_writes(self.root)
        self.assertEqual(self.first.read_bytes(), b'edited after restart')
        self.assertEqual(self.second.read_bytes(), b'independent')
        self.assertFalse(list((self.root / '.atelier/transactions').iterdir()))

    def test_json_guard_rejects_a_new_override_at_commit(self):
        calls = []
        def check():
            calls.append(self.second.exists())
            if self.second.exists():
                raise RuntimeError('Overlay changed')
        with self.assertRaisesRegex(RuntimeError, 'Overlay changed'):
            storage.publish_project_json(self.root, self.batch(), verify=check)
        self.assertEqual(calls, [False, True])
        self.assertEqual(self.first.read_bytes(), b'original')
        self.assertFalse(self.second.exists())

    def test_source_guard_runs_at_first_write_and_before_commit(self):
        source = self.root / 'source'
        source.write_bytes(b'new image')
        calls = []
        def check():
            calls.append(self.first.read_bytes())
            if len(calls) == 2:
                raise RuntimeError('Source changed')
        with self.assertRaisesRegex(RuntimeError, 'Source changed'):
            storage.publish_project_files(self.root, [
                {'path': self.first.name, 'source': source, 'before': self.before}], verify=check)
        self.assertEqual(calls, [b'original', b'new image'])
        self.assertEqual(self.first.read_bytes(), b'original')

    def test_cancel_at_commit_restores_prior_bytes_immediately(self):
        from atelier.jobs import Cancelled
        source = self.root / 'image'
        source.write_bytes(b'edited')
        def check():
            if self.first.read_bytes() == b'edited':
                raise Cancelled()
        with self.assertRaises(Cancelled):
            storage.publish_project_files(self.root, [
                {'path': self.first.name, 'source': source, 'before': self.before}], verify=check)
        self.assertEqual(self.first.read_bytes(), b'original')
        self.assertFalse(list((self.root / '.atelier/transactions').iterdir()))

    def test_restart_rolls_back_removal_and_successful_write(self):
        self.second.write_bytes(b'original')
        write = storage.atomic_json
        def crash(path, data, *args, **kwargs):
            if Path(path).name == 'journal.json' and data['state'] == 'committed':
                raise KeyboardInterrupt()
            write(path, data, *args, **kwargs)
        staged = self.root / 'staged'
        staged.write_bytes(b'changed')
        changes = [{'path': self.first.name, 'before': self.before, 'remove': True},
                   {'path': self.second.name, 'before': self.before, 'source': staged}]
        with patch.object(storage, 'atomic_json', crash), self.assertRaises(KeyboardInterrupt):
            storage.publish_project_files(self.root, changes)
        self.assertFalse(self.first.exists())
        self.assertEqual(self.second.read_bytes(), b'changed')
        storage.recover_project_writes(self.root)
        self.assertTrue(all(p.read_bytes() == b'original' for p in (self.first, self.second)))


if __name__ == '__main__':
    unittest.main()
