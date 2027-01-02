// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
/* Material choices for one not-yet-accepted fit. No asset is written here. */
(function () {
  'use strict';
  let nextChooser = 0;
  const make = (tag, label) => {
    const element = document.createElement(tag);
    if (label) element.textContent = label;
    return element;
  };
  const button = label => {
    const b = make('button', label); b.type = 'button'; b.className = 'btn'; return b;
  };
  const labelFor = (label, control) => { const wrap = make('label', label); wrap.append(control); return wrap; };

  function donorChooser(search, isCurrent, onChoice) {
    const container = make('div'); container.className = 'mesh-slot-chooser';
    const field = make('input'); field.type = 'search'; field.placeholder = 'Costume or material name';
    field.autocomplete = 'off'; field.spellcheck = false;
    field.setAttribute('role','combobox');
    field.setAttribute('aria-autocomplete','list');
    field.setAttribute('aria-expanded','false');
    const find = button('Find materials');
    const line = make('div'); line.className = 'mesh-slot-actions';
    line.append(labelFor('Find a donor',field),find);
    const results = make('ul'); results.className = 'mesh-slot-results'; results.hidden = true;
    results.id = 'mesh-slot-matches-' + ++nextChooser;
    results.setAttribute('role','listbox');
    results.setAttribute('aria-label','Matching donor materials');
    field.setAttribute('aria-controls',results.id);
    const notice = make('p'); notice.setAttribute('role','status');
    const chosen = make('div'); chosen.className = 'mesh-slot-chosen'; chosen.hidden = true;
    const chosenName = make('strong'), chosenPath = make('span');
    chosen.append(chosenName,chosenPath);
    container.append(line,results,notice,chosen);

    let revision = 0, delay = 0, pending = '', loaded = '';
    let wantsResults = false, active = '', preferred = '', picked = '', direction = 0;
    const matches = new Map();
    const term = () => field.value.trim();
    function showChoice(path) {
      const entry = matches.get(path);
      chosen.hidden = !entry;
      if (entry) {
        chosenName.textContent = 'Chosen donor: ' + entry.label;
        chosenPath.textContent = path;
      }
      if (picked !== path) { picked = path; onChoice(path); }
    }
    function highlight(path, scroll = false) {
      const entry = matches.get(path);
      matches.get(active)?.option.setAttribute('aria-selected','false');
      active = entry ? path : '';
      if (entry && !results.hidden) {
        entry.option.setAttribute('aria-selected','true');
        field.setAttribute('aria-activedescendant',entry.option.id);
        if (scroll) {
          const list = results.getBoundingClientRect(), row = entry.option.getBoundingClientRect();
          if (row.top < list.top) results.scrollTop += row.top - list.top;
          else if (row.bottom > list.bottom) results.scrollTop += row.bottom - list.bottom;
        }
      } else field.removeAttribute('aria-activedescendant');
    }
    function collapse() {
      wantsResults = false;
      direction = 0;
      results.hidden = true;
      field.setAttribute('aria-expanded','false');
      field.removeAttribute('aria-activedescendant');
      window.AtelierMotion?.unfoldStop?.(results);
    }
    function expand() {
      if (!wantsResults || !matches.size || !isCurrent() || !results.hidden) return;
      results.hidden = false;
      field.setAttribute('aria-expanded','true');
      const paths = [...matches.keys()];
      const retained = matches.has(active) ? active : matches.has(preferred) ? preferred : '';
      highlight(retained || (direction < 0 ? paths.at(-1) : direction > 0 ? paths[0] : ''), true);
      direction = 0;
      if (window.AtelierMotionPolicy?.allows(2)) {
        window.AtelierMotion?.unfold?.(results,'top',window.AtelierMotion.fastMs);
      }
    }
    function pick(path) {
      if (!matches.has(path) || loaded !== term()) return;
      preferred = path;
      showChoice(path);
      notice.textContent = 'Use donor to assign this material to the target slot.';
      collapse();
      field.focus({preventScroll:true});
    }
    async function request(force = false) {
      clearTimeout(delay); delay = 0;
      const value = term();
      if (!isCurrent()) return;
      if (value.length < 2) { notice.textContent = 'Enter at least two characters.'; return; }
      wantsResults = container.contains(document.activeElement);
      if (pending === value) return;
      if (!force && loaded === value) { expand(); return; }
      if (force) loaded = '';
      pending = value;
      const token = ++revision;
      notice.textContent = 'Finding installed materials…';
      try {
        const data = await search(value);
        if (token !== revision || !isCurrent() || value !== term()) return;
        if (!data.ok) throw Error('Materials could not be loaded.');
        matches.clear();
        for (const path of data.materials || []) {
          if (typeof path !== 'string' || !path || matches.has(path)) continue;
          const label = data.labels?.[path] || path.split('/').at(-1);
          const option = make('li'); option.id = results.id + '-option-' + matches.size;
          option.setAttribute('role','option');
          option.setAttribute('aria-selected','false');
          option.append(make('strong',label),make('span',path));
          option.addEventListener('click',() => pick(path));
          matches.set(path,{label,option});
        }
        results.replaceChildren(...Array.from(matches.values(), ({option}) => option));
        loaded = value;
        showChoice(matches.has(preferred) ? preferred : '');
        if (!matches.size) collapse();
        else if (results.hidden) expand();
        else highlight(matches.has(active) ? active : preferred, true);
        notice.textContent = matches.size
          ? (data.more ? 'Narrow the search to see more specific matches.'
            : `${matches.size} matching ${matches.size === 1 ? 'material' : 'materials'}.`)
          : 'No matching materials.';
      } catch (error) {
        if (token === revision && isCurrent()) notice.textContent = error.message;
      } finally {
        if (token === revision) pending = '';
      }
    }
    function onInput() {
      revision++; pending = ''; loaded = '';
      clearTimeout(delay); delay = 0;
      collapse();
      matches.clear();
      results.replaceChildren();
      showChoice('');
      notice.textContent = '';
      if (term().length >= 2) delay = setTimeout(request, 220);
    }
    field.addEventListener('input',event => { if (!event.isComposing) onInput(); });
    field.addEventListener('compositionend',onInput);
    // Options are not additional Tab stops. Keep DOM focus in the editable field.
    results.addEventListener('mousedown',event => event.preventDefault());
    container.addEventListener('focusout',event => {
      if (!container.contains(event.relatedTarget)) {
        clearTimeout(delay); delay = 0;
        collapse();
      }
    });
    find.addEventListener('click',() => {
      field.focus({preventScroll:true});
      void request(loaded === term() && !matches.size);
    });
    field.addEventListener('keydown',event => {
      if (event.isComposing || event.keyCode === 229) return;
      if (event.key === 'Escape' && (!results.hidden || (wantsResults && pending) || delay)) {
        event.preventDefault(); event.stopPropagation();
        clearTimeout(delay); delay = 0;
        // A pending answer can still populate the cache, but cannot reopen this list.
        collapse();
      } else if ((event.key === 'ArrowDown' || event.key === 'ArrowUp') && term().length >= 2 &&
                 !event.ctrlKey && !event.metaKey && !event.shiftKey) {
        event.preventDefault();
        direction = event.key === 'ArrowDown' ? 1 : -1;
        if (results.hidden) {
          wantsResults = true;
          if (loaded === term()) expand(); else void request();
        } else {
          const paths = [...matches.keys()];
          const index = paths.indexOf(active);
          const target = index < 0 ? (direction > 0 ? 0 : paths.length - 1)
            : Math.max(0, Math.min(paths.length - 1,index + direction));
          highlight(paths[target],true);
        }
      } else if (event.key === 'Enter') {
        event.preventDefault();
        if (!results.hidden && active) pick(active);
        else if (results.hidden) void request();
      }
    });
    return {container, collapse, announce:message => { notice.textContent = message; }};
  }

  function mount(host, info, options, { search, preview, onDirty }) {
    host.replaceChildren();
    const groups = info.imported_slots || [], slots = info.materials || [];
    host.hidden = !groups.length || !slots.length;
    if (host.hidden) return;
    const mappings = new Map(Object.entries(options.material_slot_map || {}));
    const donors = new Map(Object.entries(options.material_donors || {}));
    const before = JSON.stringify([Array.from(mappings), Array.from(donors)]);
    let donorPath = '';
    const details = make('details');
    details.open = mappings.size > 0 || donors.size > 0 || groups.some(group => !group.matched);
    details.append(make('summary','Material slots'),
      make('p','Map imported parts to the game’s slots by name. Donor materials are linked only on this mesh.'));
    const rows = make('div');
    rows.className = 'mesh-slot-rows';
    const donorSlot = make('select');
    donorSlot.setAttribute('aria-label','Target slot for donor material');
    const assign = button('Use donor'); assign.disabled = true;
    const clear = button('Keep game material');
    const applied = make('ul'); applied.className = 'mesh-slot-donors';
    const refresh = button('Preview slot changes'); refresh.disabled = true;
    const showChoices = () => {
      const previous = donorSlot.value;
      const used = new Set(groups.flatMap(row => mappings.has(row.source) ? [mappings.get(row.source)] : row.targets));
      const next = slots.filter(slot => used.has(slot));
      if (next.length !== donorSlot.length || next.some((slot,i) => donorSlot.options[i].value !== slot)) {
        donorSlot.replaceChildren(...next.map(slot => new Option(slot,slot)));
        if (used.has(previous)) donorSlot.value = previous;
      }
      for (const slot of donors.keys()) if (!used.has(slot)) donors.delete(slot);
      applied.replaceChildren(...Array.from(donors, ([slot,path]) => {
        const row = make('li',slot + ' → ' + path.split('/').at(-1)); row.title = path; return row;
      }));
      applied.hidden = !donors.size;
      assign.disabled = !donorPath || !donorSlot.value;
      clear.disabled = !donors.has(donorSlot.value);
      const dirty = JSON.stringify([Array.from(mappings), Array.from(donors)]) !== before;
      refresh.disabled = !dirty;
      onDirty(dirty,{material_slot_map:Object.fromEntries(mappings),material_donors:Object.fromEntries(donors)});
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
    assign.addEventListener('click',() => {
      const slot = donorSlot.value;
      if (!donorPath || !slot) return;
      donors.set(slot,donorPath);
      showChoices();
      chooser.announce(refresh.disabled ? `This donor is already assigned to ${slot}.`
        : `Donor selected for ${slot}. Preview slot changes to check it.`);
    });
    clear.addEventListener('click',() => {
      const slot = donorSlot.value;
      const focused = document.activeElement === clear;
      if (!donors.delete(slot)) return;
      showChoices();
      if (focused) donorSlot.focus({preventScroll:true});
      chooser.announce(`Keeping the game material on ${slot}.`);
    });
    refresh.addEventListener('click',() => preview({
      ...options, material_slot_map:Object.fromEntries(mappings), material_donors:Object.fromEntries(donors)
    }));
    const picker = make('div'); picker.className = 'mesh-slot-picker';
    const chooser = donorChooser(search,() => host.contains(details) && details.isConnected,path => {
      donorPath = path; showChoices();
    });
    details.addEventListener('toggle',() => { if (!details.open) chooser.collapse(); });
    const actions = make('div'); actions.className = 'mesh-slot-actions';
    actions.append(assign,clear);
    picker.append(labelFor('Donor goes on',donorSlot),chooser.container,actions,applied);
    details.append(rows,picker);
    if(preview)details.append(refresh);
    host.append(details);
    showChoices();
  }
  window.AtelierMeshSlotReview = Object.freeze({mount});
})();
