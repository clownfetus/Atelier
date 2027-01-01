# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Viewport SVG lifecycle against the real module, with controlled local geometry only."""
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

# Appended only to the intercepted module in this isolated test page. Production has no hooks.
HOOK = r"""
(() => {
  const nativeFetch = window.atelierFetch;
  const modelRequests = [], skinRequests = [], materialRequests = [], scenes = [];
  let immediate = false, deferSkins = false;
  let skinList = [{name:'Fixture mesh', game_rel:'Characters/1029/1029001/Meshes/Fixture'}];
  const response = value => ({json:async()=>value});
  function sceneFor(name) {
    const group = new THREE.Group(); group.name = name;
    const geometry = new THREE.BoxGeometry(1, 2, 1);
    const material = new THREE.MeshStandardMaterial({color:0xaccbff});
    material.name = 'Fixture material';
    const record = {name, geometryDisposed:false, materialDisposed:false};
    geometry.addEventListener('dispose', () => record.geometryDisposed = true);
    material.addEventListener('dispose', () => record.materialDisposed = true);
    group.add(new THREE.Mesh(geometry, material)); scenes.push(record);
    return {scene:group};
  }
  loader.loadAsync = url => immediate ? Promise.resolve(sceneFor(url)) : new Promise((resolve, reject) => {
    modelRequests.push({url, resolve:()=>resolve(sceneFor(url)), reject:()=>reject(Error('Fixture decode failure'))});
  });
  window.atelierFetch = (url, options, project) => {
    if (String(url).startsWith('/api/skin_meshes')) {
      if (!deferSkins) return Promise.resolve(response(skinList));
      return new Promise((resolve, reject) => skinRequests.push({
        resolve:value=>resolve(response(value)), reject:()=>reject(Error('Fixture index failure'))
      }));
    }
    if (url === '/api/skin_materials') return new Promise(resolve => materialRequests.push(
      ()=>resolve(response({ok:true, materials:{}}))));
    if (String(url).startsWith('/api/browse_material_dirs')) return Promise.resolve(response({dirs:[]}));
    return nativeFetch(url, options, project);
  };
  window.__viewportMotion = {
    configure(options={}) {
      immediate = Boolean(options.immediate); deferSkins = Boolean(options.deferSkins);
      skinList = options.skinList ?? [{name:'Fixture mesh', game_rel:'Characters/1029/1029001/Meshes/Fixture'}];
    },
    model: (index, fail=false) => modelRequests[index][fail ? 'reject' : 'resolve'](),
    skin: (index, value, fail=false) => skinRequests[index][fail ? 'reject' : 'resolve'](value),
    settleMaterials: () => materialRequests.splice(0).forEach(resolve=>resolve()),
    view:() => [[-.5,1,-.5],[.5,-1,.5],[.5,1,.5]].flatMap(p => {
      const v = new THREE.Vector3(...p).project(camera);
      return [v.x * renderer.domElement.clientWidth / 2, v.y * renderer.domElement.clientHeight / 2];
    }),
    guard(kind) { saving = kind === 'saving'; edited = kind === 'edited' ? {Fixture:{Tint:[1,0,0,1]}} : {}; refreshFoot(); },
    state: () => ({generation, animating:!!raf, children:modelRoot?.children.map(child=>child.name) || [],
      modelRequests:modelRequests.length, skinRequests:skinRequests.length,
      materialRequests:materialRequests.length, scenes})
  };
})();
"""


