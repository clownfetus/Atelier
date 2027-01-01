# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Cross-surface checks for the Library and costume picker on a compact window."""
from playwright.sync_api import expect


def _filter_heroes(page):
    page.locator('#page-workspace').click()
    heroes = page.locator('.workspace-hero')
    heroes.last.click()
    first = heroes.first.element_handle()
    assert page.locator('#workspace-heroes').evaluate('el => el.scrollLeft > 0')
    field = page.locator('#workspace-search')
    field.fill('Orchid')
    expect(field).to_be_focused()
    assert first.evaluate("""el => {
        const strip = document.getElementById('workspace-heroes').getBoundingClientRect();
        const card = el.getBoundingClientRect();
        return el.ariaPressed === 'true' && card.left >= strip.left && card.right <= strip.right;
    }""")
    costume = page.locator('.workspace-costume').first.element_handle()
    field.fill('Orchid ')
    assert costume.evaluate('el => el.isConnected')
    # A visible selection should not keep pulling the scroller back to the start.
    heroes.nth(3).click()
    offset = page.locator('#workspace-heroes').evaluate('el => el.scrollLeft = 76')
    field.fill('Orchid')
    assert page.locator('#workspace-heroes').evaluate('el => el.scrollLeft') == offset
    expect(field).to_be_focused()
    page.locator('#page-library').click()


def _dismiss_search(page):
    field = page.locator('#search-input')
    for mode in ('full', 'calm', 'off'):
        page.evaluate("mode => dispatchEvent(new StorageEvent('storage', {key:'atelier.motion', newValue:mode}))", mode)
        field.fill('Curve ' + mode)
        result = page.locator('#search-results:not([inert]) [role=option]')
        result.wait_for()
        field.press('ArrowDown')
        stale = result.element_handle()
        field.press('Escape')
        expect(field).to_have_attribute('aria-expanded', 'false')
        assert stale.evaluate("""row => {
            const rect = row.getBoundingClientRect();
            const hit = document.elementFromPoint(rect.left + 14, rect.top + 14);
            row.click(); // Also exercise delayed activations that bypass hit testing.
            return !row.contains(hit) && !nav.path;
        }"""), mode
        field.press('Enter')
        field.press('Tab')
        assert page.evaluate("nav.path === ''")
        field.fill('Replacement ' + mode)
        expect(page.locator('#search-results').get_by_role('option')).to_have_count(1)
        stale.evaluate('el => el.click()')
        expect(field).to_have_attribute('aria-expanded', 'true')
        field.press('Escape')
    page.evaluate("dispatchEvent(new StorageEvent('storage', {key:'atelier.motion', newValue:'full'}))")
    field.fill('')


def _interrupt_library(page):
    # A folder now moves only its own surface. Rapid changes must not queue
    # snapshots, steal focus, accumulate owners, or reintroduce a root style.
    state = page.evaluate("""() => {
        const original = document.startViewTransition?.bind(document);
        const commits = [], owners = [], snapshots = [];
        if (original) document.startViewTransition = update => {
            snapshots.push(true); return original(update);
        };
        const area = document.getElementById('grid-area');
        for (let i = 0; i < 8; ++i) {
            AtelierContinuity.library('', 'fixture', i % 2 ? 'forward' : 'back', () => commits.push(i));
            owners.push(area.getAnimations().filter(a => a.effect.getKeyframes()[0].translate).length);
        }
        return {commits, owners, snapshots, root:document.documentElement.hasAttribute('data-library-direction')};
    }""")
    assert state == dict(commits=list(range(8)), owners=[1] * 8, snapshots=[], root=False), state
    page.locator('#grid-area [data-library-path="Characters"]').click()
    page.wait_for_function("_gridRenderedPath === 'Characters'")
    expect(page.locator('#grid-area')).to_have_attribute('data-library-direction', 'forward')
    page.locator('#btn-back').click()
    page.wait_for_function("_gridRenderedPath === ''")
    expect(page.locator('#grid-area')).to_have_attribute('data-library-direction', 'back')
    page.evaluate("delete document.startViewTransition")


