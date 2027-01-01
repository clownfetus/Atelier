# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Exact FullSkin presentation in the chooser, Meshes folders and export review."""
from io import BytesIO
from urllib.parse import parse_qs, urlparse

from PIL import Image
from playwright.sync_api import expect


def run_fullskin_checks(context, url, report, checks):
    page = context.new_page()
    errors, requests = [], []
    page.on('pageerror', lambda error: errors.append(str(error)))
    exact = '/api/catalogue/fullskin/1029001'
    missing = '/api/catalogue/fullskin/1029002'
    framed = exact + '?framing=subject'
    portrait = '/api/catalogue/icon/1029001'
    fallback = '/api/catalogue/icon/1029002'
    skin_root = 'Characters/1029/1029001'
    skins = [
        {'name': 'Exact costume', 'path': skin_root, 'fullskin': exact, 'icon': portrait},
        {'name': 'Missing cutout', 'path': 'Characters/1029/1029002', 'fullskin': missing, 'icon': fallback},
        {'name': 'No cutout metadata', 'path': 'Characters/1029/1029003', 'icon': fallback},
    ]
    catalogue = {'heroes': [{'name': 'Magik', 'path': 'Characters/1029', 'skins': skins}]}

    buffer = BytesIO()
    art = Image.new('RGBA', (18, 32))
    art.paste((131, 111, 180, 255), (5, 4, 13, 29))
    art.save(buffer, 'PNG')
    payload = buffer.getvalue()
    fail_exact = False
    hold = False
    pending = []

    def fullskin(route):
        path = urlparse(route.request.url).path
        requests.append(path)
        assert parse_qs(urlparse(route.request.url).query) == {'framing': ['subject']}
        if path == exact and hold:
            pending.append(route)
            return
        if path == exact and not fail_exact:
            route.fulfill(body=payload, content_type='image/png')
        else:
            route.fulfill(status=404)

    def browse(route):
        path = parse_qs(urlparse(route.request.url).query).get('path', [''])[0]
        folder = skin_root + '/Meshes'
        if path == skin_root:
            route.fulfill(json=[{'type': 'folder', 'name': 'Meshes', 'rel_path': folder,
                                 'fullskin': exact, 'thumbnail': portrait, 'hero_fallback': True, 'count': 1}])
        elif path == skin_root[:-1] + '2':
            route.fulfill(json=[{'type': 'folder', 'name': 'Meshes', 'rel_path': path + '/Meshes',
                                 'fullskin': missing, 'count': 1}])
        else:
            route.fulfill(json=[{'type': 'folder', 'name': 'Characters', 'rel_path': 'Characters', 'count': 1}])

    page.route('**/api/browse?*', browse)
    page.route('**/api/catalogue/library', lambda route: route.fulfill(json=catalogue))
    page.route('**/api/catalogue/icon/*', lambda route: route.fulfill(body=payload, content_type='image/png'))
    page.route('**/api/catalogue/fullskin/*', fullskin)
    try:
        page.goto(url)
        page.wait_for_function('window.AtelierWorkspace && window.atelierProject?.()')
        page.wait_for_selector('#grid-area .card')
        hold = True
        before = requests.count(exact)
        page.evaluate('(path) => pushNav({path})', skin_root)
        mesh_card = page.locator('#grid-area [data-library-path$="/Meshes"]')
        mesh_image = mesh_card.locator('img.fullskin-cover')
        expect(mesh_card.locator('img.loaded')).to_have_attribute('src', portrait)
        assert 'Hero portrait' in mesh_card.get_attribute('title')
        expect(mesh_image.and_(mesh_card.locator('img.loaded'))).to_have_count(0)
        page.wait_for_function("document.querySelector('#grid-area img.fullskin-cover')?.complete === false")
        for _ in range(20):
            if pending:
                break
            page.wait_for_timeout(50)
        assert requests.count(exact) == before + 1
        page.screenshot(path=str(report / 'fullskin-mesh-cover-pending.png'))
        page.evaluate('(path) => pushNav({path})', skin_root[:-1] + '2')
        expect(mesh_card).to_have_attribute('data-library-path', skin_root[:-1] + '2/Meshes')
        expect(mesh_card.locator('.card-thumb :not(img):first-child').first).to_be_visible()
        expect(mesh_image).to_have_count(0)
        assert len(pending) == 1
        pending.pop().fulfill(body=payload, content_type='image/png')
        expect(mesh_card).to_have_attribute('data-library-path', skin_root[:-1] + '2/Meshes')
        expect(mesh_card.locator('img.loaded')).to_have_count(0)
        hold = False
        page.evaluate('(path) => pushNav({path})', skin_root)
        expect(mesh_image).to_have_attribute('src', framed)
        expect(mesh_card.locator('img.loaded')).to_have_count(1)
        assert 'Hero portrait' not in mesh_card.get_attribute('title')
        checks.append('A delayed Meshes cover keeps the portrait, then a 404 without portrait keeps the icon; a late previous-cutout reply never replaces another costume')
        expect(mesh_image).to_have_css('object-fit', 'contain')
        expect(mesh_image).to_have_css('object-position', '50% 50%')
        expect(mesh_image).to_have_js_property('complete', True)
        # The intended Full-mode card spring changes visual, not layout, width.
        # Measure both explicitly, including a live hover, without changing the
        # shared context's persisted appearance preferences.
        page.wait_for_selector('#atelier-boot-stage', state='detached')
        appearance = page.evaluate('''() => {
          const root = document.documentElement;
          const previous = {mode: root.dataset.motionMode, palette: root.dataset.palette};
          root.dataset.motionMode = 'full';
          if (root.dataset.palette === 'contrast') root.dataset.palette = 'studio';
          return previous;
        }''')
        def check_geometry(size, hovered):
            geometry = mesh_image.evaluate('''img => {
              const cover = img.closest('.card-thumb').getBoundingClientRect(),
                    box = img.getBoundingClientRect(), card = img.closest('.card');
              return {loaded: img.naturalWidth > 0, cover: cover.toJSON(), image: box.toJSON(),
                      layoutWidth: card.offsetWidth, visualWidth: card.getBoundingClientRect().width};
            }''')
            assert geometry['loaded'], geometry
            assert geometry['layoutWidth'] == size, geometry
            assert abs(geometry['visualWidth'] - size * (1.015 if hovered else 1)) < 1, geometry
            for axis in ('width', 'height', 'x', 'y'):
                assert abs(geometry['cover'][axis] - geometry['image'][axis]) < 1, geometry

        try:
            for size in ('128', '156', '196', '236'):
                page.mouse.move(0, 0)
                page.locator('#library-size').select_option(size)
                expect(mesh_card).to_have_css('transform', 'none')
                check_geometry(int(size), False)
                mesh_card.hover()
                expect(mesh_card).to_have_css('transform', 'matrix(1.015, 0, 0, 1.015, 0, -3)')
                check_geometry(int(size), True)
        finally:
            page.mouse.move(0, 0)
            page.evaluate('''previous => {
              const root = document.documentElement;
              for (const [key, value] of [['motionMode', previous.mode], ['palette', previous.palette]]) {
                if (value == null) delete root.dataset[key]; else root.dataset[key] = value;
              }
            }''', appearance)
        checks.append('The Meshes folder centres its exact FullSkin cutout without clipping at all four card sizes, at rest and during the Full-mode hover spring')

        page.evaluate("pushNav({path:''})")
        prior_requests = len(requests)
        page.evaluate('AtelierWorkspace.start()')
        first = page.locator('#workspace-costumes [data-path="Characters/1029/1029001"] img')
        second = page.locator('#workspace-costumes [data-path="Characters/1029/1029002"] img')
        toggle = page.locator('#workspace-fullskin')
        expect(toggle).to_have_attribute('aria-pressed', 'false')
        expect(first).to_have_attribute('src', portrait)
        assert len(requests) == prior_requests
        toggle.click()
        expect(toggle).to_have_attribute('aria-pressed', 'true')
        expect(first).to_have_attribute('src', framed)
        expect(second).to_have_attribute('src', fallback)
        expect(page.locator('#workspace-costumes [data-path="Characters/1029/1029003"] img')).to_have_attribute('src', fallback)
        assert '/api/catalogue/fullskin/1029003' not in requests
        page.screenshot(path=str(report / 'fullskin-costume-picker.png'))
        toggle.click()
        expect(first).to_have_attribute('src', portrait)
        checks.append('The costume chooser opts into Full body, retains portrait fallback for missing variants, and makes no FullSkin requests by default')

        page.evaluate('AtelierWorkspace.library({closed:true})')
        roster = page.locator('.roster-toggle')
        expect(roster).to_be_visible()
        if roster.get_attribute('aria-expanded') != 'true':
            roster.click()
        fullbody = page.locator('.roster-fullskin')
        expect(fullbody).to_have_attribute('aria-pressed', 'false')
        fullbody.click()
        expect(page.get_by_role('button', name='Exact costume', exact=True).locator('img')).to_have_attribute('src', framed)
        expect(page.get_by_role('button', name='Missing cutout', exact=True).locator('img')).to_have_attribute('src', fallback)
        checks.append('The Library Heroes costume rail also offers optional full-body browsing without removing portrait fallback')

        def review(ids):
            page.evaluate("""ids => AtelierExportReview.open({
              project: atelierProject(), modName: 'Fixture mod', included: ids.map(id => ({
                game_rel: 'Characters/1029/' + id + '/Textures/T_Body', file_type:'texture', skin_name:'Fixture target'
              })), excluded: [], modsPath: '', copyToMods: false
            }, {refresh(){}, settings(){}, confirm(){}})""", ids)

        review(['1029001', '1029001'])
        target = page.locator('.export-review-target-costume')
        expect(target).to_be_visible()
        expect(target).to_contain_text('Target costume')
        expect(target).to_contain_text('Game original')
        expect(target.locator('img')).to_have_attribute('src', framed)
        page.screenshot(path=str(report / 'fullskin-export-target.png'))
        page.get_by_role('button', name='Cancel', exact=True).click()
        review(['1029001', '1029002'])
        expect(target).to_have_count(0)
        page.get_by_role('button', name='Cancel', exact=True).click()
        review(['1029002'])
        expect(target).to_have_count(0)
        page.get_by_role('button', name='Cancel', exact=True).click()
        checks.append('Review mod labels exact stock artwork Game original, and suppresses it for mixed or absent costume renders')

        fail_exact = True
        page.reload()
        page.wait_for_function('window.AtelierWorkspace && window.atelierProject?.()')
        page.evaluate('(path) => pushNav({path})', skin_root)
        expect(mesh_image).to_have_count(0)
        expect(mesh_card.locator('img.loaded')).to_have_attribute('src', portrait)
        expect(mesh_card.locator('img.loaded')).to_have_css('object-fit', 'cover')
        assert 'Hero portrait' in mesh_card.get_attribute('title')
        checks.append('A stale FullSkin folder URL falls back to the existing portrait instead of showing a broken cover')
        assert not errors, errors
    finally:
        page.close()
