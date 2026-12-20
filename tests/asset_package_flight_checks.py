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
    # Let the fixture's initial viewport resize settle before testing interruption.
    page.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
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
             anchored:holds&&matches(move.at(-1),to.x,to.y)&&move[1].transform===move[0].transform,
             seal:faces.map(face=>face.dataset.assetFacet).join(','), facets:faces.length,
             hidden:getComputedStyle(art).visibility==='hidden', duration:main.effect.getTiming().duration}
        }""", kind)
        assert all(facts[k] for k in ('art','path','sample','anchored','hidden','shellMatched','noFade','trueMorph')), facts
        assert facts['package'] == (kind!='texture'), facts
        assert facts['facets'] == (2 if kind=='texture' else 0), facts
        if kind=='texture': signatures.append(facts['seal'])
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
                      return {width:r.width, height:r.height, frontFacing:matrix.b===0&&matrix.c===0&&matrix.a===matrix.d};
                    }""")
                    assert silhouette['width']>=27.5 and silhouette['height']>=32 and silhouette['frontFacing'], silhouette
            if report: page.screenshot(path=str(report / f'{kind}-{label}.png'))
        page.keyboard.press('Tab')
        assert not page.locator('[data-asset-flight],[data-asset-package]').count()
    assert signatures == ['paper-back,paper-flap'], signatures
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
          __flights.push({piece:this.dataset.piece,path:this.dataset.destination,sample:!!(this.querySelector('canvas')||document.querySelector('[data-asset-contour] canvas')),
            package:!!document.querySelector('[data-asset-package]')});
          a.updatePlaybackRate(.3);
        }
        return a;
      };
      window.__allowMesh=async (path,req)=>{
        if(path==='/api/mesh_replace')return {ok:true,state:'fit-preview',fit_token:'package-fit',validation:{lods:1}};
        if(path==='/api/mesh_fit_accept')return {ok:true,game_rel:mesh,state:'replacement'};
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
    assert page.evaluate('__flights[0]') == {'piece':'texture','path':texture,'sample':True,'package':False}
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
    assert page.evaluate('__flights[1]') == {'piece':'mesh','path':mesh,'sample':True,'package':True}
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
    assert page.evaluate('__flights[2]') == {'piece':'mesh','path':mesh,'sample':True,'package':False}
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
    assert not errors, errors
    page.close()
    checks.append('Confirmed texture and reviewed mesh use real rendered source pixels and exact rows; only the retiring fit gets a continuous window contour')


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
