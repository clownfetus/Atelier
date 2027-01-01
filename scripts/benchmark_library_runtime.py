# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Development-only Library runtime probe. See docs/library-runtime-benchmark.md."""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import statistics
import sys
import tempfile
import threading
from urllib.parse import urlsplit
from wsgiref.simple_server import WSGIRequestHandler

from playwright.sync_api import sync_playwright


class Quiet(WSGIRequestHandler):
    def log_message(self, *_):
        pass


def fixture(route):
    key = urlsplit(route.request.url).path.rsplit('/', 1)[-1]
    response = {
        'update_check': {'available': False}, 'setup_status': {'configured': True},
        'prereqs': {'issues': []}, 'library': {'heroes': []}, 'asset_selection': {'ok': True},
        'browse': [dict(type='folder', name=name, rel_path=name) for name in ('Textures', 'Materials')],
        'status': {'updating': False, 'portraits': 803}, 'index_warnings': {'failed': []},
        'material_changes': {'ok': True, 'changes': []},
    }.get(key)
    if response is None:
        route.continue_()
    else:
        route.fulfill(json=response)


def enter(browser, url, cookies):
    context = browser.new_context(viewport={'width': 1280, 'height': 800}, reduced_motion='no-preference')
    context.route('**/api/**', fixture)
    context.route('https://**', lambda route: route.fulfill(json={}))
    context.add_cookies(cookies)
    page = context.new_page()
    page.goto(url)
    page.wait_for_function('window.AtelierMeshEdit && window.AtelierJobs && atelierProject() === "Smoke A"')
    page.locator('#project-overlay').wait_for(state='hidden')
    page.locator('#settings-motion').select_option('full', force=True)
    page.wait_for_selector('#grid-area .card')
    page.evaluate("""() => {
      window.sample = {tray:0, dock:0, signals:0, reveals:0};
      const now = () => performance.now();
      let start = 0;
      const begin = () => {
        start = now();
        const entry = window.sample = {events: [], longTasks: [], tray:0, dock:0, signals:0, reveals:0};
        requestAnimationFrame(() => {
          entry.frame1 = now() - start;
          requestAnimationFrame(() => entry.frame2 = now() - start);
        });
      };
      document.addEventListener('click', e => {
        if (!e.target.closest('#btn-back,#btn-forward')) return;
        begin();
        document.addEventListener('click', () => sample.handler = now() - start, {once:true});
      }, true);
      document.addEventListener('keydown', begin, true);
      document.addEventListener('input', () => sample.inputStart = now(), true);
      window.addEventListener('input', () => sample.handler = now() - sample.inputStart);
      new PerformanceObserver(list => {
        for (const e of list.getEntries()) {
          if (e.name === 'click' || e.name === 'keydown')
            sample.events?.push({name:e.name, duration:e.duration, processing:e.processingEnd-e.processingStart});
        }
      }).observe({type:'event', durationThreshold:16});
      new PerformanceObserver(list => {
        for (const e of list.getEntries()) sample.longTasks?.push(e.duration);
      }).observe({type:'longtask'});
      new MutationObserver(() => {
        if (!start) return;
        if (_gridStatus === 'ready') sample.ready = now() - start;
        else if (_gridStatus === 'loading') sample.busy = now() - start;
      }).observe(document.getElementById('grid-area'), {attributes:true,attributeFilter:['aria-busy']});
      for (const [key,id] of [['tray','sidebar-list'],['dock','workspace-dock-list']]) {
        new MutationObserver(records => {
          for (const record of records) sample[key] += record.removedNodes.length;
        }).observe(document.getElementById(id), {childList:true});
      }
      window.addEventListener('atelier:project-assets', () => sample.signals++);
      const animate = Element.prototype.animate;
      Element.prototype.animate = function(...args) {
        if (this.matches('img[data-game-rel]')) ++sample.reveals;
        return animate.apply(this, args);
      };
    }""")
    return page


def routes(page, trials):
    page.evaluate("""async () => {
      await pushNav({path:'Textures'});
      await pushNav({path:'Materials'});
    }""")
    page.wait_for_timeout(900)
    results = []
    for size in (0, 50, 394):
        page.evaluate("""size => {
          sidebarData = Object.fromEntries(Array.from({length:size}, (_,i) => ['r'+i, {
            token:'r'+i, name:'Edit '+i, game_rel:'Fixture/'+i, file_type:'mesh', char_name:'Fixture', selected:true
          }]));
          renderSidebar();
        }""", size)
        page.wait_for_timeout(1000)
        for i in range(trials):
            direction = 'forward' if i % 2 else 'back'
            page.locator('#btn-' + direction).click()
            page.wait_for_function("sample.ready != null && sample.frame2 != null")
            page.wait_for_timeout(360)
            results.append(dict(size=size, direction=direction, **page.evaluate('sample')))
    return results


