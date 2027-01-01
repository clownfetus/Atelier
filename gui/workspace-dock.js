// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Workspace Mod tray. Every slot is a saved edit in the active project;
// the tray in app.js stays the one source of edits, selection, Restore and the export review.
(() => {
  const $ = id => document.getElementById(id);
  const changes = new Map();          // Completed swatches only, by project, mounted path and revision
  const visible = new Set(), comparisons = new WeakMap();
  const restored = new Set();         // edits Restore removed, so their Undo can refresh the stage
  let reading = false, project = '', rendered = false;
  let departures = [], nextCheckId = 0;

  const tray = () => window.AtelierModTray;

  function syncReview(included = tray()?.items().some(item => item.selected)) {
    $('workspace-review').disabled = !included || !!window.AtelierExportReview?.isBusy?.();
  }
  const costume = item => [item.char_name, item.skin_name].filter(Boolean).join(' / ');
  const label = item => item.file_type === 'material' ? window.AtelierViewport?.label?.(item.name) || item.name : item.name;
  const kind = {texture:'Texture', material:'Colours', mesh:'Model', vfx:'Effect', curve:'Curve'};
  const version = item => JSON.stringify([item.game_rel, item.mtime, item.preview_version, item.selected, item.file_type, item.name, item.char_name, item.skin_name]);

  // The native reader is serial. Only *visible* live slots compete for the next
  // read; a hidden dock or a replaced row never leaves work in a promise chain.
  const shown = () => !document.hidden && !$('workspace').hidden && !$('workspace-stage')?.hidden;
  const visibility = new IntersectionObserver(entries => {
    for (const {target, isIntersecting} of entries) {
      if (isIntersecting && comparisons.has(target)) visible.add(target);
      else visible.delete(target);
    }
    readVisible();
  });
  function forgetComparison(row) {
    if (!comparisons.has(row)) return;
    visibility.unobserve(row);
    visible.delete(row);
    comparisons.delete(row);
  }
  async function readVisible() {
    if (reading || !shown()) return;
    reading = true;
    try {
      for (const row of visible) {
        if (!shown() || project !== window.atelierProject?.()) break;
        const job = comparisons.get(row);
        if (!row.isConnected || !job || job.origin !== project) { forgetComparison(row); continue; }
        const {origin, path, key, draw} = job;
        let colours = changes.get(key);
        if (!colours) {
          try {
            const response = await window.atelierFetch('/api/material_changes?game_rel=' + encodeURIComponent(path), {}, origin);
            const data = await response.json();
            if (data.ok && Array.isArray(data.changes)) {
              colours = data.changes;
              changes.set(key, colours);
              if (changes.size > 1024) changes.delete(changes.keys().next().value);
            }
          } catch (_) { /* An unavailable comparison leaves the saved edit and its controls intact. */ }
        }
        if (row.isConnected && comparisons.get(row) === job && project === origin &&
            origin === window.atelierProject?.()) draw(colours);
        forgetComparison(row);
      }
    } finally { reading = false; }
  }
  document.addEventListener('visibilitychange', readVisible);

  function swatch(colour, title) {
    const chip = document.createElement('span');
    chip.className = 'workspace-swatch' + (colour ? '' : ' workspace-swatch--none');
    if (colour) chip.style.background = colour;
    chip.title = title;
    return chip;
  }

  function visual(item, row) {
    const frame = document.createElement('span'), host = document.createElement('span');
    frame.className = 'workspace-slot-visual'; frame.setAttribute('aria-hidden', 'true');
    host.className = 'workspace-slot-art'; frame.append(host);
    if (item.file_type === 'material') {
      const draw = list => {
        if (!list?.length) { host.textContent = list ? 'Settings' : ''; return; }
        const [first] = list;
        const arrow = document.createElement('span'); arrow.className = 'workspace-swatch-arrow'; arrow.textContent = '→';
        host.replaceChildren(swatch(first.before, `${first.name}: ${first.before || 'not in the original'}`), arrow,
          swatch(first.after, `${first.name}: ${first.after}`));
        if (list.length > 1) {
          const more = document.createElement('span'); more.className = 'workspace-swatch-more'; more.textContent = '+' + (list.length - 1);
          host.append(more);
        }
        host.closest('li')?.setAttribute('data-changes', String(list.length));
      };
      const key = JSON.stringify([project, item.game_rel, item.mtime, item.preview_version]);
      comparisons.set(row, {origin:project, path:item.game_rel, key, draw});
      visibility.observe(row);
      return frame;
    }
    const url = tray()?.preview(item);
    if (url) {
      const image = document.createElement('img'); image.alt = ''; image.loading = 'lazy'; image.src = url;
      image.onerror = () => image.remove();
      host.append(image);
    }
    return frame;
  }

  function slot(item) {
    const li = document.createElement('li');
    li.className = 'workspace-slot' + (item.selected ? '' : ' workspace-slot--left-out');
    li.dataset.token = item.token; li.dataset.gameRel = item.game_rel; li.dataset.fileType = item.file_type;
    li.dataset.savedVersion = String(item.mtime || '');
    li.dataset.slotVersion = version(item);
    const check = document.createElement('input');
    check.type = 'checkbox'; check.className = 'workspace-slot-check';
    check.id = 'workspace-slot-check-' + (++nextCheckId);
    check.checked = !!item.selected;
    check.title = item.selected ? 'Included in mod — untick to leave out' : 'Left out of mod — tick to include';
    check.setAttribute('aria-label', `Include ${label(item)} in mod`);
    check.onchange = () => tray()?.toggleSelected?.(item.token);
    const text = document.createElement('label'); text.className = 'workspace-slot-text';
    text.htmlFor = check.id;
    const name = document.createElement('strong');
    if (window.AtelierFileLabel && item.name === label(item)) window.AtelierFileLabel(name, item.name);
    else name.textContent = label(item);
    const sub = document.createElement('span');
    sub.textContent = [kind[item.file_type] || 'Edit', costume(item), item.selected ? '' : 'Not in the mod'].filter(Boolean).join(' · ');
    text.append(name, sub);
    const restore = document.createElement('button');
    restore.className = 'at-btn at-btn--quiet workspace-restore'; restore.type = 'button'; restore.textContent = 'Restore';
    restore.setAttribute('aria-label', `Restore ${label(item)} to the original`);
    restore.onclick = () => restoreSlot(item);
    li.append(check, visual(item, li), text, restore);
    return li;
  }

  async function restoreSlot(item) {
    const origin = window.atelierProject?.();
    const viewport = window.AtelierViewport;
    if (viewport?.hasPendingEdits?.()) {
      $('workspace-dock-status').textContent = 'Save or revert your colour changes before restoring.';
      viewport.focusPendingEdits(); return;
    }
    if (!(await tray()?.restore(item.token))) return;
    if (origin!==window.atelierProject?.()) return;
    restored.add(item.game_rel);
    viewport?.reloadMaterials?.();
  }

  function render(event) {
    const quietPath = event?.detail?.quietTrayPath;
    const active = window.atelierProject?.() || '';
    const sameProject = rendered && active === project;
    const animate = sameProject && shown();
    rendered = true;
    departures.forEach(dispose => dispose()); departures = [];
    if (active !== project) { project = active; restored.clear(); }
    const items = (tray()?.items() || []).sort((a, b) =>
      costume(a).localeCompare(costume(b)) || label(a).localeCompare(label(b)));
    const back = [...restored].filter(rel => items.some(item => item.game_rel === rel));
    if (back.length) { back.forEach(rel => restored.delete(rel)); window.AtelierViewport?.reloadMaterials?.(); }

    const list = $('workspace-dock-list');
    const focused = document.activeElement;
    const token = focused?.closest('.workspace-slot')?.dataset.token;
    const control = ['workspace-slot-check', 'workspace-restore'].find(name => focused?.classList.contains(name));
    const tokens = new Set(items.map(item => item.token));
    const previous = new Map([...list.children].map(row => [row.dataset.token, {
      row, rect:animate && !tokens.has(row.dataset.token) ? row.getBoundingClientRect() : null,
    }]));
    const added = [];
    const slots = items.map(item => {
      const before = sameProject ? previous.get(item.token) : undefined;
      if (before?.row.dataset.slotVersion === version(item)) return before.row;
      const next = slot(item);
      if (animate && item.game_rel !== quietPath && (!before || before.row.dataset.savedVersion !== next.dataset.savedVersion)) added.push({row: next, fresh: !before});
      return next;
    });
    const kept = new Set(slots);
    for (const {row} of previous.values()) {
      if (kept.has(row)) continue;
      forgetComparison(row);
      row.remove();
    }
    let cursor = list.firstElementChild;
    for (const row of slots) {
      if (row !== cursor) list.insertBefore(row, cursor);
      cursor = row.nextElementSibling;
    }
    if (animate && token && control && document.activeElement !== focused)
      list.querySelector(`[data-token="${CSS.escape(token)}"] .${control}`)?.focus({preventScroll: true});

    const included = items.filter(item => item.selected).length, count = $('workspace-dock-count');
    if (window.AtelierPolish) window.AtelierPolish.count(count, items.length); else count.textContent = String(items.length);
    count.setAttribute('aria-label', `${items.length} edit${items.length === 1 ? '' : 's'}`);
    $('workspace-dock').classList.toggle('empty', !items.length);
    $('workspace-dock-status').textContent = items.length
      ? `${included} of ${items.length} included` : 'Save a colour change and it collects here.';
    syncReview(included);
    if (animate) {
      for (const entry of previous.values()) if (entry.rect)
        departures.push(window.AtelierPolish?.foldAway(entry.row, entry.rect, $('workspace')) || (() => {}));
      for (const {row, fresh} of added) {
        const rel = row.dataset.gameRel || '';
        const hasFlight = rel && document.querySelector(`[data-asset-flight][data-destination="${CSS.escape(rel)}"]`);
        if (!hasFlight) window.AtelierPolish?.seat(row, fresh, {
          thumb: row.querySelector('.workspace-slot-visual'), parts: row.querySelectorAll('.workspace-slot-check, .workspace-slot-text, .workspace-restore'), horizontal: true,
        });
      }
    }
  }

  $('workspace-review').onclick = () => tray()?.review();
  document.addEventListener('atelier:export-review', () => syncReview());
  window.addEventListener('atelier:project-assets', render);
  render();
})();
