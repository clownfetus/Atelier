# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Check the live chrome, with real pointer/keyboard states and no mod writes."""
import json
import os

from playwright.sync_api import expect


# Resolve computed color(srgb ...), rgba and system colours through the same
# sRGB target. Reading a root token misses opacity, state selectors and overrides.
CONTROL = """(el, pseudo) => {
  const ctx = document.createElement('canvas').getContext('2d', {willReadFrequently:true});
  const paint = colour => { ctx.fillStyle = colour; ctx.fillRect(0, 0, 1, 1); };
  const pixel = () => Array.from(ctx.getImageData(0, 0, 1, 1).data).slice(0, 3);
  const luma = colour => colour.map(n => n / 255).map(n => n <= .04045 ? n / 12.92 : ((n + .055) / 1.055) ** 2.4)
    .reduce((sum, n, i) => sum + n * [.2126, .7152, .0722][i], 0);
  const ratio = (a, b) => (Math.max(luma(a), luma(b)) + .05) / (Math.min(luma(a), luma(b)) + .05);
  const s = getComputedStyle(el);
  const ancestors = [];
  for (let parent = el.parentElement; parent; parent = parent.parentElement) ancestors.unshift(parent);
  ancestors.forEach(parent => paint(getComputedStyle(parent).backgroundColor));
  const surface = pixel();
  ctx.globalAlpha = Number(s.opacity);
  paint(s.backgroundColor);
  const bg = pixel();
  if (pseudo) ctx.globalAlpha *= Number(getComputedStyle(el, pseudo).opacity);
  paint(pseudo ? getComputedStyle(el, pseudo).color : s.color);
  const ink = pixel();
  ctx.globalAlpha = 1;
  paint(s.outlineColor);
  const outline = pixel();
  return {bg, ink, ratio:ratio(ink, bg), fill:s.backgroundColor, image:s.backgroundImage, opacity:s.opacity,
    height:el.getBoundingClientRect().height, radius:s.borderTopLeftRadius, outline:s.outlineStyle,
    focus:ratio(outline, surface), active:el.matches(':active'), hover:el.matches(':hover')};
}"""


def check_focus_ring(item):
    """Check the real keyboard outline against the viewport and each scroll container."""
    expect(item).to_be_focused()
    clip = item.evaluate("""el => {
      const style = getComputedStyle(el), r = el.getBoundingClientRect();
      const line = parseFloat(style.outlineWidth);
      // interface-roles.css widens the outline away from native scale.
      const scaled = matchMedia('(min-resolution: 1.01dppx), (max-resolution: .99dppx)').matches;
      if (!el.matches(':focus-visible') || style.outlineStyle !== 'solid' || line !== (scaled ? 3 : 2))
        return 'Missing or wrong-sized outline';
      const ink = document.createElement('canvas').getContext('2d');
      ink.fillStyle = style.outlineColor;
      ink.fillRect(0, 0, 1, 1);
      if (!ink.getImageData(0, 0, 1, 1).data[3]) return 'Transparent outline';
      const edge = Math.max(0, line + parseFloat(style.outlineOffset)) - .5;
      if (r.left < edge || r.right > innerWidth - edge ||
          r.top < edge || r.bottom > innerHeight - edge) return 'Viewport';
      for (let p = el.parentElement; p; p = p.parentElement) {
        const s = getComputedStyle(p), b = p.getBoundingClientRect();
        const left = b.left + p.clientLeft, top = b.top + p.clientTop;
        if ((s.overflowX !== 'visible' && (r.left < left + edge || r.right > left + p.clientWidth - edge))
            || (s.overflowY !== 'visible' && (r.top < top + edge || r.bottom > top + p.clientHeight - edge))) {
          return p.id || p.className || p.tagName;
        }
      }
      return null;
    }""")
    assert clip is None, (item, clip)


def _point(page, target):
    r = target.bounding_box()
    assert r, target
    page.mouse.move(r['x'] + r['width'] / 2, r['y'] + r['height'] / 2)


def _custom_colours(tab, colours):
    # Editing an existing draft should not mutate its chosen swatches.
    for key, value in colours.items():
        tab.locator(f'[data-theme-color="{key}"]').evaluate(
            "(el, value) => { el.value=value; el.dispatchEvent(new Event('input')); }", value)


