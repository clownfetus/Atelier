// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"use strict";

// ── icons ─────────────────────────────────────────────────────────────────────
lucide.createIcons();

// ── persisted settings ────────────────────────────────────────────────────────
// WebKitGTK defines no localStorage at all in an ephemeral (private_mode) session, and touching it
// then throws a ReferenceError that takes the whole script down before init() ever runs. window.py
// asks for a persistent store, but every access still goes through here so a storage failure can
// only cost us the saved value, never the app.
const _store = {
  get(k, dflt = null) { try { const v = localStorage.getItem(k); return v === null ? dflt : v; } catch (_) { return dflt; } },
  set(k, v)           { try { localStorage.setItem(k, String(v)); } catch (_) {} },
};

// ── state ─────────────────────────────────────────────────────────────────────
const NAV_ROOT    = { path: "" };
let   nav         = { ...NAV_ROOT };
let   history     = [{ ...NAV_ROOT }];
let   histIdx     = 0;
let   allItems    = [];      // current grid items (raw from server)
let   sidebarData = {};      // token -> {name, game_rel, skin_id, char_name, skin_name, selected}
let   importing   = null;
let   pendingImportAll = null;
let   suppressChangeToastUntil = Date.now() + 5000;
let   suppressedImportGameRels = new Set();
let   _pathLabels = {};      // "Characters/1234" -> "1234 — Spider-Man" (cached from browse results)
const _folderArtwork = {};  // Reuse the catalogue artwork already shown on folder cards.
let   _modsFolderSet   = false;
let   _modsFolderPath  = "";
let   _copyToMods      = false; // Last destination chosen in mod review this session.
let   _imageEditorName = "";  // Settings → Image editor, as texture menus name it ("" = default image app)
let   _pathsMode     = false; // setup overlay opened as the editable Settings panel (vs first-run)
let   _pendingOverwriteConfirm = null;

// ── handler registry ──────────────────────────────────────────────────────────
const ASSET_HANDLERS = {
  texture:  { import_endpoint: "/api/import_texture",  preview: true,  icon: "image"        },
  material: { import_endpoint: "/api/import_material", preview: false, icon: "circle-star"  },
  vfx:      { import_endpoint: "/api/import_vfx",      preview: false, icon: "sparkles"     },
  mesh:     { import_endpoint: null,                   preview: false, icon: "scan-box"     },
  curve:    { import_endpoint: "/api/curve_params",    preview: false, icon: "spline"       },
  widget:   { import_endpoint: null,                   preview: false, icon: "swatch-book" },
  audio:    { import_endpoint: null,                   preview: false, icon: "audio-waveform" },
  animation:{ import_endpoint: null,                   preview: false, icon: "animation-keyframes" },
};
function handlerFor(ft) { return ASSET_HANDLERS[ft] || { import_endpoint: "/api/import", preview: false, icon: "file-question" }; }

const ASSET_ICON_CLS = {
  texture:  "texture-icon",
  vfx:      "vfx-icon",
  material: "material-icon",
  mesh:     "mesh-icon",
  curve:    "curve-icon",
  widget:   "widget-icon",
  audio:    "audio-icon",
  animation:"animation-icon",
};
function assetIconCls(ft) { return ASSET_ICON_CLS[ft] || "unhandled-icon"; }

function folderIconCls(name) {
  return AtelierFolderIcons.classFor(name);
}

const ICON_CLS_TO_LUCIDE = {
  ...AtelierFolderIcons.symbols,
  "texture-icon":         "image",
  "vfx-icon":             "sparkles",
  "material-icon":        "circle-star",
  "mesh-icon":            "scan-box",
  "curve-icon":           "spline",
  "widget-icon":          "swatch-book",
  "audio-icon":           "audio-waveform",
  "animation-icon":       "animation-keyframes",
  "unhandled-icon":       "file-question",
};

// ── helpers ───────────────────────────────────────────────────────────────────
let _activeProjectName = "";
function projectFetch(path, opts = {}, project = _activeProjectName) {
  // The server only accepts JSON for state changes (see atelier/web/app.py), so a POST with no
  // body or a plain string body is sent as JSON; FormData and Blob uploads keep their own type.
  const sendsJson = String(opts.method || "GET").toUpperCase() !== "GET" &&
    (opts.body == null || typeof opts.body === "string") &&
    !Object.keys(opts.headers || {}).some(name => name.toLowerCase() === "content-type");
  return fetch(path, { ...opts, headers: { ...opts.headers,
    ...(sendsJson ? { "Content-Type": "application/json" } : {}),
    "X-Atelier-Project": encodeURIComponent(project) } });
}
window.atelierProject = () => _activeProjectName;
window.atelierFetch = projectFetch;
const _libraryQuery = () => window.AtelierSearch?.query() ?? document.getElementById('search-input').value.trim();
async function api(path, opts = {}) {
  const { project = _activeProjectName, ...requestOpts } = opts;
  const res = await projectFetch(path, requestOpts, project);
  try {
    return await res.json();
  } catch {
    return { ok: false, error: `server error (${res.status})` };
  }
}

// The small glyph beside an editor's Save button while a request from its own controls runs: a save,
// a reset, a replacement, an upload or a bake. Opening an editor shows none, and panels stay still.
// The setup page has its own glyph. `asset` names a loader only where the request really is that
// asset's (D16); the material editor's own saves are the material's. Requests that overlap in one
// editor share its glyph, which goes when the last of them ends.
const _editorBusy = new Map();
function editorWorking(overlayId, current, kind = 'saving', asset) {
  if (kind !== 'saving' || overlayId === 'setup-overlay') return () => {};
  const overlay = document.getElementById(overlayId), panel = overlay?.querySelector('.modal');
  let shared = _editorBusy.get(overlayId);
  if (!shared) {
    const live = () => current() && overlay.classList.contains('active');
    let badge = null;
    try { badge = window.AtelierMaterialSaveFeedback?.saving(panel?.querySelector('[id$="-save"]'), live, asset ?? (overlayId === 'material-overlay' ? 'material' : undefined)); }
    catch (_) { /* Presentation is optional. */ }
    shared = {badge, holders: 0};
    _editorBusy.set(overlayId, shared);
  }
  shared.holders++;
  let released = false;
  return () => {
    if (released) return;
    released = true;
    if (--shared.holders > 0) return;
    if (_editorBusy.get(overlayId) === shared) _editorBusy.delete(overlayId);
    try { shared.badge?.(); } catch (_) { /* Presentation is optional. */ }
  };
}

async function _confirmAction(body, title, confirmLabel, tone = 'danger', owner = null) {
  const project = _activeProjectName;
  const editors = [matEditor, curveEditor, vfxEditor];
  const accepted = await AtelierDialog.confirm({title, body, confirmLabel, tone, owner});
  return accepted && project === _activeProjectName &&
    editors.every((editor, i) => editor === [matEditor, curveEditor, vfxEditor][i]);
}

// Reveal in the file manager. The endpoint reports why it could not, so surface that instead of
// firing and forgetting — a silent no-op here was reported as "Open in Explorer does nothing".
async function revealInExplorer(gameRel, project) {
  try {
    const r = await projectFetch("/api/open_explorer", {method:"POST", body:JSON.stringify({game_rel:gameRel})}, project);
    const d = await r.json();
    if (!d.ok) toast(d.error || "Could not open the file manager", "warning", 6000);
  } catch (e) {
    toast(`Could not open the file manager: ${e.message}`, "warning", 6000);
  }
}

async function showProjectFolder() {
  const project = _activeProjectName;
  try {
    const response = await projectFetch("/api/open_projects_folder", {method:"POST"}, project);
    const result = await response.json().catch(() => null);
    if (!response.ok || !result?.ok) throw new Error(result?.error || "Could not open the project folder.");
    if (project === _activeProjectName) toast("Project folder opened", "success");
  } catch (error) {
    if (project === _activeProjectName) toast(error.message || "Could not open the project folder.", "warning", 6000);
  }
}

// Toasts fold away through AtelierPolish.leave when it is available; otherwise they go at once.
function leaveToast(el, remove) {
  try { if (window.AtelierPolish?.leave) { window.AtelierPolish.leave(el, remove); return; } } catch (_) { /* Fall through. */ }
  remove();
}

// The link that reports an error goes after the message, which keeps its own element so the text
// is found and read on its own.
function addReportLink(holder, message) {
  try {
    const link = window.AtelierReports?.reportThisLink(message);
    if (!link) return;
    const text = document.createElement('span');
    text.textContent = message;
    holder.replaceChildren(text, ' ', link);
  } catch (_) { /* The message alone is still shown. */ }
}

function toastSpinner(msg, options) {
  try { if (window.AtelierExportFeedback) return window.AtelierExportFeedback.toast(msg, 'info', 0, 'busy', options); }
  catch (_) { /* Static operation feedback remains available. */ }
  const el = document.createElement("div");
  el.className = "toast";
  el.innerHTML = '<div class="spinner"></div><span></span>';
  el.lastElementChild.textContent = msg;
  el.resolve = (message, state = 'success', duration = 4000) => {
    el.className = `toast ${state === 'error' ? 'warning' : state}`;
    el.firstElementChild.remove(); el.lastElementChild.textContent = message;
    if (state === 'error') addReportLink(el.lastElementChild, message);
    const icon = document.createElement('i'); icon.dataset.lucide = state === 'success' ? 'check-circle' : 'alert-triangle';
    el.prepend(icon); lucide.createIcons({nodes:[el]});
    try { window.AtelierToastGlyph?.icon(el, state === 'error' ? 'error' : state); } catch (_) {}
    setTimeout(() => leaveToast(el, () => el.remove()), duration);
  };
  document.getElementById("toast-area").appendChild(el);
  return el;
}

function renderTrayProgress() {
  for (const row of document.getElementById('tray-progress').children)
    row.hidden = row.dataset.project !== _activeProjectName;
}
function trayProgress(message, project = _activeProjectName, options) {
  const row = toastSpinner(message, options);
  row.dataset.project = project;
  document.getElementById('tray-progress').append(row);
  renderTrayProgress();
  return row;
}

const _collatedToasts = new Map();
function toast(msg, type = "info", duration = 3200, instance = '') {
  const key = type + '\n' + msg + '\n' + instance, existing = _collatedToasts.get(key);
  if (existing?.el.isConnected) { existing.repeat(); return existing.el; }
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  const icon = type === "success" ? "check-circle"
             : type === "warning" ? "alert-triangle"
             : "info";
  el.innerHTML = `<i data-lucide="${icon}" size="14"></i><span></span>`;
  el.querySelector('span').textContent = msg;
  // Every error message gets a Report this link that opens the form with the error filled in.
  if (type === "warning" || type === "error") addReportLink(el.querySelector('span'), msg);
  document.getElementById("toast-area").appendChild(el);
  lucide.createIcons({ nodes: [el] });
  el.setAttribute('role','status'); el.setAttribute('aria-atomic','true');
  let remaining = duration, start = Date.now(), t, repeats = 1, hovered = false;
  const remove = el.remove.bind(el);
  el.remove = () => { clearTimeout(t); if (_collatedToasts.get(key)?.el === el) _collatedToasts.delete(key); leaveToast(el, remove); };
  const reset = () => {
    clearTimeout(t); remaining = duration; start = Date.now();
    el.classList.remove('toast-timed'); el.style.setProperty('--toast-duration', duration+'ms'); void el.offsetWidth; el.classList.add('toast-timed');
    if (!hovered) t = setTimeout(() => el.remove(), remaining);
  };
  _collatedToasts.set(key,{el,repeat:() => {
    let badge = el.querySelector('.toast-repeat');
    if (!badge) { badge = document.createElement('span'); badge.className = 'toast-repeat'; el.append(badge); }
    badge.textContent = '×' + (++repeats);badge.setAttribute('aria-label',repeats+' repeats');
    reset();
    window.AtelierPolish?.play(badge,[{transform:'scale(.85)'},{transform:'scale(1)'}],120);
  }});
  reset();
  el.addEventListener("mouseenter", () => { hovered = true; clearTimeout(t); remaining = Math.max(0, remaining-(Date.now()-start)); });
  el.addEventListener("mouseleave", () => { hovered = false; start = Date.now(); t = setTimeout(() => el.remove(), remaining); });
  el.addEventListener("click", () => el.remove());
  try {window.AtelierToastGlyph?.icon(el,type);}catch(_){}
  return el;
}

function setStatus(msg) {
  document.getElementById("status-msg").textContent = msg;
}

function toastExportFeedback(msg, type, duration, state, options) {
  try {
    if (window.AtelierExportFeedback) return window.AtelierExportFeedback.toast(msg, type, duration, state, options);
  } catch (error) { console.warn("Export animation unavailable", error); }
  // Export still works when the optional animation scripts fail to load.
  if (state === "busy") return toastSpinner(msg);
  toast(msg, type === "error" ? "warning" : type, duration);
}

function beginExportFeedback(project, options) {
  let finish;
  try { finish = window.AtelierExportFeedback?.begin(document.getElementById("install-btn"), project, options); }
  catch (error) { console.warn("Export animation unavailable", error); }
  return state => {
    try { finish?.(state); }
    catch (error) { console.warn("Export animation unavailable", error); }
  };
}

function toastMaterialSave(msg, state = "success", duration = 4000) {
  try {
    if (window.AtelierMaterialSaveFeedback) return window.AtelierMaterialSaveFeedback.toast(msg, state, duration);
  } catch (error) { console.warn("Material save feedback unavailable", error); }
  try { return toast(msg, state === "error" ? "warning" : state, duration); }
  catch (error) { console.warn("Material save notification unavailable", error); }
  return null;
}

function skinIdFromPath(path) {
  const m = (path || "").match(/^Characters\/\d{4}\/(\d{7})/i);
  return m ? m[1] : null;
}

// ── navigation ────────────────────────────────────────────────────────────────
let rosterOpen = null;
function cancelRosterOpen() {
  if (!rosterOpen) return;
  rosterOpen.controller.abort();
  rosterOpen.tile?.removeAttribute('aria-busy');
  rosterOpen = null;
}
window.atelierCancelRosterOpen = cancelRosterOpen;

async function openRosterSkin(skin, tile, section = null) {
  const project = _activeProjectName, skinId = skin.path?.split('/').at(-1);
  if (!/^\d{7}$/.test(skinId || '') || document.body.dataset.page !== 'library') return;
  if (rosterOpen?.tile === tile && tile) return;
  cancelRosterOpen();
  const controller = new AbortController();
  const intent = rosterOpen = {controller, tile};
  const current = () => rosterOpen === intent && project === _activeProjectName &&
    !_projectOpening && document.body.dataset.page === 'library';
  tile?.setAttribute('aria-busy', 'true');
  const viewport = document.getElementById('viewport-overlay');
  let interacted = false;
  if (section) {
    const stop = () => { interacted = true; };
    for (const event of ['pointerdown','keydown','wheel'])
      viewport.addEventListener(event, stop, {capture:true, signal:controller.signal});
  }
  try {
    const lobby = section?.form != null;
    const result = await api((lobby ? '/api/skin_lobby_forms' : '/api/skin_meshes') +
      '?skin_id=' + encodeURIComponent(skinId), {project, signal:controller.signal});
    if (!current()) return;
    const meshes = lobby ? result.forms?.find(form => form.shape === section.form)?.meshes : result;
    if (section && !meshes?.some?.(mesh => mesh.game_rel === section.mesh_game_rel)) {
      void pushNav({path:skin.path});
      toast('The previous model is unavailable. Its costume folder is open.', 'info');
      return;
    }
    if (!Array.isArray(meshes)) throw Error(meshes?.error || 'The costume models could not be read.');
    if (meshes.length) {
      const studio = window.AtelierViewport;
      const opened = await studio?.open(skinId, skin.name, section?.mesh_game_rel || null, section?.material_set || null,
        lobby ? {forms:result.forms, shape:section.form} : null, {discoveredMeshes: meshes, current, sourceTile: tile});
      // The viewport verifies the primitive and binding after its own material
      // load. Never select by name or overrule someone already using the model.
      const canResume = () => opened != null && current() && !interacted && viewport.classList.contains('active');
      if (section && canResume() && !await studio.restoreSelection?.(section, canResume) && canResume() &&
          !studio.hasPendingEdits?.() && await studio.close({navigate:false, current:canResume, preserveRosterIntent:true}) && current()) {
        void pushNav({path:skin.path});
        toast('The previous section has changed. Choose another in the costume folder.', 'info');
      }
    } else {
      void pushNav({path: skin.path});
      toast('No meshes were found for this costume. Its folder is open.', 'info');
    }
  } catch (error) {
    if (!current()) return;
    void pushNav({path: skin.path});
    toast("Could not load this costume's meshes: " + error.message, 'warning');
  } finally {
    controller.abort();
    if (rosterOpen === intent) {
      tile?.removeAttribute('aria-busy');
      rosterOpen = null;
    }
  }
}

function pushNav(newNav, {focusPath = '__first__'} = {}) {
  cancelRosterOpen();
  const direction = nav.path && (!newNav.path || nav.path.startsWith(newNav.path + '/')) ? 'back' : 'forward';
  rememberLibraryPosition();
  AtelierLibraryTools.closePreview();
  window.AtelierSearch?.restore({scope:window.AtelierSearch.scope()});
  AtelierLibraryTools.resetFilters(false);
  history = history.slice(0, histIdx + 1);
  history.push({ ...newNav });
  histIdx = history.length - 1;
  nav = { ...newNav };
  updateNavBtns();
  return renderGrid(focusPath, direction);
}

function focusLibraryAsset(cardPath) {
  if (!_gridWindow?.focusPath(cardPath)) {
    const card = [...document.querySelectorAll('#grid-area .card')].find(el => el.dataset.libraryPath === cardPath);
    card?.focus();
  }
}

function exactLibraryAsset(path, fileType) {
  const matches = allItems.filter(item => item.game_rel === path);
  return matches.length === 1 && matches[0].file_type === fileType ? matches[0] : null;
}

async function revealLibraryAsset(target, project) {
  if (project !== _activeProjectName || document.body.dataset.page !== 'library') return 'superseded';
  const interaction = new AbortController();
  let interacted = false;
  const stopFocus = () => { interacted = true; };
  const options = {capture:true, once:true, signal:interaction.signal};
  document.addEventListener('pointerdown', stopFocus, options);
  document.addEventListener('keydown', stopFocus, options);
  const pending = pushNav({path:target.gameRel.split('/').slice(0, -1).join('/')}, {focusPath:null});
  const request = _gridRequest;
  try { await pending; } finally { interaction.abort(); }
  if (request !== _gridRequest || project !== _activeProjectName || document.body.dataset.page !== 'library') return 'superseded';
  const canFocus = !interacted && !document.querySelector('.overlay.active, dialog[open]');
  const asset = exactLibraryAsset(target.gameRel, target.fileType);
  if (_gridStatus !== 'ready' || !asset) return canFocus ? 'unavailable' : 'superseded';
  if (target.moved && target.fileType === 'texture') {
    const card = [...document.querySelectorAll('#grid-area .card')].find(node =>
      node.dataset.libraryPath === (asset.rel_path || asset.game_rel));
    const meta = card?.querySelector('.card-specimen-meta');
    if (meta && !meta.querySelector('.texture-link-icon')) {
      const icon = AtelierCostumeTextures.linkIcon('Current location of a moved texture');
      meta.append(icon);
      lucide.createIcons({nodes:[icon]});
    }
  }
  if (canFocus) focusLibraryAsset(asset.rel_path || asset.game_rel);
  return 'found';
}

function libraryAssetVisit(item) {
  const request = _gridRequest, project = _activeProjectName;
  const search = document.getElementById('search-input'), query = search.value, scope = window.AtelierSearch?.scope();
  const opener = document.activeElement;
  return () => {
    const focused = document.activeElement;
    return request === _gridRequest && project === _activeProjectName && !_projectOpening
      && document.body.dataset.page === 'library' && _gridStatus === 'ready'
      && search.value === query && window.AtelierSearch?.scope() === scope
      && (focused === opener || focused === document.body || focused?._libraryCard?.game_rel === item.game_rel)
      && !document.querySelector('.overlay.active, dialog[open]')
      && !!exactLibraryAsset(item.game_rel, item.file_type);
  };
}

function updateNavBtns() {
  document.getElementById("btn-back").disabled    = histIdx <= 0;
  document.getElementById("btn-forward").disabled = histIdx >= history.length - 1;
}

function travelLibrary(step) {
  const entry = history[histIdx + step];
  if (!entry || (entry.project && entry.project !== _activeProjectName)) return;
  cancelRosterOpen();
  rememberLibraryPosition();
  AtelierLibraryTools.closePreview();
  histIdx += step;
  nav = {path:entry.path};
  window.AtelierSearch?.restore(entry.search);
  AtelierLibraryTools.restore(entry.filters);
  updateNavBtns();
  return renderGrid(entry.position?.focusPath || '__first__', step < 0 ? 'back' : 'forward', entry.position);
}
document.getElementById('btn-back').addEventListener('click', () => travelLibrary(-1));
document.getElementById('btn-forward').addEventListener('click', () => travelLibrary(1));

// ── breadcrumbs ───────────────────────────────────────────────────────────────
let _lastBreadcrumbPath = null;
function renderBreadcrumbs() {
  const bc = document.getElementById("breadcrumbs");
  const prevPath = _lastBreadcrumbPath;
  const nextPath = nav.path || "";
  _lastBreadcrumbPath = nextPath;
  bc.innerHTML = "";

  const crumb = (label, navState) => {
    const el = document.createElement(navState === null ? "span" : "button");
    el.className = "crumb" + (navState === null ? " active" : "");
    // The label is its own box so a narrow bar ellipsizes it instead of clipping the whole trail.
    const text = document.createElement("span");
    text.className = "crumb-label";
    text.textContent = label;
    el.title = label;
    el.append(text);
    if (navState !== null) el.addEventListener("click", () => pushNav(navState));
    return el;
  };
  const sep = () => {
    const el = document.createElement("span");
    el.className = "sep";
    el.innerHTML = '<i data-lucide="chevron-right" size="12"></i>';
    return el;
  };

  const parts = nav.path ? nav.path.split("/") : [];
  const homeCrumb = document.createElement(parts.length ? "button" : "span");
  homeCrumb.className = "crumb crumb-home" + (parts.length === 0 ? " active" : "");
  homeCrumb.title = "Asset library";
  homeCrumb.setAttribute("aria-label", "Asset library");
  homeCrumb.innerHTML = '<i data-lucide="house" size="18"></i>';
  if (parts.length > 0) homeCrumb.addEventListener("click", () => pushNav({ path: "" }));
  bc.appendChild(homeCrumb);

  let accumulated = "";
  for (let i = 0; i < parts.length; i++) {
    const part = parts[i];
    accumulated = accumulated ? `${accumulated}/${part}` : part;
    const isLast = i === parts.length - 1;
    const identity = window.AtelierRoster?.describe(accumulated);
    const formName = window.AtelierCatalogueArt?.formFolderName(accumulated);
    const named = formName ? null : part === identity?.char_id ? identity?.hero?.name :
      part === identity?.skin_id ? identity?.skin?.name : null;
    const label = formName || named || (_pathLabels[accumulated] || part).replace(/^\d+\s*[—–-]\s*/, '');
    bc.appendChild(sep());
    const node = crumb(label, isLast ? null : { path: accumulated });
    node.title = label + '\n' + accumulated;
    if (named && (part === identity?.char_id || !identity?.hero_path)) {
      const art = window.AtelierCatalogueArt?.identityChip(accumulated); if (art) node.prepend(art);
    }
    bc.appendChild(node);
  }

  lucide.createIcons({ nodes: [bc] });
  if (prevPath !== null && prevPath !== nextPath && window.AtelierMotion?.isExpressive?.() && window.AtelierMotion?.springs?.frames) {
    const prevParts = prevPath ? prevPath.split("/") : [];
    const activeCrumb = bc.querySelector(".crumb.active");
    if (activeCrumb) {
      if (parts.length > prevParts.length) {
        const frames = window.AtelierMotion.springs.frames(v => ({
          translate: `${((1 - v) * 14).toFixed(2)}px 0`,
          scale: (0.88 + 0.12 * v).toFixed(4),
        }), {preset: 'pop', steps: 18});
        window.AtelierMotion.animate(activeCrumb, frames, {duration: 280, easing: 'linear'}, 'crumb-pop');
      } else if (parts.length < prevParts.length) {
        const frames = window.AtelierMotion.springs.frames(v => ({
          scale: (0.90 + 0.10 * v).toFixed(4),
        }), {preset: 'bouncy', steps: 18});
        window.AtelierMotion.animate(activeCrumb, frames, {duration: 300, easing: 'linear'}, 'crumb-pop');
      }
    }
  }
  requestAnimationFrame(() => { bc.scrollLeft = bc.scrollWidth; });
}

// ── grid rendering ────────────────────────────────────────────────────────────
window.addEventListener('atelier:identities-updated', () => {
  renderBreadcrumbs(); window.AtelierLibraryPins?.updateLabels(_pathLabels); renderHomePins();
  window.AtelierCatalogueArt?.tray(Object.values(sidebarData));
});
function _makeCard(item) {
  const parts = (item.game_rel || item.rel_path || "").split("/");
  const searchText = [item.char_name, item.skin_name, item.skin_id, item.display_name, item.asset_kind_label,
    ...parts.map((_, i) => _pathLabels[parts.slice(0, i + 1).join("/")])].filter(Boolean).join(" ");
  if (item.type === "folder") {
    return {
      type:    "folder",
      name:    item.name,
      rel_path: item.rel_path,
      label:   item.label || item.name,
      displayName: item.display_name,
      contextLabel: item.context_label,
      pinLabel: AtelierLibraryPins.makePinLabel(item.rel_path, _pathLabels),
      searchText,
      iconCls: folderIconCls(item.name),
      thumbnail: item.thumbnail,
      fullskin: item.fullskin,
      heroFallback: item.hero_fallback,
      onClick: () => pushNav({ path: item.rel_path }),
    };
  }
  const ft = item.file_type || "other";
  return {
    type:      "asset",
    name:      item.name,
    contextLabel: [item.asset_kind_label, item.context_label].filter(Boolean).join(' · '),
    searchText,
    file_type: ft,
    label:     item.name,
    displayName: item.display_name,
    readOnly:  item.read_only,
    iconCls:   assetIconCls(ft),
    imported:  item.imported,
    thumbnail: item.imported ? null : item.thumbnail,
    token:     item.token,
    previewRevision: item.preview_version ?? item.mtime,
    swatches:  item.swatches,
    game_rel:  item.game_rel,
    rel_path:  item.rel_path,
    asset_path: item.asset_path,
    nameplateRole: item.nameplate_role,
    hasAnimatedAtlas: item.has_animated_atlas,
    onClick:   event => handleAssetClick(item, event),
  };
}

let _gridRequest = 0;
let _gridThumbs = null;
let _gridWindow = null;
let _refineGrid = null;
let _gridStatus = 'ready';
let _gridRenderedPath = '';
let librarySpecimen = null;
let librarySpecimenRevision = 0;
let angleSelection = '';
const angleCache = new Map();
let angleWork = null;
const angleUI = id => document.getElementById('library-specimen-' + id);
function clearAngleSheet() {
  angleUI('angle-sheet').hidden = true;
  const image = angleUI('angle-sheet').querySelector('img');
  image.hidden = true;
  image.removeAttribute('src');
}
function updateAngleSelection(card, project) {
  const node = [...document.querySelectorAll('#grid-area .card')].find(node => node._libraryCard === card ||
    node._libraryCard?.game_rel && node._libraryCard.game_rel === card?.game_rel);
  const image = node?.querySelector('.card-thumb img');
  const hasCover = (image && (!image.complete || image.naturalWidth)) || (!image && !node && card?.thumbnail);
  const key = card?.file_type === 'mesh' && card.game_rel && !hasCover
    ? JSON.stringify([project,card.game_rel,card.previewRevision ?? '',card.token ?? '']) : '';
  if (key !== angleSelection) clearAngleSheet();
  angleSelection = key;
  const button = angleUI('angles');
  button.hidden = !key;
  button.disabled = !!angleWork;
  button.onclick = key ? async () => {
    if (angleWork || key !== angleSelection || !projectAssetsReady(project)) return;
    const current = () => key === angleSelection && project === _activeProjectName && projectAssetsReady(project)
      && !_projectOpening && document.body.dataset.page === 'library';
    const shelf = angleUI('angle-sheet'), status = shelf.querySelector('p'), output = shelf.querySelector('img');
    const show = result => {
      status.textContent = result ? 'Front · Side · Back' : 'Could not prepare these angles.';
      output.hidden = !result;
      if (result) output.src = result;
    };
    shelf.hidden = false;
    if (angleCache.has(key)) {
      const result = angleCache.get(key);
      angleCache.delete(key); angleCache.set(key, result);
      show(result);
      return;
    }
    status.textContent = 'Preparing front, side and back views…';
    const work = {key, invalid:false};
    angleWork = work; button.disabled = true;
    try {
      const view = await window.AtelierViewport?.openMesh(card.game_rel,card.label,undefined,{current, valid:() => !work.invalid});
      if (work.invalid || !current()) return;
      if (view) {
        angleCache.set(key,view);
        if (angleCache.size > 6) angleCache.delete(angleCache.keys().next().value);
      }
      show(view);
    } catch {
      if (!work.invalid && current()) show(null);
    } finally {
      if (angleWork === work) angleWork = null;
      button.disabled = false;
      if (current() && !document.querySelector('#viewport-overlay.active')) button.focus({preventScroll:true});
    }
  } : null;
}
function invalidateAngles(event) {
  const project = event.detail?.project;
  // Materials and textures are dependencies too; invalidate the project's sheets, not only a changed mesh.
  for (const key of angleCache.keys()) if (!project || JSON.parse(key)[0] === project) angleCache.delete(key);
  if (angleWork && (!project || JSON.parse(angleWork.key)[0] === project)) angleWork.invalid = true;
  if (angleSelection && (!project || JSON.parse(angleSelection)[0] === project)) clearAngleSheet();
}
window.addEventListener('atelier:asset-updated', invalidateAngles);
window.addEventListener('atelier:project-assets', invalidateAngles);

const isColourId = item => item.file_type === "texture" && (
  /(?:^|_)colou?r_?id(?:_|$)/i.test(item.game_rel?.split("/").pop()) || /\/colou?r_?id\/[^/]+_id$/i.test(item.game_rel)
);
const libraryKindLabel = card => isColourId(card) ? "Colour ID" : ({
  texture:'Texture', mesh:'Mesh', material:'Material', audio:'Audio', animation:'Animation',
  curve:'Curve', vfx:'VFX', widget:'Widget Blueprint', world:'World', text:'Text',
}[card.file_type] || 'Asset');
let linkedTexturePaths = new Set();
function textureLinkLabel(item) {
  if (item.file_type !== 'texture' || !item.game_rel) return '';
  if (linkedTexturePaths.has(item.game_rel)) return 'Linked to a material in the Mod tray';
  if (isColourId(item)) return 'Open linked material';
  if (window.AtelierCostumeTextures?.isShared(item)) return 'Shared game texture';
  return '';
}
function libraryAssetCaption(card) {
  const badge = document.createElement('span'); badge.className = 'card-type-badge'; badge.setAttribute('aria-hidden','true');
  const glyph = makeIcon(card); glyph.classList.remove('card-icon'); glyph.classList.add('card-type-glyph');
  if (card.file_type === 'audio' || card.file_type === 'animation') glyph.setAttribute('size', '16');
  badge.style.color = `var(--studio-icon-${['texture','material','mesh'].includes(card.file_type) ? card.file_type : 'neutral'})`;
  badge.appendChild(glyph);
  const meta = document.createElement('span'); meta.className = 'card-specimen-meta';
  const kind = libraryKindLabel(card);
  const kindLabel = document.createElement('span'); kindLabel.className = 'card-specimen-kind';
  kindLabel.textContent = kind;
  meta.append(badge, kindLabel);
  if (card.imported) {
    const editing = document.createElement('span');
    editing.className = 'card-editing-badge'; editing.textContent = 'Edited';
    meta.append(editing);
  }
  const link = textureLinkLabel(card);
  if (link) meta.append(AtelierCostumeTextures.linkIcon(link));
  return meta;
}
function libraryAssetDescription(card) {
  return [libraryKindLabel(card), card.imported ? 'Edited' : '', textureLinkLabel(card),
    card.contextLabel, card.asset_path || card.game_rel]
    .filter(Boolean).join('. ');
}
function showLibrarySpecimen(card) {
  const shelf = document.getElementById('library-specimen');
  const path = card?.type === 'asset' && (card.asset_path || card.game_rel);
  const next = path ? {key:card.game_rel || card.rel_path, path, project:_activeProjectName} : null;
  if (next?.key !== librarySpecimen?.key || next?.project !== librarySpecimen?.project) librarySpecimenRevision++;
  librarySpecimen = next;
  shelf.hidden = !path;
  updateAngleSelection(path ? card : null, _activeProjectName);
  document.getElementById('library-specimen-type').textContent = path
    ? libraryKindLabel(card) + (card.imported ? ' · Edited' : '') : '';
  document.getElementById('library-specimen-label').textContent = path ? card.displayName || card.label : '';
  document.getElementById('library-specimen-path').textContent = path || '';
  const fallback = card?.nameplateRole === 'static_fallback';
  document.getElementById('library-specimen-nameplate-note').hidden = !fallback;
  const animated = document.getElementById('library-specimen-animated');
  animated.hidden = !fallback || !card.hasAnimatedAtlas;
  animated.onclick = animated.hidden ? null : () => findAnimatedNameplateTexture(card.game_rel);
}
async function findAnimatedNameplateTexture(path) {
  const project = _activeProjectName, request = _gridRequest;
  const button = document.getElementById('library-specimen-animated');
  if (!path || librarySpecimen?.key !== path || button.disabled) return;
  const revision = librarySpecimenRevision;
  const isCurrent = () => revision === librarySpecimenRevision && request === _gridRequest
    && project === _activeProjectName && !_projectOpening && document.body.dataset.page === 'library';
  button.disabled = true;
  try {
    const result = await api('/api/nameplates/animated_textures?game_rel=' + encodeURIComponent(path), {project});
    if (!isCurrent()) return;
    if (!Array.isArray(result?.textures) || !result.textures.length) {
      toast('The animated texture could not be verified in this game installation.', 'warning');
      return;
    }
    if (result.textures.length !== 1) {
      toast('This animation uses multiple atlas textures. Atelier cannot choose one safely.', 'info');
      return;
    }
    const outcome = await revealLibraryAsset({gameRel:result.textures[0], fileType:'texture'}, project);
    if (outcome === 'found') toast('Animated atlas texture found. Keep its sprite layout when editing.', 'info');
    if (outcome === 'unavailable') toast('The animated texture is not available in this Library.', 'warning');
  } catch {
    if (isCurrent())
      toast('Atelier could not read the installed animated nameplate atlas.', 'warning');
  } finally { button.disabled = false; }
}
document.getElementById('library-specimen-copy').addEventListener('click', async event => {
  if (!librarySpecimen) return;
  const btn = event.currentTarget;
  const copied = await copyLibraryPath(librarySpecimen.path);
  if (copied) window.AtelierPolish?.confirmAction?.(btn);
});
const libraryLoading = document.querySelector('#grid-area > .library-loading');
function renderLibraryBanner(path) {
  const skinId = skinIdFromPath(path);
  const inspect = skinId ? () => {
    if (window.AtelierViewport) window.AtelierViewport.open(skinId, `3D Preview — ${skinId}`);
    else toast("3D viewport failed to load", "warning");
  } : null;
  const textures = skinId ? (opener, name) => window.AtelierCostumeTextures?.open({
    skin:skinId, name, opener,
    returnFocus:() => nav.path === path ? document.getElementById('library-costume-textures') : null,
    openAsset:(gameRel, project) => revealLibraryAsset({gameRel, fileType:'texture'}, project),
  }) : null;
  return window.AtelierContinuity?.banner(path, _pathLabels, _folderArtwork, inspect, textures);
}

function showLibraryLoading(area) {
  if (!area.querySelector('.library-loading')) area.replaceChildren(libraryLoading.cloneNode(true));
}
function rememberLibraryPosition() {
  const entry = history[histIdx];
  entry.project = _activeProjectName;
  entry.search = window.AtelierSearch?.snapshot();
  entry.filters = AtelierLibraryTools.snapshot();
  if (_gridStatus === 'ready' && _gridRenderedPath === nav.path)
    entry.position = AtelierLibraryTools.capture(document.getElementById('grid-area'));
}
function releaseGrid({preserveRows = false} = {}) {
  _refineGrid = null;
  _gridWindow?.destroy({preserveRows});
  _gridWindow = null;
  _gridThumbs?.destroy();
  _gridThumbs = null;
}
async function renderGrid(focusPath = null, direction = 'forward', savedPosition = null) {
  window.AtelierSearch?.reset();
  syncLibraryTrayFilter();
  const requestId = ++_gridRequest, project = _activeProjectName, path = nav.path || '';
  window.AtelierCostumeTextures?.clearMoved?.();
  const opener = document.activeElement;
  _gridStatus = 'loading';
  allItems = [];
  if (_gridRenderedPath !== path) {
    document.getElementById('bulk-material-open').hidden = true;
    document.getElementById('bulk-widget-open').hidden = true;
  }
  if (_gridRenderedPath !== path || librarySpecimen?.project !== project) showLibrarySpecimen(null);
  const position = savedPosition ?? (_gridRenderedPath === path ? _gridWindow?.capture() : null);
  releaseGrid({preserveRows: true});
  renderHomePins();
  const area = document.getElementById("grid-area");
  const current = () => requestId === _gridRequest && project === _activeProjectName;
  // Report the wait immediately; keep the current grid available until the latest reply wins.
  area.setAttribute('aria-busy', 'true');
  if (!area.querySelector('.grid')) showLibraryLoading(area);
  document.getElementById("library-count").textContent = "Loading…";
  document.getElementById("import-all-btn").disabled = true;

  try {
    const data = await api(`/api/browse?path=${encodeURIComponent(path)}`);
    if (requestId !== _gridRequest || project !== _activeProjectName) return;
    if (!Array.isArray(data)) throw new Error(data?.error || "The asset list is unavailable.");
    allItems = data;
    checkIndexWarnings();   // fire-and-forget; reports at most once per session
    checkStaleMips();       // same: at most once, and only when there is something to say

    // Cache folder labels for breadcrumbs
    for (const item of data) {
      if (item.type === "folder" && item.label && item.label !== item.name) {
        _pathLabels[item.rel_path] = item.label;
      }
      if (item.type === 'folder' && item.thumbnail) _folderArtwork[item.rel_path] = {thumbnail:item.thumbnail, heroFallback:item.hero_fallback, banner:item.banner};
    }

    AtelierLibraryPins.updateLabels(_pathLabels);

    // Restore navigation focus unless the user started interacting elsewhere while loading.
    const commit = () => {
      if (requestId !== _gridRequest || project !== _activeProjectName) return;
      const active = document.activeElement;
      const focusElsewhere = document.body.dataset.page !== 'library' ||
        active?.matches('input, textarea, select, [contenteditable="true"]') ||
        (active !== opener && active !== document.body && !area.contains(active)) ||
        document.querySelector('.overlay.active, dialog[open]');
      const bannerReady = renderLibraryBanner(path);
      const category = path.split('/').reverse().map(part=>folderIconCls(part)).find(cls=>cls!=='folder-icon') || 'folder-icon';
      document.getElementById('library-category-line').className = 'card-icon ' + category;
      window.AtelierRoster?.show(!path, selectedPath=>pushNav({path:selectedPath}), {
        openSkin: openRosterSkin,
        continue:(item,kind)=>kind==='studio'&&item.skin_id?window.AtelierViewport?.open(item.skin_id,item.skin_name):handleImportedFileAction({...item,file_type:kind==='studio'?item.file_type:kind}),
      });
      const destination = focusElsewhere ? null : focusPath;
      buildGrid(data.map(_makeCard), false, destination, position);
      AtelierLibraryTools.restorePosition(area, position, destination);
      if (!focusElsewhere && opener?.id === 'library-retry') {
        (area.querySelector('.card[tabindex="0"]') || document.getElementById('search-input')).focus();
      }
      _gridStatus = 'ready';
      renderBreadcrumbs();
      _gridRenderedPath = path;
      window.AtelierCostumeTextures?.showMoved?.(path, current, gameRel =>
        revealLibraryAsset({gameRel, fileType:'texture', moved:true}, project));
      area.setAttribute('aria-busy', 'false');
      window.AtelierPolish?.startupDone();
      return bannerReady;
    };
    if (_gridRenderedPath !== path && window.AtelierContinuity) {
      await window.AtelierContinuity.library(_gridRenderedPath, path, direction, commit);
    } else commit();

    return current() && _gridStatus === 'ready';
  } catch (e) {
    if (requestId !== _gridRequest || project !== _activeProjectName) return;
    _gridStatus = 'error';
    const failure = document.createElement("div"); failure.id = "empty-state";
    const message = document.createElement('p');
    message.setAttribute('role','alert');
    message.textContent = e.message;
    const retry = document.createElement('button');
    retry.id = 'library-retry';
    retry.className = 'btn';
    retry.type = 'button';
    retry.textContent = 'Try again';
    retry.addEventListener('click', () => {
      if (!current()) return;
      retry.setAttribute('aria-disabled', 'true');
      renderGrid(focusPath, direction, position);
    });
    const retryFocused = opener?.id === 'library-retry' &&
      (document.activeElement === opener || document.activeElement === document.body);
    failure.append(message, retry);
    area.replaceChildren(failure);
    if (retryFocused) retry.focus();
    area.setAttribute('aria-busy', 'false');
    showLibrarySpecimen(null);
    document.getElementById('bulk-material-open').hidden = true;
    document.getElementById('bulk-widget-open').hidden = true;
    renderLibraryBanner(path);
    renderBreadcrumbs();
    window.AtelierEmptyGlyph?.mount(failure, "error");
    document.getElementById("library-count").textContent = "Could not load assets";
    window.AtelierPolish?.startupDone();
    return false;
  }
}

