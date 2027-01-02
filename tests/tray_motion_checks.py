# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Regression checks for the live Mod tray, with an isolated imported-asset list."""
from contextlib import contextmanager
from playwright.sync_api import expect


@contextmanager
def tray_fixture(context, url, *, excluded=(), defer_viewport=False):
    tab = context.new_page()
    errors, writes = [], []
    tab.on('pageerror', lambda e: errors.append(str(e)))
    items = [
        {'token': 'a', 'game_rel': 'Characters/1029/1029001/MI_Body', 'name': 'MI_Body',
         'file_type': 'material', 'char_id': '1029', 'char_name': 'Hero A', 'selected': True},
        {'token': 'b', 'game_rel': 'Characters/1035/1035001/SK_Body', 'name': 'SK_Body',
         'file_type': 'mesh', 'char_id': '1035', 'char_name': 'Hero B', 'selected': True},
        {'token': 'c', 'game_rel': 'Characters/1035/1035001/MI_Trim', 'name': 'MI_Trim',
         'file_type': 'material', 'char_id': '1035', 'char_name': 'Hero B', 'selected': True},
    ]
    for item in items:
        item['selected'] = item['token'] not in excluded
    tab.route('**/api/imported', lambda route: route.fulfill(json=items))

    def save_selection(route):
        writes.append(route.request.post_data_json)
        route.fulfill(json={'ok': True})

    tab.route('**/api/project/asset_selection', save_selection)
    tab.set_viewport_size({'width': 1024, 'height': 768})
    tab.emulate_media(reduced_motion='no-preference')
    saved = None
    try:
        if defer_viewport:
            # A cold module can delay DOMContentLoaded past the initial tray render.
            pending = []
            tab.route('**/static/viewport.js', lambda route: pending.append(route), times=1)
            tab.goto(url, wait_until='commit')
            tab.wait_for_function("""document.readyState === 'interactive' &&
                document.querySelectorAll('#sidebar-list .sb-item').length === 3""")
            pending[0].continue_()
            tab.wait_for_load_state()
        else:
            tab.goto(url)
        saved = tab.evaluate("""() => Object.fromEntries(['motion', 'density', 'theme', 'appearance']
            .map(key => ['atelier.' + key, localStorage.getItem('atelier.' + key)]))""")
        tab.wait_for_function("document.querySelectorAll('#sidebar-list .sb-item').length===3 && !document.querySelector('.overlay.active')")
        tab.locator('#settings-motion').select_option('full', force=True)
        yield tab, items, writes
        assert not errors, errors
    finally:
        if saved is not None:
            tab.evaluate("""saved => {
              for (const [key, value] of Object.entries(saved)) {
                if (value === null) localStorage.removeItem(key); else localStorage.setItem(key, value);
              }
            }""", saved)
        tab.close()


