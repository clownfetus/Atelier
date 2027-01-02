# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Launch a hidden native WebView2 window against the real local backend, then close it.

Requires ATELIER_DATA_DIR. Updates and thumbnail prefetch are suppressed in this smoke only.
"""
import argparse
import json
import os
from pathlib import Path
import socket
import sys
import threading
import time
from wsgiref.simple_server import WSGIRequestHandler

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def check_interface_scale(page, window):
    from playwright.sync_api import expect

    edits = [dict(token=f'scale-{i}', name=f'T_Example_{i}_D', file_type='texture',
                  game_rel=f'Characters/1000/1000001/Textures/T_Example_{i}_D',
                  char_id='1000', skin_id='1000001', char_name='Fixture hero',
                  skin_name='Fixture costume', selected=True) for i in range(24)]
    pattern = '**/api/imported'
    page.route(pattern, lambda route: route.fulfill(json=edits))
    window.resize(960, 580)
    try:
        page.reload()
        picker = page.get_by_label('Interface scale', exact=True)
        page.evaluate('openPaths()')
        page.locator('#settings-tab-appearance').click()
        picker.wait_for(timeout=5000)
        assert picker.input_value() == '100'
        page.locator('#setup-close').click()
        page.wait_for_function("document.querySelectorAll('#sidebar-list .sb-item').length === 24")
        metrics = """() => {
            const list = document.querySelector('#sidebar-list');
            const bounds = list.getBoundingClientRect();
            const body = list.parentElement.getBoundingClientRect();
            const top = body.height ? Math.max(bounds.top, body.top) : bounds.top;
            const bottom = Math.min(body.height ? body.bottom : innerHeight, bounds.bottom);
            const completeRows = [...list.querySelectorAll('.sb-item')].filter(row => {
                const box = row.getBoundingClientRect();
                return box.top >= top && box.bottom <= bottom;
            }).length;
            return {width: innerWidth, height: innerHeight, dpr: devicePixelRatio,
                    completeRows, visibleListHeight: Math.max(0, bottom - top)};
        }"""
        baseline = page.evaluate(metrics)
        page.keyboard.press('Control+Minus')
        page.wait_for_function("localStorage.getItem('atelier.interfaceScale') === '90'")
        page.evaluate('openPaths()')
        page.locator('#settings-tab-appearance').click()
        assert picker.input_value() == '90'
        picker.select_option('75')
        page.wait_for_function('dpr => Math.abs(devicePixelRatio / dpr - .75) < .01', arg=baseline['dpr'])
        page.locator('#setup-close').click()
        compact = page.evaluate(metrics)
        assert compact['width'] > baseline['width'] and compact['completeRows'] > baseline['completeRows'], (baseline, compact)
        expect(page.locator('#install-btn')).to_be_in_viewport(ratio=1)

        # A WebView can keep its zoom across navigations. Reset the host directly
        # to prove the saved preference is actually reapplied by page startup.
        assert page.evaluate('pywebview.api.set_window_scale(100)')
        page.wait_for_function('dpr => Math.abs(devicePixelRatio / dpr - 1) < .01', arg=baseline['dpr'])
        page.reload()
        page.wait_for_function('dpr => Math.abs(devicePixelRatio / dpr - .75) < .01', arg=baseline['dpr'])
        page.evaluate('openPaths()')
        page.locator('#settings-tab-appearance').click()
        assert picker.input_value() == '75'
        picker.select_option('125')
        page.wait_for_function('dpr => Math.abs(devicePixelRatio / dpr - 1.25) < .01', arg=baseline['dpr'])
        page.locator('#setup-close').click()
        page.locator('#search-input').focus()
        page.keyboard.press('Control+0')
        page.wait_for_function('dpr => Math.abs(devicePixelRatio / dpr - 1) < .01', arg=baseline['dpr'])
        page.keyboard.press('Control+Shift+Equal')
        page.wait_for_function("localStorage.getItem('atelier.interfaceScale') === '110'")
        page.keyboard.press('Control+0')
        page.wait_for_function("localStorage.getItem('atelier.interfaceScale') === '100'")
        window.resize(820, 460)
        page.wait_for_function('innerHeight <= 430')
        expect(page.locator('#install-btn')).to_be_in_viewport(ratio=1)
        controls = page.locator('#sidebar').get_by_role('button', name='Filter', exact=True)
        expect(controls).to_have_attribute('aria-expanded', 'false')
        expect(page.locator('#mod-name-input')).to_be_in_viewport(ratio=1)
        expect(page.locator('#tray-search')).to_be_in_viewport(ratio=1)
        expect(page.locator('#tray-controls')).to_be_hidden()
        small = page.evaluate(metrics)
        page.screenshot(path=str(Path(os.environ['ATELIER_DATA_DIR']) / 'desktop-tray-short.png'), animations='disabled')
        assert small['completeRows'] >= 1, small

        controls.focus()
        page.keyboard.press('Enter')
        expect(controls).to_have_attribute('aria-expanded', 'true')
        page.keyboard.press('Escape')
        expect(controls).to_be_focused()
        page.locator('#mod-name-input').fill('Compact tray fixture')
        page.locator('#tray-search').fill('T_Example_1_D')
        expect(page.locator('#sidebar-list .sb-item')).to_have_count(1)
        expect(page.locator('#install-btn')).to_be_in_viewport(ratio=1)
        expect(controls).to_have_attribute('aria-expanded', 'false')
        expect(controls).to_have_accessible_description('Filters active')
        expect(page.locator('#tray-search')).to_be_in_viewport(ratio=1)
        expect(page.locator('#sidebar-list .sb-item')).to_have_count(1)
        expect(page.locator('#mod-name-input')).to_have_value('Compact tray fixture')
        expect(page.locator('#tray-search')).to_have_value('T_Example_1_D')
        page.locator('#tray-search').fill('')
        for _ in range(3):
            page.keyboard.press('Control+Minus')
        page.wait_for_function('dpr => Math.abs(devicePixelRatio / dpr - .75) < .01', arg=baseline['dpr'])
        if controls.get_attribute('aria-expanded') == 'true':
            controls.click()
        expect(page.locator('#install-btn')).to_be_in_viewport(ratio=1)
        page.locator('#install-btn').click(trial=True)
        short = page.evaluate(metrics)
        assert short['completeRows'] >= 2, short
        page.screenshot(path=str(Path(os.environ['ATELIER_DATA_DIR']) / 'desktop-tray-short-75.png'), animations='disabled')
        page.keyboard.press('Control+0')
        page.wait_for_function("localStorage.getItem('atelier.interfaceScale') === '100'")
        for _ in range(2):
            page.keyboard.press('Control+Equal')
        page.wait_for_function('dpr => Math.abs(devicePixelRatio / dpr - 1.25) < .01', arg=baseline['dpr'])
        expect(page.locator('#install-btn')).to_be_in_viewport(ratio=1)
        page.locator('#install-btn').click(trial=True)
        page.keyboard.press('Control+0')
        page.wait_for_function("localStorage.getItem('atelier.interfaceScale') === '100'")
        return {'default': baseline, 'compact': compact, 'short_window': {'100': small, '75': short}}
    finally:
        page.unroute(pattern)
        window.resize(1400, 900)
        page.reload()
        page.wait_for_selector('#grid-area .card')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixtures', action='store_true', help='Use synthetic folders in isolated data; no game install required')
    parser.add_argument('--interactions', action='store_true', help='Exercise real WebView2 mouse/keyboard input through CDP and capture screenshots')
    parser.add_argument('--benchmark-journey', action='store_true',
                        help='Check benchmark keyboard return and 125%% scaling in a hidden fixture WebView2')
    args = parser.parse_args()
    if args.benchmark_journey and not args.fixtures:
        parser.error('--benchmark-journey requires --fixtures')
    if not os.environ.get('ATELIER_DATA_DIR'):
        raise SystemExit('Set ATELIER_DATA_DIR to isolated development data.')
    if args.interactions or args.benchmark_journey:
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            debug_port = listener.getsockname()[1]
        browser_args = os.environ.get('WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS', '')
        os.environ['WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS'] = f'{browser_args} --remote-debugging-port={debug_port}'.strip()
    print('Loading native desktop dependencies...', flush=True)
    from atelier import config as C
    from atelier.web import routes as R
    from atelier.web.app import local_server
    if args.fixtures:
        R._get_latest_usmap_from_github = lambda: None
        Path(C.project_dir('Desktop fixture')).mkdir(parents=True, exist_ok=True)
        C.set_active_project('Desktop fixture')
    import webview
    print('Starting native WebView2...', flush=True)

    class Quiet(WSGIRequestHandler):
        def log_message(self, *_args):
            pass

    replacement_uploads=[]
    def app(env, respond):
        if args.fixtures and env['PATH_INFO']=='/api/replace_texture':
            body=env['wsgi.input'].read(int(env.get('CONTENT_LENGTH','0')))
            replacement_uploads.append({'project':env.get('HTTP_X_ATELIER_PROJECT'),'has_png':b'\x89PNG\r\n\x1a\n' in body,'has_filename':b'native-drop.png' in body})
            data=json.dumps({'ok':True,'token':'native-drop-fixture'}).encode();respond('200 OK',[('Content-Type','application/json'),('Content-Length',str(len(data)))]);return [data]
        stubs = {'/api/update_check': {'available': False},
                 '/api/download_usmap': {'ok': True, 'path': C.USMAP},
                 '/api/prefetch_thumbs': {'ok': True},
                 '/api/usmap_update_check': {'ok': True}}
        stubs['/api/catalogue/status'] = {'updating': False, 'portraits': 803}
        if args.fixtures: stubs['/api/catalogue/library'] = {'heroes': []}
        if args.fixtures:
            stubs.update({
                '/api/setup_status': {'configured': True}, '/api/prereqs': {'issues': []},
                '/api/index_warnings': {'failed': []}, '/api/stale_mips': {'ok': True, 'count': 0},
                '/api/browse': [dict(type='folder', name=name, label=name, rel_path=name, count=3)
                                for name in ('Characters', 'UI', 'VFX', 'Maps')],
            })
        if env['PATH_INFO'] in stubs:
            data = json.dumps(stubs[env['PATH_INFO']]).encode()
            respond('200 OK', [('Content-Type', 'application/json'), ('Content-Length', str(len(data)))])
            return [data]
        return R.app(env, respond)

    server = local_server(app, Quiet)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    from atelier.window_theme import WindowTheme
    native_appearance = WindowTheme(C.DATA_ROOT)
    window = webview.create_window('Atelier development smoke',
        f'http://127.0.0.1:{server.server_port}{server.session.launch_path}', hidden=True, width=1400, height=900,
        background_color=native_appearance._background(), js_api=native_appearance)
    native_appearance._attach(window)
    result = {}

    def verify():
        try:
            deadline = time.monotonic() + 60
            data = {}
            while time.monotonic() < deadline:
                data = window.evaluate_js("""({
                  title: document.title,
                  cards: document.querySelectorAll('#grid-area .card').length,
                  viewport: typeof window.AtelierViewport === 'object',
                  project: window.atelierProject?.(),
                  items: typeof allItems === 'undefined' ? 0 : allItems.length,
                  status: document.querySelector('.overlay.active')?.id || '',
                  icons: document.querySelectorAll('svg.lucide').length,
                  font: document.fonts.check('14px Inter'),
                  logo: document.querySelector('.studio-brand img')?.naturalWidth || 0,
                  renderer: navigator.userAgent
                })""")
                if data and data.get('items') and data.get('viewport') and data.get('project') and data.get('icons'):
                    result.update(data)
                    break
                time.sleep(0.2)
            if not result:
                result.update(error='Interface did not become ready within 60 seconds', last_state=data)
            else:
                themes = window.evaluate_js("""(() => {
                  const picker = document.querySelector('#settings-theme');
                  return ['light', 'dark', 'system'].map(value => {
                    picker.value = value; picker.dispatchEvent(new Event('change'));
                    return {preference:value, theme:document.documentElement.dataset.theme,
                      settings:document.getElementById('settings-theme').value};
                  });
                })()""")
                assert result['font'] and result['logo'] > 0, result
                assert all(t['settings'] == t['preference'] for t in themes), themes
                assert [t['theme'] for t in themes[:2]] == ['light', 'dark'], themes
                result['themes'] = themes
                if args.fixtures:
                    window.evaluate_js("""(() => {
                      window.__nativeDrop=null;const old=refreshEditedTexture;let refreshed=false;
                      refreshEditedTexture=()=>{refreshed=true;};
                      const bytes=Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jX1sAAAAASUVORK5CYII='),c=>c.charCodeAt(0));
                      const file=new File([bytes],'native-drop.png',{type:'image/png'});
                      replaceTextureFromFile(file,'Fixture/NativeDrop').then(()=>{window.__nativeDrop={noPath:!file.path,refreshed};refreshEditedTexture=old;});
                    })()""")
                    deadline=time.monotonic()+10
                    while time.monotonic()<deadline:
                        native_drop=window.evaluate_js('window.__nativeDrop')
                        if native_drop:break
                        time.sleep(.05)
                    assert native_drop=={'noPath':True,'refreshed':True},native_drop
                    assert replacement_uploads==[{'project':'Desktop%20fixture','has_png':True,'has_filename':True}],replacement_uploads
                    result['texture_byte_drop']=native_drop
                appearance = window.evaluate_js("""(() => {
                  const picker = document.querySelector('#settings-theme');
                  const rows = [];
                  for (const mode of ['light', 'dark']) {
                    picker.value=mode; picker.dispatchEvent(new Event('change'));
                    for (const preset of ['studio','darcula','repak']) {
                      document.querySelector('[data-theme-preset="'+preset+'"]').click();
                      const select = document.querySelector('#settings-theme'), option=select.options[0];
                      const probe=document.createElement('span');
                      probe.style.color=CSS.supports('appearance','base-select') && option.matches(':checked')
                        ? 'var(--md-sys-color-on-secondary-container)' : 'var(--text)';
                      document.body.append(probe); const expected=getComputedStyle(probe).color; probe.remove();
                      rows.push({mode, preset, theme:document.documentElement.dataset.theme,
                        palette:document.documentElement.dataset.palette,
                        scheme:getComputedStyle(select).colorScheme,
                        text:getComputedStyle(select).color, option:getComputedStyle(option).color, expected,
                        optionBackground:getComputedStyle(option).backgroundColor,
                        brand:getComputedStyle(document.querySelector('.studio-brand')).color===getComputedStyle(document.body).color});
                    }
                  }
                  document.querySelector('[data-theme-color="background"]').value='#080808';
                  document.querySelector('[data-theme-color="background"]').dispatchEvent(new Event('input'));
                  const customBackground=getComputedStyle(document.body).backgroundColor;
                  const name=document.getElementById('theme-palette-name');
                  name.value='Desktop custom'; name.dispatchEvent(new Event('input'));
                  document.getElementById('theme-palette-save').click();
                  const saved=document.querySelector('[data-saved-palette]');
                  const savedPalette=!!saved && saved.getAttribute('aria-pressed')==='true';
                  document.getElementById('theme-palette-delete').click();
                  document.querySelector('[data-theme-preset="studio"]').click();
                  return {rows, customBackground,
                    savedPalette, enhancedPicker:CSS.supports('appearance','base-select'),
                    nativeColors:[...document.querySelectorAll('[data-theme-color]')].every(el=>el.type==='color' && typeof el.showPicker==='function'),
                    menuLast:document.querySelector('#topbar > :last-child').id==='menu-btn',
                    headerPickers:document.querySelectorAll('#topbar [data-theme-picker]').length};
                })()""")
                assert appearance['nativeColors'] and appearance['menuLast'] and appearance['savedPalette'] and appearance['headerPickers'] == 0, appearance
                assert appearance['customBackground'] == 'rgb(8, 8, 8)', appearance
                assert all(row['theme'] == row['mode'] and row['palette'] == row['preset']
                           and row['scheme'] == row['mode'] and row['expected'] == row['option']
                           and row['optionBackground'] != 'rgba(0, 0, 0, 0)'
                           and row['brand']
                           for row in appearance['rows']), appearance
                result['appearance'] = appearance
                motion = window.evaluate_js("""(() => {
                  const host = document.createElement('span'); host.style.cssText = 'display:block;width:73px;height:36px';
                  document.body.append(host);
                  const glyph = AtelierMotion.glyph.mount(host, {state:'busy', reducedMotion:'reduce'});
                  const tier = host.dataset.glyphTier;
                  const states = ['busy', 'success', 'warning', 'error', 'info'].map(state => { glyph.set(state); return host.dataset.glyphState; });
                  glyph.destroy(); glyph.destroy();
                  const clean = !host.children.length && !host.hasAttribute('data-atelier-motion');
                  host.remove(); return {tier, states, clean};
                })()""")
                assert motion == {'tier': 'inline', 'states': ['busy', 'success', 'warning', 'error', 'info'], 'clean': True}, motion
                result['glyph_motion'] = motion
                # A hidden or motion-off launch keeps the one still logo in the header.
                logo_motion = window.evaluate_js("""(() => {
                  const preference = document.getElementById('settings-motion');
                  const previous = preference.value;
                  preference.value = 'off'; preference.dispatchEvent(new Event('change'));
                  const host = document.createElement('span');
                  document.body.append(host);
                  let completed = 0;
                  const entrance = AtelierMotion.glyph.entrance(host, {preview:true, onDone:() => completed++});
                  const marks = [...document.querySelectorAll('.studio-brand > img, .studio-brand > [data-glyph-entrance]')]
                    .filter(mark => !mark.hidden && getComputedStyle(mark).visibility === 'visible' &&
                      mark.getBoundingClientRect().width > 0);
                  const check = {completed, rendered:!!entrance, glyphs:host.childElementCount, visibleMarks:marks.length,
                    startupAPI:typeof AtelierLogoEntranceUI.destroy === 'function'};
                  host.remove();
                  preference.value = previous; preference.dispatchEvent(new Event('change'));
                  return check;
                })()""")
                assert logo_motion == {'completed': 1, 'rendered': False, 'glyphs': 0, 'visibleMarks': 1,
                                       'startupAPI': True}, logo_motion
                result['logo_entrance'] = logo_motion
                empty_motion = window.evaluate_js("""(() => {
                  const wrapper = document.createElement('div');
                  document.body.append(wrapper);
                  const instance = AtelierEmptyGlyph.mount(wrapper);
                  const host = wrapper.querySelector('.empty-state-glyph');
                  const check = {state:host.dataset.glyphState, hidden:host.getAttribute('aria-hidden'),
                    animations:host.getAnimations({subtree:true}).length,
                    sidebarAPI:typeof AtelierEmptyAssetsUI.confirmed === 'function'};
                  instance.destroy(); instance.destroy();
                  check.clean = !wrapper.children.length;
                  wrapper.remove();
                  return check;
                })()""")
                assert empty_motion == {'state': 'info', 'hidden': 'true', 'animations': 0,
                                        'sidebarAPI': True, 'clean': True}, empty_motion
                result['empty_assets_motion'] = empty_motion
                polish = window.evaluate_js("""(() => {
                  const motion=document.getElementById('settings-motion');motion.value='off';motion.dispatchEvent(new Event('change'));
                  const density=document.getElementById('settings-density');density.value='compact';density.dispatchEvent(new Event('change'));
                  const operation=toastSpinner('Native packing fixture');operation.resolve('Native complete','success',4000);
                  const same=operation.isConnected && operation.dataset.operationState==='success';operation.remove();
                  toast('Native repeat fixture','info');toast('Native repeat fixture','info');
                  const repeated=document.querySelector('.toast-repeat')?.textContent==='×2';
                  document.getElementById('toast-area').replaceChildren();
                  const host=document.createElement('div');document.body.append(host);
                  const instance=AtelierMotion.glyph.mount(host,{state:'busy',size:24});
                  const staticMotion=AtelierMotionPolicy.mode()==='off' && host.getAnimations({subtree:true}).length===0;instance.destroy();instance.destroy();host.remove();
                  AtelierPolish.importStart([{name:'A',game_rel:'A'},{name:'B',game_rel:'B'}]);
                  AtelierPolish.importProgress({game_rel:'A',ok:true});AtelierPolish.importProgress({game_rel:'B',ok:false});
                  const segments=document.querySelectorAll('#import-segments [data-state=done]').length===1 && document.querySelectorAll('#import-segments [data-state=failed]').length===1;
                  const palette=document.querySelector('[data-theme-preset=blueprint]');palette.click();
                  const newPalette=document.documentElement.dataset.palette==='blueprint';
                  document.querySelector('[data-theme-preset=studio]').click();
                  const theme=document.getElementById('settings-theme');theme.value='dark';theme.dispatchEvent(new Event('change'));
                  return {same,repeated,staticMotion,segments,newPalette,compact:document.documentElement.dataset.density==='compact',
                    continuity:typeof AtelierContinuity.closeEditor==='function',roster:typeof AtelierRoster.show==='function',
                    logoStill:document.querySelector('.studio-brand').getAttribute('role')==='img'};
                })()""")
                assert all(polish.values()), polish
                deadline=time.monotonic()+5
                while time.monotonic()<deadline:
                    saved=json.loads(native_appearance._path.read_text(encoding='utf-8')) if native_appearance._path.exists() else {}
                    if saved.get('preference')=='dark' and saved.get('dark')=='#0d151f': break
                    time.sleep(.05)
                assert saved.get('preference')=='dark', saved
                import ctypes
                from ctypes import wintypes
                hwnd=int(window.native.Handle.ToInt64())
                get_attribute=ctypes.windll.dwmapi.DwmGetWindowAttribute
                get_attribute.argtypes=[wintypes.HWND,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD]
                dark=ctypes.c_int(); caption=ctypes.c_int()
                assert get_attribute(hwnd,20,ctypes.byref(dark),4)==0 and dark.value==1
                caption_supported=get_attribute(hwnd,35,ctypes.byref(caption),4)==0
                if caption_supported:
                    assert caption.value==0x1d1917, hex(caption.value)
                result['polish']={**polish,'native_dark':dark.value,'caption_supported':caption_supported,'caption_color':caption.value if caption_supported else None,'launch_background':WindowTheme(C.DATA_ROOT)._background()}
                if args.benchmark_journey:
                    from benchmark_journey_checks import run_benchmark_journey
                    from interface_roles_checks import run_native_role_checks
                    from playwright.sync_api import sync_playwright
                    with sync_playwright() as pw:
                        browser = pw.chromium.connect_over_cdp(f'http://127.0.0.1:{debug_port}')
                        context = browser.contexts[0]
                        page = next(p for p in context.pages if p.url.startswith('http://127.0.0.1:'))
                        context.route('https://**', lambda route: route.fulfill(json={}))
                        window.resize(1024, 768)
                        dpr = page.evaluate('devicePixelRatio')
                        page.evaluate("localStorage.setItem('atelier.interfaceScale', '125')")
                        assert page.evaluate('pywebview.api.set_window_scale(125)')
                        page.wait_for_function('base => Math.abs(devicePixelRatio / base - 1.25) < .02', arg=dpr)
                        page.emulate_media(reduced_motion='reduce')
                        benchmark_checks = []
                        run_benchmark_journey(page, f'http://127.0.0.1:{server.server_port}',
                                              Path(C.DATA_ROOT), benchmark_checks, capture=False)
                        # The preceding Review returns to the tray. Ctrl+F there
                        # intentionally finds edits, not the Library.
                        page.locator('#page-library').focus()
                        run_native_role_checks(page, Path(C.DATA_ROOT), benchmark_checks)
                        page.wait_for_function('base => Math.abs(devicePixelRatio / base - 1.25) < .02', arg=dpr)
                        result['benchmark_journey'] = {
                            'checks': benchmark_checks, 'window_hidden': True,
                            'inner_size': page.evaluate('[innerWidth, innerHeight]'),
                            'base_device_pixel_ratio': dpr, 'device_pixel_ratio': page.evaluate('devicePixelRatio'),
                            'native_scale': 125,
                        }
                if args.interactions:
                    # WebView2 suspends screenshot frames while its native window
                    # is hidden. Show this isolated fixture window for CDP capture.
                    window.show()
                    from playwright.sync_api import sync_playwright
                    with sync_playwright() as pw:
                        browser = pw.chromium.connect_over_cdp(f'http://127.0.0.1:{debug_port}')
                        context = browser.contexts[0]
                        context.route('https://**', lambda route: route.fulfill(json={}))
                        page = next(p for p in context.pages if p.url.startswith('http://127.0.0.1:'))
                        page_errors = []
                        page.on('pageerror', lambda error: page_errors.append(str(error)))
                        if args.fixtures:
                            result['interface_scale'] = check_interface_scale(page, window)
                        # 30 Micro glyphs in real WebView2, which needs the window shown to draw frames.
                        glyph_cost = page.evaluate("""async()=>{const motion=document.getElementById('settings-motion'),setting=motion.value;motion.value='full';motion.dispatchEvent(new Event('change'));
                          const raf=window.requestAnimationFrame;let sum=0,n=0,max=0;window.requestAnimationFrame=fn=>raf.call(window,t=>{const a=performance.now();fn(t);const d=performance.now()-a;sum+=d;n++;max=Math.max(max,d)});
                          const box=document.createElement('div');box.style.cssText='position:fixed;left:0;top:0;width:400px;display:flex;flex-wrap:wrap;z-index:99999';document.body.append(box);const glyphs=[];
                          for(let i=0;i<30;i++){const host=document.createElement('span');box.append(host);glyphs.push(AtelierMotion.glyph.mount(host,{state:'busy',size:i%2?16:24}))}
                          await new Promise(r=>setTimeout(r,1500));sum=0;n=0;max=0;await new Promise(r=>setTimeout(r,2000));const out={avg:sum/n,max,frames:n};
                          glyphs.forEach(g=>g.destroy());box.remove();window.requestAnimationFrame=raf;motion.value=setting;motion.dispatchEvent(new Event('change'));return out}""")
                        assert glyph_cost['frames'] > 0 and glyph_cost['avg'] < 2, glyph_cost
                        result['glyph_cost'] = glyph_cost
                        page.evaluate('openPaths()')
                        page.wait_for_function('!document.getElementById("setup-loading").classList.contains("active")')
                        picker = page.locator('#settings-theme')
                        picker.select_option('light')
                        picker.click()
                        page.screenshot(path=str(Path(C.DATA_ROOT) / 'desktop-dropdown-light.png'), animations='disabled')
                        page.keyboard.press('ArrowDown'); page.keyboard.press('Enter')
                        assert picker.input_value() == 'dark'
                        picker.click(); page.keyboard.press('Escape')
                        assert picker.input_value() == 'dark'
                        page.locator('[data-theme-preset="repak"]').click()
                        page.locator('[data-theme-color="background"]').fill('#080808')
                        page.locator('#theme-palette-name').fill('Desktop saved palette')
                        page.locator('#theme-palette-save').click()
                        selected = page.locator('html').get_attribute('data-palette')
                        assert selected.startswith('palette-')
                        page.reload()
                        page.wait_for_selector('#grid-area .card')
                        assert page.locator('html').get_attribute('data-palette') == selected
                        assert page.locator('html').get_attribute('data-theme') == 'dark'
                        page.evaluate('openPaths()')
                        page.wait_for_function('!document.getElementById("setup-loading").classList.contains("active")')
                        assert page.locator('[data-saved-palette]', has_text='Desktop saved palette').is_visible()
                        for mode in ('light', 'dark'):
                            picker.select_option(mode)
                            page.screenshot(path=str(Path(C.DATA_ROOT) / f'desktop-settings-{mode}.png'), animations='disabled')
                        page.locator('#setup-close').click()
                        page.screenshot(path=str(Path(C.DATA_ROOT) / 'desktop-workspace-dark.png'), animations='disabled')
                        assert not page_errors, page_errors
                        from viewport_inspection_checks import run_viewport_inspection_checks
                        viewer_checks=[]
                        run_viewport_inspection_checks(page,context,f'http://127.0.0.1:{server.server_port}',Path(C.DATA_ROOT),viewer_checks,reuse_page=True)
                        result['viewer_checks']=viewer_checks
                        result['interactions'] = ['WebView2 mouse opens the styled dropdown',
                            'ArrowDown/Enter select Dark; Escape preserves the choice',
                            'native color input and named palette survive WebView2 reload',
                            'light/dark Settings and workspace screenshots captured with no page errors']
        except Exception as exc:
            result['error'] = str(exc)
        finally:
            print('Desktop result:', result, flush=True)
            window.destroy()

    try:
        webview.start(verify, gui='edgechromium', private_mode=False,
                      storage_path=str(Path(C.DATA_ROOT) / 'desktop-smoke-profile'))
    finally:
        server.shutdown()
        server.server_close()
        R._observer.stop()
        R._observer.join()
    report = Path(C.DATA_ROOT) / 'desktop-smoke.json'
    report.write_text(json.dumps(result, indent=2), encoding='utf-8')
    assert 'error' not in result, result
    print('PASS native WebView2: browser, project, symbols, font, full-colour logo, palettes, dropdown roles and viewport module loaded'
          + (' (synthetic folder fixtures)' if args.fixtures else ' (real assets)'))
    print('Report:', report)


if __name__ == '__main__':
    main()
