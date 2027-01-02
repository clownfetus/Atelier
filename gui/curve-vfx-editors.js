// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Curve, Niagara VFX, and MaterialParameterCollection editors (extracted from app.js).
// ── curve editor (CurveLinearColor R/G/B/A key values) ────────────────────────
let curveEditor = null;
const _curveSaving = new WeakSet();
let _curveOpenRevision = 0;
const CURVE_CH = ["R", "G", "B", "A"];

function _c01(v) { return Math.min(1, Math.max(0, v)); }
function _curveGradCss(stops) {
  if (!stops || !stops.length) return "#222";
  const t0 = stops[0].time, t1 = stops[stops.length - 1].time, span = (t1 - t0) || 1;
  const parts = stops.map(s => {
    const [r, g, b] = s.rgba;
    const pct = (((s.time - t0) / span) * 100).toFixed(1);
    return `rgb(${Math.round(_c01(r) * 255)},${Math.round(_c01(g) * 255)},${Math.round(_c01(b) * 255)}) ${pct}%`;
  });
  return `linear-gradient(to right, ${parts.join(", ")})`;
}
function _evalCh(keys, t) {
  if (!keys || !keys.length) return 0;
  if (t <= keys[0].time) return keys[0].value;
  if (t >= keys[keys.length - 1].time) return keys[keys.length - 1].value;
  let low = 0, high = keys.length - 1;
  while (high - low > 1) {
    const mid = Math.floor((low + high) / 2);
    if (t <= keys[mid].time) high = mid;
    else low = mid;
  }
  return _curveSample(keys[low], keys[high], t);
}
function _resampleStops(channels) {
  const ts = new Set();
  const sorted = {};
  for (const ch of CURVE_CH) { sorted[ch] = [...(channels[ch] || [])].sort((a, b) => a.time - b.time); sorted[ch].forEach(k => ts.add(k.time)); }
  return [...ts].sort((a, b) => a - b).map(t => ({ time: t, rgba: CURVE_CH.map(ch => _evalCh(sorted[ch], t)) }));
}

async function openCurveEditor(item) {
  if (curveEditor && _curveSaving.has(curveEditor)) return;
  if (!(await _discardUnsaved(_curveDirty(), "curve edits"))) return;
  const revision = ++_curveOpenRevision, project = _activeProjectName;
  const current = () => revision === _curveOpenRevision && project === _activeProjectName;
  curveEditor = null;
  _curveSelectedTime = null;
  window.AtelierRoster?.rememberEditor(item.game_rel,'curve',_activeProjectName);
  _syncBulkEditorAction();
  const ov = document.getElementById("curve-overlay");
  window.AtelierMaterialSaveFeedback?.stopRetiring(ov);
  document.getElementById("curve-title").textContent = item.name;
  document.getElementById("curve-sub").textContent = item.game_rel || "";
  window.AtelierViewerRail.clear(document.getElementById('curve-body'));
  curveRail = null;
  _beginEditorRead("curve");
  _decorateMaterialHead(item.game_rel, 'curve-overlay');
  document.getElementById("curve-body").inert = false;
  document.getElementById("curve-body").innerHTML = '<div class="spinner" style="margin:48px auto"></div>';
  if (window.AtelierContinuity) await window.AtelierContinuity.openEditor(ov, item.game_rel);
  else ov.classList.add("active");
  if (!current()) return;
  const stopWorking = editorWorking('curve-overlay', current, 'loading');
  let res;
  try { res = await api(`/api/curve_params?game_rel=${encodeURIComponent(item.game_rel)}`, {project}); }
  catch (e) { res = {ok: false, error: e.message}; }
  finally { stopWorking(res?.ok ? 'success' : 'error'); }
  if (!current()) return;
  if (!res?.ok) {
    _editorReadError('curve', 'curve', res?.error || 'Could not read this curve.',
      () => { if (current()) openCurveEditor(item); });
    return;
  }
  const channels = res.channels || {};
  curveEditor = { game_rel: item.game_rel, name: item.name, channels, stops: res.stops || [], savedChannels: JSON.parse(_editSnapshot(channels)) };
  _curveHistory?.reset(channels);
  _curveSetSaving(curveEditor, false);
  renderCurveEditor();
  _syncBulkEditorAction('curve');
  loadSidebar();
}

const CURVE_INTERP = ["RCIM_Linear", "RCIM_Cubic", "RCIM_Constant"];
let _curveDraggingStop = false;
let _curveSelectedTime = null;

function _curveStopDomain(stops) {
  if (!stops || !stops.length) return { t0: 0, t1: 1, span: 1 };
  let t0 = stops[0].time, t1 = stops[stops.length - 1].time;
  if (t0 === t1) { t0 = Math.min(0, t0); t1 = Math.max(1, t1); }
  return { t0, t1, span: t1 - t0 };
}

function _curveStopPercent(time, domain) {
  return _c01((time - domain.t0) / domain.span) * 100;
}

function _selectCurveStop(time) {
  const c = curveEditor;
  if (!c) return;
  for (const ch of new Set([c.channel, ...CURVE_CH])) {
    const i = (c.channels[ch] || []).findIndex(k => Math.abs(k.time - time) < 1e-4);
    if (i < 0) continue;
    _showCurveKey(c, ch, i);
    return;
  }
}

