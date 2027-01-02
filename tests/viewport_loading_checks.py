# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Slow requests must stop when their viewer or material set is replaced."""
from pathlib import Path
from viewport_inspection_checks import HOOK

ROOT = Path(__file__).resolve().parents[1]


def run_viewport_loading_checks(page, context, url, report, checks):
    tab = context.new_page()
    errors, cancelled, requests, texture_requests = [], [], [], []
    held, mesh_requests = [], []
    mode = ['materials']
    tab.on('pageerror',lambda error:errors.append(str(error)))
    def observed(request):
        if '/api/skin_meshes?' in request.url:
            mesh_requests.append(request.url)
        if request.url.endswith('/api/viewport_cancel'):
            cancelled.append(request.post_data_json['id'])
    tab.on('request',observed)
    tab.route('**/static/viewport.js',lambda route:route.fulfill(
        body=(ROOT/'gui/viewport.js').read_text(encoding='utf-8')+HOOK,content_type='text/javascript'))
    tab.route('**/api/catalogue/library',lambda route:route.fulfill(json={'heroes':[{
        'name':'Fixture Magik','path':'Characters/1029',
        'skins':[{'name':'Fixture costume','path':'Characters/1029/1029001'}]}]}))
    tab.route('**/api/skin_meshes?*',lambda route:route.fulfill(json=[{
        'name':'Body','game_rel':'Characters/1029/1029001/Meshes/Body'}]))
    tab.route('**/api/idle_animations?*',lambda route:route.fulfill(json={'ok':True,'animations':[]}))
    tab.route('**/api/browse_material_dirs?*',lambda route:route.fulfill(json={'dirs':[
        {'name':'1029001','materials':1,'meshes':1},{'name':'1029002','materials':1,'meshes':0}]}))
    def materials(route):
        requests.append(route.request.headers['x-atelier-preview'])
        if mode[0]=='materials': held.append(route);return
        info={
            'game_rel':'Characters/1029/1029001/Materials/MI_Body','mapping_via':'imports','colors':[{'name':'Fresh tint','rgba':[1,1,1,1]}],
            'scalars':[],'textures':{'BaseColor':'Characters/Test/SlowMap'} if mode[0] in ('textures','shared') else {}}
        route.fulfill(json={'ok':True,'materials':{name:info for name in (
            ('MI_Body','MI_Hair_01','MI_Hair_02') if mode[0]=='shared' else ('MI_Body',))}})
    tab.route('**/api/skin_materials',materials)
    def texture(route):
        texture_requests.append(route)
        held.append(route)
    tab.route('**/api/texture_png?*',texture)
    try:
        tab.goto(url)
        tab.wait_for_function('window.__inspection && window.atelierProject?.()')
        tab.wait_for_selector('#grid-area .card')
        def open_viewer():
            tab.evaluate("AtelierViewport.open('1029001','Cancellation fixture')")
            tab.wait_for_function("/Loading materials|Loading textures/.test(document.getElementById('viewport-status').textContent)")
        def spinners():
            return tab.locator('#viewport-status .vp-load-status').count()
        backlight = tab.locator('#viewport-texture-backlight')
        effects = "(el) => { const s=getComputedStyle(el.querySelector('.vp-spectrum')); return [s.display,s.animationName,s.transform,s.filter]; }"
        tab.get_by_role('button',name='Fixture costume',exact=True).click()
        tab.wait_for_function("/Loading materials|Loading textures/.test(document.getElementById('viewport-status').textContent)")
        assert len(mesh_requests) == 1, mesh_requests
        checks.append('A real roster click opens the viewer using one mesh discovery request')
        assert backlight.get_attribute('hidden') is not None
        first = requests[-1]
        tab.locator('#viewport-close').click()
        assert spinners()==0
        tab.wait_for_function('!document.querySelector("#viewport-overlay.active")')
        tab.wait_for_timeout(100)
        assert first in cancelled
        checks.append('Closing a loading viewer immediately removes its inline progress and cancels its backend load')
        open_viewer()
        previous=requests[-1]
        tab.locator('#viewport-chroma').select_option('1029002',force=True)
        tab.wait_for_timeout(150)
        assert spinners()==1,spinners()
        assert previous in cancelled and requests[-1]!=previous
        tab.locator('#viewport-close').click()
        assert spinners()==0
        checks.append('Changing material skins cancels the previous request and keeps exactly one inline progress message')
        mode[0]='textures'
        with tab.expect_request('**/api/texture_png?*') as texture_request:
            open_viewer()
        texture_url = texture_request.value.url
        tab.wait_for_function("document.getElementById('viewport-status').textContent.includes('Loading textures')")
        tab.evaluate("document.documentElement.dataset.motionMode='full'")
        tab.wait_for_function("getComputedStyle(document.querySelector('#viewport-texture-backlight .vp-spectrum')).opacity > .5")
        first_frame = backlight.evaluate(effects)
        assert 'vp-texture-spectrum' in first_frame[1], first_frame
        assert backlight.evaluate("el => getComputedStyle(el).pointerEvents") == 'none'
        assert backlight.evaluate("el => el.nextElementSibling.id") == 'viewport-canvas'
        assert backlight.get_attribute('aria-hidden') == 'true'
        tab.wait_for_timeout(140)
        frame = backlight.evaluate(effects)
        assert first_frame[2] != frame[2] and first_frame[3] == frame[3] == 'none', (first_frame, frame)
        tab.wait_for_function("document.querySelector('.vp-spectrum').getAnimations()[0]?.playState === 'finished'")
        settled = backlight.evaluate(effects)
        tab.wait_for_timeout(180)
        assert settled == backlight.evaluate(effects) and settled[2] == 'matrix(1, 0, 0, 1, 0, 0)'
        for theme in ('light', 'dark'):
            tab.evaluate("(theme) => { document.documentElement.dataset.theme=theme; }", theme)
            assert 'vp-texture-spectrum' in backlight.evaluate(effects)[1]
            for motion in ('calm', 'off'):
                tab.evaluate("(mode) => { document.documentElement.dataset.motionMode=mode; }", motion)
                assert backlight.evaluate(effects)[0:2] == ['none','none']
                assert 'Loading textures' in tab.locator('#viewport-status').inner_text()
            tab.evaluate("document.documentElement.dataset.motionMode='full'")
        tab.emulate_media(reduced_motion='reduce')
        assert backlight.evaluate(effects)[0:2] == ['none','none']
        tab.emulate_media(reduced_motion='no-preference',forced_colors='active')
        assert backlight.evaluate(effects)[0:2] == ['none','none']
        tab.emulate_media(forced_colors='none')
        tab.evaluate("document.querySelector('#viewport-stage').dataset.gameScene='fixture'")
        assert backlight.evaluate(effects)[0:2] == ['none','none']
        tab.evaluate("delete document.querySelector('#viewport-stage').dataset.gameScene")
        checks.append('Slow textures settle into a stationary three-ink backlight; Calm, Off, reduced motion, forced colours and 3D lobby suppress it')
        with tab.expect_event('requestfailed', predicate=lambda request: request.url == texture_url):
            tab.locator('#viewport-close').click()
            assert spinners()==0
            assert backlight.get_attribute('hidden') is not None
        mode[0]='ready'
        tab.evaluate("AtelierViewport.open('1029001','Replacement model')")
        tab.locator('[data-studio-open=material]').click()
        tab.locator('#assembly-material-browse').click()
        tab.wait_for_selector('.vp-mat')
        tab.wait_for_function("!/Loading materials|Loading textures/.test(document.getElementById('viewport-status').textContent)")
        tab.locator('.vp-material-select').click()
        tab.locator('.vp-advanced > summary').click()
        assert tab.locator('#viewport-material-editor .vp-color-field[data-parameter="Fresh tint"]').count()==1
        assert not errors,errors
        checks.append('Pending texture downloads abort on close; the next model opens without stale materials, spinners or page errors')
        tab.locator('#viewport-close').click()
        mode[0]='shared'
        before=len(texture_requests)
        open_viewer()
        tab.wait_for_function('document.getElementById("viewport-status").textContent.includes("Loading textures")')
        tab.wait_for_timeout(150)
        assert len(texture_requests)-before==1,'Three material slots must share one in-flight image download'
        from io import BytesIO
        from PIL import Image
        image=BytesIO();Image.new('RGBA',(8,8),(20,80,160,255)).save(image,'PNG')
        texture_requests[-1].fulfill(body=image.getvalue(),content_type='image/png')
        tab.wait_for_function('document.getElementById("viewport-status").textContent==="Materials ready"')
        assert not errors,errors
        tab.locator('#viewport-close').click()
        assert backlight.get_attribute('hidden') is not None
        checks.append('Shared texture slots download and decode one image while all three material assignments finish')
        mode[0]='textures'
        open_viewer()
        tab.wait_for_function("!document.querySelector('#viewport-texture-backlight').hidden")
        texture_requests[-1].fulfill(status=404, body='Fixture failure')
        tab.wait_for_function("document.getElementById('viewport-status').dataset.kind==='warning'")
        assert backlight.get_attribute('hidden') is not None
        assert not errors,errors
        checks.append('A failed texture ends the backlight without hiding the warning')
        failed = tab.locator('#viewport-status').inner_text()
        assert 'Geometry ready' in failed and 'Body' in failed, failed
        counts = len(mesh_requests), len(requests), len(texture_requests)
        retry = tab.locator('#viewport-material-retry')
        with tab.expect_request('**/api/texture_png?*'):
            retry.click()
        assert backlight.get_attribute('hidden') is not None
        assert (len(mesh_requests), len(requests), len(texture_requests)) == (*counts[:2], counts[2] + 1)
        texture_requests[-1].fulfill(body=image.getvalue(), content_type='image/png')
        tab.wait_for_function('document.getElementById("viewport-status").textContent==="Materials ready"')
        assert retry.is_hidden()
        checks.append('Missing texture names its real slot; retry only reloads that texture, without reloading geometry or replaying scan')

    finally:
        for route in held:
            try: route.abort()
            except Exception: pass
        tab.close()
    run_scene_continuity(context, url, checks)
    run_library_angle_sheet(context, url, report, checks)


