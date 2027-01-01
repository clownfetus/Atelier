# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import unittest
from atelier.handlers import material_ball

class MaterialPreviewKindTest(unittest.TestCase):
    def test_texture_driven_material_never_uses_a_sphere(self):
        for name in ('BaseColor', 'DyeingTexture', 'XKTexMask', 'UnknownPackedMap'):
            payload = {'textures': {name: 'Characters/Fixture/T'}, 'texture_sources': []}
            result = material_ball.contextual_preview(payload, lambda _: True, 'fixture')
            self.assertEqual(result['previewKind'], 'model')
            self.assertFalse(result['ok'])
            self.assertIn('Assembly', result['reason'])
            self.assertIn('Model Studio', result['reason'])
            self.assertNotIn('its verified surface', result['reason'])
            self.assertNotIn('maps', result)
            self.assertEqual(result['hasColourId'], name == 'DyeingTexture')

    def test_custom_or_inferred_texture_source_cannot_be_mistaken_for_property_only(self):
        for custom in (True, False):
            payload = {'textures': {}, 'texture_sources': [{'slot':'Paint', 'custom':custom, 'game_rel':'T'}]}
            self.assertEqual(material_ball.contextual_preview(payload, lambda _: True, 'fixture')['previewKind'], 'model')

    def test_unknown_untextured_material_does_not_invent_a_sphere(self):
        payload = {'surface': {'parent': 'M_Unknown', 'parent_path': 'M_Unknown', 'blend_mode':'opaque'}}
        result = material_ball.contextual_preview(payload, lambda _: True, 'fixture')
        self.assertFalse(result['ok'])
        self.assertNotEqual(result['previewKind'], 'model')
        self.assertNotIn('maps', result)

if __name__ == '__main__':
    unittest.main()
