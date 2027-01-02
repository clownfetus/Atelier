# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Synthetic, shuffled binding and signature IDs for the colour slicer."""
import sys
from pathlib import Path
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atelier.shader_slice import compile_output, Unsupported, evaluate, glsl


def fixture():
    return """define void @Test() {
  %1 = call %dx.types.Handle @dx.op.createHandleFromBinding(i32 217, %dx.types.ResBind { i32 6, i32 6, i32 0, i8 0 }, i32 6, i1 false)
  %2 = call %dx.types.Handle @dx.op.createHandleFromBinding(i32 217, %dx.types.ResBind { i32 0, i32 0, i32 0, i8 3 }, i32 0, i1 false)
  %3 = call %dx.types.Handle @dx.op.createHandleFromBinding(i32 217, %dx.types.ResBind { i32 3, i32 3, i32 0, i8 2 }, i32 3, i1 false)
  %4 = call %dx.types.Handle @dx.op.annotateHandle(i32 216, %dx.types.Handle %1, %dx.types.ResourceProperties { i32 2, i32 1033 })
  %5 = call %dx.types.Handle @dx.op.annotateHandle(i32 216, %dx.types.Handle %2, %dx.types.ResourceProperties { i32 14, i32 0 })
  %6 = call %dx.types.Handle @dx.op.annotateHandle(i32 216, %dx.types.Handle %3, %dx.types.ResourceProperties { i32 13, i32 64 })
  %7 = call float @dx.op.loadInput.f32(i32 4, i32 1, i32 0, i8 0, i32 undef)
  %8 = call float @dx.op.loadInput.f32(i32 4, i32 1, i32 0, i8 1, i32 undef)
  %9 = call %dx.types.ResRet.f32 @dx.op.sample.f32(i32 60, %dx.types.Handle %4, %dx.types.Handle %5, float %7, float %8, float undef, float undef, i32 0, i32 0, i32 undef, float undef)
  %10 = extractvalue %dx.types.ResRet.f32 %9, 2
  %11 = call %dx.types.CBufRet.f32 @dx.op.cbufferLoadLegacy.f32(i32 59, %dx.types.Handle %6, i32 1)
  %12 = extractvalue %dx.types.CBufRet.f32 %11, 0
  %13 = fmul fast float %10, %12
  %14 = call float @dx.op.unary.f32(i32 7, float %13)
  %15 = fcmp fast olt float %10, 0x3FE0000000000000
  %16 = select i1 %15, float %14, float 0.000000e+00
  %17 = call float @unrelated.operation(float %10)
  call void @dx.op.storeOutput.f32(i32 5, i32 0, i32 0, i8 0, float %14)
  call void @dx.op.storeOutput.f32(i32 5, i32 0, i32 0, i8 1, float %16)
  call void @dx.op.storeOutput.f32(i32 5, i32 0, i32 0, i8 2, float 0.250000e+00)
  ret void
}
!31 = !{i32 1, !"TEXCOORD", i8 9, i8 0, !32, i8 2, i32 1, i8 4, i32 1, i8 0, !40}
!32 = !{i32 0}
!33 = !{i32 0, !"SV_Target", i8 9, i8 16, !34, i8 0, i32 1, i8 4, i32 3, i8 0, !40}
!34 = !{i32 3}
"""


