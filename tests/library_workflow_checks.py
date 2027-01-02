# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Library filters, display preferences and read-only keyboard previews."""
import base64
from urllib.parse import parse_qs, urlsplit


def run_late_thumbnail_focus(context, url, checks):
    target = context.new_page()
    png = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl6mXcAAAAASUVORK5CYII=')
    held = []
    path = 'Fixture/Texture B'
    entries = [{'type':'asset', 'file_type':'texture', 'name':f'Texture {letter}',
                'rel_path':f'Fixture/Texture {letter}', 'game_rel':f'Fixture/Texture {letter}'}
               for letter in 'AB']
    target.route('**/api/browse?*', lambda r: r.fulfill(json=entries))
    target.route('**/api/prefetch_thumbs', lambda r: r.fulfill(json={'ok': True}))
    target.route('**/api/thumb_status', lambda r: r.fulfill(json={'ok': True}))

    def thumbnail(route):
        game_rel = parse_qs(urlsplit(route.request.url).query).get('game_rel')
        if game_rel == [path]:
            held.append(route)
        else:
            route.fulfill(body=png, content_type='image/png')

    target.route('**/api/thumb?*', thumbnail)
    try:
        with target.expect_request(lambda r: urlsplit(r.url).path == '/api/thumb' and
                                   parse_qs(urlsplit(r.url).query).get('game_rel') == [path]):
            target.goto(url, wait_until='domcontentloaded')
        cards = target.locator('#grid-area .card')
        cards.filter(has_text='Texture A').focus()
        target.keyboard.press('ArrowRight')
        active = cards.filter(has_text='Texture B')
        assert active.evaluate('card => card === document.activeElement')
        assert active.locator('.card-thumb').get_attribute('data-preview-state') == 'loading'
        target.evaluate('window.focusedBeforeThumbnail = document.activeElement')
        assert held, 'Expected a pending image for the focused card'
        for route in held:
            route.fulfill(body=png, content_type='image/png')
        target.wait_for_function("focusedBeforeThumbnail.querySelector('.card-thumb').dataset.previewState === 'ready'")
        assert active.evaluate('card => card === focusedBeforeThumbnail && card === document.activeElement')
        checks.append('A late Library thumbnail updates its image without replacing its keyboard-focused card')
    finally:
        for route in held:
            try:
                route.abort()
            except Exception:
                pass
        target.close()


def run_texture_piece_handoff(context, url, report, checks):
    tab = context.new_page()
    png = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl6mXcAAAAASUVORK5CYII=')
    paths = ['Fixture/Textures/T_A', 'Fixture/Textures/T_B']
    assets = [dict(type='asset', file_type='texture', name=f'Texture {letter}', game_rel=path, rel_path=path)
              for letter, path in zip('AB', paths)]
    tab.route('**/api/browse?*', lambda route: route.fulfill(json=assets))
    tab.route('**/api/thumb?*', lambda route: route.fulfill(body=png, content_type='image/png'))
    tab.route('**/api/texture_png?*', lambda route: route.fulfill(body=png, content_type='image/png'))
    tab.route('**/api/prefetch_thumbs', lambda route: route.fulfill(json={'ok': True}))
    tab.route('**/api/thumb_status', lambda route: route.fulfill(json={'ok': True}))
    tab.add_init_script("""(() => {
      window.textureFlights = [];
      const animate = Element.prototype.animate;
      Element.prototype.animate = function (frames, options) {
        const animation = animate.call(this, frames, options);
        if (this.matches('[data-asset-flight][data-piece="texture"]')) {
          const active = document.activeElement;
          textureFlights.push({direction:this.dataset.direction, frames,
            path:document.getElementById('library-preview-path')?.textContent,
            focus:active.id || active.dataset.libraryPath || active.getAttribute('aria-label'),
            topLayer:this.parentElement.matches(':popover-open'),
          });
          // Keep the real animation observable without introducing test-only app hooks.
          animation.updatePlaybackRate(.04);
        }
        return animation;
      };
    })()""")
    try:
        tab.goto(url)
        card = tab.locator('#grid-area button.card[data-library-kind="texture"]').first
        opener = card.locator('..').get_by_role('button', name='Preview Texture A')
        tab.wait_for_function("document.querySelector('#grid-area .card-thumb[data-preview-state=ready]')")
        assert tab.evaluate('textureFlights.length') == 0, 'Thumbnail completion launched a deliberate transition'
        card.focus()
        with tab.expect_request('**/api/texture_png?*'):
            card.press('p')
        tab.wait_for_function('textureFlights.length === 1')
        launched = tab.evaluate('textureFlights[0]')
        assert (launched['direction'], launched['path'], launched['focus'], launched['topLayer']) == (
            'in', paths[0], 'library-preview-close', True), launched
        assert tab.locator('#library-preview').evaluate('dialog => dialog.open')
        tab.screenshot(path=str(report / 'texture-piece-handoff.png'))
        tab.keyboard.press('Alt+ArrowLeft')
        assert card.evaluate('card => card === document.activeElement')
        returned = tab.evaluate('textureFlights.at(-1)')
        assert (returned['direction'], returned['focus'], returned['topLayer']) == ('back', paths[0], False), returned
        assert tab.locator('[data-asset-flight][data-direction="back"]').count() == 1
        tab.keyboard.press('ArrowRight')
        assert tab.locator('[data-asset-flight]').count() == 0
        assert tab.evaluate('document.activeElement.dataset.libraryPath') == paths[1]

        # Pointer Preview remains a real top-layer entry. Pointer Back returns
        # to the button immediately, not when the moving piece gets there.
        card.hover()
        opener.click()
        assert tab.evaluate('textureFlights.at(-1).direction') == 'in'
        cdp = context.new_cdp_session(tab)
        try:
            close = tab.locator('#library-preview-close')
            rect = close.bounding_box()
            centre = {'x':rect['x']+rect['width']/2, 'y':rect['y']+rect['height']/2}
            for action, buttons in [('mousePressed', 8), ('mouseReleased', 0)]:
                cdp.send('Input.dispatchMouseEvent', dict(centre, type=action, buttons=buttons, button='back', clickCount=1))
        finally:
            cdp.detach()
        tab.wait_for_function("textureFlights.at(-1).direction === 'back'")
        assert opener.evaluate('button => document.activeElement === button')

        # A filter that removes the exact card cannot cue a substitute.
        card.focus()
        card.press('Space')
        tab.evaluate("""() => {
          const search = document.getElementById('search-input');
          search.value = 'Texture B'; search.dispatchEvent(new Event('input', {bubbles:true}));
        }""")
        before_close = tab.evaluate('textureFlights.length')
        tab.keyboard.press('Escape')
        assert tab.evaluate('textureFlights.length') == before_close
        tab.locator('#search-input').fill('')
        count = tab.evaluate('textureFlights.length')
        for modes in (dict(reduced_motion='reduce'), dict(reduced_motion='no-preference', forced_colors='active')):
            tab.emulate_media(**modes)
            tab.wait_for_function("document.documentElement.dataset.motionMode === 'off'")
            card.focus()
            card.press('Space')
            assert tab.locator('#library-preview-close').evaluate('button => button === document.activeElement')
            tab.keyboard.press('Escape')
            assert card.evaluate('button => button === document.activeElement')
            assert tab.evaluate('textureFlights.length') == count
        checks.append('Blue texture hand-offs use exact visible card and inspector endpoints, return with keyboard or pointer Back, and never animate a substitute or motion-off preview')

    finally:
        tab.close()


