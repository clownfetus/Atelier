/* Material choices for one not-yet-accepted fit. No asset is written here. */
(function () {
  'use strict';
  function mount(host, info, options, { search, preview, onDirty }) {
    host.replaceChildren();
    const groups = info.imported_slots || [], slots = info.materials || [];
    host.hidden = !groups.length || !slots.length;
    if (host.hidden) return;
    const mappings = new Map(Object.entries(options.material_slot_map || {}));
    const donors = new Map(Object.entries(options.material_donors || {}));
    const before = JSON.stringify([Array.from(mappings), Array.from(donors)]);
    let revision = 0;
    const make = (tag, label) => {
      const element = document.createElement(tag);
      if (label) element.textContent = label;
      return element;
    };
    const button = label => {
      const b = make('button', label); b.type = 'button'; b.className = 'btn'; return b;
    };
    const labelFor = (label, control) => { const wrap = make('label', label); wrap.append(control); return wrap; };
    const details = make('details');
    details.open = mappings.size > 0 || donors.size > 0 || groups.some(group => !group.matched);
    details.append(make('summary','Material slots'),
      make('p','Map imported parts to the game’s slots by name. Donor materials are linked only on this mesh.'));
    const rows = make('div');
    rows.className = 'mesh-slot-rows';
    const donorSlot = make('select');
    donorSlot.setAttribute('aria-label','Target slot for donor material');
    const query = make('input'); query.type = 'search'; query.placeholder = 'Costume or material name';
    const searchButton = button('Find materials');
    const results = make('select'); results.setAttribute('aria-label','Matching donor materials');
    results.hidden = true;
    const assign = button('Use donor'); assign.disabled = true;
    const clear = button('Keep game material');
    const applied = make('ul'); applied.className = 'mesh-slot-donors';
    const notice = make('p'); notice.setAttribute('role','status');
    const refresh = button('Preview slot changes'); refresh.disabled = true;
    const showChoices = () => {
      const previous = donorSlot.value;
      const used = new Set(groups.flatMap(row => mappings.has(row.source) ? [mappings.get(row.source)] : row.targets));
      donorSlot.replaceChildren(...slots.filter(slot => used.has(slot)).map(slot => new Option(slot,slot)));
      if (used.has(previous)) donorSlot.value = previous;
      for (const slot of donors.keys()) if (!used.has(slot)) donors.delete(slot);
      applied.replaceChildren(...Array.from(donors, ([slot,path]) => {
        const row = make('li',slot + ' → ' + path.split('/').at(-1)); row.title = path; return row;
      }));
      applied.hidden = !donors.size;
      assign.disabled = !results.value || !donorSlot.value;
      clear.disabled = !donors.has(donorSlot.value);
      const dirty = JSON.stringify([Array.from(mappings), Array.from(donors)]) !== before;
      refresh.disabled = !dirty;
      onDirty(dirty);
    };
    for (const row of groups) {
      const select = make('select');
      const fallback = row.matched && row.targets.length === 1 ? 'Name match: ' : 'Automatic by geometry: ';
      select.append(new Option(fallback + row.targets.join(', '), ''),
        ...slots.map(slot => new Option(slot,slot)));
      select.value = mappings.get(row.source) || '';
      select.addEventListener('change',() => {
        if (select.value) mappings.set(row.source,select.value); else mappings.delete(row.source);
        showChoices();
      });
      rows.append(labelFor(row.source,select));
    }
    donorSlot.addEventListener('change',showChoices);
    results.addEventListener('change',showChoices);
    query.addEventListener('input',() => {
      revision++; results.replaceChildren(); results.hidden = true; notice.textContent = ''; showChoices();
    });
    async function find() {
      const value = query.value.trim();
      if (value.length < 2) { notice.textContent = 'Enter at least two characters.'; return; }
      const request = ++revision;
      notice.textContent = 'Finding installed materials…';
      try {
        const data = await search(value);
        if (request !== revision || !host.contains(details)) return;
        if (!data.ok) throw Error('Materials could not be loaded.');
        const found = (data.materials || []).map(path => new Option(data.labels?.[path] || path,path));
        results.replaceChildren(new Option('Choose a donor',''),...found);
        results.hidden = !found.length;
        notice.textContent = found.length
          ? (data.more ? 'Narrow the search to see more specific matches.' : 'Choose the donor material.')
          : 'No matching materials.';
        if (found.length) results.focus();
        showChoices();
      } catch (error) {
        if (request === revision && host.contains(details)) notice.textContent = error.message;
      }
    }
    searchButton.addEventListener('click',find);
    query.addEventListener('keydown',event => { if (event.key === 'Enter') { event.preventDefault(); void find(); } });
    assign.addEventListener('click',() => {
      if (results.value && donorSlot.value) donors.set(donorSlot.value,results.value);
      showChoices();
    });
    clear.addEventListener('click',() => { donors.delete(donorSlot.value); showChoices(); });
    refresh.addEventListener('click',() => preview({
      ...options, material_slot_map:Object.fromEntries(mappings), material_donors:Object.fromEntries(donors)
    }));
    const picker = make('div'); picker.className = 'mesh-slot-picker';
    const searchRow = make('div'); searchRow.className = 'mesh-slot-actions';
    searchRow.append(labelFor('Find a donor',query),searchButton);
    const actions = make('div'); actions.className = 'mesh-slot-actions';
    actions.append(assign,clear);
    picker.append(labelFor('Donor goes on',donorSlot),searchRow,results,actions,notice,applied);
    details.append(rows,picker,refresh); host.append(details);
    showChoices();
  }
  window.AtelierMeshSlotReview = Object.freeze({mount});
})();
