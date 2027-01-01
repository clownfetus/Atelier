# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Undo exactly the reviewed two-document save in a disposable project."""
import atexit
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_data = tempfile.TemporaryDirectory(prefix="atelier-pair-undo-")
atexit.register(_data.cleanup)
os.environ["ATELIER_DATA_DIR"] = _data.name
from atelier import config, paired_recovery, project_meta, storage

GAME = "Characters/1000/1000001/Materials/MI_Fabric_B"
LOBBY = "Characters/1000/1000001/Materials/Lobby/MI_Fabric_A"


class PairedRecovery(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(config.project_context(self.root))
        self.legacy = self.root / "MI_Fabric_B.json"
        self.original = b'{ "old" : 3.1000 }\r\n'
        self.legacy.write_bytes(self.original)
        self.other = self.root / (LOBBY + ".json")
        self.changes = [
            dict(path=self.legacy.name, before=hashlib.sha256(self.original).hexdigest(), data={"tint": .25}),
            dict(path=LOBBY + ".json", before=None, data={"tint": .25}),
        ]
        project_meta.set_asset_opts(self.root, GAME, {"color_inten": {"BaseTint": 2}, "dye_off": True})
        self.undo = paired_recovery.Receipt()

    def save(self):
        self.undo.capture(GAME, LOBBY, self.changes)
        storage.publish_project_json(self.root, self.changes)
        project_meta.set_asset_opts(self.root, GAME, {"color_inten": None})
        project_meta.set_asset_opts(self.root, LOBBY, {"color_inten": {"BaseTint": 3}})
        self.undo.expect_split(GAME, None)
        self.undo.expect_split(LOBBY, {"BaseTint": 3})
        return self.undo.finish()

    def test_original_bytes_absent_target_and_splits_restored_without_clobbering_other_options(self):
        key = self.save()
        project_meta.set_asset_opts(self.root, GAME, {"dye_off": False})
        project_meta.set_asset_opts(self.root, "Another", {"blank": True})
        result = paired_recovery.restore(key)
        self.assertEqual(result, {"game_rel": GAME, "lobby": LOBBY})
        self.assertEqual(self.legacy.read_bytes(), self.original)
        self.assertFalse(self.other.exists())
        self.assertEqual(project_meta.get_asset_opts(self.root, GAME), {"color_inten": {"BaseTint": 2}})
        self.assertEqual(project_meta.get_asset_opts(self.root, LOBBY), {})
        self.assertEqual(project_meta.get_asset_opts(self.root, "Another"), {"blank": True})
        with self.assertRaises(ValueError):
            paired_recovery.restore(key)

    def test_no_replay_in_another_project_or_after_expiry(self):
        key = self.save()
        with tempfile.TemporaryDirectory() as another, config.project_context(another):
            with self.assertRaises(ValueError):
                paired_recovery.restore(key)
        with patch.object(paired_recovery, "monotonic", return_value=10**16), self.assertRaises(ValueError):
            paired_recovery.restore(key)
        self.assertTrue(self.other.exists())

    def test_recreated_project_with_the_same_name_and_copied_files_is_different(self):
        import shutil
        key = self.save()
        with tempfile.TemporaryDirectory() as temp:
            backup = Path(temp) / "original"
            self.root.rename(backup)
            shutil.copytree(backup, self.root)
            with self.assertRaises(ValueError):
                paired_recovery.restore(key)
            self.assertTrue(self.other.exists())

    def test_unchanged_lobby_is_observed_but_not_rewritten_during_undo(self):
        self.other.parent.mkdir(parents=True)
        self.other.write_bytes(b'{"tint":0.25}')
        original = self.other.stat()
        changes = self.changes[:1]
        self.undo.capture(GAME, LOBBY, changes)
        storage.publish_project_json(self.root, changes)
        paired_recovery.restore(self.undo.finish())
        self.assertEqual(self.legacy.read_bytes(), self.original)
        self.assertEqual(self.other.stat().st_ino, original.st_ino)
        self.assertEqual(self.other.stat().st_mtime_ns, original.st_mtime_ns)

    def test_receipt_is_only_issued_once(self):
        self.assertTrue(self.save())
        self.assertIsNone(self.undo.finish())

    def test_later_material_or_new_exact_override_prevents_all_writes(self):
        key = self.save()
        exact = self.root / (GAME + ".json")
        exact.write_bytes(b'{"new":true}')
        before = self.legacy.read_bytes(), self.other.read_bytes()
        with self.assertRaises(ValueError):
            paired_recovery.restore(key)
        self.assertEqual((self.legacy.read_bytes(), self.other.read_bytes()), before)
        self.assertEqual(exact.read_bytes(), b'{"new":true}')

    def test_same_size_later_edit_in_other_form(self):
        key = self.save()
        newer = self.other.read_bytes().replace(b".25", b".75")
        self.other.write_bytes(newer)
        with self.assertRaises(ValueError):
            paired_recovery.restore(key)
        self.assertEqual(self.other.read_bytes(), newer)
        self.assertEqual(json.loads(self.legacy.read_bytes()), {"tint": .25})

    def test_independent_intensity_change_is_preserved(self):
        key = self.save()
        project_meta.set_asset_opts(self.root, LOBBY, {"color_inten": {"BaseTint": 9}})
        with self.assertRaises(ValueError):
            paired_recovery.restore(key)
        self.assertEqual(project_meta.get_asset_opts(self.root, LOBBY)["color_inten"], {"BaseTint": 9})
        self.assertTrue(self.other.exists())

    def test_no_receipt_if_save_did_not_finish_or_file_was_substituted(self):
        self.undo.capture(GAME, LOBBY, self.changes)
        self.assertIsNone(self.undo.finish())
        storage.publish_project_json(self.root, self.changes)
        self.other.write_bytes(b"modified")
        self.assertIsNone(self.undo.finish())

    def test_changed_or_out_of_scope_preimage_cannot_be_authorised(self):
        with self.assertRaises(ValueError):
            self.undo.capture(GAME, LOBBY, [dict(self.changes[0], path="../escape.json")])
        self.legacy.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.undo.capture(GAME, LOBBY, self.changes)

    def test_undo_failure_restores_both_files_and_options(self):
        key = self.save()
        before = self.legacy.read_bytes(), self.other.read_bytes(), project_meta.load(self.root)
        publish = storage._atomic_bytes
        failed = False

        def deny_first_metadata_write(path, data, **options):
            nonlocal failed
            if Path(path).name == "project.json" and not failed:
                failed = True
                raise OSError("metadata busy")
            publish(path, data, **options)

        with patch.object(storage, "_atomic_bytes", deny_first_metadata_write), self.assertRaises(OSError):
            paired_recovery.restore(key)
        self.assertTrue(failed)
        self.assertEqual((self.legacy.read_bytes(), self.other.read_bytes(), project_meta.load(self.root)), before)

    def test_symlink_retargeting_does_not_modify_either_file(self):
        # Hard links are also aliases, even when the new path resolves inside this project.
        key = self.save()
        shadow = self.root / "shadow.json"
        os.link(self.legacy, shadow)
        with self.assertRaises(ValueError):
            paired_recovery.restore(key)
        self.assertTrue(self.other.exists())
        self.assertEqual(shadow.read_bytes(), self.legacy.read_bytes())


if __name__ == "__main__":
    unittest.main()
