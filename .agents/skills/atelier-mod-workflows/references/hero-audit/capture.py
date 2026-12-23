"""Capture and record real Atelier Model Studio previews for an installed roster."""

import argparse
import base64
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import html
import io
import json
import math
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen as _open


HERE = Path(__file__).resolve().parent


def session_cookie(url):
    """The portable audit scripts run outside the checkout as well."""
    path = os.environ.get('ATELIER_DEV_SESSION')
    if not path or not re.fullmatch(r'http://127\.0\.0\.1:[1-9][0-9]{0,4}', url):
        raise ValueError('Start the scratch server with -Automation and set ATELIER_DEV_SESSION to the printed path.')
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if data['origin'] != url or not re.fullmatch('[0-9a-f]{64}', data['token']):
        raise ValueError('The session does not match the requested server.')
    return dict(name='atelier_' + url.rsplit(':', 1)[1], value=data['token'],
                domain='127.0.0.1', path='/api/', httpOnly=True, sameSite='Strict')


def urlopen(request, *, timeout):
    if isinstance(request, str):
        request = Request(request)
    origin = 'http://' + request.host
    if not request.full_url.startswith(origin + '/api/'):
        raise ValueError('Expected an Atelier API request.')
    cookie = session_cookie(origin)
    request.add_unredirected_header('Cookie', cookie['name'] + '=' + cookie['value'])
    return _open(request, timeout=timeout)


def write_json(path, data):
    temporary = path.with_suffix('.partial')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(path)


def request_json(url, route, body=None):
    payload = None if body is None else json.dumps(body).encode('utf-8')
    headers = {'Content-Type': 'application/json', 'Origin': url} if payload else {}
    with urlopen(Request(url + route, data=payload, headers=headers), timeout=90) as response:
        return json.load(response)


def select_costumes(catalogue, heroes, ids):
    aliases = {alias.casefold(): hero for hero in catalogue['heroes']
               for alias in (hero['name'], hero['path'].rsplit('/', 1)[-1])}
    missing = [name for name in heroes if name.casefold() not in aliases]
    if missing:
        raise ValueError('Hero unavailable in the live catalogue: ' + ', '.join(missing))
    rows = {}
    for name in heroes:
        hero = aliases[name.casefold()]
        for costume in sorted(hero['skins'], key=lambda costume: costume['path']):
            sid = costume['path'].rsplit('/', 1)[-1]
            if re.fullmatch(r'\d{7}', sid) and (not ids or sid in ids):
                rows[sid] = {**costume, 'id': sid, 'hero': hero['name'], 'hero_path': hero['path']}
    if set(ids) - rows.keys():
        raise ValueError('Costume absent from the selected hero tiles: ' + ', '.join(sorted(set(ids) - rows.keys())))
    return list(rows.values())


def open_page(browser, args, events):
    page = browser.new_page(viewport={'width': 1250, 'height': 900}, reduced_motion='reduce')
    page.context.add_cookies([session_cookie(args.url)])
    page.set_default_timeout(25000)
    page.on('pageerror', lambda error: events.append({'kind': 'pageerror', 'message': str(error)}))
    page.on('console', lambda message: events.append({'kind': message.type, 'message': message.text})
            if message.type in ('error', 'warning') and re.search('shader|webgl|viewport:|context lost', message.text, re.I) else None)
    probe = (HERE / 'viewport_probe.js').read_text(encoding='utf-8')

    def attach_probe(route):
        response = route.fetch(timeout=60000)
        route.fulfill(response=response, body=response.text() + '\n' + probe)

    page.route(re.compile(r'/static/viewport\.js(?:\?.*)?$'), attach_probe)
    page.route(re.compile(r'/api/idle_animations\?.*&all=1$'),
               lambda route: route.fulfill(response=route.fetch(url=route.request.url.removesuffix('&all=1'))))
    page.route(re.compile(r'/api/project/workspace(?:\?|$)'),
               lambda route: route.fulfill(json={'ok': True, 'workspace': {}}))
    page.route('**/api/update_check', lambda route: route.fulfill(json={'available': False}))
    page.route('**/api/usmap_update_check', lambda route: route.fulfill(json={'ok': True}))
    page.goto(args.url, wait_until='domcontentloaded', timeout=90000)
    page.wait_for_function("window.atelierHeroAudit && window.AtelierWorkspace && typeof _selectProject === 'function'")
    changelog = page.locator('#changelog-done')
    if changelog.is_visible():
        changelog.evaluate('el => el.click()')
    if page.evaluate('window.atelierProject?.()') != args.project:
        page.evaluate('name => _selectProject(name)', args.project)
    page.wait_for_function('name => window.atelierProject?.() === name', arg=args.project)
    return page


