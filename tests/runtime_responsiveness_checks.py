# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Library regressions in browser_smoke's real source UI, with controlled project data."""
from playwright.sync_api import expect

from tray_motion_checks import tray_fixture


def latest_search(context, url, checks):
    with tray_fixture(context, url) as (page, _, writes):
        page.route('**/api/search?*', lambda route: route.fulfill(status=503, body='Search unavailable'))
        page.evaluate("""() => {
          const original = window.atelierFetch;
          window.queries = [];
          window.waitStates = [];
          window.atelierFetch = async (path, ...args) => {
            if (!path.startsWith('/api/search?')) return original(path, ...args);
            const q = new URL(path, location.origin).searchParams.get('q');
            queries.push(q);
            if (q === 'new-error' || (q === 'refresh-error' && queries.filter(v => v === q).length > 1))
              return original(path, ...args);
            // Deliberately ignore abort: only the latest response may publish.
            if (q === 'obsolete') await new Promise(resolve => window.releaseObsolete = resolve);
            const delay = Number(q.split('-').at(-1));
            if (delay) {
              await new Promise(resolve => setTimeout(resolve, delay));
              waitStates.push([document.querySelector('#search-results').offsetHeight,
                document.querySelector('#search-status')?.textContent]);
            }
            const assets = Array.from({length:12}, (_,i) => ({
              name:q + '_' + i, parent:'Fixture', game_rel:'Fixture/' + q + '_' + i, type:'texture',
            }));
            return Response.json({assets, totals:{assets:assets.length}, labels_building:q === 'refresh-error'});
          };
        }""")
        field, panel = page.locator('#search-input'), page.locator('#search-results')
        options = panel.get_by_role('option')
        field.fill('tex')
        expect(options).to_have_count(12)
        outside = page.locator('#btn-back').bounding_box()
        height = panel.evaluate('el => el.offsetHeight')
        for delay in (100, 400, 1000):
            field.press('ArrowDown')
            query = f'mesh-{delay}'
            # Measure the debounce window synchronously, without depending on how
            # many automation round trips the machine manages in 150 ms.
            state = field.evaluate("""(input, q) => {
              const panel = document.querySelector('#search-results');
              const stale = panel.querySelector('.search-active');
              input.value = q;
              input.dispatchEvent(new Event('input', {bubbles:true}));
              for (const key of ['ArrowDown', 'Enter'])
                input.dispatchEvent(new KeyboardEvent('keydown', {key, bubbles:true, cancelable:true}));
              stale.click();
              return [panel.getAttribute('aria-busy'), input.getAttribute('aria-activedescendant'),
                !!panel.querySelector('.search-active, [role=option]'), panel.offsetHeight, input === document.activeElement];
            }""", query)
            assert state == ['true', None, False, height, True], state
            expect(options.first.locator('strong')).to_have_text(query + '_0')
            assert page.evaluate("waitStates.at(-1)") == [height, 'Searching…']
            expect(page.locator('#search-status')).to_contain_text('12 results')
            assert panel.evaluate('el => el.offsetHeight') == height
            assert page.locator('#btn-back').bounding_box() == outside and not writes
        field.fill('obsolete')
        page.wait_for_function("queries.includes('obsolete')")
        field.fill('current')
        expect(options.first.locator('strong')).to_have_text('current_0')
        page.evaluate('releaseObsolete(); new Promise(resolve=>requestAnimationFrame(resolve))')
        expect(options.first.locator('strong')).to_have_text('current_0')
        with page.expect_response(lambda r: '/api/search?' in r.url and r.status == 503):
            field.fill('refresh-error')
            expect(options.first.locator('strong')).to_have_text('refresh-error_0')
            field.press('ArrowDown')
            selected = options.first.get_attribute('id')
        page.evaluate('new Promise(resolve => requestAnimationFrame(resolve))')
        expect(options).to_have_count(12)
        expect(field).to_have_attribute('aria-activedescendant', selected)
        expect(options.first).to_have_attribute('aria-selected', 'true')
        expect(page.locator('#search-status')).to_contain_text('12 results')
        field.fill('new-error')
        retry = 'Search could not load. Press Enter or click to try again.'
        expect(panel).to_have_text(retry)
        expect(options).to_have_count(1)
        expect(options).to_have_attribute('id', 'search-retry')
        expect(options).to_have_attribute('aria-selected', 'false')
        assert field.get_attribute('aria-activedescendant') is None
        assert panel.get_attribute('aria-busy') is None and not panel.evaluate('el => el.style.height')
        expect(page.locator('#search-status')).to_have_text(retry)
        checks.append('A 503 on a label refresh keeps the selected current result; a 503 on a new query '
                      'clears stale options, their selection and the waiting state')
        field.evaluate("""input => {
          input.value = 'dismiss-before-request';
          input.dispatchEvent(new Event('input', {bubbles:true}));
          input.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true, cancelable:true}));
        }""")
        expect(field).to_have_attribute('aria-expanded', 'false')
        field.evaluate("""input => {
          input.value = 'scope-before-request';
          input.dispatchEvent(new Event('input', {bubbles:true}));
          document.querySelector('#search-scope').click();
        }""")
        expect(panel).to_be_hidden()
        assert page.evaluate("!nav.path && !queries.some(q => q.endsWith('before-request'))")
        checks.append('Search holds its footprint at 100/400/1000 ms, drops stale targets during debounce, '
                      'ignores old replies and clears pending keyboard intent on Escape and scope change')


