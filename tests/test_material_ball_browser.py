"""Exercise the production lazy renderer with procedural maps, not game assets."""
from base64 import b64decode
from io import BytesIO
from pathlib import Path
import unittest
from urllib.parse import parse_qs, urlsplit

from PIL import Image, ImageChops
from playwright.sync_api import expect, sync_playwright


GUI = Path(__file__).resolve().parents[1] / 'gui'
TARGET = 'Characters/Fixture/Materials/MI_Exact'
HTML = '''<!doctype html><meta charset="utf-8">
<script type="importmap">{"imports":{"three":"/static/vendor/three/three.module.min.js"}}</script>
<script>
  let project = 'A';
  window.atelierProject = () => project;
  window.atelierFetch = (url, opts, projectName) => fetch(url, {
    ...opts, headers:{'X-Atelier-Project':projectName}
  });
</script>
<script src="/static/material-ball.js"></script>'''


def map_bytes(path):
    image = Image.new('RGBA', (32, 32))
    for y in range(32):
        for x in range(32):
            if path == 'base':
                pixel = (172 + x * 2, 74 + y, 49, 255)
            elif path.startswith('normal'):
                pixel = (128, 128, 255, 255) if path.endswith('A') else (176 if x % 6 < 3 else 82, 155, 255, 255)
            else:
                pixel = (230, 195, 0, 255) if path.endswith('A') else (220, 55, 125, 255)
            image.putpixel((x, y), pixel)
    output = BytesIO()
    image.save(output, 'PNG')
    return output.getvalue()


