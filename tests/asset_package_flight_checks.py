# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Exercise the production asset package choreography with controlled preview pixels."""
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def check_asset_packages(page, report):
    page.set_content("""
      <style>
      :root { --atelier-texture:#4f80cc; --atelier-mesh:#45ab91; --atelier-material:#eb9a72; color:#eef1ef; background:#14161d; }
      body { margin:0;font:16px system-ui; } .at-micro-piece[data-piece=texture]{color:var(--atelier-texture)}
      .at-micro-piece[data-piece=mesh]{color:var(--atelier-mesh)}
      .at-micro-piece[data-piece=material]{color:var(--atelier-material)}
      .overlay:not(.active):not([inert]) #panel { visibility:hidden; } #panel { background:#202532; position:absolute;top:70px;left:58px;width:480px;height:310px;border:1px solid #454957;border-radius:18px;display:grid;place-content:center; }
      #sample { width:174px;height:168px; } #row { position:absolute;top:266px;right:80px;width:195px;height:54px;background:#272b35;border-radius:9px;display:flex;align-items:center;gap:9px;padding:4px 12px; }
      #target {display:block;width:38px;height:38px;background:#414652;border-radius:6px;}
      h1 {margin:18px 42px;font:600 17px system-ui;letter-spacing:.09em}
      </style><h1>ATELIER / ASSET PACKAGE FLIGHT</h1><div id=fixture-overlay class="overlay active"><div id=panel><canvas id=sample width=174 height=168></canvas></div></div>
      <div id=row><span id=target></span><span>Exact Mod tray row</span></div>""")
    page.evaluate("window.AtelierMotionPolicy={mode:()=>window.fullMode ? 'full' : 'off'};window.fullMode=true; window.AtelierMotion={ease:{standard:'linear'}}")
    for name in ('enhancements.js', 'asset-handoff.js'):
        page.add_script_tag(path=ROOT / 'gui' / 'motion' / name)
    page.add_style_tag(path=ROOT / 'gui' / 'motion' / 'enhancements.css')
    # Let the fixture's initial viewport resize settle before testing interruption.
    page.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    # 2A: canonical audio piece with --atelier-audio (#AA98E8)
    audio_piece = page.evaluate("""() => {
      const svg = AtelierMotion.microPiece('audio', 16);
      document.body.append(svg);
      const out = {
        tag: svg.tagName.toLowerCase(),
        piece: svg.dataset.piece,
        colour: getComputedStyle(svg).color,
        token: getComputedStyle(document.documentElement).getPropertyValue('--atelier-audio').trim().toUpperCase(),
      };
      svg.remove();
      return out;
    }""")
    assert audio_piece['tag'] == 'svg' and audio_piece['piece'] == 'audio', audio_piece
    assert audio_piece['token'] == '#AA98E8' and audio_piece['colour'] == 'rgb(170, 152, 232)', audio_piece
    signatures = []
    for kind in ('texture', 'mesh', 'material'):
        page.evaluate(r"""kind=>{
          const c=document.querySelector('#sample'), ctx=c.getContext('2d'), p=document.querySelector('#panel');
          const overlay=document.querySelector('#fixture-overlay');
          overlay.inert=false; overlay.classList.add('active'); ctx.clearRect(0,0,c.width,c.height);
          if(kind==='texture'){
            ctx.fillStyle='#525888';ctx.fillRect(0,0,174,168);ctx.fillStyle='#b692b7';
            ctx.beginPath();ctx.moveTo(0,125);ctx.lineTo(49,24);ctx.lineTo(108,60);ctx.lineTo(174,11);ctx.lineTo(174,168);ctx.lineTo(0,168);ctx.fill();
          } else if(kind==='mesh'){
            ctx.fillStyle='#202e38';ctx.fillRect(0,0,174,168);ctx.fillStyle='#87baab';
            ctx.beginPath();ctx.moveTo(18,96);ctx.lineTo(47,41);ctx.lineTo(65,61);ctx.lineTo(106,49);ctx.lineTo(133,33);ctx.lineTo(162,99);ctx.lineTo(123,123);ctx.lineTo(130,151);ctx.lineTo(45,151);ctx.lineTo(51,120);ctx.fill();
            ctx.strokeStyle='#385650';ctx.beginPath();ctx.moveTo(47,41);ctx.lineTo(51,120);ctx.lineTo(106,49);ctx.lineTo(130,151);ctx.stroke();
          }else{
            const g=ctx.createRadialGradient(68,50,3,86,83,84);g.addColorStop(0,'#ffe0ba');g.addColorStop(.48,'#df9568');g.addColorStop(1,'#65362f');
            ctx.fillStyle=g;ctx.beginPath();ctx.arc(87,84,77,0,2*Math.PI);ctx.fill();
          }
          const sample=AtelierAssetHandoff.samplePixels(c), to=AtelierAssetHandoff.visiblePoint(document.querySelector('#target'));
          const packaging=kind==='texture' ? null : AtelierAssetHandoff.foldBounds(p);
          window.previewSample=sample;
          if (packaging) {
            if (AtelierAssetHandoff.fly({piece:kind,from:sample.from,to,sample,packageBounds:packaging}))
              throw Error('A live editor acquired retirement paint');
            overlay.inert=true;
            overlay.classList.remove('active');
          }
          const done=AtelierAssetHandoff.fly({piece:kind,from:sample.from,to,sample,packageBounds:packaging,
            destination:'Fixture/'+kind,sourceArt:kind==='texture'?c:null,valid:()=>window.fullMode});
          if(!done)throw Error('No flight');
          window.moveOwner=document.querySelector('[data-asset-flight]');
          document.getAnimations().forEach(a=>{a.pause();a.currentTime=0});
        }""", kind)
        facts = page.evaluate(r"""kind=>{
          const owner=window.moveOwner, shell=document.querySelector('[data-asset-contour]');
          const preview=(shell||owner).querySelector('[data-asset-sample]'), art=owner.querySelector('svg[data-piece]');
          const main=owner.getAnimations()[0], move=main.effect.getKeyframes(), point=window.previewSample.from;
          const faces=[...owner.querySelectorAll('[data-asset-facet]')];
          const matches=(frame,x,y)=>{const [a,b]=Array.from(frame.transform.matchAll(/(-?[\d.]+)px/g),m=>+m[1]);return Math.abs(a-x+8)<1&&Math.abs(b-y+8)<1};
          const to=AtelierAssetHandoff.visiblePoint(document.querySelector('#target'));
          const fixed=shell?.getBoundingClientRect(), panel=document.querySelector('#panel').getBoundingClientRect();
          const shellMatched=!shell || (shell===document.querySelector('#panel') && shell.contains(preview) &&
            ['left','top','width','height'].every(k=>Math.abs(fixed[k]-panel[k])<1));
          const holds=move.slice(0,shell?3:4).every(frame=>matches(frame,point.x,point.y));
          const noFade = [...faces,...(shell?[shell,preview]:[])].every(node=>node.getAnimations().every(animation=>
             animation.effect.getKeyframes().every(frame=>!('opacity' in frame))));
          const contour=shell?.getAnimations()[0].effect.getKeyframes();
          const trueMorph=!shell || (new Set(contour.slice(0,4).map(frame=>frame.clipPath)).size===4 &&
             contour.every(frame=>frame.clipPath.startsWith('polygon(')));
          return {art:art.dataset.piece===kind, path:owner.dataset.destination==='Fixture/'+kind,
             package:!!shell, shellMatched, noFade, trueMorph, sample:preview===window.previewSample.canvas,
             anchored:holds&&matches(move.at(-1),to.x,to.y)&&(shell?move[1].transform===move[0].transform:move[1].transform!==move[0].transform),
             seal:faces.map(face=>face.dataset.assetFacet).join(','), facets:faces.length,
             hidden:getComputedStyle(art).visibility==='hidden', duration:main.effect.getTiming().duration}
        }""", kind)
        assert all(facts[k] for k in ('art','path','sample','anchored','hidden','shellMatched','noFade','trueMorph')), facts
        assert facts['package'] == (kind!='texture'), facts
        assert facts['facets'] == (2 if kind=='texture' else 0), facts
        if kind=='texture': signatures.append(facts['seal'])
        # 2A: parabolic arc lift at t ≈ 0.72 >= 24 px above straight chord between from and to.
        arc_check = page.evaluate("""() => {
          const owner = window.moveOwner, main = owner.getAnimations()[0];
          const to = AtelierAssetHandoff.visiblePoint(document.querySelector('#target'));
          const from = window.previewSample.from;
          const frames = main.effect.getKeyframes();
          const parseXY = tr => Array.from(tr.matchAll(/(-?[\\d.]+)px/g), m => +m[1]);
          const lerpY = (u) => from.y + (to.y - from.y) * u;
          let bestLift = -Infinity;
          for (const f of frames) {
            if (f.offset == null || f.offset < 0.62 || f.offset > 0.84) continue;
            const [x, y] = parseXY(f.transform);
            const u = Math.abs((x + 8) - from.x) / Math.max(1, Math.abs(to.x - from.x));
            const chordY = lerpY(Math.max(0, Math.min(1, u)));
            bestLift = Math.max(bestLift, chordY - (y + 8));
          }
          return { bestLift, frameCount: frames.length, duration: main.effect.getTiming().duration };
        }""")
        assert arc_check['bestLift'] >= 24, (kind, arc_check)
        assert 660 <= arc_check['duration'] <= 760, (kind, arc_check)
        for label, progress in (('source',0),('early',.13),('fold',.21),('sealed',.58),('travel',.78),('contact',.97)):
            page.evaluate("ms=>document.getAnimations().forEach(a=>a.currentTime=ms)", progress*facts['duration'])
            assert page.evaluate("window.moveOwner===document.querySelector('[data-asset-flight]')")
            if label == 'fold' and kind == 'texture':
                assert page.evaluate("getComputedStyle(document.querySelector('#sample')).visibility==='hidden'")
                assert page.evaluate("getComputedStyle(window.moveOwner.querySelector('[data-asset-crease]')).visibility==='visible'")
            if label == 'fold' and kind != 'texture':
                assert page.locator('[data-asset-contour]').evaluate("node=>getComputedStyle(node).visibility==='visible'")
                assert page.locator('[data-asset-contour] [data-asset-sample]').evaluate("node=>getComputedStyle(node).opacity==='1'")
            if label == 'sealed':
                assert page.evaluate("getComputedStyle(window.moveOwner.querySelector('svg[data-piece]')).visibility==='visible'")
                if kind=='texture':
                    assert page.evaluate("getComputedStyle(window.moveOwner.querySelector('[data-asset-facet]')).visibility==='hidden'")
                    assert page.evaluate("getComputedStyle(document.querySelector('#sample')).visibility==='visible'")
                else:
                    assert page.locator('[data-asset-contour]').evaluate("node=>getComputedStyle(node).visibility==='hidden'")
                    silhouette = page.locator('[data-asset-flight] svg').evaluate("""svg => {
                      const r=svg.firstElementChild.getBoundingClientRect(), matrix=new DOMMatrixReadOnly(
                        getComputedStyle(svg.parentElement).transform);
                      return {width:r.width, height:r.height, frontFacing:Math.abs(matrix.b)<1e-6&&Math.abs(matrix.c)<1e-6&&Math.abs(matrix.a-matrix.d)<1e-6};
                    }""")
                    assert silhouette['width']>=27.5 and silhouette['height']>=32 and silhouette['frontFacing'], silhouette
            if report: page.screenshot(path=str(report / f'{kind}-{label}.png'))
        page.keyboard.press('Tab')
        assert not page.locator('[data-asset-flight],[data-asset-package]').count()
    assert signatures == ['paper-back,paper-flap'], signatures
    # 2A: right-to-left banking stays continuous (no ~350 deg spin) and flyCascade cancels synchronously.
    cascade_check = page.evaluate("""async () => {
      if (typeof AtelierAssetHandoff.flyCascade !== 'function') return {missing: true};
      const stop = AtelierAssetHandoff.flyCascade([
        {piece:'texture', from:{x:820, y:260}, to:{x:120, y:260}},
        {piece:'mesh', from:{x:820, y:280}, to:{x:120, y:280}},
        {piece:'audio', from:{x:820, y:300}, to:{x:120, y:300}},
      ], 10);
      await new Promise(r => setTimeout(r, 45));
      const nodes = [...document.querySelectorAll('[data-asset-flight]')];
      const rotations = nodes[0]?.getAnimations()[0]?.effect.getKeyframes().map(f => {
        const m = /rotate\\((-?[\\d.]+)deg\\)/.exec(f.transform || '');
        return m ? Number(m[1]) : 0;
      }) || [];
      let maxJump = 0;
      for (let i = 1; i < rotations.length; i++) maxJump = Math.max(maxJump, Math.abs(rotations[i] - rotations[i - 1]));
      const activeCount = nodes.length;
      document.dispatchEvent(new PointerEvent('pointerdown', {bubbles:true}));
      const remaining = document.querySelectorAll('[data-asset-flight],[data-pixel-spark]').length;
      stop?.();
      return {activeCount, rotations, maxJump, remaining};
    }""")
    assert not cascade_check.get('missing'), 'AtelierAssetHandoff.flyCascade must exist'
    assert cascade_check['activeCount'] == 3 and cascade_check['remaining'] == 0, cascade_check
    assert cascade_check['maxJump'] <= 45, cascade_check
    # 2A review fix: capture-phase scroll cancels active flights synchronously.
    scroll_cancel = page.evaluate("""() => {
      const c = AtelierAssetHandoff.fly({piece:'texture', from:{x:200, y:260}, to:{x:700, y:260}});
      const before = document.querySelectorAll('[data-asset-flight]').length;
      window.dispatchEvent(new Event('scroll', {bubbles: true}));
      const after = document.querySelectorAll('[data-asset-flight],[data-pixel-spark]').length;
      c?.();
      return {before, after};
    }""")
    assert scroll_cancel == {'before': 1, 'after': 0}, scroll_cancel
    page.emulate_media(reduced_motion='reduce')
    assert page.evaluate("!AtelierAssetHandoff.enabled()")
    assert page.evaluate("AtelierAssetHandoff.fly({piece:'material',from:{x:120,y:120},to:{x:320,y:120}})") is None


