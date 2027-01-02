# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Real keyboard, pointer and resize checks for Library return paths; no game assets."""
import re
from contextlib import contextmanager
import json
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect


@contextmanager
def isolated_home_history(page):
    """Home and Find supply different synthetic edits for the same project names."""
    keys = [f'atelier.{kind}.Smoke {project}.v1' for kind in ('continue', 'roster', 'editors')
            for project in ('A', 'B')] + ['atelier.homeHeroesOpen']
    previous = page.evaluate("""keys => {
        const saved = Object.fromEntries(keys.map(k => [k, localStorage.getItem(k)]));
        for (const key of keys) localStorage.removeItem(key);
        localStorage.setItem('atelier.homeHeroesOpen', '1');
        return saved;
    }""", keys)
    try:
        yield
    finally:
        page.evaluate("""entries => { for (const [key,value] of Object.entries(entries))
            value === null ? localStorage.removeItem(key) : localStorage.setItem(key,value); }""", previous)


@contextmanager
def _library(context, url):
    tab = context.new_page()
    errors = []
    tab.on('pageerror', lambda error: errors.append(error.stack or str(error)))
    tab.set_default_timeout(5000)
    tab.route('**/api/catalogue/library', lambda r: r.fulfill(json={'heroes': [
        {'name': 'Orchid', 'path': 'Characters/1001', 'skins': [
            {'name': 'Midnight', 'path': 'Characters/1001/1001001'},
            {'name': 'Embers', 'path': 'Characters/1001/1001002'},
        ]}]}))
    tab.route('**/api/search?*', lambda r: r.fulfill(json={
        'folders': [{'name': 'Elsewhere', 'path': 'Elsewhere'}], 'totals': {'folders': 1},
    }))
    records = {}
    def browse(route):
        current = parse_qs(urlsplit(route.request.url).query).get('path', [''])[0]
        route.fulfill(json=records.get(current, [{'type': 'folder', 'name': 'Models', 'rel_path': 'Models'}]))

    tab.route('**/api/browse?*', browse)
    try:
        tab.goto(url)
        tab.wait_for_selector('#grid-area .card')
        saved = tab.evaluate("""() => Object.fromEntries(
            ['atelier.libraryView.v1','atelier.homeHeroesOpen','atelier.motion','atelier.theme'].map(k => [k,localStorage.getItem(k)]))""")
        tab.locator('#settings-motion').select_option('off', force=True)
        tab.locator('#library-size').select_option('156')
        tab.locator('#library-sort').select_option('recommended')
        yield tab, records
        assert not errors, errors
    finally:
        if 'saved' in locals():
            tab.evaluate("""entries => {for(const [k,v] of Object.entries(entries))
                v===null ? localStorage.removeItem(k) : localStorage.setItem(k,v);}""", saved)
        tab.close()


def _row(folder, number, name='Orchid'):
    path = f'{folder}/MI_{number:03}'
    return {'name': f'{name} {number:03}', 'game_rel': path, 'rel_path': path,
            'type': 'asset', 'file_type': 'material', 'imported': False}


def _visit(tab, path):
    tab.evaluate("path => pushNav({path})", path)
    tab.wait_for_function("_gridStatus === 'ready'")


def _history(tab, path, forward=False):
    tab.keyboard.press('Alt+ArrowRight' if forward else 'Alt+ArrowLeft')
    tab.wait_for_function("path => _gridStatus === 'ready' && _gridRenderedPath === path", arg=path)


def _picture(tab):
    return tab.evaluate("""() => {
        const area = document.getElementById('grid-area'), focus = document.activeElement;
        const card = focus.getBoundingClientRect(), clip = area.getBoundingClientRect();
        const style = getComputedStyle(focus), pane = document.getElementById('explorer').getBoundingClientRect();
        return {path: focus.dataset.libraryPath, offset: area.scrollTop, top: card.top - clip.top,
                visible: card.width>0 && card.height>0 && card.top >= Math.max(0,pane.top,clip.top) - 1 &&
                    card.bottom <= Math.min(innerHeight,pane.bottom,clip.bottom) + 1 &&
                    card.left >= Math.max(0,pane.left,clip.left) - 1 && card.right <= Math.min(innerWidth,pane.right,clip.right) + 1,
                windowed:!!area.querySelector('.library-window'),
                ring: parseFloat(style.outlineWidth)>0 && style.outlineStyle!=='none',
                query: document.getElementById('search-input').value, scope: AtelierSearch.scope(),
                fields: ['type','status','sort'].map(id => document.getElementById('library-'+id).value),
                roving: area.querySelectorAll('button.card[tabindex="0"]').length};
    }""")


