"""Toon display restoration, client-only cards and opt-in audio with synthetic geometry."""
from base64 import b64decode, b64encode
from pathlib import Path
from io import BytesIO
from struct import pack
from urllib.parse import parse_qs, urlsplit


def comparison_model():
    data = pack('<15f', -.5, 0, 0, .5, 0, 0, 0, 1, 0, 0, 0, 1, 0, .5, 1)
    return {
        'asset': {'version': '2.0'}, 'scene': 0, 'scenes': [{'nodes': [0]}],
        'nodes': [{'mesh': 0}], 'materials': [{'name': 'MI_Body'}],
        'meshes': [{'primitives': [{'attributes': {'POSITION': 0, 'TEXCOORD_0': 1}, 'material': 0}]}],
        'buffers': [{'byteLength': len(data), 'uri': 'data:application/octet-stream;base64,' + b64encode(data).decode('ascii')}],
        'bufferViews': [{'buffer': 0, 'byteLength': 36}, {'buffer': 0, 'byteOffset': 36, 'byteLength': 24}],
        'accessors': [{'bufferView': 0, 'componentType': 5126, 'count': 3, 'type': 'VEC3', 'min': [-.5, 0, 0], 'max': [.5, 1, 0]},
                      {'bufferView': 1, 'componentType': 5126, 'count': 3, 'type': 'VEC2'}],
    }


