// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Presentation only: local navigation cues, banner artwork and optional editor transitions.
(() => {
  'use strict';
  const reduced = (window.AtelierMotionPolicy?.query() || matchMedia('(prefers-reduced-motion: reduce)'));
  let movement = null;
  let bannerArgs = null;
  let bannerVisibility = null;
  const origins = new WeakMap();
  const cardFor = path => [...document.querySelectorAll('#grid-area .card')]
    .find(card => card.dataset.libraryPath === path);
  const visible = el => el?.isConnected && el.getClientRects().length;
  // Continue the first strip of a right-aligned illustration into the space
  // left by object-fit. The sampled colours lose detail with distance
  // from the join. Trim only transparent notches in the source frame.
  function extendBanner(scene, image, extension) {
    const w = image.naturalWidth, h = image.naturalHeight;
    if (!w || !h) return;
    scene.style.setProperty('--art-ratio', w / h);
    const ctx = extension.getContext('2d', {willReadFrequently:true});
    if (!ctx) return;
    scene.classList.remove('has-extension');
    extension.hidden = true;
    const {width, height} = extension;
    // Nameplates can have a diagonal transparent cut. Read from the first
    // painted pixel of each row, skipping artwork with no reliable edge.
    ctx.clearRect(0, 0, width, height);
    ctx.drawImage(image, 0, 0, width, height);
    let pixels;
    try { pixels = ctx.getImageData(0, 0, width, height); }
    catch { return; }
    const {data} = pixels;
    // Measure both sides independently. Use a straight join just beyond
    // the deepest notch, including a pixel for the anti-aliased rim.
    const inset = right => {
      const cuts = [];
      for (let y = 0; y < height; y++) {
        let x = 0;
        while (x <= width * .12 && data[4 * (y * width + (right ? width - x - 1 : x)) + 3] < 240) x++;
        if (x <= width * .12) cuts.push(x);
      }
      if (cuts.length < height * .9) return 0;
      const depth = Math.max(...cuts);
      return depth ? depth + 1 : 0;
    };
    const left = inset(false), right = inset(true);
    scene.style.setProperty('--cut-left', left / width);
    scene.style.setProperty('--cut-right', right / width);
    const column = new Float32Array(height * 4);
    let count = 0;
    for (let y = 0; y < height; y++) {
      const start = (y * width + left + 3) * 4;
      for (let i = start; i < start + width * .48; i += 4) {
        if (data[i + 3] < 210) continue;
        column.set(data.subarray(i + 4, i + 8), y * 4);
        count++;
        break;
      }
    }
    if (count < height * .7) return;
    // Continue each colour band outwards. Mix neighbouring rows progressively
    // so fine lines become soft shapes by the time they reach the lettering.
    const previous = column.slice();
    for (let x = width - 1; x >= 0; x--) {
      previous.set(column);
      for (let y = 0; y < height; y++) {
        const i = 4 * y;
        const above = Math.max(0, i - 4), below = Math.min(i + 4, column.length - 4);
        for (let c = 0; c < 4; c++) {
          column[i+c] = previous[above+c] * .25 + previous[i+c] * .5 + previous[below+c] * .25;
          data[i * width + x * 4 + c] = column[i+c];
        }
      }
    }
    ctx.putImageData(pixels, 0, 0);
    scene.classList.add('has-extension');
    extension.hidden = false;
  }
  // Read just the outer strips of the displayed artwork, ignoring transparent padding.
  function bannerEdgeColours(image) {
    try {
      const canvas = document.createElement('canvas');
      canvas.width = 48; canvas.height = 16;
      const ctx = canvas.getContext('2d', {willReadFrequently:true});
      ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
      const {data} = ctx.getImageData(0, 0, canvas.width, canvas.height);
      const edge = (start, end) => {
        let weight = 0;
        const rgb = [0, 0, 0];
        for (let y = 4; y < canvas.height; y++) {
          for (let x = start; x < end; x++) {
            const i = (y * canvas.width + x) * 4;
            const alpha = data[i + 3] / 255;
            if (alpha < .25) continue;
            const w = alpha * (1 + y / canvas.height);
            weight += w;
            for (let c = 0; c < 3; c++) rgb[c] += data[i + c] * w;
          }
        }
        return weight ? 'rgb(' + rgb.map(c => Math.round(c / weight)).join(', ') + ')' : '';
      };
      return [edge(0, 10), edge(38, 48)];
    } catch (_) { return ['', '']; }
  }

  function banner(path, labels = {}, artwork = {}, inspect = null, textures = null) {
    bannerVisibility?.disconnect();
    bannerVisibility = null;
    window.AtelierCatalogueArt?.corner(path);
    const previousFocus = bannerArgs?.[0] === path ? document.activeElement?.id : null;
    const args=[path,labels,artwork,inspect,textures];bannerArgs=args;
    const host = document.getElementById('library-hero');
    if(!host)return;
    const current=()=>bannerArgs===args&&host.isConnected&&!host.hidden;
    const context = window.AtelierRoster?.describe(path);
    const identity = window.AtelierCatalogueArt?.describe(path);
    const match = identity?.hero ? [null, identity.hero.path, identity.skin ? '/' + identity.skin.id : null] :
      /^(Characters\/\d{4})(\/\d{7})?(?:\/|$)/i.exec(path);
    const story = match ? '/api/catalogue/hero/' + match[1].split('/')[1] + '/story' : null;
    // Prefer the costume's verified nameplate, then the hero's own named nameplate.
    const skinKey = identity?.skin_path || (match?.[2] ? match[1] + match[2] : null);
    const heroKey = identity?.hero_path || match?.[1];
    const nameplate = window.AtelierCatalogueArt?.bannerUrl(skinKey && (artwork[skinKey]?.banner || context?.skin?.banner) || null);
    const heroNameplate = match && window.AtelierCatalogueArt?.bannerUrl(
      artwork[heroKey]?.banner || context?.hero?.banner || '/api/catalogue/banner/'+match[1].split('/')[1]);
    const plates = [...new Set([nameplate, heroNameplate].filter(Boolean))];
    const bannerSources = [...plates, story].filter(Boolean);
    const src = bannerSources[0];
    const preloaded = src && [...document.querySelectorAll('#library-hero img,.hero-portrait.loaded')].some(img=>img.complete && img.naturalWidth && img.getAttribute('src')===src);
    const setBannerEdges = ([left, right] = []) => {
      for (const [side, colour] of [['left', left], ['right', right]]) {
        const key = '--library-banner-' + side;
        if (colour) host.style.setProperty(key, colour);
        else host.style.removeProperty(key);
      }
      host.classList.toggle('has-banner-edges', !!(left || right));
    };
    host.replaceChildren(); host.hidden = !match;
    setBannerEdges();
    host.classList.remove('has-art','has-art-colour','has-nameplate');host.style.removeProperty('--library-art-colour');
    window.dispatchEvent(new CustomEvent('atelier:artwork', {detail:{accent:null,colors:[]}}));
    if (!match) return;
    const heroPath = match[1], skinPath = match[2] ? heroPath + match[2] : null;
    const skin={...context?.skin,...artwork[skinKey]},hero={...context?.hero,...artwork[heroKey]};
    // Use the same costume icon / hero avatar as Home and Continue. Clear the old tint while
    // loading, and bind every fallback to this render (including an A → B → A navigation).
    const sources=[...new Set([
      ...(skinPath&&!(skin.heroFallback??skin.hero_fallback) ? [skin.icon||'/api/catalogue/icon/'+match[2].slice(1),
        skin.thumbnail||'/api/catalogue/thumbnail/'+match[2].slice(1),nameplate] : []),
      hero.avatar||'/api/catalogue/hero/'+match[1].split('/')[1]+'/avatar',
      hero.thumbnail||'/api/catalogue/thumbnail/'+match[1].split('/')[1],story,
    ].filter(Boolean))];
    let identityColoured = false;
    const tint=(index=0)=>{
      if(!current()||index>=sources.length)return;
      const source=new Image();
      source.onload=()=>{
        if(!current())return;
        const colour=window.AtelierPolish?.accent(source);
        if(colour){
          host.style.setProperty('--library-art-colour',colour);host.classList.add('has-art-colour');
          identityColoured = true; window.AtelierPolish?.artwork(source);
        }
        else tint(index+1);
      };
      source.onerror=()=>tint(index+1);source.src=sources[index];
    };
    tint();
    const label = key => (labels[key] || (key===heroPath ? context?.hero?.name : context?.skin?.name) || key.split('/').at(-1)).replace(/^\d+\s*[—–-]\s*/, '');
    const image = document.createElement('img');
    image.alt = ''; image.className = 'library-hero-art';
    const scene = document.createElement('div');
    scene.className = 'library-hero-scene'; scene.setAttribute('aria-hidden', 'true');
    const extension = document.createElement('canvas');
    extension.width = 128; extension.height = 48; extension.hidden = true;
    scene.append(extension, image);
    const showNameplate = on => { image.classList.toggle('nameplate', on); host.classList.toggle('has-nameplate', on); };
    let sourceIndex = 0;
    const nextSource = () => { showNameplate(sourceIndex < plates.length); image.src = bannerSources[sourceIndex++]; };
    image.onload = () => {
      if (!current() || !image.isConnected) return;
      host.classList.add('has-art');
      const sample = () => {
        if (!current() || !image.isConnected) return;
        setBannerEdges(bannerEdgeColours(image));
        extendBanner(scene, image, extension);
        if (!identityColoured) window.AtelierPolish?.artwork(image);
      };
      // A tray refresh behind Studio can rebuild the hidden Library. Do
      // not read banner pixels on the first frame of a replacement model.
      if (host.getClientRects().length) sample();
      else {
        const visible = bannerVisibility = new IntersectionObserver(entries => {
          if (!entries.some(entry => entry.isIntersecting)) return;
          visible.disconnect();
          if (bannerVisibility === visible) bannerVisibility = null;
          sample();
        });
        visible.observe(host);
      }
    };
    image.onerror = () => {
      if(!current()||!image.isConnected)return;
      setBannerEdges();
      extension.hidden = true;
      if (sourceIndex < bannerSources.length) { nextSource(); return; }
      host.classList.remove('has-art'); scene.remove();
    };
    host.classList.remove('has-art');
    if (preloaded) host.classList.add('has-art');
    const text = document.createElement('div'); text.className = 'library-hero-copy';
    const identityCopy = document.createElement('div'); identityCopy.className = 'library-hero-identity';
    const heading = document.createElement('div'); heading.className = 'library-hero-heading';
    const title = document.createElement('h2'); title.textContent = label(heroPath);
    const logo=document.createElement('img'); logo.className='hero-emblem'; logo.alt='';
    logo.src='/api/catalogue/hero/'+match[1].split('/')[1]+'/logo'; logo.onerror=()=>logo.remove();
    const signature = document.createElement('img'); signature.className = 'library-hero-signature';
    signature.alt = ''; signature.setAttribute('aria-hidden', 'true'); signature.draggable = false;
    signature.decoding = 'async';
    signature.onload = () => { if (current() && signature.isConnected) signature.classList.add('loaded'); };
    signature.onerror = () => signature.remove();
    signature.src = '/api/catalogue/hero/'+match[1].split('/')[1]+'/signature';
    heading.append(title, signature);
    identityCopy.append(heading);
    text.append(logo, identityCopy);
    host.append(scene, text);

    const detail = document.createElement('p');
    detail.textContent = [skinPath && label(skinPath), path.slice((identity?.skin_path || identity?.hero_path || skinPath || heroPath).length + 1).split('/').join(' / '),
      ].filter(Boolean).join(' · ');
    if (inspect) {
      const row = document.createElement('div'); row.className = 'library-hero-detail';
      const button = document.createElement('button');
      button.id = 'library-inspect-costume'; button.type = 'button'; button.className = 'btn';
      button.innerHTML = '<i data-lucide="box" size="15"></i> Inspect in 3D';
      button.addEventListener('click', inspect);
      if (detail.textContent) row.append(detail);
      row.append(button);
      if (textures) {
        const used = document.createElement('button');
        used.id = 'library-costume-textures';
        used.type = 'button';
        used.className = 'btn';
        used.textContent = 'Used textures';
        used.setAttribute('aria-label', 'Textures used by this costume');
        used.addEventListener('click', () => textures(used, skinPath ? label(skinPath) : null));
        row.append(used);
      }
      identityCopy.append(row);
      lucide.createIcons({nodes: [button]});
      if (previousFocus === button.id) button.focus({preventScroll: true});
      else if (previousFocus === 'library-costume-textures') row.querySelector('#library-costume-textures')?.focus({preventScroll:true});
    } else if (detail.textContent) {
      identityCopy.append(detail);
    }
    nextSource();
  }
  window.addEventListener('atelier:catalogue-updated',()=>{if(bannerArgs)banner(...bannerArgs);});
  window.addEventListener('atelier:identities-updated',()=>{if(bannerArgs)banner(...bannerArgs);});

  const waveAnims = [];
  function stopWave() {
    while (waveAnims.length) {
      try { waveAnims.pop().cancel(); } catch (_) {}
    }
  }
  function stopMovement() {
    movement?.cancel();
    movement = null;
    stopWave();
  }

  function waveCards(area) {
    if (!window.AtelierMotion?.isExpressive?.() || !area || area.scrollTop > 0) return;
    const grid = area.querySelector('.grid');
    if (!grid) return;
    const bounds = area.getBoundingClientRect();
    const cards = [...grid.querySelectorAll(':scope > .card, :scope > .folder-card-wrap, :scope > [data-library-card]')];
    const pool = cards.length ? cards : [...grid.querySelectorAll('.card')];
    const visibleCards = pool.filter(el => {
      if (!el.getClientRects().length) return false;
      if (!bounds.height) return true;
      const r = el.getBoundingClientRect();
      return r.bottom > bounds.top && r.top < bounds.bottom;
    });
    const targets = (visibleCards.length ? visibleCards : pool).slice(0, 18);
    if (!targets.length || !window.AtelierMotion?.springs?.frames) return;
    const frames = window.AtelierMotion.springs.frames(v => ({
      translate: `0 ${((1 - v) * 14).toFixed(2)}px`,
      scale: (0.90 + 0.10 * v).toFixed(4),
    }), {preset: 'pop', steps: 16});
    targets.forEach((el, idx) => {
      if (typeof el.animate !== 'function') return;
      const delay = Math.min(idx * 16, 112);
      const anim = window.AtelierMotion.animate(el, frames, {
        duration: 148,
        delay,
        easing: 'linear',
        fill: 'backwards',
      }, 'library-wave');
      if (anim) waveAnims.push(anim);
    });
  }

  function library(from, to, direction, update) {
    // Routine navigation doesn't need a document snapshot. Keep Back/Forward live
    // and the grid hittable throughout; the direction belongs to this surface alone.
    const area = document.getElementById('grid-area');
    const still = reduced.matches || document.hidden || !area?.animate;
    const expressive = !still && !!window.AtelierMotion?.isExpressive?.();
    let currentX = null;
    let currentScale = null;
    if (!still && movement) {
      const cs = getComputedStyle(area);
      if (cs.translate && cs.translate !== 'none') currentX = parseFloat(cs.translate) || 0;
      if (cs.scale && cs.scale !== 'none') currentScale = parseFloat(cs.scale) || 1;
    }
    stopMovement();
    update();
    if (!area) return;
    area.dataset.libraryDirection = direction;
    if (still || !area.querySelector('.grid')) return;
    let animation;
    if (expressive && window.AtelierMotion?.springs?.frames) {
      const startX = currentX !== null ? currentX : (direction === 'back' ? -22 : 22);
      const startScale = currentScale !== null ? currentScale : 0.985;
      const frames = window.AtelierMotion.springs.frames(v => ({
        translate: `${(startX * (1 - v)).toFixed(2)}px 0`,
        scale: (startScale + (1 - startScale) * v).toFixed(4),
      }), {preset: 'snappy', steps: 20});
      animation = movement = area.animate(frames, {duration: 260, easing: 'linear'});
      if (from !== null && from !== undefined && from !== to) waveCards(area);
    } else {
      const start = direction === 'back' ? '-6px 0' : '6px 0';
      const frames = [{translate:start}, {translate:'0 0'}];
      if (currentX !== null) frames.unshift({translate:`${currentX}px 0`});
      animation = movement = area.animate(frames, {
        duration:window.AtelierMotion?.fastMs || 120,
        easing:window.AtelierMotion?.ease?.standard || 'cubic-bezier(.2,0,0,1)',
      });
    }
    const clear = () => { if (movement === animation) movement = null; };
    animation.finished.then(clear, clear);
  }

  // The editor remembers its card so closing hands focus back to it.
  function openEditor(overlay, path) {
    const card = cardFor(path);
    origins.set(overlay, {path, card, project:window.atelierProject?.()});
    overlay.classList.add('active');
    if (overlay.id === 'material-overlay') window.AtelierNorthContinuity?.fromCard(overlay, card);
    else if (window.AtelierMotion?.isExpressive?.()) window.AtelierFoley?.pop?.();
    return Promise.resolve();
  }
  function closeEditor(overlay) {
    const origin = origins.get(overlay);
    let card = null;
    if (origin?.path && origin.project === window.atelierProject?.()) {
      if (origin.card?.isConnected && origin.card.dataset.libraryPath === origin.path) card = origin.card;
      else {
        const matches = [...document.querySelectorAll('#grid-area .card')]
          .filter(entry => entry.dataset.libraryPath === origin.path && visible(entry));
        if (matches.length === 1) card = matches[0];
      }
    }
    const wasOpen = overlay.classList.contains('active');
    origins.delete(overlay);
    if (overlay.id === 'material-overlay') {
      window.AtelierNorthContinuity?.stop(overlay.querySelector('.mat-modal'));
      delete overlay.dataset.northOpen;
    }
    overlay.classList.remove('active');
    if (visible(card)) {
      card.focus({preventScroll:true});
      const rect = card.getBoundingClientRect();
      const grid = card.closest('#grid-area')?.getBoundingClientRect();
      if (wasOpen && document.activeElement === card && grid &&
          rect.bottom > Math.max(0, grid.top) && rect.top < Math.min(innerHeight, grid.bottom) &&
          rect.right > Math.max(0, grid.left) && rect.left < Math.min(innerWidth, grid.right))
        window.AtelierAIMotion?.pulseClass(card, 'is-editor-focus-return', 240);
    }
  }
  // A menu unfolds out of the edge at its pointer or button: downwards, or upwards when it had to flip above.
  function menu(el, x, y) {
    const edge = el.getBoundingClientRect().top < y - 1 ? 'bottom' : 'top';
    el.dataset.unfoldEdge = edge;
    window.AtelierMotion?.unfold?.(el, edge, AtelierMotion.fastMs);
  }
  reduced.addEventListener('change', () => { if (reduced.matches) stopMovement(); });
  document.addEventListener('visibilitychange', () => { if (document.hidden) stopMovement(); });
  window.addEventListener('pagehide', stopMovement);
  window.AtelierContinuity = Object.freeze({banner, library, openEditor, closeEditor, menu});
})();
