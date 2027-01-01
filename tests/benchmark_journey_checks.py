# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Cross-surface keyboard regression with the real frontend and disposable assets."""
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect


def _card(index):
    folder = 'Characters/7000/7000001/Textures'
    name = f'Fixture {"Midnight" if index % 3 == 2 else "Daylight"} {index:03d}'
    game_rel = f'{folder}/T_Benchmark_{index:03d}'
    return dict(type='asset', name=name, file_type='texture', game_rel=game_rel,
                rel_path=game_rel, imported=False)


# Visibility includes ancestor clipping; activeElement alone was a false pass.
FOCUS_IN_VIEW = """el => {
  if (document.activeElement !== el || !el.getClientRects().length) return false;
  let {top, right, bottom, left} = el.getBoundingClientRect();
  top = Math.max(0, top); left = Math.max(0, left);
  bottom = Math.min(innerHeight, bottom); right = Math.min(innerWidth, right);
  for (let p = el.parentElement; p; p = p.parentElement) {
    const style = getComputedStyle(p), r = p.getBoundingClientRect();
    if (/auto|scroll|clip|hidden/.test(style.overflowY)) {
      top = Math.max(top, r.top); bottom = Math.min(bottom, r.bottom);
    }
    if (/auto|scroll|clip|hidden/.test(style.overflowX)) {
      left = Math.max(left, r.left); right = Math.min(right, r.right);
    }
  }
  return right-left >= Math.min(16, el.offsetWidth) && bottom-top >= Math.min(16, el.offsetHeight);
}"""