def _settings_tabs(page):
    page.locator('#menu-btn').click()
    page.locator('#ctx-menu').get_by_role('button', name='Settings…').click()
    body = page.locator('#settings-panel')
    expect(page.locator('#setup-loading')).to_have_attribute('aria-busy', 'false')
    body.wait_for()
    # Wait only for finite entrance effects. Some skins put a continuous
    # decorative pseudo-element on this surface; it has no finished promise.
    page.wait_for_function("""() => !document.getElementById('setup-dialog').getAnimations()
      .some(a => Number.isFinite(a.effect.getComputedTiming().endTime) && a.playState !== 'finished')
    """, timeout=3000)
    tabs = page.locator('#settings-tabs')
    about = page.locator('#settings-tab-about')
    initial = tabs.bounding_box()['y']
    saved = body.evaluate('el => { el.scrollTop = 190; return el.scrollTop; }')
    assert saved > 0
    page.evaluate("""() => {
        window.tabFrames = [];
        document.getElementById('settings-tabs').addEventListener('click', () => {
            tabFrames.push(...document.getElementById('settings-panel').getAnimations()
                .map(a => a.effect.getKeyframes()[0].translate).filter(Boolean));
        });
    }""")
    about.click()
    expect(body).to_have_attribute('aria-labelledby', 'settings-tab-about')
    assert tabs.bounding_box()['y'] == initial
    assert page.evaluate("tabFrames.length === 1 && parseFloat(tabFrames[0]) > 0"), page.evaluate("tabFrames")
    # Steady-state direction only. Interruptions resume the current pose
    # instead of snapping to a fresh left edge (runtime_responsiveness_checks).
    page.wait_for_function("""() => !document.getElementById('settings-panel').getAnimations()
      .some(a => a.effect.getKeyframes()[0]?.translate && a.playState !== 'finished')
    """, timeout=3000)
    page.locator('#settings-tab-all').click()
    assert body.evaluate('el => el.scrollTop') == saved
    assert page.evaluate("tabFrames.length === 2 && parseFloat(tabFrames[1]) < 0")
    page.locator('#settings-tab-all').focus()
    for key, tab in [('End', 'about'), ('ArrowRight', 'all'), ('ArrowRight', 'appearance')]:
        page.keyboard.press(key)
        selected = page.locator('#settings-tab-' + tab)
        expect(selected).to_be_focused()
        expect(selected).to_have_attribute('aria-selected', 'true')
        expect(body).to_have_attribute('aria-labelledby', 'settings-tab-' + tab)
        assert not body.evaluate('el => el.getAnimations().some(a => a.effect.getKeyframes()[0].translate)')
    page.emulate_media(reduced_motion='reduce')
    about.click()
    assert page.evaluate('tabFrames.length === 2')
    page.keyboard.press('Escape')
    page.emulate_media(reduced_motion='no-preference')


def _palette(page):
    search = page.locator('#search-input')
    for mode in ('full', 'calm', 'off'):
        page.evaluate("mode => dispatchEvent(new StorageEvent('storage', {key:'atelier.motion', newValue:mode}))", mode)
        search.focus()
        page.keyboard.press('Control+k')
        field = page.locator('#cmd-input')
        expect(field).to_be_focused()
        before = page.locator('.cmd-modal').evaluate('el => [el.offsetWidth, el.offsetTop]')
        field.evaluate("""el => {
            window.previewFrames = [];
            el.addEventListener('input', () => {
                const pane = document.getElementById('cmd-preview');
                previewFrames.push(...pane.getAnimations().map(a => a.effect.getKeyframes()[0].translate));
            }, {once:true});
        }""")
        field.fill('Curve_Fig_Fixture')
        pane = page.locator('#cmd-preview')
        expect(pane).to_be_visible()
        expect(field).to_be_focused()
        assert page.evaluate("""([width, top]) => {
            const modal = document.querySelector('.cmd-modal');
            return modal.offsetWidth === width && modal.offsetTop === top
                && document.getElementById('cmd-list').offsetWidth >= 360
                && !modal.getAnimations().some(a => a.transitionProperty === 'width');
        }""", before)
        frames = page.evaluate('previewFrames')
        if mode == 'off':
            assert not frames, frames
        else:
            assert len(frames) == 1 and frames[0].startswith('-6px'), frames
        field.press('ArrowDown')
        expect(field).to_be_focused()
        field.press('Escape')
        expect(search).to_be_focused()
        assert field.evaluate("""input => {
            const overlay = input.closest('.overlay'), rect = input.getBoundingClientRect();
            const target = document.elementFromPoint(rect.left + 10, rect.top + 10);
            input.focus();
            return !overlay.contains(target) && !overlay.contains(document.activeElement);
        }""")
    page.evaluate("dispatchEvent(new StorageEvent('storage', {key:'atelier.motion', newValue:'full'}))")


