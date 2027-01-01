// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// One editor owns the Lobby check. The server discovers both documents and
// binds any approval to their exact versions, the model and the proposed edit.
(() => {
  const byId = id => document.getElementById(id);
  const region = byId('mat-pair-review'), sync = byId('mat-sync-lobby');
  const message = byId('mat-pair-message'), single = byId('mat-pair-single');
  const retry = byId('mat-pair-retry'), cancel = byId('mat-pair-cancel');
  const replace = byId('mat-pair-replace'), inspect = byId('mat-pair-inspect');
  const details = byId('mat-pair-details'), evidence = byId('mat-pair-evidence');
  let active;

  function current(state) {
    return state && active === state && state.editor === matEditor && state.project === window.atelierProject();
  }
  function sectionCurrent(state) {
    if (!state.pairCurrent || state.pairCurrent()) return true;
    state.pairCurrent = null;
    state.unverified = true;
    refuse(state, 'The model section changed. Select the material on the current model to check Lobby again.');
    return false;
  }
  function draft(editor) {
    const changes = (kind, read) => Object.fromEntries(editor[kind].flatMap((entry, i) =>
      _matIsChanged(kind, i) ? [[entry.name, read(entry)]] : []));
    return {colors:changes('colors', c => c.rgba.slice()), scalars:changes('scalars', s => s.value)};
  }
  function signature(editor) {
    return JSON.stringify([draft(editor), editor.colors.map(colour => colour.inten)]);
  }
  function paired(state) {
    const reply = state.reply;
    if (!reply?.review_id || !reply.target || state.pending || state.choice === 'single') return false;
    if (reply.action === 'allow') return state.choice === 'both' || (state.choice === 'auto' && reply.preselect);
    return reply.action === 'review' && reply.conflicts?.length && state.choice === 'replace';
  }
  function stop(state) {
    clearTimeout(state.timer);
    const request = state.request;
    if (!request) return;
    state.request = null;
    request.controller.abort();
    request.job?.finish('cancelled', 'Lobby check cancelled');
    projectFetch('/api/viewport_cancel', {
      method:'POST', keepalive:true, body:JSON.stringify({id:request.id}),
    }, state.project).catch(() => {});
  }
  function close() {
    if (active) stop(active);
    active = null;
    sync.checked = false;
    sync.disabled = true;
    sync.parentElement.hidden = region.hidden = true;
    region.setAttribute('aria-busy', 'false');
    details.open = false;
    message.textContent = '';
    evidence.replaceChildren();
  }

  function showEvidence(reply) {
    evidence.replaceChildren();
    const add = text => {
      if (!text) return;
      const p = document.createElement('p'); p.textContent = text;
      evidence.append(p);
    };
    if (reply.target) add(reply.target);
    add(reply.reason); add(reply.recovery);
    for (const row of reply.conflicts || []) {
      add(row.field + ' · ' + JSON.stringify(row.current) + ' → ' + JSON.stringify(row.proposed));
    }
    const impact = reply.texture_impact;
    const users = impact?.importers || [];
    if (impact?.path) {
      add('Base colour texture · ' + impact.path);
      if (users.length) add('Editing the texture directly could affect these materials. A tint edit leaves the image alone.');
      for (const name of users) add(name);
      if (impact.outcome !== 'complete') add('Some texture users could not be checked.');
    }
    details.hidden = !evidence.childElementCount;
    const count = impact?.importer_count ?? users.length;
    details.querySelector('summary').textContent = count > 1 ? count + ' texture users' : 'Check details';
  }

  function render(state) {
    const reply = state.reply || {}, busy = _materialSaving.has(state.editor);
    const pending = state.pending, selected = !!paired(state);
    const conflict = !pending && reply.action === 'review' && reply.review_id && reply.conflicts?.length;
    const canPair = !pending && reply.action === 'allow' && reply.review_id && reply.target;
    const keep = state.choice === 'single';
    region.hidden = false;
    region.setAttribute('aria-busy', String(pending));
    sync.parentElement.hidden = !(canPair || conflict);
    sync.parentElement.title = reply.target || '';
    sync.disabled = busy || !canPair;
    sync.checked = selected;
    state.editor.lobbyMaterial = reply.target || null;
    single.hidden = keep || (!!canPair && selected);
    const shared = reply.code === 'shared';
    single.textContent = conflict ? 'Keep Lobby' : canPair ? 'Gameplay only'
      : shared ? 'Edit shared file' : 'Edit this file';
    retry.hidden = pending || !!canPair || !!conflict || state.unverified;
    cancel.hidden = !pending && !conflict;
    cancel.textContent = pending ? 'Cancel check' : 'Cancel';
    replace.hidden = !conflict || selected;
    inspect.hidden = pending || !reply.inspectable || !reply.target || !!canPair || !!conflict;
    for (const btn of [single, retry, cancel, replace, inspect]) btn.disabled = busy;
    const target = reply.target?.split('/').pop();
    let text;
    if (pending) {
      text = state.previous ? 'Checking the changed fields…' : 'Checking the installed Gameplay and Lobby slots…';
    } else if (conflict) {
      const format = value => typeof value === 'number' ? Number(value.toPrecision(6)) : JSON.stringify(value);
      const values = reply.conflicts.map(row => row.field + ' ' + format(row.current) +
        ' → ' + format(row.proposed)).join(' · ');
      text = (selected ? 'Replace in ' : keep ? 'Keep ' : 'Existing edit in ') + target + ' · ' + values;
    } else if (canPair) {
      text = target + (selected ? ' · ' + reply.reason : ' · Lobby will stay unchanged.');
    } else {
      text = [target, reply.reason, keep ? '' : reply.recovery].filter(Boolean).join(' ');
    }
    if (!canPair && !conflict) {
      text += keep ? ' Changes apply everywhere this file is used.'
        : shared ? '' : ' Other forms or costumes may use this file.';
    }
    if (selected && reply.keep_lobby_intensity != null) {
      text += ' Lobby will keep its saved intensity of ' + reply.keep_lobby_intensity + '.';
    }
    if (message.textContent !== text) message.textContent = text;
    const status = byId('mat-status');
    if (status.textContent === 'Check Lobby or choose which file to edit.' &&
        (selected || conflict || keep)) status.textContent = '';
    details.hidden = pending || !evidence.childElementCount;
    region.dataset.decision = conflict ? 'review' : reply.action || 'checking';
  }

  function refuse(state, reason) {
    stop(state);
    state.pending = false;
    state.reply = {action:'block', reason};
    state.previous = null;
    state.choice = 'ask';
    showEvidence({});
    _matRefreshDirty();
  }

  async function check(state) {
    if (!current(state) || state.request || !sectionCurrent(state)) return;
    // A retry can start with a dirty draft. First get a reusable discovery
    // handle, then request a one-use decision for the latest fields.
    const edit = state.previous ? draft(state.editor) : {colors:{}, scalars:{}};
    const revision = state.revision;
    const body = {game_rel:state.editor.game_rel, edit_revision:state.editor.editRevision, ...edit};
    if (state.selection) body.selection = state.selection;
    if (state.previous) body.previous = state.previous;
    const id = 'pair-' + crypto.randomUUID();
    const request = state.request = {id, controller:new AbortController(),
      job:body.previous ? null : window.AtelierJobs?.beginLocal('material-pair', 'Check Lobby material', state.project)};
    let reply;
    try {
      reply = await api('/api/material_pair', {
        project:state.project, method:'POST', headers:{'X-Atelier-Preview':id},
        signal:request.controller.signal, body:JSON.stringify(body),
      });
    } catch (error) {
      reply = {ok:false, error:error.message};
    }
    if (request !== state.request) return;
    if (!sectionCurrent(state)) return;
    state.request = null;
    if (!current(state)) {
      request.job?.finish('cancelled', 'Material changed');
      return;
    }
    if (!reply?.ok) {
      const reason = reply?.error || 'The Lobby check could not finish.';
      request.job?.finish('failed', reason, {error:reason});
      refuse(state, reason);
      return;
    }
    if (reply.action === 'block') request.job?.finish('failed', reply.reason, {error:reply.reason});
    else request.job?.finish('succeeded', 'Lobby check complete', {ok:true});
    state.previous ||= reply.review_id;
    // Only the newest draft may display a choice. Finish the single stock
    // read first, then send just the last proposal for that proof.
    if (state.previous && (state.revision !== revision || (!body.previous && materialDirtyCount()))) {
      schedule(state);
      return;
    }
    state.reply = reply;
    state.pending = false;
    if (reply.action === 'review' && state.choice !== 'single') state.choice = 'ask';
    showEvidence(reply);
    _matRefreshDirty();
  }

  function schedule(state) {
    clearTimeout(state.timer);
    state.pending = true;
    state.timer = setTimeout(() => check(state), 180);
  }
  function open(editor, item, project) {
    close();
    const state = active = {editor, selection:item.pairSelection, project, choice:'auto',
      pending:true, revision:0, signature:signature(editor),
      unverified:item.pairUnverified, pairCurrent:item.pairCurrent};
    if (state.unverified) {
      refuse(state, item.hairSwap
        ? 'This material belongs to the donor costume. Check each form of the swap separately.'
        : 'This model section is unverified. Choose a visible section with an exact material link.');
    } else {
      render(state);
      void check(state);
    }
  }

  // Returns whether Save is safe, including shortcuts which bypass the button.
  function ready(editor) {
    const state = active;
    if (!state) return true;
    if (!current(state) || state.editor !== editor || !sectionCurrent(state)) return false;
    const latest = signature(editor);
    if (latest !== state.signature) {
      state.signature = latest;
      state.revision++;
      if (state.choice === 'replace') state.choice = 'ask';
      if (state.previous && !state.request) schedule(state);
    }
    render(state);
    // Discovery can preselect a distinct partner, but it never grants a
    // paired write. A changed draft receives its own one-use ticket.
    return state.choice === 'single' || (!!paired(state) && materialDirtyCount() > 0);
  }
  function approval(editor) {
    if (!current(active) || active.editor !== editor || !paired(active)) return {};
    return {sync_lobby:true, review_id:active.reply.review_id, replace_lobby:active.choice === 'replace'};
  }

  sync.addEventListener('change', () => {
    if (!current(active)) return;
    active.choice = sync.checked ? 'both' : 'single';
    if (sync.checked && active.previous) schedule(active);
    _matRefreshDirty();
  });
  single.addEventListener('click', () => {
    if (!current(active)) return;
    if (active.pending) refuse(active, 'Lobby check cancelled.');
    active.choice = 'single';
    _matRefreshDirty();
    byId('mat-save').focus();
  });
  replace.addEventListener('click', () => {
    if (!current(active)) return;
    active.choice = 'replace';
    _matRefreshDirty();
    byId('mat-save').focus();
  });
  cancel.addEventListener('click', () => {
    if (!current(active)) return;
    if (active.pending) refuse(active, 'Lobby check cancelled.');
    else { active.choice = 'ask'; _matRefreshDirty(); }
    (single.hidden ? retry : single).focus();
  });
  retry.addEventListener('click', () => {
    if (!current(active)) return;
    active.previous = null;
    active.pending = true;
    active.choice = 'auto';
    _matRefreshDirty();
    cancel.focus();
    void check(active);
  });
  inspect.addEventListener('click', () => {
    if (!current(active) || !active.reply?.inspectable) return;
    const game_rel = active.reply.target;
    if (game_rel) void openMaterialEditor({game_rel, name:game_rel.split('/').pop()});
  });
  function offerUndo(notice, project, key) {
    if (!notice) return;
    const undo = document.createElement('button');
    undo.type = 'button'; undo.className = 'btn toast-undo'; undo.textContent = 'Undo paired save';
    undo.addEventListener('click', async event => {
      event.stopPropagation();
      if (project !== window.atelierProject() || matEditor) {
        toast('Close the editor and return to the original project before undoing this save.', 'info');
        return;
      }
      undo.disabled = true;
      let result;
      try {
        result = await api('/api/material_pair_undo', {project, method:'POST', body:JSON.stringify({undo_id:key})});
      } catch (error) { result = {error:error.message}; }
      notice.remove();
      if (!result.ok) {
        toast(result.error || 'The paired save could not be undone. Review both files.', 'warning', 8000);
        return;
      }
      window.AtelierMaterialBall?.invalidate(project);
      if (project === window.atelierProject()) {
        const studio = byId('viewport-overlay').classList.contains('active');
        if (studio) window.AtelierViewport?.reloadMaterials();
        await loadSidebar();
        if (!studio && project === window.atelierProject() && !matEditor) await renderGrid();
      }
      if (project === window.atelierProject()) toast('Paired material save undone.', 'success');
    });
    notice.querySelector('.toast-undo')?.remove();
    notice.append(undo);
  }
  window.AtelierMaterialPair = {open, close, ready, approval, draft, offerUndo,
    changed(editor, reason) {
      if (current(active) && editor === active.editor) refuse(active, reason);
    }};
})();