function _renderCurveStops() {
  const c = curveEditor;
  const track = document.getElementById("curve-stop-track");
  if (!c || !track) return;
  track.replaceChildren();
  const stops = c.stops || [];
  if (!stops.length) return;
  const domain = _curveStopDomain(stops);
  for (const stop of stops) {
    const [r, g, b] = stop.rgba || [0, 0, 0];
    const rgb = `rgb(${Math.round(_c01(r) * 255)}, ${Math.round(_c01(g) * 255)}, ${Math.round(_c01(b) * 255)})`;
    const pct = _curveStopPercent(stop.time, domain);
    const labelTime = Number(stop.time.toFixed(3));
    const handle = document.createElement("button");
    handle.type = "button";
    handle.className = "curve-stop-handle";
    if (_curveSelectedTime !== null && Math.abs(stop.time - _curveSelectedTime) < 1e-4) handle.classList.add("is-active");
    handle.style.left = pct.toFixed(2) + "%";
    handle.style.setProperty("--stop-color", rgb);
    handle.dataset.time = String(stop.time);
    handle.title = `Time ${labelTime} — Drag to retime, click to jump to keys`;
    handle.setAttribute("aria-label", `Gradient stop at time ${labelTime}`);
    const tip = document.createElement("span");
    tip.className = "curve-stop-tip";
    tip.textContent = String(labelTime);
    handle.append(tip);

    handle.addEventListener("pointerdown", event => {
      if (event.button !== 0 || _curveSaving.has(c)) return;
      event.preventDefault();
      handle.setPointerCapture(event.pointerId);
      const rect = track.getBoundingClientRect();
      if (!rect.width) return;
      const originTime = stop.time;
      const members = [];
      for (const ch of CURVE_CH) {
        (c.channels[ch] || []).forEach((k, idx) => {
          if (Math.abs((k.time || 0) - originTime) < 1e-4) members.push({ ch, i: idx });
        });
      }
      // Keep the time axis fixed for this gesture, even at an endpoint.
      const startX = event.clientX;
      let moved = false;
      let currentTime = originTime;
      _curveDraggingStop = true;
      handle.classList.add("is-dragging");

      const onMove = ev => {
        if (!handle.hasPointerCapture(ev.pointerId)) return;
        if (!moved && Math.abs(ev.clientX - startX) < 3) return;
        moved = true;
        const target = originTime + (ev.clientX - startX) / rect.width * domain.span;
        const nextTime = Math.max(domain.t0, Math.min(domain.t1, Math.round(target * 1000) / 1000));
        if (nextTime === currentTime) return;
        currentTime = nextTime;
        const body = document.getElementById("curve-body");
        for (const { ch, i } of members) {
          if (c.channels[ch]?.[i]) c.channels[ch][i].time = nextTime;
          const row = body?.querySelector(`.curve-key[data-ch="${ch}"][data-index="${i}"] input[data-curve-field="time"]`);
          if (row) row.value = String(nextTime);
        }
        c.stops = _resampleStops(c.channels);
        _drawCurveGraph(c, domain);
        handle.style.left = _curveStopPercent(nextTime, domain).toFixed(2) + "%";
        handle.dataset.time = String(nextTime);
        tip.textContent = String(Number(nextTime.toFixed(3)));
      };

      const finish = ev => {
        if (handle.hasPointerCapture(ev.pointerId)) handle.releasePointerCapture(ev.pointerId);
        handle.removeEventListener("pointermove", onMove);
        handle.removeEventListener("pointerup", finish);
        handle.removeEventListener("pointercancel", finish);
        handle.classList.remove("is-dragging");
        _curveDraggingStop = false;
        if (moved) {
          _curveSelectedTime = currentTime;
          _curveHistoryRecord();
          _renderCurveStops();
          _selectCurveStop(currentTime);
        } else {
          _selectCurveStop(originTime);
        }
      };

      handle.addEventListener("pointermove", onMove);
      handle.addEventListener("pointerup", finish);
      handle.addEventListener("pointercancel", finish);
    });

    handle.addEventListener("keydown", event => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        _selectCurveStop(stop.time);
      }
    });

    track.append(handle);
  }
}

function renderCurveEditor() {
  const c = curveEditor; if (!c) return;
  const body = document.getElementById('curve-body');
  c.stops = _resampleStops(c.channels);
  const expanded = body.querySelector('.curve-key:not([hidden]) details[open]');
  let h = `<section id="curve-stage" class="editor-stage" aria-label="Colour over time">
    <div class="curve-grad-shell">
      <h3>Colour over time</h3>
      <div class="curve-preview" id="curve-grad"></div>
      <div class="curve-stop-track" id="curve-stop-track"></div>
      <div id="curve-plot">
        <svg id="curve-lines" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"></svg>
        <span id="curve-cursor"></span>
        <div id="curve-markers"></div>
        <span id="curve-high"></span><span id="curve-low"></span>
        <div id="curve-axis"><span></span><span></span><span></span><span></span><span></span></div>
      </div>
      <div class="curve-grad-hint">Drag a stop on the colour strip to move all keys at that time.</div>
    </div>
    <span id="curve-position"></span>
  </section>
  <div id="curve-controls">
    <label class="editor-input" data-tool-pane="keys"><span id="curve-key-channel"></span>
      <select id="curve-key-select" aria-label="Selected key"></select>
    </label>
    <div data-tool-pane="channels">${CURVE_CH.map(ch => `
      <button class="editor-action curve-channel-pick" data-ch="${ch}" type="button">
        <span aria-hidden="true"></span>${CURVE_NAMES[ch]}
        <small>${(c.channels[ch] || []).length} ${c.channels[ch]?.length === 1 ? 'key' : 'keys'}</small>
      </button>`).join('')}
    </div>
    <div data-tool-pane="view">
      <label class="editor-input">Only the selected channel<input type="checkbox" data-curve-option="solo"></label>
      <label class="editor-input">Hide grid<input type="checkbox" data-curve-option="no-grid"></label>
      <p class="editor-explanation">The strip previews RGB between keys. The graph shows opacity as a separate channel. Curves with automatic or weighted tangents are approximate.</p>
    </div>
    <div data-tool-pane="file" class="editor-file">${_matEscape(c.game_rel)}
      <p class="editor-explanation">Save updates only the channels you edited in this project.</p>
    </div>`;
  for (const ch of CURVE_CH) {
    const keys = c.channels[ch] || [];
    keys.forEach((k, i) => {
      const cubic = (k.interp || 'RCIM_Linear') === 'RCIM_Cubic';
      const number = (key, caption) => {
        const name = key.replace(/[A-Z]/g, letter => ' ' + letter.toLowerCase());
        return `<label class="editor-input">${caption}
          <input class="editor-field" type="number" step="any" data-curve-field="${name}"
            aria-label="${ch} key ${i+1} ${name}" value="${Number(k[key]) || 0}"
            oninput="curveKeyField('${ch}',${i},'${key}',this.value)"></label>`;
      };
      h += `<div class="curve-key" data-tool-pane="keys" data-ch="${ch}" data-index="${i}">
        ${number('time', 'Time')}${number('value', 'Value')}
        <label class="editor-input">Blend
          <select data-curve-field="interpolation" aria-label="${ch} key ${i+1} interpolation" onchange="curveKeyField('${ch}',${i},'interp',this.value)">
            ${CURVE_INTERP.map(m => `<option value="${m}" ${m === (k.interp || 'RCIM_Linear') ? 'selected' : ''}>${m.slice(5)}</option>`).join('')}
          </select>
        </label>
        ${cubic ? `<details class="editor-disclosure" ${expanded && expanded.closest('.curve-key').dataset.ch === ch && +expanded.closest('.curve-key').dataset.index === i ? 'open' : ''}>
          <summary>Tangents</summary>
          <p class="editor-explanation">Adjust the slope into and out of this key. Weight applies when the source uses weighted tangents.</p>
          ${number('arriveTangent', 'Incoming slope')}${number('arriveTangentWeight', 'Incoming weight')}
          ${number('leaveTangent', 'Outgoing slope')}${number('leaveTangentWeight', 'Outgoing weight')}
        </details>` : ''}
        <button class="editor-action" aria-label="Remove key ${i+1} from ${CURVE_NAMES[ch]}" onclick="curveRemoveKey('${ch}',${i})">
          <i data-lucide="trash-2" size="16"></i>Remove key</button>
      </div>`;
    });
    h += `<div class="curve-ch-head" data-tool-pane="keys" data-ch="${ch}">
      ${!keys.length ? `<p class="editor-explanation">${CURVE_NAMES[ch]} has no keys yet. Add one to set a starting value.</p>` : ''}
      <button class="editor-action" id="curve-add-${ch}" onclick="curveAddKey('${ch}')">
        <i data-lucide="plus" size="16"></i>Add key</button></div>`;
  }
  body.innerHTML = h + '</div>';
  lucide.createIcons({nodes:[body]});
  _mountCurveGraph(c, body);
  _renderCurveStops();
}