def choose(page, costume):
    if not page.locator('#workspace-choice').is_visible():
        change = page.locator('#workspace-choose')
        (change if change.is_visible() else page.locator('#page-workspace')).evaluate('el => el.click()')
    hero = page.locator(f'#workspace-heroes button[data-path="{costume["hero_path"]}"]')
    hero.wait_for(state='attached')
    hero.evaluate('el => el.click()')
    tile = page.locator(f'#workspace-costumes button[data-path="{costume["path"]}"]')
    tile.wait_for(state='attached')
    tile.evaluate('el => { if (el.disabled) throw Error("Costume chooser busy"); el.click(); }')


def wait_for_preview(page, costume, shape, expected_model, args):
    page.wait_for_function("""([id, shape, expected]) => {
      const seen = window.atelierHeroAudit.state();
      if (seen.skin !== id || seen.shape !== shape || seen.busy) return false;
      if (['error', 'empty'].includes(seen.load)) return true;
      if (!seen.visible || seen.colour !== id) return false;
      return expected === null || document.getElementById('viewport-model-choice').value === expected;
    }""", arg=[costume['id'], shape, expected_model], timeout=args.timeout * 1000, polling=250)
    state = page.evaluate('window.atelierHeroAudit.state()')
    if state['load'] in ('error', 'empty'):
        raise RuntimeError(state['message'])
    return state


def ensure_project(url, name):
    projects = request_json(url, '/api/projects')['projects']
    if all(project['name'] != name for project in projects):
        created = request_json(url, '/api/project/create', {'name': name})
        if not created.get('ok'):
            raise RuntimeError(created.get('error', 'The audit project could not be created'))


def prepare_capture(page, args):
    page.locator('#viewport-lighting').select_option(args.lighting, force=True)
    page.locator('#viewport-backdrop').select_option('solid', force=True)
    page.locator('#viewport-grid').evaluate("el => { if (el.getAttribute('aria-pressed') === 'true') el.click(); }")
    page.locator('#viewport-panels').evaluate("el => { if (el.getAttribute('aria-expanded') === 'true') el.click(); }")
    want_ability = bool(getattr(args, 'ability_weapons', False))
    page.locator('#viewport-ability-weapons').evaluate("""(el, want) => {
      if (el && !el.hidden && (el.getAttribute('aria-pressed') === 'true') !== want) el.click();
    }""", want_ability) if page.locator('#viewport-ability-weapons').count() else None
    want_pbr = bool(getattr(args, 'pbr', False))
    if page.locator('#viewport-pbr').count():
        page.locator('#viewport-pbr').evaluate("""(el, want) => {
          if (el && (el.getAttribute('aria-pressed') === 'true') !== want) el.click();
        }""", want_pbr)
        if want_pbr:
            page.wait_for_function(
                "() => !(document.getElementById('viewport-status')?.textContent || '').startsWith('Loading surface detail')",
                timeout=args.timeout * 1000, polling=200)
    page.evaluate('time => window.atelierHeroAudit.freeze(time)', args.pose)



def save_view(page, path, view):
    from PIL import Image

    page.locator('#viewport-view').select_option(view, force=True)
    raw = base64.b64decode(page.evaluate('window.atelierHeroAudit.png()'))
    with Image.open(io.BytesIO(raw)) as source:
        rgba = source.convert('RGBA')
        if not rgba.getchannel('A').getbbox():
            raise ValueError('Empty WebGL frame')
        background = Image.new('RGBA', rgba.size, (20, 22, 27, 255))
        Image.alpha_composite(background, rgba).convert('RGB').save(path, quality=93, subsampling=0)
    return path.name


def preview(page, costume, shape, expected_model, folder, key, args):
    started = time.perf_counter()
    state = wait_for_preview(page, costume, shape, expected_model, args)
    prepare_capture(page, args)
    details = page.evaluate('window.atelierHeroAudit.details()')
    views = {view: save_view(page, folder / f'{key}-{view}.jpg', view) for view in ('front', 'back')}
    issues = []
    if state['status'] != 'Materials ready':
        issues.append(state['status'])
    if not details['animation']:
        issues.append('No standing idle selected')
    issues.extend(sorted({m['warning'] for m in details['materials'] if m.get('warning')}))
    return {'views': views, 'pose_seconds': args.pose, 'state': state, **details,
            'issues': issues, 'seconds': round(time.perf_counter() - started, 3)}


