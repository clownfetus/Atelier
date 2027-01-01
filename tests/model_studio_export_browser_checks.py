# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Model Studio export controls against real HTTP jobs and a labelled worker fixture."""
from pathlib import Path
import threading
import time
from unittest.mock import patch
from urllib.parse import unquote

from viewport_inspection_checks import HOOK

ROOT = Path(__file__).resolve().parents[1]


def run_model_studio_export_browser_checks(page, context, url, report, checks):
    from lifecycle_browser_checks import check_handoffs
    check_handoffs(context, url, report, checks)
    from atelier import jobs as J
    from atelier.handlers import meshport

    tab = context.new_page()
    errors, calls, opens, headers = [], [], [], []
    release = threading.Event()
    failure = [False]
    tab.on('pageerror', lambda error: errors.append(str(error)))
    tab.on('request', lambda request: headers.append(unquote(request.headers.get('x-atelier-project', '')))
           if request.url.endswith('/api/model_blender_export') else None)
    tab.route('**/static/viewport.js', lambda route: route.fulfill(
        body=(ROOT / 'gui/viewport.js').read_text(encoding='utf-8') + HOOK,
        content_type='text/javascript'))
    tab.route('**/api/skin_meshes?*', lambda route: route.fulfill(json=[
        {'name': name + ' fixture', 'kind': 'body', 'game_rel': 'Characters/1029/1029001/Meshes/' + name}
        for name in ('Body', 'Cape')]))
    lobby_reads = []
    lobby_body = 'Characters/1029/1029001/Meshes/AuthoredLobby'

    def lobby_forms(route):
        lobby_reads.append(route.request.url)
        route.fulfill(json={'ok': True, 'forms': [{'shape': '1', 'meshes': [
            {'name': 'Authored lobby fixture', 'game_rel': lobby_body, 'kind': 'body'},
        ]}]})

    tab.route('**/api/skin_lobby_forms?*', lobby_forms)
    tab.route('**/api/skin_materials', lambda route: route.fulfill(json={'ok': True, 'materials': {}}))
    tab.route('**/api/idle_animations?*', lambda route: route.fulfill(json={'ok': True, 'animations': []}))
    tab.route('**/api/browse_material_dirs?*', lambda route: route.fulfill(json={'dirs': []}))
    tab.route('**/api/model_blender_open', lambda route: (
        opens.append((route.request.post_data_json, unquote(route.request.headers['x-atelier-project']))),
        route.fulfill(json={'ok': True}))[-1])

    def worker(game_rel, weapons):
        calls.append({'game_rel': game_rel, 'weapons': weapons})
        J.progress('Packing fixture textures', current_count=2, total=4)
        assert release.wait(60), 'Browser did not release the fixture worker'
        if failure[0]:
            raise ValueError('Fixture texture could not be packed')
        return {'ok': True, 'meshes': 1, 'materials': 3, 'textures': 4, 'warnings': []}

    def models():
        if not tab.locator('#viewport-model-menu').evaluate('el=>el.open'):
            tab.locator('#viewport-model-menu > summary').click()

    try:
        tab.goto(url)
        tab.wait_for_function("window.__inspection && window.atelierProject?.() === 'Smoke A'")
        tab.wait_for_function("!document.querySelector('.overlay.active')")
        tab.evaluate("AtelierViewport.open('1029001', 'Blender export fixture — synthetic geometry')")
        tab.wait_for_function("document.getElementById('viewport-loading').style.display === 'none'")
        models()
        button = tab.locator('#viewport-blender-btn')
        assert button.is_enabled()
        tab.locator('#viewport-model-choice').select_option('all')
        models(); button.click()
        assert 'Choose one body form' in tab.locator('#viewport-status').inner_text()
        assert not calls
        tab.locator('#viewport-model-choice').select_option('0')
        models()
        tab.locator('#viewport-obj-section').evaluate('el=>el.open=true')
        tab.locator('.vp-obj input[type=checkbox]').first.uncheck()
        models()
        button.click()
        assert 'Show one body form' in tab.locator('#viewport-status').inner_text()
        assert not calls
        tab.locator('.vp-obj input[type=checkbox]').first.check()
        tab.locator('#viewport-obj-section').evaluate('el=>el.open=false')
        with patch.object(meshport, 'export', side_effect=worker):
            button.click()
            tab.wait_for_function("document.getElementById('job-activity').getAttribute('aria-label').includes('1 running')")
            assert button.is_disabled()
            assert 'Preparing model, materials and textures' in tab.locator('#viewport-status').inner_text()
            # Activity includes queued work; it can become visible before the
            # executor enters the worker. Keep dispatching browser routes while
            # waiting for this fixture's actual call rather than racing it.
            deadline = time.monotonic() + 10
            while not calls and time.monotonic() < deadline:
                tab.wait_for_timeout(20)
            assert calls == [{'game_rel': 'Characters/1029/1029001/Meshes/Body', 'weapons': []}], calls
            for theme in ('light', 'dark'):
                tab.locator('#settings-theme').select_option(theme, force=True)
                tab.screenshot(path=str(report / ('model-blender-preparing-' + theme + '.png')))
            release.set()
            tab.wait_for_selector('#viewport-status button')
            tab.wait_for_function("!document.getElementById('viewport-blender-btn').disabled")
            assert button.is_enabled()
            assert '1 mesh · 3 materials · 4 packed textures' in tab.locator('#viewport-status').inner_text()
            for theme in ('light', 'dark'):
                tab.locator('#settings-theme').select_option(theme, force=True)
                for width, height in ((1024, 768), (1400, 900)):
                    tab.set_viewport_size({'width': width, 'height': height})
                    tab.get_by_role('button', name='Open in Blender', exact=True).click(trial=True)
                    assert tab.locator('#viewport-box').evaluate('el=>el.scrollWidth===el.clientWidth')
                    tab.screenshot(path=str(report / f'model-blender-complete-{theme}-{width}.png'))
            tab.get_by_role('button', name='Open in Blender', exact=True).click()
            tab.wait_for_timeout(100)
            assert opens == [({'game_rel': calls[0]['game_rel']}, 'Smoke A')] * 2
            tab.screenshot(path=str(report / 'model-blender-complete.png'))
            failure[0] = True
            models()
            button.click()
            tab.wait_for_function("document.getElementById('viewport-status').textContent.includes('Fixture texture could not be packed')")
            assert button.is_enabled() and not tab.locator('#viewport-status button').count()
            failure[0] = False
            models()
            button.click()
            tab.wait_for_selector('#viewport-status button')
            tab.wait_for_function("!document.getElementById('viewport-blender-btn').disabled")
            assert button.is_enabled() and len(calls) == 3
        assert headers == ['Smoke A'] * 3, headers
        # The resident receiver is a separate job path; a missing extension must
        # leave both actions usable and must not fall back to a hidden export.
        live_calls = []
        def live_worker(game_rel, weapons):
            live_calls.append((game_rel, weapons))
            return {'ok': True, 'meshes': 1, 'warnings': []}
        models()
        help_link = tab.locator('.vp-blender-help a')
        assert help_link.get_attribute('href') == '/api/blender_extension'
        assert 'Install from Disk' in tab.locator('.vp-blender-help').text_content()
        with patch.object(meshport, 'send_to_blender', side_effect=live_worker):
            tab.locator('#viewport-blender-send').click()
            tab.wait_for_function("document.getElementById('viewport-status').textContent.includes('Sent 1 mesh to Blender')")
            assert live_calls == [('Characters/1029/1029001/Meshes/Body', [])]
        models()
        with patch.object(meshport, 'send_to_blender', side_effect=RuntimeError('Blender live-send add-on is not running')):
            tab.locator('#viewport-blender-send').click()
            tab.wait_for_function("document.getElementById('viewport-status').textContent.includes('add-on is not running')")
            assert button.is_enabled() and tab.locator('#viewport-blender-send').is_enabled()
            assert len(calls) == 3
        checks.append('Live Blender send uses its own acknowledged job, exposes explicit extension setup, and missing receivers leave portable export available without a hidden fallback')
        assert not lobby_reads
        models()
        tab.get_by_role('button', name='Load lobby forms').click()
        tab.locator('#viewport-lobby-form').select_option('1')
        tab.wait_for_function("document.getElementById('viewport-model-choice').selectedOptions[0]?.text.includes('Authored lobby fixture')")
        assert len(lobby_reads) == 1
        packed = {'ok': True, 'meshes': 1, 'materials': 3, 'textures': 4, 'warnings': []}
        with patch.object(meshport, 'export', return_value=packed) as lobby_export:
            models(); button.click()
            tab.wait_for_selector('#viewport-status button')
            lobby_export.assert_called_once_with(lobby_body, [], lobby_shape='1')
        with patch.object(meshport, 'send_to_blender', return_value=packed) as lobby_send:
            models(); tab.locator('#viewport-blender-send').click()
            tab.wait_for_function("document.getElementById('viewport-status').textContent.includes('Sent 1 mesh to Blender')")
            lobby_send.assert_called_once_with(lobby_body, [], lobby_shape='1')
        models()
        tab.locator('#viewport-lobby-form').select_option('')
        tab.wait_for_function("document.getElementById('viewport-model-choice').selectedOptions[0]?.text.includes('Body fixture')")
        assert len(lobby_reads) == 1
        checks.append('Lobby forms load on request, keep their exact body and shape in both Blender jobs, and return to gameplay independently')
        tab.evaluate('AtelierViewport.close()')
        tab.locator('#job-activity').click()
        from playwright.sync_api import expect
        overlay = tab.locator('#job-overlay')
        expect(overlay).to_be_visible()
        rows = overlay.locator('.job-row').filter(has_text='Export model to Blender')
        expect(rows).to_have_count(4)
        # The Activity row shows recovery first and keeps the worker's exact
        # error in a disclosure. Exercise that control rather than reading
        # hidden text or expecting the raw error in the collapsed summary.
        details = rows.locator('.job-error')
        expect(details).to_have_count(1)
        details.get_by_text('Error details', exact=True).press('Enter')
        expect(details.get_by_text('Fixture texture could not be packed', exact=True)).to_be_visible()
        tab.screenshot(path=str(report / 'model-blender-activity.png'))
        assert not errors, errors
        checks.append('Model Studio exports the selected body through project-scoped jobs, blocks hidden/multiple bodies and duplicate clicks, reports packed counts, keeps Open in Blender clickable in both themes and desktop sizes, and recovers from worker failure; Activity retains the outcomes')
    except Exception:
        tab.screenshot(path=str(report / 'model-blender-failure.png'))
        raise
    finally:
        release.set()
        tab.close()
