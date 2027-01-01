// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
/* Read-only Texture2D comparison for the current, unconsumed install decision. */
(() => {
  'use strict';
  const dialog = document.createElement('dialog');
  dialog.id = 'conflict-compare';
  dialog.setAttribute('aria-labelledby', 'pair-heading');
  dialog.innerHTML = `
    <header class="ar-head"><div><h2 id="pair-heading">Compare textures</h2><p class="ar-path"></p></div>
      <button class="sb-clear" type="button" aria-label="Close comparison">×</button></header>
    <div class="ar-body">
      <p role="status"></p>
      <div class="pair-controls" hidden>
        <label><input type="checkbox"> Show alpha</label>
        <small></small>
      </div>
      <div class="pair-grid" hidden></div>
      <p class="muted">This compares decoded pixels at the largest size. Lower mip levels and metadata can still differ.
        The path conflict remains. Game load order is unknown.</p>
    </div>
    <footer class="ar-foot"><button class="btn" type="button">Back to install review</button></footer>`;
  document.body.append(dialog);
  const at = selector => dialog.querySelector(selector);
  const grid = at('.pair-grid'), state = at('[role=status]'), alpha = at('input');
  const controls = at('.pair-controls');
  let session;
  const valid = ctx => session === ctx && window.atelierProject() === ctx.project && dialog.open;
  function close() {
    if (!dialog.open) return;
    const job = session?.job;
    if (job?.can_cancel) void window.AtelierJobs.cancelCurrent(job.kind, session.project, job.id);
    session = null;
    alpha.onchange = null;
    grid.replaceChildren();
    dialog.close();
  }
  function figure(title, subtitle, source, map = false) {
    const row = document.createElement('figure'), name = document.createElement('figcaption');
    const image = new Image(), facts = document.createElement('small');
    if (map) row.className = 'pair-map';
    name.textContent = title;
    facts.textContent = subtitle;
    image.alt = title;
    image.src = source;
    row.append(name, image, facts);
    grid.append(row);
    return image;
  }
  function display({installed, outgoing, delta}, mod) {
    const summary = s => s.width+' × '+s.height+' · '+(s.alpha_min === 255 ? 'Opaque' :
      'Alpha '+s.alpha_min+(s.alpha_min === s.alpha_max ? '' : '–'+s.alpha_max)+' of 255');
    const left = figure('Installed', summary(installed)+' · '+mod, installed.preview);
    const right = figure('Outgoing', summary(outgoing), outgoing.preview);
    const count = n => n.toLocaleString('en-GB');
    state.textContent = !delta ? 'Different dimensions. A pixel comparison would require resizing.' :
      !delta.count ? 'Colour and alpha match at full size.' :
      count(delta.count)+' of '+count(delta.total)+' pixels differ. '+(delta.alpha_count ?
        'Alpha changed in '+count(delta.alpha_count)+' of them.' : 'Alpha is unchanged.');
    if (delta) figure('Changed pixels', 'Amber marks areas with any colour or alpha change.', delta.map, true);
    alpha.onchange = () => {
      left.src = alpha.checked ? installed.alpha : installed.preview;
      right.src = alpha.checked ? outgoing.alpha : outgoing.preview;
      at('.pair-controls small').textContent = alpha.checked ? 'White is opaque. Black is transparent.' :
        'The chequered background shows transparency.';
    };
    alpha.onchange();
    controls.hidden = grid.hidden = false;
  }
  async function open(project, mod, path, body) {
    if (dialog.open || project !== window.atelierProject()) return;
    const ctx = session = {project};
    grid.hidden = controls.hidden = true;
    alpha.checked = false;
    at('.ar-path').textContent = path;
    state.textContent = 'Opening both packages…';
    dialog.showModal();
    const post = {project, method:'POST', headers:{'Content-Type':'application/json'}};
    try {
      const job = await window.AtelierJobs.run('/api/install_mod/compare', {
        ...post, body:JSON.stringify(body),
        onUpdate:job => {
          if (valid(ctx)) { ctx.job = job; state.textContent = job.stage; }
          else if (job.can_cancel && !ctx.job) {
            ctx.job = job;
            void window.AtelierJobs.cancelCurrent(job.kind, project, job.id);
          }
        },
      });
      if (!valid(ctx)) return;
      ctx.job = null;
      if (!job.ok) throw Error(job.error || 'Could not compare these textures.');
      const result = await api('/api/install_mod/comparison', {
        ...post, body:JSON.stringify({token:body.token, comparison_id:job.comparison_id}),
      });
      if (!valid(ctx)) return;
      if (!result.ok) throw Error(result.error || 'Open this comparison again.');
      display(result, mod);
    } catch (error) {
      if (valid(ctx)) state.textContent = error.message;
    }
  }
  at('.sb-clear').onclick = at('.btn').onclick = close;
  dialog.addEventListener('cancel', event => { event.preventDefault(); close(); });
  window.addEventListener('atelier:project-assets', () => {
    if (dialog.open && session.project !== window.atelierProject()) close();
  });
  window.AtelierConflictCompare = Object.freeze({open, close});
})();
