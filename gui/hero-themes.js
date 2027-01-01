// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Look Presets & One-Click Hero Colour Theme modal.
(() => {
  'use strict';

  let dialog = null;
  let session = null;
  let looks = [];
  let targets = [];
  let activeLookId = '24k-gold';
  let swatches = { primary: '#e2b857', secondary: '#1c1d24', accent: '#fff0b3', energy: '#ffbe44' };
  const currentProject = () => window.atelierProject?.() || '';
  const isCurrent = candidate => !!candidate && candidate === session &&
    dialog.open && candidate.project === currentProject();
  const isReady = candidate => isCurrent(candidate) && candidate.phase === 'ready';

  async function request(candidate, path, options, fallback) {
    const fetchFn = window.atelierFetch || fetch;
    const response = await fetchFn(path, options, candidate.project);
    const data = await response.json();
    if (!response.ok || !data?.ok) {
      const error = new Error(data?.error || fallback);
      error.skipped = data?.skipped;
      throw error;
    }
    return data;
  }

  const SWATCH_META = [
    ['primary', 'Primary'],
    ['secondary', 'Secondary'],
    ['accent', 'Accent / trim'],
    ['energy', 'Energy / VFX'],
  ];

  function ensureDialog() {
    if (dialog) return dialog;
    dialog = document.createElement('dialog');
    dialog.id = 'hero-theme-dialog';
    dialog.setAttribute('aria-labelledby', 'ht-title');
    dialog.innerHTML =
      '<div class="ht-head">' +
        '<div><h2 id="ht-title">Looks &amp; themes</h2><p>Save a look to reuse its colours. Apply a theme to change the selected assets in this project.</p></div>' +
        '<button type="button" class="sb-clear" id="ht-close" title="Close"><i data-lucide="x" size="16"></i></button>' +
      '</div>' +
      '<div class="ht-body">' +
        '<section><h3 class="ht-section-title">1. Choose a look</h3><div class="ht-looks-grid" id="ht-looks"></div></section>' +
        '<section>' +
          '<h3 class="ht-section-title">2. Fine-tune palette</h3>' +
          '<div class="ht-swatches" id="ht-swatches"></div>' +
          '<div class="ht-save-row">' +
            '<input type="text" id="ht-custom-name" maxlength="48" placeholder="Name these colours to save as a reusable look…" aria-label="Custom look name">' +
            '<button type="button" class="btn" id="ht-save-look">Save look</button>' +
          '</div>' +
        '</section>' +
        '<section>' +
          '<h3 class="ht-section-title" id="ht-targets-title">3. Review matching assets</h3>' +
          '<details id="ht-skipped" hidden><summary>Skipped assets</summary><ul></ul></details>' +
          '<div class="ht-targets" id="ht-targets"></div>' +
        '</section>' +
      '</div>' +
      '<div class="ht-foot">' +
        '<span class="ht-status" id="ht-status" role="status"></span>' +
        '<div class="ht-foot-actions">' +
          '<button type="button" class="btn" id="ht-cancel">Cancel</button>' +
          '<button type="button" class="btn primary" id="ht-apply">Apply theme</button>' +
        '</div>' +
      '</div>';
    document.body.append(dialog);
    window.lucide?.createIcons({ nodes: [dialog] });

    const close = () => { if (session?.phase !== 'applying' && !dialog.hasAttribute('data-north-answer') && dialog.open) dialog.close(); };
    dialog.querySelector('#ht-close').addEventListener('click', close);
    dialog.querySelector('#ht-cancel').addEventListener('click', close);
    dialog.addEventListener('click', e => { if (e.target === dialog) close(); });
    dialog.addEventListener('cancel', e => { if (session?.phase === 'applying') e.preventDefault(); });
    dialog.addEventListener('close', () => {
      if (dialog.open) return;
      const opener = session?.opener;
      session = null;
      if (opener?.isConnected) opener.focus();
    });

    dialog.querySelector('#ht-save-look').addEventListener('click', saveLook);
    dialog.querySelector('#ht-apply').addEventListener('click', applySelected);
    return dialog;
  }

  function renderSwatches() {
    const host = dialog.querySelector('#ht-swatches');
    host.replaceChildren();
    for (const [key, label] of SWATCH_META) {
      const box = document.createElement('label');
      box.className = 'ht-swatch-field';
      const cap = document.createElement('span');
      cap.textContent = label;
      const row = document.createElement('div');
      row.className = 'ht-swatch-row';
      const input = document.createElement('input');
      input.type = 'color';
      input.value = swatches[key];
      input.setAttribute('aria-label', `${label} colour`);
      const hex = document.createElement('span');
      hex.className = 'ht-swatch-hex';
      hex.textContent = swatches[key];
      input.addEventListener('input', () => {
        swatches[key] = input.value.toLowerCase();
        hex.textContent = swatches[key];
        activeLookId = '';
        renderLooks();
      });
      row.append(input, hex);
      box.append(cap, row);
      host.append(box);
    }
  }

  function renderLooks() {
    const grid = dialog.querySelector('#ht-looks');
    grid.replaceChildren();
    for (const look of looks) {
      const option = document.createElement('div');
      option.className = 'ht-look';
      const card = document.createElement('button');
      card.type = 'button';
      card.className = 'ht-look-card';
      card.setAttribute('aria-pressed', String(look.id === activeLookId));
      const stripes = document.createElement('div');
      stripes.className = 'ht-stripes';
      for (const k of ['primary', 'secondary', 'accent', 'energy']) {
        const s = document.createElement('span');
        s.style.background = look[k];
        stripes.append(s);
      }
      const name = document.createElement('span');
      name.className = 'ht-look-name';
      name.textContent = look.name;
      const desc = document.createElement('span');
      desc.className = 'ht-look-desc';
      desc.textContent = look.description || '';
      card.append(stripes, name, desc);
      card.addEventListener('click', () => {
        activeLookId = look.id;
        swatches = { primary: look.primary, secondary: look.secondary, accent: look.accent, energy: look.energy };
        window.AtelierAIMotion?.lookSweep?.(dialog?.querySelector('.ht-head'), [look.primary, look.secondary, look.accent, look.energy]);
        for (const button of grid.querySelectorAll('.ht-look-card')) {
          button.setAttribute('aria-pressed', String(button === card));
        }
        renderSwatches();
      });
      option.append(card);
      if (!look.builtin) {
        const del = document.createElement('button');
        del.type = 'button';
        del.className = 'ht-look-del';
        del.title = `Remove ${look.name}`;
        del.setAttribute('aria-label', del.title);
        del.textContent = '×';
        del.addEventListener('click', () => deleteLook(look, del));
        option.append(del);
      }
      grid.append(option);
    }
  }

  function syncApplyCount() {
    const checked = targets.filter(t => t.checked).length;
    const applyBtn = dialog.querySelector('#ht-apply');
    const title = dialog.querySelector('#ht-targets-title');
    if (title) title.textContent = `3. Review matching assets (${checked} of ${targets.length} selected)`;
    const ready = isReady(session);
    const applying = session?.phase === 'applying';
    dialog.querySelector('.ht-body').inert = applying || session?.phase === 'saving-look';
    dialog.querySelector('#ht-save-look').disabled = !ready;
    if (applyBtn) {
      applyBtn.disabled = !ready || checked === 0;
      applyBtn.textContent = applying ? 'Applying…' : checked ? `Apply theme (${checked})` : 'Select an asset';
    }
  }

  function renderTargets() {
    const host = dialog.querySelector('#ht-targets');
    host.replaceChildren();
    if (!targets.length) {
      host.textContent = 'Open a costume in Recolour costume or edit at least one material, VFX or curve in this project to apply a theme.';
      syncApplyCount();
      return;
    }
    const groups = new Map();
    for (const item of targets) {
      if (!groups.has(item.group)) groups.set(item.group, []);
      groups.get(item.group).push(item);
    }
    for (const [groupName, items] of groups) {
      const wrap = document.createElement('div');
      const head = document.createElement('div');
      head.className = 'ht-group-head';
      head.textContent = groupName;
      wrap.append(head);
      for (const item of items) {
        const row = document.createElement('label');
        row.className = 'ht-target-row';
        const left = document.createElement('span');
        left.className = 'ht-target-left';
        const cb = document.createElement('input');
        cb.type = 'checkbox';
        cb.checked = !!item.checked;
        cb.addEventListener('change', () => { item.checked = cb.checked; syncApplyCount(); });
        const name = document.createElement('span');
        name.className = 'ht-target-name';
        name.textContent = item.name;
        name.title = item.game_rel;
        left.append(cb, name);
        row.append(left);
        if (item.shared) {
          const tag = document.createElement('span');
          tag.className = 'ht-shared-tag';
          tag.textContent = 'Shared';
          tag.title = 'Shared across multiple costumes — unchecked by default';
          row.append(tag);
        }
        wrap.append(row);
      }
      host.append(wrap);
    }
    syncApplyCount();
  }

  function finishWrite(active, ...choices) {
    if (!isCurrent(active)) return;
    active.phase = 'ready';
    syncApplyCount();
    // Making the form inert releases focus. Respect a move to Close or Cancel.
    if (document.activeElement === document.body || document.activeElement === dialog) {
      choices.find(node => node?.isConnected && !node.disabled)?.focus();
    }
  }

  async function saveLook() {
    const active = session;
    if (!isReady(active)) return;
    const input = dialog.querySelector('#ht-custom-name');
    const name = input.value.trim();
    const status = dialog.querySelector('#ht-status');
    if (!name) { status.textContent = 'Enter a name to save this look.'; input.focus(); return; }
    status.textContent = 'Saving look…';
    active.phase = 'saving-look';
    syncApplyCount();
    try {
      const res = await request(active, '/api/themes/looks', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, ...swatches }),
      }, 'Could not save look.');
      if (!isCurrent(active)) return;
      looks = res.looks || looks;
      activeLookId = looks.find(l => l.name.toLowerCase() === name.toLowerCase())?.id || '';
      input.value = '';
      renderLooks();
      status.textContent = `Saved “${name}” to this project’s looks.`;
    } catch (err) {
      if (isCurrent(active)) status.textContent = err.message;
    } finally {
      finishWrite(active, input.value ? input : dialog.querySelector('.ht-look-card[aria-pressed="true"]'), input);
    }
  }

  async function deleteLook({id, name}, trigger) {
    const active = session;
    if (!isReady(active)) return;
    const confirmed = await window.AtelierDialog.confirm({
      title: 'Remove look?', body: `Remove “${name}” from this project’s presets? Applied colours will stay as they are.`,
      confirmLabel: 'Remove look', tone: 'danger', owner: dialog.querySelector('.ht-body'),
    });
    if (!confirmed || !isReady(active)) return;
    active.phase = 'saving-look';
    const status = dialog.querySelector('#ht-status');
    status.textContent = 'Removing look…';
    syncApplyCount();
    try {
      const res = await request(active, '/api/themes/looks/delete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id }),
      }, 'Could not remove look.');
      if (!isCurrent(active)) return;
      looks = res.looks || [];
      if (activeLookId === id) activeLookId = '';
      renderLooks();
      status.textContent = `Removed “${name}”. Applied colours are unchanged.`;
    } catch (err) {
      if (isCurrent(active)) status.textContent = err.message;
    } finally {
      finishWrite(active, trigger, dialog.querySelector('.ht-look-card[aria-pressed="true"]'),
        dialog.querySelector('.ht-look-card'), dialog.querySelector('#ht-custom-name'));
    }
  }

  function showSkipped(reasons = []) {
    const details = dialog.querySelector('#ht-skipped');
    const rows = reasons.map(reason => {
      const row = document.createElement('li');
      row.textContent = reason;
      return row;
    });
    details.querySelector('ul').replaceChildren(...rows);
    details.hidden = !rows.length;
    details.open = !!rows.length;
  }

  async function applySelected() {
    const active = session;
    const chosen = targets.filter(t => t.checked);
    if (!isReady(active) || !chosen.length) return;
    active.phase = 'applying';
    const status = dialog.querySelector('#ht-status');
    showSkipped();
    status.textContent = `Applying theme to ${chosen.length} asset${chosen.length === 1 ? '' : 's'}…`;
    syncApplyCount();
    try {
      const res = await request(active, '/api/themes/apply', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ targets: chosen, theme: swatches }),
      }, 'Could not apply theme.');
      if (res.applied_count > 0) window.AtelierMaterialBall?.invalidate(active.project);
      if (!isCurrent(active)) return;
      window.loadSidebar?.();
      window.AtelierViewport?.reloadMaterials?.();
      if (res.skipped?.length) {
        const done = new Set((res.applied || []).map(row => row.game_rel));
        for (const target of chosen) if (done.has(target.game_rel)) target.checked = false;
        renderTargets();
        showSkipped(res.skipped);
        status.textContent = `Applied to ${res.applied_count} of ${chosen.length} assets. Review the skipped assets before retrying.`;
        dialog.querySelector('#ht-cancel').textContent = 'Close';
        return;
      }
      window.toast?.(`Applied theme to ${res.applied_count} asset${res.applied_count === 1 ? '' : 's'}`, 'success', 4500);
      const opener = active.opener;
      dialog.close();
      if (opener?.isConnected) window.AtelierPolish?.confirmAction?.(opener);
    } catch (err) {
      if (!isCurrent(active)) return;
      status.textContent = err.message;
      showSkipped(err.skipped);
    } finally {
      finishWrite(active, dialog.querySelector('#ht-skipped:not([hidden]) summary'), dialog.querySelector('#ht-apply'));
    }
  }

  async function open({ skinId = window.AtelierViewport?.workspaceSkinId?.() || '', heroId = '' } = {}, triggerEl) {
    ensureDialog();
    if (isCurrent(session) && session.phase === 'applying') return;
    const active = { project: currentProject(), opener: triggerEl || document.activeElement, phase: 'loading' };
    session = active;
    looks = [];
    targets = [];
    const status = dialog.querySelector('#ht-status');
    const targetList = dialog.querySelector('#ht-targets');
    dialog.querySelector('#ht-cancel').textContent = 'Cancel';
    showSkipped();
    status.textContent = 'Loading presets and matching assets…';
    targetList.textContent = 'Scanning costume materials and VFX…';
    renderLooks();
    dialog.querySelector('#ht-swatches').replaceChildren();
    dialog.querySelector('#ht-custom-name').value = '';
    dialog.querySelector('.ht-body').scrollTop = 0;
    syncApplyCount();
    if (!dialog.open) dialog.showModal();
    try {
      const [looksRes, propRes] = await Promise.all([
        request(active, '/api/themes/looks', {}, 'Could not load look presets.'),
        request(active, '/api/themes/propose', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ skin_id: skinId, hero_id: heroId }),
        }, 'Could not load matching assets.'),
      ]);
      if (!isCurrent(active)) return;
      looks = looksRes.looks || [];
      targets = propRes.targets || [];
      if (looks.length && !looks.some(l => l.id === activeLookId)) {
        activeLookId = looks[0].id;
        swatches = { primary: looks[0].primary, secondary: looks[0].secondary, accent: looks[0].accent, energy: looks[0].energy };
      }
      active.phase = 'ready';
      renderLooks();
      renderSwatches();
      renderTargets();
      status.textContent = 'All theme changes can be reverted individually in the Mod tray.';
    } catch (err) {
      if (!isCurrent(active)) return;
      active.phase = 'error';
      targetList.textContent = 'Matching assets could not be loaded.';
      status.textContent = err.message;
      syncApplyCount();
    }
  }

  document.getElementById('workspace-themes')?.addEventListener('click', event => open({}, event.currentTarget));

  window.AtelierHeroThemes = Object.freeze({ open });
})();