def run_filter_checks(context, url, report, checks):
    with tray_fixture(context, url) as (tab, _, writes):
        search = tab.locator('#search-input')
        rows = tab.locator('#sidebar-list .sb-item')
        hidden = tab.locator('#tray-hidden-included')
        controls = tab.locator('#tray-controls-toggle')
        tab.locator('#search-scope').click()
        search.fill('Body')
        expect(rows).to_have_count(2)
        controls.click()
        tab.locator('.tray-type-pill[data-type=material]').click()
        expect(rows).to_have_count(1)
        expect(hidden).to_have_text('3 included · 2 hidden by both filters')
        tab.locator('.tray-type-pill[data-type=all]').click()
        search.fill('')
        expect(rows).to_have_count(3)
        controls.click()
        tab.get_by_role('button', name='Hero A', exact=True).click()
        expect(rows).to_have_count(1)
        expect(hidden).to_have_text('3 included · 2 hidden by tray filters')
        tab.locator('#tray-search').fill('Trim')
        expect(rows).to_have_count(0)
        expect(hidden).to_have_text('3 included · 0 visible with tray filters')
        expect(controls).to_have_attribute('aria-expanded', 'false')
        assert hidden.evaluate("""el => {
          const row = el.closest('#tray-visibility');
          return row.nextElementSibling?.id === 'sidebar-footer' && !row.closest('.mod-tray-body');
        }""")
        expect(hidden).to_be_in_viewport(ratio=1)
        toggle = tab.get_by_role('button', name='Show all tray assets')
        toggle.focus()
        tab.keyboard.press('Enter')
        expect(rows).to_have_count(3)
        expect(tab.get_by_role('button', name='Return to filtered tray')).to_be_focused()
        tab.keyboard.press('Enter')
        expect(rows).to_have_count(0)
        expect(toggle).to_be_focused()
        assert not writes and tab.evaluate('Object.values(sidebarData).every(i=>i.selected)')
        for theme in ('dark', 'light'):
            tab.locator('#settings-theme').select_option(theme, force=True)
            expect(hidden).to_be_in_viewport(ratio=1)
            tab.locator('#sidebar').screenshot(path=str(report / f'tray-filtered-{theme}.png'), animations='disabled')
        tab.set_viewport_size({'width': 820, 'height': 420})
        expect(tab.locator('#install-btn')).to_be_in_viewport(ratio=1)
        expect(toggle).to_be_in_viewport(ratio=1)
        expect(hidden).to_be_in_viewport(ratio=1)
        controls.click()
        expect(controls).to_have_attribute('aria-expanded', 'true')
        tab.emulate_media(forced_colors='active')
        expect(toggle).to_be_in_viewport(ratio=1)
        expect(hidden).to_be_in_viewport(ratio=1)
        expect(tab.locator('#install-btn')).to_be_in_viewport(ratio=1)
        checks.append('Library, type, hero and tray filters report every hidden inclusion; keyboard Show all preserves selection and the tray filters')


def run_composition_checks(context, url, report, checks):
    with tray_fixture(context, url) as (tab, _, _):
        tab.locator('#tray-controls-toggle').click()
        result = tab.evaluate("""async () => {
          const host=document.getElementById('tray-composition');
          const segment=()=>host.querySelector('.mod-comp-seg[data-piece="material"]');
          const before=segment(), width=before.getBoundingClientRect().width;
          document.querySelector('#sidebar-list [data-token="c"] .sb-check').click();
          const after=segment(), same=after===before, summary=host.getAttribute('aria-label');
          const totals = document.getElementById('sel-count');
          const immediate = totals.textContent.trim() === '2 of 3 included' && !totals.querySelector('.rolling-change');
          const animations=after.getAnimations();
          const frames=animations.map(anim=>anim.effect.getKeyframes());
          renderSidebar();
          const repeated=segment()===after && after.getAnimations()[0]===animations[0];
          await Promise.allSettled(animations.map(anim=>anim.finished));
          const settled=segment().getBoundingClientRect().width;
          renderSidebar();
          return {same, summary, width, frames, repeated, settled, immediate, idle:host.getAnimations({subtree:true}).length};
        }""")
        assert result['immediate'] and result['same'] and result['repeated'] and result['width'] > result['settled'], result
        assert '1 mesh' in result['summary'] and '1 material' in result['summary'], result
        assert len(result['frames']) == 1 and result['idle'] == 0, result
        assert all('transform' in frame and 'flexGrow' not in frame for frame in result['frames'][0]), result
        # 2A: Non-audio composition counts stay backward-compatible and catchBounce plays without .north-trace collision.
        compat = tab.evaluate("""async () => {
          const keys = Object.keys(AtelierMotion.countPieces([{file_type:'texture'}, {file_type:'mesh'}, {file_type:'material'}]));
          const row = document.querySelector('#sidebar-list .sb-item');
          const hasCatch = typeof AtelierPolish.catchBounce === 'function';
          let bounced = false;
          if (hasCatch && row) {
            AtelierAIMotion.claimTrayLanding?.(row.dataset.gameRel, 1200);
            AtelierPolish.catchBounce(row);
            bounced = row.getAnimations({subtree:true}).length > 0 && row.querySelectorAll('.north-trace').length === 0;
            row.getAnimations({subtree:true}).forEach(a => a.cancel());
          }
          return {keys, hasCatch, bounced};
        }""")
        assert compat == {'keys': ['texture', 'mesh', 'material', 'vfx', 'other'], 'hasCatch': True, 'bounced': True}, compat
        for density in ('comfortable', 'compact'):
            tab.locator('#settings-density').select_option(density, force=True)
            assert tab.evaluate("""async () => {
              const anchor = document.querySelector('#tray-search');
              const top = () => anchor.getBoundingClientRect().top;
              const start = top();
              const host = document.getElementById('tray-composition');
              for (const [token, pieces] of [['b',1], ['a',0], ['b',1], ['a',2]]) {
                document.querySelector(`#sidebar-list [data-token="${token}"] .sb-check`).click();
                if (top() !== start || host.querySelectorAll('.mod-comp-seg').length !== pieces) return false;
              }
              await Promise.allSettled(host.getAnimations({subtree:true}).map(a => a.finished));
              return top() === start && !host.getAnimations({subtree:true}).length;
            }"""), density
        for mode in ('calm', 'off', 'full'):
            tab.locator('#settings-motion').select_option(mode, force=True)
            if mode == 'full':
                tab.emulate_media(reduced_motion='reduce')
            assert tab.evaluate("""() => {
              document.querySelector('#sidebar-list [data-token="c"] .sb-check').click();
              return !document.getElementById('tray-composition').getAnimations({subtree:true}).length;
            }"""), mode
        checks.append('A real inclusion change updates counts and animates keyed segments once; repeated renders and reduced motion stay still')


