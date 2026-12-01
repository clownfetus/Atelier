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
  text:     { import_endpoint: "/api/text_params",     preview: false, icon: "type-outline" },
  widget:   { import_endpoint: null,                   preview: false, icon: "swatch-book" },
  audio:    { import_endpoint: null,                   preview: false, icon: "folder-audio" },
};
function handlerFor(ft) { return ASSET_HANDLERS[ft] || { import_endpoint: "/api/import", preview: false, icon: "file-question" }; }

const ASSET_ICON_CLS = {
  texture:  "texture-icon",
  vfx:      "vfx-icon",
  material: "material-icon",
  mesh:     "mesh-icon",
  curve:    "curve-icon",
  text:     "text-icon",
  widget:   "widget-icon",
  audio:    "audio-icon",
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
  "text-icon":            "type-outline",
  "widget-icon":          "swatch-book",
  "audio-icon":           "folder-audio",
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

async function _confirmAction(body, title = 'Discard edits?', confirmLabel = 'Continue', tone = 'danger') {
  const project = _activeProjectName;
  const editors = [matEditor, curveEditor, vfxEditor, worldEditor, textEditor];
  const accepted = await AtelierDialog.confirm({title, body, confirmLabel, tone});
  return accepted && project === _activeProjectName &&
    editors.every((editor, i) => editor === [matEditor, curveEditor, vfxEditor, worldEditor, textEditor][i]);
}

// Reveal in the file manager. The endpoint reports why it could not, so surface that instead of
// firing and forgetting — a silent no-op here was reported as "Open in Explorer does nothing".
async function revealInExplorer(gameRel, project) {
  try {
    const r = await projectFetch(`/api/open_explorer?game_rel=${encodeURIComponent(gameRel)}`, {}, project);
    const d = await r.json();
    if (!d.ok) toast(d.error || "Could not open the file manager", "warning", 6000);
  } catch (e) {
    toast(`Could not open the file manager: ${e.message}`, "warning", 6000);
  }
}

// Toasts fold away through AtelierPolish.leave when it is available; otherwise they go at once.
function leaveToast(el, remove) {
  try { if (window.AtelierPolish?.leave) { window.AtelierPolish.leave(el, remove); return; } } catch (_) { /* Fall through. */ }
  remove();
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
  if (state === 'success' && matEditor?.game_rel) window.AtelierPolish?.fly(matEditor.game_rel);
  try {
    if (window.AtelierMaterialSaveFeedback) return window.AtelierMaterialSaveFeedback.toast(msg, state, duration);
  } catch (error) { console.warn("Material save feedback unavailable", error); }
  try { toast(msg, state === "error" ? "warning" : state, duration); }
  catch (error) { console.warn("Material save notification unavailable", error); }
  return null;
}

function skinIdFromPath(path) {
  const m = (path || "").match(/^Characters\/\d{4}\/(\d{7})/i);
  return m ? m[1] : null;
}

// ── navigation ────────────────────────────────────────────────────────────────
async function openRosterSkin(skin) {
  const project=_activeProjectName, skinId=skin.path?.split('/').at(-1);
  if(!/^\d{7}$/.test(skinId||''))return;
  try {
    const meshes=await api('/api/skin_meshes?skin_id='+encodeURIComponent(skinId),{project});
    if(project!==_activeProjectName)return;
    if(Array.isArray(meshes)&&meshes.length)await window.AtelierViewport?.open(skinId,skin.name);
    else {await pushNav({path:skin.path});toast('No meshes were found for this costume. Its folder is open.','info');}
  } catch(error) {if(project===_activeProjectName){await pushNav({path:skin.path});toast('Could not load this costume’s meshes: '+error.message,'warning');}}
}

function pushNav(newNav, {focusPath = '__first__'} = {}) {
  const direction = nav.path && (!newNav.path || nav.path.startsWith(newNav.path + '/')) ? 'back' : 'forward';
  rememberLibraryPosition();
  AtelierLibraryTools.closePreview();
  AtelierLibraryTools.resetFilters(false);
  history = history.slice(0, histIdx + 1);
  history.push({ ...newNav });
  histIdx = history.length - 1;
  nav = { ...newNav };
  updateNavBtns();
  document.getElementById("search-input").value = "";
  const rendered = renderGrid(focusPath, direction);
  renderSidebar();
  return rendered;
}

function updateNavBtns() {
  document.getElementById("btn-back").disabled    = histIdx <= 0;
  document.getElementById("btn-forward").disabled = histIdx >= history.length - 1;
}

document.getElementById("btn-back").addEventListener("click", () => {
  if (histIdx <= 0) return;
  rememberLibraryPosition();
  AtelierLibraryTools.closePreview();
  AtelierLibraryTools.resetFilters(false);
  histIdx--;
  nav = { ...history[histIdx] };
  document.getElementById("search-input").value = "";
  updateNavBtns();
  const position = history[histIdx].position;
  renderGrid(position?.focusPath || '__first__', 'back', position);
  renderSidebar();
});
document.getElementById("btn-forward").addEventListener("click", () => {
  if (histIdx >= history.length - 1) return;
  rememberLibraryPosition();
  AtelierLibraryTools.closePreview();
  AtelierLibraryTools.resetFilters(false);
  histIdx++;
  nav = { ...history[histIdx] };
  document.getElementById("search-input").value = "";
  updateNavBtns();
  const position = history[histIdx].position;
  renderGrid(position?.focusPath || '__first__', 'forward', position);
  renderSidebar();
});

// ── breadcrumbs ───────────────────────────────────────────────────────────────
function renderBreadcrumbs() {
  const bc = document.getElementById("breadcrumbs");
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
    const named = part === identity?.char_id ? identity?.hero?.name :
      part === identity?.skin_id ? identity?.skin?.name : null;
    const label = named || (_pathLabels[accumulated] || part).replace(/^\d+\s*[—–-]\s*/, '');
    bc.appendChild(sep());
    const node = crumb(label, isLast ? null : { path: accumulated });
    node.title = label + '\n' + accumulated;
    if (named && (part === identity?.char_id || !identity?.hero_path)) {
      const art = window.AtelierCatalogueArt?.identityChip(accumulated); if (art) node.prepend(art);
    }
    bc.appendChild(node);
  }

  lucide.createIcons({ nodes: [bc] });
  requestAnimationFrame(() => { bc.scrollLeft = bc.scrollWidth; });
}

// ── grid rendering ────────────────────────────────────────────────────────────
window.addEventListener('atelier:identities-updated', () => {
  renderBreadcrumbs(); window.AtelierLibraryPins?.updateLabels(_pathLabels); renderHomePins();
  window.AtelierCatalogueArt?.tray(Object.values(sidebarData));
});
function _makeCard(item) {
  const parts = (item.game_rel || item.rel_path || "").split("/");
  const searchText = [item.char_name, item.skin_name, item.skin_id,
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
      heroFallback: item.hero_fallback,
      onClick: () => pushNav({ path: item.rel_path }),
    };
  }
  const ft = item.file_type || "other";
  return {
    type:      "asset",
    name:      item.name,
    contextLabel: item.context_label,
    searchText,
    file_type: ft,
    label:     item.name,
    iconCls:   assetIconCls(ft),
    imported:  item.imported,
    thumbnail: item.imported ? null : item.thumbnail,
    token:     item.token,
    swatches:  item.swatches,
    game_rel:  item.game_rel,
    rel_path:  item.rel_path,
    asset_path: item.asset_path,
    onClick:   () => handleAssetClick(item),
  };
}

let _gridRequest = 0;
let _gridThumbs = null;
let _gridWindow = null;
let _gridStatus = 'ready';
let _gridRenderedPath = '';
const libraryLoading = document.querySelector('#grid-area > .library-loading');
function renderLibraryBanner(path) {
  const skinId = skinIdFromPath(path);
  const inspect = skinId ? () => {
    if (window.AtelierViewport) window.AtelierViewport.open(skinId, `3D Preview — ${skinId}`);
    else toast("3D viewport failed to load", "warning");
  } : null;
  return window.AtelierContinuity?.banner(path, _pathLabels, _folderArtwork, inspect);
}

function showLibraryLoading(area) {
  if (!area.querySelector('.library-loading')) area.replaceChildren(libraryLoading.cloneNode(true));
}
function rememberLibraryPosition() {
  if (_gridStatus === 'ready' && _gridRenderedPath === nav.path) {
    history[histIdx].position = _gridWindow?.capture();
  }
}
function releaseGrid() {
  _gridWindow?.destroy();
  _gridWindow = null;
  _gridThumbs?.destroy();
  _gridThumbs = null;
}
async function renderGrid(focusPath = null, direction = 'forward', savedPosition = null) {
  window.AtelierSearch?.reset();
  const requestId = ++_gridRequest, project = _activeProjectName, path = nav.path || '';
  _gridStatus = 'loading';
  allItems = [];
  if (_gridRenderedPath !== path) {
    document.getElementById('bulk-material-open').hidden = true;
    document.getElementById('bulk-widget-open').hidden = true;
  }
  const position = savedPosition ?? (_gridRenderedPath === path ? _gridWindow?.capture() : null);
  releaseGrid();
  renderHomePins();
  const area = document.getElementById("grid-area");
  const current = () => requestId === _gridRequest && project === _activeProjectName;
  // Retain the old grid until the response can be committed in one transition.
  area.setAttribute('aria-busy', 'true');
  if (!area.querySelector('.grid')) showLibraryLoading(area);
  document.getElementById("library-count").textContent = "Loading…";
  document.getElementById("import-all-btn").disabled = true;

  try {
    const data = await api(`/api/browse?path=${encodeURIComponent(path)}`);
    if (requestId !== _gridRequest || project !== _activeProjectName) return;
    if (data.error) throw new Error(data.error);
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
    const focusElsewhere = document.activeElement?.matches('input, textarea, select, [contenteditable="true"]') ||
      document.querySelector('.overlay.active, dialog[open]');
    const commit = () => {
      if (requestId !== _gridRequest || project !== _activeProjectName) return;
      const bannerReady = renderLibraryBanner(path);
      const category = path.split('/').reverse().map(part=>folderIconCls(part)).find(cls=>cls!=='folder-icon') || 'folder-icon';
      document.getElementById('library-category-line').className = 'card-icon ' + category;
      window.AtelierRoster?.show(!path, selectedPath=>pushNav({path:selectedPath}), {
        openSkin: openRosterSkin,
        continue:(item,kind)=>kind==='studio'&&item.skin_id?window.AtelierViewport?.open(item.skin_id,item.skin_name):handleImportedFileAction({...item,file_type:kind==='studio'?item.file_type:kind}),
      });
      buildGrid(data.map(_makeCard), false, focusElsewhere ? null : focusPath, position);
      _gridStatus = 'ready';
      renderBreadcrumbs();
      _gridRenderedPath = path;
      area.setAttribute('aria-busy', 'false');
      window.AtelierPolish?.startupDone();
      return bannerReady;
    };
    if (_gridRenderedPath !== path && window.AtelierContinuity) {
      await window.AtelierContinuity.library(_gridRenderedPath, path, direction, commit);
    } else commit();

    document.getElementById("import-all-btn").disabled = _shownTextures().length === 0;

  } catch (e) {
    if (requestId !== _gridRequest || project !== _activeProjectName) return;
    _gridStatus = 'error';
    const failure = document.createElement("div"); failure.id = "empty-state";
    failure.textContent = e.message; area.replaceChildren(failure);
    area.setAttribute('aria-busy', 'false');
    renderLibraryBanner(path);
    renderBreadcrumbs();
    window.AtelierEmptyGlyph?.mount(failure, "error");
    document.getElementById("library-count").textContent = "Could not load assets";
    window.AtelierPolish?.startupDone();
  }
}

function renderHomePins() {
  window.AtelierLibraryPins?.render(document.getElementById("home-pins"), {
    isHome: !nav.path, onNavigate: path => pushNav({path}),
    filter: _libraryQuery(),
  });
}

function buildGrid(cards, retryThumbs = false, navigationFocus = null, savedPosition = null) {
  const position = savedPosition ?? _gridWindow?.capture();
  releaseGrid();
  renderHomePins();
  const area = document.getElementById("grid-area");
  area.classList.toggle('home-categories',!nav.path);
  const q = _libraryQuery().toLowerCase();
  const focusPath = navigationFocus || (area.contains(document.activeElement) ? document.activeElement.closest('.card')?.dataset.libraryPath : null);
  const filtered = AtelierLibraryTools.sort(AtelierLibraryTools.filter(cards, q), {home: !nav.path});
  document.getElementById('bulk-material-open').hidden = !filtered.some(card => card.file_type === 'material' && card.game_rel);
  document.getElementById('bulk-widget-open').hidden = !filtered.some(card => card.file_type === 'widget' && card.game_rel);
  const narrowed = !!q || AtelierLibraryTools.hasFilters();
  const countLabel = `${filtered.length} ${filtered.length === 1 ? "item" : "items"}${narrowed ? ` of ${cards.length}` : ""}`;
  if (window.AtelierPolish) window.AtelierPolish.count(document.getElementById('library-count'), countLabel);
  else document.getElementById('library-count').textContent = countLabel;

  document.getElementById("import-all-btn").disabled = !filtered.some(c => c.type === 'asset' && c.file_type === 'texture');

  if (!filtered.length) {
    area.innerHTML = `<div id="empty-state">
      <i data-lucide="${narrowed ? "search-x" : "folder-open"}" size="32" style="color:var(--muted)"></i>
      <div style="margin-top:8px">${narrowed ? "No matches in this folder. Clear filters to see all items." : "Empty folder"}</div>
    </div>`;
    lucide.createIcons({ nodes: [area] });
    window.AtelierPolish?.empty(area.firstElementChild, narrowed ? 'No matches in this folder' : 'Empty folder', narrowed ? 'Clear filters to see all items.' : 'Choose another folder to continue exploring.');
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
    el.title = `${card.label}\n${card.game_rel || card.rel_path || ''}`;

    const thumb = document.createElement("div");
    thumb.className = "card-thumb";

    if (card.type === "folder" && card.thumbnail) {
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
      img.alt = card.label;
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

    const name = document.createElement("div");
    name.className = "card-name";
    name.textContent = card.displayName || card.label;

    el.appendChild(thumb);
    if (card.contextLabel) {
      const context = document.createElement('div'); context.className = 'card-context';
      context.textContent = card.contextLabel; el.appendChild(context);
    }
    el.appendChild(name);
    if (card.imported) {
      const editing = document.createElement('span');
      editing.className = 'card-editing-badge'; editing.textContent = 'Edited';
      thumb.appendChild(editing);
      el.title += '\nIn your edit list';
    } else if (card.type === 'folder') {
      _applySubtreePips(card, thumb, Object.values(sidebarData));
    }
    if (card.type === 'asset') {
      const badge = document.createElement('span'); badge.className = 'card-type-badge'; badge.setAttribute('aria-hidden','true');
      const glyph = makeIcon(card); glyph.classList.remove('card-icon'); glyph.classList.add('card-type-glyph');
      badge.style.color = `var(--studio-icon-${['texture','material','mesh'].includes(card.file_type) ? card.file_type : 'neutral'})`;
      badge.appendChild(glyph); thumb.appendChild(badge);
    }
    if (card.type === "asset" && card.file_type === "mesh") {
      el.addEventListener("click", e => _ctxShow(e, _ctxItemsCard(card)));
    } else {
      el.addEventListener("click", card.onClick);
    }
    if (card.type === "asset" || card.type === "folder") {
      el.addEventListener("contextmenu", e => _ctxShow(e, _ctxItemsCard(card)));
    }
    const wrapper = window.AtelierLibraryPins?.decorate(card, el) || el;
    return AtelierLibraryTools.decorate(card, el, wrapper);
  }

  if (nav.path && filtered.length > 120 && window.AtelierLibraryWindow) {
    area.replaceChildren(grid);
    _gridWindow = AtelierLibraryWindow.mount({area, grid, cards: filtered, drawCard, position, focusPath,
      forgetCard(root) {
        for (const img of root.querySelectorAll('img')) {
          thumbnails?.detach(img);
          img.onload = img.onerror = null;
          img.removeAttribute('src');
        }
      },
      onVisible: visible => thumbnails?.start(retryThumbs, visible.map(card => card.game_rel)),
    });
  } else {
    for (const card of filtered) grid.append(drawCard(card));
    area.replaceChildren(grid);
    lucide.createIcons({nodes: [grid]});
    AtelierLibraryTools.ready(grid, focusPath);
    if (position) area.scrollTop = position.offset;
    thumbnails?.start(retryThumbs);
  }
}

// An edited material has no preview, so its saved colours fill the thumb as flat diagonal bands.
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
  const thumb = card.querySelector('.card-thumb'), current = thumb.querySelector('.card-edited-bands, .card-icon');
  if (current) current.replaceWith(_editedBands(swatches));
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
    if (!button.querySelector('.card-editing-badge')) {
      const badge=document.createElement('span');badge.className='card-editing-badge';badge.textContent='Edited';
      button.querySelector('.card-thumb').append(badge);button.title+='\nIn your edit list';
    }
    const image=button.querySelector('img[data-game-rel]');if(image)image.dataset.token=record.token;
  }
  const q=_libraryQuery().toLowerCase();
  const filtered = AtelierLibraryTools.filter(allItems.map(_makeCard), q);
  const cards = AtelierLibraryTools.sort(filtered, {home: !nav.path});
  if (!cards.length) {buildGrid(allItems.map(_makeCard));return;}
  const key=card=>card.rel_path||card.game_rel||card.label;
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
function previewLibraryCard(card, opener) {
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
  const actions = [];
  if (isTexture) {
    if (imported) {
      actions.push({ label: 'Replace image…', action: () => window.AtelierAssetEditors?.replaceTexture(card.game_rel) });
      const openItem = textureEditorMenuItem(card);
      actions.push({ label: openItem.label, action: openItem.action });
    } else {
      actions.push({ label: 'Edit texture', action: () => editAsset(card) });
    }
  }
  AtelierLibraryTools.previewImage({
    label: card.label,
    path: card.game_rel || card.rel_path,
    src,
    originalSrc,
    isTexture,
    actions,
    caption: isTexture ? imported ? 'Edited texture · project image' : 'Original game texture' : 'Character artwork',
  }, opener);
}
function libraryParent() {
  if (nav.path) pushNav({path: nav.path.split('/').slice(0, -1).join('/')}, {focusPath: nav.path});
}
function applyLibraryView() {
  window.AtelierSearch?.reset();
  if (_gridStatus === 'ready') buildGrid(allItems.map(_makeCard));
  else if (_gridStatus === 'loading') {
    const area=document.getElementById('grid-area');
    showLibraryLoading(area);
  }
  renderSidebar();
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
window.AtelierSearch?.init({changed:applyLibraryView, open:async (group,item)=>{
  if(group==='assets') {
    await pushNav({path:item.parent},{focusPath:item.game_rel});
    if (!_gridWindow?.focusPath(item.game_rel)) {
      [...document.querySelectorAll('#grid-area .card')].find(card=>card.dataset.libraryPath===item.game_rel)?.focus();
    }
  } else await pushNav({path:item.path});
}});
document.getElementById("search-input").addEventListener("input", () => {
  if(!window.AtelierSearch || AtelierSearch.scope()==='folder')applyLibraryView();
});

document.addEventListener("keydown", e => {
  if (e.altKey && document.body.dataset.page!=='workspace' && !document.querySelector('.overlay.active, dialog[open]') &&
      !e.target.closest('input, textarea, select, [contenteditable="true"]')) {
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
      e.preventDefault(); document.getElementById(e.key === 'ArrowLeft' ? 'btn-back' : 'btn-forward').click();
    } else if (e.key === 'ArrowUp') { e.preventDefault(); libraryParent(); }
  }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "f" && !document.querySelector('.overlay.active, dialog[open]')) {
    e.preventDefault();
    const si = document.getElementById(document.body.dataset.page==='workspace'
      ? document.getElementById('workspace-choice').hidden ? 'viewport-material-search' : 'workspace-search'
      : 'search-input');
    si.focus();
    si.select();
  }
});

// ── asset click / single import ───────────────────────────────────────────────
function handleImportedFileAction(item) {
  window.AtelierRoster?.rememberEditor(item.game_rel,item.file_type,_activeProjectName);
  const ft = item.file_type || "texture";
  switch (ft) {
    case "texture":
      previewLibraryCard({type:'asset', file_type:ft, imported:true, game_rel:item.game_rel, label:item.name}, document.activeElement);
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
    case "world":
      openWorldEditor(item);
      return;
    case "text":
      openTextEditor(item);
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

async function meshBlendExtract(game_rel, name, force = false) {
  if (!(await _checkBlenderReady())) return;
  const projectTextures = _store.get('atelier.blenderProjectTextures') !== '0';
  if (projectTextures && !force && !(await _confirmAction(`Extracting "${name}" will add its textures to this project for painting in Blender. You can turn this off in Settings → Behaviour & motion.\n\nContinue?`, 'Edit in Blender?', 'Extract', 'default')))
    return;
  const t = toastSpinner(`Preparing ${name} for Blender…`);
  setStatus(`Preparing ${name} for Blender…`);
  try {
    const res = await api("/api/mesh_blend_extract", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_rel, force: force ? 1 : 0, project_textures: projectTextures }),
    });
    setStatus("");
    if (!res.ok) {
      if (res.can_force) {
        // The preflight refuses formats the rebuilder can't pack. Extracting anyway is useful for
        // INSPECTING such a mesh, so offer it -- but say plainly that a build will not work.
        t.resolve(res.error || 'Extraction needs confirmation', 'warning', 8000);
        if (await _confirmAction(`${res.error}\n\nExtract it anyway for inspection? A build will fail.`, 'Extract for inspection?', 'Extract'))
          return meshBlendExtract(game_rel, name, true);
        return;
      }
      t.resolve(res.error || "extract failed", "error", 8000);
      return;
    }
    const n = (res.textures || []).length, m = (res.materials || []).length;
    t.resolve(`${name} ready in Blender — ${m} material${m === 1 ? "" : "s"}, ${n} texture${n === 1 ? "" : "s"}`, "success", 6000);
    // Blender keeps painted pixels only in memory for LINKED images: saving the .blend does not
    // save them, and reopening silently restores the original. Say so once, up front, because
    // the failure is invisible until the user has already lost the work.
    toast(projectTextures ? "Painted textures must be saved in Blender (Image ▸ Save) — saving the .blend alone isn't enough" :
      'Textures are packed in the Blender file. Only the model was added to your project.', "info", 12000);
    (res.warnings || []).slice(0, 4).forEach(w => toast(w, "warning", 9000));
    refreshSidebarEntry(game_rel, name, skinIdFromPath(nav.path));
    renderGrid();
    openBlend(game_rel);   // This action explicitly opens the model in Blender.
  } catch (e) {
    setStatus("");
    t.resolve(`Error: ${e.message}`, "error");
  }
}

