# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Opt-in Playwright measurements on the actual controls, not synthetic timer targets."""
from __future__ import annotations

import json
import os
from pathlib import Path
import statistics


def drag_probe(page, control, surface, *, handle=None, area=None, y_ratio=.5, point=None):
    destination = os.environ.get('ATELIER_STUDIO_DRAG_REPORT')
    if not destination:
        return
    path = Path(destination)
    path.mkdir(parents=True, exist_ok=True)
    setting = page.locator('#settings-motion')
    old_motion = setting.input_value()
    setting.select_option('off', force=True)
    page.wait_for_function("window.AtelierMotionPolicy?.mode() === 'off'")
    control.scroll_into_view_if_needed()
    active = handle or control
    if handle:
        active.scroll_into_view_if_needed()
    active.evaluate("""node => {
      const probe = window.__studioDrag = {active:false, frame:[], down:[], up:[], moves:[], transitions:[]};
      probe.abort = new AbortController();
      const on = (type, cb) => node.addEventListener(type, cb, {signal:probe.abort.signal});
      const frame = t => { probe.frame.push(t); probe.id = requestAnimationFrame(frame); };
      probe.id = requestAnimationFrame(frame);
      on('pointerdown', () => { probe.active=true; probe.down.push(performance.now()); });
      on('pointermove', () => { if (probe.active) probe.moves.push(performance.now()); });
      on('pointerup', () => { probe.active=false; probe.up.push(performance.now()); });
      on('transitionrun', e => { if (probe.active) probe.transitions.push(e.propertyName); });
    }""")
    values = []
    for index in range(32):
        box = active.bounding_box()
        track = area.bounding_box() if area else box
        x = box['x'] + box['width'] * (.5 if handle else (.25 if index % 2 == 0 else .75))
        y = box['y'] + box['height'] * y_ratio
        target = track['x'] + track['width'] * (.78 if index % 2 == 0 else .22)
        target_y = y
        if point:
            # Live plots redraw their handles. Find the current handle each time.
            dot = point.bounding_box()
            x = target = dot['x'] + dot['width'] / 2
            y = dot['y'] + dot['height'] / 2
            target_y = track['y'] + track['height'] * (.35 if index % 2 == 0 else .65)
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(target, target_y, steps=3)
        page.mouse.up()
        values.append(float(control.evaluate("el => el.value || el.getAttribute('aria-valuenow')")))
    metrics = page.evaluate("""async () => {
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      const probe = window.__studioDrag;
      probe.abort.abort(); cancelAnimationFrame(probe.id);
      delete window.__studioDrag;
      return {frames:probe.frame, starts:probe.down, ends:probe.up, moves:probe.moves, transitions:probe.transitions};
    }""")
    settled = float(control.evaluate("el => el.value || el.getAttribute('aria-valuenow')"))
    page.screenshot(path=str(path / (surface + '-off.png')))
    setting.select_option(old_motion, force=True)
    times = metrics.pop('frames')
    intervals = [round(b-a, 3) for a, b in zip(times, times[1:])]
    metrics.update(surface=surface, mode='off', intervals_ms=intervals, values=values, settled=settled,
                   median_frame_ms=statistics.median(intervals),
                   p95_frame_ms=sorted(intervals)[int(.95 * (len(intervals)-1))])
    (path / (surface + '.json')).write_text(json.dumps(metrics, indent=2), encoding='utf-8')
    assert len(metrics['starts']) == len(metrics['ends']) == 32, surface
    assert len(metrics['moves']) >= 32, surface
    assert min(values[::2]) > max(values[1::2]) and settled == values[-1], (surface, values, settled)
    assert not metrics['transitions'], (surface, metrics['transitions'])
    return len(metrics['ends'])