function renderHomePins() {
  window.AtelierLibraryPins?.render(document.getElementById("home-pins"), {
    isHome: !nav.path, onNavigate: path => pushNav({path}),
    filter: _libraryQuery(),
  });
}

function buildGrid(cards, retryThumbs = false, navigationFocus = null, savedPosition = null, refine = false) {
  const position = savedPosition ?? _gridWindow?.capture();
  renderHomePins();
  const area = document.getElementById("grid-area");
  area.classList.toggle('home-categories',!nav.path);
  const q = _libraryQuery().toLowerCase();
  const filtered = AtelierLibraryTools.sort(AtelierLibraryTools.filter(cards, q), {home: !nav.path});
  const focusPath = navigationFocus ? AtelierLibraryTools.resolvePath(filtered, navigationFocus, position)
    : (area.contains(document.activeElement) ? document.activeElement.closest('.card')?.dataset.libraryPath : null);
  showLibrarySpecimen(filtered.find(card => card.type === 'asset' &&
    (focusPath ? [card.rel_path, card.game_rel].includes(focusPath) : (card.game_rel || card.rel_path) === librarySpecimen?.key)));
  document.getElementById('bulk-material-open').hidden = !filtered.some(card => card.file_type === 'material' && card.game_rel);
  document.getElementById('bulk-widget-open').hidden = !filtered.some(card => card.file_type === 'widget' && card.game_rel);
  const narrowed = !!q || AtelierLibraryTools.hasFilters();
  const countLabel = `${filtered.length} ${filtered.length === 1 ? "item" : "items"}${narrowed ? ` of ${cards.length}` : ""}`;
  if (window.AtelierPolish) window.AtelierPolish.count(document.getElementById('library-count'), countLabel);
  else document.getElementById('library-count').textContent = countLabel;

  document.getElementById("import-all-btn").disabled = !filtered.some(c => c.type === 'asset' && c.file_type === 'texture');

  // Only presentation changes may reuse cards. A real edit, new browse result,
  // thumbnail retry or project change always gets a fresh set of handlers.
  if (refine && _refineGrid && filtered.length) {
    _refineGrid(filtered, position, focusPath);
    return;
  }
  const windowed = nav.path && window.AtelierLibraryWindow?.shouldWindow(area, cards.length, !!_gridWindow);
  const wasEmpty = !!area.querySelector('#empty-state, .empty-state-glyph');
  releaseGrid();

  if (!filtered.length) {
    area.innerHTML = `<div id="empty-state">
      <i data-lucide="${narrowed ? "search-x" : "folder-open"}" size="32" style="color:var(--muted)"></i>
      <div style="margin-top:8px">${narrowed ? "No matches in this folder. Clear filters to see all items." : "Empty folder"}</div>
    </div>`;
    lucide.createIcons({ nodes: [area] });
    window.AtelierPolish?.empty(area.firstElementChild, narrowed ? 'No matches in this folder' : 'Empty folder', narrowed ? 'Clear filters to see all items.' : 'Choose another folder to continue exploring.', {hop: !wasEmpty});
    if (narrowed) {
      const clearBtn = document.createElement('button');
      clearBtn.type = 'button';
      clearBtn.className = 'btn empty-clear-btn';
      clearBtn.textContent = 'Show all items';
      clearBtn.addEventListener('click', () => {
        const barClear = document.getElementById('library-clear');
        if (barClear && !barClear.hidden) barClear.click();
        else {
          const input = document.getElementById('search-input');
          if (input) { input.value = ''; input.dispatchEvent(new Event('input', {bubbles: true})); }
          AtelierLibraryTools.clearFilters?.();
        }
      });
      area.firstElementChild.append(clearBtn);
    }
    return;
  }

  const grid = document.createElement("div");
  grid.className = "grid";
  const project = _activeProjectName;
  const thumbnails = window.AtelierThumbnails?.create({
    project, request: (path, opts) => api(path, {...opts, project}),
    makeFallback: card => {
      const fallback = document.createElement("span");
      fallback.className = "thumbnail-fallback";
      fallback.appendChild(makeIcon(card));
      const label = document.createElement("span");
      label.className = "thumbnail-fallback-label";
      label.textContent = "Preview unavailable";
      fallback.appendChild(label);
      lucide.createIcons({nodes: [fallback]});
      return fallback;
    },
  }) || null;
  _gridThumbs = thumbnails;

  function drawCard(card) {
    const el = document.createElement("button");
    el._libraryCard = card;
    el.className = "card" + (card.imported ? " imported" : "");
    el.type = "button";
    const titleHead = card.displayName || card.label;
    const titlePath = card.game_rel || card.rel_path || '';
    el.title = titlePath && titlePath !== titleHead ? `${titleHead}\n${titlePath}` : titleHead;
    if (textureLinkLabel(card)) el.title += '\n' + textureLinkLabel(card);
    if (card.readOnly) el.title += '\nClick to copy the asset path';

    const thumb = document.createElement("div");
    thumb.className = "card-thumb";
    const fullskin = window.AtelierCatalogueArt?.framedFullSkin(card.fullskin);

    if (card.type === "folder" && fullskin) {
      el.classList.add("artwork-card", "fullskin-folder-card");
      const placeholder = renderCardIcon(card, el);
      thumb.appendChild(placeholder);
      lucide.createIcons({nodes: [thumb]});
      // Lucide can replace an icon node; keep the node the user actually sees.
      const visibleIcon = thumb.firstElementChild;
      const baseTitle = el.title;
      const addArt = (src, cutout) => {
        const portrait = document.createElement("div");
        portrait.className = "card-portrait";
        const img = document.createElement("img");
        img.className = cutout ? "hero-portrait fullskin-cover" : "hero-portrait";
        img.alt = "";
        img.loading = "lazy";
        img.decoding = "async";
        portrait.appendChild(img);
        thumb.appendChild(portrait);
        img.onerror = () => portrait.remove();
        img.onload = () => {
          if (!portrait.isConnected || !thumb.contains(portrait)) return;
          img.classList.add("loaded");
          visibleIcon?.remove();
          if (cutout) {
            fallbackArt?.remove();
            el.title = baseTitle;
          } else {
            if (card.heroFallback) el.title = baseTitle + " · Hero portrait (exact full-body artwork not shown)";
            thumbnails?.observePortrait(img);
          }
          const colour = window.AtelierPolish?.accent?.(img);
          if (colour) { el.style.setProperty("--card-art-colour", colour); el.classList.add("has-art-colour"); }
        };
        img.src = src;
        return portrait;
      };
      const fallbackArt = card.thumbnail && card.thumbnail !== fullskin ? addArt(card.thumbnail, false) : null;
      addArt(fullskin, true);
    } else if (card.type === "folder" && card.thumbnail) {
      el.classList.add('artwork-card');
      const portrait = document.createElement("div");
      portrait.className = "card-portrait";
      const img = document.createElement("img");
      img.alt = ""; // The button's visible label already names this hero/skin.
      img.className = "hero-portrait";
      img.loading = "lazy";
      img.decoding = "async";
      img.onload = () => {
        thumbnails?.observePortrait(img);
        img.classList.add("loaded");
        const colour = window.AtelierPolish?.accent?.(img);
        if (colour) { el.style.setProperty("--card-art-colour", colour); el.classList.add("has-art-colour"); }
      };
      img.onerror = () => {
        portrait.remove();
        thumb.appendChild(renderCardIcon(card, el));
        lucide.createIcons({ nodes: [thumb] });
      };
      img.src = card.thumbnail;
      if (card.heroFallback) el.title += " · Hero portrait (skin artwork unavailable)";
      portrait.appendChild(img);
      thumb.appendChild(portrait);
    } else if (card.type === "asset" && handlerFor(card.file_type).preview && card.game_rel) {
      const img = document.createElement("img");
      img.dataset.gameRel = card.game_rel;
      img.alt = card.displayName || card.label;
      if (card.token) img.dataset.token = card.token;
      if (thumbnails) thumbnails.attach(card, img, thumb);
      else {
        img.onerror = () => {
          img.style.display = "none";
          thumb.appendChild(makeIcon(card));
          lucide.createIcons({ nodes: [thumb] });
        };
        img.src = `/api/thumb?game_rel=${encodeURIComponent(card.game_rel)}&_project=${encodeURIComponent(project)}`;
      }
      thumb.appendChild(img);
    } else if (card.imported && card.swatches?.length) {
      thumb.appendChild(_editedBands(card.swatches));
    } else {
      thumb.appendChild(renderCardIcon(card, el));
    }

    if (card.file_type === "material") materialThumbnail(thumb, card.game_rel, project);
    if (card.type === 'asset' && card.file_type === 'material') libraryMaterialStill(thumb, card.game_rel, project);
    const name = document.createElement("div");
    name.className = "card-name";
    if (card.type === 'asset' && !card.displayName && card.label?.length > 18 && window.AtelierFileLabel) {
      window.AtelierFileLabel(name, card.label, {twoLines:true});
      name.removeAttribute('title'); // The card's tooltip also includes the path.
    } else name.textContent = card.displayName || card.label;

    el.appendChild(thumb);
    if (card.contextLabel) {
      const context = document.createElement('div'); context.className = 'card-context';
      context.textContent = card.contextLabel; el.appendChild(context);
    }
    el.appendChild(name);
    if (card.type === 'folder') _applySubtreePips(card, thumb, Object.values(sidebarData));
    if (card.type === 'asset') {
      const meta = libraryAssetCaption(card);
      el.setAttribute('aria-label', name.textContent);
      el.setAttribute('aria-description', libraryAssetDescription(card));
      if (card.imported) el.title += '\nIn your edit list';
      el.insertBefore(meta, name);
      el.addEventListener('focus', () => showLibrarySpecimen(card));
      el.addEventListener('pointerdown', event => { if (!isHistoryButton(event)) showLibrarySpecimen(card); });
      el.addEventListener('contextmenu', () => showLibrarySpecimen(card));
    }
    if (card.type === "asset" && card.file_type === "mesh") {
      el.addEventListener("click", e => _ctxShow(e, _ctxItemsCard(card)));
    } else {
      el.addEventListener("click", card.onClick);
    }
    if (card.type === "asset" || card.type === "folder") {
      el.addEventListener("contextmenu", e => _ctxShow(e, _ctxItemsCard(card)));
    }
    if (card.type === 'folder') el.addEventListener('focus', () => showLibrarySpecimen(null));
    const wrapper = window.AtelierLibraryPins?.decorate(card, el) || el;
    const decorated = AtelierLibraryTools.decorate(card, el, wrapper);
    if (card.type === 'asset' && decorated !== el) {
      decorated.addEventListener('focusin', () => showLibrarySpecimen(card));
      decorated.addEventListener('pointerdown', event => { if (!isHistoryButton(event)) showLibrarySpecimen(card); });
    }
    return decorated;
  }

  function forgetCard(root) {
    for (const img of root.querySelectorAll('img')) {
      thumbnails?.detach(img);
      img.onload = img.onerror = null;
      img.removeAttribute('src');
    }
  }

  if (windowed) {
    area.replaceChildren(grid);
    _gridWindow = AtelierLibraryWindow.mount({area, grid, cards: filtered, drawCard, position, focusPath,
      forgetCard,
      onVisible: visible => thumbnails?.start(retryThumbs, visible.map(card => card.game_rel)),
    });
    _refineGrid = _gridWindow.refine;
  } else {
    _refineGrid = (next, snapshot, focus) => {
      const roots = new Map();
      for (const button of grid.querySelectorAll('button.card')) {
        let root = button;
        while (root.parentElement !== grid) root = root.parentElement;
        roots.set(button.dataset.libraryPath, root);
        if (button.tabIndex === 0) button.tabIndex = -1;
      }
      const added = [];
      next.forEach((card, index) => {
        const key = card.rel_path || card.game_rel || card.label;
        let root = roots.get(key);
        if (root) roots.delete(key);
        else { root = drawCard(card); added.push(root); }
        if (grid.children[index] !== root) grid.insertBefore(root, grid.children[index] || null);
      });
      for (const root of roots.values()) { forgetCard(root); root.remove(); }
      // Home alone reserves the metadata line. Resolve it on reconciliation,
      // not via a descendant :has() invalidated by every editor mutation.
      if (!nav.path) grid.classList.toggle('has-specimens', !!grid.querySelector('.card-specimen-meta'));
      if (!grid.isConnected) area.replaceChildren(grid);
      if (added.length) lucide.createIcons({nodes: added});
      AtelierLibraryTools.ready(grid, focus);
      if (snapshot) area.scrollTop = snapshot.offset;
      thumbnails?.start(retryThumbs);
    };
    _refineGrid(filtered, position, focusPath);
  }
}

// Load colours and any Colour ID mask together, after the folder has rendered.
function materialThumbnail(thumb, path, project = _activeProjectName) {
  if (!path) return;
  const img = document.createElement("img");
  img.className = "material-mask-icon";
  img.alt = "";
  img.loading = thumb.classList.contains("card-thumb") ? "eager" : "lazy";
  img.fetchPriority = "low";
  img.decoding = "async";
  img.onload = () => {
    if (project !== _activeProjectName || img.parentNode !== thumb) return;
    const still = thumb.querySelector(".material-ball-still");
    thumb.replaceChildren(...(still ? [img, still] : [img]));
    img.classList.remove("material-mask-icon");
  };
  img.onerror = () => img.remove();
  img.src = "/api/assembly_thumbnail?" + new URLSearchParams({game_rel:path, colour_id:"1", palette:"1", _project:project});
  thumb.append(img);
}

// A still exists only after someone explicitly previewed this exact saved material.
function libraryMaterialStill(thumb, gameRel, project = _activeProjectName) {
  thumb.querySelector('.material-ball-still')?.remove();
  const result = window.AtelierMaterialBall?.cached(gameRel, project);
  if (!result?.src || result.hasColourId !== false) return;
  const still = document.createElement('img');
  // A hidden lazy image never intersects the grid. Only this card's already
  // cached saved still is decoded, without requesting a material render.
  still.alt = ''; still.loading = 'eager'; still.decoding = 'async';
  still.className = 'material-ball-still';
  still.hidden = true;
  still.onerror = () => still.remove();
  still.onload = () => {
    if (still.parentNode !== thumb || thumb.closest('.card')?._libraryCard?.game_rel !== gameRel ||
        project !== _activeProjectName ||
        window.AtelierMaterialBall?.cached(gameRel, project)?.src !== result.src) return still.remove();
    still.hidden = false;
  };
  still.src = result.src;
  thumb.append(still);
}

function refreshLibraryMaterialStills(gameRel, project) {
  if (project !== _activeProjectName) return;
  for (const node of document.querySelectorAll('#grid-area .card')) {
    const card = node._libraryCard;
    if (card?.type === 'asset' && card.file_type === 'material' && (!gameRel || card.game_rel === gameRel))
      libraryMaterialStill(node.querySelector('.card-thumb'), card.game_rel, project);
  }
}
window.addEventListener('atelier:material-ball-ready', event =>
  refreshLibraryMaterialStills(event.detail.gameRel, event.detail.project));
window.addEventListener('atelier:material-ball-invalidated', event =>
  refreshLibraryMaterialStills(null, event.detail.project));

// Saved colour bands are the fallback for edited materials without a mask.
function _editedBands(colors) {
  const bands = document.createElement("div"), step = 100 / colors.length;
  bands.className = "card-edited-bands"; bands.setAttribute("aria-hidden", "true");
  bands.style.background = `linear-gradient(135deg, ${colors.map((color, i) => `${color} ${(i * step).toFixed(2)}% ${((i + 1) * step).toFixed(2)}%`).join(", ")})`;
  return bands;
}

function _refreshEditedSwatches(gameRel, colors) {
  const swatches = [...new Set(colors.map(([r, g, b]) => _rgbHex(r, g, b, Math.max(r, g, b, 1))))].slice(0, 6);
  const item = allItems.find(row => row.game_rel === gameRel);
  if (item) item.swatches = swatches;
  const pending = _gridWindow?.card(gameRel);
  if (pending) pending.swatches = swatches;
  const card = [...document.querySelectorAll('#grid-area .card')].find(node => node._libraryCard?.game_rel === gameRel);
  if (!card || !swatches.length) return;
  card._libraryCard.swatches = swatches;
  const thumb = card.querySelector(".card-thumb");
  thumb.replaceChildren(_editedBands(swatches));
  materialThumbnail(thumb, gameRel);
}

function updateImportedCard(gameRel, record) {
  const item = allItems.find(row => row.game_rel === gameRel);
  if (!item || !record) return;
  Object.assign(item, {imported:true, token:record.token});
  delete item.thumbnail;
  if (_gridWindow) { buildGrid(allItems.map(_makeCard)); return; }
  const area = document.getElementById('grid-area'), grid = area.querySelector('.grid');
  if (!grid) return;
  const button = [...grid.querySelectorAll('.card')].find(node => node._libraryCard?.game_rel === gameRel);
  if (button) {
    Object.assign(button._libraryCard, {imported:true, token:record.token});
    delete button._libraryCard.thumbnail;
    button.classList.add('imported');
    button.setAttribute('aria-description', libraryAssetDescription(button._libraryCard));
    if (!button.querySelector('.card-editing-badge')) {
      const badge=document.createElement('span');badge.className='card-editing-badge';badge.textContent='Edited';
      button.querySelector('.card-specimen-meta').append(badge);button.title+='\nIn your edit list';
    }
    if (librarySpecimen?.key === gameRel) showLibrarySpecimen(button._libraryCard);
    const image=button.querySelector('img[data-game-rel]');if(image)image.dataset.token=record.token;
  }
  const q=_libraryQuery().toLowerCase();
  const filtered = AtelierLibraryTools.filter(allItems.map(_makeCard), q);
  const cards = AtelierLibraryTools.sort(filtered, {home: !nav.path});
  const key=card=>card.rel_path||card.game_rel||card.label;
  // An edit can move an asset into or out of the current status filter.
  // Rebuild that projection before losing the focused card's position.
  if (!cards.length || !!button !== cards.some(card => card.game_rel === gameRel)) {
    const index = button && button.contains(document.activeElement)
      ? [...grid.querySelectorAll('.card')].indexOf(button) : -1;
    const next = index >= 0 && cards[Math.min(index, cards.length - 1)];
    buildGrid(allItems.map(_makeCard), false, next ? key(next) : null);
    if (index >= 0 && !next) document.getElementById('library-clear').focus();
    return;
  }
  const roots=new Map([...grid.querySelectorAll('.card')].map(node=>{
    let root=node;while(root.parentElement!==grid)root=root.parentElement;
    return [node.dataset.libraryPath,root];
  }));
  const wanted=new Set(cards.map(key));
  for(const [path,root] of roots)if(!wanted.has(path))root.remove();
  const scroll=area.scrollTop, focused=document.activeElement;
  cards.forEach((card,index)=>{const root=roots.get(key(card));if(root&&grid.children[index]!==root)grid.insertBefore(root,grid.children[index]||null);});
  if(focused?.isConnected&&document.activeElement!==focused)focused.focus({preventScroll:true});
  area.scrollTop=scroll;
  const narrowed=!!q||AtelierLibraryTools.hasFilters();
  document.getElementById('library-count').textContent=`${cards.length} ${cards.length===1?'item':'items'}${narrowed?' of '+allItems.length:''}`;
}

function renderCardIcon(card, cardEl) {
  // Called only when artwork is absent, including failed portrait requests.
  if (card.type === "folder" && card.iconCls === "folder-icon") {
    const artwork = document.getElementById("folder-plain-template")?.content?.firstElementChild;
    if (artwork) return artwork.cloneNode(true);
  }
  return makeIcon(card);
}

function makeIcon(card) {
  const i = document.createElement("i");
  i.dataset.lucide = ICON_CLS_TO_LUCIDE[card.iconCls] || "file-question";
  i.className = `card-icon ${card.iconCls || ""}`;
  i.setAttribute("size", "40");
  return i;
}

// ── search ────────────────────────────────────────────────────────────────────
function previewLibraryCard(card, opener, deliberate = false) {
  if (card.file_type === 'mesh') {
    window.AtelierViewport?.openMesh(card.game_rel, card.label, skinIdFromPath(card.game_rel));
    return;
  }
  if (card.type === 'folder' && /^Characters\/\d{4}\/\d{7}$/i.test(card.rel_path || '')) {
    window.AtelierViewport?.open(skinIdFromPath(card.rel_path), card.label);
    return;
  }
  const imported = card.type === 'asset' && card.imported;
  const isTexture = !card.thumbnail && card.type === 'asset' && card.file_type === 'texture';
  const query = `game_rel=${encodeURIComponent(card.game_rel)}&_project=${encodeURIComponent(_activeProjectName)}`;
  const gameTexture = `/api/texture_png?${query}&original=1`;
  const src = card.thumbnail || (imported ? `/api/preview?${query}` : isTexture ? gameTexture : `/api/thumb?${query}`);
  const originalSrc = isTexture && imported ? gameTexture : '';
  const project = _activeProjectName, request = _gridRequest, folder = nav.path;
  const view = () => JSON.stringify([
    AtelierLibraryTools.snapshot(), document.getElementById('library-size').value,
    window.AtelierSearch?.scope(), document.getElementById('search-input').value,
  ]);
  const sourceView = isTexture && deliberate ? view() : null;
  const textureOrigin = sourceView === null ? null : () => project === _activeProjectName &&
    request === _gridRequest && folder === nav.path && !_projectOpening &&
    document.body.dataset.page === 'library' && _gridStatus === 'ready' && sourceView === view();
  const actions = [];
  const staticFallback = isTexture && card.nameplateRole === 'static_fallback';
  if (staticFallback && card.hasAnimatedAtlas) {
    const project = _activeProjectName, request = _gridRequest;
    actions.push({label:'Find animated texture', action:() => {
      if (project !== _activeProjectName || request !== _gridRequest || document.body.dataset.page !== 'library') {
        toast('The selection changed. Choose the nameplate again.', 'info');
        return;
      }
      if (librarySpecimen?.key !== card.game_rel) showLibrarySpecimen(card);
      void findAnimatedNameplateTexture(card.game_rel);
    }});
  }
  const showOnModel = window.AtelierAssetEditors?.showOnModelAction?.(card);
  if (showOnModel) actions.push(showOnModel);
  if (isTexture) {
    if (imported) {
      actions.push({ label: 'Replace image…', action: () => window.AtelierAssetEditors?.replaceTexture(card.game_rel, card.nameplateRole) });
      const openItem = textureEditorMenuItem(card);
      actions.push({ label: openItem.label, action: openItem.action });
    } else {
      actions.push({ label: 'Edit texture', action: () => editAsset(card) });
    }
  }
  AtelierLibraryTools.previewImage({
    label: card.displayName || card.label,
    path: card.game_rel || card.rel_path,
    src,
    originalSrc,
    isTexture,
    staticFallback,
    actions,
    textureOrigin,
    caption: isTexture ? imported ? 'Edited texture · project image' : 'Original game texture' : 'Character artwork',
  }, opener);
}
function libraryParent() {
  if (nav.path) pushNav({path: nav.path.split('/').slice(0, -1).join('/')}, {focusPath: nav.path});
}
function applyLibraryView() {
  window.AtelierSearch?.reset();
  if (_gridStatus === 'ready') buildGrid(allItems.map(_makeCard), false, null, null, true);
  else if (_gridStatus === 'loading') {
    const area=document.getElementById('grid-area');
    showLibraryLoading(area);
  }
  syncLibraryTrayFilter();
}
AtelierLibraryTools.init({
  change: applyLibraryView,
  preview: previewLibraryCard,
  parent: libraryParent,
  context: (card, button) => {
    const bounds = button.getBoundingClientRect();
    _ctxShow({preventDefault() {}, stopPropagation() {}, currentTarget: button, clientX: bounds.left + 12, clientY: bounds.top + 12}, _ctxItemsCard(card));
  },
});
window.AtelierSearch?.init({
  changed: applyLibraryView,
  editedPaths: () => new Set(Object.values(sidebarData).map(item => item.game_rel)),
  caption(file_type, imported) {
    const card = {file_type, imported, iconCls:assetIconCls(file_type)};
    return {meta:libraryAssetCaption(card), description:libraryAssetDescription(card)};
  },
  open: async (group, item) => {
    if (group !== 'assets') return pushNav({path:item.path});
    const request = pushNav({path:item.parent}, {focusPath:item.game_rel});
    const ticket = _gridRequest, project = _activeProjectName;
    await request;
    if (ticket === _gridRequest && project === _activeProjectName && _gridStatus === 'ready' &&
        !allItems.some(row => row.game_rel === item.game_rel))
      toast('This result is no longer available. Its folder is open.', 'info');
  },
});
document.getElementById("search-input").addEventListener("input", () => {
  if(!window.AtelierSearch || AtelierSearch.scope()==='folder')applyLibraryView();
});

// Side buttons belong to the app, not the embedded browser's page history.
function isHistoryButton(event) { return event.button === 3 || event.button === 4; }
// Do not let a side-button press focus whichever card happens to sit under
// the pointer. The subsequent release must bookmark the user's actual focus.
document.addEventListener('mousedown', e => {
  if (isHistoryButton(e) && document.body.dataset.page === 'library' &&
      !document.querySelector('.overlay.active, dialog[open]')) e.preventDefault();
}, {capture:true});
document.addEventListener('mouseup', e => {
  if (!isHistoryButton(e)) return;
  e.preventDefault();
  if (document.body.dataset.page !== 'library' || document.querySelector('.overlay.active, dialog[open]')) return;
  document.getElementById(e.button === 3 ? 'btn-back' : 'btn-forward').click();
}, {capture: true});

document.addEventListener("keydown", e => {
  if (e.altKey && document.body.dataset.page!=='workspace' && !document.querySelector('.overlay.active, dialog[open]') &&
      !e.target.closest('input, textarea, select, [contenteditable="true"]')) {
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
      e.preventDefault(); document.getElementById(e.key === 'ArrowLeft' ? 'btn-back' : 'btn-forward').click();
    } else if (e.key === 'ArrowUp') { e.preventDefault(); libraryParent(); }
  }
});

// ── asset click / single import ───────────────────────────────────────────────
function handleImportedFileAction(item, previewEvent = null) {
  _requestedEdit = null;
  if (isColourId(item)) return window.AtelierAssetRefs.openColourId(item);
  window.AtelierRoster?.rememberEditor(item.game_rel,item.file_type,_activeProjectName);
  const ft = item.file_type || "texture";
  switch (ft) {
    case "texture":
      previewLibraryCard({type:'asset', file_type:ft, imported:true, game_rel:item.game_rel, label:item.name},
        previewEvent?.currentTarget || document.activeElement, !!previewEvent?.isTrusted);
      return;
    case "material":
      openMaterialEditor(item);
      return;
    case "curve":
      openCurveEditor(item);
      return;
    case "vfx":
      openVfxEditor(item);
      return;
    case "widget":
      _openWidgetBatch(item);
      return;
    case "mesh":
      window.AtelierMeshEdit?.open(item);
      return;
    case "audio":
      window.AtelierAudioStudio?.openClip(item.game_rel);
      return;
  }
}

// ── Blender mesh editing ──────────────────────────────────────────────────────
// Extract is slow (asset extraction + every material's textures + a headless Blender run), so it
// gets a spinner toast and the result is summarised rather than silently finishing.
async function _checkBlenderReady() {
  try {
    const res = await api("/api/blender_status");
    if (!res.ok) {
      toast(res.error || "Blender not found — set its path in Settings", "warning", 8000);
      return false;
    }
    return true;
  } catch (e) {
    toast(`Error: ${e.message}`, "warning");
    return false;
  }
}

function blendInspectionReason(error) {
  // The survey lists blockers first (-), warnings (!) and per-LOD statistics
  // afterwards. Morphs and bone weights are not the reason a cloth mesh failed.
  const details = String(error || '').trim();
  const reasons = Array.from(details.matchAll(/^\s*-\s+([\w-]+):\s*(.+)$/gm), ([, key, reason]) =>
    key === 'cloth' ? 'Cloth is tied to the original vertices. Rebuilding this mesh would break that mapping.' : reason);
  return reasons.join('\n') || details || 'Atelier could not verify that this mesh can be rebuilt.';
}

async function meshBlendExtract(game_rel, name, force = false) {
  const project = _activeProjectName;
  if (!(await _checkBlenderReady()) || project !== _activeProjectName) return;
  const projectTextures = _store.get('atelier.blenderProjectTextures') !== '0';
  if (projectTextures && !force && !(await _confirmAction('Extracting "' + name + '" adds its textures to this project for painting in Blender. New textures start unticked in the Mod tray. You can turn off texture copies in Settings → Behaviour & motion.\n\nContinue?', 'Edit in Blender?', 'Extract', 'default')))
    return;

  const progress = toastSpinner('Preparing ' + name + ' for Blender…');
  const stage = message => { progress.lastElementChild.textContent = message; };
  const prepare = inspect => api('/api/mesh_blend_extract', {
    project, method:'POST', headers:{'Content-Type':'application/json'},
    body:JSON.stringify({game_rel, force:inspect ? 1 : 0, project_textures:projectTextures}),
  });
  let prepared = false;
  try {
    let res = await prepare(force);
    if (!res.ok && res.can_force && !force && project === _activeProjectName) {
      stage(name + ' can only be inspected.');
      const body = blendInspectionReason(res.error) + '\n\nYou can view this mesh in Blender, but Atelier cannot build the edited mesh for the game.';
      if (!(await _confirmAction(body, 'Extract for inspection?', 'Inspect in Blender', 'default'))) {
        progress.remove();
        return;
      }
      force = true;
      stage('Preparing ' + name + ' for inspection…');
      res = await prepare(true);
    }
    if (!res.ok) {
      progress.resolve(res.error || 'Could not prepare the mesh.', 'error', 8000);
      return;
    }
    prepared = true;
    if (project !== _activeProjectName) {
      progress.resolve(name + ' was prepared in ' + project + '. Reopen that project to launch Blender.', 'warning', 8000);
      return;
    }
    refreshSidebarEntry(game_rel, name, skinIdFromPath(nav.path));
    renderGrid();
    stage('Opening ' + name + ' in Blender…');
    await requestBlendOpen(game_rel, project);
    const n = (res.textures || []).length, m = (res.materials || []).length;
    // The server confirms a launch request, not that Blender has loaded or applied the mesh.
    progress.resolve(force ? name + ' sent for inspection only. This mesh cannot be rebuilt.'
      : name + ' · Blender open requested · ' + m + ' material' + (m === 1 ? '' : 's') + ', ' + n + ' texture' + (n === 1 ? '' : 's'),
      force ? 'warning' : 'info', 6000);
    toast(projectTextures ? "Save painted textures in Blender with Image → Save, then tick them in the Mod tray to export them."
      : 'Textures are packed in the Blender file. Only the model was added to your project.', 'info', 12000);
    (res.warnings || []).slice(0, 4).forEach(w => toast(w, 'warning', 9000));
  } catch (error) {
    progress.resolve((prepared ? name + ' was prepared but could not open. ' : 'Could not prepare ' + name + '. ') + error.message, 'error', 8000);
  }
}

async function requestBlendOpen(game_rel, project) {
  const result = await api('/api/open_blend?game_rel=' + encodeURIComponent(game_rel), {project, method: "POST"});
  if (!result?.ok) throw Error(result?.error || 'Could not open the .blend file.');
}

async function openBlend(game_rel) {
  const project = _activeProjectName;
  if (!(await _checkBlenderReady()) || project !== _activeProjectName) return;
  try { await requestBlendOpen(game_rel, project); }
  catch (error) { toast(error.message, 'warning'); }
}

function handleAssetClick(item, event) {
  _requestedEdit = null;
  if (item.read_only) return copyLibraryPath(item.asset_path);
  if (isColourId(item)) return window.AtelierAssetRefs.openColourId(item);
  if (item.file_type === 'widget') { _openWidgetBatch(item); return; }
  if ((item.file_type || "") === "mesh") {
    if (window.AtelierViewport) window.AtelierViewport.openMesh(item.game_rel, item.name, skinIdFromPath(nav.path));
    else toast("3D viewport failed to load", "warning");
    return;
  }
  if (item.imported && item.token) {
    handleImportedFileAction(item, event);
    return;
  }
  // Bringing an asset into the project is non-destructive (Delete edits takes it out again),
  // so a click starts editing at once instead of asking first.
  editAsset({ skin_id: skinIdFromPath(nav.path), rel_path: item.rel_path, game_rel: item.game_rel,
    name: item.name, file_type: item.file_type || "other" });
}

const _editsInFlight = new Set();   // a second click on the same asset while it loads does nothing
// Preparation can finish out of order. Each import still belongs in the tray,
// but only the latest selection can open an editor.
let _requestedEdit = null;
const _assetOperationKey = (gameRel, project = _activeProjectName) => JSON.stringify([project, gameRel]);
async function editAsset(item) {
  if (item.file_type === 'widget') { _openWidgetBatch(item); return; }
  const project = _activeProjectName;
  const key = _assetOperationKey(item.game_rel, project);
  _requestedEdit = key;
  if (_editsInFlight.has(key)) return;
  _editsInFlight.add(key);
  if (item.file_type === "vfx") {
    // Reading Niagara parameters does not create a project edit.
    try { await openVfxEditor(item); }
    finally { _editsInFlight.delete(key); }
    return;
  }
  suppressedImportGameRels.add(key);
  const preparing = `Preparing ${item.name} for editing…`;
  const loadingToast = trayProgress(preparing, project, {asset: item.file_type});
  setStatus(preparing);
  const clearPreparation = () => {
    if (project === _activeProjectName && document.getElementById('status-msg').textContent === preparing) setStatus("");
  };
  try {
    let res;
    if (item.file_type === "material") {
      res = await api(`/api/material_params?game_rel=${encodeURIComponent(item.game_rel)}&preview_dye=1&inspect=1`, {project});
    } else if (item.file_type === "curve") {
      // curves: api_curve_params triggers extraction + to_json for any game_rel path
      res = await api(`/api/curve_params?game_rel=${encodeURIComponent(item.game_rel)}`);
    } else {
      res = await api(handlerFor(item.file_type).import_endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ skin_id: item.skin_id, rel_path: item.rel_path, game_rel: item.game_rel }),
      });
    }
    if (project !== _activeProjectName) { loadingToast.remove(); return; }
    if (res.ok) {
      suppressedImportGameRels.delete(key);
      if (res.preview_dye || res.inspect) {
        loadingToast.remove();
        if (_requestedEdit !== key) return;
        clearPreparation();
        await openMaterialEditor(item, res);
        return true;
      }
      suppressChangeToastUntil = Date.now() + 1500;
      const imported = await refreshSidebarEntry(item.game_rel, item.name, item.skin_id, res.imported);
      if (project !== _activeProjectName) { loadingToast.remove(); return; }
      updateImportedCard(item.game_rel, imported);
      loadingToast.resolve(`Ready to edit: ${item.name}`, "success");
      if (_requestedEdit !== key) return true;
      clearPreparation();
      if (item.file_type !== 'texture') {
        const importedItem = allItems.find(i => i.game_rel === item.game_rel) || item;
        handleImportedFileAction(importedItem);
      }
      return true;
    } else {
      suppressedImportGameRels.delete(key);
      loadingToast.resolve(`Edit failed: ${res.error}`, "error");
    }
  } catch (e) {
    suppressedImportGameRels.delete(key);
    if (project !== _activeProjectName) { loadingToast.remove(); return; }
    loadingToast.resolve(`Error: ${e.message}`, "error");
  } finally {
    clearPreparation();
    suppressedImportGameRels.delete(key);
    _editsInFlight.delete(key);
  }
}

// ── material parameter editor ──────────────────────────────────────────────────
let matEditor = null;
let _materialOpenRevision = 0, _dyePreviewRevision = 0;
const _materialReferences = new WeakMap();
const _matEscape = value => String(value ?? "").replace(/[&<>"']/g, c => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
}[c]));

const _matHistory = window.AtelierHistory?.create();
const _curveHistory = window.AtelierHistory?.create();
const _vfxHistory = window.AtelierHistory?.create();

// An earlier editor's controls must not remain active while reading a new
// target, or after a failed read. The tool enables them from its own data.
function _beginEditorRead(prefix) {
  document.getElementById(prefix + '-reset').closest('.editor-history').open = false;
  for (const action of ['undo', 'redo', 'reset', 'save']) {
    const button = document.getElementById(prefix + '-' + action);
    button.disabled = true;
    delete button.dataset.steps;
  }
  const state = document.getElementById(prefix + '-draft');
  if (state) state.textContent = '';
  document.getElementById(prefix + '-status').textContent = '';
}

