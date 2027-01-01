# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Home sections stay separated with a full roster, Continue ribbon and every card size."""
from io import BytesIO
import time
from PIL import Image
from playwright.sync_api import expect


def run_home_layout_checks(page, context, url, report, checks):
    from library_trail_checks import isolated_home_history
    with isolated_home_history(page):
        _check(context, url, report, checks)


def _check(context, url, report, checks):
    tab = context.new_page()
    errors = []
    tab.on('pageerror', lambda error: errors.append(error.stack or str(error)))
    raw = BytesIO()
    Image.new('RGB', (136, 136), '#7854a2').save(raw, 'PNG')
    art = '/fixture/home-card.png'
    names = ['Adam Warlock', 'Black Widow', 'Cloak & Dagger', 'Doctor Strange',
             'Gorr The God Butcher', 'Human Torch']
    heroes = [{'name': names[i % len(names)], 'path': f'Characters/{1000+i}',
               'avatar': art, 'skins': [
                   {'name': f'Costume {j} with a longer name',
                    'path': f'Characters/{1000+i}/{1000+i}{j:03}', 'icon': art}
                   for j in range(12)]} for i in range(54)]
    imported = [{'token': 'home-layout', 'name': 'T_Painted_D', 'file_type': 'texture',
                 'game_rel': 'Characters/1000/1000000/Textures/T_Painted_D',
                 'char_id': '1000', 'skin_id': '1000000', 'char_name': names[0],
                 'skin_name': 'Costume 0', 'selected': True, 'modified': time.time()}]
    tab.route('**/fixture/home-card.png', lambda route: route.fulfill(body=raw.getvalue(), content_type='image/png'))
    tab.route('**/api/catalogue/hero/**', lambda route: route.fulfill(body=raw.getvalue(), content_type='image/png'))
    tab.route('**/api/preview?*', lambda route: route.fulfill(body=raw.getvalue(), content_type='image/png'))
    tab.route('**/api/catalogue/library', lambda route: route.fulfill(json={'heroes': heroes}))
    tab.route('**/api/imported', lambda route: route.fulfill(json=imported))
    saved = None
    try:
        tab.goto(url)
        saved = tab.evaluate("Object.fromEntries(['atelier.homeHeroesOpen', 'atelier.libraryView.v1'].map(key => [key, localStorage.getItem(key)]))")
        tab.wait_for_function("document.querySelectorAll('.roster-portrait').length===54 && window.atelierProject?.()")
        tab.wait_for_selector('#continue-ribbon:not([hidden])')
        tab.set_viewport_size({'width': 1024, 'height': 768})
        roster_toggle = tab.locator('.roster-toggle')
        if roster_toggle.get_attribute('aria-expanded') != 'true':
            roster_toggle.click()
        # At the standard card size, recover a row of controls for the gallery
        # without moving the tray away or reducing the 100 px portrait plate.
        tab.locator('#library-size').select_option('156')
        for theme in ('light', 'dark'):
            tab.evaluate("theme=>document.documentElement.dataset.theme=theme", theme)
            for width, height in ((1400, 900), (1024, 768)):
                tab.set_viewport_size({'width':width, 'height':height})
                tab.evaluate("document.getElementById('explorer').scrollTop=0")
                tab.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
                shell = tab.evaluate(r"""() => {
                  const rect=s=>document.querySelector(s).getBoundingClientRect();
                  const sameRow=(a,b)=>Math.abs((rect(a).top+rect(a).bottom-rect(b).top-rect(b).bottom)/2)<8;
                  return {
                    singleHeader:sameRow('.library-heading','#searchbar') && sameRow('#searchbar','#breadcrumbs'),
                    singleRoster:sameRow('.roster-toggle','.roster-filters'),
                    queryWidth:rect('#search-input').width,
                    groups:rect('#library-sort').left-rect('#library-status').right,
                    art:rect('.roster-art').height, artTop:rect('.roster-art').top,
                    tray:rect('#sidebar').width,
                    categories:Math.round(rect('#grid-area').top),
                    caption:document.querySelector('#tray-composition').innerText.replace(/\s+/g,' ').trim(),
                  };
                }""")
                tab.screenshot(path=str(report / f'library-shell-{theme}-{width}.png'), animations='disabled')
                assert shell['singleHeader'] and shell['singleRoster'], (theme, width, shell)
                assert shell['queryWidth'] >= (250 if width == 1400 else 160), shell
                assert shell['groups'] > 100 and shell['art'] >= 99 and shell['tray'] >= 240, shell
                assert shell['artTop'] <= 350 and shell['categories'] <= (665 if width == 1400 else 620), shell
                assert shell['caption'] == '1 texture included', shell
        checks.append('Library Home gives both themes a single header and hero toolbar, separated filters and an explicit tray count at 1400 and 1024')
        # Later sessions keep their card size; the biggest setting needs the most room.
        tab.locator('#library-size').select_option('236')
        tab.reload()
        expect(tab.locator('#library-size')).to_have_value('236')
        expect(roster_toggle).to_have_attribute('aria-expanded', 'true')
        expect(tab.locator('.roster-portrait').first).to_be_visible()
        tab.locator('#search-scope').click()
        tab.locator('#search-input').fill('Maps')
        expect(tab.locator('#library-count')).to_have_text('1 item of 4')
        expect(tab.locator('#hero-roster')).to_be_hidden()
        expect(tab.locator('#grid-area .card[data-library-path="Maps"]')).to_be_in_viewport(ratio=1)
        tab.screenshot(path=str(report / 'library-folder-search-1024.png'), animations='disabled')
        tab.locator('#search-input').fill('no matching folder')
        expect(tab.locator('#empty-state')).to_be_in_viewport(ratio=1)
        tab.get_by_role('button', name='Clear filters').click()
        expect(tab.locator('.roster-toggle')).to_have_attribute('aria-expanded', 'true')
        expect(tab.locator('.roster-portrait').first).to_be_visible()
        tab.locator('#search-scope').click()
        checks.append('At 1024×768 a folder search at the largest saved card size puts matches and the empty state in view, then clearing restores the expanded Heroes roster')
        for theme in ('light', 'dark'):
            tab.evaluate("theme=>document.documentElement.dataset.theme=theme", theme)
            for width, height in ((1400, 900), (1024, 768), (900, 600)):
                tab.set_viewport_size({'width': width, 'height': height})
                for size in ('128', '156', '196', '236'):
                    tab.locator('#library-size').select_option(size)
                    result = tab.evaluate("""() => {
                        const track=document.querySelector('.roster-strip'), pane=document.getElementById('explorer');
                        track.scrollTop=0;pane.scrollTop=0;
                        const rect=selector=>document.querySelector(selector).getBoundingClientRect();
                        const heroes=rect('.roster-strip'), costumes=rect('.roster-carousel'),
                          categories=rect('#grid-area'), roster=rect('#hero-roster');
                        const firstRow=[...track.children].filter(el=>Math.abs(el.getBoundingClientRect().top-track.firstElementChild.getBoundingClientRect().top)<2);
                        return {separate:heroes.bottom<=costumes.top+1 && costumes.bottom<=roster.bottom+1 && roster.bottom<=categories.top+1,
                          fullRow:firstRow.every(el=>el.getBoundingClientRect().bottom<=heroes.bottom+1),
                          scrolls:track.scrollHeight>track.clientHeight,
                          width:document.documentElement.scrollWidth<=innerWidth,
                          detail:{trackHeight:heroes.height,cardHeights:firstRow.map(el=>el.getBoundingClientRect().height)}};
                    }""")
                    if not all(result.values()):
                        tab.screenshot(path=str(report / 'home-layout-failure.png'))
                    assert all(result.values()), (theme, width, height, size, result)
                tab.locator('.roster-skin').first.scroll_into_view_if_needed()
                assert tab.locator('.roster-skin').first.is_visible()
                tab.locator('#grid-area .card').first.scroll_into_view_if_needed()
                assert tab.locator('#grid-area .card').first.is_visible()
                tab.screenshot(path=str(report / f'home-layout-{theme}-{width}.png'))
        # Check the two compact surfaces shown in the reported spacing defects.
        tab.set_viewport_size({'width':1024, 'height':768})
        for theme in ('light', 'dark'):
            tab.evaluate("theme=>document.documentElement.dataset.theme=theme", theme)
            for width in (240, 300, 420):
                tab.evaluate("width=>{document.getElementById('sidebar').style.width=width+'px';document.getElementById('explorer').scrollTop=0}", width)
                result = tab.evaluate("""() => {
                    const tray=document.getElementById('sidebar'), header=document.getElementById('sidebar-header'),
                      tools=document.querySelector('.mod-tray-tools'),ribbon=document.getElementById('continue-ribbon');
                    const buttons=[...document.querySelectorAll('.mod-tray-actions .btn')];
                    const fits=element=>{const r=element.getBoundingClientRect(),p=element.parentElement.getBoundingClientRect();
                      return r.left>=p.left && r.right<=p.right+1 && element.scrollWidth<=element.clientWidth+1;};
                    const r=ribbon.getBoundingClientRect(),before=ribbon.previousElementSibling.previousElementSibling.getBoundingClientRect();
                    return {toolbarGap:tools.getBoundingClientRect().top+parseFloat(getComputedStyle(tools).paddingTop)-header.getBoundingClientRect().bottom>=12,
                      buttons:buttons.every(fits),height:Math.abs(buttons[0].offsetHeight-buttons[1].offsetHeight)<1,
                      ribbonGap:r.top-before.bottom>=12,children:[...ribbon.children].filter(el=>el.getClientRects().length).every(fits),
                      artOwner:[...ribbon.children].filter(el=>el.getClientRects().length && el.matches('img,.continue-fallback')).length===1,
                      oneArt:[...ribbon.querySelectorAll(':scope > img, :scope > .continue-fallback')]
                        .filter(el=>el.getClientRects().length).length === 1,
                      tray:tray.scrollWidth<=tray.clientWidth+1};
                }""")
                assert all(result.values()), (theme, width, result)
                tab.screenshot(path=str(report/f'compact-surfaces-{theme}-{width}.png'))
        checks.append('Mod tray buttons and Continue fit without clipped text or touching dividers at 240, 300 and 420-pixel tray widths in both themes')
        # Scrolling the categories yourself folds the wall into one row; the app's own scrolling never does.
        tab.set_viewport_size({'width': 1400, 'height': 900})
        tab.evaluate("document.getElementById('grid-area').scrollTop=80")
        tab.wait_for_timeout(100)
        assert not tab.locator('#hero-roster.roster-compact').count()
        opened = tab.evaluate("document.getElementById('grid-area').scrollTop=0, document.getElementById('grid-area').clientHeight")
        box = tab.locator('#grid-area').bounding_box()
        tab.mouse.move(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
        tab.mouse.wheel(0, 400)
        tab.wait_for_selector('#hero-roster.roster-compact')
        folded = tab.evaluate("""() => {
            const strip=document.querySelector('.roster-strip'),tops=new Set([...strip.children].map(el=>Math.round(el.getBoundingClientRect().top)));
            return {rows:tops.size, height:document.getElementById('grid-area').clientHeight,
              costumes:!!document.querySelector('.roster-skin')?.getClientRects().length};
        }""")
        assert folded['rows'] == 1 and folded['height'] > opened and folded['costumes'], (opened, folded)
        tab.evaluate("document.getElementById('grid-area').scrollTop=0")
        tab.mouse.wheel(0, -200)
        tab.wait_for_selector('#hero-roster:not(.roster-compact)')
        checks.append('Scrolling the Home categories folds the hero wall into one row and gives the categories its room; programmatic scrolling never folds it and scrolling up at the top unfolds it')
        tab.locator('.roster-toggle').click()
        assert tab.locator('.roster-content').is_hidden()
        # The toggle saves its state and later checks share this context, so leave Heroes open as they expect.
        tab.locator('.roster-toggle').click()
        assert tab.locator('.roster-content').is_visible()
        assert not errors, errors
        checks.append('A full 54-hero Home keeps complete portrait rows, costumes and categories separated at all four card sizes in both themes; short windows scroll and Heroes still collapses')
    finally:
        if saved is not None:
            tab.evaluate("settings => { for (const [key, value] of Object.entries(settings)) value === null ? localStorage.removeItem(key) : localStorage.setItem(key, value); }", saved)
        tab.close()
