# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""The Mod tray's empty state: a still glyph, only for a project confirmed empty. API results are fixtures."""

GLYPH = '#sidebar-list .sidebar-empty > .empty-state-glyph'
STILL = """async selector => {
  const svg = document.querySelector(selector + ' svg'), first = svg.innerHTML;
  for (let i = 0; i < 10; i++) {
    await new Promise(resolve => setTimeout(resolve, 50));
    if (svg.innerHTML !== first || svg.getAnimations().length) return false;
  }
  return true;
}"""


def run_empty_assets_motion_checks(page, context, url, report, checks):
    empty_page = context.new_page()
    errors = []
    empty_page.on('pageerror', lambda error: errors.append(str(error)))
    fixture = {'data': [], 'fail': False}
    empty_page.route('**/api/imported', lambda route: route.fulfill(
        status=500 if fixture['fail'] else 200,
        json={'ok': False, 'error': 'Fixture imported read failure'} if fixture['fail'] else fixture['data']))
    glyphs = empty_page.locator(GLYPH)
    try:
        empty_page.goto(url)
        empty_page.wait_for_function('window.AtelierEmptyAssetsUI && window.AtelierEmptyGlyph && window.atelierProject?.()')
        empty_page.wait_for_selector('#grid-area .card')
        empty_page.emulate_media(reduced_motion='no-preference')
        empty_page.evaluate("() => { _applyActiveProject('Empty motion Alpha'); sidebarData={}; renderSidebar(); }")
        assert glyphs.count() == 0
        empty_page.evaluate('loadSidebar()')
        empty_page.wait_for_selector(GLYPH)
        assert glyphs.get_attribute('data-glyph-state') == 'info'
        assert glyphs.get_attribute('data-glyph-tier') == 'inline'
        assert glyphs.get_attribute('aria-hidden') == 'true'
        # Expressive Full mode plays one staggered mini-hop (mesh -> tile -> disc) on initial mount, then settles to 0 animations.
        hop = empty_page.evaluate("""async selector => {
          const host = document.querySelector(selector);
          const waitRaf = () => new Promise(r => requestAnimationFrame(() => r()));
          await waitRaf(); await waitRaf();
          const active = host.getAnimations({subtree: true});
          const seenPieces = active.map(a => a.effect?.target?.dataset?.piece);
          const delays = active.map(a => a.effect?.getTiming?.().delay ?? 0).sort((a, b) => a - b);
          await new Promise(r => setTimeout(r, 600));
          const left = host.getAnimations({subtree: true}).length;
          return {count: active.length, seenPieces, delays, left};
        }""", GLYPH)
        assert hop['count'] == 3 and set(hop['seenPieces']) == {'teal', 'blue', 'disc'}, hop
        assert hop['delays'] == [0, 45, 90] and hop['left'] == 0, hop
        assert empty_page.evaluate(STILL, GLYPH)
        # Calm, Off, and High Contrast stay completely still on mount (no hop).
        for mode_js in (
            "document.getElementById('settings-motion').value='calm'; document.getElementById('settings-motion').dispatchEvent(new Event('change'));",
            "document.getElementById('settings-motion').value='off'; document.getElementById('settings-motion').dispatchEvent(new Event('change'));",
            "document.getElementById('settings-motion').value='full'; document.getElementById('settings-motion').dispatchEvent(new Event('change')); document.documentElement.dataset.palette='contrast';",
        ):
            still_hop = empty_page.evaluate("""async ([js, selector]) => {
              eval(js);
              renderSidebar();
              await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
              const host = document.querySelector(selector);
              return host ? host.getAnimations({subtree: true}).length : -1;
            }""", [mode_js, GLYPH])
            assert still_hop == 0, (mode_js, still_hop)
        empty_page.evaluate("document.documentElement.dataset.palette='studio'; document.getElementById('settings-motion').value='full'; document.getElementById('settings-motion').dispatchEvent(new Event('change')); renderSidebar(); renderSidebar()")
        empty_page.wait_for_timeout(600)
        assert glyphs.count() == 1
        assert empty_page.evaluate(STILL, GLYPH)
        checks.append('A confirmed empty project plays one staggered mini-hop in Full, stays still in Calm/Off/High Contrast, and settles cleanly')

        empty_page.set_viewport_size({'width': 819, 'height': 614})
        # The packaged smoke gate checks the 130px host. Compact screens
        # save vertical room by reducing the still artwork inside it.
        assert glyphs.bounding_box()['width'] == 130
        assert glyphs.bounding_box()['height'] == 32
        assert glyphs.locator('svg').first.bounding_box()['width'] == 65
        first_action = empty_page.locator('.sidebar-empty').get_by_role('button', name='Find an asset')
        assert first_action.count() == 1
        assert first_action.evaluate('b=>b.getBoundingClientRect().bottom<=innerHeight')
        empty_page.screenshot(path=str(report / 'empty-assets-compact.png'), animations='disabled')
        first_action.press('Enter')
        assert empty_page.locator('#search-input').evaluate('el=>el===document.activeElement')
        assert empty_page.evaluate('Object.keys(sidebarData).length') == 0
        empty_page.set_viewport_size({'width': 1400, 'height': 900})
        checks.append('One keyboard action starts an asset search from the empty tray without adding an edit')

        fixture['data'] = [{'token': 'empty-fixture', 'name': 'MI_Fixture', 'game_rel': 'Fixture/MI_Fixture',
                            'file_type': 'material', 'selected': True}]
        empty_page.evaluate('loadSidebar()')
        assert empty_page.locator('#sidebar-list .sb-item').count() == 1
        assert first_action.count() == 0
        assert glyphs.count() == 0
        empty_page.locator('#search-scope').click()
        empty_page.locator('#search-input').fill('unmatched-asset')
        assert empty_page.locator('#tray-hidden-included').inner_text() == '1 included · 0 visible with this search'
        assert empty_page.get_by_role('button', name='Show included edits').is_visible()
        assert not empty_page.locator('#sidebar-list').inner_text().strip()
        assert not empty_page.get_by_role('button', name='Include shown', exact=True).is_visible()
        assert not empty_page.get_by_role('button', name='Exclude shown', exact=True).is_visible()
        assert empty_page.locator('#sidebar-list .empty-state-glyph').count() == 0
        empty_page.locator('#search-input').fill('')
        fixture['data'] = []
        empty_page.evaluate('loadSidebar()')
        assert glyphs.count() == 1
        empty_page.evaluate("_applyActiveProject('Empty motion Beta'); sidebarData={}; renderSidebar()")
        assert glyphs.count() == 0
        empty_page.evaluate('loadSidebar()')
        assert glyphs.count() == 1
        fixture['fail'] = True
        empty_page.evaluate('async()=>{try{await loadSidebar();}catch{} renderSidebar();}')
        assert glyphs.count() == 0
        assert first_action.count() == 0, 'A failed read is not confirmation of an empty tray'
        retry = empty_page.get_by_role('button', name='Retry Mod tray')
        assert retry.is_visible()
        fixture['fail'] = False
        retry.press('Enter')
        empty_page.wait_for_selector(GLYPH)
        assert first_action.evaluate('el=>el===document.activeElement')
        assert glyphs.count() == 1
        checks.append('Only a genuinely empty project gets the glyph; a failed read offers a focused retry, not an empty result')

        empty_page.set_viewport_size({'width': 1400, 'height': 900})
        for theme in ('dark', 'light'):
            empty_page.locator('#settings-theme').select_option(theme, force=True)
            box = glyphs.bounding_box()
            assert box['width'] == 130 and box['height'] == 64
            assert empty_page.locator('.sidebar-empty > svg').is_hidden()
            halo, surface = empty_page.evaluate("""selector => [
              getComputedStyle(document.querySelector(selector)).getPropertyValue('--glyph-halo').trim(),
              getComputedStyle(document.documentElement).getPropertyValue('--bg2').trim()]""", GLYPH)
            assert halo == surface, (theme, halo, surface)
            assert empty_page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            assert empty_page.locator('#install-btn').is_visible()
            assert empty_page.evaluate(STILL, GLYPH)
            empty_page.screenshot(path=str(report / f'empty-assets-{theme}.png'), animations='disabled')
        checks.append("The glyph keeps its size and the tray's halo in both themes, and a theme change doesn't move it")

        empty_page.evaluate("""() => {
          const original = AtelierMotion.glyph;
          AtelierMotion.glyph = {...original, mount() { throw Error('Fixture mount failure'); }};
          renderSidebar();
          AtelierMotion.glyph = original;
          if (document.querySelector('#sidebar-list .empty-state-glyph')) throw Error('Failed mount left a host');
          const fallback = document.querySelector('.sidebar-empty > svg');
          if (!fallback || getComputedStyle(fallback).display === 'none') throw Error('Fallback not restored');
          renderSidebar();
        }""")
        assert glyphs.count() == 1
        empty_page.evaluate('AtelierEmptyAssetsUI.dispose()')
        assert glyphs.count() == 0
        assert empty_page.locator('.sidebar-empty > svg').is_visible()
        assert not errors, errors
        checks.append("The icon comes back when the glyph can't mount or leaves, with no stray host")
    finally:
        empty_page.close()