def interrupted_surfaces(context, url, checks):
    with tray_fixture(context, url) as (page, _, _):
        page.route('**/api/mods/installed*', lambda r: r.fulfill(json={'ok': True, 'mods': []}))
        page.route('**/api/search?*', lambda r: r.fulfill(json={'folders': [
            dict(name='Textures', path='Textures')], 'totals': {'folders': 1}}))
        page.locator('#search-input').fill('textures')
        page.locator('#search-results [role=option]').wait_for()
        probes = page.evaluate("""() => {
          const find = id => document.getElementById(id);
          const field = find('search-input'), menu = find('menu-btn'), mods = find('mods-drawer-btn');
          const escape = owner => owner.dispatchEvent(new KeyboardEvent('keydown', {
            key:'Escape', bubbles:true, cancelable:true,
          }));
          const mode = value => dispatchEvent(new StorageEvent('storage', {key:'atelier.motion', newValue:value}));
          const result = [];
          const sample = el => [getComputedStyle(el).clipPath, getComputedStyle(el).translate];
          const hold = (el, fraction) => {
            const owners = el.getAnimations().filter(a => a.effect.getKeyframes()[0].clipPath);
            if (owners.length !== 1) throw Error(el.id + ' has ' + owners.length + ' owners');
            const anim = owners[0];
            anim.pause(); anim.currentTime = anim.effect.getTiming().duration * fraction;
            return sample(el);
          };
          for (const [id, show, close] of [
            ['search-results', () => field.dispatchEvent(new Event('input', {bubbles:true})), () => escape(field)],
            ['ctx-menu', () => menu.click(), () => escape(find('ctx-menu').querySelector('button'))],
            ['mods-drawer-panel', () => mods.click(), () => escape(find('mods-drawer-panel'))],
          ]) {
            if (id !== 'search-results') show();
            const el = find(id);
            for (const fraction of [.25, .5, .75]) {
              // Re-start the real entry from rest, then seek to an exact visual pose.
              AtelierMotion.unfoldStop(el);
              AtelierMotion.unfold(el, el.dataset.unfoldEdge || 'top');
              const open = hold(el, fraction);
              close();
              const closing = sample(el), inert = el.inert;
              const closed = hold(el, fraction);
              show();
              const reopening = sample(el);
              result.push({id, fraction, open, closing, inert, closed, reopening, live:!el.inert});
            }
            close(); mode('off');
            if (el.getAnimations().some(a => a.effect.getKeyframes()[0].clipPath) ||
                !(el.hidden || !el.classList.contains('active') && id === 'ctx-menu')) throw Error('Unsettled ' + id);
            mode('full');
          }
          return result;
        }""")
        for state in probes:
            assert state['inert'] and state['live'], state
            assert state['open'] == state['closing'], state
            assert state['closed'] == state['reopening'], state
        checks.append('Search, menu and Mods retarget from the displayed pose at 25/50/75%, '
                      'close logically at once and settle immediately in Off')


def interrupted_settings(context, url, checks):
    with tray_fixture(context, url) as (page, _, _):
        page.locator('#menu-btn').click()
        page.locator('#ctx-menu').get_by_role('button', name='Settings').click()
        panel = page.locator('#settings-panel')
        expect(panel).to_be_visible()
        probes = panel.evaluate("""el => {
          const tab = id => document.getElementById('settings-tab-' + id).dispatchEvent(
            new MouseEvent('click', {detail:1,bubbles:true}));
          const sample = () => [getComputedStyle(el).clipPath, getComputedStyle(el).translate];
          return [.25,.5,.75].map(fraction => {
            AtelierMotion.unfoldStop(el);
            tab('about');
            const a = el.getAnimations().find(anim => anim.effect.getKeyframes()[0].translate);
            a.pause(); a.currentTime = a.effect.getTiming().duration * fraction;
            const before = sample();
            tab('all');
            return {fraction,before,after:sample()};
          });
        }""")
        for probe in probes:
            assert probe['before'] == probe['after'], probe
        page.keyboard.press('Escape')
        checks.append('Rapid Settings tab changes continue from the current pose at 25/50/75%')