function _curveTouch() {
  curveEditor.stops = _resampleStops(curveEditor.channels);
  _curveSelectedTime = curveEditor.channels[curveEditor.channel]?.[curveEditor.keyIndex]?.time ?? null;
  _drawCurveGraph(curveEditor);
  if (!_curveDraggingStop) _renderCurveStops();
}

function curveKeyField(ch, i, field, v) {
  const c = curveEditor; if (!c || !c.channels[ch] || !c.channels[ch][i]) return;
  if (field === "interp") {
    const restore = _historyFocus('curve');
    c.channels[ch][i].interp = v;
    _curveTouch(); _curveHistoryRecord(); renderCurveEditor();
    restore?.();
    return;
  }
  const val = parseFloat(v); if (isNaN(val)) return;
  c.channels[ch][i][field] = val;
  _curveTouch();
  _curveHistoryRecord("field:" + ch + ":" + i + ":" + field);
}

function curveAddKey(ch) {
  const c = curveEditor; const keys = c.channels[ch] || (c.channels[ch] = []);
  const t = keys.length ? Math.min(1, (+keys[keys.length - 1].time || 0) + 0.1) : 0;
  keys.push({ time: t, value: 0, interp: "RCIM_Linear", arriveTangent: 0, arriveTangentWeight: 0, leaveTangent: 0, leaveTangentWeight: 0 });
  c.channel = ch; c.keyIndex = keys.length - 1;
  _curveHistoryRecord(); renderCurveEditor();
  document.getElementById('curve-add-' + ch)?.focus({preventScroll: true});
}

function curveRemoveKey(ch, i) {
  const c = curveEditor; if (!c.channels[ch]) return;
  c.channels[ch].splice(i, 1); _curveHistoryRecord(); renderCurveEditor();
  const index = Math.min(i, c.channels[ch].length - 1);
  const next = document.querySelector(`#curve-body .curve-key[data-ch="${ch}"][data-index="${index}"] button`);
  (next || document.getElementById('curve-add-' + ch))?.focus();
}

function _curveChangedChannels(editor) {
  return CURVE_CH.filter(ch => _editSnapshot(editor.channels[ch] || []) !== _editSnapshot(editor.savedChannels[ch] || []));
}
function _curveSetSaving(editor, busy) {
  if (busy) _curveSaving.add(editor);
  else _curveSaving.delete(editor);
  if (curveEditor !== editor) return;
  document.getElementById("curve-save").disabled = document.getElementById("curve-reset").disabled = busy;
  _syncHistoryButtons("curve", _curveHistory, busy);
}

async function saveCurve() {
  const c = curveEditor; if (!c || _curveSaving.has(c)) return;
  const edits = Object.fromEntries(_curveChangedChannels(c).map(ch => [ch, c.channels[ch] || []]));
  if (!Object.keys(edits).length) { document.getElementById("curve-status").textContent = "No changes to save."; return; }
  _curveHistory?.endStep();
  _curveSetSaving(c, true);
  document.getElementById("curve-status").textContent = "Saving…";
  const project = _activeProjectName, submitted = _editSnapshot(c.channels);
  const current = () => curveEditor === c && project === _activeProjectName;
  const stopWorking = editorWorking('curve-overlay', current);
  try {
    const res = await api("/api/curve_save", { project, method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_rel: c.game_rel, edits }) });
    if (!current()) return;
    if (res.ok) {
      c.savedChannels = JSON.parse(submitted);
      const newer = _curveDirty();
      stopWorking();
      toast(`Saved: ${c.name}`, "success");
      if (newer) {
        loadSidebar();
        document.getElementById("curve-status").textContent = "Submitted edits saved; newer changes remain unsaved.";
      } else {
        const ov = document.getElementById('curve-overlay');
        let receipt;
        try {
          receipt = window.AtelierMaterialSaveFeedback?.beginRetiringReceipt?.(
            project, c.game_rel, 'vfx', ov, () => !ov.classList.contains('active'));
        } catch (_) { /* Optional presentation never blocks saving. */ }
        const held = receipt?.retire(() => {});
        closeCurveEditor(true);
        loadSidebar();
        if (held) receipt();
        else receipt?.dispose();
      }
    }
    else { stopWorking('error'); document.getElementById("curve-status").textContent = "Error: " + (res.error || "save failed"); }
  } catch (e) { stopWorking('error'); if (current()) document.getElementById("curve-status").textContent = "Error: " + e.message; }
  finally { stopWorking(); _curveSetSaving(c, false); }
}

async function resetCurve() {
  const c = curveEditor, project = _activeProjectName;
  if (!c || _curveSaving.has(c)) return;
  if (!(await _confirmAction("Restore this curve's original game values? This deletes the project's saved curve edits and discards the current draft.", 'Restore curve?', 'Restore'))) return;
  const current = () => curveEditor === c && project === _activeProjectName;
  if (!current() || _curveSaving.has(c)) return;
  const body = document.getElementById("curve-body");
  body.inert = true;
  _curveSetSaving(c, true);
  document.getElementById("curve-status").textContent = "Resetting…";
  const stopWorking = editorWorking('curve-overlay', current);
  try {
    const res = await api("/api/curve_reset", { project, method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_rel: c.game_rel }) });
    if (!current()) return;
    if (res.ok) {
      c.channels = res.channels || {}; c.stops = res.stops || []; c.savedChannels = JSON.parse(_editSnapshot(c.channels));
      _curveHistory?.reset(c.channels);
      renderCurveEditor(); _syncBulkEditorAction('curve');
      document.getElementById("curve-status").textContent = "Reset to vanilla."; toast(`Reset: ${c.name}`, "info"); }
    else { stopWorking('error'); document.getElementById("curve-status").textContent = "Error: " + (res.error || "reset failed"); }
  } catch (e) { stopWorking('error'); if (current()) document.getElementById("curve-status").textContent = "Error: " + e.message; }
  finally { stopWorking(); _curveSetSaving(c, false); if (current()) body.inert = false; }
}

