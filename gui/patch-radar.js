// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Game Patch Radar — quiet post-update detection banner & review dialog.
(() => {
  'use strict';

  let dialog = null;
  let opener = null;
  let dismissedProject = '';
  let lastScan = null;
  let scanProject = '';
  let scanRevision = 0;
  let dialogRevision = 0;
  const activeProject = () => window.atelierProject?.() || '';
  const request = (path, project, options = {}) => (window.atelierFetch
    ? window.atelierFetch(path, options, project) : fetch(path, options)).then(r => r.json());

  function formatStamp(iso) {
    if (!iso) return '';
    try {
      const d = new Date(iso);
      return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });
    } catch (_) { return iso; }
  }

  function setBannerVisible(banner, show) {
    if (!banner || banner.hidden === !show) return;
    if (window.AtelierPolish?.bannerToggle) window.AtelierPolish.bannerToggle(banner, show);
    else banner.hidden = !show;
  }

  function hideBanner() {
    setBannerVisible(document.getElementById('patch-radar-banner'), false);
  }

  function showBanner(data, project) {
    const banner = document.getElementById('patch-radar-banner');
    if (!banner) return;
    const count = (data.changed?.length || 0) + (data.removed?.length || 0);
    if (!data.needs_attention || !count) {
      setBannerVisible(banner, false);
      return;
    }
    if (project && project === dismissedProject) return;
    const summaryEl = document.getElementById('patch-radar-banner-summary');
    if (summaryEl) {
      const incomplete = data.outcome === 'partial' || data.outcome === 'unverified';
      summaryEl.textContent = incomplete
        ? data.summary || `${count} edited asset${count === 1 ? '' : 's'} to check.`
        : `${count} edited asset${count === 1 ? '' : 's'} changed in the latest game files.`;
    }
    setBannerVisible(banner, true);
    window.lucide?.createIcons({ nodes: [banner] });
  }

  function trackProject(project) {
    if (project === scanProject) return;
    scanProject = project;
    ++scanRevision;
    lastScan = null;
    hideBanner();
  }

  function publishScan(data, project, revision) {
    if (revision !== scanRevision || project !== activeProject()) return;
    lastScan = data;
    showBanner(data, project);
  }

  async function checkQuiet() {
    const project = activeProject();
    trackProject(project);
    const revision = ++scanRevision;
    try {
      const data = await request('/api/patch_radar?quiet=1', project);
      if (data?.ok) publishScan(data, project, revision);
    } catch (_) { /* Advisory check; never interrupt startup or project switches. */ }
  }

  function ensureDialog() {
    if (dialog) return dialog;
    dialog = document.createElement('dialog');
    dialog.id = 'patch-radar-dialog';
    dialog.setAttribute('aria-labelledby', 'pr-title');
    dialog.innerHTML =
      '<div class="pr-head">' +
        '<div><h2 id="pr-title">Game patch radar</h2><p class="pr-sub" id="pr-sub">Checks whether Marvel Rivals updated any vanilla assets your project edits.</p></div>' +
        '<button type="button" class="sb-clear" id="pr-close" title="Close"><i data-lucide="x" size="16"></i></button>' +
      '</div>' +
      '<div class="pr-body" id="pr-body"></div>' +
      '<div class="pr-foot">' +
        '<button type="button" class="btn" id="pr-repatch">Open Repatcher…</button>' +
        '<div class="pr-foot-right">' +
          '<button type="button" class="btn" id="pr-baseline">Mark current patch as baseline</button>' +
          '<button type="button" class="btn primary" id="pr-done">Close</button>' +
        '</div>' +
      '</div>';
    document.body.append(dialog);
    window.lucide?.createIcons({ nodes: [dialog] });

    const close = () => { if (dialog.open) dialog.close(); };
    dialog.querySelector('#pr-close').addEventListener('click', close);
    dialog.querySelector('#pr-done').addEventListener('click', close);
    dialog.addEventListener('click', e => { if (e.target === dialog) close(); });
    dialog.addEventListener('close', () => {
      // Native focus restoration can precede the close event, even by a Tab press.
      if (!dialog.open && document.activeElement === document.body && opener?.isConnected) opener.focus();
    });

    dialog.querySelector('#pr-repatch').addEventListener('click', () => {
      close();
      window.openRepatcher?.();
    });
    dialog.querySelector('#pr-baseline').addEventListener('click', async event => {
      const btn = event.currentTarget;
      const project = activeProject();
      btn.disabled = true;
      btn.textContent = 'Recording…';
      try {
        const res = await request('/api/patch_radar/baseline', project, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({}),
        });
        if (project !== activeProject()) return;
        if (!res.ok) throw new Error(res.error || 'Could not record baseline.');
        window.toast?.(`Baseline recorded for ${res.tracked_count} asset${res.tracked_count === 1 ? '' : 's'}`, 'success', 4000);
        ++scanRevision;
        lastScan = null;
        hideBanner();
        if (dialog.open) await refreshDialog();
      } catch (err) {
        if (project === activeProject()) window.toast?.(err.message, 'error', 5000);
      } finally {
        btn.disabled = false;
        btn.textContent = 'Mark current patch as baseline';
      }
    });
    return dialog;
  }

  function openAssetFromRadar(item) {
    if (dialog?.open) dialog.close();
    const assets = window.AtelierAssetEditors?.projectAssets?.() || [];
    const match = assets.find(a => a.game_rel === item.game_rel);
    if (match && window.handleImportedFileAction) {
      window.handleImportedFileAction(match);
      return;
    }
    if (item.file_type === 'mesh') {
      window.AtelierViewport?.openMesh?.(item.game_rel, item.name);
      return;
    }
    window.toast?.(`Look for ${item.name} in the Mod tray.`, 'info');
  }

  function renderDialog(data) {
    const body = dialog.querySelector('#pr-body');
    const sub = dialog.querySelector('#pr-sub');
    const baselineBtn = dialog.querySelector('#pr-baseline');
    body.replaceChildren();

    const affected = (data.changed?.length || 0) + (data.removed?.length || 0);
    sub.textContent = data.has_baseline
      ? `Last updated ${formatStamp(data.recorded_at)} · ${data.summary}`
      : data.summary;
    baselineBtn.textContent = data.has_baseline ? 'Mark current patch reviewed' : 'Record baseline now';

    const stats = document.createElement('div');
    stats.className = 'pr-stats';
    const addStat = (label, cls = '') => {
      const el = document.createElement('span');
      el.className = 'pr-stat' + (cls ? ' ' + cls : '');
      el.textContent = label;
      stats.append(el);
    };
    if (data.has_baseline) {
      addStat(`${data.changed?.length || 0} changed`, data.changed?.length ? 'is-warn' : '');
      if (data.removed?.length) addStat(`${data.removed.length} missing`, 'is-warn');
      if (data.outcome === 'partial') addStat('Check incomplete', 'is-warn');
      else addStat(`${data.unchanged_count || 0} unchanged`, 'is-ok');
      if (data.untracked_count) addStat(`${data.untracked_count} untracked`, 'is-warn');
    } else {
      addStat(`${data.unchanged_count || 0} project edits ready to track`);
    }
    body.append(stats);
    for (const [paths, label] of [[data.untracked, 'Show untracked edits'],
                                  [data.unverified, 'Show links without a previous reading']]) {
      if (!data.has_baseline || !paths?.length) continue;
      const detail = document.createElement('details');
      detail.className = 'pr-card';
      const summary = document.createElement('summary');
      summary.textContent = label;
      detail.append(summary);
      for (const path of paths) {
        const line = document.createElement('div');
        line.textContent = path;
        detail.append(line);
      }
      body.append(detail);
    }

    const allFlagged = [...(data.removed || []), ...(data.changed || [])];
    if (!allFlagged.length) {
      const ok = document.createElement('div');
      ok.className = 'pr-card';
      ok.textContent = data.outcome === 'partial'
        ? 'Check the game files and linked packages before marking this patch reviewed.'
        : data.has_baseline
        ? data.untracked_count
          ? 'Export these edits or record a baseline to track their game files. Added packages without a game original stay untracked.'
          : 'All tracked game files match their recorded versions. Check the result in game after a patch.'
        : 'Export a mod or record a baseline to check these edits and their installed links after a game update.';
      body.append(ok);
      return;
    }

    const list = document.createElement('div');
    list.className = 'pr-list';
    for (const item of allFlagged) {
      const card = document.createElement('div');
      card.className = 'pr-card';

      const top = document.createElement('div');
      top.className = 'pr-card-top';
      const title = document.createElement('span');
      title.className = 'pr-card-title';
      title.textContent = item.name;
      const risk = document.createElement('span');
      risk.className = 'pr-risk';
      risk.dataset.risk = item.risk || 'medium';
      risk.textContent = `${item.risk || 'medium'} impact`;
      top.append(title, risk);

      const reason = document.createElement('div');
      reason.className = 'pr-card-reason';
      reason.textContent = item.reason;

      const advice = document.createElement('div');
      advice.className = 'pr-card-advice';
      advice.textContent = item.advice;

      const path = document.createElement('div');
      path.className = 'pr-card-path';
      path.textContent = item.game_rel;

      const actions = document.createElement('div');
      actions.className = 'pr-card-actions';
      const openBtn = document.createElement('button');
      openBtn.type = 'button';
      openBtn.className = 'btn';
      openBtn.textContent = 'Inspect asset';
      openBtn.addEventListener('click', () => openAssetFromRadar(item));
      actions.append(openBtn);

      card.append(top, reason, advice, path, actions);
      list.append(card);
    }
    body.append(list);
  }

  async function refreshDialog() {
    ensureDialog();
    const project = activeProject();
    trackProject(project);
    const revision = ++scanRevision;
    const view = ++dialogRevision;
    const current = () => dialog.open && view === dialogRevision && project === activeProject();
    const body = dialog.querySelector('#pr-body');
    const status = document.createElement('div');
    status.className = 'pr-card';
    status.textContent = 'Scanning edited targets against current game files…';
    body.replaceChildren(status);
    try {
      const data = await request('/api/patch_radar', project);
      if (!data.ok) throw new Error(data.error || 'Scan failed.');
      publishScan(data, project, revision);
      if (current()) renderDialog(data);
    } catch (err) {
      if (current()) status.textContent = err.message;
    }
  }

  async function open(triggerEl) {
    ensureDialog();
    opener = triggerEl || document.activeElement;
    if (!dialog.open) dialog.showModal();
    await refreshDialog();
  }

  document.getElementById('patch-radar-inspect')?.addEventListener('click', event => open(event.currentTarget));
  document.getElementById('patch-radar-dismiss')?.addEventListener('click', () => {
    dismissedProject = activeProject();
    hideBanner();
  });
  window.addEventListener('atelier:project-assets', () => trackProject(activeProject()));

  window.AtelierPatchRadar = Object.freeze({ open, checkQuiet, hideBanner, lastScan: () => lastScan });
})();