def run_scene_continuity(context, url, checks):
    """Out-of-order responses must not reclaim the live viewport or its save target."""
    from urllib.parse import parse_qs, urlsplit
    tab = context.new_page()
    stale, idle, saves, errors = [], [], [], []
    tab.on('pageerror', lambda error: errors.append(str(error)))
    a, b = '1029001', '1029002'

    def mesh(skin):
        return f'Characters/1029/{skin}/Meshes/Body'

    def material(skin):
        return f'Characters/1029/{skin}/Materials/MI_Body'

    hook = r"""
const decodedScene = loader.loadAsync;
loader.loadAsync = async url => {
  if (url.includes('1029001')) await new Promise(resolve => {window.releaseOlderScene=resolve;});
  const gltf = await decodedScene(url);
  const bone = new THREE.Bone(); bone.name = 'spine'; gltf.scene.add(bone);
  return gltf;
};
window.continuityFixture = {
  state: () => ({skin:meshSkin, selection:selectedMaterial, camera:camera.position.toArray(), target:controls.target.toArray()}),
  noDamping: () => { controls.enableDamping=false; },
  strands: path => {
    Object.assign(matData.MI_Body, {game_rel:path, hair_swap:true, hair_part:'strands',
      hair_added:true, slot_index:null, slot_name:'MI_Hair_02_0'});
    buildPanel();
  },
  dye: off => {
    Object.assign(matData.MI_Body, {dyeable:off !== null, dye_off:off});
    buildPanel();
  },
  editor:()=>pickMaterial('MI_Body',true),
  dirty:()=>!!edited.MI_Body,
  supersede:()=>{ materialGeneration++; },
  pendingSave: () => saving,
};
"""

    def skins(route):
        skin = parse_qs(urlsplit(route.request.url).query)['skin_id'][0]
        route.fulfill(json=[{'name': 'Body', 'game_rel': mesh(skin)}])

    def materials(route):
        skin = route.request.post_data_json['skin_id']
        route.fulfill(json={'ok': True, 'materials': {'MI_Body': {
            'game_rel': material(skin), 'mesh_game_rel': mesh(skin),
            'slot_index': 0, 'slot_name': 'Body', 'mapping_via': 'imports',
            'colors': [{'name': 'Fixture tint', 'rgba': [1, 1, 1, 1]}],
            'scalars': [], 'textures': {},
        }}})

    def save(route):
        saves.append(route.request.post_data_json)
        route.fulfill(json={'ok': True})

    tab.route('**/static/viewport.js', lambda r: r.fulfill(content_type='text/javascript',
              body=(ROOT/'gui/viewport.js').read_text(encoding='utf-8') + HOOK + hook))
    tab.route('**/api/skin_meshes?*', skins)
    tab.route('**/api/skin_materials', materials)
    tab.route('**/api/skin_lobby_forms?*', lambda r: stale.append(r))
    tab.route('**/api/browse_material_dirs?*', lambda r: r.fulfill(json={'dirs': []}))
    tab.route('**/api/idle_animations?*', lambda r: r.fulfill(json={'ok': True, 'animations': [
        {'label': 'Fixture idle', 'game_rel': 'Characters/1029/FixtureIdle', 'is_idle': True}]}))
    tab.route('**/api/idle_animation', lambda r: idle.append(r))
    tab.route('**/api/material_save', save)
    try:
        tab.goto(url)
        tab.wait_for_function('window.continuityFixture && window.atelierProject?.()')
        tab.evaluate("() => { window.olderScene = AtelierViewport.open('1029001','Older fixture'); }")
        tab.wait_for_function('typeof releaseOlderScene === "function"')
        with tab.expect_request('**/api/skin_lobby_forms?*'):
            tab.evaluate("""mesh => {window.olderSlot = AtelierViewport.openReviewedSlot(
                atelierProject(), '1029001', {view:'lobby', shape:'Lobby', mesh})
                .then(result => {window.olderSlotResult = result;});}""", mesh(a))
        with tab.expect_request('**/api/idle_animation'):
            tab.evaluate("AtelierViewport.open('1029002','Current fixture')")
        tab.wait_for_function("document.querySelector('#viewport-status').textContent === 'Materials ready'")
        tab.locator('[data-studio-open=material]').click()
        tab.locator('#assembly-material-browse').click()
        tab.locator('.vp-material-select').click()
        tab.locator('.vp-advanced > summary').click()
        tab.locator('#viewport-material-editor input[type=color]').first.fill('#70459B')

        tab.evaluate('continuityFixture.noDamping()')
        canvas = tab.locator('#viewport-canvas').bounding_box()
        before = tab.evaluate('continuityFixture.state()')
        x, y = canvas['x'] + canvas['width'] / 2, canvas['y'] + canvas['height'] / 2
        tab.mouse.move(x, y); tab.mouse.down(); tab.mouse.move(x+48, y+20, steps=4); tab.mouse.up()
        tab.mouse.wheel(0, -160)
        tab.wait_for_function("camera => continuityFixture.state().camera.some((value, i) => Math.abs(value-camera[i])>.001)",
                              arg=before['camera'])
        tab.wait_for_function("document.querySelector('#viewport-view').value === 'custom'")
        current = tab.evaluate('continuityFixture.state()')
        assert current['selection'] == 'MI_Body', current

        # Both older opens and the current model's delayed idle may finish
        # after the user has already worked on the current preview.
        tab.evaluate("releaseOlderScene();olderScene")
        stale[0].fulfill(json={'ok': True, 'forms': [{'shape': 'Lobby', 'meshes': [{'name': 'Body', 'game_rel': mesh(a)}]}]})
        tab.wait_for_function('window.olderSlotResult === false')
        idle[0].fulfill(json={'ok': True, 'version': 2, 'space': 'atelier-gltf-local', 'name': 'Fixture idle', 'duration':1,
            'tracks':[{'bone':'spine', 'times':[0,1], 'positions':[0,0,0,0,1,0],
                       'rotations':[0,0,0,1,0,0,0,1], 'scales':[1,1,1,1,1,1]}]})
        tab.wait_for_function("document.querySelector('#viewport-play').getAttribute('aria-pressed') === 'true'")
        observed = tab.evaluate('continuityFixture.state()')
        assert observed['skin'] == b and observed['selection'] == current['selection'], observed
        for field in ('camera', 'target'):
            assert max(abs(a_v-b_v) for a_v,b_v in zip(current[field], observed[field])) < 1e-5, (field, current, observed)
        tab.locator('#viewport-mat-save').click()
        tab.wait_for_function("!continuityFixture.pendingSave() && document.querySelector('#viewport-status').textContent.includes('Saved recolours')")
        assert len(saves) == 1 and saves[0]['game_rel'] == material(b), saves
        donor = 'Characters/1029/1029003/Materials/MI_1029003_Hair_02'
        tab.evaluate('path => continuityFixture.strands(path)', donor)
        notice = tab.locator('#viewport-material-editor .vp-hair-source')
        assert 'donor costume' in notice.inner_text() and notice.locator('code').inner_text() == donor
        assert notice.evaluate('el=>el.scrollWidth <= el.clientWidth + 1')
        advanced = tab.locator('#viewport-material-editor .vp-advanced')
        if advanced.count() and not advanced.first.evaluate('el=>el.open'):
            advanced.first.locator('summary').click()
        tab.locator('#viewport-material-editor input[type=color]').first.fill('#502578')
        quick = tab.locator('#viewport-mat-save')
        quick.click()
        question = tab.locator('#atelier-confirm-body')
        assert donor in question.inner_text() and 'facial details' in question.inner_text()
        tab.keyboard.press('Escape')
        tab.wait_for_function('!continuityFixture.pendingSave()')
        assert tab.evaluate('continuityFixture.dirty()') and len(saves) == 1
        quick.click()
        tab.evaluate('continuityFixture.supersede()')
        tab.locator('#atelier-confirm-ok').click()
        tab.wait_for_function('!continuityFixture.pendingSave()')
        assert tab.evaluate('continuityFixture.dirty()') and len(saves) == 1
        quick.click()
        tab.locator('#atelier-confirm-ok').click()
        tab.wait_for_function('!continuityFixture.pendingSave() && !continuityFixture.dirty()')
        assert len(saves) == 2 and saves[-1]['game_rel'] == donor and not saves[-1].get('sync_lobby'), saves
        for off, label in ((True, 'Download undyed texture'), (False, 'Download dyed texture')):
            tab.evaluate('off => continuityFixture.dye(off)', off)
            assert tab.locator('.vp-mat-dl').text_content() == label
        tab.evaluate('continuityFixture.dye(null)')
        tab.route('**/api/material_params?*', lambda r: r.fulfill(json={
            'ok': True, 'edit_revision': 'fixture-strand', 'pair_available': True,
            'colors': [{'name': 'Tint', 'rgba': [.25, .5, .75, 1]}], 'scalars': [], 'textures': {}}))
        tab.route('**/api/dye_info?*', lambda r: r.fulfill(json={'dyeable': False}))
        tab.evaluate('continuityFixture.editor()')
        tab.locator('#mat-pair-single').wait_for()
        assert 'donor costume' in tab.locator('#mat-pair-message').inner_text()
        assert tab.locator('#mat-sync-lobby').is_disabled()
        _check_shared_hair_options(tab, donor, question)
        tab.locator('#mat-pair-single').click()
        tab.evaluate("matColor(0, '#4080bf')")
        tab.locator('#mat-save').click()
        assert donor in question.inner_text()
        tab.locator('#atelier-confirm-cancel').click()
        tab.wait_for_function('!_materialSaving.has(matEditor)')
        assert tab.evaluate('materialDirtyCount()') == 1 and len(saves) == 2
        tab.locator('#mat-save').click()
        tab.locator('#atelier-confirm-ok').click()
        tab.wait_for_function("!document.querySelector('#material-overlay.active')")
        assert len(saves) == 3 and saves[-1]['game_rel'] == donor and not saves[-1].get('sync_lobby'), saves
        assert not saves[-1].get('review_id') and saves[-1]['edit_revision'] == 'fixture-strand'
        checks.append('Strand edits name the shared donor, retain cancelled and stale drafts, and save only the confirmed material in both editors')
        assert not errors, errors
        checks.append('Old Studio geometry and Lobby review cannot retake a newer model or save target; a late idle preserves its new orbit and zoom')
    finally:
        for route in stale + idle:
            try: route.abort()
            except Exception: pass
        tab.close()