def _continue_slot(page):
    project = page.evaluate('atelierProject()')
    key = f'atelier.continue.{project}.v1'
    prior = page.evaluate('key => localStorage.getItem(key)', key)

    def refresh(saved):
        page.evaluate("""([key, saved]) => {
            if (saved === null) localStorage.removeItem(key);
            else localStorage.setItem(key, JSON.stringify(saved));
            const item = Object.values(sidebarData)[0];
            AtelierRoster.update([{...item, modified: Date.now() / 1000}], atelierProject());
        }""", [key, saved])

    try:
        # A saved edit from a preceding test need not exist in this mock project.
        # Verify the recovery state separately from the latest-edit art slot.
        refresh({'project': project, 'game_rel': 'Characters/Fixture/T_missing_saved_edit',
                 'file_type': 'texture'})
        ribbon = page.locator('#continue-ribbon')
        expect(ribbon.get_by_text('Saved edit unavailable')).to_be_visible()
        expect(ribbon.get_by_role('button', name='Open folder', exact=True)).to_be_in_viewport(ratio=1)
        expect(ribbon.get_by_role('button', name='Continue editing', exact=True)).to_have_count(0)
        refresh(None)
        _continue_slot_artwork(page)
    finally:
        page.evaluate("""([key, prior]) => {
            if (prior === null) localStorage.removeItem(key);
            else localStorage.setItem(key, prior);
        }""", [key, prior])


def _continue_slot_artwork(page):
    ribbon = page.locator('#continue-ribbon')
    expect(ribbon.locator('button.primary')).to_have_count(1)
    expect(ribbon.get_by_role('button', name='Continue editing')).to_be_in_viewport(ratio=1)
    slot = ribbon.locator('.continue-fallback')
    expect(slot).to_be_visible()
    copy = ribbon.locator('.continue-copy')
    x = copy.bounding_box()['x']
    pending = []
    page.route('**/api/preview?*', lambda route: pending.append(route))
    with page.expect_request('**/api/preview?*'):
        page.evaluate('''() => {
            const item = Object.values(sidebarData)[0];
            AtelierRoster.update([{...item, file_type:'texture'}], atelierProject());
        }''')
    expect(ribbon.locator(':scope > img')).to_have_count(1)
    expect(slot).to_be_hidden()
    assert copy.bounding_box()['x'] == x
    pending.pop().fulfill(status=404)
    expect(slot).to_be_visible()
    assert copy.bounding_box()['x'] == x
    page.unroute('**/api/preview?*')
    page.evaluate("AtelierRoster.update(Object.values(sidebarData), atelierProject())")
    page.locator('#project-chip').click()
    expect(page.locator('#proj-new-btn')).to_be_in_viewport(ratio=1)
    page.locator('#proj-close').click()


