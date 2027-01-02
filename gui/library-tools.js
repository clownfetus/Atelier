// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Local presentation preferences, filtering, keyboard movement and read-only previews.
(() => {
  'use strict';
  const KEY = 'atelier.libraryView.v1';
  const sorts = new Set(['recommended', 'name', 'name-desc', 'type', 'edited']);
  const sizes = new Set([128, 156, 196, 236]);
  let prefs = {size: 156, sort: 'recommended'};
  try {
    const saved = JSON.parse(localStorage.getItem(KEY));
    if (sizes.has(saved?.size)) prefs.size = saved.size;
    if (sorts.has(saved?.sort)) prefs.sort = saved.sort;
  } catch (_) {}
  let orderBy = prefs.sort, finishPreviewFade, previewRail;
  let type = 'all', status = 'all', callbacks = {}, previewDialog, previewOpener, previewReveal, previewReturn;
  let hudModulePromise = null;
  const UI_TEXTURE_RE = /(?:^|\/)(?:ui|nameplates?|sprays?|crosshairs?|reticles?)(?:\/|$)|(?:nameplateframe|playerheadframe|herohead|herogallery|killicon|item_kill|item_herohead|lordicon|abilityicon|skillicon|crosshair|reticle)/i;
  function isUiTexture(path) { return UI_TEXTURE_RE.test(String(path || '').replace(/\\/g, '/')); }
  function loadHudModule() {
    if (!hudModulePromise) hudModulePromise = import('/static/ui-mockup.js');
    return hudModulePromise;
  }
  const items = new WeakMap();
  const normalize = value => String(value ?? '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/\\/g, '/');
  const words = query => normalize(query).trim().split(/\s+/).filter(Boolean);
  function matches(item, query) {
    const haystack = normalize([item.name, item.label, item.game_rel, item.rel_path,
      item.char_name, item.skin_name, item.skin_id, item.searchText].filter(Boolean).join(' '));
    return words(query).every(term => haystack.includes(term));
  }
  function filter(cards, query) {
    syncFilterControls(query);
    return cards.filter(card => matches(card, query) &&
      (type === 'all' || (type === 'folder' ? card.type === 'folder' : card.type === 'asset' && card.file_type === type)) &&
      (status === 'all' || card.type === 'asset' && (status === 'edited' ? !!card.imported : !card.imported)));
  }
  const collator = new Intl.Collator(undefined, {numeric: true, sensitivity: 'base'});
  function sort(cards, {home = false} = {}) {
    const recommended = orderBy === 'recommended';
    const roles = window.AtelierFolderEmblems?.roles;
    const coloured = [], featured = [], rest = [];
    for (const card of cards) {
      const isFolder = card.type === 'folder';
      const role = isFolder && roles?.[card.iconCls];
      if (role && role !== 'neutral') coloured.push(card);
      else if (recommended && home && isFolder && AtelierFolderIcons.isFeatured(card.name)) featured.push(card);
      else rest.push(card);
    }
    if (recommended) return coloured.concat(featured, rest);

    const name = (a, b) => collator.compare(
      a.type === 'asset' ? a.displayName || a.label : a.label,
      b.type === 'asset' ? b.displayName || b.label : b.label);
    const folders = (a, b) => Number(b.type === 'folder') - Number(a.type === 'folder');
    const compare = (a, b) => folders(a, b) ||
      (orderBy === 'type' ? collator.compare(a.file_type || '', b.file_type || '') :
        orderBy === 'edited' ? Number(!!b.imported) - Number(!!a.imported) : 0) ||
      (orderBy === 'name-desc' ? -name(a, b) : name(a, b));
    return coloured.sort(compare).concat(rest.sort(compare));
  }
  function persist() {
    try { localStorage.setItem(KEY, JSON.stringify(prefs)); } catch (_) {}
  }
  function snapshot() {
    return {type, status, sort:orderBy};
  }
  function restore(state = {}) {
    const field = id => document.getElementById('library-' + id);
    field('type').value = type = state.type || 'all';
    field('status').value = status = state.status || 'all';
    // History isn't a preference change: don't persist an old sort on Back.
    if (sorts.has(state.sort)) field('sort').value = orderBy = state.sort;
    syncFilterControls(window.AtelierSearch?.query());
  }
  function resetFilters(notify = true, projectChanged = false) {
    restore(projectChanged ? {sort:prefs.sort} : {});
    if (notify) callbacks.change?.();
  }
  function hasFilters() { return type !== 'all' || status !== 'all'; }
  function syncFilterControls(query) {
    const filtering = hasFilters() || !!String(query || '').trim();
    document.getElementById('explorer')?.classList.toggle('library-filtered', filtering);
    const clear = document.getElementById('library-clear');
    if (clear) clear.hidden = !filtering;
    for (const id of ['library-type', 'library-status']) {
      const control = document.getElementById(id);
      if (control) control.dataset.active = String(control.value !== 'all');
    }
  }
  function init(options) {
    callbacks = options;
    const explorer = document.getElementById('explorer');
    const size = document.getElementById('library-size'), order = document.getElementById('library-sort');
    size.value = String(prefs.size); order.value = prefs.sort;
    syncFilterControls('');
    explorer.style.setProperty('--card-w', `${prefs.size}px`);
    size.addEventListener('change', () => {
      if (!sizes.has(+size.value)) return;
      prefs.size = +size.value; explorer.style.setProperty('--card-w', `${prefs.size}px`); persist();
      document.querySelector('#grid-area > .grid')?._libraryWindow?.resize();
    });
    order.addEventListener('change', () => {
      if (!sorts.has(order.value)) return;
      orderBy = prefs.sort = order.value; persist(); callbacks.change?.();
    });
    document.getElementById('library-type').addEventListener('change', e => { type = e.target.value; callbacks.change?.(); });
    document.getElementById('library-status').addEventListener('change', e => { status = e.target.value; callbacks.change?.(); });
    document.getElementById('library-clear').addEventListener('click', () => {
      const restoreFocus = document.activeElement === document.getElementById('library-clear');
      const destination = type !== 'all' ? 'library-type' : status !== 'all' ? 'library-status' : 'search-input';
      if (window.AtelierSearch?.scope() !== 'everywhere') document.getElementById('search-input').value = '';
      resetFilters();
      if (restoreFocus) document.getElementById(destination).focus();
    });
    const area = document.getElementById('grid-area');
    area.addEventListener('keydown', onKey);
    // A dialog may hand back a connected but scrolled-away opener. Wait for
    // the normal grid positioning pass before correcting a clipped focus ring.
    area.addEventListener('focusin', event => {
      const button = event.target;
      if (!button.matches('.card, .library-preview-button')) return;
      // Preview returns manage their own visible focus target without moving
      // the current Library viewport.
      if (previewReturn && !previewDialog?.open) return;
      // The virtualiser owns focus while recycling rows. Re-centring its old
      // offscreen tab stop here would undo a deliberate scroll on resize.
      if (button.closest('.grid')?._libraryWindow && (!event.relatedTarget || area.contains(event.relatedTarget))) return;
      const offset = area.scrollTop;
      requestAnimationFrame(() => {
        if (document.activeElement === button && area.scrollTop === offset) reveal(button);
      });
    });
    if (window.ResizeObserver) new ResizeObserver(() => {
      const active = document.activeElement;
      if (area.contains(active) && active.matches('button.card') && !active.closest('.grid')?._libraryWindow) reveal(active);
    }).observe(area);
  }
  function supportsPreview(card) {
    return !!(card.thumbnail || card.type === 'asset' && ['texture', 'mesh'].includes(card.file_type) ||
      card.type === 'folder' && /^Characters\/\d{4}\/\d{7}$/i.test(card.rel_path || ''));
  }
  function decorate(card, button, wrapper) {
    items.set(button, card);
    button.dataset.libraryPath = card.rel_path || card.game_rel || card.label;
    if (card.type === 'asset') button.dataset.libraryKind = card.file_type || 'asset';
    button.tabIndex = -1;
    button.addEventListener('focus', () => {
      const grid = button.closest('.grid');
      grid?._libraryWindow?.rememberFocus(button);
      grid?.querySelectorAll('button.card').forEach(el => { el.tabIndex = el === button ? 0 : -1; });
    });
    if (!supportsPreview(card)) return wrapper;
    button.setAttribute('aria-keyshortcuts', 'Space P');
    if (wrapper === button) {
      wrapper = document.createElement('div'); wrapper.className = 'asset-card-wrap'; wrapper.append(button);
    }
    const preview = document.createElement('button');
    preview.type = 'button'; preview.className = 'library-preview-button';
    preview.title = `Preview ${card.label} (Space)`;
    preview.setAttribute('aria-label', `Preview ${card.label}`);
    const icon = document.createElement('i'); icon.dataset.lucide = card.file_type === 'mesh' ? 'box' : 'search';
    icon.setAttribute('size', '16'); preview.append(icon);
    preview.addEventListener('click', event => callbacks.preview?.(card, preview, event.isTrusted));
    wrapper.append(preview);
    return wrapper;
  }
  // Capture the same coordinates on either side of the virtual window budget.
  // A scrolled-away roving tab stop is not a useful destination on return.
  function capture(area) {
    const pane = area.getBoundingClientRect();
    const cards = [...area.querySelectorAll('button.card[data-library-path]')];
    const visible = cards.map((button, index) => ({
      button, rect:button.getBoundingClientRect(),
      index:Number(button.closest('[data-library-index]')?.dataset.libraryIndex ?? index),
    })).filter(({rect}) => rect.bottom > pane.top && rect.top < pane.bottom);
    const anchor = visible[0];
    if (!anchor) return null;
    const target = visible.find(({button}) => button.tabIndex === 0)
      || visible.find(({rect}) => rect.top >= pane.top && rect.bottom <= pane.bottom) || anchor;
    return {
      offset:area.scrollTop, path:anchor.button.dataset.libraryPath, delta:pane.top - anchor.rect.top,
      focusPath:target.button.dataset.libraryPath, focusIndex:target.index,
      explorerOffset:document.getElementById('explorer').scrollTop,
    };
  }
  function resolvePath(cards, path, position) {
    if (!path || path === '__first__') return path;
    const exact = cards.find(card => card.game_rel === path || card.rel_path === path);
    // An expired result may expose its closest neighbour but must never open it.
    const target = exact || cards[Math.min(position?.focusIndex ?? 0, cards.length - 1)];
    return target?.rel_path || target?.game_rel || path;
  }
  function reveal(button) {
    if (!button?.isConnected || !button.getClientRects().length) return;
    // This also scrolls the outer pane on short Home layouts. Unlike a raw
    // scrollTop, nearest leaves a still-visible anchor alone after reflow.
    const rect = button.getBoundingClientRect(), pane = document.getElementById('grid-area').getBoundingClientRect();
    const explorer = document.getElementById('explorer').getBoundingClientRect();
    if (rect.top < Math.max(pane.top, explorer.top, 0) || rect.bottom > Math.min(pane.bottom, explorer.bottom, innerHeight))
      button.scrollIntoView({block:'nearest', inline:'nearest', behavior:'instant'});
  }
  function restorePosition(area, position, focus) {
    const grid = area.querySelector('.grid');
    if (position && grid && !grid._libraryWindow) {
      const anchor = [...grid.querySelectorAll('button.card')].find(card => card.dataset.libraryPath === position.path);
      if (anchor) area.scrollTop += anchor.getBoundingClientRect().top - area.getBoundingClientRect().top + position.delta;
    }
    if (!focus) return;
    if (position) document.getElementById('explorer').scrollTop = position.explorerOffset || 0;
    if (!grid) {
      const clear = document.getElementById('library-clear');
      (clear.hidden ? document.getElementById('search-input') : clear).focus();
      return;
    }
    const button = grid.querySelector('button.card[tabindex="0"]');
    if (!button) return;
    if (position) {
      button.dataset.libraryReturn = '';
      button.addEventListener('blur', () => delete button.dataset.libraryReturn, {once:true});
    }
    reveal(button);
  }
  function ready(grid, focusPath) {
    const buttons = [...grid.querySelectorAll('button.card')];
    const first = buttons.find(el => el.dataset.libraryPath === focusPath) || buttons[0];
    if (first) { first.tabIndex = 0; if (focusPath) first.focus({preventScroll: true}); }
  }
  function onKey(event) {
    const button = event.target.closest('button.card');
    if (!button || document.querySelector('.overlay.active, dialog[open]') || event.ctrlKey || event.metaKey || event.altKey) return;
    const card = items.get(button);
    if (event.key === 'F10' && event.shiftKey) {
      event.preventDefault(); callbacks.context?.(card, button); return;
    }
    if ((event.key === ' ' || event.key.toLowerCase() === 'p') && supportsPreview(card)) {
      event.preventDefault(); callbacks.preview?.(card, button, event.isTrusted); return;
    }
    if (event.key === 'Backspace') { event.preventDefault(); callbacks.parent?.(); return; }
    const grid = button.closest('.grid');
    if (grid._libraryWindow?.moveFocus(event.key, button)) { event.preventDefault(); return; }
    const buttons = [...grid.querySelectorAll('button.card')];
    const index = buttons.indexOf(button), rect = button.getBoundingClientRect();
    let target;
    if (event.key === 'Home') target = buttons[0];
    else if (event.key === 'End') target = buttons.at(-1);
    else if (event.key === 'ArrowLeft') target = buttons[Math.max(0, index - 1)];
    else if (event.key === 'ArrowRight') target = buttons[Math.min(buttons.length - 1, index + 1)];
    else if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
      const direction = event.key === 'ArrowDown' ? 1 : -1;
      const candidates = buttons.map(el => ({el, rect: el.getBoundingClientRect()}))
        .filter(p => (p.rect.top - rect.top) * direction > 2);
      candidates.sort((a, b) => Math.abs(a.rect.top - rect.top) - Math.abs(b.rect.top - rect.top) ||
        Math.abs(a.rect.left - rect.left) - Math.abs(b.rect.left - rect.left));
      target = candidates[0]?.el || button;
    } else return;
    event.preventDefault(); target?.focus(); target?.scrollIntoView({block: 'nearest', inline: 'nearest'});
  }
  function exactTextureCard(state) {
    const handoff = state?.handoff;
    if (!handoff || !handoff.current()) return null;
    const matches = [...document.querySelectorAll('#grid-area button.card[data-library-kind="texture"]')]
      .filter(card => card.dataset.libraryPath === handoff.key && card._libraryCard?.game_rel === state.path);
    return matches.length === 1 ? matches[0] : null;
  }

  function textureCardPoint(card) {
    if (!card) return null;
    return window.AtelierAssetHandoff?.visiblePoint(card.querySelector('.card-thumb'), {
      clip:[card.closest('#grid-area'), card.closest('#explorer')],
    });
  }

  function openTextureHandoff(state, button, current) {
    const motion = window.AtelierAssetHandoff;
    if (!state.isTexture || !current?.() || !motion?.enabled() ||
        button?._libraryCard?.game_rel !== state.path) return;
    state.handoff = {current, key:button.dataset.libraryPath, stop:null};
    const card = exactTextureCard(state);
    const from = card === button ? textureCardPoint(card) : null;
    const to = motion.visiblePoint(previewElement('stage'), {clip:[previewDialog]});
    if (!from || !to) { state.handoff = null; return; }
    // A native modal is in the top layer. Its temporary, inert child also
    // uses that layer so the piece can start outside the dialog's own clip.
    const host = document.createElement('div');
    if (typeof host.showPopover !== 'function') { state.handoff = null; return; }
    host.setAttribute('popover', 'manual');
    host.setAttribute('aria-hidden', 'true');
    host.className = 'library-preview-flight-layer';
    previewDialog.append(host);
    try { host.showPopover(); }
    catch (_) { host.remove(); state.handoff = null; return; }
    const stop = motion.fly({piece:'texture', from, to, host,
      valid:() => previewState === state && previewDialog.open && exactTextureCard(state) === button,
      stateValid:() => previewState === state && previewDialog.open && button.isConnected,
      observe:[document.getElementById('grid-area'), previewDialog].filter(Boolean),
      onDone:() => host.remove()});
    if (!stop) { host.remove(); state.handoff = null; }
    else state.handoff.stop = stop;
  }

  function closePreview(event = null) {
    if (!previewDialog?.open) return;
    const state = previewState, motion = window.AtelierAssetHandoff;
    const card = event?.isTrusted && motion?.enabled() ? exactTextureCard(state) : null;
    const from = card && textureCardPoint(card) &&
      motion.visiblePoint(previewElement('stage'), {clip:[previewDialog]});
    const local = !!event?.isTrusted && !from && window.AtelierMotionPolicy?.allows(1) === true;
    previewDialog.toggleAttribute('data-preview-local', local);
    previewDialog.close();
    clearPreview({fade:local && CSS.supports('transition-behavior','allow-discrete') && CSS.supports('interactivity','inert')});
    restorePreviewFocus();
    // Focus is already restored. Never scroll or substitute another target
    // to make a decorative return work.
    const to = from && exactTextureCard(state) === card && textureCardPoint(card);
    if (to && (document.activeElement === card || document.activeElement?.parentElement === card.parentElement)) {
      motion.fly({piece:'texture', direction:'back', from, to, targetEl:card,
        valid:() => !previewDialog.open && exactTextureCard(state) === card && !!textureCardPoint(card),
        stateValid:() => !previewDialog.open && card.isConnected,
        observe:[document.getElementById('grid-area'), card].filter(Boolean)});
    }
  }
  let previewState = null;
  // One in-memory view bookmark. Never bring pixels or a comparison across projects.
  let lastTextureView = null;
  function previewPan() {
    const stage = previewElement('stage');
    // When hiding a tool makes the whole image fit, the browser clamps the
    // scroll offset. Keep that axis until there is room to pan again.
    const [x, y] = previewState?.pan || [0, 0];
    return [stage.scrollWidth > stage.clientWidth ? stage.scrollLeft : x,
            stage.scrollHeight > stage.clientHeight ? stage.scrollTop : y];
  }
  const previewElement = id => document.getElementById('library-preview-' + id);

  function previewLayers(state) {
    if (state.compare === 'original') return [state.original];
    return state.compare === 'wipe' ? [state.edited, state.original] : [state.edited];
  }

  function resizePreviewFrame() {
    const frame = previewElement('frame');
    if (!previewState || frame.hidden) return;
    const { naturalWidth: width, naturalHeight: height } = previewLayers(previewState)[0].image;
    const stage = previewElement('stage'), style = getComputedStyle(stage);
    const scale = previewState.zoom === '200' ? 2 : previewState.zoom === '100' ? 1 : Math.min(1,
      (stage.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight)) / width,
      (stage.clientHeight - parseFloat(style.paddingTop) - parseFloat(style.paddingBottom)) / height);
    frame.style.width = `${width * scale}px`;
    frame.style.height = `${height * scale}px`;
    if (previewState.pan) stage.scrollTo(...previewState.pan);
  }

  function previewUrl(src, query) { return src + (src.includes('?') ? '&' : '?') + query; }

  function requestPreviewPixels(state, layer) {
    if (layer.pixels || layer.reading || layer.pixelError) return;
    layer.reading = true;
    layer.pixelAbort?.abort();
    const pixelAbort = new AbortController();
    layer.pixelAbort = pixelAbort;
    const gen = (layer.pixelGen = (layer.pixelGen || 0) + 1);
    const signal = AbortSignal.any([state.abort.signal, pixelAbort.signal, AbortSignal.timeout(20000)]);
    fetch(previewUrl(layer.src, 'rgba=1'), { signal }).then(response => {
      if (!response.ok || response.headers.get('Content-Type')?.split(';')[0] !== 'application/octet-stream') throw Error();
      return response.arrayBuffer();
    }).then(buffer => {
      if (layer.pixelGen !== gen) return;
      if (buffer.byteLength !== layer.image.naturalWidth * layer.image.naturalHeight * 4) throw Error();
      layer.pixels = new Uint8Array(buffer);
    }).catch(() => {
      if (layer.pixelGen === gen && !pixelAbort.signal.aborted) layer.pixelError = true;
    }).finally(() => {
      if (layer.pixelGen !== gen) return;
      layer.reading = false;
      if (state === previewState) renderPreview();
    });
  }

  function drawPreviewLayer(layer, channel) {
    if (layer.channel === channel) return;
    const { naturalWidth: width, naturalHeight: height } = layer.image;
    const canvas = layer.canvas;
    canvas.width = width; canvas.height = height;
    const ctx = canvas.getContext('2d');
    if (channel === 'rgb') ctx.drawImage(layer.image, 0, 0);
    else {
      const frame = ctx.createImageData(width, height), pixels = frame.data;
      const offset = 'rgba'.indexOf(channel);
      for (let i = 0; i < pixels.length; i += 4) {
        pixels[i] = pixels[i + 1] = pixels[i + 2] = layer.pixels[i + offset];
        pixels[i + 3] = 255;
      }
      ctx.putImageData(frame, 0, 0);
    }
    layer.channel = channel;
  }

  function previewSwatch(hex) {
    const sample = previewElement('sample'), swatch = sample.closest('.lp-sample').querySelector('i');
    const label = hex || 'Move over the image';
    if (sample.textContent === label) return;
    sample.textContent = label;
    swatch.hidden = !hex;
    if (hex) swatch.style.backgroundColor = hex;
  }

  function updatePixelReadout() {
    const state = previewState, frame = previewElement('frame'), readout = previewElement('pixel');
    if (!state?.isTexture || frame.hidden) { readout.textContent = ''; previewSwatch(); return; }
    const rect = frame.getBoundingClientRect();
    const x = (state.pointer?.clientX - rect.left) / rect.width;
    const y = (state.pointer?.clientY - rect.top) / rect.height;
    const inside = x >= 0 && x < 1 && y >= 0 && y < 1;
    const layer = state.compare === 'wipe' && inside && x < state.wipe / 100 ? state.original : previewLayers(state)[0];
    const { naturalWidth: w, naturalHeight: h } = layer.image;
    const size = `${w} × ${h} px`;
    if (!inside || !layer.pixels) {
      readout.textContent = size;
      previewSwatch();
      if (inside) requestPreviewPixels(state, layer);
      return;
    }
    const px = Math.floor(x * w), py = Math.floor(y * h), i = (py * w + px) * 4;
    const [r, g, b, a] = layer.pixels.subarray(i, i + 4);
    const hex = '#' + [r, g, b].map(value => value.toString(16).padStart(2, '0')).join('').toUpperCase();
    readout.textContent = `${size} · (${px}, ${py}) ${hex} · A ${a}`;
    previewSwatch(hex);
  }

  function clearPreviewPin() {
    if (previewState) previewState.pinPending = false;
    window.AtelierMotion?.choiceDetent?.clear(previewElement('wipe-wrap'));
  }

  // A bounded snapshot of the last drawn channel only, clipped by its original
  // layer. It never controls channel state, focus, crop or comparison geometry.
  let previewPeel = [];
  const previewStill = window.matchMedia?.('(prefers-reduced-motion: reduce), (forced-colors: active)');
  function clearPreviewPeel() {
    previewPeel.forEach(snapshot => snapshot.remove());
    previewPeel = [];
    if (previewState) previewState.peelPending = null;
  }
  window.addEventListener('atelier:preferences', clearPreviewPeel);
  previewStill?.addEventListener('change', clearPreviewPeel);
  globalThis.document?.addEventListener('visibilitychange', clearPreviewPeel);
  function canPeel() {
    return !!globalThis.document && !document.hidden && !previewStill?.matches &&
      window.AtelierMotionPolicy?.mode?.() === 'full';
  }
  function queuePreviewPeel(state, channel) {
    if (!state.isTexture || state.channel === channel || !canPeel() || previewElement('frame').hidden) return;
    const snapshots = [];
    try {
      for (const layer of previewLayers(state)) {
        const source = layer === state.edited && !layer.image.hidden ? layer.image : layer.canvas;
        const w = layer.image.naturalWidth, h = layer.image.naturalHeight;
        if (layer.status !== 'loaded' || source.hidden || !w || !h) return;
        const scale = Math.min(1, 1024 / Math.max(w, h));
        const wrap = document.createElement('span');
        wrap.className = 'lp-peel-outgoing';
        wrap.dataset.peelChannel = channel;
        wrap.setAttribute('aria-hidden', 'true');
        const snapshot = document.createElement('canvas');
        snapshot.width = Math.max(1, Math.round(w * scale));
        snapshot.height = Math.max(1, Math.round(h * scale));
        snapshot.getContext('2d').drawImage(source, 0, 0, snapshot.width, snapshot.height);
        wrap.append(snapshot);
        snapshots.push({root:layer.root, snapshot:wrap});
      }
    } catch { return; }
    state.peelPending = {channel, compare:state.compare, snapshots};
  }
  function playPreviewPeel(state) {
    const pending = state.peelPending;
    state.peelPending = null;
    if (!pending || pending.channel !== state.channel || pending.compare !== state.compare || !canPeel()) return;
    previewPeel = pending.snapshots.map(({root, snapshot}) => {
      root.append(snapshot);
      snapshot.addEventListener('animationend', event => {
        if (event.animationName === 'lp-channel-peel') snapshot.remove();
      });
      setTimeout(() => snapshot.remove(), 260);
      return snapshot;
    });
  }

  function renderPreview() {
    const state = previewState;
    if (!state) return;
    const frame = previewElement('frame'), message = previewElement('message'), retry = previewElement('retry');
    const layers = previewLayers(state);
    const imageMissing = layers.find(layer => layer.status !== 'loaded');
    if (!imageMissing && state.channel !== 'rgb') layers.forEach(layer => requestPreviewPixels(state, layer));
    const pixelsMissing = !imageMissing && state.channel !== 'rgb' && layers.find(layer => !layer.pixels);
    const blocked = imageMissing || pixelsMissing;
    // Hiding the frame to decode channels collapses its scroll area.
    if (blocked && !frame.hidden) state.pan = previewPan();
    frame.hidden = !!blocked;
    const hideRetry = !(imageMissing?.status === 'error' || imageMissing?.status === 'timeout' || pixelsMissing?.pixelError);
    // Hand off focus before hiding Retry. A late response must not move it again.
    if (hideRetry && previewDialog.open && document.activeElement === retry) {
      previewElement('close').focus({preventScroll:true});
    }
    retry.hidden = hideRetry;
    if (!retry.hidden) { clearPreviewPin(); clearPreviewPeel(); }
    if (imageMissing) {
      const name = imageMissing === state.original ? 'Original preview' : 'Preview';
      message.textContent = imageMissing.status === 'error' ? `${name} unavailable.`
        : imageMissing.status === 'timeout' ? `${name} is taking too long. You can retry or close it.`
        : `Loading ${name.toLowerCase()}…`;
    } else if (pixelsMissing) message.textContent = pixelsMissing.pixelError ? 'Texture channels unavailable.' : 'Loading texture channels…';
    else {
      message.textContent = '';
      const showEditedImage = layers.includes(state.edited) && state.channel === 'rgb';
      state.edited.image.hidden = !showEditedImage;
      for (const layer of [state.edited, state.original].filter(Boolean)) {
        layer.root.hidden = !layers.includes(layer);
        layer.canvas.hidden = layer === state.edited && showEditedImage;
        if (!layer.root.hidden && !layer.canvas.hidden) drawPreviewLayer(layer, state.channel);
      }
      previewElement('wipe-wrap').hidden = state.compare !== 'wipe';
      frame.classList.toggle('is-wipe', state.compare === 'wipe');
      resizePreviewFrame();
      if (state.pinPending && state.compare === 'wipe') {
        state.pinPending = false;
        const wrap = previewElement('wipe-wrap');
        window.AtelierMotion?.choiceDetent?.mark(wrap, wrap.querySelector('.lp-wipe-line'));
      }
      playPreviewPeel(state);
      renderHudMockup(state);
    }
    updatePixelReadout();
  }

  function previewCaption(state, hint = '') {
    if (state !== previewState) return;
    const scope = state.staticFallback ? 'Static fallback. The animation uses a separate atlas. ' : '';
    const text = scope + (hint ? 'Preview only · ' + hint : state.baseCaption);
    const caption = previewElement('caption');
    if (caption.textContent !== text) caption.textContent = text;
  }

  async function renderHudMockup(state) {
    const overlay = previewElement('hud-overlay');
    if (!overlay) return;
    if (!state?.hudOn || !state.isUi) {
      overlay.hidden = true;
      overlay.replaceChildren();
      return;
    }
    try {
      const mod = await loadHudModule();
      if (state !== previewState || !state.hudOn) return;
      const select = previewElement('hud-preset');
      if (select && !select.options.length) {
        select.replaceChildren(...mod.HUD_PRESETS.map(p => new Option(p.label, p.id)));
      }
      if (!state.hudPreset) state.hudPreset = mod.defaultPresetForPath(state.path);
      if (select) { select.value = state.hudPreset; select.hidden = false; }
      const img = state.edited?.image;
      const info = mod.renderHudOverlay(overlay, state.hudPreset, img?.naturalWidth || 0, img?.naturalHeight || 0);
      overlay.hidden = false;
      previewCaption(state, info?.caption);
    } catch (_) {
      if (state !== previewState || !state.hudOn) return;
      overlay.hidden = true;
      previewCaption(state, 'HUD frame unavailable. The source image is unchanged.');
    }
  }

  function loadPreviewLayer(state, layer, bust = false) {
    const image = layer.image;
    clearTimeout(layer.timer);
    layer.status = 'loading';
    image.onload = () => {
      if (state !== previewState) return;
      clearTimeout(layer.timer);
      layer.status = 'loaded';
      renderPreview();
      if (layer === state.edited && !image.hidden && !state.inspected && !state.handoff &&
          window.AtelierMotionPolicy?.allows(1)) {
        previewReveal?.destroy();
        previewReveal = window.AtelierPolish?.play(image, [{opacity: 0}, {opacity: 1}], 120);
      }
    };
    image.onerror = () => {
      if (state !== previewState) return;
      clearTimeout(layer.timer);
      layer.status = 'error';
      renderPreview();
    };
    layer.timer = setTimeout(() => { layer.status = 'timeout'; renderPreview(); }, 20000);
    image.src = bust ? previewUrl(layer.src, `_t=${Date.now()}`) : layer.src;
    renderPreview();
  }

  function clearPreview({fade = false} = {}) {
    finishPreviewFade?.();
    clearPreviewPin();
    clearPreviewPeel();
    const outgoing = previewState;
    outgoing?.handoff?.stop?.();
    if (outgoing) {
      const {isTexture, path, project, zoom, wipe} = outgoing;
      lastTextureView = isTexture && path ? {project, path, zoom, wipe, pan:previewPan()} : null;
    }
    outgoing?.abort.abort();
    const layers = [outgoing?.edited, outgoing?.original].filter(Boolean);
    for (const layer of layers) {
      clearTimeout(layer.timer);
      layer.image.onload = layer.image.onerror = null;
      if (layer.status !== 'loaded') layer.image.removeAttribute('src');
    }
    previewState = null;
    previewReveal?.destroy(); previewReveal = null;
    const clearFrame = () => {
      if (outgoing) previewElement('frame').hidden = true;
      for (const layer of layers) {
        layer.image.removeAttribute('src');
        layer.image.hidden = true;
        layer.root.hidden = true;
        layer.canvas.width = layer.canvas.height = 0;
      }
      const hudOverlay = previewDialog ? previewElement('hud-overlay') : null;
      if (hudOverlay) { hudOverlay.hidden = true; hudOverlay.replaceChildren(); }
    };
    if (!fade || !outgoing || previewElement('frame').hidden) { clearFrame(); return; }
    // Retain only the previously rendered pixels for the native opacity exit.
    // The dialog and requests already closed, and a reopen drains this first.
    const onFinish = event => {
      if (event.target === previewDialog && !event.pseudoElement && event.propertyName === 'opacity') finish();
    };
    const finish = () => {
      if (finishPreviewFade !== finish) return;
      finishPreviewFade = null;
      clearTimeout(timer);
      previewDialog.removeEventListener('transitionend',onFinish);
      previewDialog.removeEventListener('transitioncancel',onFinish);
      clearFrame();
    };
    finishPreviewFade = finish;
    const timer = setTimeout(finish, (window.AtelierMotion?.exitMs || 120) + 40);
    previewDialog.addEventListener('transitionend',onFinish);
    previewDialog.addEventListener('transitioncancel',onFinish);
  }

  function syncPreviewToolbar() {
    if (!previewDialog || !previewState) return;
    const toolbar = previewElement('toolbar');
    if (toolbar) toolbar.hidden = !previewState.isTexture;
    toolbar?.querySelectorAll('[data-channel]').forEach(btn => {
      btn.setAttribute('aria-pressed', String(btn.dataset.channel === previewState.channel));
      if (btn.dataset.channel === previewState.channel) previewElement('channel-name').textContent = btn.querySelector('span').textContent;
    });
    toolbar?.querySelectorAll('[data-zoom]').forEach(btn => {
      btn.setAttribute('aria-pressed', String(btn.dataset.zoom === previewState.zoom));
    });
    toolbar?.querySelectorAll('[data-compare]').forEach(btn => {
      btn.setAttribute('aria-pressed', String(btn.dataset.compare === previewState.compare));
    });
    const compareGroup = previewElement('compare-group');
    if (compareGroup) compareGroup.hidden = !previewState.original;
    const checkerBtn = previewElement('checker');
    if (checkerBtn) checkerBtn.setAttribute('aria-pressed', String(!!previewState.checker));
    const hudBtn = previewElement('hud');
    const hudPreset = previewElement('hud-preset');
    if (hudBtn) {
      hudBtn.hidden = !previewState.isUi;
      hudBtn.setAttribute('aria-pressed', String(!!previewState.hudOn));
    }
    if (hudPreset) hudPreset.hidden = !(previewState.isUi && previewState.hudOn);
    if (!previewState.hudOn) previewCaption(previewState);
    previewElement('stage').classList.toggle('is-checker', previewState.checker);
    renderPreview();
  }

  function restorePreviewFocus() {
    previewReturn?.button.removeAttribute('data-preview-active');
    if (!previewReturn && previewOpener?.isConnected && previewOpener.getClientRects().length) {
      previewOpener.focus({preventScroll: true});
    } else if (previewReturn && previewReturn.project === window.atelierProject?.() && document.body.dataset.page === 'library') {
      const {key, path, kind, previewButton} = previewReturn;
      const area = document.getElementById('grid-area');
      const matches = [...area.querySelectorAll('button.card[data-library-path]')].filter(button => {
        const item = items.get(button);
        return button.dataset.libraryPath === key && (item?.game_rel || item?.rel_path) === path &&
          (item?.file_type || item?.type) === kind;
      });
      const card = matches.length === 1 ? matches[0] : null;
      const original = card === previewReturn.button ? previewOpener : null;
      const replacement = previewButton ? card?.parentElement.querySelector(':scope > .library-preview-button') : card;
      const visible = node => !!window.AtelierAssetHandoff?.visiblePoint(node, {clip:[area, document.getElementById('explorer')]});
      const target = [original, replacement, card].find(visible) || document.getElementById('search-input');
      target?.focus({preventScroll:true});
    }
    previewOpener = previewReturn = null;
  }

  function previewImage({label, path, src, caption, isTexture = false, staticFallback = false, originalSrc = '', actions = [], textureOrigin = null}, opener) {
    if (!previewDialog) {
      previewDialog = document.createElement('dialog'); previewDialog.id = 'library-preview';
      previewDialog.setAttribute('aria-labelledby', 'library-preview-title');
      previewDialog.innerHTML = `
        <div class="library-preview-heading">
          <div><h2 id="library-preview-title"></h2><p id="library-preview-art-path"></p></div>
          <button type="button" class="btn" id="library-preview-close" aria-label="Close"><i data-lucide="x" size="20" aria-hidden="true"></i></button>
        </div>
        <div class="viewer-workarea">
          <nav class="library-preview-toolbar viewer-rail" id="library-preview-toolbar" aria-label="Texture tools" hidden>
            <details id="library-preview-channels">
              <summary><i data-lucide="layers" size="22" aria-hidden="true"></i>Channels</summary>
              <div class="viewer-tool">
                <h3 id="library-preview-channel-name">Full colour</h3>
                <p>Choose a channel to see where it appears in the image.</p>
                <div class="lp-group" role="group" aria-label="Texture channels">
                  <button type="button" class="lp-btn" data-channel="rgb" aria-pressed="true"><i aria-hidden="true"></i><span>Full colour</span></button>
                  <button type="button" class="lp-btn" data-channel="r" aria-pressed="false"><i aria-hidden="true">R</i><span>Red</span></button>
                  <button type="button" class="lp-btn" data-channel="g" aria-pressed="false"><i aria-hidden="true">G</i><span>Green</span></button>
                  <button type="button" class="lp-btn" data-channel="b" aria-pressed="false"><i aria-hidden="true">B</i><span>Blue</span></button>
                  <button type="button" class="lp-btn" data-channel="a" aria-pressed="false"><i aria-hidden="true">A</i><span>Alpha</span></button>
                </div>
                <div class="lp-sample"><i aria-hidden="true" hidden></i><div>Pixel colour<code id="library-preview-sample">Move over the image</code></div></div>
              </div>
            </details>
            <details id="library-preview-compare-group" hidden>
              <summary><i data-lucide="columns-2" size="22" aria-hidden="true"></i>Compare</summary>
              <div class="viewer-tool">
                <h3>Compare changes</h3>
                <p>Choose Compare and drag the line across the image. The original stays on the left.</p>
                <div class="lp-group" role="group" aria-label="Compare original and edited">
                  <button type="button" class="lp-btn" data-compare="edited" aria-pressed="true">Edited</button>
                  <button type="button" class="lp-btn" data-compare="original" aria-pressed="false">Original</button>
                  <button type="button" class="lp-btn" data-compare="wipe" aria-pressed="false">Compare</button>
                </div>
              </div>
            </details>
            <details id="library-preview-view">
              <summary><i data-lucide="scan-box" size="22" aria-hidden="true"></i>View</summary>
              <div class="viewer-tool">
                <h3>Zoom and background</h3>
                <p>Fit the whole image or zoom in and scroll to inspect the details.</p>
                <div class="lp-group" role="group" aria-label="Zoom">
                  <button type="button" class="lp-btn" data-zoom="fit" aria-pressed="true">Fit</button>
                  <button type="button" class="lp-btn" data-zoom="100" aria-pressed="false">1:1</button>
                  <button type="button" class="lp-btn" data-zoom="200" aria-pressed="false">200%</button>
                </div>
                <button type="button" class="lp-btn" id="library-preview-checker" aria-pressed="false">Transparency grid</button>
                <button type="button" class="lp-btn" id="library-preview-hud" aria-pressed="false" title="Preview inside an in-game HUD frame" hidden>HUD frame</button>
                <select class="lp-select" id="library-preview-hud-preset" aria-label="HUD frame preset" hidden></select>
              </div>
            </details>
            <details id="library-preview-file">
              <summary><i data-lucide="folder" size="22" aria-hidden="true"></i>File</summary>
              <div class="viewer-tool">
                <h3>Texture file</h3>
                <p id="library-preview-path"></p>
                <div id="library-preview-actions" role="group" aria-label="Texture actions"></div>
              </div>
            </details>
          </nav>
          <div class="library-preview-stage" id="library-preview-stage">
            <div class="lp-frame" id="library-preview-frame" hidden>
              <div class="lp-layer" id="library-preview-edited"><img alt="" hidden><canvas id="library-preview-canvas" hidden></canvas></div>
              <div class="lp-layer" id="library-preview-original" hidden><canvas id="library-preview-original-canvas"></canvas></div>
              <div class="lp-hud-overlay" id="library-preview-hud-overlay" hidden></div>
              <div class="lp-wipe-wrap" id="library-preview-wipe-wrap" hidden>
                <span class="lp-wipe-label lp-wipe-left">Original</span>
                <span class="lp-wipe-label lp-wipe-right">Edited</span>
                <div class="lp-wipe-line"></div>
                <input type="range" id="library-preview-wipe" min="0" max="100" value="50" aria-label="Original and edited split">
              </div>
            </div>
            <p class="library-preview-message" id="library-preview-message" role="status"></p>
          </div>
        </div>
        <div class="library-preview-footer">
          <span id="library-preview-caption" role="status"></span><span class="lp-pixel" id="library-preview-pixel"></span>
          <div id="library-preview-art-actions"></div>
          <button type="button" class="btn" id="library-preview-retry">Retry preview</button>
        </div>`;
      document.body.append(previewDialog);
      window.AtelierIcons?.createIcons({nodes:[previewDialog]});
      previewRail = window.AtelierViewerRail.bind(previewElement('toolbar'));
      previewElement('close').addEventListener('click', closePreview);
      previewDialog.addEventListener('click', e => { if (e.target === previewDialog) closePreview(e); });
      previewDialog.addEventListener('cancel', event => {
        event.preventDefault();
        if (!previewRail.dismiss(true)) closePreview(event);
      });
      previewDialog.addEventListener('mouseup', event => {
        if (event.button !== 3) return;
        event.preventDefault();
        closePreview(event);
      });
      previewElement('toolbar').addEventListener('click', event => {
        const btn = event.target.closest('button.lp-btn');
        const state = previewState;
        if (!btn || !state) return;
        previewReveal?.destroy(); previewReveal = null;
        state.inspected = true;
        clearPreviewPin();
        clearPreviewPeel();
        if (btn.dataset.channel) {
          queuePreviewPeel(state, btn.dataset.channel);
          state.channel = btn.dataset.channel;
        }
        else if (btn.dataset.zoom) {
          state.zoom = btn.dataset.zoom;
          if (state.zoom === 'fit') state.pan = null;
        }
        else if (btn.dataset.compare) {
          if (!state.original) return;
          state.pinPending = btn.dataset.compare === 'wipe' && state.compare !== 'wipe';
          state.compare = btn.dataset.compare;
          if (state.compare !== 'edited' && !state.original.status) loadPreviewLayer(state, state.original);
        } else if (btn.id === 'library-preview-checker') state.checker = !state.checker;
        else if (btn.id === 'library-preview-hud' && state.isUi) state.hudOn = !state.hudOn;
        syncPreviewToolbar();
      });
      previewElement('hud-preset')?.addEventListener('change', event => {
        if (!previewState) return;
        previewState.hudPreset = event.target.value;
        renderHudMockup(previewState);
      });
      const sourceButton = key => previewElement('compare-group').querySelector('[data-compare="' + key + '"]');
      const compareMenu = previewElement('compare-group');
      window.AtelierCompare?.bind({edited:sourceButton('edited'), original:sourceButton('original'),
        compare:sourceButton('wipe'), range:previewElement('wipe'), menu:compareMenu,
        surfaces:[compareMenu.querySelector('summary')]});
      previewElement('wipe').addEventListener('pointerdown', clearPreviewPin);
      previewElement('wipe').addEventListener('input', event => {
        clearPreviewPin();
        if (!previewState) return;
        previewState.wipe = Number(event.target.value);
        previewElement('frame').style.setProperty('--preview-split', `${previewState.wipe}%`);
        updatePixelReadout();
      });
      previewElement('wipe').addEventListener('change', () => {
        if (previewState?.compare !== 'wipe' || previewElement('frame').hidden) return;
        const wrap = previewElement('wipe-wrap');
        window.AtelierMotion?.choiceDetent?.mark(wrap, wrap.querySelector('.lp-wipe-line'), 'compare-release');
      });
      const stage = previewElement('stage');
      stage.addEventListener('pointermove', event => {
        if (!previewState) return;
        previewState.pointer = { clientX: event.clientX, clientY: event.clientY };
        updatePixelReadout();
      });
      stage.addEventListener('pointerleave', () => {
        if (previewState) previewState.pointer = null;
        updatePixelReadout();
      });
      stage.addEventListener('scroll', () => {
        if (previewState && !previewElement('frame').hidden && previewState.zoom !== 'fit') previewState.pan = previewPan();
        updatePixelReadout();
      }, { passive: true });
      new ResizeObserver(resizePreviewFrame).observe(stage);
      previewElement('retry').addEventListener('click', () => {
        const state = previewState;
        if (!state) return;
        const layers = previewLayers(state);
        const imageMissing = layers.find(layer => layer.status !== 'loaded');
        if (imageMissing) loadPreviewLayer(state, imageMissing, true);
        else {
          for (const layer of layers) layer.pixelError = false;
          renderPreview();
        }
      });
      previewDialog.addEventListener('close', () => {
        if (previewDialog.open || !previewState) return; // A previous close may arrive after cleanup or reopen.
        clearPreview();
        restorePreviewFocus();
      });
      previewDialog.addEventListener('keydown', e => {
        if (e.key === 'Escape') {
          e.stopPropagation();
          if (previewRail.dismiss(true) || e.repeat) e.preventDefault();
          return;
        }
        if ((e.altKey && e.key === 'ArrowLeft') || e.key === 'BrowserBack') {
          e.preventDefault(); e.stopPropagation(); closePreview(e); return;
        }
        // Native Tab can leave the window when artwork has only one stop.
        if (e.key === 'Tab' && !e.altKey && !e.ctrlKey && !e.metaKey &&
            e.target === previewElement('close') && window.AtelierModal?.focusables(previewDialog).length === 1) {
          e.preventDefault();
        }
      });
    }
    clearPreview();
    previewRail.dismiss();
    previewDialog.classList.toggle('is-texture', isTexture);
    previewReturn?.button.removeAttribute('data-preview-active');
    previewOpener = opener;
    const button = opener?.closest?.('button.card[data-library-path]')
      || opener?.parentElement?.querySelector(':scope > button.card[data-library-path]');
    previewDialog.removeAttribute('data-preview-local');
    const item = items.get(button);
    previewReturn = button?.closest('#grid-area') ? {button, key:button.dataset.libraryPath,
      path, kind:item?.file_type || item?.type, previewButton:opener.matches('.library-preview-button'),
      project:window.atelierProject?.()} : null;
    button?.setAttribute('data-preview-active','');

    const img = previewElement('edited').querySelector('img');
    img.alt = label;
    const project = window.atelierProject?.();
    const view = isTexture && path && lastTextureView?.project === project && lastTextureView?.path === path ? lastTextureView : null;
    previewState = {
      project, pan:view?.pan, inspected:!!view,
      isTexture, staticFallback,
      isUi: isTexture && isUiTexture(path),
      hudOn: false,
      hudPreset: '',
      baseCaption: caption || '',
      path: path || '',
      edited: { src, image: img, root: previewElement('edited'), canvas: previewElement('canvas') },
      original: originalSrc ? { src: originalSrc, image: new Image(), root: previewElement('original'),
        canvas: previewElement('original-canvas') } : null,
      channel: 'rgb',
      compare: 'edited',
      zoom: view?.zoom || 'fit',
      wipe: view?.wipe ?? 50,
      checker: false,
      abort: new AbortController(),
    };
    previewElement('wipe').value = String(previewState.wipe);
    previewElement('frame').style.setProperty('--preview-split', previewState.wipe + '%');
    previewElement('actions').replaceChildren();
    previewElement('art-actions').replaceChildren();
    const actionHost = previewElement(isTexture ? 'actions' : 'art-actions');
    for (const act of actions) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'btn';
      btn.textContent = act.label;
      btn.addEventListener('click', () => {
        closePreview();
        act.action?.();
      });
      actionHost.append(btn);
    }
    previewElement('title').textContent = label;
    previewElement('path').textContent = path;
    previewElement('art-path').textContent = isTexture ? '' : path;
    previewElement('file').hidden = !path && !actions.length;
    previewCaption(previewState);
    syncPreviewToolbar();
    if (!previewDialog.open) previewDialog.showModal();
    previewElement('stage').scrollTo(0, 0);
    previewElement('close').focus();
    openTextureHandoff(previewState, button, textureOrigin);
    loadPreviewLayer(previewState, previewState.edited);
  }
  function reloadPreviewTexture(gameRel, ver, project) {
    const state = previewState;
    if (!state?.isTexture || !previewDialog?.open || !gameRel) return false;
    const norm = p => String(p || '').replace(/\\/g, '/').replace(/^\/+/, '').toLowerCase();
    if (norm(state.path) !== norm(gameRel)) return false;
    const previewProject = new URL(state.edited.src, document.baseURI).searchParams.get('_project');
    if (project && previewProject && project !== previewProject) return false;
    clearPreviewPeel();
    const stamp = String(ver || Date.now());
    const proj = project || previewProject;
    const query = new URLSearchParams({ game_rel: state.path, ...(proj ? { _project: proj } : {}), _t: stamp });
    const freshSrc = `/api/preview?${query}`;
    // If preview was opened on an unedited game texture before the external save landed,
    // keep that original URL for wipe comparison and promote edited to the project preview.
    if (!state.original && state.edited.src.includes('original=1')) {
      state.original = {
        src: state.edited.src,
        image: new Image(),
        root: previewElement('original'),
        canvas: previewElement('original-canvas'),
      };
    }
    state.edited.pixelAbort?.abort();
    state.edited.pixelGen = (state.edited.pixelGen || 0) + 1;
    state.edited.src = freshSrc;
    state.edited.pixels = null;
    state.edited.channel = null;
    state.edited.pixelError = false;
    state.edited.reading = false;
    state.baseCaption = 'Edited texture · updated live';
    syncPreviewToolbar();
    loadPreviewLayer(state, state.edited, false);
    return true;
  }

  window.addEventListener('atelier:asset-updated', event => {
    const detail = event.detail || {};
    if (detail.game_rel) reloadPreviewTexture(detail.game_rel, detail.ver, detail.project);
  });

  window.AtelierLibraryTools = Object.freeze({init, matches, filter, sort, resetFilters, hasFilters,
    snapshot, restore, capture, resolvePath, restorePosition,
    decorate, ready, supportsPreview, isUiTexture, previewImage, closePreview, reloadPreviewTexture});
})();
