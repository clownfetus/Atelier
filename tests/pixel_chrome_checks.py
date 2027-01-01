# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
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
                    elif path.startswith('/api/catalogue/') or path in ('/api/preview', '/api/thumb'):
                        if route.request.resource_type == 'image' or path in ('/api/preview', '/api/thumb'):
                            route.fulfill(status=200, content_type='image/png', body=bytes.fromhex(
                                '89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489'
                                '0000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082'
                            ))
                        else:
                            route.fulfill(json={})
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
                        console_errors = []
                        page.on('pageerror', lambda err: errors.append(str(err)))
                        page.on('console', lambda msg: console_errors.append(msg.text) if msg.type == 'error' else None)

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

                        # 1. Dialog/overlay unfold uses crisp scale(0.97 0.955) + translate(0 10px) in Full;
                        #    overlay fades via opacity with static blur(4px) when active (NO backdrop-filter transition).
                        dlg_full = page.evaluate("""() => {
                            const p = AtelierDialog.confirm({title: 'Unfold check', body: 'Testing modal unfold.'});
                            const ov = document.getElementById('atelier-confirm');
                            const panel = document.querySelector('#atelier-confirm .modal');
                            const openBlur = getComputedStyle(ov).backdropFilter || '';
                            const anims = panel.getAnimations().map(a => ({
                                dur: a.effect.getTiming().duration,
                                frames: a.effect.getKeyframes().map(f => ({scale: f.scale, translate: f.translate, opacity: f.opacity, transform: f.transform})),
                            }));
                            document.getElementById('atelier-confirm-cancel').click();
                            const closedOv = document.getElementById('changelog-overlay');
                            const ovCs = closedOv ? getComputedStyle(closedOv) : null;
                            return {
                                anims,
                                openBlur,
                                closedBlur: ovCs?.backdropFilter || '',
                                closedTrans: ovCs?.transitionProperty || '',
                                closedOpacity: ovCs?.opacity || '',
                            };
                        }""")
                        self.assertTrue(dlg_full['anims'], 'Expected modal unfold animation in Full mode')
                        first_frame = dlg_full['anims'][0]['frames'][0]
                        self.assertTrue(
                            '0.97' in str(first_frame.get('scale', '')) and '0.955' in str(first_frame.get('scale', ''))
                            or ('0.97' in str(first_frame.get('transform', '')) and '0.955' in str(first_frame.get('transform', ''))),
                            f'Expected scale(0.97 0.955) unfold start frame, got {first_frame}',
                        )
                        self.assertGreaterEqual(dlg_full['anims'][0]['dur'], 240)
                        self.assertEqual(dlg_full['openBlur'], 'blur(4px)')
                        self.assertEqual(dlg_full['closedBlur'], 'none')
                        self.assertIn('opacity', dlg_full['closedTrans'])
                        self.assertNotIn('backdrop-filter', dlg_full['closedTrans'])
                        self.assertEqual(dlg_full['closedOpacity'], '0')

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

                        # Folder emblem hover performance in Full, Calm, Off, and contrast
                        tex_card = page.locator('#grid-area .card[data-library-path="Textures"]').first
                        tex_card.hover()
                        page.wait_for_timeout(60)
                        emb_full = tex_card.evaluate("""el => {
                            const svg = el.querySelector('svg[data-emblem]');
                            return svg ? svg.getAnimations({subtree: true}).length : 0;
                        }""")
                        self.assertGreater(emb_full, 0, 'Expected folder emblem hover animation in Full mode')

                        page.evaluate("() => { const m = document.getElementById('settings-motion'); m.value = 'calm'; m.dispatchEvent(new Event('change')); }")
                        tex_card.hover()
                        page.wait_for_timeout(60)
                        emb_calm = tex_card.evaluate("""el => {
                            const svg = el.querySelector('svg[data-emblem]');
                            return {
                                keyframeAnims: svg ? svg.getAnimations({subtree: true}).filter(a => a.constructor?.name === 'CSSAnimation').length : 0,
                                transform: svg ? getComputedStyle(svg.firstElementChild).transform : 'none',
                            };
                        }""")
                        self.assertEqual(emb_calm['keyframeAnims'], 0, emb_calm)

                        for label, switch_js in [
                            ('off', "() => { const m = document.getElementById('settings-motion'); m.value = 'off'; m.dispatchEvent(new Event('change')); }"),
                            ('contrast', "() => { const m = document.getElementById('settings-motion'); m.value = 'full'; m.dispatchEvent(new Event('change')); document.querySelector('[data-theme-preset=\"contrast\"]')?.click(); }"),
                        ]:
                            page.evaluate(switch_js)
                            tex_card.hover()
                            page.wait_for_timeout(60)
                            emb_still = tex_card.evaluate("""el => {
                                const svg = el.querySelector('svg[data-emblem]');
                                return {
                                    anims: svg ? svg.getAnimations({subtree: true}).length : 0,
                                    transform: svg ? getComputedStyle(svg.firstElementChild).transform : 'none',
                                };
                            }""")
                            self.assertEqual(emb_still['anims'], 0, (label, emb_still))
                            self.assertEqual(emb_still['transform'], 'none', (label, emb_still))
                        page.evaluate("() => { document.querySelector('[data-theme-preset=\"studio\"]')?.click(); const m = document.getElementById('settings-motion'); m.value = 'full'; m.dispatchEvent(new Event('change')); }")

                        # Verify enhancements.js detent stays flat & still in contrast, reduced-motion, and forced-colors
                        detent_contrast = page.evaluate("""async () => {
                            document.querySelector('[data-theme-preset="contrast"]')?.click();
                            const host = document.getElementById('app-pages');
                            const plate = host.querySelector('.at-detent-plate');
                            const buttons = [...host.querySelectorAll('button')];
                            buttons[0].setAttribute('aria-current', 'false');
                            buttons[1].setAttribute('aria-current', 'page');
                            await new Promise(requestAnimationFrame);
                            await new Promise(requestAnimationFrame);
                            const anims = plate.getAnimations().length;
                            buttons[1].setAttribute('aria-current', 'false');
                            buttons[0].setAttribute('aria-current', 'page');
                            await new Promise(requestAnimationFrame);
                            await new Promise(requestAnimationFrame);
                            document.querySelector('[data-theme-preset="studio"]')?.click();
                            return anims;
                        }""")
                        self.assertEqual(detent_contrast, 0, detent_contrast)

                        for media_label, media_kwargs in [
                            ('reduced_motion', {'reduced_motion': 'reduce', 'forced_colors': 'none'}),
                            ('forced_colors', {'reduced_motion': 'no-preference', 'forced_colors': 'active'}),
                        ]:
                            page.emulate_media(**media_kwargs)
                            media_state = page.evaluate("""async () => {
                                const host = document.getElementById('app-pages');
                                const plate = host.querySelector('.at-detent-plate');
                                const buttons = [...host.querySelectorAll('button')];
                                buttons[0].setAttribute('aria-current', 'false');
                                buttons[1].setAttribute('aria-current', 'page');
                                await new Promise(requestAnimationFrame);
                                await new Promise(requestAnimationFrame);
                                const detentAnims = plate.getAnimations().length;
                                buttons[1].setAttribute('aria-current', 'false');
                                buttons[0].setAttribute('aria-current', 'page');
                                const btn = document.getElementById('library-specimen-copy');
                                AtelierPolish.confirmAction(btn);
                                const confirmed = btn.dataset.confirmed || null;
                                return {detentAnims, confirmed};
                            }""")
                            card.hover()
                            page.wait_for_timeout(80)
                            card_tf = card.evaluate('el => getComputedStyle(el).transform')
                            self.assertEqual(media_state['detentAnims'], 0, (media_label, media_state))
                            self.assertIsNone(media_state['confirmed'], (media_label, media_state))
                            self.assertEqual(card_tf, 'none', (media_label, card_tf))
                        page.emulate_media(reduced_motion='no-preference', forced_colors='none')
                        page.evaluate("() => { document.querySelector('[data-theme-preset=\"studio\"]')?.click(); const m = document.getElementById('settings-motion'); m.value = 'full'; m.dispatchEvent(new Event('change')); }")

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
                            const immediateSparks = document.querySelectorAll('[data-pixel-spark]').length;
                            await new Promise(r => setTimeout(r, 320));
                            const chip = document.querySelector('#home-pins .library-pin-chip[data-pin-path="Maps"]');
                            const arrivalSparks = document.querySelectorAll('[data-pixel-spark]').length;
                            return {hasChip: !!chip, immediateSparks, arrivalSparks};
                        }""")
                        self.assertTrue(pin_sparks['hasChip'], pin_sparks)
                        self.assertEqual(pin_sparks['immediateSparks'], 0, pin_sparks)
                        self.assertEqual(pin_sparks['arrivalSparks'], 6, pin_sparks)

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

                        # 7. Real rapid Back/Forward folder navigation spam settles cleanly at 1024x768
                        spam = page.evaluate("""async () => {
                            const area = document.getElementById('grid-area');
                            const paths = ['Characters', '', 'Characters', 'Characters/1029', 'Characters', ''];
                            for (const p of paths) {
                                pushNav({path: p});
                                await new Promise(r => setTimeout(r, 20));
                            }
                            const midAnims = area.getAnimations().length;
                            await new Promise(r => setTimeout(r, 420));
                            const areaRect = area.getBoundingClientRect();
                            const cards = [...area.querySelectorAll('.card')];
                            const clipped = cards.filter(c => {
                                const r = c.getBoundingClientRect();
                                return r.left < areaRect.left - 2 || r.right > areaRect.right + 2;
                            }).length;
                            return {
                                cardCount: cards.length,
                                clipped,
                                midAnims,
                                endAnims: area.getAnimations().filter(a => a.playState === 'running').length,
                                overflow: document.documentElement.scrollWidth - innerWidth,
                                focusInsideOverlay: !!document.activeElement?.closest('.overlay.active'),
                            };
                        }""")
                        self.assertGreater(spam['cardCount'], 0, spam)
                        self.assertEqual(spam['clipped'], 0, spam)
                        self.assertLessEqual(spam['midAnims'], 1, spam)
                        self.assertEqual(spam['endAnims'], 0, spam)
                        self.assertLessEqual(spam['overflow'], 0, spam)
                        self.assertFalse(spam['focusInsideOverlay'], spam)

                        # 8. Finding #1: single aria-current="step" & completed Step 2 badge ink on Workspace stepper
                        stepper_state = page.evaluate("""() => {
                            const ws = document.getElementById('workspace');
                            const wasHidden = ws.hidden;
                            const wasPage = document.body.dataset.page;
                            ws.hidden = false;
                            document.body.dataset.page = 'workspace';
                            const orig = window.AtelierAssetEditors?.projectAssets;
                            window.AtelierAssetEditors = window.AtelierAssetEditors || {};
                            window.AtelierAssetEditors.projectAssets = () => [{token: 't1'}];
                            window.dispatchEvent(new CustomEvent('atelier:project-assets', {detail: {project: 'ChromeB'}}));
                            const steps = [...document.querySelectorAll('.workspace-steps > li')];
                            const currentIndices = steps.map((li, i) => li.getAttribute('aria-current') === 'step' ? i : -1).filter(i => i >= 0);
                            const step2Badge = steps[1].querySelector(':scope > span');
                            const step2Bg = getComputedStyle(step2Badge).backgroundColor;
                            const step3Badge = steps[2].querySelector(':scope > span');
                            const step3Bg = getComputedStyle(step3Badge).backgroundColor;
                            if (orig) window.AtelierAssetEditors.projectAssets = orig;
                            else delete window.AtelierAssetEditors.projectAssets;
                            ws.hidden = wasHidden;
                            document.body.dataset.page = wasPage;
                            return {currentIndices, step2Done: steps[1].classList.contains('is-step-done'), step2Bg, step3Bg};
                        }""")
                        self.assertEqual(stepper_state['currentIndices'], [2], stepper_state)
                        self.assertTrue(stepper_state['step2Done'], stepper_state)
                        self.assertNotEqual(stepper_state['step2Bg'], stepper_state['step3Bg'], stepper_state)

                        # 9. Finding #4: repeated copyLibraryPath failure returns false (no false confirmAction)
                        copy_fail = page.evaluate("""async () => {
                            const origClip = navigator.clipboard?.writeText;
                            const origExec = document.execCommand;
                            try {
                                if (navigator.clipboard) navigator.clipboard.writeText = () => Promise.reject(new Error('denied'));
                                document.execCommand = () => false;
                                const r1 = await copyLibraryPath('Characters/Test');
                                const r2 = await copyLibraryPath('Characters/Test');
                                return [r1, r2];
                            } finally {
                                if (navigator.clipboard && origClip) navigator.clipboard.writeText = origClip;
                                document.execCommand = origExec;
                            }
                        }""")
                        self.assertEqual(copy_fail, [False, False], copy_fail)

                        # 10. Finding #5: #changelog-version shimmer animation runs on ::after in Full and clears
                        shimmer_state = page.evaluate("""async () => {
                            const badge = document.getElementById('changelog-version');
                            const ov = document.getElementById('changelog-overlay');
                            if (!badge || !ov) return {present: false};
                            const wasActive = ov.classList.contains('active');
                            ov.classList.add('active');
                            badge.classList.remove('is-shimmering');
                            void badge.offsetWidth;
                            badge.classList.add('is-shimmering');
                            await new Promise(requestAnimationFrame);
                            const animName = getComputedStyle(badge, '::after').animationName;
                            badge.classList.remove('is-shimmering');
                            if (!wasActive) ov.classList.remove('active');
                            return {present: true, animName};
                        }""")
                        self.assertTrue(shimmer_state['present'], shimmer_state)
                        self.assertEqual(shimmer_state['animName'], 'changelog-version-shimmer', shimmer_state)

                        # 11. Final Fix Wave: High Contrast suppresses secondary motion layers
                        contrast_gate = page.evaluate("""async () => {
                            const root = document.documentElement;
                            root.dataset.motionMode = 'full';
                            root.dataset.palette = 'contrast';
                            const counter = document.createElement('span');
                            counter.textContent = '1';
                            document.body.appendChild(counter);
                            AtelierPolish.count(counter, '2');
                            const rollingAnims = counter.querySelectorAll('.rolling-change').length;
                            counter.remove();

                            const undo = document.createElement('div');
                            undo.className = 'is-confirmed-tray-undo';
                            document.body.appendChild(undo);
                            const undoAnim = getComputedStyle(undo).animationName;
                            undo.remove();

                            let unfoldDone = false;
                            const pop = document.createElement('div');
                            document.body.appendChild(pop);
                            const unfoldRes = AtelierMotion.fold(pop, 'top', () => { unfoldDone = true; });
                            pop.remove();

                            const choiceHost = document.createElement('button');
                            document.body.appendChild(choiceHost);
                            AtelierMotion.choiceDetent.mark('hc-test', choiceHost, 'pin');
                            const choiceAnims = choiceHost.getAnimations({subtree: true}).length;
                            choiceHost.remove();

                            const pulseHost = document.createElement('div');
                            document.body.appendChild(pulseHost);
                            AtelierAIMotion.pulseClass(pulseHost, 'is-pin-arrived', 400);
                            const pulsed = pulseHost.classList.contains('is-pin-arrived');
                            pulseHost.remove();

                            root.dataset.palette = 'studio';
                            return {rollingAnims, undoAnim, unfoldRes, unfoldDone, choiceAnims, pulsed};
                        }""")
                        self.assertEqual(contrast_gate['rollingAnims'], 0, contrast_gate)
                        self.assertEqual(contrast_gate['undoAnim'], 'none', contrast_gate)
                        self.assertIsNone(contrast_gate['unfoldRes'], contrast_gate)
                        self.assertTrue(contrast_gate['unfoldDone'], contrast_gate)
                        self.assertEqual(contrast_gate['choiceAnims'], 0, contrast_gate)
                        self.assertFalse(contrast_gate['pulsed'], contrast_gate)

                        # 12. Final Fix Wave: compositor-clean .cmd-rail (transform-only, no height transition/will-change)
                        page.keyboard.press('Control+k')
                        page.wait_for_selector('#command-overlay .cmd-rail')
                        rail_state = page.evaluate("""() => {
                            const rail = document.querySelector('#command-overlay .cmd-rail');
                            const cs = getComputedStyle(rail);
                            return {
                                height: cs.height,
                                willChange: cs.willChange,
                                transitionProperty: cs.transitionProperty,
                                transform: rail.style.transform,
                            };
                        }""")
                        page.keyboard.press('Escape')
                        self.assertEqual(rail_state['height'], '24px', rail_state)
                        self.assertEqual(rail_state['willChange'], 'transform', rail_state)
                        self.assertIn('transform', rail_state['transitionProperty'], rail_state)
                        self.assertNotIn('height', rail_state['transitionProperty'], rail_state)
                        self.assertIn('scaleY(', rail_state['transform'], rail_state)

                        # 13. Final Fix Wave: no mount pop on pre-checked checkboxes or <details open>; user check and summary click animate
                        mount_pop = page.evaluate("""async () => {
                            const wrap = document.createElement('div');
                            wrap.innerHTML = '<input id="pre-cb" type="checkbox" checked><details id="pre-det" open><summary>S</summary><p id="pre-p">Body</p></details>';
                            document.body.appendChild(wrap);
                            await new Promise(requestAnimationFrame);
                            await new Promise(requestAnimationFrame);
                            const preCbAnims = wrap.querySelector('#pre-cb').getAnimations().length;
                            const preDetAnims = wrap.querySelector('#pre-p').getAnimations().length;
                            const cb = document.createElement('input');
                            cb.type = 'checkbox';
                            document.body.appendChild(cb);
                            cb.checked = true;
                            cb.dispatchEvent(new Event('change', {bubbles: true}));
                            const userCbAnims = cb.getAnimations().length;
                            const det = document.createElement('details');
                            det.innerHTML = '<summary>Open</summary><p id="user-p">Body</p>';
                            document.body.appendChild(det);
                            det.querySelector('summary').click();
                            await new Promise(requestAnimationFrame);
                            const userDetAnims = det.querySelector('#user-p').getAnimations().length;
                            wrap.remove();
                            cb.remove();
                            det.remove();
                            return {preCbAnims, preDetAnims, userCbAnims, userDetAnims};
                        }""")
                        self.assertEqual(mount_pop['preCbAnims'], 0, mount_pop)
                        self.assertEqual(mount_pop['preDetAnims'], 0, mount_pop)
                        self.assertGreater(mount_pop['userCbAnims'], 0, mount_pop)
                        self.assertGreater(mount_pop['userDetAnims'], 0, mount_pop)

                        # 14. Final Fix Wave: theme switch clears data-theme-switching synchronously
                        theme_attr = page.evaluate("""() => {
                            document.querySelector('[data-theme-preset="darcula"]')?.click();
                            const afterDarcula = document.documentElement.dataset.themeSwitching || '';
                            document.querySelector('[data-theme-preset="studio"]')?.click();
                            const afterStudio = document.documentElement.dataset.themeSwitching || '';
                            return {afterDarcula, afterStudio};
                        }""")
                        self.assertEqual(theme_attr, {'afterDarcula': '', 'afterStudio': ''}, theme_attr)

                        # Zero console errors / page errors
                        self.assertEqual(console_errors, [], console_errors)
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
