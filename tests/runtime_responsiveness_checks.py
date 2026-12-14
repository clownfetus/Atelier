"""Library regressions in browser_smoke's real source UI, with controlled project data."""
from playwright.sync_api import expect

from tray_motion_checks import tray_fixture


def latest_search(context, url, checks):
    with tray_fixture(context, url) as (page, _, writes):
        page.evaluate("""() => {
          const original = window.atelierFetch;
          window.queries = [];
          window.waitStates = [];
          window.atelierFetch = async (path, ...args) => {
            if (!path.startsWith('/api/search?')) return original(path, ...args);
            const q = new URL(path, location.origin).searchParams.get('q');
            queries.push(q);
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
            return Response.json({assets, totals:{assets:assets.length}});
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
        checks.append('Back and Forward preserve selection and do not touch tray or dock rows, announce edits '
                      'or set root direction with 0, 50 and 394 edits')


def run_runtime_responsiveness_checks(context, url, checks):
    route_ownership(context, url, checks)
    latest_search(context, url, checks)
    interrupted_surfaces(context, url, checks)
