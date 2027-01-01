# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Project settings/backups never masquerade as externally changed edited assets."""
import atexit
import os
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_data = tempfile.TemporaryDirectory(prefix='atelier-file-events-')
os.environ['ATELIER_DATA_DIR'] = _data.name
from atelier.web import routes as R


def cleanup():
    R.shutdown(5)
    _data.cleanup()


atexit.register(cleanup)


class ProjectFileEvents(unittest.TestCase):
    def setUp(self):
        self.root = Path(_data.name, 'project')
        self.handler = R._png_handler
        self.pushed = threading.Event()
        self.push = Mock(side_effect=lambda payload: self.pushed.set())
        for replacement in (
            patch.object(self.handler, '_get_import_root', lambda: str(self.root)),
            patch.object(self.handler, '_push_sse', self.push),
        ):
            replacement.start()
            self.addCleanup(replacement.stop)
        self.addCleanup(self.handler.cancel_pending)

    def event(self, relative):
        return SimpleNamespace(is_directory=False, src_path=str(self.root / relative))

    def write_png(self, relative):
        event = self.event(relative)
        path = Path(event.src_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new('RGBA', (2, 2)).save(path)
        return event, str(path.stat().st_mtime_ns)

    def test_metadata_and_backup_deletes_do_not_refresh_the_asset_list(self):
        for name in ('.atelier/project.json', '.atelier/backups/MI_Body.json', '.atelier-trash/deleted/MI_Body.json'):
            with self.subTest(name=name):
                self.handler.on_deleted(self.event(name))
                self.push.assert_not_called()

    def test_modified_backup_images_do_not_report_texture_edits(self):
        event, _ = self.write_png('.atelier/backups/T_Body.png')
        self.handler.on_modified(event)
        self.assertFalse(self.handler._timers)
        self.push.assert_not_called()

    def test_real_asset_deletion_still_refreshes_the_list(self):
        self.handler.on_deleted(self.event('Fixture/MI_Body.json'))
        self.push.assert_called_once_with({'asset_removed': True})

    def test_real_external_texture_edits_still_reach_the_ui(self):
        event, version = self.write_png('Fixture/T_Body.png')
        self.handler.on_modified(event)
        self.assertTrue(self.pushed.wait(3))
        self.push.assert_called_once_with({'file_changed': True, 'token': R.token('Fixture/T_Body'),
                                          'game_rel': 'Fixture/T_Body', 'ver': version, 'project': self.root.name})

    def test_project_location_can_itself_be_named_like_a_metadata_directory(self):
        self.root = Path(_data.name, '.atelier', 'project')
        event, _ = self.write_png('Fixture/T_Elsewhere.png')
        self.handler.on_modified(event)
        self.assertTrue(self.pushed.wait(3))
        self.handler.on_deleted(self.event('Fixture/MI_Elsewhere.json'))
        self.assertEqual(self.push.call_count, 2)


if __name__ == '__main__':
    unittest.main(verbosity=2)