def interrupted_dialogs(context, url, checks):
    with tray_fixture(context, url) as (page, _, writes):
        probes = page.evaluate("""() => {
          const overlay = document.querySelector('#setup-overlay'), dialog = overlay.firstElementChild;
          const opener = document.querySelector('#menu-btn');
          const mode = value => dispatchEvent(new StorageEvent('storage', {key:'atelier.motion', newValue:value}));
          const position = el => parseFloat(getComputedStyle(el).translate.split(' ')[1]) || 0;
          const seek = (el, fraction) => {
            const owners = el.getAnimations().filter(a =>
              a.transitionProperty === 'translate' || a.effect.getKeyframes()[0].translate);
            if (owners.length !== 1) throw Error(el.id + ': ' + owners.length + ' travel owners');
            const a = owners[0];
            a.currentTime = a.effect.getTiming().duration * fraction;
            return position(el);
          };
          const result = [];
          const preview = () => AtelierLibraryTools.previewImage({
            label:'Test', path:'Test/T_01', src:'data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg"/>',
            caption:'Fixture',
          }, opener);
          for (const native of [false,true]) {
            for (const fraction of [.25,.5,.75]) {
              opener.focus();
              const show = native ? preview : () => { overlay.classList.add('active'); dialog.focus(); };
              const close = native ? () => AtelierLibraryTools.closePreview() :
                () => { overlay.classList.remove('active'); opener.focus(); };
              show();
              const target = native ? document.getElementById('library-preview') : dialog;
              const shown = seek(target, fraction);
              close();
              const reversing = position(target);
              const released = document.activeElement === opener &&
                (native ? !target.open : getComputedStyle(overlay).pointerEvents === 'none');
              const closing = seek(target, fraction);
              show();
              const reopening = position(target);
              const focused = target.contains(document.activeElement);
              result.push({native, fraction, shown, reversing, closing, reopening, released, focused});
              mode('off');
              if (position(target) !== 0 || target.getAnimations().length) throw Error('Off kept travel');
              close();
              if (getComputedStyle(native ? target : overlay).display !== 'none') throw Error('Close not immediate');
              mode('full');
            }
          }
          return result;
        }""")
        for probe in probes:
            assert probe['released'] and probe['focused'], probe
            assert abs(probe['shown'] - probe['reversing']) < .02, probe
            assert abs(probe['closing'] - probe['reopening']) < .02, probe
        assert not writes
        checks.append('Overlay and native preview keep the displayed position through 25/50/75% reversals, '
                      'release input on close and settle synchronously in Off')


