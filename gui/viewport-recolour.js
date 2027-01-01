// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Recolour texture: blend a colour into a part's base-colour map, previewed live on the model and
// saved as an ordinary edited PNG (handlers/texture_recolour.py). The preview is never an edit:
// it lives only on the model until Apply, and choosing another part puts the map back.
import * as THREE from 'three';
import { addColourRegionHelp } from './viewport-colour-help.js';

const MODES = [['color','Colour'],['hue','Hue'],['multiply','Multiply'],['screen','Screen'],['overlay','Overlay'],['soft_light','Soft light']];
const STRAIGHT = [[0,0],[1,1]];
const PRESETS = [['Lighter',[[0,0],[.5,.65],[1,1]]],['Darker',[[0,0],[.5,.35],[1,1]]],
  ['More contrast',[[0,0],[.25,.17],[.75,.83],[1,1]]],['Less contrast',[[0,.08],[.5,.5],[1,.92]]]];
const MAX_POINTS = 8, GAP = .03;
const MAX_REGIONS = 6, DEFAULT_TOLERANCE = .35, DEFAULT_REGION_MODE = 'hue';
const SVG = 'http://www.w3.org/2000/svg';
const stillMedia = typeof matchMedia === 'function' ? matchMedia('(prefers-reduced-motion: reduce), (forced-colors: active)') : null;
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
// The server also accepts legacy requests with no review. This editor must
// always return the identity of the preview or replacement it actually showed.
const validReview = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
const round = v => Math.round(v * 1000) / 1000;
const isRegionSpec = spec => Array.isArray(spec?.regions) && spec.regions.length > 0;
const cloneRegion = r => ({
  source: String(r.source || '#808080').toUpperCase(),
  colour: String(r.colour || r.source || '#808080').toUpperCase(),
  mode: MODES.some(([m]) => m === r.mode) ? r.mode : DEFAULT_REGION_MODE,
  strength: typeof r.strength === 'number' ? r.strength : 1,
  tolerance: typeof r.tolerance === 'number' ? r.tolerance : DEFAULT_TOLERANCE,
});
// A sampled swatch is a candidate until its target or blend changes. Its hue alone
// can tint nearby colours, even when source and target have the same hex value.
const makeRegion = hex => ({...cloneRegion({source: hex, colour: hex}), candidate: true});

// The curve through `points` as y(x): a monotone cubic (Fritsch-Carlson), the same maths
// handlers/texture_recolour.py bakes with, so the drawn line is the one the texture gets.
export function curveAt(points) {
  const xs = points.map(p => p[0]), ys = points.map(p => p[1]), n = points.length;
  const d = xs.slice(1).map((x, k) => (ys[k + 1] - ys[k]) / (x - xs[k]));
  const m = xs.map((_, k) => k === 0 ? d[0] : k === n - 1 ? d[n - 2] : d[k - 1] * d[k] > 0 ? (d[k - 1] + d[k]) / 2 : 0);
  for (let k = 0; k < n - 1; k++) {
    if (d[k] === 0) { m[k] = m[k + 1] = 0; continue; }
    const a = m[k] / d[k], b = m[k + 1] / d[k], s = a * a + b * b;
    if (s > 9) { const t = 3 / Math.sqrt(s); m[k] = t * a * d[k]; m[k + 1] = t * b * d[k]; }
  }
  return x => {
    let k = 0; while (k < n - 2 && x >= xs[k + 1]) k++;
    const h = xs[k + 1] - xs[k], t = (x - xs[k]) / h;
    const y = (2*t**3 - 3*t**2 + 1) * ys[k] + (t**3 - 2*t**2 + t) * h * m[k] + (3*t**2 - 2*t**3) * ys[k + 1] + (t**3 - t**2) * h * m[k + 1];
    return Math.min(1, Math.max(0, y));
  };
}

function curvePath(points, size = 100) {
  const y = curveAt(points);
  return Array.from({length:65}, (_, i) => `${i ? 'L' : 'M'}${(i / 64 * size).toFixed(2)} ${((1 - y(i / 64)) * size).toFixed(2)}`).join('');
}