def run_arrival_checks(context, url, report, checks):
    with tray_fixture(context, url) as (tab, items, _):
        assert not tab.evaluate("!!document.querySelector('.is-tray-impact, .mod-comp-seg.is-ripple')"), 'Hydration is not an arrival'
        tab.evaluate("""() => {
          window.impacts = [];
          new MutationObserver(records => {
            for (const {target, oldValue} of records) {
              const cue = target.id === 'sidebar-footer' ? 'is-tray-impact' : 'is-ripple';
              if (target.classList.contains(cue) && !oldValue?.includes(cue)) impacts.push(cue);
            }
          }).observe(document.getElementById('sidebar'), {
            subtree:true, attributes:true, attributeFilter:['class'], attributeOldValue:true,
          });
          renderSidebar();
        }""")
        assert not tab.evaluate("!!document.querySelector('.is-tray-impact,.mod-comp-seg.is-ripple')"), 'Reattaching identical rows replayed the arrival ripple'
        tab.locator('#tray-search').fill('Trim')
        expect(tab.locator('#sidebar-list .sb-item')).to_have_count(1)
        tab.locator('#tray-search').fill('')
        expect(tab.locator('#sidebar-list .sb-item')).to_have_count(3)
        tab.evaluate('loadSidebar()')
        # A fresh server token for the same path, and a changed sort, aren't new edits.
        items[0]['token'] = 'fresh'
        items.reverse()
        tab.evaluate('loadSidebar()')
        assert tab.evaluate('impacts') == []
        tab.locator('#tray-controls-toggle').click()
        items.extend([{**items[-1], 'token': t, 'game_rel': f'Characters/1029/1029001/{t}/MI_Body'} for t in ('d', 'e')])
        tab.evaluate('loadSidebar()')
        assert tab.evaluate('impacts') == ['is-ripple'], 'One bulk arrival must give one signal'
        tab.locator('#tray-controls-toggle').click()
        items.extend([{**items[-1], 'token': t, 'game_rel': f'Characters/1029/1029001/{t}/MI_Body'} for t in ('f', 'g')])
        tab.evaluate('loadSidebar()')
        expected = ['is-ripple', 'is-tray-impact']
        assert tab.evaluate('impacts') == expected, 'A batch with filters closed must fall back to the Review edge'
        tab.evaluate("_applyActiveProject('Smoke B'); sidebarData = {}; renderSidebar(); loadSidebar()")
        expect(tab.locator('#sidebar-list .sb-item')).to_have_count(7)
        assert not tab.evaluate("!!document.querySelector('.is-tray-impact, .mod-comp-seg.is-ripple')")
        assert tab.evaluate('impacts') == expected
        for mode in ('calm', 'off'):
            tab.locator('#settings-motion').select_option(mode, force=True)
            items.append({**items[-1], 'token': mode, 'game_rel': f'Characters/1029/1029001/{mode}/MI_Body'})
            tab.evaluate('loadSidebar()')
        tab.locator('#settings-motion').select_option('full', force=True)
        tab.evaluate('loadSidebar()')
        assert tab.evaluate('impacts') == expected, 'Quiet arrivals must not replay on returning to Full'
        checks.append('Only newly arrived project assets, not reattaching, filtering or project hydration, give one tray cue per batch')