def route_ownership(context, url, checks):
    with tray_fixture(context, url) as (page, items, writes):
        page.route('**/api/material_changes?*', lambda r: r.fulfill(json={'ok': True, 'changes': []}))
        page.route('**/api/browse?*', lambda r: r.fulfill(json=[
            dict(type='folder', name=name, rel_path=name) for name in ('Textures', 'Materials')]))
        page.evaluate("pushNav({path:'Textures'})")
        page.locator('#grid-area [data-library-path="Materials"]').click()
        page.wait_for_function("_gridRenderedPath === 'Materials'")
        for count in (0, 50, 394):
            items[:] = [dict(token=str(i), name=f'Edit {i}', game_rel=f'Fixture/{i}', file_type='mesh',
                             selected=i % 3 != 0) for i in range(count)]
            page.evaluate('loadSidebar()')
            before = page.evaluate('JSON.stringify(_captureExportReview())')
            watch = page.evaluate_handle("""() => {
              const removed = {tray:0, dock:0, signals:0, root:0}, observers = [];
              for (const [key, id] of [['tray','sidebar-list'], ['dock','workspace-dock-list']]) {
                const observer = new MutationObserver(mutations => {
                  for (const m of mutations) removed[key] += m.removedNodes.length;
                });
                observer.observe(document.getElementById(id), {childList:true});
                observers.push(observer);
              }
              const root = new MutationObserver(changes => removed.root += changes.length);
              root.observe(document.documentElement, {attributes:true, attributeFilter:['data-library-direction']});
              const signal = () => ++removed.signals;
              window.addEventListener('atelier:project-assets', signal);
              return () => {
                observers.forEach(observer => observer.disconnect()); root.disconnect();
                window.removeEventListener('atelier:project-assets', signal);
                return removed;
              };
            }""")
            for direction, folder in (('back', 'Textures'), ('forward', 'Materials')):
                page.locator('#btn-' + direction).click()
                page.wait_for_function('path => _gridRenderedPath === path && _gridStatus === "ready"', arg=folder)
            assert watch.evaluate('finish => finish()') == dict(tray=0, dock=0, signals=0, root=0), count
            assert page.evaluate("AtelierModTray.items().filter(i=>i.selected).map(i=>i.game_rel)") == [
                item['game_rel'] for item in items if item['selected']]
            assert page.evaluate('JSON.stringify(_captureExportReview())') == before
            assert not writes
        # Content visibility must not turn an offscreen edit into a missing
        # keyboard stop or change the scroll extent substantially on reveal.
        tray = page.locator('#sidebar-list')
        end = tray.locator('.sb-item').last
        assert end.evaluate("row => getComputedStyle(row).contentVisibility") == 'auto'
        size = tray.evaluate('list => list.scrollHeight')
        end.locator('.sb-clear').focus()
        page.keyboard.press('Tab')
        expect(end.locator('.sb-check')).to_be_focused()
        expect(end.locator('.sb-check')).to_be_in_viewport(ratio=1)
        assert abs(tray.evaluate('list => list.scrollHeight') - size) < size * .02
        tray.locator('.sb-item').first.locator('.sb-check').focus()
        expect(tray.locator('.sb-item').first.locator('.sb-check')).to_be_in_viewport(ratio=1)
        assert page.evaluate('JSON.stringify(_captureExportReview())') == before
        assert not writes
        checks.append('Back and Forward preserve selection and do not touch tray or dock rows, announce edits '
                      'or set root direction with 0, 50 and 394 edits')


