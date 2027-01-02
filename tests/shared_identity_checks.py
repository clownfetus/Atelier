# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Real browser coverage of identity labels outside the Characters hierarchy."""
from io import BytesIO
from urllib.parse import parse_qs, urlparse

from PIL import Image

UI = 'UI/Textures/HeroGallery/HeroDetail/Skin/BattleCustom'
HULK_TEXTURES = 'Characters/1011/1011001/Textures'
HULK_MESHES = 'Characters/1011/1011501/Meshes'
HULK_FORMS = ('Bruce Banner', 'Hero Hulk', 'Monster Hulk')


def run_shared_identity_checks(context, url, report, checks):
    tab = context.new_page()
    errors, writes = [], []
    tab.on('pageerror', lambda error: errors.append(str(error)))
    tab.on('request', lambda request: writes.append(request.url) if request.method not in ('GET', 'HEAD')
           and urlparse(request.url).path not in ('/api/prefetch_thumbs', '/api/audio/labels/sheet',
                                                  '/api/usmap_update_check') else None)
    tab.route('**/api/prefetch_thumbs', lambda route: route.fulfill(json={'ok': True}))
    hero = {'name': 'Magik', 'path': 'Characters/1029', 'thumbnail': '/api/catalogue/thumbnail/1029',
            'skins': [{'name': 'Infernal Idol', 'path': 'Characters/1029/1029304',
                       'thumbnail': '/api/catalogue/thumbnail/1029304',
                       'icon': '/api/catalogue/icon/1029304'}]}
    image = BytesIO(); Image.new('RGB', (64, 80), (120, 40, 180)).save(image, 'PNG')
    hulk_ids = {rid: name for ids in (('1011', '1012', '1013'), ('10110', '10111', '10112'))
                for rid, name in zip(ids, HULK_FORMS)}
    identities = {'1029': {**hero, 'kind': 'hero'},
                  '1029304': {**hero['skins'][0], 'kind': 'skin', 'hero': '1029'},
                  '1011': {'name': 'Hulk', 'kind': 'hero', 'form_folders': hulk_ids},
                  '1011001': {'name': 'Bruce Banner', 'kind': 'skin', 'hero': '1011'},
                  '1011501': {'name': 'Green Scar', 'kind': 'skin', 'hero': '1011'}}
    tab.route('**/api/catalogue/library', lambda route: route.fulfill(json={'heroes': [hero], 'identities': identities}))
    tab.route('**/api/catalogue/thumbnail/*', lambda route: route.fulfill(body=image.getvalue(), content_type='image/png'))
    tab.route('**/api/catalogue/icon/*', lambda route: route.fulfill(body=image.getvalue(), content_type='image/png'))
    tab.route('**/api/catalogue/hero/**', lambda route: route.fulfill(body=image.getvalue(), content_type='image/png'))
    tab.route('**/api/thumb?*', lambda route: route.fulfill(body=image.getvalue(), content_type='image/png'))

    def folders(path):
        return [{'type': 'folder', 'name': '1029304', 'rel_path': path+'/1029304',
                 'label': '1029304 — Magik — Infernal Idol', 'display_name': 'Infernal Idol',
                 'context_label': 'Magik', 'thumbnail': '/api/catalogue/thumbnail/1029304'},
                {'type': 'folder', 'name': '1029999', 'rel_path': path+'/1029999',
                 'label': '1029999 — Magik — Skin 999', 'display_name': 'Skin 999',
                 'context_label': 'Magik', 'thumbnail': '/api/catalogue/thumbnail/1029', 'hero_fallback': True},
                {'type': 'folder', 'name': 'Com', 'label': 'Com', 'rel_path': path+'/Com'}]

    def hulk_folders(path):
        ids = ('1011', '1012', '1013') if path == HULK_TEXTURES else ('10110', '10111', '10112')
        return [{'type': 'folder', 'name': rid, 'rel_path': path+'/'+rid,
                 'label': rid+' - '+name, 'display_name': name, 'form_folder': True}
                for rid, name in zip(ids, HULK_FORMS)]

    def items(path):
        if path in (HULK_TEXTURES, HULK_MESHES):
            return hulk_folders(path)
        if path.startswith((HULK_TEXTURES+'/', HULK_MESHES+'/')):
            return []
        if path.endswith('/1029304'):
            return [{'type': 'asset', 'name': 'T_Icon', 'game_rel': path+'/T_Icon',
                     'rel_path': path+'/T_Icon', 'file_type': 'texture'}]
        if path:
            return folders(path)
        return [{'type': 'folder', 'name': 'UI', 'label': 'UI', 'rel_path': 'UI'}]

    def browse(route):
        path = parse_qs(urlparse(route.request.url).query).get('path', [''])[0]
        route.fulfill(json=items(path))

    def picker(route):
        path = parse_qs(urlparse(route.request.url).query).get('path', [''])[0]
        route.fulfill(json={'ok': True, 'path': path, 'items': items(path)})

    tab.route('**/api/browse?*', browse)
    tab.route('**/api/assets/browse?*', picker)
    def search(route):
        q = parse_qs(urlparse(route.request.url).query).get('q', [''])[0]
        row = hulk_folders(HULK_MESHES)[2] if q == '10112' else folders(UI)[0]
        route.fulfill(json={'heroes': [], 'skins': [], 'folders': [{**row, 'path': row['rel_path']}],
                            'assets': [], 'totals': {'heroes': 0, 'skins': 0, 'folders': 1, 'assets': 0},
                            'building': False})

    tab.route('**/api/search?*', search)

    def navigate(path):
        tab.evaluate('path=>pushNav({path})', path)
        tab.wait_for_function('path=>nav.path===path&&_gridStatus==="ready"', arg=path)

    saved_pins = None
    try:
        tab.goto(url)
        tab.wait_for_function('AtelierCatalogueArt.describe("'+UI+'/1029304")?.skin?.name==="Infernal Idol"')
        saved_pins = tab.evaluate('localStorage.getItem("atelier.homePins.v1")')
        for root in (UI, 'Marvel_LQ/'+UI, 'Plugins/MarvelGAS/UI', 'VFX/Materials/Characters/1029'):
            navigate(root)
            card = tab.locator('#grid-area button.card').first
            assert card.locator('.card-name').inner_text() == 'Infernal Idol'
            assert card.locator('.card-context').inner_text() == 'Magik'
            assert card.get_attribute('title').endswith(root+'/1029304')
            card.locator('img.hero-portrait').wait_for()
            assert tab.locator('#grid-area button.card').nth(1).get_attribute('title').endswith('Hero portrait (skin artwork unavailable)')
            assert tab.locator('#grid-area button.card').nth(2).locator('img').count() == 0
        checks.append('Skin folders use names, character context and artwork in UI, low-quality, plugin and VFX branches; unknown costumes and common folders stay explicit')

        navigate(UI)
        if tab.locator('#search-scope').inner_text() != 'This folder':
            tab.locator('#search-scope').click()
        tab.locator('#search-input').fill('infernal')
        assert tab.locator('#grid-area button.card').count() == 1
        tab.locator('#search-input').fill('1029304')
        assert tab.locator('#grid-area button.card').count() == 1
        tab.locator('#search-input').fill('')
        tab.locator('#grid-area button.card').first.press('Enter')
        tab.wait_for_function('nav.path.endsWith("/1029304")&&_gridStatus==="ready"')
        assert tab.locator('#breadcrumbs .crumb.active').inner_text() == 'Infernal Idol'
        assert tab.locator('#breadcrumbs .crumb.active').get_attribute('title').endswith(UI+'/1029304')
        assert tab.locator('#library-hero h2').inner_text() == 'Magik'
        assert 'Infernal Idol' in tab.locator('#library-hero p').inner_text()
        assert tab.locator('#library-inspect-costume').is_hidden()
        checks.append('Name and ID filters agree; keyboard navigation, breadcrumbs and banners retain the original UI location without enabling character-only editing actions')

        tab.evaluate('path=>AtelierLibraryPins.toggle({type:"folder",rel_path:path})', UI+'/1029304')
        navigate('')
        tab.wait_for_selector('.library-pin-open .hero-chip-art')
        assert 'Magik — Infernal Idol' in tab.locator('.library-pin-open').inner_text()
        tab.reload()
        tab.wait_for_function('AtelierCatalogueArt.describe("'+UI+'/1029304")?.skin?.name==="Infernal Idol"')
        assert 'Magik — Infernal Idol' in tab.locator('.library-pin-open').inner_text()
        tab.locator('.library-pin-open').press('Enter')
        tab.wait_for_function('nav.path.endsWith("/1029304")&&_gridStatus==="ready"')
        checks.append('Saved pins acquire readable character/skin labels and hero artwork across reload and keep their exact destination')

        tab.locator('#tray-menu-btn').click()
        tab.locator('#ctx-menu').get_by_text('Add custom asset…', exact=True).click()
        tab.locator('#add-asset-source').fill(UI+'/T_Template')
        tab.locator('#add-asset-source').locator('..').get_by_role('button', name='Browse…', exact=True).click()
        row = tab.locator('.add-asset-browser-items button').first
        assert 'Magik — Infernal Idol' in row.inner_text()
        assert row.locator('img').count() == 1
        row.click()
        tab.wait_for_function('document.querySelector(".add-asset-browser-path").textContent.includes("Magik — Infernal Idol")')
        assert 'Magik — Infernal Idol' in tab.locator('.add-asset-browser-path').inner_text()
        assert tab.locator('.add-asset-browser-path').get_attribute('title').endswith(UI+'/1029304')
        tab.locator('.add-asset-browser-items button[data-path="'+UI+'/1029304/T_Icon"]').click()
        assert tab.locator('#add-asset-source').input_value() == UI+'/1029304/T_Icon'
        tab.locator('#add-asset-overlay').get_by_role('button', name='Cancel', exact=True).click()
        checks.append('Custom asset template picking shows identity artwork and names while selecting the unchanged game asset path')

        if tab.locator('#search-scope').inner_text() != 'Everywhere':
            tab.locator('#search-scope').click()
        tab.locator('#search-input').fill('infernal')
        result = tab.locator('#search-results .search-result')
        result.wait_for()
        assert 'Infernal Idol' in result.locator('strong').inner_text()
        assert result.locator('img').count() == 1
        assert result.get_by_text('Magik — Infernal Idol').is_visible()
        assert result.get_attribute('title') == UI+'/1029304'
        result.click()
        tab.wait_for_function('nav.path.endsWith("/1029304")&&_gridStatus==="ready"')
        checks.append('Global folder search shows skin names and artwork with a readable path; selecting a result preserves its numeric game path')
        for root, ids in ((HULK_TEXTURES, ('1011', '1012', '1013')),
                          (HULK_MESHES, ('10110', '10111', '10112'))):
            navigate(root)
            cards = tab.locator('#grid-area button.card')
            assert cards.locator('.card-name').all_inner_texts() == list(HULK_FORMS)
            assert cards.locator('.hero-portrait').count() == 0
            for i, (rid, name) in enumerate(zip(ids, HULK_FORMS)):
                assert cards.nth(i).get_attribute('title').endswith(root+'/'+rid)
                cards.nth(i).click()
                tab.wait_for_function('path=>nav.path===path&&_gridStatus==="ready"', arg=root+'/'+rid)
                crumb = tab.locator('#breadcrumbs .crumb.active')
                assert crumb.inner_text() == name
                assert crumb.locator('img').count() == 0
                assert crumb.get_attribute('title').endswith(root+'/'+rid)
                navigate(root)
        tab.locator('#search-input').fill('10112')
        result = tab.locator('#search-results .search-result')
        result.wait_for()
        assert result.locator('strong').inner_text() == 'Monster Hulk'
        assert result.get_by_text('Hulk/Green Scar/Meshes/Monster Hulk').is_visible()
        assert result.locator('img').count() == 0
        result.click()
        tab.wait_for_function('path=>nav.path===path&&_gridStatus==="ready"', arg=HULK_MESHES+'/10112')
        checks.append('Legacy and current Hulk folders show all three form names in Library, breadcrumbs and global results without reusing costume artwork or altering paths')

        navigate(UI)
        for width, height in ((1400, 900), (1024, 768)):
            tab.set_viewport_size({'width': width, 'height': height})
            assert tab.evaluate('document.documentElement.scrollWidth<=innerWidth')
            tab.screenshot(path=str(report/f'shared-identities-{width}.png'), animations='disabled')
        assert not errors, errors
        assert not writes, writes
        checks.append('Identity browsing fits desktop and compact widths without script errors or project writes')
    except Exception:
        tab.screenshot(path=str(report/'shared-identity-failure.png'), animations='disabled')
        raise
    finally:
        tab.evaluate('value=>{if(value===null)localStorage.removeItem("atelier.homePins.v1");else localStorage.setItem("atelier.homePins.v1",value);}', saved_pins)
        tab.close()
