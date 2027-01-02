# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Exercise the real Model Studio surface and inspector with tiny synthetic textures."""
from pathlib import Path
import sys
import unittest
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from atelier.shader_slice import Program, glsl

ASSET = 'Characters/Test/Materials/MI_Exact'
HTML = """<!doctype html><meta charset="utf-8">
<script type="importmap">{"imports":{"three":"/vendor/three/three.module.min.js"}}</script>
<link href="/viewport.css" rel="stylesheet">
<div id="viewport-box"><div id="host" style="width:268px"></div></div>"""

SETUP = """async (asset) => {
  const t = await import('three');
  const {createShaderOracle} = await import('/viewport-oracle.js');
  const renderer = new t.WebGLRenderer({preserveDrawingBuffer:true});
  renderer.setSize(5, 5);
  const camera = new t.OrthographicCamera(-1, 1, 1, -1, 0, 5);
  camera.position.z = 2;
  const geometry = new t.PlaneGeometry(2, 2);
  for (const [name, u] of [['uv', .25], ['uv1', .75]]) {
    geometry.setAttribute(name, new t.Float32BufferAttribute(Array(4).fill([u,.5]).flat(), 2));
  }
  const scene = new t.Scene(), source = new t.MeshPhysicalMaterial();
  const mesh = new t.Mesh(geometry, source);
  source.name = 'body';
  scene.add(mesh, new t.AmbientLight(0xffffff, 3));
  // Three initialises a renderer-owned lighting texture on its first physical pass.
  renderer.render(scene,camera);
  const host = document.querySelector('#host');
  const info = {shader_oracle:true, edit_revision:'r1', game_rel:asset,
    tex_ver:{base:'v1',mask:'v1'}, colors:[{name:'Tint'}], scalars:[{name:'Gain'}]};
  const state = window.state = {info, active:true, dual:true, draft:{}, jumps:[], requests:0, stamp:1};
  const oracle = window.oracle = createShaderOracle({
    current:(name, row)=>state.active && name==='body' && row===info,
    verified:entry=>!entry.unbound, stamp:()=>state.stamp,
    hasUV1:()=>state.dual, owns:(name,m)=>m===source,
    renderer:()=>renderer, invalidate:()=>{}, edits:()=>state.draft, jump:(...args)=>state.jumps.push(args),
    fetch:async(url, options)=>{
      state.requests++;
      if (state.delay) await new Promise(resolve=>{state.release=resolve;});
      return fetch(url,options);
    },
  });
  state.attach=()=>oracle.attach(host,'body',info);
  state.pick=()=>oracle.pick({x:.25,y:.5},{x:.75,y:.5});
  state.count=()=>renderer.info.memory.textures;
  state.baseline=state.count();
  state.render=()=>{
    const selected=oracle.render(true);
    if (!selected) return null;
    if (selected(source.clone())) throw Error('A different material was replaced');
    mesh.material=selected(source);
    renderer.render(scene,camera);
    state.invalidateProgram=()=>{
      renderer.properties.get(mesh.material === source ? selected(source) : mesh.material).currentProgram.diagnostics={runnable:false};
      oracle.check();
    };
    oracle.check();
    mesh.material=source;
    const gl=renderer.getContext(), data=new Uint8Array(4);
    gl.readPixels(2,2,1,1,gl.RGBA,gl.UNSIGNED_BYTE,data);
    return '#'+Array.from(data.slice(0,3)).map(x=>x.toString(16).padStart(2,'0')).join('').toUpperCase();
  };
  state.attach(); state.pick();
}"""


def recipe(dual=False):
    def texture(path, channel):
        return dict(path=path, version='v1', width=2, height=1, uv=channel, srgb=False, nearest=True, name=path)
    # Red uses a transparent RGB value scaled by a vector and a scalar. Green
    # comes from a second texture, optionally on UV1. Blue is a constant.
    nodes = (('texture', (4, 0)), ('texture', (5, 1)), ('uniform', (1, 2, 0)), ('uniform', (1, 3, 0)),
             ('fmul', (0, 2)), ('fmul', (4, 3)), ('literal', (.25,)))
    p = Program(3, nodes, (5, 1, 6), ((1, 2, 0), (1, 3, 0)), ((4, 0), (5, 1)), (), 7)
    base = dict(name='base', target=3, shader='a'*40, glsl=glsl(p), palette=False, data=False,
                inputs=[texture('base', 0), texture('mask', int(dual))], lanes=[['Tint', 0], ['Gain', 0]],
                parameters=dict(Tint=dict(value=[1, 1, 1, 1], source=ASSET, origin='override'),
                                Gain=dict(value=1., source=ASSET, origin='override')))
    outputs = [base]
    for name, xyz in dict(metallic=[.15]*3, specularLevel=[.5]*3, occlusion=[1.]*3,
                          roughness=[.56]*3, normal=[.5, .5, 1.], glow=[.01]*3).items():
        if dual and name != 'metallic':
            continue
        # Keep a real sampler live in the normal and occlusion programs.
        use_map = name in ('normal', 'occlusion')
        constants = tuple(('literal', (v,)) for v in xyz)
        expr = constants + (('texture', (4, 3)), ('fadd', (0, 3))) if use_map else constants
        if name == 'roughness':
            expr = constants + (('view', (2,)), ('abs', (3,)))
        program = Program(2, expr, (4 if use_map or name == 'roughness' else 0, 1, 2),
                          (), ((4, 0),) if use_map else (), (), len(expr))
        outputs.append(dict(name=name, target=2, shader='a'*40, glsl=glsl(program), data=name!='glow',
                            inputs=[texture('base', 0)] if use_map else [], parameters={}, lanes=[], camera=program.camera))
    return dict(ok=True, schema=1, game_rel=ASSET, edit_revision='r1', outputs=outputs)


