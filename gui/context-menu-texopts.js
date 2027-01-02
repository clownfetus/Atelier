// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Context menu and per-asset texture export options (extracted from app.js).
// ── context menu ──────────────────────────────────────────────────────────────
let _ctxFileTarget = null;
let _ctxOpener = null;
let _ctxOrigin = null;
const _ctxMenu      = document.getElementById("ctx-menu");
const _ctxFileInput = document.getElementById("ctx-file-input");

// Keep the actions flat for other callers. Only Library and Mod tray actions
// have sections. The app, project and model menus retain their own order.
function _ctxAssetActions(items, origin) {
  if (!items.some(item => item.section)) return items;
  const primary = [], info = [], paths = [], more = [];
  for (const item of items) {
    if (item.section === 'paths') paths.push(item);
    else if (item.section === 'info') info.push(item);
    else if (item.section === 'retry' && origin?.querySelector('.thumbnail-fallback-label')) primary.push(item);
    else if (item.section === 'more' || item.section === 'retry') more.push(item);
    else primary.push(item);
  }
  if (paths.length > 1) info.push({label:'Copy path', icon:'copy', children:paths});
  else info.push(...paths);
  if (info.length) {
    if (primary.length) primary.push('sep');
    primary.push(...info);
  }
  if (more.length) {
    if (primary.length) primary.push('sep');
    primary.push({label:'More actions', icon:'menu', children:more});
  }
  return primary;
}