def capture_costume(page, costume, folder, args, forms):
    choose(page, costume)
    forms['gameplay'] = preview(page, costume, None, None, folder, 'gameplay', args)
    model = page.locator('#viewport-model-choice')
    primary = model.input_value()
    if not args.primary_only:
        options = model.locator('option').evaluate_all(
            r'items => items.filter(o => /^\d+$/.test(o.value)).map(o => [o.value, o.textContent])')
        for index, label in options:
            if index == primary:
                continue
            model.select_option(index, force=True)
            key = f'body-{index}'
            forms[key] = {'label': label, **preview(page, costume, None, index, folder, key, args)}
        if model.input_value() != primary and (args.lobby or costume['id'] in args.lobby_skin):
            model.select_option(primary, force=True)
            page.wait_for_function('!window.atelierHeroAudit.state().busy', timeout=args.timeout * 1000)
    if args.lobby or costume['id'] in args.lobby_skin:
        button = page.locator('#viewport-load-lobby-forms')
        with page.expect_response(re.compile('/api/skin_lobby_forms'), timeout=90000) as pending:
            button.evaluate('el => el.click()')
        lobby = pending.value.json()
        if not lobby.get('ok'):
            raise RuntimeError(lobby.get('error', 'Lobby discovery failed'))
        page.wait_for_function('!window.atelierHeroAudit.state().formsLoading')
        for option in lobby['forms']:
            shape = str(option['shape'])
            page.locator('#viewport-lobby-form').select_option(shape, force=True)
            key = f'lobby-{shape}'
            forms[key] = preview(page, costume, shape, None, folder, key, args)


@lru_cache(maxsize=256)
def read_original_colours(url, material):
    route = '/api/material_original?' + urlencode({'game_rel': material})
    try:
        result = request_json(url, route)
    except (OSError, ValueError) as error:
        return [], str(error)
    if not result.get('ok') or result.get('game_rel') != material:
        return [], result.get('error') or 'The original material could not be read.'
    rows, seen = [], set()
    for field in ('colors', 'inherited_colors'):
        for index, item in enumerate(result.get(field) or ()):
            name, rgba = item.get('name') or '', item.get('rgba') or []
            key = re.sub(r'[^a-z0-9]', '', name.lower())
            if not key or key in seen:
                continue
            seen.add(key)
            if re.fullmatch(r'region\d+(?:colou?r[ab]?)?', key):
                semantic = 'regional-colour-rgb'
            elif re.fullmatch(r'(?:(?:base|backbase|diffuse|main|albedo)(?:colou?r|tint|colou?rtint))', key):
                semantic = 'base-colour-rgb'
            else:
                continue
            if len(rgba) != 4 or not all(isinstance(channel, (int, float)) and math.isfinite(channel) for channel in rgba):
                continue
            rgb = rgba[:3]
            in_range = all(0 <= channel <= 1 for channel in rgb)
            chip = None
            if in_range:
                srgb = [12.92*c if c <= .0031308 else 1.055*c**(1/2.4) - .055 for c in rgb]
                chip = '#' + ''.join(f'{math.floor(channel*255 + .5):02X}' for channel in srgb)
            rows.append({'parameter': name, 'semantic': semantic, 'rawRGBA': rgba, 'value': rgb,
                         'colourSpace': 'linear-srgb', 'assetStatus': 'original-unmodified',
                         'valueSource': 'authored-material', 'hex': chip,
                         'evidence': f'{route}#{field}[{index}]'})
    return rows, None if rows else 'No authored base or regional colour parameter was found.'


def visible_material_slots(form):
    return (slot for slot in form['materials']
            if any(binding['visible'] for binding in slot.get('uses', ())))


def swatch_slot_key(slot):
    return (slot.get('mesh'), slot.get('slotIndex'), slot.get('slot'),
            slot.get('material') or slot.get('path') or '')


def completed_swatches(rows):
    grouped = {}
    failed = set()
    for row in rows:
        identity = swatch_slot_key(row)
        grouped.setdefault(identity, []).append(row)
        if row.get('retryable'):
            failed.add(identity)
    return {identity: values for identity, values in grouped.items() if identity not in failed}