class OracleBrowser(unittest.TestCase):
    def setUp(self):
        handle = sync_playwright().start()
        self.addCleanup(handle.stop)
        browser = handle.chromium.launch(args=['--use-angle=swiftshader', '--enable-unsafe-swiftshader'])
        self.addCleanup(browser.close)
        page = self.page = browser.new_page()
        self.errors, self.lookups, self.maps = [], [], []
        self.reply = recipe()
        page.on('pageerror', lambda error: self.errors.append(str(error)))
        page.on('console', lambda m: self.errors.append(m.text) if m.type == 'error' else None)
        page.route('http://atelier.test/**', self.serve)
        page.goto('http://atelier.test/')
        page.evaluate(SETUP, ASSET)
        self.summary = page.locator('.vp-oracle > summary')
        self.pixel = page.locator('.vp-oracle-pixel code')
        self.select = page.locator('.vp-oracle select')

    def serve(self, route):
        url = urlsplit(route.request.url)
        if url.path == '/':
            return route.fulfill(body=HTML, content_type='text/html')
        if url.path.startswith(('/viewport', '/vendor/three/')):
            return route.fulfill(path=ROOT/'gui'/url.path[1:],
                                 content_type='text/css' if url.path.endswith('css') else 'application/javascript')
        if url.path == '/api/shader_oracle':
            self.lookups.append((route.request.method, route.request.post_data_json))
            return route.fulfill(json=self.reply)
        if url.path == '/api/texture_png':
            query = parse_qs(url.query)
            self.assertEqual(query['oracle_version'], ['v1'])
            self.assertEqual(query['rgba'], ['1'])
            self.maps.append(query['game_rel'][0])
            return route.fulfill(body=bytes([255, 0, 0, 0, 0, 255, 0, 0]), content_type='application/octet-stream',
                                 headers={'X-Atelier-Width':'2', 'X-Atelier-Height':'1'})
        route.abort()

    def test_first_pick_starts_with_an_instruction_and_keeps_numbers_under_details(self):
        page = self.page
        page.evaluate('oracle.clear(); state.attach()')
        expect(self.summary).to_contain_text('Find what changes a colour')
        self.summary.evaluate('el=>el.click()')
        expect(page.locator('.vp-oracle-guide')).to_contain_text('Click a spot')
        expect(page.locator('.vp-oracle-result')).to_be_empty()
        page.evaluate('state.pick()')
        expect(self.pixel).to_have_text('#FF0089')
        expect(page.locator('.vp-oracle-result')).to_contain_text('Choose a setting')
        expect(page.locator('.vp-oracle-inputs')).not_to_have_attribute('open', '')
        expect(page.locator('.vp-oracle-result .vp-oracle-swatch')).to_have_count(1)
        page.locator('.vp-oracle-inputs summary').evaluate('el=>el.click()')
        expect(page.locator('.vp-oracle-inputs')).to_contain_text('Linear RGBA')
        expect(page.locator('.vp-oracle-inputs')).to_contain_text('Tint')
        self.assertEqual(page.evaluate('state.draft'), {})

    def test_live_probe_matches_render_and_releases_maps(self):
        page = self.page
        self.assertEqual(page.evaluate('state.requests'), 0)
        self.summary.evaluate('el=>el.click()')
        expect(self.pixel).to_have_text('#FF0089')
        self.assertEqual(page.evaluate('state.render()'), '#FF0089')
        self.assertEqual(self.lookups, [('POST', dict(game_rel=ASSET, edit_revision='r1'))])
        self.assertEqual(page.evaluate('state.draft'), {})
        page.get_by_role('button', name='Tint').evaluate('el=>el.click()')
        page.get_by_role('button', name='Gain').evaluate('el=>el.click()')
        self.assertEqual(page.evaluate('state.jumps'), [['body', 'Tint', True], ['body', 'Gain', False]])
        page.evaluate('state.draft.Tint=[0,1,1,1]; oracle.refresh()')
        expect(self.pixel).to_have_text('#000089')
        self.assertEqual(page.evaluate('state.render()'), '#000089')
        self.select.select_option('studio', force=True)
        expect(self.pixel).to_have_text('#000089')
        self.assertNotEqual(page.evaluate('state.render()'), '#000000')
        self.select.select_option('metallic', force=True)
        expect(self.pixel).to_have_text('0.15')
        self.assertEqual(page.evaluate('state.render()'), '#262626')
        self.assertTrue(page.evaluate('oracle.render(false) === null'))
        self.select.select_option('base', force=True)
        expect(self.pixel).to_have_text('#000089')
        self.assertEqual(self.maps, ['base', 'mask'])
        self.assertEqual(len(self.lookups), 1)
        self.assertTrue(page.evaluate('state.count()>state.baseline'))
        self.assertTrue(page.evaluate('oracle.dismiss()'))
        page.wait_for_function('state.count()===state.baseline', timeout=4000)
        self.assertIsNone(page.evaluate('state.render()'))
        self.assertEqual(self.errors, [])

    def test_undefined_reciprocal_is_never_reported_as_a_colour_change(self):
        # Eye coordinates can use a reciprocal radius. At radius zero a
        # later clamp can turn infinity into a convincing but invalid colour.
        key = (1, 3, 0)
        nodes = (('texture', (4, 0)), ('texture', (5, 1)), ('uniform', key),
                 ('sat', (2,)), ('fmul', (0, 3)), ('literal', (.25,)))
        program = Program(3, nodes, (4, 1, 5), (key,), ((4, 0), (5, 1)), (), len(nodes))
        base = self.reply['outputs'][0]
        base.update(lanes=[['Gain', 0]], glsl=glsl(program, {key: ('/', .5, 'x')}))
        self.summary.evaluate('el=>el.click()')
        expect(self.pixel).to_have_text('#BC0089')
        self.page.locator('.vp-oracle-inputs summary').evaluate('el=>el.click()')
        expect(self.page.locator('.vp-oracle-inputs')).to_contain_text('1 → 1.125 gives')
        self.assertEqual(self.errors, [])

    def test_second_uv_is_used_by_both_mesh_and_pixel_probe(self):
        self.reply = recipe(dual=True)
        page = self.page
        self.summary.evaluate('el=>el.click()')
        expect(self.pixel).to_have_text('#FFFF89')
        self.assertEqual(page.evaluate('state.render()'), '#FFFF89')
        page.locator('.vp-oracle-inputs summary').evaluate('el=>el.click()')
        page.get_by_label('U1', exact=True).fill('0.25', force=True)
        page.locator('.vp-oracle form').evaluate('form=>form.requestSubmit()')
        expect(self.pixel).to_have_text('#FF0089')
        page.evaluate('oracle.clear(); state.dual=false; state.attach()')
        self.summary.evaluate('el=>el.click()')
        page.wait_for_function("document.querySelector('.vp-oracle-body:not([hidden])')")
        self.assertEqual(self.select.locator('option').all_text_contents(), ['Metallic'])
        self.assertEqual(self.errors, [])

    def test_failure_retry_stale_selection_and_unverified_surface(self):
        page = self.page
        self.reply = {'ok': False, 'reason': 'Missing binding.'}
        self.summary.evaluate('el=>el.click()')
        retry = page.get_by_text('Try again')
        expect(retry).to_be_attached()
        page.wait_for_function("!document.querySelector('.vp-oracle > button').hidden")
        self.assertIsNone(page.evaluate('state.render()'))
        self.reply = recipe()
        page.evaluate('state.info.tex_ver.base="new"')
        retry.evaluate('el=>el.click()')
        page.wait_for_function("document.querySelector('.vp-oracle [role=status]').textContent.includes('changed')")
        self.assertEqual(self.maps, [])
        page.evaluate('state.info.tex_ver.base="v1"; state.delay=true')
        retry.evaluate('el=>el.click()')
        page.wait_for_function('!!state.release')
        page.evaluate('state.stamp++; state.active=false; state.info.unbound=true; state.attach(); state.release()')
        self.assertIsNone(page.evaluate('state.render()'))
        self.assertTrue(page.evaluate('state.count()===state.baseline'))
        self.assertEqual(page.locator('.vp-oracle').count(), 0)
        self.assertEqual(self.maps, [])
        self.assertEqual(self.errors, [])

    def test_dye_response_uses_the_measured_channel_and_driver_failure_restores_preview(self):
        page = self.page
        base = self.reply['outputs'][0]
        key = 'Region 2 - ColorBChannel'
        base['palette'] = True
        base['lanes'][0][0] = key
        base['parameters'][key] = base['parameters'].pop('Tint')
        self.summary.evaluate('el=>el.click()')
        expect(self.pixel).to_have_text('#FF0089')
        expect(page.locator('.vp-oracle-result')).to_contain_text('Region 2 uses the blue mask here.')
        expect(page.locator('.vp-oracle-result li .vp-oracle-swatch')).to_have_attribute('title', '#FFFFFF')
        page.evaluate('state.render();state.invalidateProgram()')
        expect(page.locator('.vp-oracle [role=status]')).to_contain_text('could not draw')
        self.assertIsNone(page.evaluate('state.render()'))
        self.assertTrue(page.evaluate('state.count()===state.baseline'))
        self.assertEqual(self.errors, [])


if __name__ == '__main__':
    unittest.main()