function _editorReadError(prefix, label, message, retryRead) {
  const status = document.createElement('p');
  status.className = 'mat-empty';
  status.setAttribute('role', 'status');
  status.textContent = message;
  const retry = document.createElement('button');
  retry.className = 'btn';
  retry.textContent = 'Retry ' + label;
  retry.onclick = () => {
    // The loading state replaces this button. Keep Tab inside the editor.
    if (document.activeElement === retry) {
      document.getElementById(prefix + '-close').focus({preventScroll: true});
    }
    retryRead();
  };
  document.getElementById(prefix + '-body').replaceChildren(status, retry);
}

// History rerenders number fields. Keep keyboard undo/redo in the exact
// control, not on <body> or in a replacement editor.
function _historyFocus(prefix) {
  const field = document.activeElement, body = document.getElementById(prefix + '-body');
  if (!body?.contains(field)) return;
  const key = field.closest('.curve-key'), name = field.dataset.curveField;
  const id = field.id;
  return () => {
    if (field.isConnected || document.activeElement !== document.body) return;
    let next = id && document.getElementById(id);
    if (!next && key && name) {
      const row = body.querySelector('.curve-key[data-ch="' + key.dataset.ch + '"][data-index="' + key.dataset.index + '"]');
      next = row && [...row.querySelectorAll('[data-curve-field]')].find(input => input.dataset.curveField === name);
    }
    if (next && body.contains(next)) next.focus({preventScroll: true});
  };
}

function _syncHistoryButtons(prefix, stack, busy = false) {
  const draft = document.getElementById(prefix + '-draft');
  if (draft) {
    const dirty = prefix === 'curve' ? _curveDirty() : _vfxDirty();
    const text = busy ? 'Working…' : dirty ? 'Unsaved' : 'No unsaved edits';
    if (draft.textContent !== text) draft.textContent = text;
    draft.dataset.dirty = String(dirty);
  }
  const u = document.getElementById(prefix + "-undo");
  const r = document.getElementById(prefix + "-redo");
  const uCount = stack?.undoCount?.() || 0;
  const rCount = stack?.redoCount?.() || 0;
  if (u) {
    u.disabled = busy || !stack?.canUndo();
    u.title = uCount ? `Undo · ${uCount} step${uCount === 1 ? "" : "s"} (Ctrl+Z)` : "Undo (Ctrl+Z)";
    if (uCount > 0) u.dataset.steps = String(uCount); else delete u.dataset.steps;
  }
  if (r) {
    r.disabled = busy || !stack?.canRedo();
    r.title = rCount ? `Redo · ${rCount} step${rCount === 1 ? "" : "s"} (Ctrl+Shift+Z)` : "Redo (Ctrl+Shift+Z)";
    if (rCount > 0) r.dataset.steps = String(rCount); else delete r.dataset.steps;
  }
}

function _matHistoryState() {
  return matEditor ? { colors: matEditor.colors, scalars: matEditor.scalars } : null;
}
function _matHistoryRecord(key = "") {
  if (!_matHistory || !matEditor) return;
  _matHistory.record(_matHistoryState(), key);
  _syncHistoryButtons("mat", _matHistory, _materialSaving.has(matEditor));
}
function _matHistoryApply(dir) {
  if (!matEditor || !_matHistory) return false;
  if (_materialSaving.has(matEditor)) return true;
  const snap = dir === "undo" ? _matHistory.undo() : _matHistory.redo();
  if (!snap) return true;
  const restoreFocus = _historyFocus("mat");
  const priorDraft = {colors: matEditor.colors, scalars: matEditor.scalars};
  matEditor.colors = snap.colors;
  matEditor.scalars = snap.scalars;
  renderMatEditor();
  dyeRefresh(0);
  _syncHistoryButtons("mat", _matHistory);
  window.AtelierMaterialBallUI?.snapbackDraft(document.getElementById('mat-stage'), priorDraft);
  restoreFocus?.();
  return true;
}

function _curveHistoryRecord(key = "") {
  if (!_curveHistory || !curveEditor) return;
  _curveHistory.record(curveEditor.channels, key);
  _syncHistoryButtons("curve", _curveHistory, _curveSaving.has(curveEditor));
}
function _curveHistoryApply(dir) {
  if (!curveEditor || !_curveHistory) return false;
  if (_curveSaving.has(curveEditor)) return true;
  const channels = dir === "undo" ? _curveHistory.undo() : _curveHistory.redo();
  if (!channels) return true;
  const restoreFocus = _historyFocus("curve");
  curveEditor.channels = channels;
  curveEditor.stops = _resampleStops(channels);
  const status = document.getElementById("curve-status");
  if (!_curveDirty() && status.textContent.startsWith("Submitted edits saved")) status.textContent = "Saved changes restored.";
  renderCurveEditor();
  _syncHistoryButtons("curve", _curveHistory);
  restoreFocus?.();
  return true;
}

function _vfxHistoryState() {
  if (!vfxEditor) return null;
  return {
    groups: (vfxEditor.groups || []).map(g => ({
      stops: g.stops,
      inten: g.inten,
      beforeZero: g.beforeZero,
      restore_original: !!g.restore_original,
    })),
    scalars: vfxEditor.scalars || [],
    vectors: vfxEditor.vectors || [],
  };
}
function _vfxHistoryRecord(key = "") {
  if (!_vfxHistory || !vfxEditor) return;
  _vfxHistory.record(_vfxHistoryState(), key);
  _syncHistoryButtons("vfx", _vfxHistory, _vfxSaving.has(vfxEditor));
}
function _vfxHistoryApply(dir) {
  if (!vfxEditor || !_vfxHistory) return false;
  if (_vfxSaving.has(vfxEditor)) return true;
  const snap = dir === "undo" ? _vfxHistory.undo() : _vfxHistory.redo();
  if (!snap) return true;
  const restoreFocus = _historyFocus("vfx");
  (vfxEditor.groups || []).forEach((g, idx) => {
    const s = snap.groups?.[idx];
    if (!s) return;
    g.stops = s.stops;
    g.inten = s.inten;
    g.beforeZero = s.beforeZero;
    if (s.restore_original && g.has_saved_edit) g.restore_original = true;
    else delete g.restore_original;
  });
  if (snap.scalars && vfxEditor.scalars) vfxEditor.scalars = snap.scalars;
  if (snap.vectors && vfxEditor.vectors) vfxEditor.vectors = snap.vectors;
  if (vfxEditor.kind === "mpc") renderVfxEditor();
  else {
    vfxEditor.groups.forEach((_, index) => _refreshVfxGroup(index, true));
    window.AtelierMotionboard?.sync(undefined, { forceValue: true });
  }
  _syncHistoryButtons("vfx", _vfxHistory);
  restoreFocus?.();
  return true;
}

window.AtelierHistory?.register("material-overlay", {
  undo: () => _matHistoryApply("undo"),
  redo: () => _matHistoryApply("redo"),
});
window.AtelierHistory?.register("curve-overlay", {
  undo: () => _curveHistoryApply("undo"),
  redo: () => _curveHistoryApply("redo"),
});
window.AtelierHistory?.register("vfx-overlay", {
  undo: () => _vfxHistoryApply("undo"),
  redo: () => _vfxHistoryApply("redo"),
});
document.getElementById("mat-undo")?.addEventListener("click", () => _matHistoryApply("undo"));
document.getElementById("mat-redo")?.addEventListener("click", () => _matHistoryApply("redo"));
document.getElementById("curve-undo")?.addEventListener("click", () => _curveHistoryApply("undo"));
document.getElementById("curve-redo")?.addEventListener("click", () => _curveHistoryApply("redo"));
document.getElementById("vfx-undo")?.addEventListener("click", () => _vfxHistoryApply("undo"));
document.getElementById("vfx-redo")?.addEventListener("click", () => _vfxHistoryApply("redo"));

const materialTintName = /^(?:basetint|basecolortint|basecolourtint|basecolormul|basecolor|basecolour|maincolor|maincolour|albedo(?:color)?|diffuse(?:color)?|tint)$/;
const materialParamName = c => String(c.name ?? "").toLowerCase().replace(/[\s_-]+/g, "");
function _matRemember(editor, original) {
  // The first vector in a shader can be a UV transform. Target the visible
  // tint card first, exactly as it appears in the surface controls.
  matActiveColorIndex = Math.max(0, editor.colors.findIndex(c => materialTintName.test(materialParamName(c))));
  const copy = value => JSON.parse(JSON.stringify(value));
  const saved = { colors: copy(editor.colors), scalars: copy(editor.scalars) };
  _matHistory?.reset({ colors: editor.colors, scalars: editor.scalars });
  _syncHistoryButtons("mat", _matHistory);
  _materialReferences.set(editor, { saved,
    original: original ? { colors: _seedColors(original.colors), scalars: _seedScalars(original.scalars) } : null });
}
function _matReference(kind, index, mode = matEditor?.compareMode || "saved") {
  const refs = _materialReferences.get(matEditor);
  const item = matEditor?.[kind]?.[index];
  return (refs?.[mode]?.[kind] || []).find(value => value.name === item?.name);
}
function _matDiffersFrom(kind, index, mode = "saved") {
  const item = matEditor?.[kind]?.[index], ref = _matReference(kind, index, mode);
  if (!item || !ref) return false;
  return kind === "colors" ? JSON.stringify([item.rgba, item.inten]) !== JSON.stringify([ref.rgba, ref.inten])
    : item.value !== ref.value;
}
function _matIsChanged(kind, index) {
  return _matDiffersFrom(kind, index, "saved");
}
function materialDirtyCount() {
  return matEditor ? ["colors", "scalars"].reduce((n, kind) => n + matEditor[kind].filter((_, i) => _matIsChanged(kind, i)).length, 0) : 0;
}
function _matRefreshDirty() {
  if (!matEditor) return;
  const n = materialDirtyCount(), busy = _materialSaving.has(matEditor);
  window.AtelierMaterialBallUI?.update(document.getElementById("mat-stage"), n > 0);
  const badge = document.getElementById("mat-dirty");
  if (badge) {
    badge.textContent = n ? `Unsaved changes · ${n} parameter${n === 1 ? "" : "s"}` : "All changes saved";
    badge.dataset.dirty = String(n > 0);
  }
  const save = document.getElementById("mat-save");
  const reviewed = window.AtelierMaterialPair.ready(matEditor);
  save.disabled = busy || !reviewed || (matEditor.previewOnly && !n);
  save.textContent = busy ? "Saving…" : n ? `Save changes (${n})` : "Save";
  document.getElementById("mat-reset").disabled = busy;
  bodyMaterialBusy(busy);
  const revert = document.getElementById("mat-revert");
  if (revert) revert.disabled = busy || !n;
  _syncHistoryButtons("mat", _matHistory, busy);
  ["colors", "scalars"].forEach(kind => matEditor[kind].forEach((_, i) => {
    const row = document.getElementById((kind === "colors" ? "matrow" : "matscalar") + i);
    const changed = _matIsChanged(kind, i);
    const refDiff = _matDiffersFrom(kind, i, matEditor.compareMode);
    row?.classList.toggle("is-modified", changed);
    row?.classList.toggle("is-ref-diff", refDiff);
    const marker = row?.querySelector(".mat-changed");
    if (marker) marker.textContent = changed ? "Unsaved" : "";
  }));
}
async function matCompare(mode) {
  if (!matEditor) return;
  const editor = matEditor, project = _activeProjectName;
  const refs = _materialReferences.get(editor);
  const request = refs.comparison = Symbol();
  const current = () => matEditor === editor && project === _activeProjectName &&
    refs === _materialReferences.get(editor) && refs.comparison === request;
  const status = document.getElementById("mat-status");
  const loading = "Loading original game values…";
  if (status.textContent === loading) status.textContent = "";
  if (mode === "original" && !refs?.original) {
    status.textContent = loading;
    try {
      const result = await api(`/api/material_original?game_rel=${encodeURIComponent(editor.game_rel)}`, { project });
      if (!current()) return;
      if (!result.ok) throw Error(result.error || "Original game values are unavailable");
      refs.original = { colors: _seedColors(result.colors), scalars: _seedScalars(result.scalars) };
    } catch (error) {
      if (current()) status.textContent = "Original comparison unavailable. " + error.message;
      return;
    }
  }
  matEditor.compareMode = mode;
  const restore = _historyFocus('mat');
  renderMatEditor();
  restore?.();
  status.textContent = mode === "original" ? "Original values appear below each field. “Use value” updates your draft."
    : "Comparing with saved values.";
  dyeRefresh(0);
}
function matRestoreParameter(kind, index) {
  const ref = _matReference(kind, index);
  if (!ref || !matEditor) return;
  const item = matEditor[kind][index];
  if (kind === "colors") { item.rgba = ref.rgba.slice(); item.inten = ref.inten; }
  else item.value = ref.value;
  _matHistoryRecord();
  const returnToField = document.activeElement?.classList.contains("mat-restore");
  renderMatEditor(); dyeRefresh(0);
  if (returnToField) {
    const field = document.getElementById((kind === "colors" ? "mathx" : "msn") + index);
    (field?.getClientRects().length ? field : document.getElementById("mat-changed-only")).focus();
  }
}
function matRevertDraft() {
  if (!matEditor || _materialSaving.has(matEditor)) return;
  const saved = _materialReferences.get(matEditor)?.saved;
  if (!saved) return;
  const fromRevert = document.activeElement?.id === "mat-revert";
  matEditor.colors = JSON.parse(JSON.stringify(saved.colors));
  matEditor.scalars = JSON.parse(JSON.stringify(saved.scalars));
  _matHistoryRecord();
  renderMatEditor(); dyeRefresh(0);
  document.getElementById("mat-status").textContent = "Unsaved parameters reverted to their saved values.";
  if (fromRevert) {
    document.querySelector('#material-overlay .editor-history summary').focus();
  }
}
function _matComparison(kind, index) {
  const ref = _matReference(kind, index);
  if (!ref) return "";
  const value = kind === "colors" ? `${fmtColor01(...ref.rgba.slice(0, 3).map(v => v / Math.max(ref.inten, 1e-6)))} · ×${+ref.inten.toFixed(3)} · A ${+ref.rgba[3].toFixed(3)}` : String(ref.value);
  const swatch = kind === "colors" ? `<span class="mat-reference-swatch" style="background:${_rgbHex(...ref.rgba.slice(0, 3), ref.inten)}"></span>` : "";
  return `<div class="mat-reference">${swatch}<span>${matEditor.compareMode === "original" ? "Game original" : "Saved"}: <code>${_matEscape(value)}</code></span>
    <button type="button" class="mat-restore" onclick="matRestoreParameter('${kind}',${index})" title="Use this reference value in the unsaved draft">Use value</button></div>`;
}

function _hx2(c) { return ("0" + Math.round(Math.min(255, Math.max(0, c * 255))).toString(16)).slice(-2); }
function _rgbHex(r, g, b, inten) { const n = Math.max(inten, 1e-6); return "#" + _hx2(r / n) + _hx2(g / n) + _hx2(b / n); }

// ── colour notation: hex / 0-255 / float, remembered ──────────────────────────
// The native colour dialog has its own notation switcher, and it resets to hex every time the
// dialog opens — taylorlinnay asked for that choice to stick, and nothing in this app can reach
// inside an OS dialog to make it. So the notation lives here instead: a field next to each swatch
// that reads AND writes in whichever notation you picked, remembered across sessions.
const COLOR_MODES  = ["hex", "255", "float"];
const COLOR_LABELS = { hex: "Hex", "255": "0-255", float: "Float" };
let _colorMode = "hex";
const _savedColorMode = _store.get("atelier.colorMode");
if (COLOR_MODES.includes(_savedColorMode)) _colorMode = _savedColorMode;

function setColorMode(m) {
  if (!COLOR_MODES.includes(m) || m === _colorMode) return;
  _colorMode = m;
  _store.set("atelier.colorMode", m);
  if (matEditor) renderMatEditor();
  if (vfxEditor && vfxEditor.kind === "mpc") renderVfxEditor();
}

function colorModeSeg() {
  return `<span class="seg" title="How colours are typed and shown — remembered between sessions">` +
    COLOR_MODES.map(m => `<button class="seg-btn ${m === _colorMode ? "on" : ""}" onclick="setColorMode('${m}')">${COLOR_LABELS[m]}</button>`).join("") +
    `</span>`;
}

// r,g,b are 0..1 (already divided by intensity where one applies)
function fmtColor01(r, g, b) {
  if (_colorMode === "hex")   return "#" + _hx2(r) + _hx2(g) + _hx2(b);
  if (_colorMode === "255")   return [r, g, b].map(v => Math.round(Math.min(1, Math.max(0, v)) * 255)).join(", ");
  return [r, g, b].map(v => (+v).toFixed(3)).join(", ");
}

// Forgiving on purpose: a pasted value is accepted in whatever notation it arrives in, whichever
// mode is showing. Returns [r,g,b] in 0..1, or null if it isn't a colour.
function parseColor01(str) {
  const t = String(str || "").trim().replace(/^#/, "");
  if (/^[0-9a-f]{6}$/i.test(t))
    return [0, 2, 4].map(i => parseInt(t.substr(i, 2), 16) / 255);
  if (/^[0-9a-f]{3}$/i.test(t))
    return [0, 1, 2].map(i => parseInt(t[i] + t[i], 16) / 255);
  const n = t.split(/[\s,;/]+/).filter(x => x !== "").map(Number);
  if (n.length < 3 || n.some(v => !isFinite(v))) return null;
  const scale = n.slice(0, 3).some(v => v > 1.001) ? 255 : 1;   // "255, 128, 0" works in float mode too
  return n.slice(0, 3).map(v => Math.max(0, v / scale));
}

// ── the intensity split ───────────────────────────────────────────────────────
// A colour row shows `swatch x intensity`, so HDR values (emissives at 9,9,9) stay legible as a
// colour plus a multiplier. The multiplier used to be derived from the value on every open, and
// that is not round-trip stable: set a colour under intensity 1.2 and the product's max drops
// below 1, so the next open derives 1 and shows the colour 1.2x brighter than the one that was
// typed. That is the "my numbers double when I save" report. The split is now saved with the
// asset and restored here; derivation is only the fallback for an asset that has none stored.
function _derivedInten(rgba) { return Math.max(rgba[0], rgba[1], rgba[2], 1); }

function _pickInten(rgba, saved, key) {
  const v = saved && saved[key];
  return (typeof v === "number" && isFinite(v) && v > 0) ? v : _derivedInten(rgba);
}

// Only the splits that derivation would NOT reproduce need storing — that is exactly the set the
// old behaviour lost, and it keeps project.json from filling with intensity:1 for every parameter.
// `derive` must be the same function the next open will seed with, or the two disagree and a split
// is either dropped or stored for a row that has no intensity control.
function _intenMap(items, keyOf, derive) {
  const out = {};
  (items || []).forEach(it => {
    const d = derive(it);
    if (isFinite(it.inten) && it.inten > 0 && Math.abs(it.inten - d) > 1e-6) out[keyOf(it)] = it.inten;
  });
  return out;
}

// A curve group has stops rather than one rgba; its derived intensity comes off the brightest stop.
// A 1- or 2-channel curve's stops are that short, so the missing channels read as 0 rather than
// poisoning the max with undefined (the old inline version returned NaN for those groups).
function _stopsMax(g) {
  const m = [0, 0, 0];
  (g.stops || []).forEach(s => { for (let k = 0; k < 3; k++) m[k] = Math.max(m[k], s[k] || 0); });
  return m;
}

function _seedColors(arr, saved) {
  return (arr || []).map(c => ({ name: c.name, rgba: c.rgba.slice(),
                                 inten: _pickInten(c.rgba, saved, c.name) }));
}
function _seedScalars(arr) {
  return (arr || []).map(s => ({ name: s.name, value: s.value, orig: s.value,
                                 max: Math.max(Math.abs(s.value) * 3, 1) }));
}

function _decorateMaterialHead(gameRel, overlayId = 'material-overlay') {
  const head = document.querySelector(`#${overlayId} .mat-head`);
  if (!head) return;
  head.querySelectorAll('.mat-hero-badge, .mat-hero-watermark').forEach(node => node.remove());
  if (!gameRel) return;
  const desc = window.AtelierCatalogueArt?.describe(gameRel);
  const hero = desc?.char_id || window.AtelierCatalogueArt?.heroId(gameRel) || '';
  const skin = desc?.skin_id || '';
  if (!hero && !skin) return;
  const enc = encodeURIComponent;
  const badgeSources = [
    skin && '/api/catalogue/badge/' + enc(skin),
    skin && '/api/catalogue/icon/' + enc(skin),
    hero && '/api/catalogue/hero/' + enc(hero) + '/avatar',
  ].filter(Boolean);
  if (badgeSources.length) {
    const badge = document.createElement('img');
    badge.className = 'mat-hero-badge'; badge.alt = ''; badge.decoding = 'async';
    badge.setAttribute('aria-hidden', 'true'); badge.hidden = true;
    badge.onload = () => { badge.hidden = false; };
    badge.onerror = () => { if (badgeSources.length) badge.src = badgeSources.shift(); else badge.remove(); };
    badge.src = badgeSources.shift();
    head.prepend(badge);
  }
  if (/^\d{4}$/.test(hero)) {
    const mark = document.createElement('img');
    mark.className = 'mat-hero-watermark'; mark.alt = ''; mark.decoding = 'async';
    mark.setAttribute('aria-hidden', 'true'); mark.hidden = true;
    mark.onload = () => { mark.hidden = false; };
    mark.onerror = () => mark.remove();
    mark.src = '/api/catalogue/hero/' + enc(hero) + '/logo';
    head.append(mark);
  }
}

async function openMaterialEditor(item, prepared = null) {
  _requestedEdit = null;
  window.AtelierMaterialSaveFeedback?.stopRetiring?.(document.getElementById('material-overlay'));
  window.AtelierRoster?.rememberEditor(item.game_rel,'material',_activeProjectName);
  if (materialDirtyCount() && !(await _confirmAction("Opening another material will replace this draft. Saved edits stay in the Mod tray.",
    'Discard unsaved material edits?', 'Discard and open'))) return;
  _syncBulkEditorAction();
  const revision = ++_materialOpenRevision, project = _activeProjectName;
  const current = () => revision === _materialOpenRevision && project === _activeProjectName;
  const surface = item.savedSurface || (item.file_type === 'material' &&
    window.AtelierViewport?.libraryMaterialSurface?.(item, libraryAssetVisit(item)));
  window.AtelierMaterialPair.close();
  matEditor = null;
  window.AtelierAssetRefs?.clearMaterialBanner();
  clearTimeout(_dyeTimer); ++_dyePreviewRevision;
  const ov = document.getElementById("material-overlay");
  window.AtelierMaterialNavigation.clear();
  window.AtelierMaterialBallUI?.clearHero(document.getElementById('mat-stage'));
  document.getElementById("mat-body").inert = false;
  document.getElementById("mat-title").textContent = item.partLabel || item.name;
  document.getElementById("mat-sub").textContent = item.game_rel || "";
  _beginEditorRead("mat");
  _decorateMaterialHead(item.game_rel);
  document.getElementById("mat-body").innerHTML = '<div class="spinner" style="margin:48px auto"></div>';
  if (window.AtelierContinuity) await window.AtelierContinuity.openEditor(ov, item.libraryOrigin || item.rel_path || item.game_rel);
  else ov.classList.add("active");
  const stopWorking = editorWorking('material-overlay', current, 'loading');
  let res;
  const mask = item.colourId ? "&colour_id=" + encodeURIComponent(item.colourId) : "";
  try { res = prepared || await api(`/api/material_params?game_rel=${encodeURIComponent(item.game_rel)}${mask}&inspect=1`, {project}); }
  catch (e) { res = {ok:false, error:e.message}; }
  if (!current()) { stopWorking(); return; }
  if (!res?.ok) {
    _editorReadError('mat', 'material', res?.error || 'Could not read this material.',
      () => { if (current()) openMaterialEditor(item); });
    stopWorking('error');
    return;
  }
  matEditor = { game_rel: item.game_rel, name: item.name, hairSwap:!!item.hairSwap, previewOnly: res.preview_dye || res.inspect,
                editRevision: res.edit_revision,
                dyeable: !!res.textures?.DyeingTexture, dyeOff: !!res.dye_off, dyeMask: res.textures?.DyeingTexture,
                colors: _seedColors(res.colors, res.inten), scalars: _seedScalars(res.scalars), compareMode: "saved",
                textures: res.textures || {}, textureClasses: res.texture_classes || {},
                custom: res.custom_textures || {}, materialSource: res.material_source || "",
                materialParent: res.material_parent || "" };
  _matRemember(matEditor, res.original);
  if (res.pair_available) window.AtelierMaterialPair.open(matEditor, item, project);
  const openedEditor = matEditor;
  window.AtelierMaterialBallUI?.hero(document.getElementById('mat-stage'), {gameRel:item.game_rel, project,
    savedSurface:surface && Object.values(res.textures || {}).some(Boolean) ? {
      current:() => current() && surface.current() && !_materialSaving.has(openedEditor),
      inspect:() => surface.open(() => current() && matEditor === openedEditor &&
        !_materialSaving.has(openedEditor) && !materialDirtyCount() && closeMaterialEditor())
    } : null,
    draft:() => ({colors:openedEditor.colors, scalars:openedEditor.scalars}),
    current:() => matEditor === openedEditor && ov.classList.contains('active')});
  renderMatEditor();
  if (item.shaderScalar) {
    const index = openedEditor.scalars.findIndex(row => row.name === item.shaderScalar);
    const field = document.getElementById('msn' + index);
    if (field && current()) {
      window.AtelierMaterialNavigation.reveal(field);
      field.scrollIntoView({block:'center'});
      field.focus({preventScroll:true});
    }
  }
  dyeRefresh(0);
  stopWorking('success');
  _syncBulkEditorAction('material');
  window.AtelierAssetRefs?.checkMaterial(item.game_rel);
  loadSidebar();
  await loadMaterialDye(item, current, project);
}

async function loadMaterialDye(item, current, project) {
  // Dyeing materials (chromas) recolour through the ColorID mask, so the "Region N" pickers below
  // do nothing visible on their own — attach a live composite so the user can see what they're doing.
  try {
    const di = await api(`/api/dye_info?game_rel=${encodeURIComponent(item.game_rel)}`, { project });
    if (!di?.dyeable || !current() || !matEditor) return;
    const editor = matEditor;
    editor.dyeInfo = di;
    editor.dyeUsed = Object.keys(di.used || {}).filter(k => k !== "0").sort();
    if (editor.dyeMask) {
      // Coverage can arrive after typing, toggling or opening a slot. Leave those controls intact.
      const tag = document.getElementById("mat-dye-used"), legend = document.getElementById("mat-dye-legend");
      if (tag) tag.textContent = dyeRegionSummary(editor);
      if (legend) legend.innerHTML = _dyeLegendHtml(editor);
      return;
    }
    // Replacement and reset responses can omit the mask options.
    let options;
    try { options = await api(`/api/asset_opts?game_rel=${encodeURIComponent(item.game_rel)}`, { project }); }
    catch { /* Show the preview even if the options are unavailable. */ }
    if (!current() || matEditor !== editor) return;
    editor.dyeable = true;
    editor.dyeView = "preview";
    editor.dyeOff = !!options?.opts?.dye_off;
    editor.dyeMask = options?.mask || di.mask || "";
    renderMatEditor();
    dyeRefresh(0);
  } catch (e) { /* preview is a bonus; never block the editor on it */ }
}

// ── dye preview ───────────────────────────────────────────────────────────────
function _dyeOverrides() {
  // the editor's live (unsaved) "Region N - Param" colours, shaped for the compositor
  const ov = {};
  (matEditor && matEditor.colors || []).forEach(c => {
    const m = /^Region\s+(\d+)\s*-\s*(.+)$/.exec(c.name || "");
    if (!m) return;
    (ov[m[1]] = ov[m[1]] || {})[m[2].trim()] = c.rgba;
  });
  return ov;
}

let _dyeTimer = null;
// First entry still unfolds from its fixed plate. An explicit switch between
// Dyed and Region map dissolves in the verified image within the same crop.
const _dyeShown = new WeakMap();
function _dyeShow(editor, img, src, key) {
  const arriving = !img.currentSrc && _dyeShown.get(editor) !== key;
  const switchView = img.dataset.dyeSwitch;
  delete img.dataset.dyeSwitch;
  if (arriving || switchView) img.addEventListener('load', () => {
    if (matEditor !== editor || !img.isConnected || img.getAttribute('src') !== src || !img.naturalWidth) return;
    if (switchView) {
      const mode = window.AtelierMotionPolicy?.mode();
      if (editor.dyeOff || !editor.dyeMask || editor.dyeView !== switchView ||
          !['calm', 'full'].includes(mode)) return;
      window.AtelierPolish?.play(img, [{opacity:0.25}, {opacity:1}], mode === 'full' ? 195 : 110);
    } else {
      window.AtelierPolish?.play(img, [{clipPath:'inset(0 0 100% 0)'}, {clipPath:'inset(0)'}],
        window.AtelierMotion?.unfoldMs || 280, window.AtelierMotion?.ease?.unfold);
    }
  }, {once:true});
  img.src = src;
  _dyeShown.set(editor, key);
}
function dyeRefresh(delay = 140) {
  if (!matEditor || !matEditor.dyeable) return;
  clearTimeout(_dyeTimer);
  const editor = matEditor, revision = ++_dyePreviewRevision;
  // debounce: a colour drag fires oninput continuously; the composite is ~80ms server-side
  _dyeTimer = setTimeout(async () => {
    const img = document.getElementById("dye-prev");
    if (!img || matEditor !== editor) return;
    const gr = matEditor.game_rel;
    // The region map is fixed by the MASK, not by the colours being edited, so it is a plain GET
    // and no colour drag needs to re-render it.
    if (!matEditor.dyeOff && matEditor.dyeView === "regions") {
      const want = `/api/dye_overlay?game_rel=${encodeURIComponent(gr)}&size=512`;
      if (img.dataset.src !== want) { img.dataset.src = want; _dyeShow(editor, img, want, want); }
      return;
    }
    img.dataset.src = "";
    const overrides = _dyeOverrides(), dyeOff = !!matEditor.dyeOff;
    try {
      const r = await projectFetch("/api/dye_preview", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ game_rel: gr, size: 512, overrides,
                               dye_off: dyeOff }),
      });
      if (!r.ok || matEditor !== editor || revision !== _dyePreviewRevision) return;
      const b = await r.blob();
      if (matEditor !== editor || revision !== _dyePreviewRevision || !img.isConnected) return;
      if (img.dataset.url) URL.revokeObjectURL(img.dataset.url);
      const u = URL.createObjectURL(b);
      img.dataset.url = u; _dyeShow(editor, img, u, JSON.stringify([gr, overrides, dyeOff]));
    } catch (e) { /* leave the last good preview up */ }
  }, delay);
}

async function dyeDownload() {
  if (!matEditor) return;
  const editor = matEditor, project = _activeProjectName;
  const st = document.getElementById("mat-status");
  st.textContent = editor.dyeOff ? "Preparing undyed texture…" : "Baking dyed texture…";
  const stopWorking = editorWorking('material-overlay', () => matEditor === editor && project === _activeProjectName, 'saving', 'texture');
  try {
    const r = await projectFetch("/api/dye_download", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_rel: matEditor.game_rel, size: 2048, overrides: _dyeOverrides(),
                             dye_off: !!matEditor.dyeOff }),
    });
    if (!r.ok) { st.textContent = "Download failed"; return; }
    const b = await r.blob();
    const u = URL.createObjectURL(b);
    const a = document.createElement("a");
    a.href = u; a.download = editor.name + (editor.dyeOff ? "_undyed.png" : "_dyed.png");
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(u), 8000);
    st.textContent = "Downloaded " + a.download;
    toast(editor.dyeOff ? "Downloaded undyed texture" : "Baked dyed texture", "success");
  } catch (e) { st.textContent = "Error: " + e.message; }
  finally { stopWorking(); }
}

// The legend is the half of the ID-mask answer a picture alone can't give: which NUMBER on the map
// is which "Region N" row, how much of the skin it covers, and what colour it is set to right now.
// Activate an editable region to jump to its existing colour controls.
function dyeRegionSummary(m) {
  if (!m.dyeInfo) return "";
  return m.dyeUsed.length ? `regions ${m.dyeUsed.join(", ")}` : "no regions in mask";
}

function _dyeLegendHtml(m) {
  const di = m.dyeInfo; if (!di || !di.used) return "";
  const keys = Object.keys(di.used).sort((a, b) => (+a) - (+b));
  if (!keys.length) return "";
  const rows = keys.map(k => {
    const pct  = (di.coverage || {})[k];
    const sw   = (di.overlay  || {})[k] || "#888";
    const undy = k === "0";
    // the LIVE ColorA out of the editor, not dye_info's snapshot — otherwise the legend keeps
    // showing the vanilla colour after the first edit and quietly contradicts the preview
    const live = (m.colors || []).find(c => new RegExp("^Region\\s+" + k + "\\s*-\\s*ColorA$").test(c.name || ""));
    const cur  = live ? live.rgba : ((di.regions || {})[k] || {}).ColorA;
    const curSw = (!undy && cur)
      ? `<span class="dye-sw" style="background:${_rgbHex(cur[0], cur[1], cur[2], Math.max(cur[0], cur[1], cur[2], 1))}" title="current Region ${k} ColorA"></span>`
      : "";
    const index = Number(k);
    const editable = Number.isInteger(index) && index > 0 &&
      m.colors.some(c => Number(dyeRegion.exec(c.name)?.[1]) === index);
    const tag = editable ? "button" : "div";
    const labelId = editable ? `mat-dye-region-${index}` : "";
    return `<${tag} class="dye-legend-row ${undy ? "undyed" : editable ? "" : "is-static"}" ${editable ? `type="button" aria-labelledby="${labelId}" ${pct != null ? `aria-describedby="${labelId}-coverage"` : ""} onclick="matFocusRegion(${index}, event)"` : ""}>
      <span class="dye-sw" style="background:${sw}"></span>
      <span class="dye-legend-name" ${editable ? `id="${labelId}"` : ""}>${undy ? "Undyed" : "Region " + k}</span>
      ${curSw}
      <span class="dye-legend-pct" ${editable && pct != null ? `id="${labelId}-coverage"` : ""}>${pct != null ? pct + "%" : ""}</span>
    </${tag}>`;
  }).join("");
  return `<div class="dye-legend">${rows}</div>`;
}

// ── turning the dye overlay off (#12) ────────────────────────────────────────
// The most-repeated workflow request on record: the dye system recolours the shared diffuse per
// chroma, so a hand-painted BaseColor never shows. There is no material parameter for this — the
// toggle ships a neutral ColorID mask alongside the material (see handlers/dye.py::stage_dye_off),
// which is the workaround already circulating by hand, made one click and explained in place.
function _dyeOffHtml(m) {
  const on = !!m.dyeOff;
  const hasMask = typeof m.dyeMask === "string" && !!m.dyeMask;
  return `<div class="opt-row" style="margin:16px 0 4px">
      <label class="toggle-row ${on ? "on" : ""}">
        <span class="switch"><input id="mat-dye-off" type="checkbox" ${on ? "checked" : ""}
              onchange="matDyeOff(this.checked)"><span class="switch-track"></span></span>
        Paint the texture directly — turn this skin's dyeing off
        <span class="mat-immediate-tag">Saves immediately</span>
      </label>
      <div class="opt-help">A <b>neutral ColorID mask</b> lets your painted <b>BaseColor</b> show through
        across the whole texture. Switch this off to use your dye region colours again.${hasMask
          ? `<br><span class="muted">Adds to the mod: <b data-dye-mask-name></b></span>` : ""}</div>
    </div>`;
}

let _matDyeOffSeq = 0;
async function refreshSavedMaterial(editor, lobby, options) {
  const project = _activeProjectName;
  const refreshed = await loadSidebar(options);
  if (project !== _activeProjectName) return false;
  for (const path of [editor.game_rel, lobby].filter(Boolean)) {
    const item = allItems.find(row => row.game_rel === path);
    if (item && !item.imported) {
      updateImportedCard(path, Object.values(sidebarData).find(row => row.game_rel === path));
    }
  }
  return refreshed;
}

async function confirmMaterialAction(editor, body, title, label) {
  const project = _activeProjectName, path = editor.game_rel, revision = editor.editRevision;
  if (matEditor !== editor || _materialSaving.has(editor)) return false;
  if (editor.hairSwap) {
    body += '\n\nThis also affects the donor costume and any other swaps using this material. '
      + 'On some costumes this includes facial details.\n\n' + path;
  }
  if (!(await _confirmAction(body, title, label))) return false;
  return matEditor === editor && project === _activeProjectName && !_materialSaving.has(editor)
    && editor.game_rel === path && editor.editRevision === revision;
}

async function matDyeOff(on) {
  if (!matEditor) return;
  const editor = matEditor, project = _activeProjectName, prev = !!editor.dyeOff;
  if (editor.hairSwap) {
    const toggle = document.getElementById('mat-dye-off');
    if (toggle) toggle.checked = prev;
    const seq = _matDyeOffSeq;
    const message = on
      ? 'Turning dyeing off exports a neutral ColorID mask. This can change other materials using that mask.'
      : 'Turning dyeing on restores the region colours for this material.';
    if (!(await confirmMaterialAction(editor, message, 'Change shared hair dyeing?', 'Change dyeing'))
        || seq !== _matDyeOffSeq) return;
  }
  const seq = ++_matDyeOffSeq;
  editor.dyeOff = !!on;
  editor.returnToDyes = !on;
  window.AtelierMaterialPair.changed(editor, 'The dye settings changed. Check the material again.');
  renderMatEditor();
  dyeRefresh(0);
  const st = document.getElementById("mat-status");
  try {
    // Saved on toggle rather than on Save: it is an export option on the asset, not one of the
    // material parameter edits the Save button writes into the material JSON.
    const res = await api("/api/asset_opts", {
      project, method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_rel: editor.game_rel, opts: { dye_off: !!on }, edit_revision: editor.editRevision }),
    });
    if (res.ok && project === _activeProjectName) refreshSavedMaterial(editor);
    if (seq !== _matDyeOffSeq || matEditor !== editor || project !== _activeProjectName) return;
    if (!res.ok) {
      editor.dyeOff = prev;
      renderMatEditor();
      dyeRefresh(0);
      st.textContent = "Error: " + (res.error || "could not save");
      return;
    }
    if (res.edit_revision) editor.editRevision = res.edit_revision;
    window.AtelierMaterialPair.changed(editor, 'The dye settings changed. Check the material again.');
    if (res.partial) { st.textContent = res.warning; return; }
    st.textContent = on ? "Dyeing off — your painted BaseColor will ship as painted."
                        : "Dyeing on — your region colours apply again.";
  } catch (e) {
    if (seq !== _matDyeOffSeq || matEditor !== editor || project !== _activeProjectName) return;
    editor.dyeOff = prev;
    renderMatEditor();
    dyeRefresh(0);
    st.textContent = "Error: " + e.message;
  }
}

// ── custom textures: the user's own image as a NEW texture for one slot ──────────────────────
// The material's texture slots were never listed here, so there was nowhere to give a slot an
// image the game has no texture for. Assigned on upload like dye-off: an export option on the
// material, not a parameter edit for Save. See handlers/custom_texture.py for what ships.
const _matTexInput = Object.assign(document.createElement("input"),
  { type: "file", accept: ".png,.jpg,.jpeg,.tga,.bmp,.tif,.tiff,.webp", hidden: true });
document.body.appendChild(_matTexInput);
let _matTexTarget = null;

function _matTextureSlots(m) { return Object.keys(m.textures || {}).sort((a, b) => a.localeCompare(b)); }

