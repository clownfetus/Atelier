"""Exercise the production lazy renderer with procedural maps, not game assets."""
from base64 import b64decode
from io import BytesIO
from pathlib import Path
import unittest
from urllib.parse import parse_qs, urlsplit

from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright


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
              live.draw({colors:[{name:'Base Color Tint',rgba:[.1,.8,.2,1]}]});
              const tinted = canvas.toDataURL();
              live.draw({scalars:[{name:'Roughness',value:.15},{name:'Metallic',value:.6}]});
              const edited = canvas.toDataURL();
              live.draw();
              const undone = canvas.toDataURL();
              live.dispose();
              return {tintChanges:saved!==tinted, roughnessChanges:saved!==edited, restored:saved===undone};
            }''', TARGET)
            self.assertEqual(pixels, {'tintChanges': True, 'roughnessChanges': True, 'restored': True})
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


if __name__ == "__main__":
    unittest.main()