async function closeCurveEditor(force = false) {
  if (force !== true && curveEditor && _curveSaving.has(curveEditor)) { document.getElementById('curve-status').textContent = 'Wait for this save or reset to finish before closing.'; return false; }
  if (force !== true && _curveDirty() && !(await _discardUnsaved(true, "curve edits"))) return false;
  ++_curveOpenRevision;
  const overlay = document.getElementById('curve-overlay');
  _decorateMaterialHead('', 'curve-overlay');
  if (window.AtelierContinuity) window.AtelierContinuity.closeEditor(overlay);
  else overlay.classList.remove('active');
  curveEditor = null;
  _curveSelectedTime = null;
  _curveDraggingStop = false;
  _syncBulkEditorAction();
  return true;
}

document.getElementById("curve-save").addEventListener("click", saveCurve);
document.getElementById("curve-reset").addEventListener("click", resetCurve);
document.getElementById("curve-close").addEventListener("click", closeCurveEditor);
document.getElementById("curve-overlay").addEventListener("click", e => {
  if (e.target.id === "curve-overlay") closeCurveEditor();
});
document.getElementById("curve-overlay").addEventListener("keydown", event => {
  if (event.defaultPrevented) return;
  const ov = document.getElementById("curve-overlay");
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
    event.preventDefault(); event.stopPropagation(); saveCurve();
  } else if (event.key === "Escape") {
    if (CSS.supports("selector(select:open)") && ov.querySelector("select:open")) return;
    event.preventDefault(); event.stopPropagation(); closeCurveEditor();
  }
});

// ── Niagara VFX editor (color-curve group recolor) ────────────────────────────
let vfxEditor = null;
let _vfxOpenRevision = 0;
const _vfxSaving = new WeakSet();

// A curve group has no parameter name to key its stored intensity by. Its export indices are read
// from the vanilla asset before any saved edit is overlaid, so the lowest one is stable across
// edits in a way group_id (an ordinal) would not be if grouping ever changed.
function _vfxKey(g) {
  const ix = g.export_indices || [];
  return "curve:" + (ix.length ? Math.min.apply(null, ix) : g.group_id);
}
function _vfxInten(g, saved) {                // HDR curves keep magnitude via a group intensity
  if (!g.is_hdr || g.channels !== 4) return 1;   // only colour groups render an intensity control
  return _pickInten(_stopsMax(g), saved, _vfxKey(g));
}
function _vhex(c) { return ("0" + Math.round(Math.min(255, Math.max(0, c * 255))).toString(16)).slice(-2); }
function _vStopHex(s, inten) { const n = Math.max(inten, 1e-6); return "#" + _vhex(s[0] / n) + _vhex(s[1] / n) + _vhex(s[2] / n); }
function _vfxGradCss(g) {
  const n = g.stops.length; if (!n) return "#222";
  const inten = Math.max(g.inten, 1e-6);
  const parts = g.stops.map((s, i) => {
    const a = s.length > 3 ? Math.min(1, Math.max(0, s[3])) : 1;
    return `rgba(${Math.round(Math.min(1, s[0] / inten) * 255)},${Math.round(Math.min(1, s[1] / inten) * 255)},${Math.round(Math.min(1, s[2] / inten) * 255)},${a.toFixed(3)}) ${(i / (n - 1) * 100).toFixed(1)}%`;
  });
  // checkerboard underlay so alpha reads visually
  return `linear-gradient(to right, ${parts.join(", ")}), repeating-conic-gradient(#5a5a5a 0% 25%, #888 0% 50%) 0 0 / 14px 14px`;
}

async function openVfxEditor(item) {
  if (vfxEditor && _vfxSaving.has(vfxEditor)) return;
  if (!(await _discardUnsaved(_vfxDirty(), 'VFX edits'))) return;
  window.AtelierRoster?.rememberEditor(item.game_rel,'vfx',_activeProjectName);
  const revision = ++_vfxOpenRevision, project = _activeProjectName;
  const current = () => revision === _vfxOpenRevision && project === _activeProjectName;
  window.AtelierMotionboard?.destroy(); vfxEditor = null;
  _syncBulkEditorAction();
  const ov = document.getElementById("vfx-overlay");
  window.AtelierMaterialSaveFeedback?.stopRetiring(ov);
  ov.classList.remove('has-motionboard');
  document.getElementById("vfx-title").textContent = item.name;
  document.getElementById("vfx-sub").textContent = item.game_rel || "";
  _beginEditorRead("vfx");
  window.AtelierViewerRail.clear(document.getElementById('vfx-body'));
  document.getElementById("vfx-body").inert = false;
  document.getElementById("vfx-tool").textContent = "VFX editor";
  document.getElementById("vfx-body").innerHTML = '<div class="spinner" style="margin:48px auto"></div>';
  if (window.AtelierContinuity) await window.AtelierContinuity.openEditor(ov, item.game_rel);
  else ov.classList.add("active");
  if (!current()) return;
  const stopWorking = editorWorking('vfx-overlay', current, 'loading');
  let res;
  try { res = await api(`/api/vfx_params?game_rel=${encodeURIComponent(item.game_rel)}`, {project}); }
  catch (e) { res = {ok: false, error: e.message}; }
  finally { stopWorking(res?.ok ? 'success' : 'error'); }
  if (!current()) return;
  if (!res?.ok) {
    _editorReadError('vfx', 'effect', res?.error || 'Could not read this effect.',
      () => { if (current()) openVfxEditor(item); });
    return;
  }
  vfxEditor = { game_rel: item.game_rel, name: item.name, kind: res.kind || "niagara",
                scalars: (res.scalars || []).map(x => ({ ...x })),
                vectors: (res.vectors || []).map(x => ({ ...x, inten: _pickInten(x.rgba, res.inten, x.name) })),
                groups: (res.groups || []).map(g => ({ ...g, stops:g.stops.map(s=>s.slice()), inten: _vfxInten(g, res.inten) })),
                unsupportedExports: res.unsupported_exports || [], unmatchedEdits: res.unmatched_edits || 0 };
  document.getElementById("vfx-tool").textContent = vfxEditor.kind === "mpc" ? "Parameter collection" : "VFX curves";
  _syncVfxActions(vfxEditor);
  _rememberVfxSaved(vfxEditor);
  _vfxHistory?.reset(_vfxHistoryState());
  _syncHistoryButtons("vfx", _vfxHistory);
  renderVfxEditor();
  _syncBulkEditorAction('vfx');
  loadSidebar();
}