async function openBlend(game_rel) {
  if (!(await _checkBlenderReady())) return;
  api(`/api/open_blend?game_rel=${encodeURIComponent(game_rel)}`).then(r => {
    if (r && !r.ok) toast(r.error || "could not open the .blend", "warning");
  });
}

function handleAssetClick(item) {
  if (item.file_type === 'widget') { _openWidgetBatch(item); return; }
  if ((item.file_type || "") === "mesh") {
    if (window.AtelierViewport) window.AtelierViewport.openMesh(item.game_rel, item.name, skinIdFromPath(nav.path));
    else toast("3D viewport failed to load", "warning");
    return;
  }
  if (item.imported && item.token) {
    handleImportedFileAction(item);
    return;
  }
  // Bringing an asset into the project is non-destructive (Delete edits takes it out again),
  // so a click starts editing at once instead of asking first.
  editAsset({ skin_id: skinIdFromPath(nav.path), rel_path: item.rel_path, game_rel: item.game_rel,
    name: item.name, file_type: item.file_type || "other" });
}

const _editsInFlight = new Set();   // a second click on the same asset while it loads does nothing
const _assetOperationKey = (gameRel, project = _activeProjectName) => JSON.stringify([project, gameRel]);
async function editAsset(item) {
  if (item.file_type === 'widget') { _openWidgetBatch(item); return; }
  const project = _activeProjectName;
  const key = _assetOperationKey(item.game_rel, project);
  if (_editsInFlight.has(key)) return;
  _editsInFlight.add(key);
  if (item.file_type === "vfx") {
    // Reading Niagara parameters does not create a project edit.
    try { await openVfxEditor(item); }
    finally { _editsInFlight.delete(key); }
    return;
  }
  suppressedImportGameRels.add(key);
  const loadingToast = trayProgress(`Preparing ${item.name} for editing…`, project, {asset: item.file_type});
  setStatus(`Preparing ${item.name} for editing…`);
  try {
    let res;
    if (item.file_type === "material") {
      // materials: api_material_params triggers mat_json (extraction) for any game_rel path
      res = await api(`/api/material_params?game_rel=${encodeURIComponent(item.game_rel)}`);
    } else if (item.file_type === "curve") {
      // curves: api_curve_params triggers extraction + to_json for any game_rel path
      res = await api(`/api/curve_params?game_rel=${encodeURIComponent(item.game_rel)}`);
    } else if (item.file_type === "world") {
      // world: api_world_params triggers extraction + to_json for the level sublevel
      res = await api(`/api/world_params?game_rel=${encodeURIComponent(item.game_rel)}`);
    } else if (item.file_type === "text") {
      // text: api_text_params triggers extraction + to_json for the StringTable
      res = await api(`/api/text_params?game_rel=${encodeURIComponent(item.game_rel)}`);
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
      suppressChangeToastUntil = Date.now() + 1500;
      const imported = await refreshSidebarEntry(item.game_rel, item.name, item.skin_id, res.imported);
      if(project!==_activeProjectName)return;
      updateImportedCard(item.game_rel, imported);
      loadingToast.resolve(`Ready to edit: ${item.name}`, "success");
      setStatus("");
      if (item.file_type !== 'texture') {
        const importedItem = allItems.find(i => i.game_rel === item.game_rel) || item;
        handleImportedFileAction(importedItem);
      }
      return true;
    } else {
      suppressedImportGameRels.delete(key);
      loadingToast.resolve(`Edit failed: ${res.error}`, "error");
      setStatus("");
    }
  } catch (e) {
    suppressedImportGameRels.delete(key);
    if (project !== _activeProjectName) { loadingToast.remove(); return; }
    loadingToast.resolve(`Error: ${e.message}`, "error");
    setStatus("");
  } finally {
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

function _syncHistoryButtons(prefix, stack, busy = false) {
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
  matEditor.colors = snap.colors;
  matEditor.scalars = snap.scalars;
  renderMatEditor();
  dyeRefresh(0);
  _syncHistoryButtons("mat", _matHistory);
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
  curveEditor.channels = channels;
  curveEditor.stops = _resampleStops(channels);
  const status = document.getElementById("curve-status");
  if (!_curveDirty() && status.textContent.startsWith("Submitted edits saved")) status.textContent = "Saved changes restored.";
  renderCurveEditor();
  _syncHistoryButtons("curve", _curveHistory);
  return true;
}

function _vfxHistoryState() {
  if (!vfxEditor) return null;
  return {
    groups: (vfxEditor.groups || []).map(g => ({
      stops: g.stops,
      inten: g.inten,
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
  (vfxEditor.groups || []).forEach((g, idx) => {
    const s = snap.groups?.[idx];
    if (!s) return;
    g.stops = s.stops;
    g.inten = s.inten;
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

function _matRemember(editor, original) {
  matActiveColorIndex = 0;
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
  const badge = document.getElementById("mat-dirty");
  if (badge) {
    badge.textContent = n ? `Unsaved changes · ${n} parameter${n === 1 ? "" : "s"}` : "All changes saved";
    badge.classList.toggle("dirty", n > 0);
  }
  const save = document.getElementById("mat-save");
  save.disabled = busy;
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
  if (mode === "original" && !refs?.original) {
    document.getElementById("mat-status").textContent = "Loading original game values…";
    try {
      const result = await api(`/api/material_original?game_rel=${encodeURIComponent(editor.game_rel)}`, { project });
      if (matEditor !== editor || project !== _activeProjectName) return;
      if (!result.ok) throw Error(result.error || "Original game values are unavailable");
      refs.original = { colors: _seedColors(result.colors), scalars: _seedScalars(result.scalars) };
      document.getElementById("mat-status").textContent = "Comparing with original game values. Use value changes only the draft.";
    } catch (error) {
      if (matEditor === editor && project === _activeProjectName)
        document.getElementById("mat-status").textContent = "Original comparison unavailable: " + error.message;
      return;
    }
  }
  matEditor.compareMode = mode;
  renderMatEditor();
  dyeRefresh(0);
}
function matRestoreParameter(kind, index) {
  const ref = _matReference(kind, index);
  if (!ref || !matEditor) return;
  const item = matEditor[kind][index];
  if (kind === "colors") { item.rgba = ref.rgba.slice(); item.inten = ref.inten; }
  else item.value = ref.value;
  _matHistoryRecord();
  renderMatEditor(); dyeRefresh(0);
}
function matRevertDraft() {
  if (!matEditor || _materialSaving.has(matEditor)) return;
  const saved = _materialReferences.get(matEditor)?.saved;
  if (!saved) return;
  matEditor.colors = JSON.parse(JSON.stringify(saved.colors));
  matEditor.scalars = JSON.parse(JSON.stringify(saved.scalars));
  _matHistoryRecord();
  renderMatEditor(); dyeRefresh(0);
  document.getElementById("mat-status").textContent = "Unsaved parameters reverted to their saved values.";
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

async function openMaterialEditor(item) {
  window.AtelierRoster?.rememberEditor(item.game_rel,'material',_activeProjectName);
  if (materialDirtyCount() && !(await _confirmAction("Discard unsaved material parameters and open another material?"))) return;
  _syncBulkEditorAction();
  const revision = ++_materialOpenRevision, project = _activeProjectName;
  const current = () => revision === _materialOpenRevision && project === _activeProjectName;
  matEditor = null;
  window.AtelierAssetRefs?.clearMaterialBanner();
  clearTimeout(_dyeTimer); ++_dyePreviewRevision;
  const ov = document.getElementById("material-overlay");
  document.getElementById("mat-body").inert = false;
  document.getElementById("mat-title").textContent = item.partLabel || item.name;
  document.getElementById("mat-sub").textContent = item.game_rel || "";
  document.getElementById("mat-status").textContent = "";
  _decorateMaterialHead(item.game_rel);
  document.getElementById("mat-body").innerHTML = '<div class="spinner" style="margin:48px auto"></div>';
  if (window.AtelierContinuity) await window.AtelierContinuity.openEditor(ov, item.game_rel);
  else ov.classList.add("active");
  const stopWorking = editorWorking('material-overlay', current, 'loading');
  let res;
  try { res = await api(`/api/material_params?game_rel=${encodeURIComponent(item.game_rel)}`); }
  catch (e) { if (current()) document.getElementById("mat-body").innerHTML = `<div class="mat-empty">Error: ${_matEscape(e.message)}</div>`; stopWorking('error'); return; }
  if (!current()) { stopWorking(); return; }
  if (!res.ok) { document.getElementById("mat-body").innerHTML = `<div class="mat-empty">${_matEscape(res.error || "failed to read material")}</div>`; stopWorking('error'); return; }
  matEditor = { game_rel: item.game_rel, name: item.name,
                colors: _seedColors(res.colors, res.inten), scalars: _seedScalars(res.scalars), compareMode: "saved",
                textures: res.textures || {}, textureClasses: res.texture_classes || {},
                custom: res.custom_textures || {}, materialSource: res.material_source || "",
                materialParent: res.material_parent || "" };
  _matRemember(matEditor, res.original);
  renderMatEditor();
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
    if (di && di.dyeable && current() && matEditor) {
      const editor = matEditor;
      matEditor.dyeable = true;
      matEditor.dyeInfo = di;
      matEditor.dyeView = "preview";
      matEditor.dyeUsed = Object.keys(di.used || {}).filter(k => k !== "0").sort();
      try {
        const ao = await api(`/api/asset_opts?game_rel=${encodeURIComponent(item.game_rel)}`, { project });
        if (!current() || matEditor !== editor) return;
        matEditor.dyeOff = !!(ao && ao.opts && ao.opts.dye_off);
        matEditor.dyeMask = (ao && ao.mask) || "";
      } catch (e) { if (!current() || matEditor !== editor) return; matEditor.dyeOff = false; }
      renderMatEditor();
      dyeRefresh(0);
    }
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
// A dye preview arriving on its empty plate (the editor opening, or switching between Dyed and Region map)
// opens downwards out of the plate's top edge, as library thumbnails do (P4b.7). A live colour drag swaps
// the picture at once, and a repaint that shows the same picture again stays still.
const _dyeShown = new WeakMap();
function _dyeShow(editor, img, src, key) {
  const arriving = !img.currentSrc && _dyeShown.get(editor) !== key;
  _dyeShown.set(editor, key);
  if (arriving) img.addEventListener('load', () => window.AtelierPolish?.play(img, [{clipPath:'inset(0 0 100% 0)'}, {clipPath:'inset(0)'}],
    window.AtelierMotion?.unfoldMs || 280, window.AtelierMotion?.ease?.unfold), {once:true});
  img.src = src;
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
    if (matEditor.dyeView === "regions") {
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
  st.textContent = "Baking dyed texture…";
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
    a.href = u; a.download = matEditor.name + "_dyed.png";
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(u), 8000);
    st.textContent = "Downloaded " + a.download;
    toast("Baked dyed texture", "success");
  } catch (e) { st.textContent = "Error: " + e.message; }
  finally { stopWorking(); }
}

// The legend is the half of the ID-mask answer a picture alone can't give: which NUMBER on the map
// is which "Region N" row, how much of the skin it covers, and what colour it is set to right now.
// Clicking a row jumps to that region's colour controls.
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
    return `<div class="dye-legend-row ${undy ? "undyed" : ""}" ${undy ? "" : `onclick="matFocusRegion(${k})"`}>
      <span class="dye-sw" style="background:${sw}"></span>
      <span class="dye-legend-name">${undy ? "Undyed" : "Region " + k}</span>
      ${curSw}
      <span class="dye-legend-pct">${pct != null ? pct + "%" : ""}</span>
    </div>`;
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
  return `<div class="opt-row" style="margin:16px 0 4px">
      <label class="toggle-row ${on ? "on" : ""}">
        <span class="switch"><input type="checkbox" ${on ? "checked" : ""}
              onchange="matDyeOff(this.checked)"><span class="switch-track"></span></span>
        Paint the texture directly — turn this skin's dyeing off
        <span class="mat-immediate-tag">Saves immediately</span>
      </label>
      <div class="opt-help">The dye system recolours the shared diffuse, so an edit you paint into
        <b>BaseColor</b> is overpainted by the Region colours above and only shows on parts the mask
        leaves undyed. Switching this on ships a <b>neutral ColorID mask</b> beside the material, so
        every texel is undyed and your painted texture ships as painted. The Region colours stay
        saved — they simply stop applying.${m.dyeMask
          ? `<br><span class="muted">Adds to the mod: <b>${m.dyeMask.split("/").pop()}</b></span>` : ""}</div>
    </div>`;
}

async function matDyeOff(on) {
  if (!matEditor) return;
  matEditor.dyeOff = !!on;
  renderMatEditor();
  dyeRefresh(0);
  const st = document.getElementById("mat-status");
  try {
    // Saved on toggle rather than on Save: it is an export option on the asset, not one of the
    // material parameter edits the Save button writes into the material JSON.
    const res = await api("/api/asset_opts", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_rel: matEditor.game_rel, opts: { dye_off: !!on } }),
    });
    if (!res.ok) { st.textContent = "Error: " + (res.error || "could not save"); return; }
    st.textContent = on ? "Dyeing off — your painted BaseColor will ship as painted."
                        : "Dyeing on — the Region colours above apply again.";
    loadSidebar();
  } catch (e) { st.textContent = "Error: " + e.message; }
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
    <p class="mat-texture-help">Give a slot your own image and it ships as a <b>new texture</b> that only this
      material uses. The game texture stays as it is, so other skins that share it don't change. For 2D slots,
      Atelier keeps the slot's texture format and each side must be a power of two, such as 1024 or 2048.</p>`;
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
    </details>` : ''}${isCube ? '<p class="mat-texture-help">Use a .hdr panorama, six-face strip or HDR cubemap DDS. The preview is tone mapped; export keeps all six faces and HDR values.</p>' : ''}</div>`;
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
  const status=document.getElementById('mat-status');button.disabled=true;
  let result;
  try{result=await api('/api/material_custom_texture/location',{project,method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({game_rel:editor.game_rel,slot,name,folder})});}
  catch(error){result={ok:false,error:error.message};}
  if(editor!==matEditor||project!==_activeProjectName)return;
  button.disabled=false;
  if(!result.ok){status.textContent='Error: '+(result.error||'Could not save the package location.');return;}
  editor.custom=result.custom_textures||{};renderMatEditor();
  status.textContent='Texture will ship as /Game/Marvel/'+editor.custom[slot].game_rel;loadSidebar();
}

function matCustomTexturePick(i) {
  if (!matEditor) return;
  const slot = _matTextureSlots(matEditor)[i];
  if (!slot) return;
  _matTexTarget = { editor: matEditor, slot, project: _activeProjectName };
  _matTexInput.accept = matEditor.textureClasses?.[slot] === 'TextureCube' ? '.hdr,.dds' : '.png,.jpg,.jpeg,.tga,.bmp,.tif,.tiff,.webp';
  _matTexInput.value = "";
  _matTexInput.click();
}

_matTexInput.addEventListener("change", () => {
  const file = _matTexInput.files && _matTexInput.files[0], target = _matTexTarget;
  _matTexTarget = null;
  if (file && target) matCustomTextureUpload(target, file);
  _matTexInput.value = "";
});

async function matCustomTextureUpload({ editor, slot, project }, file) {
  const current = () => matEditor === editor && project === _activeProjectName;
  const st = document.getElementById("mat-status");
  st.textContent = `Adding ${file.name} to ${slot}…`;
  const fd = new FormData();
  fd.append("game_rel", editor.game_rel);
  fd.append("slot", slot);
  fd.append("file", file);
  const stopWorking = editorWorking('material-overlay', current, 'saving', 'texture');
  let res;
  try { res = await (await projectFetch("/api/material_custom_texture", { method: "POST", body: fd }, project)).json(); }
  catch (e) { res = { ok: false, error: e.message }; }
  finally { stopWorking(); }
  if (!current()) return;
  if (!res.ok) { st.textContent = "Error: " + (res.error || "could not add the image"); return; }
  editor.custom = res.custom_textures || {};
  renderMatEditor();
  const name = (editor.custom[slot] || {}).name || file.name;
  st.textContent = `${slot} now uses ${name}. It ships as a new texture when this material is exported.`;
  toast(`${slot}: using ${name}`, "success");
  loadSidebar();
}

async function matCustomTextureClear(i) {
  if (!matEditor) return;
  const editor = matEditor, project = _activeProjectName, slot = _matTextureSlots(editor)[i];
  const own = slot && (editor.custom || {})[slot];
  if (!own) return;
  if (!(await _confirmAction(`Use the game texture in ${slot} again? Your image ${own.source || own.name} is removed from this material.`, 'Remove custom texture?', 'Remove'))) return;
  const st = document.getElementById("mat-status");
  let res;
  try {
    res = await api("/api/material_custom_texture/clear", { project, method: "POST",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ game_rel: editor.game_rel, slot }) });
  } catch (e) { res = { ok: false, error: e.message }; }
  if (matEditor !== editor || project !== _activeProjectName) return;
  if (!res.ok) { st.textContent = "Error: " + (res.error || "could not remove the image"); return; }
  editor.custom = res.custom_textures || {};
  renderMatEditor();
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
  if (!matEditor) return;
  matEditor.dyeView = mode;
  renderMatEditor();
  dyeRefresh(0);
}

function matFocusRegion(idx) {
  if (!matEditor) return;
  const re = new RegExp("^Region\\s+" + idx + "\\s*-");
  const i  = (matEditor.colors || []).findIndex(c => re.test(c.name || ""));
  if (i < 0) return;
  const row = document.getElementById("matrow" + i);
  if (!row) return;
  const group = row.closest("details"); if (group) group.open = true;
  row.scrollIntoView({ block: "center", behavior: "smooth" });
  // flash every parameter of the region, not just the first — a region is ColorA + ColorB + channels
  (matEditor.colors || []).forEach((c, j) => {
    if (!re.test(c.name || "")) return;
    const r = document.getElementById("matrow" + j);
    if (!r) return;
    r.classList.remove("flash"); void r.offsetWidth; r.classList.add("flash");
  });
}

function matColourParameterHtml(c, i, expanded, label = "") {
  const name = _matEscape(c.name), group = `Colour ${i}`;
  const hex = _rgbHex(c.rgba[0], c.rgba[1], c.rgba[2], c.inten);
  const alpha = Math.max(0, Math.min(1, Number(c.rgba[3]) || 0));
  const splitCls = alpha < 0.999 ? " is-split" : "";
  const alphaPct = `${Math.round(alpha * 100)}%`;
  const levels = `<span class="mat-tag">Intensity</span>
    <input type="range" id="mir${i}" min="0" max="10" step="0.05" value="${Math.min(c.inten, 10)}" oninput="matInten(${i},this.value,1)">
    <input class="mat-num" id="min${i}" type="number" step="0.05" value="${+c.inten.toFixed(3)}" oninput="matInten(${i},this.value,0)">
    <span class="mat-tag mat-alpha-label">${label ? "Alpha" : "A"}</span>
    <input class="mat-num" id="matalpha${i}" type="number" step="0.01" value="${+c.rgba[3].toFixed(3)}" oninput="matAlpha(${i},this.value)">`;
  return `<div class="mat-parameter${label ? " mat-colour-card" : ""}" id="matrow${i}" data-param-name="${_matEscape((label ? label + " " : "") + c.name).toLowerCase()}" data-color-index="${i}" onclick="_setMatActiveColor(${i})">
    <div class="mat-row">
      <label for="mathx${i}" title="${name}">${label || name}<span class="mat-changed" aria-hidden="true"></span></label>
      <span class="mat-color-well${splitCls}" id="matwell${i}" style="--mat-rgb:${hex};--mat-alpha-pct:${alphaPct}"><input type="color" id="matsw${i}" value="${hex}" onfocus="_setMatActiveColor(${i})" oninput="matColor(${i},this.value)"></span>
      <input class="mat-hex" id="mathx${i}" type="text" spellcheck="false"
        title="Type or paste a colour — ${COLOR_LABELS[_colorMode]}"
        value="${fmtColor01(c.rgba[0] / Math.max(c.inten, 1e-6), c.rgba[1] / Math.max(c.inten, 1e-6), c.rgba[2] / Math.max(c.inten, 1e-6))}"
        onfocus="_setMatActiveColor(${i})"
        onchange="matColorText(${i},this)">
      ${label ? "" : levels}
    </div>
    ${_matComparison("colors", i)}
    ${label ? `<details class="mat-colour-levels" data-mat-group="${group}" ${expanded.get(group) ? "open" : ""}>
      <summary>Intensity and alpha</summary><div class="mat-level-fields">${levels}</div>
    </details>` : ""}
  </div>`;
}

function matColourGroupsHtml(colors, expanded) {
  if (!colors.length) return "";
  const featured = new Map(), groups = new Map();
  const names = colors.map(c => String(c.name ?? "").toLowerCase().replace(/[\s_-]+/g, ""));
  for (const [pattern, label] of [
    [/^(?:basetint|basecolor|basecolour|maincolor|maincolour|albedo(?:color)?|diffuse(?:color)?|tint)$/, "Main colour"],
    [/^(?:extra)?specular(?:tint|color|colour)$/, "Specular tint"],
    [/^(?:emissive|glow)(?:tint|color|colour)$/, "Glow colour"],
  ]) {
    const i = names.findIndex(name => pattern.test(name));
    if (i >= 0) featured.set(i, label);
  }
  colors.forEach((c, i) => {
    if (featured.has(i)) return;
    const region = /^Region\s+(\d+)\s*-/.exec(c.name);
    const group = region ? `Dye region ${region[1]}`
      : /shade|rimlight|specular|emissive|ambient|fresnel/i.test(c.name) ? "Shading and lighting"
      : "Other colour parameters";
    if (!groups.has(group)) groups.set(group, []);
    groups.get(group).push(i);
  });
  let h = `<div class="mat-section with-ctl">${featured.size ? "Surface colours" : "Colour parameters"} ${colorModeSeg()}</div>`;
  if (featured.size) {
    h += `<div class="mat-colour-cards">${Array.from(featured, ([i, label]) => matColourParameterHtml(colors[i], i, expanded, label)).join("")}</div>`;
  }
  for (const [name, rows] of groups) {
    const open = expanded.get(name) ?? (name.startsWith("Dye region ") || !featured.size);
    h += `<details class="mat-parameter-group" data-mat-group="${name}" ${open ? "open" : ""}>
      <summary>${name}<span>${rows.length}</span></summary>
      ${rows.map(i => matColourParameterHtml(colors[i], i, expanded)).join("")}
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
  if (row) row.classList.add("is-palette-target");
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
  const query = (matEditor.paramFilter || "").trim().toLowerCase();
  const changedOnly = !!matEditor.changedOnly;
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
  const previousSwatches = window.AtelierPolish?.swatchesBefore();
  const expanded = new Map([...body.querySelectorAll("details[data-mat-group]")].map(d => [d.dataset.matGroup, d.open]));
  const previousPreview = body.querySelector("#dye-prev");
  if (previousPreview?.dataset.url) URL.revokeObjectURL(previousPreview.dataset.url);
  const filterValue = _matEscape(m.paramFilter || "");
  const changedOnly = !!m.changedOnly;
  let h = `<div class="mat-workflow-toolbar">
    <span id="mat-dirty" class="mat-dirty" role="status" aria-live="polite"></span>
    <div class="mat-compare-controls"><span>Compare</span>
      <button type="button" class="seg-btn ${m.compareMode === "saved" ? "on" : ""}" aria-pressed="${m.compareMode === "saved"}" onclick="matCompare('saved')">Saved values</button>
      <button type="button" class="seg-btn ${m.compareMode === "original" ? "on" : ""}" aria-pressed="${m.compareMode === "original"}" onclick="matCompare('original')">Game original</button>
    </div>
    <button type="button" id="mat-revert" class="btn" onclick="matRevertDraft()">Revert unsaved</button>
  </div>
  <div class="mat-filter-bar">
    <input id="mat-param-search" class="mat-filter-input" type="search" placeholder="Filter parameters…" aria-label="Filter material parameters" value="${filterValue}" oninput="matSetFilter(this.value)">
    <button type="button" id="mat-changed-only" class="seg-btn ${changedOnly ? "on" : ""}" aria-pressed="${changedOnly}" onclick="matToggleChangedOnly()">Changed only</button>
  </div>
  <div id="mat-project-palette"></div>
  <p id="mat-filter-empty" class="mat-filter-empty" hidden>No parameters match this filter.</p>`;
  h += materialReplacementHtml(m, expanded);
  if (m.dyeable) {
    const used = (m.dyeUsed || []).length ? `regions ${m.dyeUsed.join(", ")}` : "no regions in mask";
    const reg  = m.dyeView === "regions";
    h += `<div class="mat-section with-ctl">Dye preview <span class="mat-tag">${used}</span>
        <span class="seg">
          <button class="seg-btn ${reg ? "" : "on"}" onclick="dyeView('preview')">Dyed</button>
          <button class="seg-btn ${reg ? "on" : ""}" onclick="dyeView('regions')">Region map</button>
        </span></div>
      <div class="mat-row" style="align-items:flex-start;gap:16px">
        <img id="dye-prev" alt="dye preview"
             style="width:230px;height:230px;object-fit:contain;background:#0d0d10;border:1px solid var(--bd);border-radius:6px">
        <div style="flex:1;font-size:12px;line-height:1.5" class="muted">
          ${reg ? `Every texel of this skin belongs to one of the mask's <b>regions</b>, and each region
              is one set of <b>Region N</b> colours below. The numbers on the map are those N.
              Grey is undyed — no Region colour reaches it.`
                : `This skin recolours through its <b>ColorID</b> mask — the diffuse is shared across chromas,
              so the <b>Region N</b> colours below are what actually change its look.
              Edit any of them to see this update live.`}
          ${_dyeLegendHtml(m)}
          <div style="margin-top:12px;display:flex;gap:8px;flex-wrap:wrap">
            <button class="btn" onclick="dyeDownload()"><i data-lucide="download" size="13"></i> Download dyed texture</button>
            <button class="btn" onclick="matTexturesDownload()"><i data-lucide="folder-down" size="13"></i> Download all textures</button>
          </div>
        </div>
      </div>
      ${_dyeOffHtml(m)}`;
  }
  h += matColourGroupsHtml(m.colors, expanded);
  if (m.scalars.length) {
    const open = expanded.get("Scalars") ?? !m.colors.length;
    h += `<details class="mat-parameter-group" data-mat-group="Scalars" ${open ? "open" : ""}><summary>Scalar parameters<span>${m.scalars.length}</span></summary>`;
    m.scalars.forEach((s, i) => {
      const escaped = _matEscape(s.name);
      h += `<div class="mat-parameter" id="matscalar${i}" data-param-name="${escaped.toLowerCase()}"><div class="mat-row">
        <label for="msn${i}" title="${escaped}">${escaped}<span class="mat-changed"></span></label>
        <input type="range" id="msr${i}" min="${Math.min(0, s.orig)}" max="${s.max}" step="${s.max / 1000}" value="${s.value}" oninput="matScalar(${i},this.value,1)">
        <input class="mat-num wide" id="msn${i}" type="number" step="any" value="${s.value}" oninput="matScalar(${i},this.value,0)">
      </div>${_matComparison("scalars", i)}</div>`;
    });
    h += `</details>`;
  }
  h += _matTexturesHtml(m, expanded);
  // Appended, not assigned: a dyeing material with no exposed Region params still has a preview and
  // a dye-off toggle above, and replacing the body would throw both away along with the only
  // controls that material has.
  if (!m.colors.length && !m.scalars.length)
    h += `<div class="mat-empty">This material exposes no editable colour or scalar parameters.</div>`;
  body.innerHTML = h;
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
  if (matActiveColorIndex >= m.colors.length) matActiveColorIndex = 0;
  _syncMatActiveColorHighlight();
  window.AtelierProjectPalette?.mount(document.getElementById("mat-project-palette"), {
    onPick: hex => {
      if (!matEditor?.colors?.length) return;
      const idx = Math.min(Math.max(0, matActiveColorIndex), matEditor.colors.length - 1);
      matColor(idx, hex, "");
      const sw = document.getElementById("matsw" + idx);
      if (sw) sw.value = hex;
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
  if (!(await _confirmAction(`Replace ${editor.name} with ${source}? This saves immediately, replacing the parameters and clearing custom images assigned to individual slots.`
    + (materialDirtyCount() ? " Unsaved parameter changes will be discarded." : ""), 'Replace material?', 'Replace'))) return;
  if (matEditor !== editor || project !== _activeProjectName || _materialSaving.has(editor)) return;
  const current = () => matEditor === editor && project === _activeProjectName;
  _materialSaving.add(editor); _matRefreshDirty();
  document.getElementById("mat-body").inert = true;
  status.textContent = "Replacing material…";
  const stopWorking = editorWorking('material-overlay', current);
  try {
    const res = await api("/api/material_replace", { project, method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_rel: editor.game_rel, source_game_rel: source }) });
    if (!res.ok) throw new Error(res.error || "Replacement failed");
    if (project === _activeProjectName) loadSidebar();
    if (!current()) { toast(`${project}: Replaced ${editor.name}`, "success"); return; }
    const revision = ++_materialOpenRevision;
    editor.colors = _seedColors(res.colors, res.inten); editor.scalars = _seedScalars(res.scalars);
    editor.textures = res.textures || {}; editor.textureClasses = res.texture_classes || {};
    editor.custom = res.custom_textures || {}; editor.materialSource = res.material_source || "";
    editor.materialParent = res.material_parent || "";
    editor.sourceDraft = editor.materialSource; editor.compareMode = "saved";
    editor.dyeable = false; editor.dyeOff = false;
    _matRemember(editor);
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
  const oldSwatches = window.AtelierPolish?.swatchesBefore();
  const c = matEditor.colors[i], n = Math.max(c.inten, 1e-6);
  const set = (id, val) => { const el = document.getElementById(id); if (el && id !== except) el.value = val; };
  set("mathx" + i, fmtColor01(c.rgba[0] / n, c.rgba[1] / n, c.rgba[2] / n));
  set("matsw" + i, _rgbHex(c.rgba[0], c.rgba[1], c.rgba[2], c.inten));
  set("mir" + i, Math.min(c.inten, 10));
  set("min" + i, +c.inten.toFixed(3));
  const t = document.getElementById("mathx" + i); if (t) t.classList.remove("bad");
  _matUpdateWell(i);
  _matRefreshDirty();
  if (matEditor?.changedOnly) applyMatFilter();
  window.AtelierPolish?.swatchesAfter(oldSwatches, matEditor.colors);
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

function matColorText(i, el) {
  _setMatActiveColor(i);
  const rgb = parseColor01(el.value);
  if (!rgb) { el.classList.add("bad"); return; }          // leave what they typed so it can be fixed
  const c = matEditor.colors[i], n = Math.max(c.inten, 1e-6);
  c.rgba[0] = rgb[0] * n; c.rgba[1] = rgb[1] * n; c.rgba[2] = rgb[2] * n;
  el.value = fmtColor01(rgb[0], rgb[1], rgb[2]);          // normalise what they typed
  _matSyncRow(i, el.id);
  _matHistoryRecord();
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
  return { game_rel: editor.game_rel, colors, scalars, inten };
}

async function saveMaterial() {
  if (!matEditor || _materialSaving.has(matEditor)) return;
  const editor = matEditor, project = _activeProjectName, name = editor.name;
  const submitted = materialSaveSnapshot(editor);
  _matHistory?.endStep();
  const body = JSON.stringify(submitted);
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
      body,
    });
  } catch (e) { res = { ok: false, error: e.message }; }
  try {
    if (res?.ok) {
      const newerEdits = isCurrent() && JSON.stringify(materialSaveSnapshot(editor)) !== body;
      const n = Object.keys(submitted.inten).length;
      const intenLost = n > 0 && res.inten_saved !== true;
      stopWorking();
      const status = "Submitted changes saved; newer edits remain unsaved.";
      let message = newerEdits ? `${name}: ${status}` : `Saved: ${name}`;
      if (intenLost) message += `\nColour intensities could not be saved for this project — ${n} colour${n === 1 ? "" : "s"} ` +
        `will reopen with the intensity folded in (same colour in game, different numbers).`;
      notify(message, intenLost || newerEdits ? "warning" : "success", intenLost || newerEdits ? 8000 : 3200);
      if (project === _activeProjectName) { loadSidebar(); _refreshEditedSwatches(submitted.game_rel, Object.values(submitted.colors)); }
      if (isCurrent()) {
        const refs = _materialReferences.get(editor);
        if (refs) refs.saved = {
          colors: _seedColors(Object.entries(submitted.colors).map(([name, rgba]) => ({ name, rgba })), intenLost ? res.inten : submitted.inten),
          scalars: _seedScalars(Object.entries(submitted.scalars).map(([name, value]) => ({ name, value })))
        };
        if (newerEdits) document.getElementById("mat-status").textContent = status;
        else closeMaterialEditor(true);
      }
    } else {
      stopWorking('error');
      const message = "Error: " + (res?.error || "save failed");
      if (isCurrent()) document.getElementById("mat-status").textContent = message;
      notify(`${name} — ${message}`, "error", 6000);
    }
  } finally { stopWorking(); _materialSaving.delete(editor); if (isCurrent()) { renderMatEditor(); dyeRefresh(0); } }
}

async function resetMaterial() {
  if (!matEditor || _materialSaving.has(matEditor)) return;
  const editor = matEditor, project = _activeProjectName;
  const ownTextures = Object.keys(matEditor.custom || {}).length;
  if (!(await _confirmAction("Restore this material's original game values? This replaces the project's saved material parameters and discards the current draft."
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
      body: JSON.stringify({ game_rel: editor.game_rel }),
    });
    if (!current()) return;
    if (res.ok) {
      const newer = !structural && JSON.stringify(materialSaveSnapshot(editor)) !== submitted;
      if (!newer) { editor.colors = _seedColors(res.colors, res.inten); editor.scalars = _seedScalars(res.scalars); }
      const original = { colors: _seedColors(res.colors, res.inten), scalars: _seedScalars(res.scalars) };
      _materialReferences.set(editor, { saved: original, original });
      _matHistory?.reset(original);
      if (newer) _matHistoryRecord();
      editor.custom = res.custom_textures || {};
      editor.materialSource = "";
      editor.materialParent = "";
      editor.dyeable = false; editor.dyeOff = false;
      if (res.textures) { editor.textures = res.textures; editor.textureClasses = res.texture_classes || {}; }
      renderMatEditor();
      dyeRefresh(0); loadSidebar();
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

async function closeMaterialEditor(force = false) {
  if (force !== true && materialDirtyCount() && !(await _confirmAction("Discard unsaved material parameters?"))) return false;
  ++_materialOpenRevision; ++_dyePreviewRevision; clearTimeout(_dyeTimer);
  const img = document.getElementById("dye-prev");
  if (img?.dataset.url) URL.revokeObjectURL(img.dataset.url);
  const overlay = document.getElementById('material-overlay');
  _decorateMaterialHead('');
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
async function _discardUnsaved(dirty, what) { return !dirty || await _confirmAction(`Discard unsaved ${what}?`); }
function _curveDirty() { return !!curveEditor && _curveChangedChannels(curveEditor).length > 0; }
function _vfxDirty() { return !!vfxEditor && _vfxSnapshot(vfxEditor) !== vfxEditor.baseline; }
function _worldDirty() { return !!worldEditor && _editSnapshot(worldEditor.edits) !== worldEditor.baseline; }
function _textDirty() { return !!textEditor && _editSnapshot(textEditor.edits) !== textEditor.baseline; }
function _otherEditorsDirty() {
  const open = id => document.getElementById(id)?.classList.contains("active");
  return (open("curve-overlay") && _curveDirty()) || (open("vfx-overlay") && _vfxDirty())
      || (open("world-overlay") && _worldDirty()) || (open("text-overlay") && _textDirty());
}

window.addEventListener("beforeunload", event => {
  if (materialDirtyCount() || (matEditor && _materialSaving.has(matEditor))) {
    event.preventDefault(); event.returnValue = "Material parameters have unsaved changes.";
  } else if (_otherEditorsDirty() || curveEditor && _curveSaving.has(curveEditor) || vfxEditor && _vfxSaving.has(vfxEditor)) {
    event.preventDefault(); event.returnValue = "An editor has unsaved changes.";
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
  for (let i = 1; i < keys.length; i++) {
    const a = keys[i - 1], b = keys[i];
    if (t <= b.time) { const sp = b.time - a.time; return a.value + (b.value - a.value) * (sp ? (t - a.time) / sp : 0); }
  }
  return keys[keys.length - 1].value;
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
  window.AtelierRoster?.rememberEditor(item.game_rel,'curve',_activeProjectName);
  _syncBulkEditorAction();
  const ov = document.getElementById("curve-overlay");
  document.getElementById("curve-title").textContent = item.name;
  document.getElementById("curve-sub").textContent = item.game_rel || "";
  document.getElementById("curve-status").textContent = "";
  _decorateMaterialHead(item.game_rel, 'curve-overlay');
  document.getElementById("curve-body").inert = false;
  document.getElementById("curve-body").innerHTML = '<div class="spinner" style="margin:48px auto"></div>';
  if (window.AtelierContinuity) await window.AtelierContinuity.openEditor(ov, item.game_rel);
  else ov.classList.add("active");
  if (!current()) return;
  const stopWorking = editorWorking('curve-overlay', current, 'loading');
  let res;
  try { res = await api(`/api/curve_params?game_rel=${encodeURIComponent(item.game_rel)}`, {project}); }
  catch (e) { if (current()) document.getElementById("curve-body").textContent = 'Error: ' + e.message; return; }
  finally { stopWorking(res?.ok ? 'success' : 'error'); }
  if (!current()) return;
  if (!res.ok) { document.getElementById("curve-body").textContent = res.error || "Failed to read curve"; return; }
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
  const t0 = stops[0].time, t1 = stops[stops.length - 1].time;
  return { t0, t1, span: (t1 - t0) || 1 };
}

function _curveStopPercent(time, domain) {
  if (domain.t1 > domain.t0) return Math.max(0, Math.min(100, ((time - domain.t0) / domain.span) * 100));
  return Math.max(0, Math.min(100, time * 100));
}

function _selectCurveStop(time) {
  _curveSelectedTime = time;
  const body = document.getElementById("curve-body");
  if (!body) return;
  let firstMatch = null;
  body.querySelectorAll(".curve-key").forEach(row => {
    const tInput = row.querySelector('input[title="time"]');
    const rowTime = parseFloat(tInput?.value);
    const match = Number.isFinite(rowTime) && Math.abs(rowTime - time) < 1e-4;
    row.classList.toggle("is-stop-selected", match);
    if (match && !firstMatch) firstMatch = row;
  });
  body.querySelectorAll(".curve-stop-handle").forEach(btn => {
    const bt = parseFloat(btn.dataset.time);
    btn.classList.toggle("is-active", Number.isFinite(bt) && Math.abs(bt - time) < 1e-4);
  });
  firstMatch?.scrollIntoView({ block: "nearest" });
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
      const dragMin = Math.min(0, domain.t0);
      const dragMax = Math.max(1, domain.t1);
      const dragSpan = (dragMax - dragMin) || 1;
      const startX = event.clientX;
      let moved = false;
      let currentTime = originTime;
      _curveDraggingStop = true;
      handle.classList.add("is-dragging");

      const onMove = ev => {
        if (!handle.hasPointerCapture(ev.pointerId)) return;
        if (!moved && Math.abs(ev.clientX - startX) < 3) return;
        moved = true;
        const ratio = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
        const nextTime = Math.round((dragMin + ratio * dragSpan) * 1000) / 1000;
        if (nextTime === currentTime) return;
        currentTime = nextTime;
        const body = document.getElementById("curve-body");
        for (const { ch, i } of members) {
          if (c.channels[ch]?.[i]) c.channels[ch][i].time = nextTime;
          const row = body?.querySelector(`.curve-key[data-ch="${ch}"][data-index="${i}"] input[title="time"]`);
          if (row) row.value = String(nextTime);
        }
        c.stops = _resampleStops(c.channels);
        const grad = document.getElementById("curve-grad");
        if (grad) grad.style.background = _curveGradCss(c.stops);
        const liveDomain = _curveStopDomain(c.stops);
        handle.style.left = _curveStopPercent(nextTime, liveDomain).toFixed(2) + "%";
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
  let h = `<div class="curve-grad-shell">
    <div class="curve-preview" id="curve-grad"></div>
    <div class="curve-stop-track" id="curve-stop-track"></div>
    <div class="curve-grad-hint">Drag stops to retime · Click a stop to highlight its keys</div>
  </div>`;
  for (const ch of CURVE_CH) {
    const keys = c.channels[ch] || [];
    h += `<div class="mat-section curve-ch-head" data-ch="${ch}">
      <span class="curve-ch-label"><i class="curve-ch-dot" aria-hidden="true"></i>${ch} channel — ${keys.length} key${keys.length !== 1 ? "s" : ""}</span>
      <button class="btn btn-small" onclick="curveAddKey('${ch}')">+ key</button></div>`;
    keys.forEach((k, i) => {
      const cubic = (k.interp || "RCIM_Linear") === "RCIM_Cubic";
      h += `<div class="curve-key" data-ch="${ch}" data-index="${i}">
        <input class="editor-field" type="number" step="any" title="time" style="width:72px" value="${k.time}" oninput="curveKeyField('${ch}',${i},'time',this.value)">
        <input class="editor-field" type="number" step="any" title="value" style="width:88px" value="${k.value}" oninput="curveKeyField('${ch}',${i},'value',this.value)">
        <select title="interpolation" onchange="curveKeyField('${ch}',${i},'interp',this.value)">
          ${CURVE_INTERP.map(m => `<option value="${m}" ${m === (k.interp || "RCIM_Linear") ? "selected" : ""}>${m.slice(5)}</option>`).join("")}
        </select>
        ${cubic ? `<input class="editor-field" type="number" step="any" title="arrive tangent" style="width:72px" value="${k.arriveTangent || 0}" oninput="curveKeyField('${ch}',${i},'arriveTangent',this.value)">
        <input class="editor-field" type="number" step="any" title="arrive tangent weight" style="width:64px" value="${k.arriveTangentWeight || 0}" oninput="curveKeyField('${ch}',${i},'arriveTangentWeight',this.value)">
        <input class="editor-field" type="number" step="any" title="leave tangent" style="width:72px" value="${k.leaveTangent || 0}" oninput="curveKeyField('${ch}',${i},'leaveTangent',this.value)">
        <input class="editor-field" type="number" step="any" title="leave tangent weight" style="width:64px" value="${k.leaveTangentWeight || 0}" oninput="curveKeyField('${ch}',${i},'leaveTangentWeight',this.value)">` : ""}
        <button class="sb-clear" title="remove key" onclick="curveRemoveKey('${ch}',${i})"><i data-lucide="x" size="13"></i></button>
      </div>`;
    });
  }
  document.getElementById("curve-body").innerHTML = h;
  lucide.createIcons({ nodes: [document.getElementById("curve-body")] });
  const g = document.getElementById("curve-grad"); if (g) g.style.background = _curveGradCss(c.stops);
  _renderCurveStops();
}

function _curveTouch() {
  curveEditor.stops = _resampleStops(curveEditor.channels);
  const g = document.getElementById("curve-grad"); if (g) g.style.background = _curveGradCss(curveEditor.stops);
  if (!_curveDraggingStop) _renderCurveStops();
}

function curveKeyField(ch, i, field, v) {
  const c = curveEditor; if (!c || !c.channels[ch] || !c.channels[ch][i]) return;
  if (field === "interp") { c.channels[ch][i].interp = v; _curveTouch(); _curveHistoryRecord(); renderCurveEditor(); return; }
  const val = parseFloat(v); if (isNaN(val)) return;
  c.channels[ch][i][field] = val;
  _curveTouch();
  _curveHistoryRecord("field:" + ch + ":" + i + ":" + field);
}

function curveAddKey(ch) {
  const c = curveEditor; const keys = c.channels[ch] || (c.channels[ch] = []);
  const t = keys.length ? Math.min(1, (+keys[keys.length - 1].time || 0) + 0.1) : 0;
  keys.push({ time: t, value: 0, interp: "RCIM_Linear", arriveTangent: 0, arriveTangentWeight: 0, leaveTangent: 0, leaveTangentWeight: 0 });
  _curveTouch(); _curveHistoryRecord(); renderCurveEditor();
}

function curveRemoveKey(ch, i) {
  const c = curveEditor; if (!c.channels[ch]) return;
  c.channels[ch].splice(i, 1); _curveTouch(); _curveHistoryRecord(); renderCurveEditor();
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
      toast(`Saved: ${c.name}`, "success"); loadSidebar();
      if (newer) document.getElementById("curve-status").textContent = "Submitted edits saved; newer changes remain unsaved.";
      else closeCurveEditor(true);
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
  ov.classList.remove('has-motionboard');
  document.getElementById("vfx-title").textContent = item.name;
  document.getElementById("vfx-sub").textContent = item.game_rel || "";
  document.getElementById("vfx-status").textContent = "";
  document.getElementById("vfx-body").innerHTML = '<div class="spinner" style="margin:48px auto"></div>';
  if (window.AtelierContinuity) await window.AtelierContinuity.openEditor(ov, item.game_rel);
  else ov.classList.add("active");
  const stopWorking = editorWorking('vfx-overlay', current, 'loading');
  let res;
  try { res = await api(`/api/vfx_params?game_rel=${encodeURIComponent(item.game_rel)}`, {project}); }
  catch (e) { if (current()) document.getElementById("vfx-body").textContent = 'Error: ' + e.message; return; }
  finally { stopWorking(res?.ok ? 'success' : 'error'); }
  if (!current()) return;
  if (!res.ok) { document.getElementById("vfx-body").textContent = res.error || 'Failed to read VFX'; return; }
  vfxEditor = { game_rel: item.game_rel, name: item.name, kind: res.kind || "niagara",
                scalars: (res.scalars || []).map(x => ({ ...x })),
                vectors: (res.vectors || []).map(x => ({ ...x, inten: _pickInten(x.rgba, res.inten, x.name) })),
                groups: (res.groups || []).map(g => ({ ...g, stops:g.stops.map(s=>s.slice()), inten: _vfxInten(g, res.inten) })),
                unsupportedExports: res.unsupported_exports || [], unmatchedEdits: res.unmatched_edits || 0 };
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
  const v = vfxEditor;
  let h = `<div class="mat-row" style="align-items:flex-start">
      <div style="font-size:12px;line-height:1.5" class="muted">
        These are <b>global</b> parameters: every material that reads this collection sees the change,
        not only the skin that led you here. That is also why editing them is enough on its own —
        no per-material override needed.
      </div></div>`;
  if (!v.vectors.length && !v.scalars.length)
    return `<div class="mat-empty">This collection exposes no parameters.</div>`;
  if (v.vectors.length) {
    h += `<div class="mat-section with-ctl">Vector parameters ${colorModeSeg()}</div>`;
    v.vectors.forEach((p, i) => {
      const n = Math.max(p.inten, 1e-6);
      h += `<div class="mat-row">
        <label title="${p.name}">${p.name}</label>
        <input type="color" id="mpcsw${i}" value="${_rgbHex(p.rgba[0], p.rgba[1], p.rgba[2], p.inten)}" oninput="mpcColor(${i},this.value)">
        <input class="mat-hex" id="mpchx${i}" type="text" spellcheck="false"
               title="Type or paste a colour — ${COLOR_LABELS[_colorMode]}"
               value="${fmtColor01(p.rgba[0] / n, p.rgba[1] / n, p.rgba[2] / n)}" onchange="mpcColorText(${i},this)">
        <span class="mat-tag">intensity</span>
        <input type="range" id="mpcir${i}" min="0" max="10" step="0.05" value="${Math.min(p.inten, 10)}" oninput="mpcInten(${i},this.value,1)">
        <input class="mat-num" id="mpcin${i}" type="number" step="0.05" value="${+p.inten.toFixed(3)}" oninput="mpcInten(${i},this.value,0)">
        <span class="mat-tag">A</span>
        <input class="mat-num" type="number" step="0.01" value="${+p.rgba[3].toFixed(3)}" oninput="mpcAlpha(${i},this.value)">
      </div>`;
    });
  }
  if (v.scalars.length) {
    h += `<div class="mat-section">Scalar parameters</div>`;
    v.scalars.forEach((p, i) => {
      const max = Math.max(Math.abs(p.value) * 3, 1);
      h += `<div class="mat-row">
        <label title="${p.name}">${p.name}</label>
        <input type="range" id="mpcsr${i}" min="${Math.min(0, p.value)}" max="${max}" step="${max / 1000}" value="${p.value}" oninput="mpcScalar(${i},this.value,1)">
        <input class="mat-num wide" id="mpcsn${i}" type="number" step="any" value="${p.value}" oninput="mpcScalar(${i},this.value,0)">
      </div>`;
    });
  }
  return h;
}

function _mpcSyncRow(i, except) {
  const p = vfxEditor.vectors[i], n = Math.max(p.inten, 1e-6);
  const set = (id, val) => { const el = document.getElementById(id); if (el && id !== except) el.value = val; };
  set("mpchx" + i, fmtColor01(p.rgba[0] / n, p.rgba[1] / n, p.rgba[2] / n));
  set("mpcsw" + i, _rgbHex(p.rgba[0], p.rgba[1], p.rgba[2], p.inten));
  set("mpcir" + i, Math.min(p.inten, 10));
  set("mpcin" + i, +p.inten.toFixed(3));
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
  if (v.kind === "mpc") { document.getElementById("vfx-body").innerHTML = renderMpcEditor(); return; }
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
  g.stops[si][ci] = x;
  _refreshVfxGroup(gi);
  _vfxHistoryRecord("vfx:" + gi + ":" + si + ":" + ci);
}

function vfxStop(gi, si, hex) {
  const g = vfxEditor.groups[gi], n = Math.max(g.inten, 1e-6), s = g.stops[si];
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
  const g = vfxEditor.groups[gi], o = Math.max(g.inten, 1e-6), nv = parseFloat(val) || 0, k = nv / o;
  if (!Number.isFinite(nv) || g.stops.some(s=>s.slice(0,3).some(x=>!Number.isFinite(x*k) || Math.abs(x*k)>3.4028234663852886e38))) return;
  delete g.restore_original;
  g.stops.forEach(s => { s[0] *= k; s[1] *= k; s[2] *= k; });
  g.inten = nv;
  const other = document.getElementById((fromRange ? "vinn" : "vint") + gi); if (other) other.value = val;
  _refreshVfxGroup(gi);
  _vfxHistoryRecord("vfxinten:" + gi);
}

async function saveVfx() {
  const v = vfxEditor; if (!v || _vfxSaving.has(v)) return;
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
        else closeVfxEditor(true);
      }
    } else { stopWorking('error'); if (current()) document.getElementById("vfx-status").textContent = "Error: " + (res.error || "save failed"); }
  } catch (e) { stopWorking('error'); if (current()) document.getElementById("vfx-status").textContent = "Error: " + e.message; }
  finally {
    stopWorking?.();
    _vfxSaving.delete(v);
    document.getElementById('vfx-save').disabled = document.getElementById('vfx-reset').disabled = false;
    if (current()) _syncHistoryButtons("vfx", _vfxHistory);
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
    _vfxSaving.delete(v); document.getElementById('vfx-body').inert = false;
    document.getElementById('vfx-save').disabled = document.getElementById('vfx-reset').disabled = false;
    if (current()) _syncHistoryButtons("vfx", _vfxHistory);
  }
}
async function closeVfxEditor(force = false) {
  if (force !== true && vfxEditor && _vfxSaving.has(vfxEditor)) { document.getElementById('vfx-status').textContent = 'Wait for this save or reset to finish before closing.'; return false; }
  if (force !== true && _vfxDirty() && !(await _discardUnsaved(true, "VFX edits"))) return false;
  ++_vfxOpenRevision; window.AtelierMotionboard?.destroy();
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
    const result = await window.AtelierJobs.cancelCurrent('import', importing?.project);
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
function _bulkTypeSelection(type) {
  const eligible = item => item.file_type === type && item.game_rel;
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
    window.AtelierBulkEdit.open(selection, _activeProjectName, {kind:'material'}); return;
  }
  const eligible = item => ['curve','vfx'].includes(item.file_type) && item.game_rel;
  const query = _libraryQuery().toLowerCase();
  const folder = AtelierLibraryTools.filter(allItems.map(_makeCard), query).filter(eligible);
  const current = _bulkEditorKind === 'curve' ? curveEditor : vfxEditor;
  const edited = Object.values(sidebarData).filter(i => i.selected && eligible(i) && i.game_rel !== current.game_rel);
  edited.unshift({name:current.name,game_rel:current.game_rel,file_type:_bulkEditorKind});
  window.AtelierBulkEdit.open({edited, folder}, _activeProjectName);
});
window.addEventListener('atelier-bulk-saved', event => {
  if (event.detail.project === _activeProjectName) {
    loadSidebar(); renderGrid();
    if (_bulkEditorKind === 'material' && matEditor && !materialDirtyCount() && !_materialSaving.has(matEditor)) openMaterialEditor(matEditor);
    else if (_bulkEditorKind === 'curve' && curveEditor && !_curveDirty()) openCurveEditor(curveEditor);
    else if (_bulkEditorKind === 'vfx' && vfxEditor && !_vfxDirty()) openVfxEditor(vfxEditor);
  }
});
document.getElementById('add-asset-open').addEventListener('click', () => {
  if (matEditor || curveEditor || vfxEditor || worldEditor || textEditor || window.AtelierViewport?.hasPendingEdits?.()) {
    toast('Close the asset editor and resolve its drafts before adding an asset.', 'warning'); return;
  }
  window.AtelierAddAsset.open(nav.path || '');
});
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
document.getElementById('process-s-maps').addEventListener('click', () => {
  if (matEditor || curveEditor || vfxEditor || window.AtelierViewport?.hasPendingEdits?.()) {
    toast('Close the asset editor and resolve its drafts before processing S maps.', 'warning'); return;
  }
  window.AtelierSMapsUI.process();
});
window.addEventListener('atelier-s-maps-error', event => {
  if (event.detail.project === _activeProjectName) toast(_esc(event.detail.error), 'warning', 8000);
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
  } catch (error) { toast(_esc('S maps saved; could not refresh previews: ' + error.message), 'warning', 8000); }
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

function refreshEditedTexture(gameRel, tok, animate = true, ver = '', project = '') {
  if (!gameRel) return;
  const targetProject = project || _activeProjectName;
  const stamp = ver || String(Date.now());
  window.dispatchEvent(new CustomEvent('atelier:asset-updated', {
    detail: { game_rel: gameRel, project: targetProject, ver: stamp, token: tok || '' },
  }));
  if (project && project !== _activeProjectName) return;
  const images = new Set(document.querySelectorAll(
    `#grid-area img[data-game-rel="${CSS.escape(gameRel)}"]`));
  if (tok) {
    document.querySelectorAll(`img[data-token="${CSS.escape(tok)}"],
      #sidebar-list .sb-item[data-token="${CSS.escape(tok)}"] .sb-thumb img`)
      .forEach(img => images.add(img));
  }
  const query = new URLSearchParams({game_rel: gameRel, _project: targetProject, _t: stamp});
  const src = `/api/preview?${query}`;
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
    banner.hidden = false;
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
    if (!importing && !suppressed) window.AtelierPolish?.fly(d.game_rel);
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
  document.getElementById("usmap-update-banner").hidden = true;
});

// ── sidebar / export ──────────────────────────────────────────────────────────
let _sidebarRequest = 0;

async function _readSidebarItems(project) {
  const data = await api("/api/imported", {project}).catch(() => null);
  return Array.isArray(data) ? data : null;
}

async function loadSidebar() {
  const requestId = ++_sidebarRequest, project = _activeProjectName;
  window.AtelierEmptyAssetsUI?.begin();
  const data = await _readSidebarItems(project);
  if (requestId !== _sidebarRequest || project !== _activeProjectName) return;
  if (!data) {
    toast("Could not refresh the Mod tray.", "warning");
    return;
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
  renderSidebar();
}

function refreshSidebarEntry(game_rel, name, skin_id, imported) {
  const project = _activeProjectName, requestId = ++_sidebarRequest;
  window.AtelierEmptyAssetsUI?.begin();
  if (imported?.token && imported.game_rel === game_rel) {
    const previous = sidebarData[imported.token];
    sidebarData[imported.token] = {...imported, selected: previous?.selected ?? imported.selected};
    window.AtelierEmptyAssetsUI?.confirmed(project, Object.keys(sidebarData).length);
    renderSidebar();
    window.AtelierPolish?.fly(game_rel);
    return Promise.resolve(sidebarData[imported.token]);
  }
  return _readSidebarItems(project).then(data => {
    if (!data || project !== _activeProjectName) return;
    if (requestId !== _sidebarRequest) return data.find(item=>item.game_rel===game_rel);
    data.forEach(item => {
      if (!sidebarData[item.token]) sidebarData[item.token] = { ...item };
      else {
        const wasSelected = sidebarData[item.token].selected;
        Object.assign(sidebarData[item.token], item, { selected: wasSelected });
      }
    });
    window.AtelierEmptyAssetsUI?.confirmed(project, Object.keys(sidebarData).length);
    renderSidebar();
    window.AtelierPolish?.fly(game_rel);
    return data.find(item=>item.game_rel===game_rel);
  });
}

function sbSubLabel(item) {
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
    return `${item.char_name || item.skin_id} / ${item.skin_name || ""}`;
  }
  const parts = (item.game_rel || "").split("/").filter(Boolean);
  if (parts.length >= 2) return `…/${parts[parts.length - 2]}/${parts[parts.length - 1]}`;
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
  const items = [...(_sbMarked || [])].map(t => sidebarData[t]).filter(Boolean);
  if (!items.length) return;
  if (await _confirmAction(`Move your edits to these ${items.length} assets to the project trash for 7 days?`, `Delete ${items.length} assets?`, 'Delete'))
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
  if (ctxMenu && ctxMenu.style.display === 'block') return;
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
    img.src = `/api/preview?token=${encodeURIComponent(item.token)}&game_rel=${encodeURIComponent(item.game_rel)}`;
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

function renderSidebar() {
  window.dispatchEvent(new CustomEvent('atelier:project-assets', {detail:{project:_activeProjectName}}));
  const sidebarItems = Object.values(sidebarData);
  _rememberProjectCardMeta(_activeProjectName, sidebarItems);
  window.AtelierRoster?.update(sidebarItems,_activeProjectName);
  const list = document.getElementById("sidebar-list");
  const existing = new Map([...list.querySelectorAll('.sb-item')].map(row=>[row.dataset.token,row]));
  const scroll=list.scrollTop, focused=list.contains(document.activeElement)?document.activeElement:null;
  const previousRows = window.AtelierPolish?.sidebarBefore(list);
  // Observe this synchronous render's final state, including empty/search branches.
  Promise.resolve().then(() => {
    list.scrollTop=scroll;
    if(focused?.isConnected&&document.activeElement===document.body)focused.focus({preventScroll:true});
    window.AtelierPolish?.sidebarAfter(previousRows, list);
  });
  window.AtelierEmptyAssetsUI?.dispose();
  list.innerHTML = "";
  const all = Object.values(sidebarData);
  _refreshGridSubtreePips(all);
  const compEl = document.getElementById('tray-composition');
  if (compEl && window.AtelierMotion?.compositionStrip) {
    const included = all.filter(i => i.selected);
    window.AtelierMotion.compositionStrip(compEl, included, { compact: true });
  }
  window.AtelierCatalogueArt?.tray(all);
  window.AtelierSMapsUI?.update(all);
  const q     = _libraryQuery().toLowerCase();
  const items = window.AtelierTrayFilters ? window.AtelierTrayFilters.filter(all, q)
    : (q ? all.filter(i => AtelierLibraryTools.matches(i, q)) : all);
  window.AtelierTrayFilters?.updateControls(all, items, q);
  if (!all.length) {
    list.innerHTML = '<div class="sidebar-empty"><i data-lucide="package" size="36"></i><strong>Your Mod tray is empty</strong><span>Choose an asset in the library to start editing. Your changes will appear here.</span></div>';
    lucide.createIcons({ nodes: [list] });
    window.AtelierEmptyAssetsUI?.mount(_activeProjectName, list.querySelector('.sidebar-empty'));
    updateInstallBtn();
    return;
  }
  if (!items.length) {
    list.innerHTML = '<div class="tray-empty-filtered"><span>No Mod tray assets match the filter.</span><button type="button" class="btn tray-empty-clear">Clear filter</button></div>';
    list.querySelector('.tray-empty-clear')?.addEventListener('click', () => window.AtelierTrayFilters?.clear?.());
    updateInstallBtn();
    return;
  }
  [..._sbMarked].forEach(t => { if (!sidebarData[t]) _sbMarked.delete(t); });
  if (_sbMarked.size) {
    const bar = document.createElement("div");
    bar.className = "sb-bulk";
    bar.innerHTML = `<span>${_sbMarked.size} selected</span><span class="grow"></span>
      <button onclick="sbMarkClear()">Clear</button>
      <button class="danger" onclick="sbDeleteMarked()">Delete</button>`;
    list.appendChild(bar);
  }
  items.forEach(item => {
    const signature=JSON.stringify([_activeProjectName,item,_sbMarked.has(item.token)]);
    const previous=existing.get(item.token);
    if(previous?._sidebarSignature===signature){list.appendChild(previous);return;}
    const el = document.createElement("div");
    el._sidebarSignature=signature;
    el.className = "sb-item" + (item.selected ? " selected" : "") + (_sbMarked.has(item.token) ? " marked" : "");
    el.dataset.token = item.token;
    el.dataset.gameRel = item.game_rel;
    el.dataset.fileType = item.file_type || "";
    const h = handlerFor(item.file_type);
    el.innerHTML = `
      <button class="sb-clear" title="Delete"><i data-lucide="x" size="12"></i></button>
      <div class="sb-thumb">
        ${h.preview
          ? `<img src="/api/preview?token=${item.token}&game_rel=${encodeURIComponent(item.game_rel)}"
               alt="" onerror="this.style.opacity='.3'">`
          : `<i data-lucide="${h.icon || 'file-question'}" size="32" class="card-icon ${assetIconCls(item.file_type)}"></i>`}
      </div>
      <div class="sb-info">
        <div class="sb-name">${item.name}${_sbOptBadge(item)}</div>
        <div class="sb-sub">${sbSubLabel(item)}</div>
      </div>
      <div class="sb-check">${item.selected ? '<i data-lucide="check" size="12"></i>' : ""}</div>
    `;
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
    el.querySelector(".sb-check").addEventListener("click", e => {
      e.stopPropagation();
      item.selected = !item.selected;
      renderSidebar();
      saveSelection();
    });
    el.addEventListener("click", e => {
      // ctrl/cmd or shift marks for a bulk action; a plain click still opens the asset, and
      // clears any marks so the two modes can never be confused for one another.
      if (e.ctrlKey || e.metaKey || (e.shiftKey && _sbLastTok)) { _sbMarkClick(item, e); return; }
      if (_sbMarked.size) { sbMarkClear(); return; }
      handleImportedFileAction(item);
    });
    el.addEventListener("contextmenu", e => _ctxShow(e, _ctxItemsSidebar(item)));
    list.appendChild(el);
  });
  _bindTrayPeek();
  if (_trayPeekToken && !sidebarData[_trayPeekToken]) _hideTrayPeek();
  lucide.createIcons({ nodes: [list] });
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
  const deselected = Object.values(sidebarData)
    .filter(i => !i.selected && i.game_rel)
    .map(i => i.game_rel);
  const pending = {deselected, before:previous?.promise || previous?.before, promise:null, timer:null};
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
      body: JSON.stringify({deselected:pending.deselected}),
    });
    if (!result.ok) throw Error('Could not save your build selection. Try again before changing the project.');
  });
  pending.promise.then(() => {
    if (_selectionSaves.get(project)===pending) _selectionSaves.delete(project);
  }, () => { pending.promise=null; });
  return pending.promise;
}

function _flushSelection(project) {
  const pending = _selectionSaves.get(project);
  return pending ? _persistSelection(project, pending) : Promise.resolve();
}

let _exportRunningCount = 0;
let _exportReviewChecking = false;
const _exportTypes = new Set(["texture", "material", "curve", "vfx", "world", "text", "mesh", "audio", "widget"]);

function updateInstallBtn() {
  const items = Object.values(sidebarData);
  const sel = items.filter(i => i.selected).length;
  const edited = items.length;
  const count = document.getElementById("sel-count-value");
  if (window.AtelierPolish) window.AtelierPolish.count(count, sel); else count.textContent = `${sel}`;
  document.getElementById("sel-count-total").textContent = ` of ${edited} included`;
  document.getElementById("sel-count").hidden = edited === 0;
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
    if (t?.resolve && t.isConnected) { t.resolve(message, outcome, duration); return; }
    t?.remove();
    toastExportFeedback(message, outcome, duration, outcome, {quiet});
  };
  try {
    const res = await (window.AtelierJobs?.run || api)(extra?.endpoint || "/api/install_mod", {
      project,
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
      const outcome = skipped > 0 || (res.skipped || []).length ? "warning" : "success";
      finishFeedback(outcome);
      settle(`${res.installed_dir ? "Installed" : "Exported"}: ${modName}` + (skipped ? ` (${skipped} skipped)` : ""), outcome, 5000);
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
      settle("No mods folder set — opening Settings…", "warning", 3200);
      openPaths();
    } else {
      const outcome = res.built ? "warning" : "error";
      finishFeedback(outcome);
      settle(`${res.built ? "Export succeeded; installation failed" : "Export failed"}: ${res.error || "unknown error"}`, outcome, 10000);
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

function _captureExportReview() {
  const items = Object.values(sidebarData).map(item => ({...item}));
  const modName = document.getElementById("mod-name-input").value.trim() || _activeProjectName || "ModFilename";
  const modsPath = _modsFolderSet ? _modsFolderPath : "";
  const copyToMods = _copyToMods && !!modsPath;
  const included = [], excluded = [];
  for (const item of items) {
    const reason = item.selected ? _exportBlockReason(item) : "Not selected";
    if (reason) excluded.push(Object.freeze({...item, reason}));
    else included.push(Object.freeze(item));
  }
  // Destination is chosen in review. The fingerprint tracks the project and settings it relies on.
  const fingerprint = JSON.stringify({
    project: _activeProjectName, modName, modsPath,
    revision: _sidebarRequest,
    items: items.sort((a,b) => String(a.game_rel).localeCompare(String(b.game_rel))),
  });
  return Object.freeze({project: _activeProjectName, modName, included: Object.freeze(included),
    excluded: Object.freeze(excluded), skipped: excluded.filter(i => i.selected).length,
    copyToMods, modsPath, fingerprint});
}

function _exportReviewCurrent(snapshot) {
  return snapshot.fingerprint === _captureExportReview().fingerprint;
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
  if (!_exportReviewCurrent(snapshot)) {
    window.AtelierExportReview?.notice("The project, selected edits or export settings changed. Refresh the review before exporting.");
    return;
  }
  _exportReviewChecking = true; updateInstallBtn();
  window.AtelierExportReview?.checking(snapshot);
  const proceed = async (replacementCheck = null) => {
    // This check also covers a project/selection change while overwrite confirmation was open.
    if (_blockExportForDrafts(snapshot)) return;
    if (!_exportReviewCurrent(snapshot)) {
      _exportReviewChecking = false; updateInstallBtn();
      window.AtelierExportReview?.cancelCheck(snapshot);
      window.AtelierExportReview?.notice("The project, selected edits or export settings changed. Refresh the review before exporting.");
      return;
    }
    _exportReviewChecking = false;
    const mergedExtra = snapshot.releaseKit
      ? { ...(extra || {}), body: { ...(extra?.body || {}), release_kit: true } }
      : extra;
    await _runInstall(snapshot.modName, snapshot.included, snapshot.skipped,
      snapshot.copyToMods, snapshot.project, snapshot, mergedExtra, replacementCheck);
  };
  const destinationCheck = new AbortController();
  const checkTimeout = setTimeout(() => destinationCheck.abort(), 15000);
  try {
    const q = `/api/check_mod_conflict?mod_name=${encodeURIComponent(snapshot.modName)}&copy_to_mods=${snapshot.copyToMods ? "1" : "0"}`;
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
        `A mod named "${snapshot.modName}" already exists in ${locs.join(" and ")}. Exporting will replace it.`;
      _pendingOverwriteConfirm = () => proceed(conflict.replacement_check);
      _pendingOverwriteConfirm.cancel = () => {
        _exportReviewChecking = false; updateInstallBtn();
        window.AtelierExportReview?.cancelCheck(snapshot);
      };
      window.AtelierExportReview?.suspend(snapshot);
      document.getElementById("confirm-overwrite-overlay").classList.add("active");
      document.getElementById("confirm-overwrite-cancel").focus();
    } else await proceed();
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
  try { status = await api("/api/skin_swapper/status", { project: snapshot.project }); } catch (_) { return null; }
  if (typeof status?.available !== "boolean") return null;
  const [, hero, skin] = meshes[0].game_rel.match(/^Characters\/(\d{4})\/(\d{7})\//);
  const skinLabel = _pathLabels[`Characters/${hero}/${skin}`] || "";
  let author = "";
  try { author = localStorage.getItem("atelier.skinSwapper.author") || ""; } catch (_) {}
  return { status, meshes, hero, skin, heroLabel: _pathLabels[`Characters/${hero}`] || "", skinLabel,
           defaults: { skinName: skinLabel || snapshot.modName, author } };
}

async function _runBatchProfileExport(snapshot) {
  if (_exportRunningCount || _exportReviewChecking || _blockExportForDrafts(snapshot)) return;
  if (!_exportReviewCurrent(snapshot)) {
    window.AtelierExportReview?.notice("The project or its edits changed. Refresh the review before exporting.");
    return;
  }
  const allExportable = [...snapshot.included, ...snapshot.excluded.filter(i => !i.selected && !_exportBlockReason(i))];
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
      body: { release_kit: !!snapshot.releaseKit },
    },
  );
}

async function doInstallMod() {
  if (_exportRunningCount || _exportReviewChecking) return;
  if (_blockExportForDrafts()) return;
  const snapshot = _captureExportReview();
  if (!window.AtelierExportReview) {
    if (snapshot.included.length) await _confirmExportReview(snapshot);
    return;
  }
  const profileCount = window.AtelierTrayFilters?.profileCount(snapshot.project) || 0;
  if (!snapshot.included.length && profileCount < 2) {
    toast("Include an edit in the Mod tray before exporting.", "info");
    return;
  }
  const swapper = await _skinSwapperOffer(snapshot);
  window.AtelierExportReview.open(Object.freeze({...snapshot, profileCount}), {
    confirm: reviewed => _confirmExportReview(reviewed),
    batchExport: reviewed => _runBatchProfileExport(reviewed),
    refresh: doInstallMod, settings: openPaths,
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
      plan: options => api("/api/skin_swapper/plan", {
        project: snapshot.project, method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mod_name: snapshot.modName, ...options }),
      }),
      build: (options, reviewed) => {
        try { localStorage.setItem("atelier.skinSwapper.author", options.author || ""); } catch (_) {}
        return _confirmExportReview(reviewed, { endpoint: "/api/skin_swapper/build", body: options });
      },
    },
    reveal: async () => {
      try {
        const result = await api("/api/open_export_folder", {project: snapshot.project});
        if (!result.ok) window.AtelierExportReview.notice(result.error || "Could not open the export folder.");
      } catch (error) { window.AtelierExportReview.notice(error.message); }
    },
  });
}