function _ctxRender(items, navigate) {
  _ctxMenu.replaceChildren();
  for (const item of items) {
    if (item === "sep") {
      const divider = document.createElement("div");
      divider.className = "ctx-sep";
      _ctxMenu.appendChild(divider);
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
    el.innerHTML = `<i data-lucide="${_esc(item.icon)}" size="14"></i><span>${_esc(item.label)}</span>`
      + (item.shortcut ? `<span class="ctx-shortcut">${_esc(item.shortcut)}</span>` : "");
    if (item.children) {
      el.dataset.branch = item.label;
      el.setAttribute('aria-keyshortcuts', 'ArrowRight');
      el.insertAdjacentHTML('beforeend', '<i data-lucide="chevron-right" size="14" aria-hidden="true"></i>');
    }
    if (item.back) {
      el.dataset.back = '';
      el.setAttribute('aria-label', 'Back to actions from ' + item.label);
      el.setAttribute('aria-keyshortcuts', 'ArrowLeft');
    }
    el.addEventListener("click", ev => {
      ev.stopPropagation();
      if (item.children || item.back) { navigate(item); return; }
      _ctxHide();
      item.action();
    });
    _ctxMenu.appendChild(el);
  }
  lucide.createIcons({ nodes: [_ctxMenu] });
}

function _ctxShow(e, items) {
  e.preventDefault();
  e.stopPropagation();
  if (!items.length) return;
  _ctxMenu.classList.toggle('over-viewport', !!e.currentTarget?.closest?.('#viewport-overlay.overlay'));
  // Keep the previous pose until menu() retargets it below.
  if (_ctxMenu.dataset.folding) { delete _ctxMenu.dataset.folding; _ctxMenu.inert = false; }
  _ctxOpener = document.activeElement;
  _ctxOrigin = e.currentTarget?.closest?.('.card') || null;
  const actions = _ctxAssetActions(items, _ctxOrigin);
  const anchor = !e.clientX && !e.clientY ? e.currentTarget?.getBoundingClientRect() : null;
  const x = anchor ? anchor.left : e.clientX;
  const y = anchor ? anchor.bottom : e.clientY;
  const inset = 4;
  const clamp = (position, size, limit) => Math.max(inset, Math.min(position, limit - size - inset));
  const place = (position, size, limit) =>
    clamp(position + size + inset > limit ? position - size : position, size, limit);
  // Switch lists in place, including when there is no room beside the menu.
  // Keep the original opener, and restore the exact parent on Back.
  function navigate(item) {
    const rows = item.back ? actions : [{icon:'arrow-left', label:item.label, back:true}, 'sep', ...item.children];
    _ctxRender(rows, navigate);
    _ctxMenu.style.left = clamp(left, _ctxMenu.offsetWidth, innerWidth) + 'px';
    _ctxMenu.style.top = clamp(top, _ctxMenu.offsetHeight, innerHeight) + 'px';
    _ctxMenu.scrollTop = 0;
    const focus = item.back
      ? [..._ctxMenu.querySelectorAll('[data-branch]')].find(button => button.dataset.branch === item.label)
      : _ctxMenu.querySelector('button:not([data-back])');
    focus?.focus();
  }
  _ctxRender(actions, navigate);
  _ctxMenu.classList.add("active");
  const left = place(x, _ctxMenu.offsetWidth, innerWidth);
  const top = place(y, _ctxMenu.offsetHeight, innerHeight);
  _ctxMenu.style.left = left + 'px';
  _ctxMenu.style.top = top + 'px';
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
  AtelierMotion.fold(_ctxMenu, _ctxMenu.dataset.unfoldEdge || "top", hide, AtelierMotion.exitMs);
}

_ctxMenu.addEventListener("keydown", e => {
  const buttons = [..._ctxMenu.querySelectorAll("button")];
  const index = buttons.indexOf(document.activeElement);
  const back = _ctxMenu.querySelector('[data-back]');
  if (['ArrowUp','ArrowDown','ArrowLeft','ArrowRight','Home','End','Escape'].includes(e.key)) {
    e.preventDefault();
    e.stopPropagation();
  }
  if (back && (e.key === 'ArrowLeft' || e.key === 'Escape')) {
    back.click();
  } else if (e.key === 'ArrowRight' && buttons[index]?.hasAttribute('data-branch')) {
    buttons[index].click();
  } else if (e.key === "Escape" || e.key === "Tab") {
    _ctxHide();
  } else if (["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key)) {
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
  const {gameRel, project, nameplateRole, origin} = _ctxFileTarget;
  _ctxFileTarget = null;
  if (await AtelierIntake.confirmTexture(file, gameRel, project, {nameplateRole}))
    await replaceTextureFromFile(file, gameRel, project, origin);
});

const _isImageFile = file => file.size > 0 && (/^image\//i.test(file.type) ||
  /\.(png|jpe?g|tga|bmp|dds|hdr|exr|webp|tiff?|gif|ico)$/i.test(file.name || ''));

function _textureReplacementReceipt(origin, gameRel, project) {
  const motion = window.AtelierAssetHandoff;
  if (!origin || !motion?.enabled() || !projectAssetsReady(project)) return null;
  const grid = document.getElementById('grid-area'), tray = document.getElementById('sidebar-list');
  const source = origin.querySelector('.card-thumb');
  const selector = '.sb-item[data-file-type="texture"][data-game-rel="' + CSS.escape(gameRel) + '"]';
  const match = () => tray.querySelectorAll(selector);
  const rows = match();
  const target = rows.length === 1 && rows[0].querySelector('.sb-thumb');
  const point = (node, clip) => {
    const pt = motion.visiblePoint(node, {clip:[clip]});
    return pt && node.contains(document.elementFromPoint(pt.x, pt.y)) ? pt : null;
  };
  const current = () => {
    if (!projectAssetsReady(project) || document.body.dataset.page !== 'library' || !grid.contains(origin) ||
        origin._libraryCard?.game_rel !== gameRel || origin._libraryCard.file_type !== 'texture' ||
        !origin._libraryCard.imported || !rows[0]?.contains(target)) return false;
    const now = match();
    return now.length === 1 && now[0] === rows[0];
  };
  if (!target || !current()) return null;
  const image = source.querySelector('img');
  const sample = motion.samplePixels(image);
  const sourcePoint = point(source, grid), from = sample?.from, to = point(target, tray);
  if (!sourcePoint || !from || !to || Math.hypot(to.x - from.x, to.y - from.y) < 12) return null;
  const intent = new AbortController();
  const stop = () => intent.abort();
  for (const name of ['pointerdown','keydown','wheel','scroll','resize','pagehide','atelier:preferences'])
    window.addEventListener(name, stop, {capture:true, passive:true, signal:intent.signal});
  document.addEventListener('visibilitychange', stop, {signal:intent.signal});
  const held = (a, b) => a && Math.hypot(a.x - b.x, a.y - b.y) <= 2;
  const valid = () => current() && held(point(source, grid), sourcePoint) && held(point(target, tray), to);
  return {
    finish(result) {
      const interrupted = intent.signal.aborted;
      stop();
      if (interrupted || result.game_rel !== gameRel || result.token !== rows[0].dataset.token ||
          !valid() || document.querySelector('[data-asset-flight]')) return false;
      return !!motion.fly({
        piece:'texture', from, to, valid, sample, sourceArt:image,
        stateValid: current,
        observe: [grid, tray, origin, target].filter(Boolean),
        destination:gameRel, targetEl:rows[0],
      });
    },
    dispose: stop,
  };
}

async function replaceTextureFromFile(file,game_rel,project=_activeProjectName,origin=null) {
  if(!file||!game_rel)return;
  if(!_isImageFile(file)){toast('Drop an image file to replace this texture.','warning');return;}
  let receipt;
  try { receipt = _textureReplacementReceipt(origin, game_rel, project); }
  catch (_) { /* The optional visual cue cannot block a replacement. */ }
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
      let flew = false;
      try { flew = receipt?.finish(data) || false; } catch (_) { /* Keep the normal thumbnail cue. */ }
      refreshEditedTexture(game_rel, data.token, !flew);
    } else {
      suppressedImportGameRels.delete(_assetOperationKey(game_rel, project));
      t.resolve(`Replace failed: ${data.error}`, "error");
    }
  } catch (err) {
    suppressedImportGameRels.delete(_assetOperationKey(game_rel, project));
    t.resolve(`Error: ${err.message}`, "error");
  } finally { receipt?.dispose(); }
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
  return {icon:'image', label:editor ? `Open in ${editor}` : 'Open in default image app', action:async () => {
    const project = _activeProjectName, gameRel = item.game_rel;
    const name = item.name || item.label || gameRel.split('/').pop();
    if (!(await window.AtelierCostumeTextures.confirmImpact(gameRel, project))) return;
    if (!(await prepareTextureForOpen(item, project))) return;
    try {
      const result = await api("/api/open_with", {project, method:"POST", body:JSON.stringify({game_rel:gameRel})});
      if (!result.ok) throw Error(result.error || (editor ? 'Check the image editor in Settings.' : 'Check your system’s default image app.'));
      if (project === _activeProjectName) window.AtelierRoster?.rememberEditor(gameRel, 'texture', project);
    } catch (error) {
      if (project === _activeProjectName) toast(`${name} could not be opened. ${error.message}`, 'error');
    }
  }};
}

// Assembly uses the established editor/import/replacement operations. These
// adapters add navigation context only; asset publication stays with each editor.
window.AtelierAssetEditors = Object.freeze({
  projectAssets:()=>Object.values(sidebarData),
  projectAssetsReady,
  revealLibraryAsset,
  showOnModelAction(item) {
    if (!window.AtelierViewport?.canShowOnModel?.(item)) return null;
    return {icon:'box', label:'Show on model', action:() => window.AtelierViewport?.showLibraryAsset?.(item, libraryAssetVisit(item))};
  },
  async material(item, slot) {
    await openMaterialEditor(item);
    if (!slot || matEditor?.game_rel !== item.game_rel) return;
    const index = _matTextureSlots(matEditor).indexOf(slot);
    const row = document.getElementById('mattex'+index);
    if (!row) return;
    window.AtelierMaterialNavigation.reveal(row);
    row.scrollIntoView({block:'center'});
    row.querySelector('button:enabled')?.focus({preventScroll:true});
  },
  texture(gameRel) {
    return editAsset({game_rel:gameRel, name:gameRel.split('/').pop(), file_type:'texture', skin_id:skinIdFromPath(gameRel)});
  },
  textureMenu(event, gameRel) {
    const imported = Object.values(sidebarData).some(item=>item.game_rel.toLowerCase() === gameRel.toLowerCase());
    const item = {game_rel:gameRel, file_type:'texture', imported};
    _ctxShow(event, [textureEditorMenuItem(item), explorerMenuItem(item)]);
  },
  replaceTexture(gameRel, nameplateRole, makePrivate) {
    const record = Object.values(sidebarData).find(item=>item.game_rel.toLowerCase() === gameRel.toLowerCase());
    if (!record) { toast('Edit this texture to add it to the project before replacing it.','info'); return; }
    const project = _activeProjectName, input = document.createElement('input');
    input.type='file'; input.accept='.png,.jpg,.jpeg,.tga,.bmp,.dds,.hdr,.exr,.webp,.tif,.tiff';
    input.addEventListener('change',async()=>{
      const file = input.files[0];
      if (!file || project !== _activeProjectName) return;
      if (await AtelierIntake.confirmTexture(file, gameRel, project, {nameplateRole: nameplateRole || record.nameplate_role, makePrivate}))
        await replaceTextureFromFile(file, gameRel, project);
    },{once:true});
    input.click();
  },
});

// File bytes, never native file paths: WebView2 exposes ordinary File objects. Like Replace with
// Image, a drop only replaces an edited texture; it overwrites that edit in place, and a stray drop
// is easy to make, so it asks first.
const _textureDropGrid = document.getElementById('grid-area');
let _textureDropTarget = null;
function _setTextureDropTarget(next = null) {
  if (next === _textureDropTarget) return;
  _textureDropTarget?.classList.remove('texture-drop-target');
  _textureDropTarget = next;
  next?.classList.add('texture-drop-target');
}
function _textureDragKind(transfer) {
  const file = transfer.files[0];
  if (file) return _isImageFile(file) ? 'image' : 'reject';
  // During an external drag, protected File bytes/names may not be available.
  // Keep the drop path for untyped files, but only advertise known images.
  const item = [...transfer.items].find(entry => entry.kind === 'file');
  const type = item?.type || '';
  if (/^image\/(?:x-|vnd\.)?(?:png|jpeg|tga|targa|bmp|ms-bmp|dds|radiance|hdr|exr|webp|tiff|gif|icon|ico|microsoft.icon)$/i.test(type) ||
      /^application\/(?:x-)?(?:tga|dds|exr|hdr)$/i.test(type)) return 'image';
  return /^(?:text|audio|video)\/|^image\/svg\+xml$|^application\/(?:pdf|zip)$/i.test(type) ? 'reject' : 'unknown';
}
for (const name of ['dragenter','dragover','dragleave','drop']) _textureDropGrid.addEventListener(name, async event => {
  const target = event.target.closest('.card'), item = target?._libraryCard;
  const transfer = event.dataTransfer;
  if (name === 'dragleave') {
    if (!_textureDropTarget?.contains(event.relatedTarget)) _setTextureDropTarget();
    return;
  }
  if (name === 'drop') _setTextureDropTarget();
  if (item?.file_type !== 'texture' || !transfer?.types.includes('Files')) {
    _setTextureDropTarget();
    return;
  }
  event.preventDefault();
  if (name !== 'drop') {
    const kind = _textureDragKind(transfer);
    transfer.dropEffect = item.imported && item.game_rel && kind !== 'reject' ? 'copy' : 'none';
    _setTextureDropTarget(item.imported && item.game_rel && kind === 'image' ? target : null);
    return;
  }
  const file = transfer.files[0];  // Read before awaiting: the drop's data expires with the event.
  if (!file || !item.game_rel) return;
  const project = _activeProjectName;
  if (!item.imported) {
    const valid = _isImageFile(file);
    const notice = toast('Edit this texture first, then drop an image to replace it.', 'info', valid ? 8000 : 4500);
    if (!valid) return;
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'btn toast-undo';
    btn.textContent = 'Edit & replace';
    btn.addEventListener('click', async ev => {
      ev.stopPropagation();
      notice.remove();
      if (!(await AtelierIntake.confirmTexture(file, item.game_rel, project, {adding:true, nameplateRole:item.nameplateRole}))) return;
      const added = await editAsset({game_rel:item.game_rel,name:item.name||item.label||item.game_rel.split('/').pop(),file_type:'texture',skin_id:item.skin_id||skinIdFromPath(item.game_rel)});
      if (added && project === _activeProjectName) await replaceTextureFromFile(file, item.game_rel, project);
    });
    notice.append(btn);
    return;
  }
  if (!_isImageFile(file)) { toast('Drop an image file to replace this texture.', 'warning'); return; }
  if (await AtelierIntake.confirmTexture(file, item.game_rel, project, {nameplateRole:item.nameplateRole}))
    await replaceTextureFromFile(file, item.game_rel, project, target);
});
window.addEventListener('dragend', () => _setTextureDropTarget());
window.addEventListener('blur', () => _setTextureDropTarget());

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

function libraryObjectPath(assetPath) {
  const match = /^(Marvel|Engine)(?:\/Plugins\/(?:[^/]+\/)*?([^/]+))?\/Content\/(.+)\.uasset$/i.exec(assetPath);
  if (!match) return '';
  const [, owner, plugin, packagePath] = match;
  const root = plugin || (owner.toLowerCase() === 'marvel' ? 'Game' : 'Engine');
  const assetName = packagePath.split('/').pop();
  return `/${root}/${packagePath}.${assetName}`;
}

async function copyLibraryPath(path, label = 'Asset path') {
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
      toast(`Could not copy the ${label.toLowerCase()}.`, 'warning');
      return false;
    }
  }
  toast(`${label} copied.`, 'success');
  return true;
}

