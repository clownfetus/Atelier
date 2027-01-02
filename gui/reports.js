// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Report a problem, Share an idea and My reports. The backend builds and sends each report
// (atelier/report_client.py); this page never sees a report's secret. Nothing is attached
// unless the person ticks it, and "See exactly what's sent" opens the same bytes that go.
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const MAX_SHOTS = 5, MAX_SHOT_BYTES = 4 * 1024 * 1024, MAX_EDGE = 2560;
  const request = async (path, body) => {
    const options = body === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)};
    try {
      const reply = await fetch(path, {credentials: 'same-origin', cache: 'no-store', ...options});
      return await reply.json();
    } catch (error) {
      return {ok: false, error: 'Atelier could not reach its own server. Restart Atelier and try again.'};
    }
  };
  const size = bytes => bytes >= 1024 ** 2 ? `${(bytes / 1024 ** 2).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
  const when = iso => {
    const date = new Date(iso);
    return Number.isNaN(date.getTime()) ? '' : date.toLocaleDateString(undefined, {day: 'numeric', month: 'short', year: 'numeric'});
  };
  const icons = node => { try { window.lucide?.createIcons({nodes: [node]}); } catch (_) { /* Icons are decoration. */ } };

  // ── the form ───────────────────────────────────────────────────────────────
  let kind = 'problem', context = {}, shots = [], preview = null, previewKey = '', sending = false, opener = null, sent = false;

  function body() {
    const logs = kind === 'problem' && $('report-logs').checked;
    const days = Math.max(1, Math.min(30, Number.parseInt($('report-log-days').value, 10) || 3));
    return {
      kind, what_happened: $('report-what').value, trying_to_do: kind === 'problem' ? $('report-trying').value : '',
      name: $('report-name').value, context, log_days: logs ? days : 0,
      projects: kind === 'problem' ? [...$('report-projects').querySelectorAll('input:checked')].map(box => box.value) : [],
      screenshots: shots.map(shot => ({data: shot.data})),
    };
  }

  function status(text, tone = '') {
    const node = $('report-status');
    node.textContent = text;
    node.dataset.tone = tone;
  }

  function setKind(next) {
    kind = next === 'idea' ? 'idea' : 'problem';
    const idea = kind === 'idea';
    $('report-title').textContent = idea ? 'Share an idea' : 'Report a problem';
    $('report-what-label').textContent = idea ? 'What would make Atelier better for you?' : 'What happened?';
    $('report-trying-row').hidden = idea;
    $('report-attachments').hidden = idea;
    $('report-send').textContent = idea ? 'Send idea' : 'Send report';
    $('report-system').textContent = 'Always sent: Atelier version, install type, operating system, graphics card, game build, '
      + 'Blender version and free disk space. Never your name, folders or keys.';
  }

  async function loadProjects() {
    const holder = $('report-projects');
    holder.replaceChildren();
    const result = await request('/api/projects');
    const projects = (result.projects || []).slice().sort((a, b) => (b.mtime || 0) - (a.mtime || 0)).slice(0, 6);
    if (!projects.length) return;
    const heading = document.createElement('span');
    heading.className = 'report-projects-title';
    heading.textContent = 'Add projects (most recent first; sizes show in What\u2019s sent)';
    holder.append(heading);
    for (const project of projects) {
      const label = document.createElement('label');
      label.className = 'report-check';
      const box = document.createElement('input');
      box.type = 'checkbox';
      box.value = project.name;
      const count = project.asset_count ? ` \u00b7 ${project.asset_count} edited asset${project.asset_count === 1 ? '' : 's'}` : '';
      label.append(box, ` ${project.name}`);
      if (count) { const note = document.createElement('small'); note.textContent = count; label.append(note); }
      holder.append(label);
    }
  }

  function origin() {
    const parts = [];
    if (context.error) parts.push('From the error: ' + context.error.slice(0, 140));
    if (context.screen) parts.push(context.screen);
    if (context.job) parts.push(context.job);
    $('report-origin').textContent = parts.join(' \u00b7 ');
    $('report-origin').hidden = !parts.length;
  }

  async function open(options = {}) {
    if (sending) return;
    opener = document.activeElement;
    sent = false;
    context = {
      screen: String(options.screen || document.body?.dataset.page || '').slice(0, 80),
      error: String(options.error || '').slice(0, 2000),
      job: String(options.job || (options.experiment ? 'Experimental Atelier' : '')).slice(0, 200),
    };
    shots = [];
    preview = null;
    previewKey = '';
    setKind(options.kind);
    $('report-what').value = '';
    $('report-trying').value = '';
    $('report-logs').checked = false;
    $('report-preview').hidden = true;
    $('report-fallback').hidden = true;
    $('report-send').disabled = false;
    $('report-cancel').textContent = 'Cancel';
    status('');
    renderShots();
    origin();
    $('report-overlay').classList.add('active');
    $('report-what').focus({preventScroll: true});
    const listing = await request('/api/reports');
    if (listing.ok && !$('report-name').value) $('report-name').value = listing.name || '';
    if (kind === 'problem') await loadProjects();
  }

  function close() {
    if (sending) return;
    $('report-overlay').classList.remove('active');
    (opener?.isConnected ? opener : $('report-problem-btn'))?.focus({preventScroll: true});
  }

  // Screenshots: scaled to at most 2560 px on the long edge, PNG unless that is over 4 MB.
  async function addFiles(files) {
    for (const file of [...files]) {
      if (shots.length >= MAX_SHOTS) { status(`Add at most ${MAX_SHOTS} screenshots.`, 'warning'); break; }
      if (!/^image\/(png|jpeg|webp)$/.test(file.type)) { status('Screenshots must be PNG, JPEG or WebP pictures.', 'warning'); continue; }
      try {
        shots.push({name: file.name || 'Pasted screenshot', data: await shrink(file)});
      } catch (_) {
        status('That picture couldn\u2019t be read.', 'warning');
      }
    }
    previewKey = '';
    renderShots();
  }

  async function shrink(file) {
    const bitmap = await createImageBitmap(file);
    const scale = Math.min(1, MAX_EDGE / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement('canvas');
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    bitmap.close?.();
    let data = canvas.toDataURL('image/png');
    if (data.length * 0.75 > MAX_SHOT_BYTES) data = canvas.toDataURL('image/jpeg', 0.85);
    if (data.length * 0.75 > MAX_SHOT_BYTES) throw new Error('too large');
    return data;
  }

  function renderShots() {
    const list = $('report-shots');
    list.replaceChildren();
    shots.forEach((shot, index) => {
      const item = document.createElement('li');
      const image = document.createElement('img');
      image.src = shot.data;
      image.alt = `Screenshot ${index + 1}`;
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'btn';
      remove.textContent = 'Remove';
      remove.setAttribute('aria-label', `Remove screenshot ${index + 1}`);
      remove.addEventListener('click', () => { shots.splice(index, 1); previewKey = ''; renderShots(); });
      item.append(image, remove);
      list.append(item);
    });
  }

  async function prepare() {
    const current = body();
    const key = JSON.stringify(current);
    if (preview && key === previewKey) return preview;
    if (!current.what_happened.trim()) {
      status(kind === 'idea' ? 'Describe your idea first.' : 'Say what happened first.', 'warning');
      $('report-what').focus();
      return null;
    }
    status('Preparing the report\u2026');
    const result = await request('/api/report/preview', current);
    if (!result.ok) { status(result.error || 'The report couldn\u2019t be prepared.', 'warning'); return null; }
    preview = result;
    previewKey = key;
    status(result.over_limit ? `This report is ${size(result.total_bytes)}, over the 90 MB limit. Leave out a project or some logs.` : '',
      result.over_limit ? 'warning' : '');
    return result.over_limit ? null : result;
  }

  async function showPreview() {
    const manifest = await prepare() || preview;
    if (!manifest) return;
    const list = $('report-preview-files');
    list.replaceChildren();
    for (const file of manifest.files) {
      const item = document.createElement('li');
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'report-file';
      button.textContent = `${file.path} \u00b7 ${size(file.bytes)}`;
      button.addEventListener('click', () => openFile(manifest.id, file));
      item.append(button);
      list.append(item);
    }
    const total = document.createElement('li');
    total.className = 'report-total';
    total.textContent = `In all, ${size(manifest.total_bytes)} as one ZIP.`;
    list.append(total);
    $('report-preview').hidden = false;
    $('report-preview-text').hidden = true;
  }

  async function openFile(id, file) {
    const view = $('report-preview-text');
    const url = `/api/report/bundle/${encodeURIComponent(id)}/file?path=${encodeURIComponent(file.path)}`;
    view.hidden = false;
    view.replaceChildren();
    if (file.type === 'image') {
      const image = document.createElement('img');
      image.src = url;
      image.alt = file.path;
      view.append(image);
      return;
    }
    try {
      const reply = await fetch(url, {credentials: 'same-origin', cache: 'no-store'});
      if (file.type === 'zip') {
        const listing = await reply.json();
        view.textContent = (listing.entries || []).map(entry => `${entry.path}  ${size(entry.bytes)}`).join('\n') || 'This archive is empty.';
      } else {
        view.textContent = await reply.text();
      }
    } catch (_) {
      view.textContent = 'This file couldn\u2019t be opened. Open the form again.';
    }
  }

  async function send(event) {
    event.preventDefault();
    if (sent) { close(); openMyReports(); return; }
    if (sending) return;
    const manifest = await prepare();
    if (!manifest) return;
    sending = true;
    $('report-send').disabled = true;
    status(manifest.files.length > 1 ? `Sending ${size(manifest.total_bytes)}\u2026` : 'Sending\u2026');
    const result = await request('/api/report/send', {bundle_id: manifest.id, name: $('report-name').value});
    sending = false;
    $('report-send').disabled = false;
    if (result.ok) {
      sent = true;
      status(kind === 'idea' ? 'Idea sent. Thank you. You\u2019ll see any answer in My reports.'
        : 'Report sent. You\u2019ll see any answer in My reports, and Atelier tells you when one arrives.', 'success');
      $('report-send').textContent = 'Open My reports';
      $('report-cancel').textContent = 'Close';
      $('report-fallback').hidden = true;
      return;
    }
    status(result.error || 'The report couldn\u2019t be sent.', 'warning');
    if (result.offline) {
      $('report-save-zip').href = `/api/report/bundle/${encodeURIComponent(manifest.id)}/download`;
      const issue = $('report-public-issue');
      issue.hidden = !result.issue_url;
      if (result.issue_url) issue.href = result.issue_url;
      $('report-fallback').hidden = false;
    }
  }

  // ── My reports ────────────────────────────────────────────────────────────
  let rows = [], selected = null, myOpener = null;

  function statusChip(row) {
    const chip = document.createElement('span');
    chip.className = 'report-chip';
    chip.dataset.status = row.status || 'sent';
    chip.textContent = row.status_label || 'Sent';
    return chip;
  }

  function renderList() {
    const list = $('my-reports-list');
    list.replaceChildren();
    if (!rows.length) {
      const empty = document.createElement('li');
      empty.className = 'my-reports-empty';
      empty.textContent = 'Nothing sent from this PC yet. Reports and ideas you send appear here with their answers.';
      list.append(empty);
      return;
    }
    for (const row of rows) {
      const item = document.createElement('li');
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'my-report-row';
      button.setAttribute('aria-current', String(selected === row.id));
      const title = document.createElement('span');
      title.className = 'my-report-title';
      title.textContent = (row.kind === 'idea' ? 'Idea: ' : '') + (row.title || 'Untitled');
      const meta = document.createElement('small');
      meta.textContent = when(row.created);
      button.append(title, meta, statusChip(row));
      if (row.unread) {
        const dot = document.createElement('span');
        dot.className = 'my-report-new';
        dot.textContent = 'New';
        button.append(dot);
      }
      button.addEventListener('click', () => showDetail(row.id));
      item.append(button);
      list.append(item);
    }
  }

  function showDetail(id) {
    const row = rows.find(r => r.id === id);
    const detail = $('my-report-detail');
    if (!row) { detail.hidden = true; return; }
    selected = id;
    renderList();
    detail.replaceChildren();
    const heading = document.createElement('h3');
    heading.textContent = row.title || 'Untitled';
    detail.append(heading, statusChip(row));
    if (row.experiment?.url) {
      const link = document.createElement('a');
      link.className = 'btn';
      link.href = row.experiment.url;
      link.target = '_blank';
      link.rel = 'noopener';
      link.textContent = `Try the experimental build${row.experiment.name ? ': ' + row.experiment.name : ''}`;
      detail.append(link);
    }
    const thread = document.createElement('ol');
    thread.className = 'my-report-thread';
    const entries = [
      ...(row.messages || []).map(m => ({at: m.at, who: 'Atelier team', text: m.text})),
      ...(row.followups || []).map(m => ({at: m.at, who: 'You', text: m.text + (m.files ? '\n(Files added)' : '')})),
    ].sort((a, b) => String(a.at).localeCompare(String(b.at)));
    for (const entry of entries) {
      const item = document.createElement('li');
      item.dataset.who = entry.who === 'You' ? 'you' : 'team';
      const who = document.createElement('strong');
      who.textContent = `${entry.who} \u00b7 ${when(entry.at)}`;
      const text = document.createElement('p');
      text.textContent = entry.text;
      item.append(who, text);
      thread.append(item);
    }
    if (!entries.length) {
      const item = document.createElement('li');
      item.className = 'my-reports-empty';
      item.textContent = row.status === 'not_found' ? 'The report service no longer has this report.' : 'No answer yet.';
      thread.append(item);
    }
    detail.append(thread);
    if (row.status !== 'not_found' && row.state === 'filed') detail.append(replyBox(row));
    detail.hidden = false;
    if (row.unread) void request(`/api/reports/${row.id}/seen`, {}).then(result => { if (result.ok) { rows = result.reports; renderList(); badge(result.unread); } });
  }

  function replyBox(row) {
    const form = document.createElement('form');
    form.className = 'my-report-reply';
    const label = document.createElement('label');
    label.className = 'report-field';
    label.textContent = 'Answer or add more';
    const text = document.createElement('textarea');
    text.className = 'setup-input';
    text.rows = 3;
    text.maxLength = 5000;
    label.append(text);
    const logs = document.createElement('label');
    logs.className = 'report-check';
    const box = document.createElement('input');
    box.type = 'checkbox';
    logs.append(box, ' Add logs from the last 3 days');
    const note = document.createElement('p');
    note.className = 'report-status';
    note.setAttribute('role', 'status');
    const submit = document.createElement('button');
    submit.className = 'btn primary';
    submit.type = 'submit';
    submit.textContent = 'Send';
    form.append(label, ...(row.kind === 'idea' ? [] : [logs]), note, submit);
    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (!text.value.trim() && !box.checked) { note.textContent = 'Write an answer or add logs first.'; return; }
      submit.disabled = true;
      let bundleId = null;
      if (box.checked) {
        note.textContent = 'Preparing logs\u2026';
        const prepared = await request('/api/report/preview', {kind: 'problem', what_happened: text.value.trim() || 'More logs', log_days: 3});
        if (!prepared.ok) { note.textContent = prepared.error || 'The logs couldn\u2019t be prepared.'; submit.disabled = false; return; }
        bundleId = prepared.id;
      }
      note.textContent = 'Sending\u2026';
      const result = await request(`/api/reports/${row.id}/reply`, {text: text.value, bundle_id: bundleId});
      submit.disabled = false;
      if (!result.ok) { note.textContent = result.error || 'The answer couldn\u2019t be sent.'; return; }
      rows = rows.map(r => r.id === row.id ? result.report : r);
      showDetail(row.id);
    });
    return form;
  }

  function badge(unread) {
    const menu = $('menu-btn');
    if (!menu) return;
    if (unread) menu.dataset.reports = String(unread); else delete menu.dataset.reports;
  }

  async function openMyReports() {
    myOpener = document.activeElement;
    selected = null;
    $('my-report-detail').hidden = true;
    $('my-reports-overlay').classList.add('active');
    $('my-reports-close').focus({preventScroll: true});
    const local = await request('/api/reports');
    if (local.ok) { rows = local.reports; renderList(); }
    if (!rows.length) return;
    $('my-reports-summary').textContent = 'Checking for answers\u2026';
    const fresh = await request('/api/reports/refresh', {});
    if (fresh.reports) { rows = fresh.reports; renderList(); badge(fresh.unread); }
    $('my-reports-summary').textContent = fresh.ok ? 'Everything sent from this PC.'
      : 'Answers couldn\u2019t be checked just now. These are the last ones Atelier saw.';
  }

  function closeMyReports() {
    $('my-reports-overlay').classList.remove('active');
    (myOpener?.isConnected ? myOpener : $('menu-btn'))?.focus({preventScroll: true});
  }

  async function importReports(file) {
    let data;
    try { data = JSON.parse(await file.text()); } catch (_) { window.toast?.('That file isn\u2019t an Atelier reports export.', 'warning'); return; }
    const result = await request('/api/reports/identity/import', {data});
    if (!result.ok) { window.toast?.(result.error || 'The reports couldn\u2019t be imported.', 'warning'); return; }
    rows = result.reports;
    renderList();
    window.toast?.(result.added ? `Added ${result.added} report${result.added === 1 ? '' : 's'}.` : 'Those reports are already here.', 'success');
  }

  // One toast a launch when a maintainer answered or a status moved.
  async function checkOnLaunch() {
    const local = await request('/api/reports');
    if (!local.ok || !local.reports.length) return;  // Nothing sent from this PC: nothing to ask.
    const result = await request('/api/reports/refresh', {});
    badge(result.unread || 0);
    if (!result.unread) return;
    const note = window.toast?.(result.unread === 1 ? 'There\u2019s news on one of your reports.' : `There\u2019s news on ${result.unread} of your reports.`, 'info', 12000);
    if (!note) return;
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'btn toast-action';
    button.textContent = 'Open My reports';
    button.addEventListener('click', event => { event.stopPropagation(); note.remove(); openMyReports(); });
    note.append(button);
  }

  // A bold, underlined Report this link for an error message.
  function reportThisLink(message, where = '') {
    const link = document.createElement('a');
    link.href = '#';
    link.className = 'report-this';
    link.textContent = 'Report this';
    link.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      open({kind: 'problem', error: message, job: where});
    });
    return link;
  }

  function wire() {
    setKind('problem');
    $('report-problem-btn')?.addEventListener('click', () => open({kind: 'problem'}));
    $('share-idea-btn')?.addEventListener('click', () => open({kind: 'idea'}));
    $('report-form').addEventListener('submit', send);
    $('report-see').addEventListener('click', showPreview);
    $('report-cancel').addEventListener('click', close);
    $('report-drop').addEventListener('click', () => $('report-shot-input').click());
    $('report-drop').addEventListener('keydown', event => {
      if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); $('report-shot-input').click(); }
    });
    $('report-shot-input').addEventListener('change', event => { void addFiles(event.target.files); event.target.value = ''; });
    $('report-drop').addEventListener('dragover', event => { event.preventDefault(); $('report-drop').dataset.over = ''; });
    $('report-drop').addEventListener('dragleave', () => delete $('report-drop').dataset.over);
    $('report-drop').addEventListener('drop', event => {
      event.preventDefault();
      delete $('report-drop').dataset.over;
      void addFiles(event.dataTransfer?.files || []);
    });
    $('report-overlay').addEventListener('paste', event => {
      const files = [...(event.clipboardData?.files || [])].filter(file => file.type.startsWith('image/'));
      if (files.length) { event.preventDefault(); void addFiles(files); }
    });
    for (const [overlay, closer] of [['report-overlay', close], ['my-reports-overlay', closeMyReports]]) {
      $(overlay).addEventListener('keydown', event => {
        if (event.key === 'Escape' && !event.defaultPrevented) { event.preventDefault(); closer(); }
      });
      $(overlay).addEventListener('click', event => { if (event.target.id === overlay) closer(); });
    }
    $('my-reports-close').addEventListener('click', closeMyReports);
    $('my-reports-export').addEventListener('click', () => {
      const link = document.createElement('a');
      link.href = '/api/reports/identity/export';
      link.download = 'atelier-reports.json';
      document.body.append(link);
      link.click();
      link.remove();
      window.toast?.('Keep this file private: it lets anyone who has it read and answer your reports.', 'info', 8000);
    });
    $('my-reports-import').addEventListener('click', () => $('my-reports-import-file').click());
    $('my-reports-import-file').addEventListener('change', event => {
      const file = event.target.files?.[0];
      event.target.value = '';
      if (file) void importReports(file);
    });
    icons($('report-overlay'));
    setTimeout(() => void checkOnLaunch(), 8000);
  }

  window.AtelierReports = {open, openMyReports, reportThisLink};
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', wire, {once: true}); else wire();
})();