def _mixed_surfaces(tab, report):
    # Each endpoint has enough contrast with black. Their sRGB mixtures
    # can be *darker* than either endpoint, despite both endpoints passing.
    colours = dict(background='#e5119a', surface='#02b441', foreground='#000000', accent='#99412f')
    _custom_colours(tab, colours)
    scores = tab.evaluate("""() => {
        const style = getComputedStyle(document.documentElement);
        const colour = role => style.getPropertyValue('--' + role).trim();
        const ink = ['text','muted','acc','status-complete-text','status-warning-text','status-error-text'];
        const surfaces = ['surface-canvas','surface-workspace','surface-pane','surface-decision'];
        return surfaces.flatMap(surface => ink.map(role =>
            [surface,role,AtelierColourFit.contrast(colour(surface),colour(role))]));
    }""")
    (report / 'interface-custom.json').write_text(json.dumps(scores, indent=2), encoding='utf-8')
    fails = [row for row in scores if row[2] < 4.5]
    assert not fails, fails
    assert tab.locator('#theme-contrast').evaluate("el => !el.hidden")
    for key, value in colours.items():
        expect(tab.locator(f'[data-theme-color="{key}"]')).to_have_value(value)
    for label in ('#repatch-title', '#repatch-batch-hint', '#repatch-folder-destination'):
        pair = tab.locator(label).evaluate(CONTROL)
        assert pair['ratio'] >= 4.5, (label, pair)


def _palette_matrix(tab, report):
    root = tab.locator('html')
    tab.emulate_media(reduced_motion='reduce')
    tab.evaluate("openRepatcher({repairFolder:true})")
    trigger = tab.locator('#repatch-batch')
    expect(trigger).to_be_enabled()
    expect(trigger).to_be_in_viewport()
    choices = tab.locator('[data-theme-preset]:not([data-saved-palette])').evaluate_all(
        'buttons => buttons.map(b => b.dataset.themePreset)')
    assert set(choices) == {'studio', 'darcula', 'repak', 'contrast', 'blueprint', 'comic', 'atmospheric', 'custom'}
    measurements = {}
    for mode in ('dark', 'light'):
        tab.locator('#settings-theme').select_option(mode, force=True)
        for palette in choices:
            tab.locator(f'[data-theme-preset="{palette}"]').dispatch_event('click')
            expect(root).to_have_attribute('data-palette', palette)
            if palette == 'custom':
                _custom_colours(tab, dict(background='#727272', surface='#f9e5ef',
                                          foreground='#777777', accent='#d51212'))
            _point(tab, tab.locator('#repatch-title'))
            trigger.focus()
            rest = trigger.evaluate(CONTROL)
            _point(tab, trigger)
            hover = trigger.evaluate(CONTROL)
            tab.mouse.down()
            try:
                pressed = trigger.evaluate(CONTROL)
            finally:
                # Release away from the button; never start even a simulated folder check.
                _point(tab, tab.locator('#repatch-title'))
                tab.mouse.up()
            assert not rest['hover'] and hover['hover'] and pressed['active']
            measurements[f'{mode}-{palette}'] = {
                'rest': rest, 'hover': hover, 'pressed': pressed,
                'disabled': tab.locator('#repatch-fix-folder').evaluate(CONTROL),
                'selected': tab.locator(f'[data-theme-preset="{palette}"]').evaluate(CONTROL),
            }
    _mixed_surfaces(tab, report)
    (report / 'interface-pairs.json').write_text(json.dumps(measurements, indent=2), encoding='utf-8')
    low_contrast = [(name, state, round(value['ratio'], 3)) for name, row in measurements.items()
                    for state, value in row.items() if value['ratio'] < 4.5]
    assert not low_contrast, low_contrast
    for name, row in measurements.items():
        assert row['rest']['image'] == row['hover']['image'] == row['pressed']['image'] == 'none'
        assert len({tuple(row[key]['bg']) for key in ('rest', 'hover', 'pressed')}) == 3, (name, row)


