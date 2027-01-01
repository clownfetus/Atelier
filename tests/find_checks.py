# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Everywhere search, roster filters, real edit recency and costume entry points."""
from io import BytesIO
import time
from urllib.parse import parse_qs,urlparse
from playwright.sync_api import expect


def run_find_checks(page,context,url,report,checks):
    from library_trail_checks import isolated_home_history
    with isolated_home_history(page):
        _search_continuity(context, url, checks)
        _check(context, url, report, checks)


def _search_continuity(context, url, checks):
    tab = context.new_page()
    requests = []
    tab.add_init_script("""(() => {
      const fetch = window.fetch;
      let searchRequests = 0;
      window.fetch = (...args) => {
        if (new URL(args[0],location.origin).pathname === '/api/search' && ++searchRequests === 2) {
          return new Promise(resolve => window.releaseSearchLabels = () => resolve(fetch(...args)));
        }
        return fetch(...args);
      };
    })()""")
    def search(route):
        requests.append(route.request.url)
        final = len(requests) > 1
        rows = [
            {'name': 'T_First', 'game_rel': 'Fixture/T_First', 'type': 'texture', 'parent': 'Fixture'},
            {'name': 'T_Other', 'game_rel': 'Fixture/T_Other', 'type': 'texture', 'parent': 'Fixture'},
        ]
        if final:
            rows[0]['display_name'] = 'Matching texture'
            rows.reverse()
        route.fulfill(json={'assets': rows, 'totals': {'assets':2}, 'labels_building': not final})
    tab.route('**/api/search?*', search)
    try:
        tab.set_viewport_size({'width':1024,'height':768})
        tab.goto(url)
        field = tab.locator('#search-input')
        field.fill('tex')
        rows = tab.locator('#search-results').get_by_role('option')
        expect(rows).to_have_count(2)
        field.press('ArrowDown')
        tab.evaluate("""() => {
          window.searchField = document.activeElement;
          window.selectedResult = document.getElementById(searchField.getAttribute('aria-activedescendant'));
          window.selectedResultIndex = [...document.querySelectorAll('#search-results [role=option]')].indexOf(selectedResult);
          searchField.setSelectionRange(1, 2);
        }""")
        tab.set_viewport_size({'width':720,'height':600})
        expect(tab.locator('#topbar #searchbar')).to_be_visible()
        assert field.evaluate("""input => input === searchField && input === document.activeElement &&
          input.value === 'tex' && input.selectionStart === 1 && input.selectionEnd === 2 &&
          input.getAttribute('aria-expanded') === 'true' &&
          document.getElementById(input.getAttribute('aria-activedescendant')) === selectedResult"""), (
              'Relocating the live search field must retain its text, caret, expanded list and exact selected row.')
        tab.wait_for_function("typeof releaseSearchLabels === 'function'")
        tab.evaluate("releaseSearchLabels()")
        expect(rows.last.locator('strong')).to_have_text('Matching texture')
        assert rows.evaluate_all("""options => options.includes(selectedResult) &&
          options.indexOf(selectedResult) !== selectedResultIndex &&
          selectedResult.getAttribute('aria-selected') === 'true' &&
          searchField.getAttribute('aria-activedescendant') === selectedResult.id &&
          searchField.selectionStart === 1 && searchField.selectionEnd === 2"""), (
              'Enrichment and reordering must keep the exact previously selected row.')
        field.press('Enter')
        tab.wait_for_function("nav.path === 'Fixture'")
        assert len(requests) == 2, 'Neither repositioning nor maintaining selection should restart the lookup.'
        checks.append('Compact search keeps its draft, caret and exact active result across relocation and same-query label refresh')
    finally:
        tab.close()


