"""A single startup entrance and deliberate North Star replay in the real app."""
from pathlib import Path

from scripts import brand_mark

ROOT = Path(__file__).resolve().parents[1]
ENTRANCE = '.studio-brand > [data-glyph-entrance]'
INSTRUMENT = r"""
document.addEventListener('DOMContentLoaded', () => {
  window.logoEntrances = 0;
  new MutationObserver(records => {
    for (const record of records) for (const node of record.addedNodes)
      if (node.nodeType === 1 && node.matches('[data-glyph-entrance]')) logoEntrances++;
  }).observe(document.querySelector('.studio-brand'), {childList: true});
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

    tab = context.new_page()
    errors, pending_config = [], []
    tab.on('pageerror', lambda error: errors.append(str(error)))
    tab.add_init_script(INSTRUMENT)
    # Hold the normal application configuration read: startup artwork must not wait.
    tab.route('**/api/config', lambda route: pending_config.append(route))
    try:
        tab.goto(url)
        tab.wait_for_selector(ENTRANCE)
        playing = tab.evaluate(f"""() => {{
          const host = document.querySelector('{ENTRANCE}'), box = host.getBoundingClientRect();
          return {{hidden: document.querySelector('.studio-brand > img').hidden, width: box.width, height: box.height,
                   tier: host.dataset.glyphTier, states: host.dataset.glyphState}};
        }}""")
        assert playing['hidden'] and abs(playing['width'] - header_width) < .1 and abs(playing['height'] - 32.4) < .1, playing
        tab.wait_for_function(f"!document.querySelector('{ENTRANCE}')", timeout=4000)
        assert tab.evaluate(STILL), 'The still mark did not come back'
        assert abs(tab.evaluate('logoLabel() - logoLabelBefore')) < .5, 'The wordmark moved'
        brand = tab.get_by_role('button', name='Atelier. Replay logo assembly', exact=True)
        replay = brand.locator('canvas.north-star-replay')
        assert brand.get_attribute('tabindex') == '0'
        brand.click(force=True)
        replay.wait_for(state='visible')
        replay.wait_for(state='hidden', timeout=4000)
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
        assert tab.evaluate('logoEntrances') == 1, 'Replay or navigation restarted the startup entrance'
        tab.screenshot(path=str(report / 'logo-startup-light.png'))
        tab.evaluate("document.documentElement.dataset.theme='dark'")
        tab.wait_for_timeout(250)
        tab.screenshot(path=str(report / 'logo-startup-dark.png'))
        assert not errors, errors
        checks.append('Logo entrance runs once without waiting on configuration, holds the mark size and wordmark position, hands over to the still mark, and click or Enter replays the separate North Star without moving the wordmark')
    finally:
        for route in pending_config:
            try:
                route.abort()
            except Exception:
                pass
        tab.unroute_all(behavior='ignoreErrors')
        tab.close()

    # A launch stage that arrives during the entrance goes first; the entrance then plays in full, once.
    tab = context.new_page()
    errors = []
    tab.on('pageerror', lambda error: errors.append(str(error)))
    tab.add_init_script(INSTRUMENT)
    try:
        tab.goto(url)
        tab.wait_for_selector(ENTRANCE)
        tab.evaluate("AtelierLogoEntranceUI.holdStartup()")
        held = tab.evaluate(f"""() => {{
          const img = document.querySelector('.studio-brand > img');
          return {{entrance: !!document.querySelector('{ENTRANCE}'), shown: getComputedStyle(img).visibility, width: img.getBoundingClientRect().width}};
        }}""")
        assert held == {'entrance': False, 'shown': 'hidden', 'width': held['width']} and abs(held['width'] - header_width) < .1, held
        tab.evaluate("AtelierLogoEntranceUI.startupDone()")
        assert tab.locator(ENTRANCE).count() == 1
        tab.evaluate("AtelierLogoEntranceUI.startupDone()")
        assert tab.locator(ENTRANCE).count() == 1, 'Startup finishing twice played twice'
        tab.wait_for_function(f"!document.querySelector('{ENTRANCE}')", timeout=4000)
        assert tab.evaluate(STILL)
        # Once it has finished, a later launch stage doesn't repeat it.
        tab.evaluate("window.finished = logoEntrances; AtelierLogoEntranceUI.holdStartup(); AtelierLogoEntranceUI.startupDone()")
        assert tab.evaluate('logoEntrances === finished') and tab.evaluate(STILL)
        # Page teardown leaves the still mark.
        tab.evaluate("AtelierLogoEntranceUI.destroy(); window.dispatchEvent(new Event('pagehide'))")
        assert tab.evaluate(STILL)
        assert not errors, errors
        checks.append('The launch stage goes before the entrance, which then plays once; a finished entrance never repeats and teardown leaves the still mark')
    finally:
        tab.close()

    for mode in ('hidden', 'hidden-while-held', 'reduced', 'calm', 'missing-glyph', 'mark-error'):
        quiet = context.new_page()
        quiet.add_init_script(INSTRUMENT)
        if mode == 'hidden':
            quiet.add_init_script("Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});")
        elif mode == 'reduced':
            quiet.emulate_media(reduced_motion='reduce')
        elif mode == 'missing-glyph':
            quiet.route('**/static/motion/assembly/glyph.js', lambda route: route.fulfill(body='', content_type='text/javascript'))
        elif mode == 'mark-error':
            quiet.route('**/static/brand/atelier-mark.svg', lambda route: route.abort('failed'))
        try:
            if mode == 'calm':
                quiet.goto(url)
                quiet.wait_for_function('window.AtelierLogoEntranceUI')
                quiet.evaluate("""() => {
                  const c = document.getElementById('settings-motion'); c.value = 'calm'; c.dispatchEvent(new Event('change'));
                }""")
                quiet.reload()
                quiet.wait_for_function('window.AtelierLogoEntranceUI')
                quiet.wait_for_timeout(100)
                assert quiet.evaluate('logoEntrances') == 0, mode
                quiet.evaluate("""() => {
                  const c = document.getElementById('settings-motion'); c.value = 'full'; c.dispatchEvent(new Event('change'));
                }""")
            else:
                quiet.goto(url)
                quiet.wait_for_function('window.AtelierLogoEntranceUI')
                if mode == 'hidden-while-held':
                    quiet.evaluate("""() => {
                      AtelierLogoEntranceUI.holdStartup();
                      Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});
                      document.dispatchEvent(new Event('visibilitychange'));
                      delete document.hidden; document.dispatchEvent(new Event('visibilitychange'));
                      window.heldEntrances = logoEntrances;
                      AtelierLogoEntranceUI.startupDone();
                    }""")
                    assert quiet.evaluate('logoEntrances === heldEntrances'), mode
                else:
                    quiet.wait_for_timeout(100)
                    assert quiet.evaluate('logoEntrances') == 0, mode
                if mode == 'hidden':
                    quiet.evaluate("delete document.hidden; document.dispatchEvent(new Event('visibilitychange')); AtelierLogoEntranceUI.start()")
                    assert quiet.evaluate('logoEntrances') == 0
            if mode == 'reduced':
                quiet.wait_for_function("document.querySelector('.studio-brand').getAttribute('role') === 'img'")
                quiet.locator('.studio-brand').click(force=True)
                assert not quiet.locator('canvas.north-star-replay').is_visible()
            if mode != 'mark-error':
                quiet.wait_for_function(STILL, timeout=4000)
            else:
                assert quiet.evaluate("getComputedStyle(document.querySelector('.studio-brand > img')).visibility") == 'visible', mode
        finally:
            quiet.unroute_all(behavior='ignoreErrors')
            quiet.close()
    checks.append('A hidden window, a launch hidden while held, reduced motion, Calm, a missing glyph and a failed image all leave the still mark, and nothing plays later')
