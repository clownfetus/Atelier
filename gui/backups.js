// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Settings > Backups: on or off, folder, maximum size, Back up now and Restore a copy.
// Backups live outside Atelier's data folder (atelier/backups.py). Restoring always makes a
// new project; the project a backup came from is never changed.
(() => {
  'use strict';

  const REASONS = {
    settled: 'after changes settled',
    'before-update': 'before an Atelier update',
    'before-experiment': 'before an experimental build opened it',
    'before-copy-back': 'before copying it back to Atelier',
    manual: 'with Back up now',
  };
  const $ = id => document.getElementById(id);
  let revision = 0;
  let current = null;

  const request = async (path, body) => {
    const send = window.atelierFetch || fetch;
    const response = await send(path, body === undefined ? {cache: 'no-store'} : {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
    });
    const reply = await response.json().catch(() => ({ok: false, error: `Atelier did not answer (${response.status}).`}));
    if (!response.ok && reply.ok !== false) reply.ok = false;
    return reply;
  };

  const size = bytes => {
    const gb = bytes / 1024 ** 3;
    return gb >= 1 ? `${gb.toLocaleString('en-GB', {maximumFractionDigits: 1})} GB`
      : `${Math.max(bytes / 1024 ** 2, bytes ? 0.1 : 0).toLocaleString('en-GB', {maximumFractionDigits: 1})} MB`;
  };
  const when = iso => {
    const date = new Date(iso);
    return Number.isNaN(date.getTime()) ? iso : date.toLocaleString('en-GB', {
      day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit'});
  };
  const describe = backup => `${when(backup.created)}, ${REASONS[backup.reason] || backup.reason}`;

  function statusLine(status) {
    const used = `${size(status.total_bytes)} of ${status.settings.max_gb} GB used`;
    if (status.state === 'stopped') return {text: status.warning, error: true};
    if (status.state === 'off') return {text: `Off. Automatic backups are paused; Back up now still works. ${used}.`};
    return {text: `On. ${used} in ${status.settings.folder}.`};
  }

  function render(status) {
    current = status;
    const {settings} = status;
    const enabled = $('backups-enabled');
    enabled.checked = settings.enabled;
    const folder = $('backups-folder');
    if (document.activeElement !== folder) folder.value = settings.folder;
    folder.placeholder = settings.default_folder;
    const max = $('backups-max');
    if (document.activeElement !== max) max.value = settings.max_gb;
    const line = statusLine(status);
    const note = $('backups-status');
    note.textContent = line.text;
    note.classList.toggle('bad', !!line.error);
    const list = $('backups-projects');
    list.replaceChildren(...status.projects.map(row));
    if (!status.projects.length) {
      const empty = document.createElement('li');
      empty.className = 'backups-empty';
      empty.textContent = 'No projects yet. Backups start once you create one.';
      list.append(empty);
    }
  }

  function row(project) {
    const item = document.createElement('li');
    item.className = 'backups-project';
    const name = document.createElement('strong');
    name.textContent = project.name;
    const detail = document.createElement('span');
    detail.className = 'backups-detail';
    const count = project.count === 1 ? '1 backup' : `${project.count} backups`;
    detail.textContent = project.latest
      ? `${count}. Latest ${describe(project.latest)}${project.in_projects ? '' : '. Project no longer in your projects folder'}.`
      : 'No backups yet.';
    item.append(name, detail);
    if (!project.count) return item;
    const choose = document.createElement('details');
    choose.className = 'backups-choose';
    const summary = document.createElement('summary');
    summary.textContent = 'Restore a copy…';
    summary.setAttribute('aria-label', `Restore a copy of ${project.name}`);
    choose.append(summary);
    choose.addEventListener('toggle', () => { if (choose.open && !choose.dataset.loaded) load(project, choose); });
    item.append(choose);
    return item;
  }

  async function load(project, choose) {
    choose.dataset.loaded = '1';
    const status = document.createElement('p');
    status.className = 'backups-detail';
    status.setAttribute('role', 'status');
    status.textContent = 'Reading backups…';
    choose.append(status);
    const reply = await request('/api/backups/list?project=' + encodeURIComponent(project.name)).catch(error => ({ok: false, error: error.message}));
    if (!reply.ok || !reply.backups.length) {
      status.textContent = reply.error || 'No backups of this project are left in the backups folder.';
      delete choose.dataset.loaded;
      return;
    }
    const label = document.createElement('label');
    label.className = 'setup-label';
    const id = `backups-pick-${Math.random().toString(36).slice(2)}`;
    label.htmlFor = id;
    label.textContent = 'Backup';
    const select = document.createElement('select');
    select.className = 'setup-input';
    select.id = id;
    for (const backup of reply.backups) {
      const option = document.createElement('option');
      option.value = backup.id;
      option.textContent = `${describe(backup)} · ${backup.files} files, ${size(backup.bytes)}`;
      select.append(option);
    }
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'btn';
    button.textContent = 'Restore a copy';
    button.addEventListener('click', () => restore(project.name, reply.backups.find(b => b.id === select.value), button, status));
    status.textContent = '';
    status.before(label, select, button);
  }

  async function restore(name, backup, button, status) {
    if (!backup) return;
    const day = new Date().toLocaleDateString('en-CA');
    const accepted = await window.AtelierDialog?.confirm({
      title: 'Restore a copy?',
      body: `Atelier will create a new project, “${name} (restored ${day})”, in your projects folder from the backup of ${describe(backup)}. “${name}” is not changed.`,
      confirmLabel: 'Restore a copy',
    });
    if (!accepted) return;
    button.disabled = true;
    status.textContent = 'Restoring…';
    const reply = await request('/api/backups/restore', {snapshot: backup.id}).catch(error => ({ok: false, error: error.message}));
    button.disabled = false;
    if (!reply.ok) {
      status.textContent = reply.error || 'Could not restore the backup.';
      return;
    }
    status.textContent = `Restored as “${reply.name}”. Open it from your projects.`;
    window.toast?.(`Restored a copy: ${reply.name}`, 'success', 5000);
    window.dispatchEvent(new CustomEvent('atelier:projects-changed', {detail: {name: reply.name}}));
  }

  async function refresh() {
    const mine = ++revision;
    const reply = await request('/api/backups/status').catch(error => ({ok: false, error: error.message}));
    if (mine !== revision) return;
    if (!reply.ok) {
      $('backups-status').textContent = reply.error || 'Could not read backups.';
      return;
    }
    render(reply);
  }

  async function save(change, revert) {
    const mine = ++revision;
    const reply = await request('/api/backups/settings', change).catch(error => ({ok: false, error: error.message}));
    if (mine !== revision) return;
    if (!reply.ok) {
      revert?.();
      const note = $('backups-status');
      note.textContent = `Not saved. ${reply.error || 'Could not save the backup settings.'}`;
      note.classList.add('bad');
      return;
    }
    render(reply);
  }

  function init() {
    if (!$('backups-enabled')) return;
    $('backups-enabled').addEventListener('change', event => save({enabled: event.target.checked},
      () => { event.target.checked = !event.target.checked; }));
    const folder = $('backups-folder');
    const commitFolder = () => {
      const value = folder.value.trim();
      if (current && value === current.settings.folder) return;
      save({folder: value}, () => { folder.value = current?.settings.folder || ''; });
    };
    folder.addEventListener('change', commitFolder);
    folder.addEventListener('keydown', event => { if (event.key === 'Enter') { event.preventDefault(); commitFolder(); } });
    $('backups-folder-browse').addEventListener('click', async event => {
      const button = event.currentTarget;
      button.disabled = true;
      try {
        // The same native folder picker as Settings > Paths.
        const reply = await request('/api/pick_folder', {initial: folder.value.trim(), raw: true, desc: 'Choose a folder for project backups:'});
        if (reply.ok && reply.path) {
          folder.value = reply.path;
          commitFolder();
        }
      } finally { button.disabled = false; }
    });
    const max = $('backups-max');
    max.addEventListener('change', () => {
      const value = Number(max.value);
      save({max_gb: value}, () => { max.value = current?.settings.max_gb ?? 20; });
    });
    $('backups-run').addEventListener('click', async event => {
      const button = event.currentTarget;
      button.disabled = true;
      const note = $('backups-status');
      note.classList.remove('bad');
      note.textContent = 'Backing up every project…';
      const mine = ++revision;
      const reply = await request('/api/backups/run', {}).catch(error => ({ok: false, error: error.message, results: []}));
      button.disabled = false;
      if (mine !== revision) return;
      if (reply.settings) render(reply);
      const created = (reply.results || []).filter(r => r.state === 'created').length;
      const unchanged = (reply.results || []).filter(r => r.state === 'unchanged').length;
      if (!reply.ok) {
        note.textContent = reply.error || 'Some projects were not backed up.';
        note.classList.add('bad');
      } else {
        note.textContent = `${created === 1 ? '1 project backed up' : `${created} projects backed up`}` +
          (unchanged ? `, ${unchanged} unchanged since their last backup.` : '.');
      }
    });
    $('backups-open').addEventListener('click', async () => {
      const reply = await request('/api/backups/open_folder', {});
      if (!reply.ok) window.toast?.(reply.error, 'warning', 5000);
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, {once: true});
  else init();
  window.AtelierBackups = Object.freeze({refresh});
})();
