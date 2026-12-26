"""Independent valid Open a Mod publication in a synthetic project."""
import json
import unittest

import test_material_document_guards as fixture
from atelier.handlers import material


class OpenModPublication(unittest.TestCase):
    def test_verified_current_material_imports_without_competing_changes(self):
        case = fixture.MaterialDocuments()
        self.addCleanup(case.doCleanups)
        case.setUp()
        case.path.write_bytes(case.original)
        incoming = json.loads(case.independent)
        expected = material._mat_params(incoming)
        self.assertNotEqual(expected, material._mat_params(json.loads(case.original)))
        material.import_mod_material(fixture._SRC, incoming, {}, complete=True)
        self.assertEqual(material._mat_params(json.loads(case.path.read_bytes())), expected)
        self.assertFalse(case.flat.exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)