function svg(tag, attrs = {}) {
  const node = document.createElementNS(SVG, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  return node;
}

function icon(name) {
  const node = document.createElement('i'); node.dataset.lucide = name; node.setAttribute('size', '18'); return node;
}

function iconButton(className, name, text) {
  const button = document.createElement('button'); button.type = 'button'; button.className = className;
  const label = document.createElement('span'); label.textContent = text;
  button.append(icon(name), label); return button;
}

// Presets for one click, and the line itself for anything else: drag a point, click the line
// to add one, double-click (or Delete) to remove it. Arrow keys move the focused point.
function curveEditor(initial, view, onChange) {
  let points = initial.map(p => [...p]);
  const box = document.createElement('div'); box.className = 'vp-curve';
  const presets = document.createElement('div'); presets.className = 'vp-curve-presets';
  const buttons = PRESETS.map(([label, shape]) => {
    const button = document.createElement('button'); button.type = 'button'; button.className = 'vp-curve-preset';
    button.dataset.preset = label;
    const glyph = svg('svg', {viewBox:'0 0 20 20', width:'20', height:'20', 'aria-hidden':'true'});
    glyph.append(svg('path', {d:'M2 18L18 2', class:'vp-curve-glyph-base'}),
      svg('path', {d:curvePath(shape, 16), transform:'translate(2 2)', class:'vp-curve-glyph-line'}));
    const text = document.createElement('span'); text.textContent = label;
    button.append(glyph, text);
    button.addEventListener('click', () => { set(shape); pulseTracer(); });
    return [shape, button];
  });
  presets.append(...buttons.map(([, button]) => button));

  const graph = svg('svg', {viewBox:'-4 -4 108 108', class:'vp-curve-graph', role:'group',
    'aria-label':'Brightness curve. Drag a point, or click the line to add one.'});
  const frame = svg('rect', {x:0, y:0, width:100, height:100, class:'vp-curve-frame'});
  const grid = svg('path', {d:'M25 0V100M50 0V100M75 0V100M0 25H100M0 50H100M0 75H100', class:'vp-curve-grid'});
  const diagonal = svg('path', {d:'M0 100L100 0', class:'vp-curve-diagonal'});
  const line = svg('path', {class:'vp-curve-line'});
  const tracer = svg('path', {class:'vp-curve-tracer', pathLength:'1', 'aria-hidden':'true'});
  const handles = svg('g');
  graph.append(frame, grid, diagonal, line, tracer, handles);
  const pulseTracer = () => window.AtelierAIMotion?.pulseClass?.(tracer, 'is-tracing', 500);
  const scale = document.createElement('div'); scale.className = 'vp-curve-scale';
  scale.innerHTML = '<span>Shadows</span><span>Highlights</span>';
  const hint = document.createElement('p'); hint.className = 'vp-curve-hint';
  hint.textContent = 'Drag a point up to lighten, down to darken. Click the line to add a point; double-click a point to remove it.';

  const reset = iconButton('vp-curve-reset', 'rotate-ccw', 'Straighten curve');
  reset.addEventListener('click', () => { set(STRAIGHT); pulseTracer(); });
  // The graph is for fine-tuning: the presets cover most needs and the inspector is short, so it
  // stays folded unless asked for or the curve is already one no preset matches.
  const custom = document.createElement('details'); custom.className = 'vp-curve-custom';
  custom.open = view.open || !(same(points, STRAIGHT) || PRESETS.some(([, shape]) => same(shape, points)));
  custom.addEventListener('toggle', () => { view.open = custom.open; });
  const summary = document.createElement('summary');
  const summaryText = document.createElement('span'); summaryText.textContent = 'Edit curve by hand';
  summary.append(icon('pencil'), summaryText, icon('chevron-down'));
  custom.append(summary, graph, scale, hint);
  box.append(presets, reset, custom);

  let dragging = -1;
  function draw(focus = -1) {
    const d = curvePath(points);
    line.setAttribute('d', d);
    tracer.setAttribute('d', d);
    handles.replaceChildren(...points.map(([x, y], index) => {
      const handle = svg('circle', {cx:x * 100, cy:(1 - y) * 100, r:4.5, class:'vp-curve-point', tabindex:'0', role:'slider',
        'aria-label': index === 0 ? 'Darkest point' : index === points.length - 1 ? 'Lightest point' : `Curve point ${index}`,
        'aria-valuemin':'0', 'aria-valuemax':'100', 'aria-valuenow':String(Math.round(y * 100))});
      handle.dataset.index = index;
      if (index === dragging) handle.classList.add('is-dragging');
      return handle;
    }));
    if (focus >= 0) handles.children[focus]?.focus();
    for (const [shape, button] of buttons) button.setAttribute('aria-pressed', String(same(shape, points)));
    reset.hidden = same(points, STRAIGHT);
  }
  function set(next, focus) { points = next.map(([x, y]) => [round(x), round(y)]); draw(focus); onChange(points); }
  function at(event) {
    const r = graph.getBoundingClientRect(), unit = r.width / 108;
    return [Math.min(1, Math.max(0, (event.clientX - r.left) / unit / 100 - .04)),
            Math.min(1, Math.max(0, 1 - ((event.clientY - r.top) / unit / 100 - .04)))];
  }
  function move(index, x, y) {
    const next = points.map(p => [...p]), last = next.length - 1;
    next[index] = [index === 0 ? 0 : index === last ? 1 : Math.min(next[index + 1][0] - GAP, Math.max(next[index - 1][0] + GAP, x)),
                   Math.min(1, Math.max(0, y))];
    return next;
  }
  function remove(index, focus) {
    if (index > 0 && index < points.length - 1) set(points.filter((_, i) => i !== index), focus);
  }

  graph.addEventListener('pointerdown', event => {
    if (event.button !== 0) return;
    let index = Number(event.target.dataset?.index ?? -1);
    if (index < 0) {
      const [x, y] = at(event);
      if (points.length >= MAX_POINTS || x < GAP || x > 1 - GAP || points.some(p => Math.abs(p[0] - x) < GAP)) return;
      index = points.findIndex(p => p[0] > x);
      set([...points.slice(0, index), [x, y], ...points.slice(index)]);
    }
    dragging = index;
    handles.children[dragging]?.classList.add('is-dragging');
    graph.setPointerCapture(event.pointerId); event.preventDefault();
  });
  graph.addEventListener('pointermove', event => {
    if (dragging < 0) return;
    const [x, y] = at(event); set(move(dragging, x, y));
  });
  const stop = () => {
    if (dragging < 0) return;
    handles.children[dragging]?.classList.remove('is-dragging');
    dragging = -1;
    pulseTracer();
  };
  graph.addEventListener('pointerup', stop); graph.addEventListener('pointercancel', stop);
  graph.addEventListener('dblclick', event => remove(Number(event.target.dataset?.index ?? -1)));
  graph.addEventListener('keydown', event => {
    const index = Number(event.target.dataset?.index ?? -1); if (index < 0) return;
    const step = event.shiftKey ? .05 : .01, [x, y] = points[index];
    const moves = {ArrowUp:[0, step], ArrowDown:[0, -step], ArrowRight:[step, 0], ArrowLeft:[-step, 0]};
    if (moves[event.key]) { set(move(index, x + moves[event.key][0], y + moves[event.key][1]), index); event.preventDefault(); }
    else if (event.key === 'Delete' || event.key === 'Backspace') { remove(index, index - 1); event.preventDefault(); }
  });
  draw();
  return box;
}

export function createViewportRecolour(api) {
  const drafts = new Map();       // material -> whole recipe OR {regions, curve}
  const states = new Map();       // texture game_rel -> server state (recipe, edited, token…)
  const tabMode = new Map();      // material -> 'whole' | 'regions'
  const detections = new Map();   // original diffuse -> one detection result per loaded model
  let autoDetection = null, modelScope;
  const regionRows = new Map();   // material -> [{source, colour, mode, strength, tolerance}, ...]
  let stateRequest = null;        // read shared by all rebuilds for the current texture
  let preview = null;             // the texture currently displayed on the model
  let previewRequest = null;
  let panel = null;
  let pickingTarget = null;       // {name, info, texture} when 3D/diffuse pick mode is active
  let savePulse = null;          // one fresh, verified save in the current panel session
  const savingKeys = new Map(); // exact submitted recipe, not the next draft
  const undoSteps = [];          // only this panel's unsaved gestures
  let paused = null;             // other mode, same part and texture. Never keep a GPU map here.
  let gesture = null;
  let stopPulse = () => {};
  let saveFailure = null;
  let transientNote = null;       // {name, text} carried across one panel rebuild
  let revealDetected = null;      // {name, fromIndex} for freshly detected regions cascade
  let justPicked = null;          // {name, hex} for freshly sampled 3D/diffuse pick ring
  let revision = 0, session = 0, pickRevision = 0, timer = 0;
  const curveView = {open:false, toneOpen:false};

  const textureOf = info => info?.texture_roles?.basecolor;
  const eligible = info => !!textureOf(info) && !info.dyeable && !info.eye_preview && !info.texture_urls?.basecolor;

  function cancelDetection(keep = null) {
    if (!autoDetection || autoDetection.key === keep) return;
    cancelAnimationFrame(autoDetection.frame);
    autoDetection.controller.abort();
    autoDetection = null;
  }

  function detectionScope() {
    const scope = api.modelScope?.();
    if (modelScope !== scope) {
      modelScope = scope;
      cancelDetection();
      detections.clear();
      tabMode.clear();
    }
  }

  async function findColours(texture, signal) {
    const response = await api.fetch('/api/texture_recolour/detect', {method:'POST',
      headers:{'Content-Type':'application/json'}, body:JSON.stringify({game_rel:texture}), signal});
    const data = await response.json().catch(() => ({}));
    if (!response.ok || !data.ok) throw Error(data.error || 'Could not detect colours.');
    return Array.isArray(data.colours)
      ? data.colours.filter(hex => /^#[0-9a-f]{6}$/i.test(hex)).map(hex => hex.toUpperCase()) : [];
  }

  function queueDetection(name, texture, warm) {
    detectionScope();
    const key = stateKey(texture);
    if (tabMode.get(key) === 'whole' || detections.has(key) || autoDetection?.key === key) return;
    cancelDetection();
    const work = {key, warm, controller:new AbortController(), frame:0};
    autoDetection = work;
    // Yield through a paint: geometry and its real diffuse get a frame before the read.
    work.frame = requestAnimationFrame(() => {
      work.frame = requestAnimationFrame(async () => {
        if (autoDetection !== work || !api.sourceReady?.(name, texture)) {
          if (autoDetection === work) autoDetection = null;
          return;
        }
        try {
          const colours = await findColours(texture, work.controller.signal);
          if (autoDetection !== work) return;
          detections.set(key, [...new Set(colours)].slice(0, MAX_REGIONS));
        } catch {
          if (autoDetection !== work) return;
          // Keep automatic discovery quiet on missing/unreadable originals. Manual Detect can retry.
          detections.set(key, []);
        } finally {
          if (autoDetection === work) {
            autoDetection = null;
            if (panel?.key === key && panel.tab === 'regions' && !regionRows.get(panel.name)?.length
              && !drafts.has(panel.name) && !pickingTarget && detections.get(key)?.length
              && !panel.box?.contains(document.activeElement)) {
              revealDetected = {name: panel.name, fromIndex: 0};
              api.rebuild();
            }
          }
        }
      });
    });
  }

  function sourceLoaded(name, texture, warm = false) {
    detectionScope();
    if (panel) {
      if (panel.name !== name || panel.key !== stateKey(texture) || panel.tab !== 'regions'
        || !panel.autoEligible || regionRows.get(name)?.length || drafts.has(name) || pickingTarget) return;
    } else if (!warm) return;
    if (api.sourceReady?.(name, texture)) queueDetection(name, texture, warm);
  }

  function syncPickUi() {
    const active = !!pickingTarget;
    document.getElementById('viewport-stage')?.classList.toggle('is-picking-colour', active);
    document.getElementById('viewport-box')?.classList.toggle('is-picking-colour', active);
    if (panel?.pickBtn) {
      panel.pickBtn.setAttribute('aria-pressed', String(active));
      const label = panel.pickBtn.querySelector('span');
      if (label) label.textContent = active ? 'Cancel pick' : 'Pick from model';
    }
    api.pickChanged?.(active);
  }

  function setPicking(target) {
    pickingTarget = target;
    syncPickUi();
  }

  function cancelPick() {
    pickRevision++;
    if (!pickingTarget) return;
    setPicking(null);
    const status = panel?.status;
    if (status && (status.textContent.startsWith('Click a colour') || status.textContent === 'Sampling colour…')) {
      status.textContent = '';
    }
  }

  function syncStateLabel(controls) {
    const {name, key, previewLabel, heading} = controls;
    const draft = drafts.get(name);
    const failed = saveFailure?.key === key && saveFailure.draft === draft;
    const saved = states.get(key);
    const state = failed ? 'failed' : savingKeys.has(key) && (!draft || savingKeys.get(key) === draft) ? 'saving'
      : draft ? (preview?.draft === draft ? 'preview' : 'draft')
      : saved?.recipe ? 'saved' : saved?.edited ? 'edited' : saved ? 'original' : '';
    previewLabel.dataset.state = state;
    const label = {preview:api.guided?.() ? '' : 'Preview only', draft:'Unsaved', saved:'Applied to project', failed:api.guided?.() ? '' : 'Failed',
      saving:'Saving recolour…', edited:'Edited texture', original:'Original texture'}[state] || '';
    if (controls.undo) {
      controls.undo.hidden = !draft;
      controls.undo.disabled = savingKeys.has(key) || !undoSteps.length;
    }
    if (previewLabel.textContent !== label) previewLabel.textContent = label;
    previewLabel.title = state === 'preview' ? 'Click Apply recolour (or press Ctrl+S) to save to your project.' : '';
    if (draft) stopPulse();
    if (state === 'saved' && savePulse?.key === key && savePulse.name === name) {
      const fresh = performance.now() - savePulse.at < 2000;
      savePulse = null; // Never replay when the panel rebuilds or the texture reopens.
      const mode = window.AtelierMotionPolicy?.mode();
      if (fresh && !stillMedia?.matches && (mode === 'full' || mode === 'calm')) {
        // The workspace header remains visible when the inspector scrolls.
        const target = api.pulseTarget ? api.pulseTarget() : heading;
        if (!target) return;
        stopPulse();
        const clear = event => {
          if (event.target === target && event.animationName === 'vp-worklight-fade') stopPulse();
        };
        stopPulse = () => {
          target.removeEventListener('animationend', clear);
          target.removeEventListener('animationcancel', clear);
          target.removeAttribute('data-worklight');
          stopPulse = () => {};
        };
        target.addEventListener('animationend', clear);
        target.addEventListener('animationcancel', clear);
        target.dataset.worklight = mode;
        window.AtelierAIMotion?.pulseClass?.(previewLabel, 'is-saved-pop', 540);
      }
    }
  }

  function refreshPreviewLabel() {
    if (panel) syncStateLabel(panel);
    api.previewChanged?.();
  }

  const stateKey = texture => `${api.project?.() || ''}:${texture}`;
  const disposeTex = tex => {
    if (!tex) return;
    if (api.retireTexture) api.retireTexture(tex);
    else tex.dispose?.();
  };

  function restoreMap() {
    if (!preview) return;
    for (const material of api.materials(preview.name)) {
      if (material.map === preview.texture) { material.map = api.baseline(preview.name) || null; material.needsUpdate = true; }
    }
    disposeTex(preview.texture);
    preview = null;
    refreshPreviewLabel();
  }

  // The panel rebuilds often; only a part other than `keep` loses its draft and preview.
  function discard(keep = null, preserveWarm = false) {
    detectionScope();
    const switching = keep === null || (panel && panel.name !== keep) || (pickingTarget && pickingTarget.name !== keep);
    if (switching) paused = null;
    if (switching) { undoSteps.length = 0; gesture = null; session++; stateRequest = null; savePulse = null; saveFailure = null; revealDetected = null; justPicked = null; stopPulse(); }
    if (pickingTarget && pickingTarget.name !== keep) setPicking(null);
    if (panel?.name !== keep) {
      api.taskRail?.setApply(null);
      panel?.footer?.replaceChildren();
      panel = null;
    }
    if (transientNote && transientNote.name !== keep) transientNote = null;
    if (preview && preview.name !== keep) restoreMap();
    for (const name of [...drafts.keys()]) if (name !== keep) drafts.delete(name);
    for (const name of [...regionRows.keys()]) if (name !== keep) regionRows.delete(name);
    if (keep === null) {
      states.clear();
      if (!preserveWarm || !autoDetection?.warm) cancelDetection();
    }
    if (!keep || !drafts.has(keep)) { clearTimeout(timer); revision++; }
  }

  function showPreview(name, info, draft, ticket) {
    const key = stateKey(textureOf(info));
    if (previewRequest?.ticket === ticket && previewRequest.key === key &&
        previewRequest.name === name && previewRequest.draft === draft) return previewRequest.promise;
    const task = previewRequest = {name, key, draft, ticket};
    task.promise = loadPreview(name, info, draft, ticket, key).finally(() => {
      if (previewRequest === task) previewRequest = null;
    });
    return task.promise;
  }

  async function loadPreview(name, info, draft, ticket, key) {
    const current = () => ticket === revision && drafts.get(name) === draft && stateKey(textureOf(info)) === key;
    if (!current()) return;
    if (panel?.name === name && panel.apply && !panel.apply.disabled) panel.status.textContent = 'Preparing preview…';
    const targetHex = isRegionSpec(draft) ? (draft.regions[draft.regions.length - 1]?.colour || '') : (draft.colour || '');
    if (panel?.name === name && panel.feedback) {
      if (targetHex) panel.feedback.style.setProperty('--bake-target', targetHex);
      panel.feedback.classList.add('is-baking');
    }
    try {
      const response = await api.fetch('/api/texture_recolour/preview', {method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({game_rel:textureOf(info), ...draft})});
      if (!response.ok) throw Error((await response.json().catch(() => ({}))).error || 'Preview unavailable');
      const review = response.headers?.get?.('X-Atelier-Recolour');
      if (!validReview(review)) throw Error('The preview could not be verified. Try again.');
      const url = URL.createObjectURL(await response.blob());
      let texture;
      try { texture = await api.loader.loadAsync(url); } finally { URL.revokeObjectURL(url); }
      if (!current()) { texture.dispose(); return; }
      texture.colorSpace = THREE.SRGBColorSpace; texture.flipY = false;
      texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
      const previous = preview?.name === name ? preview.texture : null;
      if (preview && preview.name !== name) restoreMap();
      for (const material of api.materials(name)) { material.map = texture; material.needsUpdate = true; }
      disposeTex(previous);
      preview = {name, texture, draft, key, review};
      api.retint(name);
      refreshPreviewLabel();
      if (panel?.name === name && panel.apply && !panel.apply.disabled) panel.status.textContent = '';
    } catch (error) {
      if (ticket === revision && panel?.name === name && panel.apply && !panel.apply.disabled) panel.status.textContent = error.message;
    } finally {
      if (ticket === revision && panel?.name === name) panel.feedback?.classList.remove('is-baking');
    }
  }

  // The texture loader is decorative. The live feedback beside Apply carries the result.
  function working(status) {
    try { return window.AtelierMaterialSaveFeedback?.saving(status, () => status.isConnected, 'texture') || (() => {}); }
    catch (_) { return () => {}; }
  }

  async function apply(name, info, controls, replace = false, confirmation = null) {
    const draft = drafts.get(name);
    const key = controls.key, startedIn = session, scope = api.modelScope?.();
    if (!draft || savingKeys.has(key)) return;
    const current = () => session === startedIn && panel?.key === key && panel.name === name &&
      stateKey(textureOf(info)) === key && api.modelScope?.() === scope;
    const displayed = () => preview?.name === name && preview.key === key && preview.draft === draft;
    if (!current()) return;
    savingKeys.set(key, draft); gesture = null;
    cancelPick();
    clearTimeout(timer);
    saveFailure = null;
    controls.apply.disabled = true; controls.status.textContent = '';
    refreshPreviewLabel();
    let stopWorking = working(controls.message);
    const flightOrigin = (() => {
      const motion = window.AtelierAssetHandoff;
      if (!motion?.enabled?.()) return null;
      return motion.visiblePoint?.(controls.apply) || motion.visiblePoint?.(controls.heading) || null;
    })();
    let saved = false, completed = false;
    try {
      // Ctrl+S can arrive inside the preview debounce or while the image is loading.
      if (!displayed()) await showPreview(name, info, draft, revision);
      if (!current() || drafts.get(name) !== draft) return;
      if (!displayed()) throw Error('Preview the current texture again before applying this recolour.');
      const review = replace ? confirmation : preview.review;
      if (!validReview(review)) throw Error('The preview could not be verified. Try again.');
      if (!replace && api.confirmImpact) {
        const approved = await api.confirmImpact(textureOf(info));
        if (!approved || !current() || drafts.get(name) !== draft || stateKey(textureOf(info)) !== key) {
          if (current()) panel.status.textContent = 'Recolour not applied.';
          return;
        }
      }
      if (!current() || drafts.get(name) !== draft || !displayed()) return;
      const result = await api.fetch('/api/texture_recolour', {method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({game_rel:textureOf(info), ...draft, replace, review})}).then(r => r.json());
      stopWorking(); stopWorking = () => {};
      if (result.stale) {
        if (!current() || drafts.get(name) !== draft) return;
        restoreMap();
        await showPreview(name, info, draft, ++revision);
        if (current() && drafts.get(name) === draft) {
          panel.status.textContent = result.error || 'The texture changed. Check the preview before applying it again.';
        }
        return;
      }
      if (result.needs_replace) {
        if (replace || !validReview(result.review)) throw Error('The texture changed. Review the replacement again.');
        if (!current() || drafts.get(name) !== draft) return;
        const ok = await window.AtelierDialog.confirm({title:'Replace edited texture?', confirmLabel:'Replace', tone:'danger',
          body:'This texture has edits made another way, such as painting or a replacement. Recolouring replaces them with the game texture plus this colour.'});
        if (ok && current() && drafts.get(name) === draft) {
          savingKeys.delete(key);
          return await apply(name, info, controls, true, result.review);
        }
        if (current()) panel.status.textContent = 'Recolour not applied.';
        return;
      }
      if (!result.ok) throw Error(result.error || 'Could not save the recolour');
      saved = true;
      if (stateRequest?.key === key) stateRequest = null;
      if (stateKey(textureOf(info)) !== key) return; // The original project saved; don't touch the new one.
      states.set(key, {...states.get(key), recipe:result.recipe || draft, edited:true, hand_edited:false, token:result.token});
      // Keep any newer draft, including a preview still being prepared while the write settles.
      try { await api.applied(textureOf(info), result.ver); }
      catch (error) { console.warn('Could not refresh the saved recolour on the model', error); }
      if (current()) {
        // Undo stops at the newly saved baseline. A gesture made during the write survives.
        paused = null;
        const boundary = undoSteps.findIndex(step => step.draft === draft);
        if (boundary >= 0) undoSteps.splice(0, boundary + 1, {draft:null, rows:null});
        else undoSteps.length = 0;
      }
      if (current() && drafts.get(name) === draft) {
        drafts.delete(name); regionRows.delete(name); revision++;
        completed = true;
        panel.status.textContent = '';
        if (preview?.name === name) restoreMap();
      } else if (panel?.key === key && preview?.name === panel.name && drafts.has(panel.name)) {
        // Uploading the saved baseline must not visually replace a newer live draft.
        for (const material of api.materials(panel.name)) {
          material.map = preview.texture; material.needsUpdate = true;
        }
        api.retint(panel.name);
      }
      const texRel = textureOf(info);
      const willFly = completed && current() && !drafts.has(name) && stateKey(texRel) === key &&
        !!window.AtelierAssetHandoff?.enabled?.() && !!texRel;
      if (willFly) window.AtelierAIMotion?.claimTrayLanding?.(texRel, 1200);
      if (stateKey(texRel) === key) await window.loadSidebar?.(willFly ? {quietTrayPath: texRel} : undefined);
    } catch (error) {
      if (current() && !saved && drafts.get(name) === draft) {
        saveFailure = {key, draft, message:error.message};
        panel.status.textContent = api.guided?.() ? '' : error.message;
      }
    } finally {
      stopWorking();
      savingKeys.delete(key);
      if (current() && panel.apply) {
        panel.apply.disabled = !drafts.has(name);
        refreshPreviewLabel();
      }
      if (completed && current() && !drafts.has(name) && stateKey(textureOf(info)) === key) {
        savePulse = {key, name, at:performance.now()};
        api.confirmed?.(name, textureOf(info));
        const motion = window.AtelierAssetHandoff;
        const texRel = textureOf(info);
        if (motion?.enabled?.() && texRel) {
          const isWs = document.body.dataset.page === 'workspace';
          const list = document.getElementById(isWs ? 'workspace-dock-list' : 'sidebar-list');
          const rowSel = isWs ? '.workspace-slot' : '.sb-item';
          const thumbSel = isWs ? '.workspace-slot-visual' : '.sb-thumb';
          const rows = list ? [...list.querySelectorAll(rowSel)].filter(node => node.dataset.gameRel === texRel) : [];
          const matchedRow = rows.length === 1 ? rows[0] : null;
          const thumb = matchedRow?.querySelector(thumbSel);
          const rawDockPt = thumb && motion.visiblePoint?.(thumb, {clip: [list]});
          const dockHit = rawDockPt && document.elementFromPoint(rawDockPt.x, rawDockPt.y);
          const dockPt = rawDockPt && dockHit && thumb.contains(dockHit) ? rawDockPt : null;
          const localBadge = !dockPt ? [document.getElementById('viewport-status'), document.getElementById('viewport-save-feedback'), document.getElementById('viewport-head')]
            .find(node => node && motion.visiblePoint?.(node)) : null;
          const targetEl = dockPt ? matchedRow : localBadge;
          const anchorEl = dockPt ? thumb : localBadge;
          const anchorClip = dockPt && list ? [list] : undefined;
          const to = dockPt || (localBadge && motion.visiblePoint?.(localBadge));
          const from = flightOrigin || motion.visiblePoint?.(controls.heading) || motion.visiblePoint?.(document.getElementById('viewport-stage'));
          const vpOverlay = document.getElementById('viewport-overlay');
          const flightProject = api.project?.();
          if (from && to && Math.hypot(to.x - from.x, to.y - from.y) >= 12) {
            motion.fly({
              piece: 'texture', from, to, destination: texRel, targetEl,
              valid: () => {
                if (document.hidden || session !== startedIn || api.project?.() !== flightProject ||
                    !vpOverlay?.classList.contains('active') || !anchorEl?.isConnected) return false;
                const pt = motion.visiblePoint?.(anchorEl, anchorClip ? {clip: anchorClip} : undefined);
                return !!pt && Math.hypot(pt.x - to.x, pt.y - to.y) <= 2;
              },
              observe: [vpOverlay, targetEl, list].filter(Boolean),
            });
          }
        }
      }
      if (saved && panel?.key === key) api.rebuild();
    }
  }

  async function handlePick({materialName, u, v} = {}) {
    if (!pickingTarget) return;
    const {name, texture} = pickingTarget;
    if (materialName && materialName !== name) {
      if (panel?.name === name) panel.status.textContent = 'Click on the selected surface to pick its colour.';
      return;
    }
    if (typeof u !== 'number' || typeof v !== 'number' || !Number.isFinite(u) || !Number.isFinite(v)) {
      if (panel?.name === name) panel.status.textContent = 'Could not read texture coordinates at that spot.';
      return;
    }
    const reqSession = session, pick = ++pickRevision;
    const currentPick = () => reqSession === session && pick === pickRevision && panel?.name === name;
    if (panel?.name === name) panel.status.textContent = 'Sampling colour…';
    try {
      const response = await api.fetch('/api/texture_recolour/sample', {method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({game_rel: texture, u, v})});
      const data = await response.json().catch(() => ({}));
      if (!currentPick()) return;
      if (!response.ok || !data.ok || !data.colour) throw Error(data.error || 'Could not sample colour.');
      const existing = regionRows.get(name);
      if (existing.length >= MAX_REGIONS) {
        if (panel?.name === name) panel.status.textContent = `Up to ${MAX_REGIONS} colour regions per texture.`;
        return;
      }
      const hex = String(data.colour).toUpperCase();
      if (existing.some(r => r.source === hex)) {
        if (panel?.name === name) panel.status.textContent = `${hex} is already in the colour list.`;
        return;
      }
      existing.push(makeRegion(hex));
      justPicked = {name, hex};
      setPicking(null);
      transientNote = {name, text: `Picked ${hex} — choose a target colour below.`};
      api.rebuild();
    } catch (error) {
      if (currentPick()) panel.status.textContent = error.message;
    } finally {
      if (currentPick() && pickingTarget) setPicking(null);
    }
  }

  function field(label, input, tag = 'label') {
    const row = document.createElement(tag); row.className = 'vp-recolour-row';
    const caption = document.createElement('span');
    caption.textContent = label;
    row.append(caption, input); return row;
  }

  function readState(key, texture) {
    const request = {key};
    stateRequest = request;
    api.fetch('/api/texture_recolour?game_rel=' + encodeURIComponent(texture)).then(r => r.json()).then(data => {
      if (stateRequest !== request) return;
      if (!data.ok) throw Error(data.error || 'Could not load the saved recolour.');
      states.set(key, data);
      stateRequest = null;
      api.rebuild();
    }).catch(error => {
      if (stateRequest !== request) return;
      request.error = error.message || 'Could not load the saved recolour.';
      api.rebuild();
    });
  }

  function texturePath(texture) {
    const details = document.createElement('details'); details.className = 'vp-recolour-path';
    const summary = document.createElement('summary');
    const paths = [...new Set(api.texturePaths?.() || [])].filter(path => path !== texture);
    const parts = texture.split('/');
    // Show the shortest unambiguous suffix, never just a duplicate filename.
    let depth = 2;
    while (depth < parts.length && paths.some(path =>
      path.split('/').slice(-depth).join('/') === parts.slice(-depth).join('/'))) depth++;
    summary.textContent = 'File · ' + parts.slice(-depth).join(' / ');
    summary.title = 'Show full texture path';
    const path = document.createElement('code'); path.className = 'vp-recolour-file';
    path.textContent = texture; path.tabIndex = 0;
    const copy = document.createElement('button'); copy.type = 'button'; copy.textContent = 'Copy path';
    copy.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(texture);
        copy.textContent = 'Copied';
      } catch {
        path.focus();
        const range = document.createRange(); range.selectNodeContents(path);
        const selection = window.getSelection(); selection.removeAllRanges(); selection.addRange(range);
        copy.textContent = 'Selected · press Ctrl+C';
      }
    });
    details.addEventListener('toggle', () => { copy.textContent = 'Copy path'; });
    details.append(summary, path, copy);
    return details;
  }

  function section(name, info, footer = null) {
    const supported = eligible(info);
    const texture = textureOf(info), key = stateKey(texture);
    const changedTexture = panel?.name === name && panel.key !== key;
    discard(supported && !changedTexture ? name : null);
    if (!supported) return null;
    api.taskRail?.setApply(null);
    panel?.footer?.replaceChildren();
    const box = document.createElement('section'); box.className = 'vp-recolour'; box.setAttribute('aria-label','Recolour texture');
    const heading = document.createElement('div'); heading.className = 'vp-recolour-heading';
    const title = document.createElement('h4'); title.textContent = 'Colour regions';
    const previewLabel = document.createElement('span'); previewLabel.className = 'vp-recolour-preview';
    const status = document.createElement('span'); status.className = 'vp-recolour-status';
    const message = document.createElement('p'); message.className = 'vp-recolour-message'; message.setAttribute('role','status');
    message.append(previewLabel, status);
    heading.append(title);
    box.append(heading, addColourRegionHelp(heading, 'texture'));


    const saved = states.get(key);
    const currentDraft = drafts.get(name);
    const savedRecipe = saved?.recipe;
    const wholeRecipe = recipe => recipe && !isRegionSpec(recipe) && recipe.strength !== 0;
    const activeTab = tabMode.get(key) || (wholeRecipe(currentDraft || savedRecipe) ? 'whole' : 'regions');
    if (activeTab === 'whole') cancelDetection();
    else {
      cancelDetection(key);
      if (autoDetection?.key === key) autoDetection.warm = false;
    }

    const tabs = document.createElement('div'); tabs.className = 'vp-recolour-tabs';
    tabs.setAttribute('role', 'tablist'); tabs.setAttribute('aria-label', 'Recolour mode');
    if (activeTab === 'whole') title.textContent = 'Whole texture';
    for (const [id, label] of [['regions', 'Colour regions'], ['whole', 'Whole texture']]) {
      const tab = document.createElement('button'); tab.type = 'button'; tab.className = 'vp-recolour-tab';
      tab.dataset.recolourTab = id; tab.setAttribute('role', 'tab');
      tab.setAttribute('aria-selected', String(activeTab === id));
      tab.textContent = label;
      tab.addEventListener('click', () => {
        cancelPick();
        if (activeTab === id && saved) return;
        if (savingKeys.has(key)) { status.textContent = 'Wait for the recolour to finish saving.'; return; }
        // The two modes produce mutually exclusive recipes. Only the visible one
        // may paint or save. A detour to the other tab should not lose a gesture.
        const resume = paused?.key === key && paused.tab === id ? paused : null;
        paused = drafts.has(name) ? {key, tab:activeTab, draft:drafts.get(name), steps:undoSteps.slice(),
          rows:activeTab === 'regions' ? regionRows.get(name) : null, failure:saveFailure} : null;
        clearTimeout(timer);
        const ticket = ++revision;
        gesture = null;
        saveFailure = resume?.failure || null;
        undoSteps.length = 0;
        if (resume) {
          drafts.set(name, resume.draft);
          if (resume.rows) regionRows.set(name, resume.rows);
          undoSteps.push(...resume.steps);
        } else drafts.delete(name);
        restoreMap();
        tabMode.set(key, id);
        api.rebuild();
        if (panel?.key !== key) return;
        panel.box.querySelector('[role=tab][aria-selected=true]')?.focus({preventScroll:true});
        if (resume) showPreview(name, info, resume.draft, ticket);
      });
      tabs.append(tab);
    }
    const guided = api.guided?.();
    if (guided) title.replaceWith(tabs);
    else box.append(tabs);
    if (activeTab === 'regions' && api.sourceReady?.(name, texture)) {
      const target = guided ? tabs.querySelector('[aria-selected=true]') : title;
      target.dataset.colourRegionsTarget = '';
    }
    const source = document.createElement('p'); source.className = 'vp-inspector-hint';
    const surface = api.label?.(name) || name;
    const uses = (api.texturePaths?.() || []).filter(path => path === texture).length;
    const hint = paused ? (paused.tab === 'whole' ? 'Whole texture' : 'Colour regions') + ' preview paused. Switch back to resume it. Applying here discards it.'
      : activeTab === 'regions' ? 'Pick a colour to change.' : 'Changes the entire texture.';
    source.textContent = (guided ? '' : surface + ' · ') + hint;
    if (uses > 1) source.textContent += ` Shared by ${uses} material slots on this model.`;
    if (guided) box.prepend(texturePath(texture));
    box.append(source);
    box.addEventListener('focusout', event => {
      if (box.contains(event.relatedTarget)) return;
      queueMicrotask(() => {
        if (panel?.box === box && panel.tab === 'regions' && !box.contains(document.activeElement)
          && !regionRows.get(name)?.length && !drafts.has(name) && detections.get(key)?.length) api.rebuild();
      });
    });
    box.addEventListener('input', cancelPick, true);
    box.addEventListener('change', cancelPick, true);
    if (!saved) {
      panel = {name, key, box, status, previewLabel, heading, footer};
      syncStateLabel(panel);
      if (stateRequest?.key !== key) readState(key, texture);
      status.textContent = stateRequest?.error || 'Loading saved recolour…';
      box.append(message);
      if (stateRequest?.error) {
        const retry = iconButton('vp-recolour-retry', 'rotate-ccw', 'Retry');
        retry.addEventListener('click', () => { stateRequest = null; api.rebuild(); });
        box.append(retry);
      }
      return box;
    }

    let curve = (currentDraft?.curve || savedRecipe?.curve || STRAIGHT).map(p => [...p]);
    let pickBtn = null;
    const actions = document.createElement('div'); actions.className = 'vp-recolour-actions';
    const applyButton = iconButton('vp-recolour-apply', 'check', 'Apply recolour'); applyButton.disabled = savingKeys.has(key) || !drafts.has(name);
    if (guided) applyButton.setAttribute('aria-describedby', 'viewport-recolour-error');
    const undo = document.createElement('button');
    undo.type = 'button'; undo.className = 'vp-recolour-undo'; undo.textContent = 'Undo';
    undo.title = 'Undo the last unsaved recolour change (Ctrl+Z)';
    undo.setAttribute('aria-keyshortcuts', 'Control+Z Meta+Z');
    const cancel = iconButton('vp-recolour-cancel', 'x', 'Cancel preview'); cancel.hidden = !drafts.has(name);
    const restore = iconButton('vp-recolour-restore', 'rotate-ccw', 'Restore original texture');
    const canRestore = () => !!saved?.edited && !paused && !drafts.has(name) && !savingKeys.has(key);
    restore.hidden = !canRestore();
    actions.append(applyButton, undo, cancel, restore);
    const feedback = document.createElement('div'); feedback.className = 'vp-recolour-feedback'; feedback.append(message);
    const controls = {name, key, box, tab:activeTab, autoEligible:!isRegionSpec(savedRecipe), apply:applyButton, undo, previewLabel, heading, status, message, feedback, pickBtn: null, footer};
    const dockActions = (pending) => {
      // Dock the existing controls, not a duplicate. Once saved, retain only
      // the non-interactive status in the footer; Restore stays in the inspector.
      const actionHost = footer && pending ? footer : box;
      const feedbackHost = footer && (pending || saved.recipe) ? footer : box;
      if (feedback.parentElement !== feedbackHost) feedbackHost.append(feedback);
      if (actions.parentElement !== actionHost) actionHost.append(actions);
      api.taskRail?.setApply(footer && pending ? applyButton : null, actions);
    };

    // Input events stream during a drag. Record one step until change/pointer-up,
    // not hundreds of intermediate slider positions. A click is its own gesture.
    let editing = null, previousRows = null;
    const endGesture = () => { editing = gesture = null; };
    box.addEventListener('input', e => { editing = e.target; }, true);
    box.addEventListener('change', endGesture);
    box.addEventListener('pointerdown', e => { endGesture(); editing = e.target; }, true);
    for (const type of ['pointerup', 'pointercancel', 'focusout']) box.addEventListener(type, endGesture);
    function remember(value) {
      if (!editing || editing !== gesture) {
        undoSteps.push({draft:drafts.get(name), rows:previousRows});
        if (undoSteps.length > 24) undoSteps.shift();
      }
      gesture = editing;
      if (activeTab === 'regions') previousRows = regionRows.get(name)?.map(row => ({...row}));
      const changed = previewLabel.dataset.state !== 'draft';
      drafts.set(name, value);
      if (changed) api.previewChanged?.();
    }
    undo.addEventListener('click', () => {
      if (panel !== controls || savingKeys.has(key) || !undoSteps.length) return;
      const step = undoSteps.pop();
      endGesture();
      cancelPick();
      clearTimeout(timer); const ticket = ++revision;
      saveFailure = null;
      if (activeTab === 'regions') {
        if (step.rows) regionRows.set(name, step.rows);
        else regionRows.delete(name);
      }
      if (step.draft) drafts.set(name, step.draft);
      else { drafts.delete(name); restoreMap(); }
      api.rebuild();
      if (step.draft) showPreview(name, info, step.draft, ticket);
      if (panel?.key === key) {
        const target = panel.undo && !panel.undo.disabled ? panel.undo : step.draft ? panel.apply
          : panel.box?.querySelector('[role=tab][aria-selected=true]');
        target?.focus({preventScroll:true});
      }
    });

    let onCurveChange = () => {};

    if (activeTab === 'whole') {
      const wholeSource = (currentDraft && !isRegionSpec(currentDraft)) ? currentDraft
        : (savedRecipe && !isRegionSpec(savedRecipe)) ? savedRecipe
        : {colour:'#3F6FD8', mode:'color', strength:1};
      const draft = {colour: wholeSource.colour || '#3F6FD8', mode: wholeSource.mode || 'color', strength: wholeSource.strength ?? 1};
      const picker = document.createElement('input'); picker.type = 'color'; picker.value = draft.colour.toLowerCase();
      picker.setAttribute('aria-label', 'Target colour');
      const hex = document.createElement('input'); hex.type = 'text'; hex.className = 'vp-hex'; hex.value = draft.colour.toUpperCase();
      hex.maxLength = 7; hex.spellcheck = false; hex.setAttribute('aria-label','Target hex colour');
      const colour = document.createElement('div'); colour.className = 'vp-color-controls'; colour.append(picker, hex);
      const mode = document.createElement('select'); mode.setAttribute('aria-label','Blend mode');
      mode.replaceChildren(...MODES.map(([value, text]) => new Option(text, value))); mode.value = draft.mode;
      const strength = document.createElement('input'); strength.type = 'range'; strength.min = '0'; strength.max = '100';
      strength.value = String(Math.round(draft.strength * 100)); strength.setAttribute('aria-label','Strength');
      const amount = document.createElement('output'); amount.textContent = strength.value + '%';
      const strengthRow = field('Strength', strength);
      strengthRow.classList.add('vp-recolour-strength');
      strengthRow.append(amount);
      const syncStrengthTrack = () => {
        strengthRow.style.setProperty('--vp-strength-pct', `${strength.value}%`);
        strengthRow.style.setProperty('--vp-strength-colour', picker.value.toUpperCase());
      };
      syncStrengthTrack();
      const fields = document.createElement('div'); fields.className = 'vp-recolour-fields';
      fields.append(field('Target colour', colour, 'div'), field('Blend', mode), strengthRow);
      box.append(fields);

      const changed = () => {
        if (panel !== controls) return;
        const value = {colour:picker.value.toUpperCase(), mode:mode.value, strength:Number(strength.value) / 100, curve};
        if (saveFailure?.key === key) { saveFailure = null; status.textContent = ''; }
        remember(value);
        applyButton.disabled = savingKeys.has(key); cancel.hidden = false; restore.hidden = true;
        syncStateLabel(controls);
        dockActions(true);
        amount.textContent = strength.value + '%';
        syncStrengthTrack();
        clearTimeout(timer);
        const ticket = ++revision;
        timer = setTimeout(() => showPreview(name, info, value, ticket), 180);
      };
      onCurveChange = changed;
      picker.addEventListener('input', () => { hex.value = picker.value.toUpperCase(); changed(); });
      hex.addEventListener('change', () => {
        const value = hex.value.startsWith('#') ? hex.value : '#' + hex.value;
        if (!/^#[0-9a-f]{6}$/i.test(value)) { hex.setCustomValidity('Use #RRGGBB'); hex.reportValidity(); return; }
        hex.setCustomValidity(''); picker.value = value.toLowerCase(); hex.value = value.toUpperCase(); changed();
      });
      hex.addEventListener('input', () => hex.setCustomValidity(''));
      mode.addEventListener('change', changed);
      strength.addEventListener('input', changed);
    } else {
      let rows = regionRows.has(name) ? regionRows.get(name) : null;
      if (!rows) {
        rows = isRegionSpec(currentDraft) ? currentDraft.regions.map(cloneRegion)
          : isRegionSpec(savedRecipe) ? savedRecipe.regions.map(cloneRegion)
          : [];
        regionRows.set(name, rows);
      }

      if (!rows.length && !currentDraft && !isRegionSpec(savedRecipe) && !pickingTarget) {
        for (const hex of detections.get(key) || []) rows.push(makeRegion(hex));
      }

      previousRows = rows.map(row => ({...row}));
      const scheduleRegionsPreview = () => {
        if (panel !== controls) return;
        cancelPick();
        const regions = rows.filter(row => !row.candidate).map(cloneRegion);
        if (!regions.length && same(curve, STRAIGHT)) {
          drafts.delete(name); undoSteps.length = 0; endGesture();
          clearTimeout(timer);
          revision++;
          restoreMap();
          applyButton.disabled = true; cancel.hidden = true; restore.hidden = !canRestore();
          syncStateLabel(controls);
          dockActions(false);
          return;
        }
        // A tone curve can be saved on its own using the existing zero-strength whole-texture recipe.
        const value = regions.length ? {regions, curve} : {colour:'#FFFFFF', mode:'multiply', strength:0, curve};
        if (saveFailure?.key === key) { saveFailure = null; status.textContent = ''; }
        remember(value);
        applyButton.disabled = savingKeys.has(key); cancel.hidden = false; restore.hidden = true;
        syncStateLabel(controls);
        dockActions(true);
        clearTimeout(timer);
        const ticket = ++revision;
        timer = setTimeout(() => showPreview(name, info, value, ticket), 180);
      };
      onCurveChange = scheduleRegionsPreview;

      const regionBox = document.createElement('div'); regionBox.className = 'vp-recolour-regions';
      const tools = document.createElement('div'); tools.className = 'vp-recolour-region-actions';
      pickBtn = iconButton('vp-recolour-pick', 'pipette', pickingTarget?.name === name ? 'Cancel pick' : 'Pick from model');
      controls.pickBtn = pickBtn;
      pickBtn.setAttribute('aria-pressed', String(pickingTarget?.name === name));
      pickBtn.disabled = rows.length >= MAX_REGIONS && pickingTarget?.name !== name;
      pickBtn.addEventListener('click', () => {
        if (pickingTarget?.name === name) { cancelPick(); return; }
        cancelPick();
        cancelDetection();
        setPicking({name, texture});
        status.textContent = 'Click a colour on the model or Diffuse texture — press Esc to cancel.';
      });
      const detectBtn = iconButton('vp-recolour-detect', 'sparkles', 'Detect colours');
      detectBtn.disabled = rows.length >= MAX_REGIONS;
      detectBtn.addEventListener('click', async () => {
        cancelPick();
        if (rows.length >= MAX_REGIONS) {
          status.textContent = `Up to ${MAX_REGIONS} colour regions per texture.`;
          return;
        }
        cancelDetection();
        // A manual decision takes precedence over the pending automatic pass.
        if (!detections.has(key)) detections.set(key, []);
        const reqSession = session;
        detectBtn.disabled = true;
        detectBtn.classList.add('is-detecting');
        regionBox.classList.add('is-detecting');
        status.textContent = 'Detecting colours…';
        try {
          const found = await findColours(texture);
          if (reqSession !== session || panel?.name !== name || !box.isConnected) return;
          if (!found.length) {
            status.textContent = 'No distinct colours found — use Pick from model instead.';
            return;
          }
          const next = rows.slice();
          let added = 0;
          for (const hex of found) {
            const upper = String(hex).toUpperCase();
            if (next.length >= MAX_REGIONS) break;
            if (next.some(r => r.source === upper)) continue;
            next.push(makeRegion(upper));
            added++;
          }
          if (!added) {
            status.textContent = next.length >= MAX_REGIONS
              ? `Up to ${MAX_REGIONS} colour regions per texture.`
              : 'Detected colours are already listed.';
            return;
          }
          revealDetected = {name, fromIndex: rows.length};
          regionRows.set(name, next);
          transientNote = {name, text: `Detected ${added} colour${added === 1 ? '' : 's'} — pick a new colour for any region.`};
          api.rebuild();
        } catch (error) {
          if (reqSession === session && panel?.name === name) status.textContent = error.message;
        } finally {
          regionBox.classList.remove('is-detecting');
          detectBtn.classList.remove('is-detecting');
          if (detectBtn.isConnected) detectBtn.disabled = rows.length >= MAX_REGIONS;
        }
      });
      tools.append(pickBtn, detectBtn);
      if (!rows.length) regionBox.append(tools);

      if (!rows.length) {
        const empty = document.createElement('p'); empty.className = 'vp-recolour-regions-empty';
        empty.textContent = 'Click Pick from model (or Detect colours) to isolate suit colours while keeping blacks and whites untouched.';
        regionBox.append(empty);
      } else {
        const list = document.createElement('div'); list.className = 'vp-recolour-region-list';
        rows.forEach((region, idx) => {
          const item = document.createElement('div'); item.className = 'vp-recolour-region';
          item.dataset.regionIndex = String(idx);
          item.dataset.sourceColour = region.source;
          item.style.setProperty('--vp-source-color', region.source);
          item.style.setProperty('--vp-target-color', region.colour);

          const main = document.createElement('div'); main.className = 'vp-recolour-region-main';
          const src = document.createElement('span'); src.className = 'vp-recolour-source';
          src.style.setProperty('--vp-source-color', region.source);
          src.title = `Original colour ${region.source}`;
          src.setAttribute('role', 'img');
          src.setAttribute('aria-label', `Original colour ${region.source}`);
          const arrow = document.createElement('span'); arrow.className = 'vp-recolour-arrow';
          arrow.setAttribute('aria-hidden', 'true'); arrow.textContent = '→';
          const target = document.createElement('input'); target.type = 'color'; target.className = 'vp-recolour-target';
          target.value = region.colour.toLowerCase();
          target.setAttribute('aria-label', `Region ${idx + 1} target colour`);
          const hex = document.createElement('input'); hex.type = 'text'; hex.className = 'vp-hex vp-recolour-region-hex';
          hex.value = region.colour.toUpperCase(); hex.maxLength = 7; hex.spellcheck = false;
          hex.setAttribute('aria-label', `Region ${idx + 1} hex colour`);
          const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'vp-recolour-region-remove';
          remove.title = 'Remove colour region'; remove.setAttribute('aria-label', `Remove colour region ${idx + 1}`);
          remove.append(icon('x'));
          main.append(src, arrow, target, hex, remove);

          const opts = document.createElement('div'); opts.className = 'vp-recolour-region-opts';
          const modeSel = document.createElement('select'); modeSel.className = 'vp-recolour-region-mode';
          modeSel.setAttribute('aria-label', `Region ${idx + 1} blend mode`);
          modeSel.replaceChildren(...MODES.map(([value, text]) => new Option(text, value)));
          modeSel.value = region.mode;
          const tolWrap = document.createElement('label'); tolWrap.className = 'vp-recolour-tol';
          const tolCaption = document.createElement('span'); tolCaption.textContent = 'Tolerance';
          const tolOut = document.createElement('output'); tolOut.textContent = `${Math.round(region.tolerance * 100)}%`;
          const tolRange = document.createElement('input'); tolRange.type = 'range'; tolRange.min = '5'; tolRange.max = '100';
          tolRange.value = String(Math.round(region.tolerance * 100));
          tolRange.setAttribute('aria-label', `Region ${idx + 1} tolerance`);
          tolWrap.append(tolCaption, tolOut, tolRange);
          opts.append(modeSel, tolWrap);

          target.addEventListener('input', () => {
            if (region.colour !== target.value.toUpperCase()) delete region.candidate;
            region.colour = target.value.toUpperCase();
            hex.value = region.colour;
            item.style.setProperty('--vp-target-color', region.colour);
            window.AtelierAIMotion?.pulseClass?.(item, 'is-bridging', 520);
            scheduleRegionsPreview();
          });
          hex.addEventListener('change', () => {
            const val = hex.value.startsWith('#') ? hex.value : '#' + hex.value;
            if (!/^#[0-9a-f]{6}$/i.test(val)) { hex.setCustomValidity('Use #RRGGBB'); hex.reportValidity(); return; }
            hex.setCustomValidity('');
            if (region.colour !== val.toUpperCase()) delete region.candidate;
            region.colour = val.toUpperCase();
            target.value = val.toLowerCase();
            hex.value = region.colour;
            item.style.setProperty('--vp-target-color', region.colour);
            window.AtelierAIMotion?.pulseClass?.(item, 'is-bridging', 520);
            scheduleRegionsPreview();
          });
          hex.addEventListener('input', () => hex.setCustomValidity(''));
          modeSel.addEventListener('change', () => {
            delete region.candidate;
            region.mode = modeSel.value;
            scheduleRegionsPreview();
          });
          tolRange.addEventListener('input', () => {
            region.tolerance = Math.round(Number(tolRange.value)) / 100;
            tolOut.textContent = `${tolRange.value}%`;
            scheduleRegionsPreview();
          });
          remove.addEventListener('click', () => {
            cancelPick();
            rows.splice(idx, 1);
            if (region.candidate && detections.has(key)) {
              detections.set(key, detections.get(key).filter(hex => hex !== region.source));
            }
            if (drafts.has(name) || isRegionSpec(savedRecipe)) {
              scheduleRegionsPreview();
            }
            api.rebuild();
          });

          if (api.guided?.()) {
            const fine = document.createElement('details'); fine.className = 'vp-region-fine';
            const summary = document.createElement('summary'); summary.textContent = 'Blend and tolerance';
            summary.setAttribute('aria-label', 'Blend and tolerance for region ' + (idx + 1));
            fine.append(summary, opts);
            item.append(main, fine);
          } else item.append(main, opts);
          if (revealDetected?.name === name && idx >= revealDetected.fromIndex) {
            const offset = idx - revealDetected.fromIndex;
            item.style.setProperty('--reveal-index', String(offset));
            window.AtelierAIMotion?.pulseClass?.(item, 'is-detected-reveal', 720 + offset * 45);
          }
          if (justPicked?.name === name && region.source === justPicked.hex) {
            item.style.setProperty('--pick-hex', region.source);
            window.AtelierAIMotion?.pulseClass?.(item, 'is-pick-captured', 440);
          }
          list.append(item);
        });
        if (revealDetected?.name === name) revealDetected = null;
        if (justPicked?.name === name) justPicked = null;
        // Show the selected surface and its editable swatches before the
        // optional sampling tools. Do not alter region order in the recipe.
        regionBox.append(list, tools);
      }
      box.append(regionBox);
    }

    const tone = document.createElement('details'); tone.className = 'vp-recolour-curve';
    tone.open = curveView.toneOpen;
    tone.addEventListener('toggle', () => { if (tone.isConnected) curveView.toneOpen = tone.open; });
    const toneHeading = document.createElement('summary'); toneHeading.textContent = 'Tone curve';
    toneHeading.append(icon('chevron-right'));
    tone.append(toneHeading, curveEditor(curve, curveView, points => { curve = points; onCurveChange(); }));
    if (footer && !guided) box.append(texturePath(texture));
    box.append(tone);
    const recolourDiagram = window.AtelierVisualAssets?.createDiagramDisclosure?.('recolour-modes', 'How recolour modes work');
    if (recolourDiagram) box.append(recolourDiagram);
    dockActions(drafts.has(name) || savingKeys.has(key));
    panel = controls;
    sourceLoaded(name, texture);
    syncStateLabel(controls);
    applyButton.addEventListener('click', () => apply(name, info, controls));
    cancel.addEventListener('click', () => {
      if (panel !== controls) return;
      const otherMode = paused;
      discard();
      paused = otherMode;
      api.rebuild();
      panel?.box.querySelector('[role=tab][aria-selected=true]')?.focus({preventScroll:true});
    });
    restore.addEventListener('click', async () => {
      if (panel !== controls || !canRestore() || !saved?.token || !(await window.AtelierModTray?.restore(saved.token))) return;
      states.delete(key);
      if (panel !== controls || !canRestore()) return;
      regionRows.delete(name); api.reload();
    });

    if (saveFailure?.key === key && saveFailure.draft === currentDraft) {
      status.textContent = guided ? '' : saveFailure.message;
    } else if (transientNote?.name === name) {
      status.textContent = transientNote.text;
      transientNote = null;
    } else if (pickingTarget?.name === name) {
      status.textContent = 'Click a colour on the model or Diffuse texture — press Esc to cancel.';
    } else if (saved.hand_edited && !drafts.has(name)) {
      status.textContent = 'This texture already has other edits. Applying a recolour replaces them.';
    }
    return box;
  }

  const editStatus = (name, key) => {
    if (savingKeys.has(key) && (!drafts.has(name) || savingKeys.get(key) === drafts.get(name))) return 'saving';
    if (drafts.has(name) && panel?.key === key) {
      if (saveFailure?.key === key) return 'failed';
      return preview?.draft === drafts.get(name) ? 'preview' : 'draft';
    }
    if (paused?.key === key && panel?.name === name) return 'paused';
    return states.get(key)?.recipe ? 'saved' : '';
  };
  return {section, discard, eligible, signalStatus:(name, texture) => editStatus(name, stateKey(texture)), sourceLoaded, previewing:() => preview?.name || null, picking:() => !!pickingTarget,
    draftStatus:() => panel && (drafts.has(panel.name) || savingKeys.has(panel.key) || paused) ? editStatus(panel.name, panel.key) : '',
    failure:() => panel && saveFailure?.key === panel.key && saveFailure.draft === drafts.get(panel.name) ? saveFailure.message : '',
    pending:() => !!paused || drafts.size > 0 || savingKeys.size > 0, saving:() => savingKeys.size > 0, handlePick, cancelPick};
}