def run_benchmark_journey(page, url, report, checks, *, capture=True):
    origin = 'Characters/7000/7000001/Textures'
    destination = f'{origin}/Related'
    data = {'count': 121}
    folder = dict(type='folder', name='Related', label='Related', rel_path=destination)
    edits = [
        dict(token=f'audit-edit-{i}', name=f'Edit {i:03d}',
             file_type='texture', game_rel=f'Fixture/Edits/{i:03d}', selected=True)
        for i in range(394)
    ]
    exports, selections = [], []
    problems = []

    def browse(route):
        params = parse_qs(urlsplit(route.request.url).query)
        path = params.get('path', [''])[0]
        items = [folder, *map(_card, range(data['count']))] if path == origin else [_card(1)]
        route.fulfill(json=items)

    page.on('pageerror', lambda error: problems.append(str(error)))
    routes = {
        '**/api/browse*': browse,
        '**/api/imported': lambda route: route.fulfill(json=edits),
        '**/api/check_mod_conflict?**': lambda route: route.fulfill(json={'default': False, 'mods': False}),
        '**/api/install_mod*': lambda route: (exports.append(route.request.url), route.abort()),
        '**/api/project/asset_selection': lambda route: (selections.append(route.request.post_data_json),
                                                         route.fulfill(json={'ok': True})),
        '**/api/thumb?**': lambda route: route.fulfill(status=404, body='No game asset in this fixture'),
        '**/api/prefetch_thumbs': lambda route: route.fulfill(json={'ok': True, 'cached': []}),
    }
    for pattern, action in routes.items():
        page.route(pattern, action)
    try:
        page.goto(url)
        page.wait_for_function("window.AtelierSearch && window.atelierProject?.() && document.querySelector('#grid-area .card')")
        search = page.locator('#search-input')
        scope = page.locator('#search-scope')
        review = page.locator('#install-btn')
        page.wait_for_function("document.querySelectorAll('#sidebar-list .sb-item').length === 394")
        selected = page.evaluate('Object.values(sidebarData).filter(x=>x.selected).map(x=>x.game_rel)')
        assert len(selected) == 394
        for count in (119, 120, 121):
            data['count'] = count
            # Seed at a named folder; the departure and return use the real nav control.
            page.evaluate('(path) => pushNav({path})', origin)
            page.wait_for_function(
                'path => _gridStatus === "ready" && nav.path === path && _gridRenderedPath === path', arg=origin)
            if page.evaluate("AtelierSearch.scope()") != 'folder':
                scope.click()
            page.locator('#library-type').select_option('texture')
            search.fill('Midnight')
            card = page.get_by_role('button', name='Fixture Midnight 077', exact=True)
            # Beyond the live window a locator cannot scroll a detached card.
            # Use the same keyboard path available from the visible results.
            page.locator('#grid-area button.card').first.focus()
            page.keyboard.press('End')
            for _ in range(43):
                if card.count() and card.evaluate('el => document.activeElement === el'):
                    break
                page.keyboard.press('ArrowLeft')
            expect(card).to_be_focused()
            assert card.evaluate(FOCUS_IN_VIEW)
            page.evaluate('(path) => pushNav({path})', destination)
            page.wait_for_function('path => _gridStatus === "ready" && _gridRenderedPath === path', arg=destination)
            page.locator('#btn-back').press('Enter')
            page.wait_for_function('path => _gridStatus === "ready" && _gridRenderedPath === path', arg=origin)
            expect(search).to_have_value('Midnight')
            expect(page.locator('#library-type')).to_have_value('texture')
            expect(card).to_be_focused()
            assert card.evaluate(FOCUS_IN_VIEW), f'{count} assets: the restored focus is clipped'
            assert page.evaluate('Object.values(sidebarData).filter(x=>x.selected).map(x=>x.game_rel)') == selected
            if capture:
                page.screenshot(path=str(report / f'benchmark-visible-return-{count}.png'), animations='disabled')
        tray = page.locator('#sidebar')
        rows = tray.locator('#sidebar-list .sb-item')
        summary = tray.get_by_text('394 included · 0 visible with this search', exact=True)
        expect(summary).to_be_in_viewport(ratio=1)
        expect(rows).to_have_count(0)
        expect(tray.locator('#sidebar-list')).to_be_empty()
        duplicates = tray.locator(':is(#tray-composition, #sel-count, .tray-filter-summary):visible')
        expect(duplicates).to_have_count(0)
        expect(tray.get_by_role('status')).to_have_count(1)
        show = tray.get_by_role('button', name='Show included edits', exact=True)
        expect(show).to_be_in_viewport(ratio=1)
        expect(tray.get_by_role('button', name='Clear filter', exact=True)).to_have_count(0)
        expect(review).to_have_accessible_description('394 included · 0 visible with this search')
        show.press('Enter')
        expect(rows).to_have_count(394)
        assert rows.evaluate_all('rows => rows.map(row => row.dataset.gameRel)') == selected
        expect(search).to_have_value('Midnight')
        expect(page.locator('#library-type')).to_have_value('texture')
        expect(scope).to_have_text('This folder')
        restore = tray.get_by_role('button', name='Return to filtered tray')
        expect(restore).to_be_focused()
        expect(tray.locator('#tray-hidden-included')).to_have_text('Showing 394 included edits')
        assert restore.evaluate(FOCUS_IN_VIEW)
        if capture:
            page.screenshot(path=str(report / 'benchmark-local-included.png'), animations='disabled')
        page.keyboard.press('Space')
        expect(rows).to_have_count(0)
        expect(summary).to_be_in_viewport(ratio=1)
        expect(show).to_be_focused()
        assert show.evaluate(FOCUS_IN_VIEW)
        assert page.evaluate('Object.values(sidebarData).filter(x=>x.selected).map(x=>x.game_rel)') == selected
        review.press('Enter')
        overlay = page.locator('#export-review-overlay')
        expect(overlay).to_be_visible()
        expect(overlay.get_by_text('394 of 394 included', exact=True)).to_be_visible()
        page.keyboard.press('Escape')
        expect(page.locator('#export-review-overlay')).to_be_hidden()
        expect(review).to_be_focused()
        assert review.evaluate(FOCUS_IN_VIEW)
        assert not exports, 'Opening and dismissing review must not export'
        assert not selections and page.evaluate('_selectionSaves.size === 0'), 'Filtering must never write a selection'
        assert not problems, problems
        checks.append('One tray summary; keyboard Show included edits reveals the same 394 paths and returns '
                      'to zero matches without clearing search or changing Review')
        checks.append('Across 119/120/121 Library results, keyboard Back returns visibly to the filtered item with 394 edits intact; Review returns to its opener without exporting')
    finally:
        for pattern, action in routes.items():
            page.unroute(pattern, action)