def _assert_picture(view, key):
    assert view.get('path') == key and view['visible'] and view['ring'] and view['roving'] == 1, view


def run_history(context, url, report, checks):
    with _library(context, url) as (tab, records):
        records['Lighting'] = [_row('Lighting', i, 'Midnight' if i % 3 == 2 else 'Day') for i in range(78)]
        _visit(tab, 'Lighting')
        field, scope = tab.locator('#search-input'), tab.locator('#search-scope')
        scope.click()
        field.fill('Midnight')
        tab.locator('#library-type').select_option('material')
        tab.locator('#library-status').select_option('unedited')
        tab.locator('#library-sort').select_option('name')
        tab.locator('#grid-area .card').first.focus()
        tab.keyboard.press('End')
        target = 'Lighting/MI_077'
        before = _picture(tab)
        _assert_picture(before, target)
        _visit(tab, 'Elsewhere')
        scope.click()
        tab.locator('#library-sort').select_option('name-desc')
        tab.locator('#grid-area .card').first.focus()
        for attempt in range(2):
            _history(tab, 'Lighting')
            after = _picture(tab)
            tab.screenshot(path=str(report / 'library-return-midnight.png'))
            _assert_picture(after, target)
            assert after['fields'] == before['fields'] and after['query'] == 'Midnight' and after['scope'] == 'folder', after
            assert abs(after['offset'] - before['offset']) < 2, (before, after)
            expect(tab.locator('#library-count')).to_have_text('26 items of 78')
            if not attempt:
                _history(tab, 'Elsewhere', forward=True)
                expect(scope).to_have_text('Everywhere')
                expect(field).to_have_value('')
                expect(tab.locator('#library-sort')).to_have_value('name-desc')
        scope.click()
        field.fill('Elsewhere')
        expect(tab.locator('#search-results [role=option]')).to_have_count(1)
        field.press('ArrowDown')
        field.press('Enter')
        tab.wait_for_function("_gridStatus === 'ready' && nav.path === 'Elsewhere'")
        _history(tab, 'Lighting')
        expect(field).to_have_value('Elsewhere')
        expect(scope).to_have_text('Everywhere')
        scope.click()
        expect(field).to_have_value('Midnight')
        expect(tab.locator('#library-count')).to_have_text('26 items of 78')
        tab.locator('#grid-area .card').first.focus()
        _visit(tab, 'Elsewhere')
        records['Lighting'].clear()
        _history(tab, 'Lighting')
        expect(tab.locator('#library-clear')).to_be_focused()
        expect(tab.locator('#empty-state')).to_be_visible()
        expect(field).to_have_value('Midnight')
        tab.route('**/api/project/select', lambda route: route.fulfill(json={'ok':False, 'error':'Unavailable'}))
        tab.evaluate("_selectProject('Smoke B')")
        expect(field).to_have_value('Midnight')
        expect(tab.locator('#library-type')).to_have_value('material')
        tab.route('**/api/project/select', lambda route: route.fulfill(json={'ok':True}))
        tab.evaluate("_selectProject('Smoke B')")
        expect(tab.locator('#btn-back')).to_be_disabled()
        expect(tab.locator('#btn-forward')).to_be_disabled()
        expect(field).to_have_value('')
        expect(scope).to_have_text('Everywhere')
        scope.click()
        expect(field).to_have_value('')
        expect(tab.locator('#library-type')).to_have_value('all')
        checks.append('Library history restores the 26 Midnight matches, selected asset, scroll, filters, sort and both independent scope queries')


