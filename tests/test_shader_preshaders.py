# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atelier.shader_preshaders import trace_preshaders


class PreshaderInputs(unittest.TestCase):
    def setUp(self):
        self.control = 'Region 1 - HSV'
        self.colour = 'Region 1 - ColorA'
        self.numeric = [
            dict(name=self.control, kind='Vector', association='GlobalParameter', index=-1,
                 value=[-.5, .25, .125, 0], source='Characters/MI_Parent', origin='override'),
            dict(name='Strength', kind='Scalar', association='GlobalParameter', index=-1,
                 value=.5, source=None, origin='default'),
        ]
        # Golden Panther uses the same input twice, once as float4 and once swizzled to xyz.
        self.data = dict(schema=1, size=79, layout=dict(name='Material', hash='0c350c00',
                         constant_buffer_size=79 * 16, resources=[]), numeric=self.numeric,
                         code='0300000300002403000102ff030100030000240103ffffff',
                         headers=[[0, 3, 0, 1], [3, 9, 1, 1], [12, 3, 2, 1], [15, 9, 3, 1]],
                         fields=[dict(offset=74*4, component=0, kind='Float4'),
                                 dict(offset=77*4, component=0, kind='Float3'),
                                 dict(offset=77*4+3, component=0, kind='Float1'),
                                 dict(offset=78*4, component=0, kind='Float1')],
                         runtime_update=[self.colour],
                         runtime_candidates={self.colour: dict(value=[5, 3, 1, 1], source='Characters/MI_Child',
                            origin='override', vector_index=8, runtime_index=0)})

    def trace(self, overrides=None):
        return trace_preshaders(dict(preshaders=self.data), overrides)

    def test_scalar_scale_and_saturate_are_evaluated_in_preshader_order(self):
        # Constant(Float1, .5), Parameter(Strength), Mul, Saturate.
        self.data.update(code='02010000003f0301000619', headers=[[0, 11, 0, 1]],
                         fields=[dict(offset=5, component=0, kind='Float1')])
        for amount, expected in ((-1., 0.), (0., 0.), (1.5, .75), (4., 1.)):
            result = self.trace({'Strength': amount})
            self.assertEqual(result['slots'][1][1], expected)
            self.assertEqual(result['sources'][1][1], ('Strength', 0))
            self.assertEqual(result['transforms'][(1, 1)], ('sat', ('*', .5, 'x')))
        self.data.update(code='03010019', headers=[[0, 4, 0, 1]])
        self.assertEqual(self.trace({'Strength': 1.5})['slots'][1][1], 1.)
        self.data['code'] = '03010018'
        self.assertIsNone(self.trace()['slots'][1][1])

    def test_direct_and_swizzled_lanes_keep_input_identity_and_hdr(self):
        t = self.trace()
        self.assertEqual(t['slots'][74], (-.5, .25, .125, 0))
        self.assertEqual(t['slots'][77], (-.5, .25, .125, .5))
        self.assertEqual(t['sources'][77][1], (self.control, 1))
        self.assertEqual(t['sources'][77][3], ('Strength', 0))
        self.assertEqual(t['sources'][78][0], (self.control, 3))
        self.assertEqual(t['parameters'][self.control]['source'], 'Characters/MI_Parent')
        self.assertEqual(t['parameters']['Strength']['origin'], 'default')
        self.assertEqual(t['runtime_candidates'][self.colour]['value'], [5, 3, 1, 1])
        self.assertNotIn(self.colour, t['parameters'])
        self.assertEqual(t['unsupported'], {})

    def test_float_programs_preserve_the_control_and_constant_lanes(self):
        def read(hex_code, width, amount=.25):
            self.data.update(code=hex_code, headers=[[0, len(hex_code)//2, 0, 1]],
                             fields=[dict(offset=0, component=0, kind='Float'+str(width))])
            return self.trace({'Strength': amount})
        # Append (radius+.5, .5), a two-channel multiply and 1/(radius*2).
        pair = read('03010002010000003f0402010000003f25', 2)
        self.assertEqual(pair['slots'][0][:2], (.75, .5))
        self.assertEqual(pair['sources'][0][:2], (('Strength', 0), None))
        self.assertIn((0, 1), pair['constants'])
        self.assertEqual(read('0301000202000080bf0000803f06', 2)['slots'][0][:2], (-.25, .25))
        scale = '02010000803f0301000201000000400607'
        self.assertEqual(read(scale, 1)['slots'][0][0], 2.)
        self.assertEqual(read('03010016', 1)['slots'][0][0], 4.)
        self.assertEqual(read('02010000803f0301000502010000003f0a', 1, 2.)['slots'][0][0], .5)
        for code in (scale[:-2], scale+'00', '0301000201000000', '03010003010004'):
            self.assertIsNone(read(code, 1)['slots'][0][0])
        self.assertIsNone(read(scale, 1, 0.)['slots'][0][0])

    def test_edit_is_local_to_dependent_components_and_does_not_mutate_original(self):
        before = copy.deepcopy(self.data)
        t = self.trace({self.control: [-.5, 6, .125, 8], self.colour: [8, 0, 0, 1]})
        self.assertEqual(t['slots'][74], (-.5, 6, .125, 8))
        self.assertEqual(t['slots'][77], (-.5, 6, .125, .5))
        self.assertEqual(t['slots'][78], (8, None, None, None))
        self.assertEqual(t['runtime_candidates'][self.colour]['value'], [8, 0, 0, 1])
        self.assertEqual(self.data, before)

    def test_runtime_defaults_are_explicit_and_cannot_be_inferred_from_position(self):
        self.data['runtime_candidates'][self.colour].update(
            origin='default', value=[1, 1, 1, 1], source='Characters/M_Master')
        candidate = self.trace()['runtime_candidates'][self.colour]
        self.assertEqual(candidate['origin'], 'default')
        self.assertEqual(candidate['vector_index'], 8)
        self.assertEqual(candidate['runtime_index'], 0)
        self.assertEqual(candidate['value'], [1, 1, 1, 1])
        self.data['runtime_update'] = ['Another colour']
        with self.assertRaises(ValueError):
            self.trace()

    def test_emissive_and_normal_controls_remain_separate_from_material_slots(self):
        self.data['runtime_update'].extend(['EmissiveColor', 'NormalIntensity'])
        self.data['runtime_candidates']['EmissiveColor'] = dict(value=[5, 2.75, 0, 0], origin='override',
            source='Characters/MI_Child', runtime_index=1, vector_index=65)
        self.data['runtime_scalars'] = {'NormalIntensity': dict(value=1, origin='default',
            source='Characters/M_Master', runtime_index=2, scalar_index=4)}
        before = self.trace()
        after = self.trace({'NormalIntensity': .75, 'EmissiveColor': [20, 0, 0, 0]})
        self.assertEqual(before['runtime_scalars']['NormalIntensity']['value'], 1)
        self.assertEqual(after['runtime_scalars']['NormalIntensity']['value'], .75)
        self.assertEqual(after['runtime_scalars']['NormalIntensity']['scalar_index'], 4)
        self.assertEqual(after['runtime_candidates']['EmissiveColor']['value'], [20, 0, 0, 0])
        self.assertEqual(before['slots'], after['slots'])
        self.data['runtime_scalars']['NormalIntensity']['runtime_index'] = 0
        with self.assertRaises(ValueError):
            self.trace()

    def test_unknown_expression_is_not_interpreted_as_an_input(self):
        self.data['code'] = '030000030100030100040a00' + self.data['code'][24:]
        t = self.trace()
        self.assertEqual(t['slots'][77], (None, None, None, .5))
        self.assertEqual(set(t['unsupported'][77]), {0, 1, 2})
        self.assertIsNone(t['sources'][77][0])
        self.assertIsNotNone(t['slots'][74][0])

    def test_layered_or_missing_input_never_reuses_a_global_default(self):
        for change in [dict(association='LayerParameter', index=0),
                       dict(origin='unresolved', value=None, source=None)]:
            with self.subTest(change=change):
                item = self.numeric[0]
                self.numeric[0] = {**item, **change}
                self.assertIsNone(self.trace()['slots'][77][0])
                self.numeric[0] = item

    def test_malformed_programs_are_rejected(self):
        for edit in [
            lambda d: d.update(size=65536),
            lambda d: d['fields'][1].update(offset=296),
            lambda d: d['fields'][1].update(offset=315),
            lambda d: d['headers'][1].__setitem__(0, -1),
            lambda d: d['headers'][2].__setitem__(2, 0),
            lambda d: d.update(code='03ffff' + d['code'][6:]),
            lambda d: d.update(code=d['code'][:-2]),
            lambda d: d.update(code=d['code'].replace('2403000102ff', '2403000104ff')),
            lambda d: d['numeric'].append(d['numeric'][0]),
            lambda d: d['numeric'][0].update(value=[1, 2, 3, float('nan')]),
            lambda d: d['layout'].update(constant_buffer_size=8),
        ]:
            original, self.data = self.data, copy.deepcopy(self.data)
            edit(self.data)
            with self.assertRaises(ValueError):
                self.trace()
            self.data = original

    def test_unknown_or_invalid_edits_are_rejected(self):
        for edit in [{'No such control': 1}, {'Strength': True}, {self.control: [1, 2, 3]},
                     {self.colour: [1, 1, float('inf'), 1]}, {'Strength': 1e80}]:
            with self.assertRaises(ValueError):
                self.trace(edit)


if __name__ == '__main__':
    unittest.main()