def form_swatches(url, skin, key, form, previous=()):
    rows = []
    completed = completed_swatches(previous)
    for slot in visible_material_slots(form):
        if stored := completed.get(swatch_slot_key(slot)):
            rows.extend(stored)
            continue
        material = slot.get('path') or ''
        identity = {'skin': skin, 'form': 'lobby' if key.startswith('lobby-') else 'gameplay',
                    'captureForm': key, 'mesh': slot.get('mesh'), 'slot': slot.get('slot'),
                    'slotIndex': slot.get('slotIndex'), 'material': material}
        if slot.get('warning') or not material:
            values, reason = [], slot.get('warning') or 'The original slot binding is unavailable.'
        else:
            values, reason = read_original_colours(url, material)
        rows.extend({**identity, **value} for value in values)
        if not values:
            rows.append({**identity, 'parameter': None, 'value': None, 'hex': None,
                         'status': 'unknown', 'reason': reason,
                         'retryable': bool(material and not slot.get('warning')
                                           and reason != 'No authored base or regional colour parameter was found.')})
    return rows


def write_swatches(folder, result, url):
    rows = [row for key, form in result['forms'].items()
            for row in form_swatches(url, result['costume']['id'], key, form)]
    write_json(folder / 'authored-swatches.json', {'schema': 'atelier-authored-colour-v1', 'records': rows})


FULLSKIN_KIND = 'installed full-body render'
LOCAL_REFERENCE_KIND = 'supplied exact-costume reference'
REFERENCE_UNAVAILABLE = 'reference unavailable'
REFERENCE_KINDS = {FULLSKIN_KIND, LOCAL_REFERENCE_KIND}
MAX_REFERENCE_BYTES = 32 * 1024 * 1024


def _save_reference(folder, contents, sid, kind, source):
    digest = hashlib.sha256(contents).hexdigest()
    label = 'fullskin' if kind == FULLSKIN_KIND else 'local'
    name = f'reference-{label}-{digest[:16]}.webp'
    temporary = (folder / name).with_suffix('.partial')
    temporary.write_bytes(contents)
    temporary.replace(folder / name)
    return {'kind': kind, 'status': 'available', 'path': name, 'source': source,
            'skin_id': sid, 'sha256': digest, 'scope': 'gameplay-front-appearance'}


def copy_reference(costume, folder, args):
    """Use the exact installed FullSkin stock image; never fetch a portrait or base costume."""
    from PIL import Image

    sid = costume['id']
    if not re.fullmatch(r'[0-9]{7}', sid):
        raise ValueError('Expected a seven-digit costume ID for the audit reference.')
    route = '/api/catalogue/fullskin/' + sid
    try:
        with urlopen(args.url + route, timeout=45) as response:
            contents = response.read(MAX_REFERENCE_BYTES + 1)
            headers = response.headers
        if len(contents) > MAX_REFERENCE_BYTES:
            raise ValueError('Reference exceeds the image size limit.')
        with Image.open(io.BytesIO(contents)) as source:
            if source.format != 'WEBP' or 'A' not in source.getbands() or not source.getchannel('A').getbbox():
                raise ValueError('Expected a nonblank full-body WebP with alpha.')
    except HTTPError as error:
        reason = ('No exact installed render was found.' if error.code == 404
                  else f'Installed render lookup returned HTTP {error.code}.')
    except (OSError, ValueError, Image.DecompressionBombError):
        reason = 'The exact installed render could not be decoded or retrieved.'
    else:
        reference = _save_reference(folder, contents, sid, FULLSKIN_KIND, route)
        for field, header in (('asset', 'X-Atelier-Reference-Asset'),
                              ('container', 'X-Atelier-Reference-Container')):
            if value := headers.get(header):
                reference[field] = value
        return reference

    reference_dir = args.reference_dir
    if reference_dir:
        for extension in ('.webp', '.png', '.jpg', '.jpeg'):
            path = reference_dir / (sid + extension)
            if not path.is_file():
                continue
            try:
                with Image.open(path) as source, io.BytesIO() as output:
                    source.convert('RGBA').save(output, 'WEBP', lossless=True)
                    contents = output.getvalue()
                return _save_reference(folder, contents, sid, LOCAL_REFERENCE_KIND, str(path))
            except (OSError, ValueError, Image.DecompressionBombError):
                continue
    return {'kind': REFERENCE_UNAVAILABLE, 'status': 'not verified', 'source': route,
            'skin_id': sid, 'reason': reason}


