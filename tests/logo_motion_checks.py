# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""True 2.2s B1 Pixel boot stage (1A), miniature entrance fallback, and deliberate North Star replay."""
from pathlib import Path

from scripts import brand_mark

ROOT = Path(__file__).resolve().parents[1]
BOOT = '#atelier-boot-stage'
ENTRANCE = '.studio-brand > [data-glyph-entrance]'
INSTRUMENT = r"""
document.addEventListener('DOMContentLoaded', () => {
  window.logoEntrances = 0;
  window.bootMounts = 0;
  new MutationObserver(records => {
    for (const record of records) for (const node of record.addedNodes) {
      if (node.nodeType === 1 && node.matches('[data-glyph-entrance]')) logoEntrances++;
      if (node.nodeType === 1 && node.id === 'atelier-boot-stage') bootMounts++;
    }
  }).observe(document.body, {childList: true, subtree: true});
  window.logoLabel = () => document.querySelector('.studio-wordmark').getBoundingClientRect().x;
  window.logoLabelBefore = logoLabel();
}, {once: true});
"""
STILL = "(el => !el.hidden && getComputedStyle(el).visibility === 'visible' && getComputedStyle(el).display !== 'none')(document.querySelector('.studio-brand > img'))"


def run_logo_motion_checks(page, context, url, report, checks):
    # The header carries the master mark 32.4 px tall; its width follows the drawing.
    mark_w, mark_h = brand_mark._mark_size(brand_mark.MASTER)
    header_width = 32.4 * mark_w / mark_h
    approved = ROOT / 'docs/motion-v2/assets'
    for rel, generate in brand_mark.OUTPUTS.items():
        path = ROOT / rel
        current = path.read_bytes()
        if path.suffix == '.svg':
            assert current == (approved / path.name).read_bytes(), rel
        else:
            assert brand_mark.same_pixels(current, generate()), rel
    stale_wordmarks = brand_mark.wordmark_problems()
    assert not stale_wordmarks, stale_wordmarks
    checks.append('The A mark vectors match the approved drawings, and the interface PNG and desktop icons match the generated pixels')

    # 1. Warm launch in Full mode: #atelier-boot-stage mounts without waiting on /api/config,
    #    dismisses synchronously on key/pointer/wheel, and suppresses duplicate 32 px entrance.
    tab = context.new_page()
    errors, pending_config = [], []
    tab.on('pageerror', lambda error: errors.append(str(error)))
    tab.add_init_script(INSTRUMENT)
    tab.route('**/api/config', lambda route: pending_config.append(route))
    try:
        tab.goto(url)
        tab.wait_for_selector(BOOT)
        assert tab.evaluate('AtelierLogoEntranceUI.bootPlayed() === true')
        assert tab.evaluate('logoEntrances === 0'), 'No duplicate 32 px entrance while boot plays'
        dismissed = tab.evaluate("""() => {
          const ok = !!document.getElementById('atelier-boot-stage');
          window.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
          return ok && document.getElementById('atelier-boot-stage') === null;
        }""")
        assert dismissed, 'Keydown must remove #atelier-boot-stage synchronously on the same frame'
        tab.wait_for_timeout(120)
        assert tab.evaluate('logoEntrances === 0'), 'No duplicate 32 px entrance after boot dismissal'
        assert tab.evaluate(STILL), 'The still mark stayed visible'
        assert abs(tab.evaluate('logoLabel() - logoLabelBefore')) < .5, 'The wordmark moved'
        brand = tab.get_by_role('button', name='Atelier. Replay logo assembly', exact=True)
        replay = brand.locator('canvas.north-star-replay')
        assert brand.get_attribute('tabindex') == '0'
        brand.click(force=True)
        replay.wait_for(state='visible')
        replay.wait_for(state='hidden', timeout=4500)
        assert tab.evaluate(STILL)
        brand.focus()
        brand.press('Enter')
        replay.wait_for(state='visible')
        brand.press('Escape')
        replay.wait_for(state='hidden')
        assert brand.evaluate('el => document.activeElement === el')
        assert abs(tab.evaluate('logoLabel() - logoLabelBefore')) < .5, 'Replay moved the wordmark'
        tab.evaluate("AtelierLogoEntranceUI.start(); document.dispatchEvent(new Event('atelier:navigation')); document.dispatchEvent(new Event('atelier:project-changed'))")
        tab.wait_for_timeout(100)
        assert tab.evaluate('bootMounts <= 1 && logoEntrances === 0'), 'Navigation restarted boot or entrance'
        tab.screenshot(path=str(report / 'logo-startup-light.png'))
        tab.evaluate("document.documentElement.dataset.theme='dark'")
        tab.wait_for_timeout(250)
        tab.screenshot(path=str(report / 'logo-startup-dark.png'))
        assert not errors, errors
        checks.append('Warm Full launch mounts #atelier-boot-stage without blocking /api/config, dismisses synchronously on input, sets bootPlayed() === true, skips duplicate 32 px entrance, and keeps header replay usable')
    finally:
        for route in pending_config:
            try:
                route.abort()
            except Exception:
                pass
        tab.unroute_all(behavior='ignoreErrors')
        tab.close()

    # 2. Mid-boot switch to contrast palette or off mode tears down #atelier-boot-stage synchronously with zero active rAF frames.
    for cut_attr, cut_val in (('palette', 'contrast'), ('motionMode', 'off')):
        tab = context.new_page()
        errors = []
        tab.on('pageerror', lambda error: errors.append(str(error)))
        tab.add_init_script("""(() => {
          const origRaf = window.requestAnimationFrame.bind(window);
          const origCaf = window.cancelAnimationFrame.bind(window);
          const ids = new Set();
          let cancelled;
          window.requestAnimationFrame = cb => {
            const id = origRaf(ts => { ids.delete(id); cb.call(window, ts); });
            ids.add(id);
            return id;
          };
          window.cancelAnimationFrame = id => {
            if (ids.delete(id)) cancelled = id;
            origCaf(id);
          };
          window.__cutActiveBoot = async (attr, val) => {
            // Library can queue a one-frame breadcrumb scroll during startup.
            // Wait only before the cut, while the launch canvas is still live.
            const stage = document.getElementById('atelier-boot-stage');
            const root = document.documentElement;
            for (let n = 0; ids.size !== 1 && n < 12; n++) await new Promise(origRaf);
            if (!stage?.isConnected || stage.dataset.bootMode !== 'launch' ||
                stage.hasAttribute('data-boot-dissolving') || !root.hasAttribute('data-boot-active') ||
                ids.size !== 1) throw Error('Expected one live boot frame before switching display settings');
            const [pending] = ids;
            let done = 0;
            window.addEventListener('atelier:boot-done', () => done++);
            root.dataset[attr] = val;
            await Promise.resolve();
            return {gone: !document.getElementById('atelier-boot-stage') && !root.hasAttribute('data-boot-active'),
                    raf: ids.size, cancelled: cancelled === pending, done};
          };
        })();""")
        try:
            tab.goto(url)
            tab.wait_for_selector(BOOT)
            result = tab.evaluate("([attr, val]) => __cutActiveBoot(attr, val)", [cut_attr, cut_val])
            assert result == {'gone': True, 'raf': 0, 'cancelled': True, 'done': 1}, (cut_attr, cut_val, result)
            assert not errors, errors
        finally:
            tab.close()
    checks.append('Mid-boot cut to data-palette="contrast" or data-motion-mode="off" tears down #atelier-boot-stage synchronously with zero active rAF frames')

    # 3. Natural completion dissolves cleanly, never triggers duplicate 32 px entrance, and coordinates with #startup-splash.
    tab = context.new_page()
    errors = []
    tab.on('pageerror', lambda error: errors.append(str(error)))
    tab.add_init_script(INSTRUMENT)
    try:
        tab.goto(url)
        tab.wait_for_selector(BOOT)
        tab.evaluate("""() => {
          const splash = document.createElement('div'); splash.id = 'startup-splash';
          splash.innerHTML = '<img><span>Reading containers</span><progress id="startup-progress" max="10" value="3"></progress>';
          document.body.append(splash);
          AtelierSurfaces.startupProgress({total: 10, current: 3});
        }""")
        tab.wait_for_function("!document.getElementById('atelier-boot-stage')", timeout=4500)
        assert tab.evaluate('AtelierLogoEntranceUI.bootPlayed() === true && logoEntrances === 0')
        assert tab.evaluate("!!document.getElementById('startup-splash') && !document.documentElement.hasAttribute('data-boot-active')")
        tab.evaluate("AtelierSurfaces.startupDone(); document.getElementById('startup-splash')?.remove()")
        assert tab.evaluate('logoEntrances === 0')
        assert tab.evaluate(STILL)
        assert not errors, errors
        checks.append('Natural boot completion hands off cleanly to #startup-splash and never runs a duplicate miniature entrance')
    finally:
        tab.close()

    # 4. Pointerdown and wheel dismiss synchronously too.
    tab = context.new_page()
    try:
        tab.goto(url)
        tab.wait_for_selector(BOOT)
        ok_ptr = tab.evaluate("""() => {
          window.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}));
          return document.getElementById('atelier-boot-stage') === null;
        }""")
        assert ok_ptr
        tab.evaluate("() => { AtelierNorthStar.playBoot({preview: true}); }")
        assert tab.locator(BOOT).count() == 1
        ok_wheel = tab.evaluate("""() => {
          window.dispatchEvent(new WheelEvent('wheel', {deltaY: 40, bubbles: true}));
          return document.getElementById('atelier-boot-stage') === null;
        }""")
        assert ok_wheel
        # Full-viewport canvas geometry and unclipped bottom-edge ambient glow at SCREEN (t = 1810 ms).
        boot_bounds = tab.evaluate("""() => {
          const raf = window.requestAnimationFrame;
          const now = Object.getOwnPropertyDescriptor(performance, 'now');
          let tick, stop;
          try {
            window.requestAnimationFrame = cb => { tick = cb; return 1; };
            performance.now = () => 0;
            stop = AtelierNorthStar.playBoot({preview: true});
            const canvas = document.querySelector('#atelier-boot-stage canvas');
            const rect = canvas.getBoundingClientRect();
            tick(1670);
            tick(1810);
            const ctx = canvas.getContext('2d');
            const bottom = ctx.getImageData(0, canvas.height - 1, canvas.width, 1).data;
            let bottomMaxAlpha = 0;
            for (let i = 3; i < bottom.length; i += 4) bottomMaxAlpha = Math.max(bottomMaxAlpha, bottom[i]);
            const mid = ctx.getImageData(Math.floor(canvas.width / 2), Math.floor(canvas.height / 2), 1, 1).data[3];
            return {
              width: rect.width, height: rect.height,
              innerWidth, innerHeight,
              bottomMaxAlpha, midAlpha: mid,
            };
          } finally {
            stop?.();
            window.requestAnimationFrame = raf;
            if (now) Object.defineProperty(performance, 'now', now);
            else delete performance.now;
          }
        }""")
        assert boot_bounds['width'] >= boot_bounds['innerWidth'] - 2 and boot_bounds['height'] >= boot_bounds['innerHeight'] - 2, boot_bounds
        assert boot_bounds['bottomMaxAlpha'] == 0 and boot_bounds['midAlpha'] > 0, boot_bounds
        checks.append('Boot stage canvas spans the full viewport with alpha === 0 on the bottom edge at SCREEN (1810 ms)')
    finally:
        tab.close()

    # 5. Suppressed launches: hidden, reduced, calm, off, contrast, setup-overlay.active never mount #atelier-boot-stage.
    for mode in ('hidden', 'reduced', 'calm', 'off', 'contrast', 'setup'):
        quiet = context.new_page()
        quiet.add_init_script(INSTRUMENT)
        if mode == 'hidden':
            quiet.add_init_script("Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});")
        elif mode == 'reduced':
            quiet.emulate_media(reduced_motion='reduce')
        elif mode == 'contrast':
            quiet.add_init_script("localStorage.setItem('atelier.appearance', JSON.stringify({version:2,preset:'contrast',custom:{},saved:[]}));")
        elif mode == 'setup':
            quiet.add_init_script("document.addEventListener('DOMContentLoaded',()=>{const s=document.getElementById('setup-overlay');if(s)s.classList.add('active');});")
        try:
            if mode in ('calm', 'off'):
                quiet.goto(url)
                quiet.wait_for_function('window.AtelierLogoEntranceUI')
                quiet.evaluate("""m => {
                  const c = document.getElementById('settings-motion'); c.value = m; c.dispatchEvent(new Event('change'));
                }""", mode)
                quiet.reload()
                quiet.wait_for_function('window.AtelierLogoEntranceUI')
                quiet.wait_for_timeout(120)
                assert quiet.evaluate("document.getElementById('atelier-boot-stage') === null && !AtelierLogoEntranceUI.bootPlayed() && logoEntrances === 0"), mode
                quiet.evaluate("""() => {
                  const c = document.getElementById('settings-motion'); c.value = 'full'; c.dispatchEvent(new Event('change'));
                }""")
            else:
                quiet.goto(url)
                quiet.wait_for_function('window.AtelierLogoEntranceUI')
                quiet.wait_for_timeout(120)
                assert quiet.evaluate("document.getElementById('atelier-boot-stage') === null && !AtelierLogoEntranceUI.bootPlayed() && logoEntrances === 0"), mode
                if mode == 'hidden':
                    quiet.evaluate("delete document.hidden; document.dispatchEvent(new Event('visibilitychange')); AtelierLogoEntranceUI.start()")
                    assert quiet.evaluate("document.getElementById('atelier-boot-stage') === null && logoEntrances === 0")
                elif mode == 'contrast':
                    quiet.evaluate("localStorage.removeItem('atelier.appearance')")
            if mode == 'reduced':
                quiet.wait_for_function("document.querySelector('.studio-brand').getAttribute('role') === 'img'")
                quiet.locator('.studio-brand').click(force=True)
                assert not quiet.locator('canvas.north-star-replay').is_visible()
            quiet.wait_for_function(STILL, timeout=4000)
        finally:
            quiet.unroute_all(behavior='ignoreErrors')
            quiet.close()
    checks.append('Hidden, reduced motion, Calm, Off, contrast palette, and first-run setup never mount #atelier-boot-stage and leave the single still mark')

    # 6. Fallback when AtelierNorthStar.playBoot is absent: miniature 1.1 s B1 entrance still works cleanly.
    fallback = context.new_page()
    fallback.add_init_script(INSTRUMENT)
    fallback.route('**/static/motion/north-star.js', lambda route: route.fulfill(body='', content_type='text/javascript'))
    try:
        fallback.goto(url)
        fallback.wait_for_selector(ENTRANCE)
        playing = fallback.evaluate(f"""() => {{
          const host = document.querySelector('{ENTRANCE}'), box = host.getBoundingClientRect();
          return {{hidden: document.querySelector('.studio-brand > img').hidden, width: box.width, height: box.height}};
        }}""")
        assert playing['hidden'] and abs(playing['width'] - header_width) < .1 and abs(playing['height'] - 32.4) < .1, playing
        fallback.wait_for_function(f"!document.querySelector('{ENTRANCE}')", timeout=4000)
        assert fallback.evaluate(STILL)
        checks.append('When North Star boot is absent, the miniature 1.1 s B1 header entrance still plays and hands over cleanly')
    finally:
        fallback.unroute_all(behavior='ignoreErrors')
        fallback.close()