function _matTexturesHtml(m, expanded) {
  const slots = _matTextureSlots(m);
  if (!slots.length) return "";
  const custom = m.custom || {};
  const used = slots.filter(s => custom[s]).length;
  const open = expanded.get("Textures") ?? (!m.colors?.length && !m.scalars?.length);
  let h = `<details class="mat-parameter-group mat-textures" data-mat-group="Textures" ${open ? "open" : ""}>
    <summary>Texture slots<span>${used ? `${used} of ${slots.length} using your images` : slots.length}</span><span class="mat-immediate-tag">Saves immediately</span></summary>
    ${m.hairSwap ? '<p class="mat-texture-help">The donor costume and all swaps using this material will show the new image.</p>' : ''}
    <details class="editor-disclosure"><summary>Which images can I use?</summary>
      <p class="mat-texture-help">A replacement belongs to this material. Other skins that only share the original texture keep their image. Use power-of-two dimensions for 2D images, such as 1024 or 2048 pixels. Atelier keeps the original texture format.</p>
    </details>`;
  slots.forEach((slot, i) => {
    const own = custom[slot], cls = (m.textureClasses || {})[slot] || "Texture2D", is2d = cls === "Texture2D", isCube = cls === 'TextureCube';
    const thumb = own
      ? `<img src="/api/material_custom_texture/preview?game_rel=${encodeURIComponent(m.game_rel)}&slot=${encodeURIComponent(slot)}&_project=${encodeURIComponent(_activeProjectName)}&v=${encodeURIComponent(own.file)}" alt="">`
      : `<i data-lucide="image" size="18"></i>`;
    const size = own && own.size && own.size.length === 2 ? ` · ${own.size[0]}×${own.size[1]}` : "";
    const what = own
      ? `<b>${_matEscape(own.name)}</b><span class="mat-tag">your image${size}${own.source ? ` · ${_matEscape(own.source)}` : ""}</span>`
      : `${_matEscape(String(m.textures[slot]).split("/").pop())}<span class="mat-tag">game texture${is2d ? "" : ` · ${_matEscape(cls)}`}</span>`;
    const where = own ? `Ships as ${own.game_rel}` : m.textures[slot];
    h += `<div class="mat-parameter mat-texture${own ? " is-custom" : ""}" id="mattex${i}" data-param-name="${_matEscape([slot, own?.name, own?.source, where].filter(Boolean).join(" ").toLowerCase())}"><div class="mat-row">
      <label title="${_matEscape(slot)}">${_matEscape(slot)}</label>
      <span class="mat-texture-thumb">${thumb}</span>
      <span class="mat-texture-name" title="${_matEscape(where)}">${what}</span>
      ${is2d || isCube ? `<button type="button" class="btn" onclick="matCustomTexturePick(${i})"><i data-lucide="image-plus" size="13"></i> ${isCube ? (own ? 'Change HDR cubemap…' : 'Use my HDR cubemap…') : own ? "Change image…" : "Use my own image…"}</button>`
             : `<span class="mat-tag">This texture type cannot use a custom image</span>`}
      ${own ? `<button type="button" class="btn" onclick="matCustomTextureClear(${i})"><i data-lucide="rotate-ccw" size="13"></i> Use game texture</button>` : ""}
    </div>${own ? `<details class="mat-texture-location"><summary>Package location</summary>
      <label for="mattex-name-${i}">Texture name</label><input id="mattex-name-${i}" value="${_matEscape(own.name)}" maxlength="62" spellcheck="false" oninput="matCustomTexturePath(${i})">
      <label for="mattex-folder-${i}">Game folder</label><input id="mattex-folder-${i}" value="${_matEscape(own.folder ?? own.game_rel.slice(0,own.game_rel.lastIndexOf('/')))}" maxlength="173" spellcheck="false" oninput="matCustomTexturePath(${i})">
      <p class="mat-texture-help">Use folders within /Game/Marvel/. Letters, numbers and underscores only. Existing assets cannot be overwritten.</p>
      <p id="mattex-path-${i}" class="mat-subpath">/Game/Marvel/${_matEscape(own.game_rel)}</p>
      <button type="button" class="btn" onclick="matCustomTextureLocation(${i},this)">Save location</button>
    </details>` : ''}${isCube ? '<p class="mat-texture-help">Use a .hdr image, .exr panorama or HDR cubemap DDS. The preview is tone mapped; export keeps all six faces and HDR values.</p>' : ''}</div>`;
  });
  return h + `</details>`;
}

function matCustomTexturePath(i) {
  const folder=document.getElementById(`mattex-folder-${i}`).value.trim().replaceAll('\\','/').replace(/^\/Game\/Marvel(?:\/|$)/,'').replace(/\/+$/,'');
  const name=document.getElementById(`mattex-name-${i}`).value.trim();
  document.getElementById(`mattex-path-${i}`).textContent='/Game/Marvel/'+[folder,name].filter(Boolean).join('/');
}

async function matCustomTextureLocation(i, button) {
  if(!matEditor)return;
  const editor=matEditor,project=_activeProjectName,slot=_matTextureSlots(editor)[i];
  if(!editor.custom?.[slot])return;
  const name=document.getElementById(`mattex-name-${i}`).value,folder=document.getElementById(`mattex-folder-${i}`).value;
  if (editor.hairSwap && !(await confirmMaterialAction(editor,
    `Save the new package location for ${slot} as ${folder}/${name}?`, 'Move shared hair image?', 'Save location'))) return;
  const status=document.getElementById('mat-status');button.disabled=true;
  let result;
  try{result=await api('/api/material_custom_texture/location',{project,method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({game_rel:editor.game_rel,slot,name,folder,edit_revision:editor.editRevision})});}
  catch(error){result={ok:false,error:error.message};}
  if(editor!==matEditor||project!==_activeProjectName)return;
  button.disabled=false;
  if(!result.ok){status.textContent='Error: '+(result.error||'Could not save the package location.');return;}
  if (result.edit_revision) editor.editRevision = result.edit_revision;
  editor.custom=result.custom_textures||{};
  window.AtelierMaterialPair.changed(editor, 'The texture location changed. Check the material again.');
  renderMatEditor();dyeRefresh(0);
  if (result.partial) { status.textContent = result.warning; return; }
  status.textContent='Texture will ship as /Game/Marvel/'+editor.custom[slot].game_rel;loadSidebar();
}

function matCustomTexturePick(i) {
  if (!matEditor) return;
  const slot = _matTextureSlots(matEditor)[i];
  if (!slot) return;
  _matTexTarget = { editor: matEditor, slot, project: _activeProjectName, revision: matEditor.editRevision };
  _matTexInput.accept = matEditor.textureClasses?.[slot] === 'TextureCube' ? '.hdr,.exr,.dds' : '.png,.jpg,.jpeg,.tga,.bmp,.tif,.tiff,.webp';
  _matTexInput.value = "";
  _matTexInput.click();
}

_matTexInput.addEventListener("change", () => {
  const file = _matTexInput.files && _matTexInput.files[0], target = _matTexTarget;
  _matTexTarget = null;
  if (file && target) matCustomTextureUpload(target, file);
  _matTexInput.value = "";
});

async function matCustomTextureUpload({ editor, slot, project, revision = editor.editRevision }, file) {
  const current = () => matEditor === editor && project === _activeProjectName;
  if (!current() || editor.editRevision !== revision) return;
  if (editor.hairSwap && !(await confirmMaterialAction(editor,
    `Use ${file.name} in ${slot}? This saves the image immediately.`, 'Change shared hair image?', 'Use image'))) return;
  const st = document.getElementById("mat-status");
  st.textContent = `Adding ${file.name} to ${slot}…`;
  const fd = new FormData();
  fd.append("game_rel", editor.game_rel);
  if (editor.editRevision) fd.append("edit_revision", editor.editRevision);
  fd.append("slot", slot);
  fd.append("file", file);
  const stopWorking = editorWorking('material-overlay', current, 'saving', 'texture');
  let res;
  try { res = await (await projectFetch("/api/material_custom_texture", { method: "POST", body: fd }, project)).json(); }
  catch (e) { res = { ok: false, error: e.message }; }
  finally { stopWorking(); }
  if (res.ok) window.AtelierMaterialBall?.invalidate(project);
  if (res.ok && project === _activeProjectName) refreshSavedMaterial(editor);
  if (!current()) return;
  if (!res.ok) { st.textContent = "Error: " + (res.error || "could not add the image"); return; }
  if (res.edit_revision) editor.editRevision = res.edit_revision;
  editor.custom = res.custom_textures || {};
  window.AtelierMaterialPair.changed(editor, 'The texture assignment changed. Check the material again.');
  renderMatEditor();
  dyeRefresh(0);
  if (res.partial) { st.textContent = res.warning; return; }
  const name = (editor.custom[slot] || {}).name || file.name;
  st.textContent = `${slot} now uses ${name}. It ships as a new texture when this material is exported.`;
  toast(`${slot}: using ${name}`, "success");
}

async function matCustomTextureClear(i) {
  if (!matEditor) return;
  const editor = matEditor, project = _activeProjectName, slot = _matTextureSlots(editor)[i];
  const own = slot && (editor.custom || {})[slot];
  if (!own) return;
  if (!(await confirmMaterialAction(editor, `Use the game texture in ${slot} again? Your image ${own.source || own.name} is removed from this material.`, 'Remove custom texture?', 'Remove'))) return;
  if (editor.custom?.[slot] !== own) return;
  const st = document.getElementById("mat-status");
  let res;
  try {
    res = await api("/api/material_custom_texture/clear", { project, method: "POST",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ game_rel: editor.game_rel, slot, edit_revision: editor.editRevision }) });
  } catch (e) { res = { ok: false, error: e.message }; }
  if (matEditor !== editor || project !== _activeProjectName) return;
  if (!res.ok) { st.textContent = "Error: " + (res.error || "could not remove the image"); return; }
  window.AtelierMaterialBall?.invalidate(project);
  if (res.edit_revision) editor.editRevision = res.edit_revision;
  editor.custom = res.custom_textures || {};
  window.AtelierMaterialPair.changed(editor, 'The texture assignment changed. Check the material again.');
  renderMatEditor();
  dyeRefresh(0);
  if (res.partial) { st.textContent = res.warning; return; }
  st.textContent = `${slot} uses the game texture again.`;
  loadSidebar();
}

async function matTexturesDownload() {
  if (!matEditor) return;
  const editor = matEditor, project = _activeProjectName;
  const st = document.getElementById("mat-status");
  st.textContent = "Packing this material's textures…";
  const stopWorking = editorWorking('material-overlay', () => matEditor === editor && project === _activeProjectName, 'saving', 'texture');
  try {
    const r = await projectFetch("/api/mat_textures_download", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_rel: matEditor.game_rel, size: 2048,
                             overrides: _dyeOverrides(), dye_off: !!matEditor.dyeOff }),
    });
    if (!r.ok) {
      let msg = "Download failed";
      try { msg = (await r.json()).error || msg; } catch (_) {}
      st.textContent = msg; return;
    }
    const b = await r.blob();
    const u = URL.createObjectURL(b);
    const a = document.createElement("a");
    a.href = u; a.download = matEditor.name + "_textures.zip";
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(u), 8000);
    st.textContent = "Downloaded " + a.download + " — SLOTS.txt inside says which file is which.";
    toast("Packed every texture this material uses", "success");
  } catch (e) { st.textContent = "Error: " + e.message; }
  finally { stopWorking(); }
}

function dyeView(mode) {
  const editor = matEditor;
  if (!editor || editor.dyeOff || !editor.dyeMask || !['preview', 'regions'].includes(mode) ||
      (editor.dyeView || "preview") === mode) return;
  editor.dyeView = mode;
  const focus = document.activeElement?.matches('#mat-dye-preview-mode button');
  renderMatEditor();
  const img = document.getElementById('dye-prev');
  if (img) img.dataset.dyeSwitch = mode;
  if (focus) document.getElementById(mode === 'regions' ? 'mat-dye-view-regions' : 'mat-dye-view-preview')?.focus({preventScroll:true});
  dyeRefresh(0);
}

function matFocusRegion(idx, event) {
  if (!matEditor || !Number.isInteger(idx) || idx < 1) return;
  const choices = matEditor.colors.flatMap(({name}, i) => {
    if (Number(dyeRegion.exec(name)?.[1]) !== idx) return [];
    const row = document.getElementById("matrow" + i), field = document.getElementById("mathx" + i);
    return row && field && !field.disabled && !row.closest("[hidden]") ? [{name,row,field}] : [];
  });
  const target = choices.find(({name}) => /-\s*ColorA$/i.test(name)) || choices[0];
  if (!target) {
    const status = document.getElementById("mat-status");
    if (status) status.textContent = `Region ${idx} is hidden by the current parameter filters.`;
    return;
  }
  window.AtelierMaterialNavigation.reveal(target.field);
  const smooth = event?.detail > 0 && window.AtelierMotionPolicy?.mode() === "full";
  target.row.scrollIntoView({block:"center",behavior:smooth ? "smooth" : "instant"});
  // The parameter's existing focus handler sets the persistent palette target.
  target.field.focus({preventScroll:true});
}

function matColourParameterHtml(c, i, expanded, label = "") {
  const name = _matEscape(c.name), group = `Colour ${i}`;
  const region = /^Region\s+\d+\s*-\s*(.+)/i.exec(c.name);
  const shortName = region?.[1].replace(/^Color\s*([AB])$/i, 'Dye $1');
  const caption = label || (shortName ? _matEscape(shortName) : name);
  const hex = _rgbHex(c.rgba[0], c.rgba[1], c.rgba[2], c.inten);
  const alpha = Math.max(0, Math.min(1, Number(c.rgba[3]) || 0));
  const splitCls = alpha < 0.999 ? " is-split" : "";
  const alphaPct = `${Math.round(alpha * 100)}%`;
  const levels = `<span class="mat-tag">Intensity</span>
    <input type="range" id="mir${i}" min="0" max="10" step="0.05" value="${Math.min(c.inten, 10)}" oninput="matInten(${i},this.value,1)">
    <input class="mat-num" id="min${i}" type="number" step="0.05" value="${+c.inten.toFixed(3)}" oninput="matInten(${i},this.value,0)">
    <span class="mat-tag mat-alpha-label">Alpha</span>
    <input class="mat-num" id="matalpha${i}" type="number" step="0.01" value="${+c.rgba[3].toFixed(3)}" oninput="matAlpha(${i},this.value)">`;
  return `<div class="mat-parameter${label ? " mat-colour-card" : ""}" id="matrow${i}" data-param-name="${_matEscape((label ? label + " " : "") + c.name).toLowerCase()}" data-color-index="${i}" style="--mat-card-hex:${hex}" onclick="_setMatActiveColor(${i})">
    <div class="mat-row">
      <label for="mathx${i}" title="${name}">${caption}<span class="mat-changed" aria-hidden="true"></span></label>
      <span class="mat-color-well${splitCls}" id="matwell${i}" style="--mat-rgb:${hex};--mat-alpha-pct:${alphaPct}"><input type="color" id="matsw${i}" value="${hex}" onfocus="_setMatActiveColor(${i})" oninput="matColor(${i},this.value)"></span>
      <input class="mat-hex" id="mathx${i}" type="text" spellcheck="false"
        title="Type or paste a colour — ${COLOR_LABELS[_colorMode]}"
        value="${fmtColor01(c.rgba[0] / Math.max(c.inten, 1e-6), c.rgba[1] / Math.max(c.inten, 1e-6), c.rgba[2] / Math.max(c.inten, 1e-6))}"
        onfocus="_setMatActiveColor(${i})"
        oninput="matColorText(${i},this,true)"
        onchange="matColorText(${i},this)">
    </div>
    ${_matComparison("colors", i)}
    <details class="mat-colour-levels" data-mat-group="${group}" ${expanded.get(group) ? "open" : ""}>
      <summary>Intensity and alpha</summary><div class="mat-level-fields">${levels}</div>
    </details>
  </div>`;
}

const dyeRegion = /^Region\s+(\d+)\s*-/i;

function matColourGroupsHtml(colors, expanded, direct) {
  const featured = new Map(), groups = new Map();
  const names = colors.map(materialParamName);
  for (const [pattern, label] of [
    [materialTintName, "Material tint"],
    [/^(?:extra)?specular(?:tint|color|colour)$/, "Specular tint"],
    [/^(?:emissive|glow)(?:tint|color|colour)$/, "Glow colour"],
  ]) {
    const i = names.findIndex(name => pattern.test(name));
    if (i >= 0) featured.set(i, label);
  }
  colors.forEach((c, i) => {
    if (featured.has(i)) return;
    const region = dyeRegion.exec(c.name);
    if (direct && region) return;
    const group = region ? `Dye region ${region[1]}`
      : /shade|rimlight|specular|emissive|ambient|fresnel/i.test(c.name) ? "Shading and lighting"
      : "Other colour parameters";
    if (!groups.has(group)) groups.set(group, []);
    groups.get(group).push(i);
  });
  if (!featured.size && !groups.size) return "";
  let h = "";
  if (featured.size) {
    h += `<div class="mat-colour-cards" data-tool-pane="colours find">${Array.from(featured, ([i, label]) => matColourParameterHtml(colors[i], i, expanded, label)).join("")}</div>`;
  }
  for (const [name, rows] of groups) {
    const open = expanded.get(name) ?? (name.startsWith("Dye region ") || !featured.size);
    const extra = name.startsWith("Dye region ") ? rows.filter(i => !/-\s*Color[A-B]$/i.test(colors[i].name)) : [];
    const others = extra.length === rows.length ? [] : extra;
    h += `<details class="mat-parameter-group inspector-section" data-mat-group="${name}" ${open ? "open" : ""}>
      <summary>${name}<span>${rows.length}</span></summary>
      ${rows.filter(i => !others.includes(i)).map(i => matColourParameterHtml(colors[i], i, expanded)).join("")}
      ${others.length ? `<details class="editor-disclosure mat-extra-dyes" data-mat-group="${name} settings" ${expanded.get(name + ' settings') ? 'open' : ''}>
        <summary>More colour settings</summary>
        ${others.map(i => matColourParameterHtml(colors[i], i, expanded)).join("")}
      </details>` : ""}
    </details>`;
  }
  return h;
}

let matActiveColorIndex = 0;

function _syncMatActiveColorHighlight() {
  const body = document.getElementById("mat-body");
  if (!body) return;
  body.querySelectorAll(".mat-parameter.is-palette-target").forEach(el => el.classList.remove("is-palette-target"));
  const row = document.getElementById("matrow" + matActiveColorIndex);
  if (row) {
    const swatchHex = document.getElementById("matsw" + matActiveColorIndex)?.value;
    if (swatchHex) row.style.setProperty("--mat-card-hex", swatchHex.toUpperCase());
    row.classList.add("is-palette-target");
  }
}

function _setMatActiveColor(i) {
  const changed = matActiveColorIndex !== i;
  matActiveColorIndex = i;
  _syncMatActiveColorHighlight();
  if (changed) window.AtelierProjectPalette?.refresh?.();
}

function applyMatFilter() {
  if (!matEditor) return;
  const body = document.getElementById("mat-body");
  if (!body) return;
  const finding = body.parentElement.dataset.activeTool === "find";
  const query = finding ? (matEditor.paramFilter || "").trim().toLowerCase() : "";
  const changedOnly = finding && !!matEditor.changedOnly;
  const rows = [...body.querySelectorAll(".mat-parameter")];
  let visibleCount = 0;
  for (const row of rows) {
    const name = row.dataset.paramName || row.textContent.toLowerCase();
    const matchText = !query || name.includes(query);
    const matchChanged = !changedOnly || row.classList.contains("is-modified") || row.classList.contains("is-custom");
    const show = matchText && matchChanged;
    row.hidden = !show;
    if (show) visibleCount++;
  }
  for (const group of body.querySelectorAll(".mat-parameter-group")) {
    if (group.id === "mat-replacement") continue;
    const groupRows = [...group.querySelectorAll(".mat-parameter")];
    if (!groupRows.length) continue;
    const anyVisible = groupRows.some(r => !r.hidden);
    group.hidden = !anyVisible;
    if ((query || changedOnly) && anyVisible) group.open = true;
    const extra = group.querySelector('.mat-extra-dyes');
    if (extra) {
      extra.hidden = !extra.querySelector('.mat-parameter:not([hidden])');
      if ((query || changedOnly) && !extra.hidden) extra.open = true;
    }
  }
  const cards = body.querySelector(".mat-colour-cards");
  if (cards) cards.hidden = ![...cards.querySelectorAll(".mat-parameter")].some(r => !r.hidden);
  const empty = document.getElementById("mat-filter-empty");
  if (empty) empty.hidden = !(rows.length && visibleCount === 0 && (query || changedOnly));
}

function matSetFilter(value) {
  if (!matEditor) return;
  matEditor.paramFilter = value;
  applyMatFilter();
}

function matToggleChangedOnly() {
  if (!matEditor) return;
  matEditor.changedOnly = !matEditor.changedOnly;
  const btn = document.getElementById("mat-changed-only");
  if (btn) {
    btn.classList.toggle("on", matEditor.changedOnly);
    btn.setAttribute("aria-pressed", String(matEditor.changedOnly));
  }
  applyMatFilter();
}

function _matUpdateWell(i) {
  const c = matEditor?.colors?.[i];
  const well = document.getElementById("matwell" + i);
  if (!c || !well) return;
  const hex = _rgbHex(c.rgba[0], c.rgba[1], c.rgba[2], c.inten);
  const alpha = Math.max(0, Math.min(1, Number(c.rgba[3]) || 0));
  well.style.setProperty("--mat-rgb", hex);
  well.style.setProperty("--mat-alpha-pct", `${Math.round(alpha * 100)}%`);
  well.classList.toggle("is-split", alpha < 0.999);
}

function renderMatEditor() {
  const m = matEditor; if (!m) return;
  const body = document.getElementById("mat-body");
  const direct = m.dyeable && m.dyeOff;
  const toggleFocused = document.activeElement?.id === "mat-dye-off";
  const previousSwatches = window.AtelierPolish?.swatchesBefore();
  const expanded = new Map([...body.querySelectorAll("details[data-mat-group]")].map(d => [d.dataset.matGroup, d.open]));
  // The dye layout and direct painting share one set of values, but have different disclosures.
  const enteringDirect = direct && !m.dyeLayout;
  if (enteringDirect) {
    m.dyeLayout = {expanded: new Map(expanded), filter: m.paramFilter, changed: m.changedOnly};
    expanded.set("Textures", true);
    m.paramFilter = "";
    m.changedOnly = false;
  } else if (!direct && m.dyeLayout) {
    expanded.delete("Textures");
    for (const [name, open] of m.dyeLayout.expanded) {
      if (name === "Textures" || name.startsWith("Dye region ")) expanded.set(name, open);
    }
    m.paramFilter = m.dyeLayout.filter;
    m.changedOnly = m.dyeLayout.changed;
    delete m.dyeLayout;
  }
  const visibleColour = c => !direct || !dyeRegion.test(c.name);
  if (!m.colors[matActiveColorIndex] || !visibleColour(m.colors[matActiveColorIndex]))
    matActiveColorIndex = m.colors.findIndex(visibleColour);
  const previousPreview = document.getElementById("dye-prev");
  if (previousPreview?.dataset.url) URL.revokeObjectURL(previousPreview.dataset.url);
  previousPreview?.remove();
  const filterValue = _matEscape(m.paramFilter || "");
  const changedOnly = !!m.changedOnly;
  let h = `<div class="editor-file" data-tool-pane="file">${_matEscape(m.game_rel)}</div>
  <div class="mat-workflow-toolbar" data-tool-pane="file find">
    <div class="mat-compare-controls"><span>Compare with</span>
      <button type="button" id="mat-compare-saved" class="seg-btn ${m.compareMode === "saved" ? "on" : ""}" aria-pressed="${m.compareMode === "saved"}" onclick="matCompare('saved')">Saved values</button>
      <button type="button" id="mat-compare-original" class="seg-btn ${m.compareMode === "original" ? "on" : ""}" aria-pressed="${m.compareMode === "original"}" onclick="matCompare('original')">Game original</button>
    </div>
    <button type="button" id="mat-revert" class="btn" onclick="matRevertDraft()">Revert unsaved</button>
  </div>
  <div class="mat-filter-bar" data-tool-pane="find">
    <input id="mat-param-search" class="mat-filter-input" type="search" placeholder="Search settings…" aria-label="Filter material parameters" value="${filterValue}" oninput="matSetFilter(this.value)">
    <button type="button" id="mat-changed-only" class="seg-btn ${changedOnly ? "on" : ""}" aria-pressed="${changedOnly}" onclick="matToggleChangedOnly()">Changed only</button>
  </div>
  <p id="mat-filter-empty" data-tool-pane="find" class="mat-filter-empty" hidden>No parameters match this filter.</p>
  <label class="editor-input" data-tool-pane="regions">Dye region
    <select id="mat-region-choice" aria-label="Dye region"></select>
  </label>`;
  if (m.dyeable) {
    const reg = !direct && m.dyeView === "regions";
    h += `<img id="dye-prev" alt="${direct ? "Undyed texture" : reg ? "Colour region map" : "Dye preview"}">`;
    if (!direct) {
      h += `<div data-tool-pane="regions" class="mat-dye-map">
        <div id="mat-dye-preview-mode" role="group" aria-label="Dye preview">
          <button type="button" id="mat-dye-view-preview" aria-pressed="${!reg}" onclick="dyeView('preview')">Dyed</button>
          <button type="button" id="mat-dye-view-regions" aria-pressed="${reg}" onclick="dyeView('regions')"${m.dyeMask ? "" : " disabled"}>Region map</button>
        </div>
        <details class="editor-disclosure" ${reg || expanded.get('Dye coverage') ? 'open' : ''} data-mat-group="Dye coverage">
          <summary>Which areas change? <span id="mat-dye-used">${dyeRegionSummary(m)}</span></summary>
          <p class="editor-explanation">The numbers on the region map match the list below. Grey areas keep their original colour.</p>
          <div id="mat-dye-legend">${_dyeLegendHtml(m)}</div>
        </details>
      </div>`;
    }
    h += `<div data-tool-pane="file">
        <button class="editor-action" onclick="dyeDownload()"><i data-lucide="download"></i> Download ${direct ? "undyed" : "dyed"} texture</button>
        <button class="editor-action" onclick="matTexturesDownload()"><i data-lucide="folder-down"></i> Download all textures</button>
      </div>
      <div data-tool-pane="textures">${_dyeOffHtml(m)}</div>`;
  }
  h += materialReplacementHtml(m, expanded);
  const textures = _matTexturesHtml(m, expanded);
  if (direct) h += textures;
  if (matActiveColorIndex >= 0) {
    h += `<details class="editor-disclosure" data-tool-pane="regions colours find" data-mat-group="Palette"
        ${expanded.get('Palette') ? 'open' : ''}>
      <summary>Project palette</summary><div id="mat-project-palette"></div>
    </details>
    <details class="editor-disclosure" data-tool-pane="regions colours find" data-mat-group="Notation"
        ${expanded.get('Notation') ? 'open' : ''}>
      <summary>Colour format</summary>${colorModeSeg()}
    </details>`;
  }
  h += matColourGroupsHtml(m.colors, expanded, direct);
  const visibleScalar = s => !direct || !(dyeRegion.test(s.name) || s.name === "UseDyeingGBChannel");
  const scalarCount = m.scalars.filter(visibleScalar).length;
  if (scalarCount) {
    const open = expanded.get("Scalars") ?? (matActiveColorIndex < 0);
    h += `<details class="mat-parameter-group" data-mat-group="Scalars" ${open ? "open" : ""}><summary>Scalar parameters<span>${scalarCount}</span></summary>`;
    m.scalars.forEach((s, i) => {
      if (!visibleScalar(s)) return;
      const escaped = _matEscape(s.name);
      h += `<div class="mat-parameter" id="matscalar${i}" data-param-name="${escaped.toLowerCase()}"><div class="mat-row">
        <label for="msn${i}" title="${escaped}">${escaped}<span class="mat-changed"></span></label>
        <input type="range" id="msr${i}" min="${Math.min(0, s.orig)}" max="${s.max}" step="${s.max / 1000}" value="${s.value}" oninput="matScalar(${i},this.value,1)">
        <input class="mat-num wide" id="msn${i}" type="number" step="any" value="${s.value}" oninput="matScalar(${i},this.value,0)">
      </div>${_matComparison("scalars", i)}</div>`;
    });
    h += `</details>`;
  }
  if (!direct) h += textures;
  // Appended, not assigned: a dyeing material with no exposed Region params still has a preview and
  // a dye-off toggle above, and replacing the body would throw both away along with the only
  // controls that material has.
  if (!m.colors.length && !m.scalars.length)
    h += `<div class="mat-empty" data-tool-pane="file">This material exposes no editable colour or scalar parameters.</div>`;
  body.innerHTML = h;
  window.AtelierMaterialNavigation.mount(m, direct, enteringDirect);
  const maskName = typeof m.dyeMask === "string" && m.dyeMask ? body.querySelector("[data-dye-mask-name]") : null;
  if (maskName) maskName.textContent = m.dyeMask.split("/").pop();
  lucide.createIcons({ nodes: [body] });
  window.AtelierPolish?.swatchesAfter(previousSwatches, m.colors);
  m.colors.forEach((c, i) => {
    for (const [prefix, name] of [["matsw", "Colour"], ["mir", "Intensity"], ["min", "Intensity"], ["matalpha", "Alpha"]])
      document.getElementById(prefix + i)?.setAttribute("aria-label", `${c.name}: ${name}`);
  });
  m.scalars.forEach((s, i) => document.getElementById("msr" + i)?.setAttribute("aria-label", s.name));
  const reset = document.getElementById("mat-reset");
  reset.textContent = "Restore game defaults";
  reset.title = "Replace the project's saved material with original game values";
  _matRefreshDirty();
  _syncMatActiveColorHighlight();
  window.AtelierProjectPalette?.mount(document.getElementById("mat-project-palette"), {
    onPick: hex => {
      if (!matEditor?.colors?.length) return;
      const idx = Math.min(Math.max(0, matActiveColorIndex), matEditor.colors.length - 1);
      const sw = document.getElementById("matsw" + idx);
      if (sw) sw.value = hex;
      matColor(idx, hex, "");
    },
    getCurrentHex: () => {
      const c = matEditor?.colors?.[Math.min(Math.max(0, matActiveColorIndex), (matEditor?.colors?.length || 1) - 1)];
      return c ? _rgbHex(c.rgba[0], c.rgba[1], c.rgba[2], c.inten) : "";
    },
    getTargetLabel: () => {
      const c = matEditor?.colors?.[Math.min(Math.max(0, matActiveColorIndex), (matEditor?.colors?.length || 1) - 1)];
      return c?.name || "";
    },
    getArtworkPath: () => matEditor?.game_rel || "",
  });
  applyMatFilter();
  if (toggleFocused) {
    const toggle = document.getElementById("mat-dye-off");
    if (toggle?.getClientRects().length) toggle.focus();
    else body.parentElement.querySelector('.viewer-rail [aria-expanded=true]')?.focus();
  }
  if (enteringDirect && textures) body.querySelector(".opt-row")?.scrollIntoView({block: "start"});
}

function bodyMaterialBusy(busy) {
  document.querySelectorAll("#mat-replacement input, #mat-replacement button, #mat-replacement select")
    .forEach(el => { el.disabled = busy; });
}

function materialReplacementHtml(m, expanded) {
  return `<details id="mat-replacement" class="mat-parameter-group" data-mat-group="Replacement" ${expanded.get("Replacement") ? "open" : ""}>
    <summary>Replace material<span>${m.materialSource ? "Using another material" : m.materialParent ? "Custom parent" : "Game material"}</span><span class="mat-immediate-tag">Saves immediately</span></summary>
    <div class="mat-replacement-body">
      <p>${m.materialSource ? `Source: <code>${_matEscape(m.materialSource)}</code>` : m.materialParent ? "This asset keeps its own material with a different parent." : "This asset uses its original game material."}</p>
      ${m.materialParent ? `<p>Parent override: <code>${_matEscape(m.materialParent)}</code></p>` : ""}
      <p>Use a material from any character, including its parent and shader settings. A compatible base-colour slot keeps the original material’s <code>_D</code> texture if it’s in this project. Select both assets in the Mod tray to export your edited texture with the material.</p>
      <label for="mat-source-search">Find a material by character, skin, name or path</label>
      <div class="mat-source-search"><input id="mat-source-search" type="search" placeholder="e.g. galaxy, 1031, MI_Body" oninput="matSearchSources(this.value)">
        <button type="button" class="btn" onclick="matSearchSources(document.getElementById('mat-source-search').value, true)">Search</button></div>
      <p id="mat-source-status" role="status" aria-live="polite"></p>
      <select id="mat-source-results" size="5" aria-label="Matching materials" hidden onchange="matChooseSource(this.value)"></select>
      <label for="mat-source-path">Source material path</label>
      <input id="mat-source-path" type="text" placeholder="Characters/…/Materials/MI_…" value="${_matEscape(m.sourceDraft || m.materialSource || "")}" oninput="matEditor.sourceDraft=this.value">
      <p>UVs, vertex colours and character-specific shader inputs can affect the result. Animated game shaders are not fully represented in the 3D preview.</p>
      <button type="button" id="mat-use-source" class="btn" onclick="replaceMaterialFromSource()">Use this material</button>
    </div></details>`;
}

let _matSourceTimer = null, _matSourceRevision = 0;
async function matSearchSources(query, immediate = false) {
  clearTimeout(_matSourceTimer);
  const revision = ++_matSourceRevision, editor = matEditor, project = _activeProjectName;
  const current = () => matEditor === editor && project === _activeProjectName && revision === _matSourceRevision;
  const status = document.getElementById("mat-source-status"), results = document.getElementById("mat-source-results");
  if (!status || !results) return;
  results.hidden = true;
  if (query.trim().length < 2) { status.textContent = "Enter at least two characters."; return; }
  const search = async () => {
    if (!current()) return;
    status.textContent = "Finding materials…";
    try {
      const res = await api(`/api/material_sources?q=${encodeURIComponent(query)}`, { project });
      if (!current() || !status.isConnected) return;
      if (!res.ok) throw new Error(res.error || "Search failed");
      results.replaceChildren(...(res.materials || []).filter(path => path !== editor.game_rel)
        .map(path => new Option(res.labels?.[path] ? `${res.labels[path]} — ${path}` : path, path)));
      results.selectedIndex = -1;
      results.hidden = !results.options.length;
      status.textContent = `${results.options.length} matching materials${res.more ? " shown. Refine your search for more." : "."}`;
    } catch (error) { if (current() && status.isConnected) status.textContent = error.message; }
  };
  if (immediate) await search();
  else _matSourceTimer = setTimeout(search, 250);
}

function matChooseSource(path) {
  if (!matEditor) return;
  matEditor.sourceDraft = path;
  document.getElementById("mat-source-path").value = path;
}

async function replaceMaterialFromSource() {
  if (!matEditor || _materialSaving.has(matEditor)) return;
  const editor = matEditor, project = _activeProjectName;
  const source = document.getElementById("mat-source-path").value.trim();
  const status = document.getElementById("mat-status");
  if (!source) { status.textContent = "Choose or paste a source material path."; return; }
  const customSlots = Object.keys(editor.custom || {}).sort();
  const consequences = [
    `Replace ${editor.game_rel} with ${source}?`,
    "This saves immediately and replaces the target’s parameters. The original diffuse link is kept when its edited _D texture is in this project and the source provides a compatible base-colour slot.",
  ];
  if (customSlots.length) consequences.push(`Clears custom images from these slots: ${customSlots.join(', ')}.`);
  if (materialDirtyCount()) consequences.push("Unsaved parameter changes will be discarded.");
  if (!(await confirmMaterialAction(editor, consequences.join(' '), 'Replace material?', 'Replace'))) return;
  if (matEditor !== editor || project !== _activeProjectName || _materialSaving.has(editor)) return;
  const current = () => matEditor === editor && project === _activeProjectName;
  _materialSaving.add(editor); _matRefreshDirty();
  document.getElementById("mat-body").inert = true;
  status.textContent = "Replacing material…";
  const stopWorking = editorWorking('material-overlay', current);
  try {
    const res = await api("/api/material_replace", { project, method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_rel: editor.game_rel, source_game_rel: source, edit_revision: editor.editRevision }) });
    if (!res.ok) throw new Error(res.error || "Replacement failed");
    window.AtelierMaterialBall?.invalidate(project);
    if (project === _activeProjectName) {
      refreshSavedMaterial(editor);
      _refreshEditedSwatches(editor.game_rel, (res.colors || []).map(c => c.rgba));
    }
    if (!current()) { toast(`${project}: Replaced ${editor.name}`, "success"); return; }
    const revision = ++_materialOpenRevision;
    editor.editRevision = res.edit_revision;
    editor.colors = _seedColors(res.colors, res.inten); editor.scalars = _seedScalars(res.scalars);
    editor.textures = res.textures || {}; editor.textureClasses = res.texture_classes || {};
    editor.custom = res.custom_textures || {}; editor.materialSource = res.material_source || "";
    editor.materialParent = res.material_parent || "";
    editor.sourceDraft = editor.materialSource; editor.compareMode = "saved";
    editor.dyeable = false; editor.dyeOff = false; editor.dyeMask = "";
    _matRemember(editor);
    window.AtelierMaterialPair.changed(editor, 'The material was replaced. Check its Lobby link again.');
    renderMatEditor();
    document.getElementById("mat-status").textContent = "Replacement saved. Export this material to apply it in game.";
    loadMaterialDye({ game_rel: editor.game_rel }, () => current() && revision === _materialOpenRevision, project);
  } catch (error) { if (current()) status.textContent = "Error: " + error.message; }
  finally {
    stopWorking();
    _materialSaving.delete(editor);
    if (current()) { document.getElementById("mat-body").inert = false; _matRefreshDirty(); }
  }
}

// Writes one colour row's inputs back from state. `except` is the id of the element the user is
// typing into — rewriting that one under the cursor eats half-typed values ("1." -> "1").
function _matSyncRow(i, except) {
  window.AtelierProjectPalette?.syncSelection?.();
  const c = matEditor.colors[i], n = Math.max(c.inten, 1e-6);
  const hex = _rgbHex(c.rgba[0], c.rgba[1], c.rgba[2], c.inten);
  const set = (id, val) => { const el = document.getElementById(id); if (el && id !== except) el.value = val; };
  set("mathx" + i, fmtColor01(c.rgba[0] / n, c.rgba[1] / n, c.rgba[2] / n));
  set("matsw" + i, hex);
  set("mir" + i, Math.min(c.inten, 10));
  set("min" + i, +c.inten.toFixed(3));
  const row = document.getElementById("matrow" + i);
  row?.style.setProperty("--mat-card-hex", hex.toUpperCase());
  const t = document.getElementById("mathx" + i);
  if (t) {
    t.classList.remove("bad");
    t.removeAttribute("aria-invalid");
    const status = document.getElementById("mat-status");
    if (status.textContent === matColourError && !document.querySelector("#mat-body .mat-hex.bad"))
      status.textContent = "";
  }
  _matUpdateWell(i);
  _matRefreshDirty();
  if (matEditor?.changedOnly) applyMatFilter();
  window.AtelierPolish?.swatchesAfter(null, matEditor.colors);
}

