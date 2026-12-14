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
from wsgiref.simple_server import make_server

from PIL import Image
from playwright.sync_api import sync_playwright, expect

from browser_smoke import Quiet, ROOT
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
        from atelier.web.app import _ThreadingWSGIServer
        routes._get_latest_usmap_from_github = lambda: None
        Path(routes.PROJECTS_ROOT, 'Smoke A').mkdir(parents=True)
        routes.set_active_project('Smoke A')
        server = make_server('127.0.0.1', 0, routes.app, _ThreadingWSGIServer, Quiet)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                context = browser.new_context(viewport={'width': 1024, 'height': 768})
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
    page.close()
    print('Identity:', json.dumps(records), flush=True)
    assert not errors, errors
    assert all(r['drift'] <= 1 and r['bounds'] and r['thumb'] and r['title'] for r in records), records
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report-dir', required=True, type=Path)
    args = parser.parse_args()
    args.report_dir.mkdir(exist_ok=True, parents=True)
    with studio() as (context, url):
        results = {'identity': identity(context, url, args.report_dir)}
    (args.report_dir / 'results.json').write_text(json.dumps(results, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