def run_scopes(context, url, report, checks):
    from tray_motion_checks import tray_fixture
    with tray_fixture(context, url) as (tab, _, writes):
        tab.locator('#search-scope').click()
        folder = tab.locator('#search-input')
        folder.fill('Body')
        tray = tab.locator('#tray-search')
        tray.fill('Absent')
        rows = tab.locator('#sidebar-list .sb-item')
        expect(rows).to_have_count(0)
        expect(tab.locator('#tray-hidden-included')).to_have_text('3 included · 0 visible with both filters')
        tab.get_by_role('button', name='Show included edits').press('Enter')
        expect(rows).to_have_count(3)
        expect(folder).to_have_value('Body')
        expect(tray).to_have_value('Absent')
        tab.keyboard.press('Enter')
        expect(rows).to_have_count(0)
        expect(folder).to_have_value('Body')
        expect(tray).to_have_value('Absent')
        tray.fill('MI_Body')
        expect(rows).to_have_count(1)
        tab.locator('#tray-controls-toggle').press('Enter')
        tab.get_by_role('button', name='Clear tray filters').press('Enter')
        expect(tray).to_be_focused()
        expect(folder).to_have_value('Body')
        expect(tray).to_have_value('')
        expect(rows).to_have_count(2)
        tab.locator('#tray-controls-toggle').focus()
        tab.keyboard.press('Control+f')
        expect(tray).to_be_focused()
        tab.locator('#library-type').focus()
        tab.keyboard.press('Control+f')
        expect(folder).to_be_focused()
        assert not writes, writes
        checks.append('Ctrl+F follows Library or Mod tray focus; clearing tray filters preserves the folder query and selected edits')


def run_focus(context, url, report, checks):
    with _library(context, url) as (tab, records):
        observations = []
        for count in (119, 120, 121):
            name = f'Gallery {count}'
            key = f'{name}/MI_077'
            records[name] = [_row(name, i) for i in range(count)]
            tab.set_viewport_size({'width':1400, 'height':900})
            _visit(tab, name)
            tab.evaluate('key => focusLibraryAsset(key)', key)
            tab.keyboard.press('ArrowRight')
            tab.keyboard.press('ArrowLeft')
            before = _picture(tab)
            _assert_picture(before, key)
            _visit(tab, 'Elsewhere')
            _history(tab, name)
            same = _picture(tab)
            _assert_picture(same, key)
            assert abs(same['offset'] - before['offset']) < 2, (before, same)
            _history(tab, 'Elsewhere', forward=True)
            tab.set_viewport_size({'width':1024, 'height':768})
            _history(tab, name)
            narrow = _picture(tab)
            tab.screenshot(path=str(report / f'library-return-{count}.png'))
            _assert_picture(narrow, key)
            _history(tab, 'Elsewhere', forward=True)
            records[name].pop(77)
            _history(tab, name)
            removed = _picture(tab)
            _assert_picture(removed, f'{name}/MI_078')
            observations.append(dict(count=count, before=before, same=same, narrow=narrow, removed=removed))
        (report / 'library-return-geometry.json').write_text(json.dumps(observations, indent=2), encoding='utf-8')
        checks.append('Library return exposes one visibly focused card at 119/120/121, including resize and a removed target')


def run_hover(context, url, report, checks):
    with _library(context, url) as (tab, _):
        toggle = tab.locator('.roster-toggle')
        if toggle.get_attribute('aria-expanded') == 'false':
            toggle.click()
        tile = tab.locator('.roster-skin').first
        for mode in ('pointer', 'keyboard'):
            if mode == 'pointer':
                tile.hover()
            else:
                tab.mouse.move(1, 1)
                tab.locator('.roster-open').focus()
                tab.keyboard.press('Tab')
                expect(tile).to_be_focused()
            tab.wait_for_timeout(720)
            tab.screenshot(path=str(report / f'library-hover-{mode}.png'))
            expect(tab.locator('#roster-hover-card')).to_be_visible()
            assert not tab.locator('#atelier-tooltip:visible').count()
            assert 'Orchid' in (tile.get_attribute('aria-description') or '')
            tab.keyboard.press('Escape')
            expect(tab.locator('#roster-hover-card')).to_be_hidden()
            if mode == 'keyboard':
                expect(tile).to_be_focused()
        emulation = context.new_cdp_session(tab)
        try:
            emulation.send('Emulation.setTouchEmulationEnabled', {'enabled':True, 'maxTouchPoints':1})
            tab.wait_for_function("matchMedia('(hover: none)').matches")
            assert tile.evaluate("""el => {
                const label = getComputedStyle(el, '::after');
                return label.display !== 'none' && label.content.includes('Orchid') &&
                       getComputedStyle(el.querySelector('span')).whiteSpace === 'normal';
            }""")
            tile.dispatch_event('pointerenter', {'pointerType':'touch'})
            tab.wait_for_timeout(250)
            expect(tab.locator('#roster-hover-card')).to_be_hidden()
        finally:
            emulation.send('Emulation.setTouchEmulationEnabled', {'enabled':False})
            emulation.detach()
        checks.append('Roster tiles expose one rich hover, an accessible hero description, inline touch metadata and Escape without focus loss')


