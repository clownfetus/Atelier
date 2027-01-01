// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
(() => {
  const $ = id => document.getElementById(id);
  let catalogue, loading, creating=false, choosing=false, busy=false, session=0, selectedHero='', heroArtToken=0, choiceError='', showFullSkin=false;
  const fullSkinToggle=$('workspace-fullskin');
  fullSkinToggle.addEventListener('click',()=>{showFullSkin=!showFullSkin;render();});
  const choiceTrail=document.createElement('p');
  choiceTrail.className='workspace-choice-trail';choiceTrail.hidden=true;
  const choiceTitle=$('workspace-choice-title'), choiceCopy=document.createElement('div');
  choiceTitle.before(choiceCopy);choiceCopy.append(choiceTitle,choiceTrail);
  function decorateChoiceHeading(hero) {
    const heading = document.querySelector('#workspace-choice .workspace-choice-heading');
    if (!heading) return;
    const token = ++heroArtToken;
    heading.classList.remove('has-hero-art');
    heading.style.removeProperty('--ws-hero-art');
    let ornament = heading.querySelector('.workspace-hero-ornament');
    if (ornament) ornament.replaceChildren();
    const cid = hero?.path?.split('/').pop();
    if (!/^\d{4}$/.test(cid || '')) { ornament?.remove(); return; }
    if (!ornament) {
      ornament = document.createElement('div');
      ornament.className = 'workspace-hero-ornament';
      ornament.setAttribute('aria-hidden', 'true');
      const searchInput = $('workspace-search');
      if (searchInput && searchInput.parentElement === heading) searchInput.before(ornament);
      else heading.append(ornament);
    }
    const enc = encodeURIComponent;
    const logo = document.createElement('img');
    logo.className = 'workspace-hero-logo'; logo.alt = ''; logo.decoding = 'async'; logo.hidden = true;
    logo.onload = () => { if (token === heroArtToken) logo.hidden = false; };
    logo.onerror = () => logo.remove();
    logo.src = '/api/catalogue/hero/' + enc(cid) + '/logo';
    const sig = document.createElement('img');
    sig.className = 'workspace-hero-signature'; sig.alt = ''; sig.decoding = 'async'; sig.hidden = true;
    sig.onload = () => { if (token === heroArtToken) sig.hidden = false; };
    sig.onerror = () => sig.remove();
    sig.src = '/api/catalogue/hero/' + enc(cid) + '/signature';
    ornament.append(logo, sig);
    const sources = [
      window.AtelierCatalogueArt?.bannerUrl('/api/catalogue/banner/' + enc(cid)),
      '/api/catalogue/hero/' + enc(cid) + '/story',
    ].filter(Boolean);
    const probe = new Image(); probe.decoding = 'async';
    const next = () => {
      if (token !== heroArtToken) return;
      if (!sources.length) return;
      probe.src = sources.shift();
    };
    probe.onload = () => {
      if (token !== heroArtToken) return;
      const loaded = probe.getAttribute('src');
      if (loaded) {
        heading.style.setProperty('--ws-hero-art', `url("${loaded}")`);
        heading.classList.add('has-hero-art');
      }
    };
    probe.onerror = next;
    next();
  }
  function opening(state=null) {
    $('workspace-opening').hidden=!state;
    if(state==='loading')$('workspace').setAttribute('aria-busy','true');
    else $('workspace').removeAttribute('aria-busy');
    document.querySelector('.workspace-steps').hidden=!!state;
    if(!state)return;
    $('workspace-stage').hidden=$('workspace-choice').hidden=$('workspace-choose').hidden=true;
    $('workspace').classList.remove('is-editing');
    $('workspace-retry').hidden=state!=='error';
    $('workspace-opening-status').textContent=state==='error'
      ? 'Could not open your saved workspace. Try again, or return to Library.'
      : 'Opening your saved workspace…';
    $('workspace-help').textContent=state==='error'
      ? 'Your saved edits are still in this project.' : 'Loading the costume you last worked on.';
  }
  let lastPage = null, lastStep = 0;
  function updateStepper(step) {
    const items = [...document.querySelectorAll('.workspace-steps > li')];
    if (items.length < 3) return;
    items.forEach((li, idx) => {
      const done = idx < step;
      const active = idx === step;
      const wasDone = li.classList.contains('is-step-done');
      li.classList.toggle('is-step-done', done);
      if (active) li.setAttribute('aria-current', 'step');
      else li.removeAttribute('aria-current');
      const badge = li.querySelector(':scope > span');
      if (badge) {
        if (done && !badge.querySelector('svg')) {
          badge.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"></polyline></svg><span class="sr-only">Step ${idx + 1} completed</span>`;
        } else if (!done && badge.querySelector('svg')) {
          badge.textContent = String(idx + 1);
        }
        if (done && !wasDone && window.AtelierMotion?.isExpressive?.() && window.AtelierMotion?.springs?.frames) {
          const popFrames = window.AtelierMotion.springs.frames(v => ({
            scale: (0.62 + 0.38 * v).toFixed(4),
          }), {preset: 'bouncy', steps: 18});
          window.AtelierMotion.animate(badge, popFrames, {duration: 320, easing: 'linear'}, 'step-badge');
        }
      }
      if (idx === step && lastStep !== step && window.AtelierMotion?.isExpressive?.() && window.AtelierMotion?.springs?.frames) {
        const activeFrames = window.AtelierMotion.springs.frames(v => ({
          scale: (0.84 + 0.16 * v).toFixed(4),
        }), {preset: 'pop', steps: 16});
        if (badge) window.AtelierMotion.animate(badge, activeFrames, {duration: 280, easing: 'linear'}, 'step-active');
      }
    });
    lastStep = step;
  }
  function page(name) {
    const prevPage = lastPage;
    lastPage = name;
    if (name !== 'library') window.atelierCancelRosterOpen?.();
    window.AtelierRoster?.hideHoverCard?.();
    document.body.dataset.page=name;
    $('workspace').hidden=name!=='workspace'; $('body').hidden=name!=='library';
    for(const item of ['library','workspace']) $('page-'+item).setAttribute('aria-current',item===name?'page':'false');
    $('page-library').disabled=!window.atelierProject?.();
    $('workspace-title').textContent=creating?'Start a recolour':window.atelierProject?.() || 'Your next creation';
    $('workspace-advanced').hidden=!window.atelierProject?.();
    const hasEdits = (window.AtelierAssetEditors?.projectAssets?.() || []).length > 0;
    const stepIdx = choosing ? 0 : (hasEdits ? 2 : 1);
    updateStepper(stepIdx);
    $('workspace-help').hidden=choosing;
    $('workspace-help').textContent='Click a part on the model or choose it in the editor. Pick a new colour, then save.';
    if (prevPage !== null && prevPage !== name && window.AtelierMotion?.isExpressive?.() && window.AtelierMotion?.springs?.frames) {
      const frames = window.AtelierMotion.springs.frames(v => ({
        translate: `0 ${((1 - v) * 14).toFixed(2)}px`,
        scale: (0.985 + 0.015 * v).toFixed(4),
      }), {preset: 'snappy', steps: 16});
      const incoming = name === 'workspace'
        ? [document.querySelector('.workspace-heading'), document.querySelector('.workspace-steps'), $('workspace-choice').hidden ? $('workspace-stage') : $('workspace-choice')]
        : [document.querySelector('.library-location'), $('library-hero'), $('grid-area')];
      incoming.filter(el => el && !el.hidden).forEach((el, idx) => {
        window.AtelierMotion.animate(el, frames, {
          duration: 210,
          delay: idx * 35,
          easing: 'linear',
          fill: 'backwards',
        }, 'page-enter');
      });
      window.AtelierFoley?.tab?.();
    }
  }
  window.addEventListener('atelier:project-assets', () => {
    if (document.body.dataset.page === 'workspace' && !choosing) {
      const hasEdits = (window.AtelierAssetEditors?.projectAssets?.() || []).length > 0;
      updateStepper(hasEdits ? 2 : 1);
    }
  });
  function present() {
    opening();
    creating=false; choosing=false; page('workspace');
    $('project-overlay').classList.remove('active');
    $('workspace-choice').hidden=true; $('workspace-stage').hidden=false; $('workspace-choose').hidden=false;
    $('workspace').classList.add('is-editing');
    window.AtelierViewport.mount($('workspace-stage'));
  }
  async function library({closed=false}={}) {
    if(!window.atelierProject?.())return false;
    if(!closed && await window.AtelierViewport?.close({navigate:false})===false)return false;
    session++; choosing=false; creating=false;
    opening();
    $('workspace').classList.remove('is-editing');
    window.AtelierViewport?.mount(null);
    $('project-overlay').classList.remove('active'); page('library');
    $('search-input').focus();
    return true;
  }
  async function resume() {
    const project=window.atelierProject?.(), ticket=++session;
    if(!project)return start();
    creating=false; choosing=false; page('workspace'); opening('loading');
    try {
      const response=await window.atelierFetch('/api/project/workspace',{},project);
      if(!response.ok)throw Error('Workspace could not be loaded.');
      const data=await response.json();
      if(data.ok===false)throw Error('Workspace could not be loaded.');
      if(ticket!==session || project!==window.atelierProject?.())return;
      const state=data.workspace || {};
      if(!state.skin_id)return choose();
      present();
      await window.AtelierViewport.open(state.skin_id,state.title,state.model || null,state.material_set || null);
    } catch(error) {
      if(ticket===session && project===window.atelierProject?.())opening('error');
    }
  }
  function loadCatalogue() {
    loading ||= fetch('/api/catalogue/library').then(response=>{
      if(!response.ok)throw Error('Could not load heroes.');
      return response.json();
    }).finally(()=>loading=null);
    return loading;
  }

  async function choose(fresh=false) {
    if(await window.AtelierViewport?.close({navigate:false})===false)return;
    opening();
    const ticket=++session; creating=fresh; choosing=true; choiceError=''; page('workspace');
    $('project-overlay').classList.remove('active');
    $('workspace-stage').hidden=true; $('workspace-choice').hidden=false; $('workspace-choose').hidden=true;
    $('workspace').classList.remove('is-editing');
    $('workspace-search').value=''; $('workspace-heroes').replaceChildren(); $('workspace-costumes').replaceChildren();
    fullSkinToggle.hidden=true;
    $('workspace-choice-status').textContent='Loading heroes…';
    try {
      const data=catalogue || await loadCatalogue();
      if(ticket!==session)return;
      catalogue=data;
      render(); $('workspace-search').focus({preventScroll:true});
    } catch(error) {
      if(ticket!==session)return;
      $('workspace-choice-status').textContent='Costumes could not be loaded.';
      const retry=document.createElement('button');
      retry.className='at-btn'; retry.textContent='Try again'; retry.onclick=()=>choose(fresh);
      $('workspace-choice-status').append(' ',retry);
      retry.focus({preventScroll:true});
    }
  }
  // A catalogue refresh can change artwork, labels and actions under the same path.
  // Reuse surviving cards while filtering, but never reuse an old catalogue's closures.
  const cardItems = new WeakMap();
  let decoratedHero, previousFullSkin;
  function syncCards(list, items, create, refresh = false) {
    const wanted = new Set(items.map(item => item.path));
    const cards = new Map();
    for (const button of [...list.children]) {
      if (refresh || !wanted.has(button.dataset.path)) button.remove();
      else cards.set(button.dataset.path, button);
    }
    return items.map((item, index) => {
      let button = cards.get(item.path);
      if (!button || cardItems.get(button) !== item) {
        button?.remove();
        button = create(item);
        cardItems.set(button, item);
      }
      if (list.children[index] !== button) list.insertBefore(button, list.children[index] || null);
      return button;
    });
  }
  function heroButton(item) {
    const button=document.createElement('button');button.className='workspace-hero';button.type='button';
    const image=document.createElement('img');image.alt='';image.loading='lazy';image.src=item.avatar || item.thumbnail || '/api/catalogue/hero/'+encodeURIComponent(item.path.split('/').pop())+'/avatar';
    const monogram=document.createElement('span');monogram.className='workspace-hero-monogram';monogram.setAttribute('aria-hidden','true');
    const words=String(item.name||'').split(/[\s&/-]+/).filter(Boolean);
    monogram.textContent=(words.length>=2?(words[0][0]+words[1][0]):(words[0]||'').slice(0,2)).toUpperCase();
    image.onerror=()=>{image.hidden=true;button.classList.add('is-avatar-missing');};
    button.append(image,monogram,document.createTextNode(item.name));
    button.dataset.path=item.path;
    button.onclick=()=>{
      window.AtelierRoster?.hideHoverCard?.();
      const changed=selectedHero!==item.path;
      selectedHero=item.path;
      choiceError='';
      render();
      const list=$('workspace-costumes');
      if(changed && list?.childElementCount) window.AtelierMotion?.unfold?.(list, 'top', 220);
    };
    const cid=item.path?.split('/').pop()||'';
    const costumeCount=item.skins?.length||0;
    window.AtelierRoster?.attachHoverCard?.(button,()=>({
      title:item.name,
      subtitle:`${costumeCount} costume${costumeCount===1?'':'s'}`,
      charId:/^\d{4}$/.test(cid)?cid:'',
      skinId:'',
      avatar:item.avatar||item.thumbnail||'',
    }));
    return button;
  }
  function costumeButton(hero, skin) {
    const button=document.createElement('button');button.className='workspace-costume';button.type='button';
    const full=showFullSkin && window.AtelierCatalogueArt?.costumeCutout(skin);
    if(full) button.classList.add('is-fullskin');
    if(full||skin.icon||skin.badge){
      const image=document.createElement('img');image.alt='';image.loading='lazy';image.decoding='async';button.append(image);
      window.AtelierCatalogueArt.load(image,[full,skin.icon,skin.badge]);
    }
    button.dataset.path=skin.path;
    button.append(document.createTextNode(skin.name));
    button.onclick=()=>{window.AtelierRoster?.hideHoverCard?.();select(hero,skin,button);};
    const skinMatch=/^Characters\/(\d{4})(?:\/(\d{7}))?/i.exec(skin.path||'');
    window.AtelierRoster?.attachHoverCard?.(button,()=>({
      title:skin.name,
      subtitle:hero.name,
      charId:skinMatch?.[1]||hero.path?.split('/').pop()||'',
      skinId:skin.hero_fallback?'':(skinMatch?.[2]||''),
      icon:skin.icon||skin.badge||'',
      thumbnail:skin.thumbnail||'',
      avatar:hero.avatar||hero.thumbnail||'',
    }));
    return button;
  }
  function revealHero(strip, button) {
    if (!button) return;
    const bounds = strip.getBoundingClientRect(), card = button.getBoundingClientRect();
    if (card.left < bounds.left) strip.scrollLeft -= Math.ceil(bounds.left - card.left);
    else if (card.right > bounds.right) strip.scrollLeft += Math.ceil(card.right - bounds.right);
  }
  function render() {
    const search=$('workspace-search'), heroList=$('workspace-heroes'), costumeList=$('workspace-costumes');
    const focused=document.activeElement;
    const focusList=[heroList,costumeList].find(list=>list.contains(focused));
    const focusPath=focused?.dataset.path;
    const heroScroll=heroList.scrollLeft;
    const previousSelection=heroList.querySelector('[aria-pressed="true"]');
    const previousIndex = [...heroList.children].indexOf(previousSelection);
    const query=search.value.trim();
    const matches=(hero,skin)=>!query || window.AtelierLibraryTools.matches({
      char_name:hero.name, skin_name:skin?.name,
      searchText:[hero.path,skin?.path].map(path=>path?.split('/').pop()).join(' ')
    },query);
    const heroes=(catalogue?.heroes || []).filter(h=>matches(h)||(h.skins||[]).some(s=>matches(h,s)));
    const hero=heroes.find(h=>h.path===selectedHero) || heroes[0];
    const nextHero=hero?.path || '';
    if (nextHero!==selectedHero || !hero) choiceError='';
    selectedHero=nextHero;
    choiceTrail.hidden=!hero;
    choiceTrail.textContent=hero ? 'Hero: '+hero.name : '';
    if (decoratedHero !== hero) {
      decorateChoiceHeading(hero);
      decoratedHero = hero;
    }
    $('workspace-choice-status').textContent=heroes.length?(hero.skins?.length?'':'No costumes are available for this hero yet.'):query?'No heroes or costumes match. Try another name.':'The costume library is not ready yet. Try again after indexing.';
    if(choiceError) $('workspace-choice-status').textContent=choiceError;
    if(!heroes.length&&!query) {
      const retry=document.createElement('button');retry.className='at-btn';retry.textContent='Try again';retry.onclick=()=>{catalogue=null;choose(creating);};$('workspace-choice-status').append(' ',retry);
    }
    const heroButtons = syncCards(heroList, heroes, heroButton);
    const selectedIndex = heroes.indexOf(hero), selection = heroButtons[selectedIndex];
    heroButtons.forEach((button, i) => {
      const pressed = String(i === selectedIndex);
      if (button.getAttribute('aria-pressed') !== pressed) button.setAttribute('aria-pressed', pressed);
    });
    const visibleSkins=(hero?.skins || []).filter(skin=>matches(hero,skin));
    const cutout=skin=>window.AtelierCatalogueArt?.costumeCutout(skin);
    fullSkinToggle.hidden=!visibleSkins.some(cutout);
    fullSkinToggle.setAttribute('aria-pressed',String(showFullSkin));
    const costumes = syncCards(costumeList, visibleSkins, skin => costumeButton(hero, skin), previousFullSkin !== showFullSkin);
    previousFullSkin = showFullSkin;
    for (const button of costumes) button.disabled = busy;
    heroList.scrollLeft=heroScroll;
    if (selection !== previousSelection || selectedIndex !== previousIndex) revealHero(heroList, selection);
    if(focusList) {
      const replacement=[...focusList.children].find(button=>button.dataset.path===focusPath&&!button.disabled);
      const selected=focusList===heroList?heroList.querySelector('[aria-pressed="true"]'):null;
      (replacement || selected || search).focus({preventScroll:true});
    }
  }
  function selectionOrigin(button) {
    // Snapshot the checked costume before present() hides its chooser. Never
    // retain the card, or reuse the preceding costume's art.
    const card = button.getBoundingClientRect();
    const strip = $('workspace-costumes').getBoundingClientRect();
    const left = Math.max(card.left,strip.left,0), right = Math.min(card.right,strip.right,innerWidth);
    const top = Math.max(card.top,strip.top,0), bottom = Math.min(card.bottom,strip.bottom,innerHeight);
    return right > left && bottom > top ? {left,top,width:right-left,height:bottom-top} : null;
  }
  async function openSelection(state) {
    if (state.ticket !== session) return;
    const project=window.atelierProject?.();
    present();
    await window.AtelierViewport.open(state.skin_id,state.title,null,null,null,{
      origin:state.origin,
      current:()=>state.ticket===session && project===window.atelierProject?.() && document.body.dataset.page==='workspace',
    });
  }
  async function select(hero,skin,button) {
    if(busy)return;
    const origin=selectionOrigin(button);
    busy=true;choiceError='';render();
    $('workspace-costumes').setAttribute('aria-busy','true');
    $('workspace-choice-status').textContent=creating?'Creating the project…':'Opening '+skin.name+'…';
    const ticket=session, state={skin_id:skin.path.split('/').pop(),title:`${hero.name} / ${skin.name}`,ticket,origin};
    try {
      if(creating) {
        const base=`${hero.name} — ${skin.name}`.replace(/[/\\:*?"<>|]/g,'').slice(0,70);
        const data=await api('/api/projects');let index=1,name=base;
        if(ticket!==session)return;
        while((data.projects||[]).some(p=>p.name.toLowerCase()===name.toLowerCase()))name=`${base} ${++index}`;
        const result=await api('/api/project/create',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name})});
        if(!result.ok)throw Error(result.error || 'Could not create project.');
        if(ticket!==session)return;
        await _selectProject(name,state);
      } else {
        if(ticket!==session)return;
        await openSelection(state);
      }
    } catch(error) {
      if(ticket!==session)return;
      if(choosing)choiceError='Could not open '+skin.name+'. Select it again to retry. '+error.message;
      else {opening('error');$('workspace-retry').focus({preventScroll:true});}
    } finally {
      $('workspace-costumes').removeAttribute('aria-busy');
      busy=false;
      if(choosing)render();
    }
  }
  function remember(state) {
    if(!$('viewport-overlay').classList.contains('mounted'))return;
    const project=window.atelierProject?.();
    window.atelierFetch('/api/project/workspace',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(state)},project)
      .then(r=>{if(!r.ok)throw Error();}).catch(()=>{if(project===window.atelierProject?.())toast('Could not remember this costume. Your saved edits are safe.','warning');});
  }
  function start() {return choose(true);}
  window.addEventListener('atelier:identities-updated', ({detail})=>{
    if (!catalogue?.identities_pending || detail?.identities_pending || !detail?.heroes) return;
    catalogue=detail;
    if (choosing && !busy) render();
  });
  window.addEventListener('atelier:catalogue-updated',async()=>{
    if(!choosing){catalogue=null;return;}
    const ticket=session;
    try {
      const data=await loadCatalogue();
      if(ticket!==session || !choosing)return;
      catalogue=data;
      if(!busy)render();
    } catch (_) { /* Keep the usable chooser if the refresh fails. */ }
  });
  $('page-library').onclick=()=>library();
  $('workspace-advanced').onclick=()=>library();
  $('workspace-retry').onclick=resume;
  $('page-workspace').onclick=()=>document.body.dataset.page==='workspace'?null:resume();
  $('workspace-choose').onclick=()=>choose(); $('workspace-search').oninput=()=>{choiceError='';render();};
  window.AtelierWorkspace={start,resume,present,openSelection,library,remember};
  page('library');
})();
