# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Static and live Chromium checks for Task 2 visual polish, radii, switches, blur gate, and GPU cleanup."""
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import unittest
from urllib.parse import urlparse
from wsgiref.simple_server import WSGIRequestHandler

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class Quiet(WSGIRequestHandler):
    def log_message(self, *_args):
        pass


class VisualPolishTests(unittest.TestCase):
    def test_tokens_and_gpu_cleanup(self):
        tokens = (ROOT / 'gui' / 'tokens.css').read_text(encoding='utf-8')
        self.assertIn('--studio-shape-large: 14px;', tokens)
        self.assertIn('--studio-shape-dialog: 20px;', tokens)
        self.assertIn('--studio-elevation-card-hover:', tokens)

        ai_glow = (ROOT / 'gui' / 'ai-glow.css').read_text(encoding='utf-8')
        self.assertIn(':root:not([data-palette="contrast"]) #changelog-overlay.active .changelog-version::after', ai_glow)
        self.assertNotIn(':is(.mesh-edit-modal, .mat-modal, #hero-theme-dialog)::after', ai_glow)
        self.assertNotIn('.mat-restore:hover::after', ai_glow)
        self.assertNotIn('#sidebar-footer::before', ai_glow)
        self.assertNotIn('.at-import-stage::before', ai_glow)
        self.assertNotIn('#startup-splash::before', ai_glow)
        keyframes = re.findall(r'@keyframes\s+[\w-]+\s*\{[\s\S]*?\n\}', ai_glow)
        self.assertGreater(len(keyframes), 0)
        for block in keyframes:
            self.assertNotIn('box-shadow', block)

        nc = (ROOT / 'gui' / 'north-continuity.js').read_text(encoding='utf-8')
        self.assertNotIn("{height:initial+'px'}", nc)
        self.assertIn('clipPath', nc)
        self.assertNotIn("trackSelection(document.getElementById('app-pages')", nc)
        self.assertNotIn("trackSelection(document.querySelector('#viewport-inspect-tools .vp-segment')", nc)
        self.assertNotIn("trackSelection(document.getElementById('settings-tabs')", nc)

    def test_tray_rows_composition_strip_blur_gate_and_overflow_in_browser(self):
        previous_data_dir = os.environ.get('ATELIER_DATA_DIR')
        with tempfile.TemporaryDirectory(prefix='atelier-visual-polish-') as data:
            os.environ['ATELIER_DATA_DIR'] = data
            server = None
            try:
                from atelier.web import routes as R
                R._get_latest_usmap_from_github = lambda: None
                from atelier.web.app import local_server

                (Path(R.PROJECTS_ROOT) / 'PolishSmoke').mkdir(parents=True, exist_ok=True)
                R.set_active_project('PolishSmoke')
                server = local_server(R.app, Quiet)
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                url = f'http://127.0.0.1:{server.server_port}'

                def fixtures(route):
                    path = urlparse(route.request.url).path
                    payload = {
                        '/api/update_check': {'available': False},
                        '/api/setup_status': {'configured': True},
                        '/api/download_usmap': {'ok': True, 'path': 'fixture.usmap'},
                        '/api/prereqs': {'issues': []},
                        '/api/browse': [],
                        '/api/index_warnings': {'failed': []},
                        '/api/stale_mips': {'ok': True, 'count': 0},
                        '/api/usmap_update_check': {'ok': True},
                        '/api/catalogue/status': {'updating': False, 'portraits': 0},
                        '/api/catalogue/library': {'heroes': []},
                        '/api/audio/labels/sheet': {'ok': True, 'labels': 0, 'cached': False},
                        '/api/installed_mods': {'ok': True, 'mods': [], 'clean_test': {'active': False}},
                    }.get(path)
                    if payload is not None:
                        route.fulfill(json=payload)
                    elif path.startswith('/api/catalogue/banner/'):
                        route.fulfill(status=404, body='No nameplate')
                    else:
                        route.continue_()

                with sync_playwright() as pw:
                    browser = pw.chromium.launch()
                    try:
                        context = browser.new_context(
                            viewport={'width': 1280, 'height': 800},
                            reduced_motion='no-preference',
                            forced_colors='none',
                        )
                        self.assertTrue(context.request.get(url + server.session.launch_path).ok)
                        context.route('**/api/**', fixtures)
                        context.route('https://**', lambda route: route.fulfill(json={}))
                        page = context.new_page()
                        page_errors = []
                        page.on('pageerror', lambda err: page_errors.append(str(err)))
                        page.goto(url, wait_until='domcontentloaded')
                        page.wait_for_function('() => !!document.querySelector("#app-pages") && !!window.AtelierNorthContinuity')

                        # Open lazy Mods Drawer and Command Palette via real user controls to measure computed radii
                        page.locator('#mods-drawer-btn').click()
                        page.wait_for_selector('#mods-drawer-panel')
                        page.keyboard.press('Escape')
                        page.keyboard.press('Control+k')
                        page.wait_for_selector('#command-overlay .cmd-modal')
                        modal_radii = page.evaluate("""() => ({
                            cmdModalRadius: parseFloat(getComputedStyle(document.querySelector('#command-overlay .cmd-modal')).borderTopLeftRadius),
                            modsPanelRadius: parseFloat(getComputedStyle(document.getElementById('mods-drawer-panel')).borderTopLeftRadius),
                        })""")
                        page.keyboard.press('Escape')

                        # 1. Measure live components & synthetic fixture nodes sharing exact production selectors
                        results = page.evaluate("""() => {
                            const root = document.documentElement;
                            root.dataset.motionMode = 'full';
                            root.dataset.palette = 'studio';
                            document.body.dataset.page = 'library';

                            // Mod tray row & single-segment composition strip
                            const sbList = document.getElementById('sidebar-list');
                            const row = document.createElement('div');
                            row.className = 'sb-item';
                            row.textContent = 'Test row';
                            sbList.appendChild(row);

                            const comp = document.createElement('div');
                            comp.id = 'tray-composition';
                            comp.className = 'mod-comp-strip';
                            const bar = document.createElement('div');
                            bar.className = 'mod-comp-bar';
                            const seg = document.createElement('span');
                            seg.className = 'mod-comp-seg';
                            seg.dataset.piece = 'texture';
                            seg.style.flexGrow = '1';
                            bar.appendChild(seg);
                            comp.appendChild(bar);
                            document.getElementById('sidebar').appendChild(comp);

                            // Card thumbs: emblem-only vs image
                            const gridArea = document.getElementById('grid-area');
                            const emblemCard = document.createElement('div');
                            emblemCard.className = 'card';
                            const emblemThumb = document.createElement('div');
                            emblemThumb.className = 'card-thumb';
                            emblemThumb.innerHTML = '<svg data-emblem="texture-folder-icon" viewBox="0 0 32 32"></svg>';
                            emblemCard.appendChild(emblemThumb);
                            gridArea.appendChild(emblemCard);

                            const imgCard = document.createElement('div');
                            imgCard.className = 'card';
                            const imgThumb = document.createElement('div');
                            imgThumb.className = 'card-thumb';
                            const img = document.createElement('img');
                            img.src = 'data:image/gif;base64,R0lGODlhAQABAAAAACw=';
                            imgThumb.appendChild(img);
                            imgCard.appendChild(imgThumb);
                            gridArea.appendChild(imgCard);

                            // Export review stage & progress wrapper
                            const stage = document.createElement('div');
                            stage.className = 'export-review-stage';
                            document.body.appendChild(stage);

                            const progWrap = document.createElement('div');
                            progWrap.className = 'progress-bar-bg has-disc';
                            document.body.appendChild(progWrap);

                            // Switch
                            const sw = document.createElement('span');
                            sw.className = 'switch';
                            sw.innerHTML = '<input type="checkbox"><span class="switch-track"></span>';
                            document.body.appendChild(sw);

                            // Segmented tracks probe
                            const trackSpecs = [
                                { sel: '#app-pages', existing: true },
                                { sel: '#settings-tabs', existing: true },
                                { sel: '#viewport-inspect-tools .vp-segment', build: () => {
                                    const box = document.createElement('div');
                                    box.id = 'viewport-inspect-tools';
                                    const seg = document.createElement('div');
                                    seg.className = 'vp-segment';
                                    box.appendChild(seg);
                                    document.body.appendChild(box);
                                    return seg;
                                }},
                                { sel: '.assembly-sidebar-tabs', build: () => {
                                    const el = document.createElement('div');
                                    el.className = 'assembly-sidebar-tabs';
                                    document.body.appendChild(el);
                                    return el;
                                }},
                                { sel: '#mb-channel-pills', build: () => {
                                    const el = document.createElement('div');
                                    el.id = 'mb-channel-pills';
                                    el.className = 'mb-channel-pills';
                                    document.body.appendChild(el);
                                    return el;
                                }},
                                { sel: '.mb-compare', build: () => {
                                    const el = document.createElement('div');
                                    el.className = 'mb-compare';
                                    document.body.appendChild(el);
                                    return el;
                                }},
                            ];
                            const tracks = trackSpecs.map(spec => {
                                const el = spec.existing ? document.querySelector(spec.sel) : spec.build();
                                const cs = getComputedStyle(el);
                                return {
                                    sel: spec.sel,
                                    padding: parseFloat(cs.paddingTop),
                                    borderWidth: parseFloat(cs.borderTopWidth),
                                    radius: parseFloat(cs.borderTopLeftRadius),
                                    bg: cs.backgroundColor,
                                };
                            });

                            // Overlay scrim blur gate across modes (use modal scrim overlay, not opaque .at-identity launch page)
                            const overlay = document.getElementById('changelog-overlay');
                            const hadActive = overlay.classList.contains('active');
                            overlay.classList.add('active');
                            const overlayBackdropFull = getComputedStyle(overlay).backdropFilter;

                            root.dataset.palette = 'contrast';
                            const overlayBackdropContrast = getComputedStyle(overlay).backdropFilter;

                            root.dataset.palette = 'studio';
                            root.dataset.motionMode = 'calm';
                            const overlayBackdropCalm = getComputedStyle(overlay).backdropFilter;

                            root.dataset.motionMode = 'off';
                            const overlayBackdropOff = getComputedStyle(overlay).backdropFilter;

                            root.dataset.motionMode = 'full';
                            if (!hadActive) overlay.classList.remove('active');

                            // Ensure #home-pins & #breadcrumbs & #workspace-heroes styles measured even when hidden
                            const wsHeroes = document.getElementById('workspace-heroes');
                            const breadcrumbs = document.getElementById('breadcrumbs');
                            const homePins = document.getElementById('home-pins');

                            // Check resize() uses clipPath, not height
                            const resizer = document.createElement('div');
                            resizer.style.cssText = 'width:120px;height:60px;overflow:hidden;';
                            document.body.appendChild(resizer);
                            window.AtelierNorthContinuity.resize(resizer, 20);
                            const resizeAnims = resizer.getAnimations().map(a => ({
                                keyframes: a.effect.getKeyframes().map(k => Object.keys(k)),
                            }));

                            const sbCs = getComputedStyle(row);
                            const compCs = getComputedStyle(bar);
                            const segCs = getComputedStyle(seg);
                            const swTrack = sw.querySelector('.switch-track');
                            const swCs = getComputedStyle(swTrack);
                            const swThumbCs = getComputedStyle(swTrack, '::before');
                            const cmdModal = document.querySelector('#command-overlay .cmd-modal');
                            const modsPanel = document.getElementById('mods-drawer-panel');
                            const brand = document.querySelector('#topbar .studio-brand');
                            const gridCs = getComputedStyle(gridArea);
                            const sbListCs = getComputedStyle(sbList);
                            const wsHeroesCs = getComputedStyle(wsHeroes);
                            const bcCs = getComputedStyle(breadcrumbs);
                            const pinsCs = getComputedStyle(homePins);

                            return {
                                sbItemRadius: parseFloat(sbCs.borderTopLeftRadius),
                                sbItemMarginTop: parseFloat(sbCs.marginTop),
                                sbDivider: parseFloat(sbCs.borderBottomWidth),
                                sbMinHeight: parseFloat(sbCs.minHeight),
                                sbItemContentVis: sbCs.contentVisibility,
                                compBarHeight: parseFloat(compCs.height),
                                compBarOpacity: parseFloat(compCs.opacity),
                                compBarGap: parseFloat(compCs.columnGap || compCs.gap),
                                compBarRadius: parseFloat(compCs.borderTopLeftRadius),
                                compSegRadius: parseFloat(segCs.borderTopLeftRadius),
                                switchTrackHeight: parseFloat(swCs.height),
                                switchTrackWidth: parseFloat(swCs.width),
                                switchTrackRadius: parseFloat(swCs.borderTopLeftRadius),
                                switchThumbSize: parseFloat(swThumbCs.width),
                                overlayBackdropFull,
                                overlayBackdropContrast,
                                overlayBackdropCalm,
                                overlayBackdropOff,
                                emblemThumbOverflow: getComputedStyle(emblemThumb).overflow,
                                imgThumbOverflow: getComputedStyle(imgThumb).overflow,
                                brandOverflow: getComputedStyle(brand).overflow,
                                stageOverflow: getComputedStyle(stage).overflow,
                                progWrapOverflow: getComputedStyle(progWrap).overflow,
                                cardRadius: parseFloat(getComputedStyle(emblemCard).borderTopLeftRadius),
                                gridPad: parseFloat(gridCs.paddingTop),
                                sbListPadY: parseFloat(sbListCs.paddingTop),
                                sbListPadX: parseFloat(sbListCs.paddingLeft),
                                wsHeroesPadX: parseFloat(wsHeroesCs.paddingLeft),
                                bcPadY: parseFloat(bcCs.paddingTop),
                                bcPadX: parseFloat(bcCs.paddingLeft),
                                pinsPadY: parseFloat(pinsCs.paddingTop),
                                pinsPadX: parseFloat(pinsCs.paddingLeft),
                                tracks,
                                resizeAnims,
                            };
                        }""")

                        results['cmdModalRadius'] = modal_radii['cmdModalRadius']
                        results['modsPanelRadius'] = modal_radii['modsPanelRadius']
                        self.assertEqual(results['sbItemRadius'], 0.0)
                        self.assertEqual(results['sbItemMarginTop'], 0.0)
                        self.assertEqual(results['sbDivider'], 1.0)
                        self.assertEqual(results['sbMinHeight'], 54.0)
                        self.assertEqual(results['sbItemContentVis'], 'auto')
                        self.assertEqual(results['compBarHeight'], 6.0)
                        self.assertEqual(results['compBarOpacity'], 1.0)
                        self.assertEqual(results['compBarGap'], 2.0)
                        self.assertGreaterEqual(results['compBarRadius'], 999.0)
                        self.assertGreaterEqual(results['compSegRadius'], 999.0)
                        self.assertGreaterEqual(results['switchTrackHeight'], 22.0)
                        self.assertLessEqual(results['switchTrackHeight'], 26.0)
                        self.assertEqual(results['switchTrackWidth'], 44.0)
                        self.assertGreaterEqual(results['switchTrackRadius'], 999.0)
                        self.assertEqual(results['switchThumbSize'], 18.0)

                        self.assertIn('blur(', results['overlayBackdropFull'])
                        self.assertEqual(results['overlayBackdropContrast'], 'none')
                        self.assertEqual(results['overlayBackdropCalm'], 'none')
                        self.assertEqual(results['overlayBackdropOff'], 'none')

                        self.assertEqual(results['emblemThumbOverflow'], 'visible')
                        self.assertEqual(results['imgThumbOverflow'], 'hidden')
                        self.assertEqual(results['brandOverflow'], 'visible')
                        self.assertEqual(results['stageOverflow'], 'visible')
                        self.assertEqual(results['progWrapOverflow'], 'visible')

                        self.assertEqual(results['cardRadius'], 14.0)
                        self.assertEqual(results['cmdModalRadius'], 20.0)
                        self.assertEqual(results['modsPanelRadius'], 20.0)

                        self.assertGreaterEqual(results['gridPad'], 6.0)
                        self.assertGreaterEqual(results['sbListPadY'], 6.0)
                        self.assertGreaterEqual(results['sbListPadX'], 6.0)
                        self.assertGreaterEqual(results['wsHeroesPadX'], 6.0)
                        self.assertGreaterEqual(results['bcPadY'], 6.0)
                        self.assertGreaterEqual(results['bcPadX'], 6.0)
                        self.assertGreaterEqual(results['pinsPadY'], 6.0)
                        self.assertGreaterEqual(results['pinsPadX'], 6.0)

                        self.assertEqual(len(results['tracks']), 6)
                        pill_tracks = {'#app-pages', '#viewport-inspect-tools .vp-segment'}
                        rounded_tracks = {'#settings-tabs', '.assembly-sidebar-tabs', '#mb-channel-pills', '.mb-compare'}
                        for track in results['tracks']:
                            self.assertEqual(track['padding'], 3.0, track)
                            self.assertGreaterEqual(track['borderWidth'], 1.0, track)
                            if track['sel'] in pill_tracks:
                                self.assertGreaterEqual(track['radius'], 999.0, track)
                            else:
                                self.assertIn(track['sel'], rounded_tracks, track)
                                self.assertEqual(track['radius'], 12.0, track)
                            self.assertNotEqual(track['bg'], 'rgba(0, 0, 0, 0)', track)

                        self.assertEqual(len(results['resizeAnims']), 1)
                        kf_props = {p for frame in results['resizeAnims'][0]['keyframes'] for p in frame}
                        self.assertIn('clipPath', kf_props)
                        self.assertNotIn('height', kf_props)

                        # 2. Verify reduced-motion and forced-colors keep backdrop-filter: none
                        page.emulate_media(reduced_motion='reduce', forced_colors='none')
                        overlay_backdrop_reduced = page.evaluate("""() => {
                            document.documentElement.dataset.motionMode = 'full';
                            document.documentElement.dataset.palette = 'studio';
                            const ov = document.getElementById('changelog-overlay');
                            ov.classList.add('active');
                            return getComputedStyle(ov).backdropFilter;
                        }""")
                        self.assertEqual(overlay_backdrop_reduced, 'none')

                        page.emulate_media(reduced_motion='no-preference', forced_colors='active')
                        overlay_backdrop_forced = page.evaluate("""() => {
                            document.documentElement.dataset.motionMode = 'full';
                            document.documentElement.dataset.palette = 'studio';
                            const ov = document.getElementById('changelog-overlay');
                            ov.classList.add('active');
                            return getComputedStyle(ov).backdropFilter;
                        }""")
                        self.assertEqual(overlay_backdrop_forced, 'none')
                        page.emulate_media(reduced_motion='no-preference', forced_colors='none')
                        page.evaluate("() => document.getElementById('changelog-overlay').classList.remove('active')")

                        # 3. Verify ai-scroll-shadow stays anchored to the visible header edge and respects policy gate
                        scroll_shadow = page.evaluate("""async () => {
                            const root = document.documentElement;
                            root.dataset.motionMode = 'full';
                            root.dataset.palette = 'studio';
                            const ov = document.getElementById('changelog-overlay');
                            const body = document.getElementById('changelog-body');
                            const head = ov.querySelector('.setup-head');
                            const filler = document.createElement('div');
                            filler.style.height = '1200px';
                            body.appendChild(filler);
                            ov.classList.add('active');
                            body.scrollTop = 0;
                            await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
                            await Promise.allSettled(ov.firstElementChild.getAnimations().map(a => a.finished));
                            await new Promise(r => requestAnimationFrame(r));
                            const at0 = parseFloat(getComputedStyle(head, '::before').opacity);
                            const headBottom0 = head.getBoundingClientRect().bottom;
                            body.scrollTop = 48;
                            await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
                            const at48 = parseFloat(getComputedStyle(head, '::before').opacity);
                            const headBottom48 = head.getBoundingClientRect().bottom;
                            root.dataset.palette = 'contrast';
                            await new Promise(r => requestAnimationFrame(r));
                            const contrastContent = getComputedStyle(head, '::before').content;
                            root.dataset.palette = 'studio';
                            root.dataset.motionMode = 'calm';
                            await new Promise(r => requestAnimationFrame(r));
                            const calmContent = getComputedStyle(head, '::before').content;
                            root.dataset.motionMode = 'off';
                            await new Promise(r => requestAnimationFrame(r));
                            const offOpacity = parseFloat(getComputedStyle(head, '::before').opacity);
                            root.dataset.motionMode = 'full';
                            ov.classList.remove('active');
                            filler.remove();
                            body.scrollTop = 0;
                            return { at0, at48, headBottom0, headBottom48, contrastContent, calmContent, offOpacity };
                        }""")
                        self.assertLessEqual(scroll_shadow['at0'], 0.05, scroll_shadow)
                        self.assertGreaterEqual(scroll_shadow['at48'], 0.95, scroll_shadow)
                        self.assertAlmostEqual(scroll_shadow['headBottom0'], scroll_shadow['headBottom48'], delta=0.5)
                        self.assertEqual(scroll_shadow['contrastContent'], 'none', scroll_shadow)
                        self.assertEqual(scroll_shadow['calmContent'], 'none', scroll_shadow)
                        self.assertEqual(scroll_shadow['offOpacity'], 0.0, scroll_shadow)

                        # 4. Verify switch press-stretch is strictly gated to expressive Full mode
                        page.evaluate("""() => {
                            const sw = document.querySelector('body > .switch');
                            sw.style.cssText = 'position:fixed;top:16px;left:16px;z-index:99999;';
                        }""")
                        sw_box = page.locator('body > .switch').bounding_box()
                        cx = sw_box['x'] + sw_box['width'] / 2
                        cy = sw_box['y'] + sw_box['height'] / 2

                        def measure_active_thumb(motion_mode, palette, reduced='no-preference', forced='none'):
                            page.emulate_media(reduced_motion=reduced, forced_colors=forced)
                            page.evaluate("([m, p]) => { document.documentElement.dataset.motionMode = m; document.documentElement.dataset.palette = p; }", [motion_mode, palette])
                            page.mouse.move(cx, cy)
                            page.mouse.down()
                            page.wait_for_timeout(200)
                            width = page.evaluate("""() => parseFloat(getComputedStyle(document.querySelector('body > .switch .switch-track'), '::before').width)""")
                            page.mouse.up()
                            page.wait_for_timeout(200)
                            return width

                        self.assertAlmostEqual(measure_active_thumb('full', 'studio'), 24.0, delta=0.25)
                        self.assertAlmostEqual(measure_active_thumb('calm', 'studio'), 18.0, delta=0.25)
                        self.assertAlmostEqual(measure_active_thumb('off', 'studio'), 18.0, delta=0.25)
                        self.assertAlmostEqual(measure_active_thumb('full', 'contrast'), 18.0, delta=0.25)
                        self.assertAlmostEqual(measure_active_thumb('full', 'studio', reduced='reduce'), 18.0, delta=0.25)
                        self.assertAlmostEqual(measure_active_thumb('full', 'studio', forced='active'), 18.0, delta=0.25)
                        page.emulate_media(reduced_motion='no-preference', forced_colors='none')
                        page.evaluate("() => { document.documentElement.dataset.motionMode = 'full'; document.documentElement.dataset.palette = 'studio'; }")

                        # 5. Verify changing aria-current on #app-pages does NOT spawn a north-continuity boxShadow animation (after microtask + rAF)
                        no_underline = page.evaluate("""async () => {
                            const nav = document.getElementById('app-pages');
                            const buttons = [...nav.querySelectorAll('button')];
                            if (buttons.length < 2) return true;
                            buttons[0].removeAttribute('aria-current');
                            buttons[1].setAttribute('aria-current', 'page');
                            await Promise.resolve();
                            await new Promise(r => requestAnimationFrame(r));
                            const anims = buttons[1].getAnimations();
                            return !anims.some(a => a.effect.getKeyframes().some(k => 'boxShadow' in k));
                        }""")
                        self.assertTrue(no_underline)

                        self.assertEqual(page_errors, [])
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
