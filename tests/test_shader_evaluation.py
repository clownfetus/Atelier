# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Synthetic surface and saved-palette proofs. No game assets required."""
import os
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_data = tempfile.TemporaryDirectory(prefix='shader-evaluation-')
os.environ['ATELIER_DATA_DIR'] = _data.name
from atelier import shader_evaluation as se
from atelier.shader_slice import Program, Unsupported

ASSET = 'Characters/1000/1000001/Materials/MI_Body'


def tex(name='BaseColor', **metadata):
    return dict(name=name, path='Characters/Common/Textures/T_' + name, group=0, index=-1,
                association='GlobalParameter', sampler='SSM_FromTextureAsset',
                metadata=dict(dict(width=512, height=512, format='PF_DXT1', srgb=True,
                                   filter='TF_Default', address_x='TA_Wrap', address_y='TA_Wrap'), **metadata))


def swatch(slot=3):
    return Program(3, (('uniform', (slot, 1, 2)), ('texture', (6, 1)), ('fmul', (0, 1))),
                   (2, 1, 0), ((slot, 1, 2),), ((6, 0),), (), 3)


class Recipe(unittest.TestCase):
    def setUp(self):
        self.trace = dict(parameters={'Tint': dict(value=[.4, .7, .5, 0], origin='default', source=None, kind='Vector')},
                          runtime_candidates={}, sources={1: (None, None, ('Tint', 2), None)})

    def test_uses_exact_binding_and_preserves_channel(self):
        row = se.bind_output(swatch(), ('View', 'Scene', 'Base', 'Material'), {6: tex()}, self.trace)
        self.assertEqual(row['inputs'][0]['name'], 'BaseColor')
        self.assertEqual(row['lanes'], [['Tint', 2]])
        self.assertEqual(row['parameters']['Tint']['value'], [.4, .7, .5, 0])
        self.assertIn('oracleColour', row['glsl'])
        self.assertNotIn('dx.op', row['glsl'])

    def test_unresolved_lane_scene_state_wrong_source_and_bad_texture_all_fall_back(self):
        for program, textures, trace in [
                (swatch(1), {6: tex()}, self.trace),
                (swatch(), {6: tex()}, dict(self.trace, sources={})),
                (swatch(), {6: tex('SpecularTexture')}, self.trace),
                (swatch(), {6: tex(width=1000000)}, self.trace),
                (swatch(), {6: tex(srgb=None)}, self.trace),
                (swatch(), {6: tex(address_y='TA_Mirror')}, self.trace),
                (swatch(), {}, self.trace)]:
            with self.subTest(textures=textures), self.assertRaises(Unsupported):
                se.bind_output(program, ('View', 'Scene', 'Base', 'Material'), textures, trace)

    def test_point_mask_respects_sampler_source_and_srgb(self):
        m = tex('DyeingTexture', filter='TF_Nearest', srgb=False, format='PF_DXT5')
        self.assertTrue(se.texture_input(m)['nearest'])
        self.assertFalse(se.texture_input(m)['srgb'])
        m['sampler'] = 'SSM_Wrap_WorldGroupSettings'
        self.assertFalse(se.texture_input(m)['nearest'])

    def test_depth_input_only_when_dithering_is_disabled_on_the_same_lane(self):
        p = Program(0, (('texture', (2, 0)),), (0, 0, 0), (), ((2, 0),), (), 1, ((1, 4, 2), .35))
        trace = dict(sources={4: (None, None, ('UseDitherOpacity', 0), None)}, slots={4: (1, 1, 0., 0)})
        def bind(t):
            return se.bind_output(p, ('View', 'Material'), {2: tex('OpacityMask', srgb=False)}, t, name='cutout')
        row = bind(trace)
        self.assertEqual((row['threshold'], row['data'], row['parameters']), (.35, True, {}))
        with self.assertRaises(Unsupported):
            bind(dict(trace, slots={4: (0, 0, .25, 0)}))
        with self.assertRaises(Unsupported):
            bind(dict(trace, sources={4: (None, None, ('Other', 0), None)}))

    def test_only_a_verified_normal_strength_can_also_drive_roughness(self):
        strength = (2, 5, 1)
        p = Program(2, (('uniform', strength), ('texture', (8, 0)), ('texture', (9, 1)),
                        ('fmul', (0, 1)), ('fadd', (3, 2))), (4, 4, 4), (strength,), ((8, 0), (9, 0)), (), 5)
        textures = {8: tex('Normal', srgb=False, format='PF_BC5'), 9: tex('ORM', srgb=False)}
        trace = dict(self.trace, runtime_scalars={'NormalIntensity': dict(value=.8, source=ASSET, origin='override')})
        def bind(binding):
            return se.bind_output(p, ('View', 'Material', 'MaterialRuntime'), textures, trace,
                                  name='roughness', normal=binding)
        self.assertEqual(bind((strength, 8))['lanes'], [['NormalIntensity', 0]])
        for invalid in [None, (strength, 9), ((2, 6, 1), 8)]:
            with self.assertRaises(Unsupported):
                bind(invalid)
        textures[8] = tex('Normal', srgb=True)
        with self.assertRaises(Unsupported):
            bind((strength, 8))

    def test_glow_proves_the_two_strengths_by_response(self):
        direct = {(3, 4, i): ('BaseGlowColor', i) for i in range(3)}
        runtime = [(4, 1, i) for i in range(3)] + [(4, 2, 0), (4, 2, 1)]
        textures = {8: tex('Emissive'), 9: tex('BaseColor'), 10: tex('ORM', srgb=False)}
        p = Program(0, (), (), tuple(direct)+tuple(runtime), ((8, 1), (9, 1), (10, 2)), (), 0)
        def sample(_, values, pixels):
            colour = lambda keys: np.array([values[k] for k in keys])
            return (np.outer(values[runtime[4]], colour(runtime[:3])*pixels[8][:3]) +
                    np.outer(values[runtime[3]], colour(direct)*pixels[9][:3]*(1-pixels[10][2])))
        with patch.object(se, 'evaluate', side_effect=sample):
            mapping = se.glow_bindings(p, runtime, direct, textures)
            self.assertEqual(mapping[runtime[3]], ('BaseGlowPower', 0))
            self.assertEqual(mapping[runtime[4]], ('EmissiveStrength', 0))
        with patch.object(se, 'evaluate', return_value=np.ones((2, 3))), self.assertRaises(Unsupported):
            se.glow_bindings(p, runtime, direct, textures)

    def test_scalar_transform_is_applied_to_each_interactive_value(self):
        trace = dict(self.trace, transforms={(1, 2): ('sat', ('*', .5, 'x'))})
        row = se.bind_output(swatch(), ('View', 'Scene', 'Base', 'Material'), {6: tex()}, trace)
        self.assertIn('oraSat(((5.000000000e-01) * ORA(0).x))', row['glsl'])
        self.assertEqual(row['parameters']['Tint']['value'][2], .5)

    def test_custom_image_must_use_the_owning_slot_and_template(self):
        texture = se.texture_input(dict(tex(), source=ASSET))
        custom = dict(file='a'*20+'.png', template=texture['path'], name='T_Hero', size=[512, 512])
        record = SimpleNamespace(path=ASSET, options=dict(custom_textures={'BaseColor': custom}))
        from atelier.handlers import custom_texture
        with patch.object(custom_texture, 'assignments', return_value={'BaseColor': custom}):
            apply = se.project_textures([record])
            original = dict(texture, owner='Characters/Common/Materials/M_Default')
            apply(original)
            self.assertNotIn('custom', original)
            for mismatch in [dict(texture, path='Characters/Test/T_Swap'), dict(texture, width=32)]:
                with self.assertRaises(Unsupported):
                    apply(mismatch)
            apply(texture)
            self.assertTrue(texture['custom'])
            self.assertTrue(texture['path'].endswith('/T_Hero'))
            self.assertEqual(texture['version'], custom['file'])
        with patch.object(custom_texture, 'assignments', return_value={}), self.assertRaises(se.PreviewUnavailable):
            se.project_textures([record])

    def test_paint_directly_uses_only_the_verified_alpha_mask(self):
        from atelier.handlers import dye
        mask = se.texture_input(dict(tex('DyeingTexture', format='PF_DXT5'), source=ASSET))
        record = SimpleNamespace(path=ASSET, options=dict(dye_off=True))
        with patch.object(dye, 'dye_off_target', return_value=mask['path']):
            apply = se.project_textures([record])
            other = se.texture_input(dict(tex(), source=ASSET))
            apply(other)
            self.assertNotIn('neutral', other)
            with self.assertRaises(Unsupported):
                apply(dict(mask, format='PF_DXT1'))
            apply(mask)
            self.assertTrue(mask['neutral'])
        with patch.object(dye, 'dye_off_target', return_value=None), self.assertRaises(se.PreviewUnavailable):
            se.project_textures([record])

    def test_palette_proof_demands_one_to_one_rgb_and_checks_undyed_samples(self):
        # Scramble the bank order. Slots come from the response, never a name array ordinal.
        registers = [(4, s, k) for s in reversed(range(2, 16)) for k in range(3)]
        program = Program(3, (), (), tuple(registers), ((2, 0), (8, 1)), (), 0)
        variants = {f'Region {r} - Color{b}': {'value': [2, 1, .5, 1]} for b in 'AB' for r in range(1, 8)}
        def sample(_, values, pixels):
            mask = pixels[8].reshape(-1, 4)
            bank = np.rint(mask[:, 3]*7).astype(int)-1
            bank += (mask[:, 0] > .5).astype(int)*7
            result = np.zeros((43, len(mask), 3), dtype=np.float32)
            for i, (cb, s, lane) in enumerate(registers):
                result[:, bank == i//3, lane] = np.asarray(values[(cb, s, lane)]).reshape(43, 1)*.2
            return result
        with patch.object(se, 'evaluate', side_effect=sample):
            result = se.palette_bindings(program, registers, {}, 8, variants)
        self.assertEqual(result[(4, 15, 2)], ('Region 1 - ColorA', 2))
        self.assertEqual(result[(4, 2, 1)], ('Region 7 - ColorB', 1))
        for failure in ('mixed', 'inactive', 'neutral'):
            def wrong(*args):
                out = sample(*args)
                if failure == 'neutral':
                    out[5, -1, 0] = .5
                elif failure == 'mixed':
                    out[3] = out[2]
                else:
                    out[:] = .2
                return out
            with patch.object(se, 'evaluate', side_effect=wrong), self.assertRaises(Unsupported):
                se.palette_bindings(program, registers, {}, 8, variants)


if __name__ == '__main__':
    unittest.main()
