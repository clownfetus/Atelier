"""Playwright Chromium tests for Task 7: everyday chrome springs, emblems, and 16 new studio moments."""
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from urllib.parse import parse_qs, urlparse
from wsgiref.simple_server import WSGIRequestHandler

from playwright.sync_api import sync_playwright
from browser_startup import enter_library_on_startup

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))


class Quiet(WSGIRequestHandler):
    def log_message(self, *_args):
        pass


class PixelChromeTests(unittest.TestCase):
    def test_chrome_helpers_and_new_moments_in_browser(self):
        previous_data_dir = os.environ.get('ATELIER_DATA_DIR')
        with tempfile.TemporaryDirectory(prefix='atelier-pixel-chrome-') as data:
            os.environ['ATELIER_DATA_DIR'] = data
            server = None
            try:
                from atelier.web import routes as R
                R._get_latest_usmap_from_github = lambda: None
                from atelier.web.app import local_server

                (Path(R.PROJECTS_ROOT) / 'ChromeA').mkdir(parents=True, exist_ok=True)
                (Path(R.PROJECTS_ROOT) / 'ChromeB').mkdir(parents=True, exist_ok=True)
                R.set_active_project('ChromeA')
                server = local_server(R.app, Quiet)
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                url = f'http://127.0.0.1:{server.server_port}'

                folders = {
                    '': [
                        {'type': 'folder', 'name': 'Characters', 'label': 'Characters', 'rel_path': 'Characters'},
                        {'type': 'folder', 'name': 'Textures', 'label': 'Textures', 'rel_path': 'Textures'},
                        {'type': 'folder', 'name': 'Maps', 'label': 'Maps', 'rel_path': 'Maps'},
                        {'type': 'folder', 'name': 'UI', 'label': 'UI', 'rel_path': 'UI'},
                    ],
                    'Characters': [
                        {'type': 'folder', 'name': '1029', 'label': '1029 — Fixture hero', 'rel_path': 'Characters/1029'},
                    ],
                    'Characters/1029': [
                        {'type': 'file', 'file_type': 'texture', 'name': 'T_Test', 'game_rel': 'Fixture/T_Test', 'rel_path': 'Fixture/T_Test'},
                    ],
                    'Textures': [],
                    'Maps': [],
                    'UI': [],
                }
                imported_items = [
                    {'token': 'a1', 'game_rel': 'Fixture/MI_One', 'name': 'MI_One', 'file_type': 'material', 'selected': True},
                    {'token': 'a2', 'game_rel': 'Fixture/T_Two', 'name': 'T_Two', 'file_type': 'texture', 'selected': True},
                ]

                def fixtures(route):
                    parsed = urlparse(route.request.url)
                    path = parsed.path
                    if path == '/api/browse':
                        folder = parse_qs(parsed.query).get('path', [''])[0]
                        route.fulfill(json=folders.get(folder, []))
                        return
                    if path == '/api/imported':
                        route.fulfill(json=imported_items)
                        return
                    if path == '/api/projects':
                        route.fulfill(json={'active': 'ChromeA', 'projects': [
                            {'name': 'ChromeA', 'active': True},
                            {'name': 'ChromeB', 'active': False},
                        ]})
                        return
                    if path == '/api/project/select':
                        route.fulfill(json={'ok': True})
                        return
                    if path == '/api/mods/installed':
                        route.fulfill(json={
                            'ok': True, 'configured': True, 'exists': True,
                            'enabled_count': 1, 'total_count': 1,
                            'mods': [{'id': 'm1', 'name': 'Demo mod', 'enabled': True, 'kind': 'utoc', 'size_bytes': 1024}],
                            'clean_test': {'active': False, 'paused_ids': []},
                        })
                        return
                    payload = {
                        '/api/update_check': {'available': False},
                        '/api/setup_status': {'configured': True},
                        '/api/download_usmap': {'ok': True, 'path': 'fixture.usmap'},
                        '/api/prereqs': {'issues': []},
                        '/api/index_warnings': {'failed': []},
                        '/api/stale_mips': {'ok': True, 'count': 0},
                        '/api/usmap_update_check': {'ok': True},
                        '/api/catalogue/status': {'updating': False, 'portraits': 0},
                        '/api/catalogue/library': {'heroes': []},
                        '/api/audio/labels/sheet': {'ok': True, 'labels': 0, 'cached': False},
                        '/api/patch_radar': {'ok': True, 'needs_attention': False},
                        '/api/jobs': {'jobs': []},
                    }.get(path)
                    if payload is not None:
                        route.fulfill(json=payload)
                    elif path.startswith('/api/catalogue/'):
                        route.fulfill(status=404, body='Not found')
                    else:
                        route.continue_()

                with sync_playwright() as pw:
                    browser = pw.chromium.launch()
                    try:
                        context = browser.new_context(
                            viewport={'width': 1024, 'height': 768},
                            reduced_motion='no-preference',
                            forced_colors='none',
                        )
                        self.assertTrue(context.request.get(url + server.session.launch_path).ok)
                        enter_library_on_startup(context)
                        context.route('**/api/**', fixtures)
                        context.route('https://**', lambda route: route.fulfill(json={}))
                        page = context.new_page()
                        errors = []
                        page.on('pageerror', lambda err: errors.append(str(err)))

                        page.goto(url)
                        page.wait_for_selector('#grid-area .card')
                        page.wait_for_function('window.AtelierPolish && window.AtelierMotion && window.AtelierContinuity')
                        page.evaluate("""() => {
                            const motion = document.getElementById('settings-motion');
                            motion.value = 'full'; motion.dispatchEvent(new Event('change'));
                            const palette = document.querySelector('[data-theme-preset="studio"]');
                            palette?.click();
                        }""")
                        self.assertTrue(page.evaluate('AtelierMotion.isExpressive()'))

                        # 0. API surface exists
                        apis = page.evaluate("""() => [
                            typeof AtelierPolish.confirmAction,
                            typeof AtelierPolish.nudge,
                            typeof AtelierPolish.bannerToggle,
                        ]""")
                        self.assertEqual(apis, ['function', 'function', 'function'])

                        # 1. Dialog/overlay unfold uses crisp scale(0.95 0.92) + translate(0 12px) + opacity in Full;
                        #    backdrop-filter transitions smoothly to blur(0px) on close; flat in contrast/Off.
                        dlg_full = page.evaluate("""() => {
                            const p = AtelierDialog.confirm({title: 'Unfold check', body: 'Testing modal unfold.'});
                            const panel = document.querySelector('#atelier-confirm .modal');
                            const anims = panel.getAnimations().map(a => ({
                                dur: a.effect.getTiming().duration,
                                frames: a.effect.getKeyframes().map(f => ({scale: f.scale, translate: f.translate, opacity: f.opacity, transform: f.transform})),
                            }));
                            document.getElementById('atelier-confirm-cancel').click();
                            const closedOv = document.getElementById('changelog-overlay');
                            const ovCs = closedOv ? getComputedStyle(closedOv) : null;
                            const ovPanelCs = closedOv?.firstElementChild ? getComputedStyle(closedOv.firstElementChild) : null;
                            return {
                                anims,
                                closedBlur: ovCs?.backdropFilter || '',
                                closedTrans: ovCs?.transitionProperty || '',
                                closedPanelOpacity: ovPanelCs?.opacity || '',
                            };
                        }""")
                        self.assertTrue(dlg_full['anims'], 'Expected modal unfold animation in Full mode')
                        first_frame = dlg_full['anims'][0]['frames'][0]
                        self.assertTrue(
                            '0.95' in str(first_frame.get('scale', '')) or '0.95' in str(first_frame.get('transform', '')),
                            f'Expected scale(0.95 0.92) unfold start frame, got {first_frame}',
                        )
                        self.assertGreaterEqual(dlg_full['anims'][0]['dur'], 240)
                        self.assertEqual(dlg_full['closedBlur'], 'blur(0px)')
                        self.assertIn('backdrop-filter', dlg_full['closedTrans'])
                        self.assertEqual(dlg_full['closedPanelOpacity'], '0')

                        # Off & contrast stay flat
                        for mode_js in [
                            "() => { const m = document.getElementById('settings-motion'); m.value = 'off'; m.dispatchEvent(new Event('change')); }",
                            "() => { const m = document.getElementById('settings-motion'); m.value = 'full'; m.dispatchEvent(new Event('change')); document.querySelector('[data-theme-preset=\"contrast\"]')?.click(); }",
                        ]:
                            page.evaluate(mode_js)
                            flat = page.evaluate("""() => {
                                AtelierDialog.confirm({title: 'Flat check', body: 'No spring.'});
                                const panel = document.querySelector('#atelier-confirm .modal');
                                const count = panel.getAnimations().filter(a => a.playState === 'running').length;
                                document.getElementById('atelier-confirm-cancel').click();
                                return count;
                            }""")
                            self.assertEqual(flat, 0)
                        page.evaluate("() => { document.querySelector('[data-theme-preset=\"studio\"]')?.click(); const m = document.getElementById('settings-motion'); m.value = 'full'; m.dispatchEvent(new Event('change')); }")

                        # 2. Stretchy at-detent-plate runs on #app-pages & #settings-tabs with mid-flight width stretch
                        #    and zero duplicate north-continuity box-shadow underline animation.
                        detent_app = page.evaluate("""async () => {
                            const host = document.getElementById('app-pages');
                            const plate = host.querySelector('.at-detent-plate');
                            const buttons = [...host.querySelectorAll('button')];
                            buttons[0].setAttribute('aria-current', 'false');
                            buttons[1].setAttribute('aria-current', 'page');
                            await new Promise(requestAnimationFrame);
                            await new Promise(requestAnimationFrame);
                            const endW = buttons[1].getBoundingClientRect().width;
                            const startW = buttons[0].getBoundingClientRect().width;
                            const anim = plate.getAnimations()[0];
                            const widths = anim ? anim.effect.getKeyframes().map(f => parseFloat(f.width || '0')).filter(Boolean) : [];
                            const maxW = widths.length ? Math.max(...widths) : 0;
                            const underline = buttons[1].getAnimations().filter(a => a.effect.getKeyframes().some(f => f.boxShadow));
                            buttons[1].setAttribute('aria-current', 'false');
                            buttons[0].setAttribute('aria-current', 'page');
                            await new Promise(requestAnimationFrame);
                            await new Promise(requestAnimationFrame);
                            return { hasPlate: !!plate, hasAnim: !!anim, dur: anim?.effect.getTiming().duration, maxW, baseline: Math.max(startW, endW), underlineCount: underline.length };
                        }""")
                        self.assertTrue(detent_app['hasPlate'] and detent_app['hasAnim'], detent_app)
                        self.assertEqual(detent_app['dur'], 240, detent_app)
                        self.assertGreater(detent_app['maxW'], detent_app['baseline'] * 1.04, detent_app)
                        self.assertLessEqual(detent_app['maxW'], detent_app['baseline'] * 1.24, detent_app)
                        self.assertEqual(detent_app['underlineCount'], 0, detent_app)

                        settings_detent = page.evaluate("""async () => {
                            openPaths();
                            for (let i = 0; i < 12; i++) {
                                await new Promise(requestAnimationFrame);
                                const p = document.querySelector('#settings-tabs .at-detent-plate');
                                if (p && !p.hidden && parseFloat(p.style.width) > 0) break;
                            }
                            const nav = document.getElementById('settings-tabs');
                            const plate = nav.querySelector('.at-detent-plate');
                            const tabs = [...nav.querySelectorAll('.settings-tab')];
                            tabs[4].click();
                            await new Promise(requestAnimationFrame);
                            await new Promise(requestAnimationFrame);
                            const anim = plate?.getAnimations()[0];
                            const widths = anim ? anim.effect.getKeyframes().map(f => parseFloat(f.width || '0')).filter(Boolean) : [];
                            const maxW = widths.length ? Math.max(...widths) : 0;
                            const baseline = Math.max(tabs[0].getBoundingClientRect().width, tabs[4].getBoundingClientRect().width);
                            document.getElementById('setup-overlay').classList.remove('active');
                            return { hasPlate: !!plate, hasAnim: !!anim, dur: anim?.effect.getTiming().duration, maxW, baseline };
                        }""")
                        self.assertTrue(settings_detent['hasPlate'] and settings_detent['hasAnim'], settings_detent)
                        self.assertEqual(settings_detent['dur'], 240, settings_detent)
                        self.assertGreater(settings_detent['maxW'], settings_detent['baseline'] * 1.04, settings_detent)
                        self.assertLessEqual(settings_detent['maxW'], settings_detent['baseline'] * 1.24, settings_detent)

                        # 3. Card hover transform lifts ONLY under Full + non-contrast; stays 'none' in Calm/Off/contrast.
                        card = page.locator('#grid-area .card').first
                        card.hover()
                        page.wait_for_timeout(320)
                        full_tf = card.evaluate('el => getComputedStyle(el).transform')
                        self.assertNotEqual(full_tf, 'none', f'Expected card hover lift in Full mode, got {full_tf}')
                        for label, switch_js in [
                            ('calm', "() => { const m = document.getElementById('settings-motion'); m.value = 'calm'; m.dispatchEvent(new Event('change')); }"),
                            ('off', "() => { const m = document.getElementById('settings-motion'); m.value = 'off'; m.dispatchEvent(new Event('change')); }"),
                            ('contrast', "() => { const m = document.getElementById('settings-motion'); m.value = 'full'; m.dispatchEvent(new Event('change')); document.querySelector('[data-theme-preset=\"contrast\"]')?.click(); }"),
                        ]:
                            page.evaluate(switch_js)
                            card.hover()
                            page.wait_for_timeout(120)
                            tf = card.evaluate('el => getComputedStyle(el).transform')
                            self.assertEqual(tf, 'none', f'Card hover should be flat in {label}, got {tf}')
                        page.evaluate("() => { document.querySelector('[data-theme-preset=\"studio\"]')?.click(); const m = document.getElementById('settings-motion'); m.value = 'full'; m.dispatchEvent(new Event('change')); }")

                        # Folder emblem hover performance in Full vs Off
                        tex_card = page.locator('#grid-area .card[data-library-path="Textures"]').first
                        tex_card.hover()
                        page.wait_for_timeout(60)
                        emb_anim = tex_card.evaluate("""el => {
                            const svg = el.querySelector('svg[data-emblem]');
                            return svg ? svg.getAnimations({subtree: true}).length : 0;
                        }""")
                        self.assertGreater(emb_anim, 0, 'Expected folder emblem hover animation in Full mode')

                        # 4. Breadcrumb pop, project switch chip pop, pinArc + sparks, Ctrl+K <= 8 cascade,
                        #    Mods drawer spring-drop, Mod tray Ctrl+Click .sb-bulk entrance
                        page.locator('#grid-area .card[data-library-path="Characters"]').click()
                        page.wait_for_function("_gridRenderedPath === 'Characters'")
                        crumb_anims = page.evaluate("""() => {
                            const active = document.querySelector('#breadcrumbs .crumb.active');
                            return active ? active.getAnimations().length : 0;
                        }""")
                        self.assertGreater(crumb_anims, 0, 'Expected newly appended breadcrumb pop')

                        page.evaluate("pushNav({path: ''})")
                        page.wait_for_function("_gridRenderedPath === ''")

                        proj_anim = page.evaluate("""async () => {
                            await _selectProject('ChromeB');
                            return document.getElementById('project-chip').getAnimations().length;
                        }""")
                        self.assertGreater(proj_anim, 0, 'Expected #project-chip pop on project switch')

                        pin_sparks = page.evaluate("""async () => {
                            const btn = document.querySelector('.library-pin-toggle[data-library-pin-path="Maps"]');
                            btn.click();
                            await new Promise(requestAnimationFrame);
                            await new Promise(requestAnimationFrame);
                            await new Promise(r => setTimeout(r, 80));
                            const chip = document.querySelector('#home-pins .library-pin-chip[data-pin-path="Maps"]');
                            const tokens = document.querySelectorAll('.at-elastic-token').length;
                            const sparks = document.querySelectorAll('[data-pixel-spark]').length;
                            return {hasChip: !!chip, tokens, sparks, chipAnims: chip ? chip.getAnimations().length : 0};
                        }""")
                        self.assertTrue(pin_sparks['hasChip'], pin_sparks)
                        self.assertTrue(pin_sparks['tokens'] > 0 or pin_sparks['sparks'] > 0 or pin_sparks['chipAnims'] > 0, pin_sparks)

                        # Ctrl+K cascades <= 8 items
                        page.keyboard.press('Control+k')
                        page.wait_for_selector('#command-overlay.active .cmd-item')
                        cmd_cascade = page.evaluate("""() => {
                            const items = [...document.querySelectorAll('#command-overlay .cmd-item')];
                            const animated = items.filter(el => el.getAnimations().length > 0);
                            return {total: items.length, animated: animated.length};
                        }""")
                        self.assertGreater(cmd_cascade['animated'], 0, cmd_cascade)
                        self.assertLessEqual(cmd_cascade['animated'], 8, cmd_cascade)
                        page.keyboard.press('Escape')

                        # Mods drawer spring-drops
                        page.locator('#mods-drawer-btn').click()
                        page.wait_for_selector('#mods-drawer-panel:not([hidden])')
                        drawer_anim = page.evaluate("""() => {
                            const panel = document.getElementById('mods-drawer-panel');
                            return panel.getAnimations().map(a => ({
                                dur: a.effect.getTiming().duration,
                                scale: a.effect.getKeyframes()[0]?.scale || '',
                            }));
                        }""")
                        self.assertTrue(drawer_anim and drawer_anim[0]['scale'] == '0.96', drawer_anim)
                        page.keyboard.press('Escape')

                        # Mod tray Ctrl+Click marking springs .sb-bulk into view
                        page.wait_for_selector('#sidebar-list .sb-item')
                        bulk_state = page.evaluate("""() => {
                            const first = document.querySelector('#sidebar-list .sb-item');
                            first.dispatchEvent(new MouseEvent('click', {bubbles: true, ctrlKey: true}));
                            const bar = document.querySelector('#sidebar-list .sb-bulk');
                            return {hasBar: !!bar, anims: bar ? bar.getAnimations().length : 0};
                        }""")
                        self.assertTrue(bulk_state['hasBar'] and bulk_state['anims'] > 0, bulk_state)
                        page.evaluate('sbMarkClear()')

                        # 5. AtelierPolish.confirmAction(btn) temporarily marks data-confirmed="true" and restores after 450 ms
                        confirm_full = page.evaluate("""async () => {
                            const btn = document.getElementById('library-specimen-copy');
                            const origHtml = btn.innerHTML;
                            AtelierPolish.confirmAction(btn);
                            const during = {
                                flag: btn.dataset.confirmed,
                                hasCheck: !!btn.querySelector('[data-confirm-check]'),
                                sparks: document.querySelectorAll('[data-pixel-spark]').length,
                            };
                            await new Promise(r => setTimeout(r, 560));
                            const after = {
                                flag: btn.dataset.confirmed || null,
                                hasCheck: !!btn.querySelector('[data-confirm-check]'),
                                sameHtml: btn.innerHTML === origHtml,
                            };
                            return {during, after};
                        }""")
                        self.assertEqual(confirm_full['during']['flag'], 'true', confirm_full)
                        self.assertTrue(confirm_full['during']['hasCheck'], confirm_full)
                        self.assertGreaterEqual(confirm_full['during']['sparks'], 4, confirm_full)
                        self.assertIsNone(confirm_full['after']['flag'], confirm_full)
                        self.assertFalse(confirm_full['after']['hasCheck'], confirm_full)
                        self.assertTrue(confirm_full['after']['sameHtml'], confirm_full)

                        # No-op in Off and contrast
                        for switch_js in [
                            "() => { const m = document.getElementById('settings-motion'); m.value = 'off'; m.dispatchEvent(new Event('change')); }",
                            "() => { const m = document.getElementById('settings-motion'); m.value = 'full'; m.dispatchEvent(new Event('change')); document.querySelector('[data-theme-preset=\"contrast\"]')?.click(); }",
                        ]:
                            page.evaluate(switch_js)
                            noop = page.evaluate("""() => {
                                const btn = document.getElementById('library-specimen-copy');
                                AtelierPolish.confirmAction(btn);
                                return {flag: btn.dataset.confirmed || null, hasCheck: !!btn.querySelector('[data-confirm-check]')};
                            }""")
                            self.assertIsNone(noop['flag'])
                            self.assertFalse(noop['hasCheck'])
                        page.evaluate("() => { document.querySelector('[data-theme-preset=\"studio\"]')?.click(); const m = document.getElementById('settings-motion'); m.value = 'full'; m.dispatchEvent(new Event('change')); }")

                        # 6. AtelierPolish.bannerToggle(banner, True/False) cleanly reveals/hides #patch-radar-banner
                        banner_state = page.evaluate("""async () => {
                            const b = document.getElementById('patch-radar-banner');
                            AtelierPolish.bannerToggle(b, true);
                            const openHidden = b.hidden;
                            const openAnims = b.getAnimations().length;
                            AtelierPolish.bannerToggle(b, false);
                            const closeHiddenImmediate = b.hidden;
                            const ghostsDuring = document.querySelectorAll('[data-banner-ghost]').length;
                            // Rapid toggle spam must leave zero orphaned ghosts or animations
                            AtelierPolish.bannerToggle(b, true);
                            AtelierPolish.bannerToggle(b, false);
                            AtelierPolish.bannerToggle(b, true);
                            AtelierPolish.bannerToggle(b, false);
                            await new Promise(r => setTimeout(r, 320));
                            return {
                                openHidden,
                                openAnims,
                                closeHiddenImmediate,
                                ghostsDuring,
                                finalHidden: b.hidden,
                                finalGhosts: document.querySelectorAll('[data-banner-ghost]').length,
                                finalAnims: b.getAnimations().length,
                            };
                        }""")
                        self.assertFalse(banner_state['openHidden'], banner_state)
                        self.assertGreater(banner_state['openAnims'], 0, banner_state)
                        self.assertTrue(banner_state['closeHiddenImmediate'], banner_state)
                        self.assertGreaterEqual(banner_state['ghostsDuring'], 1, banner_state)
                        self.assertTrue(banner_state['finalHidden'], banner_state)
                        self.assertEqual(banner_state['finalGhosts'], 0, banner_state)
                        self.assertEqual(banner_state['finalAnims'], 0, banner_state)

                        # 7. Rapid Back/Forward folder navigation spam settles cleanly at 1024x768
                        spam = page.evaluate("""async () => {
                            const area = document.getElementById('grid-area');
                            const paths = ['Characters', '', 'Characters', 'Characters/1029', 'Characters', ''];
                            for (const p of paths) {
                                AtelierContinuity.library(_gridRenderedPath, p, p.length >= _gridRenderedPath.length ? 'forward' : 'back', () => { _gridRenderedPath = p; });
                            }
                            const midAnims = area.getAnimations().length;
                            await new Promise(r => setTimeout(r, 400));
                            return {
                                midAnims,
                                endAnims: area.getAnimations().filter(a => a.playState === 'running').length,
                                overflow: document.documentElement.scrollWidth - innerWidth,
                                focusInsideOverlay: !!document.activeElement?.closest('.overlay.active'),
                            };
                        }""")
                        self.assertLessEqual(spam['midAnims'], 1, spam)
                        self.assertEqual(spam['endAnims'], 0, spam)
                        self.assertLessEqual(spam['overflow'], 0, spam)
                        self.assertFalse(spam['focusInsideOverlay'], spam)

                        # Zero console errors / page errors
                        self.assertEqual(errors, [], errors)
                    finally:
                        browser.close()
            finally:
                if server is not None:
                    server.shutdown()
                    server.server_close()
                if previous_data_dir is None:
                    os.environ.pop('ATELIER_DATA_DIR', None)
                else:
                    os.environ['ATELIER_DATA_DIR'] = previous_data_dir


if __name__ == '__main__':
    unittest.main()
