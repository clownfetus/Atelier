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
        effects = "(el) => { const s=getComputedStyle(el,'::before'); return [s.display,s.animationName,s.transform,s.filter]; }"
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
        tab.wait_for_function("getComputedStyle(document.querySelector('#viewport-texture-backlight'),'::before').opacity > .5")
        first_frame = backlight.evaluate(effects)
        assert 'vp-texture-spectrum' in first_frame[1], first_frame
        assert backlight.evaluate("el => getComputedStyle(el).pointerEvents") == 'none'
        assert backlight.evaluate("el => el.nextElementSibling.id") == 'viewport-canvas'
        assert backlight.get_attribute('aria-hidden') == 'true'
        tab.wait_for_timeout(140)
        frame = backlight.evaluate(effects)
        assert first_frame[2] != frame[2] and first_frame[3] != frame[3], (first_frame, frame)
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
        checks.append('Slow textures rotate and hue-cycle a behind-canvas light; Calm, Off, reduced motion, forced colours and 3D lobby suppress it')
        with tab.expect_event('requestfailed', predicate=lambda request: request.url == texture_url):
            tab.locator('#viewport-close').click()
            assert spinners()==0
            assert backlight.get_attribute('hidden') is not None
        mode[0]='ready'
        tab.evaluate("AtelierViewport.open('1029001','Replacement model')")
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
    finally:
        for route in held:
            try: route.abort()
            except Exception: pass
        tab.close()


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