def _check(context, url, report, checks):
    from PIL import Image
    output=BytesIO();Image.new('RGB',(100,120),'#7954bf').save(output,'PNG');art=output.getvalue()
    tab=context.new_page();errors=[];held=[];tab.on('pageerror',lambda error:errors.append(str(error)))
    heroes=[{'name':'Fixture Magik','path':'Characters/1029','avatar':'/find-art','skins':[{'name':'Amethyst','path':'Characters/1029/1029001','thumbnail':'/find-art'},
             {'name':'Jade','path':'Characters/1029/1029002','thumbnail':'/find-art'}]},
            {'name':'Fixture Venom','path':'Characters/1035','avatar':'/find-art','skins':[{'name':'No mesh','path':'Characters/1035/1035001','thumbnail':'/find-art'}]}]
    imported=[{'token':'find-curve','game_rel':'Characters/1029/1029001/Curve_Test','name':'Curve_Test','file_type':'curve','selected':True,
               'char_id':'1029','skin_id':'1029001','char_name':'Fixture Magik','skin_name':'Amethyst','modified':time.time()-7200}]
    folders=[{'type':'folder','name':name,'label':name,'rel_path':name} for name in ['Textures','Materials','VFX','Meshes','UI','Audio','Maps','Characters','Misc','Other']]
    asset={'type':'asset','name':'T_Cafe','file_type':'texture','game_rel':'Characters/1029/1029001/Textures/T_Cafe','rel_path':'Characters/1029/1029001/Textures/T_Cafe'}
    tab.route('**/find-art',lambda route:route.fulfill(body=art,content_type='image/png'))
    tab.route('**/api/catalogue/library',lambda route:route.fulfill(json={'heroes':heroes}))
    tab.route('**/api/imported',lambda route:route.fulfill(json=imported))
    duplicate = {**asset, 'game_rel': 'Characters/1029/1029001/Alt/Textures/T_Cafe',
                 'rel_path': 'Characters/1029/1029001/Alt/Textures/T_Cafe'}
    def browse(route):
        current = parse_qs(urlparse(route.request.url).query).get('path', [''])[0]
        items = [duplicate] if current.endswith('/Alt/Textures') else [asset] if current.endswith('/Textures') else folders
        route.fulfill(json=items)
    tab.route('**/api/browse?*', browse)
    def search(route):
        q=parse_qs(urlparse(route.request.url).query).get('q',[''])[0]
        if q=='slow':held.append(route);return
        rows=[] if q=='missing' else [{'name':'T_Cafe','game_rel':asset['game_rel'],'type':'texture','parent':'Characters/1029/1029001/Textures'}]
        if q=='long-filenames':
            rows = [{**rows[0], 'name': 'T_1029002_AmethystAbyss_' + 'Detail_' * 14 + 'Body_' + suffix}
                    for suffix in ('ORM.dds', 'N.dds')]
        if q=='many':
            rows = [{**rows[0], 'name': f'Fixture result {i}'} for i in range(12)]
        if q=='same-name':
            rows = [{**row, 'display_name': 'Café texture', 'parent': row['game_rel'].rsplit('/', 1)[0]}
                    for row in (asset, duplicate)]
        route.fulfill(json={'heroes':[],'skins':[],'folders':[],'assets':rows,'totals':{'heroes':0,'skins':0,'folders':0,'assets':len(rows)}})
    tab.route('**/api/search?*',search)
    pending_meshes, hold_meshes = [], set()
    def skin_meshes(route):
        skin = parse_qs(urlparse(route.request.url).query)['skin_id'][0]
        if skin in hold_meshes:
            pending_meshes.append(route)
            return
        route.fulfill(json=[] if skin == '1035001' else [{'name':'Body','game_rel':f'Characters/1029/{skin}/Meshes/SK_Body'}])
    tab.route('**/api/skin_meshes?*', skin_meshes)
    try:
        tab.goto(url);tab.wait_for_function("document.querySelectorAll('.roster-portrait').length===2 && window.AtelierViewport")
        tab.evaluate("() => {window.studioOpens=[];AtelierViewport.open=async (...args)=>studioOpens.push(args);window.continued=[];openCurveEditor=async item=>continued.push(item.game_rel);}")
        assert tab.locator('#search-scope').inner_text()=='Everywhere'
        assert tab.locator('#continue-ribbon').is_visible();assert '2 h ago' in tab.locator('#continue-ribbon').inner_text()
        tab.locator('#continue-ribbon button').click();assert tab.evaluate('continued')==[imported[0]['game_rel']]
        tab.evaluate("AtelierRoster.rememberEditor('Characters/1029/1029001/Curve_Test','studio','Smoke A');sidebarData['find-curve'].skin_id='';renderSidebar()")
        tab.locator('#continue-ribbon button').click();assert len(tab.evaluate('continued'))==2
        tab.evaluate("sidebarData['find-curve'].skin_id='1029001';renderSidebar()")
        tab.get_by_role('button',name='Edited',exact=True).click()
        assert tab.locator('.roster-portrait').count()==1
        assert '1 edit' in tab.locator('.roster-counts').inner_text()
        tab.get_by_role('button',name='All',exact=True).click()
        tab.locator('.roster-portrait').nth(1).click();tab.get_by_role('button',name='Recently opened',exact=True).click()
        assert tab.locator('.roster-portrait').count()==1;assert 'Venom' in tab.locator('.roster-portrait').inner_text()
        tab.reload();tab.wait_for_selector('.roster-portrait')
        tab.get_by_role('button',name='Recently opened',exact=True).click();assert tab.locator('.roster-portrait').count()==1
        tab.evaluate("_applyActiveProject('Smoke B');sidebarData={};renderSidebar()")
        tab.get_by_role('button',name='Recently opened',exact=True).click();assert tab.locator('.roster-portrait').count()==0
        assert tab.locator('#continue-ribbon').is_hidden()
        tab.evaluate("_applyActiveProject('Smoke A');loadSidebar()")
        tab.wait_for_function("document.querySelectorAll('.roster-portrait').length===2")
        tab.get_by_role('button',name='All',exact=True).click();tab.locator('.roster-portrait').first.focus();tab.keyboard.press('ArrowRight')
        assert tab.locator('.roster-portrait').nth(1).evaluate('el=>el===document.activeElement')
        assert tab.locator('#grid-area .card').count()==10
        checks.append('Home leads with hero costume/edit counts, per-project recent/edited filters, keyboard movement, category chips and a Continue ribbon from actual edit time')
        tab.evaluate("() => {window.studioOpens=[];AtelierViewport.open=async (...args)=>studioOpens.push(args);}")
        tab.locator('.roster-portrait').first.click();tab.get_by_role('button',name='Amethyst',exact=True).click()
        tab.wait_for_function('studioOpens.length===1');assert tab.evaluate('studioOpens[0][0]')=='1029001'
        tab.locator('.roster-portrait').nth(1).click();tab.locator('.roster-skin').click()
        tab.wait_for_function("nav.path==='Characters/1035/1035001'")
        tab.wait_for_function("document.getElementById('toast-area').textContent.includes('No meshes')")
        checks.append('A costume opens Model Studio directly and the no-mesh case opens its folder with an explanation')
        # Hold an older discovery, release it after the newest button resolves.
        tab.evaluate('''() => {
            const open = openRosterSkin;
            window.rosterCompletions = 0;
            openRosterSkin = (...args) => open(...args).finally(() => rosterCompletions++);
            studioOpens.length = 0;
        }''')
        tab.evaluate("pushNav({path:''})");tab.wait_for_selector('.roster-portrait')
        tab.locator('.roster-portrait').first.click()
        first, latest = [tab.get_by_role('button', name=name,exact=True) for name in ('Amethyst','Jade')]
        hold_meshes.add('1029001')
        with tab.expect_request('**/api/skin_meshes?skin_id=1029001'):
            first.click()
        was_busy = first.get_attribute('aria-busy')
        latest.click()
        tab.wait_for_function('rosterCompletions >= 1 && studioOpens.length >= 1')
        try:
            pending_meshes.pop().fulfill(json=[{'name':'Stale','game_rel':'Characters/1029/1029001/Meshes/Stale'}])
        except Exception as error:
            if 'not found' not in str(error).lower() and 'interception' not in str(error).lower():
                raise
        tab.wait_for_function('rosterCompletions === 2')
        opens = tab.evaluate('studioOpens')
        assert [args[0] for args in opens] == ['1029002'], f'Late costume replaced latest: {opens}'
        assert opens[0][5]['discoveredMeshes'][0]['game_rel'].endswith('1029002/Meshes/SK_Body')
        assert was_busy == 'true' and not first.get_attribute('aria-busy')
        with tab.expect_request('**/api/skin_meshes?skin_id=1029001'):
            first.click()
        tab.locator('#page-workspace').click()
        tab.wait_for_function("document.body.dataset.page==='workspace'")
        try:
            pending_meshes.pop().fulfill(json={'error':'A stale discovery failed'})
        except Exception as error:
            if 'not found' not in str(error).lower() and 'interception' not in str(error).lower():
                raise
        tab.wait_for_function('rosterCompletions === 3')
        assert tab.evaluate('studioOpens.length') == 1
        assert tab.locator('#toast-area').get_by_text('A stale discovery failed',exact=False).count() == 0
        tab.locator('#page-library').click()
        tab.wait_for_function("document.body.dataset.page==='library'")
        checks.append('Most recent roster costume wins; loading feedback clears, discovery is reused and stale errors cannot interrupt Recolour')
        field=tab.locator('#search-input');field.fill('cafe')
        tab.wait_for_selector('#search-results .search-result')
        original_size = tab.viewport_size
        tab.set_viewport_size({'width': 1024, 'height': 768})
        field.fill('long-filenames')
        long_rows = tab.locator('#search-results .search-result')
        expect(long_rows).to_have_count(2)
        for row, suffix in zip(long_rows.all(), ('ORM.dds', 'N.dds'), strict=True):
            name = row.locator('strong')
            expect(name.locator('.file-label-end')).to_contain_text(suffix, timeout=1500)
            assert name.evaluate('''el => {
                const start = el.firstElementChild, end = el.lastElementChild.getBoundingClientRect();
                return start.scrollWidth > start.clientWidth && end.right <= el.getBoundingClientRect().right + 1;
            }'''), 'The filename must clip in the middle and keep its ending within the result.'
            full = 'T_1029002_AmethystAbyss_' + 'Detail_' * 14 + 'Body_' + suffix
            assert name.text_content() == full
            assert row.get_attribute('aria-label').startswith(full + ' Characters/')
        tab.set_viewport_size(original_size)
        field.fill('cafe')
        expect(long_rows).to_have_count(1)
        checks.append('Narrow asset search keeps distinct filename endings and the full keyboard and screen-reader name')
        before=tab.locator('#grid-area .card').count()
        assert before==10 # Everywhere does not filter the current folder.
        field.press('ArrowDown')
        assert tab.locator('#search-results .search-active').get_attribute('aria-selected') == 'true'
        field.press('Tab')
        assert tab.locator('#search-scope').evaluate('el=>el===document.activeElement')
        assert field.get_attribute('aria-expanded') == 'true'
        tab.keyboard.press('Tab')
        assert field.get_attribute('aria-expanded') == 'false'
        assert not field.get_attribute('aria-activedescendant')
        tab.wait_for_selector('#search-results', state='hidden', timeout=1000)
        field.fill('café')
        tab.wait_for_selector('#search-results .search-result')
        field.press('ArrowDown');field.press('Enter')
        tab.wait_for_function("nav.path==='Characters/1029/1029001/Textures'")
        tab.wait_for_function("document.activeElement.dataset.libraryPath==='Characters/1029/1029001/Textures/T_Cafe'")
        card = tab.locator('#grid-area .card[data-library-kind]')
        card.scroll_into_view_if_needed()
        def caption_geometry():
            return card.evaluate('''el => {
                const image = el.querySelector('.card-thumb').getBoundingClientRect();
                const meta = el.querySelector('.card-specimen-meta').getBoundingClientRect();
                const name = el.querySelector('.card-name').getBoundingClientRect();
                return { artGap: meta.top - image.bottom, textGap: name.top - meta.bottom, x: name.x, y: name.y, width: name.width };
            }''')
        before_hover = caption_geometry()
        card.hover()
        assert caption_geometry() == before_hover, 'Hover actions must not shift the asset caption.'
        assert before_hover['textGap'] < before_hover['artGap'], 'Asset type and name should read as one caption.'
        checks.append('Library cards group the asset type with its name, without shifting the caption on hover')
        field.fill('missing');tab.wait_for_function("document.querySelector('#search-results')?.textContent.includes('No results')")
        # Escape closes at once for assistive tech; the panel then folds away (P4b.7).
        field.press('Escape');assert field.get_attribute('aria-expanded')=='false';assert field.evaluate('el=>el===document.activeElement')
        tab.wait_for_selector('#search-results',state='hidden',timeout=1000)
        field.fill('slow');tab.wait_for_timeout(200);assert held
        field.fill('cafe');tab.wait_for_selector('#search-results .search-result')
        try:held.pop().fulfill(json={'heroes':[],'skins':[],'folders':[],'assets':[],'totals':{}})
        except Exception:pass # An aborted route can no longer be fulfilled.
        assert tab.locator('#search-results .search-result').count()==1
        desktop_size = tab.viewport_size
        tab.set_viewport_size({'width': 429, 'height': 225})
        field.fill('many')
        results = tab.locator('#search-results')
        expect(results.get_by_role('option')).to_have_count(12)
        expect(results).to_be_in_viewport(ratio=1)
        field.press('ArrowUp')
        expect(results.get_by_role('option').last).to_be_in_viewport(ratio=1)
        tab.set_viewport_size(desktop_size)
        field.press('Escape');tab.locator('#search-scope').click();field.fill('missing')
        assert tab.locator('#grid-area .card').count()==0;tab.wait_for_selector('#search-results',state='hidden',timeout=1000)
        field.fill('cafe');assert tab.locator('#grid-area .card').count()==1
        checks.append('Everywhere supports debounced keyboard navigation and asset focus, rejects stale responses, and This folder keeps local filtering')
        tab.locator('#search-scope').click()
        tab.set_viewport_size({'width': 1024, 'height': 768})
        tab.emulate_media(reduced_motion='reduce')
        field.fill('same-name')
        options = tab.locator('#search-results').get_by_role('option')
        expect(options).to_have_count(2)
        peeks = options.locator('.search-exact-path')
        expect(peeks).to_have_count(2)
        expect(tab.locator('#search-results .search-exact-path:visible')).to_have_count(0)
        field.press('ArrowDown')
        expect(field).to_be_focused()
        expect(field).to_have_attribute('aria-activedescendant', options.first.get_attribute('id'))
        expect(peeks.first).to_have_text(asset['game_rel'])
        expect(peeks.first).to_be_visible()
        expect(peeks.last).to_be_hidden()
        field.press('ArrowDown')
        expect(field).to_have_attribute('aria-activedescendant', options.last.get_attribute('id'))
        expect(peeks.first).to_be_hidden()
        expect(peeks.last).to_have_text(duplicate['game_rel'])
        expect(peeks.last).to_be_visible()
        for theme in ('dark', 'light'):
            tab.locator('#settings-theme').select_option(theme, force=True)
            expect(peeks.last).to_be_visible()
            tab.locator('#search-results').screenshot(path=str(report / f'path-peek-{theme}.png'), animations='disabled')
        field.press('Enter')
        tab.wait_for_function("nav.path==='Characters/1029/1029001/Alt/Textures'")
        tab.wait_for_function("document.activeElement.dataset.libraryPath==='Characters/1029/1029001/Alt/Textures/T_Cafe'")
        expect(tab.locator('#search-results .search-exact-path:visible')).to_have_count(0)
        tab.emulate_media(reduced_motion='no-preference')
        tab.set_viewport_size(desktop_size)
        checks.append('Keyboard-focused duplicate search hits disclose one exact mounted path at a time in both themes, with reduced motion, before entering the exact result')
        tab.evaluate("pushNav({path:''})");tab.wait_for_selector('.roster-portrait')
        tab.evaluate('buildGrid(allItems.map(_makeCard))')
        for theme in ('dark','light'):
            tab.locator('#settings-theme').select_option(theme,force=True)
            tab.screenshot(path=str(report/f'find-home-{theme}.png'),animations='disabled')
        tab.set_viewport_size({'width': 1024, 'height': 768})
        tray_name = tab.locator('[data-token="find-curve"] .sb-filename')
        tab.evaluate("sidebarData['find-curve'].name = 'T_1029002_' + 'Detail_'.repeat(14) + 'Body_ORM'; renderSidebar()")
        for theme in ('light', 'dark'):
            tab.locator('#settings-theme').select_option(theme, force=True)
            expect(tray_name.locator('.file-label-end')).to_contain_text('_Body_ORM')
            assert tray_name.evaluate('''el => {
                const [start, tail] = el.children;
                return start.scrollWidth > start.clientWidth && tail.lastChild.getBoundingClientRect().right <= el.getBoundingClientRect().right + 1;
            }''')
            assert tray_name.get_attribute('title') == tray_name.text_content()
            tab.locator('#sidebar-list').screenshot(path=str(report / f'filename-tray-{theme}.png'), animations='disabled')
        checks.append('Mod tray keeps the filename ending and full tooltip in both themes at 1024×768')
        imported.clear();tab.evaluate('loadSidebar()');tab.wait_for_function("document.getElementById('continue-ribbon').hidden")
        tab.route('**/api/catalogue/library',lambda route:route.abort())
        tab.reload();tab.wait_for_selector('#grid-area .card')
        tab.wait_for_function("document.getElementById('hero-roster').textContent.includes('Catalogue unavailable')")
        assert tab.locator('#grid-area .card').count()>=1
        assert not errors,errors
        checks.append('Empty projects hide Continue and an offline catalogue keeps the folder library usable')
    finally:tab.close()
