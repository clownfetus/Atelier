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
    if not page.evaluate('!!document.startViewTransition'):
        return
    # Observe the browser's real snapshot promises. No fake timers or forced completion.
    states = page.evaluate("""async () => {
        const original = document.startViewTransition.bind(document);
        const snapshots = [], commits = [], settled = [];
        window.navigationSnapshots = snapshots;
        document.startViewTransition = update => {
            const vt = original(update);
            snapshots.push(vt.ready.then(() => true, () => false));
            settled.push(vt.finished.catch(() => {}));
            return vt;
        };
        const run = i => AtelierContinuity.library('', 'fixture', 'forward', () => commits.push(i));
        await Promise.all(Array.from({length:6}, (_, i) => run(i)));
        await Promise.all(settled);
        await run(6);
        await Promise.all(settled);
        await run(7);
        await Promise.all(settled);
        // Let the owner release names even if it queued cleanup in a finally block.
        await new Promise(resolve => requestAnimationFrame(resolve));
        const leaks = [...document.querySelectorAll('[style]')].map(el => el.style.viewTransitionName)
            .filter(name => name?.startsWith('atelier-'));
        return {commits, ready: await Promise.all(snapshots.slice(-2)), leaks};
    }""")
    assert states == {'commits': list(range(8)), 'ready': [True, True], 'leaks': []}, states
    page.locator('#grid-area [data-library-path="Characters"]').click()
    page.wait_for_function("_gridRenderedPath === 'Characters'")
    page.locator('#btn-back').click()
    page.wait_for_function("_gridRenderedPath === ''")
    assert page.evaluate("Promise.all(navigationSnapshots.slice(-2))") == [True, True]
    page.wait_for_function("!document.querySelector('[style*=\"view-transition-name: atelier-\"]')")
    page.evaluate("delete document.startViewTransition")


def run_navigation_motion_checks(context, url, checks):
    page = context.new_page()
    page.set_viewport_size({'width': 1024, 'height': 768})
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    heroes = [{'name': ('Orchid ' if i < 19 else 'Other ') + str(i), 'path': f'Characters/{1000+i}',
               'skins': [{'name': 'Blue', 'path': f'Characters/{1000+i}/{1000+i}000'}]} for i in range(20)]
    row = {'name': 'Fixture', 'type': 'curve', 'game_rel': 'Characters/Fixture', 'parent': 'Characters'}
    page.route('**/api/catalogue/library', lambda route: route.fulfill(json={'heroes': heroes}))
    page.route('**/api/project/workspace', lambda route: route.fulfill(json={'ok': True, 'workspace': {}}))
    page.route('**/api/catalogue/hero/**', lambda route: route.fulfill(status=404))
    page.route('**/api/search?*', lambda route: route.fulfill(json={'assets': [row], 'totals': {'assets': 1}}))
    try:
        page.goto(url)
        page.wait_for_function("window.AtelierViewport && document.querySelector('#grid-area .card')")
        _filter_heroes(page)
        _dismiss_search(page)
        _interrupt_library(page)
        assert not errors, errors
        checks.append('Costume filtering keeps selection on screen and retains cards; dismissed search cannot activate; '
                      'rapid Library navigation releases snapshot names before ordinary folder and Back clicks')
    finally:
        page.close()
