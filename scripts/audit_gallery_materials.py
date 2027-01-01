# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Audit installed Hero Gallery material groups and capture representative renders.

Run with Atelier's configured ATELIER_DATA_DIR and the development dependencies.
"""

import argparse
from collections import Counter
from contextlib import contextmanager
from functools import partial
from html import escape
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import quote
from wsgiref.simple_server import WSGIRequestHandler

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from atelier.handlers.gallery_material_audit import check_rendered_bindings, collect_materials, group_materials, lobby_meshes
from atelier.storage import atomic_json


_PROBE_PAGE = """<!doctype html><meta charset="utf-8"><title>Gallery material audit</title>
<script type="importmap">{"imports":{"three":"/static/vendor/three/three.module.min.js"}}</script>"""
_VIEWPORT_PROBE = """
window.galleryAudit = {
  open: (skin, name, mesh) => AtelierViewport.open(skin, name, mesh),
  freeze() {
    animation.pause();
    if (raf) { cancelAnimationFrame(raf); raf = 0; }
  },
  render: () => inspection.render(),
  bindings() {
    return Object.fromEntries(Object.entries(matsByName).map(([key, materials]) => [key,
      materials.map(m => ({visible: m.visible, colour: Boolean(m.map), emission: Boolean(m.emissiveMap),
        opacity_map: Boolean(m.alphaMap), opacity: m.opacity, transparent: m.transparent,
        normal: Boolean(m.normalMap), orm: Boolean(m.roughnessMap && m.metalnessMap),
        extra_specular: Boolean(m.gallerySpecularMap && m.userData.galleryShade?.specular),
        material_path: matData[key]?.game_rel || null, cooked_slot_index: matData[key]?.slot_index ?? null,
        effects: Object.keys(m.translucentMaps || {}).filter(name => m.translucentMaps[name])}))]));
  }
};"""


class _QuietRequests(WSGIRequestHandler):
    def log_message(self, *_args):
        pass


@contextmanager
def browser_session():
    from playwright.sync_api import sync_playwright
    from atelier import config
    from atelier.web import routes
    from atelier.web.app import local_server

    project_parent = Path(config.PROJECTS_ROOT).resolve()
    project_parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='Gallery material audit ', dir=project_parent) as directory:
        project = Path(directory).name

        def scoped_app(environ, start_response):
            environ['HTTP_X_ATELIER_PROJECT'] = quote(project)
            return routes.app(environ, start_response)

        with local_server(scoped_app, _QuietRequests) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                with sync_playwright() as pw, pw.chromium.launch() as browser:
                    page = browser.new_page(viewport={'width': 1440, 'height': 1000}, reduced_motion='reduce')
                    base = f'http://127.0.0.1:{server.server_port}'
                    assert page.request.get(base + server.session.launch_path).ok
                    probe = (ROOT / 'scripts/gallery_material_probe.js').read_text(encoding='utf-8')
                    viewport = (ROOT / 'gui/viewport.js').read_text(encoding='utf-8')
                    page.route('https://**', lambda request: request.abort())
                    page.route('**/__audit', lambda request: request.fulfill(body=_PROBE_PAGE, content_type='text/html'))
                    page.route('**/__audit_probe.js',
                               lambda request: request.fulfill(body=probe, content_type='text/javascript'))
                    page.route('**/static/viewport.js',
                               lambda request: request.fulfill(body=viewport + _VIEWPORT_PROBE,
                                                               content_type='text/javascript'))
                    for route, record in {
                        'projects': {'ok': True, 'projects': [{'name': project}], 'active': project},
                        'changelog': {'ok': True, 'unread': False, 'show': False, 'entries': []},
                        'catalogue/status': {'updating': False, 'portraits': 0},
                        'catalogue/library': {'heroes': []},
                        'update_check': {'available': False},
                        'usmap_update_check': {'ok': True},
                    }.items():
                        page.route('**/api/' + route, partial(_reply, record))
                    page.route('**/api/idle_animation', partial(_reply, {'ok': False, 'error': 'Fixed audit pose'}))
                    page.route('**/api/project/workspace/save*', partial(_reply, {'ok': True}))
                    yield page, base
            finally:
                server.shutdown()
                worker.join()


def _reply(data, request):
    request.fulfill(json=data)


def missing_packages(rows):
    from atelier.index import index_lookup
    index = index_lookup()
    for row in rows:
        preview = row['preview']
        missing = sorted({path for path in preview['bindings'].values()
                          if (path + '.uasset').casefold() not in index})
        if missing:
            preview['findings'].append({
                'code': 'texture-unindexed', 'level': 'missing',
                'label': 'A selected texture package is absent from the installed index',
            })
            preview['unindexed_paths'] = missing


def representative_meshes(groups, limit, include):
    """Cover as many flagged input signatures as possible with the requested render budget."""
    remaining = {group['id']: group['priority'] for group in groups if group['priority']}
    candidates = {}
    for group in groups:
        for member in group['members']:
            key = member['skin'], member['mesh']
            candidates.setdefault(key, set()).add(group['id'])

    def best(keys):
        return min(keys, key=lambda key: (-sum(remaining.get(group, 0) for group in candidates[key]), key))

    result = []
    for skin in include:
        keys = [key for key in candidates if key[0] == skin]
        if keys and len(result) < limit:
            key = best(keys)
            result.append(key)
            for group in candidates.pop(key):
                remaining.pop(group, None)
    while candidates and len(result) < limit and remaining:
        key = best(candidates)
        result.append(key)
        for group in candidates.pop(key):
            remaining.pop(group, None)
    return result


def render_samples(page, base, examples, names, output):
    from playwright.sync_api import Error
    results = []
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.on('console', lambda event: errors.append(event.text) if event.type == 'error'
            and ('Shader Error' in event.text or 'VALIDATE_STATUS' in event.text) else None)
    for skin, mesh in examples:
        print(f'Rendering {names.get(skin, skin)}', flush=True)
        record = {'skin': skin, 'mesh': mesh, 'views': {}}
        errors.clear()
        try:
            page.goto(base + '/', wait_until='domcontentloaded', timeout=60000)
            page.wait_for_function('window.galleryAudit && window.atelierProject?.()', timeout=60000)
            if page.locator('#changelog-done').is_visible():
                page.locator('#changelog-done').click()
            page.evaluate('args => void galleryAudit.open(...args)', [skin, names.get(skin, skin), mesh])
            page.wait_for_function("""() => {
              const status = document.querySelector('#viewport-status').textContent;
              const loader = document.querySelector('#viewport-loading-msg').textContent;
              return status === 'Materials ready' || /textures? could not load|no materials matched/i.test(status) ||
                /Failed to load meshes|No meshes found|Error:/.test(loader);
            }""", timeout=180000)
            record['status'] = page.locator('#viewport-status').inner_text()
            if not re.search(r'Materials ready|textures? could not load', record['status']):
                raise ValueError(page.locator('#viewport-loading-msg').inner_text())
            page.evaluate('galleryAudit.freeze()')
            page.locator('#viewport-backdrop').select_option('checker', force=True)
            page.locator('#viewport-lighting').select_option('hero-gallery', force=True)
            page.mouse.move(0, 0)
            tag = f'{skin}-{Path(mesh).name}'
            for view in ('front', 'back'):
                page.locator('#viewport-view').select_option(view, force=True)
                page.evaluate('galleryAudit.render()')
                name = f'{tag}-{view}.png'
                page.locator('#viewport-stage').screenshot(path=output / name, animations='disabled', timeout=60000)
                record['views'][view] = name
            record['runtime'] = page.evaluate('galleryAudit.bindings()')
        except (Error, ValueError) as error:
            record['error'] = str(error).splitlines()[0]
            print(f'  Capture failed: {record["error"]}', flush=True)
        record['render_errors'] = list(errors)
        results.append(record)
    return results


def _report_html(report):
    esc = lambda value: escape(str(value))
    names = report['skin_names']
    groups = report['groups']
    captures = {(item['skin'], item['mesh']): item for item in report['captures'] if item['views']}
    count = Counter(group['priority'] for group in groups)
    covered = sum(group['priority'] > 0 and any((row['skin'], row['mesh']) in captures for row in group['members'])
                  for group in groups)
    scope = f'{len(report["hero_names"])} installed heroes' if 'hero_names' in report else f'Hero {esc(report["hero"])}'
    parts = ['''<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Gallery material audit</title>
<style>
body{font:16px/1.55 system-ui,sans-serif;background:#111722;color:#e4e9f2;margin:0}
main{max-width:1120px;padding:28px;margin:auto}h1,h2{line-height:1.15}a{color:#8fd3ff}
nav,details,figure{border:1px solid #3b475a;border-radius:8px;padding:12px;margin:10px 0}
summary{cursor:pointer;font-weight:600}.muted{color:#bec8d8}.missing{color:#ffad9f}.review{color:#ffdd93}
.captures{display:grid;grid-template-columns:repeat(auto-fit,minmax(270px,1fr));gap:12px}
figure{margin:0}figure img{width:100%;display:block;border-radius:3px;margin:6px 0}
label{margin-right:8px}input,select{font:inherit;color:inherit;background:#242e3f;padding:5px}
ul{padding-left:22px}code{overflow-wrap:anywhere}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:6px 8px;border-bottom:1px solid #3b475a}
</style><main><h1>Gallery material audit</h1>''',
             f'<p>{scope} · {len(report["meshes"])} installed lobby meshes · '
             f'{report["slot_count"]} used slots · {len(groups)} shader and input groups</p>',
             f'<p>{count[3]} groups with missing inputs · {count[2]} unsupported groups · '
             f'{count[1]} groups for visual review · {count[0]} without a coverage flag</p>',
             f'<p>{covered} of {sum(count[level] for level in (1, 2, 3))} flagged groups have a representative render.</p>',
             '<p class="muted">The checks use the current viewport bindings. A review flag identifies an input '
             'or approximation to inspect. The fixed-pose captures use Hero Gallery lighting and a checker backdrop.</p>']
    if report.get('visual_review'):
        parts.append('<h2>Visual review</h2><ul>')
        for item in report['visual_review']:
            links = ''.join(f' · <a href="{esc(url)}">{esc(label)}</a>' for label, url in item.get('views', {}).items())
            parts.append(f'<li><strong>{esc(item["title"])}</strong>. {esc(item["observation"])}{links}</li>')
        parts.append('</ul>')
    if report['catalogue_without_mesh']:
        excluded = ', '.join(f'{names.get(skin, skin)} ({skin})' for skin in report['catalogue_without_mesh'])
        if 'hero_names' in report:
            parts.append(f'<details><summary>{len(report["catalogue_without_mesh"])} catalogue entries without a separate installed lobby body'
                         f'</summary><p class="muted">{esc(excluded)}</p></details>')
        else:
            parts.append(f'<p class="muted">Catalogue entries without a separate installed lobby body in this scan · {esc(excluded)}</p>')
    if report['errors']:
        parts.append('<h2>Mesh read failures</h2><ul>')
        parts.extend(f'<li><code>{esc(item["mesh"])}</code> · {esc(item["error"])}</li>' for item in report['errors'])
        parts.append('</ul>')
    if report.get('families'):
        parts.append('<h2>Flagged shader families</h2><table><thead><tr><th>Shader</th><th>Heroes</th>'
                     '<th>Flagged slots</th><th>Findings</th></tr></thead><tbody>')
        for family in report['families']:
            if not family['flagged_slots']:
                continue
            name = family['shader'].rsplit('/', 1)[-1]
            findings = ', '.join(f'{code} ({count})' for code, count in Counter(family['findings']).most_common())
            parts.append(f'<tr><td><a href="#group-{esc(family["group_ids"][0])}">{esc(name)}</a></td>'
                         f'<td>{len(family["heroes"])}</td><td>{family["flagged_slots"]}</td><td>{esc(findings)}</td></tr>')
        parts.append('</tbody></table>')
    if report['captures']:
        parts.append('<h2>Representative renders</h2><div class="captures">')
        for item in report['captures']:
            parts.append(f'<figure><figcaption>{esc(names.get(item["skin"], item["skin"]))}</figcaption>')
            for view, url in item['views'].items():
                parts.append(f'<a href="{esc(url)}"><img loading="lazy" alt="{esc(view)} view" src="{esc(url)}"></a>')
            if item.get('error'):
                parts.append(f'<p class="missing">{esc(item["error"])}</p>')
            if item.get('render_errors'):
                parts.append(f'<p class="missing">{len(item["render_errors"])} browser render errors. See report.json.</p>')
            parts.append('</figure>')
        parts.append('</div>')
    parts.append('''<h2>Shader groups</h2><nav><label for="query">Find a shader, skin or slot</label><input id="query">
<label for="severity">Coverage</label><select id="severity"><option value="">All groups</option>
<option value="flagged">Flagged groups</option><option value="3">Missing</option><option value="2">Unsupported</option>
<option value="1">Visual review</option><option value="0">No coverage flag</option></select></nav>''')
    for group in groups:
        shader = group['shader'].rsplit('/', 1)[-1]
        priority = group['priority']
        parts.append(f'<details data-level="{priority}" id="group-{group["id"]}"><summary>{esc(shader)} · '
                     f'{group["slot_count"]} slots · {len(group["skins"])} skins</summary>')
        for finding in group['findings']:
            parts.append(f'<p class="{esc(finding["level"])}">{esc(finding["label"])} · {finding["count"]} slots</p>')
        parts.append(f'<p><code>{esc(group["shader"])}</code> · {esc(group["blend"])} · {esc(group["opacity"])} opacity</p>')
        parts.append(f'<p class="muted">Viewer bindings · {esc(", ".join(group["bindings"]) or "None")}</p>')
        geometry = ' / '.join(', '.join(layout) or 'None' for layout in group['geometry'])
        parts.append(f'<p class="muted">Geometry inputs · {esc(geometry)}</p>')
        parts.append(f'<p class="muted">Authored texture inputs · {esc(", ".join(name for name, _ in group["inputs"]) or "None")}</p><ul>')
        for member in group['members']:
            caption = f'{names.get(member["skin"], member["skin"])} · {member["slot"]}'
            capture = captures.get((member['skin'], member['mesh']))
            link = f' · <a href="{esc(next(iter(capture["views"].values())))}">View render</a>' if capture else ''
            asset = f' · <code>{esc(member["material_path"])}</code>' if member['material_path'] else ''
            parts.append(f'<li>{esc(caption)}{asset}{link}</li>')
        parts.append('</ul></details>')
    parts.append('''</main><script>
const query=document.querySelector('#query'),severity=document.querySelector('#severity');
const groups=[...document.querySelectorAll('details[data-level]')];
function filter(){const q=query.value.toLowerCase().trim(), s=severity.value;
for(const g of groups) g.hidden=!(g.textContent.toLowerCase().includes(q) &&
(!s || (s==='flagged' ? g.dataset.level!=='0' : s===g.dataset.level)));}
query.addEventListener('input',filter);severity.addEventListener('change',filter);
</script></html>''')
    return '\n'.join(parts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--hero', required=True, help='Four-digit game hero ID')
    parser.add_argument('--out', required=True, type=Path, help='Directory for HTML, JSON and screenshots')
    parser.add_argument('--render-limit', type=int, default=4, help='Maximum number of models to render, or 0 for bindings only')
    parser.add_argument('--include-skin', action='append', default=[], help='Give this installed skin a render slot')
    parser.add_argument('--reuse-inventory', action='store_true', help='Reuse an inventory for this same installation and mesh list')
    args = parser.parse_args()
    if not re.fullmatch(r'[0-9]{4}', args.hero) or args.render_limit < 0:
        parser.error('Supply a four-digit hero ID and a nonnegative render limit.')
    from atelier import import_server
    from atelier.index import prefix_entries

    output = args.out.resolve()
    output.mkdir(parents=True, exist_ok=True)
    meshes = lobby_meshes(args.hero, prefix_entries(f'Characters/{args.hero}/'))
    if not meshes:
        raise SystemExit('No installed lobby body meshes match that hero ID.')
    source = import_server.source_version()
    inventory_path = output / 'inventory.json'
    inventory = json.loads(inventory_path.read_text(encoding='utf-8')) if args.reuse_inventory and inventory_path.is_file() else {}
    if (inventory.get('hero'), inventory.get('source'), inventory.get('meshes')) != (
        args.hero, source, [list(mesh) for mesh in meshes]
    ) or inventory.get('errors'):
        rows, errors = collect_materials(meshes, partial(print, flush=True))
        inventory = {'hero': args.hero, 'source': source, 'meshes': meshes, 'rows': rows, 'errors': errors}
        atomic_json(str(inventory_path), inventory, ensure_ascii=False)
    rows = inventory['rows']
    catalogue = json.loads((ROOT / 'gui/catalogue.json').read_text(encoding='utf-8'))['entries']
    names = {skin: entry['name'] for skin, entry in catalogue.items()
             if entry.get('hero') == args.hero and entry.get('kind') == 'skin'}
    with browser_session() as (page, base):
        page.goto(base + '/__audit')
        probes = page.evaluate("async rows => (await import('/__audit_probe.js')).probeMaterials(rows)", rows)
        for row, preview in zip(rows, probes, strict=True):
            row['preview'] = preview
        missing_packages(rows)
        groups = group_materials(rows)
        report = {'hero': args.hero, 'source': source, 'meshes': meshes, 'skin_names': names,
                  'catalogue_without_mesh': sorted(set(names) - {skin for skin, _ in meshes}),
                  'slot_count': len(rows), 'errors': inventory['errors'], 'groups': groups, 'captures': []}
        examples = representative_meshes(groups, args.render_limit, args.include_skin)
        print(f'{len(rows)} slots, {len(groups)} input groups, {len(examples)} representative models', flush=True)
        report['captures'] = render_samples(page, base, examples, names, output)
        check_rendered_bindings(rows, report['captures'])
        report['groups'] = group_materials(rows)
    atomic_json(str(output / 'report.json'), report, indent=2, ensure_ascii=False)
    (output / 'report.html').write_text(_report_html(report), encoding='utf-8')
    print(output / 'report.html', flush=True)


if __name__ == '__main__':
    try:
        main()
    finally:
        from atelier import import_server
        import_server.shutdown()
