# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""The surfaces motion v2 retired stay gone, and what replaced them is plain."""


def run_retired_surfaces_checks(context, url, report, checks):
    tab = context.new_page()
    errors = []
    tab.on('pageerror', lambda error: errors.append(str(error)))
    # Browse can finish before the initial tray load. Wait for the real tray
    # to render a known server response before injecting the animation fixture.
    tab.route('**/api/imported', lambda route: route.fulfill(json=[{
        'token': 'baseline', 'game_rel': 'Fixture/MI_Baseline', 'name': 'Existing material',
        'file_type': 'material', 'selected': True,
    }]))
    try:
        tab.goto(url)
        tab.wait_for_function('window.AtelierPolish && window.AtelierMotion?.glyph && window.atelierProject?.()')
        tab.wait_for_selector('#grid-area .card')
        tab.locator('#sidebar-list .sb-item[data-token="baseline"]').wait_for(state='attached')

        gone = tab.evaluate("""() => {
          const scripts = ['working-panels', 'workflow-surfaces', 'texture-reconstruction'];
          const styles = ['working-panels', 'texture-reconstruction', 'folder-flap'];
          return {
            api: [AtelierMotion.working, AtelierMotion.workflow, AtelierMotion.energy, window.AtelierTextureReconstruction].filter(Boolean).length,
            scripts: scripts.filter(name => document.querySelector(`script[src$="/${name}.js"]`)),
            styles: styles.filter(name => document.querySelector(`link[href$="/${name}.css"]`)),
            lattice: [getComputedStyle(document.documentElement).getPropertyValue('--screen-dot').trim(),
              [...document.styleSheets].flatMap(sheet => { try { return [...sheet.cssRules]; } catch (_) { return []; } }).some(rule => rule.selectorText?.includes('.k-screen'))],
          };
        }""")
        assert gone == {'api': 0, 'scripts': [], 'styles': [], 'lattice': ['', False]}, gone
        checks.append('Working panels, workflow gestures, ink transfers, halftone reconstruction, the folder flap, contextual pigments and the dot lattice no longer load')

        # A confirmed save points at the visible path. Re-saving an excluded edit must keep it excluded.
        arrival = tab.evaluate("""async () => {
          const item = {token:'m', game_rel:'Fixture/MI_Fixture', name:'Material fixture', file_type:'material', selected:true};
          const take = async () => {
            await refreshSidebarEntry(item.game_rel, item.name, '', item);
            const row = document.querySelector('.sb-item[data-token="m"]');
            const traces = row.querySelectorAll('.north-trace');
            const animation = traces[0]?.firstChild.getAnimations()[0];
            const out = {count:traces.length, kind:traces[0]?.dataset.trace,
              duration:animation?.effect.getTiming().duration, checked:row.querySelector('.sb-check').getAttribute('aria-checked'),
              summary:!!document.querySelector('.is-ripple,.is-tray-impact'),
              moving:row.getAnimations({subtree:true}).some(a => a.effect.getKeyframes().some(f =>
                f.height || (f.transform && !a.effect.target.closest('.north-trace'))))};
            animation?.finish();
            await new Promise(requestAnimationFrame);
            out.cleaned = !row.querySelector('.north-trace');
            return out;
          };
          const fresh = await take();
          document.querySelector('.sb-item[data-token="m"] .sb-check').click();
          const again = await take();
          renderSidebar();
          await Promise.resolve();
          return {fresh, again, selected:sidebarData.m.selected,
            added:document.querySelectorAll('.north-trace,.k-workflow-svg,.k-workflow-link,.k-workflow-canvas').length};
        }""")
        assert arrival['added'] == 0 and not arrival['selected'], arrival
        if tab.evaluate("AtelierNorthStar.mode() === 'full'"):
            for key, kind, duration, checked in [('fresh', 'arrival', 520, 'true'), ('again', 'update', 200, 'false')]:
                assert arrival[key] == dict(count=1, kind=kind, duration=duration, checked=checked,
                                            summary=False, moving=False, cleaned=True), arrival
        checks.append('The tray marks one new path or an existing excluded edit without moving the thumbnail, tick or row')

        # 2A: Landing ownership yields .north-trace when a flight claims the arrival, plus canonical audio piece.
        ownership = tab.evaluate("""async () => {
          const prevTheme = document.documentElement.getAttribute('data-theme');
          const readAudio = theme => {
            if (theme === null) document.documentElement.removeAttribute('data-theme');
            else document.documentElement.setAttribute('data-theme', theme);
            const svg = AtelierMotion.microPiece('audio', 16);
            document.body.append(svg);
            const meta = {piece: svg.dataset.piece, colour: getComputedStyle(svg).color};
            svg.remove();
            return meta;
          };
          const audioMeta = readAudio(prevTheme);
          const audioDark = readAudio('dark');
          const audioLight = readAudio('light');
          if (prevTheme === null) document.documentElement.removeAttribute('data-theme');
          else document.documentElement.setAttribute('data-theme', prevTheme);
          const hasClaim = typeof AtelierAIMotion.claimTrayLanding === 'function';
          let tracedWhileClaimed = -1;
          if (hasClaim) {
            AtelierAIMotion.claimTrayLanding('Fixture/MI_Fixture', 1200);
            await refreshSidebarEntry('Fixture/MI_Fixture', 'Material fixture', '', {
              token:'m', game_rel:'Fixture/MI_Fixture', name:'Material fixture', file_type:'material', selected:false,
            });
            tracedWhileClaimed = document.querySelectorAll('.sb-item[data-token="m"] .north-trace').length;
          }
          return {theme: prevTheme, audioMeta, audioDark, audioLight, hasClaim, tracedWhileClaimed};
        }""")
        assert ownership['audioDark'] == {'piece': 'audio', 'colour': 'rgb(170, 152, 232)'}, ownership
        assert ownership['audioLight'] == {'piece': 'audio', 'colour': 'rgb(117, 92, 180)'}, ownership
        expected_audio = ownership['audioLight'] if ownership['theme'] == 'light' else ownership['audioDark']
        assert ownership['audioMeta'] == expected_audio, ownership
        assert ownership['hasClaim'] and ownership['tracedWhileClaimed'] == 0, ownership
        checks.append('Claimed flight landings suppress duplicate .north-trace and audio microPiece uses #AA98E8 (dark) / #755CB4 (light)')

        # A changed texture opens down over the old one, never blending, and leaves nothing behind (P4b.7).
        swap = tab.evaluate("""async () => {
          const pixel = colour => {
            const canvas = document.createElement('canvas'); canvas.width = canvas.height = 8;
            const paint = canvas.getContext('2d'); paint.fillStyle = colour; paint.fillRect(0, 0, 8, 8);
            return canvas.toDataURL();
          };
          const box = document.createElement('div'); box.style.cssText = 'position:fixed;left:0;top:0;width:40px;height:40px;z-index:9999';
          const image = document.createElement('img'); image.dataset.token = 'fixture'; image.src = pixel('#112233');
          box.append(image); document.body.append(box);
          await image.decode();
          AtelierPolish.swapImage(image, pixel('#445566'));
          const during = box.querySelectorAll('.image-swap').length;
          const copy = box.querySelector('.image-swap');
          const carriesData = !!copy && [...copy.attributes].some(attribute => attribute.name.startsWith('data-'));
          await new Promise(resolve => setTimeout(resolve, 40));
          const frames = copy ? copy.getAnimations().flatMap(a => a.effect.getKeyframes()) : [];
          const wipe = frames.length > 0 && frames.every(f => f.opacity === undefined && f.clipPath);
          await new Promise(resolve => setTimeout(resolve, 400));
          const after = box.querySelectorAll('.image-swap').length, source = image.src;
          box.remove();
          return {during, carriesData, after, wipe, swapped: source === pixel('#445566')};
        }""")
        assert swap['swapped'] and swap['after'] == 0 and not swap['carriesData'], swap
        if tab.evaluate('AtelierMotionPolicy.allows(1)'):
            assert swap['wipe'], swap
        checks.append('A changed texture opens down over the old one without blending and leaves no copy of itself behind')

        # The selection count is the number alone, with no bubble beside it.
        bubble = tab.evaluate("getComputedStyle(document.getElementById('sel-count'), '::before').content")
        assert bubble in ('none', 'normal'), bubble
        checks.append('The selection count is the number alone')

        # The edited corner is a plain triangle, with no bubbles cut into it.
        corners = tab.evaluate("""() => ['sb-item', 'card imported'].map(cls => {
          const el = document.createElement('div'); el.className = cls; el.style.position = 'relative'; document.body.append(el);
          const after = getComputedStyle(el, '::after'), result = {mask: after.maskImage || after.webkitMaskImage || 'none', clip: after.clipPath};
          el.remove(); return result;
        })""")
        assert all(c['mask'] == 'none' and c['clip'].startswith('polygon') for c in corners), corners
        checks.append('The edited corner is a plain triangle with no bubbles')

        # The plain folder stands still.
        folder = tab.evaluate("""() => {
          const card = document.createElement('button'); card.className = 'card'; card.type = 'button';
          const icon = renderCardIcon({type: 'folder', iconCls: 'folder-icon'}, card);
          card.append(icon); document.body.append(card);
          const result = {motion: card.dataset.atelierMotion || '', pieces: icon.querySelectorAll('g').length, colour: getComputedStyle(icon).color, tag: icon.tagName.toLowerCase()};
          card.remove();
          return result;
        }""")
        assert folder['motion'] == '' and folder['pieces'] == 0 and folder['tag'] == 'svg' and folder['colour'], folder
        checks.append('The plain folder is a still icon in its category colour')
        assert not errors, errors
    finally:
        tab.close()
