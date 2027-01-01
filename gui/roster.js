// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Metadata-only catalogue view; opening it never imports assets or refreshes artwork.
(() => {
  'use strict';
  let data = null, pending = null, navigate, requested = false, selected = '';
  let carouselCleanups = [];
  let inventoryTimer, rebuildQueued = false;
  let edits=[],project='',filter='all',options={},signature='',recent=[];
  const storageKey=()=> 'atelier.roster.'+project+'.v1';
  const read=()=>{try{return JSON.parse(localStorage.getItem(storageKey()))||{};}catch(_){return {};}};
  const write=value=>{try{localStorage.setItem(storageKey(),JSON.stringify(value));}catch(_){}};
  // A bookmark is an address, never an editor snapshot. Whitelist the exact
  // binding fields checked by Studio and re-resolve saved edits from the live tray.
  const continueKey = name => 'atelier.continue.' + name + '.v1';
  const validPath = path => typeof path === 'string' && path.length <= 1024 &&
    !/[\\:\x00-\x1f]/.test(path) && path.split('/').every(part => part && part !== '.' && part !== '..');
  function sectionAddress(source) {
    if (!source || typeof source.skin_id !== 'string' || !/^\d{7}$/.test(source.skin_id) ||
        !validPath(source.mesh_game_rel) || !validPath(source.game_rel) ||
        typeof source.material_set !== 'string' || !/^[\w-]{0,80}$/.test(source.material_set) ||
        !(source.form === null || (typeof source.form === 'string' && /^\d+$/.test(source.form))) ||
        ![source.slot_index,source.group_index,source.object_index,source.start,source.end]
          .every(n => Number.isSafeInteger(n) && n >= 0) || source.end <= source.start ||
        ![source.slot_name,source.object_name].every(name => typeof name === 'string' && name.length <= 512)) return null;
    const {project,skin_id,material_set,form,mesh_game_rel,game_rel,slot_index,slot_name,
      group_index,object_index,object_name,start,end} = source;
    return {project,skin_id,material_set,form,mesh_game_rel,game_rel,slot_index,slot_name,
      group_index,object_index,object_name,start,end};
  }
  function bookmark(name) {
    try {
      const saved = JSON.parse(localStorage.getItem(continueKey(name)));
      if (!name || saved?.project !== name) return null;
      if (saved.section) {
        const section = sectionAddress(saved.section);
        return section?.project === name ? {project:name, section} : null;
      }
      if (validPath(saved.game_rel) && typeof saved.file_type === 'string')
        return {project:name, game_rel:saved.game_rel, file_type:saved.file_type};
    } catch (_) {}
    return null;
  }
  function storeBookmark(value) {
    try {
      const address = JSON.stringify(value), key = continueKey(value.project);
      if (localStorage.getItem(key) === address) return;
      localStorage.setItem(key, address);
    } catch (_) { return; }
    if (requested && project === value.project) renderContinue();
  }
  function moveBookmark(name, destination) {
    if (!name || name === destination) return;
    try {
      const value = bookmark(name);
      if (value && destination) {
        value.project = destination;
        if (value.section) value.section.project = destination;
        localStorage.setItem(continueKey(destination), JSON.stringify(value));
      }
      localStorage.removeItem(continueKey(name));
    } catch (_) {}
  }
  document.addEventListener('atelier:studio-selection', ({detail}) => {
    if (!detail?.project || detail.project !== window.atelierProject?.()) return;
    const section = sectionAddress(detail);
    if (section) storeBookmark({project:detail.project, section});
  });
  function rememberEditor(gameRel,kind,inProject=project) {
    try {const key='atelier.editors.'+inProject+'.v1',saved=JSON.parse(localStorage.getItem(key)||'{}');saved[gameRel]=kind;localStorage.setItem(key,JSON.stringify(saved));}catch(_){}
    // Studio saves can include multiple materials. Their write order does not
    // identify the part the person picked.
    if (kind === 'studio' || !inProject || inProject !== window.atelierProject?.() || !validPath(gameRel)) return;
    const item = edits.find(entry => entry.game_rel === gameRel && entry.file_type === kind);
    if (item && project === inProject) storeBookmark({project, game_rel:gameRel, file_type:kind});
  }
  function editorFor(item) {
    try {
      const kind = JSON.parse(localStorage.getItem('atelier.editors.'+project+'.v1')||'{}')[item.game_rel];
      if (kind === 'studio' && item.skin_id) return kind;
    } catch (_) {}
    return item.file_type;
  }
  function continueTarget() {
    if (!project || project !== window.atelierProject?.()) return null;
    const saved = bookmark(project);
    if (saved?.section) {
      const section = saved.section;
      const {skin_id,game_rel} = section;
      const costume = 'Characters/' + skin_id.slice(0,4) + '/' + skin_id;
      const identity = describe(costume);
      const edit = edits.find(item => item.game_rel === game_rel && item.file_type === 'material');
      return {section, costume, item:{
        ...edit, game_rel, skin_id, file_type:'material',
        name:edit?.name || section.slot_name || game_rel.split('/').at(-1),
        char_name:identity?.hero?.name || skin_id.slice(0,4), skin_name:identity?.skin?.name || skin_id,
      }};
    }
    if (!edits.length) return null;
    if (saved) {
      const matches = edits.filter(item => item.game_rel === saved.game_rel && item.file_type === saved.file_type);
      if (matches.length === 1) return {item:matches[0]};
      // Never silently replace an expired address with a newer, unrelated edit.
      return {missing:true, item:saved};
    }
    const modified = item => Number(item.modified || item.mtime || 0);
    return {item:edits.reduce((a,b) => modified(a) >= modified(b) ? a : b)};
  }
  function sessionInfo(target) {
    if (!target) return null;
    const {item,section,missing} = target;
    const key = JSON.stringify([project, item.game_rel, item.file_type, section, !!missing]);
    return {project, key, game_rel:item.game_rel, skin_id:item.skin_id || '',
      label:item.name || item.game_rel.split('/').at(-1)};
  }
  function currentSession() { return sessionInfo(continueTarget()); }
  function continueSession(snapshot, opener = document.activeElement) {
    const target = continueTarget();
    if (!target || snapshot?.project !== project || snapshot.key !== sessionInfo(target).key ||
        document.body.dataset.page !== 'library' || document.querySelector('.overlay.active, dialog[open]')) return false;
    const {item,section,costume,missing} = target;
    if (missing) return navigate?.(item.game_rel.split('/').slice(0,-1).join('/'));
    if (section) return options.openSkin?.({path:costume, name:item.skin_name}, opener, section);
    return options.continue?.(item, editorFor(item));
  }
  const colourCache = new Map();
  const hoverPaletteCache = new Map();
  const logoCache = new Map();
  function probeHeroLogo(cid) {
    if (!/^\d{4}$/.test(cid || '')) return Promise.resolve(null);
    if (!logoCache.has(cid)) {
      const url = '/api/catalogue/hero/' + encodeURIComponent(cid) + '/logo';
      logoCache.set(cid, new Promise(resolve => {
        const probe = new Image();
        probe.decoding = 'async';
        probe.onload = () => resolve(probe.naturalWidth ? url : null);
        probe.onerror = () => resolve(null);
        probe.src = url;
      }));
    }
    return logoCache.get(cid);
  }
  let hoverCardEl = null, hoverCardTimer = 0, hoverCardAnchor = null, hoverCardToken = 0;
  const host = () => document.getElementById('hero-roster');

  function ensureHoverCard() {
    if (hoverCardEl?.isConnected) return hoverCardEl;
    const card = document.createElement('div');
    card.id = 'roster-hover-card';
    card.className = 'roster-hover-card';
    card.setAttribute('aria-hidden', 'true');
    card.hidden = true;
    card.innerHTML = `
      <div class="roster-hover-art">
        <img class="roster-hover-banner" alt="" decoding="async" hidden>
        <span class="roster-hover-emblem" hidden></span>
      </div>
      <div class="roster-hover-body">
        <div class="roster-hover-titles">
          <strong class="roster-hover-title"></strong>
          <span class="roster-hover-sub"></span>
        </div>
        <div class="roster-hover-swatches" hidden></div>
      </div>`;
    document.body.append(card);
    hoverCardEl = card;
    return card;
  }

  function positionHoverCard(card, anchor) {
    if (!card || !anchor?.isConnected) return;
    const rect = anchor.getBoundingClientRect();
    if (!rect.width && !rect.height) { hideHoverCard(); return; }
    const pad = 12, gap = 10;
    const cardW = card.offsetWidth || 268;
    const cardH = card.offsetHeight || 160;
    let left = rect.left + rect.width / 2 - cardW / 2;
    left = Math.max(pad, Math.min(window.innerWidth - cardW - pad, left));
    let top = rect.top - cardH - gap;
    if (top < pad) top = rect.bottom + gap;
    top = Math.max(pad, Math.min(window.innerHeight - cardH - pad, top));
    card.style.transform = 'translate3d(' + Math.round(left) + 'px, ' + Math.round(top) + 'px, 0)';
  }

  function hideHoverCard() {
    clearTimeout(hoverCardTimer);
    hoverCardTimer = 0;
    hoverCardAnchor = null;
    hoverCardToken++;
    if (hoverCardEl) hoverCardEl.hidden = true;
  }

  function renderHoverSwatches(hostEl, colours) {
    hostEl.replaceChildren();
    if (!colours?.length) { hostEl.hidden = true; return; }
    for (const hex of colours.slice(0, 4)) {
      const dot = document.createElement('span');
      dot.className = 'roster-hover-swatch';
      dot.style.background = hex;
      hostEl.append(dot);
    }
    hostEl.hidden = false;
  }

  function showHoverCard(anchor, info) {
    if (!anchor?.isConnected || !info) return;
    const card = ensureHoverCard();
    const token = ++hoverCardToken;
    hoverCardAnchor = anchor;
    const titleEl = card.querySelector('.roster-hover-title');
    const subEl = card.querySelector('.roster-hover-sub');
    const bannerEl = card.querySelector('.roster-hover-banner');
    const emblemEl = card.querySelector('.roster-hover-emblem');
    const swatchesEl = card.querySelector('.roster-hover-swatches');
    const artWrap = card.querySelector('.roster-hover-art');

    titleEl.textContent = info.title || '';
    subEl.textContent = info.subtitle || '';
    subEl.hidden = !info.subtitle;
    bannerEl.hidden = true;
    bannerEl.removeAttribute('src');
    artWrap.classList.remove('has-art');
    artWrap.style.removeProperty('--hover-accent');
    emblemEl.hidden = true;
    emblemEl.style.removeProperty('--hover-emblem');
    renderHoverSwatches(swatchesEl, []);

    const enc = encodeURIComponent;
    const cid = info.charId || '';
    const sid = info.skinId || '';
    const bannerSources = [
      sid && window.AtelierCatalogueArt?.bannerUrl('/api/catalogue/banner/' + enc(sid)),
      cid && window.AtelierCatalogueArt?.bannerUrl('/api/catalogue/banner/' + enc(cid)),
      cid && '/api/catalogue/hero/' + enc(cid) + '/story',
      sid && (info.thumbnail || '/api/catalogue/thumbnail/' + enc(sid)),
      sid && (info.icon || '/api/catalogue/icon/' + enc(sid)),
      cid && (info.avatar || '/api/catalogue/hero/' + enc(cid) + '/avatar'),
    ].filter(Boolean);
    const uniqueBanner = [...new Set(bannerSources)];

    const nextBanner = () => {
      if (token !== hoverCardToken) return;
      if (!uniqueBanner.length) { bannerEl.hidden = true; return; }
      bannerEl.src = uniqueBanner.shift();
    };
    bannerEl.onload = () => {
      if (token !== hoverCardToken || !bannerEl.naturalWidth) return;
      bannerEl.hidden = false;
      artWrap.classList.add('has-art');
      const src = bannerEl.getAttribute('src') || '';
      let cached = hoverPaletteCache.get(src);
      if (!cached) {
        const colours = window.AtelierPolish?.samplePalette?.(bannerEl) || [];
        const accent = window.AtelierPolish?.accent?.(bannerEl) || colours[0] || '';
        cached = { colours: colours.slice(0, 4), accent };
        hoverPaletteCache.set(src, cached);
      }
      if (cached.accent) artWrap.style.setProperty('--hover-accent', cached.accent);
      renderHoverSwatches(swatchesEl, cached.colours);
      positionHoverCard(card, anchor);
    };
    bannerEl.onerror = nextBanner;
    nextBanner();

    if (/^\d{4}$/.test(cid)) {
      probeHeroLogo(cid).then(logoUrl => {
        if (!logoUrl || token !== hoverCardToken) return;
        emblemEl.style.setProperty('--hover-emblem', `url("${logoUrl}")`);
        emblemEl.hidden = false;
      });
    }

    card.hidden = false;
    positionHoverCard(card, anchor);
    if (!card.hidden && window.AtelierMotionPolicy?.mode() === 'full') window.AtelierMotion?.unfold?.(card, 'top', 200);
  }

  function attachHoverCard(el, getInfo) {
    if (!el) return;
    // The text and description survive a missing image and are available on touch.
    // Do not give the delegated title tooltip a second claim on the same tile.
    const info = typeof getInfo === 'function' ? getInfo() : getInfo;
    if (info?.subtitle) el.setAttribute('aria-description', info.subtitle);
    const schedule = (delay) => {
      hideHoverCard();
      hoverCardTimer = setTimeout(() => {
        if (!el.isConnected) return;
        showHoverCard(el, info);
      }, delay);
    };
    el.addEventListener('pointerenter', event => {
      if (event.pointerType === 'touch') return;
      schedule(180);
    });
    el.addEventListener('pointerleave', () => {
      if (hoverCardAnchor === el) hideHoverCard();
      else clearTimeout(hoverCardTimer);
    });
    el.addEventListener('pointerdown', hideHoverCard);
    el.addEventListener('focus', () => {
      if (el.matches(':focus-visible')) schedule(120);
    });
    el.addEventListener('blur', () => {
      if (hoverCardAnchor === el) hideHoverCard();
      else clearTimeout(hoverCardTimer);
    });
  }

  window.addEventListener('scroll', hideHoverCard, { capture: true, passive: true });
  window.addEventListener('keydown', event => {
    if (event.key !== 'Escape') return;
    const visible = hoverCardAnchor?.isConnected && !hoverCardEl?.hidden;
    hideHoverCard();
    if (visible) {
      event.preventDefault();
      event.stopPropagation();
    }
  }, true);
  window.addEventListener('blur', hideHoverCard);
  window.addEventListener('pagehide', hideHoverCard);
  const homeHeroesKey='atelier.homeHeroesOpen';
  const openByDefault=()=>{try{return localStorage.getItem(homeHeroesKey)==='1';}catch(_){return false;}};
  let heroesOpen = openByDefault();
  let heroesRendered = false;
  function expandHeroes(open) {
    heroesOpen = open;
    const root = host(), content = root?.querySelector('.roster-content'), toggle = root?.querySelector('.roster-toggle');
    root?.classList.toggle('roster-collapsed', !open);
    if (content) content.hidden = !open;
    toggle?.setAttribute('aria-expanded', String(open));
    if (open && !heroesRendered && requested && data) {
      const restoreFocus = document.activeElement === toggle;
      render();
      if (restoreFocus) root.querySelector('.roster-toggle')?.focus({preventScroll: true});
    }
  }
  function rememberHeroes(open) {
    try{localStorage.setItem(homeHeroesKey,open?'1':'0');}catch(_){}
    const control=document.getElementById('settings-home-heroes');
    if(control)control.checked=open;
    expandHeroes(open);
  }
  document.addEventListener('DOMContentLoaded',()=>{
    const control=document.getElementById('settings-home-heroes');if(!control)return;
    control.checked=openByDefault();
    control.addEventListener('change',()=>rememberHeroes(control.checked));
  });
  window.addEventListener('storage',event=>{
    if(event.key!==homeHeroesKey&&event.key!==null)return;
    const open=openByDefault(),control=document.getElementById('settings-home-heroes');
    if(control)control.checked=open;expandHeroes(open);
  });
  // Scrolling the Home categories yourself folds the portrait wall into one strip of avatars so the
  // categories get the room; the app's own scrolling never does. An upward scroll at their top or
  // keyboard focus returning to the heroes unfolds it. Layout changes once; the categories then
  // slide into their new place. The Heroes toggle keeps its plain disclosure meaning.
  let folded=false,userScroll=0;
  function fold(on,animate=true) {
    const root=host();if(!root||folded===on)return;
    const library=document.querySelector('#explorer > .library-content'),before=library?.getBoundingClientRect().top;
    folded=on;root.classList.toggle('roster-compact',on);
    if(!animate||!library||document.hidden||window.AtelierMotionPolicy?.allows(1)===false)return;
    const shift=before-library.getBoundingClientRect().top;
    if(Math.abs(shift)>1)try{library.animate([{transform:`translateY(${shift}px)`},{transform:'none'}],
      {duration:window.AtelierMotion?.panelMs||320,easing:window.AtelierMotion?.ease?.standard||'cubic-bezier(.2,0,0,1)'});}catch(_){}
  }
  const categories=document.getElementById('grid-area');
  // Wheel, touch, scrolling keys and dragging the scrollbar itself count; pressing a control does not.
  const intent=event=>{
    if(event.type==='pointerdown'&&event.target!==categories)return;
    if(event.type==='keydown'&&!['ArrowDown','ArrowUp','PageDown','PageUp','Home','End'].includes(event.key))return;
    userScroll=performance.now();
  };
  for(const type of ['wheel','touchmove','keydown','pointerdown'])categories?.addEventListener(type,intent,{passive:true});
  categories?.addEventListener('scroll',()=>{
    if(performance.now()-userScroll<600&&requested&&heroesOpen&&!host()?.hidden&&categories.scrollTop>24)fold(true);
  },{passive:true});
  categories?.addEventListener('wheel',event=>{if(folded&&event.deltaY<0&&categories.scrollTop<=0)fold(false);},{passive:true});
  // Pointer clicks only select a hero: unfolding under a pressed button would move it mid-click.
  host()?.addEventListener('focusin',event=>{if(folded&&event.target.closest('.roster-strip')&&event.target.matches(':focus-visible'))fold(false);});
  const reduced = () => (window.AtelierMotionPolicy?.query() || matchMedia('(prefers-reduced-motion: reduce)')).matches;
  function cleanup() { for (const dispose of carouselCleanups) dispose(); carouselCleanups = []; }
  function carousel(track, label) {
    const wrap=document.createElement('div');wrap.className='roster-carousel';
    const buttons=[-1,1].map(direction=>{
      const button=document.createElement('button');button.type='button';button.className='roster-scroll';
      button.setAttribute('aria-label',`${direction<0?'Previous':'Next'} ${label}`);
      button.innerHTML=`<i data-lucide="chevron-${direction<0?'left':'right'}" size="20"></i>`;
      button.addEventListener('click',()=>track.scrollBy({left:direction*Math.max(100,track.clientWidth*.8),behavior:reduced()?'instant':'smooth'}));
      return button;
    });
    wrap.append(buttons[0],track,buttons[1]);window.AtelierIcons?.createIcons({nodes:[wrap]});
    const update=()=>{
      const max=Math.max(0,track.scrollWidth-track.clientWidth);
      buttons[0].disabled=track.scrollLeft<=1;buttons[1].disabled=track.scrollLeft>=max-1;
    };
    track.addEventListener('scroll',update,{passive:true});
    const observer=new ResizeObserver(update);observer.observe(track);
    carouselCleanups.push(()=>{observer.disconnect();track.removeEventListener('scroll',update);});
    requestAnimationFrame(update);document.fonts?.ready.then(update);
    return {wrap,update};
  }
  function skinColour(url) {
    if(!colourCache.has(url)) {
      const pending=new Promise(resolve=>{
        const image=new Image();image.decoding='async';
        image.onload=()=>resolve(window.AtelierPolish?.accent(image) || null);
        image.onerror=()=>resolve(null);image.src=url;
      });
      colourCache.set(url,pending);
      // Failed or unsampleable art can become available after a catalogue refresh or retry.
      pending.then(colour=>{if(!colour&&colourCache.get(url)===pending)colourCache.delete(url);});
    }
    return colourCache.get(url);
  }
  async function identityColour(path, skin, hero) {
    const match=/^Characters\/(\d{4})(?:\/(\d{7}))?(?:\/|$)/i.exec(path || '');
    const sources=[
      ...(match?.[2]&&!skin?.hero_fallback ? [skin?.icon || '/api/catalogue/icon/'+match[2],
        skin?.thumbnail || '/api/catalogue/thumbnail/'+match[2],skin?.banner] : []),
      hero?.avatar || (match&&'/api/catalogue/hero/'+match[1]+'/avatar'),
      hero?.thumbnail || (match&&'/api/catalogue/thumbnail/'+match[1]),
      match&&'/api/catalogue/hero/'+match[1]+'/story',
    ];
    for(const src of new Set(sources.filter(Boolean))) {
      const colour=await skinColour(src);if(colour)return colour;
    }
    return null;
  }
  function tintSkin(tile, skin, hero) {
    identityColour(skin.path,skin,hero).then(colour=>{
      if(colour&&tile.isConnected){tile.dataset.artworkColour=colour;tile.style.setProperty('--roster-skin-accent',colour);}
    });
  }
  window.addEventListener('pagehide',cleanup);
  function image(item) {
    const img = document.createElement('img'); img.alt=''; img.loading='lazy'; img.decoding='async';
    const sources=[...new Set([item.avatar,item.thumbnail].filter(Boolean))];
    const next=()=>{if(sources.length)img.src=sources.shift();else img.hidden=true;};
    img.addEventListener('load',()=>{
      const colour=window.AtelierPolish?.accent(img);
      if(colour&&img.isConnected) {
        img.parentElement?.style.setProperty('--roster-accent',colour);
        if (requested && !host()?.hidden && img.closest('.roster-portrait')?.getAttribute('aria-pressed') === 'true') window.AtelierPolish?.artwork(img);
      }
    });
    img.addEventListener('error',next);next();return img;
  }
  let showFullSkin = false;
  function render() {
    const root=host(); if (!root || !requested || !data) return;
    renderContinue();
    cleanup();root.replaceChildren(); root.hidden=false;
    const details=document.createElement('div'); details.className='roster-section';
    const heading=document.createElement('h2');heading.className='roster-heading';
    const toggle=document.createElement('button');toggle.type='button';toggle.className='roster-toggle';toggle.setAttribute('aria-controls','home-heroes-content');
    toggle.innerHTML='<span>Heroes</span><i data-lucide="chevron-right" size="16" class="roster-disclosure" aria-hidden="true"></i>';
    toggle.addEventListener('click',()=>{fold(false,false);rememberHeroes(!heroesOpen);});heading.append(toggle);
    const content=document.createElement('div');content.className='roster-content';content.id='home-heroes-content';
    details.append(heading,content);root.append(details);
    root.classList.toggle('roster-collapsed',!heroesOpen);
    root.classList.toggle('roster-offline', !data.heroes?.length);
    content.hidden=!heroesOpen;
    toggle.setAttribute('aria-expanded',String(heroesOpen));
    window.AtelierIcons?.createIcons({nodes:[heading]});
    if (!heroesOpen) { heroesRendered = false; return; }
    heroesRendered = true;
    if (!data.heroes?.length) {
      const notice = document.createElement('p');
      notice.className = 'roster-offline-note';
      notice.setAttribute('role', 'status');
      const title = document.createElement('strong');
      title.textContent = 'Catalogue unavailable';
      notice.append(title, 'Saved projects and folders are still available.');
      const retry = document.createElement('button');
      retry.type = 'button';
      retry.className = 'btn';
      retry.textContent = 'Retry catalogue';
      retry.addEventListener('click', () => {
        if (retry.getAttribute('aria-disabled') === 'true') return;
        retry.setAttribute('aria-disabled','true');
        retry.textContent = 'Checking catalogue…';
        loadCatalogue({rebuild:true, retry});
      });
      notice.append(retry);
      content.append(notice);
      return;
    }
    const filters=document.createElement('div');filters.className='roster-filters';filters.setAttribute('role','group');filters.setAttribute('aria-label','Filter heroes');
    for(const [value,label] of [['all','All'],['edited','Edited'],['recent','Recently opened']]) {
      const button = document.createElement('button');
      button.className = 'btn';
      button.textContent = label;
      button.setAttribute('aria-pressed', String(value === filter));
      button.addEventListener('click', () => {
        if (value === filter) return;
        filter = value;
        render();
        root.querySelector('.roster-filters [aria-pressed=true]')?.focus({preventScroll:true});
      });
      filters.append(button);
    }
    const heroes=document.createElement('div'); heroes.className='roster-strip'; heroes.setAttribute('role','group'); heroes.setAttribute('aria-label','Heroes');
    const skins=document.createElement('div'); skins.className='roster-skins'; skins.setAttribute('role','group'); skins.setAttribute('aria-label','Selected hero costumes');
    skins.id = 'roster-costumes';
    const skinCarousel=carousel(skins,'skins');
    const fullSkinToggle=document.createElement('button');
    fullSkinToggle.type='button';fullSkinToggle.className='btn roster-fullskin';
    fullSkinToggle.textContent='Full body';fullSkinToggle.setAttribute('aria-controls',skins.id);
    const cutout=skin=>window.AtelierCatalogueArt?.costumeCutout(skin);
    function choose(hero, button,record=false) {
      const changed = selected !== hero.path;
      if (record && changed) window.atelierCancelRosterOpen?.();
      selected = hero.path;
      if(record){recent=[hero.path,...recent.filter(path=>path!==hero.path)].slice(0,30);write({recent});}
      heroes.querySelectorAll('button').forEach(node=>node.setAttribute('aria-pressed',String(node===button)));
      skins.replaceChildren();
      fullSkinToggle.hidden=!(hero.skins || []).some(cutout);
      fullSkinToggle.setAttribute('aria-pressed',String(showFullSkin));
      skins.classList.toggle('show-fullskin',showFullSkin);
      fullSkinToggle.onclick=()=>{
        const scroll=skins.scrollLeft;
        showFullSkin=!showFullSkin;choose(hero,button);
        skins.scrollLeft=scroll;requestAnimationFrame(skinCarousel.update);
      };
      const open=document.createElement('button'); open.className='roster-open'; open.textContent='Open '+hero.name; open.addEventListener('click',()=>navigate?.(hero.path)); skins.append(open);
      for (const skin of hero.skins || []) {
        const tile=document.createElement('button'); tile.className='roster-skin'; tile.setAttribute('aria-label',skin.name);
        tile.dataset.path=skin.path;
        const full=showFullSkin && cutout(skin);
        if(full||skin.icon||skin.badge){const icon=document.createElement('img');icon.className='roster-skin-icon';icon.alt='';icon.loading='lazy';icon.decoding='async';
          window.AtelierCatalogueArt.load(icon,[full,skin.icon,skin.badge]);tile.append(icon);}
        const label=document.createElement('span'); label.textContent=skin.name; tile.append(label);
        tile.addEventListener('click',()=>{hideHoverCard();options.openSkin?options.openSkin(skin,tile):navigate?.(skin.path);}); skins.append(tile);
        tintSkin(tile,skin,hero);
        const skinMatch=/^Characters\/(\d{4})(?:\/(\d{7}))?/i.exec(skin.path||'');
        attachHoverCard(tile,()=>({
          title:skin.name,
          subtitle:hero.name,
          charId:skinMatch?.[1]||hero.path?.split('/')[1]||'',
          skinId:skin.hero_fallback?'':(skinMatch?.[2]||''),
          icon:skin.icon||skin.badge||'',
          thumbnail:skin.thumbnail||'',
          avatar:hero.avatar||hero.thumbnail||'',
        }));
      }
      skins.scrollLeft=0;requestAnimationFrame(skinCarousel.update);
      if (record && changed) {
        window.AtelierPolish?.artwork(button.querySelector('img'));
      }
    }
    const editCount=hero=>edits.filter(item=>item.char_id===hero.path.split('/')[1]||item.game_rel.startsWith(hero.path+'/')).length;
    const shown=data.heroes.filter(hero=>filter==='all'||(filter==='edited'?editCount(hero)>0:recent.includes(hero.path)));
    if(filter==='recent')shown.sort((a,b)=>recent.indexOf(a.path)-recent.indexOf(b.path));
    for (const hero of shown) {
      const button=document.createElement('button'); button.className='roster-portrait'; button.setAttribute('aria-pressed','false');
      button.dataset.path=hero.path;
      const count=editCount(hero);button.classList.toggle('has-edits',count>0);
      button.title=hero.name;button.setAttribute('aria-label',hero.name);
      const artwork=document.createElement('div');artwork.className='roster-art';artwork.append(image(hero));
      const heroCid=hero.path?.split('/')[1];
      if(/^\d{4}$/.test(heroCid||'')){
        const emblem=document.createElement('span');emblem.className='roster-emblem';
        emblem.setAttribute('aria-hidden','true');emblem.hidden=true;
        probeHeroLogo(heroCid).then(logoUrl=>{
          if(!emblem.isConnected)return;
          if(logoUrl){emblem.style.setProperty('--roster-emblem',`url("${logoUrl}")`);emblem.hidden=false;}
          else emblem.remove();
        });
        artwork.append(emblem);
      }
      button.append(artwork);
      const label=document.createElement('strong');label.className='roster-hero-name';label.textContent=hero.name;
      const costumes=hero.skins?.length||0;
      const counts = document.createElement('span');
      counts.className = 'roster-counts';
      const costumeCount = document.createElement('span');
      costumeCount.textContent = `${costumes} costume${costumes === 1 ? '' : 's'}`;
      counts.append(costumeCount);
      if (count) {
        const editLabel = document.createElement('span');
        editLabel.className = 'roster-edit-count';
        editLabel.textContent = `${count} edit${count === 1 ? '' : 's'}`;
        counts.append(editLabel);
      }
      button.setAttribute('aria-description', [...counts.children].map(el=>el.textContent).join(', '));
      button.append(label, counts);
      button.addEventListener('click',()=>choose(hero,button,true));
      button.addEventListener('dblclick',()=>navigate?.(hero.path));
      heroes.append(button);
    }
    heroes.addEventListener('keydown',event=>{
      if(!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown','Home','End'].includes(event.key))return;
      const buttons=[...heroes.children],index=buttons.indexOf(document.activeElement);if(index<0)return;
      const columns=Math.max(1,Math.round(heroes.clientWidth/buttons[0].offsetWidth));
      const delta={ArrowLeft:-1,ArrowRight:1,ArrowUp:-columns,ArrowDown:columns};
      const next=event.key==='Home'?0:event.key==='End'?buttons.length-1:Math.min(buttons.length-1,Math.max(0,index+delta[event.key]));event.preventDefault();buttons[next].focus();
    });
    fullSkinToggle.hidden=true;
    content.append(filters,heroes,fullSkinToggle,skinCarousel.wrap);
    if(shown.length){const index=Math.max(0,shown.findIndex(hero=>hero.path===selected));choose(shown[index],heroes.children[index]);}
    else {const empty=document.createElement('p');empty.className='roster-filter-empty';empty.textContent=filter==='edited'?'No heroes have edits in this project.':'Open a hero to see it here.';heroes.append(empty);}
    renderContinue();
  }
  function loadCatalogue({identityOnly = false, rebuild = false, retry = null} = {}) {
    if (rebuild) clearTimeout(inventoryTimer);
    if (pending) {
      if (rebuild) rebuildQueued = true;
      return;
    }
    pending = fetch('/api/catalogue/library').then(response => {
      if (!response.ok) throw Error();
      return response.json();
    }).then(result => {
      clearTimeout(inventoryTimer);
      if (result.identities_pending) {
        inventoryTimer = setTimeout(() => loadCatalogue({identityOnly: true}), 1500);
        if (identityOnly) return;
      }
      if (identityOnly && data && result.heroes?.length === data.heroes.length &&
          result.heroes.every((hero, i) => {
            const old = data.heroes[i];
            return hero.path === old.path && hero.skins?.length === old.skins?.length &&
              !hero.skins?.some((skin, j) => skin.path !== old.skins[j].path);
          })) {
        data = {...data, identities: result.identities, identities_pending:false};
        window.AtelierCatalogueArt?.setIdentities(data);
        return;
      }
      data = result;
      window.AtelierCatalogueArt?.setIdentities(data);
      const restoreFocus = retry && retry === document.activeElement;
      // A completed inventory may add new costume tiles to a visible hero.
      const root = host();
      const focusPath = root?.contains?.(document.activeElement) && document.activeElement.dataset.path;
      if (rebuild || identityOnly) root?.replaceChildren();
      render();
      if (focusPath && requested) {
        const same = [...root.querySelectorAll('[data-path]')].find(tile => tile.dataset.path === focusPath);
        (same || root.querySelector('.roster-toggle'))?.focus();
      }
      if (restoreFocus && requested) host()?.querySelector('.roster-toggle')?.focus();
    }).catch(() => {
      if (!data) { data = {heroes: []}; render(); }
      if (retry?.isConnected) {
        retry.removeAttribute('aria-disabled');
        retry.textContent = 'Retry catalogue';
      }
    }).finally(() => {
      pending = null;
      if (rebuildQueued) {
        rebuildQueued = false;
        loadCatalogue({rebuild: true});
      }
    });
  }

  window.addEventListener('atelier:catalogue-updated', () => {
    colourCache.clear();
    hoverPaletteCache.clear();
    logoCache.clear();
    hideHoverCard();
    loadCatalogue({rebuild: true});
  });
  function show(home, onNavigate,opts={}) {
    requested=home; navigate=onNavigate;options=opts;const root=host(); if (!root) return;
    hideHoverCard();
    fold(false,false);
    renderContinue();
    if (!home) {root.hidden=true;return;}
    if (data) {
      if(!root.childNodes.length) render();else root.hidden=false;
      const portrait = root.querySelector('.roster-portrait[aria-pressed=true] img');
      if (portrait?.complete && portrait.naturalWidth) window.AtelierPolish?.artwork(portrait);
      return;
    }
    loadCatalogue();
  }
  function update(items,inProject) {
    const next=JSON.stringify([inProject,items.map(item=>[item.game_rel,item.modified||item.mtime,item.file_type])]);
    if(next===signature)return;signature=next;edits=items;
    if(project!==inProject){project=inProject;selected='';filter='all';const stored=read();recent=Array.isArray(stored.recent)?stored.recent.filter(path=>typeof path==='string'):[];}
    render();
  }
  function renderContinue() {
    const root=document.getElementById('continue-ribbon');if(!root)return;
    const target = requested && continueTarget();
    const item = target?.item, snapshot = sessionInfo(target);
    // The same button is Studio's keyboard return address while the person
    // picks a different part, and during a background edit-list refresh.
    const prior = root.querySelector('button');
    const restoreFocus = prior === document.activeElement;
    root.replaceChildren();root.hidden=!item;
    root.classList.remove('has-skin-colour');root.style.removeProperty('--continue-colour');
    if(!requested||!item)return;
    const inProject=project;
    if(item.file_type==='texture'||item.skin_id){const img=document.createElement('img');img.alt='';
      const sources=item.file_type==='texture'?[`/api/preview?game_rel=${encodeURIComponent(item.game_rel)}&_project=${encodeURIComponent(project)}`]:
        ['/api/catalogue/badge/'+item.skin_id,'/api/catalogue/icon/'+item.skin_id,'/api/catalogue/thumbnail/'+item.skin_id];
      window.AtelierCatalogueArt.load(img,sources);root.append(img);}
    // The artwork loader removes a failed image. Keep its footprint even for
    // edits with no portrait so neither the filename nor the action moves.
    const fallback = document.createElement('span');
    fallback.className = 'continue-fallback';
    fallback.setAttribute('aria-hidden', 'true');
    if (window.AtelierMotion?.microPiece) fallback.append(window.AtelierMotion.microPiece(item.file_type, 24));
    root.append(fallback);
    const copy = document.createElement('div');
    copy.className = 'continue-copy';
    const caption = document.createElement('p');
    caption.className = 'continue-caption';
    caption.textContent = target.missing ? 'Saved edit unavailable' : target.section
      ? [project, target.section.object_name, 'Section ' + (target.section.group_index + 1)].filter(Boolean).join(' · ')
      : project;
    const asset = document.createElement('strong');
    asset.className = 'continue-asset';
    asset.textContent = snapshot.label;
    asset.title = asset.textContent;
    caption.hidden = !target.missing && !target.section;
    copy.append(caption, asset);

    const detail = document.createElement('p');
    detail.className = 'continue-meta';
    const identityText = [item.char_name, item.skin_name].filter(Boolean).join(' · ');
    if (identityText) {
      const identity = document.createElement('span');
      identity.className = 'continue-identity';
      const heroChip = window.AtelierCatalogueArt?.heroChip(item);
      if (heroChip) identity.append(heroChip);
      const name = document.createElement('span');
      name.textContent = name.title = identityText;
      identity.append(name);
      detail.append(identity);
    }
    const edited = Number(item.modified || item.mtime);
    if (Number.isFinite(edited) && edited > 0) {
      const seconds = Math.max(0, Date.now() / 1000 - edited);
      const ago = seconds < 60 ? 'just now' : seconds < 3600 ? Math.floor(seconds / 60) + ' min ago'
        : seconds < 86400 ? Math.floor(seconds / 3600) + ' h ago' : Math.floor(seconds / 86400) + ' d ago';
      const time = document.createElement('span');
      time.className = 'continue-time';
      time.textContent = 'Edited ' + ago;
      detail.append(time);
    }
    copy.append(detail);
    root.append(copy);
    const button = prior?.dataset.project === project ? prior : document.createElement('button');
    button.dataset.project = project;
    button.type = 'button';
    button.className = 'btn primary';
    button.textContent = target.missing ? 'Open folder' : 'Continue editing';
    button.setAttribute('aria-description', [caption.textContent, asset.textContent, identityText, item.game_rel].filter(Boolean).join('. '));
    button.onclick = () => continueSession(snapshot, button);
    root.append(button);
    if (restoreFocus) button.focus({preventScroll:true});
    // Match the library/roster identity art; an asset path also works when sidebar IDs are absent.
    const path=/^Characters\//i.test(item.game_rel) ? item.game_rel : ['Characters',item.char_id||item.skin_id?.slice(0,4),item.skin_id].filter(Boolean).join('/');
    const context=describe(path);
    identityColour(path,context?.skin,context?.hero).then(colour=>{
      if(colour&&requested&&project===inProject&&root.contains(copy)){
        root.style.setProperty('--continue-colour',colour);root.classList.add('has-skin-colour');
      }
    });
  }
  function describe(path) {
    const identity=window.AtelierCatalogueArt?.describe(path);
    if(identity)return identity;
    const parts=path.split('/'), hero=data?.heroes?.find(item=>item.path==='Characters/'+parts[1]);
    return hero ? {hero,skin:hero.skins?.find(item=>item.path==='Characters/'+parts[1]+'/'+parts[2])} : null;
  }
  window.AtelierRoster=Object.freeze({show,describe,update,rememberEditor,attachHoverCard,hideHoverCard,
    currentSession,continueSession,moveBookmark});
})();