def run_row_interruptions(context, url, checks):
    with tray_fixture(context, url) as (tab, items, writes):
        items.extend([{**items[0], 'token': f'row{i}', 'game_rel': f'Fixture/{i}'} for i in range(15)])
        tab.evaluate('loadSidebar()')
        # Pause only the test animation so a natural finish cannot mask missing cancellation.
        def mark():
            tab.evaluate("""async () => {
              await loadSidebar({savedPath:'Characters/1029/1029001/MI_Body'});
              document.querySelector('#sidebar-list .north-trace span')?.getAnimations()[0]?.pause();
            }""")
            expect(tab.locator('#sidebar-list [data-trace=update]')).to_have_count(1)

        mark()
        tab.locator('#sidebar-list').evaluate('list => list.scrollTop = 100')
        expect(tab.locator('.north-trace')).to_have_count(0)
        tab.locator('#sidebar-list').evaluate('list => list.scrollTop = 0')
        mark()
        tab.locator('#tray-search').fill('Trim')
        expect(tab.locator('.north-trace')).to_have_count(0)
        tab.locator('#tray-search').fill('')
        expect(tab.locator('.north-trace')).to_have_count(0)
        mark()
        tab.emulate_media(forced_colors='active')
        expect(tab.locator('.north-trace')).to_have_count(0)
        tab.emulate_media(forced_colors='none')
        tab.locator('[data-theme-preset=contrast]').first.evaluate('button => button.click()')
        assert tab.evaluate('AtelierNorthStar.mode()') == 'off'
        items.append({**items[0], 'token': 'contrast', 'game_rel': 'Fixture/Contrast'})
        assert not tab.evaluate("""async () => {
          await loadSidebar();
          return !!document.querySelector('.north-trace, .is-tray-impact, .mod-comp-seg.is-ripple');
        }"""), 'High contrast must not fall back to another animated cue'
        assert not writes
        checks.append('Scroll, filtering and forced colours retire the row cue, with no animated fallback in high contrast')


def run_single_toggle_checks(context, url, report, checks):
    with tray_fixture(context, url) as (tab, items, writes):
        tab.route('**/api/material_changes?*', lambda route: route.fulfill(json={'ok': True, 'changes': []}))
        for i in range(3, 394):
            items.append({**items[i % 2], 'token': str(i), 'name': f'Edit {i}', 'game_rel': f'Fixture/{i}'})
        tab.evaluate('loadSidebar()')
        tab.wait_for_function("""!document.querySelector('.mod-comp-seg.is-ripple, .is-tray-impact') &&
            !document.getElementById('tray-composition').getAnimations({subtree:true}).length""")
        result = tab.evaluate("""() => {
          const list = document.getElementById('sidebar-list');
          const rows = [...list.querySelectorAll('.sb-item')];
          const checkbox = list.querySelector('[data-token="c"] .sb-check');
          const host = document.getElementById('tray-composition');
          const observed = new MutationObserver(() => {});
          observed.observe(list, {childList:true});
          let signals = 0;
          window.addEventListener('atelier:project-assets', () => signals++);
          checkbox.focus();
          checkbox.click();
          const output = {
            detached:observed.takeRecords().reduce((n, change) => n + change.removedNodes.length, 0),
            stable:rows.every((row, i) => row === list.children[i]) && document.activeElement === checkbox,
            checked:checkbox.getAttribute('aria-checked'),
            dock:document.querySelector('#workspace-dock-list [data-token="c"] .workspace-slot-check').checked,
            signals, moved:host.querySelector('[data-piece="material"]').getAnimations().length,
            replay:!!document.querySelector('.mod-comp-seg.is-ripple, .is-tray-impact'),
          };
          observed.disconnect();
          return output;
        }""")
        # An invisible composition strip should not animate behind the list.
        assert result == dict(detached=0, stable=True, checked='false', dock=False, signals=1, moved=0, replay=False), result
        tab.wait_for_function('_selectionSaves.size === 0')
        assert len(writes) == 1 and writes[0]['deselected'] == [items[2]['game_rel']], writes
        assert sorted(writes[0]['selected']) == sorted(item['game_rel'] for item in items if item['token'] != 'c')
        tab.locator('#tray-search').fill('Trim')
        expect(tab.locator('#sidebar-list .sb-item')).to_have_count(1)
        hidden = tab.locator('#tray-hidden-included')
        expect(hidden).to_have_text('393 included · 393 hidden by tray filters')
        # The workspace can also change inclusion for an asset hidden from the tray.
        tab.evaluate("AtelierModTray.toggleSelected('b')")
        expect(hidden).to_have_text('392 included · 392 hidden by tray filters')
        check = tab.get_by_role('checkbox', name='Include MI_Trim in export')
        check.press('Space')
        expect(check).to_be_checked()
        expect(check).to_be_focused()
        expect(hidden).to_have_text('393 included · 392 hidden by tray filters')
        expect(tab.locator('#sel-count')).to_have_text('393 of 394 included')
        tab.wait_for_function('_selectionSaves.size === 0')
        assert writes[-1]['deselected'] == [items[1]['game_rel']], writes
        assert sorted(writes[-1]['selected']) == sorted(item['game_rel'] for item in items if item['token'] != 'b')
        checks.append('Toggling one of 394 edits keeps every tray row and focus, syncs the dock once and saves the exact excluded paths')