def _focused(tab, selector, *, ring=None):
    item = tab.locator(selector)
    expect(item).to_be_focused()
    expect(item).to_be_in_viewport(ratio=.9)
    style = tab.locator(ring or selector).evaluate("""el => {
      const css = getComputedStyle(el);
      const pulses = [el, el.parentElement].flatMap(node =>
        ['::before', '::after'].map(pseudo => getComputedStyle(node, pseudo).animationName));
      return {style:css.outlineStyle, width:parseFloat(css.outlineWidth), pulses};
    }""")
    assert style['style'] == 'solid' and style['width'] >= 2, (selector, style)
    assert 'ai-invocation-pulse' not in style['pulses'], (selector, style)


def _orientation(tab, report):
    # Don't write data-motion-mode directly: exercise the production policy
    # (including OS changes while a surface is open) and its event subscribers.
    root = tab.locator('html')
    picker = tab.locator('#settings-motion')
    for preference in ('full', 'calm', 'off'):
        picker.select_option(preference, force=True)
        expect(root).to_have_attribute('data-motion-mode', preference)
        tab.keyboard.press('Control+f')
        _focused(tab, '#search-input', ring='#searchbar')
        tab.keyboard.press('Control+k')
        _focused(tab, '#cmd-input')
        expect(tab.get_by_role('dialog', name='Command palette')).to_have_count(1)
        tab.keyboard.press('Escape')
        _focused(tab, '#search-input', ring='#searchbar')
        # Exhaust the real dialog keyboard path, with no export or other mutation.
        tab.evaluate("""() => { window.answer = AtelierDialog.confirm({
            title:'Replace the selected copy?', body:'The saved copy would change.',
            confirmLabel:'Replace copy', tone:'danger'}); }""")
        _focused(tab, '#atelier-confirm-cancel')
        tab.keyboard.press('Tab')
        _focused(tab, '#atelier-confirm-ok')
        accept = tab.locator('#atelier-confirm-ok')
        accept.hover()
        danger = accept.evaluate(CONTROL)
        assert danger['ratio'] >= 4.5 and danger['radius'] == '4px', danger
        assert accept.evaluate("el => getComputedStyle(el, '::after').animationName") == 'none'
        tab.keyboard.press('Escape')
        assert tab.evaluate('answer') is False
        _focused(tab, '#search-input', ring='#searchbar')
    picker.select_option('full', force=True)
    tab.keyboard.press('Control+k')
    for condition in ('reduced_motion', 'forced_colors'):
        tab.emulate_media(**{condition: 'reduce' if condition == 'reduced_motion' else 'active'})
        # A busy renderer may read the policy before the browser dispatches
        # the media change. It must see the cut without consuming the event.
        assert tab.evaluate('AtelierMotionPolicy.query().matches')
        expect(root).to_have_attribute('data-motion-mode', 'off')
        _focused(tab, '#cmd-input')
        assert tab.evaluate("""() => AtelierMotionPolicy.query().matches &&
            !AtelierMotionPolicy.allows(1) && localStorage.getItem('atelier.motion') === 'full'""")
        assert tab.locator('.cmd-modal').evaluate('el => getComputedStyle(el).backdropFilter') == 'none'
        if condition == 'forced_colors':
            tab.screenshot(path=str(report / 'interface-keyboard-forced.png'))
        tab.emulate_media(reduced_motion='no-preference', forced_colors='none')
        assert tab.evaluate("AtelierMotionPolicy.mode()==='full'")
        expect(root).to_have_attribute('data-motion-mode', 'full')
    tab.keyboard.press('Escape')
    _focused(tab, '#search-input', ring='#searchbar')


def _tooltip_names(tab):
    # A visual tooltip is not a second spoken label. A different description
    # still belongs in the accessibility tree, alongside an existing hint.
    tab.keyboard.press('Tab')
    tab.locator('#menu-btn').press('Enter')
    tab.locator('#ctx-menu button', has_text='Settings').press('Enter')
    close = tab.locator('#setup-close')
    close.focus()
    bubble = tab.locator('#atelier-tooltip')
    expect(bubble).to_be_visible()
    expect(close).to_have_accessible_name('Close settings')
    expect(close).to_have_accessible_description('')
    tab.keyboard.press('Escape')
    expect(close).to_be_focused()
    expect(bubble).to_be_hidden()
    help_link = tab.locator('.setup-help-btn')
    help_link.evaluate("""el => {
      el.setAttribute('aria-label','Open the guide');
      el.setAttribute('aria-describedby','workspace-finish-help');
    }""")
    help_link.focus()
    expect(bubble).to_be_visible()
    expect(help_link).to_have_attribute('aria-describedby','workspace-finish-help atelier-tooltip')
    expect(help_link).to_have_accessible_name('Open the guide')
    tab.keyboard.press('Escape')
    expect(help_link).to_have_attribute('aria-describedby','workspace-finish-help')
    help_link.evaluate("el => { el.removeAttribute('aria-label'); el.removeAttribute('aria-describedby') }")
    tab.keyboard.press('Escape')
    expect(tab.locator('#setup-dialog')).to_be_hidden()


