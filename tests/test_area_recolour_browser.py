# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Read-only area recolour proof, exercised with real Three geometry and DOM controls."""
from pathlib import Path
import unittest
from playwright.sync_api import expect, sync_playwright

GUI = Path(__file__).resolve().parents[1] / 'gui'
HTML = '''<script type="importmap">{"imports":{"three":"/vendor/three/three.module.min.js"}}</script>
<main></main><button id="ordinary">Normal recolour</button>'''


class AreaPreviewBrowserTest(unittest.TestCase):
    def setUp(self):
        p = sync_playwright().start()
        self.addCleanup(p.stop)
        browser = p.chromium.launch()
        self.addCleanup(browser.close)
        self.page = page = browser.new_page()
        page.route('http://atelier.test/', lambda r: r.fulfill(body=HTML, content_type='text/html'))
        page.route('http://atelier.test/**/*.js', lambda r: r.fulfill(
            path=GUI / r.request.url.removeprefix('http://atelier.test/'), content_type='text/javascript'))
        page.goto('http://atelier.test/')

    def setup_scene(self, shared=False):
        self.page.evaluate("""async shared => {
          const THREE=await import('three');
          const {createAreaRecolourProof}=await import('/viewport-area-recolour.js');
          const source=document.createElement('canvas'); source.width=32;source.height=16;
          const ctx=source.getContext('2d');ctx.fillStyle='#b41414';ctx.fillRect(0,0,32,16);
          const original=new THREE.CanvasTexture(source); original.flipY=false;
          const material=new THREE.MeshBasicMaterial({map:original}); material.name='Gear';
          const root=new THREE.Group();
          function part(x,u){
            const g=new THREE.PlaneGeometry(1,1);
            const uv=g.getAttribute('uv');
            for(let i=0;i<uv.count;i++) uv.setX(i,u+uv.getX(i)*.25);
            const m=new THREE.Mesh(g,material);
            m.position.x=x;root.add(m);return m;
          }
          const parts=[part(0,0),part(2,shared?0:.5)];
          let disposed=0;
          const proof=createAreaRecolourProof({ready:()=>true,invalidate:()=>{},
            source:()=>({base:original,root,materialSet:new Set([material])}),
            retireTexture:tex=>{disposed++;tex.dispose();}});
          document.querySelector('main').append(proof.section('Gear',document.querySelector('#ordinary')));
          window.sceneFixture={pick:i=>proof.pick({name:'Gear',object:parts[i],material,faceIndex:0}),
            sample:x=>[...material.map.image.getContext('2d').getImageData(x,8,1,1).data],
            restored:()=>material.map===original, disposed:()=>disposed};
        }""", shared)

    def test_same_red_two_targets_restores_map_on_clear(self):
        self.setup_scene()
        p = self.page
        p.get_by_role('button',name='Pick area on model').click()
        self.assertTrue(p.locator('#ordinary').evaluate('el=>el.inert'))
        p.evaluate('sceneFixture.pick(0)')
        expect(p.get_by_label('Area 1 colour')).to_be_focused()
        self.assertEqual(p.evaluate('[2,9,18].map(sceneFixture.sample)'),
                         [[112,74,43,255],[180,20,20,255],[180,20,20,255]])
        p.get_by_role('button',name='Pick another area').click()
        p.evaluate('sceneFixture.pick(1)')
        self.assertEqual(p.evaluate('[2,9,18].map(sceneFixture.sample)'),
                         [[112,74,43,255],[180,20,20,255],[21,19,23,255]])
        p.get_by_role('button',name='Clear preview').click()
        expect(p.get_by_role('button',name='Pick area on model')).to_be_focused()
        self.assertTrue(p.evaluate('sceneFixture.restored() && sceneFixture.disposed()===1'))
        self.assertFalse(p.locator('#ordinary').evaluate('el=>el.inert'))

    def test_shared_uv_asks_before_previewing_and_restores_map(self):
        self.setup_scene(shared=True)
        p = self.page
        p.get_by_role('button',name='Pick area on model').click()
        p.evaluate('sceneFixture.pick(0)')
        expect(p.get_by_role('status')).to_contain_text('same texture pixels')
        self.assertTrue(p.evaluate('sceneFixture.restored()'))
        p.get_by_role('button',name='Preview 2 linked areas').click()
        self.assertEqual(p.evaluate('sceneFixture.sample(2)'),[112,74,43,255])
        p.get_by_role('button',name='Clear preview').click()
        self.assertTrue(p.evaluate('sceneFixture.restored()'))


if __name__=='__main__':
    unittest.main()

