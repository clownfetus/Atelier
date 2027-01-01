// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// One-click D/S processing; shared S targets ask for a D map instead of guessing.
(() => {
  'use strict';
  const button = document.getElementById('process-s-maps'), wrap = document.getElementById('process-s-maps-wrap');
  const hint = document.getElementById('process-s-maps-hint');
  const eligible = item => item.file_type === 'texture' && /_d$/i.test(item.game_rel);
  const PAIRING = 'Recolours each S map from the D map in its folder (bicubic resize, Color blend at 100%; S size and alpha are kept). Keep both the D and S maps ticked in your Mod tray so the mod ships them together.';
  wrap.title = hint.textContent = PAIRING;
  let busy = false, hasDiffuse = false, plan = null, project = '', overlay, panel, rows, status, applyButton;
  const el = (tag, text, cls) => window.AtelierJobDialogs.el(tag, text, cls);
  // While S maps are planned or processed, the Mod tray's progress area shows the texture loader (D16),
  // as it does while an asset is prepared for editing. It reports the wait only: the result is the
  // existing toast. Planning hands straight to processing, so the row carries on across that step.
  let trayRow = null, trayDrop = 0;
  function trayWork() {
    clearTimeout(trayDrop);
    if (busy && !trayRow) {
      try { trayRow = window.trayProgress?.('Processing S maps…', project, {asset: 'texture'}) || null; }
      catch (_) { trayRow = null; }
    } else if (!busy && trayRow) {
      trayDrop = setTimeout(() => { if (!busy) { trayRow?.remove(); trayRow = null; } }, 0);
    }
  }
  function setBusy(value) {
    busy = value; trayWork(); button.disabled = busy || !hasDiffuse;
    wrap.hidden = !hasDiffuse;
    button.textContent = busy ? 'Processing S maps…' : 'Process S maps';
    if (applyButton) applyButton.disabled = busy || !plan ||
      [...rows.querySelectorAll('select')].some(select => !select.value);
  }
  function close() { overlay?.classList.remove('active'); button.focus(); }
  function init() {
    overlay = el('div', undefined, 'overlay'); overlay.id = 's-maps-overlay';
    panel = el('section', undefined, 'modal s-maps-modal'); panel.tabIndex = -1;
    panel.setAttribute('role', 'dialog'); panel.setAttribute('aria-modal', 'true');
    panel.setAttribute('aria-labelledby', 's-maps-title');
    const heading = el('h2', 'Choose shared S-map pairings'); heading.id = 's-maps-title';
    panel.append(heading, el('p', 'Several edited D maps share an S map. Choose which D supplies its colour, or skip that S map.'));
    rows = el('div', undefined, 's-maps-pairings');
    status = el('p', '', 's-maps-status'); status.setAttribute('role', 'status');
    const actions = el('div', undefined, 'bulk-actions');
    const cancel = el('button', 'Close', 'btn'); cancel.type = 'button'; cancel.addEventListener('click', close);
    applyButton = el('button', 'Process S maps', 'btn primary'); applyButton.type = 'button';
    applyButton.addEventListener('click', () => apply(Object.fromEntries(
      [...rows.querySelectorAll('select')].map(select => [select.dataset.surface, select.value]))));
    actions.append(cancel, applyButton); panel.append(rows, status, actions);
    overlay.append(panel); document.body.append(overlay);
    window.AtelierJobDialogs.trap(overlay, panel, close);
  }
  function showPairing(result) {
    if (!overlay) init();
    rows.replaceChildren();
    for (const row of result.pairs.filter(row => row.candidates.length > 1)) {
      const label = el('label', row.s, 's-maps-pairing');
      const select = el('select'); select.dataset.surface = row.s;
      const prompt = el('option', 'Choose D map…'); prompt.value = ''; prompt.disabled = true; prompt.selected = true;
      select.append(prompt);
      for (const path of row.candidates) {
        const option = el('option', path); option.value = path; select.append(option);
      }
      const skip = el('option', 'Skip this S map'); skip.value = 'skip'; select.append(skip);
      select.addEventListener('change', () => setBusy(false)); label.append(select); rows.append(label);
    }
    status.textContent = `${result.pairs.length} S maps found; ${result.skipped.length} D maps have no usable match. ` +
      'D files stay unchanged. S dimensions and alpha are preserved.';
    overlay.classList.add('active'); panel.focus(); setBusy(false);
  }
  async function run(path, body = {}) {
    const result = await (window.AtelierJobs?.run || window.api)(path, {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body), project});
    if (!result.ok) throw Error(result.error || 'S-map processing failed');
    return result;
  }
  function failure(error) {
    if (overlay?.classList.contains('active')) status.textContent = error.message;
    window.dispatchEvent(new CustomEvent('atelier-s-maps-error', {detail:{project, error:error.message}}));
    plan = null; setBusy(false);
  }
  async function apply(choices = {}) {
    if (busy || !plan) return;
    if (project !== window.atelierProject()) { failure(Error('Project changed. Click Process S maps again.')); return; }
    setBusy(true);
    try {
      const handoff = window.AtelierAssetHandoff;
      const fromEl = (overlay?.classList.contains('active') && applyButton) || button;
      const from = handoff?.enabled?.() ? (handoff.visiblePoint(fromEl) || handoff.visiblePoint(button)) : null;
      const result = await run('/api/s_maps/process', {plan_id:plan.plan_id, choices});
      plan = null;
      overlay?.classList.remove('active');
      if (from && project === window.atelierProject() && Array.isArray(result.processed) && result.processed.length > 0 &&
          typeof handoff.flyCascade === 'function') {
        const comp = document.getElementById('tray-composition');
        const list = document.getElementById('sidebar-list');
        const fallbackEl = [comp, document.querySelector('#sidebar .sb-head'), document.getElementById('sidebar')]
          .find(node => node && handoff.visiblePoint(node));
        const specs = result.processed.slice(0, 3).map((item, i) => {
          const rows = item?.s && list ? [...list.querySelectorAll('.sb-item')].filter(el => el.dataset.gameRel === item.s) : [];
          const rowEl = rows.length === 1 ? rows[0] : null;
          const thumb = rowEl?.querySelector('.sb-thumb') || rowEl;
          const targetEl = (thumb && handoff.visiblePoint(thumb, {clip: [list]})) ? rowEl : fallbackEl;
          const to = targetEl === rowEl ? handoff.visiblePoint(thumb, {clip: [list]}) : (targetEl && handoff.visiblePoint(targetEl));
          if (!to || Math.hypot(to.x - from.x, to.y - from.y) < 12) return null;
          const anchorEl = targetEl === rowEl ? thumb : targetEl;
          const clip = targetEl === rowEl && list ? [list] : undefined;
          return {
            piece: 'texture', destination: item?.s, targetEl,
            from: {x: from.x + i * 6, y: from.y}, to,
            valid: () => {
              if (project !== window.atelierProject() || !anchorEl?.isConnected) return false;
              const pt = handoff.visiblePoint(anchorEl, clip ? {clip} : undefined);
              return !!pt && Math.hypot(pt.x - to.x, pt.y - to.y) <= 2;
            },
            observe: [targetEl, list].filter(Boolean),
          };
        }).filter(Boolean);
        if (specs.length) handoff.flyCascade(specs, 60);
      }
      window.dispatchEvent(new CustomEvent('atelier-s-maps-processed', {detail:{...result, project}}));
    } catch (error) { failure(error); }
    finally { setBusy(false); }
  }
  window.AtelierSMapsUI = {
    eligible,
    update(items) {
      hasDiffuse = items.some(eligible);
      setBusy(busy);
    },
    async process(source = null) {
      if (busy || !hasDiffuse) return;
      project = window.atelierProject(); plan = null; setBusy(true);
      try {
        const result = await run('/api/s_maps/plan', source ? {source} : {});
        if (project !== window.atelierProject()) throw Error('Project changed. Click Process S maps again.');
        if (source) {
          const target = result.pairs[0]?.s;
          if (!target) throw Error(result.skipped[0]?.reason || 'This texture has no eligible S map in the project.');
          const confirmed = await window.AtelierDialog.confirm({title:'Process this S map?', confirmLabel:'Process S map',
            body:`Use ${source} to recolour ${target}. This saves to the existing S map. Materials that reference it share the change if you export it. Its Mod tray inclusion setting stays the same.`});
          if (!confirmed) { setBusy(false); return; }
        }
        plan = result; setBusy(false);
        if (result.pairs.some(row => row.candidates.length > 1)) showPairing(result);
        else await apply();
      } catch (error) { failure(error); }
    },
  };
  setBusy(false);
})();
