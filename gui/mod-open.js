// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Open a mod: read a cooked mod and keep what you can edit. One page in the setup page's model: it
// says what the mod holds, asks only for what is missing (a locked mod's password), and has one
// primary action. The server owns every read and write; this file presents them.
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const KINDS = [
    ['texture', 'Textures', 'After adding a texture, right-click it in the Mod tray to open it in your image app.'],
    ['material', 'Materials', 'Select the material and its new textures together to keep their links when you export.'],
    ['mesh', 'Meshes', 'Read only here. Save the JSON to see what the mod changes.'],
    ['animation', 'Animations', 'Read only here. Save the JSON to see what the mod changes.'],
    ['sound', 'Sounds', "Read only for now. Atelier can't play or add sounds yet."],
    ['effect', 'Effects', 'Read only here. Save the JSON to see what the mod changes.'],
    ['data', 'Data', 'Read only.'],
    ['config', 'Config files', 'Read only. Config files change game settings rather than assets.'],
    ['other', 'Other files', 'Read only.'],
  ];
  const WHERE = {mod: 'in this mod', game: 'in the game', missing: 'not in the game'};
  const NOUN = {texture: 'texture', material: 'material'};
  let overlay, opener = null, project = '', path = '', phase = 'empty';
  let choices = [], packageId = '', archive = null, pickerRevision = 0, lastError = '';
  let mod = null, selected = new Set(), outcomes = {}, busy = false, changed = false, glyphs = {}, filterQuery = '';

  const plural = (n, word) => n + ' ' + word + (n === 1 ? '' : 's');
  const full = () => window.AtelierMotionPolicy ? window.AtelierMotionPolicy.allows(3) : true;
  const el = (tag, cls, text) => { const node = document.createElement(tag); if (cls) node.className = cls; if (text != null) node.textContent = text; return node; };
  const post = (url, body) => window.atelierFetch(url, {method: 'POST', body: JSON.stringify(body || {})}, project)
    .then(r => r.json()).catch(() => ({ok: false, error: 'Atelier did not answer. Try again.'}));
  const job = (url, body, onUpdate) => window.AtelierJobs
    ? window.AtelierJobs.run(url, {method: 'POST', body: JSON.stringify(body), project, onUpdate})
    : post(url, body);

  const reducedNow = () => (full() ? 'system' : 'reduce');
  function glyph(host, name, state) {
    if (!state) { glyphs[name]?.glyph.destroy(); glyphs[name] = null; host.replaceChildren(); return; }
    if (glyphs[name]) { glyphs[name].glyph.set(state); return; }
    try { const reduced = reducedNow(); glyphs[name] = {host, reduced, glyph: window.AtelierMotion.glyph.mount(host, {state, reducedMotion: reduced})}; }
    catch (_) { glyphs[name] = null; host.replaceChildren(); }
  }
  // A glyph's reducedMotion is fixed when it's mounted, so a change of motion setting mounts it again.
  function remountGlyphs() {
    for (const kept of Object.values(glyphs)) {
      if (!kept || kept.reduced === reducedNow()) continue;
      const state = kept.glyph.state;
      kept.glyph.destroy(); kept.reduced = reducedNow();
      try { kept.glyph = window.AtelierMotion.glyph.mount(kept.host, {state, reducedMotion: kept.reduced}); }
      catch (_) { kept.glyph = {set() {}, destroy() {}, state}; kept.host.replaceChildren(); }
    }
  }
  function lede(text) { if ($('mod-open-lede').textContent !== text) $('mod-open-lede').textContent = text; }

  function init() {
    overlay = $('mod-open-overlay');
    $('mod-open-close').addEventListener('click', close);
    $('mod-open-pick').addEventListener('click', () => pick());
    $('mod-open-folder').addEventListener('click', () => pick(true));
    $('mod-open-read-package').addEventListener('click', () => {
      packageId = $('mod-open-package').value;
      $('mod-open-password').value = '';
      mod = null; outcomes = {}; selected = new Set();
      read();
    });
    $('mod-open-unlock').addEventListener('click', () => read());
    $('mod-open-password').addEventListener('keydown', event => { if (event.key === 'Enter') { event.preventDefault(); read(); } });
    $('mod-open-add').addEventListener('click', add);
    $('mod-open-save-all').addEventListener('click', () => saveJson(null));
    overlay.addEventListener('keydown', event => {
      if (event.key !== 'Escape') return;
      event.stopPropagation();
      if (CSS.supports('selector(select:open)') && overlay.querySelector('select:open')) return;
      event.preventDefault();
      close();
    });
    window.addEventListener('atelier:preferences', remountGlyphs);
  }

  function open() {
    if (!overlay) init();
    const current = window.atelierProject?.() || '';
    if (current !== project && !busy) { project = current; reset(); }
    opener = document.activeElement;
    overlay.classList.add('active');
    render();
    $('mod-open-title').focus();
  }
  function reset() {
    path = ''; phase = 'empty'; mod = null; selected = new Set(); outcomes = {}; filterQuery = '';
    choices = []; packageId = ''; archive = null; lastError = '';
    $('mod-open-password').value = '';
  }
  function close() {
    pickerRevision++;
    overlay.classList.remove('active');
    if (changed) { changed = false; window.loadSidebar?.(); }
    if (opener?.isConnected) opener.focus();
  }

  async function pick(folder = false) {
    if (busy) return;
    const revision = ++pickerRevision;
    const result = await post('/api/mod_open/pick', {folder});
    if (revision !== pickerRevision || !overlay.classList.contains('active') || busy) return;
    if (!result.ok) { reset(); phase = 'failed'; render(result.error || 'The picker did not open.'); return; }
    if (!result.path) return;
    reset();
    path = result.path;
    if (result.locked) { phase = 'locked'; render(); $('mod-open-password').focus(); return; }
    read();
  }

  function sourceName() {
    return choices.find(choice => choice.id === packageId)?.name || path.split(/[\\/]/).filter(Boolean).pop() || '';
  }

  async function read() {
    if (busy || !path) return;
    busy = true; phase = 'reading'; render();
    const name = sourceName();
    lede('Reading ' + name + '…');
    let errorMessage = '';
    try {
      const result = await job('/api/mod_open/read', {path, selection: packageId || null, unlock: $('mod-open-password').value}, update => {
        if (phase === 'reading' && update.stage) lede(update.total ? `${update.stage} (${update.current} of ${update.total})` : update.stage);
      });
      if (result.locked) {
        phase = 'locked';
      } else if (result.ok && result.project_archive) {
        archive = result.project_archive; phase = 'inspection';
      } else if (result.choices?.length) {
        choices = result.choices; phase = 'choosing';
      } else {
        if (!result.ok) throw new Error(result.error || 'Atelier could not read this mod.');
        mod = result.mod; phase = 'read'; filterQuery = '';
        selected = new Set(mod.assets.filter(a => a.editable && !a.in_tray).map(a => a.id));
      }
    } catch (error) {
      phase = 'failed';
      errorMessage = error?.message || 'Atelier could not read this mod.';
    } finally {
      busy = false;
    }
    if (project !== (window.atelierProject?.() || '')) {
      project = window.atelierProject?.() || ''; reset();
      if (overlay.classList.contains('active')) render();
      return;
    }
    render(errorMessage);
    if (phase === 'choosing') $('mod-open-package').focus();
    if (phase === 'locked') {
      const password = $('mod-open-password');
      $('mod-open-password-what').textContent = password.value
        ? "That password didn't open it. Try again."
        : 'Its author locked this mod. Enter the password they gave you.';
      password.focus();
    }
  }

  async function add() {
    if (busy || !mod || !selected.size || project !== (window.atelierProject?.() || '')) return;
    busy = true; phase = 'adding';
    const ids = [...selected];
    render();
    glyph($('mod-open-outcome'), 'outcome', 'busy');
    let message, state;
    try {
      const result = await job('/api/mod_open/add', {key: mod.key, ids}, update => {
        if (phase === 'adding' && update.stage) $('mod-open-note').textContent = update.total ? `${update.stage} (${update.current + 1} of ${update.total})` : update.stage;
      });
      if (result.mod_state) mod = result.mod_state;
      for (const row of result.added || []) outcomes[row.id] = {added: true, note: row.note || ''};
      for (const row of result.skipped || []) outcomes[row.id] = {added: false, note: row.reason || ''};
      if ((result.added || []).length) changed = true;
      for (const row of result.added || []) selected.delete(row.id);
      const added = (result.added || []).length, skipped = (result.skipped || []).length;
      if (added && !skipped) { message = `Added ${plural(added, 'asset')} to your Mod tray.`; state = 'success'; }
      else if (added) { message = `Added ${added} of ${added + skipped} to your Mod tray. ${skipped} could not be added; each says why.`; state = 'warning'; }
      else if (result.cancelled) { message = 'Cancelled. Nothing was added.'; state = 'info'; }
      else { message = result.error && !skipped ? result.error : 'Nothing was added to the Mod tray. Each asset says why.'; state = 'error'; }
    } catch (error) {
      message = error?.message || 'Could not add assets to your Mod tray.';
      state = 'error';
    } finally {
      busy = false; phase = 'read';
    }
    render();
    $('mod-open-note').textContent = message;
    glyph($('mod-open-outcome'), 'outcome', state);
  }

  async function saveJson(ids) {
    if (!mod) return;
    const result = await post('/api/mod_open/save_json', ids ? {key: mod.key, ids} : {key: mod.key});
    if (result.cancelled) return;
    $('mod-open-note').textContent = result.ok
      ? (result.saved === 1 ? 'Saved ' + result.path.split(/[\\/]/).pop() + ' and showed it in its folder.' : `Saved ${plural(result.saved, 'file')} with a README and showed the folder.`)
      : (result.error || 'Atelier could not save the JSON.');
  }

  function status(asset) {
    const outcome = outcomes[asset.id];
    if (asset.repair_suggested && (!outcome || outcome.added) && (!asset.in_tray || outcome?.added)) {
      const hint = outcome ? 'Added at its old path.' : 'You can edit this texture at its old path.';
      return [outcome ? 'yours' : 'ready', hint + ' To restore its links, try Repatch a mod and open the repaired copy.'];
    }
    if (outcome?.added) return ['yours', 'Added to your Mod tray.' + (outcome.note ? ' ' + outcome.note : '')];
    if (outcome) return ['problem', outcome.note || 'Atelier could not add this asset.'];
    if (asset.editable && asset.in_tray) return ['replace', `Already in your Mod tray. Tick it to replace your edit with the mod's version.`];
    if (asset.in_tray) return ['yours', 'In your Mod tray.'];
    if (asset.editable && asset.how === 'add') return ['ready', 'New in this mod. It is added as your own asset at the same path.'];
    if (asset.editable) return ['ready', `Replaces the game's ${NOUN[asset.kind]}.`];
    if (asset.reason) return [asset.json ? 'readonly' : 'problem', asset.reason];
    return ['readonly', asset.in_game ? "Replaces the game's file." : 'New in this mod.'];
  }

  function assetRow(asset, updateSelection) {
    const [state, text] = status(asset);
    const row = el('li', 'at-modopen-asset'); row.dataset.state = state; row.dataset.id = asset.id;
    const check = el('span', 'at-modopen-check');
    if (asset.editable) {
      const box = el('input'); box.type = 'checkbox'; box.checked = selected.has(asset.id); box.disabled = busy;
      box.setAttribute('aria-label', 'Add ' + asset.name + ' to your Mod tray');
      box.addEventListener('change', () => { box.checked ? selected.add(asset.id) : selected.delete(asset.id); updateSelection(); });
      check.append(box);
    }
    const detail = el('div', 'at-modopen-detail');
    const nameRow = el('div', 'at-modopen-name-row');
    const art = window.AtelierCatalogueArt?.identityChip(asset.path);
    if (art) { art.classList.add('at-modopen-thumb'); nameRow.append(art); }
    nameRow.append(el('span', 'at-modopen-name', asset.name));
    detail.append(nameRow,
      el('span', 'at-modopen-path', (asset.class ? asset.class + ' · ' : '') + asset.path),
      el('span', 'at-modopen-status', text));
    const refs = asset.references || [];
    if (asset.parent && !refs.some(ref => ref.path === asset.parent)) refs.unshift({path: asset.parent, where: null});
    if (refs.length) {
      const box = el('details', 'at-modopen-refs');
      const others = refs.length - (asset.parent ? 1 : 0);
      box.append(el('summary', null, asset.parent ? 'Parent material' + (others ? ` and ${plural(others, 'other package')}` : '') : 'Uses ' + plural(refs.length, 'package')));
      const list = el('ul');
      for (const ref of refs) {
        const item = el('li', null, ref.path);
        const where = ref.path === asset.parent ? 'parent material, ' + (WHERE[ref.where] || '') : WHERE[ref.where];
        if (where) item.append(el('span', null, where.replace(/, $/, '')));
        list.append(item);
      }
      box.append(list); detail.append(box);
    }
    row.append(check, detail);
    if (asset.json || asset.text) {
      const save = el('button', 'at-btn at-btn--quiet', asset.json ? 'JSON' : 'Save');
      save.type = 'button'; save.disabled = busy;
      save.setAttribute('aria-label', (asset.json ? 'Save the JSON of ' : 'Save ') + asset.name);
      save.addEventListener('click', () => saveJson([asset.id]));
      row.append(save);
    }
    return row;
  }

  function renderGroupSections(container) {
    container.replaceChildren();
    if (!mod) return;
    const q = filterQuery.trim().toLowerCase();
    let shownCount = 0;
    for (const [kind, title, note] of KINDS) {
      let assets = mod.assets.filter(a => a.kind === kind);
      if (q) {
        assets = assets.filter(a =>
          `${a.name || ''} ${a.path || ''} ${a.class || ''} ${kind}`.toLowerCase().includes(q)
          || (window.AtelierCatalogueArt?.pathLabel(a.path || '') || '').toLowerCase().includes(q)
        );
      }
      if (!assets.length) continue;
      shownCount += assets.length;
      const group = el('section', 'at-modopen-group'); group.dataset.kind = kind;
      const head = el('header', 'at-modopen-group-head');
      const h2 = el('h2', null, title + ' '); h2.append(el('span', 'at-modopen-n', String(assets.length)));
      head.append(h2, el('p', 'at-modopen-group-note', note));
      const editable = assets.filter(a => a.editable);
      const list = el('ul', 'at-modopen-assets');
      let updateSelection = renderFoot;
      if (editable.length > 1) {
        const all = () => editable.every(a => selected.has(a.id));
        const toggle = el('button', 'at-btn at-btn--quiet');
        const updateLabel = () => { toggle.textContent = all() ? 'Select none' : 'Select all'; };
        updateSelection = () => { updateLabel(); renderFoot(); };
        updateLabel();
        toggle.type = 'button'; toggle.disabled = busy;
        toggle.addEventListener('click', () => {
          const select = !all();
          for (const a of editable) select ? selected.add(a.id) : selected.delete(a.id);
          for (const box of list.querySelectorAll('input[type=checkbox]')) box.checked = select;
          updateSelection();
        });
        head.append(toggle);
      }
      for (const asset of assets) list.append(assetRow(asset, updateSelection));
      group.append(head, list); container.append(group);
    }
    if (q && !shownCount) {
      container.append(el('p', 'at-modopen-empty-filter', `No assets in this mod match “${filterQuery.trim()}”.`));
    }
  }

  function renderGroups() {
    const host = $('mod-open-groups');
    host.replaceChildren();
    if (!mod || !mod.assets.length) return;
    const heroes = new Map();
    for (const asset of mod.assets) {
      const desc = window.AtelierCatalogueArt?.describe(asset.path || '');
      const cid = desc?.char_id || window.AtelierCatalogueArt?.heroId(asset.path || '');
      if (!cid) continue;
      let entry = heroes.get(cid);
      if (!entry) { entry = { id: cid, name: desc?.hero?.name || cid, count: 0 }; heroes.set(cid, entry); }
      entry.count++;
    }
    const sections = el('div', 'at-modopen-sections');
    if (heroes.size || mod.assets.length > 8) {
      const bar = el('div', 'at-modopen-summary');
      const chips = el('div', 'at-modopen-heroes');
      for (const entry of heroes.values()) {
        const chip = el('span', 'at-modopen-hero-chip');
        const img = window.AtelierCatalogueArt?.heroChip(entry.id);
        if (img) chip.append(img);
        chip.append(el('span', null, entry.name), el('small', null, String(entry.count)));
        chips.append(chip);
      }
      bar.append(chips);
      if (mod.assets.length > 8) {
        const input = el('input', 'at-modopen-filter');
        input.type = 'search';
        input.placeholder = 'Filter assets…';
        input.setAttribute('aria-label', 'Filter mod assets');
        input.value = filterQuery;
        input.addEventListener('input', () => {
          filterQuery = input.value;
          renderGroupSections(sections);
        });
        bar.append(input);
      }
      host.append(bar);
    }
    host.append(sections);
    renderGroupSections(sections);
  }

  function renderFoot() {
    const foot = $('mod-open-foot');
    foot.hidden = !mod;
    if (!mod) return;
    const count = [...selected].filter(id => mod.assets.some(a => a.id === id && a.editable)).length;
    const button = $('mod-open-add');
    button.textContent = phase === 'adding' ? 'Adding…' : count ? `Add ${count} to Mod tray` : 'Add to Mod tray';
    button.disabled = busy || !count;
    $('mod-open-save-all').disabled = busy || !mod.assets.some(a => a.json || a.text);
  }

  function render(error = '') {
    if (!overlay) return;
    const row = $('mod-open-file-row'), name = sourceName();
    lastError = phase === 'failed' ? error || lastError : '';
    const problems = (mod?.containers || []).filter(c => c.problem);
    const state = {empty: 'waiting', inspection: 'waiting', choosing: 'waiting', locked: 'missing', reading: 'pending', read: problems.length ? 'missing' : 'done', adding: 'done', failed: 'missing'}[phase];
    row.dataset.state = state;
    glyph(row.querySelector('.at-setup-glyph'), 'file', {pending: 'busy', done: 'success', missing: phase === 'failed' ? 'error' : 'warning'}[state] || null);
    const what = $('mod-open-what'), where = $('mod-open-where');
    where.textContent = path || '';
    const total = mod ? mod.assets.length : 0, editable = mod ? mod.assets.filter(a => a.editable).length : 0;
    const intake = {empty: 'select', choosing: 'select', locked: 'select', reading: 'checking',
      adding: 'working', failed: 'failed', inspection: 'inspection',
      read: !total ? 'unsupported' : editable ? 'ready' : 'inspection'};
    window.AtelierIntake?.mark($('mod-open-intake'), intake[phase]);
    const inventory = $('mod-archive-list');
    inventory.hidden = phase !== 'inspection';
    if (!inventory.hidden) {
      inventory.querySelector('summary').textContent = 'Inspect archive contents · ' +
        archive.sample.length + ' of ' + plural(archive.files, 'file');
      inventory.querySelector('ul').replaceChildren(...archive.sample.map(path => el('li', null, path)));
    } else {
      inventory.open = false;
      inventory.querySelector('ul').replaceChildren();
    }
    what.textContent = {
      empty: 'A .pak, .utoc, .ucas, .zip, .7z, .rar or folder.',
      choosing: plural(choices.length, 'package') + ' found',
      locked: name,
      reading: 'Reading…',
      read: total ? `${plural(total, 'asset')}, ${editable} you can add to your Mod tray` + (problems.length ? `, ${plural(problems.length, 'problem')}` : '') : 'Nothing Atelier could read',
      adding: total ? `${plural(total, 'asset')}, ${editable} you can add to your Mod tray` : '',
      inspection: 'Atelier project ZIP · ' + (archive ? plural(archive.projects, 'project') : ''),
      failed: lastError || 'Atelier could not read this mod.',
    }[phase];
    const list = $('mod-open-problems'); list.replaceChildren();
    for (const c of problems) { const item = el('li'); item.append(el('code', null, c.name), document.createTextNode(': ' + c.problem)); list.append(item); }
    const pickButton = $('mod-open-pick');
    pickButton.className = 'at-btn ' + (path ? 'at-btn--quiet' : 'at-btn--primary');
    pickButton.disabled = busy;
    $('mod-open-folder').disabled = busy;
    const packageSelect = $('mod-open-package');
    const chosen = packageSelect.value || packageId;
    packageSelect.replaceChildren(...choices.map(choice => {
      const option = el('option', null, choice.name);
      option.value = choice.id;
      option.selected = choice.id === chosen;
      return option;
    }));
    $('mod-open-package-row').hidden = !choices.length;
    packageSelect.disabled = $('mod-open-read-package').disabled = busy;
    $('mod-open-password-row').hidden = phase !== 'locked';
    $('mod-open-unlock').disabled = busy;
    if (phase === 'empty') lede('Choose a cooked mod. Atelier shows what each asset is, where it lives in the game and what it uses, and adds what you can edit to your Mod tray.');
    else if (phase === 'inspection') lede('This looks like a project backup, not a cooked mod. Inspect the file list below. Nothing has been extracted or added.');
    else if (phase === 'choosing') lede('Choose the package you want to read.');
    else if (phase === 'locked') lede('This mod is locked. Enter its password to open it.');
    else if (phase === 'failed') lede('Atelier could not read ' + (name || 'this mod') + '. Choose another file or the folder containing the complete package.');
    else if (phase === 'read') lede(total ? `${name} holds ${plural(total, 'asset')}. Tick what you want in your Mod tray, or save any asset's JSON to study it.` : `Atelier found nothing it could read in ${name}.`);
    if (phase === 'read' && !Object.keys(outcomes).length) $('mod-open-note').textContent = editable || !total ? '' : 'Nothing in this mod can go in the Mod tray yet. You can still save its JSON.';
    renderGroups();
    renderFoot();
    if (phase !== 'adding' && !Object.keys(outcomes).length) glyph($('mod-open-outcome'), 'outcome', null);
  }

  window.AtelierModOpen = Object.freeze({open});
  document.addEventListener('DOMContentLoaded', () => { if (!overlay) init(); });
})();
