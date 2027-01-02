# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Opt-in, offline design proof. Source app, disposable project, real cached art.

python tests/applied_design_story.py --art-cache <Atelier _cache> --report-dir <new directory> [--replay]
Local evidence only. Never add cache contents, screenshots or recordings to Git.
"""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
from urllib.parse import parse_qs, urlsplit

from PIL import Image
from playwright.sync_api import expect

from benchmark_journey_checks import FOCUS_IN_VIEW
from interface_roles_checks import CONTROL
from studio_continuity_checks import ROOT, fixtures, studio


PAIR = ('1029505', '1029506')  # Blue Blitz / Lavender Limbo
MISSING = '1029507'            # Blue Breaker; fail until an explicit Retry.
POSE = '1035300'               # Snow Symbiote
MAGIK = 'Characters/1029'
EDIT = f'Characters/1035/{POSE}/Materials/MI_Body'


def read_art(cache):
    entries = json.loads((ROOT / 'gui/catalogue.json').read_text(encoding='utf-8'))['entries']
    art, names, masks, manifest = {}, {}, [], {}
    for key in (*PAIR, MISSING, POSE, 'pose'):
        if key == 'pose':
            # Never substitute a different costume (or an arbitrary cache revision).
            found = list((cache / 'fullskin-v1/subject-v1').glob(f'{POSE}-*.webp'))
            if len(found) != 1:
                raise ValueError(f'Expected one cached subject for {POSE}; found {len(found)}')
            path = found[0]
        else:
            entry = entries[key]
            assert entry['hero'] == key[:4] and not entry.get('hero_fallback')
            names[key] = entry['name']
            path = cache / 'catalogue/images' / (sha256(entry['image'].encode()).hexdigest() + '.webp')
        raw = art[key] = path.read_bytes()
        with Image.open(BytesIO(raw)) as image:
            image.load()
            manifest[key] = dict(size=image.size, sha256=sha256(raw).hexdigest())
            if key in PAIR:
                assert image.mode == 'RGBA'
                masks.append({(x, y) for x in range(8, image.width, 16) for y in range(8, image.height, 16)
                              if image.getpixel((x, y))[3] > 200})
    # Optional ambience from the same local cache; never fetch missing hero artwork.
    extra = cache / 'catalogue/hero-artwork.json'
    if extra.is_file():
        heroes = json.loads(extra.read_text(encoding='utf-8'))['entries']
        for hero in ('1029', '1035'):
            for kind in ('avatar', 'story', 'logo'):
                src = heroes.get(hero, {}).get(kind)
                if src:
                    path = cache / 'catalogue/hero-images' / (sha256(src.encode()).hexdigest() + '.webp')
                    if path.is_file():
                        art[f'/api/catalogue/hero/{hero}/{kind}'] = path.read_bytes()
    assert art[PAIR[0]] != art[PAIR[1]]
    overlap = len(masks[0] & masks[1]) / len(masks[0] | masks[1])
    assert overlap > .95, 'Recheck the pair: cached artwork no longer shares a close silhouette'
    manifest['sampled_alpha_iou'] = round(overlap, 4)
    return art, names, manifest


def story_routes(page, origin, art, names, problems):
    # No app fixtures in markup. Only the database, artwork and worker responses are simulated.
    def folder(path, label, **opts):
        return dict(type='folder', name=path.split('/')[-1], label=label, rel_path=path, **opts)

    tree = {'': [folder('Characters', 'Characters')], 'Characters': []}
    heroes = []
    for hero, name, keys in [('1029', 'Magik', (*PAIR, MISSING)), ('1035', 'Venom', (POSE,))]:
        root = f'Characters/{hero}'
        tree['Characters'].append(folder(root, name, thumbnail=f'/api/catalogue/hero/{hero}/avatar'))
        tree[root] = []
        skins = []
        for key in keys:
            path = f'{root}/{key}'
            thumb = f'/api/catalogue/thumbnail/{key}'
            full = f'/api/catalogue/fullskin/{key}' if key == POSE else ''
            skins.append(dict(name=names[key], path=path, icon=thumb, thumbnail=thumb, fullskin=full))
            tree[root].append(folder(path, names[key], thumbnail=thumb))
            tree[path] = [folder(path + '/Meshes', 'Meshes', thumbnail=thumb, fullskin=full)]
        heroes.append(dict(name=name, path=root, skins=skins))
    edit = dict(token='story-edit', name='MI_Body', selected=True, game_rel=EDIT,
                ui_preview=dict(colors=[[.31, .48, .74], [.86, .93, .98]]),
                file_type='material', char_id='1035', char_name='Venom', skin_id=POSE, skin_name=names[POSE])
    retried = False

    def respond(route):
        nonlocal retried
        url = urlsplit(route.request.url)
        path, params = url.path, parse_qs(url.query)
        if path in art:
            return route.fulfill(body=art[path], content_type='image/webp')
        if path == '/api/browse':
            return route.fulfill(json=tree.get(params.get('path', [''])[0], []))
        if path == '/api/imported':
            return route.fulfill(json=[edit])
        if path == '/api/check_mod_conflict':
            return route.fulfill(json={'default': False, 'mods': False})
        if path == '/api/catalogue/library':
            return route.fulfill(json={'heroes': heroes})
        if path.startswith(('/api/catalogue/thumbnail/', '/api/catalogue/icon/')):
            key = path.rsplit('/', 1)[-1]
            if key == MISSING:
                retried = retried or '_t' in params
                if not retried:
                    return route.fulfill(status=404, body='Missing costume art')
            if key in names:
                return route.fulfill(body=art[key], content_type='image/webp')
        if path == f'/api/catalogue/fullskin/{POSE}' and params.get('framing') == ['subject']:
            return route.fulfill(body=art['pose'], content_type='image/webp')
        if path == '/api/thumb' or (path.startswith('/api/catalogue/') and path != '/api/catalogue/status'):
            return route.fulfill(status=404, body='No other artwork')
        if path in ('/api/prefetch_thumbs', '/api/viewport_cancel'):
            return route.fulfill(json={'ok': True, 'cached': []})
        if path in ('/api/download_usmap', '/api/audio/labels/sheet'):
            return fixtures(route)
        if path == '/api/install_mod' or route.request.method != 'GET':
            problems.append(f'Unexpected {route.request.method} {path}')
            return route.abort()
        fixtures(route)

    page.route(origin + '/api/**', respond)


def journey(page, url, report, mode, theme, art, names):
    problems, stages = [], []
    page.on('pageerror', lambda error: problems.append(str(error)))
    page.set_default_timeout(6000)
    page.add_init_script(f"""localStorage.setItem('atelier.motion', '{mode}');
      localStorage.setItem('atelier.theme', '{theme}');""")
    story_routes(page, url, art, names, problems)
    page.goto(url)
    page.wait_for_selector('#sidebar-list .sb-item')
    page.evaluate('document.fonts.ready')
    assert page.evaluate('AtelierMotionPolicy.mode()') == mode
    expect(page.locator('html')).to_have_attribute('data-theme', theme)
    search = page.locator('#search-input')

    def card(path):
        return page.locator(f'#grid-area button.card[data-library-path="{path}"]')

    def ready(path):
        page.wait_for_function('p => _gridStatus === "ready" && nav.path === p && _gridRenderedPath === p', arg=path)

    def enter(path):
        card(path).press('Enter')
        ready(path)

    def focused(control):
        expect(control).to_be_focused()
        assert control.evaluate(FOCUS_IN_VIEW), f'Clipped return: {control}'

    def back(path):
        page.keyboard.press('Alt+ArrowLeft')
        ready(path.rsplit('/', 1)[0])
        focused(card(path))

    def record(stage):
        # Hold for visual review, NOT a timing measurement. Never fast-forward motion in a recording.
        page.wait_for_timeout(500)
        selected = page.evaluate('Object.values(sidebarData).filter(x => x.selected).map(x => x.game_rel)')
        assert selected == [EDIT], (stage, selected)
        assert not problems, problems
        stages.append(dict(stage=stage, folder=page.evaluate('nav.path'), query=search.input_value(), selected=selected))
        page.screenshot(path=report / f'{len(stages):02d}-{stage}.png')

    enter('Characters')
    # Show the real high-energy cutout during a pending read, not a fake model or result.
    venom = 'Characters/1035'
    costume = f'{venom}/{POSE}'
    enter(venom)
    expect(card(costume).locator('.card-name')).to_have_text(names[POSE])
    expect(card(costume).locator('.hero-portrait.loaded')).to_be_visible()
    record('hero-card')
    # Observe a real poster insertion without patching animation APIs or extending its lifetime.
    page.evaluate('''() => {
        window.storyReveal = null;
        const observer = new MutationObserver(() => {
            const poster = document.querySelector('#viewport-loading .vp-poster');
            if (!poster) return;
            window.storyReveal = poster.getAnimations().some(a =>
                a.effect.getKeyframes().some(k => 'clipPath' in k));
            observer.disconnect();
        });
        observer.observe(document.querySelector('#viewport-loading'), {childList:true});
    }''')
    held = []
    page.route(url + '/api/skin_meshes?**', lambda route: held.append(route))
    card(costume).press('p')
    poster = page.locator('#viewport-loading .vp-poster img')
    expect(poster).to_be_visible()
    expect(poster).to_have_attribute('src', f'/api/catalogue/fullskin/{POSE}?framing=subject')
    expect(page.locator('#viewport-close')).to_be_in_viewport(ratio=.99)
    expect(page.locator('#viewport-title')).to_contain_text(names[POSE])
    reveal = page.evaluate('window.storyReveal')
    assert reveal is (mode == 'full'), (mode, reveal)
    record('pending-model')
    compact = {}
    for width, height, minimum in [(536, 281, 150), (429, 225, 100)]:
        page.set_viewport_size({'width': width, 'height': height})
        expect(page.locator('#viewport-box.compact-studio')).to_be_visible()
        record(f'pending-{width}')
        for control in ('#viewport-title', '#viewport-panels', '#viewport-mat-save', '#viewport-close',
                        '#viewport-loading-slot', '#viewport-loading-msg', '.vp-poster img'):
            expect(page.locator(control)).to_be_in_viewport(ratio=.99)
        image = poster.bounding_box()
        for selector in ('#viewport-loading-slot', '#viewport-loading-msg'):
            row = page.locator(selector).bounding_box()
            assert image['y'] + image['height'] <= row['y'] + 1, (width, image, row)
        expect(page.locator('#viewport-panels')).to_have_text('Show panels')
        expect(page.locator('#viewport-loading-msg')).to_contain_text('Decoding model')
        stage = page.locator('#viewport-canvas').bounding_box()
        assert stage['height'] >= minimum and stage['width'] >= width - 12, stage
        compact[width] = stage
    page.set_viewport_size({'width': 1024, 'height': 768})
    expect(page.locator('#viewport-panels')).to_have_text('Hide panels')
    expect(poster).to_be_visible()
    assert len(held) == 1 and parse_qs(urlsplit(held[0].request.url).query)['skin_id'] == [POSE]
    page.keyboard.press('Escape')
    expect(poster).to_have_count(0)
    held[0].fulfill(json=[])
    focused(card(costume))
    back(venom)
    enter(MAGIK)
    ratios = {}
    for key in (*PAIR, MISSING):
        tile = card(f'{MAGIK}/{key}')
        caption = tile.locator('.card-name')
        expect(caption).to_have_text(names[key])
        expect(caption).to_be_in_viewport(ratio=.99)
        ratios[key] = round(caption.evaluate(CONTROL)['ratio'], 2)
        assert ratios[key] >= 4.5, (key, ratios)
        if key == MISSING:
            expect(tile.locator('.card-thumb svg')).to_be_visible()
            expect(tile.locator('img')).to_have_count(0)
        else:
            image = tile.locator('img.loaded')
            expect(image).to_be_visible()
            expect(image).to_have_css('filter', 'none')
            expect(image).to_have_attribute('src', f'/api/catalogue/thumbnail/{key}')
    second = f'{MAGIK}/{PAIR[1]}'
    enter(second)
    back(second)
    expect(page.locator('#viewport-overlay')).to_be_hidden()
    record('close-variants')
    missing = f'{MAGIK}/{MISSING}'
    enter(missing)
    opener = card(missing + '/Meshes')
    opener.press('p')
    path = page.locator('#library-preview-art-path')
    expect(path).to_have_text(missing + '/Meshes')
    retry = page.locator('#library-preview-retry')
    expect(retry).to_be_visible()
    expect(page.locator('#library-preview-message')).to_contain_text('unavailable.')
    record('art-unavailable')
    retry.press('Enter')
    recovered = page.locator('#library-preview-edited img')
    expect(recovered).to_be_visible()
    assert urlsplit(recovered.get_attribute('src')).path == f'/api/catalogue/thumbnail/{MISSING}'
    expect(path).to_have_text(missing + '/Meshes')
    expect(retry).to_be_hidden()
    close = page.locator('#library-preview-close')
    focused(close)
    for key in ('Tab', 'Shift+Tab'):
        page.keyboard.press(key)
        focused(close)
    record('same-target-retry')
    page.keyboard.press('Escape')
    focused(opener)
    back(missing)

    if page.evaluate('AtelierSearch.scope()') != 'folder':
        page.locator('#search-scope').press('Enter')
    search.fill('Blitz')
    expect(page.locator('#grid-area button.card')).to_have_count(1)
    first = f'{MAGIK}/{PAIR[0]}'
    enter(first)
    back(first)
    expect(search).to_have_value('Blitz')
    summary = page.locator('#tray-hidden-included')
    show = page.locator('#tray-show-all')
    expect(summary).to_be_visible()
    tray = page.locator('#sidebar')
    expect(tray.get_by_role('status')).to_have_count(1)
    expect(tray.locator('#tray-composition:visible, #sel-count:visible, .tray-filter-summary:visible, '
                        '.tray-empty-filtered:visible')).to_have_count(0)
    expect(summary).to_have_text('1 included · 0 visible with this search')
    expect(show).to_have_accessible_name('Show included edits')
    labels = (summary.inner_text(), show.inner_text())
    record('hidden-not-excluded')
    show.press('Enter')
    expect(page.locator('#sidebar-list .sb-item')).to_be_visible()
    expect(show).to_have_text('Return to filtered tray')
    expect(search).to_have_value('Blitz')
    record('included-edit')
    show.press('Enter')
    expect(summary).to_have_text(labels[0])
    expect(search).to_have_value('Blitz')

    review = page.locator('#install-btn')
    review.press('Enter')
    overlay = page.locator('#export-review-overlay')
    expect(overlay).to_be_visible()
    target = overlay.locator('.export-review-target-costume')
    expect(target.locator('strong')).to_have_text(names[POSE])
    expect(target.locator('figcaption')).to_contain_text('Game original')
    image = target.locator('img')
    expect(image).to_have_attribute('src', f'/api/catalogue/fullskin/{POSE}?framing=subject')
    expect(image).to_be_visible()
    expect(image).to_have_css('filter', 'none')
    target.scroll_into_view_if_needed()
    expect(target).to_be_in_viewport(ratio=.99)
    record('target-not-filter')
    page.keyboard.press('Escape')
    expect(overlay).to_be_hidden()
    focused(review)
    expect(search).to_have_value('Blitz')
    expect(summary).to_have_text(labels[0])
    record('review-exit')
    return dict(theme=theme, stages=stages, poster_reveal=reveal, compact=compact,
                label_contrast=ratios, filtered_tray=labels)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--art-cache', required=True, type=Path)
    parser.add_argument('--report-dir', required=True, type=Path)
    parser.add_argument('--replay', action='store_true', help='Keep an uncut local WebM per mode')
    args = parser.parse_args()
    report = args.report_dir.resolve()
    if report.is_relative_to(args.art_cache.resolve()) or report.is_relative_to(ROOT):
        parser.error('Use a fresh evidence folder outside the cache and repository')
    art, names, manifest = read_art(args.art_cache)
    report.mkdir(parents=True)
    runs = {}
    size = dict(width=1024, height=768)
    with studio() as (host, url):
        for mode, theme in [('full', 'dark'), ('calm', 'light'), ('off', 'dark')]:
            dest = report / mode
            dest.mkdir()
            print(f'{mode} / {theme}', flush=True)
            options = dict(record_video_dir=dest, record_video_size=size) if args.replay else {}
            context = host.browser.new_context(viewport=size, **options)
            context.route('**/*', lambda r: r.continue_() if r.request.url.startswith(url + '/') else r.abort())
            page = context.new_page()
            try:
                runs[mode] = journey(page, url, dest, mode, theme, art, names)
            finally:
                context.close()
        sha = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
        data = dict(revision=sha, browser=host.browser.version, viewport=size, artwork=manifest, runs=runs)
        (report / 'story.json').write_text(json.dumps(data, indent=2), encoding='utf-8')
    for mode, run in runs.items():
        assert run['stages'] == runs['full']['stages'], mode
        assert run['filtered_tray'] == runs['full']['filtered_tray'], mode
    print('Same identity, recovery, inclusion and Review exit in Full, Calm and Off; no export.')


if __name__ == '__main__':
    main()
