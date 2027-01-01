// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// This inspector shows stock package evidence. It never opens an editor or changes a curve.
const contexts = {actor:'Costume actors', sequence:'Sequences', other:'Other references',
  unobserved:'No direct reference found', unknown:'Unverified references'};
const forms = {gameplay:'Gameplay', lobby:'Lobby'};

function node(tag, text) {
  const el = document.createElement(tag);
  if (text != null) el.textContent = text;
  return el;
}
function button(label, action) {
  const el = node('button', label);
  el.type = 'button';
  el.addEventListener('click', action);
  return el;
}
function disclosure(title, open = false) {
  const el = node('details');
  el.open = open;
  el.append(node('summary', title));
  return el;
}
function sources(effect) {
  const proof = disclosure('Package references');
  proof.append(node('p', effect.game_rel));
  for (const row of effect.proof || []) {
    proof.append(node('p', [row.source, row.source_class, row.source_export].filter(v => v != null).join(' · ')));
    for (const entry of row.imports || []) {
      proof.append(node('p', [entry.property, entry.class, entry.object || entry.name, entry.package].filter(Boolean).join(' · ')));
    }
  }
  return proof;
}
function curveReport(detail) {
  const report = node('div');
  const title = node('strong', detail.game_rel.split('/').pop());
  title.tabIndex = -1;
  report.append(title, node('p', detail.reason),
    node('p', `${detail.total_exports} exports · Saved edits ${detail.sidecar}`));
  for (const group of detail.groups) {
    const row = disclosure(`${group.channels} channels · ${group.sample_count} samples · ${group.bindings.length} bindings`);
    row.append(node('p', group.time_range ? 'Time ' + group.time_range.join(' to ') : 'Timing unverified'));
    if (group.lossy_channels?.length) {
      row.append(node('p', 'Preview stops lose detail in channel ' + group.lossy_channels.map(i => i+1).join(', ') + '.'));
    }
    for (const entry of group.bindings) {
      row.append(node('strong', `Export ${entry.export_index} · ${entry.label || entry.name || 'Unknown input'}`));
      if (entry.owner?.length) row.append(node('p', entry.owner.join(' · ')));
      for (const reason of entry.reasons) row.append(node('p', reason));
    }
    report.append(row);
  }
  if (detail.unsupported_exports.length) {
    const excluded = disclosure(`Unsupported exports (${detail.unsupported_exports.length})`);
    for (const entry of detail.unsupported_exports) {
      excluded.append(node('p', `Export ${entry.export_index ?? 'unknown'} · ${entry.reason}`));
    }
    report.append(excluded);
  }
  return report;
}

export function createCostumeEffects(host, state) {
  let identity, pending, result;
  const current = () => {
    const {project, skin, generation, loading} = state();
    if (loading || !skin || project !== window.atelierProject?.()) return null;
    return JSON.stringify([project, String(skin), generation]);
  };

  function stop(task) {
    if (task?.job && !task.stopping) {
      task.stopping = true;
      window.AtelierJobs.cancelCurrent('bulk-preview', task.project, task.job).catch(() => {});
    }
  }
  function clear() {
    stop(pending);
    identity = pending = result = null;
    host.replaceChildren();
  }
  function sync() {
    const key = current();
    if (key === identity) return;
    clear();
    identity = key;
    if (key) render();
  }

  async function check(inspect) {
    if (pending || !identity || current() !== identity) return;
    const {project, skin} = state();
    const task = pending = {project};
    const valid = () => pending === task && current() === identity && host.isConnected;
    if (!inspect) result = null;
    render(inspect ? 'Reading original curves…' : 'Checking costume references…', true);
    try {
      const data = await window.AtelierJobs.run('/api/assembly/costume_effects', {
        project, method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({skin_id:String(skin), ...(inspect ? {inspect} : {})}),
        onUpdate:job => {
          task.job = job.id;
          if (!valid()) stop(task);
        }
      });
      if (!valid()) return;
      if (!data.ok || data.skin_id !== String(skin) || (inspect && data.inspection?.game_rel !== inspect)) {
        throw Error(data.error || 'The references have changed. Check this costume again.');
      }
      pending = null;
      result = data;
      render('', true);
    } catch (error) {
      if (!valid()) return;
      pending = result = null;
      render(error.message || 'Could not read this costume. Try again.', true);
    }
  }

  function render(message = '', focus = false) {
    const status = node('p', message);
    status.setAttribute('role', 'status');
    status.tabIndex = -1;
    const action = pending ? button('Cancel check', () => {
      stop(pending);
      pending = null;
      render('Check cancelled.', true);
    }) : button('Check costume effects', () => check());
    host.replaceChildren(node('strong', 'Costume effects'), status, action);
    if (!pending && !result) {
      host.append(node('p', 'Find actor and sequence references for this costume. Inspection only.'));
    }
    if (!pending && result) {
      const count = result.total;
      const summary = (result.outcome === 'complete' ? '' : 'Partial check · ') +
        `${count} system${count === 1 ? '' : 's'} · ${result.eligible} editable`;
      if (!message) status.textContent = summary;
      else host.append(node('p', summary));
      if (result.inspection) host.append(curveReport(result.inspection));
      for (const issue of result.issues) host.append(node('p', [issue.reason, issue.recovery].filter(Boolean).join(' ')));
      for (const group of result.groups) {
        const actor = group.context === 'actor';
        const list = disclosure(`${contexts[group.context] || contexts.unknown} (${group.effects.length})`, actor);
        if (group.forms.length) list.append(node('strong', group.forms.map(f => forms[f] || f).join(' and ')));
        list.append(node('p', group.reason));
        for (const path of group.sources) list.append(node('p', path));
        for (const effect of group.effects) {
          const item = node('div');
          item.append(node('strong', effect.name), sources(effect));
          if (actor && effect.confidence === 'verified' && effect.outcome === 'complete') {
            const inspect = button('Inspect curves', () => check(effect.game_rel));
            inspect.setAttribute('aria-label', 'Inspect curves for ' + effect.name);
            item.append(inspect);
          }
          list.append(item);
        }
        host.append(list);
      }
      host.append(node('p', result.scope));
    }
    if (focus) {
      (pending || !result ? action : status).focus({preventScroll:true});
      // Keep the outcome and the first explanation together on compact panels.
      const panel = host.parentElement;
      panel.scrollTop += host.getBoundingClientRect().top - panel.getBoundingClientRect().top;
    }
  }
  return {sync, clear};
}
