// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
/* A view over the VFX editor's real LUT groups. No animation data is stored here. */
(function () {
  'use strict';
  const D = window.AtelierMotionboardData;
  if (!D) return;
  const roleNames = {color: 'Colour', opacity: 'Opacity', scale: 'Scale', emission: 'Emission', rate: 'Emission rate'};
  const components = ['R', 'G', 'B', 'A'], axes = ['X', 'Y', 'Z'];
  const SPRITE_FILES = ['soft-orb', 'energy-spark', 'smoke-wisp', 'arcane-ring', 'crystal-shard'];
  const SPRITE_AUTO = { burst: 'energy-spark', trail: 'energy-spark', smoke: 'smoke-wisp', continuous: 'soft-orb', ribbon: 'arcane-ring' };
  const spriteCache = new Map();
  let tintedSpriteCanvas = null, tintedSpriteCtx = null;
  function getParticleSprite(name, scheduleFn) {
    if (!name || name === 'dots' || !SPRITE_FILES.includes(name)) return null;
    let entry = spriteCache.get(name);
    if (!entry) {
      const img = new Image();
      img.decoding = 'async';
      entry = { img, ready: false, listeners: new Set() };
      img.onload = () => {
        entry.ready = img.naturalWidth > 0;
        const cbs = [...entry.listeners];
        entry.listeners.clear();
        for (const cb of cbs) cb();
      };
      img.onerror = () => { entry.listeners = null; };
      img.src = `/static/brand/particles/${name}.png`;
      spriteCache.set(name, entry);
    }
    if (entry.ready && entry.img.naturalWidth) return entry.img;
    if (typeof scheduleFn === 'function') entry.listeners?.add(scheduleFn);
    return null;
  }
  function drawTintedParticle(ctx, img, radius, pigment) {
    const size = Math.max(1, Math.min(256, Math.ceil(radius * 2.8)));
    if (!tintedSpriteCanvas) {
      tintedSpriteCanvas = document.createElement('canvas');
      tintedSpriteCanvas.width = tintedSpriteCanvas.height = 256;
      tintedSpriteCtx = tintedSpriteCanvas.getContext('2d');
    }
    if (!tintedSpriteCtx) return false;
    tintedSpriteCtx.clearRect(0, 0, size, size);
    tintedSpriteCtx.globalCompositeOperation = 'source-over';
    tintedSpriteCtx.drawImage(img, 0, 0, size, size);
    tintedSpriteCtx.globalCompositeOperation = 'source-in';
    tintedSpriteCtx.fillStyle = pigment;
    tintedSpriteCtx.fillRect(0, 0, size, size);
    ctx.drawImage(tintedSpriteCanvas, 0, 0, size, size, -size * 0.5, -size * 0.5, size, size);
    return true;
  }
  const views = new Map();
  let current;
  const make = (tag, text, className) => {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    if (className) node.className = className;
    return node;
  };
  const fmt = value => Number.isFinite(value) ? Number(value.toPrecision(5)).toString() : '—';
  const label = (group, index) => group.label && group.label !== '(unbound)' ? group.label : (group.exports?.[0]?.name || group.kind || 'Curve') + ' · #' + (group.export_indices?.[0] ?? index);
  function mount(host, editor, callbacks, legacy) {
    destroy();
    const owner = window.atelierProject() + ':' + editor.game_rel;
    const previous = views.get(owner) || {}, groups = editor.groups, keys = groups.map(D.key);
    const automatic = D.assignments(groups);
    const state = {time: previous.time ?? .32, playing: false, speed: previous.speed || 1,
      duration: previous.duration || 2, loop: previous.loop !== false, arrangement: previous.arrangement || 'burst', sprite: previous.sprite || 'auto', reticle: previous.reticle ?? false, compare: 'edited',
      order: [...(previous.order || []).filter(key => keys.includes(key)), ...keys.filter(key => !(previous.order || []).includes(key))],
      hidden: new Set(previous.hidden || []), solo: previous.solo || '', selected: keys.includes(previous.selected) ? previous.selected : keys[0],
      point: previous.point || 0, channel: previous.channel || 0, maps: {...automatic.values, ...(previous.maps || {})}, query: '', filter: 'all'};
    for (const role of D.roles) if (!keys.includes(state.maps[role])) state.maps[role] = '';
    const byKey = new Map(groups.map((g, i) => [D.key(g), {g, i}]));
    const abort = new AbortController(), root = make('div', null, 'motionboard');
    let rowAbort = new AbortController();
    let raf = 0, last = 0, disposed = false, drag = null, lastReadout = -Infinity;
    const rows = new Map(), mapSelects = new Map(), colors = ['#df5759', '#459d68', '#5e8fe8', '#a890c8'];
    const on = (node, name, fn, options = {}) => node.addEventListener(name, fn, {signal: abort.signal, ...options});
    root.innerHTML = `
      <div class="mb-workspace">
        <section class="mb-stage-panel editor-stage" id="mb-stage-panel" aria-label="Simulated particles">
          <div class="mb-stage-heading">
            <span>Simulated particles</span><span id="mb-view-source"></span>
          </div>
          <div class="mb-stage">
            <canvas id="mb-canvas" tabindex="0" aria-label="Simulated particles. Space plays or pauses."></canvas>
            <div id="mb-stage-prompt" class="mb-stage-prompt" hidden>
              <span id="mb-stage-prompt-text"></span><button id="mb-stage-bind" type="button">Preview selected track</button>
            </div>
          </div>
          <div class="mb-ruler">
            <input id="mb-scrub" type="range" min="0" max="1" step="0.0001" value="0" aria-label="Preview position">
          </div>
          <div class="mb-transport">
            <div class="mb-play-buttons"><button id="mb-back" type="button" title="Previous preview frame" aria-label="Previous preview frame">‹</button><button id="mb-play" type="button" aria-pressed="false">Play</button><button id="mb-forward" type="button" title="Next preview frame" aria-label="Next preview frame">›</button></div>
            <output id="mb-clock"></output>
          </div>
        </section>
        <section class="mb-timeline-panel" id="mb-timeline-panel" aria-label="Effect tracks">
          <div class="mb-track-toolbar">
            <input id="mb-track-search" type="search" placeholder="Find a track or export" aria-label="Find a Motionboard track">
            <select id="mb-track-filter" aria-label="Track category"><option value="all">All tracks</option><option value="color">Colour</option><option value="emission">Emission</option><option value="opacity">Opacity</option><option value="scalar">Scalar</option><option value="vector">Vectors</option></select>
            <select id="mb-zoom" aria-label="Track height" title="Zoom vertically for finer edits"><option value="1">Height 1×</option><option value="1.5">Height 1.5×</option><option value="2">Height 2×</option></select>
            <button id="mb-show-all" type="button">Show all</button>
          </div>
          <div id="mb-tracks" class="mb-tracks" role="group" aria-label="Editable curve tracks"></div>
          <p class="mb-timeline-note" id="mb-empty" role="status" hidden>No matching tracks. Choose Show all to restore the timeline.</p>
        </section>
      </div>
      <aside class="mb-inspector" id="mb-inspector" aria-label="Effect settings">
        <label data-tool-pane="colour intensity tracks" class="editor-input">Track
          <select id="mb-track-picker"></select>
        </label>
        <div class="mb-inspector-heading inspector-heading" data-tool-pane="tracks">
          <span id="mb-track-name"></span>
          <p id="mb-filtered-selection" role="status" hidden>This track is outside the current filter. Choose Show all to see it.</p>
        </div>
        <div class="mb-point-navigation" data-tool-pane="colour tracks">
          <label>Stop <input id="mb-point" type="number" min="1" step="1"></label><span id="mb-point-time"></span>
        </div>
        <div data-tool-pane="colour">
          <label class="editor-input"><span>Colour</span><input type="color" id="mb-colour"><output id="mb-hex"></output></label>
          <label class="editor-input">Opacity<input id="mb-alpha" type="number" min="0" max="1" step="0.01"></label>
          <div id="mb-colour-stops" role="group" aria-label="Other stops"></div>
        </div>
        <div data-tool-pane="intensity">
          <label class="editor-input">Brightness<input id="mb-brightness" type="number" min="0" step="0.1"></label>
          <input type="range" id="mb-power" aria-label="Brightness" min="0" max="20" step="0.1">
        </div>
        <div data-tool-pane="tracks">
          <div class="mb-field"><span>Component</span><div class="mb-channel-wrap"><select id="mb-channel" class="mb-channel-native" aria-label="Component" tabindex="-1"></select><div id="mb-channel-pills" class="mb-channel-pills" role="group" aria-label="Component"></div></div></div>
          <label class="mb-field">Value <input id="mb-value" type="number" step="any"></label>
          <div id="mb-reference-values" class="mb-reference-values"></div>
          <div class="mb-reset-actions"><button id="mb-reset-point" type="button">Restore point</button><button id="mb-original-point" type="button">Game value</button><button id="mb-reset-track" type="button">Restore track</button><button id="mb-original-track" type="button">Game original</button></div>
          <p class="mb-timeline-note" id="mb-timeline-help">On a graph, use ← → to select a point and ↑ ↓ to adjust its value. Hold Shift for smaller steps.</p>
          <details class="mb-details"><summary>All stop values</summary><label class="mb-all-controls"><input id="mb-all-controls" type="checkbox"> Show every track’s controls</label><div id="mb-legacy-controls"></div></details>
        </div>
        <p id="mb-edit-note" role="status" class="mb-edit-note"></p>
        <div data-tool-pane="timing">
            <label class="mb-loop"><input id="mb-loop" type="checkbox" checked> Loop</label>
            <label>Speed <select id="mb-speed"><option value="0.25">¼×</option><option value="0.5">½×</option><option value="1">1×</option><option value="2">2×</option><option value="4">4×</option></select></label>
            <label>Duration <input id="mb-duration" type="number" min="0.1" max="60" step="0.1" value="2"> s</label>
        </div>
        <div data-tool-pane="view">
          <div class="mb-compare" role="group" aria-label="Particle preview source"><button type="button" data-mb-compare="edited" aria-pressed="true">Edited</button><button type="button" data-mb-compare="original" aria-pressed="false">Original</button><button type="button" data-mb-compare="compare" aria-pressed="false">Compare</button></div>
          <div class="mb-stage-controls"><button id="mb-reticle" type="button" aria-pressed="true" title="Toggle polar calibration reticle">Reticle</button><label>Arrangement <select id="mb-arrangement"><option value="burst">Burst</option><option value="trail">Trail</option><option value="smoke">Smoke</option><option value="continuous">Continuous</option><option value="ribbon">Ribbon (onion-skin)</option></select></label><label>Sprite <select id="mb-sprite"><option value="auto">Auto</option><option value="soft-orb">Soft orb</option><option value="energy-spark">Energy spark</option><option value="smoke-wisp">Smoke wisp</option><option value="arcane-ring">Arcane ring</option><option value="crystal-shard">Crystal shard</option><option value="dots">Dots</option></select></label></div>
          <label id="mb-lens" class="editor-input">Colour vision</label>
          <details class="mb-details inspector-section"><summary>Preview inputs</summary><p id="mb-preview-caption"></p><div id="mb-bindings"></div><p>One curve per input. Named bindings are selected only when unambiguous. Other assignments are manual preview choices.</p><p>Opacity uses a scalar or A; scale uses X/Y or a uniform scalar. Emission uses RGB peak or a scalar; rate controls relative proxy density.</p></details>
        </div>
        <div data-tool-pane="file">
          <div id="mb-path" class="editor-file"></div>
          <div id="mb-dirty" role="status"></div>
          <p id="mb-track-source"></p>
          <span id="mb-binding-badge" class="mb-binding-badge"></span>
          <details class="mb-details"><summary>Source details</summary><div id="mb-source"></div><p>Editing points are uniformly spaced LUT stops. Their times cannot move; export rebuilds the native sample count with linear interpolation. Authored Niagara keys, tangents and full simulation are unavailable.</p><p>Proxy size and density share a scale across original and edited data. Negative size/rates and opacity are clamped for display; HDR colour is normalized. Source values are retained.</p><p id="mb-unsupported"></p></details>
        </div>
      </aside>`;
    host.append(root);
    let channelDetent;
    const compareDetent = window.AtelierMotion?.detent?.attach?.(root.querySelector('.mb-compare'), 'button');
    // Do not replay disclosures when the editor hydrates or a slider updates.
    for (const details of root.querySelectorAll('.mb-details')) {
      on(details.querySelector('summary'), 'click', () => {
        if (details.open || !window.AtelierMotionPolicy?.allows(3)) return;
        requestAnimationFrame(() => {
          if (!disposed && details.open) window.AtelierPolish?.play(details.querySelector('div'),
            [{translate:'0 -4px'}, {translate:'0 0'}], 145);
        });
      });
    }
    const get = id => root.querySelector('#' + id);
    const canvas = get('mb-canvas'), context = canvas.getContext('2d');
    const overlay = host.closest('.overlay');
    get('mb-legacy-controls').append(legacy);
    const activeGroup = () => byKey.get(state.selected);
    const lens = document.getElementById('vfx-vision-lens');
    get('mb-lens').append(lens);
    get('mb-path').textContent = editor.game_rel;
    const picker = get('mb-track-picker');
    const eligible = (g, tool) => tool === 'colour' ? g.channels === 4
      : tool === 'intensity' ? g.channels === 4 && g.is_hdr : true;
    const canShow = tool => groups.some(g => eligible(g, tool));
    const options = [
      canShow('colour') && {key:'colour', label:'Colour', icon:'palette', title:'Effect colour',
        hint:'Pick a stop, then change its colour or opacity. The preview shows how it blends with the next stop.'},
      canShow('intensity') && {key:'intensity', label:'Intensity', icon:'sun', title:'Glow intensity',
        hint:'Change the brightness of every stop on this track. Opacity stays the same.'},
      {key:'tracks', label:'Tracks', icon:'spline', title:'Edit a track',
        hint:'Pick a point on a graph. Drag it up or down or type a value here. The times are fixed.'},
      {key:'timing', label:'Timing', icon:'folder-animation', title:'Preview timing',
        hint:'Set the length and speed of the preview. These settings leave the in-game timing unchanged.'},
      {key:'view', label:'View', icon:'eye', title:'Particle preview',
        hint:'These particles illustrate the values in your effect. Layout, shapes and playback are preview settings.'},
      {key:'file', label:'File', icon:'folder', title:'Effect file'},
    ].filter(Boolean);
    function switchTool(tool) {
      const tracks = get('mb-timeline-panel');
      tracks.hidden = tool !== 'tracks';
      const entries = [...byKey].filter(([, {g}]) => eligible(g, tool));
      picker.replaceChildren(...entries.map(([key, {g, i}]) => new Option(label(g, i), key)));
      if (!eligible(activeGroup().g, tool)) choose(entries[0][0]);
      picker.value = state.selected;
      if (tool === 'tracks') rows.get(state.selected)?.element.scrollIntoView({block:'nearest', behavior:'instant'});
      schedule();
    }
    function updateSwatches(group, index, readOnly, force) {
      const colour = group.channels === 4;
      // The native lookup table can be much denser than the editable stops.
      // Match the selected time in both views without creating extra buttons.
      const reference = readOnly && D.original(group);
      const samples = reference ? group.stops.map((_, i) =>
        D.sample(reference, i / Math.max(1, group.stops.length - 1))) : group.stops;
      const point = samples[state.point];
      const stop = get('mb-colour'), alpha = get('mb-alpha');
      const brightness = get('mb-brightness');
      const swatches = get('mb-colour-stops');
      const intensity = reference ? _vfxInten({...group, stops:reference}) : group.inten;
      const strip = get('mb-scrub');
      strip.style.setProperty('--mb-ramp', colour && samples.length > 1
        ? _vfxGradCss({...group, stops:samples, inten:intensity}) : 'var(--acc)');
      for (const field of [stop, alpha, brightness, get('mb-power')]) field.disabled = readOnly || !colour;
      if (!colour || !point) return;
      const hex = _vStopHex(point, intensity);
      stop.value = hex;
      get('mb-hex').textContent = hex.toUpperCase();
      if (force || document.activeElement !== alpha) alpha.value = point[3] ?? 1;
      if (force || document.activeElement !== brightness) brightness.value = intensity;
      get('mb-power').value = intensity;
      if (swatches.dataset.group !== String(index) || swatches.children.length !== samples.length) {
        swatches.dataset.group = index;
        swatches.replaceChildren(...samples.map((s, i) => {
          const button = make('button', String(i+1));
          button.type = 'button';
          button.setAttribute('aria-label', 'Stop ' + (i + 1));
          button.addEventListener('click', () => {
            choose(state.selected, i);
            seek(samples.length === 1 ? 0 : i / (samples.length-1), true);
          });
          return button;
        }));
      }
      for (const [i, button] of [...swatches.children].entries()) {
        button.setAttribute('aria-pressed', String(i === state.point));
        button.style.setProperty('--mb-stop', _vStopHex(samples[i], intensity));
      }
    }
    on(picker, 'change', () => choose(picker.value));
    on(get('mb-colour'), 'input', event => vfxStop(activeGroup().i, state.point, event.target.value));
    on(get('mb-alpha'), 'input', event => vfxAlpha(activeGroup().i, state.point, event.target.value));
    on(get('mb-alpha'), 'change', () => refreshInspector(false, true));
    for (const id of ['mb-power','mb-brightness']) {
      on(get(id), 'input', event => {
        const input = event.target;
        if (input.value !== '' && input.validity.rangeUnderflow === false) vfxInten(activeGroup().i, input.value, id === 'mb-power');
      });
      on(get(id), 'change', () => refreshInspector(false, true));
    }
    const sourceStops = (group, mode) => mode === 'original' ? D.original(group) || [] : D.edited(group);
    const visible = () => {
      if (disposed || document.hidden || !root.isConnected || !overlay?.classList.contains('active')) return false;
      const overlays = [...document.querySelectorAll('.overlay.active')];
      return overlays.at(-1) === overlay;
    };
    function remember() {
      views.delete(owner);
      views.set(owner, {time: state.time, speed: state.speed, duration: state.duration, loop: state.loop,
        arrangement: state.arrangement, sprite: state.sprite, reticle: state.reticle, order: state.order.slice(), hidden: [...state.hidden], solo: state.solo,
        selected: state.selected, point: state.point, channel: state.channel, maps: {...state.maps}});
      if (views.size > 16) views.delete(views.keys().next().value);
    }
    function schedule() { if (!raf && visible()) raf = requestAnimationFrame(frame); }
    function visibilityChanged() {
      if (!visible()) { cancelAnimationFrame(raf); raf = 0; last = 0; }
      else schedule();
    }
    function popTransportButton(btn) {
      const motion = window.AtelierMotion;
      if (!motion?.isExpressive?.() || typeof motion.animate !== 'function' || !btn?.isConnected) return null;
      return motion.animate(btn, [
        { transform: 'scale(0.84)', offset: 0 },
        { transform: 'scale(1.12)', offset: 0.42 },
        { transform: 'scale(0.985)', offset: 0.74 },
        { transform: 'scale(1)', offset: 1 },
      ], {
        duration: 320,
        easing: 'cubic-bezier(0.22, 1, 0.36, 1)',
      }, 'mb-play-pop');
    }
    function popSelectedStop(key) {
      const motion = window.AtelierMotion;
      if (!motion?.isExpressive?.() || typeof motion.animate !== 'function') return null;
      const selected = rows.get(key)?.svg?.querySelector('.mb-key-selected');
      if (!selected?.isConnected) return null;
      const ring = selected.querySelector('.mb-key-ring');
      const core = selected.querySelector('.mb-key-core');
      // Animate strokeWidth so SVG transform="translate(x y)" and round caps stay exact.
      const opts = { duration: 280, easing: 'cubic-bezier(0.22, 1, 0.36, 1)' };
      if (ring) motion.animate(ring, [{ strokeWidth: '7px', offset: 0 }, { strokeWidth: '15px', offset: 0.38 }, { strokeWidth: '10.5px', offset: 0.74 }, { strokeWidth: '11px', offset: 1 }], opts, 'mb-stop-ring');
      if (core) motion.animate(core, [{ strokeWidth: '4px', offset: 0 }, { strokeWidth: '9.5px', offset: 0.38 }, { strokeWidth: '6.7px', offset: 0.74 }, { strokeWidth: '7px', offset: 1 }], opts, 'mb-stop-core');
      return selected;
    }
    function setPlaying(value) {
      const changed = state.playing !== value;
      state.playing = value;
      if (value && state.time >= 1) state.time = 0;
      const playBtn = get('mb-play');
      playBtn.textContent = value ? 'Pause' : 'Play';
      playBtn.setAttribute('aria-pressed', String(value));
      if (changed) popTransportButton(playBtn);
      last = 0; schedule();
    }
    function seek(value, continuous = false) {
      if (state.playing) setPlaying(false);
      state.time = D.clamp(value);
      // Keep the selected value under the pointer, not just the cursor. Only
      // the secondary tracks wait for the throttled refresh.
      updateTime(!continuous);
      schedule();
    }
    function updateTrackValue(key, row = rows.get(key)) {
      if (!row || row.element.hidden) return;
      const group = byKey.get(key).g;
      const mode = state.compare === 'original' ? 'original' : 'edited';
      const value = D.sample(sourceStops(group, mode), state.time).map(fmt).join(' / ');
      if (row.readout.textContent !== value) row.readout.textContent = value;
    }
    function updateTime(force = false) {
      root.style.setProperty('--mb-playhead', (state.time * 100) + '%');
      get('mb-scrub').value = String(state.time);
      const elapsed = (state.time * state.duration).toFixed(2);
      get('mb-clock').textContent = elapsed + 's / ' + state.duration.toFixed(2) + 's';
      get('mb-clock').title = Math.round(state.time * state.duration * 60) + ' of ' + Math.round(state.duration * 60) + ' preview frames';
      get('mb-scrub').setAttribute('aria-valuetext', Math.round(state.time * 100) + '%');
      updateTrackValue(state.selected);
      const now = performance.now();
      if (!force && now - lastReadout < 70) return;
      lastReadout = now;
      for (const [key, row] of rows) if (key !== state.selected) updateTrackValue(key, row);
    }
    function refreshInspector(rebuild = false, forceValue = false) {
      const entry = activeGroup(); if (!entry) return;
      const {g, i} = entry;
      state.point = D.clamp(state.point, 0, g.stops.length - 1); state.channel = D.clamp(state.channel, 0, g.channels - 1);
      const kind = D.binding(g).role;
      get('mb-track-name').textContent = (roleNames[kind] || g.kind || 'Curve') + ' · ' + g.stops.length + (g.stops.length === 1 ? ' stop' : ' stops');
      showSelectionStatus();
      const info = D.binding(g), badge = get('mb-binding-badge');
      badge.textContent = info.role ? 'Named binding · ' + roleNames[info.role] : info.source === 'ambiguous' ? 'Ambiguous binding' : 'Unbound · no automatic preview';
      badge.title = info.note;
      const trackSource = get('mb-track-source');
      const indices = g.export_indices || [];
      trackSource.textContent = indices.length ? 'Export' + (indices.length === 1 ? ' ' : 's ') + indices.join(', ') : 'Export source unavailable';
      const point = get('mb-point'); point.max = g.stops.length;
      if (forceValue || document.activeElement !== point) point.value = state.point + 1;
      const time = g.stops.length === 1 ? 0 : state.point / (g.stops.length - 1);
      get('mb-point-time').textContent = 'of ' + g.stops.length + ' · ' + Math.round(time * 100) + '%';
      const channel = get('mb-channel'), pills = get('mb-channel-pills');
      if (rebuild || channel.options.length !== g.channels) {
        const names = Array.from({length: g.channels}, (_, c) => g.channels === 4 ? components[c] : g.channels === 1 ? 'Value' : axes[c]);
        channel.replaceChildren(...names.map((name, c) => {
          const option = make('option', name); option.value = c; return option;
        }));
        channelDetent?.destroy();
        pills.replaceChildren(...names.map((name, c) => {
          const btn = make('button', null, 'mb-channel-pill'); btn.type = 'button'; btn.dataset.mbChannelPill = String(c);
          const dot = make('span', null, 'mb-channel-dot');
          dot.style.setProperty('--mb-ch-color', g.channels === 1 ? 'var(--acc)' : colors[c]);
          btn.append(dot, make('span', name));
          btn.addEventListener('click', () => choose(state.selected, state.point, c));
          return btn;
        }));
        channelDetent = window.AtelierMotion?.detent?.attach?.(pills, 'button');
      }
      channel.value = String(state.channel);
      for (const btn of pills.querySelectorAll('.mb-channel-pill')) btn.setAttribute('aria-pressed', String(Number(btn.dataset.mbChannelPill) === state.channel));
      const saved = callbacks.savedGroup(i), original = D.original(g);
      const gameValue = original ? D.sample(original, time)[state.channel] : null;
      const readOnly = state.compare === 'original';
      picker.value = state.selected;
      updateSwatches(g, i, readOnly, forceValue);
      if (forceValue || document.activeElement !== get('mb-value')) {
        get('mb-value').value = readOnly && gameValue != null ? gameValue : g.stops[state.point][state.channel];
      }
      get('mb-reference-values').textContent = 'Saved: ' + fmt(D.sample(saved.stops, time)[state.channel]) + ' · Game: ' + fmt(gameValue);
      get('mb-value').disabled=readOnly;
      get('mb-original-point').disabled = readOnly || !original; get('mb-original-track').disabled = readOnly || !g.original_stops;
      get('mb-reset-point').disabled=get('mb-reset-track').disabled=readOnly;
      const count = groups.filter(D.modified).length;
      const dirty = get('mb-dirty'), hasDraft = callbacks.isDirty();
      dirty.dataset.state = hasDraft ? 'draft' : count ? 'saved' : 'original';
      dirty.textContent = hasDraft ? 'Preview · Unsaved' : count ? 'Applied to project · ' + count + (count === 1 ? ' track' : ' tracks') : 'Game original';
      get('mb-view-source').textContent = {original:'Original', edited:'Edited', compare:'Original / Edited'}[state.compare];
      for (const node of legacy.querySelectorAll('[data-vfx-group]')) node.hidden = !get('mb-all-controls').checked && Number(node.dataset.vfxGroup) !== i;
      if (rebuild) {
        const source = get('mb-source'); source.replaceChildren();
        source.append(make('p', g.stops.length + ' editing stops → ' + g.sample_count + ' native samples · ' + g.channels + ' channels'));
        source.append(make('p', 'Exports: ' + (g.export_indices || []).join(', ')));
        source.append(make('p', g.time_range ? 'LUT input domain: ' + g.time_range.map(fmt).join(' … ') + '. The playhead is normalized; this does not establish seconds or particle age.' : 'The native time domain is unavailable or degenerate. Preview seconds and frame rate are display choices.'));
        source.append(make('p', g.channels === 4 ? 'Colour / emission / opacity category is inferred from sample values; only named bindings establish an automatic preview input.' : 'Component count establishes a scalar or vector, not its particle behaviour.'));
        for (const binding of g.bindings || []) {
          source.append(make('p', (binding.source === 'binding' ? 'Binding: ' : 'Owner only: ') + ((binding.names || []).join(' · ') || binding.label || 'Unavailable')));
        }
      }
      for (const [key, row] of rows) {
        const selected = key === state.selected;
        row.element.classList.toggle('mb-selected', selected);
        if (selected) row.element.querySelector('.mb-track-select').setAttribute('aria-current', 'true');
        else row.element.querySelector('.mb-track-select').removeAttribute('aria-current');
      }
    }
    function choose(key, point = 0, channel = state.channel) {
      if (!byKey.has(key)) return;
      const old = state.selected, oldPoint = state.point, oldChannel = state.channel;
      state.selected = key; state.point = point; state.channel = channel;
      refreshInspector(true); if (rows.has(old)) plot(old); plot(key); updateTrackValue(key);
      if (old !== key || oldPoint !== point || oldChannel !== channel) popSelectedStop(key);
      schedule();
    }
    function setValue(value) {
      if (!Number.isFinite(value) || Math.abs(value) > 3.4028234663852886e38) {
        get('mb-edit-note').textContent = 'Enter a finite value within the native float range.'; return;
      }
      const {i} = activeGroup(); callbacks.setValue(i, state.point, state.channel, value);
      get('mb-edit-note').textContent = '';
    }
    function path(stops, channel, bounds, limit = 512) {
      if (!stops.length) return '';
      const count = Math.min(stops.length, limit);
      return Array.from({length: count}, (_, i) => {
        const time = count === 1 ? 0 : i / (count - 1), value = D.sample(stops, time)[channel];
        return (i ? 'L' : 'M') + (10 + time * 980).toFixed(2) + ',' + (66 - (value - bounds.min) / (bounds.max - bounds.min) * 48).toFixed(2);
      }).join(' ');
    }
    function plot(key) {
      const row = rows.get(key), group = byKey.get(key).g;
      if (!row || row.element.hidden || state.hidden.has(key)) return;
      const reference = D.original(group), bounds = drag?.key === key && drag.bounds ? drag.bounds : D.extent([...group.stops, ...(reference || [])]); row.bounds = bounds;
      const selectedChannel = key === state.selected ? state.channel : 0;
      let svg = '<line class="mb-zero" x1="10" x2="990" y1="' + (66 - (0 - bounds.min) / (bounds.max - bounds.min) * 48) + '" y2="' + (66 - (0 - bounds.min) / (bounds.max - bounds.min) * 48) + '"/>';
      const idx = byKey.get(key).i;
      let defs = '';
      if (group.channels === 4) {
        const makeStops = list => {
          let maximum = 1;
          for (const stop of list) {
            if (stop[0] > maximum) maximum = stop[0];
            if (stop[1] > maximum) maximum = stop[1];
            if (stop[2] > maximum) maximum = stop[2];
          }
          return list.map((s, i) => '<stop offset="' + (list.length === 1 ? 0 : i / (list.length - 1) * 100) + '%" stop-color="rgb(' + s.slice(0, 3).map(v => Math.round(D.clamp(v / maximum) * 255)).join(',') + ')" stop-opacity="' + D.clamp(s[3]) + '"/>').join('');
        };
        defs += '<linearGradient id="mb-grad-' + idx + '">' + makeStops(group.stops) + '</linearGradient>';
        if (state.compare === 'compare' && reference?.length) {
          defs += '<linearGradient id="mb-grad-orig-' + idx + '">' + makeStops(reference) + '</linearGradient>';
        }
      }
      const areaColor = group.channels === 1 ? 'var(--acc)' : colors[selectedChannel];
      defs += '<linearGradient id="mb-area-' + idx + '" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="' + areaColor + '" stop-opacity="0.22"/><stop offset="100%" stop-color="' + areaColor + '" stop-opacity="0"/></linearGradient>';
      svg += '<defs>' + defs + '</defs>';
      if (group.channels === 4) {
        if (state.compare === 'compare' && reference?.length) {
          svg += '<rect x="10" y="1" width="980" height="4" rx="1" fill="url(#mb-grad-orig-' + idx + ')"/>';
          svg += '<rect x="10" y="6" width="980" height="4" rx="1" fill="url(#mb-grad-' + idx + ')"/>';
        } else {
          svg += '<rect x="10" y="2" width="980" height="8" rx="2" fill="url(#mb-grad-' + idx + ')"/>';
        }
      }
      if (state.compare !== 'original') {
        const areaD = path(D.edited(group), selectedChannel, bounds);
        if (areaD) svg += '<path class="mb-area-fill" d="' + areaD + ' L990,66 L10,66 Z" fill="url(#mb-area-' + idx + ')"/>';
      }
      for (let c = 0; c < group.channels; c++) {
        const color = group.channels === 1 ? 'var(--acc)' : colors[c];
        if (reference && state.compare !== 'edited') svg += '<path class="mb-reference-line" d="' + path(reference, c, bounds) + '" style="stroke:' + color + '"/>';
        if (state.compare !== 'original') svg += '<path class="mb-value-line" d="' + path(D.edited(group), c, bounds) + '" style="stroke:' + color + ';opacity:' + (c === selectedChannel ? 1 : .48) + '"/>';
      }
      if (state.compare !== 'original') {
        const every = Math.max(1, Math.ceil(group.stops.length / 64));
        group.stops.forEach((stop, index) => {
          if (index % every && !(key === state.selected && index === state.point)) return;
          const time = group.stops.length === 1 ? 0 : index / (group.stops.length - 1);
          const selected = key === state.selected && index === state.point;
          const x = 10 + time * 980, y = 66 - (stop[selectedChannel] - bounds.min) / (bounds.max - bounds.min) * 48;
          // Round, non-scaling line caps keep each handle circular at any plot aspect ratio.
          svg += '<g class="mb-key' + (selected ? ' mb-key-selected' : '') + '" data-mb-point="' + index + '" data-mb-channel="' + selectedChannel + '" transform="translate(' + x + ' ' + y + ')">' +
            '<path class="mb-key-hit" d="M0 0h0"/><path class="mb-key-ring" d="M0 0h0"/><path class="mb-key-core" d="M0 0h0"/></g>';
        });
      }
      row.svg.innerHTML = svg;
      row.range.textContent = fmt(bounds.min) + ' … ' + fmt(bounds.max);
    }
    function showSelectionStatus() {
      get('mb-filtered-selection').hidden = !rows.get(state.selected)?.element.hidden;
    }
    function applyVisibility() {
      let count = 0;
      for (const [key, row] of rows) {
        const group = byKey.get(key).g;
        const named = D.binding(group).role;
        const category = state.filter === 'all' || state.filter === 'scalar' && group.channels === 1 ||
          state.filter === 'vector' && [2,3].includes(group.channels) || named === state.filter || !named && group.kind === state.filter;
        row.element.hidden = !category || ![label(group, byKey.get(key).i), ...(group.export_indices || [])].join(' ').toLowerCase().includes(state.query) || !!state.solo && state.solo !== key;
        row.element.classList.toggle('mb-track-hidden', state.hidden.has(key));
        row.hide.setAttribute('aria-pressed', String(state.hidden.has(key)));
        row.solo.setAttribute('aria-pressed', String(state.solo === key));
        if (!row.element.hidden) { count++; plot(key); }
      }
      get('mb-empty').hidden = !!count;
      get('mb-timeline-help').hidden = !count;
      showSelectionStatus();
      updateTime(true);
    }
    function renderRows() {
      if (drag && !drag.scrub) callbacks.endPoint?.();
      rowAbort.abort(); rowAbort=new AbortController(); drag=null;
      const rowOn=(node,name,fn)=>on(node,name,fn,{signal:rowAbort.signal});
      const container = get('mb-tracks'); container.replaceChildren(); rows.clear();
      state.order.forEach((key, orderIndex) => {
        const {g, i} = byKey.get(key), element = make('div', null, 'mb-track'); element.dataset.trackKey = key;
        const heading = make('div', null, 'mb-track-heading'), title = make('button', label(g, i), 'mb-track-select'); title.type = 'button'; title.title = label(g, i); rowOn(title,'click',()=>choose(key));
        const named=D.binding(g).role;
        const description = make('span', (named ? roleNames[named].toLowerCase() : g.kind || 'curve') + (g.channels === 4 && !named ? ' · inferred' : '') + (g.export_indices.length > 1 ? ' · ×' + g.export_indices.length : ''), 'mb-track-kind');
        const actions = make('div', null, 'mb-track-actions');
        const button = (text, name, action) => {
          const node = make('button', text); node.type = 'button'; node.setAttribute('aria-label', name + ' ' + label(g, i)); node.title = name + ' (timeline only)'; rowOn(node, 'click', action); actions.append(node); return node;
        };
        const solo = button('S', 'Isolate', () => { state.solo = state.solo === key ? '' : key; applyVisibility(); });
        const hide = button('H', 'Hide graph', () => { state.hidden.has(key) ? state.hidden.delete(key) : state.hidden.add(key); applyVisibility(); });
        const up = button('↑', 'Move up', () => move(key, -1)), down = button('↓', 'Move down', () => move(key, 1));
        up.disabled = orderIndex === 0; down.disabled = orderIndex === state.order.length - 1;
        heading.append(title, description, actions);
        const area = make('div', null, 'mb-plot-area'), svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        svg.setAttribute('viewBox', '0 0 1000 76'); svg.setAttribute('preserveAspectRatio', 'none'); svg.setAttribute('tabindex', '0');
        svg.setAttribute('role', 'img'); svg.setAttribute('aria-label', label(g, i) + '. Arrow keys select points and edit the active component.');
        const playhead = make('span', null, 'mb-playhead'), range = make('span', null, 'mb-plot-range'), readout = make('span', null, 'mb-track-value');
        playhead.setAttribute('aria-hidden', 'true'); area.append(svg, playhead, range, readout); element.append(heading, area); container.append(element);
        rows.set(key, {element, svg, hide, solo, range, readout, bounds: null});
        const scrub = event => {
          const bounds = svg.getBoundingClientRect();
          if (bounds.width) seek(((event.clientX - bounds.left) / bounds.width * 1000 - 10) / 980, true);
        };
        rowOn(svg, 'pointerdown', event => {
          if (event.button !== 0 || !event.isPrimary || drag) return;
          event.preventDefault();
          svg.focus({preventScroll:true});
          const point = event.target.closest('[data-mb-point]');
          if (point && state.compare !== 'original') {
            choose(key, Number(point.dataset.mbPoint), Number(point.dataset.mbChannel));
            callbacks.beginPoint?.(activeGroup().i, state.point, state.channel);
            const rect = svg.getBoundingClientRect();
            drag = {key, id:event.pointerId, bounds: {...rows.get(key).bounds}, top:rect.top, height:rect.height};
          } else {
            if (key !== state.selected) choose(key);
            drag = {key, id:event.pointerId, scrub:true};
            scrub(event);
          }
          svg.setPointerCapture(event.pointerId);
        });
        rowOn(svg, 'pointermove', event => {
          if (drag?.id !== event.pointerId || drag.key !== key) return;
          if (drag.scrub) return scrub(event);
          if (state.selected !== key || state.compare === 'original' || !drag.height) return;
          const y = (event.clientY - drag.top) / drag.height * 76;
          let value = drag.bounds.min + (66 - y) / 48 * (drag.bounds.max - drag.bounds.min);
          if (event.shiftKey) value = Math.round(value * 1000) / 1000;
          setValue(Number(value.toPrecision(9)));
        });
        const release = event => {
          if (drag?.id !== event.pointerId || drag.key !== key) return;
          const scrubbing = drag.scrub;
          drag = null;
          if (svg.hasPointerCapture(event.pointerId)) svg.releasePointerCapture(event.pointerId);
          if (scrubbing) updateTime(true);
          else { callbacks.endPoint?.(); plot(key); }
          schedule();
        };
        rowOn(svg, 'pointerup', release); rowOn(svg, 'pointercancel', release); rowOn(svg, 'lostpointercapture', release);
        rowOn(svg, 'keydown', event => {
          if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) return;
          event.preventDefault(); choose(key, key === state.selected ? state.point : 0);
          if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') choose(key, D.clamp(state.point + (event.key === 'ArrowRight' ? 1 : -1), 0, g.stops.length - 1));
          else if (event.key === 'Home' || event.key === 'End') choose(key, event.key === 'Home' ? 0 : g.stops.length - 1);
          else if (state.compare !== 'original') {
            const bounds = rows.get(key).bounds, step = (bounds.max - bounds.min) / (event.shiftKey ? 1000 : 100);
            setValue(Number((g.stops[state.point][state.channel] + (event.key === 'ArrowUp' ? step : -step)).toPrecision(9)));
          }
        });
      });
      applyVisibility(); refreshInspector(true);
    }
    function move(key, direction) {
      const index = state.order.indexOf(key), next = index + direction;
      if (next < 0 || next >= state.order.length) return;
      [state.order[index], state.order[next]] = [state.order[next], state.order[index]];
      renderRows();
      rows.get(key)?.element.querySelector('.mb-track-select').focus();
    }
    function renderMappings() {
      const container = get('mb-bindings'); container.replaceChildren(); mapSelects.clear();
      for (const role of D.roles) {
        const wrapper = make('label', roleNames[role], 'mb-field'), select = make('select'); select.id = 'mb-map-' + role;
        const empty = make('option', automatic.candidates[role].length > 1 ? 'Unassigned · multiple named tracks' : 'Unassigned · neutral proxy'); empty.value = ''; select.append(empty);
        groups.forEach((g, i) => {
          if (!D.allowed(role, g)) return;
          const named = D.binding(g).role === role, option = make('option', label(g, i) + (named ? ' · named' : ' · manual'));
          option.value = D.key(g); select.append(option);
        });
        select.value = state.maps[role]; on(select, 'change', () => { state.maps[role] = select.value; schedule(); });
        wrapper.append(select); container.append(wrapper); mapSelects.set(role, select);
      }
    }
    function proxyInputs(time, mode) {
      const values = {};
      for (const role of D.roles) {
        const entry = byKey.get(state.maps[role]);
        if (entry) values[role] = {sample: D.sample(sourceStops(entry.g, mode), time), group: entry.g};
      }
      return values;
    }
    function paintSide(x, width, height, mode) {
      const style = getComputedStyle(root), muted = style.getPropertyValue('--muted').trim(), ink = style.getPropertyValue('--text').trim();
      const border = style.getPropertyValue('--border').trim(), acc = style.getPropertyValue('--acc').trim() || ink;
      const mono = style.getPropertyValue('--studio-mono').trim() || 'monospace';
      context.save(); context.beginPath(); context.rect(x, 0, width, height); context.clip();
      const cx = x + width * .5, cy = height * .53;
      const scopeR = Math.max(24, Math.min(width * .38, height * .36));
      if (state.reticle) {
        // Calibrated Polar Scope Reticle: 0.5 / 1.0 rings + cardinal and 45° hairlines.
        context.strokeStyle = border; context.lineWidth = 1;
        context.globalAlpha = .72;
        for (const frac of [.5, 1]) {
          context.beginPath(); context.arc(cx, cy, scopeR * frac, 0, Math.PI * 2); context.stroke();
        }
        context.globalAlpha = .42;
        for (let deg = 0; deg < 180; deg += 45) {
          const rad = deg * Math.PI / 180;
          context.beginPath();
          context.moveTo(cx - Math.cos(rad) * (scopeR + 10), cy - Math.sin(rad) * (scopeR + 10));
          context.lineTo(cx + Math.cos(rad) * (scopeR + 10), cy + Math.sin(rad) * (scopeR + 10));
          context.stroke();
        }
        context.globalAlpha = .78;
        context.fillStyle = muted; context.font = '10px ' + mono;
        const diag = Math.SQRT1_2;
        context.fillText('0.5', cx + scopeR * .5 * diag + 3, cy - scopeR * .5 * diag - 2);
        context.fillText('1.0', cx + scopeR * diag + 3, cy - scopeR * diag - 2);
        context.globalAlpha = 1;
      } else {
        context.strokeStyle = border; context.lineWidth = 1;
        for (let gx = 24; gx < width; gx += 36) for (let gy = 24; gy < height; gy += 36) { context.fillStyle = context.strokeStyle; context.fillRect(x + gx, gy, 1, 1); }
        context.globalAlpha = .45; context.beginPath(); context.moveTo(cx - 10, cy); context.lineTo(cx + 10, cy); context.moveTo(cx, cy - 10); context.lineTo(cx, cy + 10); context.stroke(); context.globalAlpha = 1;
      }
      const global = proxyInputs(state.time, mode), rate = global.rate;
      const rangeSamples=g=>[...g.stops,...(D.original(g)||[])];
      const maxRate = rate ? Math.max(1e-12, ...rangeSamples(rate.group).map(stop => Math.max(0, stop[0]))) : 1;
      const scaleMax = global.scale ? Math.max(1e-12, ...rangeSamples(global.scale.group).flatMap(stop => stop.map(v => Math.max(0, v)))) : 1;
      const scale = Math.min(width / 360, height / 286);
      const activeSpriteKey = state.sprite === 'auto' ? SPRITE_AUTO[state.arrangement] : state.sprite;
      const spriteImg = getParticleSprite(activeSpriteKey, schedule);
      if (state.arrangement === 'ribbon') {
        // Onion-skin lifetime ribbon: 10 discrete lifetime samples (t = 0 → 1) along an arc simultaneously.
        const samples = 10, activeIdx = Math.round(D.clamp(state.time) * (samples - 1));
        const arcX = k => x + width * (.14 + (k / (samples - 1)) * .72);
        const arcY = k => cy + Math.sin(((k / (samples - 1)) - .5) * Math.PI) * -height * .16 + height * .08;
        context.save();
        context.strokeStyle = border; context.lineWidth = 1.25; context.setLineDash([4, 4]);
        context.beginPath();
        for (let k = 0; k < samples; k++) {
          const px = arcX(k), py = arcY(k);
          if (k === 0) context.moveTo(px, py); else context.lineTo(px, py);
        }
        context.stroke();
        context.restore();
        for (let k = 0; k < samples; k++) {
          const t = k / (samples - 1), inputs = proxyInputs(t, mode);
          const color = inputs.color?.sample || (inputs.emission?.sample.length >= 3 ? inputs.emission.sample : null);
          const opacity = inputs.opacity?.sample;
          const alpha = D.clamp(opacity ? (opacity.length === 4 ? opacity[3] : opacity[0]) : (color?.length === 4 ? color[3] : 1));
          const intensity = inputs.emission?.sample;
          const energy = intensity ? Math.max(0, ...(intensity.length >= 3 ? intensity.slice(0, 3) : intensity)) : 1;
          const size = inputs.scale;
          const sx = size ? D.clamp(size.sample[0] / scaleMax, 0.25, 2) : 1;
          const sy = size ? D.clamp((size.sample[1] ?? size.sample[0]) / scaleMax, 0.25, 2) : 1;
          let pigment = ink;
          if (color) { const peak = Math.max(1, ...color.slice(0, 3)); pigment = 'rgb(' + color.slice(0, 3).map(v => Math.round(D.clamp(v / peak) * 255)).join(',') + ')'; }
          const px = arcX(k), py = arcY(k), radius = (11 + (k === activeIdx ? 2 : 0)) * scale;
          context.save(); context.translate(px, py); context.scale(sx, sy);
          context.globalAlpha = Math.max(.14, alpha * Math.min(1, energy));
          if (intensity) { context.shadowColor = pigment; context.shadowBlur = Math.min(18, energy * 4) * scale; }
          context.fillStyle = pigment;
          if (!spriteImg || !drawTintedParticle(context, spriteImg, radius, pigment)) {
            context.beginPath(); context.arc(0, 0, radius, 0, Math.PI * 2); context.fill();
          }
          context.restore();
          if (k === activeIdx) {
            context.save();
            context.strokeStyle = acc; context.lineWidth = 2;
            context.beginPath(); context.arc(px, py, radius * Math.max(sx, sy) + 5, 0, Math.PI * 2); context.stroke();
            context.fillStyle = ink; context.font = '600 10px ' + mono;
            context.fillText('t=' + t.toFixed(2), px - 16, py - radius * Math.max(sx, sy) - 9);
            context.restore();
          }
        }
        context.fillStyle = muted; context.font = '11px ' + (style.getPropertyValue('--studio-font').trim() || 'sans-serif');
        if (state.compare === 'compare') context.fillText(mode === 'original' ? 'Original' : 'Edited', x + 16, 24);
        context.restore();
        return;
      }
      const count = rate ? Math.round(76 * D.clamp(rate.sample[0] / maxRate)) : 56;
      for (let i = 0; i < count; i++) {
        const seed = Math.sin((i + 1) * 127.1) * 43758.5453, rand = seed - Math.floor(seed);
        const age = state.arrangement === 'burst' ? state.time : (state.time + i / Math.max(count, 1)) % 1;
        const inputs = proxyInputs(age, mode), color = inputs.color?.sample || (inputs.emission?.sample.length >= 3 ? inputs.emission.sample : null);
        const opacity = inputs.opacity?.sample;
        let alpha = opacity ? opacity.length === 4 ? opacity[3] : opacity[0] : color?.length === 4 ? color[3] : 1;
        alpha = D.clamp(alpha);
        const intensity = inputs.emission?.sample;
        const energy = intensity ? Math.max(0, ...(intensity.length >= 3 ? intensity.slice(0, 3) : intensity)) : 1;
        const size = inputs.scale;
        const sx = size ? D.clamp(size.sample[0] / scaleMax, 0, 2) : 1;
        const sy = size ? D.clamp((size.sample[1] ?? size.sample[0]) / scaleMax, 0, 2) : 1;
        let px, py;
        if (state.arrangement === 'burst') {
          const angle = i * 2.399963, distance = (20 + age * 125) * (.45 + rand * .6) * scale;
          px = cx + Math.cos(angle) * distance; py = cy + Math.sin(angle) * distance * .7;
        } else if (state.arrangement === 'trail') {
          px = x + width * (.16 + (1 - age) * .68); py = cy + Math.sin(age * 6.2) * 34 * scale + (rand - .5) * 18 * scale;
        } else if (state.arrangement === 'smoke') {
          px = cx + Math.sin(i * 1.7 + age * 3) * (12 + age * 55) * scale; py = height * .8 - age * height * .62;
        } else {
          const angle = i * 2.399963; px = cx + Math.cos(angle) * (10 + age * 110) * scale; py = cy + Math.sin(angle) * (10 + age * 95) * scale;
        }
        if (sx <= 0 || sy <= 0 || alpha <= 0 || energy <= 0) continue;
        const radius = (state.arrangement === 'smoke' ? 15 + age * 10 : 6 + rand * 8) * scale;
        let pigment = ink;
        if (color) { const peak = Math.max(1, ...color.slice(0, 3)); pigment = 'rgb(' + color.slice(0, 3).map(value => Math.round(D.clamp(value / peak) * 255)).join(',') + ')'; }
        context.save(); context.translate(px, py); context.scale(sx, sy);
        context.globalAlpha = alpha * (state.arrangement === 'smoke' ? .28 : .8) * Math.min(1, energy);
        if (intensity) { context.shadowColor = pigment; context.shadowBlur = Math.min(22, energy * 5) * scale; }
        context.fillStyle = pigment;
        if (spriteImg && drawTintedParticle(context, spriteImg, radius, pigment)) {
          context.restore();
          continue;
        }
        if (state.arrangement === 'smoke') {
          const gradient = context.createRadialGradient(0, 0, 0, 0, 0, radius); gradient.addColorStop(0, pigment); gradient.addColorStop(1, 'transparent'); context.fillStyle = gradient;
        }
        context.beginPath(); context.arc(0, 0, radius, 0, Math.PI * 2); context.fill(); context.restore();
      }
      context.fillStyle = muted; context.font = '11px ' + (style.getPropertyValue('--studio-font').trim() || 'sans-serif');
      if (state.compare === 'compare') context.fillText(mode === 'original' ? 'Original' : 'Edited', x + 16, 24);
      context.restore();
    }
    function paint() {
      if (!context) return;
      const bounds = canvas.getBoundingClientRect(), ratio = Math.min(2, window.devicePixelRatio || 1);
      const width = Math.max(1, Math.round(bounds.width)), height = Math.max(1, Math.round(bounds.height));
      if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) { canvas.width = Math.round(width * ratio); canvas.height = Math.round(height * ratio); }
      context.setTransform(ratio, 0, 0, ratio, 0, 0); context.clearRect(0, 0, width, height);
      if (state.compare === 'compare') {
        paintSide(0, width / 2, height, 'original'); paintSide(width / 2, width / 2, height, 'edited');
        context.strokeStyle = getComputedStyle(root).getPropertyValue('--border'); context.beginPath(); context.moveTo(width / 2, 0); context.lineTo(width / 2, height); context.stroke();
      } else paintSide(0, width, height, state.compare === 'original' ? 'original' : 'edited');
      const assigned = D.roles.filter(role => state.maps[role]);
      get('mb-preview-caption').textContent = assigned.length ? assigned.map(role => roleNames[role] + (automatic.candidates[role].includes(state.maps[role]) ? ' · named' : ' · manual')).join('   /   ') : 'Neutral proxy · assign inputs to preview curve values';
      const prompt = get('mb-stage-prompt');
      if (prompt) {
        const needsColor = !state.maps.color && !state.maps.emission;
        const canBindSelected = (() => {
          const entry = activeGroup();
          return entry && (D.allowed('color', entry.g) || D.allowed('emission', entry.g));
        })();
        const hasAnyColor = groups.some(g => D.allowed('color', g) || D.allowed('emission', g));
        const shouldHide = !(needsColor && hasAnyColor);
        if (prompt.hidden !== shouldHide) prompt.hidden = shouldHide;
        if (!shouldHide) {
          const nextPromptText = automatic.candidates.color.length > 1
            ? 'Choose which colour track to preview.'
            : 'Choose a colour track to preview.';
          const promptTextEl = get('mb-stage-prompt-text');
          if (promptTextEl.textContent !== nextPromptText) promptTextEl.textContent = nextPromptText;
          const nextBindText = canBindSelected ? 'Preview selected track' : 'Preview first colour track';
          const bindEl = get('mb-stage-bind');
          if (bindEl.textContent !== nextBindText) bindEl.textContent = nextBindText;
        }
      }
    }
    function frame(now) {
      raf = 0; if (!visible()) { last = 0; return; }
      if (state.playing && last) {
        state.time += Math.min(.1, (now - last) / 1000) * state.speed / state.duration;
        if (state.time >= 1) { if (state.loop) state.time %= 1; else { state.time = 1; setPlaying(false); } }
      }
      last = now; updateTime(); paint(); if (state.playing) schedule();
    }
    on(get('mb-play'), 'click', () => setPlaying(!state.playing));
    on(get('mb-stage-bind'), 'click', () => {
      const entry = activeGroup();
      const target = entry && (D.allowed('color', entry.g) || D.allowed('emission', entry.g))
        ? entry.g
        : groups.find(g => D.allowed('color', g)) || groups.find(g => D.allowed('emission', g));
      if (!target) return;
      const role = D.allowed('color', target) ? 'color' : 'emission';
      const key = D.key(target);
      state.maps[role] = key;
      const select = mapSelects.get(role);
      if (select) select.value = key;
      schedule();
    });
    on(get('mb-back'), 'click', () => seek(state.time - 1 / (state.duration * 60)));
    on(get('mb-forward'), 'click', () => seek(state.time + 1 / (state.duration * 60)));
    on(get('mb-loop'), 'change', event => { state.loop = event.target.checked; });
    on(get('mb-speed'), 'change', event => { state.speed = Number(event.target.value); });
    on(get('mb-duration'), 'change', event => { const value = Number(event.target.value); if (value >= .1 && value <= 60) state.duration = value; else event.target.value = state.duration; updateTime(true); });
    on(get('mb-arrangement'), 'change', event => { state.arrangement = event.target.value; schedule(); });
    on(get('mb-sprite'), 'change', event => { state.sprite = event.target.value; schedule(); });
    on(get('mb-reticle'), 'click', () => {
      state.reticle = !state.reticle;
      get('mb-reticle').setAttribute('aria-pressed', String(state.reticle));
      schedule();
    });
    on(get('mb-scrub'), 'input', event => seek(Number(event.target.value), true));
    on(get('mb-scrub'), 'change', () => updateTime(true));
    on(get('mb-zoom'), 'change', event => {
      root.style.setProperty('--mb-track-height', 64 * Number(event.target.value) + 'px');
      rows.get(state.selected)?.element.scrollIntoView({block:'nearest', behavior:'instant'});
    });
    on(get('mb-point'), 'input', event => { const value = Number(event.target.value); if (Number.isInteger(value) && value >= 1) choose(state.selected, value - 1); });
    on(get('mb-point'), 'change', () => {
      refreshInspector(false, true);
      if (root.dataset.activeTool === 'colour') seek(state.point / Math.max(1, activeGroup().g.stops.length - 1));
    });
    on(get('mb-channel'), 'change', event => choose(state.selected, state.point, Number(event.target.value)));
    on(get('mb-value'), 'input', event => { if (event.target.value.trim()) setValue(Number(event.target.value)); });
    on(get('mb-value'), 'change', () => { if (!get('mb-value').value.trim()) refreshInspector(); });
    for (const [id, mode, point] of [['mb-reset-point', 'saved', true], ['mb-original-point', 'original', true], ['mb-reset-track', 'saved', false], ['mb-original-track', 'original', false]]) {
      on(get(id), 'click', () => { const {i} = activeGroup(); callbacks.restore(i, mode, point ? state.point : null, state.channel); get('mb-edit-note').textContent = ''; });
    }
    on(get('mb-track-search'), 'input', event => { state.query = event.target.value.toLowerCase(); applyVisibility(); });
    on(get('mb-track-filter'), 'change', event => { state.filter = event.target.value; applyVisibility(); });
    on(get('mb-show-all'), 'click', () => { state.hidden.clear(); state.solo = ''; state.query = ''; state.filter = 'all'; get('mb-track-search').value = ''; get('mb-track-filter').value = 'all'; applyVisibility(); });
    on(get('mb-all-controls'), 'change', () => refreshInspector());
    for (const button of root.querySelectorAll('[data-mb-compare]')) on(button, 'click', () => {
      state.compare = button.dataset.mbCompare;
      for (const other of root.querySelectorAll('[data-mb-compare]')) other.setAttribute('aria-pressed', String(other === button));
      get('mb-value').disabled = state.compare === 'original';
      legacy.inert = state.compare === 'original';
      get('mb-reset-point').disabled=get('mb-reset-track').disabled=state.compare==='original';
      get('mb-original-point').disabled=state.compare==='original' || !D.original(activeGroup().g);
      get('mb-original-track').disabled=state.compare==='original' || !activeGroup().g.original_stops;
      refreshInspector();
      for (const key of rows.keys()) plot(key); updateTime(true); schedule();
    });
    on(root, 'keydown', event => {
      if (event.code === 'Space' && !event.target.closest('input, select, textarea, button, summary')) { event.preventDefault(); setPlaying(!state.playing); }
    });
    const resize = new ResizeObserver(schedule); resize.observe(canvas.parentElement);
    const visibility = new MutationObserver(visibilityChanged); visibility.observe(document.body, {attributes: true, attributeFilter: ['class', 'hidden'], subtree: true});
    const theme = new MutationObserver(schedule); theme.observe(document.documentElement, {attributes: true, attributeFilter: ['data-theme', 'style']});
    on(document, 'visibilitychange', visibilityChanged);
    get('mb-speed').value = state.speed; get('mb-duration').value = state.duration; get('mb-loop').checked = state.loop; get('mb-arrangement').value = state.arrangement; get('mb-sprite').value = state.sprite;
    get('mb-reticle').setAttribute('aria-pressed', String(state.reticle));
    window.AtelierCompare?.bind({original:root.querySelector('[data-mb-compare="original"]'),
      edited:root.querySelector('[data-mb-compare="edited"]'), compare:root.querySelector('[data-mb-compare="compare"]'),
      surfaces:[canvas, get('mb-scrub')]});
    const originalsAvailable = groups.every(g => D.original(g));
    if (!originalsAvailable) root.querySelectorAll('[data-mb-compare]:not([data-mb-compare="edited"])').forEach(button => { button.disabled = true; button.title = 'Original LUT samples are unavailable'; });
    get('mb-unsupported').textContent = (editor.unsupportedExports?.length || 0) + ' exports have no supported LUT. ' + (editor.unmatchedEdits || 0) + ' saved edit groups are unavailable and are preserved; restore the entire effect to clear them.';
    const rail = window.AtelierViewerRail.mount(root, {
      controls:get('mb-inspector'), label:'Effect tools', tools:options, onChange:switchTool,
      initial:previous.tool ?? (activeGroup().g.channels === 4 ? 'colour' : 'tracks'),
    });
    // At high zoom the controls fill the available width. Keep graphs reachable
    // alongside the selected value, using the same elements and event handlers.
    const timeline = get('mb-timeline-panel'), workspace = root.querySelector('.mb-workspace');
    function placeTimeline() {
      const narrow = root.clientWidth <= 675;
      const parent = narrow ? get('mb-inspector') : workspace;
      if (timeline.parentNode === parent) return;
      if (narrow) get('mb-inspector').querySelector('.editor-heading').after(timeline);
      else workspace.append(timeline);
    }
    const layout = new ResizeObserver(placeTimeline);
    layout.observe(root); placeTimeline();
    renderMappings(); renderRows(); updateTime(true); schedule();
    current = {
      sync(index, { forceValue = false } = {}) {
        if (disposed) return;
        if (index == null) for (const key of rows.keys()) plot(key); else if (groups[index]) plot(D.key(groups[index]));
        refreshInspector(false, forceValue); updateTime(true); schedule();
      },
      destroy() {
        if (drag && !drag.scrub) callbacks.endPoint?.();
        for (const entry of spriteCache.values()) entry.listeners?.delete(schedule);
        disposed = true; remember();
        views.get(owner).tool = rail.active;
        document.getElementById('vfx-close').before(lens);
        rail.destroy(); cancelAnimationFrame(raf); compareDetent?.destroy?.(); channelDetent?.destroy();
        abort.abort(); rowAbort.abort(); resize.disconnect(); layout.disconnect(); visibility.disconnect(); theme.disconnect(); rows.clear(); root.remove();
      },
    };
    return current;
  }
  function destroy() { current?.destroy(); current = null; }
  window.AtelierMotionboard = Object.freeze({mount, destroy, sync: (index, options) => current?.sync(index, options)});
})();