function matColor(i, hex, historyKey = "color:" + i) {
  _setMatActiveColor(i);
  const c = matEditor.colors[i], n = Math.max(c.inten, 1e-6);
  c.rgba[0] = parseInt(hex.substr(1, 2), 16) / 255 * n;
  c.rgba[1] = parseInt(hex.substr(3, 2), 16) / 255 * n;
  c.rgba[2] = parseInt(hex.substr(5, 2), 16) / 255 * n;
  _matSyncRow(i, "matsw" + i);
  _matHistoryRecord(historyKey);
  dyeRefresh();
}

const matColourError = "Enter a hex colour or three RGB values before saving.";
function matColorText(i, el, typing = false) {
  // Ctrl+S can retire the editor before the focused input fires change.
  // Ignore a late commit from a closed panel or a previous row.
  if (!matEditor?.colors?.[i] || el.isConnected === false) return;
  _setMatActiveColor(i);
  const rgb = parseColor01(el.value);
  if (!rgb) {
    if (!typing) {
      el.classList.add("bad");
      el.setAttribute("aria-invalid", "true");
      document.getElementById("mat-status").textContent = matColourError;
    }
    return;
  }
  const c = matEditor.colors[i], n = Math.max(c.inten, 1e-6);
  c.rgba[0] = rgb[0] * n; c.rgba[1] = rgb[1] * n; c.rgba[2] = rgb[2] * n;
  // Keep the user's caret and notation until the edit is committed.
  if (!typing) el.value = fmtColor01(...rgb);
  _matSyncRow(i, el.id);
  _matHistoryRecord("colour-text:" + i);
  if (!typing) _matHistory?.endStep();
  dyeRefresh();
}
function matInten(i, v, fromRange) {
  _setMatActiveColor(i);
  const c = matEditor.colors[i], o = Math.max(c.inten, 1e-6), nv = parseFloat(v) || 0;
  c.rgba[0] = c.rgba[0] / o * nv; c.rgba[1] = c.rgba[1] / o * nv; c.rgba[2] = c.rgba[2] / o * nv; c.inten = nv;
  _matSyncRow(i, (fromRange ? "mir" : "min") + i);
  _matHistoryRecord("inten:" + i);
  dyeRefresh();
}
function matAlpha(i, v) { _setMatActiveColor(i); matEditor.colors[i].rgba[3] = parseFloat(v) || 0; _matUpdateWell(i); _matRefreshDirty(); _matHistoryRecord("alpha:" + i); if (matEditor?.changedOnly) applyMatFilter(); dyeRefresh(); }
function matScalar(i, v, fromRange) {
  matEditor.scalars[i].value = parseFloat(v) || 0;
  const other = document.getElementById((fromRange ? "msn" : "msr") + i); if (other) other.value = v;
  _matRefreshDirty();
  _matHistoryRecord("scalar:" + i);
  if (matEditor?.changedOnly) applyMatFilter();
}

// The editor must not show a split it cannot guarantee. If the server could not store it (an old
// build, or a project whose .atelier/ is not writable) the intensities fold into the colours on the
// next open and the numbers read brighter — say so now rather than let it look like a corruption.
function _warnIntenLost(res, sent) {
  const n = Object.keys(sent || {}).length;
  if (n && res.inten_saved !== true)     // !== true, so an old server that never sends it warns too
    toast(`Colour intensities could not be saved for this project — ${n} colour${n === 1 ? "" : "s"} ` +
          `will reopen with the intensity folded in (same colour in game, different numbers).`, "error");
}

const _materialSaving = new WeakSet();
function materialSaveSnapshot(editor) {
  const colors = {}, scalars = {};
  editor.colors.forEach(c => { colors[c.name] = [c.rgba[0], c.rgba[1], c.rgba[2], c.rgba[3]]; });
  editor.scalars.forEach(s => { scalars[s.name] = s.value; });
  const inten = _intenMap(editor.colors, c => c.name, c => _derivedInten(c.rgba));
  const snapshot = { game_rel: editor.game_rel, colors, scalars, inten };
  if (editor.lobbyMaterial) snapshot.sync_lobby = document.getElementById("mat-sync-lobby").checked;
  return snapshot;
}

async function saveMaterial() {
  if (!matEditor || _materialSaving.has(matEditor)) return;
  // Ctrl+S can arrive before change or blur. Never save the last valid
  // preview while the field shows an incomplete colour.
  const invalid = [...document.querySelectorAll("#mat-body .mat-hex")].find(el => !parseColor01(el.value));
  if (invalid) {
    if (!invalid.getClientRects().length) {
      document.getElementById("mat-param-search").value = "";
      matSetFilter("");
      if (matEditor.changedOnly) matToggleChangedOnly();
      const group = invalid.closest("details");
      if (group) group.open = true;
    }
    window.AtelierMaterialNavigation.reveal(invalid);
    invalid.focus();
    matColorText(Number(invalid.closest("[data-color-index]").dataset.colorIndex), invalid);
    return;
  }
  if (matEditor.previewOnly && !materialDirtyCount()) return;
  if (!window.AtelierMaterialPair.ready(matEditor)) {
    if (!materialDirtyCount()) return;
    document.getElementById('mat-status').textContent = 'Check Lobby or choose which file to edit.';
    document.querySelector('#mat-pair-review button:not([hidden]):enabled')?.focus();
    return;
  }
  const editor = matEditor, project = _activeProjectName, name = editor.name;
  const hadChanges = materialDirtyCount() > 0;
  const submitted = materialSaveSnapshot(editor);
  if (editor.hairSwap) {
    _materialSaving.add(editor);
    let approved = false;
    try {
      const {confirmHairEdit} = await import('/static/viewport-hair.js');
      if (editor !== matEditor || project !== _activeProjectName) return;
      approved = await confirmHairEdit([submitted.game_rel]);
    } catch (_) {
      if (editor === matEditor) toast('Could not review the shared hair material. Try saving again.', 'error');
    } finally {
      _materialSaving.delete(editor);
      if (editor === matEditor) _matRefreshDirty();
    }
    if (!approved || editor !== matEditor || project !== _activeProjectName) return;
    if (!window.AtelierMaterialPair.ready(editor) ||
        JSON.stringify(materialSaveSnapshot(editor)) !== JSON.stringify(submitted)) {
      document.getElementById('mat-status').textContent = 'The material changed. Review your edits and save again.';
      return;
    }
  }
  const hadStill = window.AtelierMaterialBall?.cached(submitted.game_rel, project)?.hasColourId === false;
  _matHistory?.endStep();
  const body = JSON.stringify(submitted);
  // Keep preview rounding out of unchanged fields in both forms. The opaque
  // approval belongs only to this submission, never to the editor history.
  const payload = JSON.stringify({...submitted, edit_revision:editor.editRevision, ...window.AtelierMaterialPair.draft(editor),
    ...window.AtelierMaterialPair.approval(editor)});
  const isCurrent = () => matEditor === editor && project === _activeProjectName;
  const notify = (msg, state, duration) => toastMaterialSave(
    project === _activeProjectName ? msg : `${project}: ${msg}`, state, duration);
  _materialSaving.add(editor);
  _matRefreshDirty();
  document.getElementById("mat-status").textContent = "Saving…";
  const stopWorking = editorWorking('material-overlay', isCurrent);
  let res;
  try {
    res = await api("/api/material_save", {
      project,
      method: "POST", headers: { "Content-Type": "application/json" },
      body: payload,
    });
  } catch (e) { res = { ok: false, error: e.message }; }
  try {
    if (res?.ok) {
      const newerEdits = isCurrent() && JSON.stringify(materialSaveSnapshot(editor)) !== body;
      const n = Object.keys(submitted.inten).length;
      const intenLost = res.inten_saved === false || (n > 0 && res.inten_saved !== true);
      stopWorking();
      const status = "Submitted changes saved; newer edits remain unsaved.";
      let message = newerEdits ? `${name}: ${status}` : `Saved: ${name}`;
      if (res.lobby_saved) message += "\nAlso saved to Lobby · " + res.lobby_saved.split('/').pop();
      else if (res.lobby_unchanged) message += "\nLobby already matched.";
      else if (submitted.sync_lobby === false) message += "\nSaved only the selected material file.";
      if (res.lobby_skipped) message += "\nLobby has no match for " + res.lobby_skipped + (res.lobby_skipped === 1 ? " change." : " changes.");
      if (res.keep_lobby_intensity != null) message += "\nKept the saved Lobby intensity of " + res.keep_lobby_intensity + ".";
      if (res.lobby_inten_saved === false) message += "\nLobby colours saved, but their intensity settings could not be stored.";
      if (intenLost) message += "\nThe colour values were saved. Their intensity settings could not be updated.";
      if (res.partial && submitted.sync_lobby && !res.undo_id) message += "\nUndo is unavailable. Review both files.";
      if (res.warning) message += "\n" + res.warning;
      const warning = res.partial || intenLost || newerEdits || res.lobby_skipped || res.lobby_inten_saved === false;
      const closeRevision = _materialOpenRevision + 1;
      let receipt, trayUpdate;
      if (hadChanges && isCurrent() && !warning) {
        try {
          receipt = window.AtelierMaterialSaveFeedback?.beginSphereReceipt(project, submitted.game_rel,
            document.getElementById('mat-stage'), () => _materialOpenRevision === closeRevision &&
              !document.getElementById('material-overlay').classList.contains('active'));
        } catch (_) { /* A missing preview must not affect saving. */ }
      }
      const duration = res.undo_id ? 15000 : warning ? 8000 : 3200;
      const notice = receipt ? toast(message, "success", duration)
        : notify(message, warning ? "warning" : "success", duration);
      if (res.undo_id && !newerEdits && project === _activeProjectName)
        window.AtelierMaterialPair.offerUndo(notice, project, res.undo_id);
      if (project === _activeProjectName) {
        trayUpdate = refreshSavedMaterial(editor, res.lobby_saved, {
          quietTrayPath:receipt ? submitted.game_rel : undefined,
          savedPath:!receipt && hadChanges && !warning ? submitted.game_rel : undefined,
        });
        _refreshEditedSwatches(submitted.game_rel, Object.values(submitted.colors));
        if (res.lobby_swatches?.length) _refreshEditedSwatches(res.lobby_saved, res.lobby_swatches.map(c => c.rgba));
      }
      if (isCurrent()) {
        editor.editRevision = res.edit_revision;
        const refs = _materialReferences.get(editor);
        if (refs) refs.saved = {
          colors: _seedColors(Object.entries(submitted.colors).map(([name, rgba]) => ({ name, rgba })), intenLost ? res.inten : submitted.inten),
          scalars: _seedScalars(Object.entries(submitted.scalars).map(([name, value]) => ({ name, value })))
        };
        if (newerEdits) {
          window.AtelierMaterialPair.changed(editor, 'The saved values changed. Check your new draft.');
          document.getElementById("mat-status").textContent = status;
        }
        else {
          closeMaterialEditor(true, receipt);
          if (receipt) Promise.resolve(trayUpdate).then(refreshed => {
            if (refreshed) receipt();
            else receipt.dispose();
          }).catch(() => receipt.dispose());
        }
      }
      // Dispose the retiring renderer before notifying the remaining live
      // previews. Refreshing the old hero here would overwrite the saved frame.
      const ball = window.AtelierMaterialBall;
      ball?.invalidate(project);
      // Refill just the preview the user already opened, from its saved
      // revision. Browsing cards alone must never start the renderer.
      if (hadStill && hadChanges && !warning && project === _activeProjectName) {
        ball.open(submitted.game_rel, project, {afterFlight:receipt?.finished}).then(result => {
          if (result?.ok) refreshLibraryMaterialStills(submitted.game_rel, project);
        }).catch(() => {}); // Superseded edits leave the ordinary swatches in place.
      }
    } else {
      stopWorking('error');
      const message = "Error: " + (res?.error || "save failed");
      if (isCurrent() && submitted.sync_lobby)
        window.AtelierMaterialPair.changed(editor, res?.error || 'Check Lobby again before saving.');
      if (isCurrent()) document.getElementById("mat-status").textContent = message;
      notify(`${name} — ${message}`, "error", 6000);
    }
  } finally { stopWorking(); _materialSaving.delete(editor); if (isCurrent()) { renderMatEditor(); dyeRefresh(0); } }
}

async function resetMaterial() {
  if (!matEditor || _materialSaving.has(matEditor)) return;
  const editor = matEditor, project = _activeProjectName;
  const ownTextures = Object.keys(matEditor.custom || {}).length;
  if (!(await confirmMaterialAction(editor, "Restore this material's original game values? This replaces the project's saved material parameters and discards the current draft."
               + (ownTextures ? ` Your ${ownTextures === 1 ? "image is" : "images are"} also removed from its texture slots.` : ""), 'Restore game values?', 'Restore'))) return;
  if (matEditor !== editor || project !== _activeProjectName || _materialSaving.has(editor)) return;
  const structural = !!(editor.materialSource || editor.materialParent);
  const submitted = JSON.stringify(materialSaveSnapshot(editor));
  const current = () => matEditor === editor && project === _activeProjectName;
  _materialSaving.add(editor); _matRefreshDirty();
  if (structural) document.getElementById("mat-body").inert = true;
  document.getElementById("mat-status").textContent = "Resetting…";
  const stopWorking = editorWorking('material-overlay', current);
  try {
    const res = await api("/api/material_reset", {
      project,
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_rel: editor.game_rel, edit_revision: editor.editRevision }),
    });
    if (res.ok) window.AtelierMaterialBall?.invalidate(project);
    if (!current()) return;
    if (res.ok) {
      const newer = !structural && JSON.stringify(materialSaveSnapshot(editor)) !== submitted;
      editor.editRevision = res.edit_revision;
      if (!newer) { editor.colors = _seedColors(res.colors, res.inten); editor.scalars = _seedScalars(res.scalars); }
      const original = { colors: _seedColors(res.colors, res.inten), scalars: _seedScalars(res.scalars) };
      _materialReferences.set(editor, { saved: original, original });
      _matHistory?.reset(original);
      if (newer) _matHistoryRecord();
      editor.custom = res.custom_textures || {};
      editor.materialSource = "";
      editor.materialParent = "";
      editor.dyeable = false; editor.dyeOff = false; editor.dyeMask = "";
      window.AtelierMaterialPair.changed(editor, 'The original values are back. Check the Lobby material again.');
      if (res.textures) { editor.textures = res.textures; editor.textureClasses = res.texture_classes || {}; }
      renderMatEditor();
      dyeRefresh(0); refreshSavedMaterial(editor);
      _refreshEditedSwatches(editor.game_rel, (res.colors || []).map(c => c.rgba));
      document.getElementById("mat-status").textContent = newer ? "Game defaults restored; newer edits remain unsaved." : "Restored original game values.";
      toast(`Reset: ${matEditor.name}`, "info");
      const revision = ++_materialOpenRevision;
      loadMaterialDye({ game_rel: editor.game_rel }, () => current() && revision === _materialOpenRevision, project);
    } else { document.getElementById("mat-status").textContent = "Error: " + (res.error || "reset failed"); }
  } catch (e) { if (current()) document.getElementById("mat-status").textContent = "Error: " + e.message; }
  finally {
    stopWorking();
    _materialSaving.delete(editor);
    if (current()) { document.getElementById("mat-body").inert = false; _matRefreshDirty(); }
  }
}

async function closeMaterialEditor(force = false, receipt = null) {
  if (force !== true && materialDirtyCount() && !(await _discardUnsaved(true, 'material edits',
    document.querySelector('#material-overlay .mat-modal')))) return false;
  _requestedEdit = null;
  window.AtelierMaterialPair.close();
  ++_materialOpenRevision; ++_dyePreviewRevision; clearTimeout(_dyeTimer);
  const img = document.getElementById("dye-prev");
  if (img?.dataset.url) URL.revokeObjectURL(img.dataset.url);
  const overlay = document.getElementById('material-overlay');
  const stage = document.getElementById('mat-stage'), revision = _materialOpenRevision;
  const held = receipt?.retire?.(() => {
    if (revision !== _materialOpenRevision) return;
    _decorateMaterialHead('');
    window.AtelierMaterialBallUI?.clearHero(stage);
  });
  if (held) {
    // The inert panel remains visible through the edge of the fold. Keep its
    // status truthful without rebuilding the form or changing its scroll.
    document.getElementById('mat-status').textContent = 'Saved';
    document.getElementById('mat-save').textContent = 'Saved';
    const badge = document.getElementById('mat-dirty');
    if (badge) {
      badge.textContent = 'All changes saved';
      badge.dataset.dirty = 'false';
    }
    const caption = stage.querySelector('.material-ball-caption');
    if (caption) caption.textContent = 'Saved preview';
  } else _decorateMaterialHead('');
  window.AtelierMaterialBallUI?.clearHero(stage, held);
  if (window.AtelierContinuity) window.AtelierContinuity.closeEditor(overlay);
  else overlay.classList.remove('active');
  matEditor = null;
  _syncBulkEditorAction();
  return true;
}

// The curve, VFX, level and text editors share the material editor's rule: closing never silently
// drops a draft. Editors without per-field dirty flags compare their edits with the state last
// loaded, saved or reset.
const _editSnapshot = state => JSON.stringify(state);
const _vfxSnapshot = v => _editSnapshot({ groups: v.groups.map(g => ({export_indices:g.export_indices,
  stops:g.stops, channels:g.channels, sample_count:g.sample_count, inten:g.inten, restore_original:!!g.restore_original})),
  scalars: v.scalars, vectors: v.vectors });
async function _discardUnsaved(dirty, what, owner = null) {
  return !dirty || await _confirmAction('Saved edits stay in the Mod tray.',
    `Discard unsaved ${what}?`, 'Discard', 'danger', owner);
}
function _curveDirty() { return !!curveEditor && _curveChangedChannels(curveEditor).length > 0; }
function _vfxDirty() { return !!vfxEditor && _vfxSnapshot(vfxEditor) !== vfxEditor.baseline; }
function _otherEditorsDirty() {
  const open = id => document.getElementById(id)?.classList.contains("active");
  return (open("curve-overlay") && _curveDirty()) || (open("vfx-overlay") && _vfxDirty());
}

window.addEventListener("beforeunload", event => {
  if (materialDirtyCount() || (matEditor && _materialSaving.has(matEditor))) {
    event.preventDefault(); event.returnValue = "Material parameters have unsaved changes.";
  }
});
window.addEventListener("keydown", event => {
  if (event.defaultPrevented || !document.getElementById("material-overlay").classList.contains("active")) return;
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
    event.preventDefault(); event.stopPropagation(); saveMaterial();
  } else if (event.key === "Escape") {
    const ov = document.getElementById("material-overlay");
    if (CSS.supports("selector(select:open)") && ov.querySelector("select:open")) return;
    event.preventDefault(); event.stopPropagation(); closeMaterialEditor();
  }
});

document.getElementById("mat-save").addEventListener("click", saveMaterial);
document.getElementById("mat-reset").addEventListener("click", resetMaterial);
document.getElementById("mat-close").addEventListener("click", closeMaterialEditor);
document.getElementById("material-overlay").addEventListener("click", e => {
  if (e.target.id === "material-overlay") closeMaterialEditor();
});

// Curve, VFX & MPC editors live in gui/curve-vfx-editors.js.

// ── import all ────────────────────────────────────────────────────────────────
function _shownTextures() {
  const q = _libraryQuery().toLowerCase();
  const paths = new Set(AtelierLibraryTools.filter(allItems.map(_makeCard), q)
    .filter(i => i.type === 'asset' && i.file_type === 'texture').map(i => i.game_rel));
  return allItems.filter(i => i.type === 'asset' && i.file_type === 'texture' && paths.has(i.game_rel));
}

document.getElementById("import-all-btn").addEventListener("click", () => {
  const shown   = _shownTextures();
  const pending = shown.filter(i => !i.imported);
  const q       = _libraryQuery();
  if (!pending.length) { toast(q ? "All shown textures already edited" : "All textures already edited", "success"); return; }
  const sid = skinIdFromPath(nav.path);
  pendingImportAll = pending;
  document.getElementById("confirm-all-msg").textContent =
    `Extract and decode ${pending.length} texture${pending.length !== 1 ? "s" : ""}`
    + (pending.length < shown.length ? ` (${shown.length - pending.length} already edited)` : "")
    + (q ? ` matching "${q}"` : "")
    + (sid ? ` from "${sid}"` : "") + "?";
  document.getElementById("confirm-all-overlay").classList.add("active");
});

function _closeConfirmAll() {
  document.getElementById("confirm-all-overlay").classList.remove("active");
}
document.getElementById("confirm-all-cancel").addEventListener("click", _closeConfirmAll);
document.getElementById("confirm-all-overlay").addEventListener("click", e => {
  if (e.target.id === "confirm-all-overlay") _closeConfirmAll();
});
document.getElementById("confirm-all-overlay").addEventListener("keydown", e => {
  if (e.defaultPrevented || e.key !== "Escape") return;
  e.preventDefault(); e.stopPropagation(); _closeConfirmAll();
});

document.getElementById("confirm-all-ok").addEventListener("click", async () => {
  document.getElementById("confirm-all-overlay").classList.remove("active");
  const textures = pendingImportAll || [];
  pendingImportAll = null;
  if (!textures.length || importing) return;

  const sid   = skinIdFromPath(nav.path);
  const items = textures.map(t => ({
    skin_id:  sid,
    rel_path: t.rel_path,
    game_rel: t.game_rel,
    name:     t.name || t.label,
  }));

  const run = { id: crypto.randomUUID(), project: _activeProjectName };
  importing = run;
  window.AtelierPolish?.importStart(items);
  showProgress(0, items.length);
  document.getElementById("prog-overlay").classList.add("active");
  window.AtelierImportDialog?.begin(items);

  const res = await (window.AtelierJobs?.run || api)("/api/import_all", {
    project: run.project,
    onUpdate(job) {
      if (importing !== run || job.project !== run.project || job.kind !== 'import') return;
      if (run.jobId && run.jobId !== job.id) return;
      run.jobId = job.id;
      window.AtelierImportDialog?.identify?.(job);
    },
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ items, import_id: run.id }),
  }).catch(error => ({ok: false, error: error.message}));
  if (importing !== run) return;
  if (res.done) {
    handleSSE(res);
  } else if (!res.ok) {
    window.AtelierImportDialog?.abandon();
    document.getElementById("prog-overlay").classList.remove("active");
    importing = null;
    toast(`Edit failed: ${res.error}`, "warning");
  }
});

function showProgress(current, total) {
  const label = `Preparing ${current} / ${total} assets for editing…`;
  if (window.AtelierPolish) window.AtelierPolish.count(document.getElementById('prog-counter'), label);
  else document.getElementById('prog-counter').textContent = label;
}

// ── prevent accidental close during import ────────────────────────────────────
window.addEventListener("beforeunload", e => {
  if (importing && !window.AtelierJobs) {
    e.preventDefault();
    e.returnValue = "An edit is in progress. Closing may leave assets incomplete.";
    return e.returnValue;
  }
});

document.getElementById('import-hide').addEventListener('click', () => {
  document.getElementById('prog-overlay').classList.remove('active');
});
document.getElementById('import-cancel').addEventListener('click', async () => {
  try {
    const result = await window.AtelierJobs.cancelCurrent('import', importing?.project, importing?.jobId || null);
    if (!result.ok) toast(result.error, 'warning');
  } catch (error) { toast(error.message, 'warning'); }
});

let _bulkEditorKind = null, _bulkEditorSavedState = null;
function _bulkEditorState() {
  return JSON.stringify(_bulkEditorKind === 'material' ? matEditor && materialSaveSnapshot(matEditor) : _bulkEditorKind === 'curve' ? curveEditor?.channels
    : vfxEditor && [vfxEditor.groups, vfxEditor.scalars, vfxEditor.vectors]);
}
function _syncBulkEditorAction(kind = null) {
  const button = document.getElementById('bulk-edit-open');
  const compatible = kind === 'material' ? !!matEditor : kind === 'curve' ? !!curveEditor : kind === 'vfx' && vfxEditor &&
    (vfxEditor.groups.length || vfxEditor.scalars.length || vfxEditor.vectors.length);
  _bulkEditorKind = compatible && document.getElementById(kind+'-overlay').classList.contains('active') ? kind : null;
  button.hidden = !_bulkEditorKind;
  if (_bulkEditorKind) {
    button.textContent = kind === 'material' ? 'Bulk materials' : 'Bulk VFX / curves';
    document.getElementById((kind === 'material' ? 'mat' : kind)+'-reset').before(button);
    _bulkEditorSavedState = _bulkEditorState();
  }
}
function _bulkEditsReady() {
  if (materialDirtyCount() || matEditor && _materialSaving.has(matEditor) || _otherEditorsDirty() || window.AtelierViewport?.hasPendingEdits?.()) {
    toast('Save or discard unsaved changes before bulk editing.', 'warning'); return false;
  }
  return true;
}
function _bulkTypeSelection(...types) {
  const eligible = item => types.includes(item.file_type) && item.game_rel;
  return {edited: Object.values(sidebarData).filter(item => item.selected && eligible(item)),
    folder: AtelierLibraryTools.filter(allItems.map(_makeCard), _libraryQuery().toLowerCase()).filter(eligible)};
}
function _openWidgetBatch(widget = null) {
  if (!_bulkEditsReady()) return;
  const selection = _bulkTypeSelection('widget');
  if (widget) selection.current = [widget];
  window.AtelierBulkEdit.open(selection, _activeProjectName, {kind:'widget', source:widget ? 'current' : 'folder'});
}
document.getElementById('bulk-material-open').addEventListener('click', () => {
  if (!_bulkEditsReady() || _gridStatus !== 'ready') return;
  window.AtelierBulkEdit.open(_bulkTypeSelection('material'), _activeProjectName, {kind:'material', source:'folder'});
});
document.getElementById('bulk-widget-open').addEventListener('click', () => {
  if (_gridStatus === 'ready') _openWidgetBatch();
});
document.getElementById('bulk-edit-open').addEventListener('click', () => {
  if (!_bulkEditorKind || !_bulkEditsReady()) return;
  if (_bulkEditorKind === 'curve' && _bulkEditorState() !== _bulkEditorSavedState) {
    toast('Save or reset this file’s changes before bulk editing.', 'warning'); return;
  }
  if (_bulkEditorKind === 'material') {
    const selection = _bulkTypeSelection('material');
    if (!selection.edited.some(item => item.game_rel === matEditor.game_rel))
      selection.edited.unshift({name:matEditor.name, game_rel:matEditor.game_rel, file_type:'material'});
    window.AtelierBulkEdit.open(selection, _activeProjectName, {kind:'material', includesOpen:true}); return;
  }
  const selection = _bulkTypeSelection('curve', 'vfx');
  const current = _bulkEditorKind === 'curve' ? curveEditor : vfxEditor;
  const edited = selection.edited.filter(i => i.game_rel !== current.game_rel);
  edited.unshift({name:current.name,game_rel:current.game_rel,file_type:_bulkEditorKind});
  window.AtelierBulkEdit.open({edited, folder:selection.folder}, _activeProjectName, {includesOpen:true});
});
window.addEventListener('atelier-bulk-saved', event => {
  if (event.detail.project === _activeProjectName) {
    loadSidebar(); renderGrid();
    if (_bulkEditorKind === 'material' && matEditor && !materialDirtyCount() && !_materialSaving.has(matEditor)) openMaterialEditor(matEditor);
    else if (_bulkEditorKind === 'curve' && curveEditor && !_curveDirty()) openCurveEditor(curveEditor);
    else if (_bulkEditorKind === 'vfx' && vfxEditor && !_vfxDirty()) openVfxEditor(vfxEditor);
  }
});
function openCustomAsset() {
  if (matEditor || curveEditor || vfxEditor || window.AtelierViewport?.hasPendingEdits?.()) {
    toast('Close the asset editor and resolve its drafts before adding an asset.', 'warning'); return;
  }
  window.AtelierAddAsset.open(nav.path || '');
}
window.addEventListener('atelier-asset-added', async event => {
  const result = event.detail;
  if (result.project !== _activeProjectName) return;
  try {
    await loadSidebar();
    if (result.project !== _activeProjectName) return;
    await renderGrid();
    if (result.project !== _activeProjectName) return;
    toast(`Added ${result.name} to ${result.game_rel.split('/').slice(0, -1).join('/') || '/Game/Marvel'}.`, 'success', 6000);
  } catch (error) { toast('Asset added; could not refresh the library: ' + error.message, 'warning', 8000); }
});
function processSMaps(source = null) {
  if (matEditor || curveEditor || vfxEditor || window.AtelierViewport?.hasPendingEdits?.()) {
    toast('Close the asset editor and resolve its drafts before processing S maps.', 'warning'); return;
  }
  return window.AtelierSMapsUI.process(source);
}
window.addEventListener('atelier-s-maps-error', event => {
  if (event.detail.project === _activeProjectName) toast(event.detail.error, 'warning', 8000);
});
window.addEventListener('atelier-s-maps-processed', async event => {
  const result = event.detail, project = result.project;
  if (project !== _activeProjectName) return;
  try {
    await loadSidebar();
    if (project !== _activeProjectName) return;
    await renderGrid();
    if (project !== _activeProjectName) return;
    for (const row of result.processed) refreshEditedTexture(row.s, Object.values(sidebarData).find(i => i.game_rel === row.s)?.token);
    const skipped = result.skipped.length ? ` ${result.skipped.length} unmatched or skipped.` : '';
    toast(`Processed ${result.processed.length} S maps.${skipped}`, result.processed.length ? 'success' : 'warning', 7000);
  } catch (error) { toast('S maps saved; could not refresh previews: ' + error.message, 'warning', 8000); }
});

// ── SSE ───────────────────────────────────────────────────────────────────────
let _eventSource = null;
function connectSSE() {
  if (_eventSource) return;
  const es = _eventSource = new EventSource("/api/events");
  es.addEventListener("message", e => {
    try {
      const d = JSON.parse(e.data);
      handleSSE(d);
    } catch {}
  });
  // EventSource already reconnects. Creating another stream here multiplied connections.
  es.onopen = async () => {
    _gridThumbs?.reconcile();
    const run = importing;
    if (!run) return;
    try { handleSSE(await api(`/api/import_status?import_id=${encodeURIComponent(run.id)}`, {project: run.project})); } catch (_) {}
  };
}
window.addEventListener("pagehide", () => { _eventSource?.close(); _eventSource = null; releaseGrid(); });

function trayPreviewUrl(item, project = _activeProjectName) {
  const version = item.preview_version ? '&_t=' + encodeURIComponent(item.preview_version) : '';
  return `/api/preview?game_rel=${encodeURIComponent(item.game_rel)}&_project=${encodeURIComponent(project)}${version}`;
}

function refreshEditedTexture(gameRel, tok, animate = true, ver = '', project = '') {
  if (!gameRel) return;
  const targetProject = project || _activeProjectName;
  const stamp = ver || String(Date.now());
  window.dispatchEvent(new CustomEvent('atelier:asset-updated', {
    detail: { game_rel: gameRel, project: targetProject, ver: stamp, token: tok || '' },
  }));
  if (project && project !== _activeProjectName) return;
  const trayItem = sidebarData[tok] || Object.values(sidebarData).find(item => item.game_rel === gameRel);
  if (trayItem) trayItem.preview_version = stamp;
  const images = new Set(document.querySelectorAll(
    `#grid-area img[data-game-rel="${CSS.escape(gameRel)}"],
      #sidebar-list .sb-item[data-game-rel="${CSS.escape(gameRel)}"] .sb-thumb img:not(.image-swap)`));
  if (tok) {
    document.querySelectorAll(`img[data-token="${CSS.escape(tok)}"]`)
      .forEach(img => images.add(img));
  }
  const src = trayPreviewUrl({game_rel: gameRel, preview_version: stamp}, targetProject);
  for (const img of images) {
    if (animate && window.AtelierPolish) window.AtelierPolish.swapImage(img, src);
    else img.src = src;
  }
}

function handleSSE(d) {
  if (d.usmap_updated) {
    // A notice, not a dialog: the mapping applies at next launch, so nothing here may block open work.
    const banner = document.getElementById("usmap-update-banner");
    document.getElementById("usmap-update-name").textContent = d.name ? `(${d.name})` : "";
    const pending = document.getElementById('settings-usmap-restart');
    if (pending) {
      pending.textContent = 'Restart Atelier to use ' + (d.name || 'the new mapping') +
        '. Saving a different mapping will replace this update.';
      pending.hidden = false;
    }
    if (window.AtelierPolish?.bannerToggle) window.AtelierPolish.bannerToggle(banner, true);
    else banner.hidden = false;
    window.AtelierSurfaces?.updateDrop('usmap',()=>{banner.scrollIntoView({block:'nearest'});document.getElementById('usmap-update-dismiss')?.focus();});
    lucide.createIcons({ nodes: [banner] });
    return;
  }
  if (d.toast) {
    toast(d.toast, d.toast_type || "info", 5000);
    return;
  }
  if (d.asset_removed) {
    loadSidebar();
    return;
  }
  if ((d.thumb_ready || d.thumb_failed) && d.game_rel) {
    _gridThumbs?.handleEvent(d);
    if (!d.thumb_ready) return;
    const sel = `img[data-game-rel="${CSS.escape(d.game_rel)}"]`;
    document.querySelectorAll(sel).forEach(img => {
      if (img.closest("#grid-area") && _gridThumbs) return;
      img.src = `/api/thumb?game_rel=${encodeURIComponent(d.game_rel)}&_t=${Date.now()}`;
    });
    return;
  }
  if (d.file_changed) {
    const suppressed = suppressedImportGameRels.has(_assetOperationKey(d.game_rel));
    refreshEditedTexture(d.game_rel, d.token, !importing && !suppressed, d.ver, d.project);
    if (!importing && !suppressed && (!d.project || d.project === _activeProjectName)) window.AtelierPolish?.fly(d.game_rel);
    if (!importing && !suppressed && Date.now() >= suppressChangeToastUntil) {
      toast("Edit saved", "success", 4000);
    }
    return;
  }
  if (!importing || d.import_id !== importing.id || d.project !== importing.project) return;
  window.AtelierPolish?.importProgress(d);
  if (!d.done) {
    showProgress(d.current, d.total);
    window.AtelierImportDialog?.progress(d);
    return;
  }
  if (d.done) {
    const displayedProjectMatches = importing.project === _activeProjectName;
    importing = null;
    suppressChangeToastUntil = Date.now() + 2500;
    // An open dialog keeps the result as its receipt; a hidden one reports through a toast.
    const shown = window.AtelierImportDialog?.finish(d);
    if (!shown) {
      document.getElementById("prog-overlay").classList.remove("active");
      if (d.error) {
        toast(`Edit all failed: ${d.error}`, "warning", 8000);
      } else {
        toast(`${d.current} texture${d.current !== 1 ? "s" : ""} ready to edit`, "success");
      }
    }
    setStatus("");
    if (!displayedProjectMatches) return;
    loadSidebar();
    const gridArea   = document.getElementById("grid-area");
    const savedScroll = gridArea.scrollTop;
    renderGrid().then(() => { gridArea.scrollTop = savedScroll; }).catch(() => {});
  }
}

connectSSE();
document.getElementById("usmap-update-dismiss").addEventListener("click", () => {
  const banner = document.getElementById("usmap-update-banner");
  if (window.AtelierPolish?.bannerToggle) window.AtelierPolish.bannerToggle(banner, false);
  else banner.hidden = true;
});

// ── sidebar / export ──────────────────────────────────────────────────────────
let _sidebarRequest = 0, _sidebarReadProject = null, _sidebarUnavailable = null;
let _sidebarSettled = 0, _sidebarRefresh = null;
function projectAssetsReady(project) {
  return project === _activeProjectName && project === _sidebarReadProject;
}

async function _readSidebarItems(project) {
  const data = await api("/api/imported", {project}).catch(() => null);
  return Array.isArray(data) ? data : null;
}

function loadSidebar(options) {
  _sidebarRefresh = _loadSidebar(options);
  return _sidebarRefresh;
}

async function _loadSidebar({quietTrayPath, savedPath} = {}) {
  const requestId = ++_sidebarRequest, project = _activeProjectName;
  window.AtelierEmptyAssetsUI?.begin();
  const data = await _readSidebarItems(project);
  if (requestId !== _sidebarRequest || project !== _activeProjectName) return false;
  _sidebarReadProject = data ? project : null;
  _sidebarUnavailable = data ? null : project;
  if (!data) {
    window.dispatchEvent(new CustomEvent('atelier:project-assets', {detail:{project}}));
    if (Object.keys(sidebarData).length) toast("Could not refresh the Mod tray.", "warning");
    else renderSidebar({filterOnly:true});
    return false;
  }
  data.forEach(item => {
    if (!sidebarData[item.token]) {
      // item.selected comes from the project's saved deselect list (default on for new assets)
      sidebarData[item.token] = { ...item };
    } else {
      // keep the live in-session toggle; the server value is only the initial state
      const wasSelected = sidebarData[item.token].selected;
      Object.assign(sidebarData[item.token], item, { selected: wasSelected });
    }
  });
  const live = new Set(data.map(d => d.token));
  Object.keys(sidebarData).forEach(t => { if (!live.has(t)) delete sidebarData[t]; });
  window.AtelierEmptyAssetsUI?.confirmed(project, Object.keys(sidebarData).length);
  _sidebarSettled = requestId;
  renderSidebar({quietTrayPath, savedPath});
  return true;
}

function refreshSidebarEntry(game_rel, name, skin_id, imported) {
  const project = _activeProjectName, requestId = ++_sidebarRequest;
  window.AtelierEmptyAssetsUI?.begin();
  if (imported?.token && imported.game_rel === game_rel) {
    const previous = sidebarData[imported.token];
    sidebarData[imported.token] = {...imported, selected: previous?.selected ?? imported.selected};
    _sidebarSettled = requestId;
    window.AtelierEmptyAssetsUI?.confirmed(project, Object.keys(sidebarData).length);
    renderSidebar({savedPath:game_rel});
    return Promise.resolve(sidebarData[imported.token]);
  }
  _sidebarRefresh = _readSidebarItems(project).then(data => {
    if (!data || project !== _activeProjectName) return;
    if (requestId !== _sidebarRequest) return data.find(item=>item.game_rel===game_rel);
    _sidebarSettled = requestId;
    data.forEach(item => {
      if (!sidebarData[item.token]) sidebarData[item.token] = { ...item };
      else {
        const wasSelected = sidebarData[item.token].selected;
        Object.assign(sidebarData[item.token], item, { selected: wasSelected });
      }
    });
    window.AtelierEmptyAssetsUI?.confirmed(project, Object.keys(sidebarData).length);
    renderSidebar({savedPath:game_rel});
    return data.find(item=>item.game_rel===game_rel);
  });
  return _sidebarRefresh;
}