def check_asset_package_routes(context, url, report, checks):
    """Exercise the real Library texture and fit acceptance hooks with isolated assets."""
    from io import BytesIO
    from PIL import Image, ImageDraw
    from gltf_fixture import triangle_glb

    page = context.new_page()
    page.set_viewport_size({'width':1400,'height':1000})
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    png=BytesIO()
    source_texture=Image.new('RGB',(96,72),'#493a69')
    draw=ImageDraw.Draw(source_texture)
    draw.polygon([(0,60),(24,17),(40,31),(72,8),(96,35),(96,72),(0,72)],fill='#ab85d8')
    draw.line([(0,35),(30,52),(59,27),(96,50)],fill='#ebc9dd',width=3)
    source_texture.save(png,'PNG')
    texture='Fixture/T_PackageReceipt'; mesh='Fixture/SK_PackageReceipt'
    rows=[{'token':'texture-package', 'game_rel':texture, 'name':'Receipt texture', 'file_type':'texture', 'selected':True}]
    ready={'texture':True}
    page.route('**/api/imported', lambda route: route.fulfill(json=rows))
    page.route('**/package-source.png',lambda route:route.fulfill(body=png.getvalue(),content_type='image/png'))
    page.route('**/api/replace_texture',lambda route:route.fulfill(json={'ok':True,'game_rel':texture,'token':'texture-package'}
        if ready['texture'] else {'ok':False,'error':'Fixture rejected'}))
    page.route('**/api/model_gltf?*',lambda route:route.fulfill(body=triangle_glb(),content_type='model/gltf-binary'))
    page.route('**/api/mesh_fit_preview/package-fit',lambda route:route.fulfill(body=triangle_glb(),content_type='model/gltf-binary'))
    page.route('**/api/idle_animations?*',lambda route:route.fulfill(json={'ok':True,'animations':[]}))
    page.goto(url); page.wait_for_function("window.AtelierMeshEdit && window.atelierProject?.() && !document.querySelector('.overlay.active')")
    page.bring_to_front()
    page.evaluate(r"""({texture,mesh})=>{
      document.body.dataset.page='library';document.getElementById('body').hidden=false;document.getElementById('workspace').hidden=true;
      const control=document.getElementById('settings-motion');control.value='full';control.dispatchEvent(new Event('change'));
      window.__flights=[];
      const animate=Element.prototype.animate;
      Element.prototype.animate=function(frames,timing) {
        const a=animate.call(this,frames,timing);
        if(this.matches('[data-asset-flight]')){
          const hasCanvas = !!(this.querySelector('canvas')||document.querySelector('[data-asset-contour] canvas'));
          const hasPlate = !!document.querySelector('[data-asset-contour] [data-asset-sample]');
          const endFrame = frames?.at(-1)?.transform || '';
          __flights.push({piece:this.dataset.piece,path:this.dataset.destination,sample:hasCanvas,plate:hasPlate,
            package:!!document.querySelector('[data-asset-package]'),endFrame});
          a.updatePlaybackRate(.3);
        }
        return a;
      };
      window.__allowMesh=async (path,req)=>{
        if(path==='/api/mesh_replace')return {ok:true,state:'fit-preview',fit_token:'package-fit',validation:{lods:1}};
        if(path==='/api/mesh_fit_accept')return {ok:true,game_rel:mesh,state:'replacement'};
        if(path==='/api/assets/add')return {ok:true,game_rel:'Custom/Meshes/SK_ContourTest',name:'SK_ContourTest',file_type:'mesh'};
        if(path==='/api/bulk/preview')return {
          ok:true, preview_id:'bulk-fx', changed_assets:3, changed_values:3,
          assets:[1,2,3].map(i=>({game_rel:`Fixture/MI_Bulk${i}`, changes:1, sample:{before:'1', after:'2'}})),
        };
        if(path==='/api/bulk/apply')return {
          ok:true, changed_assets:3,
          assets:[1,2,3].map(i=>`Fixture/MI_Bulk${i}`),
        };
        if(path==='/api/s_maps/plan')return {
          ok:true, plan_id:'smap-fx',
          pairs:[{d:'Fixture/T_One_D', s:'Fixture/T_One_S', candidates:['Fixture/T_One_D']},
                 {d:'Fixture/T_Two_D', s:'Fixture/T_Two_S', candidates:['Fixture/T_Two_D']}],
          skipped:[],
        };
        if(path==='/api/s_maps/process')return {
          ok:true, processed:[{d:'Fixture/T_One_D', s:'Fixture/T_One_S'}, {d:'Fixture/T_Two_D', s:'Fixture/T_Two_S'}], skipped:[],
        };
        throw Error('Unexpected fixture job '+path);
      };
      AtelierJobs.run=(...args)=>__allowMesh(...args);
      window.__textureSave=()=> {
        const card=document.createElement('button');card.style.cssText='position:fixed;left:650px;top:490px;width:150px;height:120px;z-index:20;';
        card._libraryCard={type:'file',file_type:'texture',game_rel:texture,imported:true};
        const thumb=document.createElement('span');thumb.className='card-thumb';thumb.style.cssText='display:block;width:120px;height:90px';
        const img=document.createElement('img');img.src='/package-source.png';img.style.cssText='width:120px;height:90px;object-fit:contain';
        thumb.append(img);card.append(thumb);document.querySelector('#grid-area').append(card);
        return img.decode().then(()=>replaceTextureFromFile(new File(['fixture'],'Receipt.png',{type:'image/png'}),texture,atelierProject(),card));
      };
    }""", {'texture':texture,'mesh':mesh})
    def capture(name):
        for label, progress in (('start',0),('early',.13),('mid',.33),('sealed',.595),('flight',.86),('arrival',.975)):
            page.evaluate("""progress=>document.getAnimations().filter(a=>a.effect.target.closest('[data-asset-flight],[data-asset-package],[data-asset-borrowed]'))
                .forEach(a=>{a.pause();a.currentTime=progress*a.effect.getTiming().duration})""",progress)
            page.screenshot(path=str(report / f'{name}-{label}.png'))

    page.evaluate('loadSidebar()')
    page.wait_for_selector('[data-token="texture-package"] .sb-thumb', state='visible')
    page.evaluate('__textureSave()')
    assert page.evaluate('__flights.length') == 1
    meta = lambda i: {k: v for k, v in page.evaluate(f'__flights.at({i})').items() if k != 'endFrame'}
    assert meta(0) == {'piece':'texture','path':texture,'sample':True,'plate':False,'package':False}
    capture('asset-texture-library-fold')
    assert page.locator('[data-asset-borrowed]').evaluate("node=>getComputedStyle(node).visibility==='visible'")
    page.keyboard.press('Tab')
    assert not page.locator('[data-asset-borrowed]').count()
    ready['texture']=False
    page.evaluate('__textureSave()')
    assert page.evaluate('__flights.length')==1

    async_open = """async ({mesh,retire})=>{
      for(const node of document.querySelectorAll('#toast-area .toast')) node.remove();
      await AtelierMeshEdit.open({game_rel:mesh,name:'Receipt mesh'},{preserveViewport:retire});
      await AtelierMeshEdit.replace([new File(['fixture'],'Receipt.fbx',{type:'application/octet-stream'})]);
    }"""
    # The mocked publication confirms the exact asset, and only then is the
    # actual imported row returned by the fixture. The fit renderer is real.
    page.evaluate(async_open, {'mesh':mesh,'retire':True})
    confirm=page.get_by_role('checkbox',name='I checked the rest pose and understand motion was not checked.')
    confirm.wait_for(); confirm.check()
    grid_request = page.evaluate('_gridRequest')
    rows.append({'token':'mesh-package','game_rel':mesh,'name':'Receipt mesh','file_type':'mesh','selected':True})
    page.get_by_role('button',name='Use replacement',exact=True).click()
    page.wait_for_function('__flights.length===2', timeout=5000)
    assert meta(1) == {'piece':'mesh','path':mesh,'sample':True,'plate':True,'package':True}
    assert not page.locator('#mesh-edit-overlay.active').count()
    assert page.evaluate('_gridRequest') == grid_request, 'Library artwork reload interrupted the mesh contour'
    retired=page.locator('#mesh-edit-overlay')
    assert retired.get_attribute('data-asset-package-retired') == ''
    assert retired.evaluate("""node=>node.inert && getComputedStyle(node).pointerEvents==='none' &&
        !node.contains(document.elementFromPoint(innerWidth/2,innerHeight/2)) &&
        !!node.querySelector('[data-asset-contour] .mesh-fit-canvas canvas')""")
    pixels=page.evaluate("""()=>{const c=document.querySelector('[data-asset-contour=""][data-asset-package="mesh"] canvas[data-asset-sample]');
      const data=c.getContext('2d').getImageData(0,0,c.width,c.height).data, colours=new Set();
      for(let i=0;i<data.length;i+=16) colours.add((data[i]<<16)+(data[i+1]<<8)+data[i+2]);return colours.size}""")
    assert pixels>4, 'The real fit snapshot must show geometry, not an undrawn WebGL buffer'
    capture('asset-mesh-retired-editor-contour')
    assert retired.evaluate("node=>getComputedStyle(node.querySelector('.mesh-edit-modal')).visibility==='hidden'")
    page.keyboard.press('Tab')
    assert retired.get_attribute('data-asset-package-retired') is None
    assert not page.locator('[data-asset-package]').count()

    page.wait_for_function('id => _gridRequest > id', arg=grid_request)

    # The file-first success path does not independently close its editor and
    # must never manufacture a retiring-window shell.
    page.evaluate(async_open, {'mesh':mesh,'retire':False})
    grid_request = page.evaluate('_gridRequest')
    confirm.wait_for(); confirm.check()
    page.get_by_role('button',name='Use replacement',exact=True).click()
    page.get_by_text('Model saved to the mod tray.',exact=False).wait_for()
    assert page.locator('#mesh-edit-overlay.active').count() == 1
    page.wait_for_function('__flights.length===3', timeout=2500)
    assert page.evaluate('_gridRequest') == grid_request, 'Library banner rerendered underneath the live sample'
    assert meta(2) == {'piece':'mesh','path':mesh,'sample':True,'plate':False,'package':False}
    assert retired.evaluate("node=>getComputedStyle(node).display!=='none' && !!node.getClientRects().length")
    assert retired.get_attribute('data-asset-package-retired') is None
    assert not page.locator('[data-asset-package]').count()
    # Ordinary dismissal itself is not a confirmed save.
    previous_flights = page.evaluate('__flights.length')
    page.keyboard.press('Tab')
    page.wait_for_function('id => _gridRequest > id', arg=grid_request)
    retired.get_by_role('button',name='Close',exact=True).click()
    page.wait_for_function("!document.querySelector('#mesh-edit-overlay.active')")
    assert not page.locator('[data-asset-contour]').count()
    assert page.evaluate('__flights.length') == previous_flights

    # 2A: pixel-optional retiring contour flights for Curve (vfx), TexOpt (texture), and Add Asset (mesh).
    page.route('**/api/curve_params?*', lambda route: route.fulfill(json={
        'ok': True, 'channels': {'R': [{'time': 0, 'value': 0, 'interp': 'RCIM_Linear'}], 'G': [], 'B': [], 'A': []},
        'stops': [{'time': 0, 'rgba': [0, 0, 0, 1]}]}))
    page.route('**/api/curve_save', lambda route: route.fulfill(json={'ok': True}))
    page.route('**/api/asset_opts?*', lambda route: route.fulfill(json={
        'ok': True, 'opts': {'blank': False, 'no_mips': False, 'lq_twin': False, 'lod_group': ''},
        'groups': ['TEXTUREGROUP_UI'], 'current_group': '', 'blank_alpha': True, 'has_lq': False}))
    page.route('**/api/asset_opts', lambda route: route.fulfill(json={'ok': True}))
    page.route('**/api/assets/add', lambda route: route.fulfill(json={
        'ok': True, 'game_rel': 'Custom/Meshes/SK_ContourTest', 'name': 'SK_ContourTest', 'file_type': 'mesh'}))

    # Curve retiring contour without pixel sample
    before = page.evaluate('__flights.length')
    page.evaluate("openCurveEditor({game_rel:'Fixture/C_Test', name:'C_Test'})")
    page.locator('#curve-overlay.active .curve-key').first.wait_for()
    page.evaluate("curveAddKey('R'); saveCurve();")
    page.wait_for_function('n => __flights.length === n + 1', arg=before, timeout=4000)
    assert meta(-1) == {'piece': 'vfx', 'path': 'Fixture/C_Test', 'sample': False, 'plate': True, 'package': True}
    assert not page.locator('#curve-overlay.active').count()
    assert page.locator('#curve-overlay').get_attribute('data-asset-package-retired') == ''
    page.keyboard.press('Escape')
    assert page.locator('#curve-overlay').get_attribute('data-asset-package-retired') is None
    assert not page.locator('[data-asset-contour]').count()

    # TexOpt retiring contour without pixel sample
    before = page.evaluate('__flights.length')
    page.evaluate("openTexOpts({game_rel: 'Fixture/T_PackageReceipt', name: 'Receipt texture'})")
    page.locator('#texopt-overlay.active #opt-blank').wait_for()
    page.evaluate("texOptSet('blank', true); saveTexOpts();")
    page.wait_for_function('n => __flights.length === n + 1', arg=before, timeout=4000)
    assert meta(-1) == {'piece': 'texture', 'path': 'Fixture/T_PackageReceipt', 'sample': False, 'plate': True, 'package': True}
    assert not page.locator('#texopt-overlay.active').count()
    page.locator('#grid-area').click(position={'x': 10, 'y': 10})
    assert page.locator('#texopt-overlay').get_attribute('data-asset-package-retired') is None

    # Add Asset retiring contour matching kind ('mesh')
    before = page.evaluate('__flights.length')
    page.evaluate("""() => {
      AtelierAddAsset.open('Custom/Meshes');
      document.getElementById('add-asset-type').value = 'mesh';
      document.getElementById('add-asset-type').dispatchEvent(new Event('change'));
      document.getElementById('add-asset-mode').value = 'game';
      document.getElementById('add-asset-mode').dispatchEvent(new Event('change'));
      document.getElementById('add-asset-name').value = 'ContourTest';
      document.getElementById('add-asset-source').value = 'Fixture/SK_Source';
      document.getElementById('add-asset-name').dispatchEvent(new Event('input'));
      document.querySelector('.add-asset-form').requestSubmit();
    }""")
    page.wait_for_function('n => __flights.length === n + 1', arg=before, timeout=4000)
    assert meta(-1) == {'piece': 'mesh', 'path': 'Custom/Meshes/SK_ContourTest', 'sample': False, 'plate': True, 'package': True}
    assert not page.locator('#add-asset-overlay.active').count()
    page.keyboard.press('Escape')
    assert page.locator('#add-asset-overlay').get_attribute('data-asset-package-retired') is None

    # Audio Studio top-layer <dialog> flight mounts inside open <dialog>
    audio_clip = {
        'ok': True, 'kind': 'bank', 'bank_id': 'b1', 'bank_rel': 'WwiseAudio/Windows/voices.bnk',
        'stem': 'Voices', 'bank_stem': 'Voices', 'group_label': 'English voices', 'media_id': '7',
        'game_rel': 'Audio/Banks/b1/7', 'label': 'Test line', 'category': 'hero',
        'wem': {'codec': 'PCM', 'sample_rate': 48000, 'duration': 1, 'channels': 1},
        'original_wave': {'peaks': [0.2, 0.4, 0.2], 'duration': 1}, 'edited': True,
        'edited_wave': {'peaks': [0.2, 0.4, 0.2], 'duration': 1}, 'dsp': {},
    }
    page.route('**/api/audio/catalog', lambda route: route.fulfill(json={
        'ok': True, 'banks': [{k: audio_clip[k] for k in ('bank_id', 'bank_rel', 'stem', 'group_label', 'category')}],
        'streams': [], 'tools': {'vgmstream': True, 'wav2wem': True}}))
    page.route('**/api/audio/bank?*', lambda route: route.fulfill(json={'ok': True, 'clips': [audio_clip]}))
    page.route('**/api/audio/clip?*', lambda route: route.fulfill(json=audio_clip))
    page.route('**/api/audio/save', lambda route: route.fulfill(json={'ok': True, 'clip': audio_clip}))
    page.route('**/api/audio/labels/clips', lambda route: route.fulfill(json={'ok': True, 'clips': [], 'has_labels': False}))
    page.route('**/api/audio/labels/sheet', lambda route: route.fulfill(json={'ok': True, 'labels': 0, 'cached': True}))
    before = page.evaluate('__flights.length')
    page.evaluate("AtelierAudioStudio.open()")
    page.locator('#audio-studio-dialog[open]').wait_for(timeout=5000)
    bank_btn = page.locator('#audio-studio-dialog [data-audio-bank="b1"]')
    bank_btn.wait_for(timeout=5000)
    if bank_btn.get_attribute('aria-expanded') != 'true':
        bank_btn.click()
    page.locator('#audio-studio-dialog [data-audio-clip="Audio/Banks/b1/7"]').click()
    page.locator('#as-save-btn:not([disabled])').wait_for(timeout=5000)
    page.evaluate("document.getElementById('as-save-btn').click()")
    page.wait_for_function('n => __flights.length === n + 1', arg=before, timeout=4000)
    assert page.evaluate("document.querySelector('#audio-studio-dialog [data-asset-flight]')?.dataset.piece === 'audio'"), 'Audio flight must mount inside open top-layer <dialog>'
    page.keyboard.press('Tab')
    assert not page.locator('[data-asset-flight]').count()
    page.locator('#as-close-btn').click()

    # Settings preview flight button
    assert page.locator('[data-preview-flight]').count() == 1, 'Settings must expose [data-preview-flight]'

    # 2A review fix: catchBounce effect easing is monotonic (no overshooting linear(...))
    # and non-fresh seat() preserves its 3 px anticipation frame at offset > 0.
    polish_check = page.evaluate("""() => {
      const row = document.querySelector('#sidebar-list .sb-item');
      row.getAnimations({subtree:true}).forEach(a => a.cancel());
      AtelierPolish.catchBounce(row);
      const bounceAnim = row.getAnimations()[0];
      const bounceEasing = bounceAnim?.effect.getTiming().easing || '';
      row.getAnimations({subtree:true}).forEach(a => a.cancel());
      AtelierPolish.seat(row, false);
      const thumb = row.querySelector('.sb-thumb');
      const seatFrames = thumb?.getAnimations()[0]?.effect.getKeyframes() || [];
      row.getAnimations({subtree:true}).forEach(a => a.cancel());
      return {
        bounceEasing,
        hasAnticipation: seatFrames.length >= 2 && seatFrames[0].offset === 0 && seatFrames[1].offset > 0 && seatFrames[0].transform !== seatFrames[1].transform,
        seatHead: seatFrames.slice(0, 2).map(f => ({offset: f.offset, transform: f.transform})),
      };
    }""")
    assert polish_check['bounceEasing'] == 'linear' and polish_check['hasAnticipation'], polish_check

    # 2A review fix: real Model Studio Recolour covered-tray occlusion fallback + quietTrayPath race prevention.
    tiny_png = BytesIO()
    Image.new('RGB', (4, 4), '#4488cc').save(tiny_png, 'PNG')
    page.route('**/api/texture_recolour?*', lambda route: route.fulfill(json={'ok': True, 'edited': True, 'recipe': None}))
    page.route('**/api/texture_recolour/preview', lambda route: route.fulfill(
        body=tiny_png.getvalue(), content_type='image/png', headers={'X-Atelier-Recolour': 'a'*64}))
    page.route('**/api/texture_recolour', lambda route: route.fulfill(json={'ok': True, 'recipe': {'colour': '#3F6FD8', 'mode': 'color', 'strength': 1}, 'token': 'texture-package', 'ver': 'v2'}))
    recolour_check = page.evaluate("""async (texture) => {
      const { createViewportRecolour } = await import('/static/viewport-recolour.js');
      const vp = document.getElementById('viewport-overlay');
      vp.classList.add('active');
      vp.style.cssText = 'display:flex;position:fixed;inset:0;z-index:200;background:#14161d;';
      const head = document.getElementById('viewport-head');
      const status = document.getElementById('viewport-status');
      status.textContent = 'Ready';
      const mount = document.createElement('div');
      mount.style.cssText = 'position:fixed;left:40px;bottom:80px;width:360px;z-index:220;';
      vp.append(mount);
      const fakeTex = {dispose(){}, colorSpace:'', flipY:false, wrapS:0, wrapT:0};
      const fakeMat = {map:null, needsUpdate:false};
      const origLoad = window.loadSidebar;
      const loadCalls = [];
      window.loadSidebar = async (opts) => { loadCalls.push(opts || null); return true; };
      let rc;
      rc = createViewportRecolour({
        project: () => atelierProject(),
        modelScope: () => 1,
        fetch: (url, opts) => fetch(url, opts),
        materials: () => [fakeMat],
        baseline: () => fakeTex,
        loader: {loadAsync: async () => ({...fakeTex})},
        retint: () => {},
        applied: async () => {},
        rebuild: () => { mount.replaceChildren(); const s = rc.section('Body', info); if (s) mount.append(s); },
        reload: () => {},
      });
      const info = {texture_roles: {basecolor: texture}, dyeable: false, eye_preview: false};
      mount.append(rc.section('Body', info));
      await new Promise(r => setTimeout(r, 80));
      const wholeTab = mount.querySelector('[data-recolour-tab="whole"]');
      wholeTab.click();
      await new Promise(r => setTimeout(r, 20));
      const range = mount.querySelector('input[type="range"]');
      range.value = '80';
      range.dispatchEvent(new Event('input', {bubbles: true}));
      const before = __flights.length;
      const thumb = document.querySelector('#sidebar-list [data-token="texture-package"] .sb-thumb');
      const thumbRect = thumb?.getBoundingClientRect();
      const hitAtThumb = thumbRect && document.elementFromPoint(thumbRect.left + thumbRect.width/2, thumbRect.top + thumbRect.height/2);
      const occluded = !!(thumb && hitAtThumb && !thumb.contains(hitAtThumb));
      mount.querySelector('.vp-recolour-apply').click();
      await new Promise(r => setTimeout(r, 150));
      const launched = __flights.slice(before);
      const targetRect = (status.getBoundingClientRect().width ? status : head).getBoundingClientRect();
      const endMatch = launched[0] && /translate3d\\((-?[\\d.]+)px,\\s*(-?[\\d.]+)px/.exec(launched[0].endFrame);
      const endX = endMatch ? parseFloat(endMatch[1]) + 8 : null;
      const nearBadge = endX !== null && Math.abs(endX - (targetRect.left + targetRect.width/2)) < 40;
      const nearThumb = thumbRect && endX !== null && Math.abs(endX - (thumbRect.left + thumbRect.width/2)) < 20;
      window.dispatchEvent(new Event('scroll', {bubbles: true}));
      const remaining = document.querySelectorAll('[data-asset-flight],[data-pixel-spark]').length;
      mount.remove();
      vp.classList.remove('active');
      vp.style.cssText = '';
      window.loadSidebar = origLoad;
      return {occluded, loadCalls, count: launched.length, piece: launched[0]?.piece, nearBadge, nearThumb, remaining};
    }""", texture)
    assert recolour_check['occluded'] and recolour_check['count'] == 1 and recolour_check['piece'] == 'texture', recolour_check
    assert recolour_check['loadCalls'] and recolour_check['loadCalls'][0] == {'quietTrayPath': texture}, recolour_check
    assert recolour_check['nearBadge'] and not recolour_check['nearThumb'] and recolour_check['remaining'] == 0, recolour_check

    # 2A review fix: real Bulk Edit apply() cascade launch and Escape cancellation.
    before = page.evaluate('__flights.length')
    page.evaluate("""() => {
      AtelierBulkEdit.open({
        edited: [1,2,3].map(i => ({name:`MI_Bulk${i}`, game_rel:`Fixture/MI_Bulk${i}`, file_type:'material'})),
        folder: [],
      }, atelierProject(), {kind:'material'});
    }""")
    page.locator('#bulk-overlay.active #bulk-preview').click()
    page.locator('#bulk-apply:not([disabled])').wait_for(timeout=4000)
    page.locator('#bulk-apply').click()
    page.wait_for_function('() => document.querySelectorAll(\'[data-asset-flight][data-piece="material"]\').length === 3', timeout=4000)
    assert page.evaluate('__flights.length') == before + 3
    page.keyboard.press('Escape')
    assert page.evaluate("document.querySelectorAll('[data-asset-flight],[data-pixel-spark]').length") == 0
    if page.locator('#bulk-overlay.active').count():
        page.locator('#bulk-close').click()

    # 2A review fix: real S-Maps apply() cascade launch and pointerdown cancellation.
    before = page.evaluate('__flights.length')
    page.evaluate("""() => {
      AtelierSMapsUI.update([
        {file_type:'texture', game_rel:'Fixture/T_One_D'},
        {file_type:'texture', game_rel:'Fixture/T_Two_D'},
      ]);
      void AtelierSMapsUI.process();
    }""")
    page.wait_for_function('() => document.querySelectorAll(\'[data-asset-flight][data-piece="texture"]\').length === 2', timeout=4000)
    assert page.evaluate('__flights.length') == before + 2
    page.evaluate("document.body.dispatchEvent(new PointerEvent('pointerdown', {bubbles:true}))")
    assert page.evaluate("document.querySelectorAll('[data-asset-flight],[data-pixel-spark]').length") == 0

    # Contrast/Calm/Off negative safety
    for mode, palette in (('calm', 'graphite'), ('off', 'graphite'), ('full', 'contrast')):
        page.evaluate("({mode, palette}) => { document.documentElement.dataset.palette = palette; const s = document.getElementById('settings-motion'); s.value = mode; s.dispatchEvent(new Event('change')); }", {'mode': mode, 'palette': palette})
        assert page.evaluate("AtelierAssetHandoff.fly({piece:'texture', from:{x:100,y:200}, to:{x:400,y:200}})") is None, (mode, palette)
    page.evaluate("document.documentElement.dataset.palette = 'graphite'; const s = document.getElementById('settings-motion'); s.value = 'full'; s.dispatchEvent(new Event('change'));")
    assert not errors, errors
    page.close()
    checks.append('Confirmed texture, mesh, curve, texopt, add-asset, and top-layer Audio Studio flights obey parabolic arc, pixel-optional contours, cancellation, and policy gates')


if __name__ == '__main__':
    import argparse
    parser=argparse.ArgumentParser(); parser.add_argument('--report-dir', type=Path); args=parser.parse_args()
    if args.report_dir: args.report_dir.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser=p.chromium.launch()
        page=browser.new_page(viewport={'width':980,'height':444},reduced_motion='no-preference')
        check_asset_packages(page,args.report_dir)
        browser.close()
    print('PASS: real pixels, exact shapes, distinct window contours and semantic cancellation')
