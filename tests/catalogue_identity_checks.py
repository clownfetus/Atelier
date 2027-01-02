# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Identity artwork, HiDPI fallbacks, theme ownership and custom package location UI."""
from io import BytesIO
from viewer_navigation import open_editor_tool
from urllib.parse import quote
import time
from PIL import Image


def run_catalogue_identity_checks(context, url, report, checks):
    tab = context.new_page()
    errors, writes, delayed = [], [], []
    tab.on('pageerror', lambda error: errors.append(str(error)))
    art = BytesIO(); Image.new('RGBA', (848,192), (30,80,210,220)).save(art, 'PNG')
    image = art.getvalue()
    hero = {'name': 'Magik', 'path': 'Characters/1029', 'thumbnail': '/api/catalogue/thumbnail/1029',
            'banner': '/api/catalogue/banner/1029',
            'skins': [{'name': 'Amethyst Armor', 'path': 'Characters/1029/1029100',
                       'icon': '/api/catalogue/icon/1029100', 'banner': '/api/catalogue/banner/1029100',
                       'badge': '/api/catalogue/badge/1029100'}]}
    material = 'Characters/1029/1029100/Materials/MI_Body'
    custom = {'BaseColor': {'name': 'T_Paint', 'file': '0123456789abcdef0123.png',
                           'source': 'paint.png', 'size': [1024,1024], 'folder': 'Atelier/Custom/fixture',
                           'game_rel': 'Atelier/Custom/fixture/T_Paint'}}
    imported = [{'token': 'paint', 'name': 'MI_Body', 'game_rel': material, 'file_type': 'material',
                 'char_id': '1029', 'char_name': 'Magik', 'skin_id': '1029100', 'skin_name': 'Amethyst Armor',
                 'modified': time.time(), 'selected': True}]
    excluded = {'token': 'excluded', 'name': 'MI_Thor', 'game_rel': 'Characters/1035/1035001/MI_Thor',
                'file_type': 'material', 'char_id': '1035', 'char_name': 'Thor', 'selected': False}
    tab.route('**/api/catalogue/library', lambda r: r.fulfill(json={'heroes': [hero]}))
    hero_plate = [True]
    def artwork(route):
        from urllib.parse import urlsplit
        if urlsplit(route.request.url).path == '/api/catalogue/banner/1029' and not hero_plate[0]:
            route.fulfill(status=404)
            return
        if 'missing=1' in route.request.url or '/1035/lord' in route.request.url:
            route.fulfill(status=404)
        else:
            route.fulfill(body=image, content_type='image/png')
    tab.route('**/api/catalogue/hero/**', artwork)
    for kind in ('banner','badge','icon','thumbnail','spray'):
        tab.route('**/api/catalogue/'+kind+'/*', artwork)
    tab.route('**/api/imported', lambda r: r.fulfill(json=imported))
    tab.route('**/api/browse?*', lambda r: r.fulfill(json=[{'type': 'folder', 'name': 'Materials',
        'rel_path': 'Characters/1029/1029100/Materials', 'label': 'Materials'}]))
    tab.route('**/api/material_params?*', lambda r: r.fulfill(json={'ok': True, 'colors': [], 'scalars': [],
        'textures': {'BaseColor': 'Characters/1029/1029100/Textures/T_Game'},
        'texture_classes': {'BaseColor': 'Texture2D'}, 'custom_textures': custom}))
    tab.route('**/api/dye_info?*', lambda r: r.fulfill(json={'dyeable': False}))
    tab.route('**/api/material_custom_texture/preview?*', lambda r: r.fulfill(body=image, content_type='image/png'))
    def location(route):
        body = route.request.post_data_json
        writes.append((body, route.request.headers.get('x-atelier-project')))
        if body['name'] == 'Delayed':
            delayed.append(route)
        elif '..' in body['folder']:
            route.fulfill(json={'ok': False, 'error': 'invalid asset path'})
        else:
            folder = body['folder'].removeprefix('/Game/Marvel/')
            name = body['name']
            custom['BaseColor'].update(name=name, folder=folder, game_rel=folder+'/'+name)
            route.fulfill(json={'ok': True, 'custom_textures': custom})
    tab.route('**/api/material_custom_texture/location', location)
    stored = None
    try:
        tab.goto(url); tab.wait_for_function('window.AtelierCatalogueArt && window.atelierProject?.()')
        project_header = quote(tab.evaluate('atelierProject()'), safe='')
        pixel_ratio = tab.evaluate('devicePixelRatio')
        sharp = '?sharp=1'
        stored = tab.evaluate("(keys)=>Object.fromEntries([...keys, 'atelier.continue.' + atelierProject() + '.v1', "
                              "'atelier.editors.' + atelierProject() + '.v1'].map(key=>[key,localStorage.getItem(key)]))",
                              ['atelier.homePins.v1', 'atelier.motion'])
        tab.locator('#tray-controls-toggle').click()
        tab.wait_for_selector('#mod-tray-heroes .hero-chip-art')
        assert tab.locator('#mod-tray-heroes').inner_text() == 'Magik'
        assert tab.locator('#mod-tray-heroes img').get_attribute('src') == '/api/catalogue/hero/1029/lord'
        chips = tab.locator('#mod-tray-heroes .tray-hero-chip')
        measure = """chip => {
          const divider = getComputedStyle(chip, '::before');
          return {size: parseFloat(getComputedStyle(chip).fontSize), height: chip.offsetHeight,
                  divider: divider.content === 'none' ? 0 : parseFloat(divider.height)};
        }"""
        single = chips.first.evaluate(measure)
        assert single['divider'] == 0
        imported.append(excluded)
        tab.evaluate('loadSidebar()')
        assert chips.all_text_contents() == ['Magik', 'Thor']
        first, second = chips.first.evaluate(measure), chips.last.evaluate(measure)
        assert first['size'] == second['size'] < single['size'], (single, first, second)
        assert first['divider'] == 0 and 0 < second['divider'] < second['height'], (first, second)
        thor = tab.locator('#mod-tray-heroes').get_by_role('button', name='Thor', exact=True)
        thor.click()
        assert thor.get_attribute('aria-pressed') == 'true'
        rows = tab.locator('#sidebar-list .sb-item')
        assert rows.get_attribute('data-token') == 'excluded'
        assert not tab.locator('#sidebar-list .sb-item.selected').count()
        imported.pop()
        tab.evaluate('loadSidebar()')
        assert chips.all_text_contents() == ['Magik']
        assert chips.first.evaluate(measure) == single
        assert rows.get_attribute('data-token') == 'paint'
        tab.locator('#tray-filter-done').click()
        checks.append('Mod tray hero filters include excluded edits, preserve their inclusion state, and keep names compact with dividers when more than one hero is present')
        # Earlier suites share this browser context and deliberately leave a
        # resumable Studio section in the same project. Select this fixture's
        # edit explicitly rather than testing the previous suite's bookmark.
        tab.evaluate("(path)=>AtelierRoster.rememberEditor(path, 'material')", material)
        tab.wait_for_function("(path)=>AtelierRoster.currentSession()?.game_rel===path", arg=material)
        tab.wait_for_selector('#continue-ribbon p .hero-chip-art')
        assert tab.locator('#continue-ribbon > img').get_attribute('src') == '/api/catalogue/badge/1029100'
        tab.evaluate("pushNav({path:'Characters/1029/1029100'})")
        tab.wait_for_selector('#library-hero.has-art.has-nameplate')
        assert tab.locator('#library-hero .nameplate').get_attribute('src') == '/api/catalogue/banner/1029100'+sharp
        # Native WebView2 starts without a Playwright viewport override.
        viewport = tab.viewport_size or tab.evaluate('() => ({width: innerWidth, height: innerHeight})')
        for width in (1400, 800):
            tab.set_viewport_size({'width': width, 'height': 900})
            layout = tab.locator('#library-hero').evaluate("""host => {
              const art = host.querySelector('.library-hero-art');
              return {fit: getComputedStyle(art).objectFit,
                overhang: art.offsetLeft + art.offsetWidth - host.clientWidth,
                emblem: Math.round(host.querySelector('.hero-emblem').getBoundingClientRect().width),
                sticker: !!host.querySelector('.library-hero-spray')};
            }""")
            assert layout['fit'] == 'contain' and layout['overhang'] <= 0, layout
            assert layout['emblem'] >= 56 and not layout['sticker'], layout
        tab.set_viewport_size(viewport)
        checks.append('Folder banners fit inside the header, keep a larger hero emblem, and have no spray sticker')
        assert tab.locator('#breadcrumbs img').get_attribute('src') == '/api/catalogue/hero/1029/lord'
        tab.evaluate("AtelierLibraryPins.toggle({type:'folder',rel_path:'Characters/1029/1029100/Materials',label:'Paint materials'})")
        tab.evaluate("pushNav({path:''})")
        tab.wait_for_selector('.library-pin-open .hero-chip-art')
        assert tab.locator('.library-pin-open .hero-chip-art').first.get_attribute('src') == '/api/catalogue/hero/1029/lord'
        tab.evaluate("pushNav({path:'Characters/1029/1029100'})")
        tab.wait_for_selector('#library-hero.has-nameplate')
        tab.screenshot(path=str(report/'skin-nameplate-hidpi.png'), animations='disabled')
        tab.evaluate("AtelierContinuity.banner('Characters/1029/1029100',{}, {'Characters/1029/1029100':{banner:'/api/catalogue/banner/1029100?missing=1'}})")
        tab.wait_for_function("document.querySelector('#library-hero.has-art.has-nameplate img.library-hero-art')?.getAttribute('src')==='/api/catalogue/banner/1029?sharp=1'")
        tab.evaluate("document.body.append(AtelierCatalogueArt.heroChip('1035'))")
        tab.wait_for_selector('body > .hero-chip-art[src="/api/catalogue/hero/1035/avatar"]')
        assert tab.evaluate("AtelierCatalogueArt.heroId('Characters/1029/1035001')") is None
        checks.append(f'At DPR {pixel_ratio:g}, wide nameplates request sharpening; missing costume plates use the hero nameplate, missing Lord portraits use avatars, and hero chips cover breadcrumbs, pins, Mod tray hero filters and Continue')

        empty = BytesIO(); Image.new('RGBA', (2,2), (0,0,0,0)).save(empty, 'PNG')
        tab.route('**/api/catalogue/icon/1029002', lambda r: r.fulfill(body=empty.getvalue(), content_type='image/png'))
        tab.route('**/api/catalogue/icon/1029101', lambda r: r.fulfill(status=404))
        control_colour = tab.locator('#viewport-mat-save').evaluate('e=>getComputedStyle(e).backgroundColor')
        tab.evaluate("AtelierViewportIdentity.show('1029101')")
        tab.wait_for_function("document.getElementById('viewport-skin-icon').getAttribute('src')==='/api/catalogue/badge/1029101'&&!document.getElementById('viewport-skin-icon').hidden")
        assert tab.locator('#viewport-skin-card img').get_attribute('src') == '/api/catalogue/banner/1029101'+sharp
        tab.evaluate("""() => {
          const icon=document.getElementById('viewport-skin-icon');
          const art=document.querySelector('#viewport-skin-card img');
          window.oldIdentityCallbacks=[icon.onload,icon.onerror,art.onload,art.onerror];
          AtelierViewportIdentity.show('1029002');
        }""")
        tab.wait_for_function("document.getElementById('viewport-skin-icon').complete&&!document.getElementById('viewport-skin-card').hidden&&document.getElementById('viewport-box').classList.contains('has-skin-colour')")
        assert tab.evaluate("AtelierPolish.accent(document.getElementById('viewport-skin-icon'))") is None
        identity = tab.evaluate("""() => ({
          icon:document.getElementById('viewport-skin-icon').getAttribute('src'),
          art:document.querySelector('#viewport-skin-card img').getAttribute('src'),
          colour:document.getElementById('viewport-box').style.getPropertyValue('--vp-skin-colour')
        })""")
        tab.evaluate('oldIdentityCallbacks.forEach(callback=>callback?.())')
        assert tab.evaluate("document.getElementById('viewport-skin-icon').getAttribute('src')") == identity['icon']
        assert tab.evaluate("document.querySelector('#viewport-skin-card img').getAttribute('src')") == identity['art']
        assert tab.evaluate("document.getElementById('viewport-box').style.getPropertyValue('--vp-skin-colour')") == identity['colour']
        assert tab.locator('#viewport-mat-save').evaluate('e=>getComputedStyle(e).backgroundColor') == control_colour
        tab.evaluate("""() => {
          const icon=document.getElementById('viewport-skin-icon');
          window.closedIdentityCallbacks=[icon.onload,icon.onerror];
          AtelierViewportIdentity.clear(); closedIdentityCallbacks.forEach(callback=>callback?.());
        }""")
        assert tab.evaluate("document.getElementById('viewport-skin-icon').hidden&&!document.getElementById('viewport-skin-icon').hasAttribute('src')&&!document.getElementById('viewport-box').classList.contains('has-skin-colour')")
        checks.append('Model Studio keeps badge and HiDPI banner fallbacks, samples banner colour when the icon is transparent, ignores stale loads after switching or closing, and leaves control colours unchanged')

        tab.evaluate('gr=>openMaterialEditor({game_rel:gr,name:"Body"})', material)
        tab.wait_for_selector('#mattex-name-0', state='attached')
        open_editor_tool(tab, 'textures')
        if not tab.locator('.mat-textures').evaluate('el=>el.open'):
            tab.locator('.mat-textures > summary').click()
        tab.locator('.mat-texture-location summary').click()
        tab.locator('#mattex-folder-0').fill('../escape')
        tab.locator('.mat-texture-location .btn').click()
        tab.wait_for_function("document.getElementById('mat-status').textContent.includes('invalid asset path')")
        assert tab.locator('#mattex-folder-0').input_value() == '../escape'
        tab.locator('#mattex-name-0').fill('t_Chosen')
        tab.locator('#mattex-folder-0').fill('/Game/Marvel/')
        assert tab.locator('#mattex-path-0').inner_text() == '/Game/Marvel/t_Chosen'
        tab.locator('#mattex-name-0').fill('Chosen')
        tab.locator('#mattex-folder-0').fill('/Game/Marvel/MyMod/Textures')
        assert tab.locator('#mattex-path-0').inner_text() == '/Game/Marvel/MyMod/Textures/Chosen'
        tab.locator('.mat-texture-location .btn').click()
        tab.wait_for_function("matEditor.custom.BaseColor.game_rel==='MyMod/Textures/Chosen'")
        assert all(header == project_header for _,header in writes)
        tab.locator('.mat-texture-location summary').click()
        tab.wait_for_function("document.querySelector('img[src*=\"material_custom_texture/preview\"]')?.naturalWidth>0")
        tab.screenshot(path=str(report/'custom-texture-location.png'), animations='disabled')
        tab.locator('#mattex-name-0').fill('Delayed')
        tab.locator('.mat-texture-location .btn').click()
        tab.wait_for_function("document.querySelector('.mat-texture-location .btn').disabled")
        tab.evaluate("window.previousTextureEditor=matEditor;matEditor={...matEditor,game_rel:'Other/MI_Body',custom:{}}")
        delayed[0].fulfill(json={'ok': True, 'custom_textures': {'BaseColor': {'name': 'T_Delayed'}}})
        tab.wait_for_timeout(80)
        assert tab.evaluate('Object.keys(matEditor.custom).length') == 0
        tab.evaluate('matEditor=previousTextureEditor;closeMaterialEditor(true)')
        checks.append('Custom texture location fields preview the exact package, retain rejected input, save with the originating project, and ignore a response after another editor opens')

        # The first response can precede the CPU worker. The same visible image must upgrade
        # after completion, without navigating or rebuilding the rest of the library.
        for kind, dimensions in (('story', (344,120)), ('hero-nameplate', (848,192)), ('nameplate', (848,192))):
            hero_plate[0] = kind != 'story'
            ready = [False]
            requests = []
            original = BytesIO(); Image.new('RGB', dimensions, '#b64050').save(original, 'PNG')
            enlarged = BytesIO(); Image.new('RGB', tuple(n*4 for n in dimensions), '#b64050').save(enlarged, 'PNG')
            path = '/api/catalogue/hero/1029/story' if kind == 'story' else '/api/catalogue/banner/' + ('1029' if kind == 'hero-nameplate' else '1029100')
            def delayed_banner(route):
                requests.append((route.request.method, route.request.url))
                route.fulfill(body=enlarged.getvalue() if ready[0] else original.getvalue(), content_type='image/png',
                              headers={'X-Atelier-Upscale': 'ready' if ready[0] else 'pending', 'Cache-Control':'no-cache'})
            tab.route('**'+path+'*', delayed_banner)
            tab.evaluate("kind=>AtelierContinuity.banner(kind==='nameplate'?'Characters/1029/1029100':'Characters/1029')", kind)
            tab.wait_for_function("width=>document.querySelector('.library-hero-art')?.naturalWidth===width", arg=dimensions[0])
            ready[0] = True
            tab.wait_for_function("width=>document.querySelector('.library-hero-art')?.naturalWidth===width*4", arg=dimensions[0])
            assert any(method == 'HEAD' for method,_ in requests), requests
            assert any('upscale=4' in request for _,request in requests), requests
            assert tab.locator('#library-hero').evaluate("""host=>{
              const box=host.getBoundingClientRect(), image=host.querySelector('.library-hero-art').getBoundingClientRect();
              const parent=host.parentElement.getBoundingClientRect();
              return Math.abs(box.left-parent.left-1)<1 && Math.abs(box.right-parent.right+1)<1 &&
                image.left>=box.left && image.left<box.left+box.width*.3 && image.right>=box.right-1 &&
                Math.abs(image.bottom-box.bottom)<1 && getComputedStyle(host).marginBottom==='0px';
            }""")
            box = tab.locator('#library-hero').bounding_box()
            screenshot = Image.open(BytesIO(tab.screenshot(scale='css', animations='disabled'))).convert('RGB')
            pixel = screenshot.getpixel((round(box['x']+box['width']*.8), round(box['y']+box['height']*.5)))
            assert all(abs(a-b)<=3 for a,b in zip(pixel,(182,64,80))), pixel
            tab.screenshot(path=str(report/(kind+'-upscaled-edge-to-edge.png')), animations='disabled')
        checks.append('Visible stories, hero nameplates and costume nameplates upgrade to 4× without navigation; the strip has no outer gaps and right-side artwork keeps its original colour and contrast')
        assert not errors, errors
    except Exception:
        print('Identity failure:', tab.evaluate("() => [...document.querySelectorAll('#viewport-skin-icon,#viewport-skin-card img')].map(i=>({src:i.getAttribute('src'),hidden:i.hidden,complete:i.complete,width:i.naturalWidth}))"), errors, flush=True)
        tab.screenshot(path=str(report/'catalogue-identity-failure.png'), animations='disabled')
        raise
    finally:
        if stored is not None:
            tab.evaluate("saved=>{for(const [key,value] of Object.entries(saved)){if(value===null)localStorage.removeItem(key);else localStorage.setItem(key,value);}}", stored)
        tab.close()