function materialFormLabel(item) {
  if (item.file_type !== "material" || !/^Characters\/\d{4}\/\d{7}\/(?:.+\/)?Materials?\//i.test(item.game_rel)) return "";
  return /\/Lobby\//i.test(item.game_rel) ? "Lobby" : "Gameplay";
}

function sbSubLabel(item, compact = false) {
  const form = materialFormLabel(item);
  const prefix = form ? form + ' · ' : '';
  if (item.file_type === "audio") {
    const bits = [];
    if (item.char_name) bits.push(item.char_name);
    else if (item.audio_bank) bits.push(item.audio_bank);
    if (item.audio_locale) bits.push(item.audio_locale);
    if (item.audio_subtitle) bits.push(`“${item.audio_subtitle}”`);
    else if (item.audio_label) bits.push(item.audio_label);
    if (bits.length) return bits.join(" · ");
  }
  if (item.char_name || item.skin_id) {
    if (compact) {
      const skin = item.skin_name;
      return prefix + (skin && !/^(default|original)$/i.test(skin) ? skin : item.char_name || item.skin_id);
    }
    return prefix + `${item.char_name || item.skin_id} / ${item.skin_name || ""}`;
  }
  const parts = (item.game_rel || "").split("/").filter(Boolean);
  if (parts.length >= 2) return prefix + `…/${parts[parts.length - 2]}/${parts[parts.length - 1]}`;
  return parts.join("/") || item.game_rel || "";
}

// ── sidebar multi-select (bulk delete) ────────────────────────────────────────
// winterwintour asked to delete several edited assets at once; before this the only options were
// one X at a time or Clear All. Marking is deliberately a separate gesture from the export
// checkbox — that one means "include in the mod", this one means "act on these".
let _sbMarked   = new Set();     // tokens
let _sbLastTok  = null;          // anchor for shift-click ranges

function _sbVisible() {
  const all = Object.values(sidebarData);
  const q = _libraryQuery().toLowerCase();
  if (window.AtelierTrayFilters) return window.AtelierTrayFilters.filter(all, q);
  return q ? all.filter(i => AtelierLibraryTools.matches(i, q)) : all;
}

function sbMarkClear() { _sbMarked.clear(); _sbLastTok = null; renderSidebar(); }

function _sbMarkClick(item, e) {
  const items = _sbVisible();
  if (e.shiftKey && _sbLastTok) {
    const a = items.findIndex(i => i.token === _sbLastTok);
    const b = items.findIndex(i => i.token === item.token);
    if (a >= 0 && b >= 0) {
      for (let i = Math.min(a, b); i <= Math.max(a, b); i++) _sbMarked.add(items[i].token);
    }
  } else {
    if (_sbMarked.has(item.token)) _sbMarked.delete(item.token);
    else _sbMarked.add(item.token);
    _sbLastTok = item.token;
  }
  renderSidebar();
}

async function sbDeleteMarked() {
  const items = _sbVisible().filter(item => _sbMarked.has(item.token)).map(item => ({...item}));
  if (!items.length) return;
  const count = items.length === 1 ? '1 edit' : `${items.length} edits`;
  const target = items.length === 1 ? `the edit to “${items[0].name}”` : `these ${count}`;
  if (!await _confirmAction(`Move ${target} to the project trash for 7 days?`, `Delete ${count}?`, 'Delete')) return;
  const visible = new Map(_sbVisible().map(item => [item.token, item.game_rel]));
  if (items.length !== _sbMarked.size || items.some(item => !_sbMarked.has(item.token) || visible.get(item.token) !== item.game_rel)) {
    toast('The marked edits changed. Check the Mod tray and try again.', 'warning');
    return;
  }
  await performClearMany(items);
}

async function performClearMany(items) {
  const project = _activeProjectName;
  try {
    const res = await api("/api/delete_imported", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_rels: items.map(i => i.game_rel) }),
    });
    if (res.ok) {
      if (items.some(item => ['material', 'texture'].includes(item.file_type))) window.AtelierMaterialBall?.invalidate(project);
      if (project !== _activeProjectName) return;
      items.forEach(i => { delete sidebarData[i.token]; _sbMarked.delete(i.token); });
      _sbLastTok = null;
      window.AtelierEmptyAssetsUI?.confirmed(project, Object.keys(sidebarData).length);
      renderSidebar();
      _trashUndo(res, project, `Deleted ${res.deleted} edited asset${res.deleted !== 1 ? "s" : ""}`);
      renderGrid().catch(() => {});
    } else {
      toast(`Delete failed: ${res.error}`, "warning");
    }
  } catch (e) {
    toast(`Error: ${e.message}`, "warning");
  }
}

const _PROJ_CARD_META_KEY = 'atelier.projectCards.v1';
function _readAllProjectCardMeta() {
  try {
    const raw = JSON.parse(localStorage.getItem(_PROJ_CARD_META_KEY) || '{}');
    return raw && typeof raw === 'object' ? raw : {};
  } catch (_) { return {}; }
}
const _PROJ_TYPE_ORDER = [
  ['texture', 'tex'],
  ['material', 'mat'],
  ['mesh', 'mesh'],
  ['vfx', 'vfx'],
  ['curve', 'curve'],
  ['other', 'other'],
];
function _extractProjectCardMeta(items) {
  const targets = [], seenTarget = new Set(), colors = [], seenColor = new Set();
  const counts = {};
  for (const item of items || []) {
    const rawType = String(item.file_type || '').toLowerCase();
    const bucket = ['texture', 'material', 'mesh', 'vfx', 'curve'].includes(rawType) ? rawType : 'other';
    counts[bucket] = (counts[bucket] || 0) + 1;
    const desc = window.AtelierCatalogueArt?.describe(item.game_rel || '');
    const skin = /^\d{7}$/.test(item.skin_id || '') ? item.skin_id : (desc?.skin_id || '');
    const hero = skin ? skin.slice(0, 4) : (/^\d{4}$/.test(item.char_id || '') ? item.char_id : (window.AtelierCatalogueArt?.heroId(item) || ''));
    if (hero) {
      const key = skin || hero;
      if (!seenTarget.has(key) && targets.length < 3) { seenTarget.add(key); targets.push({ hero, skin }); }
    }
    for (const color of item.ui_preview?.colors || []) {
      if (!Array.isArray(color) || !color.slice(0, 3).every(Number.isFinite)) continue;
      const hex = _rgbHex(...color.slice(0, 3), Math.max(1, ...color.slice(0, 3)));
      if (hex && !seenColor.has(hex) && colors.length < 5) { seenColor.add(hex); colors.push(hex); }
    }
  }
  return (targets.length || colors.length || Object.keys(counts).length) ? { targets, colors, counts } : null;
}
function _projectTypePillsEl(counts, maxPills = 4) {
  if (!counts || typeof counts !== 'object') return null;
  const entries = _PROJ_TYPE_ORDER.filter(([key]) => Number(counts[key]) > 0).slice(0, maxPills);
  if (!entries.length) return null;
  const wrap = document.createElement('div');
  wrap.className = 'proj-type-pills';
  for (const [key, label] of entries) {
    const pill = document.createElement('span');
    pill.className = 'proj-type-pill';
    pill.dataset.type = key;
    const dot = document.createElement('i');
    dot.className = 'proj-type-dot';
    dot.setAttribute('aria-hidden', 'true');
    pill.append(dot, document.createTextNode(`${counts[key]} ${label}`));
    wrap.append(pill);
  }
  return wrap;
}

// ── Mod tray live quick-peek card (fixed on body; no fade per Motion v2) ──────
let _trayPeekEl = null, _trayPeekTimer = 0, _trayPeekToken = '', _trayPeekBound = false;
function _ensureTrayPeek() {
  if (_trayPeekEl?.isConnected) return _trayPeekEl;
  const el = document.createElement('div');
  el.id = 'tray-peek-card';
  el.className = 'tray-peek-card';
  el.setAttribute('aria-hidden', 'true');
  el.hidden = true;
  document.body.append(el);
  _trayPeekEl = el;
  return el;
}
function _hideTrayPeek() {
  clearTimeout(_trayPeekTimer);
  _trayPeekTimer = 0;
  _trayPeekToken = '';
  if (_trayPeekEl) _trayPeekEl.hidden = true;
}
function _showTrayPeek(row, item) {
  if (!row?.isConnected || !item) return;
  const ctxMenu = document.getElementById('ctx-menu');
  if (ctxMenu && ctxMenu.classList.contains('active')) return;
  const card = _ensureTrayPeek();
  card.replaceChildren();
  _trayPeekToken = item.token || '';

  const h = handlerFor(item.file_type);
  const preview = item.ui_preview;
  if (h.preview) {
    const media = document.createElement('div');
    media.className = 'tray-peek-media';
    const img = document.createElement('img');
    img.alt = '';
    img.decoding = 'async';
    img.src = trayPreviewUrl(item);
    media.append(img);
    card.append(media);
  } else if (preview?.colors?.length) {
    const grid = document.createElement('div');
    grid.className = 'tray-peek-swatches';
    for (const color of preview.colors.slice(0, 6)) {
      if (!Array.isArray(color) || !color.slice(0, 3).every(Number.isFinite)) continue;
      const hex = _rgbHex(...color.slice(0, 3), Math.max(1, ...color.slice(0, 3)));
      const cell = document.createElement('div');
      cell.className = 'tray-peek-swatch';
      const chip = document.createElement('span');
      chip.className = 'tray-peek-swatch-chip';
      chip.style.background = hex;
      const code = document.createElement('code');
      code.textContent = hex.toUpperCase();
      cell.append(chip, code);
      grid.append(cell);
    }
    if (grid.childElementCount) card.append(grid);
  } else if (preview?.points?.length) {
    const wrap = document.createElement('div');
    wrap.className = 'tray-peek-curve';
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('viewBox', '0 0 40 28');
    svg.setAttribute('preserveAspectRatio', 'none');
    const line = document.createElementNS(svg.namespaceURI, 'polyline');
    line.setAttribute('points', preview.points.map(p => p.join(',')).join(' '));
    line.setAttribute('fill', 'none');
    line.setAttribute('stroke', 'currentColor');
    line.setAttribute('stroke-width', '1.8');
    svg.append(line);
    wrap.append(svg);
    card.append(wrap);
  }

  const info = document.createElement('div');
  info.className = 'tray-peek-info';
  const head = document.createElement('div');
  head.className = 'tray-peek-head';
  const typePill = document.createElement('span');
  typePill.className = 'tray-peek-type';
  typePill.dataset.type = item.file_type || 'other';
  typePill.textContent = (item.file_type || 'asset').toUpperCase();
  const title = document.createElement('strong');
  title.className = 'tray-peek-name';
  title.textContent = item.name || '';
  head.append(typePill, title);
  info.append(head);

  const subText = sbSubLabel(item);
  if (subText) {
    const sub = document.createElement('div');
    sub.className = 'tray-peek-sub';
    sub.textContent = subText;
    info.append(sub);
  }
  if (item.game_rel) {
    const pathEl = document.createElement('div');
    pathEl.className = 'tray-peek-path';
    pathEl.textContent = item.game_rel;
    info.append(pathEl);
  }
  card.append(info);
  card.hidden = false;

  const rowRect = row.getBoundingClientRect();
  const sbRect = document.getElementById('sidebar')?.getBoundingClientRect() || rowRect;
  const pad = 12, gap = 10;
  const cardW = card.offsetWidth || 256;
  const cardH = card.offsetHeight || 160;
  let left = sbRect.left - cardW - gap;
  if (left < pad) left = sbRect.right + gap;
  left = Math.max(pad, Math.min(window.innerWidth - cardW - pad, left));
  let top = rowRect.top + rowRect.height / 2 - cardH / 2;
  top = Math.max(pad, Math.min(window.innerHeight - cardH - pad, top));
  card.style.left = Math.round(left) + 'px';
  card.style.top = Math.round(top) + 'px';
}
function _bindTrayPeek() {
  if (_trayPeekBound) return;
  const list = document.getElementById('sidebar-list');
  if (!list) return;
  _trayPeekBound = true;
  list.addEventListener('pointerover', event => {
    if (event.pointerType === 'touch') return;
    const row = event.target.closest('.sb-item[data-token]');
    if (!row) { _hideTrayPeek(); return; }
    const token = row.dataset.token;
    if (token === _trayPeekToken && _trayPeekEl && !_trayPeekEl.hidden) return;
    clearTimeout(_trayPeekTimer);
    _trayPeekTimer = setTimeout(() => {
      if (!row.isConnected || !row.matches(':hover')) return;
      const item = sidebarData[token];
      if (item) _showTrayPeek(row, item);
    }, 180);
  });
  list.addEventListener('pointerleave', _hideTrayPeek);
  list.addEventListener('pointerdown', _hideTrayPeek);
  list.addEventListener('contextmenu', _hideTrayPeek);
  list.addEventListener('scroll', _hideTrayPeek, { passive: true });
  window.addEventListener('keydown', event => { if (event.key === 'Escape') _hideTrayPeek(); });
  window.addEventListener('blur', _hideTrayPeek);
  window.addEventListener('pagehide', _hideTrayPeek);
}
function _rememberProjectCardMeta(projectName, items) {
  if (!projectName) return;
  const all = _readAllProjectCardMeta();
  const meta = _extractProjectCardMeta(items);
  if (meta) all[projectName] = meta;
  else delete all[projectName];
  const keys = Object.keys(all);
  if (keys.length > 60) {
    for (const k of keys.slice(0, keys.length - 60)) delete all[k];
  }
  try { localStorage.setItem(_PROJ_CARD_META_KEY, JSON.stringify(all)); } catch (_) {}
}

function _applySubtreePips(card, thumb, editedItems) {
  thumb.querySelector(':scope > .card-subtree-pips')?.remove();
  if (card.imported || card.type !== 'folder' || !card.rel_path || !editedItems.length || !window.AtelierMotion?.microPiece) return;
  const prefix = card.rel_path.replace(/\/+$/, '').toLowerCase() + '/';
  const matches = editedItems.filter(it => String(it?.game_rel || '').toLowerCase().startsWith(prefix));
  if (!matches.length) return;
  const pips = document.createElement('span');
  pips.className = 'card-subtree-pips';
  pips.setAttribute('aria-hidden', 'true');
  const seen = new Set();
  for (const m of matches) {
    const k = m.file_type === 'curve' ? 'vfx' : (m.file_type || 'other');
    if (!seen.has(k) && seen.size < 3) {
      seen.add(k);
      pips.appendChild(window.AtelierMotion.microPiece(k, 9));
    }
  }
  const num = document.createElement('span');
  num.textContent = String(matches.length);
  pips.appendChild(num);
  thumb.appendChild(pips);
}

function _refreshGridSubtreePips(editedItems) {
  const area = document.getElementById('grid-area');
  if (!area) return;
  for (const el of area.querySelectorAll('.card')) {
    const card = el._libraryCard, thumb = el.querySelector(':scope > .card-thumb');
    if (card && thumb) _applySubtreePips(card, thumb, editedItems);
  }
}

function _trayRowSignature(item) {
  return JSON.stringify([_activeProjectName, item, _sbMarked.has(item.token), textureLinkLabel(item)]);
}

function _renderTrayComposition(all, project) {
  window.AtelierMotion?.compositionStrip?.(document.getElementById('tray-composition'), all.filter(i => i.selected), {
    compact: true, showEmpty: all.length > 0, project,
  });
}

function _toggleTrayInclusion(token) {
  const item = sidebarData[token];
  if (!item) return;
  const row = document.querySelector(`#sidebar-list .sb-item[data-token="${CSS.escape(token)}"]`);
  const current = row && row._sidebarSignature === _trayRowSignature(item);
  item.selected = !item.selected;
  if (!current || window.AtelierTrayFilters?.showingIncluded()) {
    // A hidden edit may change in the workspace. In the included-only view
    // the unchecked row leaves the list; keep keyboard focus on its neighbour.
    const moveFocus = current && row.contains(document.activeElement);
    const neighbour = moveFocus && (row.nextElementSibling || row.previousElementSibling)?.querySelector('.sb-check');
    renderSidebar();
    if (moveFocus) queueMicrotask(() => {
      if (document.activeElement === document.body) {
        (neighbour?.isConnected ? neighbour : document.getElementById('tray-show-all')).focus();
      }
    });
  } else {
    // Ordinary filters match metadata. A visible toggle changes no other row or hidden count.
    // Keep focus, scroll and thumbnails in place, and notify the other project views as usual.
    row.classList.toggle('selected', item.selected);
    row.querySelector('.sb-check').setAttribute('aria-checked', String(item.selected));
    row._sidebarSignature = _trayRowSignature(item);
    window.AtelierFoley?.toggle?.(item.selected);
    window.dispatchEvent(new CustomEvent('atelier:project-assets', {detail:{project:_activeProjectName}}));
    _renderTrayComposition(Object.values(sidebarData), projectAssetsReady(_activeProjectName) ? _activeProjectName : null);
    updateInstallBtn();
  }
  saveSelection();
}

// A route, sort or Library filter isn't an edit. Only This folder's text filter
// can change the tray projection, and even that must not publish a project update.
let trayLibraryQuery = '';
function syncLibraryTrayFilter() {
  if (_libraryQuery().toLowerCase() !== trayLibraryQuery) renderSidebar({filterOnly:true});
}

let _prevSbMarked = new Set();
let _prevSbBulkVisible = false;
let _cascadeTrayOnNextRender = false;
function renderSidebar({filterOnly = false, quietTrayPath, savedPath} = {}) {
  if (filterOnly) window.AtelierAIMotion?.stopArrival();
  // Local filters change the visible rows, not the project, dock or export selection.
  if (!filterOnly) window.dispatchEvent(new CustomEvent('atelier:project-assets', {detail:{project:_activeProjectName, quietTrayPath}}));
  const all = Object.values(sidebarData);
  if (!filterOnly) {
    _rememberProjectCardMeta(_activeProjectName, all);
    window.AtelierRoster?.update(all, _activeProjectName);
  }
  const list = document.getElementById("sidebar-list");
  const q = trayLibraryQuery = _libraryQuery().toLowerCase();
  const items = window.AtelierTrayFilters ? window.AtelierTrayFilters.filter(all, q)
    : (q ? all.filter(i => AtelierLibraryTools.matches(i, q)) : all);
  // Marks are destructive, unlike export checkboxes. Exclude hidden rows even
  // on the way to an empty result or an otherwise unchanged projection.
  if (_sbMarked.size || _sbLastTok) {
    const visible = new Set(items.map(item => item.token));
    for (const token of _sbMarked) if (!visible.has(token)) _sbMarked.delete(token);
    if (!visible.has(_sbLastTok)) _sbLastTok = null;
  }
  const rows = [...list.querySelectorAll('.sb-item')];
  // Query text can change without changing this projection. Keep connected
  // rows (and the empty-state glyph) in that case; update only the controls.
  if (filterOnly && (items.length
    ? rows.length === items.length && items.every((item, i) => rows[i].dataset.token === item.token)
    : all.length ? !list.firstElementChild : list.querySelector('.sidebar-empty'))) {
    window.AtelierTrayFilters?.updateControls(all, items, q);
    return;
  }
  const existing = new Map(rows.map(row=>[row.dataset.token,row]));
  const scroll=list.scrollTop, focused=list.contains(document.activeElement)?document.activeElement:null;
  const previousRows = window.AtelierPolish?.sidebarBefore(list, existing, sidebarData, _activeProjectName, {
    filterOnly, ready: projectAssetsReady(_activeProjectName),
  });
  // Observe this synchronous render's final state, including empty/search branches.
  Promise.resolve().then(() => {
    list.scrollTop=scroll;
    if(focused?.isConnected&&document.activeElement===document.body)focused.focus({preventScroll:true});
    window.AtelierPolish?.sidebarAfter(previousRows, list);
  });
  const wasSidebarEmpty = !!list.querySelector('.sidebar-empty .empty-state-glyph');
  window.AtelierEmptyAssetsUI?.dispose();
  // Keep unchanged rows connected. Detaching and re-appending even the same
  // element restarts an in-progress Undo acknowledgement on a second refresh.
  const nextRows = [];
  if (!filterOnly) {
    const next = new Set(all.filter(item => item.file_type === 'material').flatMap(item => item.export_links || []));
    const previous = linkedTexturePaths;
    linkedTexturePaths = next;
    for (const card of document.querySelectorAll('#grid-area .card[data-library-kind="texture"]')) {
      const item = card._libraryCard;
      if (!item || next.has(item.game_rel) === previous.has(item.game_rel)) continue;
      const meta = card.querySelector('.card-specimen-meta');
      if (!meta) continue;
      meta.replaceWith(libraryAssetCaption(item));
      card.setAttribute('aria-description', libraryAssetDescription(item));
      lucide.createIcons({nodes:[card]});
    }
    _refreshGridSubtreePips(all);
    const trayProject = projectAssetsReady(_activeProjectName) ? _activeProjectName : null;
    _renderTrayComposition(all, trayProject);
    window.AtelierAIMotion?.trayItems?.(trayProject, all, {quietTrayPath, savedPath});
    window.AtelierCatalogueArt?.tray(all);
    window.AtelierSMapsUI?.update(all);
  }
  window.AtelierTrayFilters?.updateControls(all, items, q);
  if (!all.length) {
    if (!filterOnly) _cascadeTrayOnNextRender = false;
    if (_sidebarUnavailable === _activeProjectName) {
      list.innerHTML = '<div class="sidebar-empty"><strong role="status">Could not load the Mod tray.</strong><span>You can still browse the Library.</span><button type="button" class="btn tray-retry">Retry Mod tray</button></div>';
      const retry = list.querySelector('.tray-retry');
      retry.addEventListener('click', async () => {
        if (retry.hasAttribute('aria-busy')) return;
        const project = _activeProjectName;
        retry.setAttribute('aria-busy','true');
        retry.textContent = 'Checking…';
        await loadSidebar();
        if (project === _activeProjectName && document.activeElement === document.body) {
          (list.querySelector('.tray-retry, .tray-find-asset') || document.getElementById('tray-controls-toggle'))?.focus();
        }
      });
      updateInstallBtn();
      return;
    }
    list.innerHTML = '<div class="sidebar-empty"><i data-lucide="package" size="36"></i><strong>Your Mod tray is empty</strong><span>Edits you save in the library appear here.</span><button type="button" class="btn tray-find-asset">Find an asset</button></div>';
    list.querySelector('.tray-find-asset').addEventListener('click', async () => {
      if (document.body.dataset.page === 'workspace' && await window.AtelierWorkspace.library() === false) return;
      const input = document.getElementById('search-input');
      input.focus();
      input.select();
    });
    lucide.createIcons({ nodes: [list] });
    window.AtelierEmptyAssetsUI?.mount(_activeProjectName, list.querySelector('.sidebar-empty'), {hop: !wasSidebarEmpty});
    updateInstallBtn();
    return;
  }
  if (!items.length) {
    // The pinned tray summary owns both zero matches and the local recovery action.
    list.replaceChildren();
    updateInstallBtn();
    return;
  }
  const newlyMarked = new Set([..._sbMarked].filter(t => !_prevSbMarked.has(t)));
  const bulkVisible = _sbMarked.size > 0;
  let bulkBar = null;
  if (bulkVisible) {
    bulkBar = document.createElement("div");
    bulkBar.className = "sb-bulk";
    bulkBar.innerHTML = `<span class="sb-bulk-count"></span><span class="grow"></span>
      <button onclick="sbMarkClear()">Clear</button>
      <button class="danger" onclick="sbDeleteMarked()">Delete</button>`;
    const countLabel = `${_sbMarked.size} marked`;
    if (window.AtelierPolish?.count) window.AtelierPolish.count(bulkBar.querySelector('.sb-bulk-count'), countLabel);
    else bulkBar.querySelector('.sb-bulk-count').textContent = countLabel;
    nextRows.push(bulkBar);
  }
  items.forEach(item => {
    const link = textureLinkLabel(item);
    const signature = _trayRowSignature(item);
    const previous=existing.get(item.token);
    if(previous?._sidebarSignature===signature){nextRows.push(previous);return;}
    const el = document.createElement("div");
    el._sidebarSignature=signature;
    el.className = "sb-item" + (item.selected ? " selected" : "") + (_sbMarked.has(item.token) ? " marked" : "");
    el.dataset.token = item.token;
    el.dataset.gameRel = item.game_rel;
    el.dataset.fileType = item.file_type || "";
    const h = handlerFor(item.file_type);
    el.innerHTML = `
      <button class="sb-clear" title="Delete" aria-label="Delete ${_esc(item.name || item.game_rel)}"><i data-lucide="x" size="12"></i></button>
      <div class="sb-thumb">
        ${h.preview
          ? `<img src="${_esc(trayPreviewUrl(item))}"
               alt="" onerror="this.style.opacity='.3'">`
          : `<i data-lucide="${_esc(h.icon || 'file-question')}" size="32" class="card-icon ${_esc(assetIconCls(item.file_type))}"></i>`}
      </div>
      <div class="sb-info">
        <div class="sb-name"><span class="sb-filename"></span>${_sbOptBadge(item)}</div>
        <div class="sb-sub" title="${_esc(sbSubLabel(item))}">${_esc(sbSubLabel(item, true))}</div>
      </div>
      <button type="button" class="sb-check" role="checkbox" aria-checked="${!!item.selected}"
              aria-label="Include ${_esc(item.name || item.game_rel)} in export"><i data-lucide="check" size="12" aria-hidden="true"></i></button>
    `;
    if (link) el.querySelector(".sb-name").append(AtelierCostumeTextures.linkIcon(link));
    if (materialFormLabel(item)) el.querySelector(".sb-check").setAttribute("aria-description", sbSubLabel(item));
    const filename = el.querySelector(".sb-filename");
    if (window.AtelierFileLabel) window.AtelierFileLabel(filename, item.name);
    else filename.textContent = item.name;
    el.querySelector(".sb-clear").addEventListener("click", e => {
      e.stopPropagation();
      clearImported(item.token, e.shiftKey);
    });
    const preview = item.ui_preview;
    if (preview?.colors?.length) {
      const mosaic = document.createElement('span'); mosaic.className = 'sb-color-mosaic'; mosaic.setAttribute('aria-hidden','true');
      for (const color of preview.colors.slice(0,4)) {
        if (!Array.isArray(color) || !color.slice(0,3).every(Number.isFinite)) continue;
        const chip = document.createElement('span'); const hex = _rgbHex(...color.slice(0,3), Math.max(1,...color.slice(0,3)));
        chip.style.setProperty('--swatch-color',hex); chip.dataset.swatchColor = hex; mosaic.append(chip);
      }
      if (mosaic.childNodes.length) el.querySelector('.sb-thumb').replaceChildren(mosaic);
    } else if (preview?.points?.length) {
      const svg = document.createElementNS('http://www.w3.org/2000/svg','svg'); svg.classList.add('sb-sparkline'); svg.setAttribute('viewBox','0 0 40 28'); svg.setAttribute('aria-hidden','true');
      const line = document.createElementNS(svg.namespaceURI,'polyline'); line.setAttribute('points',preview.points.map(p=>p.join(',')).join(' ')); line.setAttribute('fill','none'); line.setAttribute('stroke','currentColor'); line.setAttribute('stroke-width','1.5'); svg.append(line); el.querySelector('.sb-thumb').replaceChildren(svg);
    }
    if (item.file_type === "material") materialThumbnail(el.querySelector(".sb-thumb"), item.game_rel);
    el.querySelector(".sb-check").addEventListener("click", e => {
      e.stopPropagation();
      _toggleTrayInclusion(item.token);
    });
    el.addEventListener("click", e => {
      // ctrl/cmd or shift marks for a bulk action; a plain click still opens the asset, and
      // clears any marks so the two modes can never be confused for one another.
      if (e.ctrlKey || e.metaKey || (e.shiftKey && _sbLastTok)) { _sbMarkClick(item, e); return; }
      if (_sbMarked.size) { sbMarkClear(); return; }
      handleImportedFileAction(item);
    });
    el.addEventListener("contextmenu", e => _ctxShow(e, _ctxItemsSidebar(item)));
    nextRows.push(el);
  });
  const kept = new Set(nextRows);
  for (const row of [...list.children]) if (!kept.has(row)) row.remove();
  let cursor = list.firstElementChild;
  for (const row of nextRows) {
    if (row !== cursor) list.insertBefore(row, cursor);
    cursor = row.nextElementSibling;
  }
  _bindTrayPeek();
  if (_trayPeekToken && !sidebarData[_trayPeekToken]) _hideTrayPeek();
  lucide.createIcons({ nodes: [list] });
  if (window.AtelierMotion?.isExpressive?.() && window.AtelierMotion?.springs?.frames) {
    if (bulkBar && !_prevSbBulkVisible) {
      const frames = window.AtelierMotion.springs.frames(v => ({
        translate: `0 ${((v - 1) * 10).toFixed(2)}px`,
        scale: (0.92 + 0.08 * v).toFixed(4),
      }), {preset: 'pop', steps: 18});
      window.AtelierMotion.animate(bulkBar, frames, {duration: 280, easing: 'linear'}, 'bulk-enter');
    }
    if (newlyMarked.size) {
      window.AtelierFoley?.toggle?.(true);
      const markFrames = window.AtelierMotion.springs.frames(v => ({
        scale: (0.96 + 0.04 * v).toFixed(4),
      }), {preset: 'pop', steps: 14});
      for (const tok of newlyMarked) {
        const row = list.querySelector(`.sb-item[data-token="${CSS.escape(tok)}"]`);
        if (row) window.AtelierMotion.animate(row, markFrames, {duration: 220, easing: 'linear'}, 'mark-pop');
      }
    }
    if (_cascadeTrayOnNextRender && !filterOnly) {
      _cascadeTrayOnNextRender = false;
      const rows = [...list.querySelectorAll('.sb-item')].slice(0, 10);
      if (rows.length) {
        const cascadeFrames = window.AtelierMotion.springs.frames(v => ({
          translate: `0 ${((1 - v) * 12).toFixed(2)}px`,
          scale: (0.95 + 0.05 * v).toFixed(4),
        }), {preset: 'snappy', steps: 14});
        rows.forEach((row, i) => {
          window.AtelierMotion.animate(row, cascadeFrames, {
            duration: 110,
            delay: Math.min(i * 18, 90),
            easing: 'linear',
            fill: 'backwards',
          }, 'tray-cascade');
        });
      }
    }
  } else if (!filterOnly) {
    _cascadeTrayOnNextRender = false;
  }
  _prevSbMarked = new Set(_sbMarked);
  _prevSbBulkVisible = bulkVisible;
  updateInstallBtn();
}

function toggleSelectAll() {
  const all = Object.values(sidebarData);
  if (!all.length) return;
  const sel = all.filter(i => i.selected).length;
  const selectAll = sel === 0 || sel < all.length;
  all.forEach(i => { i.selected = selectAll; });
  renderSidebar();
  saveSelection();
}

// Persist the OFF set to the active project. Debounced: toggling several assets in a row is one
// write. Keep pending/in-flight snapshots until saved so rename and duplicate can flush them.
const _selectionSaves = new Map();
function saveSelection() {
  const project = _activeProjectName;
  const previous = _selectionSaves.get(project);
  clearTimeout(previous?.timer);
  const items = Object.values(sidebarData).filter(i => i.game_rel);
  const deselected = items.filter(i => !i.selected).map(i => i.game_rel);
  const selected = items.filter(i => i.selected).map(i => i.game_rel);
  const pending = {deselected, selected, before:previous?.promise || previous?.before, promise:null, timer:null};
  _selectionSaves.set(project, pending);
  pending.timer = setTimeout(() => _persistSelection(project, pending).catch(() => {}), 400);
}

function _persistSelection(project, pending) {
  if (pending.promise) return pending.promise;
  clearTimeout(pending.timer); pending.timer=null;
  pending.promise = Promise.resolve(pending.before).catch(() => {}).then(async () => {
    const result = await api("/api/project/asset_selection", {
      project,
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({deselected:pending.deselected, selected:pending.selected}),
    });
    if (!result.ok) throw Error('Could not save your build selection. Try again before changing the project.');
  });
  pending.promise.then(() => {
    if (_selectionSaves.get(project)===pending) _selectionSaves.delete(project);
  }, () => { pending.promise=null; });
  return pending.promise;
}

async function _flushSelection(project) {
  // A later tray change may supersede an in-flight write while we wait.
  while (_selectionSaves.has(project)) {
    await _persistSelection(project, _selectionSaves.get(project));
  }
}

let _exportRunningCount = 0;
let _exportReviewChecking = false;
const _exportTypes = new Set(["texture", "material", "curve", "vfx", "world", "text", "mesh", "audio", "widget"]);

function updateInstallBtn() {
  const items = Object.values(sidebarData);
  const sel = items.filter(i => i.selected).length;
  const edited = items.length;
  const count = document.getElementById("sel-count-value");
  // The composition strip owns the movement. Keep totals immediate and the live region quiet on filters.
  const total = document.getElementById("sel-count-total"), description = ` of ${edited} included`;
  if (count.textContent !== String(sel)) count.textContent = String(sel);
  if (total.textContent !== description) total.textContent = description;
  document.getElementById("sel-count").hidden = edited === 0;
  window.AtelierTrayFilters?.updateSelection(sel);
  document.getElementById("tray-selection").hidden = edited === 0;
  document.getElementById("tray-menu-btn").hidden = !_activeProjectName;
  document.getElementById("tray-include-all").textContent = sel === edited ? "Exclude all" : "Include all";
  document.getElementById("project-chip-count").textContent = edited ? `${edited} edited` : "";
  const batchAvailable = edited > 0 && (window.AtelierTrayFilters?.profileCount(_activeProjectName) || 0) >= 2;
  document.getElementById("install-btn").disabled = (!sel && !batchAvailable) || _exportRunningCount > 0 || _exportReviewChecking;
  if (!_modsFolderSet) _copyToMods = false;
}

// `extra` swaps the build endpoint and adds its fields, e.g. a Skin Swapper build; every guard,
// review state and result path stays the same as a standard export.
async function _runInstall(modName, exportable, skipped, copyToMods, project = _activeProjectName, review = null, extra = null, replacementCheck = null) {
  _exportRunningCount++;
  document.getElementById("install-btn").disabled = true;
  if (project === _activeProjectName) setStatus(`Building ${exportable.length} asset${exportable.length !== 1 ? "s" : ""}…`);
  if (review) window.AtelierExportReview?.start(review);
  // While the review dialog's stage draws this job it is the one hero; the toast and button hold still.
  const quiet = review ? state => !!window.AtelierExportReview?.staging?.(state) : null;
  const finishFeedback = beginExportFeedback(project, {quiet});
  const t = toastExportFeedback(`Exporting ${modName}…`, "", 0, "busy", {quiet});
  // The busy toast resolves in place, so its charge hands over to the result instead of a new toast.
  const settle = (message, outcome, duration) => {
    if (outcome === 'success' && review && window.AtelierExportReview?.presenting?.(review)) {
      t?.remove();
      return;
    }
    if (t?.resolve && t.isConnected) { t.resolve(message, outcome, duration); return; }
    t?.remove();
    toastExportFeedback(message, outcome, duration, outcome, {quiet});
  };
  try {
    const res = await (window.AtelierJobs?.run || api)(extra?.endpoint || "/api/install_mod", {
      project,
      onUpdate: job => window.AtelierExportReview?.attachJob?.(review, job),
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        mod_name: modName,
        items: exportable.map(i => i.game_rel),
        copy_to_mods: copyToMods,
        ...(extra?.body || {}),
        ...(replacementCheck ? {replacement_check: replacementCheck} : {}),
      }),
    });
    if (res.install_token) {
      finishFeedback('warning');
      settle(`Exported: ${modName}. Review install warnings.`, 'warning', 6500);
      if (project === _activeProjectName) setStatus(`Exported → ${res.pak_path || ""}`);
    } else if (res.ok) {
      const outcome = skipped > 0 || (res.skipped || []).length || window.AtelierJobs?.compatibilityWarning(res) ? "warning" : "success";
      finishFeedback(outcome);
      settle(`${res.installed_dir ? "Installed" : "Exported"}: ${modName}` + (skipped ? ` (${skipped} skipped)` : "") +
        (res.compatibility?.block_install ? " — installation withheld" : ""), outcome, 5000);
      if (project === _activeProjectName) setStatus(res.installed_dir ? `Installed → ${res.installed_dir}` : `Exported → ${res.pak_path || ""}`);
      // A mod can build fine and still be missing a piece — one asset that would not stage. Saying
      // "Installed" and nothing else makes that look identical to the game ignoring the edit.
      if ((res.skipped || []).length) {
        toastExportFeedback(`${res.skipped.length} item(s) did NOT go into the mod:\n• ` +
              res.skipped.slice(0, 4).join("\n• ") +
              (res.skipped.length > 4 ? `\n• +${res.skipped.length - 4} more` : ""),
              "warning", 16000, "warning", {quiet});
      }
      console.log("[export] staged:", res.applied, "\n[export] skipped:", res.skipped);
    } else if (res.cancelled) {
      finishFeedback('warning');
      settle('Export cancelled. Project edits are preserved.', 'warning', 4500);
      if (project === _activeProjectName) setStatus('Export cancelled');
    } else if (res.need_mods_folder) {
      _modsFolderSet = false;
      finishFeedback("warning");
      settle(review ? "No mods folder set. Set the folder in Settings and retry." :
        "No mods folder set — opening Settings…", "warning", 4500);
      if (!review) openPaths();
    } else {
      const outcome = res.built ? "warning" : "error";
      finishFeedback(outcome);
      const summary = res.kit_failed ? "Mod exported, release kit failed"
        : res.built ? "Export succeeded; installation failed" : "Export failed";
      settle(`${summary}: ${res.error || "unknown error"}`, outcome, 10000);
      if (project === _activeProjectName) setStatus(res.built ? `Exported → ${res.pak_path || ""}` : "");
    }
    if (review) window.AtelierExportReview?.finish(review, res);
    return res;
  } catch (e) {
    finishFeedback("error");
    settle(`Error: ${e.message}`, "error", 6000);
    if (project === _activeProjectName) setStatus("");
    const res = {ok: false, error: e.message};
    if (review) window.AtelierExportReview?.finish(review, res);
    return res;
  } finally {
    _exportRunningCount--;
    updateInstallBtn();
  }
}

function _exportBlockReason(item) {
  if (!item.game_rel) return "Missing game asset path";
  if (!_exportTypes.has(item.file_type)) return "Unsupported export type: " + (item.file_type || "unknown");
  return "";
}

function _exportModName(value, project) {
  return value.trim() || project || "ModFilename";
}

function _captureExportReview() {
  const items = Object.values(sidebarData).map(item => ({...item}));
  const modName = _exportModName(document.getElementById("mod-name-input").value, _activeProjectName);
  const modsPath = _modsFolderSet ? _modsFolderPath : "";
  const copyToMods = _copyToMods && !!modsPath && !window.AtelierSettingsTabs?.startsExportOnly?.(_activeProjectName);
  const included = [], excluded = [];
  // build_mod always stages a model's bundled material, even when its own
  // checkbox is off. Keep the user's actual selection intact for profiles.
  const bundled = new Set(items.filter(i => i.selected && i.file_type === "mesh" && i.game_rel)
    .flatMap(i => i.export_links || []));
  for (const item of items) {
    if (!item.selected && item.file_type === "material" && bundled.has(item.game_rel)) {
      included.push(Object.freeze({...item, includedWithModel: true}));
      continue;
    }
    const reason = item.selected ? _exportBlockReason(item) : "Not selected";
    if (reason) excluded.push(Object.freeze({...item, reason}));
    else included.push(Object.freeze(item));
  }
  const textures = new Map(items.filter(i => i.file_type === "texture").map(i => [i.game_rel, i]));
  const missingLinks = [];
  for (const item of included) {
    if (item.file_type !== "material") continue;
    for (const target of item.export_links || []) {
      const texture = textures.get(target);
      if (!texture?.selected) missingLinks.push({material: item.game_rel, target, available: !!texture});
    }
  }
  // Compare the editable filename separately so a rename cannot refresh stale edits or settings.
  const fingerprint = JSON.stringify({
    project: _activeProjectName, modsPath,
    items: items.sort((a,b) => String(a.game_rel).localeCompare(String(b.game_rel))),
  });
  return Object.freeze({project: _activeProjectName, modName, included: Object.freeze(included),
    excluded: Object.freeze(excluded), skipped: excluded.filter(i => i.selected).length,
    missingLinks, copyToMods, modsPath, fingerprint});
}

