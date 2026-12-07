"""Capture Model Studio forms with resumable render and swatch checkpoints."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import time

import capture


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def has_frames(folder, form):
    return all(form.get('views', {}).get(angle) and (folder / form['views'][angle]).is_file()
               for angle in ('front', 'back'))


def form_finished(folder, form):
    return 'objects' in form and has_frames(folder, form)


def needs_viewport(folder, record):
    plan = record['plan']
    return any(plan[key] is None for key in ('gameplay', 'lobby')) or any(
        not form_finished(folder, record['forms'].get(key, {}))
        for keys in plan.values() for key in keys)


def pending_swatches(record, key, form):
    completed = capture.completed_swatches(record['swatches'].get(key, {}).get('records', ()))
    return any(capture.swatch_slot_key(slot) not in completed for slot in capture.visible_material_slots(form))


def read_swatches(args, sid, key, form, previous):
    started = time.perf_counter()
    rows = capture.form_swatches(args.url, sid, key, form, previous)
    return rows, time.perf_counter() - started


def save_swatches(record, key, rows, elapsed):
    record['swatches'][key] = {
        'records': rows, 'seconds': elapsed,
        'complete': not any(row.get('retryable') for row in rows),
    }


def discover_bodies(page):
    select = page.locator('#viewport-model-choice')
    return {'gameplay': None, **dict(select.locator('option').evaluate_all(
        r'(options, primary) => options.filter(o => /^\d+$/.test(o.value) && o.value !== primary)'
        '.map(o => ["body-" + o.value, o.textContent])', select.input_value()))}


def discover_lobby(page):
    with page.expect_response(re.compile(r'/api/skin_lobby_forms(?:\?|$)'), timeout=90000) as pending:
        page.locator('#viewport-load-lobby-forms').evaluate('button => button.click()')
    reply = pending.value.json()
    if not reply.get('ok'):
        raise RuntimeError(reply.get('error', 'Lobby discovery failed'))
    page.wait_for_function('!window.atelierHeroAudit.state().formsLoading')
    return {f'lobby-{entry["shape"]}': entry['meshes'][0].get('name', 'Lobby') for entry in reply['forms']}


def capture_form(page, record, folder, checkpoint, key, label, state, args, worker):
    started = time.perf_counter()
    capture.prepare_capture(page, args)
    details = page.evaluate('window.atelierHeroAudit.details()')
    form = record['forms'].setdefault(key, {})
    form.update(details, state=state, pose_seconds=args.pose, lighting=args.lighting)
    if label:
        form['label'] = label
    form['issues'] = sorted({slot['warning'] for slot in details['materials'] if slot.get('warning')
                             and any(binding['visible'] for binding in slot['uses'])})
    if state['status'] != 'Materials ready':
        form['issues'].append(state['status'])
    if not details['animation']:
        form['issues'].append('No standing idle selected')
    form.setdefault('views', {})
    sid = record['costume']['id']
    frame_started = time.perf_counter()
    pending = None
    if key not in record['swatches'] or pending_swatches(record, key, form):
        previous = record['swatches'].get(key, {}).get('records', ())
        pending = worker.submit(read_swatches, args, sid, key, form, previous)
    for view in ('front', 'back'):
        filename = form['views'].get(view)
        if not filename or not (folder / filename).is_file():
            form['views'][view] = capture.save_view(page, folder / f'{key}-{view}.jpg', view)
            capture.write_json(checkpoint, record)
    frame_seconds = time.perf_counter() - frame_started
    swatch_seconds = 0.0
    if pending:
        rows, swatch_seconds = pending.result()
        save_swatches(record, key, rows, swatch_seconds)
    concurrent_seconds = time.perf_counter() - frame_started
    record['timing']['capture'].append({
        'form': key, 'seconds': time.perf_counter() - started,
        'render_seconds': frame_seconds, 'swatch_seconds': swatch_seconds,
        'concurrent_seconds': concurrent_seconds,
        'serial_equivalent_seconds': frame_seconds + swatch_seconds,
    })
    capture.write_json(checkpoint, record)


def capture_skin(page, record, folder, checkpoint, args, worker):
    costume = record['costume']
    start = time.perf_counter()
    capture.choose(page, costume)
    record['opens'] += 1
    capture.write_json(checkpoint, record)
    state = capture.wait_for_preview(page, costume, None, None, args)
    record['timing']['load'].append({'form': 'gameplay', 'seconds': time.perf_counter() - start})
    if record['plan']['gameplay'] is None:
        record['plan']['gameplay'] = discover_bodies(page)
    if not form_finished(folder, record['forms'].get('gameplay', {})):
        capture_form(page, record, folder, checkpoint, 'gameplay', None, state, args, worker)
    for key, label in record['plan']['gameplay'].items():
        if key == 'gameplay' or form_finished(folder, record['forms'].get(key, {})):
            continue
        index = key.removeprefix('body-')
        start = time.perf_counter()
        page.locator('#viewport-model-choice').select_option(index, force=True)
        state = capture.wait_for_preview(page, costume, None, index, args)
        record['timing']['load'].append({'form': key, 'seconds': time.perf_counter() - start})
        capture_form(page, record, folder, checkpoint, key, label, state, args, worker)
    lobby = record['plan']['lobby']
    if lobby is None or any(not form_finished(folder, record['forms'].get(key, {})) for key in lobby):
        start = time.perf_counter()
        if record['plan']['lobby'] is None:
            record['plan']['lobby'] = discover_lobby(page)
        else:
            discover_lobby(page)
        record['timing']['load'].append({'form': 'lobby discovery', 'seconds': time.perf_counter() - start})
        capture.write_json(checkpoint, record)
    for key, label in record['plan']['lobby'].items():
        if form_finished(folder, record['forms'].get(key, {})):
            continue
        shape = key.removeprefix('lobby-')
        start = time.perf_counter()
        page.locator('#viewport-lobby-form').select_option(shape, force=True)
        state = capture.wait_for_preview(page, costume, shape, None, args)
        record['timing']['load'].append({'form': key, 'seconds': time.perf_counter() - start})
        capture_form(page, record, folder, checkpoint, key, f'Lobby · {label}', state, args, worker)


def record_for(file, costume, args, source):
    if file.is_file():
        record = read(file)
        if record['costume']['id'] != costume['id'] or record['settings'] != args.settings:
            raise ValueError(f'Capture settings differ from {file}.')
        prior = record.get('reference', {})
        saved = capture.reference_is_saved(file.parent, prior, costume['id'])
        if not saved or prior.get('kind') != capture.FULLSKIN_KIND or args.refresh_reference:
            current = capture.copy_reference(costume, file.parent, args)
            if saved and not args.refresh_reference and current['kind'] == capture.REFERENCE_UNAVAILABLE:
                # A transient failure must not invalidate previously saved exact evidence.
                return record
            if any(prior.get(field) != current.get(field) for field in ('kind', 'sha256', 'skin_id')):
                if record.get('review'):
                    record.setdefault('prior_reference_reviews', []).append({
                        'reference': prior, 'review': record.pop('review'),
                    })
                    record['review'] = {}
            record['reference'] = current
        return record
    return {
        'schema': 'atelier-parity-checkpoint-v1', 'costume': costume, 'source': source,
        'settings': args.settings, 'opened_at': datetime.now(timezone.utc).isoformat(), 'opens': 0,
        'plan': {'gameplay': None, 'lobby': None if args.lobby else {}},
        'reference': capture.copy_reference(costume, file.parent, args), 'forms': {}, 'swatches': {},
        'review': {}, 'timing': {'load': [], 'capture': [], 'review': []}, 'events': [],
    }


def publish_record(folder, record):
    completed = {key: form for key, form in record['forms'].items() if has_frames(folder, form)}
    capture.write_json(folder / 'capture.json', {**record, 'forms': completed})
    rows = [row for form in record['swatches'].values() for row in form['records']]
    capture.write_json(folder / 'authored-swatches.json', {'schema': 'atelier-authored-colour-v1', 'records': rows})


def run(args, costumes, source):
    from playwright.sync_api import sync_playwright

    results, events, had_failure = [], [], False
    browser = page = None
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=1) as worker:
        for number, costume in enumerate(costumes, 1):
            sid = costume['id']
            folder = args.out / sid
            folder.mkdir(exist_ok=True)
            checkpoint = folder / 'checkpoint.json'
            record = record_for(checkpoint, costume, args, source)
            capture.write_json(checkpoint, record)
            events.clear()
            old_opens = record['opens']
            record.pop('error', None)
            try:
                if needs_viewport(folder, record):
                    if browser is None:
                        graphics = ['--enable-gpu', '--use-angle=d3d11'] if os.name == 'nt' else ['--enable-webgl']
                        driver = stack.enter_context(sync_playwright())
                        browser = driver.chromium.launch(channel=args.channel, headless=True, args=graphics)
                        stack.callback(browser.close)
                    if page is None:
                        page = capture.open_page(browser, args, events)
                    capture_skin(page, record, folder, checkpoint, args, worker)
                for key, form in record['forms'].items():
                    if 'materials' in form and (key not in record['swatches'] or pending_swatches(record, key, form)):
                        previous = record['swatches'].get(key, {}).get('records', ())
                        rows, elapsed = read_swatches(args, sid, key, form, previous)
                        save_swatches(record, key, rows, elapsed)
                        record['timing']['capture'].append({
                            'form': key, 'seconds': elapsed, 'swatch_seconds': elapsed, 'render_seconds': 0,
                            'concurrent_seconds': elapsed, 'serial_equivalent_seconds': elapsed,
                        })
                        capture.write_json(checkpoint, record)
            except Exception as error:
                record['error'] = (str(error).splitlines() or [type(error).__name__])[0]
                if page is not None:
                    page.context.close()
                    page = None
            record['events'].extend(events)
            if 'error' in record or any(event['kind'] == 'pageerror' or
                                       re.search('shader error|validate_status|context lost', event['message'], re.I)
                                       for event in events):
                had_failure = True
            capture.write_json(checkpoint, record)
            publish_record(folder, record)
            results.append(record)
            print(f'[{number}/{len(costumes)}] {sid} {costume["name"]}',
                  record.get('error', f'{len(record["forms"])} forms, {record["opens"] - old_opens} chooser opens'), flush=True)
    capture.gallery(args.out, [read(file) for file in sorted(args.out.glob('*/capture.json'))])
    return results, had_failure


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='http://127.0.0.1:8767')
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--repo', type=Path, required=True)
    parser.add_argument('--reference-dir', '--art-dir', type=Path,
                        help='Optional exact costume-ID references if FullSkin is unavailable')
    parser.add_argument('--refresh-reference', action='store_true',
                        help='Check the live FullSkin render again without recapturing completed frames')
    parser.add_argument('--skin', action='append', default=[])
    parser.add_argument('--manifest', type=Path, help='JSON list of costume IDs in audit order')
    parser.add_argument('--lobby', action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument('--lighting', choices=('studio', 'hero-gallery'), default='studio')
    parser.add_argument('--pbr', action='store_true', help='Enable Surface detail (PBR) maps during capture')
    parser.add_argument('--ability-weapons', action='store_true', help='Show integrated ability weapons when available')
    parser.add_argument('--pose', type=float, default=.4)
    parser.add_argument('--project', default='Costume Audit')
    parser.add_argument('--timeout', type=float, default=95)
    parser.add_argument('--channel', default='msedge' if os.name == 'nt' else 'chromium')
    args = parser.parse_args()
    args.url = args.url.rstrip('/')
    if not re.fullmatch(r'http://(?:127\.0\.0\.1|localhost):\d+', args.url):
        parser.error('--url must identify the local Atelier server.')
    args.settings = {'lighting': args.lighting, 'pose': args.pose, 'lobby': args.lobby}
    if args.pbr:
        args.settings['pbr'] = True
    if args.ability_weapons:
        args.settings['ability_weapons'] = True
    manifest_ids = []
    if args.manifest:
        manifest_ids = read(args.manifest)
        if not isinstance(manifest_ids, list) or not all(
            isinstance(sid, str) and re.fullmatch(r'[0-9]{7}', sid) for sid in manifest_ids
        ):
            parser.error('The manifest must contain a JSON list of seven-digit costume IDs.')
    ids = list(dict.fromkeys([*args.skin, *manifest_ids]))
    if not ids:
        parser.error('Provide costume IDs or a manifest.')
    catalogue = capture.request_json(args.url, '/api/catalogue/library')
    by_id = {item['path'].rsplit('/', 1)[-1]: {**item, 'id': item['path'].rsplit('/', 1)[-1],
              'hero': hero['name'], 'hero_path': hero['path']}
             for hero in catalogue['heroes'] for item in hero['skins']}
    if missing := [sid for sid in ids if sid not in by_id]:
        parser.error('Missing from the live catalogue: ' + ', '.join(missing))
    capture.ensure_project(args.url, args.project)
    args.out.mkdir(parents=True, exist_ok=True)
    source = capture.revision(args.repo)
    _, had_failure = run(args, [by_id[sid] for sid in ids], source)
    return int(had_failure)


if __name__ == '__main__':
    raise SystemExit(main())