function _cancelOverwriteConfirm() {
  document.getElementById("confirm-overwrite-overlay").classList.remove("active");
  _pendingOverwriteConfirm?.cancel?.();
  _pendingOverwriteConfirm = null;
}
document.getElementById("confirm-overwrite-cancel").addEventListener("click", _cancelOverwriteConfirm);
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
  toggleSelected: token => {
    const item = sidebarData[token];
    if (!item) return;
    item.selected = !item.selected;
    renderSidebar();
    saveSelection();
  },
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

function _trashUndo(result, project, message) {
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
      if (project === _activeProjectName && restored.game_rels?.length) {
        await loadSidebar(); await renderGrid();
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
      if (project !== _activeProjectName) return;
      delete sidebarData[item.token];
      window.AtelierEmptyAssetsUI?.confirmed(project, Object.keys(sidebarData).length);
      renderSidebar();
      _trashUndo(res, project, `Deleted: ${item.name}`);
      renderGrid().catch(() => {});
    } else {
      toast(`Delete failed: ${res.error}`, "warning");
    }
  } catch (e) {
    toast(`Error: ${e.message}`, "warning");
  }
}

async function removeAllEdits() {
  const count = Object.keys(sidebarData).length;
  if (!count) return;
  if (!(await _confirmAction(`All ${count} edited asset${count !== 1 ? "s" : ""} will be moved to the project trash for 7 days. The project keeps at most 20 trash entries.`, 'Remove all edits?', 'Remove all'))) return;
  const project = _activeProjectName;
  try {
    const res = await api("/api/delete_all_imported", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    });
    if (res.ok) {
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

window.applySelectionProfile = function applySelectionProfile(name, entry) {
  const desel = new Set(entry?.deselected || []);
  for (const item of Object.values(sidebarData)) {
    item.selected = !desel.has(item.game_rel);
  }
  const input = document.getElementById("mod-name-input");
  if (input) input.value = entry?.mod_name || "";
  renderSidebar();
  saveSelection();
  toast(`Applied profile “${name}”`, "success");
};

document.getElementById("tray-menu-btn").addEventListener("click", e => {
  const items = [
    { icon: "palette", label: "Look presets & Hero theme…", action: () => window.AtelierHeroThemes?.open() },
    { icon: "layers", label: "Selection profiles…", action: () => window.AtelierTrayFilters?.openProfiles() },
    { icon: "rotate-ccw", label: "Recently deleted…", action: () => window.AtelierTrash?.open() },
  ];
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
async function checkPrereqs() {
  try {
    const res = await api("/api/prereqs");
    if (!res.issues || !res.issues.length) return;
    res.issues.forEach(issue => {
      const isError = issue.level === "error";
      const isWarning = isError || issue.level === "warning";
      toast(issue.message, isWarning ? "warning" : "info", isWarning ? 10000 : 6000);
    });
  } catch (e) {}
}

// ── first-run setup ───────────────────────────────────────────────────────────
async function _fetchAesKeyValue() {
  try {
    const r = await fetch("https://raw.githubusercontent.com/SpaceDepot/rivals-depot/refs/heads/main/AES.json",
      { signal: AbortSignal.timeout(10000) });
    if (!r.ok) return null;
    const data = await r.json();
    const text = String(data.mainKey || "").trim();
    if (!text) return null;
    return /^0x/i.test(text) ? text : "0x" + text;
  } catch (_) { return null; }
}

async function _fetchUsmapPath() {
  try {
    const res = await api("/api/download_usmap", { method: "POST" });
    return (res.ok && res.path) ? res.path : null;
  } catch (_) { return null; }
}

// Settings has its own loading cover. At launch, the setup page opens only when
// configuration is needed or the check fails and needs a retry.
let _setupLoadingFinish = null, _setupLoadingRevision = 0;
let _pathsSession = null;
const _setupOverlay = document.getElementById('setup-overlay');
const _setupDialog = document.getElementById('setup-dialog');
function _setupPresent(call) {
  try { call(window.AtelierSetup); } catch (_) { /* The check and setup work without the page's presentation. */ }
}
function _setSetupLoading(on, outcome = 'cancel', revision = _setupLoadingRevision) {
  if (!on && revision !== _setupLoadingRevision) return;
  const loading = document.getElementById('setup-loading'), overlay = document.getElementById('setup-overlay');
  if (on) {
    _setupLoadingFinish?.dispose?.();
    ++_setupLoadingRevision;
    loading.classList.add('active');
    loading.setAttribute('aria-busy', 'true');
    if (_pathsMode) {
      overlay.classList.add('active');
      try { _setupLoadingFinish = window.AtelierMotion?.configDiscovery?.begin(overlay); }
      catch (_) { _setupLoadingFinish = null; }
    } else {
      _setupPresent(setup => setup?.checking());
    }
  } else {
    try { _setupLoadingFinish?.(outcome); } catch (_) { /* Keep setup usable without presentation. */ }
    _setupLoadingFinish = null;
    loading.classList.remove('active');
    loading.setAttribute('aria-busy', 'false');
  }
  return _setupLoadingRevision;
}

// Resolves false when the setup is configured (launch continues; the page, if it showed, stays
// until _finishLaunchCheck hands it to the Library) and true when the first-run page needs the person.
// A failed check waits on the page for Try again, or for Settings to close.
let _setupRetry = null;
async function checkSetup() {
  const overlay = document.getElementById("setup-overlay");
  for (;;) {
    _pathsMode = false;
    _applySetupMode();
    const revision = _setSetupLoading(true);
    let statusRes = null, failure = "";
    try {
      statusRes = await api("/api/setup_status");
      if (statusRes.error) failure = String(statusRes.error);
    } catch (e) { failure = e?.message || String(e); }
    if (revision !== _setupLoadingRevision) return false;
    if (failure) {
      _setSetupLoading(false, 'error', revision);
      _setupPresent(setup => setup?.failed(failure));
      overlay.classList.add("active");
      await new Promise(resolve => { _setupRetry = resolve; });
      continue;
    }
    _modsFolderSet     = !!(statusRes.mods_prefill);
    _modsFolderPath    = statusRes.mods_prefill || "";
    _imageEditorName   = statusRes.image_editor_name || "";
    _copyToMods = _modsFolderSet;
    if (statusRes.configured) {
      _setSetupLoading(false, 'success', revision);
      return false;
    }
    const prefill = { game: statusRes.paks_prefill || "", key: statusRes.aes_prefill || "", map: statusRes.usmap_prefill || "" };
    document.getElementById("setup-path").value  = prefill.game;
    document.getElementById("setup-aes").value   = prefill.key;
    document.getElementById("setup-usmap").value = prefill.map;
    _setSetupLoading(false, prefill.game ? 'success' : 'warning', revision);
    _setupPresent(setup => setup?.found({ outcome: prefill.game ? 'success' : 'warning', prefill }));
    overlay.classList.add("active");
    for (const [kind, fetchValue] of [['aes', _fetchAesKeyValue], ['usmap', _fetchUsmapPath]]) {
      const field = document.getElementById('setup-' + kind), initial = field.value;
      _setupPresent(setup => setup?.retrieval(kind, 'pending'));
      fetchValue().then(value => {
        if (_pathsMode || revision !== _setupLoadingRevision || !overlay.classList.contains('active')) return;
        if (value && field.value === initial) field.value = value;
        _setupPresent(setup => setup?.retrieval(kind, value ? 'ready' : 'failed', value));
        validateSetup();
      });
    }
    await validateSetup();
    return true;
  }
}

// Launch continues past a configured check into the Library or the initial project picker.
function _finishLaunchCheck() {
  _setupPresent(setup => setup?.handover());
  if (!_pathsMode) document.getElementById("setup-overlay").classList.remove("active");
}

function _resumeLaunchCheck() {
  const resume = _setupRetry;
  _setupRetry = null;
  resume?.();
  return !!resume;
}
document.getElementById("setup-retry").addEventListener("click", _resumeLaunchCheck);
document.getElementById("setup-open-settings").addEventListener("click", () => openPaths());

function _applySetupMode() {
  const paths = _pathsMode;
  if (paths) {
    _setupDialog.setAttribute('role', 'dialog');
    _setupDialog.setAttribute('aria-modal', 'true');
    _setupDialog.setAttribute('aria-labelledby', 'setup-title');
  } else {
    for (const attribute of ['role', 'aria-modal', 'aria-labelledby']) _setupDialog.removeAttribute(attribute);
  }
  document.getElementById("setup-title").textContent = paths ? "Settings" : "Initial configuration";
  document.getElementById("setup-mods-row").style.display     = paths ? "" : "none";
  document.getElementById("setup-export-section").style.display = paths ? "" : "none";
  document.getElementById("setup-blender-row").style.display     = paths ? "" : "none";
  document.getElementById("setup-image-editor-row").style.display = paths ? "" : "none";
  document.getElementById("setup-mounts-row").style.display      = paths ? "" : "none";
  document.getElementById("setup-mounts-section").style.display  = paths ? "" : "none";
  document.getElementById("setup-tools-section").style.display   = paths ? "" : "none";
  document.getElementById("setup-tools-row").style.display       = paths ? "" : "none";
  document.getElementById("setup-cancel").style.display   = paths ? "" : "none";
  document.getElementById("setup-close").style.display    = paths ? "" : "none";
  document.getElementById("setup-save-label").textContent = paths ? "Save" : "Open Atelier";
  _setupPresent(setup => setup?.mode(paths));
}

let _setupInitialPaths = null;
function _readSetupPathsSnapshot() {
  return {
    path: document.getElementById("setup-path")?.value.trim() || "",
    aes: document.getElementById("setup-aes")?.value.trim() || "",
    usmap: document.getElementById("setup-usmap")?.value.trim() || "",
    mods: document.getElementById("setup-mods")?.value.trim() || "",
    blender: document.getElementById("setup-blender")?.value.trim() || "",
    editor: document.getElementById("setup-image-editor")?.value.trim() || "",
  };
}
function _setupPathsDirty() {
  if (!_setupInitialPaths) return false;
  const cur = _readSetupPathsSnapshot();
  return Object.keys(_setupInitialPaths).some(k => cur[k] !== _setupInitialPaths[k]);
}

async function openPaths({field, onSave, opener = document.activeElement} = {}) {
  _pathsMode = true;
  _setupInitialPaths = null;
  _pathsSession = {opener, onSave};
  _resetSaveBtn();
  document.getElementById('setup-save').disabled = true;
  _applySetupMode();
  const revision = _setSetupLoading(true);
  _setupDialog.querySelector('.setup-body').scrollTop = 0;
  _setupDialog.focus({preventScroll: true});
  let outcome = 'error';
  try {
    const [statusRes, aes, usmapPath] = await Promise.all([
      api("/api/setup_status"), _fetchAesKeyValue(), _fetchUsmapPath(),
    ]);
    if (revision !== _setupLoadingRevision || !document.getElementById('setup-overlay').classList.contains('active')) return;
    outcome = statusRes.error ? 'error' : statusRes.paks_prefill ? 'success' : 'warning';
    _modsFolderSet      = !!(statusRes.mods_prefill);
    _modsFolderPath     = statusRes.mods_prefill || "";
    document.getElementById("setup-path").value     = statusRes.paks_prefill  || "";
    document.getElementById("setup-aes").value      = aes  || statusRes.aes_prefill  || "";
    document.getElementById("setup-usmap").value    = usmapPath || statusRes.usmap_prefill || "";
    document.getElementById("setup-mods").value     = statusRes.mods_prefill || "";
    document.getElementById("setup-blender").value  = statusRes.blender_prefill || "";
    document.getElementById("setup-image-editor").value = statusRes.image_editor || "";
    _imageEditorName = statusRes.image_editor_name || "";
    _setupInitialPaths = _readSetupPathsSnapshot();
  } catch (e) {}
  _setSetupLoading(false, outcome, revision);
  if (revision !== _setupLoadingRevision || !_setupOverlay.classList.contains('active')) return;
  window.AtelierSettingsTabs?.revealField(field);
  if (field && document.activeElement === _setupDialog) document.getElementById(field)?.focus();
  loadContentMounts();      // fire-and-forget: informational, never blocks the panel
  loadToolStatus(true);     // likewise: a slow or offline channel must not hold the panel up
  await validateSetup();
  updateInstallBtn();
}

// ── what this install actually shipped (#10) ─────────────────────────────────
// "More asset roots (UI/Textures, Marvel_LQ)" was closed with "it should be fixed now" and then
// reopened by fawnls, who still had no Marvel_LQ node — and nobody could tell a root hidden by a
// bug from one his install simply did not have. Those are different sentences now, and this says
// which one is true for the person reading it.
async function loadContentMounts() {
  const el = document.getElementById("setup-mounts");
  if (!el) return;
  el.textContent = "Reading the index…";
  try {
    const res = await api("/api/content_mounts");
    if (!res.ok) { el.textContent = res.error || "Could not read the asset index."; return; }
    const rows = (res.mounts || []).map(m =>
      `<div><b>${m.mount}</b> — ${m.assets.toLocaleString()} assets</div>`).join("");
    const lq = res.has_lq
      ? `<div class="good" style="margin-top:8px">Marvel_LQ is present, and has its own section in
           the browser.</div>`
      : `<div class="bad" style="margin-top:8px">No <b>Marvel_LQ</b> mount — the game does not ship
           one in this build, so there is no low-quality copy to browse or to duplicate a UI
           texture into. This is your install, not a missing feature.</div>`;
    el.innerHTML = (rows || "<div>No content mounts were read.</div>") + lq;
  } catch (e) { el.textContent = "Could not read the asset index."; }
}

// ── native tools (Settings > Tools) ──────────────────────────────────────────
const TOOL_STATE_TEXT = { ok: "", missing: "missing", modified: "changed on disk" };
function _escTool(s) { return String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]); }

async function loadToolStatus(check = false) {
  const el = document.getElementById("setup-tools");
  if (!el) return;
  if (check) el.textContent = "Checking the tool channel…";
  try {
    const res = await api("/api/tools_status" + (check ? "?check=1" : ""));
    const rows = (res.tools || []).map(t => {
      const state = TOOL_STATE_TEXT[t.state] ? ` <span class="bad">${TOOL_STATE_TEXT[t.state]}</span>` : "";
      const next = t.available ? ` <span class="good">→ ${_escTool(t.available)} available</span>` : "";
      return `<div><b>${_escTool(t.name)}</b> ${_escTool(t.version)}${state}${next}</div>`;
    }).join("");
    const offline = res.channel_error ? `<div class="bad" style="margin-top:8px">Could not reach the update channel: ${_escTool(res.channel_error)}</div>` : "";
    el.innerHTML = (rows || "<div>This install predates tool records; reinstall Atelier to enable tool updates.</div>") + offline;
    document.getElementById("tools-update").disabled = !(res.tools || []).some(t => t.available);
  } catch (e) { el.textContent = "Could not read the installed tools."; }
}

async function _toolAction(path, busy) {
  const el = document.getElementById("setup-tools");
  el.textContent = busy;
  try {
    const res = await api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    const did = [...(res.updated || []), ...(res.repaired || [])];
    if (res.ok) toast(did.length ? `Tools updated: ${did.join(", ")}` : "Tools are up to date", "success");
    else toast((res.problems || [res.error]).filter(Boolean).join("; ") || "Tool update failed", "error");
  } catch (e) { toast("Tool update failed: " + e.message, "error"); }
  loadToolStatus(false);
}
document.getElementById("tools-check").addEventListener("click", () => loadToolStatus(true));
document.getElementById("tools-update").addEventListener("click", () => _toolAction("/api/tools_update", "Downloading and verifying…"));
document.getElementById("tools-repair").addEventListener("click", () => _toolAction("/api/tools_repair", "Checking every tool…"));

// Settings opened from a failed launch check returns to the check when it closes.
function closePaths() {
  if (!_pathsMode) return false;
  const opener = _pathsSession?.opener;
  _pathsSession = null;
  _setSetupLoading(false);
  ++_setupLoadingRevision;
  _setupOverlay.classList.remove('active');
  _pathsMode = false;
  if (_resumeLaunchCheck()) return true;
  const target = opener?.isConnected && opener !== document.body && opener.getClientRects().length
    ? opener : document.getElementById('menu-btn');
  target.focus({preventScroll: true});
  return false;
}
document.getElementById('setup-cancel').addEventListener('click', closePaths);
document.getElementById('setup-close').addEventListener('click', closePaths);
window.AtelierJobDialogs.trap(_setupOverlay, _setupDialog, closePaths);

const blenderProjectTexturesToggle = document.getElementById('settings-blender-project-textures');
blenderProjectTexturesToggle.checked = _store.get('atelier.blenderProjectTextures') !== '0';
blenderProjectTexturesToggle.addEventListener('change', event => _store.set('atelier.blenderProjectTextures', event.target.checked ? '1' : '0'));

let _validateGen = 0;
async function validateSetup() {
  const gen     = ++_validateGen;
  const path    = document.getElementById("setup-path").value.trim();
  const usmap   = document.getElementById("setup-usmap").value.trim();
  const key     = document.getElementById("setup-aes").value.trim();
  const el      = document.getElementById("setup-status");
  const saveBtn = document.getElementById("setup-save");

  let pakStatus = "", pakMsg = "";
  if (path) {
    try {
      const r = await projectFetch(`/api/validate_paks?path=${encodeURIComponent(path)}`);
      const d = await r.json();
      pakStatus = d.status;
      if (d.status === "wrong_folder") pakMsg = "MarvelRivals folder not found";
      else if (d.status === "missing")  pakMsg = "Path doesn't exist";
    } catch (_) {}
  }

  let usmapStatus = "";
  if (usmap) {
    try {
      const r = await projectFetch(`/api/validate_usmap?path=${encodeURIComponent(usmap)}`);
      const d = await r.json();
      usmapStatus = d.status;
    } catch (_) {}
  }

  let modsStatus = "";
  let blenderStatus = "";
  let editorStatus = "";
  if (_pathsMode) {
    const mods = document.getElementById("setup-mods").value.trim();
    if (mods) {
      try {
        const r = await projectFetch(`/api/validate_mods_folder?path=${encodeURIComponent(mods)}`);
        const d = await r.json();
        modsStatus = d.status;
      } catch (_) {}
    }
    const blender = document.getElementById("setup-blender").value.trim();
    if (blender) {
      try {
        const r = await projectFetch(`/api/validate_blender?path=${encodeURIComponent(blender)}`);
        const d = await r.json();
        blenderStatus = d.status;
      } catch (_) {}
    }
    const editor = document.getElementById("setup-image-editor").value.trim();
    if (editor) {
      try {
        const r = await projectFetch(`/api/validate_image_editor?path=${encodeURIComponent(editor)}`);
        const d = await r.json();
        editorStatus = d.status;
      } catch (_) {}
    }
  }

  if (gen !== _validateGen) return;

  let keyStatus = "";
  if (key) {
    keyStatus = /^0x[0-9A-Fa-f]{60,68}$/.test(key) ? "ok" : "invalid";
  }

  const pakOk    = pakStatus === "ok";
  const usmapOk  = usmapStatus === "ok";
  const keyOk    = keyStatus === "ok";
  const pakBad   = pakStatus === "wrong_folder" || pakStatus === "missing";
  const usmapBad = usmapStatus === "invalid" || usmapStatus === "missing";
  const keyBad   = keyStatus === "invalid";
  const modsOk   = modsStatus === "ok";
  const modsBad  = modsStatus === "invalid";
  const blenderOk  = blenderStatus === "ok";
  const blenderBad = blenderStatus === "invalid" || blenderStatus === "missing";
  const editorBad  = editorStatus === "invalid" || editorStatus === "missing";
  const pathsDirty = _pathsMode && _setupPathsDirty();
  if (_pathsMode) {
    const cancelBtn = document.getElementById("setup-cancel");
    if (cancelBtn) cancelBtn.textContent = pathsDirty ? "Cancel" : "Close";
  }
  window.AtelierSettingsTabs?.setTabError('paths', pakBad || usmapBad || keyBad || (pakOk && usmapOk && !key) || blenderBad || editorBad);
  window.AtelierSettingsTabs?.setTabError('export', modsBad);

  if (pakOk && usmapOk && keyOk && !modsBad) {
    el.className = "ok";
    const okMsg = !_pathsMode ? "All valid"
      : pathsDirty ? "All valid · Unsaved path changes"
      : "All valid · Display preferences apply immediately";
    el.innerHTML = `<i data-lucide="check-circle" size="13"></i> ${okMsg}`;
    saveBtn.disabled = false;
  } else {
    saveBtn.disabled = true;
    if (pakBad) {
      el.className = "error";
      el.innerHTML = `<i data-lucide="x-circle" size="13"></i> ${pakMsg}`;
    } else if (usmapBad) {
      el.className = "error";
      el.innerHTML = usmapStatus === "missing"
        ? '<i data-lucide="x-circle" size="13"></i> USMAP file not found'
        : '<i data-lucide="x-circle" size="13"></i> Not a valid .usmap file';
    } else if (keyBad) {
      el.className = "error";
      el.innerHTML = '<i data-lucide="x-circle" size="13"></i> Invalid AES key format';
    } else if (modsBad) {
      el.className = "error";
      el.innerHTML = '<i data-lucide="x-circle" size="13"></i> Mods folder path is not a folder';
    } else if (pakOk && usmapOk && !key) {
      el.className = "error";
      el.innerHTML = '<i data-lucide="x-circle" size="13"></i> Key missing';
    } else {
      el.className = ""; el.innerHTML = "";
    }
  }
  lucide.createIcons({ nodes: [el] });

  const pathEl  = document.getElementById("setup-path");
  const usmapEl = document.getElementById("setup-usmap");
  const aesEl   = document.getElementById("setup-aes");
  pathEl.classList.toggle("setup-valid",   pakOk);
  pathEl.classList.toggle("setup-invalid", pakBad);
  usmapEl.classList.toggle("setup-valid",   usmapOk);
  usmapEl.classList.toggle("setup-invalid", usmapBad);
  aesEl.classList.toggle("setup-valid",   keyOk);
  aesEl.classList.toggle("setup-invalid", keyBad || (pakOk && usmapOk && !key));
  if (_pathsMode) {
    const modsEl = document.getElementById("setup-mods");
    modsEl.classList.toggle("setup-valid",   modsOk);
    modsEl.classList.toggle("setup-invalid", modsBad);
    const blenderEl = document.getElementById("setup-blender");
    blenderEl.classList.toggle("setup-valid",   blenderOk);
    blenderEl.classList.toggle("setup-invalid", blenderBad);
    const editorEl = document.getElementById("setup-image-editor");
    editorEl.classList.toggle("setup-valid",   editorStatus === "ok");
    editorEl.classList.toggle("setup-invalid", editorStatus === "invalid" || editorStatus === "missing");
  }
  _setupPresent(setup => setup?.validation({pakOk, usmapOk, keyOk, pakBad, usmapBad, keyBad}));
}

document.getElementById("setup-path").addEventListener("input", validateSetup);
document.getElementById("setup-usmap").addEventListener("input", validateSetup);
document.getElementById("setup-aes").addEventListener("input", validateSetup);
document.getElementById("setup-mods").addEventListener("input", validateSetup);
document.getElementById("setup-blender").addEventListener("input", validateSetup);
document.getElementById("setup-image-editor").addEventListener("input", validateSetup);
document.getElementById("setup-paste-key").addEventListener("click", async () => {
  try {
    const text = await navigator.clipboard.readText();
    if (text) {
      document.getElementById("setup-aes").value = text.trim();
      validateSetup();
    }
  } catch {}
});

document.getElementById("setup-browse").addEventListener("click", async () => {
  const initial = document.getElementById("setup-path").value.trim();
  const btn = document.getElementById("setup-browse");
  btn.disabled = true;
  try {
    const res = await api("/api/pick_folder", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ initial }),
    });
    if (res.ok && res.path) {
      document.getElementById("setup-path").value = res.path;
      validateSetup();
    }
  } catch (e) {}
  btn.disabled = false;
});

