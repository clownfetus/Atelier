// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
/* Saved tutorial progress follows the active project and exact diffuse links. */
(() => {
  'use strict';
  const view = document.createElement('dialog');
  view.id = 'first-recolour';
  view.setAttribute('aria-labelledby', 'first-recolour-heading');
  view.innerHTML = `
    <header class="ar-head"><div><h2 id="first-recolour-heading">First recolour</h2>
      <p class="ar-path"></p></div><button type="button" class="sb-clear" aria-label="Close checklist">×</button></header>
    <div class="ar-body">
      <p>Open a surface on Spider-Man’s default suit. In Colour regions, try Hue at 35% tolerance. Apply the recolour on each part.</p>
      <div class="guide-samples"><span><i style="background:#ff6a00"></i>Red → #FF6A00</span>
        <span><i style="background:#18d858"></i>Blue → #18D858</span></div>
      <p role="status"></p>
      <div style="overflow:auto"><table hidden aria-label="First recolour progress"><thead>
        <tr><th scope="col">Surface</th><th scope="col">Saved</th><th scope="col">Included</th><th scope="col">Exported</th></tr>
      </thead><tbody></tbody></table></div>
      <p class="muted">On the head, change just the red. Check the webbing, goggles and boots before exporting. Shared textures can affect other costumes.</p>
    </div>
    <footer class="ar-foot"><button type="button" class="btn guide-clear" hidden>Stop tracking</button>
      <button type="button" class="btn guide-close">Close</button>
      <button type="button" class="btn primary guide-next" disabled>Continue</button></footer>`;
  document.body.append(view);
  const at = selector => view.querySelector(selector);
  const status = at('[role=status]'), table = at('table'), rows = at('tbody');
  const next = at('.guide-next'), clear = at('.guide-clear');
  let project, ticket = 0, pending;
  function current(id) {
    return id === ticket && view.open && project === window.atelierProject();
  }
  function close() {
    if (pending?.can_cancel) void window.AtelierJobs.cancelCurrent(pending.kind, project, pending.id);
    pending = null;
    view.close();
  }
  function render(data, id) {
    const jump = step => {
      if (!current(id)) return;
      view.close();
      void window.AtelierViewport.openReviewedSlot(project, data.skin_id, step.binding, true, 'Spider-Man · 001');
    };
    for (const step of data.steps) {
      const row = rows.insertRow(), label = document.createElement('th');
      label.scope = 'row'; row.append(label);
      if (step.binding) {
        const action = document.createElement('button');
        action.type = 'button'; action.textContent = step.name;
        action.title = step.binding.gameRel;
        action.setAttribute('aria-label','Open '+step.name);
        action.onclick = () => jump(step); label.append(action);
      } else label.textContent = step.name+' · unavailable';
      for (const key of ['saved','included','exported']) {
        const cell = row.insertCell();
        cell.textContent = step[key] ? '✓ Yes' : '—';
        cell.dataset.done = String(step[key]);
        cell.setAttribute('aria-label', step[key] ? 'Yes' : 'No');
      }
    }
    table.hidden = false;
    clear.hidden = false;
    const total = key => data.steps.filter(s => s[key]).length;
    status.textContent = total('saved')+' of 4 saved · '+total('included')+' included · '+total('exported')+' exported';
    const step = data.steps.find(s => s.binding && !s.saved);
    next.disabled = false;
    if (step) {
      next.textContent = 'Continue with '+step.name;
      next.onclick = () => jump(step);
    } else if (total('included') < 4) {
      status.append(total('saved') < 4 ? '. Check unavailable slots in the written guide.' : '. Tick the remaining textures in the Mod tray.');
      next.textContent = 'Back to project';
      next.onclick = close;
    } else {
      next.textContent = 'Review mod';
      next.onclick = () => { if (current(id)) {view.close(); window.doInstallMod();} };
    }
  }
  async function read(enable) {
    const id = ++ticket;
    next.disabled = true; clear.hidden = true;
    next.onclick = null;
    next.textContent = 'Continue';
    pending = null; table.hidden = true; rows.replaceChildren();
    status.textContent = enable ? 'Checking saved recolours…' : 'Stopping tracking…';
    try {
      const data = await window.AtelierJobs.run('/api/project/first_recolour', {
        project, method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({enable}),
        onUpdate:job => { if (current(id)) {pending = job;status.textContent = job.stage;} },
      });
      if (!current(id)) return;
      if (!data.ok) throw Error(data.error || 'Could not read this checklist.');
      if (data.active) render(data, id);
      else view.close();
    } catch (error) {
      if (!current(id)) return;
      status.textContent = error.message;
      next.textContent = 'Try again'; next.disabled = false;
      next.onclick = () => read(enable);
    } finally {
      if (ticket === id) pending = null;
    }
  }
  function open() {
    if (view.open) return;
    project = window.atelierProject();
    if (!project) {window.toast('Open a project to follow the checklist.', 'info');return;}
    at('.ar-path').textContent = project+' · Spider-Man 001';
    view.showModal();
    void read(true);
  }
  at('.sb-clear').onclick = at('.guide-close').onclick = close;
  clear.onclick = () => read(false);
  view.addEventListener('cancel', event => {event.preventDefault(); close();});
  window.addEventListener('atelier:project-assets', () => {
    if (view.open && window.atelierProject() !== project) close();
  });
  document.getElementById('viewport-first-recolour').onclick = () => {
    document.getElementById('viewport-model-menu').open = false;
    open();
  };
  window.AtelierFirstRecolour = Object.freeze({open});
})();