def _asset_identity(page):
    folder = 'Characters/LibraryFixture'
    names = ['T_Orchid_' + 'Detail_' * 12 + suffix for suffix in ('Body_ORM.dds', 'Body_N.dds')]
    assets = [dict(name=name, type='asset', file_type='texture', parent=folder,
                   game_rel=folder + '/' + name, rel_path=folder + '/' + name, imported=i == 0)
              for i, name in enumerate(names)]
    page.route('**/api/browse?*', lambda route: route.fulfill(json=assets))
    matches = [dict(name=name, type='texture', parent=folder, game_rel=folder + '/' + name) for name in names]
    page.route('**/api/search?*', lambda route: route.fulfill(json={'assets': matches, 'totals': {'assets': 2}}))
    page.evaluate('item => { sidebarData.orchid = item; }', assets[0])
    field = page.locator('#search-input')
    field.fill('Orchid')
    rows = page.locator('#search-results').get_by_role('option')
    expect(rows).to_have_count(2)
    glyph = rows.first.locator('.card-type-glyph')
    expect(glyph).to_be_visible()
    icon = glyph.get_attribute('data-lucide')
    for i, row in enumerate(rows.all()):
        assert names[i] in row.get_attribute('aria-label')
        expect(row.locator('.card-specimen-kind')).to_have_text('Texture')
        expect(row.locator('.card-editing-badge')).to_have_count(1 - i)
        assert row.evaluate('el => el.scrollWidth <= el.clientWidth')
    field.press('ArrowDown')
    field.press('Enter')
    cards = page.locator('#grid-area .card[data-library-kind]')
    expect(cards).to_have_count(2)
    for i, name in enumerate(names):
        card = page.get_by_role('button', name=name, exact=True)
        card.focus()
        expect(page.locator('#library-specimen-path')).to_have_text(assets[i]['game_rel'])
        expect(card.locator('.card-specimen-kind')).to_have_text('Texture')
        expect(card.locator('.card-editing-badge')).to_have_count(1 - i)
        assert card.locator('.card-type-glyph').get_attribute('data-lucide') == icon
        ending = card.locator('.card-name .file-label-end')
        expect(ending).to_have_text('_' + name.split('Detail_')[-1])
        assert ending.evaluate("""el => {
            const label = el.parentElement.getBoundingClientRect(), suffix = el.getBoundingClientRect();
            return suffix.right <= label.right + 1 && suffix.bottom <= label.bottom + 1;
        }""")


def run_navigation_motion_checks(context, url, checks):
    from runtime_responsiveness_checks import run_runtime_responsiveness_checks
    run_runtime_responsiveness_checks(context, url, checks)
    page = context.new_page()
    page.set_viewport_size({'width': 1024, 'height': 768})
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    heroes = [{'name': ('Orchid ' if i < 19 else 'Other ') + str(i), 'path': f'Characters/{1000+i}',
               'skins': [{'name': 'Blue', 'path': f'Characters/{1000+i}/{1000+i}000'}]} for i in range(20)]
    row = {'name': 'Fixture', 'type': 'curve', 'game_rel': 'Characters/Fixture', 'parent': 'Characters'}
    edited = {'token': 'navigation-curve', 'file_type': 'curve', 'game_rel': 'Characters/Curve_Fig_Fixture',
              'name': 'Curve_Fig_Fixture', 'selected': True}
    page.route('**/api/imported', lambda route: route.fulfill(json=[edited]))
    page.route('**/api/catalogue/library', lambda route: route.fulfill(json={'heroes': heroes}))
    page.route('**/api/project/workspace', lambda route: route.fulfill(json={'ok': True, 'workspace': {}}))
    page.route('**/api/catalogue/hero/**', lambda route: route.fulfill(status=404))
    page.route('**/api/search?*', lambda route: route.fulfill(json={'assets': [row], 'totals': {'assets': 1}}))
    try:
        page.goto(url)
        page.wait_for_function("window.AtelierViewport && document.querySelector('#grid-area .card')")
        page.evaluate("dispatchEvent(new StorageEvent('storage', {key:'atelier.motion', newValue:'full'}))")
        _continue_slot(page)
        _settings_tabs(page)
        _palette(page)
        _filter_heroes(page)
        _dismiss_search(page)
        _interrupt_library(page)
        _asset_identity(page)
        checks.append('Continue reserves a steady art slot, the new project action fits, and matching grid/search '
                      'captions retain file suffixes, edit state and full keyboard paths')
        assert not errors, errors
        checks.append('Settings preserves per-tab scroll and only reveals on pointer switches. The asset palette '
                      'keeps its width, opens from the left and immediately releases focus and hit testing on Escape')
        checks.append('Costume filtering keeps selection on screen and retains cards; dismissed search cannot activate; '
                      'rapid Library navigation has one local owner and no document snapshots')
    finally:
        page.close()
