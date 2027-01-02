// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Display samples are derived from the draft. The save path still receives
// only the original key records in the channels the artist has changed.
const CURVE_NAMES = {R:'Red', G:'Green', B:'Blue', A:'Alpha'};
let curveRail;
function _curveSample(a, b, t) {
  const span = b.time - a.time;
  if (t >= b.time) return b.value;
  if (span <= 0 || t <= a.time || a.interp === 'RCIM_Constant') return a.value;
  const u = (t - a.time) / span;
  if (a.interp !== 'RCIM_Cubic') return a.value + (b.value - a.value) * u;
  // The game can recalculate automatic and weighted tangents on import.
  // Draw the Hermite preview using the stored incoming and outgoing slopes.
  const v = 1 - u;
  return (1 + 2*u)*v*v*a.value + u*v*v*span*(a.leaveTangent || 0)
       + (1 + 2*v)*u*u*b.value - v*u*u*span*(b.arriveTangent || 0);
}

function _drawCurveGraph(c, fixedDomain) {
  const plot = document.getElementById('curve-plot');
  if (!plot || !c) return;
  const domain = fixedDomain || _curveStopDomain(c.stops);
  const sorted = {}, traces = {}, times = new Set([domain.t0, domain.t1]);
  let low = 0, high = 1;
  const add = (ch, t, v) => {
    if (!Number.isFinite(v)) return;
    traces[ch].push([t, v]);
    low = Math.min(low, v);
    high = Math.max(high, v);
    times.add(t);
  };
  for (const ch of CURVE_CH) {
    traces[ch] = [];
    const keys = sorted[ch] = [...(c.channels[ch] || [])].sort((a,b) => a.time - b.time);
    if (!keys.length) continue;
    add(ch, domain.t0, keys[0].value);
    keys.forEach((b, i) => {
      const a = keys[i - 1];
      if (a && b.time > a.time) {
        if (a.interp === 'RCIM_Constant') {
          add(ch, b.time, a.value);
          times.add(b.time - (b.time-a.time)*1e-6);
        } else if (a.interp === 'RCIM_Cubic') {
          const count = Math.max(4, Math.ceil(128 * (b.time - a.time) / domain.span));
          for (let j = 1; j < count; j++) {
            const t = a.time + j * (b.time - a.time) / count;
            add(ch, t, _curveSample(a, b, t));
          }
        }
      }
      add(ch, b.time, b.value);
    });
    add(ch, domain.t1, keys[keys.length-1].value);
  }
  const x = t => _curveStopPercent(t, domain);
  const y = v => 100 * (high - v) / (high - low);
  const label = v => String(Number(v.toPrecision(4)));
  const lines = document.getElementById('curve-lines');
  lines.replaceChildren();
  for (const ch of CURVE_CH) {
    if (!traces[ch].length) continue;
    const path = document.createElementNS('http://www.w3.org/2000/svg', 'polyline');
    path.dataset.ch = ch;
    path.setAttribute('points', traces[ch].map(([t,v]) => x(t) + ',' + y(v)).join(' '));
    lines.append(path);
  }
  const markers = document.getElementById('curve-markers');
  const current = c.channels[c.channel]?.[c.keyIndex];
  for (const marker of markers.children) {
    const ch = marker.dataset.ch, i = Number(marker.dataset.index);
    const key = c.channels[ch][i];
    marker.style.left = x(key.time) + '%';
    marker.style.top = y(key.value) + '%';
    marker.setAttribute('aria-pressed', String(key === current));
    marker.tabIndex = key === current ? 0 : -1;
    marker.title = CURVE_NAMES[ch] + ' key ' + (i+1) + ' · time ' + label(key.time) + ' · value ' + label(key.value);
  }
  const cursor = document.getElementById('curve-cursor');
  cursor.hidden = !current;
  if (current) cursor.style.left = x(current.time) + '%';
  const axis = document.getElementById('curve-axis');
  for (let i = 0; i < axis.children.length; i++)
    axis.children[i].textContent = label(domain.t0 + domain.span * i / (axis.children.length - 1));
  document.getElementById('curve-high').textContent = label(high);
  document.getElementById('curve-low').textContent = label(low);
  const samples = [...times].sort((a,b)=>a-b).map(time => ({
    time, rgba:CURVE_CH.map(ch => _evalCh(sorted[ch], time)),
  }));
  document.getElementById('curve-grad').style.background = _curveGradCss(samples);
  document.getElementById('curve-position').textContent = current
    ? CURVE_NAMES[c.channel] + ' · Key ' + (c.keyIndex+1) + ' of ' + c.channels[c.channel].length
    : CURVE_NAMES[c.channel] + ' · No keys';
}

