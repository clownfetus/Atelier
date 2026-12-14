// Presentation only: navigation, shared elements and optional editor transitions.
(() => {
  'use strict';
  const reduced = (window.AtelierMotionPolicy?.query() || matchMedia('(prefers-reduced-motion: reduce)'));
  let active = null;
  let bannerArgs = null;
  const origins = new WeakMap();
  const cardFor = path => [...document.querySelectorAll('#grid-area .card')]
    .find(card => card.dataset.libraryPath === path);
  const visible = el => el?.isConnected && el.getClientRects().length;
  function animate(el, frames, duration = 160, easing = window.AtelierMotion?.ease?.standard || 'cubic-bezier(.2,0,0,1)') {
    if (!el || reduced.matches) return;
    if (window.AtelierMotion?.polish) {
      const motion = window.AtelierMotion.polish.mount(el,{frames,duration,easing,state:'playing'});
      motion.finished.catch(() => {}).finally(() => motion.destroy()); return motion;
    }
    try { return el.animate(frames, {duration, easing}); } catch (_) {}
  }
  async function transition(update, before, after, fallback) {
    // Several input events can be waiting on the same owner. Each must acquire
    // the surface again after its predecessor has restored the original names.
    while (active) {
      active.skipTransition();
      await active.finished;
    }
    if (!document.startViewTransition || reduced.matches || document.hidden) {
      update();
      if (!reduced.matches && !document.hidden) fallback?.();
      return;
    }
    const cleanup = [];
    const name = (el, value) => {
      if (!visible(el)) return;
      const previous = el.style.viewTransitionName;
      el.style.viewTransitionName = value;
      cleanup.push(() => { el.style.viewTransitionName = previous; });
    };
    // The same banner or grid can be named on both sides of an update.
    const release = () => cleanup.reverse().forEach(fn => fn());
    let current, updated = false, interrupted = false;
    const commit = () => {
      if (updated) return;
      updated = true;
      const ready = update();
      after?.(name);
      return ready;
    };
    try {
      before?.(name);
      current = document.startViewTransition(commit);
    } catch (_) {
      release();
      if (!updated) update();
      fallback?.();
      return;
    }
    const owner = {
      skipTransition() {
        if (!interrupted) current.skipTransition();
        interrupted = true;
      },
      finished: Promise.all([
        current.ready.then(() => null, error => error),
        current.finished.then(() => true, () => false),
      ]).then(([failure, committed]) => {
        release();
        active = null;
        if (failure && failure.name !== 'AbortError' && committed && !interrupted &&
            !reduced.matches && !document.hidden) fallback?.();
      }),
    };
    active = owner;
    await current.updateCallbackDone;
  }

  // Read just the outer strips of the displayed artwork, ignoring transparent padding.
  function bannerEdgeColours(image) {
    try {
      const canvas = document.createElement('canvas');
      canvas.width = 48; canvas.height = 16;
      const ctx = canvas.getContext('2d');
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
    const showNameplate = on => { image.classList.toggle('nameplate', on); host.classList.toggle('has-nameplate', on); };
    let sourceIndex = 0;
    const nextSource = () => { showNameplate(sourceIndex < plates.length); image.src = bannerSources[sourceIndex++]; };
    image.onload = () => { if(current()&&image.isConnected){
      host.classList.add('has-art');
      setBannerEdges(bannerEdgeColours(image));
      if (!identityColoured) window.AtelierPolish?.artwork(image);
    } };
    image.onerror = () => {
      if(!current()||!image.isConnected)return;
      setBannerEdges();
      if (sourceIndex < bannerSources.length) { nextSource(); return; }
      host.classList.remove('has-art'); image.remove();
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
    host.append(image, text);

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
    // Shared-element snapshots wait only for decoding an image already on screen.
    if (preloaded && image.decode) return image.decode().catch(()=>{});
  }
  window.addEventListener('atelier:catalogue-updated',()=>{if(bannerArgs)banner(...bannerArgs);});
  window.addEventListener('atelier:identities-updated',()=>{if(bannerArgs)banner(...bannerArgs);});

  function library(from, to, direction, update) {
    const source = cardFor(to);
    const sourceLabel = source?.querySelector('.card-name');
    const banner = document.getElementById('library-hero');
    const gridSurface = () => {
      const grid = document.querySelector('#grid-area > .grid');
      return grid?.classList.contains('library-window') ? grid.parentElement : grid;
    };
    document.documentElement.dataset.libraryDirection = direction;
    // The banner enters and leaves on its own. Morphing the square card portrait into the wide
    // story art zoomed and stretched two different pictures into each other.
    return transition(update, name => {
      name(gridSurface(), 'atelier-grid');
      name(direction === 'back' ? document.querySelector('#breadcrumbs > :last-child') : sourceLabel, 'atelier-folder-name');
      name(banner, 'atelier-banner');
    }, name => {
      name(gridSurface(), 'atelier-grid');
      name(direction === 'back' ? cardFor(from)?.querySelector('.card-name') : sourceLabel && document.querySelector('#breadcrumbs > :last-child'), 'atelier-folder-name');
      name(banner, 'atelier-banner');
    }, () => {
      const grid = gridSurface();
      // Without view transitions the new grid still opens out of the side you're travelling from (P4b.7).
      const back = direction === 'back';
      animate(grid, [{clipPath: back ? 'inset(0 100% 0 0)' : 'inset(0 0 0 100%)', translate: `${back ? -6 : 6}px 0`}, {clipPath: 'inset(0)', translate: '0 0'}],
        window.AtelierMotion?.unfoldMs || 280, window.AtelierMotion?.ease?.unfold);
    });
  }

  // The material, curve and VFX editors are dialogs: they unfold out of their centre line and fold back like
  // every other (continuity.css, P4b.7). The old card-to-panel morph cross-faded the card into the panel, a fade.
  // The editor remembers its card so closing hands focus back to it.
  function openEditor(overlay, path) {
    origins.set(overlay, {path});
    overlay.classList.add('active');
    return Promise.resolve();
  }
  function closeEditor(overlay) {
    const card = cardFor(origins.get(overlay)?.path);
    overlay.classList.remove('active');
    if (visible(card)) card.focus({preventScroll:true});
  }
  // A menu unfolds out of the edge at its pointer or button: downwards, or upwards when it had to flip above.
  function menu(el, x, y) {
    const edge = el.getBoundingClientRect().top < y - 1 ? 'bottom' : 'top';
    el.dataset.unfoldEdge = edge;
    window.AtelierMotion?.unfold?.(el, edge);
  }
  reduced.addEventListener('change', () => { if (reduced.matches) active?.skipTransition(); });
  window.AtelierContinuity = Object.freeze({banner, library, openEditor, closeEditor, menu});
})();