def _check_shared_hair_options(tab, donor, question):
    """Saving an image, replacement or dye setting bypasses the ordinary Save button."""
    writes = []

    def reject(route):
        writes.append(route.request.url.split('/api/')[1])
        route.fulfill(json={'ok': False, 'error': 'Fixture stop after confirmation'})

    for endpoint in ('asset_opts', 'material_reset', 'material_replace', 'material_custom_texture',
                     'material_custom_texture/clear', 'material_custom_texture/location'):
        tab.route('**/api/'+endpoint, reject)
    tab.route('**/api/material_custom_texture/preview?*', lambda r: r.fulfill(
        content_type='image/svg+xml', body='<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>'))
    tab.evaluate("""() => {
        Object.assign(matEditor, {dyeable:true,dyeOff:false,dyeMask:'Fixture/T_Mask',
            textures:{BaseColor:'Fixture/T_Main'},
            custom:{BaseColor:{name:'T_New', file:'new.png', game_rel:'Fixture/T_New'}}});
        renderMatEditor();
        document.getElementById('mat-source-path').value='Fixture/MI_Replacement';
    }""")
    upload = """matCustomTextureUpload({editor:matEditor,slot:'BaseColor',project:_activeProjectName},
        new File(['x'],'fixture.png',{type:'image/png'}))"""
    location = "matCustomTextureLocation(0,document.querySelector('.mat-texture-location button'))"
    for task in ('matDyeOff(true)', upload, location, 'matCustomTextureClear(0)',
                 'resetMaterial()', 'replaceMaterialFromSource()'):
        tab.evaluate('() => {window.donorOption = '+task+';}')
        question.wait_for(timeout=3500)
        body = question.inner_text()
        assert donor in body and 'donor costume' in body, (task, body)
        if task == 'matDyeOff(true)':
            assert 'mask' in body and not tab.locator('#mat-dye-off').is_checked()
        tab.keyboard.press('Escape')
        tab.evaluate('window.donorOption')
        assert not writes and tab.evaluate('!matEditor.dyeOff && !!matEditor.custom.BaseColor'), task

    tab.evaluate('() => {window.donorOption = matCustomTextureClear(0);}')
    question.wait_for()
    tab.evaluate("matEditor.editRevision = 'updated-while-open'")
    tab.locator('#atelier-confirm-ok').click()
    tab.evaluate('window.donorOption')
    assert not writes
    tab.evaluate("matEditor.editRevision = 'fixture-strand'")
    tab.evaluate('() => {window.donorOption = matCustomTextureClear(0);}')
    tab.locator('#atelier-confirm-ok').click()
    tab.evaluate('window.donorOption')
    assert writes == ['material_custom_texture/clear']
    assert 'Fixture stop' in tab.locator('#mat-status').text_content()
    tab.evaluate("""() => {
        Object.assign(matEditor,{dyeable:false,dyeMask:'',textures:{},custom:{}});
        renderMatEditor();
    }""")