def reference_is_saved(folder, reference, sid):
    if reference.get('skin_id') != sid or reference.get('kind') not in REFERENCE_KINDS:
        return False
    name = reference.get('path', '')
    if not re.fullmatch(r'reference-(?:fullskin|local)-[a-f0-9]{16}\.webp', name):
        return False
    try:
        return hashlib.sha256((folder / name).read_bytes()).hexdigest() == reference.get('sha256')
    except OSError:
        return False


def reference_panel(record, form_key):
    """Describe a supported front reference, or report the gap without showing legacy art."""
    caption = 'Full-body reference'
    if form_key != 'gameplay':
        return caption, None, 'No separate form reference · not verified'
    ref = record.get('reference', {})
    if ref.get('kind') in REFERENCE_KINDS and ref.get('skin_id') == record['costume']['id'] and ref.get('path'):
        caption = ('Installed full-body render' if ref['kind'] == FULLSKIN_KIND
                   else 'Supplied exact-costume reference')
        return caption, ref['path'], ''
    return caption, None, 'Exact reference unavailable · not verified'


def gallery(folder, results):
    escape = html.escape
    parts = ['<!doctype html><html lang="en-GB"><meta charset="utf-8">',
             '<meta name="viewport" content="width=device-width,initial-scale=1">',
             '<title>Atelier hero audit</title><style>',
             'body{background:#181b21;color:#f0f3f8;font:16px/1.5 system-ui;margin:2rem auto;max-width:1500px;padding:0 20px}',
             'a{color:#bbd8fc}figure{margin:0;min-width:0}img{width:100%;display:block;background:#14161b;border-radius:4px}',
             '.images{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:.8rem}',
             'section{border-top:1px solid #434954;padding-bottom:1.2rem}h2{margin:.7rem 0}small{color:#b9c3d0}',
             '</style><h1>Atelier hero audit</h1>',
             '<p>Full-body references document front appearance only, not rear, alternate forms, pose or motion.</p>']
    for record in results:
        sid = record['costume']['id']
        costume = record['costume']
        parts.append(f'<section id="{sid}"><h2>{escape(costume["hero"])} · {escape(costume["name"])}</h2>')
        parts.append(f'<small>{sid} · <a href="{sid}/capture.json">Capture record</a></small>')
        if (folder / sid / 'authored-swatches.json').is_file():
            parts.append(f'<p><a href="{sid}/authored-swatches.json">Original material swatches</a></p>')
        if (folder / sid / 'checkpoint.json').is_file():
            parts.append(f'<p><a href="{sid}/checkpoint.json">Audit checkpoint and timings</a></p>')
        if retake := record.get('follow_up', {}).get('checkpoint'):
            retake = escape(os.path.relpath(retake, folder).replace(os.sep, '/'), quote=True)
            parts.append(f'<p><a href="{retake}">Follow-up checkpoint</a></p>')
        if record.get('error'):
            parts.append(f'<p>{escape(record["error"])}</p>')
        for key, form in record.get('forms', {}).items():
            parts.append(f'<h3>{escape(form.get("label", key.replace("-", " ").title()))}</h3><div class="images">')
            images = [('Front', form['views']['front']), ('Back', form['views']['back'])]
            caption, reference_path, gap = reference_panel(record, key)
            if reference_path and (folder / sid / reference_path).is_file():
                images.insert(0, (caption, reference_path))
            else:
                parts.append(f'<p>{escape(gap or "Exact reference unavailable · not verified")}</p>')
            for caption, filename in images:
                path = escape(f'{sid}/{filename}', quote=True)
                parts.append(f'<figure><a href="{path}"><img loading="lazy" src="{path}" alt="{escape(caption)}"></a>'
                             f'<figcaption>{escape(caption)}</figcaption></figure>')
            parts.append('</div>')
            for issue in form['issues']:
                parts.append(f'<p>{escape(issue)}</p>')
            review = record.get('review', {}).get(key, {})
            for note in review.get('notes', ()):
                parts.append(f'<p>{escape(note)}</p>')
        parts.append('</section>')
    (folder / 'index.html').write_text('\n'.join(parts) + '\n', encoding='utf-8')


