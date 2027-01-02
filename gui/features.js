// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Feature switches. window.atelierFeature(name) returns the value loaded at startup, so a switch
// changed in Settings > Try new features applies when Atelier restarts. Loaded in <head> so
// every later script can ask. The last known values are kept in localStorage and replaced by
// the server's answer; an unknown name is always false. See atelier/features.py.
(() => {
  'use strict';
  const KEY = 'atelier.features';
  let startup = {};
  try {
    const kept = JSON.parse(localStorage.getItem(KEY) || '{}');
    if (kept && typeof kept === 'object') startup = kept;
  } catch (_) { /* No storage: every switch reads off until the server answers. */ }
  let rows = [];
  let loaded = false;

  const request = async (body) => {
    const response = await fetch('/api/features', body === undefined ? {cache: 'no-store'} : {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
    });
    return response.json().catch(() => ({ok: false, error: `Atelier did not answer (${response.status}).`}));
  };

  const ready = request().then(reply => {
    if (!reply.ok) return startup;
    rows = reply.features;
    if (!loaded) {
      startup = {...reply.enabled};
      loaded = true;
    }
    try { localStorage.setItem(KEY, JSON.stringify(reply.enabled)); } catch (_) { /* Optional. */ }
    window.dispatchEvent(new CustomEvent('atelier:features', {detail: {...startup}}));
    render();
    return startup;
  }).catch(() => startup);

  window.atelierFeature = name => startup[name] === true;
  window.atelierFeatures = Object.freeze({ready, all: () => ({...startup})});

  function render() {
    const list = document.getElementById('features-list');
    if (!list) return;
    const status = document.getElementById('features-status');
    list.replaceChildren();
    if (!rows.length) {
      const empty = document.createElement('li');
      empty.className = 'setup-note';
      empty.textContent = 'No new features to try in this version.';
      list.append(empty);
      return;
    }
    for (const feature of rows) {
      const item = document.createElement('li');
      item.className = 'setup-field';
      const label = document.createElement('label');
      label.className = 'toggle-row';
      const track = document.createElement('span');
      track.className = 'switch';
      const input = document.createElement('input');
      input.type = 'checkbox';
      input.checked = feature.enabled;
      input.dataset.feature = feature.name;
      const help = `feature-help-${feature.name}`;
      input.setAttribute('aria-describedby', help);
      const knob = document.createElement('span');
      knob.className = 'switch-track';
      track.append(input, knob);
      label.append(track, document.createTextNode(feature.title));
      const note = document.createElement('p');
      note.className = 'setup-note';
      note.id = help;
      note.textContent = feature.description;
      item.append(label, note);
      list.append(item);
      input.addEventListener('change', async () => {
        const wanted = input.checked;
        input.disabled = true;
        const reply = await request({name: feature.name, enabled: wanted}).catch(error => ({ok: false, error: error.message}));
        input.disabled = false;
        status.hidden = false;
        if (!reply.ok) {
          input.checked = !wanted;
          status.textContent = `Not saved. ${reply.error || 'Could not change the feature.'}`;
          return;
        }
        rows = reply.features;
        try { localStorage.setItem(KEY, JSON.stringify(reply.enabled)); } catch (_) { /* Optional. */ }
        const changed = rows.some(row => row.enabled !== (startup[row.name] === true));
        status.textContent = changed
          ? `${feature.title}: ${wanted ? 'on' : 'off'}. Restart Atelier to apply.`
          : `${feature.title}: ${wanted ? 'on' : 'off'}, as Atelier started.`;
      });
    }
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', render, {once: true});
  else render();
})();