def run_hero_artwork_checks(page, context, url, report, checks, *, reuse_page=False):
    from io import BytesIO
    from PIL import Image
    image=BytesIO();Image.new('RGBA',(64,64),(30,130,200,200)).save(image,'PNG')
    tab=page if reuse_page else context.new_page()
    heroes=[{'name':name,'path':'Characters/'+cid,'avatar':'/api/catalogue/hero/'+cid+'/avatar',
             'logo':'/api/catalogue/hero/'+cid+'/logo','thumbnail':'/api/catalogue/thumbnail/'+cid,
             'skins':[{'name':skin,'path':'Characters/'+cid+'/'+cid+'100','thumbnail':'/api/catalogue/thumbnail/'+cid+'100'}]}
            for cid,name,skin in [('1029','Magik','Amethyst Armor'),('1035','Venom','Space Knight')]]
    tab.route('**/api/catalogue/library',lambda route:route.fulfill(json={'heroes':heroes}))
    tab.route('**/api/catalogue/hero/**',lambda route:route.fulfill(body=image.getvalue(),content_type='image/png'))
    def portrait(route):
        raw=BytesIO();colour=(210,40,50,255) if '1029' in route.request.url else (30,130,200,255)
        Image.new('RGBA',(32,32),colour).save(raw,'PNG');route.fulfill(body=raw.getvalue(),content_type='image/png')
    tab.route('**/api/catalogue/thumbnail/*',portrait)
    # These fixtures have text-only costume entries; unavailable icons fall back to their portraits.
    tab.route('**/api/catalogue/icon/*',lambda route:route.fulfill(status=404,body='No icon in this fixture'))
    tab.route('**/static/viewport.js',lambda route:route.fulfill(
        body=(ROOT/'gui/viewport.js').read_text(encoding='utf-8')+HOOK,content_type='text/javascript'))
    tab.route('**/api/skin_meshes?*',lambda route:route.fulfill(json=[{
        'name':'Body','game_rel':'Characters/1029/1029001/Meshes/Body'}]))
    tab.route('**/api/skin_materials',lambda route:route.fulfill(json={'ok':True,'materials':{}}))
    tab.route('**/api/idle_animations?*',lambda route:route.fulfill(json={'ok':True,'animations':[]}))
    tab.route('**/api/browse_material_dirs?*',lambda route:route.fulfill(json={'dirs':[]}))
    try:
        tab.goto(url)
        tab.wait_for_function('window.__inspection && window.atelierProject?.()')
        tab.wait_for_selector('.roster-portrait img')
        assert tab.locator('.roster-portrait img').count()==2
        assert all('/api/catalogue/hero/' in img.get_attribute('src') and img.get_attribute('src').endswith('/avatar')
                   for img in tab.locator('.roster-portrait img').all())
        assert tab.locator('.roster-skins img').count()==0
        assert tab.locator('.roster-skins').get_by_text('Amethyst Armor',exact=True).count()==1
        tab.locator('.roster-portrait').nth(1).click()
        assert tab.locator('.roster-skins').get_by_text('Space Knight',exact=True).count()==1
        control_colours="""el=>{const s=getComputedStyle(el);return [s.backgroundColor,s.color,s.borderTopColor];}"""
        def costume_colours():
            tab.wait_for_selector('.roster-skin[data-artwork-colour]')
            return tab.locator('.roster-skin').evaluate("""el=>{
              const s=getComputedStyle(el);
              return {accent:getComputedStyle(el,'::before').backgroundColor,
                control:[s.backgroundColor,s.color,s.borderTopColor]};
            }""")
        original_theme=tab.locator('#settings-theme').input_value()
        for theme in ('dark','light'):
            tab.locator('#settings-theme').select_option(theme,force=True)
            tab.locator('.roster-portrait').nth(1).click()
            blue=costume_colours()
            tab.locator('.roster-portrait').first.click()
            red=costume_colours()
            themed_control=tab.locator('.roster-open').evaluate(control_colours)
            assert blue['accent']=='rgb(30, 130, 200)',(theme,blue)
            assert red['accent']=='rgb(210, 40, 50)',(theme,red)
            assert blue['control']==red['control']==themed_control,(theme,blue,red,themed_control)
            assert tab.locator('.roster-skin').evaluate(r"""el=>{
              const s=getComputedStyle(el),rgb=x=>x.match(/[\d.]+/g).slice(0,3).map(Number);
              const lum=c=>c.map(n=>n/255).map(n=>n<=.04045?n/12.92:((n+.055)/1.055)**2.4).reduce((s,n,i)=>s+n*[.2126,.7152,.0722][i],0);
              const a=lum(rgb(s.color)),b=lum(rgb(s.backgroundColor));return (Math.max(a,b)+.05)/(Math.min(a,b)+.05)>=4.5;
            }""")
        tab.locator('#settings-theme').select_option(original_theme,force=True)
        checks.append('Costume marks sample their own artwork; control backgrounds, text and borders keep the theme with readable contrast in light and dark')
        tab.locator('.roster-portrait').nth(1).click()
        tab.evaluate("window.dispatchEvent(new CustomEvent('atelier:catalogue-updated'))")
        tab.wait_for_timeout(100)
        assert tab.locator('.roster-skins').get_by_text('Space Knight',exact=True).count()==1
        tab.evaluate("AtelierViewport.open('1029001','Hero emblem fixture')")
        tab.wait_for_function("document.querySelector('#viewport-hero-logo').naturalWidth>0 && !document.querySelector('#viewport-hero-logo').hidden")
        assert tab.locator('#viewport-hero-logo').get_attribute('src').endswith('/1029/logo')
        checks.append('Roster uses square hero avatars and text-only skin names; artwork refresh preserves selection and the viewer shows the matching hero logo')
        tab.evaluate('AtelierViewport.close()')
        # Create actual overflow before checking keyboard scrolling on large displays.
        tab.set_viewport_size({'width':1024,'height':768})
        for i in range(20):heroes.append({'name':f'Hero {i}','path':f'Characters/{1100+i}','avatar':'/api/catalogue/hero/1029/avatar','skins':[]})
        tab.evaluate("window.dispatchEvent(new CustomEvent('atelier:catalogue-updated'))")
        tab.wait_for_function('document.querySelectorAll(".roster-portrait").length===22')
        tab.wait_for_function('(()=>{const track=document.querySelector(".roster-strip");return track.scrollHeight>track.clientHeight;})()')
        tab.emulate_media(reduced_motion='reduce')
        tab.locator('.roster-portrait').first.focus();tab.keyboard.press('ArrowRight')
        assert tab.locator('.roster-portrait').nth(1).evaluate('el=>el===document.activeElement')
        tab.keyboard.press('End')
        assert tab.locator('.roster-portrait').last.evaluate('el=>el===document.activeElement')
        tab.wait_for_function('document.querySelector(".roster-strip").scrollTop>0')
        tab.keyboard.press('Home')
        assert tab.locator('.roster-portrait').first.evaluate('el=>el===document.activeElement')
        tab.wait_for_function('document.querySelector(".roster-strip").scrollTop===0')
        assert tab.locator('.roster-portrait').first.evaluate('el=>{const card=el.getBoundingClientRect(),track=el.closest(".roster-strip").getBoundingClientRect();return card.top>=track.top && card.bottom<=track.bottom;}')
        tab.screenshot(path=str(report/'roster-wall-keyboard.png'))
        assert tab.locator('#hero-roster').evaluate('el=>el.scrollWidth<=el.clientWidth')
        checks.append('Roster wall arrows and Home/End move focus across heroes, scroll vertically under reduced motion and fit compact windows')
        heroes[1]['skins'].extend({'name':f'Costume {i}', 'path':f'Characters/1035/1035{i:03}',
                                  'thumbnail':'/api/catalogue/thumbnail/1035100'} for i in range(20))
        tab.evaluate("window.dispatchEvent(new CustomEvent('atelier:catalogue-updated'))")
        tab.wait_for_function('document.querySelectorAll(".roster-skin").length===21')
        tab.get_by_role('button',name='Next skins',exact=True).click()
        tab.wait_for_function('document.querySelector(".roster-skins").scrollLeft>0')
        tab.wait_for_function("""!document.querySelector('button[aria-label="Previous skins"]').disabled""")
        tab.get_by_role('button',name='Previous skins',exact=True).click()
        tab.wait_for_function('document.querySelector(".roster-skins").scrollLeft===0')
        checks.append('Skin side arrows browse an overflowing costume list without changing the selected hero')
    finally:
        if not reuse_page: tab.close()