def run_showcase_checks(page,context,url,report,checks):
    from viewport_inspection_checks import HOOK
    from PIL import Image, ImageChops
    root=Path(__file__).resolve().parents[1]
    tab=context.new_page();errors=[];writes=[];stored=None
    tab.on('pageerror',lambda error:errors.append(str(error)))
    tab.on('request',lambda request:writes.append(request.url) if request.method=='POST' and any(endpoint in request.url for endpoint in ['/api/material_save','/api/project/save','/api/asset_opts','/api/replace_texture']) else None)
    source=(root/'gui/viewport.js').read_text(encoding='utf-8')+HOOK+"""
window.__showcase={
  watch(){window.__renderTypes=[];const native=renderer.render.bind(renderer);renderer.render=(s,c)=>{if(s===scene)modelRoot.traverse(o=>{if(o.isMesh)__renderTypes.push(...(Array.isArray(o.material)?o.material:[o.material]).map(m=>m.type));});return native(s,c);};
    this.refs=[];modelRoot.traverse(o=>{if(o.isMesh)this.refs.push([o,o.material]);});},
  snapshot:()=>JSON.stringify(Object.values(matsByName).flat().map(m=>m.toJSON())),
  restored(){return this.refs.every(([mesh,material])=>mesh.material===material);},
  poster:()=>inspection.cardPoster(),
  failedPoster(){const native=renderer.render;renderer.render=()=>{throw Error('Fixture renderer failure');};try{inspection.cardPoster();return false;}catch(_){return this.restored();}finally{renderer.render=native;}},
  supportsBlocks:()=>renderer.extensions.has('WEBGL_compressed_texture_s3tc_srgb'),
  comparisonMap(){let map=null;modelRoot.getObjectByName('__atelier_showcase_duo__')?.traverse(node=>{map||=node.material?.map;});return map;},
  comparisonHair(){
    let hair;
    modelRoot.getObjectByName('__atelier_showcase_duo__')?.traverse(node=>{if(node.isMesh)hair=node.material;});
    return {masked: !!hair?.alphaMap && hair.alphaTest === .25, shadow: !!hair?.aoMap?.userData.hairDetail};
  },
};
"""
    tab.route('**/static/viewport.js',lambda route:route.fulfill(body=source,content_type='text/javascript'))
    tab.route('**/api/skin_meshes?*',lambda route:route.fulfill(json=[{'name':'Body fixture','game_rel':'Characters/1029/1029001/Meshes/Body'}]))
    tab.route('**/api/skin_materials',lambda route:route.fulfill(json={'ok':True,'materials':{name:{'game_rel':'Characters/1029/1029001/Materials/'+name,'colors':[{'name':'Tint','rgba':[.6,.2,.15,1]}],'scalars':[],'textures':{}} for name in ['MI_Body','MI_Hair_01','MI_Hair_02']}}))
    tab.route('**/api/browse_material_dirs?*',lambda route:route.fulfill(json={'dirs':[]}))
    tab.route('**/api/idle_animations?*',lambda route:route.fulfill(json={'ok':True,'animations':[]}))
    output=BytesIO();Image.new('RGB',(128,180),'#cb4e86').save(output,'PNG');art=output.getvalue()
    tab.route('**/api/catalogue/thumbnail/*',lambda route:route.fulfill(body=art,content_type='image/png'))
    tab.add_init_script("""(() => {
      window.__audio={created:0,started:0,stopped:0,suspended:0};
      class Audio {
        constructor(){__audio.created++;this.state='running';this.currentTime=0;this.sampleRate=8000;this.destination={};}
        resume(){this.state='running';return Promise.resolve();}suspend(){this.state='suspended';__audio.suspended++;return Promise.resolve();}close(){this.state='closed';return Promise.resolve();}
        createGain(){return {gain:{setValueAtTime(){},exponentialRampToValueAtTime(){}},connect(n){return n;},disconnect(){}};}
        createBiquadFilter(){return {frequency:{},Q:{},connect(n){return n;},disconnect(){}};}
        createOscillator(){return {frequency:{setValueAtTime(){},exponentialRampToValueAtTime(){}},connect(n){return n;},disconnect(){},start(){__audio.started++;},stop(){if (this.onended) { __audio.stopped++; this.onended(); }}};}
        createBuffer(){return {getChannelData:()=>new Float32Array(1120)};}createBufferSource(){return this.createOscillator();}
      }window.AudioContext=Audio;
    })()""")
    def motion(value):tab.evaluate("value=>{const p=document.getElementById('settings-motion');p.value=value;p.dispatchEvent(new Event('change'));}",value)
    try:
        tab.goto(url);tab.wait_for_selector('#grid-area .card')
        stored=tab.evaluate("Object.fromEntries(['motion','foley','theme'].map(key=>['atelier.'+key,localStorage.getItem('atelier.'+key)]))")
        tab.evaluate("AtelierViewport.open('1029001','Synthetic Showcase fixture')")
        tab.wait_for_function("document.getElementById('viewport-loading').style.display==='none'&&document.querySelectorAll('.vp-mat').length>0")
        tab.wait_for_timeout(500);tab.evaluate('__showcase.watch();__inspection.swapMap([120,70,160])')
        baseline=tab.evaluate('__showcase.snapshot()')
        for value in ['full','calm','off']:
            motion(value);tab.locator('#viewport-showcase').click()
            tab.locator('.vp-showcase-backdrop').wait_for(state='visible',timeout=3000)
            if value == 'full':
                assert tab.locator('#viewport-showcase').get_attribute('aria-pressed') == 'true'
                tab.screenshot(path=str(report/'workflow-showcase-mode.png'))
            assert tab.evaluate('__inspection.presentation().showcase')
            assert tab.evaluate("__renderTypes.includes('MeshToonMaterial')")
            assert tab.locator('.vp-showcase-backdrop').is_visible()
            tab.locator('#viewport-showcase').click();tab.wait_for_timeout(50)
            assert tab.evaluate('__showcase.restored()') and tab.evaluate('__showcase.snapshot()')==baseline
        assert not writes,writes
        tab.locator('#viewport-capture-menu summary').click()
        with tab.expect_download() as portrait_download:
            tab.locator('#viewport-galacta-portrait').click()
        portrait = portrait_download.value
        assert portrait.suggested_filename.endswith('-galacta-portrait.png')
        with Image.open(portrait.path()) as png:
            assert (png.format, png.size) == ('PNG', (684, 684))
            assert len(png.getcolors(maxcolors=684 * 684)) > 1
        tab.locator('#viewport-capture-menu summary').click()
        assert tab.evaluate('__showcase.restored()') and tab.evaluate('__showcase.snapshot()') == baseline
        assert not writes, writes
        checks.append('Galacta portrait downloads a 684 × 684 PNG from Model Studio without project writes or material changes')
        checks.append('Showcase renders disposable toon materials in Full/Calm/Off, then restores the exact source material objects and serialized values without project writes')
        composition=tab.evaluate("""() => {
          const c=document.createElement('canvas');c.width=1024;c.height=768;const ctx=c.getContext('2d');AtelierShowcaseArt.draw(ctx,c.width,c.height);
          const data=ctx.getImageData(0,0,c.width,c.height).data;let tinted=0;
          for(let i=0;i<data.length;i+=4)if(Math.max(data[i],data[i+1],data[i+2])-Math.min(data[i],data[i+1],data[i+2])>24)tinted++;
          return {tinted,keys:Object.keys(AtelierShowcaseArt)};
        }""")
        assert composition=={'tinted':0,'keys':['draw']},composition
        checks.append('Showcase stands on a neutral gradient with no dots or burst; the same drawing serves live and exported views')
        def setting(id,value,event='change'):
            tab.evaluate('([id,value,event])=>{const e=document.getElementById(id);e.value=value;e.dispatchEvent(new Event(event));}',[id,value,event])
        inspect_grid=tab.evaluate('__inspection.presentation().grid')
        tab.locator('#viewport-showcase').click()
        showcase_grid=tab.evaluate('__inspection.presentation().grid')
        tab.locator('#viewport-grid').evaluate('e=>e.click()')
        assert tab.evaluate('__inspection.presentation().grid')!=showcase_grid
        tab.locator('#viewport-showcase').click()
        assert tab.evaluate('__inspection.presentation().grid')==inspect_grid
        tab.locator('#viewport-showcase').click()
        assert tab.evaluate('__inspection.presentation().grid')!=showcase_grid
        tab.locator('#viewport-grid').evaluate('e=>e.click()')
        for id in ('viewport-wireframe','viewport-regions','viewport-edited','viewport-original','viewport-wipe'):
            assert tab.locator('#'+id).is_disabled()
            assert 'Turn off Showcase' in tab.locator('#'+id).get_attribute('title')
        setting('viewport-backdrop','blueprint')
        tab.wait_for_function('''() => {
          const canvas=document.querySelector('.vp-showcase-backdrop');
          if (!canvas?.width || !canvas.height) return false;
          const neutral=document.createElement('canvas');
          neutral.width=canvas.width; neutral.height=canvas.height;
          AtelierShowcaseArt.draw(neutral.getContext('2d'),neutral.width,neutral.height);
          const sample=c=>c.getContext('2d').getImageData(0,0,16,16).data;
          const original=sample(neutral);
          return sample(canvas).some((value,i)=>Math.abs(value-original[i])>10);
        }''')
        checks.append('Showcase loads a studio backdrop before capture')
        setting('viewport-backdrop','solid');setting('viewport-backdrop-color','#35594d','input')
        assert not tab.locator('.vp-showcase-backdrop').count()
        assert tab.locator('#viewport-stage').evaluate('e=>getComputedStyle(e).backgroundColor')=='rgb(53, 89, 77)'
        for value in ('flat','emissive','studio'):setting('viewport-lighting',value)
        tab.locator('#viewport-bloom').evaluate('e=>e.click()')
        tab.wait_for_function('__inspection.presentation().targets===3')
        assert tab.evaluate('__inspection.presentation().targets')==3
        tab.locator('#viewport-bloom').evaluate('e=>e.click()')
        tab.wait_for_function('__inspection.presentation().targets===0')
        assert tab.evaluate('__inspection.presentation().targets')==0
        setting('viewport-backdrop','gradient')
        checks.append('Showcase settings preserve separate Assembly and Showcase grids, expose a solid backdrop, apply lighting and bloom, and explain disabled comparison, wireframe and dye controls')
        for theme in ['dark','light']:
            tab.evaluate("theme=>{const p=document.getElementById('settings-theme');p.value=theme;p.dispatchEvent(new Event('change'));}",theme)
            tab.screenshot(path=str(report/f'showcase-{theme}.png'),animations='disabled')
        tab.locator('#viewport-showcase').click()
        before=tab.evaluate('__inspection.state()');tab.evaluate('window.cardPoster=__showcase.poster()');after=tab.evaluate('__inspection.state()')
        assert before['materials']==after['materials'] and tab.evaluate('__showcase.restored()')
        assert tab.evaluate('[cardPoster.width,cardPoster.height]')==[1000,1000]
        assert all(abs(a-b)<1e-10 for a,b in zip(before['position'],after['position']))
        assert tab.evaluate('__showcase.failedPoster()') and tab.evaluate('__showcase.snapshot()')==baseline
        # The trim belongs only to the explicitly requested share-card footer.
        tab.evaluate("""() => {
          window.__capturedPoster = null;
          const click = HTMLAnchorElement.prototype.click;
          HTMLAnchorElement.prototype.click = function() {
            if (!this.href.startsWith('blob:') || !this.download.endsWith('.png')) return click.call(this);
            const name = this.download;
            fetch(this.href).then(r => r.blob()).then(blob => {
              const reader = new FileReader();
              reader.onload = () => { window.__capturedPoster = {name, data:reader.result.split(',')[1]}; };
              reader.readAsDataURL(blob);
            });
          };
        }""")
        shots = []
        for control, name in (('viewport-poster', 'plain-poster.png'), ('viewport-share-card', 'share-card.png')):
            tab.evaluate('window.__capturedPoster = null')
            tab.locator('#viewport-capture-menu').evaluate('node => node.open = true')
            tab.locator('#' + control).evaluate('node => node.click()')
            tab.wait_for_function("window.__capturedPoster && document.getElementById('viewport-capture-cancel').hidden")
            result = tab.evaluate('window.__capturedPoster')
            if control == 'viewport-share-card':
                assert result['name'].endswith('-share-card.png')
            (report / name).write_bytes(b64decode(result['data']))
            shots.append(Image.open(report / name).convert('RGB'))
        plain, share = shots
        assert plain.size == share.size == (1400, 1520)
        changed = ImageChops.difference(plain, share).getbbox()
        assert changed and changed[0] >= 1022 and changed[1] >= 1400, changed
        checks.append('Opt-in share cards use a static footer-edge trim; the standard poster and model pixels are unchanged')

        tab.evaluate("const native=Element.prototype.animate;Element.prototype.animate=()=>{throw Error('No WAAPI');};try{const toggle=document.getElementById('viewport-showcase');toggle.click();toggle.click();}finally{Element.prototype.animate=native;}")
        assert tab.evaluate('__audio.created')==0 and not tab.evaluate('AtelierFoley.enabled()')
        motion('full')
        tab.evaluate("const c=document.getElementById('settings-foley');c.checked=true;c.dispatchEvent(new Event('change'));document.body.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true}));")
        motion('full');tab.bring_to_front()
        sound = tab.evaluate("""async () => {
          const host = document.createElement('span'); host.style.cssText = 'position:fixed;top:120px;left:350px;width:144px;height:120px;z-index:9999';
          document.body.append(host);
          const glyph = AtelierMotion.glyph.mount(host, {state: 'busy'});
          await new Promise(r => setTimeout(r, 300)); glyph.set('success');
          await new Promise(r => setTimeout(r, 2200));
          const out = {started: __audio.started, state: host.dataset.glyphState, tier: host.dataset.glyphTier, hidden: document.hidden, foley: AtelierFoley.enabled()};
          glyph.destroy(); host.remove(); return out;
        }""")
        assert sound['started'] == 4, (sound, tab.evaluate('__audio'))
        # Cut voices which are already scheduled, not just the next click.
        # Use a different voice each time so its cooldown cannot mask a bug.
        # Wait for the applied preference, not the media query turning true
        # before the corresponding change listener has run.
        tab.emulate_media(forced_colors='active')
        tab.wait_for_function("document.documentElement.dataset.motionMode==='off' && __audio.suspended>0", polling=50, timeout=5000)
        assert tab.evaluate('__audio.stopped') == 4, tab.evaluate('__audio')
        assert tab.evaluate('AtelierFoley.texture()') is False
        tab.emulate_media(forced_colors='none')
        tab.wait_for_function("document.documentElement.dataset.motionMode==='full'", polling=50, timeout=5000)
        assert tab.evaluate('AtelierFoley.seat()') is True
        tab.emulate_media(reduced_motion='reduce')
        tab.wait_for_function("document.documentElement.dataset.motionMode==='off' && __audio.stopped===6", polling=50, timeout=5000)
        assert tab.evaluate("AtelierFoley.mesh()") is False
        tab.emulate_media(reduced_motion='no-preference')
        for value in ['calm','off']:
            motion(value);assert tab.evaluate("AtelierFoley.material()") is False
        motion('full')
        tab.evaluate("Object.defineProperty(document,'hidden',{configurable:true,value:true});document.dispatchEvent(new Event('visibilitychange'))")
        assert tab.evaluate("AtelierFoley.material()") is False
        tab.evaluate("delete document.hidden;document.dispatchEvent(new Event('visibilitychange'));document.getElementById('settings-foley').checked=false;document.getElementById('settings-foley').dispatchEvent(new Event('change'))")
        checks.append('Opt-in sound plays once; forced colours and reduced motion stop existing voices; Calm, Off and hidden documents stay silent')
        tab.evaluate("AtelierViewport.open('1029001','Synthetic Showcase fixture')");tab.wait_for_function("document.getElementById('viewport-loading').style.display==='none'")
        assert not tab.evaluate('__inspection.presentation().showcase')
        assert tab.locator('#viewport-box.is-assembly').is_visible()
        assert not writes and not errors,(writes,errors)
        checks.append('Showcase is session presentation only. Reopening returns to Assembly and captures preserve the camera and editable source materials')

        from atelier.preview_texture import wrap_colour_mips
        blocks = wrap_colour_mips(4, 4, 'DXT1', (pack('<HHI', 0xf800, 0, 0),))
        path = 'Characters/1029/1029001/Textures/T_Body_D'
        material_route = '**/api/skin_materials'
        tab.unroute(material_route)
        tab.route(material_route, lambda route: route.fulfill(json={'ok': True, 'materials': {
            'MI_Body': {'game_rel': 'Characters/1029/1029001/Materials/MI_Body', 'colors': [],
                        'scalars': [], 'textures': {'BaseColor': path}},
        }}))
        tab.route('**/api/model_gltf?*', lambda route: route.fulfill(json=comparison_model()))
        tab.route('**/api/texture_png?*', lambda route: route.fulfill(body=art, content_type='image/png'))
        attempts = []
        def compressed(route):
            attempts.append(route.request.url)
            if len(attempts) == 1:
                route.fulfill(body=blocks, content_type='image/ktx2')
            else:
                route.fulfill(status=204)
        tab.route('**/api/showcase_texture_ktx2?*', compressed)
        tab.evaluate("AtelierViewport.open('1029001','Comparison fixture')")
        tab.wait_for_function("document.getElementById('viewport-loading').style.display==='none' && document.querySelector('.vp-mat')")
        tab.locator('#viewport-showcase').click()
        tab.locator('#viewport-settings-menu > summary').click()
        duo = tab.locator('#viewport-showcase-duo')
        module_path = '**/static/viewport-showcase-compare.js'
        pending = []
        tab.route(module_path, lambda route: pending.append(route))
        with tab.expect_request(module_path):
            duo.click()
        tab.locator('#viewport-showcase').click()
        tab.locator('#viewport-showcase').click()
        pending[0].fulfill(path=root/'gui/viewport-showcase-compare.js', content_type='text/javascript')
        tab.unroute(module_path)
        tab.evaluate("""async () => {
          await import('/static/viewport-showcase-compare.js');
          await import('three/addons/loaders/GLTFLoader.js');
          await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        }""")
        assert duo.get_attribute('aria-pressed') == 'false', 'A comparison requested before leaving Showcase must stay cancelled'
        if not tab.locator('#viewport-settings-menu').evaluate('el=>el.open'):
            tab.locator('#viewport-settings-menu > summary').click()
        checks.append('Leaving Showcase cancels a comparison waiting for its first module load, even after re-entering Showcase')
        separation = tab.evaluate(r'''async () => {
          const T=await import('three'), {createShowcaseDuo,computeDuoOffsets}=await import('/static/viewport-showcase-compare.js');
          const parent=new T.Group(), edited=new T.Group(), canvas=document.createElement('canvas');
          const makeBox=()=>new T.Mesh(new T.BoxGeometry(1,2,.5),new T.MeshStandardMaterial());
          edited.add(makeBox()); parent.add(edited);
          let original=null, now=0, draws=0, fitted=[];
          class Loader { async loadAsync(){original=new T.Group();original.add(makeBox());return {scene:original};} }
          const setMode=mode=>{
            const control=document.getElementById('settings-motion');
            control.value=mode;control.dispatchEvent(new Event('change'));
          };
          const saved=document.getElementById('settings-motion').value;
          const realNow=performance.now;
          performance.now=()=>now;
          const duo=createShowcaseDuo({THREE:T,GLTFLoader:Loader,modelRoot:parent,objects:()=>[{root:edited}],
            primaryMeshRel:()=> 'Fixture/SK_Frame',materials:()=>({}),renderer:{domElement:canvas},
            invalidate:()=>draws++,frame:(_, smooth)=>fitted.push([edited.position.x,original.parent.position.x,smooth]),
          });
          const points=()=>[edited.position.x,original.parent.position.x];
          try {
            setMode('full');await duo.toggle();
            const start=points(), full=duo.state().separating;
            now=800;duo.tick();
            const firstFrame=points();
            now=885;const moving=duo.tick(), mid=points();
            canvas.dispatchEvent(new PointerEvent('pointerdown'));
            const stopped=points();
            const dormant=!duo.tick()&&!duo.state().separating;
            await duo.toggle();const originalX=edited.position.x;
            setMode('calm');await duo.toggle();
            const calm=points(), calmStatic=!duo.state().separating; await duo.toggle();
            setMode('off');await duo.toggle();
            const off=points(), offStatic=!duo.tick();
            const targets=computeDuoOffsets(1), end=[targets.editedX,targets.originalX];
            return {start,firstFrame,mid,end,full,moving,stopped,dormant,originalX,calm,calmStatic,off,offStatic,
                fitted:fitted.filter(row=>row[0]===end[0]),draws};
          } finally {
            duo.clear(); performance.now=realNow; setMode(saved); edited.children[0].geometry.dispose();edited.children[0].material.dispose();
          }
        }''')
        assert separation['firstFrame'] == separation['start'], separation
        assert separation['full'] and separation['moving'] and separation['dormant'], separation
        assert separation['start'][0] >= .5 and separation['start'][0] < separation['mid'][0] < separation['end'][0], separation
        assert separation['stopped'] == separation['end'] == separation['calm'] == separation['off'], separation
        assert separation['calmStatic'] and separation['offStatic'] and separation['originalX'] == 0, separation
        assert len(separation['fitted']) == 3 and all(not row[2] for row in separation['fitted']), separation
        checks.append('Showcase partitions pre-verified free space, settles exact axes before framing and clicks, restores the old root and stays still in Calm/Off')
        supported = tab.evaluate('__showcase.supportsBlocks()')
        for index, compressed_expected in enumerate((supported, False)):
            duo.click()
            tab.wait_for_function("document.getElementById('viewport-showcase-duo').textContent==='Single model'")
            assert tab.evaluate('!!__showcase.comparisonMap()'), errors
            assert tab.evaluate('!!__showcase.comparisonMap().isCompressedTexture') is compressed_expected
            if index == 0:
                tab.locator('#viewport-capture-menu summary').click()
                tab.locator('#viewport-galacta-portrait').click()
                assert 'Switch to Single model' in tab.locator('#viewport-status').text_content()
                tab.locator('#viewport-capture-menu summary').click()
                if not tab.locator('#viewport-settings-menu').evaluate('el=>el.open'):
                    tab.locator('#viewport-settings-menu > summary').click()
            tab.evaluate("window.duoTextureDisposed = false; __showcase.comparisonMap().addEventListener('dispose', () => window.duoTextureDisposed = true)")
            duo.click()
            tab.wait_for_function('window.duoTextureDisposed && !__showcase.comparisonMap()')
        assert len(attempts) == (2 if supported else 0), attempts
        assert not errors, errors
        checks.append('Showcase comparison loads original KTX2 maps on supported GPUs, uses PNG when blocks are unavailable and disposes both on close')

        hair_model = comparison_model()
        hair_model['materials'][0]['name'] = 'MI_Hair_01'
        hair = {'game_rel': 'Characters/Fixture/MI_Hair_01', 'colors': [], 'scalars': [],
                'surface': {'parent': 'M_Common_Hair', 'blend_mode': 'BLEND_Masked', 'mask_clip': .25},
                'textures': {'BaseColor': path, 'OpacityMask': 'Characters/Fixture/T_Hair_M',
                             'ShadowColor(UV1)': 'Characters/Fixture/T_Hair_AO'}}
        tab.unroute(material_route)
        tab.route(material_route, lambda route: route.fulfill(json={'ok': True, 'materials': {'MI_Hair_01': hair}}))
        tab.route('**/api/material_original?*', lambda route: route.fulfill(json={'ok': True, **hair}))
        tab.unroute('**/api/model_gltf?*')
        tab.route('**/api/model_gltf?*', lambda route: route.fulfill(json=hair_model))
        tab.evaluate("AtelierViewport.open('1029001','Hair comparison fixture')")
        tab.wait_for_function("document.getElementById('viewport-status').textContent==='Materials ready'")
        tab.locator('#viewport-showcase').click()
        if not tab.locator('#viewport-settings-menu').evaluate('el=>el.open'):
            tab.locator('#viewport-settings-menu > summary').click()
        duo.click()
        tab.wait_for_function("document.getElementById('viewport-showcase-duo').textContent==='Single model'")
        assert tab.evaluate('__showcase.comparisonHair()') == {'masked':True, 'shadow':True}
        assert not errors, errors
        checks.append('Showcase side-by-side uses the original hair mask and authored RGB shadow on the left model')

        # A donor with an opaque material must never mask a missing stock read.
        donor = dict(hair, game_rel='Characters/Fixture/Donor/MI_Hair_05',
                     mesh_game_rel='Characters/1029/1029001/Meshes/Body', slot_index=0,
                     slot_name='MI_Hair_01', mapping_via='imports', hair_swap=True,
                     hair_stock_game_rel=hair['game_rel'], surface={}, textures={'BaseColor':path})
        requested = []
        invalid = [
            {'ok':False, 'error':'Fixture read failed'},
            {'ok':True, **donor},
            {'ok':True, **hair, 'material_error':'Fixture read failed'},
            {'ok':True, **hair, 'surface':dict(hair['surface'], preview_omitted='Disabled game effect')},
            {'ok':True, **hair, 'textures':{'BaseColor':path}},
            {'ok':True, **hair, 'textures':{'OpacityMask':hair['textures']['OpacityMask']}},
        ]
        # A differently named opacity parameter is valid and must still supply the alpha map.
        alias = dict(hair['textures'])
        alias['AlphaMask'] = alias.pop('OpacityMask')
        replies = iter([*invalid, {'ok':True, **hair, 'textures':alias}])

        def originals(route):
            rel = parse_qs(urlsplit(route.request.url).query)['game_rel'][0]
            requested.append(rel)
            route.fulfill(json=next(replies) if rel == hair['game_rel'] else {'ok':True, **donor})

        tab.unroute(material_route)
        tab.route(material_route, lambda route: route.fulfill(json={'ok': True, 'materials': {'MI_Hair_01': donor}}))
        tab.unroute('**/api/material_original?*')
        tab.route('**/api/material_original?*', originals)
        tab.evaluate("AtelierViewport.open('1029001','Donor comparison fixture')")
        tab.wait_for_function("document.getElementById('viewport-status').textContent==='Materials ready'")
        assert 'current haircut' in tab.locator('#viewport-original').get_attribute('title')
        tab.locator('#viewport-showcase').click()
        if not tab.locator('#viewport-settings-menu').evaluate('el=>el.open'):
            tab.locator('#viewport-settings-menu > summary').click()
        for attempt in range(1, len(invalid) + 1):
            with tab.expect_response(lambda response: '/api/material_original?' in response.url and
                                     parse_qs(urlsplit(response.url).query)['game_rel'] == [hair['game_rel']]):
                duo.click()
            tab.wait_for_function("""document.getElementById('viewport-status').textContent.includes('original hair')
                && document.getElementById('viewport-showcase-duo').textContent === 'Compare side by side'""")
            assert duo.get_attribute('aria-pressed') == 'false'
            assert requested == [donor['game_rel']] + [hair['game_rel']] * attempt, requested
        duo.click()
        tab.wait_for_function("document.getElementById('viewport-showcase-duo').textContent==='Single model'")
        assert tab.evaluate('__showcase.comparisonHair()') == {'masked':True, 'shadow':True}
        assert requested == [donor['game_rel']] + [hair['game_rel']] * (len(invalid) + 1), requested
        assert not errors, errors
        checks.append('Showcase rejects missing, mismatched or incomplete stock hair, then retries with a verified mask and shadow')

        duplicate_model = comparison_model()
        duplicate_model['materials'] = [
            {'name': 'MI_Hair_01', 'extras': {'atelier_slot_index': slot}}
            for slot in (3, 0, -1)
        ]
        primitives = duplicate_model['meshes'][0]['primitives']
        primitive = primitives[0]
        primitives[:] = [dict(primitive, material=index) for index in range(3)]
        tab.unroute('**/api/model_gltf?*')
        tab.route('**/api/model_gltf?*', lambda route: route.fulfill(json=duplicate_model))
        clips = tab.evaluate("""async () => {
          const THREE = await import('three');
          const {GLTFLoader} = await import('three/addons/loaders/GLTFLoader.js');
          const {createShowcaseDuo} = await import('/static/viewport-showcase-compare.js');
          const modelRoot = new THREE.Group();
          const first = new THREE.MeshStandardMaterial({alphaTest: .61, visible: false});
          const second = new THREE.MeshStandardMaterial({alphaTest: .23});
          class FixtureLoader extends GLTFLoader {
            async loadAsync(url) {
              const gltf = await super.loadAsync(url);
              gltf.scene.traverse(node => {
                if (node.material?.userData.atelier_slot_index === 0) node.material.visible = false;
              });
              return gltf;
            }
          }
          const comparison = createShowcaseDuo({THREE, GLTFLoader: FixtureLoader, modelRoot,
            objects: () => [], primaryMeshRel: () => 'Characters/Fixture/Body',
            materials: () => ({data: {}}), hasShadowUV: () => false,
            originalSurfaces: async () => new Map([[3, first], [0, second], ['mi_hair_01', second]]),
          });
          const clips = [];
          try {
            if (!await comparison.toggle()) throw new Error('Comparison fixture did not load');
            modelRoot.traverse(node => { if (node.isMesh) clips.push([node.material.alphaTest, node.material.visible]); });
          } finally {
            comparison.clear(); first.dispose(); second.dispose();
          }
          return clips;
        }""")
        assert clips == [[.61, True], [.23, False], [0, True]], clips
        assert not errors, errors
        checks.append('Showcase keeps duplicate-named originals distinct, preserves native visibility and retains unmapped materials')

        duplicate_model['materials'].append({'name': 'Legacy slot'})
        primitives.append(dict(primitive, material=3))
        overrides = tab.evaluate("""async () => {
          const {loadGalleryScene} = await import('/static/viewport-gallery-scene.js');
          const bundle = {schema: 1, level: 'Fixture', world: {
            nodes: {
              1: {mesh: 'Fixture/StaticMesh', visible: true, materials: ['red', 'green', 'green', 'blue']},
              2: {mesh: '/Engine/BasicShapes/Plane', visible: true, materials: ['red']},
              3: {location: [0, 100, 0]},
            },
            cameras: [{node: '3', fov: 45, aspect: 1}],
          }, materials: {
            red: {texture: 'Fixture/White', tint: [1, 0, 0]},
            green: {texture: 'Fixture/White', tint: [0, 1, 0]},
            blue: {texture: 'Fixture/White', tint: [0, 0, 1]},
          }};
          const scene = await loadGalleryScene(bundle, {fetch, signal: new AbortController().signal}, () => true);
          const colours = [];
          try {
            scene.render({render(world) {
              world.traverse(node => {
                if (node.isMesh) colours.push(node.visible ? node.material.color.getHexString() : null);
              });
            }}, 100, 100);
            return colours;
          } finally { scene.dispose(); }
        }""")
        assert overrides == ['0000ff', 'ff0000', None, '0000ff', 'ff0000'], overrides
        checks.append('Gallery binds reordered static mesh overrides by cooked slot, with positional fallback for legacy materials and engine planes')
    finally:
        if stored is not None:tab.evaluate("values=>{for(const [key,value] of Object.entries(values)){if(value===null)localStorage.removeItem(key);else localStorage.setItem(key,value);}}",stored)
        tab.close()
