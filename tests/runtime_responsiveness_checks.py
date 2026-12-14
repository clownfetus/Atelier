"""Library regressions in browser_smoke's real source UI, with controlled project data."""
from playwright.sync_api import expect

from tray_motion_checks import tray_fixture


def route_ownership(context, url, checks):
    with tray_fixture(context, url) as (page, items, writes):
        page.route('**/api/material_changes?*', lambda r: r.fulfill(json={'ok': True, 'changes': []}))
        page.route('**/api/browse?*', lambda r: r.fulfill(json=[
            dict(type='folder', name=name, rel_path=name) for name in ('Textures', 'Materials')]))
        page.evaluate("pushNav({path:'Textures'})")
        page.locator('#grid-area [data-library-path="Materials"]').click()
        page.wait_for_function("_gridRenderedPath === 'Materials'")
        for count in (0, 50, 394):
            items[:] = [dict(token=str(i), name=f'Edit {i}', game_rel=f'Fixture/{i}', file_type='mesh',
                             selected=i % 3 != 0) for i in range(count)]
            page.evaluate('loadSidebar()')
            before = page.evaluate('JSON.stringify(_captureExportReview())')
            watch = page.evaluate_handle("""() => {
              const removed = {tray:0, dock:0, signals:0, root:0}, observers = [];
              for (const [key, id] of [['tray','sidebar-list'], ['dock','workspace-dock-list']]) {
                const observer = new MutationObserver(mutations => {
                  for (const m of mutations) removed[key] += m.removedNodes.length;
                });
                observer.observe(document.getElementById(id), {childList:true});
                observers.push(observer);
              }
              const root = new MutationObserver(changes => removed.root += changes.length);
              root.observe(document.documentElement, {attributes:true, attributeFilter:['data-library-direction']});
              const signal = () => ++removed.signals;
              window.addEventListener('atelier:project-assets', signal);
              return () => {
                observers.forEach(observer => observer.disconnect()); root.disconnect();
                window.removeEventListener('atelier:project-assets', signal);
                return removed;
              };
            }""")
            for direction, folder in (('back', 'Textures'), ('forward', 'Materials')):
                page.locator('#btn-' + direction).click()
                page.wait_for_function('path => _gridRenderedPath === path && _gridStatus === "ready"', arg=folder)
            assert watch.evaluate('finish => finish()') == dict(tray=0, dock=0, signals=0, root=0), count
            assert page.evaluate("AtelierModTray.items().filter(i=>i.selected).map(i=>i.game_rel)") == [
                item['game_rel'] for item in items if item['selected']]
            assert page.evaluate('JSON.stringify(_captureExportReview())') == before
            assert not writes
        checks.append('Back and Forward preserve selection and do not touch tray or dock rows, announce edits '
                      'or set root direction with 0, 50 and 394 edits')


def run_runtime_responsiveness_checks(context, url, checks):
    route_ownership(context, url, checks)