def refinements(page, trials):
    page.evaluate("""() => {
      const png = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl6mXcAAAAASUVORK5CYII=';
      nav = {path:'Fixture/Textures'};
      allItems = Array.from({length:250}, (_,i) => {
        const name = (i<120 ? 'T_X_Z_' : i===120 ? 'T_X_Y_' : 'T_W_') + String(i).padStart(3,'0');
        const path = nav.path+'/'+name;
        return {type:'asset', file_type:'texture', name, game_rel:path, rel_path:path, thumbnail:png};
      });
      AtelierLibraryTools.resetFilters(false);
      const start = performance.now();
      buildGrid(allItems.map(_makeCard));
      const images = [...document.querySelectorAll('#grid-area img[data-game-rel]')];
      window.initialDecode = Promise.all(images.map(img => img.decode())).then(() => ({
        mounted: images.length, timeFromBuild: performance.now() - start
      }));
    }""")
    page.wait_for_timeout(570)
    page.locator('#search-scope').click()
    field = page.locator('#search-input')
    field.fill('T_X_')
    page.wait_for_timeout(670)
    session = page.context.new_cdp_session(page)
    session.send('Performance.enable')

    def snapshot():
        return {entry['name']: entry['value'] for entry in session.send('Performance.getMetrics')['metrics']
                if entry['name'] in ('LayoutDuration', 'RecalcStyleDuration', 'TaskDuration', 'ScriptDuration')}

    results = []
    for i in range(trials * 2):
        before = snapshot()
        field.press('Backspace' if i % 2 else 'z')
        page.wait_for_timeout(340)
        data = page.evaluate("""() => ({
          ...sample, size:parseInt(document.getElementById('library-count').textContent, 10),
          mounted:document.querySelectorAll('#grid-area img[data-game-rel]').length
        })""")
        if data['size'] != (121 if i % 2 else 120):
            raise RuntimeError(f"Expected alternating 120/121 items, got {data['size']}")
        data['work'] = {key: (value - before[key]) * 1000 for key, value in snapshot().items()}
        results.append(data)
    return results


def summary(probe, rows):
    def stats(values):
        ordered = sorted(values)
        return {'median': round(statistics.median(ordered), 1),
                'p95': round(ordered[math.ceil(.95 * len(ordered)) - 1], 1)}

    for size in sorted({r['size'] for r in rows}):
        group = [r for r in rows if r['size'] == size]
        name = 'click' if probe == 'routes' else 'keydown'
        events = [e['duration'] for r in group for e in r['events'] if e['name'] == name]
        # Chrome reports no Event Timing entry for an event below its floor.
        # Use sentinels only to compute ranks. Never print them as measured zero.
        missing = len(group) - len(events)
        ranks = sorted([-1] * missing + events)
        p95 = ranks[math.ceil(.95 * len(ranks)) - 1]
        result = {'handler': stats([r['handler'] for r in group]), 'eventsReported': len(events),
                  'nextPaintP95': p95 if p95 >= 0 else 'not observable'}
        if probe == 'routes':
            result.update(ready=stats([r['ready'] for r in group]),
                          maxDetach=max(r['tray'] + r['dock'] for r in group))
        else:
            result.update(maxMounted=max(r['mounted'] for r in group),
                          maxReveals=max(r['reveals'] for r in group))
        print(probe, size, result, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--trials', type=int, default=30, help='Repetitions per size')
    parser.add_argument('--probe', choices=['routes', 'refinements', 'both'], default='both')
    parser.add_argument('--out', type=Path, required=True, help='New JSON file; will not overwrite an existing file')
    args = parser.parse_args()
    if args.trials < 1 or not (args.source / 'atelier/web/routes.py').is_file() or args.out.exists():
        parser.error('Use positive trials, an Atelier checkout and a new output path')
    sys.path.insert(0, str(args.source.resolve()))
    with tempfile.TemporaryDirectory(prefix='atelier-library-benchmark-') as data:
        os.environ['ATELIER_DATA_DIR'] = data
        from atelier.web import routes as api
        from atelier.web.app import local_server

        if not Path(api.PROJECTS_ROOT).resolve().is_relative_to(Path(data).resolve()):
            raise RuntimeError('Expected an isolated projects directory')
        api._get_latest_usmap_from_github = lambda: None
        Path(api.PROJECTS_ROOT, 'Smoke A').mkdir(parents=True)
        api.set_active_project('Smoke A')
        with local_server(api.app, Quiet) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch()
                    output = {'browser': browser.version, 'trials': args.trials}
                    for probe in (routes, refinements):
                        if args.probe not in ('both', probe.__name__):
                            continue
                        page = enter(browser, f'http://127.0.0.1:{server.server_port}', [
                            dict(name=f'atelier_{server.server_port}', value=server.session.token,
                                 domain='127.0.0.1', path='/api/', httpOnly=True, sameSite='Strict')])
                        output['appearance'] = page.evaluate('({...document.documentElement.dataset})')
                        rows = output[probe.__name__] = probe(page, args.trials)
                        if probe is refinements:
                            output['initialDecode'] = page.evaluate('initialDecode')
                        summary(probe.__name__, rows)
                        page.context.close()
                    browser.close()
            finally:
                server.shutdown()
        with args.out.open('x', encoding='utf-8') as stream:
            json.dump(output, stream, indent=2)


if __name__ == '__main__':
    main()