def run_resume(context, url, report, checks):
    with _library(context, url) as (tab, _):
        # Similar names and a newer mtime must not override an explicit choice.
        costume = 'Characters/1001/1001001'
        asset = costume + '/Materials/MI_Orchid'
        mesh = costume + '/Meshes/SK_Orchid'
        edits = [
            {'name': 'MI_Orchid', 'file_type': 'material', 'game_rel': folder + '/Materials/MI_Orchid',
             'selected': True, 'modified': 100 + i, 'token': str(i)}
            for i, folder in enumerate([costume, 'Characters/1001/1001002'])]
        section = {'project':'Smoke A', 'skin_id':'1001001', 'material_set':'1001003',
                   'mesh_game_rel':mesh, 'slot_index':3, 'game_rel':asset,
                   'group_index':3, 'object_index':1, 'object_name':'Orchid', 'form':None,
                   'slot_name':'Orchid tint', 'start':3, 'end':12}
        saved_keys = ['atelier.continue.Smoke A.v1', 'atelier.editors.Smoke A.v1']
        saved = tab.evaluate('keys => Object.fromEntries(keys.map(k=>[k,localStorage.getItem(k)]))', saved_keys)
        writes = []
        tab.on('request', lambda r: writes.append(r.url) if r.method == 'POST' and any(
            x in r.url for x in ('/api/project/workspace', '/api/save', '/api/material_save', '/api/import_', '/api/export')) else None)
        tab.route('**/api/imported', lambda r:r.fulfill(json=edits))
        meshes = [{'game_rel':mesh, 'name':'Orchid'}]
        tab.route('**/api/skin_meshes?*', lambda r:r.fulfill(json=meshes))
        ribbon = tab.locator('#continue-ribbon')
        try:
            tab.evaluate('loadSidebar()')
            tab.evaluate("path=>AtelierRoster.rememberEditor(path, 'material', 'Smoke A')", asset)
            tab.reload()
            expect(ribbon).to_be_visible()
            tab.evaluate("""() => {
                window.resumed = [];
                openMaterialEditor = item => resumed.push(item.game_rel);
            }""")
            ribbon.locator('button').click()
            assert tab.evaluate('resumed') == [asset]
            tab.evaluate("""selection => document.dispatchEvent(new CustomEvent('atelier:studio-selection',
                {detail:{...selection, draft:{red:255}, notification:'Must not be replayed'}}))""", section)
            tab.reload()
            expect(ribbon).to_be_visible()
            expect(ribbon).to_contain_text('Section 4')
            assert tab.evaluate("""() => {
                const raw = localStorage.getItem('atelier.continue.Smoke A.v1') || '';
                return !!raw && !raw.includes('draft') && !raw.includes('notification');
            }""")
            tab.evaluate("""() => {
                window.sessions = [];
                AtelierViewport.open = async (...args) => {
                  sessions.push(args.slice(0,4)); document.getElementById('viewport-overlay').classList.add('active'); return 1;
                };
                AtelierViewport.close = async () => {document.getElementById('viewport-overlay').classList.remove('active');return true;};
                AtelierViewport.restoreSelection = async snapshot => {sessions.push(snapshot);return true;};
            }""")
            tab.screenshot(path=str(report / 'library-continue-section.png'))
            ribbon.locator('button').click()
            tab.wait_for_function('sessions.length===2')
            opened, restored = tab.evaluate('sessions')
            assert opened[0] == section['skin_id'] and opened[2:] == [mesh,section['material_set']], opened
            assert restored == section, restored
            assert tab.evaluate("""selection => {
                const opener = document.querySelector('#continue-ribbon button');
                for (const group of [4, selection.group_index]) {
                    document.dispatchEvent(new CustomEvent('atelier:studio-selection',
                        {detail:{...selection,group_index:group}}));
                }
                return opener === document.querySelector('#continue-ribbon button');
            }""", section), 'A changed part detached the Studio return address'
            tab.evaluate("AtelierViewport.close()")
            _visit(tab, 'Elsewhere')
            tab.evaluate("window.exact = AtelierRoster.currentSession()")
            tab.evaluate("AtelierRoster.continueSession(exact)")
            tab.wait_for_function('sessions.length===4')
            tab.evaluate("AtelierViewport.close()")
            tab.evaluate("_applyActiveProject('Smoke B');AtelierRoster.update([], 'Smoke B')")
            assert tab.evaluate('AtelierRoster.currentSession()') is None
            tab.evaluate("AtelierRoster.continueSession(exact)")
            assert tab.evaluate('sessions.length') == 4
            tab.evaluate("_applyActiveProject('Smoke A');loadSidebar()")
            tab.evaluate("AtelierViewport.restoreSelection = async () => false")
            tab.evaluate("AtelierRoster.continueSession(exact)")
            tab.wait_for_function("path => _gridStatus==='ready' && nav.path===path", arg=costume)
            assert tab.evaluate('sessions.length') == 5
            expect(tab.locator('#viewport-overlay')).not_to_have_class(re.compile(r'\bactive\b'))
            _visit(tab, 'Elsewhere')
            meshes.clear()
            tab.evaluate("AtelierRoster.continueSession(exact)")
            tab.wait_for_function("path => _gridStatus==='ready' && nav.path===path", arg=costume)
            assert tab.evaluate('sessions.length') == 5
            assert not writes, writes
            checks.append('Continue reopens the exact saved edit or Studio section, works inside a folder, rejects a stale project and falls back to a listing without writes')
        finally:
            tab.evaluate("""entries => {for(const [k,v] of Object.entries(entries))
                v===null ? localStorage.removeItem(k) : localStorage.setItem(k,v);}""", saved)


