// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Project-wide links use saved edits. A swatch click in an editor still changes only its current colour.
(() => {
  'use strict';
  const endpoint = '/api/project/linked_colours';
  const element = (tag, text, cls) => {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  };
  function dot(colour) {
    const node = element('span', null, 'lc-dot');
    node.style.backgroundColor = colour;
    return node;
  }
  async function open() {
    const project = atelierProject();
    if (!project || document.querySelector('#linked-colours')) return;
    const dialog = element('dialog');
    dialog.id = 'linked-colours';
    dialog.setAttribute('aria-labelledby','lc-title');
    dialog.innerHTML = `
      <header><div><h2 id="lc-title">Linked colours</h2>
        <p>Give a colour a name and choose which saved edits change with it.</p></div>
        <button type="button" class="btn" id="lc-close">Close</button></header>
      <section id="lc-edit" aria-label="Choose saved colours" hidden>
        <label>Link<select id="lc-link"><option value="">New linked colour</option></select></label>
        <div class="lc-line"><label>Name<input type="text" maxlength="48" id="lc-name" placeholder="Armour trim"></label>
          <label>Colour<input type="color" id="lc-colour"></label><output for="lc-colour"></output></div>
        <div id="lc-palette" role="group" aria-label="Project palette"></div>
        <div class="lc-line"><input type="search" id="lc-filter" placeholder="Filter by part, colour or path" aria-label="Filter saved colours">
          <button class="btn" type="button" id="lc-unlink">Unlink all</button></div>
        <div id="lc-choices"></div>
      </section>
      <section id="lc-preview" hidden aria-label="Review linked colours"></section>
      <footer><span role="status"></span>
        <button type="button" class="btn" id="lc-back" hidden>Back</button>
        <button type="button" class="btn primary" id="lc-save" disabled>Review changes</button></footer>`;
    const get = selector => dialog.querySelector(selector);
    const link = get('#lc-link'), name = get('#lc-name'), colour = get('#lc-colour'), search = get('#lc-filter');
    const edit = get('#lc-edit'), preview = get('#lc-preview'), choices = get('#lc-choices');
    const status = get('[role=status]'), back = get('#lc-back'), save = get('#lc-save'), close = get('#lc-close');
    const unlink = get('#lc-unlink');
    const noMatches = element('p', 'No saved colours match. Clear the filter to see all colours.');
    noMatches.setAttribute('role','status');
    let data, reviewing, stopTrace, busy = false;
    const checked = new Map();
    const live = () => dialog.open && atelierProject() === project;
    function projectChanged() { if (!live()) dialog.close(); }
    window.addEventListener('atelier:project-assets', projectChanged);
    dialog.addEventListener('close', () => {
      stopTrace?.();
      window.removeEventListener('atelier:project-assets', projectChanged);
      dialog.remove();
    }, {once:true});
    dialog.addEventListener('cancel', event => { if (busy) event.preventDefault(); });
    close.onclick = () => dialog.close();
    function lock(value) {
      busy = value;
      edit.inert = close.disabled = back.disabled = save.disabled = value;
      dialog.setAttribute('aria-busy',String(value));
    }
    function note() {
      const old = data.links[link.value];
      const count = checked.size;
      const removed = (old?.targets || []).filter(row => !checked.has(row.id)).length;
      save.disabled = busy || !name.value.trim() || (!count && !removed);
      unlink.disabled = !count;
      status.textContent = count + ' selected' + (removed ? ' · ' + removed + ' will be unlinked' : '') +
        (count > 128 ? '. Choose up to 128.' : '. Alpha and effect intensity stay unchanged.');
      if (count > 128) save.disabled = true;
      get('output').textContent = colour.value.toUpperCase();
      for (const button of get('#lc-palette').children) button.setAttribute('aria-pressed',String(button.dataset.hex === colour.value));
    }
    function row(target, include, other) {
      const label = element('label', null, 'lc-row'), input = element('input');
      input.type = 'checkbox';
      input.checked = include;
      input.disabled = !!other;
      const text = element('span');
      text.append(element('strong',target.label + (other ? ' · Linked to ' + other : '')),
        element('small',target.game_rel));
      label.append(input,dot(target.colour),text,element('span',target.peak != null ? '×' + Number(target.peak.toPrecision(4)) : target.colour));
      label.dataset.match = [target.label,target.game_rel,target.kind,target.colour].join(' ').toLowerCase();
      input.onchange = () => {
        if (input.checked) checked.set(target.id,target);
        else checked.delete(target.id);
        note();
      };
      if (include) checked.set(target.id,target);
      return label;
    }
    function choose() {
      const current = data.links[link.value];
      name.value = current?.name || '';
      colour.value = current?.colour || data.palette[0] || data.targets[0]?.colour || '#5aa4dd';
      search.value = '';
      unlink.hidden = !current;
      checked.clear();
      choices.replaceChildren();
      const wanted = new Map((current?.targets || []).map(t => [t.id,t]));
      const owners = new Map();
      for (const [key, other] of Object.entries(data.links)) {
        if (key !== link.value) for (const t of other.targets) owners.set(t.id,other.name);
      }
      for (const target of data.targets) {
        const saved = wanted.get(target.id);
        if (saved && saved.version !== target.version) continue;
        choices.append(row(target,!!saved,owners.get(target.id)));
        wanted.delete(target.id);
      }
      for (const target of wanted.values()) {
        choices.prepend(element('p',target.game_rel + ' · ' + target.label +
          ' changed or is missing. Saving will detach it without editing it.','lc-warning'));
      }
      if (!data.targets.length) choices.append(element('p',
        'Save a texture recolour, material colour or colour curve in Effects first. Hand-painted textures stay separate.'));
      if (data.skipped.length) choices.append(element('p','Skipped changed or unreadable files · ' + data.skipped.join(', ')));
      noMatches.hidden = true;
      choices.append(noMatches);
      note();
    }
    function showReview(result) {
      reviewing = result;
      edit.hidden = true;
      preview.hidden = back.hidden = false;
      preview.replaceChildren(element('h3', name.value.trim() + ' · ' + colour.value.toUpperCase()));
      preview.scrollTop = 0;
      const linked = element('div', null, 'lc-linked');
      if (result.rows.length) preview.append(linked);
      for (const item of [...result.rows,...result.removed]) {
        const line = element('div',null,'lc-row'), text = element('span');
        text.append(element('strong',item.label), element('small',item.game_rel));
        line.append(text);
        if (item.after) line.append(dot(item.colour), element('span',item.colour + ' → ' + item.after), dot(item.after));
        else line.append(element('span','Unlink · keep current colour'));
        (item.after ? linked : preview).append(line);
      }
      status.textContent = result.rows.length + ' linked · ' + result.removed.length + ' to unlink. Export selection stays the same.';
      save.textContent = result.rows.length ? 'Save linked colour' : 'Unlink colour';
      save.disabled = false;
      back.focus();
      if (result.rows.length > 1) stopTrace = window.AtelierAIMotion?.trace(linked, 'links', preview);
    }
    back.onclick = () => {
      stopTrace?.();
      reviewing = null;
      preview.hidden = back.hidden = true;
      edit.hidden = false;
      save.textContent = 'Review changes';
      note();
      save.focus();
    };
    save.onclick = async () => {
      if (busy || !live()) return;
      stopTrace?.();
      const applying = !!reviewing;
      lock(true);
      status.textContent = applying ? 'Saving linked colours…' : 'Checking the selected edits…';
      try {
        const payload = {id:link.value,name:name.value,colour:colour.value,revision:data.revision,
          targets:[...checked.values()].map(({id,game_rel,kind,version}) => ({id,game_rel,kind,version})),
          review:reviewing?.review};
        const result = await AtelierJobs.run(endpoint + (applying ? '/apply' : '/preview'), {
          method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload),project
        });
        if (applying && result.ok && result.saved) window.AtelierMaterialBall?.invalidate(project);
        if (!live()) return;
        if (!result.ok) throw Error(result.error || 'Could not update linked colours.');
        lock(false);
        if (!applying) return showReview(result);
        dialog.close();
        toast(result.saved ? 'Linked colour saved to the project.' : 'Colour unlinked. Your edits are unchanged.','success');
        await loadSidebar();
        if (project === atelierProject()) renderGrid();
      } catch (error) {
        if (!live()) return;
        lock(false);
        status.textContent = error.message;
      }
    };
    link.onchange = choose;
    name.oninput = colour.oninput = note;
    unlink.onclick = () => {
      for (const box of choices.querySelectorAll('input:checked')) box.checked = false;
      checked.clear(); note();
    };
    search.oninput = () => {
      const query = search.value.trim().toLowerCase();
      const rows = choices.querySelectorAll('[data-match]');
      let count = 0;
      for (const line of rows) {
        line.hidden = !line.dataset.match.includes(query);
        if (!line.hidden) count++;
      }
      noMatches.hidden = !rows.length || count > 0;
    };
    status.textContent = 'Reading saved colours…';
    document.body.append(dialog);
    dialog.showModal();
    try {
      const res = await atelierFetch(endpoint, {project});
      data = await res.json();
      if (!live()) return;
      if (!data.ok) throw Error(data.error || 'Could not load linked colours.');
      for (const [key, item] of Object.entries(data.links)) link.append(new Option(item.name,key));
      for (const hex of data.palette) {
        const button = element('button',null,'project-palette-chip');
        button.type = 'button';
        button.style.setProperty('--swatch-hex',hex);
        button.setAttribute('aria-label','Use ' + hex);
        button.title = hex;
        button.dataset.hex = hex.toLowerCase();
        button.onclick = () => { colour.value = hex; note(); };
        get('#lc-palette').append(button);
      }
      choose(); edit.hidden = false;
      if (link.options.length > 1) link.focus();
      else name.focus();
    } catch (error) {
      if (live()) status.textContent = error.message;
    }
  }
  window.AtelierLinkedColours = Object.freeze({open});
})();