def run_reflow_checks(context, url, report, checks):
    with tray_fixture(context, url) as (tab, _, _):
        result = tab.evaluate("""async () => {
          const list = document.getElementById('sidebar-list');
          list.style.maxHeight = '196px';
          const row = token => list.querySelector('[data-token="' + token + '"]');
          const asset = token => ({token, game_rel:'Fixture/Tray/' + token, name:token, file_type:'texture', selected:true});
          const refresh = async () => { renderSidebar(); await Promise.resolve(); };
          const moves = () => list.getAnimations({subtree:true}).filter(a =>
            a.constructor === Animation && a.effect?.target.matches('.sb-item'));
          const ghosts = () => document.querySelectorAll('.polish-ghost.sb-item').length;
          const still = () => !moves().length && !ghosts();
          const settle = async () => {
            await Promise.allSettled(moves().map(a => a.finished));
            await new Promise(resolve => setTimeout(resolve, 24));
          };
          const generated = Object.fromEntries(Array.from({length: 50}, (_, i) => ['edit'+i, asset('edit'+i)]));
          sidebarData = {...sidebarData, ...generated};
          await refresh(); await settle(); list.scrollTop = 0;
          const focus = row('b').querySelector('.sb-check'); focus.focus({preventScroll:true});
          sidebarData = {arrived:asset('arrived'), ...sidebarData};
          await refresh();
          const addition = {focused:document.activeElement === focus, moves:moves().length,
            transforms:moves().every(a => a.effect.getKeyframes().every(k => 'transform' in k)),
            duration:moves()[0]?.effect.getTiming().duration};
          await settle();

          const anchor = row('edit15'), check = anchor.querySelector('.sb-check');
          anchor.scrollIntoView({block:'start', behavior:'instant'});
          check.focus({preventScroll:true});
          const inTray = () => anchor.getBoundingClientRect().top - list.getBoundingClientRect().top;
          const before = inTray(), oldScroll = list.scrollTop;
          sidebarData = {earlier:asset('earlier'), ...sidebarData};
          await refresh(); await new Promise(requestAnimationFrame); await settle();
          const anchored = {focus:document.activeElement === check, sameRow:row('edit15') === anchor,
            delta:Math.abs(inTray() - before), scrolled:list.scrollTop > oldScroll,
            visible:anchor.getBoundingClientRect().bottom > list.getBoundingClientRect().top,
            calm:still()};

          list.scrollTop = 0;
          delete sidebarData.arrived; delete sidebarData.earlier;
          await refresh();
          const bulk = {moves:moves().length, ghosts:ghosts(), duration:moves()[0]?.effect.getTiming().duration};
          await settle();
          await refresh();
          return {addition, anchored, bulk, repeated:still()};
        }""")
        addition, anchored, bulk = result['addition'], result['anchored'], result['bulk']
        assert addition['focused'] and addition['transforms'] and 1 <= addition['moves'] <= 8, result
        assert addition['duration'] <= 200, result
        # The existing virtualized rows can exchange a 36px intrinsic placeholder for measured text.
        # The same focusable asset must stay visible and within a few px, not jump a row.
        assert all(anchored[k] for k in ('focus', 'sameRow', 'scrolled', 'visible', 'calm')) and anchored['delta'] <= 5, result
        assert bulk['ghosts'] == 0 and 1 <= bulk['moves'] <= 8 and bulk['duration'] <= 200 and result['repeated'], result
        for mode in ('calm', 'off', 'reduced', 'forced'):
            tab.locator('#settings-motion').select_option(mode if mode in ('calm', 'off') else 'full', force=True)
            tab.emulate_media(reduced_motion='reduce' if mode == 'reduced' else 'no-preference',
                              forced_colors='active' if mode == 'forced' else 'none')
            assert tab.evaluate("""async mode => {
              sidebarData = {[mode]:{token:mode, game_rel:'Fixture/'+mode, name:mode, file_type:'texture'}, ...sidebarData};
              renderSidebar(); await Promise.resolve();
              return !document.getElementById('sidebar-list').getAnimations({subtree:true})
                .some(a => a.constructor === Animation && a.effect?.target.matches('.sb-item'));
            }""", mode), mode
        checks.append('Real tray edits settle visible survivors once; an above-fold edit preserves the visible asset and keyboard focus; bulk, still modes and rerenders do not replay')