function _exportReviewCurrent(snapshot) {
  // A pending or failed read blocks export. Once it succeeds, compare the
  // actual edits even if the review opened while the watcher was reading.
  const current = _captureExportReview();
  return _sidebarRequest === _sidebarSettled &&
    snapshot.fingerprint === current.fingerprint && snapshot.modName === current.modName;
}

function _includeLinkedTextures(snapshot) {
  if (!_exportReviewCurrent(snapshot)) {
    window.AtelierExportReview.linksChanged(snapshot);
    return;
  }
  const paths = new Set(snapshot.missingLinks.filter(link => link.available).map(link => link.target));
  for (const item of Object.values(sidebarData)) {
    if (item.file_type === "texture" && paths.has(item.game_rel)) item.selected = true;
  }
  renderSidebar();
  saveSelection();
  return doInstallMod({linkedFrom: snapshot});
}

function _blockExportForDrafts(snapshot = null) {
  if (vfxEditor && (_vfxDirty() || _vfxSaving.has(vfxEditor))) {
    _exportReviewChecking=false;
    if (snapshot) window.AtelierExportReview?.cancelCheck(snapshot);
    document.getElementById('export-review-overlay')?.classList.remove('active');
    document.getElementById('vfx-overlay').classList.add('active');
    const status=document.getElementById('vfx-status'); status.tabIndex=-1;
    status.textContent=_vfxSaving.has(vfxEditor) ? 'Wait for the VFX save to finish before exporting.' : 'Save or restore unsaved VFX changes before exporting.';
    status.focus(); updateInstallBtn(); return true;
  }
  const saving = !!matEditor && _materialSaving.has(matEditor);
  const materialPending = saving || materialDirtyCount() > 0;
  const viewportPending = window.AtelierViewport?.hasPendingEdits?.();
  if (!materialPending && !viewportPending) return false;
  _exportReviewChecking = false;
  if (snapshot) window.AtelierExportReview?.cancelCheck(snapshot);
  document.getElementById("export-review-overlay")?.classList.remove("active");
  if (!materialPending) {
    window.AtelierViewport.focusPendingEdits();
    updateInstallBtn();
    return true;
  }
  document.getElementById("material-overlay").classList.add("active");
  const status = document.getElementById("mat-status");
  status.textContent = saving ? "Material save in progress. Wait for it to finish before exporting."
    : "Save or discard these unsaved material parameters before exporting.";
  status.setAttribute("role", "status");
  // A disabled Save button cannot receive focus while its request is in flight.
  if (saving) { status.tabIndex = -1; status.focus(); }
  else document.getElementById("mat-save").focus();
  updateInstallBtn();
  return true;
}

async function _confirmExportReview(snapshot, extra = null) {
  if (_exportReviewChecking || _exportRunningCount) return;
  if (_blockExportForDrafts(snapshot)) return;
  if (!extra && !snapshot.dependency_check) {
    const message = 'Refresh review to check the selected files before exporting.';
    if (window.AtelierExportReview) window.AtelierExportReview.notice(message);
    else toast(message, 'warning');
    return;
  }
  if (!extra && snapshot.missingLinks?.length) {
    const message = "Include the linked textures or untick the affected material before exporting.";
    if (window.AtelierExportReview) window.AtelierExportReview.notice(message);
    else toast(message, "warning");
    return;
  }
  if (!_exportReviewCurrent(snapshot)) {
    window.AtelierExportReview?.notice("The project, selected edits or export settings changed. Refresh the review before exporting.");
    return;
  }
  _exportReviewChecking = true; updateInstallBtn();
  window.AtelierExportReview?.checking(snapshot);
  const proceed = async (conflict) => {
    // This check also covers a project/selection change while overwrite confirmation was open.
    if (_blockExportForDrafts(snapshot)) return;
    if (!_exportReviewCurrent(snapshot)) {
      _exportReviewChecking = false; updateInstallBtn();
      window.AtelierExportReview?.cancelCheck(snapshot);
      window.AtelierExportReview?.notice("The project, selected edits or export settings changed. Refresh the review before exporting.");
      return;
    }
    _exportReviewChecking = false;
    const mergedExtra = {...extra, body: {
      ...extra?.body,
      ...(!extra ? {dependency_check: snapshot.dependency_check} : {}),
      ...(snapshot.releaseKit && !extra ? {release_kit: true} : {}),
      ...(conflict.export_check ? {export_check: conflict.export_check} : {}),
    }};
    const selected = snapshot.included.filter(item => !item.includedWithModel);
    await _runInstall(snapshot.modName, selected, snapshot.skipped,
      snapshot.copyToMods, snapshot.project, snapshot, mergedExtra, conflict.replacement_check);
  };
  const destinationCheck = new AbortController();
  const checkTimeout = setTimeout(() => destinationCheck.abort(), 15000);
  try {
    const audio = snapshot.included.filter(item => item.file_type === "audio").length;
    const q = `/api/check_mod_conflict?mod_name=${encodeURIComponent(snapshot.modName)}&copy_to_mods=${snapshot.copyToMods ? "1" : "0"}`
      + (extra ? "&skin_swapper=1" : "")
      + (audio && audio < snapshot.included.length ? "&mixed_audio=1" : "")
      + (snapshot.releaseKit ? "&release_kit=1" : "");
    const conflict = await api(q, {project: snapshot.project, signal: destinationCheck.signal});
    clearTimeout(checkTimeout);
    if (typeof conflict.default !== "boolean" || typeof conflict.mods !== "boolean") {
      throw new Error(conflict.error || "Could not check existing output. Retry when the connection is available.");
    }
    if (conflict.default || conflict.mods) {
      const locs = [];
      if (conflict.default) locs.push("the export folder");
      if (conflict.mods) locs.push("your mods folder");
      document.getElementById("confirm-overwrite-msg").textContent =
        `A mod named "${snapshot.modName}" already exists in ${locs.join(" and ")}. Replace will overwrite the matching files.`
        + (audio && conflict.companions?.length
          ? ` An audio-only PAK will remove obsolete companion files from the same set. Check ${conflict.companions.join(", ")}.`
          : "");
      const suggestion = window.AtelierExportReview && conflict.suggested_name;
      document.getElementById("confirm-overwrite-both").hidden = !suggestion;
      document.getElementById("confirm-overwrite-cancel").classList.toggle("primary", !suggestion);
      document.getElementById("confirm-overwrite-hint").hidden = !suggestion;
      document.getElementById("confirm-overwrite-name").textContent = suggestion || "";
      _pendingOverwriteConfirm = () => proceed(conflict);
      _pendingOverwriteConfirm.keepBoth = () => {
        if (!suggestion || !_exportReviewCurrent(snapshot)) {
          window.AtelierExportReview?.notice("The project or selection changed. Refresh the review before renaming.");
          return;
        }
        // Use the existing filename editor so the tray, review and any
        // Skin Swapper plan stay in sync. Nothing is built until confirmed.
        const field = document.getElementById("export-review-filename");
        field.value = suggestion;
        field.dispatchEvent(new Event("input", {bubbles: true}));
        field.focus();
        field.select();
      };
      _pendingOverwriteConfirm.cancel = () => {
        _exportReviewChecking = false; updateInstallBtn();
        window.AtelierExportReview?.cancelCheck(snapshot);
      };
      const prompt = () => {
        document.getElementById("confirm-overwrite-overlay").classList.add("active");
        document.getElementById("confirm-overwrite-cancel").focus();
      };
      if (!window.AtelierExportReview?.confirmOverwrite(snapshot, prompt)) prompt();
    } else await proceed(conflict);
  } catch (error) {
    _exportReviewChecking = false; updateInstallBtn();
    const message = error.name === "AbortError" ? "The export destination check timed out. Retry when the connection is available." : error.message;
    window.AtelierExportReview?.finish(snapshot, {ok:false, error: message});
    if (!window.AtelierExportReview) toast(_esc(message), "warning");
  } finally {
    clearTimeout(checkTimeout);
  }
}

// Project Galacta Skin Swapper is offered when the reviewed edits include a character skin mesh.
// Hero and skin come from that mesh's path, never from input; the server re-derives and checks them.
async function _skinSwapperOffer(snapshot) {
  const meshes = snapshot.included.filter(item => item.file_type === "mesh"
    && /^Characters\/\d{4}\/\d{7}\//.test(item.game_rel || ""));
  if (!meshes.length) return null;
  let status;
  try { status = await api("/api/skin_swapper/status", { project: snapshot.project }); } catch (_) {}
  if (typeof status?.available !== "boolean" || !Array.isArray(status.reasons)) {
    status = {available: false, reasons: ["Could not check Galacta availability. Choose Refresh review to try again."]};
  }
  const [, hero, skin] = meshes[0].game_rel.match(/^Characters\/(\d{4})\/(\d{7})\//);
  const skinLabel = _pathLabels[`Characters/${hero}/${skin}`] || "";
  let author = "";
  try { author = localStorage.getItem("atelier.skinSwapper.author") || ""; } catch (_) {}
  return { status, meshes, hero, skin, heroLabel: _pathLabels[`Characters/${hero}`] || "", skinLabel,
           defaults: { skinName: snapshot.modName, author } };
}

function _batchProfileItems(snapshot) {
  return [...snapshot.included, ...snapshot.excluded.filter(i => !i.selected && !_exportBlockReason(i))];
}

async function _compareProfiles(snapshot) {
  const res = await window.atelierFetch('/api/project/profiles/compare', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({mod_name:snapshot.modName, items:_batchProfileItems(snapshot).map(i => i.game_rel)}),
  }, snapshot.project);
  return res.json();
}

async function _runBatchProfileExport(snapshot) {
  if (_exportRunningCount || _exportReviewChecking || _blockExportForDrafts(snapshot)) return;
  if (!_exportReviewCurrent(snapshot)) {
    window.AtelierExportReview?.notice("The project or its edits changed. Refresh the review before exporting.");
    return;
  }
  const allExportable = _batchProfileItems(snapshot);
  if (!allExportable.length) {
    window.AtelierExportReview?.notice("No exportable project edits are available.");
    return;
  }
  await _runInstall(
    snapshot.modName,
    allExportable,
    0,
    false,
    snapshot.project,
    snapshot,
    {
      endpoint: "/api/project/export_batch",
      body: { release_kit: !!snapshot.releaseKit, profile_revision: snapshot.profileRevision },
    },
  );
}

// Expose a safe action for this exact texture, not a new filename-based navigator.
function locateExportTexture(project, snapshotItem) {
  if (project !== _activeProjectName) return null;
  const {token, game_rel} = snapshotItem;
  const item = Object.values(sidebarData).find(asset => asset.token === token
    && asset.game_rel === game_rel && asset.file_type === 'texture');
  if (!item) return null;
  return () => {
    const safeToken = CSS.escape(token);
    const row = Array.from(document.querySelectorAll(
      `#workspace-dock .workspace-slot[data-token="${safeToken}"], #sidebar-list .sb-item[data-token="${safeToken}"]`
    )).find(el => el.getClientRects().length);
    if (row) {
      if (row.tabIndex < 0) row.tabIndex = -1;
      row.focus({preventScroll:true});
      row.scrollIntoView({block:'nearest', inline:'nearest', behavior:'instant'});
    } else handleImportedFileAction(item);
  };
}

let _reviewIntent = 0;
async function doInstallMod({linkedFrom, returnToActivity} = {}) {
  if (_exportRunningCount || _exportReviewChecking) return;
  const intent = ++_reviewIntent;
  if (_blockExportForDrafts()) return;
  const snapshot = _captureExportReview();
  if (!window.AtelierExportReview) {
    toast('Review mod could not open. Reopen Atelier to check the selected files.', 'error');
    return;
  }
  const profileCount = window.AtelierTrayFilters?.profileCount(snapshot.project) || 0;
  if (!snapshot.included.length && profileCount < 2) {
    toast("Include an edit in the Mod tray before exporting.", "info");
    return;
  }
  const review = document.querySelector('#export-review-overlay.active');
  const page = document.body.dataset.page;
  const dialogs = new Set(document.querySelectorAll('.overlay.active, dialog[open]'));
  const swapper = await _skinSwapperOffer(snapshot);
  if (swapper && _sidebarRequest !== _sidebarSettled) await _sidebarRefresh;
  if (intent !== _reviewIntent || (review && !review.classList.contains('active'))) return;
  if (swapper && (document.body.dataset.page !== page ||
      [...document.querySelectorAll('.overlay.active, dialog[open]')].some(node => !dialogs.has(node)))) return;
  if ((swapper || linkedFrom) && !_exportReviewCurrent(snapshot)) {
    if (linkedFrom) window.AtelierExportReview.linksChanged(linkedFrom);
    else if (snapshot.project === _activeProjectName)
      toast('The Mod tray changed. Review the current edits again.', 'info');
    return;
  }
  window.AtelierExportReview.open(Object.freeze({...snapshot, profileCount}), {
    returnToActivity,
    confirm: reviewed => _confirmExportReview(reviewed),
    includeLinkedTextures: _includeLinkedTextures,
    dependencies: async (items, signal) => {
      const result = await api('/api/project/export_dependencies', {
        method: 'POST', project: snapshot.project, signal,
        headers: {'Content-Type': 'application/json'}, body: JSON.stringify({items}),
      });
      if (result?.ok && _sidebarRequest !== _sidebarSettled) await _sidebarRefresh;
      return result;
    },
    batchExport: reviewed => _runBatchProfileExport(reviewed),
    compareProfiles: _compareProfiles,
    coverage: async (skin, onUpdate) => {
      const result = await window.AtelierJobs.run('/api/project/coverage', {
        method:'POST', project:snapshot.project, headers:{'Content-Type':'application/json'},
        body:JSON.stringify({skin_id:skin}), onUpdate,
      });
      // An identical tray refresh can finish after the read-only binding check.
      // Let it settle before the coverage table checks the review again.
      if (result?.ok && _sidebarRequest !== _sidebarSettled) await _sidebarRefresh;
      return result;
    },
    reviewCurrent: _exportReviewCurrent,
    refresh: doInstallMod, settings: openPaths,
    locateTexture: item => locateExportTexture(snapshot.project, item),
    editFilename: (input, changed) => {
      const trayInput = document.getElementById("mod-name-input");
      input.maxLength = trayInput.maxLength;
      input.placeholder = _exportModName("", snapshot.project);
      _enforceSafeName(input);
      input.addEventListener("input", () => {
        if (snapshot.project !== _activeProjectName) return;
        trayInput.value = input.value;
        changed(_exportModName(input.value, snapshot.project));
      });
    },
    rememberDestination: copyToMods => { _copyToMods = copyToMods; },
    decideInstall: async (token, install) => {
      const result = await api('/api/install_mod/confirm', {
        project: snapshot.project, method: 'POST', body: JSON.stringify({token, install}),
      });
      if (result.installed_dir && snapshot.project === _activeProjectName) setStatus(`Installed → ${result.installed_dir}`);
      return result;
    },
    skinSwapper: swapper && {
      ...swapper,
      plan: (options, modName) => api("/api/skin_swapper/plan", {
        project: snapshot.project, method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mod_name: modName, ...options }),
      }),
      build: (options, reviewed) => {
        try { localStorage.setItem("atelier.skinSwapper.author", options.author || ""); } catch (_) {}
        return _confirmExportReview(reviewed, { endpoint: "/api/skin_swapper/build", body: options });
      },
    },
    reveal: async () => {
      try {
        const result = await api("/api/open_export_folder", {project: snapshot.project, method:"POST", body:"{}"});
        if (!result.ok) window.AtelierExportReview.notice(result.error || "Could not open the export folder.");
      } catch (error) { window.AtelierExportReview.notice(error.message); }
    },
  }, undefined, linkedFrom);
}

function _cancelOverwriteConfirm() {
  document.getElementById("confirm-overwrite-overlay").classList.remove("active");
  _pendingOverwriteConfirm?.cancel?.();
  _pendingOverwriteConfirm = null;
}
document.getElementById("confirm-overwrite-cancel").addEventListener("click", _cancelOverwriteConfirm);
document.getElementById("confirm-overwrite-both").addEventListener("click", () => {
  const keepBoth = _pendingOverwriteConfirm?.keepBoth;
  _cancelOverwriteConfirm();
  keepBoth?.();
});
document.getElementById("confirm-overwrite-overlay").addEventListener("click", e => {
  if (e.target.id === "confirm-overwrite-overlay") _cancelOverwriteConfirm();
});
document.getElementById("confirm-overwrite-overlay").addEventListener("keydown", e => {
  if (e.defaultPrevented || e.key !== "Escape") return;
  e.preventDefault(); e.stopPropagation(); _cancelOverwriteConfirm();
});
document.getElementById("confirm-overwrite-ok").addEventListener("click", async () => {
  document.getElementById("confirm-overwrite-overlay").classList.remove("active");
  const fn = _pendingOverwriteConfirm;
  _pendingOverwriteConfirm = null;
  if (fn) await fn();
});

document.getElementById("install-btn").addEventListener("click", doInstallMod);
document.getElementById("tray-include-all").addEventListener("click", toggleSelectAll);

// The workspace's Your mod dock is another view of this tray: same edits, same Delete-to-trash
// with Undo, same export review. It never keeps a list of its own.
window.AtelierModTray = {
  items: () => Object.values(sidebarData).map(item => ({...item})),
  toggleSelected: _toggleTrayInclusion,
  // Resolves true once the edit has left the project (the user can still cancel the confirm).
  restore: async token => {
    const project = _activeProjectName;
    await clearImported(token);
    return project===_activeProjectName && !sidebarData[token];
  },
  review: doInstallMod,
  preview: item => handlerFor(item.file_type).preview
    ? `/api/preview?token=${encodeURIComponent(item.token)}&game_rel=${encodeURIComponent(item.game_rel)}` : '',
};

// ── clear individual / clear all ──────────────────────────────────────────────

function _trashUndo(result, project, message, exactItem) {
  const notice = toast(message, 'info', 10000, result.entry || '');
  if (!result.entry) return;
  const undo = document.createElement('button');
  undo.className = 'btn toast-undo'; undo.textContent = 'Undo';
  undo.addEventListener('click', async event => {
    event.stopPropagation();
    if (undo.disabled) return;
    undo.disabled = true;
    try {
      const restored = await api('/api/restore_imported', {
        project, method: 'POST', headers: {'Content-Type':'application/json'},
        body: JSON.stringify({entry:result.entry}),
      });
      if (restored.game_rels?.length) window.AtelierMaterialBall?.invalidate(project);
      if (project === _activeProjectName && restored.game_rels?.length) {
        const loaded = await loadSidebar();
        if (loaded && restored.ok && exactItem && project === _activeProjectName &&
            restored.game_rels.includes(exactItem.game_rel)) {
          const hits = Object.values(sidebarData).filter(item =>
            item.game_rel === exactItem.game_rel && item.file_type === exactItem.file_type);
          if (hits.length === 1) for (const row of document.querySelectorAll('#sidebar-list .sb-item, .workspace-slot')) {
            if (row.dataset.token !== String(hits[0].token) || !row.getClientRects().length) continue;
            const viewport = row.closest('#sidebar-list, #workspace')?.getBoundingClientRect();
            const b = row.getBoundingClientRect();
            if (viewport && b.bottom > viewport.top && b.top < viewport.bottom)
              window.AtelierAIMotion?.pulseClass(row, 'is-confirmed-tray-undo', 380);
          }
        }
        await renderGrid();
      }
      if (restored.ok) { notice.remove(); toast('Edits restored', 'success'); }
      else { undo.disabled = false; toast(restored.error || 'Could not restore edits', 'warning', 6000); }
    } catch (error) { undo.disabled = false; toast(error.message, 'warning'); }
  });
  notice.append(undo);
}

async function clearImported(token, skipConfirm) {
  const item = sidebarData[token];
  if (!item) return;
  if (skipConfirm) {
    await performClearImported(item);
    return;
  }
  const ft   = item.file_type || "asset";
  const kind = ft.charAt(0).toUpperCase() + ft.slice(1);
  if (await _confirmAction(`Move your edits to "${item.name}" to the project trash for 7 days?`, `Delete ${kind}?`, 'Delete'))
    await performClearImported(item);
}

async function performClearImported(item) {
  const project = _activeProjectName;
  try {
    const res = await api("/api/delete_imported", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_rel: item.game_rel }),
    });
    if (res.ok) {
      if (['material', 'texture'].includes(item.file_type)) window.AtelierMaterialBall?.invalidate(project);
      if (project !== _activeProjectName) return;
      delete sidebarData[item.token];
      window.AtelierEmptyAssetsUI?.confirmed(project, Object.keys(sidebarData).length);
      renderSidebar();
      _trashUndo(res, project, `Deleted: ${item.name}`, item);
      renderGrid().catch(() => {});
    } else {
      toast(`Delete failed: ${res.error}`, "warning");
    }
  } catch (e) {
    toast(`Error: ${e.message}`, "warning");
  }
}

async function confirmedAction(action, project) {
  const grant = await api("/api/confirm_action", {project, method: "POST", body: JSON.stringify({action})});
  if (!grant.ok || !grant.confirmation) throw new Error(grant.error || "Please confirm this action again.");
  return api(action, {project, method: "POST", body: JSON.stringify({confirmation: grant.confirmation})});
}

async function removeAllEdits() {
  const project = _activeProjectName;
  const count = Object.keys(sidebarData).length;
  if (!count) return;
  if (!(await _confirmAction(`All ${count} edited asset${count !== 1 ? "s" : ""} will be moved to the project trash for 7 days. The project keeps at most 20 trash entries.`, 'Remove all edits?', 'Remove all'))) return;
  if (project !== _activeProjectName) return;
  try {
    const res = await confirmedAction("/api/delete_all_imported", project);
    if (res.ok) {
      window.AtelierMaterialBall?.invalidate(project);
      if (project !== _activeProjectName) return;
      sidebarData = {};
      window.AtelierEmptyAssetsUI?.confirmed(project, 0);
      renderSidebar();
      _trashUndo(res, project, `Deleted ${res.deleted} edited asset${res.deleted !== 1 ? "s" : ""}`);
      renderGrid().catch(() => {});
    } else {
      toast(`Delete failed: ${res.error}`, "warning");
    }
  } catch (e) {
    toast(`Error: ${e.message}`, "warning");
  }
}

window.applySelectionProfile = function applySelectionProfile(name, entry, assets = Object.values(sidebarData)) {
  const desel = new Set(entry?.deselected || []);
  for (const item of assets) {
    if (sidebarData[item.token] !== item) continue;
    item.selected = !desel.has(item.game_rel);
  }
  const input = document.getElementById("mod-name-input");
  if (input) input.value = entry?.mod_name || "";
  renderSidebar();
  saveSelection();
  toast(`Applied profile “${name}”`, "success");
};

document.getElementById("tray-menu-btn").addEventListener("click", e => {
  const project = _activeProjectName;
  const items = [{icon:'plus', label:'Add custom asset…', action:openCustomAsset}];
  if (window.AtelierSMapsUI?.canProcess()) {
    items.push({icon:'sparkles', label:'Process S maps', title:AtelierSMapsUI.hint,
      action:() => { if (project === _activeProjectName) processSMaps(); }});
  }
  const bulk = [];
  const included = new Set(Object.values(sidebarData).filter(item => item.selected).map(item => item.file_type));
  function batch(label, icon, ...types) {
    if (!types.some(type => included.has(type))) return;
    bulk.push({label, icon, action:() => {
      if (project !== _activeProjectName || !_bulkEditsReady()) return;
      const selection = _bulkTypeSelection(...types);
      if (selection.edited.length) AtelierBulkEdit.open(selection, project, {kind:types[0], source:'edited'});
    }});
  }
  batch('Materials…', 'palette', 'material');
  batch('VFX and curves…', 'sparkles', 'vfx', 'curve');
  batch('Widgets…', 'layers', 'widget');
  if (bulk.length) items.push({icon:'layers', label:'Bulk edit', children:bulk});
  const shown = window.AtelierTrayFilters?.selectionActions() || [];
  if (shown.length) items.push('sep', ...shown);
  items.push('sep',
    { icon: "palette", label: "Looks & themes…", action: () => window.AtelierHeroThemes?.open() },
    { icon: "link-2", label: "Linked colours…", action: () => window.AtelierLinkedColours.open() },
    { icon: "layers", label: "Selection profiles…", action: () => window.AtelierTrayFilters?.openProfiles() },
    { icon: "rotate-ccw", label: "Recently deleted…", action: () => window.AtelierTrash?.open() },
  );
  if (Object.keys(sidebarData).length) {
    items.push("sep");
    items.push({ icon: "trash-2", label: "Remove all edits…", danger: true, action: removeAllEdits });
  }
  _ctxShow({ preventDefault: () => e.preventDefault(), stopPropagation: () => e.stopPropagation(),
    currentTarget: e.currentTarget }, items);
});

// ── pak index warnings ───────────────────────────────────────────────────────
// A container that fails to parse is invisible in the browser — its assets are simply absent.
// Report it once per session so an empty tree is explainable instead of mysterious.
let _indexWarnShown = false;
async function checkIndexWarnings() {
  if (_indexWarnShown) return;
  try {
    const res = await api("/api/index_warnings");
    if (!res.failed || !res.failed.length) return;
    _indexWarnShown = true;
    const names = res.failed.map(f => f.container).join(", ");
    const notice=toast(`${res.failed.length} pak container(s) could not be read: ${names}. ` +
          `Assets inside them are missing — check the AES key in Settings.`, "warning", 14000);
    const settings=document.createElement('button');settings.className='btn toast-undo';settings.textContent='Settings';settings.addEventListener('click',event=>{event.stopPropagation();notice.remove();openPaths();});notice.append(settings);
    window.AtelierSurfaces?.indexFailure(notice);
  } catch (e) {}
}

// ── higher-resolution textures became available ──────────────────────────────
// Repair each project's smaller imports once per session. The server preserves paint and backs
// up the old PNG before publishing a larger one. Failed repairs never replace the saved edit.
const _staleMipChecked = new Set();
async function checkStaleMips() {
  const project = _activeProjectName;
  if (_staleMipChecked.has(project)) return;
  _staleMipChecked.add(project);
  let progress;
  try {
    const res = await api("/api/stale_mips");
    if (project !== _activeProjectName || !res.ok || !res.count) return;
    progress = toastSpinner('Updating textures to the available resolution…');
    const result = await AtelierJobs.run('/api/refresh_texture_mips', {project, method:'POST',
      headers:{'Content-Type':'application/json'},body:'{}'});
    if (project !== _activeProjectName) { progress.remove(); return; }
    if (!result.ok) throw new Error(result.error || 'Texture refresh failed');
    for (const item of result.repaired || []) refreshEditedTexture(item.game_rel, Object.values(sidebarData).find(i=>i.game_rel===item.game_rel)?.token);
    const count = result.repaired?.length || 0;
    if (result.skipped?.length) progress.resolve(`${count ? count+' texture(s) updated. ' : ''}Some textures could not be refreshed safely; saved edits are intact. ${result.skipped[0].reason}`, 'warning', 14000);
    else progress.resolve(`${count} texture(s) updated. Painted areas preserved; smaller originals backed up.`, 'success');
  } catch (error) {
    if (progress) progress.resolve(`Texture refresh: ${error.message}. Saved edits are intact.`, 'warning');
    else _staleMipChecked.delete(project);
  }
}

// ── prereq check ─────────────────────────────────────────────────────────────
let _prereqGeneration = 0;
async function checkPrereqs() {
  const request = ++_prereqGeneration;
  try {
    const res = await api("/api/prereqs");
    if (request !== _prereqGeneration || !Array.isArray(res.issues)) return;
    const errors = res.issues.filter(issue => issue.level === 'error').map(issue => issue.message);
    document.getElementById('setup-issues-detail').textContent = errors.join('\n');
    const issueBanner = document.getElementById('setup-issues');
    if (window.AtelierPolish?.bannerToggle) window.AtelierPolish.bannerToggle(issueBanner, errors.length > 0);
    else issueBanner.hidden = !errors.length;
    for (const issue of res.issues) {
      if (issue.level === 'error') continue;
      const warning = issue.level === 'warning';
      toast(issue.message, warning ? 'warning' : 'info', warning ? 10000 : 6000);
    }
  } catch (_) { /* Optional discovery never hides a project. */ }
}
document.getElementById('setup-issues-open').addEventListener('click', () =>
  openPaths({field: 'setup-path', onSave: () => void checkPrereqs()}));
document.getElementById('setup-issues-dismiss').addEventListener('click', () => {
  const issueBanner = document.getElementById('setup-issues');
  if (window.AtelierPolish?.bannerToggle) window.AtelierPolish.bannerToggle(issueBanner, false);
  else issueBanner.hidden = true;
  document.getElementById('menu-btn').focus();
});

// First-run setup, content mounts & native tool settings live in gui/setup-settings.js.

// ── sidebar resize ────────────────────────────────────────────────────────────
{
  const handle  = document.getElementById("sidebar-resize");
  const sidebar = document.getElementById("sidebar");
  let dragging = false, startX = 0, startW = 0;

  // Toasts sit just left of the tray (see #toast-area), so they never cover its export controls.
  const syncTrayWidth = () => document.documentElement.style.setProperty("--sidebar-w", sidebar.offsetWidth + "px");
  if (window.ResizeObserver) new ResizeObserver(syncTrayWidth).observe(sidebar);
  syncTrayWidth();

  handle.addEventListener("mousedown", e => {
    dragging = true;
    startX   = e.clientX;
    startW   = sidebar.offsetWidth;
    handle.classList.add("dragging");
    document.body.style.userSelect = "none";
    document.body.style.cursor     = "col-resize";
    e.preventDefault();
  });

  document.addEventListener("mousemove", e => {
    if (!dragging) return;
    const newW = Math.min(520, Math.max(240, startW + (startX - e.clientX)));
    sidebar.style.width = newW + "px";
  });

  document.addEventListener("mouseup", () => {
    if (!dragging) return;
    dragging = false;
    handle.classList.remove("dragging");
    document.body.style.userSelect = "";
    document.body.style.cursor     = "";
  });
}

// Context menu & per-asset export options live in gui/context-menu-texopts.js.

// ── USMAP update check ────────────────────────────────────────────────────────
async function checkUsmapUpdate() {
  try { await api("/api/usmap_update_check", {method: "POST"}); } catch (_) {}
}

// ── update check ──────────────────────────────────────────────────────────────
async function acknowledgeUpdateStartup() {
  try {
    const status = await api("/api/update_ready");
    if (status?.required) await api("/api/update_ready", { method: "POST" });
  } catch (_) {}
}

function _fmtMB(bytes) {
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
  return (bytes / (1024 * 1024)).toFixed(1) + " MB";
}
function _showUpdatePanel(id) {
  ["update-confirm", "update-downloading", "update-ready", "update-error"].forEach(p => {
    document.getElementById(p).style.display = p === id ? "flex" : "none";
  });
}

// Keep both notices reachable after dismissal or an interrupted launch.
let _availableAppUpdate = null;
function updateMenuNotice() {
  const menu = document.getElementById('menu-btn');
  const notes = window.AtelierChangelog?.unread();
  if (notes) menu.dataset.notes = notes; else delete menu.dataset.notes;
  if (_availableAppUpdate) menu.dataset.update = _availableAppUpdate.tag;
  else delete menu.dataset.update;
  const description = [
    _availableAppUpdate && 'Update available: ' + _availableAppUpdate.tag,
    notes && 'New release notes: ' + notes,
  ].filter(Boolean).join('. ');
  if (description) {
    menu.title = description;
    menu.setAttribute('aria-description', description);
  } else {
    menu.removeAttribute('title');
    menu.removeAttribute('aria-description');
  }
}

let _appUpdateRequest = null;
function requestAppUpdate() {
  if (!_appUpdateRequest) {
    _appUpdateRequest = api("/api/update_check")
      .catch(() => ({ check_failed: true }))
      .finally(() => { _appUpdateRequest = null; });
  }
  return _appUpdateRequest;
}

let _manualAppUpdate = false;
async function openAppUpdate(offer) {
  if (_manualAppUpdate || document.getElementById("update-overlay").classList.contains("active")) return;
  _manualAppUpdate = true;
  try { await checkUpdate(offer || requestAppUpdate(), true); }
  finally { _manualAppUpdate = false; }
}

// Each launch checks again. Later leaves a shortcut for this session without
// skipping a version or changing the separately updated modding tools.
async function checkUpdate(pending, userRequested = false) {
  const overlay = document.getElementById("update-overlay");
  const opener = document.activeElement;
  const info = await pending;
  if (typeof info?.available !== "boolean" || info.check_failed) {
    if (userRequested) toast("Could not check for Atelier updates. Try again.", "error");
    return false;
  }
  _availableAppUpdate = info.available ? info : null;
  updateMenuNotice();
  if (!userRequested) return _availableAppUpdate;
  if (!info.available) {
    toast("Atelier is up to date.", "success");
    return false;
  }
  // A delayed manual check may finish after the person resumed another task.
  // Keep the offer, but never queue a surprise dialog behind that task.
  if (document.activeElement !== opener || document.hidden ||
      document.querySelector('.overlay.active:not(.mounted), dialog[open]')) return false;
  overlay.classList.add("active");

  const tag = document.getElementById("update-tag");
  const now = document.getElementById("update-now");
  tag.textContent = info.tag;
  // Source builds and unsupported installations only open the release page.
  now.innerHTML = info.manual
    ? '<i data-lucide="external-link" size="14"></i> Open release page'
    : '<i data-lucide="download" size="14"></i> Download update';
  tag.nextSibling.textContent = info.manual ? " is available to download." : " is ready to install.";
  _showUpdatePanel(info.ready ? "update-ready" : "update-confirm");
  lucide.createIcons();
  document.getElementById(info.ready ? "update-restart-later" : "update-later").focus();

  return new Promise(resolve => {
    let closed = false;
    const dismiss = () => {
      if (closed) return;
      closed = true;
      now.disabled = false;
      overlay.removeEventListener("keydown", escape);
      overlay.classList.remove("active");
      document.getElementById("menu-btn")?.focus();
      resolve(false);
    };
    const escape = event => {
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      event.preventDefault(); event.stopPropagation();
      if (document.getElementById('update-downloading').style.display === 'none' &&
          !document.getElementById('update-restart').disabled) dismiss();
    };
    overlay.addEventListener("keydown", escape);
    const failed = message => {
      document.getElementById("update-error-message").textContent = message || "Could not download the update. Check your connection and try again.";
      _showUpdatePanel("update-error");
      document.getElementById("update-error-ok").focus();
    };
    document.getElementById("update-restart-later").onclick = dismiss;
    document.getElementById("update-restart").onclick = async () => {
      const button = document.getElementById("update-restart");
      button.disabled = true;
      try {
        const result = await api("/api/update_apply", { method: "POST" });
        if (!result?.ok) throw new Error(result?.error || "Could not restart Atelier.");
      } catch (error) { failed(error.message); button.disabled = false; }
    };
    document.getElementById("update-later").onclick = dismiss;
    document.getElementById("update-error-ok").onclick = dismiss;
    if (info.manual) {
      now.onclick = async () => {
        now.disabled = true;
        let result;
        try { result = await api("/api/update_open_release", { method: "POST" }); } catch {}
        if (closed) return;
        now.disabled = false;
        if (result?.ok) dismiss();
        else failed(result?.error || "Could not open the release page. Try again.");
      };
      return;
    }
    now.onclick = async () => {
      _showUpdatePanel("update-downloading");
      document.getElementById("update-downloading").focus();
      const fill  = document.getElementById("update-dl-fill");
      const label = document.getElementById("update-dl-label");
      fill.style.width = "0%";
      label.textContent = "Starting…";
      try {
        const result = await api("/api/update_download", { method: "POST" });
        if (!result?.ok) throw new Error(result?.error || "Could not start the download.");
      } catch (error) { failed(error.message); return; }
      const poll = async () => {
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 15000);
        let s, p;
        try {
          const opts = {signal: controller.signal};
          [s, p] = await Promise.all([api("/api/update_status", opts), api("/api/update_progress", opts)]);
        } catch {
          // Losing the status stream must not leave "Downloading…" up with no way out.
          failed();
          return;
        } finally {
          clearTimeout(timeout);
          controller.abort();
        }
        if (p.total > 0) {
          fill.style.width = p.pct + "%";
          label.textContent = `${_fmtMB(p.bytes)} / ${_fmtMB(p.total)}  (${p.pct}%)`;
        }
        if (s.state === "error") {
          failed(s.error);
          return;
        }
        if (s.state === "ready") {
          _availableAppUpdate = {...info, ready: true};
          _showUpdatePanel("update-ready");
          document.getElementById("update-restart-later").focus();
          return;
        }
        setTimeout(poll, 300);
      };
      setTimeout(poll, 300);
    };
  });
}

// ── project picker ────────────────────────────────────────────────────────────
let _projPickerResolve  = null;
let _projNameCtx        = null;
let _projNameBusy       = false;
let _projNameOpener     = null;
let _projDeleteNames    = null;   // the names the delete confirmation is holding
let _projDeleteOpener   = null;
let _projExportNames    = null;   // …and the export one

const _SAFE_NAME_RE = /[/\\:*?"<>|]/g;
function _enforceSafeName(input) {
  input.addEventListener("input", () => {
    const clean = input.value.replace(_SAFE_NAME_RE, "");
    if (clean !== input.value) input.value = clean;
  });
}
_enforceSafeName(document.getElementById("proj-name-input"));
_enforceSafeName(document.getElementById("mod-name-input"));

async function checkProject(onReady = () => {}) {
  const res = await api("/api/projects");
  const active = res.projects?.find(p => p.name === res.active);
  if (active && !active.metadata_error) {
    _applyActiveProject(res.active);
    await window.AtelierWorkspace?.library({closed:true});
    onReady();
    return;
  }
  return new Promise(resolve => {
    _projPickerResolve = resolve;
    _renderProjectPicker(res.projects || []);
    document.getElementById("project-overlay").classList.add("active");
    document.getElementById("proj-new-btn").focus();
    if (active?.metadata_error) _projStatus(active.name, ": " + active.metadata_error, "fault");
    onReady();
  });
}

function _relTime(mtime) {
  const diff = Math.floor(Date.now() / 1000 - mtime);
  if (diff < 60)         return "just now";
  if (diff < 3600)       return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400)      return `${Math.floor(diff / 3600)}h ago`;
  if (diff < 86400 * 7)  return `${Math.floor(diff / 86400)}d ago`;
  return new Date(mtime * 1000).toLocaleDateString();
}

let _projAll = [];               // every project, unfiltered — the search box filters this list
let _projSel      = new Set();   // names ticked for a bulk action
let _projLastName = null;        // anchor for shift-click ranges
let _projView     = _store.get("atelier.projView") === "list" ? "list" : "grid";

function _projSearchValue() {
  const el = document.getElementById("proj-search");
  return el ? el.value.trim().toLowerCase() : "";
}

function projSearch() {
  // re-render from the cached list; no server round-trip, the picker already has everything
  _renderProjectPicker(_projAll, true);
}

// The rows the picker is showing right now — what a shift-range runs over, and the only projects
// a selection may contain: filtering something out drops it from the selection too, so a bulk
// delete can never reach a project the user cannot see.
function _projVisible() {
  const q = _projSearchValue();
  return q ? _projAll.filter(p => (p.name || "").toLowerCase().includes(q)) : _projAll;
}

