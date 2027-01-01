// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Installed Mods Drawer & Clean-Test Sandbox popover beside Launch game.
(() => {
  'use strict';

  const trigger = document.getElementById('mods-drawer-btn');
  if (!trigger) return;

  let panel = null;
  let open = false;
  let state = null;
  let filterText = '';
  let busy = false;
  let refreshVersion = 0;
  let repairBusy = false;
  let drawerVersion = 0;
  let acknowledgement = null;
  const modRows = new Map();
  const still = matchMedia('(prefers-reduced-motion: reduce), (forced-colors: active)');
  const canAnimate = () => open && !document.hidden && !still.matches && window.AtelierMotionPolicy?.mode() === 'full';

  const currentModName = () => document.getElementById('mod-name-input')?.value.trim()
    || window.atelierProject?.() || '';

  const triggerLabel = document.createElement('span');
  triggerLabel.textContent = 'Mods';
  trigger.prepend(triggerLabel);
  trigger.removeAttribute('aria-haspopup');
  trigger.setAttribute('aria-controls', 'mods-drawer-panel');

  function formatBytes(bytes) {
    if (!bytes || bytes < 1024) return `${bytes || 0} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }

  function updateDot(cleanTest) {
    const dot = trigger.querySelector('.mods-clean-dot');
    const wasHidden = dot?.hidden;
    if (dot) dot.hidden = !cleanTest?.active;
    if (dot && wasHidden && cleanTest?.active && window.AtelierMotion?.isExpressive?.() && window.AtelierMotion?.springs?.frames) {
      const frames = window.AtelierMotion.springs.frames(v => ({
        scale: (0.35 + 0.65 * v).toFixed(4),
      }), {preset: 'bouncy', steps: 18});
      window.AtelierMotion.animate(dot, frames, {duration: 380, easing: 'linear'}, 'clean-dot-pop');
    }
    trigger.title = cleanTest?.active ? 'Installed mods · Clean Test active' : 'Installed mods';
    trigger.setAttribute('aria-label', `Mods${cleanTest?.active ? ' (Clean Test active)' : ''}`);
  }

  function ensurePanel() {
    if (panel) return panel;
    panel = document.createElement('section');
    panel.id = 'mods-drawer-panel';
    panel.setAttribute('aria-labelledby', 'md-title');
    panel.tabIndex = -1;
    panel.hidden = true;
    panel.innerHTML =
      '<div class="md-header">' +
        '<div class="md-title-wrap"><h2 class="md-title" id="md-title">Installed mods</h2><span class="md-count" id="md-count"></span></div>' +
        '<div class="md-head-actions">' +
          '<button type="button" class="md-icon-btn" id="md-refresh" title="Refresh installed mods" aria-label="Refresh installed mods"><i data-lucide="refresh-cw" size="14"></i></button>' +
          '<button type="button" class="md-icon-btn" id="md-open-folder" title="Open mods folder" aria-label="Open mods folder"><i data-lucide="folder-open" size="14"></i></button>' +
        '</div>' +
      '</div>' +
      '<div class="md-maintenance" role="group" aria-label="Mod maintenance">' +
        '<div class="md-notice" id="md-notice" role="status" hidden></div>' +
        '<div class="md-notice" id="md-error" role="alert" hidden></div>' +
        '<div class="md-sandbox" id="md-sandbox" hidden>' +
          '<div class="md-sandbox-copy"><strong></strong><small></small></div>' +
          '<button type="button" class="btn"></button>' +
        '</div>' +
        '<div class="md-repair" id="md-repair" hidden>' +
          '<div class="md-head-actions">' +
            '<button type="button" class="btn" id="md-repair-copies">Repair mods folder</button>' +
            '<span class="muted">Saves copies by default</span>' +
          '</div>' +
          '<details>' +
            '<summary>Check or replace installed mods</summary>' +
            '<p class="muted">Check active mods for conflicting assets and known 11.5 texture moves. Fix and replace backs up each original first.</p>' +
            '<div class="md-head-actions">' +
              '<button type="button" class="btn" id="md-repair-scan">Check texture paths</button>' +
              '<button type="button" class="btn" id="md-repair-run">Fix and replace</button>' +
            '</div>' +
            '<div id="md-repair-status" role="status"></div>' +
            '<div id="md-repair-results"></div>' +
          '</details>' +
        '</div>' +
      '</div>' +
      '<div class="md-search-wrap" id="md-search-wrap" hidden>' +
        '<input type="search" class="md-search" id="md-search" placeholder="Filter installed mods…" aria-label="Filter installed mods">' +
      '</div>' +
      '<div class="md-list" id="md-list" role="group" aria-label="Installed mod switches"></div>';
    // Keep viewport positioning and the menu layer independent of toolbar effects.
    document.body.append(panel);
    window.lucide?.createIcons({ nodes: [panel] });

    panel.querySelector('#md-sandbox button').addEventListener('click', () => {
      const active = state?.clean_test?.active;
      const current = state?.mods?.find(mod => mod.is_current);
      toggleCleanTest(!active, active ? '' : current?.id);
    });
    panel.querySelector('#md-refresh').addEventListener('click', () => {
      showError('');
      refresh();
    });
    panel.querySelector('#md-open-folder').addEventListener('click', async () => {
      showError('');
      try {
        const res = await fetch('/api/mods/open_folder', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: '{}',
        }).then(r => r.json());
        if (!res.ok) throw new Error(res.error || 'Could not open the mods folder.');
      } catch (err) { showError(err.message); }
    });
    panel.querySelector('#md-repair-copies').addEventListener('click', () => {
      closeDrawer();
      window.openRepatcher({ repairFolder: true });
    });
    panel.querySelector('#md-repair-scan').addEventListener('click', () => repairTextures(false));
    panel.querySelector('#md-repair').addEventListener('toggle', event => {
      // At short heights, open each task at its heading so the check status
      // and then the first repair match are visible above the installed filter.
      const section = event.target;
      if (section.matches('#md-repair > details, #md-repair-results > details')) showTask(section);
    }, true);
    panel.querySelector('#md-repair-run').addEventListener('click', () => repairTextures(true));
    panel.querySelector('#md-search').addEventListener('input', event => {
      filterText = event.target.value.trim().toLowerCase();
      render();
    });
    return panel;
  }

  function showTask(section) {
    if (!open || !section.open || !section.isConnected) return;
    const area = panel.querySelector('.md-maintenance');
    if (area.scrollHeight > area.clientHeight) {
      area.scrollTop += section.getBoundingClientRect().top - area.getBoundingClientRect().top - 8;
    }
  }

  function showError(message) {
    const notice = panel.querySelector('#md-error');
    notice.hidden = !message;
    notice.textContent = message;
  }

  function positionPanel() {
    if (!panel) return;
    const rect = trigger.getBoundingClientRect();
    const right = Math.max(12, Math.min(window.innerWidth - rect.right, window.innerWidth - panel.offsetWidth - 12));
    const gap = 6, inset = 8;
    const below = window.innerHeight - rect.bottom - gap - inset;
    const above = rect.top - gap - inset;
    const useAbove = below < 200 && above > below;
    panel.style.top = useAbove ? 'auto' : `${Math.round(rect.bottom + gap)}px`;
    panel.style.bottom = useAbove ? `${Math.round(window.innerHeight - rect.top + gap)}px` : 'auto';
    panel.style.right = `${Math.round(right)}px`;
    panel.style.setProperty('--mods-drawer-room', `${Math.max(0, Math.floor(useAbove ? above : below))}px`);
    panel.dataset.unfoldEdge = useAbove ? 'bottom' : 'top';
  }

  async function refresh(confirmation = null, operation = false) {
    ensurePanel();
    if (busy && !operation) return false;
    const version = ++refreshVersion;
    const list = panel.querySelector('#md-list');
    if (!state) list.innerHTML = '<div class="md-empty">Checking installed mods…</div>';
    try {
      const q = new URLSearchParams({ current_mod: currentModName() });
      const response = await fetch(`/api/mods/installed?${q}`);
      const data = await response.json();
      if (version !== refreshVersion || (busy && !operation)) return;
      if (!response.ok || !data.ok) throw new Error(data.error || 'Could not read the mods folder.');
      const sameFolder = state?.mods_folder === data.mods_folder;
      if (!sameFolder) {
        modRows.clear();
        list.replaceChildren();
      }
      state = data;
      updateDot(data.clean_test);
      const requested = confirmation && confirmation.drawer === drawerVersion &&
        confirmation.folder === state.mods_folder && canAnimate() ? confirmation : null;
      render(requested);
      return true;
    } catch (err) {
      if (version !== refreshVersion || (busy && !operation)) return;
      if (open && (list.contains(document.activeElement) || panel.querySelector('#md-sandbox').contains(document.activeElement))) panel.focus({ preventScroll: true });
      modRows.clear();
      state = null;
      panel.querySelector('#md-count').textContent = '';
      for (const id of ['md-notice', 'md-sandbox', 'md-search-wrap', 'md-repair']) panel.querySelector(`#${id}`).hidden = true;
      list.replaceChildren();
      showError(err.message);
    }
  }

  async function updateMods(path, body, failure, success) {
    if (busy || repairBusy || !state) return;
    cancelAcknowledgement();
    const confirmation = {drawer: drawerVersion, folder: state.mods_folder,
      id: body.id, enabled: body.enabled, clean: body.enable};
    const prior = body.id ? !!state.mods?.find(mod => mod.id === body.id)?.enabled : !!state.clean_test?.active;
    busy = true;
    showError('');
    render();
    try {
      const response = await fetch(path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const res = await response.json();
      if (!response.ok || !res.ok) throw new Error(res.error || failure);
      await refresh(prior !== (body.id ? body.enabled : body.enable) ? confirmation : null, true);
      if (success) window.toast?.(success(res), 'success', 4000);
    } catch (err) {
      await refresh(null, true);
      showError(err.message);
    } finally {
      busy = false;
      render();
    }
  }

  function cancelAcknowledgement() {
    acknowledgement?.cancel();
    acknowledgement = null;
  }

  function confirmCleanTest(action) {
    if (!canAnimate() || !action.getClientRects().length || !action.animate) return;
    cancelAcknowledgement();
    if (window.AtelierMotion?.isExpressive?.() && window.AtelierMotion?.springs?.frames) {
      const frames = window.AtelierMotion.springs.frames(v => ({
        scale: (0.94 + 0.06 * v).toFixed(4),
        translate: `0 ${((1 - v) * 4).toFixed(2)}px`,
      }), {preset: 'bouncy', steps: 20});
      const sandbox = panel?.querySelector('#md-sandbox');
      if (sandbox) window.AtelierMotion.animate(sandbox, frames, {duration: 340, easing: 'linear'}, 'sandbox-bounce');
      const dot = trigger.querySelector('.mods-clean-dot');
      if (dot && !dot.hidden) {
        const dotFrames = window.AtelierMotion.springs.frames(v => ({
          scale: (0.45 + 0.55 * v).toFixed(4),
        }), {preset: 'bouncy', steps: 18});
        window.AtelierMotion.animate(dot, dotFrames, {duration: 360, easing: 'linear'}, 'clean-dot-pop');
      }
      window.AtelierFoley?.toggle?.(!!state?.clean_test?.active);
      return;
    }
    // Movement belongs to this one action, never to the changing list.
    acknowledgement = action.animate([{translate:'0 1.5px'}, {translate:'0 0'}],
      {duration:165, easing:'cubic-bezier(.16,1,.3,1)'});
  }

  function stopIfStill() { if (!canAnimate()) cancelAcknowledgement(); }
  window.addEventListener('atelier:preferences', stopIfStill);
  document.addEventListener('visibilitychange', stopIfStill);
  still.addEventListener('change', stopIfStill);
  window.addEventListener('pagehide', cancelAcknowledgement);

  // Find may land on a row whose switch is locked. Keep that non-toggle
  // destination through a refresh, even if its position in the list changes.
  function modAnchor(row, id) {
    row.tabIndex = -1;
    row.setAttribute('role', 'group');
    row.setAttribute('aria-label', id);
    return row;
  }

  function findInstalledMod(name, folder) {
    // A bundle can own several files. Match the exact relative file from this scan.
    const mod = state?.mods_folder === folder && state?.mods?.find(candidate =>
      candidate.enabled && candidate.files?.some(file =>
        (candidate.folder ? candidate.folder + '/' + file : file) === name));
    if (!mod) {
      showError('This mod is no longer active in the checked folder. Check texture paths again.');
      panel.querySelector('#md-error').scrollIntoView({block: 'nearest'});
      return;
    }
    showError('');
    panel.querySelector('#md-search').value = mod.id;
    filterText = mod.id.toLowerCase();
    render();
    const input = [...panel.querySelectorAll('#md-list input')].find(node => node.dataset.modId === mod.id);
    // Focus the row without toggling the mod, including when the game locks its switch.
    const row = modAnchor(input.closest('.md-row'), mod.id);
    row.focus({preventScroll: true});
    row.scrollIntoView({block: 'center'});
  }

  function findModButton(name, folder, own = false) {
    const find = document.createElement('button');
    find.type = 'button';
    find.className = 'btn';
    find.textContent = own ? 'Find this mod' : 'Find ' + name;
    if (own) find.setAttribute('aria-label', 'Find this mod · ' + name);
    find.addEventListener('click', () => findInstalledMod(name, folder));
    return find;
  }

  function hasConflicts(row) {
    return row.conflicts?.length || row.conflict_refs?.length;
  }

  function repairItem(row, folder, project, result, openNames) {
    const item = document.createElement('li');
    const name = document.createElement('strong');
    name.textContent = row.name;
    item.append(name, document.createElement('br'), row.reason);
    if (hasConflicts(row)) {
      item.append(findModButton(row.name, folder, true));
      window.AtelierJobs.appendRepairConflicts(item, result, row, openNames, (target, conflict) => {
        target.append(findModButton(conflict.name, folder));
        const planned = new Set(conflict.planned_paths);
        const installed = conflict.paths.filter(path => !planned.has(path));
        for (const [label, paths] of [['Installed', installed], ['Planned repair', [...planned]]]) {
          if (!paths.length) continue;
          const assets = document.createElement('code');
          assets.textContent = paths.join('\n');
          target.append(label, assets);
        }
      });
    }
    if (row.backup_path) {
      const backup = document.createElement('button');
      backup.type = 'button';
      backup.className = 'btn';
      backup.textContent = 'Show backup';
      backup.setAttribute('aria-label', 'Show backup for ' + row.name);
      backup.addEventListener('click', async () => {
        showError('');
        try {
          const result = await api('/api/open_export_folder', {
            project, method: 'POST', body: JSON.stringify({select: row.backup_path}),
          });
          if (!result.ok) throw new Error(result.error || 'Could not show the backup.');
        } catch (error) { showError(error.message); }
      });
      item.append(backup);
    }
    if (row.backup) item.append(' Backup · ' + row.backup);
    return item;
  }

  async function repairTextures(replace) {
    if (repairBusy || (replace && (state?.game_running || state?.clean_test?.active))) return;
    repairBusy = true;
    const folder = state.mods_folder;
    const project = window.atelierProject?.();
    const status = panel.querySelector('#md-repair-status');
    const rows = panel.querySelector('#md-repair-results');
    const button = panel.querySelector(replace ? '#md-repair-run' : '#md-repair-scan');
    const restore = document.activeElement === button;
    const keepFocus = () => {
      if (!restore || !open) return;
      if (document.activeElement === document.body && !button.disabled) button.focus({preventScroll: true});
      // A result can be the first thing that overflows the maintenance area.
      // Do not pull someone back if they moved on to search or the list.
      if (document.activeElement === button) showTask(button.closest('details'));
    };
    showError('');
    status.textContent = replace ? 'Checking mods before replacing any files.' : 'Checking installed mods.';
    rows.replaceChildren();
    render();
    if (restore) showTask(button.closest('details'));
    try {
      const result = await window.AtelierJobs.run('/api/mod_repair/texture_paths', {
        project, method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({replace}),
      });
      if (!result.ok) {
        status.textContent = result.error || 'Could not check texture paths.';
        if (!result.cancelled && window.AtelierJobs.repairDiagnostics) {
          rows.append(window.AtelierJobs.repairDiagnostics(result));
        }
        return;
      }
      const changed = result.mods.filter(row => row.status === 'repaired');
      const ready = result.mods.filter(row => row.status === 'repairable');
      const review = result.mods.filter(row => row.status === 'review');
      const previous = result.mods.filter(row => row.already_fixed).length;
      status.textContent = replace
        ? `Checked ${result.checked}. Replaced ${changed.length}. Needs review: ${review.length}.`
        : `Checked ${result.checked}. Candidates: ${ready.length}. Needs review: ${review.length}.`;
      if (previous) status.textContent += ` ${previous} already fixed.`;
      const conflicts = result.mods.filter(hasConflicts).length;
      if (conflicts) status.textContent += conflicts === 1 ? ' 1 mod has conflicts.' : ` ${conflicts} mods have conflicts.`;
      if (result.mods.length) {
        const details = document.createElement('details');
        const heading = document.createElement('summary');
        heading.textContent = 'Repair details';
        details.append(heading);
        const items = [...changed, ...ready, ...review, ...result.mods.filter(row => row.status === 'unchanged')];
        const ul = document.createElement('ul');
        const empty = document.createElement('p');
        empty.textContent = 'No mods match these filters.';
        empty.setAttribute('role', 'status');
        const openNames = new Set();
        const draw = matches => {
          empty.hidden = matches.length > 0;
          ul.hidden = !matches.length;
          ul.replaceChildren();
          for (const row of matches) ul.append(repairItem(row, folder, project, result, openNames));
          ul.scrollTop = 0;
        };
        if (window.AtelierJobs.repairFilters) {
          details.append(window.AtelierJobs.repairFilters(items, draw));
        }
        draw(items);
        details.append(empty, ul);
        rows.append(details);
      }
      // Keep diagnostics reachable without scrolling through hundreds of files.
      if (window.AtelierJobs.repairDiagnostics) rows.prepend(window.AtelierJobs.repairDiagnostics(result));
    } catch (_) {
      status.textContent = 'Could not check texture paths.';
    } finally {
      repairBusy = false;
      await refresh();
      keepFocus();
    }
  }

  function toggleCleanTest(enable, keepMod = '') {
    updateMods('/api/mods/clean_test', { enable, keep_mod: keepMod }, 'Could not update Clean Test.', res => enable
      ? `Clean Test active · ${res.paused} mod${res.paused === 1 ? '' : 's'} paused`
      : 'Restored the previous mod setup.');
  }

  function modRow(id) {
    const row = document.createElement('div');
    row.className = 'md-row';
    row.innerHTML = '<div class="md-meta"><div class="md-name-line"><label class="md-name"></label>' +
      '<span class="md-pill" hidden>This project</span></div><span class="md-sub"></span></div>' +
      '<label class="switch"><input type="checkbox" role="switch"><span class="switch-track"></span></label>';
    const input = row.querySelector('input');
    input.dataset.modId = id;
    input.addEventListener('click', event => {
      event.preventDefault();
      if (busy || repairBusy || input.disabled) return;
      const mod = state?.mods?.find(mod => mod.id === id);
      if (mod) void updateMods('/api/mods/toggle', {id, enabled: !mod.enabled}, 'Could not switch that mod.');
    });
    return {row, input, sw:input.parentElement, name:row.querySelector('.md-name'),
      nameLine:row.querySelector('.md-name-line'), pill:row.querySelector('.md-pill'), sub:row.querySelector('.md-sub')};
  }

  function render(confirmation = null) {
    if (!panel || !state) return;
    const countEl = panel.querySelector('#md-count');
    const notice = panel.querySelector('#md-notice');
    const sandbox = panel.querySelector('#md-sandbox');
    const searchWrap = panel.querySelector('#md-search-wrap');
    const list = panel.querySelector('#md-list');
    const focused = document.activeElement;
    const actionFocused = sandbox.contains(focused);
    const focusedRow = list.contains(focused) && focused.closest('.md-row');
    const modFocused = focusedRow && focusedRow.querySelector('input').dataset.modId;
    const offset = list.dataset.filter === filterText ? list.scrollTop : 0;
    list.dataset.filter = filterText;
    let focusTarget = null;
    const restoreFocus = () => {
      list.scrollTop = offset;
      if (open && focused !== document.activeElement && (actionFocused || modFocused)) {
        (focusTarget && !focusTarget.disabled ? focusTarget : panel).focus({preventScroll: true});
        if (modFocused) focusTarget?.closest('.md-row')?.scrollIntoView({block: 'nearest'});
      }
    };

    countEl.textContent = state.configured ? `${state.enabled_count} of ${state.total_count} active` : 'Not set';
    countEl.classList.toggle('is-unconfigured', !state.configured);
    notice.hidden = !state.game_running;
    if (state.game_running) notice.textContent = 'Close Marvel Rivals, then refresh to switch installed mods.';

    if (!state.configured || !state.exists) {
      sandbox.hidden = true;
      modRows.clear();
      panel.querySelector('#md-repair').hidden = true;
      searchWrap.hidden = true;
      list.innerHTML = '';
      const empty = document.createElement('div');
      empty.className = 'md-empty';
      empty.dataset.emptyArt = 'mods';
      empty.textContent = state.configured
        ? 'Your configured mods folder does not exist yet. Export and install a mod to create it.'
        : 'Set your Marvel Rivals mods folder in Settings to manage installed mods here.';
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'btn';
      btn.textContent = 'Open Settings';
      btn.addEventListener('click', () => {
        closeDrawer();
        window.openPaths?.({field: 'setup-mods', opener: document.getElementById('mods-drawer-btn')});
      });
      empty.append(btn);
      list.append(empty);
      restoreFocus();
      return;
    }

    const clean = state.clean_test;
    const mods = state.mods || [];
    panel.querySelector('#md-repair').hidden = !mods.some(mod => mod.enabled);
    panel.querySelector('#md-repair-copies').disabled = busy || repairBusy;
    panel.querySelector('#md-repair-scan').disabled = busy || repairBusy;
    panel.querySelector('#md-repair-run').disabled = busy || repairBusy || !!state.game_running || !!clean?.active;
    const current = mods.find(mod => mod.is_current);
    sandbox.hidden = !clean?.active && !mods.some(mod => mod.enabled && mod !== current);
    sandbox.classList.toggle('is-active', !!clean?.active);
    if (!sandbox.hidden) {
      const title = sandbox.querySelector('strong');
      const sub = sandbox.querySelector('small');
      const action = sandbox.querySelector('button');
      action.className = clean?.active ? 'btn primary' : 'btn';
      action.disabled = repairBusy || !!state.game_running;
      action.setAttribute('aria-disabled', String(busy));
      if (actionFocused) focusTarget = action;
      if (clean?.active) {
        const pausedCount = (clean.paused_ids || []).length;
        title.textContent = clean.pending ? 'Clean Test was interrupted' : 'Clean Test active';
        sub.textContent = clean.pending
          ? 'Restore your previous setup before trying again.'
          : `${pausedCount} mod${pausedCount === 1 ? '' : 's'} paused${clean.keep_mod ? ` · testing ${clean.keep_mod}` : ''}. Restore your setup to switch individual mods.`;
        action.textContent = 'Restore setup';
      } else {
        title.textContent = current ? 'Test this mod on its own' : 'Test with mods paused';
        sub.textContent = current
          ? `Temporarily keeps only ${current.name} enabled. Restore your previous setup when finished.`
          : 'Temporarily pauses enabled mods. Restore your previous setup when finished.';
        action.textContent = current ? 'Pause other mods' : 'Pause mods';
      }
      if (confirmation?.clean === !!clean?.active && !clean?.pending) confirmCleanTest(action);
    }

    searchWrap.hidden = mods.length < 6 && !filterText;
    const visible = filterText
      ? mods.filter(m => m.id.toLowerCase().includes(filterText) || m.name.toLowerCase().includes(filterText))
      : mods;

    const keys = new Set(visible.map(mod => mod.id));
    for (const [id, parts] of modRows) {
      if (!keys.has(id)) {
        parts.row.remove();
        modRows.delete(id);
      }
    }
    if (!visible.length) {
      if (!list.querySelector('.md-empty')) list.replaceChildren(Object.assign(document.createElement('div'), {className:'md-empty'}));
      const empty = list.querySelector('.md-empty');
      empty.dataset.emptyArt = mods.length ? 'search' : 'mods';
      empty.textContent = mods.length ? 'No installed mods match that filter.' : 'No mods found in your ~mods folder yet.';
      restoreFocus();
      return;
    }
    list.querySelector('.md-empty')?.remove();

    for (const [index, mod] of visible.entries()) {
      if (!modRows.has(mod.id)) modRows.set(mod.id, modRow(mod.id));
      const parts = modRows.get(mod.id);
      const {row,name,nameLine,pill,sub,sw,input} = parts;
      row.classList.toggle('is-disabled', !mod.enabled);
      const value = !!mod.enabled;
      const changed = input.checked !== value;
      if (changed) {
        const confirmed = confirmation?.id === mod.id && confirmation.enabled === value;
        row.classList.toggle('md-toggle-confirmed', confirmed);
        if (confirmed) window.AtelierFoley?.toggle?.(value);
      }
      input.id = name.htmlFor = 'md-mod-toggle-' + index;
      if (parts.label !== mod.name) {
        if (window.AtelierFileLabel) window.AtelierFileLabel(name, mod.name);
        else name.textContent = mod.name;
        parts.label = mod.name;
      }
      nameLine.title = mod.id;
      pill.hidden = !mod.is_current;
      const detail = `${mod.kind} · ${formatBytes(mod.size_bytes)}${mod.folder ? ` · ${mod.folder}` : ''}${mod.partial ? ' · Partly enabled' : ''}`;
      if (sub.textContent !== detail) sub.textContent = detail;
      sub.title = detail;
      sw.title = mod.enabled ? `Disable ${mod.name}` : `Enable ${mod.name}`;
      input.checked = value;
      input.disabled = repairBusy || !!state.game_running || !!clean?.active;
      input.setAttribute('aria-label', mod.folder ? `${mod.name} in ${mod.folder}` : mod.name);
      input.setAttribute('aria-disabled', String(busy || input.disabled));
      if (modFocused === mod.id) {
        focusTarget = focused === focusedRow || input.disabled ? modAnchor(row, mod.id) : input;
      }
      if (list.children[index] !== row) list.insertBefore(row, list.children[index] || null);
    }
    restoreFocus();
  }

  function openDrawer() {
    ensurePanel();
    if (open) return;
    open = true; drawerVersion++;
    trigger.setAttribute('aria-expanded', 'true');
    panel.hidden = false;
    panel.inert = false;
    positionPanel();
    panel.focus({ preventScroll: true });
    window.AtelierMotion?.unfold?.(panel, panel.dataset.unfoldEdge);
    window.AtelierFoley?.pop?.();
    refresh();
  }

  function closeDrawer() {
    if (!open || !panel) return;
    open = false; drawerVersion++;
    cancelAcknowledgement();
    trigger.setAttribute('aria-expanded', 'false');
    panel.inert = true;
    if (window.AtelierMotion?.fold) {
      window.AtelierMotion.fold(panel, panel.dataset.unfoldEdge, () => { if (!open) panel.hidden = true; });
    } else {
      panel.hidden = true;
    }
  }

  trigger.addEventListener('click', event => {
    event.stopPropagation();
    if (open) closeDrawer(); else openDrawer();
  });

  document.addEventListener('click', event => {
    if (!open || !panel) return;
    const path = event.composedPath();
    if (path.includes(panel) || path.includes(trigger)) return;
    closeDrawer();
  });

  document.addEventListener('keydown', event => {
    if (open && !event.defaultPrevented && event.key === 'Escape') {
      event.preventDefault();
      closeDrawer();
      trigger.focus();
    }
  });

  document.addEventListener('focusin', event => {
    if (open && !panel.contains(event.target) && !trigger.contains(event.target)) closeDrawer();
  });

  window.addEventListener('resize', () => { if (open) positionPanel(); });

  // Quietly check clean-test badge on load so the dot stays visible across restarts.
  updateDot(null);
  fetch('/api/mods/installed').then(r => r.json()).then(d => {
    if (!refreshVersion) updateDot(d?.clean_test);
  }).catch(() => {});

  window.AtelierModsDrawer = Object.freeze({ open: openDrawer, close: closeDrawer, refresh });
})();
