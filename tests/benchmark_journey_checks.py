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
    exports = []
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
        review.press('Enter')
        expect(page.locator('#export-review-overlay')).to_be_visible()
        page.keyboard.press('Escape')
        expect(page.locator('#export-review-overlay')).to_be_hidden()
        expect(review).to_be_focused()
        assert review.evaluate(FOCUS_IN_VIEW)
        assert not exports, 'Opening and dismissing review must not export'
        assert not problems, problems
        checks.append('Across 119/120/121 Library results, keyboard Back returns visibly to the filtered item with 394 edits intact; Review returns to its opener without exporting')
    finally:
        for pattern, action in routes.items():
            page.unroute(pattern, action)
