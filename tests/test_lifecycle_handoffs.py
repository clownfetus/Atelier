# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Inspect only names and reveal only saved files; no viewer, Blender or Steam process."""
import atexit
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import zipfile

from bottle import Bottle

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
scratch = tempfile.TemporaryDirectory(prefix='atelier-intake-fixture-')
atexit.register(scratch.cleanup)
os.environ['ATELIER_DATA_DIR'] = scratch.name
from atelier.handlers import meshport, meshedit, mod_open
from atelier.web import routes_mesh_blender as routes


class HandoffTests(unittest.TestCase):
    def test_preview_is_bounded_and_does_not_decompress_or_trust_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory, 'backup.zip')
            for unsafe in ('../other/.atelier/project.json', 'C:/other/Body.png'):
                with zipfile.ZipFile(archive, 'w') as z:
                    z.writestr(unsafe, 'rejected')
                    z.writestr('Project/.atelier/project.json', 'not parsed')
                with patch.object(zipfile.ZipFile, 'open', side_effect=AssertionError('Opened a member')):
                    with self.assertRaisesRegex(ValueError, 'invalid file path'):
                        mod_open._project_zip_inventory(str(archive))
            with zipfile.ZipFile(archive, 'w') as z:
                z.writestr('Project/.atelier/project.json', 'not parsed')
                for index in range(120):
                    z.writestr(f'Project/Body{index}.png', 'not decoded')
            with patch.object(zipfile.ZipFile, 'open', side_effect=AssertionError('Opened a member')):
                inventory = mod_open._project_zip_inventory(str(archive))
            self.assertEqual(inventory['projects'], 1)
            self.assertEqual(inventory['files'], 121)
            self.assertEqual(len(inventory['sample']), 100)
            self.assertEqual(inventory['sample'][0], 'Project/.atelier/project.json')

    def test_reveal_resolves_from_mesh_without_opening_blender(self):
        host = Mock()
        endpoint = routes.register(Bottle(), SimpleNamespace(hostos=host, CNW=0))['api_model_blender_open']
        body = {'game_rel': 'Characters/Fixture/Body', 'reveal': True, 'path': 'ignored'}
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(routes, 'request', SimpleNamespace(json=body)), \
             patch.object(routes, 'subprocess') as process, \
             patch.object(meshedit, 'find_blender') as renderer, \
             patch.object(meshport, 'destination', return_value=Path(directory, 'Fixture.blend')) as destination:
            with self.assertRaisesRegex(ValueError, 'Export this model'):
                endpoint()
            host.reveal.assert_not_called()
            destination.return_value.write_bytes(b'fixture')
            self.assertEqual(endpoint(), {'ok': True})
            destination.assert_called_with(body['game_rel'])
            host.reveal.assert_called_once_with(str(destination.return_value), select=True)
            body['reveal'] = 'true'
            with self.assertRaisesRegex(ValueError, 'true or false'):
                endpoint()
            renderer.assert_not_called()
            process.Popen.assert_not_called()


if __name__ == '__main__':
    unittest.main()