document.getElementById("setup-usmap-browse").addEventListener("click", async () => {
  const initial = document.getElementById("setup-usmap").value.trim();
  const btn = document.getElementById("setup-usmap-browse");
  btn.disabled = true;
  try {
    const res = await api("/api/pick_usmap_file", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ initial }),
    });
    if (res.ok && res.path) {
      document.getElementById("setup-usmap").value = res.path;
      validateSetup();
    }
  } catch (e) {}
  btn.disabled = false;
});

document.getElementById("setup-mods-browse").addEventListener("click", async () => {
  const initial = document.getElementById("setup-mods").value.trim();
  const btn = document.getElementById("setup-mods-browse");
  btn.disabled = true;
  try {
    const res = await api("/api/pick_folder", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ initial, raw: true, desc: "Select your mods folder (e.g. …/Paks/~mods):" }),
    });
    if (res.ok && res.path) {
      document.getElementById("setup-mods").value = res.path;
      validateSetup();
    }
  } catch (e) {}
  btn.disabled = false;
});

document.getElementById("setup-blender-browse").addEventListener("click", async () => {
  const initial = document.getElementById("setup-blender").value.trim();
  const btn = document.getElementById("setup-blender-browse");
  btn.disabled = true;
  try {
    const res = await api("/api/pick_blender_file", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ initial }),
    });
    if (res.ok && res.path) {
      document.getElementById("setup-blender").value = res.path;
      validateSetup();
    }
  } catch (e) {}
  btn.disabled = false;
});

