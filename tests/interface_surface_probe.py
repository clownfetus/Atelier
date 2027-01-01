# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Opt-in, fixture-only CDP comparison for the command surface, not a frame-rate gate."""
import json
from statistics import median

from app_colour_identity_checks import nav, png


# Keep the subject, state, layout, script, keyboard sequence and crop constant.
# Only the old dark overlay and panel treatment are restored in the comparator.
GLASS = """
    html.probe-glass #command-overlay { backdrop-filter: blur(5px); }
    html.probe-glass #command-overlay .cmd-modal {
      background: color-mix(in srgb, var(--bg2) 86%, transparent);
      backdrop-filter: blur(20px) saturate(135%);
    }
"""
SETTLE = 'async () => { for (let i=0; i<6; i++) await new Promise(requestAnimationFrame); }'
MOVES = """async () => {
    const times = [], target = document.getElementById('cmd-input');
    for (const key of [...Array(10).fill('ArrowDown'), ...Array(10).fill('ArrowUp')]) {
        times.push(await new Promise(requestAnimationFrame));
        target.dispatchEvent(new KeyboardEvent('keydown', {key,bubbles:true,cancelable:true}));
    }
    times.push(await new Promise(requestAnimationFrame));
    return times.slice(1).map((t,i) => t-times[i]);
}"""


def measure_surfaces(context, url, report, control):
    tab = context.new_page()
    try:
        tab.emulate_media(reduced_motion='reduce')
        cards = [dict(type='folder', name=f'Hero specimen {i}', label=f'Hero specimen {i}',
                      rel_path=f'Characters/{i}', count=2, thumbnail=f'/api/catalogue/thumbnail/{i}')
                 for i in range(18)]
        colours = ['#143fda', '#ff1177', '#3fea87', '#2a4e60', '#eff529', '#e9e9ef']
        images = [png(colour, costume=True) for colour in colours]
        tab.route('**/api/catalogue/thumbnail/*', lambda route: route.fulfill(
            body=images[int(route.request.url.split('/')[-1]) % len(images)], content_type='image/png'))
        tab.goto(url)
        tab.wait_for_selector('#grid-area .card')
        tab.route('**/api/browse?*', lambda route: route.fulfill(json=cards))
        nav(tab, 'Characters')
        tab.locator('.card-thumb img.loaded').first.wait_for(state='attached')
        tab.locator('#settings-theme').select_option('dark', force=True)
        tab.locator('[data-theme-preset="atmospheric"]').dispatch_event('click')
        tab.keyboard.press('Control+k')
        tab.locator('#cmd-input').wait_for()
        tab.add_style_tag(content=GLASS)

        session = context.new_cdp_session(tab)
        events, complete, samples = [], [], []
        session.on('Tracing.dataCollected', lambda message: events.extend(message['value']))
        session.on('Tracing.tracingComplete', lambda message: complete.append(message))
        for width, height in [(900, 600), (819, 614)]:
            tab.set_viewport_size(dict(width=width, height=height))
            for iteration, mode in enumerate(('glass', 'flat', 'flat', 'glass')):
                tab.evaluate("glass => document.documentElement.classList.toggle('probe-glass', glass)", mode == 'glass')
                tab.locator('#cmd-input').fill('open')
                tab.locator('#cmd-input').fill('')
                tab.evaluate(SETTLE)
                backdrop = tab.locator('.cmd-modal').evaluate("el => getComputedStyle(el).backdropFilter")
                assert (backdrop == 'none') == (mode == 'flat'), backdrop
                if iteration < 2:
                    tab.screenshot(path=str(report / f'roles-{width}-{mode}.png'))
                labels = ('#cmd-input', '.cmd-group-label', '.cmd-item.is-active .cmd-item-label', '.cmd-kbd', '.cmd-footer')
                inks = {sel: tab.locator(sel).first.evaluate(control)['ratio'] for sel in labels}
                if mode == 'flat':
                    assert min(inks.values()) >= 4.5, inks

                events.clear()
                complete.clear()
                session.send('Tracing.start', {
                    'categories': 'devtools.timeline,blink.user_timing,disabled-by-default-devtools.timeline.frame',
                    'transferMode': 'ReportEvents',
                })
                try:
                    intervals = tab.evaluate(MOVES)
                    tab.evaluate(SETTLE)
                finally:
                    session.send('Tracing.end')
                for _ in range(250):
                    if complete:
                        break
                    tab.wait_for_timeout(20)
                assert complete, 'CDP trace did not drain'
                counts = {key: sum(event['name'] == key for event in events)
                          for key in ('Paint', 'PrePaint', 'DrawFrame', 'BeginFrame', 'UpdateLayoutTree', 'Layout')}
                assert counts['Paint'], 'Missing CDP paint events'
                samples.append(dict(iteration=iteration, mode=mode, viewport=[width, height], backdrop=backdrop,
                                    counts=counts, frame_interval_median_ms=median(intervals),
                                    intervals_ms=intervals, inks=inks))
        (report / 'interface-surfaces.json').write_text(json.dumps(samples, indent=2), encoding='utf-8')
    finally:
        tab.close()
