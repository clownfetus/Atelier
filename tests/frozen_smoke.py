"""Exercise a built Windows executable in its real WebView2 shell, with isolated data.

Requires Playwright in the test interpreter and an installed WebView2 runtime.
Game browsing uses explicit HTTP fixtures; no game tools, exports or installs run.
The application starts hidden, shows without focus for visual checks, uses a fresh
data directory and closes after checks.
"""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request


def wait_port(port, process, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f'Executable exited during startup: {process.returncode}')
        try:
            with socket.create_connection(('127.0.0.1', port), timeout=.3):
                return
        except OSError:
            time.sleep(.1)
    raise TimeoutError(f'Port {port} did not open')


def verify_release_notes(notes, expected_version, source, *, omitted):
    assert notes['ok'] and notes['version'] == expected_version and not notes['available'], notes
    current = notes['releases'][0]
    assert current['version'] == expected_version, notes
    if omitted:
        heading = rf'^##[ \t]+{re.escape(expected_version)}(?:[ \t]|$)'
        assert not re.search(heading, source, re.MULTILINE), 'A no-changelog build contains a new entry'
        assert notes['releases'] == [{'version': expected_version, 'date': '', 'blocks': [{
            'type': 'paragraph',
            'text': 'Release notes for this version are available in the full changelog.',
        }]}], notes
        return 'Frozen backend serves the no-notes fallback with bundled history intact'
    assert any(block['type'] == 'list' for block in current['blocks']), notes
    return 'Frozen backend serves the exact bundled release notes for its application version'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exe', type=Path, required=True)
    parser.add_argument('--report-dir', type=Path, required=True)
    parser.add_argument('--debug-port', type=int, default=9338)
    parser.add_argument('--app-port', type=int, default=8778)
    parser.add_argument('--profile-source', type=Path, help='Copy an existing _webview directory to exercise an upgrade')
    parser.add_argument('--expected-theme', choices=('light', 'dark'))
    parser.add_argument('--expect-storage-canary', action='store_true', help='Require the seeded atelier.upgrade-canary preference')
    parser.add_argument('--viewer-checks', action='store_true', help='Exercise real Three.js controls, effects and capture in the packaged WebView2')
    parser.add_argument('--roster-checks', action='store_true', help='Exercise roster arrows and artwork colours in native WebView2')
    parser.add_argument('--viewer-followups',action='store_true',help='Verify texture recovery, contextual controls and model replacement in WebView2')
    parser.add_argument('--mesh', type=Path, help='Optional real decoded GLB for viewer verification')
    parser.add_argument('--idle', type=Path, help='Optional real decoded standing idle tracks')
    args = parser.parse_args()
    if os.name != 'nt':
        raise SystemExit('The frozen desktop smoke requires Windows.')
    exe = args.exe.resolve(strict=True)
    import pefile
    with pefile.PE(str(exe)) as pe:
        stamps = {key.decode(): value.decode() for group in pe.FileInfo
                  for item in group if hasattr(item, 'StringTable')
                  for table in item.StringTable for key, value in table.entries.items()}
    expected_version = (Path(__file__).resolve().parents[1] / 'version').read_text().strip()
    assert stamps.get('FileVersion') == stamps.get('ProductVersion') == expected_version, stamps
    assert stamps.get('ProductName') == 'Atelier', stamps
    report = args.report_dir.resolve()
    report.mkdir(parents=True, exist_ok=True)
    data = report / 'isolated-data'
    data.mkdir(exist_ok=False)
    if args.profile_source:
        shutil.copytree(args.profile_source.resolve(strict=True), data / '_webview')
    for port in (args.app_port, args.debug_port):
        with socket.socket() as sock:
            if sock.connect_ex(('127.0.0.1', port)) == 0:
                raise SystemExit(f'Port {port} is in use; no running application was stopped.')
    project = data / 'assets' / 'projects' / 'Frozen smoke'
    project.mkdir(parents=True)
    (data / 'mr_config.json').write_text(json.dumps({
        'paks': str(data / 'no-game-paks'), 'tools': str(data / 'Tools'),
        'active_project': 'Frozen smoke', 'mods_folder': str(data / 'test-mods'),
        # Release-note dismissal has its own upgrade tests; this fixture starts acknowledged.
        'changelog_version': expected_version,
    }), encoding='utf-8')
    env = os.environ.copy()
    env['ATELIER_DATA_DIR'] = str(data)
    env['ATELIER_PORT'] = str(args.app_port)
    env['WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS'] = f'--remote-debugging-port={args.debug_port}'
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 0
    process = subprocess.Popen([str(exe)], cwd=exe.parent, env=env, startupinfo=startup)
    stop_hiding = threading.Event()
    # pywebview can show its own window after process startup. Hide only this PID.
    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def hide_window(hwnd, _):
        pid = ctypes.c_ulong()
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == process.pid:
            ctypes.windll.user32.ShowWindow(hwnd, 0)
        return True

    def hide_loop():
        while not stop_hiding.wait(.05):
            ctypes.windll.user32.EnumWindows(hide_window, 0)

    hider = threading.Thread(target=hide_loop, daemon=True)
    hider.start()
    result = {'exe_sha256': hashlib.sha256(exe.read_bytes()).hexdigest(),
              'checks': [], 'page_errors': [], 'fixture_scope': 'Game browsing and remote checks only', 'windows_file_properties': stamps}
    try:
        wait_port(args.app_port, process)
        wait_port(args.debug_port, process)
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(f'http://127.0.0.1:{args.debug_port}')
            context = browser.contexts[0]
            page = context.pages[0]
            page.on('pageerror', lambda error: result['page_errors'].append(str(error)))
            page.wait_for_load_state('domcontentloaded')
            # Check the first navigation before reload can hide a stale cached page.
            page.wait_for_function("!!document.querySelector('.studio-brand')", timeout=15000)
            initial = page.evaluate("""() => ({
                url: location.href,
                tokens: !!document.querySelector('link[href="/static/tokens.css"]'),
                storedTheme: localStorage.getItem('atelier.theme'),
                upgradeCanary: localStorage.getItem('atelier.upgrade-canary')
            })""")
            assert '?ui=' in initial['url'] and initial['tokens'], initial
            if args.expected_theme:
                assert initial['storedTheme'] == args.expected_theme, initial
            if args.expect_storage_canary:
                assert initial['upgradeCanary'] == 'preserve-me', initial
            result['initial_navigation'] = initial
            result['existing_profile'] = bool(args.profile_source)
            result['checks'].append('First native navigation bypasses cached HTML and preserves browser preferences')
            fixture_items = [dict(type='folder', name=n, label=n, rel_path=n, count=3)
                             for n in ('Characters', 'Textures', 'Materials', 'Weapons', 'Audio', 'Maps')]
            fixtures = {
                '/api/update_check': {'available': False},
                '/api/setup_status': {'configured': True},
                '/api/prereqs': {'issues': []}, '/api/browse': fixture_items,
                '/api/index_warnings': {'failed': []},
                '/api/stale_mips': {'ok': True, 'count': 0},
                '/api/usmap_update_check': {'ok': True},
                '/api/catalogue/status': {'updating': False, 'portraits': 0},
                '/api/catalogue/library': {'heroes': []},
            }
            from urllib.parse import urlparse
            def fixture(route):
                path = urlparse(route.request.url).path
                value = fixtures.get(path)
                if value is not None:
                    route.fulfill(json=value)
                elif path.startswith('/api/catalogue/banner/'):
                    route.fulfill(status=404, body='No nameplate in this fixture')
                else:
                    route.continue_()
            context.route('**/api/**', fixture)
            context.route('https://**', lambda route: route.fulfill(json={}))
            from browser_startup import enter_library_on_startup
            enter_library_on_startup(context)
            page.reload()
            page.wait_for_function("window.AtelierViewport && window.atelierProject?.() === 'Frozen smoke'")
            page.wait_for_function("document.querySelectorAll('#grid-area .card').length === 6")
            page.wait_for_function("!document.querySelector('.overlay.active')")
            page.wait_for_function("document.querySelector('.sidebar-empty > .empty-state-glyph')?.getBoundingClientRect().width === 130")
            page.wait_for_function("document.querySelector('.studio-brand > img')?.naturalWidth > 0")
            result['renderer'] = page.evaluate('navigator.userAgent')
            result['checks'].append('Actual frozen executable serves the interface in native WebView2')
            info = page.evaluate("""() => ({
                library: typeof AtelierLibraryTools === 'object',
                pins: typeof AtelierLibraryPins === 'object',
                exportReview: typeof AtelierExportReview === 'object',
                originalComparison: typeof materialDirtyCount === 'function',
                motions: Object.keys(AtelierMotion).sort(),
                beatMs: AtelierMotion.beatMs, exitMs: AtelierMotion.exitMs,
                modernFeedback: !!(window.AtelierMotionPolicy && window.AtelierFoley),
                font: document.fonts.check('14px Inter'),
                logo: document.querySelector('.studio-brand > img').naturalWidth,
                emptyTray: document.querySelector('.sidebar-empty > .empty-state-glyph')?.getBoundingClientRect().width,
                singleMark: [...document.querySelectorAll('.studio-brand > img, .studio-brand > [data-atelier-motion="glyph"]')]
                  .filter(el => el.getClientRects().length && getComputedStyle(el).visibility === 'visible').length
            })""")
            assert all(info[k] for k in ('library', 'pins', 'exportReview', 'originalComparison', 'font')), info
            assert {'glyph', 'polish', 'viewportPoster'}.issubset(info['motions']), info
            assert info['beatMs'] == 1040 and info['exitMs'] == 120 and info['modernFeedback'], info
            assert info['logo'] > 0 and info['emptyTray'] == 130 and info['singleMark'] == 1, info
            result['interface'] = info
            result['checks'].append('All workflow modules, shared timing, the glyph, local font and latest logo load from the frozen bundle')
            # WebView2 throttles rendering in hidden native windows, including
            # screenshots. Show only this isolated test window, without focus.
            stop_hiding.set(); hider.join(timeout=2)
            @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
            def show_viewer(hwnd, _):
                pid=ctypes.c_ulong();ctypes.windll.user32.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
                if pid.value==process.pid:ctypes.windll.user32.ShowWindow(hwnd,4)
                return True
            ctypes.windll.user32.EnumWindows(show_viewer,0)
            for theme in ('light', 'dark'):
                page.locator('#settings-theme').select_option(theme, force=True)
                assert page.evaluate('document.documentElement.dataset.theme') == theme
                page.screenshot(path=str(report / f'frozen-{theme}.png'))
            result['checks'].append('Light and dark themes render in the native shell')
            # Confirm the real frozen backend registered the new endpoint, without native tools.
            try:
                urllib.request.urlopen(f'http://127.0.0.1:{args.app_port}/api/material_original?game_rel=../outside',timeout=10)
            except urllib.error.HTTPError as response:
                assert response.code == 400, response.code
                rejected = json.load(response)
            else:
                raise AssertionError('Invalid material path was not rejected with HTTP 400')
            assert rejected.get('ok') is False and rejected.get('error'), rejected
            result['checks'].append('Frozen Python backend includes original-material comparison and rejects traversal')
            # The ZIP must actually ship, and the local download must serve the
            # exact extension built from this candidate's source.
            import sys
            source_root = Path(__file__).resolve().parents[1]
            sys.path.insert(0, str(source_root))
            from atelier.blender_extension import archive_bytes
            with urllib.request.urlopen(f'http://127.0.0.1:{args.app_port}/api/blender_extension', timeout=10) as reply:
                assert reply.read() == archive_bytes(source_root)
            result['checks'].append('Packaged Blender extension download matches the exact source archive and provenance')
            source_notes = Path(__file__).resolve().parents[1] / 'CHANGELOG.md'
            assert source_notes.read_bytes() == (exe.parent / '_internal/CHANGELOG.md').read_bytes()
            with urllib.request.urlopen(f'http://127.0.0.1:{args.app_port}/api/changelog', timeout=10) as reply:
                notes = json.load(reply)
            result['checks'].append(verify_release_notes(
                notes, expected_version, source_notes.read_text(encoding='utf-8'),
                omitted=os.environ.get('ATELIER_NO_CHANGELOG') == 'true'))
            assert not result['page_errors'], result['page_errors']
            for path in ('/', '/?ui=upgrade-check', '/static/tokens.css'):
                with urllib.request.urlopen(f'http://127.0.0.1:{args.app_port}{path}',timeout=10) as reply:
                    assert 'no-store' in reply.headers.get('Cache-Control', ''), path
            result['checks'].append('HTML and frontend assets prevent stale caching after the upgrade')
            if args.viewer_checks:
                from viewport_inspection_checks import run_viewport_inspection_checks
                source=Path(__file__).resolve().parents[1]/'gui'
                for name in ('index.html','viewport.js','viewport-inspection.js','viewport-animation.js','viewport-effects.js','viewport.css','vendor/material-symbols/symbols.js'):
                    assert (source/name).read_bytes()==(exe.parent/'_internal'/'gui'/name).read_bytes(),name
                run_viewport_inspection_checks(page,context,f'http://127.0.0.1:{args.app_port}',report,result['checks'],args.mesh,args.idle,reuse_page=True)
            if args.viewer_followups:
                from viewer_followup_checks import run_viewer_followup_checks
                run_viewer_followup_checks(page,context,f'http://127.0.0.1:{args.app_port}',report,result['checks'],reuse_page=True)
            if args.roster_checks:
                from viewport_loading_checks import run_hero_artwork_checks
                source=Path(__file__).resolve().parents[1]/'gui'
                for name in ('roster.js','roster.css','polish.js'):
                    assert (source/name).read_bytes()==(exe.parent/'_internal'/'gui'/name).read_bytes(),name
                models=Path(__file__).resolve().parents[1]/'atelier'/'models'
                for name in ('realesr-animevideov3.npz','LICENSE-Real-ESRGAN.txt'):
                    assert (models/name).read_bytes()==(exe.parent/'_internal'/'atelier'/'models'/name).read_bytes(),name
                run_hero_artwork_checks(page,context,f'http://127.0.0.1:{args.app_port}',report,result['checks'],reuse_page=True)
                result['checks'].append('Packaged roster and colour sampler match the verified source')
            browser.close()
    except Exception as exc:
        result['error'] = str(exc)
        raise
    finally:
        stop_hiding.set()
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        (report / 'results.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    for check in result['checks']:
        print('PASS ' + check)
    print('Report:', report / 'results.json')


if __name__ == '__main__':
    main()