function _showCurveKey(c, ch, index, open = true) {
  if (curveEditor !== c) return;
  c.channel = ch;
  const keys = c.channels[ch] || [];
  c.keyIndex = Math.max(0, Math.min(index, keys.length-1));
  const body = document.getElementById('curve-body');
  body.dataset.channel = ch;
  const selector = document.getElementById('curve-key-select');
  selector.replaceChildren(...keys.map((k, i) => new Option('Key ' + (i+1), String(i))));
  selector.parentElement.hidden = !keys.length;
  selector.value = String(c.keyIndex);
  document.getElementById('curve-key-channel').textContent = CURVE_NAMES[ch];
  body.querySelectorAll('.curve-key').forEach(row => {
    row.hidden = row.dataset.ch !== ch || Number(row.dataset.index) !== c.keyIndex;
    row.classList.toggle('is-stop-selected', !row.hidden);
  });
  body.querySelectorAll('.curve-channel-pick').forEach(button => {
    button.setAttribute('aria-pressed', String(button.dataset.ch === ch));
  });
  body.querySelectorAll('.curve-ch-head').forEach(group => group.hidden = group.dataset.ch !== ch);
  _curveSelectedTime = keys[c.keyIndex]?.time ?? null;
  body.querySelectorAll('.curve-stop-handle').forEach(handle => {
    handle.classList.toggle('is-active', _curveSelectedTime !== null && Math.abs(+handle.dataset.time - _curveSelectedTime) < 1e-4);
  });
  if (open) curveRail.show('keys');
  _drawCurveGraph(c);
}
function _mountCurveGraph(c, body) {
  const controls = document.getElementById('curve-controls');
  const markers = document.getElementById('curve-markers');
  for (const ch of CURVE_CH) (c.channels[ch] || []).forEach((key, i) => {
    const marker = document.createElement('button');
    marker.className = 'curve-point';
    marker.type = 'button';
    marker.dataset.ch = ch;
    marker.dataset.index = i;
    marker.setAttribute('aria-label', CURVE_NAMES[ch] + ' key ' + (i+1));
    marker.addEventListener('click', () => {
      _showCurveKey(c, ch, i);
      controls.querySelector('.curve-key:not([hidden]) [data-curve-field="time"]')?.focus({preventScroll:true});
    });
    marker.addEventListener('keydown', event => {
      if (!['ArrowLeft','ArrowRight'].includes(event.key)) return;
      event.preventDefault();
      _showCurveKey(c, ch, i + (event.key === 'ArrowLeft' ? -1 : 1), false);
      markers.querySelector('[aria-pressed=true]')?.focus();
    });
    markers.append(marker);
  });
  for (const button of controls.querySelectorAll('.curve-channel-pick')) {
    button.addEventListener('click', () => {
      const ch = button.dataset.ch;
      const i = (c.channels[ch] || []).findIndex(k => k.time === _curveSelectedTime);
      _showCurveKey(c, ch, Math.max(0,i));
      const key = document.getElementById('curve-key-select');
      (key.parentElement.hidden ? document.getElementById('curve-add-' + ch) : key).focus();
    });
  }
  const picker = document.getElementById('curve-key-select');
  picker.addEventListener('change', () => _showCurveKey(c, c.channel, +picker.value));
  for (const option of controls.querySelectorAll('[data-curve-option]')) {
    const prop = option.dataset.curveOption;
    option.checked = !!c[prop];
    const apply = () => {
      c[prop] = option.checked;
      body.classList.toggle(prop, c[prop]);
    };
    apply();
    option.addEventListener('change', apply);
  }
  curveRail = window.AtelierViewerRail.mount(body, {
    label:'Curve tools', controls, tools:[
      {key:'keys', label:'Keys', icon:'spline', title:'Edit a key',
       hint:'Pick a point on the graph. Time sets when it happens. Blend controls how it changes into the next point.'},
      {key:'channels', label:'Channels', icon:'layers', title:'Choose a channel',
       hint:'Edit the amount of red, green, blue or opacity at each point.'},
      {key:'view', label:'View', icon:'eye', title:'Graph view', hint:'These choices affect the preview only.'},
      {key:'file', label:'File', icon:'folder', title:'Curve file'},
    ],
  });
  const ch = c.channel || CURVE_CH.find(k => c.channels[k]?.length) || 'R';
  _showCurveKey(c, ch, c.keyIndex || 0, false);
}