class MaterialBallBrowserTest(unittest.TestCase):
    def test_laziness_texture_difference_revision_cache_and_safe_fallback(self):
        requests = []
        maps = []
        pending = []
        revisions = {'A':'one', 'B':'one'}

        def fixture(route):
            request = route.request
            parsed = urlsplit(request.url)
            query = parse_qs(parsed.query)
            requests.append(parsed.path)
            self.assertEqual(request.method, 'GET')
            if parsed.path == '/':
                route.fulfill(content_type='text/html', body=HTML)
            elif parsed.path.startswith('/static/'):
                path = (GUI / parsed.path.removeprefix('/static/')).resolve()
                self.assertTrue(path.is_relative_to(GUI))
                route.fulfill(path=path, content_type='text/javascript')
            elif parsed.path == '/api/material_ball':
                project = request.headers['x-atelier-project']
                material = query['game_rel'][0]
                if material == 'Slow':
                    pending.append(route)
                    return
                if material == 'Dye':
                    route.fulfill(json={'ok':False, 'hasColourId':True, 'reason':'Use Colour ID'})
                    return
                role = lambda key: '/api/texture_png?game_rel=' + key + '&max_dim=256'
                route.fulfill(json={'ok':True, 'hasColourId':False, 'game_rel':material, 'revision':revisions[project],
                                    'maps':{'basecolour':role('base'), 'normal':role('normal' + project),
                                            'orm':role('orm' + project)},
                                    'options':{'tint':[1, 1, 1], 'roughness':1, 'metallic':1, 'normalStrength':1}})
            elif parsed.path == '/api/texture_png':
                path = query['game_rel'][0]
                self.assertEqual(query['max_dim'], ['256'])
                maps.append((request.headers['x-atelier-project'], path))
                route.fulfill(content_type='image/png', body=map_bytes(path))
            else:
                route.fulfill(status=404)

        with sync_playwright() as pw, pw.chromium.launch(args=[
            '--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader',
        ]) as browser:
            page = browser.new_page()
            page.route('http://atelier.test/**', fixture)
            page.goto('http://atelier.test/')
            self.assertEqual(requests, ['/', '/static/material-ball.js'])
            self.assertIsNone(page.evaluate('asset => AtelierMaterialBall.cached(asset,"A")', TARGET))
            dye = page.evaluate('AtelierMaterialBall.open("Dye", "A")')
            self.assertEqual(dye, {'ok':False, 'hasColourId':True, 'reason':'Use Colour ID'})
            self.assertFalse(any('vendor' in url for url in requests))
            first = page.evaluate('asset => AtelierMaterialBall.open(asset,"A")', TARGET)
            self.assertTrue(first['ok'], first)
            self.assertEqual({entry[1] for entry in maps}, {'base', 'normalA', 'ormA'})
            again = page.evaluate('asset => AtelierMaterialBall.open(asset,"A")', TARGET)
            self.assertEqual(again['src'], first['src'])
            self.assertEqual(len(maps), 3, 'An unchanged revision should not request or rasterise its maps again')
            page.evaluate('project = "B"')
            self.assertIsNone(page.evaluate('asset => AtelierMaterialBall.cached(asset,"B")', TARGET))
            second = page.evaluate('asset => AtelierMaterialBall.open(asset,"B")', TARGET)
            self.assertTrue(second['ok'], second)
            self.assertEqual({path for project, path in maps if project == 'B'}, {'base', 'normalB', 'ormB'})
            decoded = [Image.open(BytesIO(b64decode(item['src'].split(',')[1]))).convert('RGB') for item in (first, second)]
            delta = ImageChops.difference(*decoded).convert('L')
            self.assertGreater(sum(delta.histogram()[12:]), 1000, 'Different normal and ORM maps should change rendered pixels')

            # Live edits repaint existing GPU maps without a network write or a changed Library still.
            before = page.evaluate('asset => AtelierMaterialBall.cached(asset,"B").src', TARGET)
            await_maps = len(maps)
            pixels = page.evaluate('''async asset => {
              const canvas = document.createElement('canvas');
              canvas.width = canvas.height = 384;
              const live = await AtelierMaterialBall.live(asset, 'B', {canvas});
              live.draw();
              const saved = canvas.toDataURL();
              live.draw(null,{light:.85});
              const relit = canvas.toDataURL();
              live.draw();
              const flatReset = canvas.toDataURL();
              live.draw({colors:[{name:'Base Color Tint',rgba:[.1,.8,.2,1]}]});
              const tinted = canvas.toDataURL();
              live.draw({scalars:[{name:'Roughness',value:.15},{name:'Metallic',value:.6}]});
              const edited = canvas.toDataURL();
              live.draw();
              const undone = canvas.toDataURL();
              live.dispose();
              return {tintChanges:saved!==tinted, roughnessChanges:saved!==edited, restored:saved===undone,
                      lightChanges:saved!==relit, lightRestored:saved===flatReset};
            }''', TARGET)
            self.assertEqual(pixels, {'tintChanges': True, 'roughnessChanges': True, 'restored': True,
                                      'lightChanges': True, 'lightRestored': True})
            self.assertEqual(len(maps), await_maps + 3)
            self.assertEqual(page.evaluate('asset => AtelierMaterialBall.cached(asset,"B").src', TARGET), before)

            # Replace a live asset while its manifest is in flight. Do not publish the old result.
            with page.expect_request(lambda req: 'game_rel=Slow' in req.url):
                page.evaluate('''() => {
                  window.rejected = AtelierMaterialBall.open("Slow", "B").then(() => 'not aborted', error => error.name);
                }''')
            page.wait_for_function('!!window.rejected')
            page.evaluate('AtelierMaterialBall.invalidate("B")')
            self.assertTrue(pending)
            pending.pop().fulfill(json={'ok':False, 'reason':'Out of date'})
            self.assertEqual(page.evaluate('window.rejected'), 'AbortError')
            self.assertIsNone(page.evaluate('asset => AtelierMaterialBall.cached(asset,"B")', TARGET))
            self.assertIsNotNone(page.evaluate('asset => AtelierMaterialBall.cached(asset,"A")', TARGET))

            blocked = browser.new_page()
            blocked.add_init_script('''(() => {
                const original = HTMLCanvasElement.prototype.getContext;
                HTMLCanvasElement.prototype.getContext = function(type, ...args) {
                    return /^webgl/.test(type) ? null : original.call(this, type, ...args);
                };
            })()''')
            blocked.route('http://atelier.test/**', fixture)
            blocked.goto('http://atelier.test/')
            unavailable = blocked.evaluate('asset => AtelierMaterialBall.open(asset,"A")', TARGET)
            self.assertFalse(unavailable['ok'])
            self.assertIn('unchanged', unavailable['reason'])
            self.assertIsNone(blocked.evaluate('asset => AtelierMaterialBall.cached(asset,"A")', TARGET))


    def test_peek_uses_the_verified_saved_frame_without_mutating_the_draft(self):
        requests, pending = [], []
        version = 'one'

        def fixture(route):
            request = route.request
            assert request.method == 'GET', 'Peeking must not write material or project data'
            path = urlsplit(request.url).path
            if path == '/':
                route.fulfill(content_type='text/html', body=HTML + '''
                  <script src="/static/material-ball-ui.js"></script>
                  <div id="material-overlay" class="overlay active">
                    <div id="mat-stage"></div><input aria-label="Unrelated text">
                  </div>
                  <script>
                    let edit = {colors:[{name:'Base Color Tint',rgba:[.1,.8,.2,1]}]};
                    const host = document.getElementById('mat-stage');
                    function openPeek(gameRel) {
                      AtelierMaterialBallUI.hero(host,{gameRel,project:atelierProject(),
                        draft:()=>edit,current:()=>true});
                      AtelierMaterialBallUI.update(host,true);
                    }
                  </script>''')
            elif path == '/static/material-ball-render.js':
                # Keep this interaction regression deterministic under concurrent smoke runs.
                # The test above exercises the actual GPU renderer, including draw(null).
                route.fulfill(content_type='text/javascript', body='''
                    export async function prepare(spec, get, guard) {
                        for (const url of Object.values(spec.maps)) {
                            if (!(await get(url)).ok) throw Error('No verified map');
                        }
                        window.__lightFrames = [];
                        function draw(canvas, draft, view) {
                            guard();
                            if (view) __lightFrames.push(view.light);
                            const tint = draft?.colors?.[0]?.rgba || spec.options.tint;
                            const ctx = canvas.getContext('2d');
                            ctx.fillStyle = 'rgb(' + tint.slice(0, 3).map(c=>Math.round(c*255)).join(',') + ')';
                            ctx.fillRect(0, 0, canvas.width, canvas.height);
                        }
                        return {draw, describe:draft => ({...spec.options,tint:draft?.colors?.[0]?.rgba.slice(0,3) || spec.options.tint}), dispose(){}, standalone() {
                            const canvas = document.createElement('canvas');
                            draw(canvas, null);
                            return canvas.toDataURL();
                        }};
                    }''')
            elif path.startswith('/static/'):
                file = (GUI / path.removeprefix('/static/')).resolve()
                self.assertTrue(file.is_relative_to(GUI))
                route.fulfill(path=file, content_type='text/javascript')
            elif path == '/api/material_ball':
                game_rel = parse_qs(urlsplit(request.url).query)['game_rel'][0]
                owner_project = request.headers['x-atelier-project']
                requests.append((owner_project, game_rel))
                if game_rel == 'Missing':
                    return route.fulfill(json={'ok':False,'reason':'No verified saved surface'})
                if version == 'hold':
                    pending.append(route)
                    return
                route.fulfill(json={'ok':True, 'game_rel':game_rel, 'revision':version,
                    'maps':{'basecolour':'/api/texture_png?game_rel=base&max_dim=256'},
                    'map_sources':{'basecolour':{'path':'Characters/Fixture/Textures/T_Base','slot':'BaseColorMap','custom':False}},
                    'options':{'tint':[1,.3,.15], 'roughness':.6, 'metallic':0, 'normalStrength':1}})
            elif path == '/api/texture_png':
                route.fulfill(content_type='image/png', body=map_bytes('base'))
            else:
                route.fulfill(status=404)

        with sync_playwright() as pw, pw.chromium.launch(args=[
            '--disable-background-networking',
            '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1',
            '--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader',
        ]) as browser:
            page = browser.new_page(reduced_motion='reduce', forced_colors='active')
            page.route('**/*', lambda route: fixture(route)
                       if urlsplit(route.request.url).hostname == '127.0.0.1' else route.abort())
            page.goto('http://127.0.0.1:8127/', wait_until='domcontentloaded')
            page.evaluate('gameRel => openPeek(gameRel)', TARGET)
            frame = page.get_by_role('img',name='Live material sphere under preview lighting')
            status = page.locator('#mat-stage [role=status]')
            expect(frame).to_be_visible()
            draft = frame.evaluate('canvas=>canvas.toDataURL()')
            peek = page.get_by_role('button',name='Peek at saved')
            expect(peek).to_be_visible(timeout=1500)
            expect(peek).to_have_attribute('aria-pressed','false')
            peek.focus()
            before = frame.bounding_box()
            page.keyboard.down('p')
            expect(peek).to_have_attribute('aria-pressed','true')
            expect(status).to_have_text('Saved preview · your draft is unchanged')
            saved = frame.evaluate('canvas=>canvas.toDataURL()')
            self.assertNotEqual(saved, draft)
            self.assertEqual(frame.evaluate("c=>Array.from(c.getContext('2d').getImageData(0,0,1,1).data)"),
                             [255,77,38,255])
            self.assertEqual(frame.bounding_box(), before, 'The sphere must stay in the same place')
            self.assertEqual(page.evaluate('edit.colors[0].rgba'), [.1,.8,.2,1])
            self.assertIsNone(page.evaluate('AtelierMaterialBallUI.snapshot(host)'),
                              'Never use peek pixels for a save receipt')
            page.keyboard.up('p')
            expect(status).to_have_text('Live preview · unsaved changes')
            self.assertEqual(frame.evaluate('canvas=>canvas.toDataURL()'), draft)
            expect(peek).to_be_focused()

            peek.press('Enter')
            expect(status).to_have_text('Saved preview · your draft is unchanged')
            self.assertEqual(frame.evaluate('canvas=>canvas.toDataURL()'), saved)
            page.keyboard.press('Escape')
            expect(status).to_have_text('Live preview · unsaved changes')
            expect(peek).to_be_focused()
            peek.click()
            expect(status).to_have_text('Saved preview · your draft is unchanged')
            page.evaluate('dispatchEvent(new Event("blur"))')
            expect(status).to_have_text('Live preview · unsaved changes')

            text = page.get_by_role('textbox',name='Unrelated text')
            text.press('p')
            expect(text).to_have_value('p')
            expect(peek).to_have_attribute('aria-pressed','false')
            self.assertEqual(requests, [('A',TARGET)], 'All peeks reuse the one verified renderer')
            page.locator('.material-hero-readout summary').click()
            expect(page.get_by_role('row',name='Base tint (linear RGB) 1 / 0.3 / 0.15 0.1 / 0.8 / 0.2')).to_be_visible()
            expect(page.get_by_text('Characters/Fixture/Textures/T_Base',exact=True)).to_be_visible()
            self.assertFalse(page.get_by_text('Normal strength',exact=True).count())
            trial = page.get_by_role('button',name='Change preview light')
            trial.press('Enter')
            expect(trial).to_have_attribute('aria-pressed','true')
            page.wait_for_function('__lightFrames.at(-1) === .72')
            trial.press('Escape')
            expect(trial).to_be_focused()
            page.wait_for_function('__lightFrames.at(-1) === 0')
            page.evaluate("window.AtelierMotionPolicy = {mode: () => 'full'}")
            page.emulate_media(reduced_motion='no-preference',forced_colors='none')
            trial = page.get_by_role('button',name='Sweep light')
            trial.press('Enter')
            expect(trial).to_have_attribute('aria-disabled','true')
            page.wait_for_function('__lightFrames.some(light=>light > 0 && light !== .72)')
            expect(trial).to_have_attribute('aria-disabled','false')
            self.assertEqual(page.evaluate('__lightFrames.at(-1)'),0)
            self.assertEqual(requests, [('A',TARGET)], 'The sweep and readout reuse the current decoded maps')
            page.emulate_media(reduced_motion='reduce',forced_colors='active')


            peek.click()
            expect(status).to_have_text('Saved preview · your draft is unchanged')
            page.evaluate('edit.colors[0].rgba = [.8,.1,.3,1]; AtelierMaterialBallUI.update(host,true)')
            expect(status).to_have_text('Live preview · unsaved changes')
            latest = frame.evaluate('canvas=>canvas.toDataURL()')
            self.assertNotIn(latest, (draft, saved))
            peek.click()
            expect(status).to_have_text('Saved preview · your draft is unchanged')
            plate = frame.locator('..')
            frame.hover()
            page.mouse.down()
            expect(plate).to_have_attribute('data-dragging','true')
            peek.focus()
            version = 'hold'
            page.evaluate('AtelierMaterialBall.invalidate("A")')
            expect(plate).not_to_have_attribute('data-dragging','true',timeout=1000)
            page.mouse.up()
            expect(peek).to_have_attribute('aria-pressed','false')
            expect(peek).to_be_focused()
            self.assertEqual(frame.evaluate('canvas=>canvas.toDataURL()'), latest,
                             'Version refresh must remove old saved pixels immediately')
            expect(peek).to_have_attribute('aria-disabled','true')
            # Bound the wait for the replacement manifest, and test a verified fallback.
            for _ in range(50):
                if pending:
                    break
                page.wait_for_timeout(20)
            self.assertTrue(pending)
            version = 'two'
            pending.pop().fulfill(json={'ok':False,'reason':'No verified saved surface'})
            expect(status).to_have_text('No verified saved surface')
            expect(peek).to_have_attribute('aria-disabled','true')
            expect(frame).to_be_hidden()

            page.evaluate('project = "B"; AtelierMaterialBallUI.projectChanged(project)')
            expect(page.locator('#mat-stage')).to_be_hidden()
            page.evaluate('openPeek("Missing")')
            expect(status).to_have_text('No verified saved surface')
            expect(peek).to_have_count(0)
            self.assertEqual(page.evaluate('edit.colors[0].rgba'), [.8,.1,.3,1])


if __name__ == "__main__":
    unittest.main()
