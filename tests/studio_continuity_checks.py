# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Real Studio entry points in Chromium; generated geometry and gated art, no game files.

python tests/studio_continuity_checks.py --report-dir <new directory>
"""
from contextlib import contextmanager
from io import BytesIO
import argparse
import json
import os
from pathlib import Path
import tempfile
import threading
from urllib.parse import urlparse, parse_qs

from PIL import Image
from playwright.sync_api import sync_playwright, expect

from browser_smoke import Quiet, ROOT
from studio_drag_probe import drag_probe
from browser_startup import enter_library_on_startup
from viewport_motion_checks import HOOK as MOTION
from assembly_browser_checks import HOOK as MANNEQUIN


def png(width=48, height=48, alpha=255):
    out = BytesIO()
    Image.new("RGBA", (width, height), (80, 120, 210, alpha)).save(out, 'PNG')
    return out.getvalue()


COSTUMES = [
    dict(name=f"Night at the Museum / Midnight Edition {n:02d}",
         path=f'Characters/1029/{1029000+n}', icon=f'/api/catalogue/thumbnail/{1029000+n}')
    for n in range(1, 8)
]


@contextmanager
def studio():
    with tempfile.TemporaryDirectory(prefix='atelier-studio-review-') as data:
        os.environ['ATELIER_DATA_DIR'] = data
        from atelier.web import routes as routes
        from atelier.web.app import local_server
        routes._get_latest_usmap_from_github = lambda: None
        Path(routes.PROJECTS_ROOT, 'Smoke A').mkdir(parents=True)
        routes.set_active_project('Smoke A')
        server = local_server(routes.app, Quiet)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                context = browser.new_context(viewport={'width': 1024, 'height': 768})
                assert context.request.get(f'http://127.0.0.1:{server.server_port}' + server.session.launch_path).ok
                enter_library_on_startup(context)
                context.route('https://**', lambda r: r.abort())
                context.route('**/api/**', fixtures)
                try:
                    yield context, f'http://127.0.0.1:{server.server_port}'
                finally:
                    browser.close()
        finally:
            server.shutdown()
            server.server_close()


def fixtures(route):
    url = urlparse(route.request.url)
    path = url.path
    skin = parse_qs(url.query).get('skin_id', ['1029001'])[0]
    payload = {
        '/api/update_check': {'available': False},
        '/api/setup_status': {'configured': True},
        '/api/download_usmap': {'ok': True, 'path': 'fixture.usmap'},
        '/api/prereqs': {'issues': []},
        '/api/browse': [dict(type='folder', name='Characters', rel_path='Characters', count=1)],
        '/api/index_warnings': {'failed': []},
        '/api/stale_mips': {'ok': True, 'count': 0},
        '/api/usmap_update_check': {'ok': True},
        '/api/catalogue/status': {'updating': False, 'portraits': 803},
        '/api/catalogue/library': {'heroes': [dict(name='Magik', path='Characters/1029', skins=COSTUMES)]},
        '/api/audio/labels/sheet': {'ok': True, 'labels': 0, 'cached': False},
        '/api/skin_meshes': [{'game_rel': f'Characters/1029/{skin}/Meshes/SK_Studio', 'name': 'Mannequin', 'kind': 'body'}],
        '/api/idle_animations': {'ok': True, 'animations': []},
        '/api/browse_material_dirs': {'dirs': []},
    }.get(path)
    if payload is not None:
        return route.fulfill(json=payload)
    if path.startswith('/api/catalogue/thumbnail/') or path.endswith('/avatar'):
        return route.fulfill(body=png(), content_type='image/png')
    if path.startswith('/api/catalogue/'):
        return route.fulfill(status=404, body='Missing optional artwork')
    route.continue_()


def start(context, url, hook, errors):
    page = context.new_page()
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.route('**/static/viewport.js', lambda r: r.fulfill(
        body=(ROOT / 'gui/viewport.js').read_text(encoding='utf-8') + hook, content_type='text/javascript'))
    page.goto(url)
    page.wait_for_selector('.roster-skin')
    page.wait_for_function('!!window.AtelierViewport')
    page.evaluate('document.fonts.ready')
    return page


def identity(context, url, report):
    errors, records, held, late = [], [], [], []
    page = start(context, url, MOTION, errors)
    page.evaluate("""() => {
      window.__previewJobs = [];
      window.AtelierJobs = {...window.AtelierJobs, beginLocal(kind, label, project) {
        const entry = {kind, label, project, stages:[], end:[]}; __previewJobs.push(entry);
        return {update:message=>entry.stages.push(message), finish:(state, message)=>entry.end.push(state)};
      }};
    }""")
    page.route('**/api/catalogue/icon/*', lambda route: held.append(route))
    page.route('**/api/catalogue/hero/*/logo', lambda route: held.append(route))
    variants = [(800, 1200, 255), (900, 1600, 255), (1600, 900, 255), (640, 1138, 0), None, 'late']

    def poster(route):
        variant = variants[int(urlparse(route.request.url).path[-1])-1]
        if variant == 'late':
            late.append(route)
        elif variant:
            route.fulfill(body=png(*variant), content_type='image/png')
        else:
            route.fulfill(status=404, body='Not available')

    page.route('**/api/catalogue/fullskin/**', poster)
    for i, variant in enumerate(variants):
        width, height = (900, 600) if i % 2 else (1024, 768)
        page.set_viewport_size({'width': width, 'height': height})
        theme = 'dark' if i % 2 else 'light'
        page.locator('#settings-theme').select_option(theme, force=True)
        tile = page.locator('.roster-skin').nth(i)
        tile.focus()
        tile.press('Enter')
        page.wait_for_function('n => __viewportMotion.state().modelRequests === n', arg=i+1)
        title = page.locator('#viewport-title')
        x = title.bounding_box()['x']
        thumb = page.locator('#viewport-skin-icon').evaluate("""(img, n) =>
          !img.hidden && img.naturalWidth > 0 && img.getAttribute('src').endsWith('/' + (1029000 + n))""", i+1)
        page.wait_for_function("document.querySelector('#viewport-hero-logo').getAttribute('src')")
        while held:
            held.pop().fulfill(body=png(), content_type='image/png')
        if isinstance(variant, tuple):
            page.wait_for_selector('.vp-poster img')
        while held:
            held.pop().fulfill(body=png(), content_type='image/png')
        page.wait_for_function('!document.querySelector("#viewport-hero-logo").hidden', timeout=4000)
        bounds = page.evaluate("""() => {
          const p = document.querySelector('.vp-poster img')?.getBoundingClientRect();
          const r = document.querySelector('#viewport-loading').getBoundingClientRect();
          return !p || (p.y >= r.y && p.bottom <= r.bottom && p.x >= r.x && p.right <= r.right &&
            Math.abs(p.left + p.right - r.left - r.right) <= 2 && Math.abs(p.top + p.bottom - r.top - r.bottom) <= 2);
        }""")
        if i < 2:
            page.screenshot(path=str(report / f'loading-{width}.png'), animations='disabled')
        page.evaluate('i => __viewportMotion.model(i)', i)
        page.wait_for_selector('#viewport-loading', state='hidden')
        page.evaluate('__viewportMotion.settleMaterials()')
        while late:
            late.pop().fulfill(body=png(900, 1600), content_type='image/png')
        page.wait_for_function("""() => {
          __viewportMotion.settleMaterials(); return !document.querySelector('#viewport-appearance:not([hidden])');
        }""", timeout=5000)
        assert not page.locator('.vp-poster').count()
        assert title.text_content().endswith(COSTUMES[i]['name'])
        records.append({'width': width, 'variant': variant, 'thumb': thumb, 'bounds': bounds,
                        'drift': abs(x - title.bounding_box()['x']), 'title': title.get_attribute('aria-label')})
        page.keyboard.press('Escape')
        expect(tile).to_be_focused()
        expect(tile).to_be_in_viewport()
    # Supersede A while the mesh is still pending. The last completion is stale.
    page.evaluate("() => { window.stale = AtelierViewport.open('1029001', 'A'); }")
    page.wait_for_function('__viewportMotion.state().modelRequests === 7', timeout=5000)
    page.evaluate("() => { window.latest = AtelierViewport.open('1029002', 'B'); }")
    page.wait_for_function('__viewportMotion.state().modelRequests === 8')
    page.evaluate('__viewportMotion.model(7); latest')
    page.evaluate('__viewportMotion.model(6); stale')
    while held:
        held.pop().fulfill(body=png(), content_type='image/png')
    assert page.locator('#viewport-title').text_content().endswith('02')
    assert page.locator('#viewport-skin-icon').get_attribute('src').endswith('/1029002')
    page.evaluate('__viewportMotion.configure({skinList:[]})')
    page.evaluate("AtelierViewport.open('1029003', 'Missing body')")
    jobs = page.evaluate('__previewJobs.filter(item => item.kind === "preview")')
    assert [job['end'] for job in jobs] == [['succeeded']] * 6 + [['cancelled'], ['succeeded'], ['failed']], jobs
    assert all(job['project'] == 'Smoke A' and job['stages'] for job in jobs), jobs
    while held:
        held.pop().fulfill(body=png(), content_type='image/png')
    page.evaluate("AtelierViewport.close()")
    page.unroute_all(behavior='wait')
    page.close()
    print('Identity:', json.dumps(records), flush=True)
    assert not errors, errors
    assert all(r['drift'] <= 1 and r['bounds'] and r['thumb'] and r['title'] for r in records), records
    return records


TEXTURE = 'Characters/1029/1029001/Textures/10290/T_Shared_D'


def editing(context, url, report):
    errors, writes, items = [], [], []
    page = start(context, url, MANNEQUIN + """
      window.__studioState = () => ({generation, materialGeneration, skin:meshSkin,
        camera:camera.position.toArray(), target:controls.target.toArray(), edited, selectedMaterial,
        preview:recolour.previewing(), decodes:window.__assemblyDecodes, material:matData[selectedMaterial]?.game_rel});
      window.__picks = []; document.addEventListener('atelier:studio-selection', event => __picks.push(event.detail));
    """, errors)

    def materials(route):
        result = {}
        for model in route.request.post_data_json['meshes']:
            for slot in model['slots']:
                index = slot['material_index']
                path = TEXTURE.replace('10290/', f'{10290 + index}/')
                result[slot['key']] = dict(
                    game_rel='Materials/' + slot['name'], mesh_game_rel=model['game_rel'],
                    slot_name=slot['name'], slot_index=index, mapping_via='imports' if index != 3 else 'name',
                    colors=[{'name': 'BaseTint', 'rgba': [.1, .3, .65, 1]}], scalars=[],
                    textures={'BaseColor': path}, texture_roles={'basecolor': path}, tex_ver={path: '0'},
                    texture_sources=[{'game_rel': path, 'role': 'basecolor', 'slot': 'BaseColor',
                                      'url': '/api/texture_png?game_rel=' + path}])
        route.fulfill(json={'ok': True, 'materials': result})

    def save(route):
        data = route.request.post_data_json
        writes.append(data)
        items.append(dict(token='texture-edit', game_rel=data['game_rel'], name='T_Shared_D',
                          file_type='texture', mtime=1, selected=True, opts={}))
        route.fulfill(json={'ok': True, 'token': 'texture-edit', 'game_rel': data['game_rel'], 'ver': '2'})

    page.route('**/api/imported', lambda r: r.fulfill(json=items))
    page.route('**/api/skin_materials', materials)
    page.route('**/api/texture_recolour', save)
    page.route('**/api/texture_recolour?*', lambda r: r.fulfill(json={'ok': True, 'recipe': None, 'edited': False}))
    page.route('**/api/texture_recolour/detect', lambda r: r.fulfill(json={'ok': True, 'colours': ['#2050FF', '#1923AF']}))
    page.route('**/api/assembly_references', lambda r: r.fulfill(json={'ok': True, 'effects': []}))
    page.route('**/api/texture_recolour/preview', lambda r: r.fulfill(
        body=png(), content_type='image/png', headers={'X-Atelier-Recolour': 'a'*64}))
    for pattern in ('texture_png?*', 'assembly_thumbnail?*'):
        page.route('**/api/' + pattern, lambda r: r.fulfill(body=png(), content_type='image/png'))
    page.route('**/api/dye_info?*', lambda r: r.fulfill(json={'dyeable': False}))
    page.route('**/api/material_original?*', lambda r: r.fulfill(json={'ok': True, 'colors': [],
                                                                   'textures': {'BaseColor': TEXTURE},
                                                                   'texture_roles': {'basecolor': TEXTURE}}))
    page.route('**/api/project/workspace', lambda r: r.fulfill(json={'ok': True, 'workspace': {}}))
    page.locator('#page-workspace').click()
    page.locator('.workspace-costume').first.click()
    page.wait_for_function("document.querySelector('#viewport-canvas').getAttribute('aria-busy') === 'false'")
    page.emulate_media(reduced_motion='reduce')
    page.set_viewport_size({'width': 900, 'height': 600})
    switch = page.locator('#viewport-inspector-mode')
    mode_menu = page.locator('#viewport-model-menu > summary')
    colours = page.locator('[data-studio-open="material"]')
    mode_menu.scroll_into_view_if_needed()
    expect(mode_menu).to_be_in_viewport(ratio=1)
    colours.click()
    assert not page.evaluate('__picks')
    page.locator('#viewport-recolour-part').select_option(index=1)
    page.wait_for_selector('.vp-recolour-region')
    path = page.locator('.vp-recolour-path .vp-recolour-file')
    assert not path.is_visible(), 'Beginner inspector exposes mounted path'
    details = page.locator('.vp-recolour-path summary')
    expect(details).to_contain_text('10290')
    details.press('Enter')
    expect(path).to_have_text(TEXTURE)
    details.press('Enter')
    expect(page.get_by_role('tab').filter(has_text='Colour regions')).to_have_attribute('aria-selected', 'true')
    page.get_by_role('tab', name='Whole texture').click()
    page.get_by_role('slider', name='Strength').fill('67')
    page.wait_for_function('!!__studioState().preview')
    camera = page.locator('#viewport-canvas')
    camera.focus()
    camera.press('Shift+ArrowRight')
    page.wait_for_function('!__assembly.state().raf')
    before = page.evaluate('__studioState()')
    snap = page.evaluate('AtelierViewport.sessionSelection()')
    assert snap and snap['slot_index'] == 0, snap
    for i in range(4):
        mode_menu.press('Enter')
        switch.scroll_into_view_if_needed()
        expect(switch).to_be_in_viewport(ratio=1)
        switch.press('Enter')
        expect(colours).to_be_focused()
        expect(switch).to_have_text('Use guided recolouring' if i % 2 == 0 else 'Use Assembly tools')
        if i < 2:
            page.screenshot(path=str(report / f'editor-900-{i}.png'))
        expect(page.locator('#viewport-box .vp-recolour-apply')).to_be_in_viewport(ratio=1)
        expect(page.get_by_role('slider', name='Strength')).to_have_value('67')
        assert not writes
        current = page.evaluate('__studioState()')
        for vector in ('camera', 'target'):
            assert max(abs(x-y) for x, y in zip(current[vector], before[vector])) < 1e-8, (before, current)
            current[vector] = before[vector]
        assert current == before, (before, current)
        assert page.evaluate('AtelierViewport.sessionSelection()') == snap
    assert not page.evaluate("s=>AtelierViewport.restoreSelection({...s, project:'Wrong'})", snap)
    assert not page.evaluate("s=>AtelierViewport.restoreSelection({...s, slot_index:99})", snap)
    page.locator('.vp-recolour-undo').click()
    page.wait_for_function('!__studioState().preview')
    assert not writes
    assert page.evaluate('s=>AtelierViewport.restoreSelection(s)', snap)
    assert page.evaluate('AtelierViewport.sessionSelection()') == snap
    page.set_viewport_size({'width':1024, 'height':768})
    page.get_by_role('tab', name='Whole texture').click()
    strength = page.get_by_role('slider', name='Strength')
    strength.scroll_into_view_if_needed()
    initial = strength.input_value()
    bounds = strength.bounding_box()
    y = bounds['y'] + bounds['height'] * .5
    page.mouse.move(bounds['x'] + bounds['width'] * .95, y)
    page.mouse.down()
    page.mouse.move(bounds['x'] + bounds['width'] * .15, y, steps=8)
    page.mouse.up()
    expect(strength).not_to_have_value(initial)
    strength.press('Control+z')
    expect(strength).to_have_value(initial)
    assert not writes
    drag_probe(page, strength, 'recolour-strength')
    strength.fill('55')
    rail = page.locator('#viewport-task-rail')
    apply = rail.get_by_role('button', name='Apply recolour')
    expect(apply).to_be_in_viewport(ratio=1)
    expect(rail.locator('button:enabled:visible')).to_have_count(1)
    page.screenshot(path=str(report / 'next-apply.png'))
    apply.press('Enter')
    page.get_by_role('button', name='Apply everywhere').click()
    expect(page.locator('#viewport-recolour-footer [role=status]')).to_have_text('Applied to project')
    expect(rail.locator('#workspace-review')).to_be_enabled()
    expect(rail.locator('button:enabled:visible')).to_have_count(1)
    expect(page.locator('#workspace-dock-title')).to_have_text('Mod tray')
    expect(page.locator('#workspace-dock-status')).to_have_text('1 of 1 included')
    page.screenshot(path=str(report / 'next-review.png'))
    colours.click()
    expect(page.locator('#workspace-review')).to_be_visible()
    expect(rail.locator('#workspace-review')).to_have_count(0)
    colours.click()
    expect(rail.locator('#workspace-review')).to_be_enabled()
    check = page.locator('.workspace-slot-check').first
    check.press('Space')
    expect(page.locator('#workspace-dock-status')).to_have_text('0 of 1 included')
    expect(page.locator('#workspace-review')).to_be_disabled()
    expect(check).to_be_focused()
    assert len(writes) == 1 and writes[0]['strength'] == .55, writes
    assert writes[0]['review'] == 'a'*64 and writes[0]['replace'] is False
    camera.press('c')
    split = page.locator('#viewport-wipe-range')
    expect(split).to_be_visible()
    split.fill('34')
    split.press('c')
    expect(split).not_to_be_visible()
    camera.press('c')
    expect(split).to_have_value('34')
    split.press('ArrowRight')
    expect(split).to_have_value('35')
    split.press('0')
    expect(split).to_have_value('50')
    assert page.evaluate('AtelierViewport.sessionSelection()') == snap
    drag_probe(page, split, 'studio-split')
    drag_probe(page, split, 'studio-wipe', handle=page.locator('#viewport-wipe-line'), area=page.locator('#viewport-stage'))
    page.close()
    assert not errors, errors
    print('Editing:', before, snap, flush=True)
    return {'selection': snap, 'state': before}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report-dir', required=True, type=Path)
    parser.add_argument('--only', choices=['identity', 'editing'])
    args = parser.parse_args()
    args.report_dir.mkdir(exist_ok=True, parents=True)
    with studio() as (context, url):
        results = {fn.__name__: fn(context, url, args.report_dir) for fn in (identity, editing)
                   if not args.only or args.only == fn.__name__}
    (args.report_dir / 'results.json').write_text(json.dumps(results, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
