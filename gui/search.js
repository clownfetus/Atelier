// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Everywhere is a grouped index lookup; This folder retains the existing local filter.
(() => {
  'use strict';
  let scope='everywhere', generation=0, timer, notice, controller, callbacks={}, active=-1;
  const $=id=>document.getElementById(id);
  const resultGroups = [['heroes','Heroes'],['skins','Costumes'],['folders','Folders'],['assets','Assets']];
  let resultId = 0;
  // Stops a lookup in flight. Typing does only this, so the open panel refreshes in place instead of closing.
  function cancel() {
    generation++;
    clearTimeout(timer);
    clearTimeout(notice);
    controller?.abort();
    active=-1;
    const input=$('search-input'), row=$(input?.getAttribute('aria-activedescendant'));
    row?.classList.remove('search-active');row?.setAttribute('aria-selected','false');
    input?.removeAttribute('aria-activedescendant');
  }
  const open=panel=>!panel.hidden&&!panel.dataset.folding;
  function announce(text) {
    const status = $('search-status');
    if (status && status.textContent !== text) status.textContent = text;
  }
  // Closing: the panel folds back up under the search box (P4b.7); its logical state closes at once.
  function reset() {
    cancel();$('search-input')?.setAttribute('aria-expanded','false');
    announce('');
    const panel=$('search-results');
    panel?.removeAttribute('aria-busy');
    if(!panel||!open(panel))return;
    panel.inert=true;
    panel.dataset.folding='1';
    const gone=()=>{
      if(!panel.dataset.folding)return;
      delete panel.dataset.folding;
      panel.hidden=true;
      panel.style.removeProperty('height');
      panel.replaceChildren();
    };
    if(window.AtelierMotion?.fold)AtelierMotion.fold(panel,'top',gone,AtelierMotion.exitMs);else gone();
  }
  function reveal(panel) {
    const was=open(panel);
    delete panel.dataset.folding;
    panel.inert=false;
    panel.hidden=false;
    $('search-input').setAttribute('aria-expanded','true');
    fitResults(panel);
    if(!was)window.AtelierMotion?.unfold?.(panel,'top',AtelierMotion.fastMs);
  }
  function fitResults(panel) {
    const room = window.innerHeight - $('searchbar').getBoundingClientRect().bottom - 16;
    panel.style.setProperty('--search-results-room', `${Math.max(0, room)}px`);
  }
  function rows() {
    const panel = $('search-results');
    return open(panel) && !panel.hasAttribute('aria-busy') ? [...panel.querySelectorAll('[role=option]')] : [];
  }
  function select(index, {scroll = true} = {}) {
    const items=rows();active=(index+items.length)%items.length;
    items.forEach((row,i)=>{
      const selected=i===active;
      row.classList.toggle('search-active',selected);
      row.setAttribute('aria-selected',String(selected));
    });
    if(items[active]) {
      $('search-input').setAttribute('aria-activedescendant',items[active].id);
      if (scroll) items[active].scrollIntoView({block:'nearest'});
    }
  }
  function fallbackEmblemClass(group, item) {
    const type = String(item.file_type || item.type || '').toLowerCase();
    const raw = String(item.game_rel || item.path || item.name || '').toLowerCase();
    if (group === 'heroes' || group === 'skins') return 'char-icon';
    if (type === 'texture' || /\btextures?\b/.test(raw)) return 'texture-folder-icon';
    if (type === 'material' || /\bmaterials?\b/.test(raw)) return 'material-folder-icon';
    if (type === 'mesh' || /\bmesh(?:es)?\b/.test(raw)) return 'mesh-folder-icon';
    if (type === 'vfx' || type === 'curve' || /\bvfx\b/.test(raw)) return 'vfx-folder-icon';
    if (type === 'text' || type === 'config' || /\b(?:string|text|loc)\b/.test(raw)) return 'text-folder-icon';
    if (type === 'world' || /\bmaps?\b/.test(raw)) return 'map-folder-icon';
    if (/\bui\b/.test(raw)) return 'ui-folder-icon';
    if (/\bcharacters?\b/.test(raw)) return 'char-icon';
    if (/\bweapons?\b/.test(raw)) return 'weapon-folder-icon';
    if (/\babilities?\b/.test(raw)) return 'ability-folder-icon';
    if (/\benvironment\b/.test(raw)) return 'environment-folder-icon';
    return 'folder-icon';
  }
  function makeEmblemSvg(cls) {
    const emblems = window.AtelierFolderEmblems;
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');
    svg.classList.add('search-thumb-emblem');
    const role = emblems?.roles?.[cls] || 'neutral';
    svg.style.color = `var(--studio-emblem-${role})`;
    svg.innerHTML = emblems?.markup?.(cls, 18) || '<rect x="4" y="6" width="16" height="12" rx="2"/>';
    return svg;
  }
  function makeSearchThumb(group, item) {
    const slot = document.createElement('span');
    slot.className = 'search-thumb';
    slot.setAttribute('aria-hidden', 'true');
    const fallback = () => {
      if (slot.querySelector('.search-thumb-emblem')) return;
      slot.replaceChildren(makeEmblemSvg(fallbackEmblemClass(group, item)));
    };
    const art = window.AtelierCatalogueArt?.identityChip(item);
    if (art) {
      art.classList.add('search-thumb-art');
      const prevOnError = art.onerror;
      art.onerror = () => {
        prevOnError?.();
        if (!art.isConnected) fallback();
      };
      slot.append(art);
    } else {
      fallback();
    }
    return slot;
  }
  function lookup(delay = 0) {
    const input = $('search-input'), q = input.value.trim(), panel = $('search-results');
    if (scope !== 'everywhere' || !q) { reset(); return; }
    // Unlink the *old* targets during input, not after debounce. Keep the old
    // footprint, but never an actionable row or a live description for stale data.
    const height = panel.hidden ? 0 : panel.offsetHeight;
    cancel();
    if ($('search-status')?.textContent !== 'Searching…') announce('');
    const gen = generation, project = window.atelierProject();
    const current = () => gen === generation && scope === 'everywhere' &&
      project === window.atelierProject() && q === input.value.trim();
    panel.setAttribute('aria-busy', 'true');
    const waiting = () => {
      panel.textContent = 'Searching…';
      reveal(panel);
    };
    if (height) {
      panel.style.height = height + 'px';
      waiting();
    }
    // A fast reply opens once with its results. Never play a provisional
    // loading animation or announce every keystroke to a screen reader.
    const start = () => {
      if (!current()) return;
      notice = setTimeout(() => {
        if (!current()) return;
        if (!open(panel)) waiting();
        announce('Searching…');
      }, 80);
      requestResults({gen, q, project, current});
    };
    if (delay) timer = setTimeout(start, delay);
    else start();
  }

  function placeChildren(host, children) {
    let cursor = host.firstElementChild;
    for (const child of children) {
      if (cursor !== child) host.insertBefore(child, cursor);
      cursor = child.nextElementSibling;
    }
    while (cursor) {
      const next = cursor.nextElementSibling;
      cursor.remove();
      cursor = next;
    }
    for (const node of [...host.childNodes]) if (node.nodeType !== Node.ELEMENT_NODE) node.remove();
  }
  function renderResults(panel, data, current, refresh) {
    const input = $('search-input');
    const focused = $(input.getAttribute('aria-activedescendant'));
    const offset = panel.scrollTop;
    const focusedTop = focused && focused.getBoundingClientRect().top;
    const sections = [];
    active = -1;
    input.removeAttribute('aria-activedescendant');
    for (const [group,label] of resultGroups) {
      if (!data[group]?.length) continue;
      let section = panel.querySelector(`[data-search-group="${group}"]`);
      if (!section) {
        section = document.createElement('div');
        section.dataset.searchGroup = group;
        section.setAttribute('role','group');
        section.setAttribute('aria-label',label);
      }
      const heading = section.querySelector('.search-group') || document.createElement('p');
      heading.className = 'search-group';
      const total = label + ' · ' + data.totals[group];
      if (heading.textContent !== total) heading.textContent = total;
      const known = new Map();
      for (const row of section.querySelectorAll('[role=option]')) {
        // The tooltip controller can remove the native title. Identity is
        // the mounted path, never a mutable tooltip or display label.
        if (!known.has(row._searchPath)) known.set(row._searchPath, []);
        known.get(row._searchPath).push(row);
      }
      const edited = group === 'assets' ? callbacks.editedPaths?.() : null;
      const children = [heading];
      let needsIcons = false;
      for (const item of data[group]) {
        const raw = item.game_rel || item.path || '';
        const friendly = window.AtelierCatalogueArt?.pathLabel(raw) || raw;
        const row = (raw && known.get(raw)?.shift()) || document.createElement('button');
        if (!row.id) {
          row.type = 'button';
          row.className = 'search-result';
          row.setAttribute('role','option');
          row.tabIndex = -1;
          row.id = 'search-result-' + (++resultId);
          row.title = raw;
          row._searchPath = raw;
          row.setAttribute('aria-selected','false');
          row.append(makeSearchThumb(group,item));
        }
        // Label enrichment can add a name or a badge without recreating the
        // actual option or its already loaded image.
        const imported = !!(item.imported || edited?.has(raw));
        const signature = JSON.stringify([item.name,item.display_name,friendly,item.identity_label,
          item.asset_kind_label,item.file_type,item.type,imported]);
        if (row._searchLabel !== signature) {
          const copy=document.createElement('div');copy.className='search-copy';
          const name=document.createElement('strong'), fullName=item.display_name || item.name;
          const isFilename=group==='assets' && fullName===item.name;
          if(isFilename && window.AtelierFileLabel) window.AtelierFileLabel(name, fullName);
          else name.textContent=fullName;
          const path=document.createElement('span');path.className='search-path';
          const detail=friendly===raw&&item.identity_label ? item.identity_label+' · '+raw : friendly;
          path.textContent=[item.asset_kind_label, detail].filter(Boolean).join(' · ');
          copy.append(name);
          if (group === 'assets' && callbacks.caption) {
            const {meta, description} = callbacks.caption(item.file_type || item.type, imported);
            copy.classList.add('search-asset-copy');
            copy.append(meta);
            row.setAttribute('aria-description', description);
          }
          copy.append(path);
          // Catalogue labels can mask which mounted path an option will open. Reveal
          // the exact identity in the existing active row; if a label wasn't
          // substituted the secondary line already shows the unmodified path.
          if(group==='assets'&&raw&&friendly!==raw) {
            const exact=document.createElement('code');exact.className='search-exact-path';exact.textContent=raw;
            copy.append(exact);
          }
          if(group==='assets') row.setAttribute('aria-label',[fullName, path.textContent, copy.querySelector('.search-exact-path')?.textContent].filter(Boolean).join(' '));

          row.querySelector('.search-copy')?.remove();
          row.append(copy);
          row._searchLabel = signature;
          needsIcons ||= group === 'assets';
        }
        row.onclick = () => {
          if (!current() || !open(panel) || panel.hasAttribute('aria-busy') || !panel.contains(row)) return;
          reset(); input.blur(); callbacks.open?.(group,item);
        };
        children.push(row);
      }
      placeChildren(section, children);
      sections.push(section);
      if (needsIcons) window.lucide?.createIcons({nodes:[section]});
    }
    placeChildren(panel, sections);
    panel.style.removeProperty('height');
    panel.removeAttribute('aria-busy');
    reveal(panel);
    const options = rows();
    const selected = options.indexOf(focused);
    panel.scrollTop = refresh ? offset : 0;
    if (selected >= 0) {
      // Keep the exact active asset at the same place as labels arrive. A
      // vanished result is cleared, never replaced with a similarly named row.
      select(selected, {scroll:false});
      panel.scrollTop += focused.getBoundingClientRect().top - focusedTop;
    }
    return options.length;
  }

  async function requestResults(intent, refresh = false) {
    const {gen, q, project, current} = intent;
    if (!current()) return;
    const panel = $('search-results');
    controller = new AbortController();
    try {
      const response=await window.atelierFetch('/api/search?q='+encodeURIComponent(q)+'&limit=50',{signal:controller.signal});
      if(!response.ok)throw Error('Search could not be loaded. Try again.');
      const data=await response.json();
      if (!current()) return;
      clearTimeout(notice);
      if (data.building) {
        panel.textContent = 'The game index is still loading.';
        reveal(panel);
        announce(panel.textContent);
        timer = setTimeout(() => requestResults(intent), 300);
        return;
      }
      if(data.labels_building) {
        timer=setTimeout(()=>requestResults(intent, true),1200);
        if(refresh) return;
      }
      const count = renderResults(panel, data, current, refresh);
      if(!panel.childNodes.length&&data.labels_building)panel.textContent='Looking up asset names…';
      if(!panel.childNodes.length){const text=document.createElement('p');text.textContent='No results';panel.append(text);const bubbles=document.createElement('span');bubbles.className='search-no-results';bubbles.setAttribute('aria-hidden','true');bubbles.textContent='● ● ●';panel.append(bubbles);}
      if (!count) fitResults(panel);
      announce(count ? `${count} ${count === 1 ? 'result' : 'results'} shown for ${q}.`
        : data.labels_building ? 'Looking up asset names.' : `No results for ${q}.`);
    } catch(error) {
      if (current() && error.name !== 'AbortError' && !(refresh && rows().length)) {
        clearTimeout(notice);
        active = -1;
        $('search-input')?.removeAttribute('aria-activedescendant');
        panel.style.removeProperty('height');
        panel.removeAttribute('aria-busy');
        const retry = document.createElement('button');
        retry.type = 'button';
        retry.className = 'search-result';
        retry.id = 'search-retry';
        retry.setAttribute('role', 'option');
        retry.setAttribute('aria-selected', 'false');
        retry.tabIndex = -1;
        retry.textContent = 'Search could not load. Press Enter or click to try again.';
        retry.addEventListener('click', () => {
          if (!current()) return;
          $('search-input').focus();
          lookup();
        });
        panel.replaceChildren(retry);
        reveal(panel);
        announce(retry.textContent);
      }
    }
  }
  // Each scope has its own draft. Route history stores text, never live option nodes,
  // pending lookups or an active descendant belonging to an older result set.
  let queries = {folder:'', everywhere:''};
  function snapshot() {
    return {scope, ...queries, [scope]:$('search-input').value};
  }
  function describeScope() {
    const input = $('search-input'), chip = $('search-scope'), local = scope === 'folder';
    chip.textContent = local ? 'This folder' : 'Everywhere';
    chip.setAttribute('aria-label', 'Search scope: ' + chip.textContent);
    input.setAttribute('aria-label', local ? 'Search this folder by name, path or ID' :
      'Search everywhere for heroes, costumes, assets or IDs');
    input.setAttribute('aria-controls', local ? 'grid-area' : 'search-results');
    input.setAttribute('aria-autocomplete', local ? 'none' : 'list');
    input.placeholder = matchMedia('(min-width: 1101px)').matches
      ? (local ? 'Search names, paths or IDs' : 'Search heroes, costumes, assets or IDs')
      : (local ? 'Search this folder' : 'Search assets or IDs');
  }
  function restore(state = {}) {
    reset();
    scope = state.scope === 'folder' ? 'folder' : 'everywhere';
    queries = {folder:state.folder || '', everywhere:state.everywhere || ''};
    $('search-input').value = queries[scope];
    describeScope();
  }
  function init(options) {
    callbacks=options;const input=$('search-input'),chip=$('search-scope');
    matchMedia('(min-width: 1101px)').addEventListener('change', describeScope);
    describeScope();
    chip.addEventListener('click', () => {
      restore({...snapshot(), scope:scope === 'everywhere' ? 'folder' : 'everywhere'});
      callbacks.changed?.();
      if (scope === 'everywhere' && input.value.trim()) lookup();
      input.focus();
    });
    input.setAttribute('role','combobox');input.setAttribute('aria-expanded','false');
    input.addEventListener('input',()=>lookup(150));
    $('search-results').addEventListener('pointerdown', event => {
      if (event.currentTarget.hasAttribute('aria-busy')) event.preventDefault();
    });
    input.addEventListener('keydown',event=>{
      const panel=$('search-results'), pending=panel.hasAttribute('aria-busy');
      if(scope!=='everywhere' || event.isComposing)return;
      // Escape and blur dismiss results, but preserve the user's search.
      if (!pending && input.value.trim() && !event.ctrlKey && !event.metaKey && !event.altKey &&
          ((!open(panel) && ['ArrowDown','Enter'].includes(event.key)) ||
            (event.key === 'Enter' && panel.querySelector('#search-retry')))) {
        event.preventDefault();
        event.stopPropagation();
        lookup();
        return;
      }
      if(!pending&&!open(panel))return;
      if(event.key==='Escape'){event.preventDefault();event.stopImmediatePropagation();reset();input.focus();}
      else if(pending && ['ArrowDown','ArrowUp','Enter'].includes(event.key)) event.preventDefault();
      else if(['ArrowDown','ArrowUp'].includes(event.key)&&rows().length){event.preventDefault();select(active<0?(event.key==='ArrowDown'?0:rows().length-1):active+(event.key==='ArrowDown'?1:-1));}
      else if(event.key==='Enter'&&active>=0){event.preventDefault();rows()[active]?.click();}
    });
    const bar=$('searchbar');
    const header=bar.parentElement, location=header.querySelector('.library-location');
    const topbar=$('topbar'), actions=topbar.querySelector('.launch-split');
    const compact=matchMedia('(max-width: 760px)');
    let repositioning = false;
    const placeSearch = () => {
      const target = compact.matches ? topbar : header, before = compact.matches ? actions : location;
      if (bar.parentElement === target) return;
      const focused = bar.contains(document.activeElement) ? document.activeElement : null;
      const selection = focused === input ? [input.selectionStart,input.selectionEnd,input.selectionDirection] : null;
      repositioning = true;
      try {
        // A DOM move can blur a focused child. This is the same search, not
        // dismissal or a new lookup, so retain its draft and result nodes.
        target.insertBefore(bar,before);
        focused?.focus({preventScroll:true});
        if (selection) input.setSelectionRange(...selection);
      } finally {
        repositioning = false;
      }
      const panel = $('search-results');
      if (open(panel)) fitResults(panel);
    };
    compact.addEventListener('change',placeSearch);
    placeSearch();
    bar.addEventListener('focusout',event=>{if(!repositioning&&!bar.contains(event.relatedTarget))reset();});
    document.addEventListener('pointerdown',event=>{if(!event.target.closest('#searchbar'))reset();});
    window.addEventListener('resize', () => { const panel = $('search-results'); if (open(panel)) fitResults(panel); });
    window.addEventListener('pagehide',reset);
  }
  window.AtelierSearch=Object.freeze({init,reset,snapshot,restore,scope:()=>scope,query:()=>scope==='folder'?$('search-input').value.trim():''});
})();