def run_library_angle_sheet(context, url, report, checks):
    from urllib.parse import parse_qs, urlsplit
    tab = context.new_page()
    path = 'Characters/1029/1029001/Meshes/Body'
    errors = []
    assets = [dict(type='asset', file_type='mesh', name='Angle specimen', rel_path=path, game_rel=path)]
    try:
        tab.on('pageerror', lambda e: errors.append(str(e)))
        tab.route('**/static/viewport.js', lambda r: r.fulfill(
            body=(ROOT/'gui/viewport.js').read_text(encoding='utf-8')+HOOK, content_type='text/javascript'))
        tab.route('**/api/browse?*', lambda r: r.fulfill(json=assets))
        tab.route('**/api/skin_materials', lambda r: r.fulfill(json={'ok':True,'materials':{}}))
        tab.goto(url)
        tab.wait_for_function('window.AtelierViewport && window.atelierProject?.()')
        tab.evaluate("pushNav({path:'Characters/1029/1029001/Meshes'})")
        card = tab.get_by_role('button',name='Angle specimen',exact=True)
        card.focus()
        assert not tab.evaluate('__inspection.decoded')
        button = tab.get_by_role('button',name='Inspect angles',exact=True)
        button.click()
        sheet = tab.locator('#library-specimen-angle-sheet img')
        sheet.wait_for(state='visible')
        tab.wait_for_function('document.querySelector("#library-specimen-angle-sheet img").naturalWidth === 540')
        decoded = tab.evaluate('__inspection.decoded')
        assert len(decoded) == 1 and parse_qs(urlsplit(decoded[0]).query)['game_rel'] == [path], decoded
        assert tab.evaluate("!document.querySelector('#viewport-overlay').classList.contains('active')")
        assert sheet.evaluate("""img => {
          const c=document.createElement('canvas'); c.width=540;c.height=180;
          const p=c.getContext('2d');p.drawImage(img,0,0);
          const shot=p.getImageData(0,0,540,180).data;
          return [0,180,360].every(start => {
            const samples=new Set();
            for(let y=0;y<180;y+=2)for(let x=start;x<start+180;x+=2){
              const i=(y*540+x)*4;samples.add(shot[i]+','+shot[i+1]+','+shot[i+2]+','+shot[i+3]);
            }
            return samples.size>3;
          });
        }"""), 'Each captured angle must contain rendered pixels, not an empty pane'
        tab.locator('#library-specimen-angle-sheet').screenshot(path=str(report/'library-static-asset-angles.png'))
        button.click()
        assert tab.evaluate('__inspection.decoded.length') == 1, 'Repeated clicks must use the existing static sheet'
        tab.evaluate("window.dispatchEvent(new CustomEvent('atelier:asset-updated',{detail:{project:atelierProject()}}))")
        assert sheet.is_hidden()
        button.click()
        sheet.wait_for(state='visible')
        assert tab.evaluate('__inspection.decoded.length') == 2, 'A saved appearance change must invalidate cached angles'
        tab.evaluate("window.dispatchEvent(new CustomEvent('atelier:asset-updated',{detail:{project:atelierProject()}}))")
        pending = []
        tab.route('**/api/skin_materials', lambda route: pending.append(route), times=1)
        with tab.expect_request('**/api/skin_materials'):
            button.click()
        tab.locator('#viewport-canvas').click()
        pending[0].fulfill(json={'ok':True,'materials':{}})
        tab.wait_for_function("angleWork === null")
        assert tab.locator('#viewport-overlay.active').count() == 1, 'A viewer being used belongs to the user'
        tab.locator('#viewport-close').click()
        assert not errors, errors
        before = tab.evaluate('__inspection.decoded.length')
        card.evaluate('''node => {
          const cover=new Image();cover.alt='Exact cover';cover.src=document.querySelector('#library-specimen-angle-sheet img').src;
          node.querySelector('.card-thumb').append(cover);
        }''')
        tab.wait_for_function("document.querySelector('#grid-area .card-thumb img')?.naturalWidth > 0")
        card.focus()
        assert button.is_hidden(), 'A usable cover should suppress the angle affordance'
        assert tab.evaluate('__inspection.decoded.length') == before
        checks.append('An uncovered Library mesh captures three nonblank static views for the exact asset, reuses cached stills, and invalidates them after edits')
    finally:
        tab.close()