// ── MaterialParameterCollection: UE's GLOBAL scalar / vector parameters ──────
// A skin's glow colour is often not a Niagara curve but a global parameter in an MPC, read by every
// material that references the collection — that is what diiea was changing in UE on 1031306 and
// could not find here. Same editor, different payload: named values instead of curve groups.
function renderMpcEditor() {
  const v = vfxEditor, host = document.getElementById('vfx-body');
  if (!v.vectors.length && !v.scalars.length) {
    window.AtelierViewerRail.clear(host);
    host.innerHTML = '<div class="mat-empty">This collection exposes no parameters.</div>';
    return;
  }
  const tools = [], controls = [], rows = [];
  if (v.vectors.length) {
    tools.push({key:'colours', label:'Colours', icon:'palette', title:'Shared colours',
      hint:'Choose a swatch or type its colour. Intensity sets the brightness. Alpha is stored separately.'});
    controls.push(`<div data-tool-pane="colours"><div class="mpc-format">${colorModeSeg()}</div>`);
    v.vectors.forEach((p, i) => {
      const name = _esc(p.name), n = Math.max(p.inten, 1e-6);
      const hex = _rgbHex(...p.rgba.slice(0,3), p.inten);
      rows.push(`<button type="button" id="mpc-vector-${i}" data-open="colours" data-field="mpchx${i}">
        <span class="mpc-sample" style="background-color:${hex}"></span>
        <span>${name}</span><span class="mpc-readout">${hex.toUpperCase()}</span></button>`);
      controls.push(`<section class="mpc-row">
        <label for="mpchx${i}" title="${name}">${name}</label>
        <div class="mpc-swatch">
          <input type="color" id="mpcsw${i}" aria-label="${name} colour picker" value="${hex}" oninput="mpcColor(${i},this.value)">
          <input class="mat-hex" id="mpchx${i}" type="text" spellcheck="false" title="Type or paste a colour in ${COLOR_LABELS[_colorMode]}"
            value="${fmtColor01(p.rgba[0] / n, p.rgba[1] / n, p.rgba[2] / n)}" onchange="mpcColorText(${i},this)">
        </div>
        <div class="mpc-value">
          <label for="mpcin${i}">Intensity</label>
          <input type="range" id="mpcir${i}" aria-label="${name} intensity" min="0" max="10" step="0.05" value="${Math.min(p.inten, 10)}" oninput="mpcInten(${i},this.value,1)">
          <input class="mat-num" id="mpcin${i}" type="number" step="0.05" value="${+p.inten.toFixed(3)}" oninput="mpcInten(${i},this.value,0)">
        </div>
        <label class="mpc-value">Alpha
          <input class="mat-num" id="mpca${i}" type="number" step="0.01" value="${+p.rgba[3].toFixed(3)}" oninput="mpcAlpha(${i},this.value)">
        </label>
      </section>`);
    });
    controls.push('</div>');
  }
  if (v.scalars.length) {
    tools.push({key:'values', label:'Values', icon:'sliders-horizontal', title:'Shared values',
      hint:'Move a slider or type a number. Each material decides how it uses that value.'});
    v.scalars.forEach((p, i) => {
      const max = Math.max(Math.abs(p.value) * 3, 1), name = _esc(p.name);
      rows.push(`<button type="button" id="mpc-scalar-${i}" data-open="values" data-field="mpcsn${i}">
        <span>${name}</span><span class="mpc-readout">${Number(p.value)}</span></button>`);
      controls.push(`<section data-tool-pane="values" class="mpc-row">
        <label title="${name}" for="mpcsn${i}">${name}</label>
        <div class="mpc-value">
          <input type="range" id="mpcsr${i}" aria-label="${name} slider" min="${Math.min(0, p.value)}" max="${max}" step="${max / 1000}" value="${p.value}" oninput="mpcScalar(${i},this.value,1)">
          <input class="mat-num" id="mpcsn${i}" type="number" step="any" value="${p.value}" oninput="mpcScalar(${i},this.value,0)">
        </div>
      </section>`);
    });
  }
  tools.push({key:'file', label:'File', icon:'folder', title:'Collection file'});
  host.innerHTML = `<section id="mpc-stage" class="editor-stage">
    <h3>Shared parameters</h3>
    <p>Changes affect every material that uses this collection, including other costumes.</p>
    ${rows.join('')}
  </section>
  <aside id="mpc-controls">${controls.join('')}
    <div class="editor-file" data-tool-pane="file">${_esc(v.game_rel || '')}</div>
  </aside>`;
  const rail = window.AtelierViewerRail.mount(host, {label:'Shared parameter tools', tools,
    controls:document.getElementById('mpc-controls')});
  document.getElementById('mpc-stage').addEventListener('click', event => {
    const button = event.target.closest('[data-open]');
    if (!button) return;
    rail.show(button.dataset.open);
    const input = document.getElementById(button.dataset.field);
    input.focus({preventScroll:true});
    input.closest('.mpc-row').scrollIntoView({block:'nearest'});
  });
}

function _mpcSyncRow(i, except) {
  const p = vfxEditor.vectors[i], n = Math.max(p.inten, 1e-6);
  const set = (id, val) => { const el = document.getElementById(id); if (el && id !== except) el.value = val; };
  set("mpchx" + i, fmtColor01(p.rgba[0] / n, p.rgba[1] / n, p.rgba[2] / n));
  set("mpcsw" + i, _rgbHex(p.rgba[0], p.rgba[1], p.rgba[2], p.inten));
  set("mpcir" + i, Math.min(p.inten, 10));
  set("mpcin" + i, +p.inten.toFixed(3));
  const sample = document.getElementById('mpc-vector-' + i);
  if (sample) {
    const hex = _rgbHex(...p.rgba.slice(0,3), p.inten);
    sample.querySelector('.mpc-sample').style.backgroundColor = hex;
    sample.querySelector('.mpc-readout').textContent = hex.toUpperCase();
  }
  const t = document.getElementById("mpchx" + i); if (t) t.classList.remove("bad");
}

function mpcColor(i, hex) {
  const p = vfxEditor.vectors[i], n = Math.max(p.inten, 1e-6);
  p.rgba[0] = parseInt(hex.substr(1, 2), 16) / 255 * n;
  p.rgba[1] = parseInt(hex.substr(3, 2), 16) / 255 * n;
  p.rgba[2] = parseInt(hex.substr(5, 2), 16) / 255 * n;
  _mpcSyncRow(i, "mpcsw" + i);
  _vfxHistoryRecord("mpccolor:" + i);
}
function mpcColorText(i, el) {
  const rgb = parseColor01(el.value);
  if (!rgb) { el.classList.add("bad"); return; }
  const p = vfxEditor.vectors[i], n = Math.max(p.inten, 1e-6);
  p.rgba[0] = rgb[0] * n; p.rgba[1] = rgb[1] * n; p.rgba[2] = rgb[2] * n;
  el.value = fmtColor01(rgb[0], rgb[1], rgb[2]);
  _mpcSyncRow(i, el.id);
  _vfxHistoryRecord();
}
function mpcInten(i, v, fromRange) {
  const p = vfxEditor.vectors[i], o = Math.max(p.inten, 1e-6), nv = parseFloat(v) || 0;
  p.rgba[0] = p.rgba[0] / o * nv; p.rgba[1] = p.rgba[1] / o * nv; p.rgba[2] = p.rgba[2] / o * nv; p.inten = nv;
  _mpcSyncRow(i, (fromRange ? "mpcir" : "mpcin") + i);
  _vfxHistoryRecord("mpcinten:" + i);
}
function mpcAlpha(i, v) {
  vfxEditor.vectors[i].rgba[3] = parseFloat(v) || 0;
  _vfxHistoryRecord("mpcalpha:" + i);
}
function mpcScalar(i, v, fromRange) {
  vfxEditor.scalars[i].value = parseFloat(v) || 0;
  const other = document.getElementById((fromRange ? "mpcsn" : "mpcsr") + i); if (other) other.value = v;
  const readout = document.querySelector('#mpc-scalar-' + i + ' .mpc-readout');
  if (readout) readout.textContent = vfxEditor.scalars[i].value;
  _vfxHistoryRecord("mpcscalar:" + i);
}