def run_retry(context, url, report, checks):
    with _library(context, url) as (tab, _):
        tab.route('**/api/catalogue/library', lambda r:r.fulfill(status=503, json={}), times=1)
        tab.reload()
        toggle = tab.locator('.roster-toggle')
        if toggle.get_attribute('aria-expanded') != 'true':
            toggle.click()
        retry = tab.get_by_role('button', name='Retry catalogue')
        expect(retry).to_be_visible()
        expect(tab.locator('#grid-area .card').first).to_be_visible()
        expect(tab.locator('#project-chip')).to_be_visible()
        retry.press('Enter')
        expect(tab.locator('.roster-portrait').first).to_be_visible()
        expect(toggle).to_be_focused()
        checks.append('Offline catalogue leaves saved projects and folders accessible; Retry restores Heroes and returns focus to its heading')


def run_keyboard_return(context, url, report, checks):
    """Use the real viewer, palette and review; replace only the game data."""
    from assembly_browser_checks import HOOK
    from browser_smoke import ROOT

    def exposed(tab, selector):
        tab.wait_for_function('selector => !!document.activeElement?.closest(selector)', arg=selector)
        state = tab.evaluate("""() => {
          const focus=document.activeElement, rect=focus.getBoundingClientRect(), css=getComputedStyle(focus);
          let x=0,y=0,right=innerWidth,bottom=innerHeight;
          for (let p=focus.parentElement; p; p=p.parentElement) {
            const style=getComputedStyle(p), box=p.getBoundingClientRect();
            if (style.overflowX !== 'visible') { x=Math.max(x,box.left);right=Math.min(right,box.right); }
            if (style.overflowY !== 'visible') { y=Math.max(y,box.top);bottom=Math.min(bottom,box.bottom); }
          }
          return {id:focus.id || focus.className, outline:css.outline, keyboard:focus.matches(':focus-visible'),
            visible:rect.width>0 && rect.height>0 && rect.top>=y-1 && rect.left>=x-1 &&
                    rect.bottom<=bottom+1 && rect.right<=right+1,
            ring:parseFloat(css.outlineWidth)>0 && css.outlineStyle!=='none'};
        }""")
        assert state['visible'] and state['ring'] and state['keyboard'], (selector, state)
        return state

    with _library(context, url) as (tab, records):
        tab.set_default_timeout(15000)
        writes, observations = [], []
        tab.route('**/static/viewport.js', lambda route: route.fulfill(
            body=(ROOT/'gui/viewport.js').read_text(encoding='utf-8') + HOOK, content_type='text/javascript'))

        def reject_write(route):
            writes.append(route.request.url)
            route.abort()

        for path in ('import_*', 'material_save', 'install_mod*', 'open_export_folder', 'mesh_add', 'project/workspace'):
            tab.route('**/api/' + path, reject_write)
        tab.route('**/api/skin_materials', lambda r:r.fulfill(json={'ok':True,'materials':{}}))
        tab.route('**/api/idle_animations?*', lambda r:r.fulfill(json={'ok':True,'animations':[]}))
        tab.route('**/api/browse_material_dirs?*', lambda r:r.fulfill(json={'dirs':[]}))
        tab.route('**/api/assembly_references', lambda r:r.fulfill(json={'ok':True,'effects':[]}))
        tab.route('**/api/check_mod_conflict?*', lambda r:r.fulfill(json={'ok':True,'conflict':False}))
        tab.route('**/api/imported', lambda r:r.fulfill(json=[dict(token='focus',name='Test',
                  game_rel='Fixture/Textures/T_Colour',file_type='texture',selected=True,modified=1)]))
        folder = 'Characters/1001/1001001/Meshes'
        key = folder + '/SK_005'
        tab.route('**/api/skin_meshes?*',lambda r:r.fulfill(json=[dict(game_rel=key,name='Arm fixture',kind='body')]))
        tab.reload()
        tab.wait_for_function("window.__assembly && !document.getElementById('install-btn').disabled")
        tab.set_viewport_size({'width':1024, 'height':768})
        # 119/120/121 straddle the original limit. The responsive budget can
        # now window all three, so also exercise a definitively small folder.
        pending_art = []
        portrait = '**/api/catalogue/hero/1001/lord'
        tab.route(re.compile(r'/api/catalogue/(?:hero/1001/avatar|thumbnail/1001)$'),
                  lambda route: route.fulfill(status=404, body=''))
        tab.route(portrait, lambda route: pending_art.append(route))
        for count in (8, 119, 120, 121):
            key = folder + ('/SK_005' if count == 8 else '/SK_077')
            records[folder] = [dict(name=f'SK_{n:03}',type='asset',file_type='mesh',
                rel_path=f'{folder}/SK_{n:03}',game_rel=f'{folder}/SK_{n:03}') for n in range(count)]
            _visit(tab, folder)
            assert tab.evaluate('allItems.length') == count
            tab.evaluate("key=>focusLibraryAsset(key)", key)
            tab.keyboard.press('ArrowRight')
            tab.keyboard.press('ArrowLeft')
            if count == 8:
                # A late missing portrait must not shrink the trail and clamp the
                # scroll position of a keyboard user on the last row.
                chip = tab.locator('#breadcrumbs .hero-chip-art').first
                expect(chip).to_be_visible()
                area = tab.locator('#grid-area')
                area.evaluate('grid => grid.scrollTop = grid.scrollHeight')
                before = _picture(tab)
                _assert_picture(before, key)
                tab.unroute(portrait)
                for route in pending_art:
                    route.fulfill(status=404, body='')
                expect(chip).to_have_count(0)
                after = _picture(tab)
                assert after['offset'] == before['offset'], (before, after)
            start = _picture(tab)
            _assert_picture(start, key)
            tab.keyboard.press('p')
            tab.wait_for_function("window.__assemblyDecodes > 0 && document.querySelector('#viewport-canvas').getAttribute('aria-busy')==='false'")
            if count == 121:
                # A delayed canvas tooltip must not steal the first Escape.
                tab.wait_for_timeout(720)
                tab.screenshot(path=str(report / 'library-focus-studio.png'))
            studio = exposed(tab, '#viewport-overlay')
            assert tab.evaluate('__assembly.meshes()') == [key]
            tab.keyboard.press('Escape')
            expect(tab.locator('#viewport-overlay')).to_be_hidden()
            after_studio = _picture(tab)
            _assert_picture(after_studio, key)
            tab.keyboard.press('Control+k')
            expect(tab.locator('#cmd-input')).to_be_focused()
            tab.keyboard.type('Review')
            tab.keyboard.press('Enter')
            expect(tab.locator('#export-review-overlay')).to_be_visible()
            tab.keyboard.press('Tab')
            review = exposed(tab, '#export-review-overlay')
            if count == 121:
                tab.screenshot(path=str(report / 'library-focus-review.png'))
            tab.keyboard.press('Escape')
            expect(tab.locator('#export-review-overlay')).to_be_hidden()
            after_review = _picture(tab)
            _assert_picture(after_review, key)
            assert abs(after_review['offset'] - start['offset']) < 2, (start, after_review)
            observations.append(dict(count=count,start=start,studio=studio,after_studio=after_studio,
                                     review=review,after_review=after_review))
        assert {item['start']['windowed'] for item in observations} == {True, False}, observations
        assert not writes, writes
        (report / 'library-studio-review.json').write_text(json.dumps(observations, indent=2), encoding='utf-8')
        checks.append('Keyboard preview in real Studio, Escape, review via Ctrl+K and Escape restore an exposed card at 119/120/121 without writes')
        with isolated_home_history(tab):
            _continue_after_reload(tab, key, report)
        assert not writes, writes
        checks.append('Keyboard Continue after reload restores the exact shared-material primitive, stays project-local and falls back when its live binding changes')


