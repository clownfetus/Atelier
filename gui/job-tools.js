// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
/* Durable job status and cancellation. Native operations remain on the server. */
(function () {
  'use strict';
  const active = new Set(['queued', 'running', 'cancelling']);
  const exportPhases = new Map([
    ['prepare','Preparing export'], ['build','Building assets'], ['pack','Packing files'],
    ['publish','Publishing files'], ['kit','Writing release kit'], ['install-check','Checking installation'],
  ]);
  const phaseOutcomes = new Map([
    ['running','In progress'], ['ended','Ended'], ['failed','Failed'],
    ['cancelled','Cancelled'], ['interrupted','Interrupted'],
  ]);
  const phaseShort = new Map([
    ['prepare','Prepare'], ['build','Build'], ['pack','Pack'], ['publish','Publish'],
    ['kit','Release kit'], ['install-check','Install check'],
  ]);
  const afterBuild = new Set(['kit', 'install-check']);
  function exportTrace(job) {
    if (job.kind !== 'export' || !Array.isArray(job.export_trace)) return [];
    const seen = new Set();
    return job.export_trace.filter(phase => {
      if (!phase || !exportPhases.has(phase.phase) || !phaseOutcomes.has(phase.state) ||
          !Number.isSafeInteger(phase.offset_ms) || phase.offset_ms < 0 || seen.has(phase.phase)) return false;
      seen.add(phase.phase);
      return true;
    }).map(({phase, state, offset_ms, duration_ms}) => ({
      phase, state, offset_ms, duration_ms, label:exportPhases.get(phase),
      short:phaseShort.get(phase), outcome:phaseOutcomes.get(state), afterBuild:afterBuild.has(phase),
    }));
  }
  const finished = new Set(['succeeded', 'failed', 'cancelled', 'interrupted']);
  const live = new Map();
  const liveSig = new Map();
  const keyOf = job => JSON.stringify([job.project, job.id]);
  const sessionJobs = new Map();
  let nextSessionId = 0;
  let serverRows = [];
  let timer = 0, polling = false, hidden = false, overlay, body, activityButton, rendered = '', lastActivityKey = '', renderedProject;
  const rowShapes = new WeakMap();
  let historyRequest = 0, receiptRequest = 0, renderedHistory;
  // Row glyphs: a job's glyph animates only when its state changes. Each job keeps its glyph across
  // refreshes, so a progress tick doesn't restart its motion and a result lets the piece in flight land
  // before the glyph moves to it (D7). The row's text updates at once.
  const rowGlyphs=new Map();
  // A job that starts while Activity is open seats into the list like a Mod tray piece (P4b.6): its slot
  // opens, the row snaps in and its glyph squashes at the impact, and the text wipes in. Opening the panel,
  // progress repaints and a project change show the rows as they are. shownJobs is null until the open
  // panel has a baseline.
  let shownJobs = null, shownProject = null;
  function seatNewRows(project) {
    const rows = [...body.querySelectorAll('.job-row')];
    const open = overlay?.classList.contains('active');
    if (open && shownJobs && shownProject === project) {
      for (const row of rows) if (!shownJobs.has(row.dataset.jobId)) {
        const glyph = row.querySelector('.job-state-glyph');
        try { window.AtelierPolish?.seat(row, true, {thumb: row, art: glyph || row, parts: row.querySelectorAll(':scope > :not(.job-state)')}); }
        catch (_) { /* Presentation is optional. */ }
      }
    }
    shownJobs = open ? new Set(rows.map(row => row.dataset.jobId)) : null;
    shownProject = open ? project : null;
  }
  function compatibilityReports(result) {
    return [
      ...(result?.compatibility ? [{report: result.compatibility, name: ''}] : []),
      ...(Array.isArray(result?.variants) ? result.variants : []).filter(row => row.compatibility).map(row => ({report: row.compatibility, name: row.profile || row.mod_stem || ''})),
      ...(Array.isArray(result?.packages) ? result.packages : []).filter(row => row.compatibility).map(row => ({report: row.compatibility, name: row.name || ''})),
    ];
  }
  function compatibilityWarning(result) {
    return compatibilityReports(result).some(({report}) => !['passed', 'unavailable'].includes(report.state));
  }
  function compatibilityLines(result) {
    return compatibilityReports(result).flatMap(({report, name}) => [
      (name ? name + ': ' : '') + report.message,
      ...(report.findings || []).map(item => [item.container, item.verdict, item.code, item.package_name, item.message].filter(Boolean).join(' · ')),
      ...(report.truncated ? [report.truncated + ' further findings omitted.'] : []),
    ]);
  }
  function jobGlyph(job) {
    if (active.has(job.state)) return 'busy';
    if (job.state === 'succeeded') {
      const {batch, packages, skipped, mods} = job.result || {};
      const {install_token, install_warning, kit_failed, ok, results, total} = job.result || {};
      if (ok === false || job.error || job.result?.error || install_token || kit_failed || compatibilityWarning(job.result) ||
          Object.values(install_warning || {}).some(items => items?.length) ||
          (job.kind === 'import' && Array.isArray(results) && results.length < total)) return 'warning';
      const partial = job.kind === 'installed-texture-repair' ? mods?.some(item => item.status === 'review')
        : job.kind === 'repatch' && (batch?.user_skipped || batch?.vfx_skipped || batch?.not_selected ||
          packages?.some(item => item.skipped || item.issues?.length || item.issue ||
            item.status === 'review' || item.fixed === false));
      return partial || batch?.review || skipped?.length ? 'warning' : 'success';
    }
    if (job.state === 'cancelled') return 'info';
    return 'error';
  }
  function decorateState(row, job) {
    if (!window.AtelierMotion?.glyph) return;
    const key = keyOf(job);
    const state = jobGlyph(job), target = row.querySelector('.job-state');
    const kept = rowGlyphs.get(key);
    if (kept) {
      target.prepend(kept.host); kept.used = true;
      try { kept.glyph.set(state); } catch (_) { /* The label carries the state. */ }
      return;
    }
    const host = el('span', undefined, 'job-state-glyph'); host.setAttribute('aria-hidden', 'true');
    try {
      target.prepend(host);
      // Past results are records, not new completion events.
      const glyph = window.AtelierMotion.glyph.mount(host, {state, still: state !== 'busy'});
      rowGlyphs.set(key, {host, glyph, used: true});
    } catch (_) { host.remove(); }
  }
  const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
  function el(tag, text, cls) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  }
  async function request(path, options = {}, project = window.atelierProject()) {
    const response = await window.atelierFetch(path, options, project);
    let result;
    try { result = await response.json(); }
    catch (_) { throw new Error(`The server returned an unreadable job response (HTTP ${response.status}).`); }
    if (!response.ok) throw new Error(result.error || 'Job request failed');
    return result;
  }
  function notify(job, {update = true} = {}) {
    // Activity and a job's own poll can arrive out of order.
    const key = keyOf(job), known = live.get(key);
    if (known?.updated > job.updated ||
        (known?.updated != null && !active.has(known.state) && active.has(job.state))) return known;
    const sig = JSON.stringify(job);
    // Keep the previous object when two polling sources report the same job.
    // An unchanged foreground copy is not a newer snapshot than the history.
    if (known && liveSig.get(key) === sig) return known;
    live.set(key, job);
    liveSig.set(key, sig);
    window.dispatchEvent(new CustomEvent('atelier-job', {detail: job}));
    if (job.kind === 'export') window.AtelierExportReview?.jobProgress?.(job);
    if (update) updateActivity();
    return job;
  }
  function drawHistory() {
    if (!body) return;
    const project = window.atelierProject();
    const local = [...sessionJobs.values()].filter(job => job.project === project).reverse();
    const server = serverRows.filter(job => job.project === project).map(job => live.get(keyOf(job)) || job);
    const rows = [...local, ...server];
    // A long list of session previews must never bury a pending worker.
    if (local.length) rows.sort((a, b) => Number(active.has(b.state)) - Number(active.has(a.state)) ||
      (b.updated || 0) - (a.updated || 0));
    render(rows);
  }
  // Browser-only work has no server worker to cancel, restart or poll. Keep its
  // small receipts for this session, and never expose an invented output action.
  function beginLocal(kind, label, project = window.atelierProject()) {
    const id = 'session-' + ++nextSessionId;
    let job = {id, project, kind, label, local:true, state:'running', stage:'Starting…', can_cancel:false};
    const update = change => {
      if (!active.has(job.state)) return;
      job = {...job, ...change, updated:Date.now()/1000};
      sessionJobs.set(id, job);
      notify(job);
      const completed = [...sessionJobs.values()].filter(item => !active.has(item.state));
      for (const old of completed.slice(0, -24)) {
        sessionJobs.delete(old.id);
        live.delete(keyOf(old));
        liveSig.delete(keyOf(old));
      }
      if (overlay?.classList.contains('active') && project === window.atelierProject()) drawHistory();
    };
    update({});
    return Object.freeze({id,
      update: stage => update({stage}),
      finish(state, stage, result = {}) {
        if (!['succeeded','cancelled','failed'].includes(state)) return;
        const {ok, name, error, pak_path} = result || {};
        update({state, stage, error, result:{ok, name, error, pak_path}});
      },
    });
  }
  // Repatch workers report the ordinal of the item being processed. The last
  // package is not complete until the result arrives; verification has no count.
  function repatchProgress(job) {
    const scan = job.label === 'Check mods folder' && job.folder_check;
    if (job.state === 'running' && scan && Number.isInteger(scan.total) && scan.total > 0 &&
        Number.isInteger(scan.completed) && scan.completed >= 0 && scan.completed <= scan.total) {
      return {total: scan.total, position: scan.name && scan.completed < scan.total ? scan.completed + 1 : 0,
        completed: scan.completed};
    }
    const total = Number(job.total), position = Number(job.current);
    if (job.state !== 'running' || job.can_cancel === false || !Number.isInteger(total) || total <= 1 ||
        job.current == null || !Number.isInteger(position) || position < 0 || position > total) return null;
    return {total, position, completed: Math.max(0, position - 1)};
  }
  function countedProgress(job) {
    if (job.kind === 'repatch') return repatchProgress(job);
    return job.state === 'running' && Number.isSafeInteger(job.total) && job.total > 0 &&
      Number.isSafeInteger(job.current) && job.current >= 0 && job.current <= job.total
      ? {total:job.total, completed:job.current} : null;
  }
  function compactProgress(jobs) {
    const job = jobs.find(job => job.state === 'running') ||
      jobs.find(job => job.state === 'cancelling') || jobs[0];
    if (!job) return {stage:'', count:''};
    const phase = job.kind === 'export' && job.export_trace?.at(-1);
    const stage = job.state === 'queued' ? 'Waiting to start'
      : job.state === 'cancelling' ? 'Cancelling'
      : (phase && exportPhases.get(phase.phase)) || job.stage || job.label;
    const count = countedProgress(job);
    return {stage, count:count ? ` · ${count.completed} / ${count.total}` : ''};
  }
  function updateCompactProgress(summary) {
    const node = activityButton.querySelector('.activity-summary');
    if (node.firstChild.textContent !== summary.stage) node.firstChild.textContent = summary.stage;
    if (node.lastChild.textContent !== summary.count) node.lastChild.textContent = summary.count;
    node.hidden = !summary.stage;
    if (summary.stage) node.title = summary.stage + summary.count;
    else node.removeAttribute('title');
  }
  function updateActivity() {
    if (!activityButton) return;
    const project = window.atelierProject();
    const jobs = [...live.values()].filter(job => job.project === project && active.has(job.state));
    const counts = jobs.map(countedProgress);
    const summary = compactProgress(jobs);
    const determinate = counts.length > 0 && counts.every(count => count?.total > 0);
    const progress = determinate
      ? counts.reduce((n, c) => n + Math.min(c.completed, c.total), 0) / counts.reduce((n, c) => n + c.total, 0) * 100 + '%'
      : '';
    const queued = jobs.filter(job => job.state === 'queued').length;
    const cancelling = jobs.filter(job => job.state === 'cancelling').length;
    const running = jobs.length - queued - cancelling;
    const parts = [[running,'running'],[queued,'queued'],[cancelling,'cancelling']]
      .filter(([count])=>count).map(([count,label])=>count+' '+label);
    const label = parts.length ? ['Activity', parts.join(', '), summary.stage + summary.count].filter(Boolean).join(' · ') : 'Activity';
    if(activityButton.getAttribute('aria-label')!==label)activityButton.setAttribute('aria-label',label);
    const structureKey = `${jobs.length}:${determinate}`;
    if (structureKey === lastActivityKey) {
      updateCompactProgress(summary);
      if (determinate) {
        const ring = activityButton.querySelector('.activity-ring');
        if (ring && ring.style.getPropertyValue('--job-progress') !== progress) {
          ring.style.setProperty('--job-progress', progress);
        }
      }
      return;
    }
    lastActivityKey = structureKey;
    const previous = activityButton.querySelector('.activity-pip')?.textContent || '';
    const working = activityButton.querySelector('.activity-ring.indeterminate');
    const caption = el('span', 'Activity', 'activity-caption');
    const detail = el('small', undefined, 'activity-summary');
    detail.setAttribute('aria-hidden', 'true'); // the button's name already includes this
    detail.append(el('span', '', 'activity-phase'), el('span', '', 'activity-count'));
    caption.append(detail);
    activityButton.replaceChildren(caption);
    updateCompactProgress(summary);
    if (!jobs.length) return;
    // Uncounted work is the working glyph, kept across refreshes so its motion doesn't restart.
    const ring = !determinate && working || el('span', undefined, determinate ? 'activity-ring' : 'activity-ring indeterminate spinner');
    ring.setAttribute('aria-hidden', 'true');
    if (determinate) ring.style.setProperty('--job-progress', progress);
    const pip = el('span', previous, 'activity-pip');
    window.AtelierPolish?.count(pip, jobs.length);
    if (!window.AtelierPolish?.count || !pip.textContent) pip.textContent = jobs.length;
    activityButton.prepend(ring);
    activityButton.append(pip);
  }
  async function cancel(job, project = job.project) {
    const response = await request('/api/jobs/' + encodeURIComponent(job.id) + '/cancel', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}',
    }, project);
    if (response.job) notify(response.job);
    return response;
  }
  function current(kind, project = window.atelierProject(), id) {
    return [...live.values()].find(job => job.project === project && job.kind === kind &&
      active.has(job.state) && (id === undefined || job.id === id));
  }
  function hide() {
    activityButton.setAttribute('aria-expanded', 'false');
    ++receiptRequest;
    overlay.classList.remove('active');
    body.querySelectorAll('.job-review-help').forEach(note => note.remove());
    shownJobs = null;
    activityButton.focus();
  }
  // Keep keyed rows in place, including open folders, filters and conflicts.
  // Restore by identity, never by index or a nearby destructive action.
  function leaveFor(job, action) {
    const scroll = body.scrollTop;
    const original = job.project;
    hide();
    return async () => {
      activityButton.setAttribute('aria-expanded', 'true');
      overlay.classList.add('active');
      const title = document.getElementById('job-title');
      title.focus({preventScroll:true});
      // The export pane can have received newer jobs while Activity was closed.
      drawHistory();
      try { await refresh(); }
      catch (error) { connectionNotice(error.message); }
      if (!overlay.classList.contains('active') || original !== window.atelierProject() ||
          document.activeElement !== title) return;
      const target = [...body.querySelectorAll('.job-row')].find(item => item.dataset.jobId === job.id);
      if (!target) { body.scrollTop = 0; return; }
      const control = target.querySelector('[data-job-action="'+action+'"]:not(:disabled)') ||
        target.querySelector('[data-job-action="status"]');
      body.scrollTop = scroll;
      control?.focus({preventScroll:true});
      control?.scrollIntoView({block:'nearest',inline:'nearest',behavior:'instant'});
    };
  }
  function explain(row, message) {
    const help = row.querySelector('.job-review-help') || el('p', undefined, 'job-review-help');
    help.setAttribute('role','status');
    help.tabIndex = -1;
    help.textContent = message;
    row.append(help);
    help.focus();
  }
  function reviewExport(row, job) {
    const install = document.getElementById('install-btn');
    let message;
    if (job.project !== window.atelierProject()) message = 'Open the original project to review this export.';
    else if (!install || !window.AtelierExportReview?.open) message = 'Export review is unavailable. Reopen Atelier and try again.';
    else if (install.disabled || window.AtelierExportReview.isBusy?.()) {
      message = window.AtelierModTray?.items?.().some(item => item.selected)
        ? 'Wait for the current export or check to finish, then try again.'
        : 'Include an edit in the Mod tray, then choose Review mod.';
    }
    if (message) return explain(row, message);
    if (window.AtelierModTray?.review) {
      window.AtelierModTray.review({returnToActivity:leaveFor(job, 'review')});
    } else {
      hide();
      install.click();
    }
  }
  function linkExport(row, job) {
    const actions = el('div', undefined, 'job-actions');
    const result = el('button', 'View this result', 'btn');
    result.dataset.jobAction = 'result';
    result.type = 'button';
    result.addEventListener('click', async () => {
      if (job.project !== window.atelierProject() || result.hasAttribute('aria-busy')) return;
      if (window.AtelierExportReview?.isBusy?.()) return explain(row, 'Finish the current export before opening another receipt.');
      const sequence = ++receiptRequest;
      result.setAttribute('aria-busy','true');
      try {
        const {job: exact} = await request('/api/jobs/' + encodeURIComponent(job.id), {}, job.project);
        if (receiptRequest !== sequence || !result.isConnected || !overlay.classList.contains('active') ||
            job.project !== window.atelierProject()) return;
        if (exact?.id !== job.id || exact.project !== job.project || exact.kind !== 'export' ||
            !finished.has(exact.state) || !window.AtelierExportReview?.openResult) {
          return explain(row, 'This export result is no longer available. Review your current selection instead.');
        }
        if (window.AtelierExportReview.isBusy()) return explain(row, 'Finish the current export before opening another receipt.');
        window.AtelierExportReview.openResult(exact, leaveFor(job, 'result'));
      } catch (error) {
        if (receiptRequest === sequence && result.isConnected && overlay.classList.contains('active')) {
          explain(row, 'Could not open this result. ' + error.message);
        }
      } finally { result.removeAttribute('aria-busy'); }
    });
    const review = el('button', 'Review current export', 'btn');
    review.type = 'button';
    review.dataset.jobAction = 'review';
    review.addEventListener('click', () => reviewExport(row, job));
    actions.append(result, review);
    row.append(actions);
  }
  function linkRunningJob(job, actions) {
    const exportJob = job.kind === 'export';
    const owner = exportJob ? window.AtelierExportReview : window.AtelierImportDialog;
    if (!owner?.canResume?.(job)) return;
    const open = el('button', exportJob ? 'View export progress' : 'View import progress', 'btn');
    open.type = 'button';
    open.dataset.jobAction = 'resume';
    open.addEventListener('click', () => {
      const latest = live.get(keyOf(job));
      if (latest && active.has(latest.state) && owner.canResume(latest)) {
        owner.resume(latest, leaveFor(job, 'resume'));
      }
    });
    actions.prepend(open);
  }
  // Activity can discover the worker before the originating dialog receives
  // its ID. Bind just that progress control without rebuilding a focused row.
  function bindHandoff(job) {
    if (!body || renderedProject !== job.project || job.project !== window.atelierProject()) return;
    const latest = live.get(keyOf(job));
    if (!latest || !active.has(latest.state) || latest.kind !== job.kind) return;
    const row = [...body.querySelectorAll('.job-row')].find(node => node.dataset.jobId === job.id);
    const actions = row?.querySelector('.job-actions');
    if (actions && !actions.querySelector('[data-job-action="resume"]')) linkRunningJob(latest, actions);
  }
  function linkRepatch(row, job, actions) {
    const open = el('button', 'Open Repatch', 'btn primary');
    open.dataset.jobAction = 'open';
    open.type = 'button';
    row.classList.add('job-repatch');
    actions.append(open);
    row.onclick = event => {
      const button = event.target.closest('button');
      if (button && button !== open) return;
      // Progress can change without rebuilding the row. Use its latest snapshot.
      const latest = live.get(keyOf(job));
      if (!latest || latest.project !== window.atelierProject() || !active.has(latest.state)) return;
      window.openRepatcher({job: latest, returnToActivity:leaveFor(job, 'open'),
        recogniseJob:button === open && event.isTrusted});
    };
  }
  // A package can have hundreds of material-scan ticks. The live region owns
  // the operation phase, never the filename, ordinal, substep or progress bar.
  function repatchPhase(job) {
    if (job.state === 'starting') return 'Starting';
    if (job.state === 'queued') return 'Queued';
    if (job.state === 'cancelling') return 'Cancelling';
    if (job.can_cancel === false && /^Verifying\b/.test(job.stage)) return 'Verifying';
    if (job.label === 'Fix checked mods') return 'Replacing originals';
    if (job.can_cancel === false) return 'Finishing';
    if (job.label === 'Save repaired copies') return 'Preparing copies';
    if (job.label === 'Repatch mod') {
      if (/^Rebuilding\b/.test(job.stage)) return 'Rebuilding assets';
      if (/^Packing\b/.test(job.stage)) return 'Packing';
      if (/^Verifying\b/.test(job.stage)) return 'Verifying';
      return 'Repatching';
    }
    return /^Finding mod packages/.test(job.stage) ? 'Finding packages' : 'Checking mods';
  }
  function cancelAction(job, fallback) {
    const button = el('button', job.can_cancel || job.kind === 'repatch' ? 'Cancel' : 'Finishing file publication…', 'btn');
    button.type = 'button';
    button.dataset.jobAction = 'cancel';
    button.setAttribute('aria-description', 'Cancel the entire job.');
    button.disabled = !job.can_cancel || job.state === 'cancelling';
    button.addEventListener('click', async () => {
      if (!button.isConnected || job.project !== window.atelierProject()) return;
      if (document.activeElement === button) fallback.focus({preventScroll: true});
      button.disabled = true;
      button.setAttribute('aria-busy','true');
      try { await cancel(job); await refresh(); }
      catch (error) { window.toast?.(error.message, 'warning'); }
      finally {
        button.removeAttribute('aria-busy');
        const latest = current(job.kind, job.project, job.id);
        button.disabled = !latest?.can_cancel || latest.state === 'cancelling';
      }
    });
    return button;
  }
  const pendingSkips = new Set();
  function skipAction(job, fallback, update) {
    const candidate = job.skip_mod;
    const button = el('button', candidate.pending ? 'Skipping this mod…' : 'Skip this mod', 'btn');
    button.type = 'button';
    button.dataset.jobAction = 'skip';
    button.title = 'Skip ' + candidate.name + ' and continue';
    button.setAttribute('aria-description', button.title);
    button.disabled = candidate.pending;
    // Do not silently retarget a focused or held button to the next package.
    const key = JSON.stringify([job.project, job.id, candidate.token]);
    button.addEventListener('click', async () => {
      const latest = current('repatch', window.atelierProject(), job.id);
      if (!button.isConnected || pendingSkips.has(key) || latest?.project !== job.project ||
          latest?.state !== 'running' || latest.can_cancel === false ||
          latest.skip_mod?.token !== candidate.token || latest.skip_mod.pending) return;
      pendingSkips.add(key);
      if (document.activeElement === button) fallback.focus({preventScroll:true});
      button.disabled = true;
      try {
        const response = await request('/api/jobs/' + encodeURIComponent(job.id) + '/skip_mod', {
          method:'POST', headers:{'Content-Type':'application/json'},
          body:JSON.stringify({token:candidate.token}),
        }, job.project);
        if (response.job && keyOf(response.job) === keyOf(job)) {
          const next = notify(response.job);
          if (button.isConnected && active.has(next.state)) update(next);
        }
        await refresh();
        if (!response.ok) window.toast?.(response.error || 'That mod is no longer active.', 'warning');
      } catch (error) {
        window.toast?.(error.message, 'warning');
      } finally {
        pendingSkips.delete(key);
        if (button.isConnected) button.disabled = !!current('repatch', job.project, job.id)?.skip_mod?.pending;
      }
    });
    return button;
  }
  // Keep the same header, status node and measured bar while either view
  // follows this job. Only the package-local control is keyed to the Skip token.
  const repatchRows = new WeakMap();
  function repatchHeader(target, initial, inActivity = false) {
    const header = el('div', undefined, 'job-progress');
    const line = el('div', undefined, inActivity ? 'job-progress-line' : 'job-progress-line repatch-progress-line');
    const name = el('strong', initial.label, 'job-name');
    const identity = el('small', undefined, 'job-identity');
    const state = el('span', undefined, 'job-state');
    const phase = el('span', undefined, 'job-phase');
    phase.setAttribute('role','status');
    phase.setAttribute('aria-live','polite');
    phase.setAttribute('aria-atomic','true');
    phase.tabIndex = -1;
    phase.dataset.jobAction = 'status';
    const spinner = el('span', undefined, 'spinner');
    spinner.setAttribute('aria-hidden','true');
    state.append(phase);
    line.append(name, identity, state);
    const detail = el('div', undefined, 'job-current');
    const currentFile = el('span', undefined, 'job-detail');
    const ordinal = el('span', undefined, 'job-position');
    const stage = el('span', undefined, 'job-stage');
    const file = el('span', undefined, 'job-file');
    const counts = el('span', undefined, 'job-count');
    const findings = el('span', undefined, 'muted job-scan-findings');
    findings.hidden = true;
    currentFile.append(ordinal, stage, file);
    detail.append(currentFile, counts);
    const bar = el('progress');
    const actions = el('div', undefined, 'job-actions');
    header.append(line, detail, actions);
    actions.before(findings);
    target.replaceChildren(header);
    const cancel = inActivity && cancelAction(initial, phase);
    if (inActivity) {
      if (window.openRepatcher) linkRepatch(target, initial, actions);
      actions.append(cancel);
    }
    let skip, skipKey;
    const put = (node, value) => { if (node.textContent !== value) node.textContent = value; };
    function update(job) {
      const label = job.label || initial.label;
      const single = label === 'Repatch mod';
      const scan = label === 'Check mods folder' && job.folder_check;
      const count = repatchProgress(job);
      const candidate = job.state === 'running' && job.can_cancel !== false && job.skip_mod?.token ? job.skip_mod : null;
      put(name, label);
      put(identity, job.id ? 'Job ' + job.id.slice(0, 8) : '');
      if (identity.hidden !== !job.id) identity.hidden = !job.id;
      if (job.id && identity.title !== job.id) identity.title = job.id;
      put(phase, repatchPhase({...job, label}));
      put(ordinal, count?.position ? (single ? 'Asset ' : 'Mod ') + count.position + ' of ' + count.total + ' · ' : '');
      const step = job.stage || '';
      put(stage, step);
      const modName = scan?.name || candidate?.name;
      put(file, modName && !step.includes(modName) ? modName : '');
      const interim = [scan?.already_fixed > 0 ? scan.already_fixed + ' already fixed' : '',
        scan?.skipped > 0 ? scan.skipped + ' skipped' : ''].filter(Boolean).join(' · ');
      put(findings, interim);
      if (findings.hidden !== !interim) findings.hidden = !interim;
      put(counts, count ? count.completed + ' of ' + count.total + ' processed' : '');
      if (counts.hidden !== !count) counts.hidden = !count;
      if (count) {
        spinner.remove();
        const unit = single ? 'Assets processed' : label === 'Check mods folder'
          ? 'Mod packages checked' : 'Mods processed';
        if (bar.getAttribute('aria-label') !== unit) bar.setAttribute('aria-label', unit);
        if (bar.getAttribute('aria-valuetext') !== counts.textContent)
          bar.setAttribute('aria-valuetext', counts.textContent);
        if (bar.max !== count.total) bar.max = count.total;
        if (!bar.hasAttribute('value') || bar.value !== count.completed) bar.value = count.completed;
        if (!bar.parentNode) actions.before(bar);
      } else {
        bar.remove();
        if (!inActivity && !spinner.parentNode) line.prepend(spinner);
      }
      const key = candidate && JSON.stringify([candidate.token, candidate.pending]);
      if (skipKey !== key) {
        if (skip && document.activeElement === skip) phase.focus({preventScroll:true});
        skip?.remove();
        skip = candidate && skipAction(job, phase, update);
        if (skip) actions.insertBefore(skip, cancel || null);
        skipKey = key;
      }
      if (cancel) {
        const locked = !job.can_cancel || job.state === 'cancelling' || cancel.hasAttribute('aria-busy');
        if (locked && document.activeElement === cancel) phase.focus({preventScroll:true});
        if (cancel.disabled !== locked) cancel.disabled = locked;
      }
    }
    update(initial);
    return update;
  }
  function updateExportTrace(row, job) {
    if (job.kind !== 'export') return;
    const phases = exportTrace(job);
    let details = row.querySelector('.job-trace');
    if (!phases.length) { details?.remove(); return; }
    if (!details) {
      details = el('details', undefined, 'job-trace');
      const summary = el('summary', 'Stage timings');
      summary.dataset.jobAction = 'trace';
      const scale = el('p', '', 'job-trace-scale');
      const branch = el('li', undefined, 'job-trace-branch');
      branch.append(el('span', 'After build'), el('ol', undefined, 'job-trace-after'));
      const list = el('ol', undefined, 'job-trace-list');
      list.append(branch);
      details.append(summary, scale, list);
      // Recovery / Cancel remain at their usual positions and never travel.
      row.append(details);
    }
    const list = details.querySelector('.job-trace-list');
    const branch = details.querySelector('.job-trace-branch');
    const extra = branch.querySelector('ol');
    const scale = details.querySelector('.job-trace-scale');
    const key = JSON.stringify(phases);
    if (list.dataset.traceKey === key) return;
    list.dataset.traceKey = key;
    const duration = ms => Number.isSafeInteger(ms) && ms >= 0
      ? (ms < 100 ? ms + ' ms' : (ms / 1000).toFixed(2) + ' s') : '';
    const measured = phase => Number.isSafeInteger(phase.duration_ms) && phase.duration_ms >= 0;
    const end = Math.max(0, ...phases.filter(measured).map(phase => phase.offset_ms + phase.duration_ms));
    scale.hidden = end === 0;
    scale.textContent = end > 0 ? 'Elapsed from start · 0 to ' + duration(end) : '';
    branch.hidden = !phases.some(phase => phase.afterBuild);
    const existing = new Map([...list.querySelectorAll('[data-phase-key]')].map(node => [node.dataset.phaseKey, node]));
    for (const phase of phases) {
      let line = existing.get(phase.phase);
      existing.delete(phase.phase);
      if (!line) {
        line = el('li', undefined, 'job-trace-stage');
        line.dataset.phaseKey = phase.phase;
        // Insert core milestones before the optional ending; don't move existing nodes on polls.
        line.append(el('span', phase.label), el('span', '', 'job-trace-duration'));
        if (phase.afterBuild) extra.append(line);
        else branch.before(line);
      }
      line.dataset.phaseState = phase.state;
      if (phase.state === 'running') line.setAttribute('aria-current', 'step');
      else line.removeAttribute('aria-current');
      const status = [phase.outcome, duration(phase.duration_ms)].filter(Boolean).join(' · ');
      if (line.children[1].textContent !== status) line.children[1].textContent = status;
      let track = line.querySelector('.job-trace-track');
      if (end > 0 && measured(phase) && phase.duration_ms > 0) {
        if (!track) {
          track = el('span', undefined, 'job-trace-track');
          track.setAttribute('aria-hidden','true');
          track.append(el('span', undefined, 'job-trace-bar'));
          line.append(track);
        }
        track.firstElementChild.style.setProperty('--trace-offset', phase.offset_ms / end * 100 + '%');
        track.firstElementChild.style.setProperty('--trace-duration', phase.duration_ms / end * 100 + '%');
      } else track?.remove();
    }
    for (const line of existing.values()) line.remove();
  }

  function updateRowProgress(row, job) {
    const stage = row.querySelector('.job-stage'), counts = row.querySelector('.job-count');
    const step = job.stage || '';
    const total = Number(job.total), current = Number(job.current) || 0;
    if (stage.textContent !== step) stage.textContent = step;
    // Terminal Repatch snapshots can retain the last ordinal even on Cancel.
    // Only the result below can say how many items actually finished.
    const countText = job.kind !== 'repatch' && total > 0 ? current + ' / ' + total : '';
    if (counts.textContent !== countText) counts.textContent = countText;
    if (counts.hidden !== !countText) counts.hidden = !countText;
    updateExportTrace(row, job);
  }
  const knownAssetJobs = new Set(['asset-add', 'asset-revert', 'mesh-replace']);
  const supportedEditors = new Set(['texture', 'material', 'curve', 'vfx', 'widget', 'mesh', 'audio']);
  function finishedAsset(job) {
    const result = job.result;
    if (job.state !== 'succeeded' || !result?.ok) return null;
    const record = knownAssetJobs.has(job.kind) ? result
      : job.kind === 'import' && result.results?.length === 1 ? result.results[0]
      : job.kind === 'mod-add' && result.added?.length === 1 ? result.added[0] : null;
    return typeof record?.game_rel === 'string' && record.game_rel ? record : null;
  }
  function actionForAsset(job, record) {
    const action = el('button','Go to asset','btn');
    action.title = record.name || record.game_rel;
    const notice = el('p',undefined,'warning');notice.setAttribute('role','status');notice.hidden=true;
    action.addEventListener('click', () => {
      if (job.project !== window.atelierProject()) return;
      const matches = (window.AtelierModTray?.items() || []).filter(item =>
        item.game_rel === record.game_rel && (!record.token || item.token === record.token));
      const item = matches.length === 1 ? matches[0] : null;
      const token = item?.token && CSS.escape(item.token);
      const row = token && [...document.querySelectorAll(
        `#workspace-dock .workspace-slot[data-token="${token}"], #sidebar-list .sb-item[data-token="${token}"]`
      )].find(node=>node.dataset.gameRel===item.game_rel && node.getClientRects().length);
      const canOpen = item && supportedEditors.has(item.file_type) && typeof window.handleImportedFileAction==='function';
      if (!row && !canOpen) {
        notice.hidden=false;
        notice.textContent=item ? 'This asset is hidden by the current Mod tray view.' : 'This asset is no longer in the project’s Mod tray.';
        return;
      }
      overlay.classList.remove('active');
      shownJobs = null;
      if (row) {
        if (!row.hasAttribute('tabindex')) row.tabIndex=-1;
        row.focus({preventScroll:true});row.scrollIntoView({block:'nearest',inline:'nearest',behavior:'instant'});
      } else {
        activityButton.focus({preventScroll:true});
        window.handleImportedFileAction(item);
      }
    });
    return [action,notice];
  }
  function revealButton(job, label, input) {
    const reveal = el('button', label, 'btn');
    reveal.type = 'button';
    reveal.addEventListener('click', async () => {
      try {
        const opened = await request('/api/open_export_folder', {method:'POST', body:JSON.stringify(input)}, job.project);
        if (!opened.ok) throw Error(opened.error || 'Could not show the selected files.');
      } catch (error) { window.toast?.(error.message, 'warning'); }
    });
    return reveal;
  }
  function repairCategory(item) {
    if (item.skipped) return 'Skipped';
    if (item.status === 'review' || item.issues?.length || item.issue || item.fixed === false) return 'Needs review';
    if (item.already_fixed) return 'Already fixed';
    if (item.status === 'repaired' || item.fixed || item.files?.length) return 'Repaired';
    if (item.copy_only) return 'Copies only';
    if (item.ready || item.status === 'repairable') return 'Ready to fix';
    return 'Unchanged';
  }
  function repairFilters(items, onChange, previous) {
    const controls = el('div', undefined, 'repair-filters');
    const search = el('input'), outcome = el('select');
    search.type = 'search';
    search.placeholder = 'Search by filename';
    search.setAttribute('aria-label', 'Search mods by filename');
    outcome.setAttribute('aria-label', 'Filter repair results');
    const categories = new Set(items.map(repairCategory));
    for (const label of ['All', 'Repaired', 'Needs review', 'Already fixed', 'Skipped', 'Unchanged', 'Ready to fix', 'Copies only']) {
      if (label === 'All' || categories.has(label)) outcome.add(new Option(label, label));
    }
    function filter() {
      const query = search.value.trim().toLowerCase();
      onChange(items.filter(item => (outcome.value === 'All' || repairCategory(item) === outcome.value)
        && (!query || String(item.name).toLowerCase().includes(query))));
    }
    search.addEventListener('input', filter);
    outcome.addEventListener('change', filter);
    controls.append(search, outcome);
    if (previous) {
      search.value = previous.query;
      if (categories.has(previous.category)) outcome.value = previous.category;
      filter();
    }
    return controls;
  }
  function packageOutcome(item) {
    if (item.skipped) return 'Skipped';
    if (item.fixed !== undefined) return item.fixed ? 'Replaced' : 'Not replaced';
    if (item.files?.length) return item.issues?.length ? 'Copy saved for review' : 'Copy saved';
    return repairCategory(item);
  }
  function repairSummary(result) {
    const {batch, checked, fixable, copyable = fixable, fixed, packages = [], mods} = result;
    const previous = (mods || packages).filter(item => item.already_fixed).length;
    const remembered = previous ? ` · ${previous} already fixed` : '';
    if (mods) {
      const count = status => mods.filter(item => item.status === status).length;
      const changed = count('repaired'), ready = count('repairable');
      const totals = [`${checked ?? mods.length} checked`];
      if (changed || result.replace) totals.push(`${changed} replaced`);
      if (ready) totals.push(`${ready} ready to fix`);
      totals.push(`${count('review')} to review`, `${count('unchanged') - previous} unchanged`);
      return totals.join(' · ') + remembered;
    }
    if (batch) {
      const skipped = (batch.user_skipped || 0) + (batch.vfx_skipped || 0) + (batch.not_selected || 0);
      return `${batch.checked} scanned · ${batch.saved} saved · ${batch.review} to review`
        + (skipped ? ` · ${skipped} skipped` : '') + remembered;
    }
    if (fixed !== undefined) {
      const skipped = packages.filter(item => item.skipped).length;
      const failed = packages.length - fixed - skipped;
      return (fixed === 1 ? '1 mod replaced' : `${fixed} mods replaced`)
        + (failed ? ` · ${failed} not replaced` : '') + (skipped ? ` · ${skipped} skipped` : '');
    }
    const copyOnly = copyable - fixable;
    return `${checked} checked · ${fixable} ready to fix`
      + (copyOnly ? ` · ${copyOnly} copy only` : '') + remembered + ' · No mods were replaced.';
  }
  function repairNotes(item) {
    return [item.skipped, item.reason, item.copy_only, item.issue, ...(item.issues || [])].filter(Boolean);
  }
  function backupPath(item) {
    return item.status === 'repaired' ? item.backup_path : item.fixed && item.backup;
  }
  function diagnosticName(name) {
    const file = String(name || '').split(/[\\/]/).pop();
    if (!/^[\p{L}\p{N}\p{M} .,()'’_·—–-]{1,160}\.(pak|utoc|ucas|zip|7z|rar)$/iu.test(file)) return 'Mod';
    const sensitive = /(?:token|(?:^|[^\p{L}\p{N}]|api|private)key|secret|pass(?:word|phrase|code)|unlock|\baes\b|bearer|credential|authori[sz]ation|cookie|[a-f0-9]{24}|[a-z0-9_-]{40})/iu;
    return sensitive.test(file) ? 'Mod' : file;
  }
  // Even short, plain tool messages can include personal data. Copy only known
  // outcomes verbatim and summarise everything else by category.
  const repairOutcomes = new Set([
    'Not selected', 'Copies only', 'VFX-only mod', 'Skipped by request',
    'Already fixed. The mod files are unchanged.',
    'No missing stock paths found in the package directory.', 'Verified and replaced. Original backed up.',
    'This repair overlaps another installed mod.', 'Another active mod uses the same assets.',
    'Some asset paths or other edits need manual review. No partial repair was made.',
  ]);
  function diagnosticReason(note) {
    if (repairOutcomes.has(note)) return note;
    if (/conflict|also appears|overlap/i.test(note)) return 'Overlapping assets';
    if (/missing texture|texture.*missing/i.test(note)) return 'Missing texture';
    if (/material/i.test(note)) return 'Material issue';
    if (/texture/i.test(note)) return 'Texture issue';
    if (/mapping/i.test(note)) return 'Check the game mapping';
    if (/permission|access denied/i.test(note)) return 'Access denied';
    if (/archive|extract/i.test(note)) return 'Archive issue';
    return 'Details omitted for privacy';
  }
  // Large installed scans reference the original mods array. Filtered lists
  // and the drawer's status order must never change the meaning of an index.
  function repairConflicts(result, item, namesOnly = false) {
    if (!item.conflict_refs) return item.conflicts || [];
    const peers = new Map();
    for (const ref of item.conflict_refs) {
      const [number, spelling] = Array.isArray(ref) ? ref : [ref];
      const asset = result.conflict_assets[number];
      const path = spelling ?? asset.path;
      for (const source of ['installed', 'planned']) {
        for (const index of asset[source]) {
          const other = result.mods[index];
          if (other === item) continue;
          if (!peers.has(index)) peers.set(index, {name:other.name, paths:[], planned_paths:[]});
          if (namesOnly) continue;
          const conflict = peers.get(index);
          conflict.paths.push(path);
          if (source === 'planned') conflict.planned_paths.push(path);
        }
      }
    }
    // The catalogue is already sorted by case-folded relative filename.
    return [...peers.keys()].sort((a, b) => a - b).map(index => peers.get(index));
  }
  function appendRepairConflicts(parent, result, item, openNames, renderConflict) {
    // Preserve the inline view for small scans and previously saved jobs.
    if (!item.conflict_refs) {
      for (const conflict of item.conflicts || []) renderConflict(parent, conflict);
      return;
    }
    const details = el('details', undefined, 'repair-conflicts');
    const summary = el('summary', 'Conflicts');
    summary.setAttribute('aria-label', 'Conflicts · ' + item.name);
    details.append(summary);
    details.dataset.mod = item.name;
    function draw() {
      if (details.open) {
        openNames.add(item.name);
        if (details.childElementCount > 1) return;
        for (const conflict of repairConflicts(result, item)) renderConflict(details, conflict);
      } else {
        openNames.delete(item.name);
        details.replaceChildren(summary);
      }
    }
    if (openNames.has(item.name)) {
      details.open = true;
      draw();
    }
    details.addEventListener('toggle', draw);
    parent.append(details);
  }
  function repairReport(result) {
    const version = value => /^\d{1,10}(?:[._-]\d{1,6}){0,3}(?:\.usmap)?$/i.test(value) ? value : 'unknown';
    const lines = [`Atelier ${version(result.atelier_version)} · Mapping ${version(result.mapping_version)}`];
    if (result.ok === false) {
      lines.push('Repair failed', diagnosticReason(result.error), ...compatibilityLines(result));
      return lines.join('\n');
    }
    const action = result.mods ? (result.replace ? 'Fix and replace' : result.replace === false
      ? 'Check texture paths' : 'Installed texture repairs')
      : result.batch ? 'Save copies' : result.fixed !== undefined ? 'Replace originals' : 'Check folder';
    lines.push(action, repairSummary(result));
    for (const item of result.mods || result.packages || []) {
      const notes = repairNotes(item).map(diagnosticReason);
      for (const other of repairConflicts(result, item, true)) notes.push('Conflict with ' + diagnosticName(other.name));
      if (backupPath(item)) notes.push('Backup saved');
      lines.push(['- ' + diagnosticName(item.name), packageOutcome(item), ...new Set(notes)].join(' · '));
    }
    lines.push(...compatibilityLines(result));
    return lines.join('\n');
  }
  function repairDiagnostics(result) {
    const group = el('div', undefined, 'repair-diagnostics');
    const copy = el('button', 'Copy repair diagnostics', 'btn');
    copy.type = 'button';
    const status = el('span', '', 'muted');
    status.setAttribute('role', 'status');
    copy.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(repairReport(result));
        status.textContent = 'Repair diagnostics copied.';
      } catch (_) {
        status.textContent = 'Could not copy. Check clipboard access and try again.';
      }
    });
    group.append(copy, status);
    return group;
  }
  function folderResults(row, job, previous) {
    const result = job.result, items = result.mods || result.packages || [];
    row.append(el('p', repairSummary(result)));
    if (result.batch && result.report) row.append(revealButton(job, 'Show report and copies', {select:result.report}));
    row.append(repairDiagnostics(result));
    if (!items.length) return;
    const details = el('details', undefined, 'job-folder-details');
    details.append(el('summary', items.some(backupPath) ? 'Mod details and backups' : 'Mod details'));
    row.append(details);
    // History can contain several large folders. Build the lists only when requested.
    function showPackages() {
      if (!details.open || details.querySelector('ul')) return;
      const list = el('ul'), count = el('p', undefined, 'muted');
      const openNames = previous?.conflicts || new Set();
      count.setAttribute('role', 'status');
      function draw(matches) {
        count.textContent = matches.length ? `${matches.length} of ${items.length} mods` : 'No mods match these filters.';
        list.replaceChildren();
        for (const item of matches) {
          const entry = el('li'), info = el('div', item.name + ' · ' + packageOutcome(item));
          for (const note of repairNotes(item)) {
            info.append(el('p', note, repairCategory(item) === 'Needs review' ? 'warning' : 'muted'));
          }
          appendRepairConflicts(info, result, item, openNames, (target, conflict) => {
            target.append(el('p', 'Also used by ' + conflict.name, 'warning'));
            const planned = new Set(conflict.planned_paths);
            for (const path of conflict.paths) {
              target.append(el('p', (planned.has(path) ? 'Planned repair · ' : '') + path, 'job-path'));
            }
          });
          entry.append(info);
          const path = backupPath(item);
          if (path) {
            if (item.original_folder) info.append(el('p', 'Original folder · ' + item.original_folder, 'job-path'));
            const backup = revealButton(job, 'Show backup', {select:path});
            backup.setAttribute('aria-label', 'Show backup for ' + item.name);
            entry.append(backup);
          } else if (item.status === 'repaired' && item.backup) {
            info.append(el('p', 'Backup · ' + item.backup, 'job-path'));
          }
          list.append(entry);
        }
      }
      details.append(repairFilters(items, draw, previous), count, list);
      if (!previous) draw(items);
    }
    details.addEventListener('toggle', showPackages);
    if (previous?.open) {
      details.open = true;
      showPackages();
    }
  }
  function render(rows) {
    const project = window.atelierProject();
    const signature = JSON.stringify([project, rows]);
    if (signature === rendered) return;
    rendered = signature;
    const focused = document.activeElement, focusedRow = focused.closest?.('.job-row');
    const action = node => node.dataset.jobAction || node.getAttribute('aria-label') || node.textContent;
    const focusAction = focusedRow && action(focused);
    const caret = focused.selectionStart;
    for(const kept of rowGlyphs.values())kept.used=false;
    if (renderedProject !== project || !body.childElementCount) {
      renderedProject = project;
      body.replaceChildren(el('p', 'Project: ' + (project || 'Default project')),
        el('p', 'Jobs belong to this project. Results marked “This session” clear when Atelier closes.'));
    }
    body.querySelector('.job-empty')?.remove();
    if (!rows.length) {
      const empty = el('div', undefined, 'job-empty');
      body.append(empty);
      window.AtelierPolish?.empty(empty, 'No jobs yet.', 'Imports and exports will appear here.');
    }
    // A changed Skip token in one job must not rebuild another job's controls,
    // selection or progress glyph. Keep the article itself across state changes.
    const existing = new Map([...body.querySelectorAll('.job-row')].map(row => [row.dataset.jobId, row]));
    let cursor = body.querySelector('.job-row');
    for (const job of rows) {
      const row = existing.get(job.id) || el('article', undefined, 'job-row');
      existing.delete(job.id);
      if (!row.dataset.jobId) row.dataset.jobId = job.id;
      if (row !== cursor) body.insertBefore(row, cursor);
      cursor = row.nextElementSibling;
      const {stage: step, current, total, updated, updated_at, export_asset, export_trace, ...structure} = job;
      const liveRepatch = job.kind === 'repatch' && active.has(job.state);
      const shape = liveRepatch ? 'live-repatch' : JSON.stringify(structure);
      if (rowShapes.get(row) === shape) {
        if (liveRepatch) repatchRows.get(row)(job);
        else updateRowProgress(row, job);
        const kept = rowGlyphs.get(keyOf(job));
        if (kept) kept.used = true;
        continue;
      }
      rowShapes.set(row, shape);
      const details = row.querySelector('.job-folder-details[open]');
      const expanded = details && {
        open: true, query: details.querySelector('input')?.value || '', category: details.querySelector('select')?.value,
        conflicts: new Set([...details.querySelectorAll('.repair-conflicts[open]')].map(node => node.dataset.mod)),
      };
      const trace = row.querySelector('.job-trace');
      row.replaceChildren();
      row.classList.remove('job-repatch');
      row.onclick = null;
      if (liveRepatch) {
        repatchRows.set(row, repatchHeader(row, job, true));
        decorateState(row, job);
        continue;
      }
      repatchRows.delete(row);
      // The label carries the outcome; the glyph beside it only gives it character.
      const warned = jobGlyph(job) === 'warning', state = el('span', warned ? 'Succeeded with warnings' : job.state, 'job-state');
      if (warned) state.dataset.outcome = 'warning';
      row.append(el('strong', job.label), state);
      const identity = el('small', job.local ? 'This session · ' + job.id.split('-').at(-1)
        : 'Job ' + job.id.slice(0, 8), 'job-identity');
      identity.title = job.id;
      row.append(identity);
      decorateState(row, job);
      const stage = el('p', undefined,'job-stage'); stage.setAttribute('role', 'status');
      stage.tabIndex = -1;
      stage.dataset.jobAction = 'status';
      row.append(stage, el('p', undefined, 'job-count'));
      const result = job.result || {};
      if (job.error || result.error || job.state === 'cancelled' || job.state === 'interrupted') {
        const reason = result.error || job.error;
        const hint = result.built && !result.ok ? result.kit_failed
          ? 'The mod was built. Check the release kit folder before retrying.'
          : 'The mod was built but not installed. Check the mods folder in Settings.'
          : job.state === 'cancelled' ? 'Cancelled. Check what finished before starting again.'
          : job.state === 'interrupted' ? 'Check the output before starting another job.'
          : /missing|not found|dependency|not installed/i.test(reason) ? 'Check the required files and tools in Settings.'
          : /validat|invalid|unsupported/i.test(reason) ? 'Check the selected file and its format.'
          : 'Check the error details before trying again.';
        row.append(el('p', hint, 'job-recovery'));
        if (reason) {
          const details = el('details', undefined, 'job-error');
          details.append(el('summary', 'Error details'), el('p', reason, 'job-path'));
          if (job.error && job.error !== reason) details.append(el('p', job.error, 'job-path'));
          row.append(details);
        }
      }
      if (job.kind === 's-map-process' && result.ok) {
        row.append(el('p', `${result.processed.length} S maps processed; ${result.skipped.length} skipped.`));
        for (const pair of result.processed) row.append(el('p', `${pair.d} → ${pair.s}`, 'job-path'));
        for (const skipped of result.skipped) row.append(el('p', `${skipped.d || skipped.s}: ${skipped.reason}`, 'job-path'));
        if (result.backup) row.append(el('p', 'Backups: ' + result.backup, 'job-path'));
      }
      const outputPath = result.replacement?.path || result.pak_path || result.pak;
      if (outputPath) row.append(el('p', outputPath, 'job-path'));
      const actions = active.has(job.state) && !job.local ? el('div', undefined, 'job-actions') : null;
      if (actions) {
        if (['export','import'].includes(job.kind)) linkRunningJob(job, actions);
        actions.append(cancelAction(job, stage));
        row.append(actions);
      } else if (job.kind === 'export') linkExport(row, job);
      if ((job.kind === 'repatch' && (result.batch || Array.isArray(result.packages)
          || (job.state === 'failed' && result.mapping_version)))
          || job.kind === 'installed-texture-repair') {
        if (job.state === 'succeeded' && result.ok) folderResults(row, job, expanded);
        else if (job.state === 'failed' && result.error) row.append(repairDiagnostics(result));
      } else if (result.ok || result.built) {
        if (job.kind === 'export' || job.kind === 'repatch') {
          const locations = result.replacement
            ? [['Show replaced mod', {job_id:job.id, artifact:'replacement'}], ['Show backup', {job_id:job.id, artifact:'backup'}]]
            : [['Show exported files', outputPath ? {select:outputPath} : {}]];
          for (const [label, input] of locations) row.append(revealButton(job, label, input));
        }
      }
      const asset = finishedAsset(job);
      if(asset)row.append(...actionForAsset(job,asset));
      if (trace) row.append(trace);
      updateRowProgress(row, job);
    }
    for (const row of existing.values()) row.remove();
    for (const [id, kept] of rowGlyphs) if (!kept.used) { try { kept.glyph.destroy(); } catch (_) {} rowGlyphs.delete(id); }
    seatNewRows(project);
    updateActivity();
    if (focusedRow && document.activeElement !== focused && overlay.classList.contains('active')) {
      const row = focusedRow.isConnected ? focusedRow : null;
      const controls = [...(row?.querySelectorAll('button:not(:disabled), summary, input, select') || [])];
      // Never transfer a missing action to its neighbour (especially Cancel).
      const target = controls.find(node => action(node) === focusAction) || row?.querySelector('[data-job-action="status"]') || body.parentElement;
      target.focus({preventScroll: true});
      if (target.type === 'search' && Number.isInteger(caret)) target.setSelectionRange(caret, caret);
    }
  }
  function connectionNotice(message = '') {
    const existing=body.querySelector('.job-connection-notice');
    if(!message) { existing?.remove();return; }
    if(existing) { if(existing.textContent!==message)existing.textContent=message;return; }
    const notice=el('p',message,'warning job-connection-notice');
    notice.setAttribute('role','status');body.prepend(notice);
  }
  async function refresh() {
    if (!window.atelierFetch) return;
    const project = window.atelierProject();
    const sequence = ++historyRequest;
    const prior = serverRows.filter(job => job.project === project);
    const known = renderedHistory?.project === project && renderedHistory?.revision;
    const result = await request('/api/jobs', known ? {headers: {'X-Atelier-Jobs-Revision': known}} : {}, project);
    if (sequence !== historyRequest || project !== window.atelierProject()) return;
    connectionNotice();
    if (result.unchanged) return;
    serverRows = (result.jobs || []).filter(job => job.project === project)
      .map(job => notify(job, {update: false}));
    // A vanished job must not leave a phantom spinner or a Cancel target. A
    // limited history may omit older workers, and a concurrent poll may have
    // already supplied a newer snapshot; neither case means the job vanished.
    const retained = new Set(serverRows.map(keyOf));
    const oldest = serverRows.at(-1)?.created;
    for (const job of prior) {
      const key = keyOf(job);
      if (retained.has(key) || live.get(key) !== job || (active.has(job.state) && job.created < oldest)) continue;
      live.delete(key);
      liveSig.delete(key);
    }
    updateActivity();
    // Mounting hidden row glyphs forces layout during the export handoff.
    // Both routes back to Activity draw the latest rows before refreshing.
    if (overlay?.classList.contains('active') || !document.getElementById('export-review-overlay')?.classList.contains('active')) {
      drawHistory();
    }
    renderedHistory = {project, revision: result.revision};
  }
  async function tick() {
    timer = 0;
    if (hidden || document.hidden || polling) return;
    polling = true;
    try { await refresh(); }
    catch (_) { if (overlay?.classList.contains('active')) connectionNotice('Connection unavailable. Activity will reconnect automatically.'); }
    finally {
      polling = false;
      if (!hidden && !document.hidden) timer = setTimeout(tick, 2200);
    }
  }
  document.addEventListener('visibilitychange', () => {
    if (hidden || !activityButton) return;
    if (document.hidden) { clearTimeout(timer); timer = 0; }
    else if (!timer) tick();
  });
  function init() {
    activityButton = el('button', 'Activity', 'menu-btn job-activity-button');
    activityButton.id = 'job-activity';
    activityButton.setAttribute('aria-haspopup', 'dialog');
    activityButton.setAttribute('aria-expanded', 'false');
    activityButton.setAttribute('aria-controls', 'job-overlay');
    document.getElementById('topbar').insertBefore(activityButton, document.getElementById('menu-btn'));
    overlay = el('div', undefined, 'overlay job-overlay'); overlay.id = 'job-overlay';
    const panel = el('section', undefined, 'modal job-modal'); panel.tabIndex = -1;
    panel.setAttribute('role', 'dialog'); panel.setAttribute('aria-modal', 'true'); panel.setAttribute('aria-labelledby', 'job-title');
    const title = el('h2', 'Activity'); title.id = 'job-title'; title.tabIndex = -1;
    const header = el('div', undefined, 'job-header');
    const dismiss = el('button', undefined, 'sb-clear'); dismiss.id = 'job-close'; dismiss.type = 'button';
    dismiss.setAttribute('aria-label', 'Close activity'); dismiss.title = 'Close activity';
    const icon = el('i'); icon.dataset.lucide = 'x'; icon.setAttribute('size', '16');
    dismiss.append(icon); header.append(title, dismiss);
    body = el('div', undefined, 'job-body');
    const close = el('button', 'Close', 'btn');
    dismiss.addEventListener('click', hide);
    close.addEventListener('click', hide);
    panel.append(header, body, close); overlay.append(panel); document.body.append(overlay);
    window.lucide?.createIcons({nodes: [dismiss]});
    activityButton.addEventListener('click', async () => {
      activityButton.setAttribute('aria-expanded', 'true');
      overlay.classList.add('active'); panel.focus(); shownJobs = null;
      drawHistory();
      shownJobs = null; // The initial server fetch is still part of the baseline.
      try { await refresh(); } catch (error) { connectionNotice(error.message); }
      // The rows the panel opened on are its baseline, even when the refresh found nothing new to draw.
      if (overlay.classList.contains('active') && !shownJobs) seatNewRows(window.atelierProject());
    });
    window.AtelierJobDialogs.trap(overlay, panel, hide);
    timer = setTimeout(tick, 400);
  }
  window.AtelierJobDialogs = {
    el,
    trap(overlay, panel, hide) {
      overlay.addEventListener('keydown', event => {
        if (event.defaultPrevented) return;
        if (event.key === 'Escape') {
          event.stopPropagation();
          // Let the browser dismiss an open select before Escape can close the dialog.
          if (CSS.supports('selector(select:open)') && panel.querySelector('select:open')) return;
          event.preventDefault();
          hide();
        }
        if (event.key !== 'Tab') return;
        const nodes = [...panel.querySelectorAll('button:not(:disabled),input:not(:disabled),select:not(:disabled),summary,a[href]')].filter(n => n.getClientRects().length);
        const first = nodes[0], last = nodes[nodes.length-1];
        if (!first) { event.preventDefault(); panel.focus(); }
        else if (event.shiftKey && (document.activeElement === first || document.activeElement === panel)) { event.preventDefault(); last.focus(); }
        else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
      });
    },
  };
  window.AtelierJobs = {
    compatibilityWarning, compatibilityLines,
    repairFilters, repairCategory, repairDiagnostics, appendRepairConflicts, repatchProgress, repatchHeader,
    current, beginLocal, bindHandoff, exportTrace,
    projectChanged() {
      updateActivity();
      if (overlay?.classList.contains('active')) drawHistory();
    },
    async run(path, options = {}) {
      // onUpdate receives each job snapshot, for a page that shows the stage in its own status line.
      const {project = window.atelierProject(), onUpdate, ...opts} = options;
      if ((opts.method || 'GET').toUpperCase() === 'POST' && !(opts.body instanceof FormData)) {
        const input = JSON.parse(opts.body || '{}');
        opts.body = JSON.stringify({...input, background: true});
      }
      const result = await request(path, opts, project);
      // Keep old callers and fixture responses compatible.
      if (!result.job_id) return result;
      if (result.job && result.job.id === result.job_id && result.job.project === project) {
        const job = notify(result.job);
        try { onUpdate?.(job); } catch (_) { /* optional progress rendering */ }
      }
      return window.AtelierJobs.follow(result.job_id, project, onUpdate);
    },
    async follow(jobId, project, onUpdate) {
      let failures = 0;
      while (!hidden) {
        await delay(350);
        try {
          const payload = await request('/api/jobs/' + encodeURIComponent(jobId), {}, project);
          if (payload.job?.id !== jobId || payload.job.project !== project) {
            return {ok:false, interrupted:true, error:'Job status is unavailable. Check Activity before retrying.'};
          }
          const job = notify(payload.job);
          failures = 0;
          try { onUpdate?.(job); } catch (_) {}
          if (!active.has(job.state)) return job.result || {ok: false, interrupted: job.state === 'interrupted', error: job.error || job.stage};
        } catch (error) {
          // Reconnect to the same job; never resubmit a build after a dropped response.
          if (++failures >= 30) return {ok: false, error: 'Connection lost. Check Activity before retrying; the job may still be running.'};
          await delay(1000);
        }
      }
      return {ok: false, error: 'This view was closed. Reopen Activity to check the job.'};
    },
    async cancelCurrent(kind, project = window.atelierProject(), id) {
      const job = current(kind, project, id);
      if (!job) return {ok: false, error: 'Waiting for the job to start. Check Activity.'};
      return cancel(job, project);
    },
    refresh,
  };
  window.addEventListener('pagehide', () => { hidden = true; clearTimeout(timer); });
  document.addEventListener('DOMContentLoaded', init);
})();
