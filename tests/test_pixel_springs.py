# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Unit and live Chromium tests for Pixel spring physics, geometric sparks, and policy gate."""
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


class PixelSpringsTests(unittest.TestCase):
    def test_tokens_define_all_five_pixel_springs(self):
        css = (ROOT / 'gui' / 'tokens.css').read_text(encoding='utf-8')
        for token in (
            '--spring-pop:',
            '--spring-snappy:',
            '--spring-bouncy:',
            '--spring-clamp:',
            '--spring-jelly:',
        ):
            self.assertIn(token, css)
        self.assertIn('linear(', css)
        self.assertIn('@supports not (animation-timing-function: linear(0, 1))', css)
        self.assertIn('--studio-elevation-card-hover:', css)
        # Calm-mode baseline tokens remain intact
        for calm_token in (
            '--studio-motion-fast:',
            '--studio-motion-standard:',
            '--studio-easing:',
            '--studio-spring-snappy:',
        ):
            self.assertIn(calm_token, css)

    def test_springs_policy_retarget_and_spark_cleanup_in_browser(self):
        with tempfile.TemporaryDirectory(prefix='atelier-pixel-springs-') as data:
            os.environ['ATELIER_DATA_DIR'] = data
            from atelier.web import routes as R
            R._get_latest_usmap_from_github = lambda: None
            from atelier.web.app import local_server

            (Path(R.PROJECTS_ROOT) / 'SpringSmoke').mkdir(parents=True, exist_ok=True)
            R.set_active_project('SpringSmoke')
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
                    page_errors = []
                    page.on('pageerror', lambda err: page_errors.append(str(err)))
                    page.goto(url, wait_until='domcontentloaded')
                    page.wait_for_function('() => !!window.AtelierMotion?.springs && typeof window.AtelierMotion?.isExpressive === "function"')

                    # 1. Analytical spring solver and presets
                    spring_checks = page.evaluate("""() => {
                        const { springs } = window.AtelierMotion;
                        const s0 = springs.solve(0, 0.66, 14);
                        const s1 = springs.solve(1, 0.66, 14);
                        let peak = 0;
                        for (let i = 0; i <= 40; i++) {
                            peak = Math.max(peak, springs.solve(i / 40, 0.66, 14));
                        }
                        const crit0 = springs.solve(0, 1, 15);
                        const critMid = springs.solve(0.25, 1, 15);
                        const crit1 = springs.solve(1, 1, 15);
                        const built = springs.frames(
                            (v) => ({ transform: `scale(${v.toFixed(4)})` }),
                            { preset: 'pop', steps: 24 }
                        );
                        return {
                            presets: springs.presets,
                            s0, s1, peak,
                            crit0, critMid, crit1,
                            frameCount: built.length,
                            firstFrame: built[0],
                            lastFrame: built[built.length - 1],
                        };
                    }""")
                    self.assertEqual(spring_checks['s0'], 0)
                    self.assertEqual(spring_checks['s1'], 1)
                    self.assertGreater(spring_checks['peak'], 1.04)
                    self.assertLess(spring_checks['peak'], 1.12)
                    self.assertEqual(spring_checks['crit0'], 0)
                    self.assertGreater(spring_checks['critMid'], 0)
                    self.assertLessEqual(spring_checks['critMid'], 1)
                    self.assertEqual(spring_checks['crit1'], 1)
                    self.assertEqual(spring_checks['presets'], {
                        'pop': {'zeta': 0.66, 'omega': 14, 'ms': 340},
                        'snappy': {'zeta': 0.74, 'omega': 16, 'ms': 260},
                        'bouncy': {'zeta': 0.56, 'omega': 13, 'ms': 420},
                        'jelly': {'zeta': 0.54, 'omega': 14, 'ms': 400},
                    })
                    self.assertGreaterEqual(spring_checks['frameCount'], 24)
                    self.assertEqual(spring_checks['firstFrame']['transform'], 'scale(0.0000)')
                    self.assertEqual(spring_checks['lastFrame']['transform'], 'scale(1.0000)')

                    # 2. Unified policy gate across modes, palette, media queries, and document.hidden
                    self.assertTrue(page.evaluate("() => window.AtelierMotion.isExpressive()"))

                    # Calm mode
                    page.evaluate("""() => {
                        localStorage.setItem('atelier.motion', 'calm');
                        window.dispatchEvent(new StorageEvent('storage', { key: 'atelier.motion', newValue: 'calm' }));
                    }""")
                    self.assertFalse(page.evaluate("() => window.AtelierMotion.isExpressive()"))

                    # Off mode
                    page.evaluate("""() => {
                        localStorage.setItem('atelier.motion', 'off');
                        window.dispatchEvent(new StorageEvent('storage', { key: 'atelier.motion', newValue: 'off' }));
                    }""")
                    self.assertFalse(page.evaluate("() => window.AtelierMotion.isExpressive()"))

                    # Restore Full
                    page.evaluate("""() => {
                        localStorage.setItem('atelier.motion', 'full');
                        window.dispatchEvent(new StorageEvent('storage', { key: 'atelier.motion', newValue: 'full' }));
                    }""")
                    self.assertTrue(page.evaluate("() => window.AtelierMotion.isExpressive()"))

                    # Contrast palette
                    page.evaluate("() => { document.documentElement.dataset.palette = 'contrast'; }")
                    self.assertFalse(page.evaluate("() => window.AtelierMotion.isExpressive()"))
                    page.evaluate("() => { delete document.documentElement.dataset.palette; }")
                    self.assertTrue(page.evaluate("() => window.AtelierMotion.isExpressive()"))

                    # prefers-reduced-motion: reduce
                    page.emulate_media(reduced_motion='reduce')
                    self.assertFalse(page.evaluate("() => window.AtelierMotion.isExpressive()"))
                    page.emulate_media(reduced_motion='no-preference')
                    self.assertTrue(page.evaluate("() => window.AtelierMotion.isExpressive()"))

                    # forced-colors: active
                    page.emulate_media(forced_colors='active')
                    self.assertFalse(page.evaluate("() => window.AtelierMotion.isExpressive()"))
                    page.emulate_media(forced_colors='none')
                    self.assertTrue(page.evaluate("() => window.AtelierMotion.isExpressive()"))

                    # 3. Interruption retargeting on same (el, slot) and policy cut cancellation
                    retarget = page.evaluate("""() => {
                        const el = document.createElement('div');
                        document.body.appendChild(el);
                        const a1 = window.AtelierMotion.animate(
                            el, [{ transform: 'scale(0.8)' }, { transform: 'scale(1)' }], { duration: 400 }, 'pop'
                        );
                        const a2 = window.AtelierMotion.animate(
                            el, [{ transform: 'scale(0.9)' }, { transform: 'scale(1)' }], { duration: 400 }, 'pop'
                        );
                        const aFade = window.AtelierMotion.animate(
                            el, [{ opacity: 0 }, { opacity: 1 }], { duration: 400 }, 'fade'
                        );
                        window.__testAnim = { el, a2, aFade };
                        return {
                            a1State: a1?.playState,
                            a2State: a2?.playState,
                            aFadeState: aFade?.playState,
                        };
                    }""")
                    self.assertEqual(retarget['a1State'], 'idle')
                    self.assertEqual(retarget['a2State'], 'running')
                    self.assertEqual(retarget['aFadeState'], 'running')

                    # Palette cut cancels running animations synchronously
                    page.evaluate("() => { document.documentElement.dataset.palette = 'contrast'; }")
                    cut_states = page.evaluate("""() => ({
                        a2State: window.__testAnim.a2.playState,
                        aFadeState: window.__testAnim.aFade.playState,
                    })""")
                    self.assertEqual(cut_states['a2State'], 'idle')
                    self.assertEqual(cut_states['aFadeState'], 'idle')
                    page.evaluate("""() => {
                        window.__testAnim.el.remove();
                        delete window.__testAnim;
                        delete document.documentElement.dataset.palette;
                    }""")

                    # 4. Geometric sparks mount 12 nodes, palette cut removes all 12, and modal dialog scoping
                    mounted_count = page.evaluate("""() => {
                        window.__cancelBurst = window.AtelierMotion.sparks.burst({ x: 240, y: 240 });
                        return document.querySelectorAll('[data-pixel-spark]').length;
                    }""")
                    self.assertEqual(mounted_count, 12)

                    page.evaluate("() => { document.documentElement.dataset.palette = 'contrast'; }")
                    after_cut_count = page.evaluate("() => document.querySelectorAll('[data-pixel-spark]').length")
                    self.assertEqual(after_cut_count, 0)

                    # Restore Full & check open modal <dialog> scoping
                    page.evaluate("() => { delete document.documentElement.dataset.palette; }")
                    dialog_sparks = page.evaluate("""() => {
                        const dlg = document.createElement('dialog');
                        document.body.appendChild(dlg);
                        dlg.showModal();
                        const cancel = window.AtelierMotion.sparks.burst({ x: 200, y: 200 });
                        const inDialog = dlg.querySelectorAll('[data-pixel-spark]').length;
                        const total = document.querySelectorAll('[data-pixel-spark]').length;
                        cancel();
                        const afterCancel = document.querySelectorAll('[data-pixel-spark]').length;
                        dlg.close();
                        dlg.remove();
                        return { inDialog, total, afterCancel };
                    }""")
                    self.assertEqual(dialog_sparks['inDialog'], 12)
                    self.assertEqual(dialog_sparks['total'], 12)
                    self.assertEqual(dialog_sparks['afterCancel'], 0)

                    # Natural completion cleans up all spark nodes (no orphans)
                    page.evaluate("() => { window.AtelierMotion.sparks.burst({ x: 180, y: 180 }); }")
                    page.wait_for_function("() => document.querySelectorAll('[data-pixel-spark]').length === 0", timeout=3000)

                    # Gated when reduced-motion / calm / off
                    page.emulate_media(reduced_motion='reduce')
                    gated = page.evaluate("""() => {
                        const el = document.createElement('div');
                        document.body.appendChild(el);
                        const anim = window.AtelierMotion.animate(el, [{ opacity: 0 }, { opacity: 1 }], { duration: 200 }, 'pop');
                        window.AtelierMotion.sparks.burst({ x: 100, y: 100 });
                        const count = document.querySelectorAll('[data-pixel-spark]').length;
                        el.remove();
                        return { anim, count };
                    }""")
                    self.assertIsNone(gated['anim'])
                    self.assertEqual(gated['count'], 0)
                    page.emulate_media(reduced_motion='no-preference')

                    # 5. Computed CSS tokens in light & dark themes
                    tokens = page.evaluate("""() => {
                        const cs = getComputedStyle(document.documentElement);
                        const lightHover = cs.getPropertyValue('--studio-elevation-card-hover').trim();
                        const pop = cs.getPropertyValue('--spring-pop').trim();
                        const snappy = cs.getPropertyValue('--spring-snappy').trim();
                        const bouncy = cs.getPropertyValue('--spring-bouncy').trim();
                        const clamp = cs.getPropertyValue('--spring-clamp').trim();
                        const jelly = cs.getPropertyValue('--spring-jelly').trim();
                        document.documentElement.dataset.theme = 'dark';
                        const darkHover = getComputedStyle(document.documentElement).getPropertyValue('--studio-elevation-card-hover').trim();
                        delete document.documentElement.dataset.theme;
                        return { lightHover, darkHover, pop, snappy, bouncy, clamp, jelly };
                    }""")
                    self.assertTrue(tokens['lightHover'])
                    self.assertTrue(tokens['darkHover'])
                    self.assertNotEqual(tokens['lightHover'], tokens['darkHover'])
                    for key in ('pop', 'snappy', 'bouncy', 'jelly'):
                        self.assertIn('linear(', tokens[key])
                    self.assertIn('cubic-bezier(', tokens['clamp'])

                    # 6. Spark count clamping (4..16) and visibilitychange / pagehide cleanup
                    clamped = page.evaluate("""() => {
                        const cLow = window.AtelierMotion.sparks.burst({ x: 120, y: 120, count: 1 });
                        const lowCount = document.querySelectorAll('[data-pixel-spark]').length;
                        cLow();
                        const cHigh = window.AtelierMotion.sparks.burst({ x: 120, y: 120, count: 40 });
                        const highCount = document.querySelectorAll('[data-pixel-spark]').length;
                        window.dispatchEvent(new Event('pagehide'));
                        const afterPagehide = document.querySelectorAll('[data-pixel-spark]').length;
                        cHigh();
                        return { lowCount, highCount, afterPagehide };
                    }""")
                    self.assertEqual(clamped['lowCount'], 4)
                    self.assertEqual(clamped['highCount'], 16)
                    self.assertEqual(clamped['afterPagehide'], 0)

                    self.assertEqual(page_errors, [], f'Unexpected page errors: {page_errors}')
                    browser.close()
            finally:
                server.shutdown()
                server.server_close()


if __name__ == '__main__':
    unittest.main()