const _VFX_CHAN_COLS = ["#e05a5a", "#5ae06a", "#5a8ae0", "#cccccc"];
function _vfxSpark(g) {                                    // SVG line preview for scalar/vector curves
  const W = 300, H = 56, pad = 5, n = g.stops.length; if (!n) return "";
  let mn = Infinity, mx = -Infinity;
  g.stops.forEach(s => { for (let c = 0; c < g.channels; c++) { mn = Math.min(mn, s[c]); mx = Math.max(mx, s[c]); } });
  if (!isFinite(mn)) { mn = 0; mx = 1; }
  if (mx - mn < 1e-6) { mx = mn + 1; mn -= 0; }
  const x = i => pad + (n === 1 ? 0 : i / (n - 1) * (W - 2 * pad));
  const y = val => H - pad - (val - mn) / (mx - mn) * (H - 2 * pad);
  let paths = "";
  for (let c = 0; c < g.channels; c++) {
    const pts = g.stops.map((s, i) => `${x(i).toFixed(1)},${y(s[c]).toFixed(1)}`).join(" ");
    paths += `<polyline points="${pts}" fill="none" stroke="${_VFX_CHAN_COLS[c % 4]}" stroke-width="1.5"/>`;
  }
  return `<svg class="vfx-spark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">${paths}` +
         `<text x="4" y="11" fill="#888" font-size="9">${mn.toFixed(2)} … ${mx.toFixed(2)}</text></svg>`;
}

function renderVfxEditor() {
  const v = vfxEditor; if (!v) return;
  window.AtelierMotionboard?.destroy();
  document.getElementById('vfx-overlay').classList.toggle('has-motionboard', v.kind !== 'mpc' && !!v.groups.length && !!window.AtelierMotionboard);
  if (v.kind === 'mpc') { renderMpcEditor(); return; }
  window.AtelierViewerRail.clear(document.getElementById('vfx-body'));
  if (!v.groups.length) { document.getElementById("vfx-body").innerHTML = `<div class="mat-empty">This VFX exposes no editable curves.</div>`; return; }
  let h = "";
  v.groups.forEach((g, gi) => {
    const owners = _matEscape(g.label || `${g.export_indices.length} exports`);
    const extra  = g.export_indices.length > 1 ? ` ×${g.export_indices.length}` : "";
    h += `<section class="vfx-control-group" data-vfx-group="${gi}"><div class="mat-section">${_matEscape(g.kind)} curve — ${owners}${extra}${g.is_hdr ? " · HDR" : ""}</div>`;
    if (g.channels === 4) {                               // color / emission: gradient + swatches + alpha
      h += `<div class="curve-preview" id="vgrad${gi}"></div>`;
      if (g.is_hdr) {
        h += `<div class="mat-row"><label>intensity</label>
          <input type="range" id="vint${gi}" min="0" max="20" step="0.1" value="${Math.min(g.inten, 20)}" oninput="vfxInten(${gi},this.value,1)">
          <input class="mat-num" id="vinn${gi}" type="number" step="0.1" value="${+g.inten.toFixed(2)}" oninput="vfxInten(${gi},this.value,0)"></div>`;
      }
      h += `<div class="vfx-stops">`;
      g.stops.forEach((s, si) => {
        const a = s.length > 3 ? s[3] : 1;
        h += `<div class="vfx-stop">
          <input type="color" data-vfx-color="${si}" aria-label="Stop ${si+1} RGB" value="${_vStopHex(s, g.inten)}" oninput="vfxStop(${gi},${si},this.value)">
          <input class="vfx-alpha" data-vfx-stop="${si}" data-vfx-channel="3" type="number" min="0" max="1" step="0.05" value="${+(+a).toFixed(2)}" title="alpha (opacity)" aria-label="Stop ${si+1} alpha" oninput="vfxAlpha(${gi},${si},this.value)">
        </div>`;
      });
      h += `</div>`;
    } else {                                              // scalar / vector: line preview + value inputs
      h += `<div class="vfx-spark-wrap" id="vspark${gi}">${_vfxSpark(g)}</div>`;
      h += `<div class="vfx-vals">`;
      g.stops.forEach((s, si) => {
        h += `<div class="vfx-val">`;
        for (let c = 0; c < g.channels; c++)
          h += `<input type="number" step="any" data-vfx-stop="${si}" data-vfx-channel="${c}" aria-label="Stop ${si+1} component ${c+1}" value="${s[c]}" oninput="vfxVal(${gi},${si},${c},this.value)">`;
        h += `</div>`;
      });
      h += `</div>`;
    }
    h += '</section>';
  });
  const body = document.getElementById('vfx-body'), controls = document.createElement('div');
  controls.innerHTML = h; body.replaceChildren();
  if (window.AtelierMotionboard) AtelierMotionboard.mount(body, v, {
    setValue:vfxVal, restore:restoreVfxTrack, savedGroup:i=>v.savedGroups[i], isDirty:()=>_vfxDirty(),
    beginPoint:(group, stop, channel) => _vfxHistory?.beginGesture('vfx:' + group + ':' + stop + ':' + channel),
    endPoint:() => _vfxHistory?.endStep(),
  }, controls); else body.append(controls);
  v.groups.forEach((g, gi) => {
    if (g.channels === 4) { const el = document.getElementById("vgrad" + gi); if (el) el.style.background = _vfxGradCss(g); }
  });
}