function setProjView(view) {
  _projView = view === "list" ? "list" : "grid";
  _store.set("atelier.projView", _projView);
  _renderProjectPicker(_projAll, true);
}

function projSelClear() {
  _projSel.clear();
  _projLastName = null;
  _renderProjectPicker(_projAll, true);
}

function _projSelClick(name, e) {
  const names = _projVisible().map(p => p.name);
  if (e && e.shiftKey && _projLastName) {
    const a = names.indexOf(_projLastName), b = names.indexOf(name);
    if (a >= 0 && b >= 0) for (let i = Math.min(a, b); i <= Math.max(a, b); i++) _projSel.add(names[i]);
  } else {
    if (_projSel.has(name)) _projSel.delete(name);
    else _projSel.add(name);
    _projLastName = name;
  }
  _renderProjectPicker(_projAll, true);
}

// Right-clicking a project inside the selection acts on the whole selection; right-clicking one
// outside it acts on that project alone, without disturbing what is ticked.
function _ctxItemsProject(proj) {
  const names = _projSel.has(proj.name) ? [..._projSel] : [proj.name];
  const n     = names.length;
  const items = [];
  if (n === 1) {
    items.push({ icon: "folder-open", label: "Open", action: () => _selectProject(proj.name) });
    items.push({ icon: "pencil", label: "Rename…", action: () => _projRename(proj) });
    items.push({ icon: "copy", label: "Duplicate…", action: () => _projDuplicate(proj) });
    items.push("sep");
  }
  items.push({ icon: "package", label: n === 1 ? "Export…" : `Export ${n} projects…`,
               action: () => _projExportConfirm(names) });
  items.push({ icon: "trash-2", danger: true, label: n === 1 ? "Delete…" : `Delete ${n} projects…`,
               action: () => _projDeleteConfirm(names) });
  return items;
}

function _projRename(proj) {
  _showProjNameModal({
    title: "Rename project", value: proj.name, okLabel: "Rename",
    action: async newName => {
      await _flushSelection(proj.name);
      const filename = document.getElementById('mod-name-input').value;
      const customFilename = _activeProjectName===proj.name && filename && filename!==proj.name;
      const r = await api("/api/project/rename", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ old_name: proj.name, new_name: newName }),
      });
      if (!r.ok) throw Error(r.error || 'Could not rename the project.');
      window.AtelierMaterialBall?.invalidate(proj.name);
      window.AtelierMaterialBall?.invalidate(newName);
      window.AtelierRoster?.moveBookmark(proj.name, newName);
      await _projRefresh();
      if (customFilename && _activeProjectName===newName) document.getElementById('mod-name-input').value=filename;
    },
  });
}

function _projDuplicate(proj) {
  _showProjNameModal({
    title: "Duplicate project", value: `Copy of ${proj.name}`, okLabel: "Duplicate",
    action: async newName => {
      await _flushSelection(proj.name);
      const r = await api("/api/project/duplicate", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: proj.name, new_name: newName }),
      });
      if (!r.ok) throw Error(r.error || 'Could not duplicate the project.');
      window.AtelierMaterialBall?.invalidate(newName);
      await _projRefresh();
    },
  });
}

// Re-read the list from the server, keeping the search query and whatever is still selectable
async function _projRefresh() {
  const res = await api("/api/projects");
  _projAll = res.projects || [];
  if (res.active !== undefined && res.active !== _activeProjectName) _applyActiveProject(res.active || '');
  document.getElementById('page-library').disabled=!_activeProjectName;
  [..._projSel].forEach(n => { if (!_projAll.some(p => p.name === n)) _projSel.delete(n); });
  _renderProjectPicker(_projAll, true);
  return res;
}

// Project actions report their results in the picker. Names are always text.
function _projStatus(name, rest = "", kind = "") {
  const el = document.getElementById("proj-status");
  if (!el) return;
  el.dataset.kind = kind;
  el.textContent = "";
  if (!name && !rest) return;
  if (name) { const strong = document.createElement("b"); strong.textContent = name; el.appendChild(strong); }
  const tail = document.createElement("span");
  tail.textContent = rest;
  el.appendChild(tail);
}

function _renderProjectPicker(projects, keepQuery) {
  const grid = document.getElementById("proj-grid");
  const focused = document.activeElement, focusedCard = focused?.closest('#proj-grid [data-name]');
  const focusedName = focusedCard?.dataset.name, scrollTop = grid.scrollTop;
  const focusedControl = focused?.matches('.proj-check input') ? '.proj-check input'
    : focused?.dataset.action ? `[data-action="${focused.dataset.action}"]` : null;
  const restoreFocus = () => {
    if (!keepQuery || !focusedCard) return;
    const card = [...grid.children].find(node => node.dataset.name === focusedName);
    const next = card && (focusedControl ? card.querySelector(focusedControl) : card);
    // Focusing the card first reveals its keyboard actions, including an unticked checkbox.
    card?.focus({preventScroll:true});
    const search = document.getElementById('proj-search');
    (next || (search.getClientRects().length ? search : grid.querySelector('[data-name]')) ||
      document.querySelector('#project-overlay .proj-modal')).focus({preventScroll:true});
    grid.scrollTop = scrollTop;
  };
  if (!keepQuery) {
    _projStatus("");
    _projAll = projects;
    _projSel.clear();
    _projLastName = null;
    const el = document.getElementById("proj-search");
    if (el) el.value = "";
  }
  grid.innerHTML = "";
  const all = _projAll.length ? _projAll : projects;
  if (all.length < 2) document.getElementById('proj-search').value = '';
  const q = _projSearchValue();
  document.getElementById('proj-close').hidden=!all.some(project=>project.name===_activeProjectName);
  document.getElementById('proj-toolbar').style.display=all.length?'':'none';
  projects = q ? all.filter(p => (p.name || "").toLowerCase().includes(q)) : all;
  const search = document.getElementById("proj-search-row");
  if (search) search.style.display = all.length > 1 ? "" : "none";   // pointless with one project
  const count = document.getElementById("proj-count");
  if (count) { count.textContent = String(all.length); count.hidden = !all.length; }
  for (const v of ["grid", "list"]) {
    const btn = document.getElementById("proj-view-" + v);
    if (btn) { btn.classList.toggle("on", _projView === v); btn.setAttribute('aria-pressed',String(_projView === v)); }
  }
  // a project filtered out of view is out of the selection too
  const visible = new Set(projects.map(p => p.name));
  if (!visible.has(_projLastName)) _projLastName = null;
  [..._projSel].forEach(n => { if (!visible.has(n)) _projSel.delete(n); });
  _renderProjSelBar();
  grid.className = _projView === "list" ? "proj-list-mode" : "proj-grid-mode";
  if (!projects.length) {
    grid.innerHTML = q
      ? `<div class="proj-empty" data-empty-art="search"><i data-lucide="search-x" size="40"></i><div>No project matches “${_esc(q)}”.</div></div>`
      : '<div class="proj-empty" data-empty-art="projects"><i data-lucide="folder-plus" size="40"></i><div>No projects yet. Create one to get started.</div></div>';
    lucide.createIcons({ nodes: [grid] });
    restoreFocus();
    return;
  }
  const cardMetaMap = _readAllProjectCardMeta();
  if (_activeProjectName) {
    const liveMeta = _extractProjectCardMeta(Object.values(sidebarData));
    if (liveMeta) cardMetaMap[_activeProjectName] = liveMeta;
  }
  projects.forEach(proj => {
    const card = document.createElement("div");
    const sel  = _projSel.has(proj.name);
    const active = proj.name === _activeProjectName;
    const cardMeta = proj.asset_count ? cardMetaMap[proj.name] : null;
    card.className = (_projView === "list" ? "proj-row" : "proj-card") + (sel ? " sel" : "") + (active ? " is-active" : "");
    card.dataset.name = proj.name;
    card.tabIndex = 0;
    card.setAttribute("aria-label", `${proj.name}, ${proj.asset_count === 1 ? "1 asset" : `${proj.asset_count} assets`}`);
    const assetTxt  = proj.asset_count === 1 ? "1 asset" : `${proj.asset_count} assets`;
    const thumbUrl  = `/api/project/thumb?project=${encodeURIComponent(proj.name)}&_t=${proj.mtime}`;
    const check = `<div class="proj-check" title="Select"><input type="checkbox" aria-label="Select ${_esc(proj.name)}" ${sel ? "checked" : ""}></div>`;
    const activeBadge = active ? '<span class="proj-active-badge">Active</span>' : '';
    const recent = String(proj.recent_costume || proj.recent_edit?.split('/').pop() || '');
    const fallback = recent || (proj.asset_count ? 'Project edits' : 'No edits yet');
    const thumb = `<div class="proj-thumb">
      <i data-lucide="folder" size="${_projView === 'list' ? 18 : 40}" class="proj-thumb-icon folder-icon"></i>
      ${_projView === "list" ? "" : `<span class="proj-recent" title="${_esc(recent)}">${_esc(fallback)}</span>`}
      ${_projView === "list" ? "" : activeBadge}
    </div>`;
    const actions = `
      <div class="proj-actions">
        <button class="proj-action-btn" title="Rename" data-action="rename"><i data-lucide="pencil" size="13"></i></button>
        <button class="proj-action-btn" title="Duplicate" data-action="duplicate"><i data-lucide="copy" size="13"></i></button>
        <button class="proj-action-btn danger" title="Delete" data-action="delete"><i data-lucide="trash-2" size="13"></i></button>
      </div>`;
    const name = `<div class="proj-name" title="${_esc(proj.name)}">${_esc(proj.name)}</div>`;
    // same parts either way: the list spreads the two meta fields into their own columns, the
    // card stacks them under the name
    card.innerHTML = _projView === "list"
      ? `${check}${thumb}
         <div class="proj-body">${name}</div>
         ${activeBadge}
         <div class="proj-meta proj-col-assets">${assetTxt}</div>
         <div class="proj-meta proj-col-time">${_relTime(proj.mtime)}</div>
         ${actions}`
      : `${check}${thumb}
         <div class="proj-body">
           ${name}
           <div class="proj-meta">${proj.asset_count === 1 ? "1 edit" : `${proj.asset_count} edits`} &middot; ${_relTime(proj.mtime)}</div>
         </div>
         ${actions}`;
    const thumbHost = card.querySelector('.proj-thumb');
    const folderIcon = thumbHost?.querySelector('.proj-thumb-icon');
    const showArt = () => {
      thumbHost.classList.add('has-art');
      if (folderIcon) folderIcon.style.display = 'none';
    };
    const attachCoverArt = () => {
      if (!thumbHost || !cardMeta?.targets?.length) return;
      const targets = cardMeta.targets;
      if (_projView === 'list') {
        const first = targets[0];
        const cover = document.createElement('img');
        cover.className = 'proj-cover-single'; cover.alt = ''; cover.loading = 'lazy'; cover.decoding = 'async';
        const urls = [first.skin && `/api/catalogue/icon/${encodeURIComponent(first.skin)}`, `/api/catalogue/hero/${encodeURIComponent(first.hero)}/avatar`, `/api/catalogue/thumbnail/${encodeURIComponent(first.skin || first.hero)}`].filter(Boolean);
        cover.onload = showArt;
        cover.onerror = () => { if (urls.length) cover.src = urls.shift(); else cover.remove(); };
        cover.src = urls.shift();
        thumbHost.prepend(cover);
        return;
      }
      const coverWrap = document.createElement('div');
      coverWrap.className = targets.length > 1 ? `proj-cover-mosaic is-count-${targets.length}` : 'proj-cover-layer';
      coverWrap.setAttribute('aria-hidden', 'true');
      let loadedCount = 0;
      for (const target of targets) {
        const img = document.createElement('img');
        img.alt = ''; img.loading = 'lazy'; img.decoding = 'async';
        const urls = [
          target.skin && `/api/catalogue/thumbnail/${encodeURIComponent(target.skin)}`,
          `/api/catalogue/thumbnail/${encodeURIComponent(target.hero)}`,
          `/api/catalogue/hero/${encodeURIComponent(target.hero)}/avatar`,
        ].filter(Boolean);
        img.onload = () => { loadedCount++; showArt(); };
        img.onerror = () => { if (urls.length) img.src = urls.shift(); else { img.remove(); if (!coverWrap.childElementCount) coverWrap.remove(); } };
        img.src = urls.shift();
        coverWrap.append(img);
      }
      if (coverWrap.childElementCount) thumbHost.prepend(coverWrap);
    };
    if (proj.asset_count && thumbHost) {
      const texImg = document.createElement('img');
      texImg.className = 'proj-tex-thumb'; texImg.alt = ''; texImg.loading = 'lazy';
      texImg.onload = showArt;
      texImg.onerror = () => { texImg.remove(); attachCoverArt(); };
      texImg.src = thumbUrl;
      thumbHost.prepend(texImg);
      if (_projView !== 'list' && cardMeta) {
        const firstHero = cardMeta.targets?.[0]?.hero;
        if (firstHero) {
          const emblem = document.createElement('img');
          emblem.className = 'proj-cover-emblem'; emblem.alt = ''; emblem.loading = 'lazy'; emblem.decoding = 'async';
          emblem.setAttribute('aria-hidden', 'true');
          emblem.onerror = () => emblem.remove();
          emblem.src = `/api/catalogue/hero/${encodeURIComponent(firstHero)}/logo`;
          thumbHost.append(emblem);
        }
        if (cardMeta.colors?.length) {
          const bar = document.createElement('div');
          bar.className = 'proj-cover-palette'; bar.setAttribute('aria-hidden', 'true');
          for (const hex of cardMeta.colors) {
            const swatch = document.createElement('span');
            swatch.style.background = hex;
            bar.append(swatch);
          }
          thumbHost.append(bar);
        }
      }
    }
    const pillsEl = _projectTypePillsEl(cardMeta?.counts, _projView === 'list' ? 3 : 4);
    if (pillsEl) card.querySelector('.proj-body')?.append(pillsEl);
    card.querySelector(".proj-check").addEventListener("click", e => {
      e.stopPropagation();
      _projSelClick(proj.name, e);
    });
    card.addEventListener("click", e => {
      if (e.target.closest(".proj-action-btn") || e.target.closest(".proj-check")) return;
      // ctrl/cmd or shift ticks for a bulk action; a plain click still opens the project, and
      // clears the ticks so the two modes can never be confused for one another.
      if (e.ctrlKey || e.metaKey || (e.shiftKey && _projLastName)) { _projSelClick(proj.name, e); return; }
      if (_projSel.size) { projSelClear(); return; }
      _selectProject(proj.name);
    });
    card.addEventListener("keydown", e => {
      if (e.target !== card || (e.key !== "Enter" && e.key !== " ")) return;
      e.preventDefault();
      _selectProject(proj.name);
    });
    card.addEventListener("contextmenu", e => _ctxShow(e, _ctxItemsProject(proj)));
    card.querySelector("[data-action=rename]").addEventListener("click", e => {
      e.stopPropagation();
      _projRename(proj);
    });
    card.querySelector("[data-action=duplicate]").addEventListener("click", e => {
      e.stopPropagation();
      _projDuplicate(proj);
    });
    card.querySelector("[data-action=delete]").addEventListener("click", e => {
      e.stopPropagation();
      _projDeleteConfirm([proj.name], e.currentTarget);
    });
    grid.appendChild(card);
  });
  lucide.createIcons({ nodes: [grid] });
  restoreFocus();
}

function _renderProjSelBar() {
  const bar = document.getElementById("proj-selbar");
  if (!bar) return;
  if (!_projSel.size) { bar.innerHTML = ""; bar.style.display = "none"; return; }
  bar.style.display = "flex";   // the stylesheet keeps it at none, so name the layout back
  bar.innerHTML = `<span>${_projSel.size} selected</span><span class="grow"></span>
    <button onclick="projSelClear()">Clear</button>
    <button onclick="projSelExport()">Export</button>
    <button class="danger" onclick="projSelDelete()">Delete</button>`;
}

function projSelExport() { _projExportConfirm([..._projSel]); }
function projSelDelete() { _projDeleteConfirm([..._projSel]); }

// ── delete / export confirmations ─────────────────────────────────────────────
function _projAssetTotal(names) {
  return names.reduce((n, name) => {
    const p = _projAll.find(x => x.name === name);
    return n + (p ? p.asset_count : 0);
  }, 0);
}

// A bulk confirmation has to name what it is about to destroy, but a 40-project selection cannot
// fit in a dialog — list the first few and count the rest.
function _projNameList(names, cap = 6) {
  return names.length <= cap
    ? names.join(", ")
    : `${names.slice(0, cap).join(", ")} …and ${names.length - cap} more`;
}

function _projDeleteConfirm(names, opener = document.activeElement) {
  names = (names || []).filter(Boolean);
  if (!names.length) return;
  _projDeleteNames = names;
  _projDeleteOpener = opener;
  const assets = _projAssetTotal(names);
  const assetTxt = `${assets} edited asset${assets !== 1 ? "s" : ""}`;
  document.getElementById("proj-delete-title").textContent =
    names.length === 1 ? "Delete project?" : `Delete ${names.length} projects?`;
  document.getElementById("proj-delete-msg").textContent = names.length === 1
    ? `Delete project "${names[0]}"? All ${assetTxt} will be permanently deleted.`
    : `Delete these ${names.length} projects? All ${assetTxt} across them will be permanently deleted.\n\n${_projNameList(names)}`;
  document.getElementById("proj-delete-overlay").classList.add("active");
  document.getElementById('proj-delete-cancel').focus({preventScroll: true});
}

function _projExportConfirm(names) {
  names = (names || []).filter(Boolean);
  if (!names.length) return;
  _projExportNames = names;
  const assets = _projAssetTotal(names);
  const assetTxt = `${assets} edited asset${assets !== 1 ? "s" : ""}`;
  document.getElementById("proj-export-title").textContent =
    names.length === 1 ? "Export project?" : `Export ${names.length} projects?`;
  document.getElementById("proj-export-msg").textContent = names.length === 1
    ? `Pack project "${names[0]}" (${assetTxt}) into a .zip you can save or share. Nothing is changed or removed.`
    : `Pack these ${names.length} projects (${assetTxt}) into one .zip, each in its own folder. Nothing is changed or removed.\n\n${_projNameList(names)}`;
  document.getElementById("proj-export-overlay").classList.add("active");
}

async function _projExportRun(names) {
  const t = toastSpinner(`Packing ${names.length === 1 ? `"${names[0]}"` : names.length + " projects"}…`);
  try {
    await Promise.all([...new Set(names)].map(_flushSelection));
    const r = await projectFetch("/api/project/export", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ names }),
    });
    if (!r.ok) {
      let msg = "Export failed";
      try { msg = (await r.json()).error || msg; } catch (_) {}
      t.resolve(msg, "error", 6000);
      return;
    }
    const b = await r.blob();
    const u = URL.createObjectURL(b);
    const a = document.createElement("a");
    a.href = u;
    a.download = names.length === 1 ? `${names[0]}.zip` : `atelier_projects_${names.length}.zip`;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(u), 8000);
    t.resolve(`Exported ${a.download}`, "success");
  } catch (e) {
    t.resolve(`Export failed: ${e.message}`, "error", 6000);
  }
}

function resetLibraryTrail() {
  history = [{ ...NAV_ROOT }];
  histIdx = 0;
  nav = { ...NAV_ROOT };
  updateNavBtns();
  window.AtelierSearch?.restore();
  AtelierLibraryTools.resetFilters(false, true);
}

function _applyActiveProject(name) {
  window.AtelierEmptyAssetsUI?.begin();
  if (name !== _activeProjectName) {
    if (matEditor) window.AtelierMaterialPair.changed(matEditor, 'The project changed. Check the material again.');
    _requestedEdit = null;
    _reviewIntent++;
    _sbMarked.clear();
    _sbLastTok = null;
    _sidebarUnavailable = null;
    window.AtelierAssetRefs?.projectChanged?.();
    cancelRosterOpen();
    resetLibraryTrail();
    window.AtelierTrash?.close();
    window.AtelierTrayFilters?.closeProfiles();
  }
  _activeProjectName = name;
  if (matEditor) _matRefreshDirty();
  window.AtelierMaterialBallUI?.projectChanged(name);
  window.AtelierJobs?.projectChanged?.();
  window.AtelierExportReview?.projectChanged?.(name);
  renderTrayProgress();
  const modInput = document.getElementById("mod-name-input");
  modInput.value       = name;
  modInput.placeholder = name || "ModFilename";
  const chip = document.getElementById("project-chip");
  document.getElementById("project-chip-name").textContent = name || "";
  chip.title = name || 'Switch project';
  chip.setAttribute("aria-label", name ? `Project: ${name}. Switch project` : "Switch project");
  chip.hidden = !name;
}

async function openProjectPicker() {
  if (document.body.dataset.page==='workspace') {
    if (await window.AtelierWorkspace.library()===false)return;
  }
  const res = await api("/api/projects");
  _renderProjectPicker(res.projects || []);
  document.getElementById("project-overlay").classList.add("active");
  document.querySelector('#project-overlay .proj-modal').focus();
}
document.getElementById("project-chip").addEventListener("click", openProjectPicker);
function closeProjectPicker() {
  if (!_activeProjectName || !_projAll.some(project => project.name === _activeProjectName)) return;
  document.getElementById("project-overlay").classList.remove("active");
  document.getElementById("project-chip").focus();
}
document.getElementById("proj-close").addEventListener("click", closeProjectPicker);
window.AtelierJobDialogs.trap(document.getElementById('project-overlay'),
  document.querySelector('#project-overlay .proj-modal'), closeProjectPicker);
document.getElementById('project-overlay').addEventListener('click', event => {
  if (event.target.id==='project-overlay') closeProjectPicker();
});

let _projectOpening=false;
async function _selectProject(name, workspace=null) {
  if(_projectOpening)return;
  cancelRosterOpen();
  _projectOpening=true;
  try {
  const previousProject = _activeProjectName;
  const editorIds = ["material-overlay", "curve-overlay", "vfx-overlay",
                     "texopt-overlay", "viewport-overlay", "add-asset-overlay", "bulk-overlay"];
  if (editorIds.some(id => document.getElementById(id)?.classList.contains("active"))) {
    toast("Close the active editor before switching projects.", "info");
    return;
  }
  AtelierLibraryTools.closePreview();
  const r = await api("/api/project/select", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
  });
  if (!r.ok) {
    if (document.getElementById("project-overlay").classList.contains("active")) {
      _projStatus(name, ": " + (r.error || "Could not open the project."), "fault");
    } else toast(`Failed to open project: ${r.error}`, "warning");
    return;
  }
  suppressChangeToastUntil = Date.now() + 2500;
  toast(`Project: ${name}`, "success");
  _applyActiveProject(name);
  if (window.AtelierMotion?.isExpressive?.() && window.AtelierMotion?.springs?.frames) {
    const chip = document.getElementById('project-chip');
    if (chip && !chip.hidden) {
      const frames = window.AtelierMotion.springs.frames(v => ({
        scale: (0.82 + 0.18 * v).toFixed(4),
      }), {preset: 'bouncy', steps: 20});
      window.AtelierMotion.animate(chip, frames, {duration: 380, easing: 'linear'}, 'project-pop');
      window.AtelierFoley?.pop?.();
    }
    _cascadeTrayOnNextRender = true;
  }
  if (!workspace) await window.AtelierWorkspace?.library({closed:true});
  document.getElementById("project-overlay").classList.remove("active");
  if (_projPickerResolve) {
    const resolve = _projPickerResolve;
    _projPickerResolve = null;
    resolve();
  } else {
    sidebarData = {};
    if (previousProject === name) resetLibraryTrail();
    renderBreadcrumbs();
    await renderGrid();
    await loadSidebar();
    window.AtelierPatchRadar?.checkQuiet();
  }
  if(workspace) {
    await window.AtelierWorkspace.openSelection(workspace);
  }
  } finally {_projectOpening=false;}
}

function _showProjNameModal(ctx) {
  if (_projNameBusy) return;
  _projNameCtx = ctx;
  const opener = document.activeElement;
  _projNameOpener = {node:opener, name:opener?.closest('#proj-grid [data-name]')?.dataset.name};
  document.getElementById("proj-name-title").textContent = ctx.title;
  document.getElementById("proj-name-input").value = ctx.value;
  document.getElementById('proj-name-error').hidden=true;
  document.getElementById('proj-name-input').removeAttribute('aria-invalid');
  const okBtn = document.getElementById("proj-name-ok");
  okBtn.innerHTML = `<i data-lucide="check" size="14"></i> ${ctx.okLabel}`;
  lucide.createIcons({ nodes: [okBtn] });
  document.getElementById("proj-name-overlay").classList.add("active");
  setTimeout(() => {
    const inp = document.getElementById("proj-name-input");
    inp.focus(); inp.select();
  }, 40);
}

document.getElementById("proj-new-btn").addEventListener("click", () => {
  _showProjNameModal({
    title: "New project", value: "", okLabel: "Create",
    action: async name => {
      const r = await api("/api/project/create", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
      });
      if (!r.ok) throw Error(r.error || 'Could not create the project.');
      window.AtelierMaterialBall?.invalidate(name);
      await _selectProject(name);
    },
  });
});

function _closeProjNameModal(savedName=null) {
  if (_projNameBusy) return;
  document.getElementById("proj-name-overlay").classList.remove("active");
  _projNameCtx = null;
  if (document.getElementById('project-overlay').classList.contains('active')) {
    const name = savedName || _projNameOpener?.name;
    const card = [...document.querySelectorAll('#proj-grid [data-name]')].find(node => node.dataset.name===name);
    const opener = _projNameOpener?.node;
    (card || (opener?.isConnected ? opener : document.getElementById('proj-new-btn'))).focus();
  }
  _projNameOpener=null;
}
document.getElementById("proj-name-cancel").addEventListener("click", () => _closeProjNameModal());
window.AtelierJobDialogs.trap(document.getElementById('proj-name-overlay'),
  document.querySelector('#proj-name-overlay .modal'), () => _closeProjNameModal());

document.getElementById("proj-name-ok").addEventListener("click", async () => {
  const ctx = _projNameCtx;
  if (!ctx || _projNameBusy) return;
  const input = document.getElementById('proj-name-input'), error = document.getElementById('proj-name-error');
  const name = input.value.trim();
  if (!name) {
    error.textContent='Enter a project name.'; error.hidden=false;
    input.setAttribute('aria-invalid','true'); input.focus(); return;
  }
  _projNameBusy=true;
  const ok = document.getElementById('proj-name-ok'), cancel = document.getElementById('proj-name-cancel');
  ok.disabled=cancel.disabled=true; input.readOnly=true; error.hidden=true; input.removeAttribute('aria-invalid');
  document.querySelector('#proj-name-overlay .modal').setAttribute('aria-busy','true');
  ok.textContent=({Create:'Creating…',Rename:'Renaming…',Duplicate:'Duplicating…'})[ctx.okLabel] || 'Saving…';
  let saved=false;
  try { await ctx.action(name); saved=true; }
  catch (reason) {
    error.textContent=reason.message || 'Could not save the project. Try again.'; error.hidden=false;
  } finally {
    _projNameBusy=false;
    ok.disabled=cancel.disabled=false; input.readOnly=false;
    document.querySelector('#proj-name-overlay .modal').removeAttribute('aria-busy');
    ok.innerHTML=`<i data-lucide="check" size="14"></i> ${ctx.okLabel}`;
    lucide.createIcons({nodes:[ok]});
    if (saved) _closeProjNameModal(name);
    else input.focus();
  }
});

document.getElementById("proj-name-input").addEventListener("keydown", e => {
  if (e.key === "Enter") { e.preventDefault(); document.getElementById("proj-name-ok").click(); }
});

function _closeProjDelete() {
  document.getElementById('proj-delete-overlay').classList.remove('active');
  const opener = _projDeleteOpener;
  _projDeleteNames = _projDeleteOpener = null;
  const picker = document.querySelector('#project-overlay.active .proj-modal');
  const card = opener?.closest('#proj-grid [data-name]');
  // The card's actions become available again once focus is back inside the card.
  if (card?.isConnected) card.focus({preventScroll: true});
  const target = opener?.isConnected && opener !== document.body && opener.getClientRects().length
    ? opener : card?.isConnected ? card : picker;
  target?.focus({preventScroll: true});
}
document.getElementById('proj-delete-cancel').addEventListener('click', _closeProjDelete);
window.AtelierJobDialogs.trap(document.getElementById('proj-delete-overlay'),
  document.querySelector('#proj-delete-overlay .modal'), _closeProjDelete);

document.getElementById("proj-delete-ok").addEventListener("click", async () => {
  const names = _projDeleteNames;
  _closeProjDelete();
  if (!names || !names.length) return;
  const failed = [], deleted = [];
  for (const name of names) {
    try {
      const r = await api("/api/project/delete", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
      });
      if (!r.ok) failed.push(`${name} (${r.error})`);
      else {
        window.AtelierMaterialBall?.invalidate(name);
        const pending = _selectionSaves.get(name);
        clearTimeout(pending?.timer); _selectionSaves.delete(name);
        window.AtelierRoster?.moveBookmark(name);
        _projSel.delete(name); deleted.push(name);
      }
    } catch (error) {
      failed.push(`${name} (${error.message || 'delete failed'})`);
    }
  }
  const done = deleted.length;
  let res = {};
  try {
    res = await _projRefresh();
  } catch (error) {
    toast(error.message || 'Could not refresh the project list.', 'warning');
  }
  if (failed.length) _projStatus("", `Couldn't delete ${failed.join("; ")}`, "fault");
  else if (done === 1) _projStatus(deleted[0], " was deleted.");
  else if (done) _projStatus("", `Deleted ${done} projects.`);
  if (res && (!res.active || !(res.projects || []).find(p => p.name === res.active))) {
    _applyActiveProject('');
    document.getElementById('page-library').disabled=true;
    document.getElementById("project-overlay").classList.add("active");
  }
  if (document.activeElement === document.body) {
    document.querySelector('#project-overlay.active .proj-modal')?.focus({preventScroll: true});
  }
});

document.getElementById("proj-export-cancel").addEventListener("click", () => {
  document.getElementById("proj-export-overlay").classList.remove("active");
  _projExportNames = null;
});

document.getElementById("proj-export-ok").addEventListener("click", async () => {
  document.getElementById("proj-export-overlay").classList.remove("active");
  const names = _projExportNames; _projExportNames = null;
  if (!names || !names.length) return;
  await _projExportRun(names);
});

// Menu is also available away from Home. Capture one session when the menu
// opens; never substitute another edit if the project or selection changes.
function projectStartAction() {
  if (document.body.dataset.page !== 'library' || !_activeProjectName) return null;
  const roster = window.AtelierRoster, project = _activeProjectName;
  const session = roster?.currentSession?.();
  // A Home-only host can still hand off through its own verified Continue action.
  const home = !roster?.currentSession && document.querySelector('#continue-ribbon:not([hidden]) button');
  const label = session?.project === project ? session.label :
    home && document.querySelector('#continue-ribbon .continue-asset')?.textContent;
  if (label) return {
    resume: true, icon: 'rotate-ccw', label: 'Continue editing · ' + (label.length > 38 ? label.slice(0, 35) + '…' : label),
    action: () => {
      if (project !== _activeProjectName) return;
      const opener = document.getElementById('menu-btn');
      opener.focus({preventScroll:true});
      if (session) return roster.continueSession(session, opener);
      if (home.isConnected && !home.closest('[hidden]')) return home.click();
      toast('That edit is no longer available. Choose another in My projects.', 'info');
    },
  };
  const characters = allItems.find(item => item.type === 'folder' && item.rel_path === 'Characters');
  if (!characters || nav.path) return null;
  return {icon: 'folder-open', label: 'Browse characters',
    action: () => { if (project === _activeProjectName) void pushNav({path: characters.rel_path}); }};
}

document.getElementById("menu-btn").addEventListener("click", e => {
  const next = projectStartAction();
  const rect = e.currentTarget.getBoundingClientRect();
  _ctxShow(
    { preventDefault: () => {}, stopPropagation: () => e.stopPropagation(), clientX: rect.left, clientY: rect.bottom + 4 },
    [
      { heading: "Project" },
      ...(next?.resume ? [next] : []),
      { icon: "folder-open", label: "My projects", action: openProjectPicker },
      { icon: "rotate-ccw", label: "Recently deleted…", action: () => window.AtelierTrash?.open() },
      { icon: "refresh-cw", label: "Refresh view", action: async () => {
        if (await renderGrid()) toast("Refreshed view", "success");
      } },
      ...(next && !next.resume ? [next] : []),
      { icon: "folder-search", label: "Show in Explorer", action: showProjectFolder },
      { icon: "package-open", label: "Open export folder", action: async () => {
        try {
          const result = await api("/api/open_export_folder", {method:"POST", body:"{}"});
          if (result.ok) toast("Export folder opened", "success");
          else toast(result.error || "Could not open the export folder.", "warning");
        } catch (_) { toast("Could not open the export folder.", "warning"); }
      } },
      "sep",
      { heading: "Setup and help" },
      { icon: "folder-search", label: "Game setup…", action: () => openPaths({field: 'setup-path'}) },
      { icon: "square-check", label: "First recolour checklist", action: () => window.AtelierFirstRecolour.open() },
      { icon: "compass", label: "First recolour guide", title: "Opens the tutorial in your browser",
        action: () => window.open("https://github.com/clownfetus/Atelier/blob/main/docs/tutorials/first-recolour.md", "_blank", "noopener") },
      { icon: "sliders-horizontal", label: "Settings…", action: () => openPaths() },
      { icon: "circle-help", label: "Help and info", action: () => window.open("https://github.com/clownfetus/Atelier#usage", "_blank", "noopener") },
      { icon: "flag", label: "My reports…", shortcut: document.getElementById("menu-btn").dataset.reports ? "New" : "",
        action: () => window.AtelierReports?.openMyReports() },
      "sep",
      { heading: "Mod tools and repair" },
      { icon: "scan-box", label: "Open a mod…", title: "Inspect a .pak mod or import it into an Atelier project", action: () => window.AtelierModOpen?.open() },
      { icon: "wrench", label: "Repatch a mod…", title: "Port an older or broken mod to the current game patch", action: () => openRepatcher() },
      { icon: "shield-alert", label: "Game patch radar…", action: () => window.AtelierPatchRadar?.open() },
      { icon: "audio-waveform", label: "Audio & Voice Studio…", action: () => window.AtelierAudioStudio?.open() },
      "sep",
      { heading: "Atelier" },
      { icon: "search", label: "Command palette…", shortcut: "Ctrl+K", action: () => window.AtelierCommands?.openPalette() },
      { icon: "list", label: "Keyboard shortcuts…", shortcut: "?", action: () => window.AtelierCommands?.openShortcuts() },
      ...(_availableAppUpdate ? [{ icon: "arrow-down-to-line", label: "Review update " + _availableAppUpdate.tag,
        action: () => void openAppUpdate(_availableAppUpdate) }] : []),
      { icon: "arrow-down-to-line", label: "Check for Atelier updates", action: () => void openAppUpdate() },
      { icon: "sparkles", label: "What’s new…", shortcut: window.AtelierChangelog?.unread() ? "New" : "", action: () => window.AtelierChangelog?.show() },
      "sep",
      { icon: "trash-2", label: "Reset data…", danger: true, action: _openResetOverlay },
    ]
  );
});

function _openResetOverlay() {
  document.getElementById("reset-overlay").classList.add("active");
  document.getElementById("reset-cancel").focus({preventScroll: true});
}
function _closeResetOverlay() {
  document.getElementById("reset-overlay").classList.remove("active");
  document.getElementById("menu-btn").focus({preventScroll: true});
}
document.getElementById("reset-cancel").addEventListener("click", _closeResetOverlay);
document.getElementById("reset-overlay").addEventListener("click", e => {
  if (e.target.id === "reset-overlay") _closeResetOverlay();
});
document.getElementById("reset-overlay").addEventListener("keydown", e => {
  if (e.defaultPrevented) return;
  if (e.key === "Escape") {
    e.preventDefault(); e.stopPropagation(); _closeResetOverlay();
  } else if (e.key === "Tab") {
    const cancel = document.getElementById("reset-cancel");
    const accept = document.getElementById("reset-ok");
    // The only two controls form a closed keyboard loop, in either direction.
    e.preventDefault();
    (document.activeElement === cancel ? accept : cancel).focus();
  }
});

// Repatcher lives in gui/repatcher.js.

document.getElementById("reset-ok").addEventListener("click", async () => {
  document.getElementById("reset-overlay").classList.remove("active");
  const t = toastSpinner("Resetting…");
  try {
    const res = await confirmedAction("/api/reset_data", _activeProjectName);
    if (!res.ok) throw new Error(res.error || "Reset failed");
    t.resolve('Reset complete', 'success');
    window.location.reload();
  } catch (e) {
    t.resolve(`Reset failed: ${e.message}`, "error");
  }
});

// ── initial load ──────────────────────────────────────────────────────────────
function prepareStartupNews(notes, update) {
  // A slow check must not take focus once work has started, even if the
  // user is typing into the search box that already had focus on launch.
  const opener = document.activeElement;
  const interaction = new AbortController();
  const stop = () => interaction.abort();
  for (const event of ['pointerdown', 'keydown', 'input', 'wheel']) {
    document.addEventListener(event, stop, {capture: true, passive: true, signal: interaction.signal});
  }
  const idle = () => !interaction.signal.aborted && document.activeElement === opener && !document.hidden &&
    !document.querySelector('#ctx-menu.active, .overlay.active:not(.mounted), dialog[open]');
  return async function offer() {
    // WebView2 can finish loading before its host window is shown.
    if (document.hidden) {
      document.addEventListener('visibilitychange', offer, {once: true, signal: interaction.signal});
      return;
    }
    try {
      await notes;
      if (!idle()) return;
      // Prefer offline notes. Keep a simultaneous update in Menu so
      // dismissing the notes never opens another dialog.
      if (window.AtelierChangelog?.unread()) return window.AtelierChangelog.show();
      const offer = await update;
      if (offer && offer === _availableAppUpdate && idle()) return openAppUpdate(offer);
    } finally {
      stop();
    }
  };
}

async function init() {
  window.AtelierPolish?.startup();
  console.log("[init] starting");
  renderBreadcrumbs();
  const notes = window.AtelierChangelog?.start();
  void window.AtelierModRepair?.checkInstalled();
  // Neither release check blocks setup, project selection or the library.
  const update = checkUpdate(requestAppUpdate());
  if (await checkSetup()) {
    window.AtelierPolish?.startupDone(); console.log("[init] halted for setup");
    acknowledgeUpdateStartup();
    return;
  }
  let offerNews;
  await checkProject(() => {
    _finishLaunchCheck();
    if (document.getElementById("project-overlay").classList.contains("active")) {
      acknowledgeUpdateStartup();
    } else offerNews = prepareStartupNews(notes, update);
  });
  // Discovery can include a slow optional install scan. Its results never
  // gate browsing or access to existing projects.
  void checkPrereqs();
  await renderGrid();
  await loadSidebar();
  checkUsmapUpdate();
  window.AtelierPatchRadar?.checkQuiet();
  window.AtelierChangelog?.ready();
  void offerNews?.();
  acknowledgeUpdateStartup();
}

// init() is called from context-menu-texopts.js once all core scripts load.

function _esc(s) { return String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;"); }