document.getElementById("setup-image-editor-browse").addEventListener("click", async () => {
  const initial = document.getElementById("setup-image-editor").value.trim();
  const btn = document.getElementById("setup-image-editor-browse");
  btn.disabled = true;
  try {
    const res = await api("/api/pick_image_editor", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ initial }),
    });
    if (res.ok && res.path) {
      document.getElementById("setup-image-editor").value = res.path;
      validateSetup();
    }
  } catch (e) {}
  btn.disabled = false;
});


function _resetSaveBtn() {
  const btn = document.getElementById("setup-save");
  const label = _pathsMode ? "Save" : "Open Atelier";
  btn.disabled = false;
  btn.innerHTML = `<i data-lucide="check" size="14"></i> <span id="setup-save-label">${label}</span>`;
  lucide.createIcons({ nodes: [btn] });
}

document.getElementById("setup-save").addEventListener("click", async () => {
  const path      = document.getElementById("setup-path").value.trim();
  const usmapPath = document.getElementById("setup-usmap").value.trim();
  const rawKey    = document.getElementById("setup-aes").value.trim();
  const aes_key   = rawKey.toLowerCase().startsWith("0x") ? rawKey.slice(2) : rawKey;
  if (!path)      { toast("Please enter a path", "warning"); return; }
  if (!usmapPath) { toast("Please enter or auto-fetch a USMAP file", "warning"); return; }
  if (!aes_key)   { toast("Please enter an AES key", "warning"); return; }
  const payload = { path, aes_key, usmap_path: usmapPath };
  const wasPaths = _pathsMode, pathsSession = _pathsSession;
  if (wasPaths) {
    payload.mods_folder     = document.getElementById("setup-mods").value.trim();
    payload.blender_path    = document.getElementById("setup-blender").value.trim();
    payload.image_editor    = document.getElementById("setup-image-editor").value.trim();
  }
  const btn = document.getElementById("setup-save");
  if (wasPaths && document.activeElement === btn) _setupDialog.focus({preventScroll: true});
  btn.disabled = true;
  btn.innerHTML = "Saving…";
  const revision = _setupLoadingRevision;
  const stopWorking = editorWorking('setup-overlay', () => revision === _setupLoadingRevision);
  try {
    const res = await api("/api/save_paks", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (res.ok) {
      const wasModsSet = _modsFolderSet;
      _modsFolderPath      = res.mods_folder || "";
      _modsFolderSet       = !!res.mods_folder;
      _imageEditorName     = res.image_editor_name || "";
      if (res.mods_folder_reset) {
        // The old mods folder wasn't under this game's Paks dir (e.g. a path carried over from
        // another machine), so it could never have loaded. Say where it now points.
        toast(`Mods folder re-pointed to the game's own ~mods:\n${res.mods_folder}`, "info", 9000);
      }
      if (!wasModsSet && _modsFolderSet) _copyToMods = true;
      const current = revision === _setupLoadingRevision;
      const resumedLaunch = current && wasPaths && closePaths();
      if (current && !wasPaths) _setupOverlay.classList.remove('active');
      if (current) _resetSaveBtn();
      const closedRevision = _setupLoadingRevision;
      if (wasPaths) {
        toast("Settings saved", "success");
        if (!resumedLaunch) {
          await renderGrid();
          await loadSidebar();
          updateInstallBtn();
          if (current && closedRevision === _setupLoadingRevision) await pathsSession?.onSave?.();
        }
      } else {
        await checkProject();
        await checkPrereqs();
        await renderGrid();
        await loadSidebar();
        updateInstallBtn();
      }
      window.AtelierChangelog?.ready();
    } else {
      stopWorking('error');
      toast(`Error: ${res.error}`, "warning");
      if (revision === _setupLoadingRevision) _resetSaveBtn();
    }
  } catch (e) {
    stopWorking('error');
    toast(`Error: ${e.message}`, "warning");
    if (revision === _setupLoadingRevision) _resetSaveBtn();
  } finally { stopWorking(); }
});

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

// ── context menu ──────────────────────────────────────────────────────────────
let _ctxFileTarget = null;
let _ctxOpener = null;
const _ctxMenu      = document.getElementById("ctx-menu");
const _ctxFileInput = document.getElementById("ctx-file-input");

function _ctxShow(e, items) {
  e.preventDefault();
  e.stopPropagation();
  if (!items.length) return;
  _ctxMenu.classList.toggle('over-viewport', !!e.currentTarget?.closest?.('#viewport-overlay.overlay'));
  // Asked back while it folds away: stop the fold and open afresh.
  if (_ctxMenu.dataset.folding) { window.AtelierMotion?.unfoldStop?.(_ctxMenu); delete _ctxMenu.dataset.folding; _ctxMenu.inert = false; }
  _ctxOpener = document.activeElement;
  _ctxMenu.innerHTML = "";
  for (const item of items) {
    if (item === "sep") {
      const d = document.createElement("div");
      d.className = "ctx-sep";
      _ctxMenu.appendChild(d);
      continue;
    }
    if (item.heading) {
      const h = document.createElement("div");
      h.className = "ctx-heading";
      h.setAttribute("role", "presentation");
      h.textContent = item.heading;
      _ctxMenu.appendChild(h);
      continue;
    }
    const el = document.createElement("button");
    el.className = "ctx-item" + (item.danger ? " danger" : "");
    if (item.title) el.title = item.title;
    el.innerHTML = `<i data-lucide="${item.icon}" size="13"></i><span>${item.label}</span>`
      + (item.shortcut ? `<span class="ctx-shortcut">${item.shortcut}</span>` : "");
    el.addEventListener("click", ev => { ev.stopPropagation(); _ctxHide(); item.action(); });
    _ctxMenu.appendChild(el);
  }
  lucide.createIcons({ nodes: [_ctxMenu] });
  const anchor = !e.clientX && !e.clientY ? e.currentTarget?.getBoundingClientRect() : null;
  const x = anchor ? anchor.left : e.clientX;
  const y = anchor ? anchor.bottom : e.clientY;
  _ctxMenu.classList.add("active");
  const r = _ctxMenu.getBoundingClientRect();
  const inset = 4;
  const place = (origin, size, limit) => {
    const end = limit - size - inset;
    return Math.max(inset, Math.min(origin <= end ? origin : origin - size, end));
  };
  _ctxMenu.style.left = place(x, r.width, window.innerWidth) + "px";
  _ctxMenu.style.top = place(y, r.height, window.innerHeight) + "px";
  _ctxMenu.scrollTop = 0;
  window.AtelierContinuity?.menu(_ctxMenu, x, y);
  _ctxMenu.querySelector("button")?.focus();
}

// The menu folds back into the edge it opened from (P4b.7), inert while it goes; Off hides it at once.
function _ctxHide() {
  if (!_ctxMenu.classList.contains("active") || _ctxMenu.dataset.folding) return;
  const restore = _ctxMenu.contains(document.activeElement);
  if (restore) _ctxOpener?.focus();
  const hide = () => { delete _ctxMenu.dataset.folding; _ctxMenu.inert = false; _ctxMenu.classList.remove("active"); };
  if (!window.AtelierMotion?.fold) { hide(); return; }
  _ctxMenu.dataset.folding = "1"; _ctxMenu.inert = true;
  AtelierMotion.fold(_ctxMenu, _ctxMenu.dataset.unfoldEdge || "top", hide);
}

_ctxMenu.addEventListener("keydown", e => {
  const buttons = [..._ctxMenu.querySelectorAll("button")];
  const index = buttons.indexOf(document.activeElement);
  if (e.key === "Escape" || e.key === "Tab") {
    _ctxHide();
    if (e.key === "Escape") e.preventDefault();
  } else if (["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key)) {
    e.preventDefault();
    const next = e.key === "Home" ? 0 : e.key === "End" ? buttons.length - 1
      : (index + (e.key === "ArrowDown" ? 1 : -1) + buttons.length) % buttons.length;
    buttons[next]?.focus();
  }
});

document.addEventListener("click", _ctxHide);
document.addEventListener("contextmenu", () => _ctxHide());
window.addEventListener("resize", _ctxHide);

_ctxFileInput.addEventListener("change", async () => {
  const file = _ctxFileInput.files[0];
  _ctxFileInput.value = "";
  if (!file || !_ctxFileTarget) return;
  const game_rel = _ctxFileTarget;
  _ctxFileTarget = null;
  await replaceTextureFromFile(file,game_rel);
});

const _isImageFile=file=>/^image\//i.test(file.type)||/\.(png|jpe?g|tga|bmp|dds|hdr|webp|tiff?)$/i.test(file.name||'');

async function replaceTextureFromFile(file,game_rel,project=_activeProjectName) {
  if(!file||!game_rel)return;
  if(!_isImageFile(file)){toast('Drop an image file to replace this texture.','warning');return;}
  const fd = new FormData();
  fd.append("file", file);
  fd.append("game_rel", game_rel);
  suppressedImportGameRels.add(_assetOperationKey(game_rel, project));
  const t = toastSpinner("Replacing…");
  try {
    const res  = await projectFetch("/api/replace_texture", { method: "POST", body: fd }, project);
    const data = await res.json();
    if (project !== _activeProjectName) { t.remove(); suppressedImportGameRels.delete(_assetOperationKey(game_rel, project)); return; }
    if (data.ok) {
      suppressChangeToastUntil = Date.now() + 1500;
      suppressedImportGameRels.delete(_assetOperationKey(game_rel, project));
      t.resolve(data.hdr ? 'HDR cubemap replaced · preview is tone mapped' : "Texture replaced", "success");
      refreshEditedTexture(game_rel, data.token);
    } else {
      suppressedImportGameRels.delete(_assetOperationKey(game_rel, project));
      t.resolve(`Replace failed: ${data.error}`, "error");
    }
  } catch (err) {
    suppressedImportGameRels.delete(_assetOperationKey(game_rel, project));
    t.resolve(`Error: ${err.message}`, "error");
  }
}

async function prepareTextureForOpen(item, project) {
  const gameRel = item.game_rel;
  const name = item.name || item.label || gameRel.split('/').pop();
  if (!item.imported && !(await editAsset({file_type:'texture', game_rel:gameRel, name,
    skin_id:skinIdFromPath(gameRel)}))) return false;
  return project === _activeProjectName;
}

function explorerMenuItem(item) {
  return {icon:'folder-open', label:'Open in Explorer', action:async () => {
    const project = _activeProjectName;
    if (item.file_type === 'texture' && !(await prepareTextureForOpen(item, project))) return;
    await revealInExplorer(item.game_rel, project);
  }};
}

function textureEditorMenuItem(item) {
  // The image editor chosen in Settings names the item. Without one, the system's default app opens it.
  const editor = _imageEditorName;
  return {icon:'image', label:editor ? `Open in ${_matEscape(editor)}` : 'Open in default image app', action:async () => {
    const project = _activeProjectName, gameRel = item.game_rel;
    const name = item.name || item.label || gameRel.split('/').pop();
    if (!(await prepareTextureForOpen(item, project))) return;
    try {
      const result = await api(`/api/open_with?game_rel=${encodeURIComponent(gameRel)}`, {project});
      if (!result.ok) throw Error(result.error || (editor ? 'Check the image editor in Settings.' : 'Check your system’s default image app.'));
      if (project === _activeProjectName) window.AtelierRoster?.rememberEditor(gameRel, 'texture', project);
    } catch (error) {
      if (project === _activeProjectName) toast(_matEscape(`${name} could not be opened. ${error.message}`), 'error');
    }
  }};
}

// Assembly uses the established editor/import/replacement operations. These
// adapters add navigation context only; asset publication stays with each editor.
window.AtelierAssetEditors = Object.freeze({
  projectAssets:()=>Object.values(sidebarData),
  async material(item, slot) {
    await openMaterialEditor(item);
    if (!slot || matEditor?.game_rel !== item.game_rel) return;
    const index = _matTextureSlots(matEditor).indexOf(slot);
    const row = document.getElementById('mattex'+index);
    if (!row) return;
    const group = row.closest('details'); if (group) group.open = true;
    row.scrollIntoView({block:'center'}); row.querySelector('button')?.focus();
  },
  texture(gameRel) {
    return editAsset({game_rel:gameRel, name:gameRel.split('/').pop(), file_type:'texture', skin_id:skinIdFromPath(gameRel)});
  },
  textureMenu(event, gameRel) {
    const imported = Object.values(sidebarData).some(item=>item.game_rel.toLowerCase() === gameRel.toLowerCase());
    const item = {game_rel:gameRel, file_type:'texture', imported};
    _ctxShow(event, [textureEditorMenuItem(item), explorerMenuItem(item)]);
  },
  replaceTexture(gameRel) {
    const record = Object.values(sidebarData).find(item=>item.game_rel.toLowerCase() === gameRel.toLowerCase());
    if (!record) { toast('Edit this texture to add it to the project before replacing it.','info'); return; }
    const project = _activeProjectName, input = document.createElement('input');
    input.type='file'; input.accept='.png,.jpg,.jpeg,.tga,.bmp,.dds,.hdr,.webp,.tif,.tiff';
    input.addEventListener('change',async()=>{
      const file = input.files[0];
      if (!file || project !== _activeProjectName) return;
      await replaceTextureFromFile(file,gameRel,project);
    },{once:true});
    input.click();
  },
});

// File bytes, never native file paths: WebView2 exposes ordinary File objects. Like Replace with
// Image, a drop only replaces an edited texture; it overwrites that edit in place, and a stray drop
// is easy to make, so it asks first.
for(const name of ['dragenter','dragover','dragleave','drop'])document.getElementById('grid-area').addEventListener(name,async event=>{
  const target=event.target.closest('.card'),item=target?._libraryCard;
  if(item?.file_type!=='texture'||!event.dataTransfer?.types.includes('Files'))return;
  event.preventDefault();
  if(!item.imported){
    event.dataTransfer.dropEffect='none';
    if(name==='drop'){
      const file=event.dataTransfer.files[0];
      const notice=toast('Edit this texture first, then drop an image to replace it.','info',file&&_isImageFile(file)?8000:4500);
      if(file&&_isImageFile(file)){
        const project=_activeProjectName;
        const btn=document.createElement('button');
        btn.type='button';
        btn.className='btn toast-undo';
        btn.textContent='Edit & replace';
        btn.addEventListener('click',async ev=>{
          ev.stopPropagation();
          notice.remove();
          if(project!==_activeProjectName)return;
          await editAsset({game_rel:item.game_rel,name:item.name||item.label||item.game_rel.split('/').pop(),file_type:'texture',skin_id:item.skin_id||skinIdFromPath(item.game_rel)});
          if(project!==_activeProjectName)return;
          if(await _confirmAction(`Replace "${item.label}" with ${file.name}?`,'Replace texture?','Replace'))
            await replaceTextureFromFile(file,item.game_rel,project);
        });
        notice.append(btn);
      }
    }
    return;
  }
  if(name==='dragenter'||name==='dragover'){target.classList.add('texture-drop-target');event.dataTransfer.dropEffect='copy';}
  else if(name==='dragleave'){if(!target.contains(event.relatedTarget))target.classList.remove('texture-drop-target');}
  else {
    target.classList.remove('texture-drop-target');
    const file=event.dataTransfer.files[0];  // Read before awaiting: the drop's data expires with the event.
    if(!file)return;
    if(!_isImageFile(file)){toast('Drop an image file to replace this texture.','warning');return;}
    if(await _confirmAction(`Replace your edit to "${item.label}" with ${file.name}? The current edit is overwritten and cannot be undone.`,'Replace texture?','Replace'))
      await replaceTextureFromFile(file,item.game_rel);
  }
});

async function revertImported(item) {
  if (!(await _confirmAction(`Revert ${item.name || item.game_rel} to the game original? This replaces your edited content for this asset.`, 'Revert asset?', 'Revert'))) return;
  const project = _activeProjectName;
  const progress = toastSpinner('Restoring original…');
  try {
    const result = await AtelierJobs.run('/api/revert_imported', {project, method:'POST',
      headers:{'Content-Type':'application/json'},body:JSON.stringify({game_rel:item.game_rel})});
    if (project !== _activeProjectName) { progress.remove(); return; }
    if (!result.ok) throw new Error(result.error || 'Restore failed');
    await loadSidebar(); await renderGrid();
    if (item.file_type === 'texture') refreshEditedTexture(item.game_rel,item.token);
    progress.resolve('Original restored · kept in your edit list', 'success');
  } catch (error) { progress.resolve(`Could not restore original: ${error.message}`, 'error'); }
}

async function copyLibraryAssetPath(path) {
  try {
    await navigator.clipboard.writeText(path);
  } catch {
    const previous = document.activeElement;
    const field = document.createElement('textarea');
    field.value = path;
    field.readOnly = true;
    field.tabIndex = -1;
    field.style.cssText = 'position:fixed;opacity:0;pointer-events:none';
    document.body.append(field);
    field.select();
    let copied = false;
    try { copied = document.execCommand('copy'); }
    catch { /* The embedded browser may deny clipboard access. */ }
    finally {
      field.remove();
      previous?.focus({preventScroll: true});
    }
    if (!copied) {
      toast('Could not copy the asset path.', 'warning');
      return;
    }
  }
  toast('Asset path copied.', 'success');
}

function _ctxItemsCard(card) {
  const items = [];
  if (AtelierLibraryTools.supportsPreview(card)) items.push({icon: card.file_type === 'mesh' ? 'box' : 'search',
    label: card.file_type === 'mesh' ? 'View in 3D' : 'Quick preview',
    action: () => previewLibraryCard(card, document.activeElement)});
  if (card.type === "folder") {
    if (window.AtelierLibraryPins && card.rel_path) items.push({
      icon: "pin", label: window.AtelierLibraryPins.isPinned(card.rel_path) ? "Unpin from home" : "Pin to home",
      action: () => window.AtelierLibraryPins.toggle(card),
    });
    return items;
  }
  if (card.asset_path) items.push({
    icon: 'copy', label: 'Copy asset path',
    action: () => copyLibraryAssetPath(card.asset_path),
  });
  if (card.file_type === 'texture' && card.game_rel) {
    items.push(textureEditorMenuItem(card));
    items.push(explorerMenuItem(card));
    items.push({icon:'refresh-cw', label:'Retry preview', action:() => buildGrid(allItems.map(_makeCard), true)});
  }
  if (card.game_rel && ['texture', 'material', 'mesh', 'vfx'].includes(card.file_type)) {
    items.push({icon: 'compass', label: 'Where is this used…', action: () => window.AtelierAssetRefs?.openUsage(card.game_rel, document.activeElement)});
  }
  if (!card.imported) {
    if (card.file_type !== 'mesh') items.push({ icon: "download", label: "Edit this asset", action: () => handleAssetClick({ imported: card.imported, token: card.token, file_type: card.file_type, name: card.label, rel_path: card.rel_path, game_rel: card.game_rel }) });
    if (card.file_type === "mesh" && card.game_rel)
      items.push({icon:'plus',label:'Add to edit list',action:()=>window.AtelierMeshEdit?.add({game_rel:card.game_rel,name:card.label})});
    if (card.file_type === "mesh" && card.game_rel)
      items.push({ icon: "download", label: "Edit in Blender", action: () => meshBlendExtract(card.game_rel, card.label) });
    return items;
  }
  if (card.file_type === "mesh" && card.game_rel)
    items.push({icon:'box',label:'Replace model…',action:()=>window.AtelierMeshEdit?.open({game_rel:card.game_rel,name:card.label})});
  if (card.file_type === "mesh" && card.game_rel)
    items.push({ icon: "download", label: "Open in Blender", action: () => openBlend(card.game_rel) });
  if (card.game_rel && card.file_type !== 'texture') items.push(explorerMenuItem(card));
  if (card.game_rel)
    items.push({ icon: "compass", label: "Find in Atelier", action: () => { const p = card.game_rel.split("/"); pushNav({ path: p.slice(0, -1).join("/") }); } });
  if (card.imported && card.file_type === "texture" && card.game_rel) {
    if (items.length) items.push("sep");
    items.push({ icon: "image-plus", label: "Replace with Image", action: () => { _ctxFileTarget = card.game_rel; _ctxFileInput.click(); } });
  }
  if (card.imported && card.token) {
    if (items.length && items[items.length - 1] !== "sep") items.push("sep");
    items.push({ icon:'rotate-ccw', label:'Revert to original', action:()=>revertImported(card) });
    items.push({ icon: "trash-2", label: "Delete edits", danger: true, action: () => clearImported(card.token) });
  }
  return items;
}

function _ctxItemsSidebar(item) {
  const items = [];
  if (item.file_type === 'mesh' && item.game_rel) {
    items.push({icon:'box',label:'View in 3D',action:()=>AtelierViewport.openMesh(item.game_rel,item.name)});
    items.push({icon:'box',label:'Replace model…',action:()=>AtelierMeshEdit.open(item)});
  }
  if (item.file_type === "mesh" && item.game_rel)
    items.push({ icon: "box", label: "Open in Blender", action: () => openBlend(item.game_rel) });
  if (item.game_rel) items.push(explorerMenuItem({...item, imported:true}));
  if (item.game_rel)
    items.push({ icon: "compass", label: "Find in Atelier", action: () => { const p = item.game_rel.split("/"); pushNav({ path: p.slice(0, -1).join("/") }); } });
  if (item.file_type === "texture" && item.game_rel) {
    if (items.length) items.push("sep");
    items.push(textureEditorMenuItem({...item, imported:true}));
    items.push({ icon: "image-plus", label: "Replace with Image", action: () => { _ctxFileTarget = item.game_rel; _ctxFileInput.click(); } });
    items.push({ icon: "sliders-horizontal", label: "Export options…", action: () => openTexOpts(item) });
  }
  if (items.length) items.push("sep");
  items.push({ icon:'rotate-ccw', label:'Revert to original', action:()=>revertImported(item) });
  items.push({ icon: _sbMarked.has(item.token) ? "square-check" : "square",
               label: _sbMarked.has(item.token) ? "Unmark" : "Mark for bulk delete",
               action: () => _sbMarkClick(item, {}) });
  if (_sbMarked.size)
    items.push({ icon: "trash-2", label: `Delete ${_sbMarked.size} marked`, danger: true, action: () => sbDeleteMarked() });
  items.push({ icon: "trash-2", label: "Delete edits", danger: true, action: () => clearImported(item.token) });
  return items;
}

// ── per-asset export options ─────────────────────────────────────────────────
// Three requests that were all answered with "you need UE for that" (#20 NoMipMaps / texture
// group, #21 duplicate into Marvel_LQ, #22 remove a texture) plus the dye-off toggle live on the
// ASSET, not on the app: two projects can ship the same texture differently, so these are stored
// per project (see project_meta.asset_opts) and shown wherever the asset is.
// Sidebar opts are stored differences from each asset's defaults (no_mips defaults on for UI
// textures only), so a stored no_mips is always a deviation worth showing either way.
const TEXOPT_LABELS = { blank: "blank", no_mips: "mips", lod_group: "group", dye_off: "no dye",
                        lq_twin: "LQ", custom_textures: "own textures" };

function _sbOptBadge(item) {
  const o = item.opts || {};
  const on = Object.keys(TEXOPT_LABELS).filter(k => k === "no_mips" ? typeof o[k] === "boolean" : o[k]);
  if (!on.length) return "";
  const label = on.map(k => k === "lod_group" ? String(o.lod_group).replace("TEXTUREGROUP_", "")
    : k === "no_mips" ? (o.no_mips ? "no mips" : "keeps mips")
    : TEXOPT_LABELS[k]).join(" · ");
  return `<span class="sb-opt" title="Export options: ${label}">${label}</span>`;
}

let texOpts = null;

async function openTexOpts(item) {
  const ov = document.getElementById("texopt-overlay");
  document.getElementById("texopt-title").textContent = " — " + item.name;
  document.getElementById("texopt-status").textContent = "";
  document.getElementById("texopt-body").innerHTML = '<div class="spinner" style="margin:48px auto"></div>';
  ov.classList.add("active");
  let res;
  try { res = await api(`/api/asset_opts?game_rel=${encodeURIComponent(item.game_rel)}`); }
  catch (e) { document.getElementById("texopt-body").innerHTML = `<div class="mat-empty">Error: ${e.message}</div>`; return; }
  if (!res.ok) { document.getElementById("texopt-body").innerHTML = `<div class="mat-empty">${res.error || "failed to read options"}</div>`; return; }
  texOpts = { game_rel: item.game_rel, name: item.name, info: res, opts: Object.assign({}, res.opts) };
  renderTexOpts();
}

function renderTexOpts() {
  const t = texOpts; if (!t) return;
  const o = t.opts, i = t.info;
  const cur = i.current_group || "";
  // "Unchanged" is the default and is NOT the same as picking the group the texture already has:
  // picking one writes an option, and an option is a thing the export log will mention.
  const groupOpts = ['<option value="">Unchanged' + (cur ? " (" + cur.replace("TEXTUREGROUP_", "") + ")" : "") + "</option>"]
    .concat((i.groups || []).map(g =>
      `<option value="${g}" ${o.lod_group === g ? "selected" : ""}>${g.replace("TEXTUREGROUP_", "")}</option>`))
    .join("");
  const blankHelp = i.blank_alpha
    ? `A mod pak <b>cannot delete</b> an asset, only override one — so this ships a fully
       transparent texture in its place, which is as close to "gone" as a mod gets.`
    : `A mod pak <b>cannot delete</b> an asset, only override one. This texture is
       <b>${i.format || "in a format"}</b>, which has no alpha channel, so the blank it can ship is
       <b>opaque black</b>, not transparent.`;
  document.getElementById("texopt-body").innerHTML = `
    <div class="opt-row">
      <label class="toggle-row ${o.blank ? "on" : ""}">
        <span class="switch"><input type="checkbox" id="opt-blank" ${o.blank ? "checked" : ""}
              onchange="texOptSet('blank', this.checked)"><span class="switch-track"></span></span>
        Remove this texture
      </label>
      <div class="opt-help">${blankHelp} Your painted PNG stays in the project either way.</div>
    </div>
    <div class="opt-row">
      <label class="toggle-row ${o.no_mips ? "on" : ""}">
        <span class="switch"><input type="checkbox" id="opt-nomips" ${o.no_mips ? "checked" : ""}
              onchange="texOptSet('no_mips', this.checked)"><span class="switch-track"></span></span>
        No mip maps
      </label>
      <div class="opt-help">Ships one full-size mip instead of the chain. Stops a small UI or icon
        texture being blurred by a lower mip at distance — the reason this needed UE before.</div>
    </div>
    <div class="opt-row">
      <div class="setup-label"><span>Texture group</span></div>
      <select class="opt-sel" onchange="texOptSet('lod_group', this.value)">${groupOpts}</select>
      <div class="opt-help">The asset's <b>LODGroup</b>. <b>UI</b> is the one to reach for on
        interface art; leave it Unchanged unless you know the group is wrong.</div>
    </div>
    <div class="opt-row">
      <label class="toggle-row ${o.lq_twin ? "on" : ""} ${i.has_lq ? "" : "disabled"}">
        <span class="switch"><input type="checkbox" id="opt-lq" ${o.lq_twin ? "checked" : ""}
              ${i.has_lq ? "" : "disabled"}
              onchange="texOptSet('lq_twin', this.checked)"><span class="switch-track"></span></span>
        Also ship the Marvel_LQ copy
      </label>
      <div class="opt-help">${i.has_lq
        ? `Your install has a <b>Marvel_LQ</b> mount — a client on low texture quality loads that
           copy instead, so a mod that overrides only the normal one does nothing for it.`
        : `<b>Your paks have no Marvel_LQ mount</b>, so there is nothing to duplicate into. The
           game no longer ships one; this stays here for an install that does.`}</div>
    </div>`;
  lucide.createIcons();
}

function texOptSet(key, value) {
  if (!texOpts) return;
  if (value) texOpts.opts[key] = value; else delete texOpts.opts[key];
  document.getElementById("texopt-status").textContent = "";
  renderTexOpts();
}

async function saveTexOpts() {
  if (!texOpts) return;
  const st = document.getElementById("texopt-status");
  st.textContent = "Saving…";
  const editor = texOpts;
  const stopWorking = editorWorking('texopt-overlay', () => texOpts === editor, 'saving', 'texture');
  // Every key is sent, including the ones now off — the server removes any value equal to its
  // default, which is how an option switched back to its default stops being stored at all.
  const opts = { blank: false, no_mips: false, lq_twin: false, lod_group: "" };
  Object.assign(opts, texOpts.opts);
  try {
    const res = await api("/api/asset_opts", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_rel: texOpts.game_rel, opts }),
    });
    if (!res.ok) { st.textContent = "Error: " + (res.error || "save failed"); return; }
    stopWorking();
    toast(`Export options saved: ${texOpts.name}`, "success");
    closeTexOpts();
    loadSidebar();
  } catch (e) { st.textContent = "Error: " + e.message; }
  finally { stopWorking(); }
}