def run_preview_offscreen_return(context, url, checks):
    tab = context.new_page()
    png = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl6mXcAAAAASUVORK5CYII=')
    path = 'Fixture/Textures/T_A'
    assets = [dict(type='asset',file_type='texture',name=f'Texture {i:03}',
                   game_rel=f'Fixture/Textures/T_{i}',rel_path=f'Fixture/Textures/T_{i}')
              for i in range(80)]
    assets.insert(0,dict(type='asset',file_type='texture',name='Texture A',game_rel=path,rel_path=path))
    tab.route('**/api/browse?*', lambda route: route.fulfill(json=assets))
    tab.route('**/api/thumb?*', lambda route: route.fulfill(body=png, content_type='image/png'))
    tab.route('**/api/texture_png?*', lambda route: route.fulfill(body=png, content_type='image/png'))
    tab.route('**/api/prefetch_thumbs', lambda route: route.fulfill(json={'ok': True}))
    tab.route('**/api/thumb_status', lambda route: route.fulfill(json={'ok': True}))
    tab.add_init_script("""(() => {
      window.previewReturns = 0;
      const animate = Element.prototype.animate;
      Element.prototype.animate = function (...parts) {
        if (this.matches('[data-asset-flight][data-direction=back]')) previewReturns++;
        return animate.call(this,...parts);
      };
    })()""")
    try:
        tab.goto(url, wait_until='domcontentloaded')
        tab.locator('#settings-motion').select_option('full', force=True)
        tab.locator('#search-scope').click()
        field = tab.locator('#search-input')
        field.fill('Texture')
        tab.locator('#library-type').select_option('texture')
        card = tab.locator(f'#grid-area button.card[data-library-path="{path}"]')
        card.focus()
        card.press('p')
        assert tab.locator('#library-preview-close').evaluate('button => document.activeElement === button')
        tab.wait_for_function("!document.getElementById('library-preview-frame').hidden")
        offset = tab.evaluate("""() => {
          const area = document.getElementById('grid-area');
          area.scrollTop = 750;
          return area.scrollTop;
        }""")
        assert offset > 0
        tab.wait_for_function("""p => {
          const source = [...document.querySelectorAll('button.card')].find(card => card.dataset.libraryPath === p);
          return !source || source.getBoundingClientRect().bottom < document.getElementById('grid-area').getBoundingClientRect().top;
        }""", arg=path)
        tab.evaluate("""() => {
          const dialog = document.getElementById('library-preview');
          const observer = new MutationObserver(() => {
            if (dialog.open) return;
            window.previewPixelsDuringClose = !document.getElementById('library-preview-frame').hidden;
            observer.disconnect();
          });
          observer.observe(dialog, {attributes:true,attributeFilter:['open']});
        }""")
        tab.keyboard.press('Escape')
        view = tab.evaluate("""() => ({
            active: document.activeElement.id, offset: document.getElementById('grid-area').scrollTop,
            query: document.getElementById('search-input').value, type: document.getElementById('library-type').value,
            flights: previewReturns, local: document.querySelector('#library-preview').hasAttribute('data-preview-local'),
        })""")
        assert view == dict(active='search-input', offset=offset, query='Texture', type='texture',
                            flights=0, local=True), view
        assert tab.locator('#library-preview').evaluate("""dialog =>
          !CSS.supports('interactivity', 'inert') ||
          (!dialog.open && getComputedStyle(dialog).transitionProperty.includes('opacity') &&
           window.previewPixelsDuringClose === true)"""), 'The old image must remain visible for the brief local fade.'
        tab.wait_for_function("document.getElementById('library-preview-frame').hidden")
        checks.append('Closing an offscreen texture Preview preserves the filtered scroll position and returns focus to search with a local fade, not a substitute hand-off')
    finally:
        tab.close()


def run_texture_impact_checks(context, url, report, checks):
    from playwright.sync_api import expect
    tab = context.new_page()
    errors, pending, launched = [], [], []
    tab.on('pageerror', lambda error: errors.append(str(error)))
    tab.route('**/api/texture_impact', lambda route: pending.append(route))
    tab.route('**/api/open_with', lambda route: (launched.append(route.request.post_data_json),
                                               route.fulfill(json={'ok': True})))
    path = 'Characters/1000/1000001/Texture/T_Equipment'
    users = [f'Characters/1000/100000{n}/Material/MI_User_{n}' for n in range(1, 9)]
    answer = dict(ok=True, path=path, ownership='shared', outcome='complete', importer_count=8, importers=users,
                  scope='Direct imports in the installed package store', reason='Shared by 8 installed packages.',
                  recovery='Check Make private in Assembly.')

    def next_request():
        for _ in range(60):
            if pending:
                break
            tab.wait_for_timeout(50)
        assert len(pending) == 1
        request = pending.pop()
        assert request.request.post_data_json == {'game_rel': path}
        return request

    try:
        tab.set_viewport_size({'width':900, 'height':600})
        tab.goto(url)
        tab.wait_for_function('window.atelierProject?.() && window.AtelierCostumeTextures')
        assert not pending
        tab.evaluate("""path => {
          window.reviewImage = () => {
            const item = {game_rel:path, file_type:'texture', imported:true};
            window.answerImage = textureEditorMenuItem(item).action();
          };
          reviewImage();
        }""", path)
        prompt = tab.locator('#atelier-confirm')
        accept = prompt.locator('#atelier-confirm-ok')
        expect(prompt).to_be_visible(timeout=2500)
        expect(accept).to_be_disabled()
        first = next_request()
        tab.keyboard.press('Escape')
        expect(prompt).to_have_count(0)
        assert not launched
        tab.evaluate('reviewImage()')
        second = next_request()
        second.fulfill(json=answer)
        first.fulfill(json=dict(answer, reason='Old reply'))
        expect(prompt).to_contain_text('8 installed packages')
        expect(prompt).to_contain_text('Make private')
        expect(prompt).not_to_contain_text('Old reply')
        expect(prompt.locator('.ct-users code')).to_have_text(users)
        expect(accept).to_be_in_viewport(ratio=1)
        tab.keyboard.press('Tab')
        expect(prompt.locator('.ct-users')).to_be_focused()
        tab.keyboard.press('End')
        tab.wait_for_function("document.querySelector('#atelier-confirm .modal').getAnimations().length === 0")
        tab.screenshot(path=str(report / 'texture-users-900.png'))
        tab.keyboard.press('Tab')
        expect(accept).to_be_focused()
        assert not launched
        with tab.expect_response('**/api/open_with'):
            tab.keyboard.press('Enter')
        assert len(launched) == 1
        for reply in (dict(answer, path='Other/Texture'), dict(ok=False, error='Reader unavailable')):
            tab.evaluate('reviewImage()')
            next_request().fulfill(json=reply)
            expect(prompt).to_contain_text('Unknown')
            expect(prompt).not_to_contain_text(users[0])
            tab.keyboard.press('Escape')
            assert len(launched) == 1
        assert not errors, errors
        checks.append('Exact texture users precede a direct edit, including cross-costume packages, stale responses, Escape and unknown ownership')
    finally:
        tab.close()