function findLibraryItem(item) {
  const project = _activeProjectName;
  return {icon:'compass', label:'Find in Atelier', action:async () => {
    if (project !== _activeProjectName) return;
    if (document.body.dataset.page === 'workspace' && await window.AtelierWorkspace.library() === false) return;
    const outcome = await revealLibraryAsset({gameRel:item.game_rel, fileType:item.file_type}, project);
    if (outcome === 'unavailable') toast('This asset could not be found in the current Library.', 'warning');
  }};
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
  if (card.asset_path) {
    items.push({icon: 'copy', section:'paths', label: 'Copy asset path', action: () => copyLibraryPath(card.asset_path)});
    const objectPath = libraryObjectPath(card.asset_path);
    if (objectPath) items.push({
      icon: 'copy', section:'paths', label: 'Copy object path', action: () => copyLibraryPath(objectPath, 'Object path'),
    });
  }
  if (card.nameplateRole === 'static_fallback' && card.hasAnimatedAtlas)
    items.push({icon:'compass', label:'Find animated texture', action:() => findAnimatedNameplateTexture(card.game_rel)});
  const showOnModel = window.AtelierAssetEditors?.showOnModelAction?.(card);
  if (showOnModel) items.push(showOnModel);
  if (card.readOnly) return items;
  if (card.file_type === 'texture' && card.game_rel) {
    items.push(textureEditorMenuItem(card));
    items.push({...explorerMenuItem(card), section:'info'});
    items.push({icon:'refresh-cw', section:'retry', label:'Retry preview', action:() => buildGrid(allItems.map(_makeCard), true)});
  }
  if (card.game_rel && ['texture', 'material', 'mesh', 'vfx'].includes(card.file_type)) {
    items.push({icon: 'compass', section:'info', label: 'Where is this used…', action: () => window.AtelierAssetRefs?.openUsage(card.game_rel, document.activeElement)});
  }
  if (isColourId(card)) items.push({ icon: "layers", label: "Open linked material", action: () => handleAssetClick(card) });
  if (!card.imported) {
    if (card.file_type !== 'mesh' && !isColourId(card)) items.push({ icon: "download", label: "Edit this asset", action: () => handleAssetClick({ imported: card.imported, token: card.token, file_type: card.file_type, name: card.label, rel_path: card.rel_path, game_rel: card.game_rel }) });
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
  if (card.game_rel && card.file_type !== 'texture') items.push({...explorerMenuItem(card), section:'info'});
  if (card.game_rel) items.push({...findLibraryItem(card), section:'more'});
  if (card.imported && card.file_type === "texture" && card.game_rel) {
    items.push({icon:'image-plus', label:'Replace with Image', action:() => {
      _ctxFileTarget = {gameRel:card.game_rel, project:_activeProjectName, nameplateRole:card.nameplateRole, origin:_ctxOrigin || _ctxOpener?.closest('.card')};
      _ctxFileInput.click();
    }});
    if (window.AtelierSMapsUI?.eligible(card)) items.push({
      icon: 'palette', section:'more', label: 'Process matching project S map…', action: () => processSMaps(card.game_rel),
    });
  }
  if (card.imported && card.token) {
    items.push({ icon:'rotate-ccw', section:'more', label:'Revert to original', action:()=>revertImported(card) });
    items.push({ icon: "trash-2", section:'more', label: "Delete edits", danger: true, action: () => clearImported(card.token) });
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
  if (item.game_rel) items.push({...explorerMenuItem({...item, imported:true}), section:'info'});
  if (item.game_rel) items.push({...findLibraryItem(item), section:'info'});
  if (item.file_type === "texture" && item.game_rel) {
    items.push(textureEditorMenuItem({...item, imported:true}));
    items.push({ icon: "image-plus", label: "Replace with Image", action: () => { _ctxFileTarget = {gameRel: item.game_rel, project: _activeProjectName, nameplateRole: item.nameplate_role}; _ctxFileInput.click(); } });
    if (window.AtelierSMapsUI?.eligible(item)) items.push({
      icon: 'palette', section:'more', label: 'Process matching project S map…', action: () => processSMaps(item.game_rel),
    });
    items.push({ icon: "sliders-horizontal", section:'more', label: "Export options…", action: () => openTexOpts(item) });
  }
  items.push({ icon:'rotate-ccw', section:'more', label:'Revert to original', action:()=>revertImported(item) });
  items.push({ section:'more', icon: _sbMarked.has(item.token) ? "square-check" : "square",
               label: _sbMarked.has(item.token) ? "Unmark" : "Mark for bulk delete",
               action: () => _sbMarkClick(item, {}) });
  if (_sbMarked.size)
    items.push({ icon: "trash-2", section:'more', label: `Delete ${_sbMarked.size} marked`, danger: true, action: () => sbDeleteMarked() });
  items.push({ icon: "trash-2", section:'more', label: "Delete edits", danger: true, action: () => clearImported(item.token) });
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
  const label = _esc(on.map(k => k === "lod_group" ? String(o.lod_group).replace("TEXTUREGROUP_", "")
    : k === "no_mips" ? (o.no_mips ? "no mips" : "keeps mips")
    : TEXOPT_LABELS[k]).join(" · "));
  return `<span class="sb-opt" title="Export options: ${label}">${label}</span>`;
}

let texOpts = null;
let _texOptRevision = 0;

async function openTexOpts(item) {
  const revision = ++_texOptRevision, project = _activeProjectName;
  const current = () => revision === _texOptRevision && project === _activeProjectName;
  texOpts = null;
  const ov = document.getElementById("texopt-overlay");
  window.AtelierMaterialSaveFeedback?.stopRetiring(ov);
  document.getElementById("texopt-title").textContent = " — " + item.name;
  document.getElementById("texopt-status").textContent = "";
  const save = document.getElementById("texopt-save");
  const body = document.getElementById("texopt-body");
  const retrying = body.contains(document.activeElement);
  save.disabled = true;
  body.inert = false;
  body.setAttribute('aria-busy', 'true');
  body.innerHTML = '<div class="spinner" style="margin:48px auto" role="status" aria-label="Loading export options"></div>';
  ov.classList.add("active");
  let res;
  try { res = await api(`/api/asset_opts?game_rel=${encodeURIComponent(item.game_rel)}`, { project }); }
  catch (e) { res = {ok:false, error:e.message}; }
  if (!current()) return;
  body.removeAttribute('aria-busy');
  const restore = retrying && document.activeElement === document.body;
  if (!res?.ok || (res.game_rel && res.game_rel !== item.game_rel)) {
    body.innerHTML = `<div class="mat-empty"><p role="alert">${_esc(res?.error || "Could not read export options.")}</p>
      <button type="button" class="btn">Try again</button></div>`;
    const retry = body.querySelector('button');
    retry.onclick = () => { if (current()) openTexOpts(item); };
    if (restore) retry.focus();
    return;
  }
  texOpts = { game_rel: item.game_rel, name: item.name, info: res, opts: Object.assign({}, res.opts), saving: false };
  renderTexOpts();
  save.disabled = false;
  if (restore) document.getElementById('opt-blank').focus();
}

function renderTexOpts() {
  const t = texOpts; if (!t) return;
  const o = t.opts, i = t.info;
  const cur = i.current_group || "";
  // "Unchanged" is the default and is NOT the same as picking the group the texture already has:
  // picking one writes an option, and an option is a thing the export log will mention.
  const groupOpts = ['<option value="">Unchanged' + (cur ? " (" + _esc(cur.replace("TEXTUREGROUP_", "")) + ")" : "") + "</option>"]
    .concat((i.groups || []).map(g =>
      `<option value="${_esc(g)}" ${o.lod_group === g ? "selected" : ""}>${_esc(String(g).replace("TEXTUREGROUP_", ""))}</option>`))
    .join("");
  const blankHelp = i.blank_alpha
    ? 'The mod replaces this texture with a fully transparent image.'
    : `${_esc(i.format || "This texture")} has no alpha channel. The mod replaces it with <b>opaque black</b>.`;
  document.getElementById("texopt-body").innerHTML = `
    <div class="opt-row">
      <label class="toggle-row ${o.blank ? "on" : ""}">
        <span class="switch"><input type="checkbox" id="opt-blank" aria-describedby="opt-blank-help" ${o.blank ? "checked" : ""}
              onchange="texOptSet('blank', this.checked)"><span class="switch-track"></span></span>
        Export a blank texture
      </label>
      <div class="opt-help" id="opt-blank-help">${blankHelp} Your painted PNG stays in the project.</div>
    </div>
    <div class="opt-row">
      <label class="toggle-row ${o.no_mips ? "on" : ""}">
        <span class="switch"><input type="checkbox" id="opt-nomips" aria-describedby="opt-nomips-help" ${o.no_mips ? "checked" : ""}
              onchange="texOptSet('no_mips', this.checked)"><span class="switch-track"></span></span>
        No mip maps
      </label>
      <div class="opt-help" id="opt-nomips-help">Export only the full-size image. This can keep small icons and interface art sharp.</div>
    </div>
    <div class="opt-row">
      <label class="setup-label" for="opt-group">Texture group</label>
      <select class="opt-sel" id="opt-group" aria-describedby="opt-group-help" onchange="texOptSet('lod_group', this.value)">${groupOpts}</select>
      <div class="opt-help" id="opt-group-help">Keep the original LODGroup unless it needs correcting. Use <b>UI</b> for interface art.</div>
    </div>
    <div class="opt-row">
      <label class="toggle-row ${o.lq_twin ? "on" : ""} ${i.has_lq ? "" : "disabled"}">
        <span class="switch"><input type="checkbox" id="opt-lq" aria-describedby="opt-lq-help" ${o.lq_twin ? "checked" : ""}
              ${i.has_lq ? "" : "disabled"}
              onchange="texOptSet('lq_twin', this.checked)"><span class="switch-track"></span></span>
        Also ship the Marvel_LQ copy
      </label>
      <div class="opt-help" id="opt-lq-help">${i.has_lq
        ? 'Include the version the game loads on low texture quality.'
        : 'This installation has no Marvel_LQ package.'}</div>
    </div>`;
  lucide.createIcons();
}

function texOptSet(key, value) {
  if (!texOpts || texOpts.saving) return;
  if (value) texOpts.opts[key] = value; else delete texOpts.opts[key];
  document.getElementById("texopt-status").textContent = "";
  document.querySelectorAll('#texopt-body .toggle-row').forEach(row =>
    row.classList.toggle('on', row.querySelector('input').checked));
}

async function saveTexOpts() {
  if (!texOpts || texOpts.saving) return;
  const editor = texOpts, project = _activeProjectName;
  editor.saving = true;
  const saveBtn = document.getElementById("texopt-save");
  const body = document.getElementById("texopt-body");
  body.inert = true;
  if (saveBtn) saveBtn.disabled = true;
  const st = document.getElementById("texopt-status");
  st.textContent = "Saving…";
  const stopWorking = editorWorking('texopt-overlay', () => texOpts === editor && project === _activeProjectName, 'saving', 'texture');
  // Every key is sent, including the ones now off — the server removes any value equal to its
  // default, which is how an option switched back to its default stops being stored at all.
  const opts = { blank: false, no_mips: false, lq_twin: false, lod_group: "" };
  Object.assign(opts, editor.opts);
  try {
    const res = await api("/api/asset_opts", {
      project, method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game_rel: editor.game_rel, opts }),
    });
    if (project !== _activeProjectName) return;
    if (!res.ok) {
      if (texOpts === editor) st.textContent = "Error: " + (res.error || "save failed");
      return;
    }
    stopWorking();
    toast(`Export options saved: ${editor.name}`, "success");
    let receipt, held = false;
    if (texOpts === editor) {
      const ov = document.getElementById("texopt-overlay");
      try {
        receipt = window.AtelierMaterialSaveFeedback?.beginRetiringReceipt?.(
          project, editor.game_rel, 'texture', ov, () => !ov.classList.contains('active'));
      } catch (_) { /* Optional presentation never blocks saving. */ }
      held = receipt?.retire(() => {}) || false;
      closeTexOpts();
    }
    loadSidebar();
    if (held) receipt();
    else receipt?.dispose();
  } catch (e) {
    if (texOpts === editor && project === _activeProjectName) st.textContent = "Error: " + e.message;
  } finally {
    editor.saving = false;
    stopWorking();
    if (texOpts === editor) {
      body.inert = false;
      saveBtn.disabled = false;
      if (document.activeElement === document.body) saveBtn.focus();
    }
  }
}

function closeTexOpts() {
  ++_texOptRevision;
  document.getElementById("texopt-body").inert = false;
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


// Start Atelier once all core classic scripts have loaded.
init();
