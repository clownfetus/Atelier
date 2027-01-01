# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Material publication checks in synthetic projects."""
import json
import unittest
from unittest.mock import patch

import test_material_document_guards as fixture
from atelier import project_meta
from atelier.handlers import material, texture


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


class InvalidReplacementSurface(unittest.TestCase):
    """A cached document may decode its parameters but have unreadable surface metadata."""
    def setUp(self):
        self.read_stock = material._original_document
        self.case = fixture.MaterialDocuments()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.case.path.write_bytes(self.case.independent)
        self.case.cached.write_bytes(self.case.original)
        self.options = {'color_inten': {'BaseTint': 2}}
        project_meta.set_asset_opts(self.case.project, fixture._SRC, self.options)
        self.enterContext(patch.object(material, '_original_document', self.read_stock))
        self.enterContext(patch.object(texture, 'ensure_work_base', return_value=None))
        self.enterContext(patch.object(texture, 'missing_reason', return_value='No other source'))

    def reject(self, source, operation):
        bad = fixture.stock(source)
        material._gn(bad['Exports'][0]['Data'], 'BasePropertyOverrides')['Value'] = None
        cached = self.case.cache / (source + '.json')
        cached.parent.mkdir(parents=True, exist_ok=True)
        cached.write_bytes(json.dumps(bad).encode())
        with self.assertRaises((ValueError, TypeError, AttributeError, RuntimeError)):
            operation()
        self.assertEqual(self.case.path.read_bytes(), self.case.independent)
        self.assertEqual(project_meta.get_asset_opts(self.case.project, fixture._SRC), self.options)

    def test_failed_reset_keeps_the_previous_material_and_options(self):
        self.reject(fixture._SRC, lambda: material.reset_material(fixture._SRC))

    def test_failed_replacement_keeps_the_previous_material_and_options(self):
        self.reject(fixture._DST, lambda: material.replace_material(fixture._SRC, fixture._DST))


if __name__ == '__main__':
    unittest.main(verbosity=2)
