// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// An experimental Atelier says so: the Experimental chip in the top bar, one toast per launch
// with Add feedback, and a notice that offers copies of projects (in on first use, back to
// normal Atelier once the build has expired). Normal Atelier does nothing here.
// See docs/EXPERIMENTAL_BUILDS.md and atelier/web/routes_channel.py.
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const TOAST_KEY = 'atelier.experimentToast';
  const COPY_IN_KEY = 'atelier.experimentCopyInDismissed';
  const plural = (count, one, many) => count === 1 ? one : many.replace('#', count);

  const send = async (path, body) => {
    const response = await fetch(path, body === undefined ? {cache: 'no-store'} : {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
    });
    return response.json().catch(() => ({ok: false, error: `Atelier did not answer (${response.status}).`}));
  };

  const date = iso => {
    const value = new Date(iso);
    return Number.isNaN(value.getTime()) ? '' : value.toLocaleDateString('en-GB', {day: 'numeric', month: 'long', year: 'numeric'});
  };

  function welcome(info) {
    let shown = '';
    try { shown = sessionStorage.getItem(TOAST_KEY) || ''; } catch (_) { /* Show it. */ }
    if (shown === info.launch || typeof window.toast !== 'function') return;
    try { sessionStorage.setItem(TOAST_KEY, info.launch); } catch (_) { /* Once per page is enough. */ }
    const el = window.toast(`You’re trying an experimental Atelier: ${info.idea}. Tell us what works and what you’d change.`,
      'info', 15000, 'experiment');
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'btn experiment-feedback';
    button.textContent = 'Add feedback';
    button.addEventListener('click', event => {
      event.stopPropagation();
      el.remove();
      // The report form (gui/ reports) may not be in every build; say so rather than do nothing.
      if (window.AtelierReports?.open) window.AtelierReports.open({kind: 'idea', experiment: true});
      else window.toast('The feedback form isn’t in this build yet.', 'warning', 5000);
    });
    el.append(button);
  }

  function notice({title, detail, action, onAction, onDismiss}) {
    const banner = $('experiment-banner');
    $('experiment-banner-title').textContent = title;
    $('experiment-banner-detail').textContent = detail;
    const button = $('experiment-banner-action');
    button.textContent = action;
    button.hidden = !onAction;
    button.onclick = onAction || null;
    $('experiment-banner-dismiss').onclick = () => { banner.hidden = true; onDismiss?.(); };
    banner.hidden = false;
  }

  async function copy({path, count, title, body, confirmLabel, busy, done}) {
    const accepted = await window.AtelierDialog?.confirm({title, body, confirmLabel});
    if (!accepted) return;
    const button = $('experiment-banner-action');
    button.disabled = true;
    $('experiment-banner-detail').textContent = busy;
    const reply = await send(path, {}).catch(error => ({ok: false, error: error.message, results: []}));
    button.disabled = false;
    const copied = (reply.results || []).filter(row => row.copied_as);
    if (!reply.ok) {
      $('experiment-banner-detail').textContent = `${copied.length ? done(copied.length) + ' ' : ''}${reply.error || 'Nothing was copied.'}`;
      return;
    }
    $('experiment-banner-detail').textContent = done(copied.length || count);
    button.hidden = true;
    $('experiment-banner-dismiss').textContent = 'Close';
    window.dispatchEvent(new CustomEvent('atelier:projects-changed', {detail: {copied}}));
  }

  function offerCopyBack(info) {
    const count = info.projects.length;
    const when = date(info.expires);
    notice({
      title: 'This experimental Atelier has expired',
      detail: `It has had no update for ${info.expiry_days} days${when ? `, since ${when}` : ''}. ` +
        (count ? 'Copy its projects back into Atelier to keep working on them. Nothing here is moved or deleted.'
          : 'It has no projects to copy back.'),
      action: count ? 'Copy projects to Atelier…' : '',
      onAction: count ? () => copy({
        path: '/api/channel/copy_back', count,
        title: `Copy ${plural(count, '1 project', '# projects')} to Atelier?`,
        body: `Each project is backed up first, then copied to ${info.normal_projects_folder}. Projects already there are not changed; a copy whose name is taken ends in “(from experiment)”. The projects stay here too.`,
        confirmLabel: `Copy ${plural(count, '1 project', '# projects')}`,
        busy: 'Backing up and copying projects…',
        done: n => `Copied ${plural(n, '1 project', '# projects')} to ${info.normal_projects_folder}. Open ${n === 1 ? 'it' : 'them'} in Atelier.`,
      }) : null,
    });
  }

  function offerCopyIn(info) {
    const count = info.normal_projects.length;
    notice({
      title: 'Try this build on copies of your projects',
      detail: `Atelier has ${plural(count, '1 project', '# projects')} in ${info.normal_projects_folder}. Copies open here; your projects in Atelier are not changed.`,
      action: 'Copy projects…',
      onAction: () => copy({
        path: '/api/channel/copy_in', count,
        title: `Copy ${plural(count, '1 project', '# projects')} into this experimental Atelier?`,
        body: `Atelier Experimental copies them from ${info.normal_projects_folder} into its own projects folder and backs up each copy before opening it. Atelier’s own projects are not changed.`,
        confirmLabel: `Copy ${plural(count, '1 project', '# projects')}`,
        busy: 'Copying projects…',
        done: n => `Copied ${plural(n, '1 project', '# projects')}. Open ${n === 1 ? 'it' : 'them'} from your projects.`,
      }),
      onDismiss: () => { try { localStorage.setItem(COPY_IN_KEY, '1'); } catch (_) { /* Ask again next launch. */ } },
    });
  }

  async function start() {
    const info = await send('/api/channel').catch(() => null);
    if (!info?.ok || info.channel !== 'experimental') return;
    document.documentElement.dataset.channel = 'experimental';
    document.title = info.title;
    const chip = $('experimental-chip');
    if (chip) {
      chip.hidden = false;
      chip.title = `Experimental build: ${info.idea}`;
    }
    welcome(info);
    let dismissed = false;
    try { dismissed = localStorage.getItem(COPY_IN_KEY) === '1'; } catch (_) { /* Offer it. */ }
    if (info.expired) offerCopyBack(info);
    else if (!info.projects.length && info.normal_projects.length && !dismissed) offerCopyIn(info);
  }

  window.AtelierExperiment = Object.freeze({start});
  if (document.readyState === 'complete') start();
  else window.addEventListener('load', start, {once: true});
})();