def run_library_workflow_checks(page, context, url, report, checks):
    from playwright.sync_api import expect
    run_texture_impact_checks(context, url, report, checks)
    run_late_thumbnail_focus(context, url, checks)
    run_texture_piece_handoff(context, url, report, checks)
    run_preview_offscreen_return(context, url, checks)
    from library_trail_checks import (run_history, run_focus, run_hover, run_scopes,
                                      run_resume, run_retry, run_keyboard_return)
    for check in (run_history, run_focus, run_hover, run_scopes, run_resume, run_retry, run_keyboard_return):
        check(context, url, report, checks)

    target = context.new_page()
    errors, imports = [], []
    target.on('pageerror', lambda error: errors.append(str(error)))
    target.on('request', lambda request: imports.append(request.url) if '/api/import_' in request.url else None)
    png = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl6mXcAAAAASUVORK5CYII=')
    target.route('**/api/thumb?*', lambda r: r.fulfill(body=png, content_type='image/png'))
    target.route('**/api/texture_png?*', lambda r: r.fulfill(body=png, content_type='image/png'))
    target.route('**/api/prefetch_thumbs', lambda r: r.fulfill(json={'ok': True, 'cached': r.request.post_data_json.get('game_rels', [])}))
    key = 'atelier.libraryView.v1'
    prior = None
    fixtures = [
        {'type': 'folder', 'name': 'Materials', 'rel_path': 'Characters/1015/1015502/Materials'},
        {'type': 'asset', 'name': 'Texture 10', 'file_type': 'texture', 'game_rel': 'Characters/1015/1015502/Textures/T_10', 'imported': True, 'token': 'edited-ten'},
        {'type': 'asset', 'name': 'Texture 2', 'file_type': 'texture', 'game_rel': 'Characters/1015/1015502/Textures/T_2', 'imported': False},
        {'type': 'asset', 'name': 'Red surface', 'file_type': 'material', 'game_rel': 'Characters/1015/1015502/Materials/MI_Red', 'imported': True},
        {'type': 'asset', 'name': 'Body', 'file_type': 'mesh', 'game_rel': 'Characters/1015/1015502/Meshes/Body', 'imported': False},
    ]
    fixtures = [{**item, 'rel_path': item.get('rel_path', item.get('game_rel'))} for item in fixtures]
    def seed(items=fixtures, path='Characters/1015/1015502'):
        target.evaluate("""({items, path}) => {
          if(window.AtelierSearch?.scope()==='everywhere')document.getElementById('search-scope').click();
          nav={path};
          _pathLabels={'Characters/1015':'1015 — Storm','Characters/1015/1015502':'502 — Goddess of Thunder'};
          allItems=items; document.getElementById('search-input').value='';
          AtelierLibraryTools.resetFilters(false); buildGrid(items.map(_makeCard));
        }""", {'items': items, 'path': path})
    def names():
        return target.locator('#grid-area .card-name').all_text_contents()
    try:
        target.goto(url)
        target.wait_for_selector('#grid-area .card')
        prior = target.evaluate('key=>localStorage.getItem(key)', key)
        sort = target.locator('#library-sort')
        sort.select_option('recommended')
        coloured = ['VFX', 'Icons', 'Meshes', 'Characters', 'UI', 'Materials', 'Textures']
        neutral = ['Maps', 'Weapons']

        def priority_items(prefix):
            texture_path = prefix + 'Detail'
            return [{'type': 'folder', 'name': name, 'rel_path': prefix + name}
                    for name in neutral + coloured] + [
                {'type': 'asset', 'name': 'Detail', 'file_type': 'texture',
                 'game_rel': texture_path, 'rel_path': texture_path},
            ]

        for path, other in (('', ['Weapons', 'Maps']), ('Test folder', neutral)):
            prefix = f'{path}/' if path else ''
            seed(priority_items(prefix), path)
            expected = coloured + other + ['Detail']
            assert names() == expected, names()
            target.evaluate("path => updateImportedCard(path, {token: 'priority-check'})", prefix + 'Detail')
            assert names() == expected, names()

        for mode in ('name', 'name-desc', 'type', 'edited'):
            sort.select_option(mode)
            descending = mode == 'name-desc'
            assert names() == sorted(coloured, reverse=descending) + sorted(neutral, reverse=descending) + ['Detail'], names()

        target.route('**/api/browse?*', lambda route: route.fulfill(json=priority_items('')))
        target.reload()
        target.wait_for_selector('#grid-area .card')
        assert sort.input_value() == 'edited'
        assert names() == sorted(coloured) + neutral + ['Detail'], names()
        target.unroute('**/api/browse?*')
        sort.select_option('recommended')
        checks.append('Coloured folders lead every sort, including a saved Edited first view on Home after reload and Recommended after import')

        seed()
        assert target.locator('#library-clear').is_hidden()
        search = target.locator('#search-input')
        search.fill('storm 1015502 t_2')
        assert target.locator('#library-clear').is_visible()
        assert names() == ['Texture 2'], names()
        search.fill('Materials/MI_Red')
        assert names() == ['Red surface'], names()
        target.locator('#library-clear').focus()
        target.keyboard.press('Enter')
        assert search.input_value() == '' and search.evaluate('e=>e===document.activeElement')
        search.fill('')
        assert target.locator('#library-clear').is_hidden()
        target.locator('#library-type').select_option('texture')
        target.locator('#library-status').select_option('unedited')
        assert names() == ['Texture 2']
        assert target.evaluate('_shownTextures().map(i=>i.name)') == ['Texture 2']
        target.locator('#library-status').select_option('edited')
        assert names() == ['Texture 10']
        target.locator('#library-type').select_option('mesh')
        assert target.locator('#empty-state').inner_text().startswith('No matches')
        target.locator('#library-clear').focus()
        target.keyboard.press('Enter')
        assert len(names()) == 5
        assert target.locator('#library-clear').is_hidden()
        assert target.locator('#library-type').input_value() == 'all'
        assert target.locator('#library-status').input_value() == 'all'
        assert target.locator('#library-type').evaluate('e=>e===document.activeElement')
        checks.append('Library search matches combined names, IDs and paths; type/status filters and Edit All share the visible texture set')

        target.locator('#library-sort').select_option('name')
        assert names() == ['Materials', 'Body', 'Red surface', 'Texture 2', 'Texture 10'], names()
        target.locator('#library-sort').select_option('name-desc')
        assert names()[-2:] == ['Red surface', 'Body']
        target.locator('#library-size').select_option('196')
        assert target.locator('#grid-area .card').first.bounding_box()['width'] == 196
        target.reload(); target.wait_for_selector('#grid-area .card')
        assert target.locator('#library-size').input_value() == '196'
        assert target.locator('#library-sort').input_value() == 'name-desc'
        seed()
        toolbar = target.locator('.library-controls')
        field_widths = 'fields => fields.map(field => field.offsetWidth)'
        widths = toolbar.locator('select').evaluate_all(field_widths)
        target.locator('#library-type').select_option('material')
        target.locator('#library-status').select_option('edited')
        active_widths = toolbar.locator('select').evaluate_all(field_widths)
        # Under field-sizing: content, pills hug the selected option label; verify they stay bounded and Sort/Size never shift.
        assert active_widths[2:] == widths[2:], (widths, active_widths)
        assert all(48 <= w <= 220 for w in active_widths), active_widths
        assert target.locator('#library-clear').is_visible() and target.locator('#bulk-material-open').is_visible()
        for theme in ('light', 'dark'):
            target.locator('#settings-theme').select_option(theme, force=True)
            target.set_viewport_size({'width': 1024, 'height': 768})
            assert target.evaluate('document.documentElement.scrollWidth<=innerWidth')
            for tray_width in (260, 500):
                target.evaluate("width => document.getElementById('sidebar').style.width = width + 'px'", tray_width)
                layout = toolbar.evaluate("""bar => {
                  const box = bar.getBoundingClientRect();
                  const [type, status, sort, size] = [...bar.querySelectorAll('select')].map(field => field.getBoundingClientRect());
                  const view = bar.querySelector('.library-view-group');
                  return {fits: [...bar.querySelectorAll('select, button:not([hidden])')].every(field => {
                            const rect = field.getBoundingClientRect();
                            return rect.left >= box.left && rect.right <= box.right + 1;
                          }), aligned: type.top === status.top && sort.top === size.top &&
                                       [status, sort, size].every(rect => rect.height === type.height),
                          stacked: sort.top > type.top,
                          divider: getComputedStyle(view, '::before').content !== 'none'};
                }""")
                assert layout == {'fits': True, 'aligned': True, 'stacked': tray_width == 500,
                                  'divider': tray_width == 260}, (theme, tray_width, layout)
                if tray_width == 260:
                    target.screenshot(path=str(report / f'library-workflow-{theme}.png'), animations='disabled')
        target.evaluate("document.getElementById('sidebar').style.width = ''")
        target.set_viewport_size({'width': 540, 'height': 768})
        narrow_search = search.bounding_box()
        assert narrow_search['width'] >= 100, narrow_search
        assert target.locator('#search-scope').is_visible()
        assert narrow_search['x'] + narrow_search['width'] <= target.locator('#search-scope').bounding_box()['x']
        menu = target.locator('#menu-btn').bounding_box()
        assert menu['x'] + menu['width'] <= 540
        assert target.locator('#sel-count-value').evaluate("""count => {
          AtelierPolish.count(count, 10);
          const [first, second] = count.querySelectorAll('.rolling-digit');
          const gap = second.getBoundingClientRect().left - first.getBoundingClientRect().right;
          updateInstallBtn();
          return Math.abs(gap) < .5 && getComputedStyle(count).overflow === 'hidden';
        }""")
        checks.append('Library dropdowns keep their widths and alignment in both themes, the toolbar wraps beside a wide Mod tray, and narrow search and tray counts remain readable')

        seed()
        target.locator('#library-sort').select_option('name')
        target.locator('#library-size').select_option('156')
        target.set_viewport_size({'width': 1400, 'height': 900})
        cards = target.locator('#grid-area button.card')
        context.grant_permissions(['clipboard-read', 'clipboard-write'], origin=url)
        copy_menu = target.locator('#ctx-menu').get_by_role('button', name='Copy path', exact=True)
        copy_path = target.get_by_role('button', name='Copy asset path', exact=True)
        copy_object = target.get_by_role('button', name='Copy object path', exact=True)
        plugin_path = 'Marvel/Plugins/MarvelGAS/Content/UI/Textures/T_Icon.uasset'
        game_path = 'Marvel/Content/Marvel/Characters/1015/1015502/Textures/T_2.uasset'
        seed([fixtures[0], {**fixtures[1], 'asset_path': plugin_path},
              {**fixtures[2], 'asset_path': game_path}])
        cards.filter(has_text='Texture 10').click(button='right')
        copy_menu.click()
        assert copy_path.count() == 1
        copy_path.click()
        target.get_by_text('Asset path copied.', exact=True).wait_for()
        assert target.evaluate('navigator.clipboard.readText()') == plugin_path
        cards.filter(has_text='Texture 10').click(button='right')
        copy_menu.click()
        copy_object.click(timeout=3000)
        assert target.evaluate('navigator.clipboard.readText()') == '/MarvelGAS/UI/Textures/T_Icon.T_Icon'

        target.evaluate("Object.defineProperty(navigator, 'clipboard', {configurable:true, value:undefined})")
        cards.filter(has=target.get_by_text('Texture 2', exact=True)).click(button='right')
        copy_menu.click()
        copy_path.click()
        target.evaluate('delete navigator.clipboard')
        assert target.evaluate('navigator.clipboard.readText()') == game_path

        effect = 'VFX/Particles/NS_BodyStar_01'
        seed([fixtures[0], fixtures[4],
              {'type': 'asset', 'name': 'Body stars', 'file_type': 'vfx', 'game_rel': effect,
               'asset_path': f'Marvel/Content/Marvel/{effect}.uasset'},
              {**fixtures[1], 'asset_path': 'Marvel/Content/Marvel_LQ/UI/Textures/T_Icon.uasset'},
              {**fixtures[2], 'asset_path': 'Engine/Content/EngineSky/T_Stars.uasset'}])
        vfx_card = cards.filter(has_text='Body stars')
        vfx_card.focus()
        target.keyboard.press('Shift+F10')
        copy_menu.press('ArrowRight')
        target.evaluate("Object.defineProperty(navigator, 'clipboard', {configurable:true, value:undefined})")
        copy_object.click()
        target.evaluate('delete navigator.clipboard')
        target.get_by_text('Object path copied.', exact=True).last.wait_for()
        assert target.evaluate('navigator.clipboard.readText()') == f'/Game/Marvel/{effect}.NS_BodyStar_01'
        assert vfx_card.evaluate('card => card === document.activeElement')

        for name, expected in (('Texture 10', '/Game/Marvel_LQ/UI/Textures/T_Icon.T_Icon'),
                               ('Texture 2', '/Engine/EngineSky/T_Stars.T_Stars')):
            cards.filter(has=target.get_by_text(name, exact=True)).click(button='right')
            copy_menu.click()
            copy_object.click()
            assert target.evaluate('navigator.clipboard.readText()') == expected

        cards.filter(has_text='Materials').click(button='right')
        assert copy_menu.count() == copy_path.count() == copy_object.count() == 0
        target.keyboard.press('Escape')
        cards.filter(has=target.get_by_text('Body', exact=True)).click(button='right')
        assert copy_menu.count() == copy_object.count() == 0
        target.keyboard.press('Escape')
        checks.append('Library copies mounted filenames and Unreal object paths with either clipboard method, including Niagara, Marvel_LQ, Engine and plugin assets')

        seed()
        cards.first.focus(); target.keyboard.press('ArrowRight')
        assert cards.nth(1).evaluate('el=>el===document.activeElement')
        target.keyboard.press('End')
        assert cards.last.evaluate('el=>el===document.activeElement')
        target.keyboard.press('Home')
        assert cards.first.evaluate('el=>el===document.activeElement')
        assert target.locator('#grid-area .card[tabindex="0"]').count() == 1
        texture = cards.filter(has=target.locator('.card-name', has_text='Texture 2'))
        # Retry disappears on activation. A late decode must not reclaim focus
        # after the user has moved from the safe exit to a texture control.
        held = []
        def delay_retry(route):
            if '_t' in parse_qs(urlsplit(route.request.url).query):
                held.append(route)
            else:
                route.fulfill(status=404, body='Missing')
        target.route('**/api/texture_png?*', delay_retry, times=2)
        texture.focus(); target.keyboard.press('Space')
        target.wait_for_selector('#library-preview[open]')
        assert target.locator('#library-preview-title').inner_text() == 'Texture 2'
        assert 'game_rel=Characters' in target.locator('#library-preview img').get_attribute('src')
        retry = target.locator('#library-preview-retry')
        retry.wait_for()
        with target.expect_request(lambda r: '/api/texture_png?' in r.url and '&_t=' in r.url):
            retry.press('Enter')
        try:
            assert target.locator('#library-preview-close').evaluate('el => el.matches(":focus-visible")')
            target.keyboard.press('Tab')
            channels = target.locator('#library-preview-channels > summary')
            assert channels.evaluate('el => el.matches(":focus-visible")')
        finally:
            held.pop().fulfill(body=png, content_type='image/png')
        target.locator('#library-preview-edited img').wait_for()
        assert channels.evaluate('el => el.matches(":focus-visible")')
        checks.append('Retry keeps keyboard focus in the preview and a late response respects the next focus move')
        target.wait_for_function('document.querySelector("#library-preview img").naturalWidth > 0')
        preview = target.locator('#library-preview')
        preview.evaluate('dialog => Promise.allSettled(dialog.getAnimations().map(animation => animation.finished))')
        box = preview.bounding_box()
        assert abs(box['x'] + box['width'] / 2 - 700) < 2, box
        assert abs(box['y'] + box['height'] / 2 - 450) < 2, box
        target.keyboard.press('Control+f')
        assert not search.evaluate('el=>el===document.activeElement'), 'Search must not steal dialog focus'
        target.keyboard.press('Escape')
        preview.wait_for(state='hidden')
        assert texture.evaluate('el=>el===document.activeElement')
        target.keyboard.press('Space')
        target.wait_for_selector('#library-preview[open]')
        assert texture.get_attribute('data-preview-active') == ''
        seed()  # the virtual grid rebuilt while the dialog's original opener was covered
        target.keyboard.press('Escape')
        preview.wait_for(state='hidden')
        target.wait_for_function("document.activeElement?.dataset.libraryKind === 'texture' && document.activeElement.textContent.includes('Texture 2')")
        target.evaluate("window.AtelierViewport={openMesh:(...args)=>window.previewArgs=args}")
        body = cards.filter(has=target.locator('.card-name', has_text='Body'))
        body.focus(); target.keyboard.press('p')
        assert target.evaluate('previewArgs[0]') == 'Characters/1015/1015502/Meshes/Body'
        assert not imports, imports
        checks.append('Arrow/Home/End navigation uses one active card; Space previews textures without importing, P opens mesh preview, Escape restores focus')

        texture_path = fixtures[2]['game_rel']
        launches = []
        def import_texture(route):
            body = route.request.post_data_json
            assert body['game_rel'] == texture_path
            route.fulfill(json={'ok':True, 'imported':{'game_rel':texture_path, 'token':'texture-2',
                          'name':'Texture 2', 'file_type':'texture', 'selected':True}})
        def open_image(route):
            launches.append(route.request.post_data_json['game_rel'])
            route.fulfill(json={'ok':True})
        target.route('**/api/import_texture', import_texture)
        target.route('**/api/open_with', open_image)
        target.route('**/api/preview?*', lambda r: r.fulfill(body=png, content_type='image/png'))
        texture.click()
        target.wait_for_function('_editsInFlight.size===0 && !!document.querySelector(".card.imported[data-library-path$=T_2]")')
        assert not launches and preview.is_hidden()
        texture.click()
        target.wait_for_selector('#library-preview[open]')
        assert '/api/preview?' in target.locator('#library-preview img').get_attribute('src') and not launches
        channels.press('Enter')
        expect(preview.get_by_role('group', name='Texture channels')).to_be_visible()
        target.keyboard.press('Escape')
        expect(channels).to_be_focused()
        target.keyboard.press('Escape')
        preview.wait_for(state='hidden')
        menu = target.get_by_role('button', name='Open in default image app')
        for item in (texture, target.locator('#sidebar-list .sb-item[data-token="texture-2"]')):
            item.click(button='right')
            with target.expect_response('**/api/open_with'):
                menu.click()
                target.locator('#atelier-confirm-ok').click()
        assert launches == [texture_path,texture_path] and len(imports) == 1
        assert not target.locator('#toggle-import-open').count()
        # Settings → Image editor names the item after the chosen program, as text, never markup.
        target.evaluate("_imageEditorName = 'Paint <b>Thing</b>'")
        for item in (texture, target.locator('#sidebar-list .sb-item[data-token="texture-2"]')):
            item.click(button='right')
            named = target.locator('#ctx-menu .ctx-item', has_text='Open in Paint <b>Thing</b>')
            assert not target.locator('#ctx-menu b').count() and not menu.count()
            with target.expect_response('**/api/open_with'):
                named.click()
                target.locator('#atelier-confirm-ok').click()
        target.evaluate("_imageEditorName = ''")
        assert launches == [texture_path] * 4 and len(imports) == 1
        checks.append('The texture menu names the image editor chosen in Settings and opens the texture with it')
        checks.append('Texture clicks import or preview inside Atelier. Only the Library or Mod tray context menu opens the system image app')

        explorer_path = 'Characters/1015/1015502/Textures/T_Explorer'
        target.evaluate("""path => {
          allItems.push({type:'asset', name:'Explorer texture', file_type:'texture', game_rel:path, rel_path:path});
          buildGrid(allItems.map(_makeCard));
        }""", explorer_path)
        revealed = []

        def prepare_for_explorer(route):
            assert route.request.post_data_json['game_rel'] == explorer_path
            route.fulfill(json={'ok': True, 'imported': {'game_rel': explorer_path, 'token': 'explorer',
                          'name': 'Explorer texture', 'file_type': 'texture', 'selected': True}})

        def reveal_texture(route):
            revealed.append(route.request.post_data_json['game_rel'])
            assert len(imports) == 2
            route.fulfill(json={'ok': True})

        target.route('**/api/import_texture', prepare_for_explorer)
        target.route('**/api/open_explorer', reveal_texture)
        for item in (cards.filter(has_text='Explorer texture'), target.locator('.sb-item[data-token="explorer"]')):
            item.click(button='right')
            with target.expect_response('**/api/open_explorer'):
                target.get_by_role('button', name='Open in Explorer').click()
        assert revealed == [explorer_path, explorer_path]
        checks.append('Explorer prepares a project texture on first use and reveals the same asset from the Mod tray without reimporting')

        # Navigation must retain actual keyboard focus across async folder requests.
        target.route('**/api/browse?*', lambda r: r.fulfill(json=fixtures))
        seed()
        target.evaluate('renderGrid()')
        target.evaluate('AtelierViewport.open = id => window.inspectedCostume = id')
        target.locator('#library-hero').get_by_role('button', name='Inspect in 3D').click()
        assert target.evaluate('inspectedCostume') == '1015502'
        cards.first.focus(); target.keyboard.press('Enter')
        target.wait_for_function("nav.path.endsWith('/Materials') && _gridStatus === 'ready'")
        assert cards.first.evaluate('el=>el===document.activeElement')
        target.keyboard.press('Backspace')
        target.wait_for_function("nav.path === 'Characters/1015/1015502' && _gridStatus === 'ready'")
        assert cards.first.evaluate('el=>el===document.activeElement')
        target.unroute('**/api/browse?*')

        # A pending/failed request cannot expose the previous folder when filters change.
        target.evaluate("""() => {
          window.librarySavedApi = api;
          api = (path, options) => path.startsWith('/api/browse?')
            ? new Promise(resolve => window.finishLibraryBrowse = resolve) : librarySavedApi(path, options);
          pushNav({path:'Missing'});
        }""")
        target.locator('#library-type').select_option('texture')
        search.fill('Texture')
        assert cards.count() == 0
        assert target.locator('#library-count').inner_text() == 'Loading…'
        assert target.locator('#grid-area .library-loading[role=status]').inner_text() == 'Loading assets…'
        target.evaluate("finishLibraryBrowse({error:'Folder unavailable'})")
        target.wait_for_function("_gridStatus === 'error'")
        target.locator('#library-status').select_option('edited')
        assert cards.count() == 0
        failure = target.locator('#empty-state')
        assert failure.get_by_role('alert').inner_text() == 'Folder unavailable'
        assert failure.get_by_role('button', name='Try again', exact=True).is_enabled()
        target.evaluate('api = librarySavedApi')
        checks.append('Folder entry and parent navigation preserve keyboard focus; loading/error filters cannot resurrect stale cards')

        path = 'Large folder'
        large = [dict(type='asset', name=f'Texture {i:04}', file_type='texture',
                      rel_path=f'{path}/T_{i:04}', game_rel=f'{path}/T_{i:04}')
                 for i in range(600)]
        thumbnail_requests = set()
        target.evaluate("""() => {
          window.thumbViewportRequests = [];
          const priorApi = api;
          api = (path, opts) => {
            if (path === '/api/prefetch_thumbs') {
              const body = JSON.parse(opts.body);
              if (body.viewport) thumbViewportRequests.push(body);
            }
            return priorApi(path, opts);
          };
        }""")

        def track_thumbnails(request):
            parts = urlsplit(request.url)
            if parts.path == '/api/thumb':
                game_rel = parse_qs(parts.query).get('game_rel', [''])[0]
                if game_rel.startswith(path + '/'):
                    thumbnail_requests.add(game_rel)

        target.on('request', track_thumbnails)
        target.route('**/api/browse?*', lambda r: r.fulfill(json=large if
                     parse_qs(urlsplit(r.request.url).query).get('path') == [path] else fixtures))
        target.locator('#library-sort').select_option('name')
        target.evaluate('path => pushNav({path})', path)
        grid = target.locator('#grid-area')
        last = cards.filter(has_text='Texture 0599')
        mounted = cards.count()
        assert 0 < mounted < 100, mounted
        assert 0 < len(thumbnail_requests) < 100, len(thumbnail_requests)
        assert target.evaluate('_shownTextures().length') == 600
        first_view = target.evaluate('thumbViewportRequests.find(view => view.game_rels.length)')
        assert first_view and len(first_view['game_rels']) < 100
        cards.first.focus()
        target.keyboard.press('End')
        assert last.evaluate('card => document.activeElement === card')
        end_offset = grid.evaluate('element => element.scrollTop')
        assert end_offset > 1000
        assert cards.count() < 100
        target.wait_for_function("thumbViewportRequests.some(view => view.game_rels.some(gr => gr.endsWith('T_0599')))")
        last_view = target.evaluate("thumbViewportRequests.find(view => view.game_rels.some(gr => gr.endsWith('T_0599')))")
        assert first_view['viewport'] == last_view['viewport']
        assert first_view['generation'] < last_view['generation']
        assert not set(first_view['game_rels']) & set(last_view['game_rels'])
        assert len(last_view['game_rels']) < 100
        target.keyboard.press('Space')
        assert target.locator('#library-preview-title').inner_text() == 'Texture 0599'
        target.keyboard.press('Escape')
        target.wait_for_function('document.activeElement?.dataset.libraryPath?.endsWith("T_0599")')
        held_browse = []
        another_browse = '**/api/browse?path=Another%20folder'
        target.route(another_browse, lambda route: held_browse.append(route))
        with target.expect_request(another_browse):
            target.evaluate("() => { void pushNav({path: 'Another folder'}); }")
        assert target.locator('#library-count').inner_text() == 'Loading…'
        assert last.count() == 1 and last.evaluate('card => document.activeElement === card')
        held_browse.pop().fulfill(json=fixtures)
        target.wait_for_function("nav.path === 'Another folder' && _gridStatus === 'ready'")
        target.wait_for_function("""last => thumbViewportRequests.some(view =>
          view.viewport === last.viewport && view.generation > last.generation && !view.game_rels.length)""",
          arg=last_view)
        checks.append('Library sends latest visible thumbnail ranges in tab order and retires queued work on leaving the folder')
        target.unroute(another_browse)
        # Drive Chromium's mouse press and release, not the arrow handlers directly.
        cdp = context.new_cdp_session(target)

        def side_click(button):
            area = grid.bounding_box()
            point = {'x': area['x'] + area['width'] / 2, 'y': area['y'] + area['height'] / 2}
            for kind, buttons in (('mousePressed', 8 if button == 'back' else 16), ('mouseReleased', 0)):
                cdp.send('Input.dispatchMouseEvent', dict(point, type=kind, button=button,
                                                         buttons=buttons, clickCount=1))

        try:
            target.evaluate("""() => {
              const modal = document.createElement('dialog');
              modal.id = 'mouse-history-test-modal';
              document.body.append(modal);
              modal.showModal();
            }""")
            side_click('back')
            assert target.evaluate("nav.path") == 'Another folder'
            target.locator('#mouse-history-test-modal').evaluate('modal => modal.remove()')
            side_click('back')
            target.wait_for_function("nav.path === 'Large folder' && _gridStatus === 'ready'", timeout=3000)
            assert last.evaluate('card => document.activeElement === card')
            assert abs(grid.evaluate('element => element.scrollTop') - end_offset) < 2
            side_click('forward')
            target.wait_for_function("nav.path === 'Another folder' && _gridStatus === 'ready'", timeout=3000)
            side_click('forward')
            assert target.evaluate("nav.path") == 'Another folder'
            target.evaluate("document.body.dataset.page = 'workspace'")
            side_click('back')
            assert target.evaluate("nav.path") == 'Another folder'
            target.evaluate("document.body.dataset.page = 'library'")
        finally:
            cdp.detach()
        checks.append('Mouse side buttons follow Library history and restore focus and scroll, without navigating in a modal or Workspace')
        target.locator('#btn-back').click()
        target.wait_for_function("nav.path === 'Large folder' && _gridStatus === 'ready'")
        assert last.evaluate('card => document.activeElement === card')
        assert abs(grid.evaluate('element => element.scrollTop') - end_offset) < 2
        target.keyboard.press('ArrowUp')
        assert target.evaluate('document.activeElement?.dataset.libraryPath?.startsWith("Large folder/T_05")')
        assert not last.evaluate('card => document.activeElement === card')
        target.keyboard.press('Home')
        assert cards.first.evaluate('card => card === document.activeElement && card.textContent.includes("0000")')
        grid.evaluate('element => { element.scrollTop = element.scrollHeight / 2; }')
        middle = cards.filter(has_text='Texture 0300')
        middle.wait_for()
        target.locator('#library-size').select_option('196')
        target.wait_for_function("document.querySelector('#grid-area .card').offsetWidth === 196")
        assert cards.count() < 100
        assert grid.evaluate('element => element.scrollTop / element.scrollHeight') > .4

        target.evaluate("pushNav({path: 'Another folder'})")
        target.route('**/api/search?*', lambda r: r.fulfill(json={
            'heroes': [], 'skins': [], 'folders': [], 'totals': {'assets': 1},
            'assets': [dict(name='Texture 0599', type='texture', game_rel=large[-1]['game_rel'], parent=path)],
        }))
        if target.locator('#search-scope').inner_text() != 'Everywhere':
            target.locator('#search-scope').click()
        search.fill('0599')
        target.wait_for_selector('#search-results .search-result')
        search.press('ArrowDown')
        search.press('Enter')
        target.wait_for_function('document.activeElement?.dataset.libraryPath?.endsWith("T_0599")')
        assert last.evaluate('card => card.getBoundingClientRect().bottom <= card.closest("#grid-area").getBoundingClientRect().bottom + 1')
        checks.append(f'Large Library mounted {mounted} of 600 cards initially and preserved full bulk targets, keyboard focus and scroll')
        fallback_dir = 'UI/Textures/Show/Nameplate'
        fallback_path = fallback_dir + '/img_nameplate_31047005.uasset'
        atlas_dir = 'UI/SpineAnimation/1047/1047005/Textures'
        atlas_path = atlas_dir + '/img_animspine_1047005_vx.uasset'
        fallback = dict(type='asset', name='img_nameplate_31047005.uasset', file_type='texture',
                        display_name='Immortal Jeff', game_rel=fallback_path, rel_path=fallback_path,
                        asset_kind_label='Animated nameplate / static fallback',
                        nameplate_role='static_fallback', has_animated_atlas=True)
        atlas_texture = dict(type='asset', name='img_animspine_1047005_vx.uasset', file_type='texture',
                             game_rel=atlas_path, rel_path=atlas_path)
        static_path = fallback_dir + '/img_nameplate_30000001.uasset'
        static_plate = dict(type='asset', name='img_nameplate_30000001.uasset', file_type='texture',
                            game_rel=static_path, rel_path=static_path)
        delayed_lookup = []
        def nameplate_browse(route):
            path = parse_qs(urlsplit(route.request.url).query).get('path', [''])[0]
            route.fulfill(json=[fallback, static_plate] if path == fallback_dir else [atlas_texture])
        def nameplate_link(route):
            assert parse_qs(urlsplit(route.request.url).query)['game_rel'] == [fallback_path]
            if not delayed_lookup:
                delayed_lookup.append(route)
            else:
                route.fulfill(json={'textures': [atlas_path]})
        imports_before_nameplate = list(imports)
        target.route('**/api/browse?*', nameplate_browse)
        target.route('**/api/nameplates/animated_textures?*', nameplate_link)
        target.evaluate('path => pushNav({path})', fallback_dir)
        target.locator(f'#grid-area .card[data-library-path="{fallback_path}"]').focus()
        assert target.locator('#library-specimen-nameplate-note').is_visible()
        assert 'static fallback' in target.locator(f'#grid-area .card[data-library-path="{fallback_path}"]').get_attribute('aria-description')
        target.locator('#library-specimen-animated').focus()
        with target.expect_request('**/api/nameplates/animated_textures?*'):
            target.keyboard.press('Enter')
        target.wait_for_function("document.querySelector('#library-specimen-animated').disabled")
        static_card = target.locator(f'#grid-area .card[data-library-path="{static_path}"]')
        static_card.focus()
        assert delayed_lookup
        delayed_lookup[0].fulfill(json={'textures': [atlas_path]})
        target.wait_for_function("!document.querySelector('#library-specimen-animated').disabled")
        assert target.evaluate('document.activeElement?.dataset.libraryPath') == static_path
        assert static_path in target.locator('#library-specimen-path').inner_text()
        assert target.evaluate('nav.path') == fallback_dir
        checks.append('A delayed atlas result leaves the current Library path, specimen and focus unchanged')

        target.locator(f'#grid-area .card[data-library-path="{fallback_path}"]').focus()
        target.locator('#library-specimen-animated').focus()
        with target.expect_request('**/api/nameplates/animated_textures?*'):
            target.keyboard.press('Enter')
        target.wait_for_function('path => document.activeElement?.dataset.libraryPath === path', arg=atlas_path)
        assert target.locator('#library-specimen-nameplate-note').is_hidden()
        assert target.locator('#library-specimen-animated').is_hidden()
        assert imports == imports_before_nameplate, imports
        checks.append('Animated nameplate fallback is disclosed and its atlas texture revealed by keyboard without importing')


        costume = 'Characters/1028/1028500'
        shared = 'Characters/Common/Textures/T_Common_Body_D_1028'
        local = costume + '/Textures/T_1028500_Head_D'
        folder = 'Characters/Common/Textures'
        cube = 'Environment/Common/LightingRes/X20_Hdri/Circus_Maximus'
        summon = costume + '/Weapons/Summon/Meshes/T_Summon_D'

        def costume_browse(route):
            path = parse_qs(urlsplit(route.request.url).query).get('path', [''])[0]
            route.fulfill(json=[dict(type='asset', name='T_Common_Body_D_1028.uasset',
                                     file_type='texture', game_rel=shared, rel_path=shared)]
                          if path == folder else [])

        def used_textures(route):
            assert parse_qs(urlsplit(route.request.url).query)['skin_id'] == ['1028500']
            issue = dict(path='Meshes/SK_Unreadable', code='mesh_layout', reason='Slots could not be read.',
                         recovery='Review this mesh in Model Studio.')
            route.fulfill(json={'ok': True, 'partial': True, 'issues': [issue], 'textures': [
                {'path': shared, 'group': 'Body', 'roles': ['Base colour'], 'materials': ['MI_1028500_Body'], 'shared': True},
                {'path': local, 'group': 'Head', 'roles': ['Base colour'], 'materials': ['MI_1028500_Head'], 'shared': False},
                {'path': cube, 'group': 'Equipment', 'roles': ['CubeMap'], 'materials': ['MI_Reflections'], 'shared': True, 'library_link': False},
                {'path': summon, 'group': 'Ability equipment', 'roles': ['Base colour'], 'materials': ['MI_Summon'], 'shared': False, 'library_link': True},
            ]})

        target.route('**/api/browse?*', costume_browse)
        target.route('**/api/costume_textures?*', used_textures)
        target.evaluate('path => pushNav({path})', costume)
        trigger = target.locator('#library-costume-textures')
        trigger.click()
        dialog = target.get_by_role('dialog', name='Textures used by this costume', exact=True)
        head = dialog.get_by_role('heading', name='Head', exact=True)
        head.wait_for()
        problems = dialog.locator('.coverage-issues')
        problems.locator('summary').click()
        assert 'Review this mesh in Model Studio.' in problems.inner_text()
        assert 'Meshes/SK_Unreadable' in problems.inner_text()
        problems.locator('summary').click()
        dialog.get_by_role('heading', name='Ability equipment', exact=True).wait_for()
        dialog.get_by_text('Not editable in Atelier', exact=True).wait_for()
        assert not dialog.get_by_role('button', name='Open Circus_Maximus in Library, shared texture').count()
        target.evaluate("""() => Object.defineProperty(navigator, 'clipboard', {configurable: true,
            value: {writeText: async value => {window.copiedCostumePath = value}}})""")
        dialog.get_by_role('button', name='Copy path for Circus_Maximus').click()
        target.wait_for_function('p => window.copiedCostumePath === p', arg='Marvel/Content/Marvel/' + cube + '.uasset')
        assert dialog.is_visible()
        dialog.get_by_role('checkbox', name='Shared only').check()
        assert head.is_hidden()
        dialog.get_by_role('searchbox').fill('specular')
        dialog.get_by_text('No textures match those filters.').wait_for()
        target.keyboard.press('Escape')
        dialog.wait_for(state='hidden')
        target.wait_for_function("document.activeElement?.id === 'library-costume-textures'")
        trigger.click()
        dialog.get_by_role('button', name='Open T_Common_Body_D_1028 in Library, shared texture').press('Enter')
        target.wait_for_function('path => document.activeElement?.dataset.libraryPath === path', arg=shared)
        assert target.evaluate('nav.path') == folder
        target.get_by_text('Shared map used by Body', exact=False).wait_for()
        assert imports == imports_before_nameplate
        checks.append('Used textures opens from the costume folder, filters shared maps, and focuses the exact Library card without importing')

        former = 'T_1028500_Body_D'
        def moved_textures(route):
            requested = parse_qs(urlsplit(route.request.url).query).get('folder')
            textures = [{'previous': costume + '/Textures/' + former, 'path': shared}] if requested == [costume + '/Textures'] else []
            route.fulfill(json={'ok': True, 'textures': textures})

        target.route('**/api/moved_textures?*', moved_textures)
        target.evaluate('path => pushNav({path})', costume + '/Textures')
        link = target.locator('#library-moved-textures').get_by_role('button', name=former, exact=True)
        link.wait_for(timeout=5000)
        assert shared in link.get_attribute('title')
        assert link.locator('.texture-link-icon svg').is_visible()
        assert not target.locator('#grid-area .card').count()
        link.press('Enter')
        target.wait_for_function('path => document.activeElement?.dataset.libraryPath === path', arg=shared)
        assert target.locator('#library-moved-textures').is_hidden()
        assert target.locator('#grid-area .card:focus .texture-link-icon svg').is_visible()
        assert imports == imports_before_nameplate
        checks.append('Former costume texture names reveal the exact shared card without entering Edit all or importing')

        assert not errors, errors
    finally:
        if not target.is_closed():
            if urlsplit(target.url).netloc == urlsplit(url).netloc:
                target.evaluate('args=>args.raw===null?localStorage.removeItem(args.key):localStorage.setItem(args.key,args.raw)', {'key': key, 'raw': prior})
            target.close()
