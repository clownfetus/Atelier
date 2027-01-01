// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Shared-asset warning banner (Material Editor) and Where-is-this-used / Safe Fork dialog.
(() => {
  'use strict';

  let dialog = null;
  let opener = null;
  let usage = null;
  let activeCheckId = 0;

  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  function ensureDialog() {
    if (dialog) return dialog;
    dialog = document.createElement('dialog');
    dialog.id = 'asset-refs-dialog';
    dialog.setAttribute('aria-labelledby', 'ar-title');
    dialog.innerHTML =
      '<div class="ar-head">' +
        '<div><h2 id="ar-title">Where is this asset used?</h2><p class="ar-path" id="ar-path"></p></div>' +
        '<button type="button" class="sb-clear" id="ar-close" title="Close"><i data-lucide="x" size="16"></i></button>' +
      '</div>' +
      '<div class="ar-body" id="ar-body"></div>' +
      '<div class="ar-foot"><button type="button" class="btn" id="ar-done">Close</button></div>';
    document.body.append(dialog);
    window.lucide?.createIcons({ nodes: [dialog] });

    const close = () => { if (dialog.open) dialog.close(); };
    dialog.querySelector('#ar-close').addEventListener('click', close);
    dialog.querySelector('#ar-done').addEventListener('click', close);
    dialog.addEventListener('click', e => { if (e.target === dialog) close(); });
    dialog.addEventListener('keydown', event => {
      if (event.key !== 'Escape' || event.isComposing) return;
      event.preventDefault();
      event.stopPropagation();
      close();
    });
    dialog.addEventListener('close', () => {
      if (dialog.open) return; // A later asset already owns the dialog.
      usage?.abort();
      usage = null;
      if (opener?.isConnected) opener.focus();
      opener = null;
    });
    return dialog;
  }

  async function runSafeFork(gameRel, fileType, customName, triggerBtn, current) {
    if (!current() || triggerBtn?.disabled) return;
    const project = window.atelierProject?.();
    if (triggerBtn) { triggerBtn.disabled = true; triggerBtn.textContent = 'Creating private copy…'; }
    try {
      const fetchFn = window.atelierFetch || fetch;
      const res = await fetchFn('/api/asset_refs/fork', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          game_rel: gameRel,
          file_type: fileType || undefined,
          name: (customName || '').trim() || undefined,
        }),
      }, project).then(r => r.json());
      if (!res.ok) throw new Error(res.error || 'Could not create a private copy.');
      if (project !== window.atelierProject?.()) {
        window.toast?.(`Private copy added to ${project}.`, 'success', 6000);
        return res;
      }
      window.toast?.(res.hint || 'Private copy added to your project.', 'success', 6000);
      window.dispatchEvent(new CustomEvent('atelier-asset-added', { detail: res.asset }));
      window.loadSidebar?.();
      if (dialog?.open && current() && dialog.contains(triggerBtn)) dialog.close();
      return res;
    } catch (err) {
      const prefix = project === window.atelierProject?.() ? '' : project + ' · ';
      window.toast?.(prefix + (err.message || 'Could not create a private copy.'), 'warning', 6000);
      return null;
    } finally {
      if (triggerBtn && triggerBtn.isConnected) {
        triggerBtn.disabled = false;
        triggerBtn.textContent = 'Make private copy';
      }
    }
  }

  async function openUsage(gameRel, triggerEl) {
    if (!gameRel) return;
    ensureDialog();
    usage?.abort();
    const request = usage = new AbortController();
    const project = window.atelierProject?.();
    const current = () => dialog.open && usage === request && window.atelierProject?.() === project;
    opener = triggerEl || document.activeElement;
    dialog.querySelector('#ar-title').textContent = `Where is ${gameRel.split('/').pop()} used?`;
    dialog.querySelector('#ar-path').textContent = gameRel;
    const body = dialog.querySelector('#ar-body');
    body.innerHTML = '<div class="ar-summary" role="status">Checking costumes and cached references…</div>';
    body.setAttribute('aria-busy', 'true');
    if (!dialog.open) dialog.showModal();

    try {
      const fetchFn = window.atelierFetch || fetch;
      const data = await fetchFn(`/api/asset_refs?game_rel=${encodeURIComponent(gameRel)}&deep=1`,
        {signal:request.signal}, project).then(r => r.json());
      if (!current()) return;
      if (!data.ok) throw new Error(data.error || 'Could not inspect references.');
      if (data.game_rel && data.game_rel !== gameRel) throw new Error('References for this asset are unavailable.');
      renderUsageBody(body, {...data, game_rel:gameRel}, current);
    } catch (err) {
      if (!current()) return;
      body.innerHTML = `<div class="ar-summary" role="alert">${esc(err.message)}</div>`;
      const retry = document.createElement('button');
      retry.type = 'button';
      retry.className = 'btn';
      retry.textContent = 'Try again';
      retry.addEventListener('click', () => {
        if (!current()) return;
        dialog.querySelector('#ar-close').focus();
        openUsage(gameRel, opener);
      });
      body.append(retry);
    } finally {
      if (current()) body.removeAttribute('aria-busy');
    }
  }

  function renderUsageBody(body, data, current) {
    body.replaceChildren();

    const summary = document.createElement('div');
    summary.className = 'ar-summary' + (data.is_shared ? ' is-shared' : '');
    summary.textContent = data.summary;
    body.append(summary);

    const skins = data.affected_skins || [];
    if (skins.length) {
      const sec = document.createElement('section');
      sec.className = 'ar-section';
      const h3 = document.createElement('h3');
      h3.textContent = skins.length === 1 ? 'Costume scope' : `Potentially affected costumes (${skins.length})`;
      const chips = document.createElement('div');
      chips.className = 'ar-chips';
      for (const skin of skins) {
        const chip = document.createElement('span');
        chip.className = 'ar-chip';
        chip.textContent = skin.label || skin.skin_id;
        chips.append(chip);
      }
      sec.append(h3, chips);
      body.append(sec);
    }

    const refs = data.verified_referrers || [];
    const details = document.createElement('details');
    details.className = 'ar-refs-details';
    details.open = refs.length > 0 && refs.length <= 8;
    const sum = document.createElement('summary');
    sum.textContent = refs.length
      ? `Verified references in inspected assets (${refs.length})`
      : 'No cached materials or meshes reference this path yet';
    details.append(sum);
    if (refs.length) {
      const ul = document.createElement('ul');
      ul.className = 'ar-ref-list';
      for (const ref of refs) {
        const li = document.createElement('li');
        const strong = document.createElement('strong');
        strong.textContent = `${ref.name}${ref.skin_label ? ` · ${ref.skin_label}` : ''}`;
        const code = document.createElement('code');
        code.textContent = ref.game_rel;
        li.append(strong, code);
        ul.append(li);
      }
      details.append(ul);
    }
    body.append(details);

    if (data.fork?.forkable) {
      const forkBox = document.createElement('div');
      forkBox.className = 'ar-fork-box';
      const title = document.createElement('strong');
      title.textContent = 'Want to edit this safely for one costume?';
      const desc = document.createElement('p');
      desc.textContent = `Creates an independent copy under /Game/Marvel/${data.fork.folder}/ so other costumes keep their original look.`;
      const fields = document.createElement('div');
      fields.className = 'ar-fork-fields';
      const input = document.createElement('input');
      input.type = 'text';
      input.className = 'ar-fork-input';
      input.value = data.fork.name;
      input.setAttribute('aria-label', 'Private copy asset name');
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'btn primary';
      btn.textContent = 'Make private copy';
      btn.addEventListener('click', () => runSafeFork(data.game_rel, data.file_type, input.value, btn, current));
      fields.append(input, btn);
      forkBox.append(title, desc, fields);
      body.append(forkBox);
    }
  }

  function clearMaterialBanner() {
    activeCheckId++;
    const banner = document.getElementById('mat-shared-banner');
    if (banner) { banner.hidden = true; banner.replaceChildren(); }
  }

  async function checkMaterial(gameRel) {
    clearMaterialBanner();
    const banner = document.getElementById('mat-shared-banner');
    if (!banner || !gameRel) return;
    const token = ++activeCheckId;
    const project = window.atelierProject?.();
    const current = () => token === activeCheckId && project === window.atelierProject?.();
    try {
      const fetchFn = window.atelierFetch || fetch;
      const data = await fetchFn(`/api/asset_refs?game_rel=${encodeURIComponent(gameRel)}&deep=0`).then(r => r.json());
      if (!current() || !data?.ok || !data.is_shared || (data.game_rel && data.game_rel !== gameRel)) return;
      banner.replaceChildren();
      const copy = document.createElement('div');
      copy.className = 'shared-banner-copy';
      copy.innerHTML = '<i data-lucide="alert-triangle" size="15"></i>';
      const span = document.createElement('span');
      span.textContent = data.summary;
      copy.append(span);

      const actions = document.createElement('div');
      actions.className = 'shared-banner-actions';
      const seeBtn = document.createElement('button');
      seeBtn.type = 'button';
      seeBtn.className = 'btn';
      seeBtn.textContent = 'See where';
      seeBtn.addEventListener('click', () => openUsage(gameRel, seeBtn));
      actions.append(seeBtn);

      if (data.fork?.forkable) {
        const forkBtn = document.createElement('button');
        forkBtn.type = 'button';
        forkBtn.className = 'btn';
        forkBtn.textContent = 'Make private copy';
        forkBtn.addEventListener('click', () => runSafeFork(gameRel, data.file_type, data.fork.name, forkBtn, current));
        actions.append(forkBtn);
      }

      banner.append(copy, actions);
      window.lucide?.createIcons({ nodes: [banner] });
      banner.hidden = false;
    } catch (_) { /* Non-blocking advisory check. */ }
  }

  function privateCopy(target, project, valid, file = null) {
    if (document.getElementById('private-texture-dialog') || !valid()) return;
    const view = document.createElement('dialog');
    view.id = 'private-texture-dialog';
    view.setAttribute('aria-labelledby','private-texture-title');
    view.innerHTML = '<div class="ar-head"><h2 id="private-texture-title">Private texture for this costume</h2></div>' +
      '<div class="ar-body"><label hidden>Costume<select></select></label><label hidden>Surface<select></select></label>' +
      '<label hidden><input type="checkbox"> Use one private texture for Gameplay and Lobby</label>' +
      '<dl></dl><div class="ar-summary" role="status"></div></div>' +
      '<div class="ar-foot"><button class="btn" type="button">Cancel</button>' +
      '<button class="btn primary" type="button" disabled>Create and link</button></div>';
    const rows = view.querySelector('dl'), status = view.querySelector('[role=status]');
    const [back, save] = view.querySelectorAll('button');
    const [costume, surface] = view.querySelectorAll('select'), both = view.querySelector('input');
    const form = link => link.form === 'lobby' ? 'Lobby' : 'Gameplay';
    let selected = target, choices, plan, busy = false, job, saved;

    function show(label, value) {
      const dt = document.createElement('dt'), dd = document.createElement('dd');
      dt.textContent = label;
      dd.textContent = value;
      rows.append(dt, dd);
    }
    function describe(link) {
      rows.replaceChildren();
      show('Original texture', target.gameRel);
      if (file) show('New image', file.name);
      if (!link?.material) return;
      show(link.form ? form(link) + ' mesh' : 'Mesh', link.mesh);
      show(link.form ? form(link) + ' material' : 'Material', link.material);
      show('Texture slot', link.textureSlot);
    }
    function pick(control, label, options) {
      control.parentElement.hidden = false;
      control.replaceChildren(new Option(label, ''), ...options);
      control.options[0].disabled = true;
      control.selectedIndex = options.length === 1 ? 1 : 0;
      return control.selectedIndex === 1;
    }
    async function request(action, data) {
      job = null;
      let body = JSON.stringify(data), headers = {'Content-Type':'application/json'};
      if (action === 'create' && file) {
        body = new FormData();
        body.append('review', JSON.stringify(data));
        body.append('file', file);
        headers = {};
      }
      const result = await window.AtelierJobs.run('/api/private_texture/' + action, {
        project, method:'POST', headers, body,
        onUpdate:snapshot => {
          if (!view.open || !valid()) return;
          job = snapshot;
          back.disabled = !snapshot.can_cancel;
          status.textContent = snapshot.stage;
        },
      });
      if (!view.open || !valid()) { view.close(); throw Error('The selection changed.'); }
      if (!result.ok) throw Error(result.error || 'Check the slot again.');
      return result;
    }
    async function run(action) {
      if (busy) return;
      if (!valid()) { view.close(); return; }
      busy = true;
      const writing = action === 'create';
      save.disabled = true;
      back.disabled = writing;
      status.classList.remove('is-shared');
      status.textContent = writing ? 'Preparing the private texture and material links…' : 'Checking installed references…';
      const focus = document.activeElement;
      const controls = [costume, surface, both];
      for (const control of controls) control.disabled = true;
      try {
        if (writing) {
          saved = await request('create', plan);
          view.close();
          return;
        }
        plan = null;
        if (action !== 'review') {
          both.checked = false;
          both.parentElement.hidden = true;
          describe(null);
        }
        if (action === 'costumes') {
          const {costumes} = await request('slots', {gameRel:target.gameRel});
          if (!costumes.length) throw Error('No costume materials were found. Check this texture in Assembly.');
          status.textContent = 'Choose the costume to change. Other costumes will keep the shared texture.';
          if (!pick(costume, 'Choose a costume', costumes.map(c => new Option(c.name ? c.name+' · '+c.id : c.id, c.id)))) return;
          action = 'slots';
        }
        if (action === 'slots') {
          surface.parentElement.hidden = true;
          choices = (await request('slots', {gameRel:target.gameRel, skin:costume.value})).slots;
          status.textContent = 'Choose the surface and texture slot to link.';
          if (!pick(surface, 'Choose a surface', choices.map((row, i) =>
            new Option([form(row), row.material.split('/').pop(), row.slot, row.textureSlot].join(' · '), i)))) return;
          action = 'surface';
        }
        if (action === 'surface') selected = choices[surface.value];
        describe(selected);
        const {review} = await request('review', {...selected, bothForms:both.checked, replacement:!!file});
        describe(review);
        both.parentElement.hidden = !review.counterpart;
        if (review.bothForms) {
          show(form(review.counterpart) + ' mesh', review.counterpart.mesh);
          show(form(review.counterpart) + ' material', review.counterpart.material);
        }
        show(review.reuse ? 'Existing private copy' : 'Private copy', review.target);
        save.textContent = review.reuse ? 'Link existing copy' : 'Create and link';
        const inclusion = review.bothForms ? 'both materials' : 'the material';
        const source = review.reuse ? 'The existing private image stays unchanged.'
          : file ? 'Only the private copy will use the selected image.'
          : review.copy_source === 'Saved PNG' ? 'Atelier will copy your saved PNG.' : 'Atelier will copy the game texture.';
        status.textContent = source +
          ' Include the copy and '+inclusion+' in your export. Untick the shared original to keep other costumes unchanged.';
        plan = review;
        save.disabled = false;
      } catch (error) {
        status.textContent = error.message + (both.checked && !writing ? ' Untick Gameplay and Lobby to try one form.' : '');
        status.classList.add('is-shared');
        status.scrollIntoView({block:'nearest'});
      } finally {
        busy = false;
        back.disabled = false;
        for (const control of controls) control.disabled = false;
        if (view.open && controls.includes(focus) && !focus.parentElement.hidden) focus.focus({preventScroll:true});
      }
    }
    const cancel = () => {
      if (!busy) { view.close(); return; }
      if (job?.can_cancel) {
        back.disabled = true;
        void window.AtelierJobs.cancelCurrent(job.kind, project, job.id);
      } else if (!back.disabled) view.close();
    };
    costume.onchange = () => run('slots');
    surface.onchange = () => run('surface');
    both.onchange = () => run('review');
    view.addEventListener('cancel', event => {event.preventDefault(); cancel();});
    back.addEventListener('click', cancel);
    save.addEventListener('click', () => {if (plan) void run('create');});
    return new Promise(resolve => {
      view.addEventListener('close', () => {view.remove(); resolve(saved);}, {once:true});
      document.body.append(view);
      view.showModal();
      void run(target.mesh ? 'review' : 'costumes');
    });
  }

  // A mask can be bound to several distinct packages with identical filenames.
  // The mask remains the Library origin. Only the chosen material is editable.
  async function openColourId({game_rel: mask, rel_path}) {
    if (document.getElementById('colour-id-dialog')) return;
    const project = window.atelierProject();
    const picker = document.createElement('dialog');
    picker.id = 'colour-id-dialog';
    picker.setAttribute('aria-labelledby', 'colour-id-title');
    picker.innerHTML = `<header class="ar-head">
      <div><h2 id="colour-id-title">Choose a linked material</h2><p class="ar-path"></p></div>
      <button type="button" class="sb-clear" aria-label="Close material chooser">×</button>
      </header><div class="ar-body" role="status">Finding linked materials…</div>`;
    picker.querySelector('.ar-path').textContent = mask;
    const body = picker.querySelector('.ar-body');
    const controller = new AbortController();
    picker.querySelector('button').onclick = () => picker.close();
    picker.addEventListener('close', () => { controller.abort(); picker.remove(); }, {once:true});
    picker.addEventListener('keydown', e => { if (e.key === 'Escape') e.stopPropagation(); });
    document.body.append(picker);
    const current = () => picker.open && !controller.signal.aborted && project === window.atelierProject();
    function open(path) {
      if (!current()) return;
      picker.close();
      window.openMaterialEditor({game_rel:path, name:path.split('/').pop(), colourId:mask, libraryOrigin:rel_path || mask});
    }
    picker.showModal();
    try {
      const response = await window.atelierFetch('/api/colour_id_materials?game_rel=' + encodeURIComponent(mask),
        {signal:controller.signal}, project);
      const result = await response.json();
      if (!current()) return picker.close();
      if (!result.ok) throw Error(result.error || 'Could not check these materials.');
      if (!result.materials.length) {
        body.textContent = 'No linked material could be verified. Use Quick preview to inspect the texture.';
        return;
      }
      if (result.materials.length === 1) return open(result.materials[0]);
      body.replaceChildren();
      for (const path of result.materials) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'btn';
        const name = document.createElement('strong'), detail = document.createElement('span');
        name.textContent = (/\/lobby\//i.test(path) ? 'Lobby' : 'Gameplay') + ' · ' + path.split('/').pop();
        detail.className = 'ar-path';
        detail.textContent = path;
        button.append(name, detail);
        button.onclick = () => open(path);
        body.append(button);
      }
      body.firstElementChild.focus();
    } catch (error) {
      if (picker.open) body.textContent = error.message;
    }
  }

  function projectChanged() {
    clearMaterialBanner();
    usage?.abort();
    if (dialog?.open) dialog.close();
    document.getElementById('private-texture-dialog')?.close();
  }
  window.AtelierAssetRefs = Object.freeze({ openUsage, checkMaterial, clearMaterialBanner, openColourId, privateCopy, projectChanged });
})();