def run_included_reveal_checks(context, url, report, checks):
    with tray_fixture(context, url, excluded=('b',), defer_viewport=True) as (tab, items, writes):
        tab.locator('#search-scope').click()
        tab.locator('#search-input').fill('Absent')
        status = tab.locator('#tray-hidden-included')
        expect(status).to_have_text('2 included · 0 visible with this search')
        rows = tab.locator('#sidebar-list .sb-item')
        tab.get_by_role('button', name='Show included edits').press('Enter')
        expect(rows).to_have_count(2)
        assert rows.evaluate_all('rows => rows.map(row => row.dataset.token)') == ['a', 'c']
        assert not writes and tab.evaluate('_selectionSaves.size === 0')
        # Unchecking an included row removes it from this temporary view.
        # Keep keyboard focus on the next checkbox, then Show all tray assets.
        rows.first.locator('.sb-check').press('Space')
        expect(rows).to_have_count(1)
        expect(rows.locator('.sb-check')).to_be_focused()
        expect(status).to_have_text('Showing 1 included edit')
        tab.keyboard.press('Space')
        expect(rows).to_have_count(0)
        expect(status).to_have_text('0 included · 0 visible with this search')
        show = tab.get_by_role('button', name='Show all tray assets')
        expect(show).to_be_focused()
        expect(tab.locator('#install-btn')).to_be_disabled()
        tab.keyboard.press('Enter')
        expect(rows).to_have_count(3)
        expect(tab.locator('#search-input')).to_have_value('Absent')
        tab.wait_for_function('_selectionSaves.size === 0')
        assert writes[-1] == {'deselected': [item['game_rel'] for item in items], 'selected': []}, writes
        items.clear()
        tab.evaluate('loadSidebar()')
        expect(tab.locator('#tray-visibility')).to_be_hidden()
        expect(tab.get_by_text('Your Mod tray is empty')).to_be_visible()
        expect(tab.get_by_role('button', name='Find an asset')).to_be_visible()
        checks.append('Show included edits omits exclusions, moves focus after unchecking, and distinguishes no matches from an empty tray')


def run_tray_motion_checks(context, url, report, checks):
    run_filter_checks(context, url, report, checks)
    run_included_reveal_checks(context, url, report, checks)
    run_composition_checks(context, url, report, checks)
    run_arrival_checks(context, url, report, checks)
    run_row_interruptions(context, url, checks)
    run_single_toggle_checks(context, url, report, checks)
    run_reflow_checks(context, url, report, checks)
