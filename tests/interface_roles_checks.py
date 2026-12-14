"""Check the live chrome, with real pointer/keyboard states and no mod writes."""
import json

from playwright.sync_api import expect


# Resolve computed color(srgb ...), rgba and system colours through the same
# sRGB target. Reading a root token misses opacity, state selectors and overrides.
CONTROL = """el => {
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
  paint(s.color);
  const ink = pixel();
  ctx.globalAlpha = 1;
  paint(s.outlineColor);
  const outline = pixel();
  return {bg, ink, ratio:ratio(ink, bg), fill:s.backgroundColor, image:s.backgroundImage, opacity:s.opacity,
    height:el.getBoundingClientRect().height, radius:s.borderTopLeftRadius, outline:s.outlineStyle,
    focus:ratio(outline, surface), active:el.matches(':active'), hover:el.matches(':hover')};
}"""


def _point(page, target):
    r = target.bounding_box()
    assert r, target
    page.mouse.move(r['x'] + r['width'] / 2, r['y'] + r['height'] / 2)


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
                # This changes only the test profile; the swatches must never be rewritten to fitted values.
                for key, value in {'background':'#727272', 'surface':'#f9e5ef',
                                   'foreground':'#777777', 'accent':'#d51212'}.items():
                    tab.locator(f'[data-theme-color="{key}"]').evaluate(
                        "(el, value) => { el.value=value; el.dispatchEvent(new Event('input')); }", value)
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
    (report / 'interface-pairs.json').write_text(json.dumps(measurements, indent=2), encoding='utf-8')
    low_contrast = [(name, state, round(value['ratio'], 3)) for name, row in measurements.items()
                    for state, value in row.items() if value['ratio'] < 4.5]
    assert not low_contrast, low_contrast
    for name, row in measurements.items():
        assert row['rest']['image'] == row['hover']['image'] == row['pressed']['image'] == 'none'
        assert len({tuple(row[key]['bg']) for key in ('rest', 'hover', 'pressed')}) == 3, (name, row)


def run_interface_role_checks(context, url, report, checks):
    tab = context.new_page()
    tab.set_default_timeout(6000)
    try:
        tab.goto(url)
        tab.wait_for_selector('#grid-area .card')
        _palette_matrix(tab, report)
        checks.append('Repatch uses legible, distinct live fills at rest, hover and press across seven palettes and Custom in both modes')
    finally:
        tab.evaluate("""() => {
            for (const key of ['atelier.theme', 'atelier.appearance', 'atelier.workspaceFinish'])
              localStorage.removeItem(key);
        }""")
        tab.close()