class ColourSlice(unittest.TestCase):
    def test_remapped_texels_retain_coordinate_dependencies(self):
        text = fixture().replace('  %9 = ', '''  %20 = fadd float %7, 2.500000e-01
  %9 = ''').replace('float %7, float %8', 'float %20, float %8')
        with self.assertRaises(Unsupported):
            compile_output(text)
        p = compile_output(text, reference=True, mapped=True)
        self.assertEqual([reg for reg, _, _ in p.mapped], [6])
        self.assertIn('textureLod(', glsl(p))
        self.assertIn('oracleSamples[0] =', glsl(p))
        def sample(u, v):
            return np.stack((u, v, u-v, u*0+1), axis=-1)
        result = evaluate(p, {(3, 1, 0): 1}, {6: sample}, uv=[[.1, .2], [.7, .1]])
        np.testing.assert_allclose(result, [[.15, .15, .25], [.85, 0, .25]], atol=1e-6)
        with self.assertRaises(Unsupported):
            evaluate(p, {(3, 1, 0): 1}, {6: [.5]*4})
        with self.assertRaises(Unsupported):
            compile_output(text.replace('i32 1, i32 0, i8 0, i32 undef', 'i32 1, i32 0, i8 3, i32 undef'),
                           reference=True, mapped=True)

    def test_depth_mask_is_a_factor_of_the_discard_not_an_arbitrary_sample(self):
        text = fixture().replace('  %17 = ', '''  %18 = fmul float %13, %12
  %19 = fadd float %18, %10
  %20 = fmul float %19, %13
  %21 = fadd float %20, -2.500000e-01
  %22 = fcmp fast olt float %21, 0.000000e+00
  call void @dx.op.discard(i32 82, i1 %22)
  %17 = ''').replace('!34 = !{i32 3}', '!34 = !{i32 0}').replace('%9, 2', '%9, 0')
        with self.assertRaises(Unsupported):
            compile_output(text, 0)
        program = compile_output(text, 0, cutout=True)
        self.assertEqual(program.cutout, ((3, 1, 0), .25))
        np.testing.assert_allclose(evaluate(program, {}, {6: [.6, .1, .2, .3]}), [.6] * 3)
        with self.assertRaises(Unsupported):
            compile_output(text.replace('fmul float %19, %13', 'fmul float %14, %13'), 0, cutout=True)

    def test_static_emission_requires_a_unique_live_rgb_subexpression(self):
        # One direct glow, one masked base glow. Scene-only work after the sum
        # stays outside the requested contribution.
        expr = """  %21 = fmul float %10, %12
  %22 = fmul float %21, %12
  %23 = fsub float 1.000000e+00, %10
  %24 = fmul float %22, %23
  %25 = fadd float %22, %24
  %26 = call float @dx.op.unsupported(float %25)
"""
        text = fixture().replace('!34 = !{i32 3}', '!34 = !{i32 0}')
        text = text.replace('  %17 = ', expr + '  %17 = ').replace('i8 0, float %14)', 'i8 0, float %26)')
        p = compile_output(text, 0, (0,), emission=True)
        self.assertEqual(evaluate(p, {(3, 1, 0): 2.}, {6: [0, 0, .5, 1]})[0], 3.)
        for bad in (text.replace('float %25)', 'float %14)'),
                    text.replace('1.000000e+00, %10', '2.000000e+00, %10'),
                    text.replace('  %26 = call float @dx.op.unsupported(float %25)',
                                 '  %27 = fadd float %22, %24\n  %26 = fadd float %25, %27')):
            with self.assertRaises(Unsupported):
                compile_output(bad, 0, (0,), emission=True)

    def test_flat_reference_inputs_are_explicit_and_bounded(self):
        text = fixture().replace('%13 = fmul fast float %10, %12',
            '%13 = call float @dx.op.loadInput.f32(i32 4, i32 7, i32 0, i8 0, i32 undef)')
        text += '!55 = !{i32 7, !"TEXCOORD10_centroid", i8 9, i8 0, !32, i8 2, i32 1, i8 4, i32 0, i8 0, !40}\n'
        with self.assertRaises(Unsupported):
            compile_output(text)
        p = compile_output(text, channels=(0,), reference=True)
        np.testing.assert_equal(evaluate(p, {}, {}), [1])
        with self.assertRaises(Unsupported):
            compile_output(text.replace('10_centroid', '12_centroid'), channels=(0,), reference=True)

    def test_nonfinite_checks_only_produce_boolean_nodes(self):
        text = fixture().replace('fcmp fast olt float %10, 0x3FE0000000000000',
                                'call i1 @dx.op.isSpecialFloat.f32(i32 9, float %10)')
        p = compile_output(text)
        self.assertIn('isinf(', glsl(p))
        np.testing.assert_allclose(evaluate(p, {(3, 1, 0): 2}, {6: [0, 0, .4, 1]}), [.8, 0, .25])
        with self.assertRaises(Unsupported):
            compile_output(text.replace('i32 9, float %10', 'i32 10, float %10'))

    def test_view_direction_is_explicit_only_in_the_reference_roughness_pass(self):
        text = fixture().replace('i32 3, i32 3, i32 0, i8 2 }, i32 3', 'i32 1, i32 1, i32 0, i8 2 }, i32 1')
        text = text.replace('i32 13, i32 64', 'i32 13, i32 1024').replace('Handle %6, i32 1)', 'Handle %6, i32 62)')
        text = text.replace('!34 = !{i32 3}', '!34 = !{i32 2}').replace('i8 2, float 0.250000e+00)', 'i8 2, float %12)')
        p = compile_output(text, 2, (2, 2, 2), reference=True)
        self.assertTrue(p.camera)
        self.assertIn('vec3 oracleView', glsl(p))
        np.testing.assert_equal(evaluate(p, {}, {}), [0., 0., 0.])
        np.testing.assert_allclose(evaluate(p, {}, {}, direction=[.6, 0, -.8]), [.6, .6, .6])
        p = compile_output(text, 2, (2, 2, 2))
        self.assertEqual(p.uniforms, ((1, 62, 0),))
        self.assertFalse(p.camera)

    def test_uses_signature_semantic_and_only_live_inputs(self):
        p = compile_output(fixture(), 3)
        self.assertEqual(p.uniforms, ((3, 1, 0),))
        self.assertEqual(p.samples, ((6, 0),))
        samples = {6: np.array([[0, 0, .25, 1], [0, 1, .75, 1]], dtype=np.float32)}
        value = evaluate(p, {(3, 1, 0): 2.0}, samples)
        np.testing.assert_allclose(value, [[.5, .5, .25], [1., 0., .25]])
        self.assertEqual(value.dtype, np.float32)
        self.assertNotIn('unrelated', glsl(p))
        self.assertIn('oraSat(((5.000000000e-01) * ORA(0).x))', glsl(p, {(3, 1, 0): ('sat', ('*', .5, 'x'))}))
        with self.assertRaises(Unsupported):
            compile_output(fixture(), 0)
        with self.assertRaises(Unsupported):
            evaluate(p, {}, samples)

    def test_rejects_unknown_live_ops_dynamic_bindings_and_uv_changes(self):
        for old, new in [('i8 0, float %14)', 'i8 0, float %17)'),
                         ('i32 6, i1 false', 'i32 6, i1 true'),
                         ('i32 6, i32 6, i32 0', 'i32 6, i32 8, i32 0'),
                         ('float %7, float %8', 'float %7, float %7'),
                         ('i32 7, float %13', 'i32 666, float %13'),
                         ('fast float %10, %12', 'fast float %10, %13'),
                         ('i32 1, i32 0, i8 0', 'i32 1, i32 1, i8 0'),
                         ('%13 = fmul', '%12 = fmul')]:
            with self.subTest(new=new), self.assertRaises(Unsupported):
                compile_output(fixture().replace(old, new), 3)

    def test_packed_second_uv_pair_is_distinct_and_never_mixed(self):
        text = fixture().replace('i32 1, i32 0, i8 0, i32 undef', 'i32 1, i32 0, i8 2, i32 undef')
        with self.assertRaises(Unsupported):
            compile_output(text)
        packed = text.replace('i32 1, i32 0, i8 1, i32 undef', 'i32 1, i32 0, i8 3, i32 undef')
        self.assertEqual(compile_output(packed).uv1, (6,))
        self.assertEqual(compile_output(fixture()).uv1, ())
        second = packed.replace('  %17 = ', '''  %20 = call float @dx.op.loadInput.f32(i32 4, i32 1, i32 0, i8 0, i32 undef)
  %21 = call float @dx.op.loadInput.f32(i32 4, i32 1, i32 0, i8 1, i32 undef)
  %22 = call %dx.types.ResRet.f32 @dx.op.sample.f32(i32 60, %dx.types.Handle %4, %dx.types.Handle %5, float %20, float %21, float undef, float undef, i32 0, i32 0, i32 undef, float undef)
  %23 = extractvalue %dx.types.ResRet.f32 %22, 0
  %17 = ''').replace('i8 2, float 0.250000e+00)', 'i8 2, float %23)')
        with self.assertRaises(Unsupported):
            compile_output(second)

    def test_every_live_math_op_is_float32_and_finite(self):
        ir = fixture().replace('fmul fast float %10, %12', 'fdiv fast float %10, %12')
        p = compile_output(ir, 3)
        result = evaluate(p, {(3, 1, 0): 0}, {6: np.array([0, 0, 0, 0])})
        # DXIL saturate maps NaN to zero.
        np.testing.assert_equal(result, [0, 0, .25])


if __name__ == '__main__':
    unittest.main()
