# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Opt-in check of four installed Warlock sections and restoration of a draft.

Use a fresh isolated source app with -Automation, an empty active project
named Pilot-... and a test-mods destination. No assets are saved or exported.
Use --edge on Windows to exercise ANGLE and parallel shader compilation.
"""
import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from dev_session import browser_cookies
from native_asset_case import checked, scratch, sha

ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / '.agents/skills/atelier-mod-workflows/references/hero-audit'
sys.path.insert(0, str(AUDIT))
import capture  # noqa: E402


def record(args, answer, message):
    (args.report_dir / 'results.json').write_text(
        json.dumps(answer, indent=2, allow_nan=False), encoding='utf-8')
    print(message, flush=True)


def screenshot(tab, args, name):
    tab.mouse.move(6, 6)
    tab.screenshot(path=str(args.report_dir / (name + '.png')), timeout=25000)


def surface_proof(before, args, form, num, path):
    state = before['state']
    assert state['scope'][1:] == [args.project, '1046302', '0' if form == 'lobby' else None, True]
    assert bool(state['draft']) == (num == '01')
    assert state['mesh'] == 'Characters/1046/1046302/Meshes/SK_1046_1046302' + ('_Lobby' if form == 'lobby' else '')
    assert state['materialPath'] == path and not before['isolated']
    assert state['effect'] == ('warlockRing' if num == '01' else None)
    assert state['parent'] == 'Characters/1046/1046CommonMaterial/302/M_1046302_Body'
    assert state['skinned'] and state['skin']['bones'] > 0
    assert state['sameMap'] and state['texture'] and state['textureSource']
    assert {'skinIndex', 'skinWeight', 'position', 'uv'} <= set(state['attributes'])
    assert not state['playing'] and state['via'] in ('imports', 'component')
    textures = state['textures']
    assert 'XKTex2' not in textures
    if num == '01':
        assert textures['BaseTexture1'] == 'VFX/Textures/Common/Trails/T_Trails_10_006_M'
        assert textures['GalaxyMask'] == 'Characters/1046/1046302/Texture/T_1046302_Body_01_Mask_D'
        colours = {c['name']: c['rgba'] for c in state['controls']}
        assert set(colours) == {'BlackHole_OS', 'BlackHoleColor', 'Step2Color', 'Step3Color'}
        assert colours['BlackHole_OS'][3] > 0
    else:
        assert 'BaseTexture1' not in textures


def restored(before, during, after):
    original = before['state']
    for phase, observation in [('during', during), ('after', after)]:
        for key, value in original.items():
            actual = observation['state'][key]
            if key == 'camera':
                assert len(value) == len(actual)
                assert max(abs(x-y) for x, y in zip(value, actual)) < 1e-8, (phase, key)
            else:
                assert value == actual, (phase, key)
    assert during['isolated'] == original['selectedGroup'] and not after['isolated']
    assert before['gpu'] == after['gpu']

    def draws(rows):
        return sorted(json.dumps(row, sort_keys=True) for row in rows)

    assert draws(before['draws']) == draws(after['draws'])
    assert 0 < len(during['draws']) < len(before['draws'])
    # The inspection pass uses display copies and a selective bloom pass.
    # Match both rendered variants against those of the selected group.
    selected = [call for call in before['draws'] if call['object'] == original['object']
                and (not original['groups'] or call['group'] == original['group'])]
    assert draws(selected) == draws(during['draws'])
    assert any(call['map'] == original['texture'] and call['textureSource'] == original['textureSource']
               for call in during['draws'])
    assert all(call['geometry'] == original['geometry'] for call in during['draws'])


def probe(tab, args, answer, form, num):
    label = f'{form}-{num}'
    folder = 'Lobby/' if form == 'lobby' else ''
    path = f'Characters/1046/1046302/Materials/{folder}MI_1046302_Body_{num}'
    names = tab.evaluate('__pilotSections.names()')
    key, = [name for name, actual in names.items() if actual == path]
    if not tab.locator('#assembly-search').is_visible():
        tab.locator('#viewport-inspector-mode').click()
    candidates = tab.locator(f'#assembly-sections .assembly-section[data-material="{key}"]')
    expect(candidates.first).to_be_visible(timeout=20000)
    case = answer['checks'][label] = {'groups': candidates.count(), 'dirty': num == '01'}
    candidates.first.press('Enter')
    tab.wait_for_function('key=>__pilotSections.selected()===key', arg=key)
    expect(tab.locator('#assembly-material-context')).to_contain_text(path)
    tab.evaluate('__pilotSections.pause()')
    tab.evaluate('__pilotSections.wait(8)')
    if case['dirty']:
        field = tab.locator('#viewport-material-editor input.vp-hex:visible').first
        expect(field).to_be_visible()
        field.fill('#83B6C9')
        field.press('Tab')
        tab.wait_for_function('__pilotSections.dirty()>0', timeout=5000)
    isolate = tab.get_by_role('button', name='Isolate material preview', exact=True)
    expect(isolate).to_be_visible(timeout=10000)
    tab.evaluate('__pilotSections.wait(12)')
    isolate.evaluate('e=>e.scrollIntoView({block:"nearest"})')

    def observe(phase):
        tab.evaluate('__pilotSections.wait(6)')
        case[phase] = tab.evaluate('__pilotSections.observe()')
        screenshot(tab, args, f'{label}-{phase}')
        record(args, answer, f'{label} {phase}')
        return case[phase]

    before = observe('before')
    surface_proof(before, args, form, num, path)
    isolate.press('Enter')
    restore = tab.get_by_role('button', name='Restore view', exact=True)
    expect(restore).to_be_visible()
    during = observe('isolated')
    tab.keyboard.press('Escape')
    expect(restore).to_be_hidden()
    after = observe('restored')
    restored(before, during, after)
    case['ok'] = True
    if case['dirty']:
        tab.locator('.vp-revert-material').click()
        tab.wait_for_function('__pilotSections.dirty()===0')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', required=True)
    parser.add_argument('--data-dir', type=Path, required=True)
    parser.add_argument('--report-dir', type=Path, required=True)
    parser.add_argument('--edge', action='store_true')
    args = parser.parse_args()
    cookies = browser_cookies(args.url)
    data = checked(args.data_dir)
    config = json.loads(checked(data / 'mr_config.json').read_bytes())
    args.report_dir = scratch(data, args.report_dir, ROOT, config['paks'])
    args.project = config['active_project']
    if not re.fullmatch('Pilot-[A-Za-z0-9-]+', args.project):
        parser.error('Use a new Pilot-... project.')
    project = checked(data / 'assets/projects' / args.project)
    if (not project.is_dir() or (project / 'Characters').exists()
            or any((data / 'test-mods').iterdir())):
        parser.error('Start with an empty project and an empty test-mods directory.')
    args.timeout = 220
    args.report_dir.mkdir(parents=True)
    catalogue = capture.request_json(args.url, '/api/catalogue/library')
    costume, = [{**item, 'hero_path': hero['path'], 'id': '1046302'}
                for hero in catalogue['heroes'] for item in hero['skins']
                if item['path'] == 'Characters/1046/1046302']
    answer = dict(ok=False, checks={}, events=[], writes=[], errors=[],
                  in_game_verified=False,
                  sources={name: sha(ROOT / 'gui' / name) for name in (
                      'viewport.js', 'viewport-inspection.js', 'viewport-preparation.js',
                      'viewport-materials.js', 'viewport-isolation.js', 'assembly.js', 'assembly-data.js')})
    observer = (AUDIT / 'viewport_probe.js').read_text('utf-8') + '\n' + (
        ROOT / 'tests/asset_surface_probe.js').read_text('utf-8')

    def observe(route):
        response = route.fetch(timeout=45000)
        route.fulfill(response=response, body=response.text() + '\n' + observer)

    def guard(route):
        if route.request.method == 'POST':
            answer['writes'].append(urlsplit(route.request.url).path)
            route.abort()
        else:
            route.continue_()

    def log(event):
        text = event['entry'].get('text', '')
        if re.search('Program object|GL_INVALID|shader error|WebGL: CONTEXT_LOST', text, re.I):
            answer['events'].append(text[:180])

    with sync_playwright() as manager:
        options = dict(channel='msedge', args=['--enable-gpu', '--use-angle=d3d11']) if args.edge else {}
        browser = manager.chromium.launch(headless=True, **options)
        tab = browser.new_page(viewport={'width': 1440, 'height': 900}, reduced_motion='reduce')
        tab.context.add_cookies(cookies)
        dev = tab.context.new_cdp_session(tab)
        dev.send('Log.enable')
        dev.on('Log.entryAdded', log)
        tab.on('pageerror', lambda error: answer['errors'].append(str(error)[:180]))
        tab.route(re.compile(r'/static/viewport\.js(?:\?.*)?$'), observe)
        tab.route(re.compile(r'/api/(?:material_save|asset_opts|install_mod|material_custom_texture|material_reset|material_replace)(?:\?.*)?$'), guard)
        try:
            tab.goto(args.url, wait_until='domcontentloaded', timeout=90000)
            tab.wait_for_function("window.atelierHeroAudit && window.__pilotSections && window.AtelierWorkspace")
            if tab.locator('#changelog-done').is_visible():
                tab.locator('#changelog-done').click()
            tab.wait_for_function('name=>window.atelierProject?.()===name', arg=args.project)
            capture.choose(tab, costume)
            capture.wait_for_preview(tab, costume, None, None, args)
            for form in ['gameplay', 'lobby']:
                if form == 'lobby':
                    with tab.expect_response(re.compile('/api/skin_lobby_forms'), timeout=90000) as response:
                        tab.locator('#viewport-load-lobby-forms').evaluate('button=>button.click()')
                    reply = response.value.json()
                    assert reply['ok'] and [str(f['shape']) for f in reply['forms']] == ['0']
                    tab.wait_for_function('!atelierHeroAudit.state().formsLoading')
                    tab.locator('#viewport-lobby-form').select_option('0', force=True)
                    capture.wait_for_preview(tab, costume, '0', None, args)
                tab.wait_for_function('__pilotSections.ready()', timeout=150000)
                tab.locator('#viewport-lighting').select_option('studio', force=True)
                for control in ('grid', 'pbr'):
                    tab.locator('#viewport-' + control).evaluate(
                        "e=>{if(e.getAttribute('aria-pressed')==='true')e.click()}")
                tab.evaluate('__pilotSections.pause()')
                assert not tab.evaluate('atelierHeroAudit.details().pbr')
                for num in ['02', '01']:
                    probe(tab, args, answer, form, num)
            assert not answer['errors'] and not answer['writes'] and not answer['events']
            assert not (project / 'Characters').exists() and not any((data / 'test-mods').iterdir())
            answer['ok'] = True
        except Exception:
            if not tab.is_closed():
                screenshot(tab, args, 'failure')
            raise
        finally:
            record(args, answer, 'PASS' if answer['ok'] else 'FAIL')
            browser.close()


if __name__ == '__main__':
    main()