def _task_panes(tab):
    """Visit the real dynamic titles as well as the two static headings."""
    tab.locator('#job-activity').press('Enter')
    check_title(tab, '#job-title')
    expect(tab.locator('#job-close')).to_be_in_viewport(ratio=.9)
    tab.keyboard.press('Escape')
    expect(tab.locator('#job-title')).not_to_be_visible()

    # An empty catalogue makes the Audio heading a test of the no-data
    # path too. Isolate sheet refresh and do not read any local game files.
    tab.route('**/api/audio/catalog', lambda route: route.fulfill(json={
        'ok': True, 'banks': [], 'streams': [], 'tools': {},
    }))
    tab.route('**/api/audio/labels/sheet', lambda route: route.fulfill(json={
        'ok': True, 'labels': 0, 'cached': True,
    }))
    tab.keyboard.press('Control+k')
    tab.locator('#cmd-input').fill('Audio & Voice Studio')
    tab.keyboard.press('Enter')
    check_title(tab, '#as-title')
    expect(tab.locator('#as-close-btn')).to_be_in_viewport(ratio=.9)
    # Audio opens in the Browse search field. Escape closes the active tool
    # and returns focus to its rail button before it closes the studio.
    browse = tab.locator('#audio-studio-dialog .viewer-rail [data-tool="browse"]')
    expect(tab.locator('#as-search-input')).to_be_focused()
    expect(browse).to_have_attribute('aria-expanded', 'true')
    tab.keyboard.press('Escape')
    expect(tab.locator('#as-controls')).to_be_hidden()
    expect(browse).to_have_attribute('aria-expanded', 'false')
    expect(browse).to_be_focused()
    tab.keyboard.press('Escape')
    expect(tab.locator('#as-title')).not_to_be_visible()

    # Open the same review an included tray row would request. No action
    # is confirmed. The isolated page gets its previous selection back.
    tab.evaluate("""async () => {
        const savedTray=sidebarData;
        try {
            sidebarData = {item: {name:'Fixture texture', selected:true, file_type:'texture',
                game_rel:'Characters/Fixture/Textures/Costume/Skin/Materials/Colour/T_Example_Body_D'}};
            await doInstallMod();
        } finally { sidebarData=savedTray; }
    }""")
    check_title(tab, '#export-review-title')
    expect(tab.locator('#export-review-confirm')).to_be_in_viewport(ratio=.9)
    tab.keyboard.press('Escape')
    expect(tab.locator('#export-review-title')).not_to_be_visible()


def _command_caption(tab):
    # Both lines identify which edited asset will open. Muted ink fitted
    # for the surrounding panel is not a valid pair for the active row.
    tab.keyboard.press('Escape')
    expect(tab.locator('#repatch-overlay')).to_be_hidden()
    tab.evaluate("""() => {
        window.savedCommandsTray = sidebarData;
        sidebarData = {item: {name:'Fixture violet', selected:true, file_type:'material',
            game_rel:'Characters/Fixture/Materials/MI_Violet'}};
    }""")
    try:
        tab.keyboard.press('Control+k')
        tab.locator('#cmd-input').fill('Fixture violet')
        for selector in ('.cmd-item-label', '.cmd-item-sub'):
            label = tab.locator('.cmd-item.is-active ' + selector)
            expect(label).to_be_in_viewport(ratio=.9)
            pair = label.evaluate(CONTROL)
            assert pair['ratio'] >= 4.5, (selector, pair)
        tab.keyboard.press('Escape')
    finally:
        tab.evaluate('sidebarData=window.savedCommandsTray;delete window.savedCommandsTray;')