function closeTexOpts() {
  document.getElementById("texopt-overlay").classList.remove("active");
  texOpts = null;
}

document.getElementById("texopt-save").addEventListener("click", saveTexOpts);
document.getElementById("texopt-cancel").addEventListener("click", closeTexOpts);
document.getElementById("texopt-close").addEventListener("click", closeTexOpts);
document.getElementById("texopt-overlay").addEventListener("click", e => {
  if (e.target.id === "texopt-overlay") closeTexOpts();
});
document.getElementById("texopt-overlay").addEventListener("keydown", event => {
  if (event.defaultPrevented) return;
  const ov = document.getElementById("texopt-overlay");
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
    event.preventDefault(); event.stopPropagation(); saveTexOpts();
  } else if (event.key === "Escape") {
    if (CSS.supports("selector(select:open)") && ov.querySelector("select:open")) return;
    event.preventDefault(); event.stopPropagation(); closeTexOpts();
  }
});

// ── USMAP update check ────────────────────────────────────────────────────────
async function checkUsmapUpdate() {
  try { await api("/api/usmap_update_check"); } catch (_) {}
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

// Launch dialogs take turns: first-run setup keeps the screen until it closes.
function _whenSetupClosed() {
  const setup = document.getElementById("setup-overlay");
  if (!setup.classList.contains("active")) return Promise.resolve();
  return new Promise(resolve => {
    const observer = new MutationObserver(() => {
      if (!setup.classList.contains("active")) { observer.disconnect(); resolve(); }
    });
    observer.observe(setup, { attributes: true, attributeFilter: ["class"] });
  });
}

// `pending` is the release check init() started alongside startup; the dialog only appears when
// there is an update to offer.
async function checkUpdate(pending = api("/api/update_check")) {
  const overlay = document.getElementById("update-overlay");
  let info;
  try { info = await pending; }
  catch { return false; }

  if (!info?.available) return false;
  await _whenSetupClosed();
  await window.AtelierChangelog?.whenClosed();
  overlay.classList.add("active");

  document.getElementById("update-tag").textContent = info.tag;
  // Non-Windows builds can't update in place: same prompt, but the button opens the release page.
  if (info.manual) {
    document.getElementById("update-now").innerHTML =
      '<i data-lucide="external-link" size="14"></i> Open release page';
    document.getElementById("update-tag").nextSibling.textContent = " is available to download.";
  }
  _showUpdatePanel(info.ready ? "update-ready" : "update-confirm");
  lucide.createIcons();

  return new Promise(resolve => {
    const dismiss = (remind=false) => { overlay.classList.remove("active");if(remind)window.AtelierSurfaces?.updateDrop('app',()=>overlay.classList.add('active')); resolve(false); };
    const failed = message => {
      document.getElementById("update-error-message").textContent = message || "Could not download the update. Check your connection and try again.";
      _showUpdatePanel("update-error");
    };
    document.getElementById("update-restart-later").onclick = () => dismiss(true);
    document.getElementById("update-restart").onclick = async () => {
      const button = document.getElementById("update-restart");
      button.disabled = true;
      try {
        const result = await api("/api/update_apply", { method: "POST" });
        if (!result?.ok) throw new Error(result?.error || "Could not restart Atelier.");
      } catch (error) { failed(error.message); button.disabled = false; }
    };
    document.getElementById("update-later").onclick = ()=>dismiss(true);
    if (info.manual) {
      document.getElementById("update-now").onclick = async () => {
        try { await api("/api/update_open_release", { method: "POST" }); } catch {}
        dismiss();
      };
      return;
    }
    document.getElementById("update-now").onclick = async () => {
      _showUpdatePanel("update-downloading");
      const fill  = document.getElementById("update-dl-fill");
      const label = document.getElementById("update-dl-label");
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
          _showUpdatePanel("update-ready");
          return;
        }
        setTimeout(poll, 300);
      };
      setTimeout(poll, 300);
    };
    document.getElementById("update-error-ok").onclick = () => {
      overlay.classList.remove("active");
      resolve(false);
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
  if (res.active && res.projects.find(p => p.name === res.active)) {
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
    (next || document.getElementById('proj-search')).focus({preventScroll:true});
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
  const q = _projSearchValue();
  const all = _projAll.length ? _projAll : projects;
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
  [..._projSel].forEach(n => { if (!visible.has(n)) _projSel.delete(n); });
  _renderProjSelBar();
  grid.className = _projView === "list" ? "proj-list-mode" : "proj-grid-mode";
  if (!projects.length) {
    grid.innerHTML = q
      ? `<div class="proj-empty"><i data-lucide="search-x" size="40"></i><div>No project matches “${_esc(q)}”.</div></div>`
      : '<div class="proj-empty"><i data-lucide="folder-plus" size="40"></i><div>No projects yet. Create one to get started.</div></div>';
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
    const thumb = `<div class="proj-thumb">
      <i data-lucide="folder" size="${_projView === 'list' ? 18 : 40}" class="proj-thumb-icon folder-icon"></i>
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
           <div class="proj-meta">${assetTxt} &middot; ${_relTime(proj.mtime)}</div>
         </div>
         ${actions}`;
    const thumbHost = card.querySelector('.proj-thumb');
    const folderIcon = thumbHost?.querySelector('.proj-thumb-icon');
    const attachCoverArt = () => {
      if (!thumbHost || !cardMeta?.targets?.length) return;
      const targets = cardMeta.targets;
      if (_projView === 'list') {
        const first = targets[0];
        const cover = document.createElement('img');
        cover.className = 'proj-cover-single'; cover.alt = ''; cover.loading = 'lazy'; cover.decoding = 'async';
        const urls = [first.skin && `/api/catalogue/icon/${encodeURIComponent(first.skin)}`, `/api/catalogue/hero/${encodeURIComponent(first.hero)}/avatar`, `/api/catalogue/thumbnail/${encodeURIComponent(first.skin || first.hero)}`].filter(Boolean);
        cover.onload = () => { if (folderIcon) folderIcon.style.display = 'none'; };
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
        img.onload = () => { loadedCount++; if (folderIcon) folderIcon.style.display = 'none'; };
        img.onerror = () => { if (urls.length) img.src = urls.shift(); else { img.remove(); if (!coverWrap.childElementCount) coverWrap.remove(); } };
        img.src = urls.shift();
        coverWrap.append(img);
      }
      if (coverWrap.childElementCount) thumbHost.prepend(coverWrap);
    };
    if (proj.asset_count && thumbHost) {
      const texImg = document.createElement('img');
      texImg.className = 'proj-tex-thumb'; texImg.alt = ''; texImg.loading = 'lazy';
      texImg.onload = () => { if (folderIcon) folderIcon.style.display = 'none'; };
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

function _applyActiveProject(name) {
  window.AtelierEmptyAssetsUI?.begin();
  if (name !== _activeProjectName) {
    window.AtelierTrash?.close();
    window.AtelierTrayFilters?.closeProfiles();
  }
  _activeProjectName = name;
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
  _projectOpening=true;
  try {
  const previousProject = _activeProjectName;
  const editorIds = ["material-overlay", "curve-overlay", "vfx-overlay", "world-overlay",
                     "text-overlay", "texopt-overlay", "viewport-overlay", "add-asset-overlay", "bulk-overlay"];
  if (editorIds.some(id => document.getElementById(id)?.classList.contains("active"))) {
    toast("Close the active editor before switching projects.", "info");
    return;
  }
  AtelierLibraryTools.closePreview();
  AtelierLibraryTools.resetFilters(false);
  const r = await api("/api/project/select", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
  });
  if (!r.ok) { toast(`Failed to open project: ${r.error}`, "warning"); return; }
  suppressChangeToastUntil = Date.now() + 2500;
  toast(`Project: ${name}`, "success");
  _applyActiveProject(name);
  if (!workspace) await window.AtelierWorkspace?.library({closed:true});
  document.getElementById("project-overlay").classList.remove("active");
  if (_projPickerResolve) {
    const resolve = _projPickerResolve;
    _projPickerResolve = null;
    resolve();
  } else {
    sidebarData = {};
    nav = { ...NAV_ROOT };
    history = [{ ...NAV_ROOT }];
    histIdx = 0;
    updateNavBtns();
    document.getElementById("search-input").value = "";
    renderBreadcrumbs();
    await renderGrid();
    await loadSidebar();
    window.AtelierPatchRadar?.checkQuiet();
  }
  if(workspace) {
    window.AtelierWorkspace.present();
    await window.AtelierViewport.open(workspace.skin_id,workspace.title);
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
    const r = await api("/api/project/delete", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    if (!r.ok) failed.push(`${name} (${r.error})`);
    else {
      const pending = _selectionSaves.get(name);
      clearTimeout(pending?.timer); _selectionSaves.delete(name);
      _projSel.delete(name); deleted.push(name);
    }
  }
  const done = deleted.length;
  const res = await _projRefresh();
  if (failed.length) _projStatus("", `Couldn't delete ${failed.join("; ")}`, "fault");
  else if (done === 1) _projStatus(deleted[0], " was deleted.");
  else if (done) _projStatus("", `Deleted ${done} projects.`);
  if (!res.active || !(res.projects || []).find(p => p.name === res.active)) {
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

document.getElementById("menu-btn").addEventListener("click", e => {
  const rect = e.currentTarget.getBoundingClientRect();
  _ctxShow(
    { preventDefault: () => {}, stopPropagation: () => e.stopPropagation(), clientX: rect.left, clientY: rect.bottom + 4 },
    [
      { heading: "Project" },
      { icon: "folder-open", label: "My projects", action: openProjectPicker },
      { icon: "rotate-ccw", label: "Recently deleted…", action: () => window.AtelierTrash?.open() },
      { icon: "refresh-cw", label: "Refresh view", action: () => renderGrid().then(() => toast("Refreshed view", "success")) },
      { icon: "folder-search", label: "Show in Explorer", action: () => { projectFetch("/api/open_projects_folder"); toast("Explorer opened", "success"); } },
      { icon: "package-open", label: "Open export folder", action: () => { projectFetch("/api/open_export_folder"); toast("Export folder opened", "success"); } },
      "sep",
      { heading: "Mod tools" },
      { icon: "scan-box", label: "Open a mod…", title: "Inspect a .pak mod or import it into an Atelier project", action: () => window.AtelierModOpen?.open() },
      { icon: "wrench", label: "Repatch a mod…", title: "Port an older or broken mod to the current game patch", action: () => openRepatcher() },
      { icon: "shield-alert", label: "Game patch radar…", action: () => window.AtelierPatchRadar?.open() },
      { icon: "folder-audio", label: "Audio & Voice Studio…", action: () => window.AtelierAudioStudio?.open() },
      { icon: "binary", label: "Shader Studio…", action: () => openShaderStudio() },
      "sep",
      { heading: "Atelier" },
      { icon: "sliders-horizontal", label: "Settings…", action: () => openPaths() },
      { icon: "search", label: "Command palette…", shortcut: "Ctrl+K", action: () => window.AtelierCommands?.openPalette() },
      { icon: "list", label: "Keyboard shortcuts…", shortcut: "?", action: () => window.AtelierCommands?.openShortcuts() },
      { icon: "sparkles", label: "What’s new…", action: () => window.AtelierChangelog?.show() },
      { icon: "circle-help", label: "Help and info", action: () => { window.open("https://github.com/clownfetus/Atelier#usage", "_blank"); toast("Browser tab opened", "info"); } },
      "sep",
      { icon: "trash-2", label: "Reset data…", danger: true, action: () => document.getElementById("reset-overlay").classList.add("active") },
    ]
  );
});

function _closeResetOverlay() {
  document.getElementById("reset-overlay").classList.remove("active");
}
document.getElementById("reset-cancel").addEventListener("click", _closeResetOverlay);
document.getElementById("reset-overlay").addEventListener("click", e => {
  if (e.target.id === "reset-overlay") _closeResetOverlay();
});
document.getElementById("reset-overlay").addEventListener("keydown", e => {
  if (e.defaultPrevented || e.key !== "Escape") return;
  e.preventDefault(); e.stopPropagation(); _closeResetOverlay();
});

// Repatcher lives in gui/repatcher.js.

document.getElementById("reset-ok").addEventListener("click", async () => {
  document.getElementById("reset-overlay").classList.remove("active");
  const t = toastSpinner("Resetting…");
  try {
    const res = await api("/api/reset_data", { method: "POST" });
    if (!res.ok) throw new Error(res.error || "Reset failed");
    t.resolve('Reset complete', 'success');
    window.location.reload();
  } catch (e) {
    t.resolve(`Reset failed: ${e.message}`, "error");
  }
});

// ── initial load ──────────────────────────────────────────────────────────────
async function init() {
  window.AtelierPolish?.startup();
  console.log("[init] starting");
  renderBreadcrumbs();
  window.AtelierChangelog?.start();
  void window.AtelierModRepair?.checkInstalled();
  // The release check runs alongside startup instead of before it, so a slow or offline GitHub
  // never delays setup or the library. Its dialog appears once one of them is on screen.
  const update = api("/api/update_check").catch(() => null);
  if (await checkSetup()) {
    window.AtelierPolish?.startupDone(); console.log("[init] halted for setup");
    checkUpdate(update);
    acknowledgeUpdateStartup();
    return;
  }
  await checkProject(() => {
    _finishLaunchCheck();
    checkUpdate(update);
    if (document.getElementById("project-overlay").classList.contains("active")) {
      acknowledgeUpdateStartup();
    }
  });
  await checkPrereqs();
  await renderGrid();
  await loadSidebar();
  checkUsmapUpdate();
  window.AtelierPatchRadar?.checkQuiet();
  window.AtelierChangelog?.ready();
  acknowledgeUpdateStartup();
}

init();

// Shader Studio lives in gui/shader-studio.js.

// ── World / level editor (lights · fog · grade · component visibility) ─────────
let worldEditor = null;
let _worldOpenRevision = 0;

function _setSnapshotEditorWrite(kind, editor, operation = "") {
  if (editor) editor.write = operation;
  document.getElementById(kind + "-save").disabled = !!operation;
  document.getElementById(kind + "-reset").disabled = !!operation;
  document.getElementById(kind + "-body").inert = operation === "reset";
}

function _wHx(n) { return ("0" + Math.round(Math.min(255, Math.max(0, n))).toString(16)).slice(-2); }
function _rgb255Hex(c) { c = c || [255, 255, 255]; return "#" + _wHx(c[0]) + _wHx(c[1]) + _wHx(c[2]); }
function _hex255(h) { return [parseInt(h.slice(1, 3), 16), parseInt(h.slice(3, 5), 16), parseInt(h.slice(5, 7), 16)]; }
function _rgb01Hex(c) { c = c || [1, 1, 1]; return "#" + _wHx(c[0] * 255) + _wHx(c[1] * 255) + _wHx(c[2] * 255); }
function _hex01(h) { return [parseInt(h.slice(1, 3), 16) / 255, parseInt(h.slice(3, 5), 16) / 255, parseInt(h.slice(5, 7), 16) / 255]; }

async function openWorldEditor(item) {
  if (worldEditor?.write) return;
  const revision = ++_worldOpenRevision, project = _activeProjectName;
  const current = () => revision === _worldOpenRevision && project === _activeProjectName;
  worldEditor = null;
  _setSnapshotEditorWrite("world", null);
  window.AtelierRoster?.rememberEditor(item.game_rel,'world',_activeProjectName);
  const ov = document.getElementById("world-overlay");
  document.getElementById("world-title").textContent = item.name;
  document.getElementById("world-sub").textContent = item.game_rel || "";
  document.getElementById("world-status").textContent = "";
  document.getElementById("world-body").innerHTML = '<div class="spinner" style="margin:48px auto"></div>';
  ov.classList.add("active");
  lucide.createIcons({ nodes: [ov] });
  const stopWorking = editorWorking('world-overlay', current, 'loading');
  let res;
  try { res = await api("/api/world_params?game_rel=" + encodeURIComponent(item.game_rel), {project}); }
  catch (e) { if (current()) document.getElementById("world-body").textContent = 'Error: ' + e.message; return; }
  finally { stopWorking(res?.ok ? 'success' : 'error'); }
  if (!current()) return;
  if (!res.ok) { document.getElementById("world-body").textContent = res.error || "Failed to read level"; return; }
  const e = res.edits || {};
  worldEditor = { game_rel: item.game_rel, name: item.name, model: res,
                  edits: { lights: e.lights || {}, fog: e.fog || {}, grade: e.grade || {}, visibility: e.visibility || {} } };
  worldEditor.baseline = _editSnapshot(worldEditor.edits);
  renderWorldEditor();
}

function renderWorldEditor() {
  const m = worldEditor.model, ed = worldEditor.edits, out = [];
  const sec = (icon, title, inner) => '<section class="world-sec"><div class="world-sec-head"><i data-lucide="' + icon + '" size="14"></i> ' + title + '</div>' + inner + '</section>';
  const row = inner => '<div class="world-row">' + inner + '</div>';

  if (m.lights && m.lights.length) {
    const rows = m.lights.map(L => {
      const cur = ed.lights[L.idx] || {};
      const inten = (cur.intensity != null) ? cur.intensity : L.intensity;
      const col = cur.color || L.color;
      const ni = (L.intensity != null) ? '<label class="world-field">Intensity <input class="editor-field world-num" type="number" step="0.1" data-lidx="' + L.idx + '" data-lk="intensity" value="' + inten + '"></label>' : "";
      const nc = (L.color) ? '<label class="world-field">Colour <input type="color" data-lidx="' + L.idx + '" data-lk="color" value="' + _rgb255Hex(col) + '"></label>' : "";
      return row('<span class="world-name">' + _esc(L.name) + ' <span class="muted">' + _esc(L.cls.replace(/Component$/, "")) + '</span></span>' + ni + nc);
    }).join("");
    out.push(sec("sun", 'Lights <span class="muted">(' + m.lights.length + ')</span>', rows));
  }
  if (m.fog) {
    const fc = ed.fog.color || m.fog.color;
    const fd = (ed.fog.density != null) ? ed.fog.density : m.fog.density;
    const nc = (m.fog.color) ? '<label class="world-field">Inscatter colour <input type="color" data-fog="color" value="' + _rgb01Hex(fc) + '"></label>' : "";
    const nd = (m.fog.density != null) ? '<label class="world-field">Density <input class="editor-field world-num" type="number" step="0.001" data-fog="density" value="' + fd + '"></label>' : "";
    out.push(sec("cloud-fog", "Height fog", row(nc + nd)));
  }
  const ppv = (m.components || []).find(c => c.is_ppv);
  if (ppv && ppv.grade && Object.keys(ppv.grade).length) {
    const ORDER = ["ColorSaturation", "ColorContrast", "ColorGamma", "ColorGain", "ColorOffset",
      "ColorSaturationShadows", "ColorContrastShadows", "ColorGainShadows",
      "ColorSaturationMidtones", "ColorSaturationHighlights",
      "BloomIntensity", "VignetteIntensity", "FilmGrainIntensity"];
    const names = ORDER.filter(n => n in ppv.grade).concat(Object.keys(ppv.grade).filter(n => !ORDER.includes(n)));
    let gh = "";
    for (const name of names) {
      const gd = ppv.grade[name];
      const cur = (name in (ed.grade || {})) ? ed.grade[name] : gd.value;
      const pretty = name.replace(/^Color/, "").replace(/([a-z])([A-Z])/g, "$1 $2");
      const tag = gd.override ? "" : ' <span class="muted world-grade-tag">(off — edit to enable)</span>';
      const lbl = '<span class="world-grade-label">' + _esc(pretty) + tag + '</span>';
      const dimCls = gd.override ? "" : " is-dim";
      if (Array.isArray(gd.value)) {
        const v = Array.isArray(cur) ? cur : gd.value;
        gh += '<div class="world-grade-row' + dimCls + '">' + lbl +
          [0, 1, 2].map(ci => '<input class="editor-field world-num world-rgb" type="number" step="0.01" title="' + "RGB"[ci] +
            '" value="' + (+v[ci]).toFixed(3) + '" data-gname="' + _esc(name) + '" data-gch="' + ci + '">').join("") + '</div>';
      } else {
        gh += '<div class="world-grade-row' + dimCls + '">' + lbl +
          '<input class="editor-field world-num" type="number" step="0.05" value="' + (+cur).toFixed(3) + '" data-gname="' + _esc(name) + '"></div>';
      }
    }
    out.push(sec("palette", "Post-process grade", gh));
  }
  const hide = (m.components || []).filter(c => c.hideable);
  if (hide.length) {
    const rows = hide.map(c => {
      const cur = (c.idx in ed.visibility) ? ed.visibility[c.idx] : (c.enables && "bVisible" in c.enables ? c.enables.bVisible : true);
      return '<label class="world-vis-item"><input type="checkbox" data-vidx="' + c.idx + '" ' + (cur ? "checked" : "") + '> <span>' + _esc(c.name) + ' <span class="muted">' + _esc(c.cls.replace(/Component$/, "")) + '</span></span></label>';
    }).join("");
    out.push(sec("eye", 'Visibility <span class="muted">(' + hide.length + ')</span>',
      '<div class="world-vis-list">' + rows + '</div>'));
  }
  const body = document.getElementById("world-body");
  body.innerHTML = out.join("") || '<div class="mat-empty">No editable lights, fog, grade, or components in this sublevel.</div>';
  lucide.createIcons({ nodes: [body] });
  _wireWorldInputs();
}

function _wireWorldInputs() {
  const ed = worldEditor.edits, body = document.getElementById("world-body");
  body.querySelectorAll("[data-lidx]").forEach(el => el.addEventListener("input", () => {
    const i = el.dataset.lidx, k = el.dataset.lk;
    (ed.lights[i] = ed.lights[i] || {});
    ed.lights[i][k] = (k === "color") ? _hex255(el.value) : parseFloat(el.value);
  }));
  body.querySelectorAll("[data-fog]").forEach(el => el.addEventListener("input", () => {
    if (el.dataset.fog === "color") ed.fog.color = _hex01(el.value);
    else ed.fog.density = parseFloat(el.value);
  }));
  body.querySelectorAll("[data-gname]").forEach(el => el.addEventListener("input", () => {
    const name = el.dataset.gname, v = parseFloat(el.value); if (isNaN(v)) return;
    if (el.dataset.gch !== undefined) {                         // vec4 channel edit (keep the other channels)
      const ppv = (worldEditor.model.components || []).find(c => c.is_ppv);
      const base = Array.isArray(ed.grade[name]) ? ed.grade[name].slice()
                 : ((ppv && ppv.grade[name] && Array.isArray(ppv.grade[name].value)) ? ppv.grade[name].value.slice() : [1, 1, 1, 1]);
      base[+el.dataset.gch] = v; ed.grade[name] = base;
    } else {                                                    // scalar (bloom/vignette/grain)
      ed.grade[name] = v;
    }
  }));
  body.querySelectorAll("[data-vidx]").forEach(el => el.addEventListener("change", () => {
    ed.visibility[el.dataset.vidx] = el.checked;
  }));
}

async function closeWorldEditor(force = false) {
  const editor = worldEditor;
  if (force !== true) {
    if (editor?.write) {
      document.getElementById("world-status").textContent = "Wait for the save or reset to finish before closing.";
      return false;
    }
    if (_worldDirty() && !(await _discardUnsaved(true, "level edits"))) return false;
    if (worldEditor !== editor || editor?.write) return false;
  }
  ++_worldOpenRevision;
  document.getElementById("world-overlay").classList.remove("active");
  worldEditor = null;
  return true;
}
document.getElementById("world-close").addEventListener("click", closeWorldEditor);
document.getElementById("world-overlay").addEventListener("click", e => {
  if (e.target.id === "world-overlay") closeWorldEditor();
});
document.getElementById("world-overlay").addEventListener("keydown", event => {
  if (event.defaultPrevented) return;
  const ov = document.getElementById("world-overlay");
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
    event.preventDefault(); event.stopPropagation(); document.getElementById("world-save").click();
  } else if (event.key === "Escape") {
    if (CSS.supports("selector(select:open)") && ov.querySelector("select:open")) return;
    event.preventDefault(); event.stopPropagation(); closeWorldEditor();
  }
});

document.getElementById("world-save").addEventListener("click", async () => {
  if (!worldEditor || worldEditor.write) return;
  const editor = worldEditor, project = _activeProjectName, submitted = _editSnapshot(editor.edits);
  const current = () => worldEditor === editor && project === _activeProjectName;
  _setSnapshotEditorWrite("world", editor, "save");
  const stopWorking = editorWorking('world-overlay', current);
  const st = document.getElementById("world-status"); st.textContent = "Saving…";
  try {
    const res = await api("/api/world_save", { project, method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_rel: editor.game_rel, edits: JSON.parse(submitted) }) });
    if (!current()) return;
    if (!res.ok) { stopWorking('error'); st.textContent = res.error || "save failed"; return; }
    const newer = _editSnapshot(editor.edits) !== submitted;
    stopWorking(newer ? 'warning' : 'success');
    editor.baseline = submitted;
    st.textContent = newer ? "Submitted edits saved; newer changes remain unsaved." : "Saved — included at export.";
    toast("Saved " + editor.name, "success");
    refreshSidebarEntry(editor.game_rel, editor.name, "");
    await renderGrid();
  } catch (e) { stopWorking('error'); if (current()) st.textContent = "Error: " + e.message; }
  finally {
    stopWorking();
    if (current()) _setSnapshotEditorWrite("world", editor);
  }
});

document.getElementById("world-reset").addEventListener("click", async () => {
  const editor = worldEditor, project = _activeProjectName;
  if (!editor || editor.write) return;
  const current = () => worldEditor === editor && project === _activeProjectName;
  if (!(await _confirmAction("Restore this level's original lighting, fog and grading? This deletes the project's saved level edits and discards the current draft.", 'Restore level?', 'Restore'))) return;
  if (!current() || editor.write) return;
  _setSnapshotEditorWrite("world", editor, "reset");
  const st = document.getElementById("world-status"); st.textContent = "Resetting…";
  const stopWorking = editorWorking('world-overlay', current);
  try {
    const res = await api("/api/world_reset", { project, method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_rel: editor.game_rel }) });
    if (!current()) return;
    if (!res.ok) { st.textContent = res.error || "reset failed"; return; }
    editor.edits = { lights: {}, fog: {}, grade: {}, visibility: {} };
    editor.baseline = _editSnapshot(editor.edits);
    editor.model = res;
    renderWorldEditor();
    st.textContent = "Reset to vanilla.";
    toast("Reset " + editor.name, "success");
    await renderGrid();
  } catch (e) { if (current()) st.textContent = "Error: " + e.message; }
  finally {
    stopWorking();
    if (current()) _setSnapshotEditorWrite("world", editor);
  }
});

// ── Text / StringTable editor ─────────────────────────────────────────────────
let textEditor = null;
let _textOpenRevision = 0;
let _textChangedOnly = false;

function _esc(s) { return String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"); }

async function openTextEditor(item) {
  if (textEditor?.write) return;
  const revision = ++_textOpenRevision, project = _activeProjectName;
  const current = () => revision === _textOpenRevision && project === _activeProjectName;
  textEditor = null;
  _setSnapshotEditorWrite("text", null);
  _textChangedOnly = false;
  window.AtelierRoster?.rememberEditor(item.game_rel,'text',_activeProjectName);
  const ov = document.getElementById("text-overlay");
  document.getElementById("text-title").textContent = item.name;
  document.getElementById("text-sub").textContent = item.game_rel || "";
  document.getElementById("text-status").textContent = "";
  document.getElementById("text-search").value = "";
  document.getElementById("text-changed-only")?.setAttribute("aria-pressed", "false");
  document.getElementById("text-body").innerHTML = '<div class="spinner" style="margin:48px auto"></div>';
  ov.classList.add("active");
  lucide.createIcons({ nodes: [ov] });
  const stopWorking = editorWorking('text-overlay', current, 'loading');
  let res;
  try { res = await api("/api/text_params?game_rel=" + encodeURIComponent(item.game_rel), {project}); }
  catch (e) { if (current()) document.getElementById("text-body").textContent = 'Error: ' + e.message; return; }
  finally { stopWorking(res?.ok ? 'success' : 'error'); }
  if (!current()) return;
  if (!res.ok) { document.getElementById("text-body").textContent = res.error || "Failed to read StringTable"; return; }
  textEditor = { game_rel: item.game_rel, name: item.name, entries: res.entries || [], edits: Object.assign({}, res.edits || {}) };
  textEditor.baseline = _editSnapshot(textEditor.edits);
  renderTextEditor("");
}

function renderTextEditor(filter) {
  const ed = textEditor.edits, f = (filter || "").toLowerCase();
  const rows = [];
  let changedTotal = 0;
  for (const e of textEditor.entries) {
    const cur = (e.key in ed) ? ed[e.key] : e.value;
    const changed = (e.key in ed) && ed[e.key] !== e.value;
    if (changed) changedTotal++;
    if (_textChangedOnly && !changed) continue;
    if (f && !(String(e.key).toLowerCase().includes(f) || String(cur == null ? "" : cur).toLowerCase().includes(f))) continue;
    rows.push('<div class="text-row' + (changed ? ' is-changed' : '') + '">' +
      '<div class="text-key" title="' + _esc(e.key) + '">' + (changed ? '<span class="text-changed">●</span> ' : '') + _esc(e.key) + '</div>' +
      '<input class="editor-field" data-tkey="' + _esc(e.key) + '" value="' + _esc(cur) + '" spellcheck="false"></div>');
  }
  const body = document.getElementById("text-body");
  body.innerHTML = '<div class="text-count">' + textEditor.entries.length +
    ' strings' + (changedTotal ? ' · ' + changedTotal + ' edited' : '') + ((f || _textChangedOnly) ? ' (' + rows.length + ' shown)' : '') + '</div>' +
    (rows.join("") || '<div class="mat-empty">' + (_textChangedOnly ? 'No edited strings yet.' : 'No matching strings.') + '</div>');
  body.querySelectorAll("[data-tkey]").forEach(el => el.addEventListener("input", () => {
    const k = el.dataset.tkey, orig = (textEditor.entries.find(x => String(x.key) === k) || {}).value;
    const isChanged = el.value !== (orig == null ? "" : String(orig));
    if (!isChanged) delete ed[k];
    else ed[k] = el.value;
    el.closest('.text-row')?.classList.toggle('is-changed', isChanged);
  }));
}

document.getElementById("text-search").addEventListener("input", (e) => { if (textEditor) renderTextEditor(e.target.value); });
document.getElementById("text-changed-only")?.addEventListener("click", (e) => {
  _textChangedOnly = !_textChangedOnly;
  e.currentTarget.setAttribute("aria-pressed", String(_textChangedOnly));
  if (textEditor) renderTextEditor(document.getElementById("text-search").value);
});

async function closeTextEditor(force = false) {
  const editor = textEditor;
  if (force !== true) {
    if (editor?.write) {
      document.getElementById("text-status").textContent = "Wait for the save or reset to finish before closing.";
      return false;
    }
    if (_textDirty() && !(await _discardUnsaved(true, "text edits"))) return false;
    if (textEditor !== editor || editor?.write) return false;
  }
  ++_textOpenRevision;
  document.getElementById("text-overlay").classList.remove("active");
  textEditor = null;
  return true;
}
document.getElementById("text-close").addEventListener("click", closeTextEditor);
document.getElementById("text-overlay").addEventListener("click", e => {
  if (e.target.id === "text-overlay") closeTextEditor();
});
document.getElementById("text-overlay").addEventListener("keydown", event => {
  if (event.defaultPrevented) return;
  const ov = document.getElementById("text-overlay");
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
    event.preventDefault(); event.stopPropagation(); document.getElementById("text-save").click();
  } else if (event.key === "Escape") {
    if (CSS.supports("selector(select:open)") && ov.querySelector("select:open")) return;
    event.preventDefault(); event.stopPropagation(); closeTextEditor();
  }
});

document.getElementById("text-save").addEventListener("click", async () => {
  if (!textEditor || textEditor.write) return;
  const editor = textEditor, project = _activeProjectName, submitted = _editSnapshot(editor.edits);
  const current = () => textEditor === editor && project === _activeProjectName;
  _setSnapshotEditorWrite("text", editor, "save");
  const stopWorking = editorWorking('text-overlay', current);
  const st = document.getElementById("text-status"); st.textContent = "Saving…";
  try {
    const res = await api("/api/text_save", { project, method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_rel: editor.game_rel, edits: JSON.parse(submitted) }) });
    if (!current()) return;
    if (!res.ok) { stopWorking('error'); st.textContent = res.error || "save failed"; return; }
    const newer = _editSnapshot(editor.edits) !== submitted;
    stopWorking(newer ? 'warning' : 'success');
    editor.baseline = submitted;
    const n = Object.keys(JSON.parse(submitted)).length;
    st.textContent = newer ? "Submitted edits saved; newer changes remain unsaved." : n ? (n + " string(s) edited — included at export.") : "No changes.";
    toast("Saved " + editor.name, "success");
    refreshSidebarEntry(editor.game_rel, editor.name, "");
    await renderGrid();
  } catch (e) { stopWorking('error'); if (current()) st.textContent = "Error: " + e.message; }
  finally {
    stopWorking();
    if (current()) _setSnapshotEditorWrite("text", editor);
  }
});

document.getElementById("text-reset").addEventListener("click", async () => {
  const editor = textEditor, project = _activeProjectName;
  if (!editor || editor.write) return;
  const current = () => textEditor === editor && project === _activeProjectName;
  if (!(await _confirmAction("Restore this string table's original text? This deletes the project's saved text edits and discards the current draft.", 'Restore text?', 'Restore'))) return;
  if (!current() || editor.write) return;
  _setSnapshotEditorWrite("text", editor, "reset");
  const st = document.getElementById("text-status"); st.textContent = "Resetting…";
  const stopWorking = editorWorking('text-overlay', current);
  try {
    const res = await api("/api/text_reset", { project, method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_rel: editor.game_rel }) });
    if (!current()) return;
    if (!res.ok) { st.textContent = res.error || "reset failed"; return; }
    editor.entries = res.entries || []; editor.edits = {}; editor.baseline = _editSnapshot(editor.edits);
    renderTextEditor(document.getElementById("text-search").value);
    st.textContent = "Reset to vanilla.";
    toast("Reset " + editor.name, "success");
    await renderGrid();
  } catch (e) { if (current()) st.textContent = "Error: " + e.message; }
  finally {
    stopWorking();
    if (current()) _setSnapshotEditorWrite("text", editor);
  }
});
