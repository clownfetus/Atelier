// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// First-run setup, content mounts, and native tool settings (extracted from app.js).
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
      statusRes = await api("/api/setup_status", {headers: {"X-Atelier-Setup": "launch"}});
      if (statusRes.error) failure = String(statusRes.error);
    } catch (e) { failure = e?.message || String(e); }
    if (revision !== _setupLoadingRevision) return false;
    if (failure) {
      _setSetupLoading(false, 'error', revision);
      overlay.classList.add("active");
      _setupPresent(setup => setup?.failed(failure));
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
    overlay.classList.add("active");
    _setupPresent(setup => setup?.found({ outcome: prefill.game ? 'success' : 'warning', prefill }));
    for (const [kind, fetchValue] of [['aes', _fetchAesKeyValue], ['usmap', _fetchUsmapPath]]) {
      const field = document.getElementById('setup-' + kind), initial = field.value;
      _setupPresent(setup => setup?.retrieval(kind, 'pending'));
      fetchValue().then(value => {
        if (_pathsMode || revision !== _setupLoadingRevision || !overlay.classList.contains('active')) return;
        // Manual entry owns the row even if the user cleared it back to its
        // initial value. Late discovery cannot replace an edit or a submitted path.
        if (window.AtelierSetup?.acceptsDiscovery(kind) === false) return;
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
  // The same controls move between first run and Settings. Only the visible
  // label should contribute to their accessible names.
  for (const id of ['setup-path', 'setup-usmap', 'setup-aes']) {
    const label = document.getElementById(id + '-settings-label');
    if (!label) continue;
    label.htmlFor = paths ? id : '';
    if (paths) document.getElementById(id).setAttribute('aria-labelledby', label.id);
    else document.getElementById(id).removeAttribute('aria-labelledby');
  }
  document.getElementById("setup-mods-row").style.display     = paths ? "" : "none";
  document.getElementById("setup-export-section").style.display = paths ? "" : "none";
  document.getElementById("setup-blender-row").style.display     = paths ? "" : "none";
  document.getElementById("setup-image-editor-row").style.display = paths ? "" : "none";
  document.getElementById("setup-mounts-row").style.display      = paths ? "" : "none";
  document.getElementById("setup-mounts-section").style.display  = paths ? "" : "none";
  document.getElementById("setup-agent-row").style.display       = paths ? "" : "none";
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
  const session = _pathsSession = {opener, onSave, touched:new Set(), saving:false};
  _setupEditingField = '';
  _validateAbort?.abort();
  clearTimeout(_validateTimer);
  _lockPathInputs(true);
  for (const id of _setupValidatedFields) {
    const input = document.getElementById(id);
    input.value = '';
    input.classList.remove('setup-valid', 'setup-invalid');
    input.removeAttribute('aria-invalid');
    input.removeAttribute('aria-errormessage');
  }
  const status = document.getElementById('setup-status');
  status.className = '';
  status.replaceChildren();
  document.getElementById('setup-cancel').textContent = 'Close';
  window.AtelierSettingsTabs?.setTabError('paths', false);
  window.AtelierSettingsTabs?.setTabError('export', false);
  window.AtelierSettingsTabs?.projectDefaults?.(window.atelierProject?.());
  _resetSaveBtn();
  document.getElementById('setup-save').disabled = true;
  _applySetupMode();
  const revision = _setSetupLoading(true);
  _setupDialog.querySelector('.setup-body').scrollTop = 0;
  _setupDialog.focus({preventScroll: true});
  let outcome = 'error', failure;
  try {
    const statusRes = await api("/api/setup_status");
    if (revision !== _setupLoadingRevision || !document.getElementById('setup-overlay').classList.contains('active')) return;
    if (statusRes.error) throw new Error(statusRes.error);
    outcome = statusRes.paks_prefill ? 'success' : 'warning';
    _modsFolderSet      = !!(statusRes.mods_prefill);
    _modsFolderPath     = statusRes.mods_prefill || "";
    document.getElementById("setup-path").value     = statusRes.paks_prefill  || "";
    document.getElementById("setup-aes").value      = statusRes.aes_prefill  || "";
    document.getElementById("setup-usmap").value    = statusRes.usmap_prefill || "";
    document.getElementById("setup-mods").value     = statusRes.mods_prefill || "";
    document.getElementById("setup-blender").value  = statusRes.blender_prefill || "";
    document.getElementById("setup-image-editor").value = statusRes.image_editor || "";
    _imageEditorName = statusRes.image_editor_name || "";
    _setupInitialPaths = _readSetupPathsSnapshot();
  } catch (error) { failure = error?.message || 'Could not read the settings.'; }
  _setSetupLoading(false, outcome, revision);
  if (revision !== _setupLoadingRevision || !_setupOverlay.classList.contains('active')) return;
  _lockPathInputs(!!failure);
  if (!field || document.activeElement === _setupDialog) {
    // A late status response cannot pull the reader away from a control they
    // reached while Settings was loading. An explicit deep link gets one cue.
    window.AtelierSettingsTabs?.revealField(field);
    const target = field && document.getElementById(field);
    if (target) {
      target.focus({preventScroll: true});
      if (!failure) window.AtelierNorthContinuity?.destination(target);
    }
  }
  loadContentMounts();      // fire-and-forget: informational, never blocks the panel
  loadToolStatus(true);     // likewise: a slow or offline channel must not hold the panel up
  window.AtelierBackups?.refresh();  // Settings > Backups reads its own status
  if (failure) {
    status.className = 'error';
    status.textContent = failure + ' Close and reopen Settings to retry.';
    return;
  }
  // Never replace an existing setting. An empty field can be filled while the
  // rest of Settings is usable; typing (even clearing it) takes precedence.
  for (const [id, discover] of [['setup-aes', _fetchAesKeyValue], ['setup-usmap', _fetchUsmapPath]]) {
    const input = document.getElementById(id);
    if (input.value) continue;
    discover().then(value => {
      if (!value || _pathsSession !== session || session.saving || session.touched.has(id) || input.value) return;
      input.value = value;
      validateSetup();
    });
  }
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
      `<div><b>${_esc(m.mount)}</b> — ${Number(m.assets || 0).toLocaleString()} assets</div>`).join("");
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
  _setPathSubmission(false);
  _pathsSession = null;
  _setupEditingField = '';
  clearTimeout(_validateTimer);
  _validateAbort?.abort();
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
let _validateTimer = 0;
let _validateAbort = null;
let _setupEditingField = '';
const _setupValidatedFields = ['setup-path', 'setup-usmap', 'setup-aes', 'setup-mods', 'setup-blender', 'setup-image-editor'];

function scheduleValidateSetup(event) {
  const field = event.currentTarget;
  if (_pathsMode && (!_setupInitialPaths || _pathsSession?.saving)) return;
  _setupEditingField = field.id;
  _pathsSession?.touched.add(field.id);
  ++_validateGen;
  _validateAbort?.abort();
  field.classList.remove('setup-valid', 'setup-invalid');
  field.removeAttribute('aria-invalid');
  field.removeAttribute('aria-errormessage');
  document.getElementById('setup-save').disabled = true;
  const status = document.getElementById('setup-status');
  status.className = '';
  status.replaceChildren();
  if (_pathsMode) {
    status.textContent = 'Checking changes…';
    document.getElementById('setup-cancel').textContent = 'Cancel';
  }
  _setupPresent(setup => setup?.typing(field.id));
  clearTimeout(_validateTimer);
  _validateTimer = setTimeout(() => { _validateTimer = 0; validateSetup(); }, 200);
}
async function validateSetup() {
  if (_pathsMode && (!_setupInitialPaths || _pathsSession?.saving)) return;
  clearTimeout(_validateTimer);
  _validateTimer = 0;
  _validateAbort?.abort();
  const controller = typeof AbortController === 'function' ? new AbortController() : null;
  _validateAbort = controller;
  const gen     = ++_validateGen;
  const revision = _setupLoadingRevision;
  const path    = document.getElementById("setup-path").value.trim();
  const usmap   = document.getElementById("setup-usmap").value.trim();
  const key     = document.getElementById("setup-aes").value.trim();
  const el      = document.getElementById("setup-status");
  const saveBtn = document.getElementById("setup-save");
  if (_pathsMode) saveBtn.disabled = true;
  const mods    = _pathsMode ? document.getElementById("setup-mods").value.trim() : "";
  const blender = _pathsMode ? document.getElementById("setup-blender").value.trim() : "";
  const editor  = _pathsMode ? document.getElementById("setup-image-editor").value.trim() : "";

  const fetchJson = async url => {
    try {
      const r = await projectFetch(url, controller ? { signal: controller.signal } : {});
      return await r.json();
    } catch (_) {
      return null;
    }
  };

  const [pakData, usmapData, modsData, blenderData, editorData] = await Promise.all([
    path ? fetchJson(`/api/validate_paks?path=${encodeURIComponent(path)}`) : Promise.resolve(null),
    usmap ? fetchJson(`/api/validate_usmap?path=${encodeURIComponent(usmap)}`) : Promise.resolve(null),
    mods ? fetchJson(`/api/validate_mods_folder?path=${encodeURIComponent(mods)}`) : Promise.resolve(null),
    blender ? fetchJson(`/api/validate_blender?path=${encodeURIComponent(blender)}`) : Promise.resolve(null),
    editor ? fetchJson(`/api/validate_image_editor?path=${encodeURIComponent(editor)}`) : Promise.resolve(null),
  ]);

  if (gen !== _validateGen || revision !== _setupLoadingRevision || _setupOverlay.dataset.setupPhase === 'saving') return;

  let pakStatus = "", pakMsg = "";
  if (pakData) {
    pakStatus = pakData.status || "";
    if (pakData.status === "wrong_folder") pakMsg = "MarvelRivals folder not found";
    else if (pakData.status === "missing")  pakMsg = "Path doesn't exist";
  }
  const usmapStatus = usmapData?.status || "";
  const modsStatus = modsData?.status || "";
  const blenderStatus = blenderData?.status || "";
  const editorStatus = editorData?.status || "";

  let keyStatus = "";
  if (key) {
    keyStatus = /^0x[0-9A-Fa-f]{60,68}$/.test(key) ? "ok" : "invalid";
  }

  const pakOk    = pakStatus === "ok";
  const usmapOk  = usmapStatus === "ok";
  const keyOk    = keyStatus === "ok";
  // A successful check can mark a completed value ready without interrupting it.
  // Errors for the field being edited are shown only after the person commits it.
  const editing = id => _setupEditingField === id;
  const pakBad   = !editing('setup-path') && (pakStatus === "wrong_folder" || pakStatus === "missing");
  const usmapBad = !editing('setup-usmap') && (usmapStatus === "invalid" || usmapStatus === "missing");
  const keyBad   = !editing('setup-aes') && keyStatus === "invalid";
  const keyMissing = !editing('setup-aes') && pakOk && usmapOk && !key;
  const modsOk   = modsStatus === "ok";
  const modsBad  = !editing('setup-mods') && (modsStatus === "invalid" || modsStatus === "missing");
  const blenderOk  = blenderStatus === "ok";
  const blenderBad = !editing('setup-blender') && (blenderStatus === "invalid" || blenderStatus === "missing");
  const editorBad  = !editing('setup-image-editor') && (editorStatus === "invalid" || editorStatus === "missing");
  const editedValueChecked = !_setupEditingField || ({
    'setup-path': pakOk, 'setup-usmap': usmapOk, 'setup-aes': keyOk,
    'setup-mods': !mods || modsOk, 'setup-blender': !blender || blenderOk,
    'setup-image-editor': !editor || editorStatus === 'ok',
  })[_setupEditingField];
  const pathsDirty = _pathsMode && _setupPathsDirty();
  if (_pathsMode) {
    const cancelBtn = document.getElementById("setup-cancel");
    if (cancelBtn) cancelBtn.textContent = pathsDirty ? "Cancel" : "Close";
  }
  window.AtelierSettingsTabs?.setTabError('paths', pakBad || usmapBad || keyBad || keyMissing || blenderBad || editorBad);
  window.AtelierSettingsTabs?.setTabError('export', modsBad);

  const optionalValid = (!mods || modsOk) && (!blender || blenderOk) && (!editor || editorStatus === 'ok');
  if (pakOk && usmapOk && keyOk && optionalValid && editedValueChecked) {
    el.className = "ok";
    const okMsg = !_pathsMode ? "All valid"
      : pathsDirty ? "All valid · Unsaved path changes"
      : "Paths checked · No pending changes";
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
      el.textContent = modsStatus === 'missing' ? 'Choose an existing parent for the mods folder.' : 'Mods folder path is not a folder';
    } else if (blenderBad || editorBad) {
      el.className = 'error';
      el.textContent = blenderBad ? 'Choose a valid Blender application or clear its path.'
        : 'Choose an image editor application or clear its path.';
    } else if (keyMissing) {
      el.className = "error";
      el.innerHTML = '<i data-lucide="x-circle" size="13"></i> Key missing';
    } else if (_pathsMode && !_setupEditingField && (!path || !usmap)) {
      el.className = 'error';
      el.textContent = !path ? 'Choose your game folder in Paths & keys.' : 'Choose a USMAP file in Paths & keys.';
    } else if (_pathsMode && !_setupEditingField) {
      el.className = 'error';
      el.textContent = 'Could not check these paths. Check the connection and try again.';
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
  aesEl.classList.toggle("setup-invalid", keyBad || keyMissing);
  if (_pathsMode) {
    const modsEl = document.getElementById("setup-mods");
    modsEl.classList.toggle("setup-valid",   modsOk);
    modsEl.classList.toggle("setup-invalid", modsBad);
    const blenderEl = document.getElementById("setup-blender");
    blenderEl.classList.toggle("setup-valid",   blenderOk);
    blenderEl.classList.toggle("setup-invalid", blenderBad);
    const editorEl = document.getElementById("setup-image-editor");
    editorEl.classList.toggle("setup-valid",   editorStatus === "ok");
    editorEl.classList.toggle("setup-invalid", editorBad);
    for (const field of [pathEl, usmapEl, aesEl, modsEl, blenderEl, editorEl]) {
      const invalid = field.classList.contains('setup-invalid');
      field.setAttribute('aria-invalid', String(invalid));
      if (invalid) field.setAttribute('aria-errormessage', 'setup-status');
      else field.removeAttribute('aria-errormessage');
    }
  }
  _setupPresent(setup => setup?.validation({pakOk, usmapOk, keyOk, pakBad, usmapBad, keyBad, editingField: _setupEditingField}));
}

for (const id of _setupValidatedFields) {
  const field = document.getElementById(id);
  field.addEventListener('input', scheduleValidateSetup);
  const commit = () => {
    if (_setupEditingField !== id) return;
    _setupEditingField = '';
    if (_setupOverlay.classList.contains('active') && !field.classList.contains('setup-valid')) validateSetup();
  };
  field.addEventListener('blur', commit);
  field.addEventListener('keydown', event => {
    if (event.key !== 'Enter' || event.isComposing || _setupEditingField !== id) return;
    event.preventDefault();
    commit();
  });
}
// Native pickers and the clipboard can return after Escape. Do not populate a
// different visit, overwrite typing, or change a submitted value.
function _pickSetupField(buttonId, inputId, choose) {
  const button = document.getElementById(buttonId);
  const input = document.getElementById(inputId);
  button.addEventListener('click', async () => {
    const revision = _setupLoadingRevision;
    const initial = input.value;
    button.disabled = true;
    try {
      const value = await choose(initial.trim());
      if (revision !== _setupLoadingRevision || !_setupOverlay.classList.contains('active') ||
          !value || input.readOnly || input.value !== initial) return;
      _pathsSession?.touched.add(inputId);
      input.value = value;
      _setupEditingField = '';
      validateSetup();
    } catch (_) { /* Manual entry remains available if the picker is unavailable. */ }
    finally {
      if (revision === _setupLoadingRevision) button.disabled = input.readOnly;
    }
  });
}

const _pickSetupPath = (route, options = {}) => async initial => {
  const result = await api(route, {
    method:'POST', headers:{'Content-Type':'application/json'},
    body:JSON.stringify({initial, ...options}),
  });
  return result.ok && result.path;
};
_pickSetupField('setup-paste-key','setup-aes', async () => (await navigator.clipboard.readText()).trim());
_pickSetupField('setup-browse','setup-path', _pickSetupPath('/api/pick_folder'));
_pickSetupField('setup-usmap-browse','setup-usmap', _pickSetupPath('/api/pick_usmap_file'));
_pickSetupField('setup-mods-browse','setup-mods', _pickSetupPath('/api/pick_folder', {
  raw:true, desc:'Select your mods folder (e.g. …/Paks/~mods):',
}));
_pickSetupField('setup-blender-browse','setup-blender', _pickSetupPath('/api/pick_blender_file'));
_pickSetupField('setup-image-editor-browse','setup-image-editor', _pickSetupPath('/api/pick_image_editor'));


function _resetSaveBtn() {
  if (_pathsSession?.saving) {
    _setPathSubmission(false);
    document.getElementById('setup-cancel').textContent = _setupPathsDirty() ? 'Cancel' : 'Close';
    const status = document.getElementById('setup-status');
    status.className = 'error';
    status.textContent = 'Changes not saved. Check your paths and try again.';
  }
  const btn = document.getElementById("setup-save");
  const label = _pathsMode ? "Save" : "Open Atelier";
  btn.disabled = false;
  btn.innerHTML = `<i data-lucide="check" size="14"></i> <span id="setup-save-label">${label}</span>`;
  lucide.createIcons({ nodes: [btn] });
}

function _lockPathInputs(locked) {
  for (const id of _setupValidatedFields) {
    const input = document.getElementById(id);
    input.readOnly = locked;
    const browse = input.closest('.setup-row')?.querySelector('button');
    if (browse) browse.disabled = locked;
  }
}
function _setPathSubmission(saving) {
  if (!_pathsSession) return;
  _pathsSession.saving = saving;
  _lockPathInputs(saving);
  if (saving) {
    ++_validateGen;
    _validateAbort?.abort();
    clearTimeout(_validateTimer);
    document.getElementById('setup-cancel').textContent = 'Close';
    const status = document.getElementById('setup-status');
    status.className = '';
    status.textContent = 'Saving paths…';
  }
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
    if (!_setupInitialPaths || pathsSession?.saving) return;
    // The background updater has already pinned the next mapping. setup_status
    // still reports the active one. Omit it rather than undoing that update.
    const pending = document.getElementById('settings-usmap-restart');
    if (pending && !pending.hidden) {
      if (usmapPath === _setupInitialPaths.usmap) delete payload.usmap_path;
      else pathsSession.replacingMapping = pending.textContent;
    }
    _setPathSubmission(true);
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
  if (!wasPaths) _setupPresent(setup => setup?.submitting(true));
  const saveFailed = message => {
    stopWorking('error');
    if (revision !== _setupLoadingRevision) return;
    _resetSaveBtn();
    if (!wasPaths && _setupOverlay.classList.contains('active')) {
      _setupPresent(setup => setup?.submitting(false, message || 'Could not save setup. Try again.'));
    } else toast(message || 'Could not save settings.', 'warning');
  };
  try {
    const res = await api("/api/save_paks", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (res.ok) {
      const wasModsSet = _modsFolderSet;
      if (wasPaths && pathsSession.replacingMapping && revision === _setupLoadingRevision) {
        const pending = document.getElementById('settings-usmap-restart');
        if (pending?.textContent === pathsSession.replacingMapping) {
          pending.hidden = true;
          document.getElementById('usmap-update-banner').hidden = true;
        }
      }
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
      if (current && !wasPaths) {
        _setupOverlay.classList.remove('active');
        _setupPresent(setup => setup?.submitting(false));
      }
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
        void checkPrereqs();
        await renderGrid();
        await loadSidebar();
        updateInstallBtn();
      }
      window.AtelierChangelog?.ready();
    } else {
      saveFailed(res.error);
    }
  } catch (e) {
    saveFailed(e.message);
  } finally { stopWorking(); }
});

