// Everywhere is a grouped index lookup; This folder retains the existing local filter.
(() => {
  'use strict';
  let scope='everywhere', generation=0, timer, controller, callbacks={}, active=-1;
  const $=id=>document.getElementById(id);
  // Stops a lookup in flight. Typing does only this, so the open panel refreshes in place instead of closing.
  function cancel() {
    generation++;clearTimeout(timer);controller?.abort();active=-1;
    const input=$('search-input'), row=$(input?.getAttribute('aria-activedescendant'));
    row?.classList.remove('search-active');row?.setAttribute('aria-selected','false');
    input?.removeAttribute('aria-activedescendant');
  }
  const open=panel=>!panel.hidden&&!panel.dataset.folding;
  // Closing: the panel folds back up under the search box (P4b.7); its logical state closes at once.
  function reset() {
    cancel();$('search-input')?.setAttribute('aria-expanded','false');
    const panel=$('search-results');if(!panel||!open(panel))return;
    panel.inert=true;
    panel.dataset.folding='1';
    const gone=()=>{if(!panel.dataset.folding)return;delete panel.dataset.folding;panel.hidden=true;};
    if(window.AtelierMotion?.fold)AtelierMotion.fold(panel,'top',gone);else gone();
  }
  function reveal(panel) {
    const was=open(panel);
    if(panel.dataset.folding){window.AtelierMotion?.unfoldStop?.(panel);delete panel.dataset.folding;}
    panel.inert=false;
    panel.hidden=false;
    fitResults(panel);
    if(!was)window.AtelierMotion?.unfold?.(panel,'top');
  }
  function fitResults(panel) {
    const room = window.innerHeight - $('searchbar').getBoundingClientRect().bottom - 16;
    panel.style.setProperty('--search-results-room', `${Math.max(0, room)}px`);
  }
  function rows() {return [...$('search-results').querySelectorAll('[role=option]')];}
  function select(index) {
    const items=rows();active=(index+items.length)%items.length;
    items.forEach((row,i)=>{
      const selected=i===active;
      row.classList.toggle('search-active',selected);
      row.setAttribute('aria-selected',String(selected));
    });
    if(items[active]){$('search-input').setAttribute('aria-activedescendant',items[active].id);items[active].scrollIntoView({block:'nearest'});}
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
  async function lookup(refresh = false) {
    const q=$('search-input').value.trim();if(!refresh)cancel();if(scope!=='everywhere'||!q){reset();return;}
    const gen=generation, project=window.atelierProject();controller=new AbortController();
    const panel=$('search-results');
    if(!refresh) {
      panel.replaceChildren();reveal(panel);panel.textContent='Searching…';
      panel.setAttribute('aria-busy','true');$('search-input').setAttribute('aria-expanded','true');
    }
    try {
      const response=await window.atelierFetch('/api/search?q='+encodeURIComponent(q)+'&limit=50',{signal:controller.signal});
      if(!response.ok)throw Error('Search could not be loaded. Try again.');
      const data=await response.json();if(gen!==generation||project!==window.atelierProject())return;
      if(data.labels_building) {
        timer=setTimeout(()=>lookup(true),1200);
        if(refresh) return;
      }
      panel.replaceChildren();active=-1;$('search-input').removeAttribute('aria-activedescendant');
      if(data.building){panel.textContent='The game index is still loading…';timer=setTimeout(lookup,300);return;}
      for(const [group,label] of [['heroes','Heroes'],['skins','Costumes'],['folders','Folders'],['assets','Assets']]) {
        if(!data[group]?.length)continue;
        const section=document.createElement('div');section.setAttribute('role','group');section.setAttribute('aria-label',label);
        const heading=document.createElement('p');heading.className='search-group';heading.textContent=label+' · '+data.totals[group];section.append(heading);
        const edited = group === 'assets' ? callbacks.editedPaths?.() : null;
        for(const item of data[group]) {
          const row=document.createElement('button');row.type='button';row.className='search-result';row.setAttribute('role','option');row.tabIndex=-1;row.id='search-result-'+gen+'-'+group+'-'+section.children.length;
          row.setAttribute('aria-selected','false');
          const thumb=makeSearchThumb(group,item);
          const copy=document.createElement('div');copy.className='search-copy';
          const name=document.createElement('strong'), fullName=item.display_name || item.name;
          const isFilename=group==='assets' && fullName===item.name;
          if(isFilename && window.AtelierFileLabel) window.AtelierFileLabel(name, fullName);
          else name.textContent=fullName;
          const raw=item.game_rel||item.path;row.title=raw;
          const friendly=window.AtelierCatalogueArt?.pathLabel(raw)||raw;
          const path=document.createElement('span');path.className='search-path';
          const detail=friendly===raw&&item.identity_label ? item.identity_label+' · '+raw : friendly;
          path.textContent=[item.asset_kind_label, detail].filter(Boolean).join(' · ');
          copy.append(name);
          if (group === 'assets' && callbacks.caption) {
            const imported = item.imported || edited?.has(raw);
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
          row.append(thumb,copy);
          row.addEventListener('click',()=>{
            if(gen!==generation || !open(panel) || !panel.contains(row) || project!==window.atelierProject())return;
            reset(); $('search-input').blur(); callbacks.open?.(group,item);
          });
          section.append(row);
        }
        panel.append(section);
        if (group === 'assets') window.lucide?.createIcons({nodes:[section]});
      }
      if(!panel.childNodes.length&&data.labels_building)panel.textContent='Looking up asset names…';
      if(!panel.childNodes.length){const text=document.createElement('p');text.textContent='No results';panel.append(text);const bubbles=document.createElement('span');bubbles.className='search-no-results';bubbles.setAttribute('aria-hidden','true');bubbles.textContent='● ● ●';panel.append(bubbles);}
    } catch(error) {
      if (gen === generation && error.name !== 'AbortError' && !(refresh && rows().length)) {
        active = -1;
        $('search-input')?.removeAttribute('aria-activedescendant');
        panel.textContent = error.message;
      }
    }
    finally {if(gen===generation)panel.removeAttribute('aria-busy');}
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
      ? (local ? 'Search names, paths or IDs' : 'Search heroes, costumes, assets or IDs') : 'Search…';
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
    input.addEventListener('input',()=>{cancel();if(scope==='everywhere'&&input.value.trim())timer=setTimeout(lookup,150);else reset();});
    input.addEventListener('keydown',event=>{
      if(scope!=='everywhere'||!open($('search-results')))return;
      if(event.key==='Escape'){event.preventDefault();event.stopImmediatePropagation();reset();input.focus();}
      else if(['ArrowDown','ArrowUp'].includes(event.key)&&rows().length){event.preventDefault();select(active<0?(event.key==='ArrowDown'?0:rows().length-1):active+(event.key==='ArrowDown'?1:-1));}
      else if(event.key==='Enter'&&active>=0){event.preventDefault();rows()[active]?.click();}
    });
    const bar=$('searchbar');
    const header=bar.parentElement, location=header.querySelector('.library-location');
    const topbar=$('topbar'), actions=topbar.querySelector('.launch-split');
    const compact=matchMedia('(max-width: 760px)');
    const placeSearch=()=>{
      const focused=bar.contains(document.activeElement)?document.activeElement:null;
      if(compact.matches)topbar.insertBefore(bar,actions);
      else header.insertBefore(bar,location);
      focused?.focus({preventScroll:true});
    };
    compact.addEventListener('change',placeSearch);
    placeSearch();
    bar.addEventListener('focusout',event=>{if(!bar.contains(event.relatedTarget))reset();});
    document.addEventListener('pointerdown',event=>{if(!event.target.closest('#searchbar'))reset();});
    window.addEventListener('resize', () => { const panel = $('search-results'); if (open(panel)) fitResults(panel); });
    window.addEventListener('pagehide',reset);
  }
  window.AtelierSearch=Object.freeze({init,reset,snapshot,restore,scope:()=>scope,query:()=>scope==='folder'?$('search-input').value.trim():''});
})();