function _rememberVfxSaved(v) {
  v.baseline = _vfxSnapshot(v);
  v.savedGroups = JSON.parse(v.baseline).groups;
}
function _refreshVfxGroup(gi, fromHistory = false) {
  const g = vfxEditor?.groups[gi]; if (!g) return;
  const gradient = document.getElementById('vgrad'+gi); if (gradient) gradient.style.background = _vfxGradCss(g);
  const spark = document.getElementById('vspark'+gi); if (spark) spark.innerHTML = _vfxSpark(g);
  document.querySelectorAll(`[data-vfx-group="${gi}"] input`).forEach(input => {
    if (!fromHistory && input === document.activeElement) return;
    if (input.dataset.vfxColor != null) input.value = _vStopHex(g.stops[Number(input.dataset.vfxColor)], g.inten);
    else if (input.dataset.vfxStop != null) input.value = g.stops[Number(input.dataset.vfxStop)][Number(input.dataset.vfxChannel)];
  });
  for (const id of ['vint'+gi, 'vinn'+gi]) { const node=document.getElementById(id); if(node && (fromHistory || node!==document.activeElement)) node.value=g.inten; }
  if (!fromHistory) window.AtelierMotionboard?.sync(gi);
  const status=document.getElementById('vfx-status');
  if (!_vfxDirty() && status.textContent.startsWith('Submitted edits saved; newer')) status.textContent='Saved changes restored.';
}
function restoreVfxTrack(gi, mode, point, channel) {
  const v=vfxEditor, g=v?.groups[gi]; if (!g) return;
  const saved=v.savedGroups[gi], reference=mode==='original' ? g.original_stops : saved.stops;
  if (!reference) return;
  if (point != null) {
    const time=g.stops.length===1 ? 0 : point/(g.stops.length-1);
    _vfxHistory?.endStep();
    vfxVal(gi,point,channel,AtelierMotionboardData.sample(mode==='original' ? g.original_samples || reference : reference,time)[channel]);
    _vfxHistory?.endStep();
  } else {
    g.stops=reference.map(stop=>stop.slice());
    delete g.beforeZero;
    g.inten=mode==='original' ? _vfxInten(g) : saved.inten;
    if (mode==='original' && g.has_saved_edit || mode==='saved' && saved.restore_original) g.restore_original=true;
    else delete g.restore_original;
    _vfxHistoryRecord();
    _refreshVfxGroup(gi, true);
    window.AtelierMotionboard?.sync(gi, { forceValue: true });
  }
}

function vfxVal(gi, si, ci, val) {
  const g = vfxEditor.groups[gi], x = parseFloat(val);
  if (!Number.isFinite(x) || Math.abs(x)>3.4028234663852886e38) return;
  delete g.restore_original;
  if (ci < 3 && g.beforeZero && x !== 0) { delete g.beforeZero; g.inten = 1; }
  g.stops[si][ci] = x;
  _refreshVfxGroup(gi);
  _vfxHistoryRecord("vfx:" + gi + ":" + si + ":" + ci);
}

function vfxStop(gi, si, hex) {
  const g = vfxEditor.groups[gi], s = g.stops[si];
  if (g.beforeZero) { delete g.beforeZero; g.inten = 1; }
  const n = Math.max(g.inten, 1e-6);
  delete g.restore_original;
  s[0] = parseInt(hex.substr(1, 2), 16) / 255 * n;
  s[1] = parseInt(hex.substr(3, 2), 16) / 255 * n;
  s[2] = parseInt(hex.substr(5, 2), 16) / 255 * n;
  _refreshVfxGroup(gi);
  _vfxHistoryRecord("vfxstop:" + gi + ":" + si);
}
function vfxAlpha(gi, si, v) {
  const g = vfxEditor.groups[gi], s = g.stops[si], a = parseFloat(v);
  if (!Number.isFinite(a)) return;
  delete g.restore_original;
  while (s.length < 4) s.push(1);
  s[3] = Math.min(1, Math.max(0, a));
  _refreshVfxGroup(gi);
  _vfxHistoryRecord("vfxalpha:" + gi + ":" + si);
}
function vfxInten(gi, val, fromRange) {
  const g = vfxEditor.groups[gi], nv = parseFloat(val);
  if (!Number.isFinite(nv) || nv < 0 || nv === g.inten) return;
  // Retain RGB while the brightness slider is at zero. This lives in undo
  // history only. Actual stops, including any later alpha edits, are saved.
  const source = g.beforeZero || g;
  const k = nv / Math.max(source.inten, 1e-6);
  if (source.stops.some(s => s.slice(0,3).some(x => !Number.isFinite(x*k) || Math.abs(x*k) > 3.4028234663852886e38))) return;
  delete g.restore_original;
  if (nv === 0) g.beforeZero = {inten:g.inten, stops:g.stops.map(s => s.slice(0,3))};
  else delete g.beforeZero;
  g.stops.forEach((s, i) => {
    for (let c = 0; c < 3; c++) s[c] = source.stops[i][c] * k;
  });
  g.inten = nv;
  const other = document.getElementById((fromRange ? "vinn" : "vint") + gi); if (other) other.value = val;
  _refreshVfxGroup(gi);
  _vfxHistoryRecord("vfxinten:" + gi);
}