def run_viewport_motion_checks(page, context, url, report, checks):
    motion_page = context.new_page()
    errors = []
    motion_page.on('pageerror', lambda error: errors.append(str(error)))
    motion_page.route('**/static/viewport.js', lambda route: route.fulfill(
        body=(ROOT / 'gui/viewport.js').read_text(encoding='utf-8') + HOOK,
        content_type='text/javascript'))
    try:
        motion_page.goto(url)
        motion_page.wait_for_function('window.__viewportMotion && window.AtelierMotion?.glyph && window.atelierProject?.()')
        motion_page.wait_for_selector('#grid-area .card')
        motion_page.emulate_media(reduced_motion='no-preference')
        motion_page.evaluate("""() => {
          window.originalGlyph = AtelierMotion.glyph;
          window.viewportMotionEvents = [];
          // Only the mesh loader's glyph is recorded; the appearance loader in the corner has its own checks.
          AtelierMotion.glyph = {...originalGlyph, mount(host, options) {
            if (host.id !== 'viewport-loading-motion-host') return originalGlyph.mount(host, options);
            viewportMotionEvents.push(options.state);
            const instance = originalGlyph.mount(host, options);
            return {
              set(state) { viewportMotionEvents.push(state); instance.set(state); },
              destroy() { viewportMotionEvents.push('destroy'); instance.destroy(); }
            };
          }};
        }""")

        def start_mesh(name='Fixture', immediate=False):
            motion_page.evaluate("""args => {
              const game_rel = 'Characters/1029/1029001/Meshes/' + args.name;
              __viewportMotion.configure({immediate:args.immediate,
                skinList:[{name:args.name,game_rel,kind:'body'}]});
              window.viewportOpen = AtelierViewport.openMesh(game_rel, args.name, '1029001');
            }""", {'name': name, 'immediate': immediate})

        def close_preview():
            motion_page.evaluate("async () => {__viewportMotion.guard(''); await AtelierViewport.close(); __viewportMotion.settleMaterials();}")
            assert not motion_page.evaluate("document.getElementById('viewport-overlay').classList.contains('active')")
            assert not motion_page.evaluate('__viewportMotion.state().animating')
            assert motion_page.locator('#viewport-loading-motion-host svg').count() == 0

        start_mesh('Slow materials')
        # Cold Studio initialises the room before it requests the first mesh.
        motion_page.wait_for_function('__viewportMotion.state().modelRequests === 1')
        loader = motion_page.locator('#viewport-loading-motion-host')
        assert loader.get_attribute('data-glyph-state') == 'busy' and loader.get_attribute('data-glyph-asset') == 'mesh'
        assert loader.get_attribute('data-glyph-tier') == 'stage'
        motion_page.evaluate('__viewportMotion.model(0); viewportOpen')
        assert motion_page.locator('#viewport-loading').is_hidden()
        assert motion_page.locator('#viewport-loading-motion-host svg').count() == 0
        assert motion_page.evaluate('__viewportMotion.state().materialRequests') == 1
        assert motion_page.evaluate('__viewportMotion.state().children.length') == 1
        assert motion_page.evaluate("viewportMotionEvents.slice(-2)") == ['busy', 'destroy'], 'A model that arrives never forms the A'
        close_preview()
        start_mesh('Immediate fixture', immediate=True)
        motion_page.evaluate('viewportOpen')
        assert motion_page.locator('#viewport-loading').is_hidden()
        assert motion_page.evaluate("viewportMotionEvents.slice(-2)") == ['busy', 'destroy']
        close_preview()
        checks.append('Real viewport shows the mesh loader, reveals fast geometry immediately and never forms the A, even with pending material responses')

        motion_page.evaluate("__viewportMotion.configure({skinList:[]}); AtelierViewport.open('1029001', 'Empty fixture')")
        assert motion_page.locator('#viewport-loading-motion-host').get_attribute('data-glyph-state') == 'warning'
        assert motion_page.locator('#viewport-loading-msg').inner_text() == 'No meshes found for this skin.'
        close_preview()
        before = motion_page.evaluate('__viewportMotion.state().modelRequests')
        motion_page.evaluate("() => { __viewportMotion.configure(); window.viewportOpen = AtelierViewport.open('1029001', 'Failed skin fixture'); }")
        motion_page.wait_for_function(f'__viewportMotion.state().modelRequests === {before + 1}')
        motion_page.evaluate(f'__viewportMotion.model({before}, true); viewportOpen')
        assert motion_page.locator('#viewport-loading-motion-host').get_attribute('data-glyph-state') == 'error'
        assert motion_page.locator('#viewport-loading-msg').inner_text() == 'Failed to load meshes. Fixture mesh: Fixture decode failure'
        close_preview()
        before = motion_page.evaluate('__viewportMotion.state().modelRequests')
        start_mesh('Failed mesh fixture')
        motion_page.evaluate(f'__viewportMotion.model({before}, true); viewportOpen')
        assert motion_page.locator('#viewport-loading-motion-host').get_attribute('data-glyph-state') == 'error'
        assert 'Fixture decode failure' in motion_page.locator('#viewport-loading-msg').inner_text()
        close_preview()
        before = motion_page.evaluate('__viewportMotion.state().skinRequests')
        motion_page.evaluate("() => { __viewportMotion.configure({deferSkins:true}); window.viewportOpen=AtelierViewport.open('1029001', 'Failed index fixture'); }")
        motion_page.evaluate(f'__viewportMotion.skin({before}, [], true); viewportOpen')
        assert motion_page.locator('#viewport-loading-motion-host').get_attribute('data-glyph-state') == 'error'
        assert 'Fixture index failure' in motion_page.locator('#viewport-loading-msg').inner_text()
        close_preview()
        checks.append('Real viewport maps no meshes, failed decoding and failed index requests to truthful static outcomes')

        # The selected costume's full-body render sits behind the loader only.
        from io import BytesIO
        from PIL import Image
        art = BytesIO(); Image.new('RGBA', (96, 96), (210, 160, 60, 255)).save(art, 'PNG'); art = art.getvalue()
        motion_page.route('**/api/catalogue/thumbnail/*', lambda route: route.fulfill(body=art, content_type='image/png'))
        motion_page.route('**/api/catalogue/fullskin/1029001?framing=subject', lambda route: route.fulfill(body=art, content_type='image/png'))

        def motion_mode(value):
            motion_page.evaluate("value=>{const c=document.getElementById('settings-motion');c.value=value;c.dispatchEvent(new Event('change'));}", value)

        def open_from_art(name, skin_id='1029001', side=None):
            if side:
                motion_page.route('**/api/skin_meshes?skin_id=' + skin_id, lambda route: route.fulfill(json=[
                    {'name':name,'game_rel':f'Characters/1029/{skin_id}/Meshes/{name}','kind':'body'}
                ]), times=1)
            motion_page.evaluate("""async ([name,skinId,side]) => {
              document.querySelector('.poster-fixture')?.remove();
              const card=document.createElement('button');card.className='card poster-fixture';
              card.style='position:fixed;left:40px;top:140px;width:120px;height:150px;z-index:5;padding:0';
              const image=new Image();image.className='hero-portrait';image.style='width:100%;height:100%;object-fit:cover';
              image.src='/api/catalogue/thumbnail/1029001';card.append(image);document.body.append(card);
              await image.decode();card.focus();
              const game_rel='Characters/1029/'+skinId+'/Meshes/'+name;
              __viewportMotion.configure({skinList:[{name,game_rel,kind:'body'}]});
              if (side) {
                if (side === 'right') { card.style.left = 'auto'; card.style.right = '40px'; }
                card.onclick = () => {
                  window.viewportOpen=openRosterSkin({path:'Characters/1029/'+skinId, name},card);
                };
                card.click();
              } else window.viewportOpen=AtelierViewport.openMesh(game_rel,name,skinId);
            }""", [name,skin_id,side])

        def settle_materials():
            # The studio can ask for its material set more than once; answer until appearance loading ends.
            motion_page.wait_for_function('__viewportMotion.state().materialRequests > 0')
            for _ in range(60):
                motion_page.evaluate('__viewportMotion.settleMaterials()')
                if not motion_page.evaluate("document.getElementById('viewport-stage').classList.contains('vp-assets-loading')"):
                    break
                motion_page.wait_for_timeout(50)

        motion_mode('full')
        before = motion_page.evaluate('__viewportMotion.state().modelRequests')
        motion_page.evaluate("""() => {
          const animate = Element.prototype.animate;
          window.apertures = [];
          Element.prototype.animate = function(frames, options) {
            const animation = animate.call(this, frames, options);
            if (this.matches('.vp-poster')) {
              apertures.push({frames, duration:options.duration});
              animation.pause(); animation.currentTime = 28;
            }
            return animation;
          };
        }""")
        open_from_art('Poster fixture', side='left')
        motion_page.wait_for_function("document.querySelector('.vp-poster img')?.naturalWidth > 0")
        assert motion_page.locator('.vp-poster img').get_attribute('src') == '/api/catalogue/fullskin/1029001?framing=subject'
        layout = motion_page.evaluate("""() => {
          const poster = document.querySelector('.vp-poster');
          const cutout = poster.querySelector('img').getBoundingClientRect();
          const loading = document.getElementById('viewport-loading');
          const stage = loading.getBoundingClientRect();
          const glyph = document.getElementById('viewport-loading-slot').getBoundingClientRect();
          return {behind: poster.parentElement === loading && +getComputedStyle(poster).zIndex < +getComputedStyle(document.getElementById('viewport-loading-slot')).zIndex,
            large: Math.min(cutout.width, cutout.height) >= 0.7 * Math.min(stage.width, stage.height),
            centred: cutout.top <= glyph.top && cutout.bottom >= glyph.bottom && cutout.left <= glyph.left && cutout.right >= glyph.right};
        }""")
        assert layout == {'behind': True, 'large': True, 'centred': True}, layout
        apertures = motion_page.evaluate('apertures')
        assert len(apertures) == 1 and 200 <= apertures[0]['duration'] <= 280, apertures
        frames = apertures[0]['frames']
        assert all(list(frame) == ['clipPath'] and frame['clipPath'].startswith('circle(') for frame in frames), frames
        assert float(frames[0]['clipPath'].split(' at ')[1].split('%')[0]) < 50
        motion_page.locator('#viewport-loading').screenshot(path=str(report/'viewport-card-aperture.png'))
        motion_page.locator('.vp-poster').evaluate('node => node.getAnimations()[0].play()')
        # Prove the poster is actually painted, not merely an IMG with naturalWidth.
        motion_page.wait_for_function("!document.querySelector('.vp-poster').getAnimations().length")
        loader_png = motion_page.locator('#viewport-loading').screenshot(path=str(report / 'viewport-fullskin-painted.png'))
        with Image.open(BytesIO(loader_png)) as shot:
            pixel = shot.getpixel((shot.width//2, shot.height//4))
            assert all(abs(actual - expected) <= 1 for actual, expected in zip(pixel[:3], (117, 98, 58))), pixel
        motion_page.evaluate(f'__viewportMotion.model({before})')
        motion_page.wait_for_function("!document.querySelector('.vp-poster')")
        motion_page.wait_for_function("document.getElementById('viewport-loading').style.display === 'none'")
        # While the appearance loads, the texture loader works Inline in the corner; the model stays in view.
        motion_page.wait_for_selector('#viewport-appearance:not([hidden]) .viewport-appearance-glyph[data-glyph-state="busy"][data-glyph-asset="texture"][data-glyph-tier="inline"]')
        corner = motion_page.evaluate("""() => {
          const stage=document.getElementById('viewport-stage').getBoundingClientRect(),notice=document.getElementById('viewport-appearance').getBoundingClientRect();
          return {left:notice.left-stage.left<40,bottom:stage.bottom-notice.bottom<40,canvas:getComputedStyle(document.getElementById('viewport-canvas')).visibility};
        }""")
        assert corner == {'left': True, 'bottom': True, 'canvas': 'visible'}, corner
        from PIL import ImageChops
        stage = motion_page.locator('#viewport-stage')
        model_png = stage.screenshot(path=str(report / 'viewport-geometry-no-fullskin-pending-materials.png'))
        canvas = motion_page.locator('#viewport-canvas')
        canvas.evaluate("(node) => {node.style.visibility='hidden';}")
        try:
            without_canvas = stage.screenshot()
        finally:
            canvas.evaluate("(node) => {node.style.removeProperty('visibility');}")
        with Image.open(BytesIO(model_png)).convert('RGB') as model_shot, Image.open(BytesIO(without_canvas)).convert('RGB') as empty_shot:
            diff = ImageChops.difference(model_shot, empty_shot).getbbox()
            assert diff and diff[2]-diff[0] > 60 and diff[3]-diff[1] > 60, diff
        assert not motion_page.locator('.vp-poster').count()
        # Orbit through the real canvas while materials are deliberately held.
        bounds = canvas.bounding_box()
        x, y = bounds['x'] + .5*bounds['width'], bounds['y'] + .5*bounds['height']
        initial_view = motion_page.evaluate('__viewportMotion.view()')
        motion_page.mouse.move(x, y)
        motion_page.mouse.down()
        motion_page.mouse.move(x + 76, y + 15, steps=5)
        motion_page.mouse.up()
        motion_page.wait_for_function('!__viewportMotion.state().animating', timeout=30000)
        inspected_view = motion_page.evaluate('__viewportMotion.view()')
        assert inspected_view != initial_view and motion_page.locator('#viewport-appearance').is_visible()
        settle_materials()
        motion_page.wait_for_function("!document.querySelector('.vp-poster')")
        motion_page.wait_for_function('!__viewportMotion.state().animating', timeout=30000)
        final_view = motion_page.evaluate('__viewportMotion.view()')
        # OrbitControls can retain subpixel damping after it stops emitting changes.
        assert max(abs(a-b) for a,b in zip(final_view, inspected_view)) < 1, (initial_view, inspected_view, final_view)
        checks.append('Orbit is live before the materials finish and their arrival keeps the inspected camera pose')
        assert motion_page.evaluate("(n => n.hidden && !n.querySelector('svg,canvas') && !n.querySelector('[data-atelier-motion]'))(document.getElementById('viewport-appearance'))")
        close_preview()

        # A separate late part must not reset a zoom made on the already-visible body.
        before = motion_page.evaluate('__viewportMotion.state().modelRequests')
        motion_page.evaluate("""() => {
          __viewportMotion.configure({skinList:[
            {name:'Body', game_rel:'Characters/1029/1029001/Meshes/Body', kind:'body'},
            {name:'Accessory', game_rel:'Characters/1029/1029001/Meshes/Accessory', kind:'weapon'}
          ]});
          window.viewportOpen=AtelierViewport.open('1029001','Late accessory');
        }""")
        motion_page.wait_for_function(f'__viewportMotion.state().modelRequests === {before + 1}')
        motion_page.evaluate(f'__viewportMotion.model({before})')
        motion_page.wait_for_function(f'__viewportMotion.state().modelRequests === {before + 2}')
        assert motion_page.locator('#viewport-loading').is_hidden() and not motion_page.locator('.vp-poster').count()
        motion_page.mouse.move(x, y)
        motion_page.mouse.wheel(0, -240)
        motion_page.wait_for_function("document.getElementById('viewport-view').value === 'custom'")
        motion_page.wait_for_function('!__viewportMotion.state().animating', timeout=30000)
        zoomed = motion_page.evaluate('__viewportMotion.view()')
        motion_page.evaluate(f'__viewportMotion.model({before + 1}); viewportOpen')
        settle_materials()
        motion_page.wait_for_function('!__viewportMotion.state().animating', timeout=30000)
        after = motion_page.evaluate('__viewportMotion.view()')
        assert max(abs(a-b) for a,b in zip(zoomed, after)) < 1, (zoomed, after)
        checks.append('A late accessory does not reset the zoom applied while the body was already inspectable')
        close_preview()

        # The selected material-set costume, not the donor mesh ID, is requested.
        late = []
        motion_page.route('**/api/catalogue/fullskin/1029008?framing=subject', lambda route: late.append(route))
        before = motion_page.evaluate('__viewportMotion.state().modelRequests')
        motion_page.evaluate("""() => {
          __viewportMotion.configure({skinList:[{name:'Late costume',
            game_rel:'Characters/1029/1029001/Meshes/Late',kind:'body'}]});
          window.viewportOpen=AtelierViewport.open('1029001','Late costume',null,'1029008');
        }""")
        motion_page.wait_for_function(f'__viewportMotion.state().modelRequests === {before + 1}')
        motion_page.evaluate(f'__viewportMotion.model({before})')
        motion_page.wait_for_function("""() => document.getElementById('viewport-loading').style.display === 'none'
          && document.getElementById('viewport-stage').classList.contains('vp-assets-loading')""")
        assert len(late) == 1
        late.pop().fulfill(body=art, content_type='image/png')
        motion_page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
        assert not motion_page.locator('.vp-poster').count()
        assert stage.evaluate("(node) => node.classList.contains('vp-assets-loading')")
        settle_materials()
        motion_page.wait_for_function("!document.querySelector('.vp-poster')")
        close_preview()
        checks.append('An exact selected-variant image arriving after geometry is ignored even while materials are busy')

        before = motion_page.evaluate('__viewportMotion.state().modelRequests')
        motion_page.evaluate('apertures.length = 0')
        open_from_art('Right poster', side='right')
        motion_page.wait_for_function("document.querySelector('.vp-poster')")
        frames = motion_page.evaluate("apertures[0].frames")
        assert float(frames[0]['clipPath'].split(' at ')[1].split('%')[0]) > 50
        motion_mode('calm')
        assert motion_page.evaluate("!document.querySelector('.vp-poster').getAnimations().length")
        motion_page.evaluate(f'__viewportMotion.model({before})')
        settle_materials()
        close_preview()
        before = motion_page.evaluate('__viewportMotion.state().modelRequests')
        motion_page.evaluate('apertures.length = 0')
        open_from_art('Calm poster', side='left')
        motion_page.wait_for_function("document.querySelector('.vp-poster')")
        assert not motion_page.evaluate('apertures')
        motion_page.evaluate(f'__viewportMotion.model({before})')
        settle_materials()
        close_preview()
        checks.append('The roster opens one clipped artwork layer from the clicked side and cancels to still artwork in Calm')

        motion_mode('off')
        before = motion_page.evaluate('__viewportMotion.state().modelRequests')
        open_from_art('Still poster fixture', side='right')
        motion_page.wait_for_function("document.querySelector('.vp-poster')")
        assert motion_page.evaluate("!document.querySelector('.vp-poster').getAnimations().length")
        motion_page.evaluate(f'__viewportMotion.model({before})')
        settle_materials()
        motion_page.wait_for_function("!document.querySelector('.vp-poster')")
        close_preview()

        motion_mode('full')
        before = motion_page.evaluate('__viewportMotion.state().modelRequests')
        open_from_art('Failed poster fixture')
        motion_page.wait_for_function("document.querySelector('.vp-poster')")
        motion_page.evaluate(f'__viewportMotion.model({before}, true); viewportOpen')
        motion_page.wait_for_function("!document.querySelector('.vp-poster')")
        assert 'Fixture decode failure' in motion_page.locator('#viewport-loading-msg').inner_text()
        close_preview()
        before = motion_page.evaluate('__viewportMotion.state().modelRequests')
        open_from_art('Closed poster fixture')
        motion_page.wait_for_function("document.querySelector('.vp-poster')")
        close_preview()
        assert not motion_page.locator('.vp-poster').count()
        motion_page.evaluate(f'__viewportMotion.model({before}); viewportOpen')
        assert not motion_page.locator('.vp-poster').count()
        # A missing exact stock render must not start a generic spray or block the mesh.
        missing_url = '**/api/catalogue/fullskin/1029009?framing=subject'
        motion_page.route(missing_url, lambda route: route.fulfill(status=404))
        before = motion_page.evaluate('__viewportMotion.state().modelRequests')
        with motion_page.expect_response(missing_url) as missing:
            open_from_art('No full-body reference', '1029009')
        assert missing.value.status == 404
        motion_page.evaluate(f'__viewportMotion.model({before})')
        settle_materials()
        assert not motion_page.locator('.vp-poster').count()
        close_preview()
        motion_page.evaluate("document.querySelector('.poster-fixture')?.remove()")
        checks.append('The exact full-body costume render paints behind the loader only, is gone before visible geometry with pending materials, and stays absent on errors or close')

        before = motion_page.evaluate('__viewportMotion.state().modelRequests')
        start_mesh('Old fixture')
        motion_page.evaluate("() => { window.oldViewportOpen=viewportOpen; }")
        start_mesh('New fixture')
        assert motion_page.locator('#viewport-loading-motion-host svg').count() == 1
        motion_page.evaluate(f'__viewportMotion.model({before}); oldViewportOpen')
        assert motion_page.locator('#viewport-loading-motion-host').get_attribute('data-glyph-state') == 'busy'
        assert motion_page.evaluate('__viewportMotion.state().children.length') == 0
        assert motion_page.evaluate('__viewportMotion.state().scenes.at(-1).geometryDisposed')
        assert motion_page.evaluate('__viewportMotion.state().scenes.at(-1).materialDisposed')
        motion_page.evaluate(f'__viewportMotion.model({before + 1}); viewportOpen')
        assert 'New%20fixture' in motion_page.evaluate('__viewportMotion.state().children[0]')
        close_preview()
        before = motion_page.evaluate('__viewportMotion.state().modelRequests')
        start_mesh('Closed fixture')
        close_preview()
        motion_page.evaluate(f'__viewportMotion.model({before}); viewportOpen')
        assert motion_page.evaluate('__viewportMotion.state().children.length') == 0
        assert motion_page.evaluate('__viewportMotion.state().scenes.at(-1).geometryDisposed')
        assert motion_page.locator('#viewport-loading-motion-host svg').count() == 0
        # A stale rejected request must not replace the next loader with an error.
        before = motion_page.evaluate('__viewportMotion.state().modelRequests')
        start_mesh('Old rejected fixture')
        motion_page.evaluate('() => { window.oldViewportOpen=viewportOpen; }')
        start_mesh('Current fixture')
        motion_page.evaluate(f'__viewportMotion.model({before}, true); oldViewportOpen')
        assert motion_page.locator('#viewport-loading-motion-host').get_attribute('data-glyph-state') == 'busy'
        motion_page.evaluate(f'__viewportMotion.model({before + 1}); viewportOpen')
        close_preview()
        for fail in (False, True):
            old_skin = motion_page.evaluate('__viewportMotion.state().skinRequests')
            before = motion_page.evaluate('__viewportMotion.state().modelRequests')
            motion_page.evaluate("() => { __viewportMotion.configure({deferSkins:true}); window.oldViewportOpen=AtelierViewport.open('1029001', 'Old index'); }")
            start_mesh('New index fixture')
            motion_page.evaluate(f'__viewportMotion.skin({old_skin}, [], {str(fail).lower()}); oldViewportOpen')
            assert motion_page.locator('#viewport-loading-motion-host').get_attribute('data-glyph-state') == 'busy'
            motion_page.evaluate(f'__viewportMotion.model({before}); viewportOpen')
            close_preview()
        checks.append('Rapid reopen/close cancels old motion, disposes late geometry and ignores stale failures')

        before = motion_page.evaluate('__viewportMotion.state().modelRequests')
        start_mesh('Protected fixture')
        motion_page.evaluate("window.protectedLoader=document.querySelector('#viewport-loading-motion-host svg'); window.savedConfirm=AtelierDialog; window.AtelierDialog={confirm:async()=>false}")
        try:
            for guard in ('saving', 'edited'):
                motion_page.evaluate("""guard => {
                  __viewportMotion.guard(guard);
                  if (!AtelierViewport.hasPendingEdits()) throw Error('Missing public pending-edit guard');
                  const priorConfirm = window.AtelierDialog;
                  window.AtelierDialog = {confirm:() => { throw Error('Export guard prompted to discard'); }};
                  document.getElementById('viewport-materials').classList.remove('empty');
                  document.getElementById('viewport-mat-section').style.display = 'flex';
                  try { AtelierViewport.focusPendingEdits(); }
                  finally { window.AtelierDialog = priorConfirm; }
                  const expectedFocus = guard === 'saving' ? 'viewport-status' : 'viewport-mat-save';
                  if (document.activeElement.id !== expectedFocus) throw Error('Pending-edit focus: expected ' + expectedFocus + ', got ' + document.activeElement.id);
                  if (!AtelierViewport.hasPendingEdits()) throw Error('Pending-edit focus discarded the draft');
                  AtelierViewport.close();
                  AtelierViewport.open('1029002', 'Blocked skin');
                  AtelierViewport.openMesh('Characters/1029/1029002/Meshes/Blocked', 'Blocked mesh', '1029002');
                }""", guard)
                assert motion_page.evaluate('document.querySelector("#viewport-loading-motion-host svg") === protectedLoader')
                assert motion_page.evaluate('__viewportMotion.state().modelRequests') == before + 1
                assert motion_page.evaluate("document.getElementById('viewport-overlay').classList.contains('active')")
        finally:
            motion_page.evaluate("window.AtelierDialog=savedConfirm; __viewportMotion.guard('')")
        motion_page.evaluate(f'__viewportMotion.model({before}); viewportOpen')
        close_preview()
        assert not motion_page.evaluate('AtelierViewport.hasPendingEdits()')
        checks.append('Save/dirty guards protect close/reopen; public export guards retain drafts and focus Save/status without discard prompts')

        for failure in ('missing', 'mount', 'state'):
            motion_page.evaluate("""failure => {
              AtelierMotion.glyph = failure === 'missing' ? undefined : failure === 'mount'
                ? {mount:()=>{throw Error('Fixture mount failure')}}
                : {mount(host, options) {
                    const instance=originalGlyph.mount(host, options);
                    return {set:()=>{throw Error('Fixture state failure')}, destroy:()=>instance.destroy()};
                  }};
            }""", failure)
            before = motion_page.evaluate('__viewportMotion.state().modelRequests')
            start_mesh(f'{failure} presentation fixture')
            if failure != 'state':
                assert motion_page.locator('#viewport-loading-slot .viewport-loader-fallback').is_visible()
            motion_page.evaluate(f'__viewportMotion.model({before}); viewportOpen')
            assert motion_page.locator('#viewport-loading').is_hidden(), failure
            assert motion_page.evaluate('__viewportMotion.state().children.length') == 1
            assert motion_page.locator('#viewport-loading-motion-host svg').count() == 0
            close_preview()
        motion_page.evaluate('AtelierMotion.glyph=originalGlyph')
        checks.append('Missing, throwing mount and throwing state presentation cannot prevent geometry loading or ready cleanup')

        before = motion_page.evaluate('__viewportMotion.state().modelRequests')
        start_mesh('Visible loader fixture')
        for width, height in ((1024, 768), (1400, 900)):
            motion_page.set_viewport_size({'width': width, 'height': height})
            for theme in ('light', 'dark'):
                motion_page.locator('#settings-theme').select_option(theme, force=True)
                dimensions = motion_page.locator('#viewport-loading-motion-host svg').evaluate("""svg => {
                  const rect=svg.getBoundingClientRect();
                  return {width:rect.width, height:rect.height, tier:svg.parentElement.dataset.glyphTier,
                    halo:getComputedStyle(svg.querySelector('.glyph-piece')).stroke};
                }""")
                # Browser transforms can round a CSS pixel to 111.99997 here.
                assert abs(dimensions['width'] - 135) < .01 and abs(dimensions['height'] - 112) < .01, dimensions
                assert dimensions['tier'] == 'stage' and dimensions['halo'] == 'rgb(23, 35, 55)', dimensions
                motion_page.screenshot(path=str(report / f'viewport-loader-{theme}-{width}.png'), animations='disabled')
                assert motion_page.locator('#viewport-inspect-tools').is_hidden()
                assert motion_page.locator('#viewport-tools').is_hidden()
        motion_page.evaluate(f'__viewportMotion.model({before}); viewportOpen')
        close_preview()
        checks.append('Viewport loader stays at the Stage tier on the dark stage in both themes at compact and standard desktop sizes')
        assert not errors, errors
    finally:
        motion_page.close()
