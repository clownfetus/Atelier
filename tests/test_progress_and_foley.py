# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Live Chromium tests for elastic progress disc, 100% pop/sparks, and Pixel foley voices."""
import os
from pathlib import Path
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


class ProgressAndFoleyTests(unittest.TestCase):
    def _with_page(self, fn, *, simulate_audio=True):
        prev_data_dir = os.environ.get('ATELIER_DATA_DIR')
        with tempfile.TemporaryDirectory(prefix='atelier-progress-foley-') as data:
            os.environ['ATELIER_DATA_DIR'] = data
            from atelier.web import routes as R
            R._get_latest_usmap_from_github = lambda: None
            from atelier.web.app import local_server

            (Path(R.PROJECTS_ROOT) / 'ProgressFoleySmoke').mkdir(parents=True, exist_ok=True)
            R.set_active_project('ProgressFoleySmoke')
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
                }.get(path)
                if payload is not None:
                    route.fulfill(json=payload)
                elif path.startswith('/api/catalogue/banner/'):
                    route.fulfill(status=404, body='No nameplate')
                else:
                    route.continue_()

            try:
                with sync_playwright() as pw:
                    browser = pw.chromium.launch()
                    context = browser.new_context(
                        viewport={'width': 1280, 'height': 800},
                        reduced_motion='no-preference',
                    )
                    self.assertTrue(context.request.get(url + server.session.launch_path).ok)
                    context.route('**/api/**', fixtures)
                    context.route('https://**', lambda route: route.fulfill(json={}))
                    page = context.new_page()
                    if simulate_audio:
                        page.add_init_script(path=Path(__file__).with_name('foley_audio.js'))
                    page_errors = []
                    page.on('pageerror', lambda err: page_errors.append(str(err)))
                    page.goto(url, wait_until='domcontentloaded')
                    page.wait_for_function(
                        '() => !!window.AtelierFoley && !!window.AtelierMotion?.progressDisc && typeof window.AtelierMotion?.isExpressive === "function"'
                    )
                    fn(page)
                    self.assertEqual(page_errors, [], f'Unexpected page errors: {page_errors}')
                    browser.close()
            finally:
                server.shutdown()
                server.server_close()
                if prev_data_dir is None:
                    os.environ.pop('ATELIER_DATA_DIR', None)
                else:
                    os.environ['ATELIER_DATA_DIR'] = prev_data_dir

    def test_foley_exports_and_default_off_gate(self):
        def run(page):
            voices = ['click', 'seat', 'texture', 'mesh', 'material', 'whoosh', 'catch', 'pop', 'toggle', 'tab', 'complete100']
            # 1. Verify exports & default OFF (zero AudioContext, all voices return false)
            initial = page.evaluate("""(voices) => {
                const keys = Object.keys(window.AtelierFoley);
                const calls = Object.fromEntries(voices.map(v => [v, typeof window.AtelierFoley[v] === 'function' ? window.AtelierFoley[v]() : 'missing']));
                return {
                    keys,
                    enabled: window.AtelierFoley.enabled(),
                    created: window.__audio.created,
                    calls,
                };
            }""", voices)
            for name in voices + ['enabled']:
                self.assertIn(name, initial['keys'])
            self.assertFalse(initial['enabled'])
            self.assertEqual(initial['created'], 0)
            for name in voices:
                self.assertIs(initial['calls'][name], False, f'{name} must return false when disabled')

            # 2. Enabling foley without a user gesture still produces zero audio and returns false
            before_gesture = page.evaluate("""(voices) => {
                const c = document.getElementById('settings-foley');
                c.checked = true;
                c.dispatchEvent(new Event('change'));
                const calls = Object.fromEntries(voices.map(v => [v, window.AtelierFoley[v]()]));
                return { enabled: window.AtelierFoley.enabled(), created: window.__audio.created, calls };
            }""", voices)
            self.assertTrue(before_gesture['enabled'])
            self.assertEqual(before_gesture['created'], 0)
            for name in voices:
                self.assertIs(before_gesture['calls'][name], False, f'{name} must return false before user gesture')

            # 3. The first gesture warms one bank. Never play a late cue after decoding.
            page.evaluate("""() => {
                document.body.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }));
                document.body.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }));
                if (AtelierFoley.click()) throw Error('Played before samples were ready');
            }""")
            page.wait_for_function('__audio.decoded === 1', timeout=5000)
            self.assertEqual(page.evaluate('__audio.started'), 0)
            after_gesture = page.evaluate("""(voices) => {
                const createdAfterGesture = window.__audio.created;
                const clickOk = window.AtelierFoley.click();
                const startedAfterClick = window.__audio.started;
                const clickCooldownBlocked = window.AtelierFoley.click();

                const firstCalls = {};
                const cooldownBlocked = {};
                for (const v of voices) {
                    if (v === 'click') continue;
                    firstCalls[v] = v === 'toggle' ? window.AtelierFoley.toggle(true) : window.AtelierFoley[v]();
                    cooldownBlocked[v] = v === 'toggle' ? window.AtelierFoley.toggle(false) : window.AtelierFoley[v]();
                }
                window.__audio.time += 1.0;
                const toggleOffOk = window.AtelierFoley.toggle(false);
                return {
                    createdAfterGesture,
                    clickOk,
                    startedAfterClick,
                    clickCooldownBlocked,
                    firstCalls,
                    cooldownBlocked,
                    toggleOffOk,
                };
            }""", voices)
            self.assertEqual(after_gesture['createdAfterGesture'], 1)
            self.assertTrue(after_gesture['clickOk'])
            self.assertEqual(after_gesture['startedAfterClick'], 1)
            self.assertFalse(after_gesture['clickCooldownBlocked'])
            for name in voices:
                if name == 'click':
                    continue
                self.assertTrue(after_gesture['firstCalls'][name], f'{name} should play after gesture')
                self.assertFalse(after_gesture['cooldownBlocked'][name], f'{name} should be cooldown-gated')
            self.assertTrue(after_gesture['toggleOffOk'])

            # Every action, including both toggle directions, owns a different audible region.
            slices = page.evaluate('__audio.slices')
            self.assertEqual(len(slices), len(voices) + 1)
            end = 0
            for cue in sorted(slices, key=lambda item: item['from']):
                self.assertGreaterEqual(cue['from'], end)
                self.assertEqual(cue['length'], cue['to'] - cue['from'])
                self.assertGreater(cue['peak'], 0.01)
                self.assertLess(cue['peak'], 1)
                self.assertEqual(cue['delay'], 0)
                end = cue['to']

            # 4. Gate to AtelierMotion.isExpressive(): Calm, Off, data-palette="contrast", reduced-motion, forced-colors, hidden
            def assert_all_silent(label):
                res = page.evaluate("""(voices) => {
                    window.__audio.time += 2.0;
                    return Object.fromEntries(voices.map(v => [v, window.AtelierFoley[v]()]));
                }""", voices)
                for name in voices:
                    self.assertIs(res[name], False, f'{name} must return false in {label}')

            # Calm mode
            page.evaluate("""() => {
                const s = document.getElementById('settings-motion');
                s.value = 'calm';
                s.dispatchEvent(new Event('change'));
            }""")
            assert_all_silent('Calm')

            # Off mode
            page.evaluate("""() => {
                const s = document.getElementById('settings-motion');
                s.value = 'off';
                s.dispatchEvent(new Event('change'));
            }""")
            assert_all_silent('Off')

            # Restore Full
            page.evaluate("""() => {
                const s = document.getElementById('settings-motion');
                s.value = 'full';
                s.dispatchEvent(new Event('change'));
            }""")

            # data-palette="contrast": play a fresh sound first, then confirm contrast stops it synchronously
            page.evaluate("""() => {
                window.__audio.time += 2.0;
                window.AtelierFoley.click();
            }""")
            stopped_before = page.evaluate("() => window.__audio.stopped")
            page.evaluate("() => { document.documentElement.dataset.palette = 'contrast'; }")
            page.wait_for_timeout(20)
            assert_all_silent('data-palette="contrast"')
            stopped_after = page.evaluate("() => window.__audio.stopped")
            self.assertGreater(stopped_after, stopped_before, 'Switching to contrast palette must stop active audio')
            page.evaluate("() => { delete document.documentElement.dataset.palette; }")

            # prefers-reduced-motion: reduce
            page.emulate_media(reduced_motion='reduce')
            page.wait_for_function("() => !window.AtelierMotion.isExpressive()")
            assert_all_silent('reduced-motion')
            page.emulate_media(reduced_motion='no-preference')

            # forced-colors: active
            page.emulate_media(forced_colors='active')
            page.wait_for_function("() => !window.AtelierMotion.isExpressive()")
            assert_all_silent('forced-colors')
            page.emulate_media(forced_colors='none')

            # document.hidden
            page.evaluate("""() => {
                Object.defineProperty(document, 'hidden', { configurable: true, value: true });
                document.dispatchEvent(new Event('visibilitychange'));
            }""")
            assert_all_silent('document.hidden')
            page.evaluate("""() => {
                delete document.hidden;
                document.dispatchEvent(new Event('visibilitychange'));
            }""")

        self._with_page(run)

    def test_keyboard_and_interrupted_load_with_real_web_audio(self):
        def run(page):
            requests = []

            def bank(route):
                requests.append(route.request.url)
                if len(requests) == 1:
                    route.fulfill(status=503, body='')
                else:
                    page.evaluate("""() => {
                        const c = document.getElementById('settings-foley');
                        c.checked = false;
                        c.dispatchEvent(new Event('change'));
                    }""")
                    route.continue_()

            page.route('**/static/motion/foley.wav', bank)
            page.evaluate("""() => {
                const start = AudioBufferSourceNode.prototype.start;
                window.__plays = [];
                AudioBufferSourceNode.prototype.start = function (...args) {
                    __plays.push({channels: this.buffer.numberOfChannels, state: this.context.state});
                    return start.apply(this, args);
                };
                openPaths();
            }""")
            page.locator('#settings-tab-behaviour').click()
            control = page.locator('#settings-foley')
            self.assertEqual(requests, [])
            with page.expect_response('**/static/motion/foley.wav', timeout=5000) as first:
                control.press('Space')
            self.assertEqual(first.value.status, 503)
            self.assertTrue(control.is_checked())
            self.assertFalse(page.evaluate('AtelierFoley.click()'))

            # Retry by keyboard alone, then cut sound while the bank is still in flight.
            with page.expect_response('**/static/motion/foley.wav', timeout=5000):
                page.keyboard.press('Shift')
            self.assertFalse(control.is_checked())
            self.assertFalse(page.evaluate('AtelierFoley.click()'))
            control.press('Space')
            page.wait_for_function('AtelierFoley.tab()', timeout=5000)
            self.assertEqual(page.evaluate('__plays'), [{'channels': 1, 'state': 'running'}])
            self.assertEqual(len(requests), 2)
            control.press('Space')
            self.assertFalse(page.evaluate('AtelierFoley.enabled() || AtelierFoley.click()'))
            self.assertEqual(page.evaluate("localStorage.getItem('atelier.foley')"), '0')

        self._with_page(run, simulate_audio=False)

    def test_progress_disc_stretch_and_100_percent_live_pop(self):
        def run(page):
            # Enable foley + gesture so complete100() call counts can be observed
            page.evaluate("""() => {
                const c = document.getElementById('settings-foley');
                c.checked = true;
                c.dispatchEvent(new Event('change'));
                document.body.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }));
            }""")

            page.wait_for_function('__audio.decoded === 1', timeout=5000)

            # 1. Mount <progress max="100" value="100"> already at 100%: NO spark burst, NO complete100
            initial_full = page.evaluate("""async () => {
                const startedBefore = window.__audio.started;
                const box = document.createElement('div');
                box.style.cssText = 'position:fixed;left:40px;top:40px;width:240px;padding:12px;background:rgb(40,50,60);z-index:9999';
                box.innerHTML = '<progress max="100" value="100" style="width:200px;height:8px"></progress>';
                document.body.appendChild(box);
                await Promise.resolve();
                const p = box.querySelector('progress');
                const disc = window.AtelierMotion.progressDisc.of(p);
                let maxSparks = 0;
                const t0 = performance.now();
                while (performance.now() - t0 < 800) {
                    await new Promise(r => requestAnimationFrame(r));
                    maxSparks = Math.max(maxSparks, document.querySelectorAll('[data-pixel-spark]').length);
                }
                const out = {
                    maxSparks,
                    startedDelta: window.__audio.started - startedBefore,
                    p: disc.p,
                    sx: disc.sx,
                    sy: disc.sy,
                };
                box.remove();
                return out;
            }""")
            self.assertEqual(initial_full['maxSparks'], 0)
            self.assertEqual(initial_full['startedDelta'], 0)
            self.assertEqual(initial_full['p'], 1.0)

            # 2. Mount <progress max="100" value="10">, then advance to 100 in Full mode
            live_100 = page.evaluate("""async () => {
                window.__audio.time += 2.0;
                const startedBefore = window.__audio.started;
                const box = document.createElement('div');
                box.style.cssText = 'position:fixed;left:40px;top:80px;width:260px;padding:12px;background:rgb(40,50,60);z-index:9999';
                box.innerHTML = '<progress max="100" value="10" style="width:220px;height:8px"></progress>';
                document.body.appendChild(box);
                await Promise.resolve();
                const p = box.querySelector('progress');
                const disc = window.AtelierMotion.progressDisc.of(p);
                await new Promise(r => setTimeout(r, 450));
                p.value = 100;
                await Promise.resolve();
                let maxSxDuringRoll = 1;
                let maxPopScale = 1;
                let sparkCountAt100 = 0;
                const obs = new MutationObserver(() => {
                    if (disc.p >= 1) maxPopScale = Math.max(maxPopScale, disc.sx);
                    else maxSxDuringRoll = Math.max(maxSxDuringRoll, disc.sx);
                });
                obs.observe(disc.group, { attributes: true, attributeFilter: ['transform'] });
                const t0 = performance.now();
                while (performance.now() - t0 < 1400) {
                    await new Promise(r => requestAnimationFrame(r));
                    if (disc.p < 1) {
                        maxSxDuringRoll = Math.max(maxSxDuringRoll, disc.sx);
                    } else {
                        maxPopScale = Math.max(maxPopScale, disc.sx);
                    }
                    sparkCountAt100 = Math.max(sparkCountAt100, document.querySelectorAll('[data-pixel-spark]').length);
                }
                obs.disconnect();
                await new Promise(r => setTimeout(r, 200));
                const end = {
                    maxSxDuringRoll,
                    maxPopScale,
                    sparkCountAt100,
                    startedDelta: window.__audio.started - startedBefore,
                    finalP: disc.p,
                    finalSx: disc.sx,
                    finalSy: disc.sy,
                    finalTweens: disc.tweens.length,
                    finalSparks: document.querySelectorAll('[data-pixel-spark]').length,
                };
                box.remove();
                return end;
            }""")
            self.assertGreaterEqual(live_100['maxSxDuringRoll'], 1.22, live_100)
            self.assertGreaterEqual(live_100['maxPopScale'], 1.25, live_100)
            self.assertEqual(live_100['sparkCountAt100'], 4, live_100)
            self.assertGreater(live_100['startedDelta'], 0, live_100)
            self.assertEqual(live_100['finalP'], 1.0)
            self.assertEqual(live_100['finalSx'], 1)
            self.assertEqual(live_100['finalSy'], 1)
            self.assertEqual(live_100['finalTweens'], 0)
            self.assertEqual(live_100['finalSparks'], 0)

            # 3. Partial roll (10 -> 60) tests 0.78 x 1.26 jelly squash without 100% sparks
            partial = page.evaluate("""async () => {
                const box = document.createElement('div');
                box.style.cssText = 'position:fixed;left:40px;top:140px;width:260px;padding:12px;background:rgb(40,50,60);z-index:9999';
                box.innerHTML = '<div class="progress-bar-bg" style="width:220px;height:8px"><div class="progress-bar-fill" style="width:10%"></div></div>';
                document.body.appendChild(box);
                await Promise.resolve();
                const bar = box.querySelector('.progress-bar-bg');
                const fill = box.querySelector('.progress-bar-fill');
                const disc = window.AtelierMotion.progressDisc.of(bar);
                await new Promise(r => setTimeout(r, 450));
                fill.style.width = '60%';
                await Promise.resolve();
                let minSx = 1, maxSy = 1, maxStretch = 1, maxSparks = 0;
                const t0 = performance.now();
                while (performance.now() - t0 < 1300) {
                    await new Promise(r => requestAnimationFrame(r));
                    maxStretch = Math.max(maxStretch, disc.sx);
                    minSx = Math.min(minSx, disc.sx);
                    maxSy = Math.max(maxSy, disc.sy);
                    maxSparks = Math.max(maxSparks, document.querySelectorAll('[data-pixel-spark]').length);
                }
                const out = { maxStretch, minSx, maxSy, maxSparks, finalP: disc.p, finalSx: disc.sx, finalSy: disc.sy };
                box.remove();
                return out;
            }""")
            self.assertGreaterEqual(partial['maxStretch'], 1.22, partial)
            self.assertLessEqual(partial['minSx'], 0.85, partial)
            self.assertGreaterEqual(partial['maxSy'], 1.18, partial)
            self.assertEqual(partial['maxSparks'], 0, partial)
            self.assertAlmostEqual(partial['finalP'], 0.6, places=4)
            self.assertEqual(partial['finalSx'], 1)
            self.assertEqual(partial['finalSy'], 1)

            # 4. Activity ring: partial overshoot in Full + 100% live pop + 4 sparks (and none on initial 100% mount)
            ring_res = page.evaluate("""async () => {
                window.__audio.time += 2.0;
                const btn = document.createElement('button');
                btn.style.cssText = 'position:fixed;left:40px;top:200px;z-index:9999';
                const rFull = document.createElement('span');
                rFull.className = 'activity-ring';
                rFull.style.setProperty('--job-progress', '100%');
                btn.append(rFull, 'Done');
                document.body.appendChild(btn);
                await new Promise(r => setTimeout(r, 700));
                const mountFullSparks = document.querySelectorAll('[data-pixel-spark]').length;
                btn.remove();

                const btn2 = document.createElement('button');
                btn2.style.cssText = 'position:fixed;left:40px;top:240px;z-index:9999';
                const ring = document.createElement('span');
                ring.className = 'activity-ring';
                ring.style.setProperty('--job-progress', '20%');
                btn2.append(ring, 'Working');
                document.body.appendChild(btn2);
                await Promise.resolve();
                const d = window.AtelierMotion.progressDisc.of(ring);
                await new Promise(r => setTimeout(r, 600));
                ring.style.setProperty('--job-progress', '65%');
                let maxRingP = 0;
                let t0 = performance.now();
                while (performance.now() - t0 < 800) {
                    await new Promise(r => requestAnimationFrame(r));
                    maxRingP = Math.max(maxRingP, d.p);
                }
                const settledMidP = d.p;
                ring.style.setProperty('--job-progress', '100%');
                let ringSparksAt100 = 0;
                t0 = performance.now();
                while (performance.now() - t0 < 900) {
                    await new Promise(r => requestAnimationFrame(r));
                    ringSparksAt100 = Math.max(ringSparksAt100, document.querySelectorAll('[data-pixel-spark]').length);
                }
                await new Promise(r => setTimeout(r, 500));
                const finalSparks = document.querySelectorAll('[data-pixel-spark]').length;
                btn2.remove();
                return { mountFullSparks, maxRingP, settledMidP, ringSparksAt100, finalSparks };
            }""")
            self.assertEqual(ring_res['mountFullSparks'], 0, ring_res)
            self.assertGreater(ring_res['maxRingP'], 0.65, ring_res)
            self.assertAlmostEqual(ring_res['settledMidP'], 0.65, places=4)
            self.assertEqual(ring_res['ringSparksAt100'], 4, ring_res)
            self.assertEqual(ring_res['finalSparks'], 0, ring_res)

            # 5. Calm mode: rolls cleanly without stretch (sx == 1, sy == 1), 0 sparks, no complete100
            calm_res = page.evaluate("""async () => {
                window.__audio.time += 2.0;
                const s = document.getElementById('settings-motion');
                s.value = 'calm';
                s.dispatchEvent(new Event('change'));
                const startedBefore = window.__audio.started;
                const box = document.createElement('div');
                box.style.cssText = 'position:fixed;left:40px;top:300px;width:260px;padding:12px;background:rgb(40,50,60);z-index:9999';
                box.innerHTML = '<progress max="100" value="10" style="width:220px;height:8px"></progress>';
                document.body.appendChild(box);
                await Promise.resolve();
                const p = box.querySelector('progress');
                const disc = window.AtelierMotion.progressDisc.of(p);
                await new Promise(r => setTimeout(r, 450));
                p.value = 100;
                await Promise.resolve();
                let maxSx = 1, minSx = 1, maxSparks = 0;
                const t0 = performance.now();
                while (performance.now() - t0 < 800) {
                    await new Promise(r => requestAnimationFrame(r));
                    maxSx = Math.max(maxSx, disc.sx);
                    minSx = Math.min(minSx, disc.sx);
                    maxSparks = Math.max(maxSparks, document.querySelectorAll('[data-pixel-spark]').length);
                }
                const out = { maxSx, minSx, maxSparks, startedDelta: window.__audio.started - startedBefore, finalP: disc.p };
                box.remove();
                s.value = 'full';
                s.dispatchEvent(new Event('change'));
                return out;
            }""")
            self.assertEqual(calm_res['maxSx'], 1, calm_res)
            self.assertEqual(calm_res['minSx'], 1, calm_res)
            self.assertEqual(calm_res['maxSparks'], 0, calm_res)
            self.assertEqual(calm_res['startedDelta'], 0, calm_res)
            self.assertEqual(calm_res['finalP'], 1.0, calm_res)

            # 6. data-palette="contrast" and Off: instant step with 0 animation frames and 0 sparks
            for mode_name in ('contrast', 'off'):
                instant = page.evaluate("""async (modeName) => {
                    const s = document.getElementById('settings-motion');
                    if (modeName === 'off') {
                        s.value = 'off';
                        s.dispatchEvent(new Event('change'));
                    } else {
                        s.value = 'full';
                        s.dispatchEvent(new Event('change'));
                        document.documentElement.dataset.palette = 'contrast';
                    }
                    const box = document.createElement('div');
                    box.style.cssText = 'position:fixed;left:40px;top:360px;width:260px;padding:12px;background:rgb(40,50,60);z-index:9999';
                    box.innerHTML = '<progress max="100" value="10" style="width:220px;height:8px"></progress>';
                    document.body.appendChild(box);
                    await Promise.resolve();
                    const p = box.querySelector('progress');
                    const disc = window.AtelierMotion.progressDisc.of(p);
                    const origRAF = window.requestAnimationFrame;
                    let rafCalls = 0;
                    window.requestAnimationFrame = (...args) => { rafCalls++; return origRAF.apply(window, args); };
                    try {
                        p.value = 100;
                        await Promise.resolve();
                        return {
                            rafCalls,
                            moving: disc.moving,
                            tweens: disc.tweens.length,
                            p: disc.p,
                            sx: disc.sx,
                            sy: disc.sy,
                            sparks: document.querySelectorAll('[data-pixel-spark]').length,
                        };
                    } finally {
                        window.requestAnimationFrame = origRAF;
                        box.remove();
                        delete document.documentElement.dataset.palette;
                        s.value = 'full';
                        s.dispatchEvent(new Event('change'));
                    }
                }""", mode_name)
                self.assertEqual(instant['rafCalls'], 0, (mode_name, instant))
                self.assertFalse(instant['moving'], (mode_name, instant))
                self.assertEqual(instant['tweens'], 0, (mode_name, instant))
                self.assertEqual(instant['p'], 1.0, (mode_name, instant))
                self.assertEqual(instant['sx'], 1, (mode_name, instant))
                self.assertEqual(instant['sy'], 1, (mode_name, instant))
                self.assertEqual(instant['sparks'], 0, (mode_name, instant))

            # 7. Mid-roll contrast cut settles immediately with zero sparks and zero active tweens
            mid_cut = page.evaluate("""async () => {
                const box = document.createElement('div');
                box.style.cssText = 'position:fixed;left:40px;top:400px;width:260px;padding:12px;background:rgb(40,50,60);z-index:9999';
                box.innerHTML = '<progress max="100" value="10" style="width:220px;height:8px"></progress>';
                document.body.appendChild(box);
                await Promise.resolve();
                const p = box.querySelector('progress');
                const disc = window.AtelierMotion.progressDisc.of(p);
                await new Promise(r => setTimeout(r, 450));
                p.value = 100;
                await new Promise(r => requestAnimationFrame(r));
                document.documentElement.dataset.palette = 'contrast';
                await Promise.resolve();
                const out = {
                    moving: disc.moving,
                    tweens: disc.tweens.length,
                    p: disc.p,
                    sx: disc.sx,
                    sy: disc.sy,
                    sparks: document.querySelectorAll('[data-pixel-spark]').length,
                };
                delete document.documentElement.dataset.palette;
                box.remove();
                return out;
            }""")
            self.assertFalse(mid_cut['moving'], mid_cut)
            self.assertEqual(mid_cut['tweens'], 0, mid_cut)
            self.assertEqual(mid_cut['p'], 1.0, mid_cut)
            self.assertEqual(mid_cut['sx'], 1, mid_cut)
            self.assertEqual(mid_cut['sy'], 1, mid_cut)
            self.assertEqual(mid_cut['sparks'], 0, mid_cut)

        self._with_page(run)


if __name__ == '__main__':
    unittest.main()