function _hasVfxInputs(v) {
  return v.kind === 'mpc' ? !!(v.scalars.length || v.vectors.length) : !!v.groups.length;
}
function _syncVfxActions(v) {
  const editable = _hasVfxInputs(v);
  document.getElementById('vfx-save').disabled = !editable;
  // Reset can still remove a saved edit which no longer matches a game track.
  document.getElementById('vfx-reset').disabled = !editable && !v.unmatchedEdits &&
    !Object.values(sidebarData).some(row => row.game_rel === v.game_rel);
  if (!editable && v.unmatchedEdits && !document.getElementById('vfx-status').textContent) {
    document.getElementById('vfx-status').textContent = 'Some saved edits no longer match this effect. Reset removes them.';
  }
}
async function saveVfx() {
  const v = vfxEditor; if (!v || !_hasVfxInputs(v) || _vfxSaving.has(v)) return;
  const project = _activeProjectName, submitted = _vfxSnapshot(v);
  const current = () => vfxEditor === v && project === _activeProjectName;
  _vfxHistory?.endStep();
  _vfxSaving.add(v);
  _syncHistoryButtons("vfx", _vfxHistory, true);
  document.getElementById('vfx-save').disabled = document.getElementById('vfx-reset').disabled = true;
  document.getElementById("vfx-status").textContent = "Saving…";
  const editedGroups = v.groups.filter(g => !g.restore_original && (!window.AtelierMotionboardData || AtelierMotionboardData.modified(g)));
  const groups = editedGroups.map(g => ({ export_indices: g.export_indices, stops: g.stops,
                                      sample_count: g.sample_count, channels: g.channels }));
  // an MPC has no curve groups — it saves named scalars/vectors instead
  const scalars = {}, vectors = {};
  (v.scalars || []).forEach(p => { scalars[p.name] = p.value; });
  (v.vectors || []).forEach(p => { vectors[p.name] = p.rgba; });
  // Both payload shapes carry colours, and only one of them is populated for a given asset, so the
  // two intensity maps can share one store — an MPC keys by parameter name, a curve by export index.
  const inten = { ..._intenMap(v.vectors, p => p.name, p => _derivedInten(p.rgba)),
                  ..._intenMap(editedGroups,  _vfxKey,       g => _vfxInten(g)) };
  const stopWorking = editorWorking('vfx-overlay', current);
  try {
    const res = await api("/api/vfx_save", { project, method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_rel: v.game_rel, groups, scalars, vectors, inten }) });
    if (res.ok) {
      toast(`Saved: ${v.name}`, 'success'); _warnIntenLost(res, inten);
      if (project === _activeProjectName) loadSidebar();
      if (current()) {
        const saved=JSON.parse(submitted);
        saved.groups.forEach((group,i)=>{
          const intent=group.restore_original, live=v.groups[i];
          group.restore_original=false;
          const actual=(res.groups || []).find(g=>g.export_indices?.some(index=>live.export_indices.includes(index)));
          if (actual) live.has_saved_edit=!!actual.has_saved_edit;
          if (live.restore_original && (actual && !actual.has_saved_edit || intent && window.AtelierMotionboardData?.equal(live.stops,group.stops))) delete live.restore_original;
        });
        v.baseline=JSON.stringify(saved); v.savedGroups=saved.groups;
        const newer = _vfxSnapshot(v) !== v.baseline;
        stopWorking();
        if (newer) { document.getElementById('vfx-status').textContent = 'Submitted edits saved; newer changes remain unsaved.'; window.AtelierMotionboard?.sync(); }
        else {
          const ov = document.getElementById('vfx-overlay');
          let receipt;
          try {
            const mbCanvas = v.kind !== 'mpc' ? document.getElementById('mb-canvas') : null;
            const sample = mbCanvas ? window.AtelierAssetHandoff?.samplePixels?.(mbCanvas) : null;
            receipt = window.AtelierMaterialSaveFeedback?.beginRetiringReceipt?.(
              project, v.game_rel, 'vfx', ov, () => !ov.classList.contains('active'), sample);
          } catch (_) { /* Optional presentation never blocks saving. */ }
          const held = receipt?.retire(() => {});
          closeVfxEditor(true);
          if (held) receipt();
          else receipt?.dispose();
        }
      }
    } else { stopWorking('error'); if (current()) document.getElementById("vfx-status").textContent = "Error: " + (res.error || "save failed"); }
  } catch (e) { stopWorking('error'); if (current()) document.getElementById("vfx-status").textContent = "Error: " + e.message; }
  finally {
    stopWorking?.();
    _vfxSaving.delete(v);
    if (current()) { _syncVfxActions(v); _syncHistoryButtons("vfx", _vfxHistory); }
  }
}
async function resetVfx() {
  const v = vfxEditor; if (!v || _vfxSaving.has(v)) return;
  const project = _activeProjectName;
  if (!(await _confirmAction("Restore this effect's original game values? This deletes the project's saved VFX edits and discards the current draft.", 'Restore effect?', 'Restore'))) return;
  if (vfxEditor !== v || project !== _activeProjectName || _vfxSaving.has(v)) return;
  const current = () => vfxEditor === v && project === _activeProjectName;
  _vfxSaving.add(v); document.getElementById('vfx-body').inert = true;
  _syncHistoryButtons("vfx", _vfxHistory, true);
  document.getElementById('vfx-save').disabled = document.getElementById('vfx-reset').disabled = true;
  document.getElementById("vfx-status").textContent = "Resetting…";
  const stopWorking = editorWorking('vfx-overlay', current);
  try {
    const res = await api("/api/vfx_reset", { project, method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_rel: v.game_rel }) });
    if (!current()) return;
    if (res.ok) { v.groups  = (res.groups  || []).map(g => ({ ...g, inten: _vfxInten(g, res.inten) }));
                  v.scalars = (res.scalars || []).map(x => ({ ...x }));
                  v.vectors = (res.vectors || []).map(x => ({ ...x, inten: _pickInten(x.rgba, res.inten, x.name) }));
                  v.unsupportedExports=res.unsupported_exports || []; v.unmatchedEdits=res.unmatched_edits || 0;
                  _rememberVfxSaved(v); _vfxHistory?.reset(_vfxHistoryState()); renderVfxEditor(); _syncBulkEditorAction('vfx'); loadSidebar();
      document.getElementById("vfx-status").textContent = "Reset to vanilla."; toast(`Reset: ${v.name}`, "info"); }
    else document.getElementById("vfx-status").textContent = "Error: " + (res.error || "reset failed");
  } catch (e) { if (current()) document.getElementById("vfx-status").textContent = "Error: " + e.message; }
  finally {
    stopWorking();
    _vfxSaving.delete(v);
    if (current()) {
      document.getElementById('vfx-body').inert = false;
      _syncVfxActions(v);
      _syncHistoryButtons("vfx", _vfxHistory);
    }
  }
}
async function closeVfxEditor(force = false) {
  if (force !== true && vfxEditor && _vfxSaving.has(vfxEditor)) { document.getElementById('vfx-status').textContent = 'Wait for this save or reset to finish before closing.'; return false; }
  if (force !== true && _vfxDirty() && !(await _discardUnsaved(true, "VFX edits"))) return false;
  ++_vfxOpenRevision; window.AtelierMotionboard?.destroy();
  window.AtelierViewerRail.clear(document.getElementById('vfx-body'));
  const overlay = document.getElementById('vfx-overlay');
  if (window.AtelierContinuity) window.AtelierContinuity.closeEditor(overlay);
  else overlay.classList.remove('active');
  vfxEditor = null;
  _syncBulkEditorAction();
  return true;
}

document.getElementById("vfx-save").addEventListener("click", saveVfx);
document.getElementById("vfx-reset").addEventListener("click", resetVfx);
document.getElementById("vfx-close").addEventListener("click", closeVfxEditor);
document.getElementById("vfx-overlay").addEventListener("click", e => {
  if (e.target.id === "vfx-overlay") closeVfxEditor();
});
{
  const overlay=document.getElementById('vfx-overlay'), panel=overlay.querySelector('.mat-modal');
  panel.tabIndex=-1; panel.setAttribute('role','dialog'); panel.setAttribute('aria-modal','true'); panel.setAttribute('aria-labelledby','vfx-title');
  window.AtelierJobDialogs?.trap(overlay,panel,closeVfxEditor);
  overlay.addEventListener('keydown',event=>{
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase()==='s') { event.preventDefault(); event.stopPropagation(); saveVfx(); }
  });
}

// Install this guard only after both editor bindings exist. Native upgrades
// can reload the page while the first classic scripts are still loading.
window.addEventListener("beforeunload", event => {
  if (event.defaultPrevented) return;
  if (_otherEditorsDirty() || (curveEditor && _curveSaving.has(curveEditor)) || (vfxEditor && _vfxSaving.has(vfxEditor))) {
    event.preventDefault(); event.returnValue = "An editor has unsaved changes.";
  }
});