def _continue_after_reload(tab, mesh, report):
    # Both arms and the torso share MI_Body. Selecting the first matching
    # material would look plausible while restoring the wrong surface.
    changed = False

    def materials(route):
        result = {}
        for model in route.request.post_data_json['meshes']:
            for slot in model['slots']:
                name = slot['name']
                result[slot['key']] = dict(
                    game_rel='Materials/' + ('MI_Changed' if changed else name),
                    mesh_game_rel=model['game_rel'], slot_name=name,
                    slot_index=slot['material_index'], mapping_via='imports',
                    colors=[], scalars=[], textures={}, texture_sources=[], texture_roles={}, tex_ver={})
        route.fulfill(json={'ok':True, 'materials':result})

    tab.route('**/api/skin_materials', materials)
    tab.route('**/api/imported', lambda r:r.fulfill(json=[]))
    tab.route('**/api/material_original?*', lambda r:r.fulfill(json={'ok':True, 'colors':[], 'textures':{}}))
    tab.reload()
    tile = tab.locator('.roster-skin').first
    expect(tile).to_be_visible()
    tab.wait_for_function('!!window.AtelierViewport?.sessionSelection')
    tile.press('Enter')
    tab.wait_for_selector('#viewport-overlay.active #viewport-canvas[aria-busy=false]')
    point = tab.wait_for_function("""() => {
        const p=__assembly.point('Arm fixture 1');
        return document.elementFromPoint(p.x,p.y)?.id === 'viewport-canvas' && p;
    }""").json_value()
    tab.mouse.click(point['x'], point['y'])
    tab.wait_for_function('!!AtelierViewport.sessionSelection()')
    original = tab.evaluate('AtelierViewport.sessionSelection()')
    assert original['mesh_game_rel'] == mesh and original['object_name'] == 'Arm fixture 1', original
    assert original['project'] == 'Smoke A' and original['game_rel'] == 'Materials/MI_Body', original
    tab.keyboard.press('Escape')
    expect(tab.locator('[data-studio-open=material]')).to_be_focused()
    tab.keyboard.press('Escape')
    expect(tile).to_be_focused()

    tab.reload()
    tab.wait_for_function('!!window.AtelierViewport?.sessionSelection')
    button = tab.locator('#continue-ribbon button')
    expect(tab.locator('#continue-ribbon')).to_contain_text('Arm fixture 1')
    button.press('Enter')
    tab.wait_for_function('!!AtelierViewport.sessionSelection()')
    restored = tab.evaluate('AtelierViewport.sessionSelection()')
    assert restored == original, (original, restored)
    tab.screenshot(path=str(report / 'library-continue-real-studio.png'))
    tab.keyboard.press('Escape')
    expect(tab.locator('[data-studio-open=material]')).to_be_focused()
    tab.keyboard.press('Escape')
    expect(button).to_be_focused()

    tab.evaluate("_applyActiveProject('Smoke B'); AtelierRoster.update([], 'Smoke B')")
    expect(tab.locator('#continue-ribbon')).to_be_hidden()
    assert tab.evaluate('AtelierRoster.currentSession()') is None
    tab.evaluate("_applyActiveProject('Smoke A'); AtelierRoster.update([], 'Smoke A')")
    changed = True
    button.press('Enter')
    costume = mesh.split('/Meshes/')[0]
    tab.wait_for_function("path => nav.path === path && _gridStatus === 'ready'", arg=costume)
    expect(tab.locator('#viewport-overlay')).to_be_hidden()
    expect(tab.locator('#grid-area .card').first).to_be_visible()
    assert tab.evaluate('AtelierViewport.sessionSelection()') is None
    (report / 'library-continue-identity.json').write_text(json.dumps(
        dict(original=original, restored=restored, changedBindingFallback=costume), indent=2), encoding='utf-8')
