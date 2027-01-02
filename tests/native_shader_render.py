# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Compare Shader Oracle to actual SM6 pass outputs with synthetic input buffers.

Windows developer check only. Requires a configured scratch ATELIER_DATA_DIR,
DXC, clang++ (LLVM-MinGW), WARP SM 6.6 and Playwright Chromium. Retains no
shaders or material data. The renderer only runs four known pixel programs.
"""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
FILES = ROOT / 'tests' / 'shader_oracle'
# Full DXBC-file digests, independent of UE archive hashes. Change only after
# reviewing the input signature, resources, targets and controlled view again.
BODY = 'c96519189c72943eee05d9d4ea515c94053e01db30b13b634c4cd431cfae76dd'
WEAPON = 'ea8dba4352612c8e3861108882b7fff5dfa1c2d644ebaf1c783992802a524c0d'
HAIR = '327579605e5ffeded71f65e89ab64756584b04c433ac3a75194266b19390db48'
EYE = '1809fa49981f593b854ec12041a7ebd7ae6c7d552e7b734fe4409174fde0f6ff'
ASSETS = {
    'Characters/1026/1026101/Materials/MI_1026101_Body': BODY,
    'Characters/1026/1026101/Materials/Lobby/MI_1026101_Body': BODY,
    'Characters/1028/1028500/Materials/MI_1028500_Weapon_01': WEAPON,
    'Characters/1018/1018001/Materials/MI_1018001_Hair_01': HAIR,
    'Characters/1018/1018001/Materials/MI_1018001_Eyes_01': EYE,
}
OUTPUTS = {
    'base': (3, [0, 1, 2]), 'specular': (5, [0, 1, 2]), 'normal': (1, [0, 1, 2]),
    'metallic': (2, [0]*3), 'specularLevel': (2, [1]*3), 'roughness': (2, [2]*3),
    'occlusion': (3, [3]*3), 'glow': (0, [0, 1, 2]),
}


def build(directory, compiler, dxc):
    subprocess.run([compiler, '-std=c++17', '-O2', '-static', '-Wno-pragma-pack', FILES/'reference.cpp',
                    '-ld3d12', '-ldxgi', '-lole32', '-o', directory/'reference.exe'], check=True, timeout=120)
    for profile, defines in enumerate(([], ['-D', 'THIRD_UV'], ['-D', 'THIRD_UV', '-D', 'HAIR'])):
        subprocess.run([dxc, '-T', 'vs_6_6', '-E', 'vs', *defines, '-Fo', directory/f'vs{profile}.dxbc',
                        FILES/'triangle.hlsl'], check=True, timeout=30)


def inputs(pixel, bindings, third_uv, case):
    from atelier import shader_slice as ss, shader_preshaders as sp
    overrides = {
        'SpecularMultiplier': [1., .2, 2.5, -.3][case], 'NormalIntensity': [1., .42, 0., 1.8][case],
        'EmissiveColor': [1., .5, .75, 0.], 'EmissiveStrength': [0., 1., 0., .25][case],
        'BaseGlowPower': [0., 0., 1., .125][case],
    }
    if case:
        overrides.update({'Region 1 - ColorA': [.6, .1, .7, 1.], 'Region 7 - ColorB': [.3, .2, .4, 1.],
                          'UseDyeingGBChannel': float(case == 2)})
    trace = sp.trace_preshaders(pixel, overrides)
    cb = np.zeros((5, 4096, 4), dtype=np.float32)
    for k, values in trace['slots'].items():
        cb[3, k] = [0 if n is None else n for n in values]
    # The reference must not use the implementation's inferred palette map.
    for j in range(14):
        key = f'Region {j % 7 + 1} - Color{"AB"[j // 7]}'
        cb[4, 11+j] = trace['runtime_candidates'][key]['value']
    for (slot, lane), value in ss.REFERENCE_VIEW.items():
        cb[1, slot, lane] = value
    cb[1, 142, :] = 1.
    cb[4, 0, 0] = overrides['NormalIntensity']
    cb[4, 1] = overrides['EmissiveColor']
    cb[4, 2, :2] = overrides['EmissiveStrength'], overrides['BaseGlowPower']
    rng = np.random.default_rng(35+case)
    samples = np.zeros((19, 32, 32, 4), dtype=np.float32)
    for t, item in bindings.items():
        if item['name'] in ('BaseColor', 'DyeingTexture', 'SpecularTexture', 'Normal', 'ORM', 'Emissive'):
            samples[t] = rng.random((32, 32, 4), dtype=np.float32)
            if item['name'] == 'DyeingTexture':
                # Unpainted, seven mask centres, interpolated boundaries and G/B overrides.
                samples[t, :24, :, 3] = np.rint(np.arange(32) % 8 / 7.*255)/255
                samples[t, :8, :, :3] = 0
                samples[t, 8:16, :, :3] = [1, 0, 0]
                samples[t, 16:24, :, :3] = [0, 1, 0]
            elif item['name'] in ('BaseColor', 'SpecularTexture'):
                samples[t, :, :, :3] **= np.float32(2.2)
    samples[third_uv+3, 0, 0, 0] = 1.  # Unit exposure.
    return trace, cb, samples


def reference(directory, profile, cb, samples):
    (directory/'inputs.bin').write_bytes(cb.tobytes() + samples.tobytes())
    subprocess.run([directory/'reference.exe', f'vs{1 if profile == 3 else profile}.dxbc', 'pass.dxbc', 'inputs.bin',
                    str(profile), 'result.bin'], cwd=directory, check=True, stdout=subprocess.DEVNULL, timeout=30)
    return np.fromfile(directory/'result.bin', dtype=np.float32).reshape(7, 32, 32, 4)


def browser_result(page, recipe, program, samples, direction=(0., 0., -1.)):
    values = []
    for key, channel in recipe['lanes']:
        v = recipe['parameters'][key]['value']
        values.append(v[channel] if isinstance(v, list) else v)
    values.extend([0]*(-len(values) % 4))
    texels = [samples[t].reshape(-1).tolist() for t, _ in program.samples]
    result = page.evaluate((FILES/'render.js').read_text(), dict(inputs=texels, values=values,
                           source=recipe['glsl'], direction=direction if recipe['camera'] else None, mapped=recipe['mapped']))
    return np.asarray(result, dtype=np.float32).reshape(32, 32, 4)[..., :3]


def check_hair(directory, page, pixel, container, program):
    """Use mirrored texture coordinates on the second sampler in the original pass."""
    from atelier import shader_evaluation as se, shader_preshaders as sp, shader_slice as ss
    bindings = container.bind_material(pixel['preshaders'], program.samples)
    rng = np.random.default_rng(1018)
    samples = np.zeros((36, 32, 32, 4), dtype=np.float32)
    samples[29:31] = rng.random((2, 32, 32, 4), dtype=np.float32)
    for tint in (None, [.4, .8, 1.25, 1.]):
        trace = sp.trace_preshaders(pixel, {'BaseTint': tint} if tint else None)
        recipe = se.bind_output(program, container.buffers, bindings, trace)
        assert [(r['name'], r['uv']) for r in recipe['inputs']] == [('BaseColor', 0), ('ShadowColor(UV1)', 1)]
        cb = np.zeros((6, 4096, 4), dtype=np.float32)
        for k, values in trace['slots'].items():
            cb[4, k] = [0 if n is None else n for n in values]
        expected = reference(directory, 2, cb, samples)[3, ..., :3]
        aligned = {29: samples[29], 30: samples[30, ::-1, ::-1]}
        cpu = ss.evaluate(program, {k: cb[k] for k in program.uniforms}, aligned)
        gpu = browser_result(page, recipe, program, aligned)
        wrong = browser_result(page, recipe, program, samples)
        assert np.max(np.abs(wrong-expected)) > .1, 'UV1 must change these pixels'
        np.testing.assert_allclose(cpu, expected, rtol=0, atol=2e-5)
        np.testing.assert_allclose(gpu, expected, rtol=0, atol=2e-5)
        print(f'Hair UV0 + mirrored UV1 / max CPU {np.max(abs(cpu-expected)):.4g}, WebGL {np.max(abs(gpu-expected)):.4g}')


def check_eye(directory, page, pixel, container, program):
    """Exercise offset, scaled and texture-dependent sampling on a flat surface."""
    from atelier import shader_evaluation as se, shader_preshaders as sp, shader_slice as ss
    bindings = container.bind_material(pixel['preshaders'], program.samples)
    rng = np.random.default_rng(1234)
    samples = np.zeros((20, 32, 32, 4), dtype=np.float32)
    for reg, _ in program.samples:
        samples[reg] = rng.uniform(.2, .8, (32, 32, 4))
    axis = (np.arange(32, dtype=np.float32) + .5) / 32.
    uv = np.stack(np.meshgrid(axis, axis), axis=-1)

    def sampler(texture):
        def sample(u, v):
            return texture[np.floor(v*32).astype(int)%32, np.floor(u*32).astype(int)%32]
        return sample

    samplers = {reg: sampler(samples[reg]) for reg, _ in program.samples}
    baseline = None
    for case, overrides in enumerate(({}, {'IrisUVRadius': .16, 'PupilScale': .7, 'IrisBrightness': .51},
                                      {'ScleraScale': .8, 'PupilShiftX': .12, 'RefractionDepthScale': .45})):
        trace = sp.trace_preshaders(pixel, overrides)
        recipe = se.bind_output(program, container.buffers, bindings, trace, name='eye')
        cb = np.zeros((5, 4096, 4), dtype=np.float32)
        for k, values in trace['slots'].items():
            cb[3, k] = [0 if n is None else n for n in values]
        # Independently verify the packed offsets, constant and reciprocal terms.
        radius = trace['parameters']['IrisUVRadius']['value']
        scale = trace['parameters']['ScleraScale']['value']
        np.testing.assert_allclose(cb[3, 25, :2], [radius+.5, .5])
        np.testing.assert_allclose(cb[3, 26, :2], [-radius, radius])
        np.testing.assert_allclose(cb[3, 27, 3], 1./(radius*2))
        np.testing.assert_allclose(cb[3, 111, :2], [1./scale, .5/scale])
        for key, value in ss.REFERENCE_VIEW.items():
            cb[1, key[0], key[1]] = value
        expected = reference(directory, 3, cb, samples)[3, ..., :3]
        if baseline is None:
            baseline = expected
        else:
            assert np.max(np.abs(baseline-expected)) > .05, 'Missing change in the eye reference'
        cpu = ss.evaluate(program, {k: cb[k] for k in program.uniforms}, samplers, uv=uv)
        gpu = browser_result(page, recipe, program, samples)
        print(f'Eye case {case} / max CPU {np.max(abs(cpu-expected)):.4g}, WebGL {np.max(abs(gpu-expected)):.4g}')
        np.testing.assert_allclose(cpu, expected, rtol=0, atol=2e-5)
        np.testing.assert_allclose(gpu, expected, rtol=0, atol=2e-5)


def compare(directory, page, asset, expected_hash):
    from atelier import shader_evaluation as se, shader_code as sc, shader_slice as ss
    source = se._source()
    pixel = se._pixel(source, asset)
    wrapper, _ = sc.read_program(pixel)
    if hashlib.sha256(wrapper.dxbc).hexdigest() != expected_hash:
        raise RuntimeError('The installed shader has changed. Review the new pass before running it.')
    (directory/'pass.dxbc').write_bytes(wrapper.dxbc)
    third_uv = int(expected_hash == BODY)
    container, passes = se._compiled(source, pixel['shader_container'], pixel['library'],
                                     pixel['index'], pixel['size'], pixel['hash'])
    programs = dict(passes)
    if expected_hash == HAIR:
        return check_hair(directory, page, pixel, container, programs['base'])
    if expected_hash == EYE:
        return check_eye(directory, page, pixel, container, programs['eye'])
    bindings = container.bind_material(pixel['preshaders'])
    normal = se.normal_binding(programs['normal'])
    for case in range(4):
        trace, cb, samples = inputs(pixel, bindings, third_uv, case)
        direction = [(0., 0., -1.), (.6, 0., -.8), (0., -.8, -.6), (.48, .8, -.36)][case]
        cb[1, 62, :3] = direction
        targets = reference(directory, third_uv, cb, samples)
        # Target 0 also adds a signed rim term based on screen derivatives
        # before clamping. Subtracting two clamped Lobby renders can lose
        # part of the glow. For this term only, use the same synthetic rig
        # with BackRimColor zero for both renders. Preserve the ordinary
        # Lobby settings for the seven other outputs and a negative control.
        neutral = cb.copy()
        for slot, lanes in trace['sources'].items():
            for lane, source_name in enumerate(lanes):
                if source_name and source_name[0] == 'BackRimColor':
                    neutral[3, slot, lane] = 0.
        lit = targets
        if not np.array_equal(neutral, cb):
            lit = reference(directory, third_uv, neutral, samples)
            if case == 3 and np.max(np.abs(lit[0]-targets[0])) < .01:
                raise AssertionError('Expected a visible Lobby rim contribution')
        baseline = neutral.copy()
        baseline[4, 2, :2] = 0
        targets[0] = lit[0] - reference(directory, third_uv, baseline, samples)[0]
        errors = [0., 0.]
        for name, (target, channels) in OUTPUTS.items():
            program = programs[name]
            textures = container.bind_material(pixel['preshaders'], program.samples)
            recipe = se.bind_output(program, container.buffers, textures, trace, name=name, normal=normal)
            expected = targets[target][..., channels]
            cpu = ss.evaluate(program, {k: cb[k] for k in program.uniforms},
                              {t: samples[t] for t, _ in program.samples}, direction=direction)
            gpu = browser_result(page, recipe, program, samples, direction)
            for i, result in enumerate((cpu, gpu)):
                delta = np.abs(result-expected)
                if not np.all(np.isfinite(delta)) or delta.max() > 2e-5:
                    raise AssertionError(f'{asset} case {case}, {name}, {"WebGL" if i else "CPU"} error {delta.max()}')
                errors[i] = max(errors[i], float(delta.max()))
            if (name == 'base' and np.ptp(expected) < .01) or (name == 'glow' and case and expected.max() <= 0):
                raise AssertionError(f'No {name} response in reference')
        print(f'{asset} case {case} / {len(OUTPUTS)} channels / max CPU {errors[0]:.4g}, WebGL {errors[1]:.4g}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', default='clang++', help='Path to LLVM-MinGW clang++')
    args = parser.parse_args()
    if not os.environ.get('ATELIER_DATA_DIR') or os.name != 'nt':
        parser.error('Use a Windows scratch profile with ATELIER_DATA_DIR set')
    from atelier import tools
    from playwright.sync_api import sync_playwright
    with tempfile.TemporaryDirectory(dir=os.environ['ATELIER_DATA_DIR']) as temp, sync_playwright() as driver:
        directory = Path(temp)
        build(directory, args.compiler, Path(tools.ORACLE_DXC))
        browser = driver.chromium.launch(headless=True, args=['--use-angle=swiftshader', '--enable-unsafe-swiftshader'])
        try:
            page = browser.new_page()
            for asset, expected_hash in ASSETS.items():
                compare(directory, page, asset, expected_hash)
        finally:
            browser.close()


if __name__ == '__main__':
    main()