def window_projection(context, url, checks):
    with tray_fixture(context, url) as (page, _, writes):
        png = ('data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8'
               '/x8AAusB9Wl6mXcAAAAASUVORK5CYII=')
        cards = []
        for i in range(250):
            name = ('T_X_Z_' if i < 120 else 'T_X_Y_' if i == 120 else 'T_W_') + str(i).zfill(3)
            cards.append(dict(type='asset', file_type='texture', name=name, rel_path='Test/' + name,
                              game_rel='Test/' + name, thumbnail=png))
        page.route('**/api/browse?*', lambda r: r.fulfill(json=cards))
        page.evaluate("""() => {
          const animate = Element.prototype.animate;
          const seen = new Set();
          window.replays = [];
          Element.prototype.animate = function(...args) {
            if (this.matches('img[data-game-rel]')) {
              if (seen.has(this.dataset.gameRel)) replays.push(this.dataset.gameRel);
              seen.add(this.dataset.gameRel);
            }
            return animate.apply(this, args);
          };
        }""")
        page.evaluate("pushNav({path:'Test'})")
        grid, field = page.locator('#grid-area'), page.locator('#search-input')
        order = page.locator('#library-sort')
        saved = order.input_value()
        order.select_option('recommended')
        page.locator('#search-scope').click()
        assert page.evaluate("""() => {
          const list = document.querySelector('#sidebar-list');
          const observer = new MutationObserver(() => {});
          observer.observe(list, {childList:true});
          const field = document.querySelector('#search-input');
          field.value = 'Hero'; // Still matches all three edits in the tray.
          field.dispatchEvent(new Event('input', {bubbles:true}));
          return !observer.takeRecords().length && list.querySelectorAll('.sb-item').length === 3;
        }"""), 'A Library refinement remounted an unchanged tray projection'
        field.fill('T_X_')
        ready = """() => {
          const cards = [...document.querySelectorAll('#grid-area button.card')];
          return cards.length && cards.every(card => card.querySelector('[data-preview-state=ready]'));
        }"""
        page.wait_for_function(ready)
        original = grid.evaluate_handle("el => [...el.querySelectorAll('button.card')]")
        initial = original.evaluate('nodes => nodes.length')
        assert 0 < initial < 60, initial
        for key, expected in [('z', 120), ('Backspace', 121)]:
            field.press(key)
            expect(page.locator('#library-count')).to_have_text(f'{expected} items of 250')
            page.wait_for_function(ready)
            expect(field).to_be_focused()
            mounted = grid.locator('button.card').count()
            assert mounted == initial, (key, initial, mounted)
            assert original.evaluate('nodes => nodes.every(node => node.isConnected)'), key
        # Move the window rather than scrolling a little within the overscan.
        grid.evaluate('el => el.scrollTop = el.scrollHeight')
        expect(grid.locator('[data-library-path="Test/T_X_Y_120"]')).to_be_in_viewport()
        page.wait_for_function(ready)
        grid.evaluate('el => el.scrollTop = 0')
        first = grid.locator('[data-library-path="Test/T_X_Z_000"]')
        expect(first).to_be_in_viewport()
        page.wait_for_function(ready)
        for direction in ('name-desc', 'name', 'recommended'):
            order.select_option(direction)
            page.wait_for_function(ready)
        field.fill('T_X_Z_009')
        expect(grid.locator('button.card')).to_have_count(1)
        anchor = grid.locator('button.card[data-library-path="Test/T_X_Z_009"]')
        field.fill('T_X_')
        expect(page.locator('#library-count')).to_have_text('121 items of 250')
        page.wait_for_function(ready)
        expect(anchor).to_be_in_viewport(ratio=1)
        expect(field).to_be_focused()
        offset = grid.evaluate('el => el.scrollTop')
        assert offset > 0
        page.locator('#page-workspace').click()
        expect(page.locator('#page-workspace')).to_have_attribute('aria-current', 'page')
        # Give the hidden Library's ResizeObserver a chance to report its zero size.
        page.evaluate('() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))')
        page.locator('#page-library').click()
        expect(page.locator('#page-library')).to_have_attribute('aria-current', 'page')
        expect(field).to_be_focused()
        assert abs(grid.evaluate('el => el.scrollTop') - offset) <= 1
        expect(anchor).to_be_in_viewport(ratio=1)
        page.wait_for_function(ready)
        anchor.focus()
        page.keyboard.press('Home')
        expect(first).to_be_focused()
        expect(first).to_be_in_viewport(ratio=1)
        page.keyboard.press('End')
        last = grid.locator('[data-library-path="Test/T_X_Y_120"]')
        expect(last).to_be_focused()
        page.set_viewport_size({'width': 1400, 'height': 768})
        expect(last).to_be_in_viewport(ratio=1)
        expect(last).to_be_focused()
        page.wait_for_function(ready)
        field.fill('')
        cards[:] = cards[:4] + cards[-1:]
        page.evaluate("pushNav({path:'Small'})")
        expect(grid.locator('button.card')).to_have_count(5)
        retained = first.element_handle()
        field.fill('T_X_Z')
        expect(grid.locator('button.card')).to_have_count(4)
        assert retained.evaluate('node => node.isConnected')
        field.fill('')
        expect(grid.locator('button.card')).to_have_count(5)
        page.wait_for_function(ready)
        order.select_option(saved)
        assert not page.evaluate('replays'), page.evaluate('replays')
        assert not writes
        checks.append('121/120/121 keeps the live viewport and input focus; warm scroll, sort, filter, '
                      'Workspace return and resize do not replay image reveals or lose the focused card')


def bounded_idle_planning(context, url, checks):
    from glyph_fixture import open_glyph_page
    tab, errors = open_glyph_page(context, url, init_script="""
      window.pendingIdle = [];
      window.requestIdleCallback = callback => pendingIdle.push(callback);
    """)
    try:
        result = tab.evaluate("""() => {
          const planner = AtelierMotion.assembly.planner;
          planner.precompute();
          // Synthetic time tests the yield boundary, not machine performance.
          // The browser's idle deadline could otherwise grant almost 50 ms.
          let ticks = 0, checks = 0;
          performance.now = () => ++ticks;
          const deadline = {timeRemaining: () => ++checks < 50 ? 49 : 0};
          pendingIdle.pop()(deadline);
          const first = checks;
          __setMotion('off');
          pendingIdle.pop()(deadline);
          const stopped = checks === first;
          const beforeResume = pendingIdle.length;
          __setMotion('full');
          return {first, stopped, resumed:pendingIdle.length > beforeResume};
        }""")
        assert 0 < result['first'] <= 10 and result['stopped'] and result['resumed'], result
        assert not errors, errors
        checks.append('Background glyph route planning yields even with a large idle budget and pauses on Off')
    finally:
        tab.close()


def run_runtime_responsiveness_checks(context, url, checks):
    route_ownership(context, url, checks)
    latest_search(context, url, checks)
    interrupted_surfaces(context, url, checks)
    interrupted_dialogs(context, url, checks)
    interrupted_settings(context, url, checks)
    window_projection(context, url, checks)
    bounded_idle_planning(context, url, checks)