def _sizing(tab, report):
    tab.emulate_media(reduced_motion='reduce')
    # Preserve a complete matching command at the smallest existing
    # appearance-smoke viewport. Group headings must not own that last row.
    tab.set_viewport_size({'width': 429, 'height': 225})
    tab.keyboard.press('Control+k')
    tab.locator('#cmd-input').fill('audio')
    expect(tab.locator('.cmd-item.is-active .cmd-item-label')).to_be_in_viewport(ratio=1)
    tab.keyboard.press('Escape')
    for width, height, density in ((1440, 900, 'comfortable'), (900, 600, 'comfortable'),
                                   (1024, 768, 'compact'), (819, 614, 'compact')):
        tab.set_viewport_size({'width':width, 'height':height})
        tab.locator('#settings-density').select_option(density, force=True)
        # This is the layout viewport available at 1024x768 / 1.25, not native zoom.
        tab.keyboard.press('Control+f')
        _focused(tab, '#search-input', ring='#searchbar')
        tab.locator('#menu-btn').press('Enter')
        menu = tab.locator('#ctx-menu')
        expect(menu).to_be_visible()
        assert menu.evaluate('el => getComputedStyle(el).backdropFilter') == 'none'
        menu.get_by_role('button', name='Settings', exact=False).first.press('Enter')
        expect(tab.locator('#setup-dialog')).to_be_visible()
        expect(tab.locator('#setup-close')).to_have_accessible_name('Close settings')
        check_title(tab, '#setup-dialog .setup-head h2')
        tab.keyboard.press('Escape')
        expect(tab.locator('#setup-dialog')).not_to_be_visible()
        if width in (1024, 819):
            _task_panes(tab)
        tab.evaluate('openRepatcher({repairFolder:true})')
        check_title(tab, '#repatch-title')
        trigger = tab.locator('#repatch-batch')
        expect(trigger).to_be_in_viewport(ratio=.95)
        expect(tab.locator('#repatch-close')).to_be_in_viewport(ratio=.95)
        state = trigger.evaluate(CONTROL)
        assert state['height'] >= (36 if density == 'comfortable' else 32), (width, state)
        assert state['radius'] == '12px'
        assert tab.locator('.repatch-modal').evaluate("""el => {
          const s=getComputedStyle(el);
          return s.backdropFilter==='none' && s.backgroundColor.startsWith('rgb(')
            && getComputedStyle(el.parentElement).backdropFilter==='none';
        }""")
        tab.screenshot(path=str(report / f'interface-repatch-{width}.png'))
        tab.keyboard.press('Escape')
        expect(tab.locator('#repatch-overlay')).not_to_have_class('overlay active')


def check_title(tab, selector):
    title = tab.locator(selector)
    expect(title).to_be_visible()
    expect(title).to_have_css('font-size', '20px')
    expect(title).to_have_css('line-height', '28px')
    expect(title).to_be_in_viewport(ratio=.9)