def revision(repo):
    if repo is None:
        return None
    output = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=repo, capture_output=True, text=True, check=True)
    status = subprocess.run(['git', 'status', '--short'], cwd=repo, capture_output=True, text=True, check=True)
    return {'commit': output.stdout.strip(), 'working_tree_changed': bool(status.stdout.strip())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='http://127.0.0.1:8767')
    parser.add_argument('--hero', action='append', required=True, help='Catalogue hero name or four-digit ID')
    parser.add_argument('--skin', action='append', default=[], help='Limit the pass to these costume or Colour IDs')
    parser.add_argument('--list', action='store_true', help='List installed catalogue costumes without opening a browser')
    parser.add_argument('--out', type=Path)
    parser.add_argument('--repo', type=Path, help='Record the source checkout revision')
    parser.add_argument('--project', default='Costume Audit')
    parser.add_argument('--reference-dir', '--art-dir', type=Path,
                        help='Optional directory of exact costume-ID references if installed FullSkin is unavailable')
    parser.add_argument('--lobby', action='store_true')
    parser.add_argument('--lobby-skin', action='append', default=[])
    parser.add_argument('--swatches', action='store_true', help='Read matched original material colours from Atelier')
    parser.add_argument('--primary-only', action='store_true', help='Skip alternate gameplay bodies')
    parser.add_argument('--lighting', default='studio', choices=['studio', 'hero-gallery'])
    parser.add_argument('--pbr', action='store_true', help='Enable Surface detail (PBR) maps during capture')
    parser.add_argument('--ability-weapons', action='store_true', help='Show integrated ability weapons when available')
    parser.add_argument('--pose', type=float, default=.4, help='Frozen pose time in seconds')
    parser.add_argument('--timeout', type=float, default=95, help='Seconds to wait for each form')
    parser.add_argument('--channel', default='msedge' if os.name == 'nt' else 'chromium')
    args = parser.parse_args()
    args.url = args.url.rstrip('/')
    if not re.fullmatch(r'http://(?:127\.0\.0\.1|localhost):\d+', args.url):
        parser.error('--url must be the local Atelier server.')
    if not args.list and args.out is None:
        parser.error('--out is required for captures.')
    roster = request_json(args.url, '/api/catalogue/library')
    try:
        costumes = select_costumes(roster, args.hero, args.skin)
    except ValueError as error:
        parser.error(str(error))
    if not costumes:
        parser.error('The selected heroes have no installed costume tiles.')
    for costume in costumes:
        print(costume['id'], costume['hero'], costume['name'], flush=True)
    if args.list:
        return 0

    from playwright.sync_api import sync_playwright

    ensure_project(args.url, args.project)
    args.out.mkdir(parents=True, exist_ok=True)
    write_json(args.out / 'inventory.json', {'source': revision(args.repo), 'costumes': costumes})
    results, events = [], []
    with sync_playwright() as driver:
        graphics = ['--enable-gpu', '--use-angle=d3d11'] if os.name == 'nt' else ['--enable-webgl']
        browser = driver.chromium.launch(channel=args.channel, headless=True, args=graphics)
        page = None
        try:
            for index, costume in enumerate(costumes, 1):
                if page is None:
                    page = open_page(browser, args, events)
                events.clear()
                folder = args.out / costume['id']
                folder.mkdir(exist_ok=True)
                result = {'costume': costume, 'forms': {}, 'captured_at': datetime.now(timezone.utc).isoformat()}
                try:
                    capture_costume(page, costume, folder, args, result['forms'])
                except Exception as error:
                    result['error'] = (str(error).splitlines() or [type(error).__name__])[0]
                    page.context.close()
                    page = None
                result['events'] = events.copy()
                result['reference'] = copy_reference(costume, folder, args)
                results.append(result)
                write_json(folder / 'capture.json', result)
                if args.swatches:
                    write_swatches(folder, result, args.url)
                print(f'[{index}/{len(costumes)}] {costume["name"]}',
                      result.get('error') or f'{len(result["forms"])} captured forms', flush=True)
        finally:
            browser.close()
    gallery(args.out, results)
    print(args.out / 'index.html', flush=True)
    return int(any('error' in row or any(event['kind'] == 'pageerror' or
                    re.search('shader error|validate_status|context lost', event['message'], re.I)
                    for event in row['events']) for row in results))


if __name__ == '__main__':
    raise SystemExit(main())