def _artwork_pixels(tab, report):
    # On this screen the caption is *outside* the portrait. A theme wash over
    # its lower edge would alter the asset without protecting any text.
    from io import BytesIO
    from PIL import Image
    from app_colour_identity_checks import nav, png

    tab.set_viewport_size({'width': 1440, 'height': 900})
    tab.emulate_media(reduced_motion='no-preference')
    expect(tab.locator('html')).to_have_attribute('data-motion-mode', 'full')
    tab.route('**/api/browse?*', lambda route: route.fulfill(json=[
        dict(type='folder', name=name, label=name, rel_path=f'Characters/{sid}', count=2,
             thumbnail=f'/api/catalogue/thumbnail/{sid}')
        for name, sid in [('Colour fixture', '1046101'), ('Missing portrait', '1046102')]
    ]))
    tab.route('**/api/catalogue/thumbnail/1046101',
              lambda route: route.fulfill(body=png('#247be0', size=(160, 200), costume=True),
                                          content_type='image/png'))
    tab.route('**/api/catalogue/thumbnail/1046102', lambda route: route.fulfill(status=404))
    nav(tab, 'Characters')
    card = tab.locator('.artwork-card', has_text='Colour fixture')
    expect(card.locator('img.hero-portrait.loaded')).to_be_attached()
    missing = tab.locator('.artwork-card', has_text='Missing portrait')
    expect(missing.locator('svg')).to_be_visible()
    expect(missing.locator('.card-name')).to_be_visible()
    # Sample the same exposed stripe between the two overlay controls.
    # Read the rendered thumbnail, not its unmodified src.
    for mode, palette in [('dark', 'atmospheric'), ('light', 'contrast'), ('light', 'custom')]:
        tab.locator('#settings-theme').select_option(mode, force=True)
        tab.locator(f'[data-theme-preset="{palette}"]').dispatch_event('click')
        card.hover()
        frame = card.locator('.card-thumb').screenshot(animations='disabled',
            path=str(report / f'interface-art-{mode}-{palette}.png'))
        image = Image.open(BytesIO(frame)).convert('RGB')
        samples = [image.getpixel((image.width * 3 // 5, int(image.height * h))) for h in (.1, .55, .85, .94)]
        assert all(rgb == (36, 123, 224) for rgb in samples), (mode, palette, samples)
    tab.emulate_media(reduced_motion='reduce')


def run_interface_role_checks(context, url, report, checks):
    tab = context.new_page()
    tab.set_default_timeout(7500)
    failures = []
    tab.on('pageerror', lambda error: failures.append(str(error)))
    try:
        tab.goto(url)
        tab.wait_for_selector('#grid-area .card')
        saved = tab.evaluate("""() => Object.fromEntries(['theme','appearance','workspaceFinish','motion','density']
            .map(key => ['atelier.' + key, localStorage.getItem('atelier.' + key)]))""")
        _orientation(tab, report)
        checks.append('Search, Commands and a safe Cancel path keep one static focus mark through Full, Calm, Off and system overrides')
        _tooltip_names(tab)
        checks.append('One accessible name per Settings icon; distinct tooltip details preserve existing descriptions')
        _sizing(tab, report)
        checks.append('Settings, Activity, Audio, Review and Repatch share 20/28 titles; desktop actions fit through 819x614 CSS pixels')
        _artwork_pixels(tab, report)
        checks.append('Library portraits preserve fixture pixels on hover across themes; missing art keeps the name and icon')
        _palette_matrix(tab, report)
        checks.append('Repatch uses legible, distinct live fills at rest, hover and press across seven palettes and Custom in both modes')
        checks.append('Conflicting Custom hues keep saved swatches and fit text, hints, actions and three status inks on four surfaces')
        _command_caption(tab)
        checks.append('Selected command and its exact asset path retain readable ink on a Custom highlight')
        assert not failures, failures
    finally:
        if 'saved' in locals() and not tab.is_closed():
            tab.evaluate("""saved => {
                for (const [key, value] of Object.entries(saved)) {
                  if (value == null) localStorage.removeItem(key); else localStorage.setItem(key, value);
                }
            }""", saved)
        tab.close()
    if os.environ.get('ATELIER_TRACE_INTERFACE') == '1':
        from interface_surface_probe import measure_surfaces
        measure_surfaces(context, url, report, CONTROL)
        checks.append('Captured matched opaque and former glass command surfaces over a busy portrait fixture')


def run_native_role_checks(page, report, checks):
    """Use the existing hidden WebView2. No capture, second view or game access."""
    page.keyboard.press('Control+f')
    _focused(page, '#search-input', ring='#searchbar')
    page.keyboard.press('Control+k')
    _focused(page, '#cmd-input')
    page.keyboard.press('Escape')
    _focused(page, '#search-input', ring='#searchbar')
    page.locator('#menu-btn').press('Enter')
    page.locator('#ctx-menu button', has_text='Settings').press('Enter')
    check_title(page, '#setup-dialog .setup-head h2')
    page.keyboard.press('Escape')
    expect(page.locator('#setup-dialog')).not_to_be_visible()
    _task_panes(page)
    _palette_matrix(page, report)
    check_title(page, '#repatch-title')
    page.keyboard.press('Escape')
    checks.append('Hidden WebView2: Search and Commands return focus; five titles use 20/28; 16 Repatch palette/mode combinations pass live state contrast')
