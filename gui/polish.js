// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Truthful, optional presentation. Every transient effect owns a disposable mount.
(() => {
  'use strict';
  const reduced = () => document.documentElement?.dataset?.palette === 'contrast' ||
    (window.AtelierMotionPolicy?.query() || matchMedia('(prefers-reduced-motion: reduce)')).matches;
  const mounts = new Map();
  const seating = new Map();
  const drains = new Set();
  const clearDrains = () => { for (const dispose of [...drains]) dispose(); };
  function mount(host, {frames = [], duration = 160, state = 'idle', easing = window.AtelierMotion.ease.standard} = {}) {
    mounts.get(host)?.destroy(); let animation = null, destroyed = false;
    const instance = {
      get finished() { return animation?.finished || Promise.resolve(); },
      setState(value) {
        if (destroyed) return;
        state = value; host.dataset.polishState = value; animation?.cancel();
        if (frames.length && !reduced() && !document.hidden) {
          try { animation = host.animate(frames, {duration, easing}); } catch (_) {}
        }
      },
      destroy() { if (destroyed) return; destroyed = true; animation?.cancel(); mounts.delete(host); delete host.dataset.polishState; },
    };
    mounts.set(host, instance); instance.setState(state); return instance;
  }
  const removals = new MutationObserver(() => {
    for (const [host, instance] of mounts) if (!host.isConnected) instance.destroy();
    for (const [row, dispose] of seating) if (!row.isConnected) dispose();
  });
  removals.observe(document.documentElement, {childList:true, subtree:true});
  const play = (host, frames, duration = 160, easing = window.AtelierMotion.ease.standard) => {
    const instance = mount(host, {frames,duration,easing,state:'playing'});
    setTimeout(() => instance.destroy(), duration + 20); return instance;
  };
  window.AtelierMotion ||= {}; window.AtelierMotion.polish = Object.freeze({mount});
  const cutPolishPolicy = () => {
    if (reduced()) {
      for (const instance of [...mounts.values()]) instance.destroy();
      clearDrains();
    } else if (!window.AtelierMotionPolicy?.allows?.(1)) {
      clearDrains();
    }
    if (!window.AtelierMotion?.isExpressive?.()) clearAllConfirms();
  };
  const policyObs = new MutationObserver(cutPolishPolicy);
  policyObs.observe(document.documentElement, {attributes: true, attributeFilter: ['data-palette', 'data-motion-mode']});
  window.addEventListener('atelier:inks', cutPolishPolicy);
  window.AtelierMotionPolicy?.query().addEventListener('change', cutPolishPolicy);
  document.addEventListener('visibilitychange',()=>{if(document.hidden){clearDrains();for(const instance of [...mounts.values()])instance.destroy();}});
  window.addEventListener('pagehide',()=>{clearDrains();policyObs.disconnect();});
  window.addEventListener('pagehide', () => { removals.disconnect(); for (const instance of [...mounts.values()]) instance.destroy(); });

  function count(host, value) {
    if (!host) return;
    const text = String(value), previous = host.textContent;
    if (text === previous) return;
    const prevNum = parseFloat(previous?.match(/-?\d+(?:\.\d+)?/)?.[0] ?? '');
    const nextNum = parseFloat(text.match(/-?\d+(?:\.\d+)?/)?.[0] ?? '');
    const rollingDown = Number.isFinite(prevNum) && Number.isFinite(nextNum) && nextNum < prevNum;
    const animateDigits = !reduced() && !document.hidden;
    host.replaceChildren(); host.classList.add('rolling-count');
    [...text].forEach((digit,index) => {
      if (!/\d/.test(digit)) { host.append(document.createTextNode(digit)); return; }
      const slot = document.createElement('span'); slot.className = 'rolling-digit'; slot.textContent = digit;
      if (animateDigits && previous && previous[index] !== digit && /\d/.test(previous[index] || '')) {
        slot.dataset.previous = previous[index];
        slot.classList.add('rolling-change');
        if (rollingDown) slot.classList.add('rolling-down');
        setTimeout(() => { delete slot.dataset.previous; slot.classList.remove('rolling-change', 'rolling-down'); }, 350);
      }
      host.append(slot);
    });
  }
  function samplePalette(image) {
    if (!image?.complete || !image.naturalWidth) return [];
    try {
      const canvas = document.createElement('canvas'); canvas.width = canvas.height = 16;
      const ctx = canvas.getContext('2d', {willReadFrequently:true}); ctx.drawImage(image,0,0,16,16);
      const data = ctx.getImageData(0,0,16,16).data, buckets = new Map();
      for (let i=0;i<data.length;i+=4) {
        if (data[i+3]<128 || Math.max(...data.slice(i,i+3))<35 || Math.min(...data.slice(i,i+3))>235) continue;
        const key = [data[i],data[i+1],data[i+2]].map(n=>Math.round(n/32)*32).map(n=>Math.min(255,n));
        const color = '#'+key.map(n=>n.toString(16).padStart(2,'0')).join(''); buckets.set(color,(buckets.get(color)||0)+1);
      }
      return [...buckets].sort((a,b)=>b[1]-a[1]).map(([color])=>color).slice(0,8);
    } catch (_) { return []; }
  }
  function sample(image) { return samplePalette(image)[0] || null; }
  // The colour a costume or hero reads as: the hue with the most strong colour in it, rather than the
  // most common pixel (often skin, hair or a grey suit). Falls back to sample() for grey artwork.
  function accent(image) {
    if (!image?.complete || !image.naturalWidth) return null;
    try {
      const size = 24, canvas = document.createElement('canvas'); canvas.width = canvas.height = size;
      const ctx = canvas.getContext('2d', {willReadFrequently:true}); ctx.drawImage(image,0,0,size,size);
      const data = ctx.getImageData(0,0,size,size).data, bins = Array.from({length:12}, () => [0,0,0,0]);
      for (let i=0;i<data.length;i+=4) {
        if (data[i+3]<128) continue;
        const [r,g,b] = [data[i],data[i+1],data[i+2]].map(n=>n/255), max = Math.max(r,g,b), min = Math.min(r,g,b), d = max-min, l = (max+min)/2;
        if (!d || l<.12 || l>.9) continue;
        const hue = (max===r ? ((g-b)/d+6)%6 : max===g ? (b-r)/d+2 : (r-g)/d+4)*60, chroma = 1-Math.abs(2*l-1);
        // Saturation alone overvalues dark blonde hair and skin. Chroma gives stronger costume
        // colours enough weight to survive a larger, muted area without favouring a fixed hue.
        const weight = (d/chroma)**2*d*d, bin = bins[Math.floor(((hue+15)%360)/30)];  // Reds sit in one bin.
        bin[0]+=weight; bin[1]+=data[i]*weight; bin[2]+=data[i+1]*weight; bin[3]+=data[i+2]*weight;
      }
      const best = bins.reduce((a,b)=>b[0]>a[0]?b:a);
      if (best[0]<.15) return sample(image);
      return '#'+best.slice(1).map(n=>Math.round(n/best[0]).toString(16).padStart(2,'0')).join('');
    } catch (_) { return null; }
  }
  function artwork(image) {
    const colors=samplePalette(image), pigment=accent(image) || colors[0] || null;
    window.dispatchEvent(new CustomEvent('atelier:artwork', {detail:{accent:pigment,colors}}));
    let loader = pigment || '#accbff';
    const rgb = loader.slice(1).match(/../g).map(n=>parseInt(n,16));
    const luminance = values => values.map(n=>n/255).map(n=>n<=.04045?n/12.92:((n+.055)/1.055)**2.4).reduce((n,v,i)=>n+v*[.2126,.7152,.0722][i],0);
    for (let step=0;step<=100;step++) {
      const values=rgb.map(n=>Math.round(n+(255-n)*step/100));
      if ((luminance(values)+.05)/(luminance([20,22,27])+.05)>=4.5) {loader='#'+values.map(n=>n.toString(16).padStart(2,'0')).join('');break;}
    }
    document.documentElement.style.setProperty('--skin-loader-accent', loader);
  }
  // Pins, workspace slots and activity rows still seat their pieces. Saved edits use the tray cue.
  function seat(row, fresh, {thumb = row.querySelector('.sb-thumb'), parts = row.querySelectorAll(':scope > .sb-info, :scope > .sb-check, :scope > .sb-clear'), horizontal = false, art = thumb?.firstElementChild || thumb} = {}) {
    seating.get(row)?.();
    const curves = window.AtelierMotion?.assembly?.curves;
    if (!curves || !thumb || typeof row.animate !== 'function' || reduced() || document.hidden || !row.getClientRects().length) return;
    const squash = window.AtelierMotionPolicy?.allows(3) !== false;
    const bouncy = getComputedStyle(document.documentElement).getPropertyValue('--spring-bouncy').trim() || curves.recoil;
    const lead = fresh ? 450 : 35, T = lead + 360 + (squash ? 60 : 0), at = ms => ms / T;
    const run = (el, frames) => el.animate(frames, {duration: T, fill: 'backwards'});
    // The library sits to one side of the tray; the piece travels from it.
    const grid = document.getElementById('grid-area')?.getBoundingClientRect(), box = row.getBoundingClientRect();
    const s = grid && grid.width && grid.left > box.left ? -1 : 1;
    const x = v => v ? `translateX(${v}px)` : 'translateX(0px)';
    const travel = [
      ...(fresh ? [{offset: 0, transform: x(-s * 128), easing: curves.move},
        {offset: at(340), transform: x(-s * 16), easing: curves.out}]
        : [{offset: 0, transform: x(-s * 3), easing: curves.out}]),
      {offset: at(lead), transform: x(0), easing: curves.snap},
      {offset: at(lead + 82), transform: x(s * 5), easing: bouncy},
      {offset: at(lead + 205), transform: x(-s * 1.6), easing: curves.rest},
      {offset: at(lead + 340), transform: x(0)}, ...(T > lead + 340 ? [{offset: 1, transform: x(0)}] : [])];
    const animations = [run(thumb, travel)];
    if (squash) {
      const hit = at(lead + 82);
      animations.push(art.animate([
        {offset: 0, transform: 'scale(1, 1)'},
        {offset: hit, transform: 'scale(1, 1)'},
        {offset: Math.min(1, hit + 0.001), transform: 'scale(0.80, 1.24)', easing: curves.punchBack},
        {offset: Math.min(1, at(lead + 230)), transform: 'scale(1.06, 0.95)', easing: curves.rest},
        {offset: Math.min(1, at(lead + 390)), transform: 'scale(1, 1)'},
        ...(at(lead + 390) < 1 ? [{offset: 1, transform: 'scale(1, 1)'}] : []),
      ], {duration: T}));
    }
    if (fresh) {
      const cs = getComputedStyle(row), h = box.height + 'px';
      // The opening slot carries the rows below down itself, so their slide from sidebarAfter would double it.
      for (const other of row.closest('#sidebar-list')?.querySelectorAll('.sb-item') || []) {
        if (row.compareDocumentPosition(other) & Node.DOCUMENT_POSITION_FOLLOWING) mounts.get(other)?.destroy();
      }
      row.style.overflow = 'hidden';
      const closed = horizontal ? {flexBasis: '0px', minWidth: '0px', paddingLeft: '0px', paddingRight: '0px'}
        : {height: '0px', paddingTop: '0px', paddingBottom: '0px'};
      const open = horizontal ? {flexBasis: cs.flexBasis, minWidth: '0px', paddingLeft: cs.paddingLeft, paddingRight: cs.paddingRight}
        : {height: h, paddingTop: cs.paddingTop, paddingBottom: cs.paddingBottom};
      animations.push(run(row, [{offset: 0, ...closed, easing: curves.move}, {offset: at(340), ...open}, {offset: 1, ...open}]));
      // Crisp text wipe revealed from the impact edge (no fade).
      for (const part of parts) {
        animations.push(run(part, [
          {offset: 0, clipPath: 'inset(0 100% 0 0)'},
          {offset: at(515), clipPath: 'inset(0 100% 0 0)', easing: curves.out},
          {offset: Math.min(1, at(740)), clipPath: 'inset(0 0% 0 0)'},
          ...(at(740) < 1 ? [{offset: 1, clipPath: 'inset(0 0% 0 0)'}] : []),
        ]));
      }
    }
    let done = false;
    const foleyTimer = squash ? setTimeout(() => window.AtelierFoley?.seat?.(), lead + 82) : 0;
    const dispose = () => {
      if (done) return; done = true;
      clearTimeout(foleyTimer);
      for (const animation of animations) animation.cancel();
      row.style.overflow = ''; seating.delete(row); drains.delete(dispose);
    };
    seating.set(row, dispose); drains.add(dispose);
    Promise.all(animations.map(a => a.finished)).then(dispose, dispose);
  }

  // Coordinated recoil for a landing asset-handoff flight on .sb-item, .workspace-slot, or summary strip.
  function catchBounce(row) {
    if (!row?.isConnected || typeof row.animate !== 'function') return;
    if (window.AtelierMotion?.isExpressive ? !window.AtelierMotion.isExpressive() : (reduced() || document.hidden)) return;
    if (!row.getClientRects().length) return;
    const isRow = row.matches?.('.sb-item, .workspace-slot');
    const thumb = isRow ? row.querySelector('.sb-thumb, .workspace-slot-visual') : null;
    const grid = document.getElementById('grid-area')?.getBoundingClientRect();
    const box = row.getBoundingClientRect();
    const dir = grid && grid.width && grid.left > box.left ? -1 : 1;
    const segEase = 'cubic-bezier(0.22, 1, 0.36, 1)';
    const rowFrames = [
      {transform: 'translate3d(0px, 0px, 0px) scale(1, 1)', offset: 0, easing: segEase},
      {transform: `translate3d(${dir * 4}px, 0px, 0px) scale(1.03, 0.97)`, offset: 0.28, easing: segEase},
      {transform: `translate3d(${-dir * 1.2}px, 0px, 0px) scale(0.99, 1.01)`, offset: 0.64, easing: segEase},
      {transform: 'translate3d(0px, 0px, 0px) scale(1, 1)', offset: 1},
    ];
    if (window.AtelierMotion?.animate) {
      window.AtelierMotion.animate(row, rowFrames, {duration: 360, easing: 'linear'}, 'catch-bounce');
      if (thumb) {
        window.AtelierMotion.animate(thumb, [
          {transform: 'scale(1, 1)', offset: 0, easing: segEase},
          {transform: 'scale(0.80, 1.24)', offset: 0.22, easing: segEase},
          {transform: 'scale(1.08, 0.94)', offset: 0.56, easing: segEase},
          {transform: 'scale(1, 1)', offset: 1},
        ], {duration: 380, easing: 'linear'}, 'catch-thumb');
      }
    } else {
      row.animate(rowFrames, {duration: 360, easing: 'linear'});
    }
  }
  // A removed slot leaves the live controls immediately; its inert copy completes the tray's fold.
  // Callers keep the disposer so a project switch, filter or Undo can clear an old departure.
  function foldAway(row, rect, view, bounds = null) {
    if (!row || !rect?.width || !rect.height || reduced() || document.hidden || typeof row.animate !== 'function') return () => {};
    const foldMs = AtelierMotion.foldMs || 190, copy = row.cloneNode(true);
    copy.classList.add('polish-ghost'); copy.inert = true; copy.setAttribute('aria-hidden', 'true');
    for (const node of [copy, ...copy.querySelectorAll('*')]) {
      for (const name of [...node.attributes].map(attribute => attribute.name))
        if (name === 'id' || name === 'name' || name.startsWith('data-')) node.removeAttribute(name);
    }
    copy.querySelectorAll('.swatch-wipe').forEach(node => node.remove());
    Object.assign(copy.style, {left: rect.x+'px', top: rect.y+'px', width: rect.width+'px', height: rect.height+'px',
      margin: '0', overflow: 'hidden', clipPath: 'inset(0 100% 0 0)'});
    document.body.append(copy);
    // Fixed-position copies no longer inherit the tray's scroll clip.
    const top = bounds ? Math.max(0, bounds.top - rect.top) : 0;
    const bottom = bounds ? Math.max(0, rect.bottom - bounds.bottom) : 0;
    const animation = play(copy, [{clipPath: `inset(${top}px 0 ${bottom}px 0)`, translate: '0 0'},
      {clipPath: `inset(${top}px 100% ${bottom}px 0)`, translate: '-6px 0'}], foldMs, AtelierMotion.ease.exit);
    const watch = view && new MutationObserver(() => { if (view.hidden) dispose(); });
    const dispose = () => { clearTimeout(timer); watch?.disconnect(); animation?.destroy(); copy.remove(); drains.delete(dispose); };
    const timer = setTimeout(dispose, foldMs+20); drains.add(dispose);
    watch?.observe(view, {attributes: true, attributeFilter: ['hidden']});
    return dispose;
  }
  function fly(path) {
    window.AtelierAIMotion?.trayUpdate(path);
  }
  // A changed texture opens downwards over the old one from its top edge (P4b.7): the old copy's top edge
  // folds down out of the way. Nothing is blended, so every pixel on screen is one picture or the other.
  function swapImage(image, src) {
    const parent = image.parentElement;
    if (reduced() || document.hidden || !parent || !image.naturalWidth || window.AtelierMotionPolicy?.allows(1) === false) { image.src = src; return; }
    parent.querySelector(':scope > .image-swap')?.remove();
    const old = image.cloneNode(false);
    old.removeAttribute('id');
    for (const name of [...old.attributes]) if (name.name.startsWith('data-')) old.removeAttribute(name.name);
    old.classList.add('image-swap'); old.alt = ''; old.setAttribute('aria-hidden', 'true');
    Object.assign(old.style, {position:'absolute', left:image.offsetLeft+'px', top:image.offsetTop+'px', width:image.offsetWidth+'px', height:image.offsetHeight+'px', pointerEvents:'none'});
    parent.append(old);
    const done = () => { image.removeEventListener('load', fade); image.removeEventListener('error', done); clearTimeout(timer); old.remove(); };
    const fade = () => {
      clearTimeout(timer); image.removeEventListener('error', done);
      if (!old.isConnected) return;
      window.AtelierMotion?.registerFlash?.(parent);
      window.AtelierFoley?.texture?.();
      try { old.animate([{clipPath:'inset(0 0 0 0)'},{clipPath:'inset(100% 0 0 0)'}],{duration:AtelierMotion.unfoldMs||280,easing:AtelierMotion.ease?.unfold||'cubic-bezier(.16,1,.3,1)',fill:'forwards'}).finished.catch(()=>{}).finally(()=>old.remove()); }
      catch (_) { old.remove(); }
    };
    const timer = setTimeout(done, 8000);
    image.addEventListener('load', fade, {once:true});
    image.addEventListener('error', done, {once:true});
    image.src = src;
  }
  let trayProject, trayKeys, trayRevision = 0, lastFold;
  const trayDepartures = [];
  const trayKey = (type, path) => (path ? (type || '') + '\u0000' + path : '');
  const trayRowKey = row => trayKey(row.dataset.fileType, row.dataset.gameRel);
  function sidebarBefore(list, existing, assets, project, {filterOnly, ready} = {}) {
    const revision = ++trayRevision;
    const live = new Set(Object.values(assets).map(item => trayKey(item.file_type, item.game_rel)).filter(Boolean));
    const prior = trayProject === project && trayKeys;
    if (!filterOnly) {
      trayProject = project;
      trayKeys = ready ? live : null;
    }
    const arrived = prior && [...live].filter(key => !prior.has(key));
    const removed = prior && [...prior].filter(key => !live.has(key));
    const undoing = arrived?.length && lastFold?.project === project &&
      lastFold.until > performance.now() && arrived.includes(lastFold.key);
    const release = () => { for (const dispose of trayDepartures.splice(0)) dispose(); };
    if (filterOnly || !ready || !prior || !existing.size || !(arrived.length || removed.length)) {
      release();
      return null;
    }
    // Sample visual positions before cancelling an in-flight reflow so a
    // later real edit can retarget from the current pose, not from stale rows.
    const gone = new Set(removed), bounds = list.getBoundingClientRect(), rows = [];
    const focused = document.activeElement?.closest('.sb-item'), scroll = list.scrollTop;
    if (bounds.height) for (const row of existing.values()) {
      const rect = row.getBoundingClientRect();
      if (rect.top >= bounds.bottom) break;
      if (rect.bottom > bounds.top && rect.top < bounds.bottom) {
        const key = trayRowKey(row);
        rows.push({key, row, rect, removed: gone.has(key)});
      }
    }
    release();
    return rows.length ? {revision, bounds, rows, project, undoing, scroll, focused,
      singleRemoval: removed.length === 1 && !arrived.length, bulk: removed.length + arrived.length > 1} : null;
  }
  function sidebarAfter(previous, list) {
    if (!previous || previous.revision !== trayRevision || !list.getClientRects().length) return;
    const current = new Map();
    for (const row of list.querySelectorAll('.sb-item')) {
      const key = trayRowKey(row);
      if (key) current.set(key, current.has(key) ? null : row);
    }
    const survivors = previous.rows.flatMap(entry => {
      const next = !entry.removed && current.get(entry.key);
      return next ? [{entry, next}] : [];
    });
    // Preserve what the user is reading, not a stale pixel offset. At the
    // top, leave the new first edit visible. Do this even when motion is Off.
    const anchor = previous.scroll > 0 &&
      (survivors.find(({entry}) => entry.row === previous.focused) || survivors[0]);
    if (anchor) {
      const oldOffset = anchor.entry.rect.top - previous.bounds.top;
      const align = () => {
        const frame = list.getBoundingClientRect();
        // Rects are in display pixels; scrollTop is in the box's layout units.
        const scale = list.offsetHeight ? frame.height / list.offsetHeight : 1;
        const displacement = anchor.next.getBoundingClientRect().top - frame.top - oldOffset;
        if (Math.abs(displacement) >= 1) list.scrollTop += displacement / (scale || 1);
      };
      align();
      const scroll = list.scrollTop, focus = document.activeElement;
      // The browser can apply focus-related scroll after rebuilding a flex
      // list. Check once before the next paint, never against a later input.
      requestAnimationFrame(() => {
        if (previous.revision === trayRevision && anchor.next.isConnected &&
            list.scrollTop === scroll && document.activeElement === focus) align();
      });
    }
    if (previous.undoing || reduced() || document.hidden) return;
    const departure = previous.singleRemoval && previous.rows.find(entry => entry.removed);
    if (!departure && window.AtelierMotionPolicy?.allows(3) === false) return;
    const foldMs = AtelierMotion.foldMs || 190;
    // A single real removal retains the original fold. A batch and a real
    // insertion only settle their visible surviving rows, never the whole list.
    const moves = [];
    for (const {entry, next} of survivors) {
      if (next === anchor?.next) continue;
      const rect = next.getBoundingClientRect();
      if (rect.bottom <= previous.bounds.top || rect.top >= previous.bounds.bottom) continue;
      const dy = entry.rect.top - rect.top;
      if (Math.abs(dy) < 1) continue;
      const offset = previous.bulk ? Math.max(-24, Math.min(24, dy)) : dy;
      moves.push([next, offset]);
      if (moves.length === 8) break;
    }
    for (const [row, dy] of moves) {
      const start = {transform:`translateY(${dy}px)`};
      const end = {transform:'none'};
      const motion = departure
        ? play(row, [start, {...start, offset:.5, easing:AtelierMotion.assembly?.curves?.move || 'ease-in-out'}, end], foldMs * 2, 'linear')
        : play(row, [start, end], 180);
      trayDepartures.push(motion.destroy);
    }
    if (departure) {
      lastFold = {key:departure.key, project:previous.project, until:performance.now() + foldMs * 2};
      trayDepartures.push(foldAway(departure.row, departure.rect, list.closest('#body'), previous.bounds));
    }
  }
  // A dismissed toast leaves its slot at once, so the live region, collation and the stack stay truthful,
  // while the same element folds back down into its bottom edge (150 ms, no fade) in an inert layer. Off removes it outright.
  function leave(el, done) {
    if (!el?.isConnected || reduced() || document.hidden || typeof el.animate !== 'function') { done(); return; }
    if (el.parentElement?.id==='toast-exit-layer') return; // Already leaving; the first exit removes it.
    let finished=false; const finish=()=>{ if (finished) return; finished=true; done(); };
    try {
      const rect=el.getBoundingClientRect(), area=document.getElementById('toast-area');
      let layer=document.getElementById('toast-exit-layer');
      if (!layer) {
        layer=document.createElement('div'); layer.id='toast-exit-layer'; layer.setAttribute('aria-hidden','true'); layer.inert=true;
        layer.style.cssText='position:fixed;inset:0;pointer-events:none;z-index:300';
        if (area) area.before(layer); else document.body.append(layer);
      }
      // Keep the caption ink while dropping the hooks that identify a live toast.
      el.style.borderLeftColor=getComputedStyle(el).borderLeftColor;
      el.classList.remove('toast-timed'); el.removeAttribute('role'); el.removeAttribute('aria-live'); delete el.dataset.operationState;
      Object.assign(el.style,{position:'fixed',left:rect.left+'px',top:rect.top+'px',width:rect.width+'px',margin:'0',animation:'none',pointerEvents:'none'});
      layer.append(el);
      AtelierMotion.fold(el,'bottom',finish);
    } catch (_) { finish(); }
  }
  function swatchesBefore() { return new Map([...document.querySelectorAll('#mat-body input[type=color]')].map(node=>[node.id,node.value])); }
  function swatchesAfter(previous, colors=[]) {
    for (const node of document.querySelectorAll('#mat-body input[type=color]')) {
      const index=Number(node.id.replace('matsw','')), value=colors[index];
      const parent=node.parentElement;
      if (value) {
        parent.style.setProperty('--swatch-color',node.value); parent.style.setProperty('--swatch-alpha',value.rgba[3] ?? 1);
        node.style.boxShadow='none';
        parent.querySelector('.hdr-ring')?.remove();
        if(value.inten>1){
          const ring=document.createElement('span');ring.className='hdr-ring';ring.setAttribute('aria-hidden','true');
          parent.style.setProperty('--hdr-radius',Math.min(7,2+Math.log2(value.inten)*1.5)+'px');
          const count=Math.min(5,Math.ceil(Math.log2(value.inten))+1);
          for(let i=0;i<count;i++){const bubble=document.createElement('i'),angle=(i/count)*Math.PI*2; bubble.style.left=(50+50*Math.cos(angle))+'%';bubble.style.top=(50+50*Math.sin(angle))+'%';ring.append(bubble);}parent.append(ring);
        }
        node.style.opacity = String(Math.max(0, Math.min(1,value.rgba[3] ?? 1)));
        node.title=`${value.name} · intensity ${+(value.inten||1).toFixed(2)} · alpha ${+(value.rgba[3]??1).toFixed(2)}`;
      }
      const old=previous?.get(node.id); if (!old || old===node.value || reduced()) continue;
      const wipe=document.createElement('span'); wipe.className='swatch-wipe'; wipe.style.background=old; parent.append(wipe);
      play(wipe,[{clipPath:'inset(0 0 0 0)'},{clipPath:'inset(0 0 0 100%)'}],120); setTimeout(()=>wipe.remove(),140);
    }
  }
  function empty(host, title, description='', {hop = true} = {}) {
    host.classList.add('polish-empty');
    const art=document.createElementNS('http://www.w3.org/2000/svg','svg'); art.setAttribute('viewBox','0 0 96 64'); art.setAttribute('aria-hidden','true');
    art.innerHTML='<path d="M12 18h23l9 8h40v28H12Z M12 42h72 M25 18V9h44v17 M34 18h26 M42 32h12 M48 26v12" fill="none" stroke="currentColor" stroke-width="1.5"/>';
    const text=document.createElement('strong'); text.textContent=title;
    const detail=document.createElement('span'); detail.textContent=description;
    host.replaceChildren(art,text,detail);
    // The still glyph stands in for the outline drawing, which stays as the fallback.
    window.AtelierEmptyGlyph?.mount(host, 'info', {hop});
  }
  function importStart(items) {
    const host=document.getElementById('import-segments'); if (!host) return;
    host.replaceChildren(); host.setAttribute('aria-label',`${items.length} assets to import`);
    items.forEach(item=>{const segment=document.createElement('span'); segment.title=item.name; segment.dataset.path=item.game_rel; segment.dataset.state='pending'; host.append(segment);});
  }
  function importProgress(data) {
    const host=document.getElementById('import-segments'); if (!host) return;
    if (data.game_rel) {
      const segment=[...host.children].find(node=>node.dataset.path===data.game_rel);
      if (segment) segment.dataset.state=data.ok===false?'failed':'done';
    }
    if (data.done && Array.isArray(data.results)) {
      const success=new Set(data.results.map(item=>item.game_rel));
      for (const segment of host.children) if (success.has(segment.dataset.path)) segment.dataset.state='done'; else if (segment.dataset.state!=='done') segment.dataset.state='failed';
    }
  }
  let startupTimer, startupEnded=false;
  async function startup() {
    if (startupEnded) return;
    try {
      const data=await fetch('/api/startup_progress').then(r=>r.json());
      const label=document.getElementById('startup-label'), progress=document.getElementById('startup-progress');
      if (label) label.textContent=data.total ? `Reading container ${data.current} / ${data.total}` : data.stage==='ready'?'Library ready':'Opening your library…';
      if (progress) { if(data.total) {progress.max=data.total;progress.value=data.current;} else progress.removeAttribute('value'); }
      window.AtelierSurfaces?.startupProgress(data);
    } catch (_) { /* Startup errors remain visible in the normal library error state. */ }
    if (!startupEnded) startupTimer=setTimeout(startup,300);
  }
  function startupDone() { startupEnded=true; clearTimeout(startupTimer);window.AtelierSurfaces?.startupDone(); document.getElementById('startup-splash')?.remove(); }
  window.addEventListener('pagehide',()=>{startupEnded=true;clearTimeout(startupTimer);});
  function syncRange(input) {
    if (!(input instanceof HTMLInputElement) || input.type !== 'range') return;
    const min = Number(input.min || 0), max = Number(input.max || 100), val = Number(input.value || 0);
    const pct = max > min ? Math.max(0, Math.min(100, ((val - min) / (max - min)) * 100)) : 0;
    input.style.setProperty('--range-pct', pct.toFixed(2) + '%');
  }
  function syncRanges(root = document) {
    if (root instanceof HTMLInputElement && root.type === 'range') { syncRange(root); return; }
    root.querySelectorAll?.('input[type="range"]').forEach(syncRange);
  }
  document.addEventListener('input', event => syncRange(event.target), true);
  document.addEventListener('change', event => syncRange(event.target), true);
  const rangeObserver = new MutationObserver(records => {
    for (const record of records) {
      if (record.type === 'attributes') syncRange(record.target);
      else for (const node of record.addedNodes) if (node.nodeType === 1) syncRanges(node);
    }
  });
  rangeObserver.observe(document.documentElement, {childList: true, subtree: true, attributes: true, attributeFilter: ['value', 'min', 'max']});
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => syncRanges(), {once: true});
  else syncRanges();
  const rangeValueDesc = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
  if (rangeValueDesc?.set) {
    Object.defineProperty(HTMLInputElement.prototype, 'value', {
      configurable: true,
      get() { return rangeValueDesc.get.call(this); },
      set(next) { rangeValueDesc.set.call(this, next); if (this.type === 'range') syncRange(this); },
    });
  }
  const confirmStates = new WeakMap();
  const activeConfirms = new Set();
  function clearConfirm(btn) {
    const state = confirmStates.get(btn);
    if (!state) return;
    clearTimeout(state.timer);
    state.cleanupSparks?.();
    state.check?.remove();
    if (state.hiddenIcon) state.hiddenIcon.style.display = state.prevDisplay;
    if (state.changedPosition) btn.style.position = state.prevPosition;
    if (state.hadConfirmed) btn.dataset.confirmed = state.prevConfirmed;
    else delete btn.dataset.confirmed;
    confirmStates.delete(btn);
    activeConfirms.delete(btn);
  }
  function clearAllConfirms() {
    for (const btn of [...activeConfirms]) clearConfirm(btn);
  }
  function confirmAction(button) {
    if (!(button instanceof Element) || !button.isConnected) return;
    if (!window.AtelierMotion?.isExpressive?.()) return;
    clearConfirm(button);
    const existingIcon = button.querySelector(':scope > svg:not([data-confirm-check]), :scope > i[data-lucide]');
    const check = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    check.setAttribute('viewBox', '0 0 24 24');
    check.setAttribute('fill', 'none');
    check.setAttribute('stroke', 'currentColor');
    check.setAttribute('stroke-width', '2.8');
    check.setAttribute('stroke-linecap', 'round');
    check.setAttribute('stroke-linejoin', 'round');
    check.setAttribute('aria-hidden', 'true');
    check.dataset.confirmCheck = 'true';
    check.innerHTML = '<polyline points="20 6 9 17 4 12"></polyline>';
    const state = {
      hadConfirmed: button.hasAttribute('data-confirmed'),
      prevConfirmed: button.dataset.confirmed,
      hiddenIcon: null,
      prevDisplay: '',
      changedPosition: false,
      prevPosition: '',
      check,
      cleanupSparks: null,
      timer: 0,
    };
    button.dataset.confirmed = 'true';
    if (existingIcon) {
      const box = existingIcon.getBoundingClientRect();
      const size = Math.max(14, Math.min(22, Math.round(box.width || 16)));
      check.setAttribute('width', String(size));
      check.setAttribute('height', String(size));
      state.hiddenIcon = existingIcon;
      state.prevDisplay = existingIcon.style.display;
      existingIcon.style.display = 'none';
      existingIcon.before(check);
    } else {
      check.classList.add('is-badge');
      if (getComputedStyle(button).position === 'static') {
        state.changedPosition = true;
        state.prevPosition = button.style.position;
        button.style.position = 'relative';
      }
      button.append(check);
    }
    const rect = button.getBoundingClientRect();
    const iconRect = check.getBoundingClientRect();
    const cx = iconRect.width ? iconRect.left + iconRect.width / 2 : rect.left + rect.width / 2;
    const cy = iconRect.height ? iconRect.top + iconRect.height / 2 : rect.top + rect.height / 2;
    if (window.AtelierMotion?.springs?.frames) {
      const frames = window.AtelierMotion.springs.frames(v => ({
        transform: `scale(${(0.4 + 0.6 * v).toFixed(4)})`,
      }), {preset: 'bouncy', steps: 20});
      window.AtelierMotion.animate(check, frames, {duration: 360, easing: 'linear'}, 'confirm-pop');
    }
    state.cleanupSparks = window.AtelierMotion?.sparks?.burst?.({
      x: cx, y: cy, count: 4, radius: 22,
      colours: ['var(--status-complete, #419145)', 'var(--energy-emerald, #00C868)', 'var(--energy-sky, #69C9FF)', 'var(--energy-amber, #FFD014)'],
      host: button.closest('dialog[open]') || undefined,
    }) || null;
    window.AtelierFoley?.pop?.();
    state.timer = setTimeout(() => clearConfirm(button), 450);
    confirmStates.set(button, state);
    activeConfirms.add(button);
  }

  function nudge(target, direction = 'undo') {
    if (!(target instanceof Element) || !target.isConnected) return;
    if (!window.AtelierMotion?.isExpressive?.() || !window.AtelierMotion?.springs?.frames) return;
    const sign = direction === 'redo' ? 1 : -1;
    const frames = window.AtelierMotion.springs.frames(v => ({
      translate: `${(sign * 8 * (1 - v)).toFixed(2)}px 0`,
      scale: (0.97 + 0.03 * v).toFixed(4),
    }), {preset: 'snappy', steps: 18});
    window.AtelierMotion.animate(target, frames, {duration: 280, easing: 'linear'}, 'history-nudge');
    window.AtelierFoley?.pop?.();
  }

  const bannerStates = new WeakMap();
  const clearBannerState = banner => {
    const prev = bannerStates.get(banner);
    if (!prev) return;
    bannerStates.delete(banner);
    prev();
  };
  function bannerToggle(banner, visible) {
    if (!(banner instanceof Element)) return;
    const show = Boolean(visible);
    clearBannerState(banner);
    if (!window.AtelierMotion?.isExpressive?.()) {
      banner.hidden = !show;
      return;
    }
    if (show) {
      const wasHidden = banner.hidden;
      banner.hidden = false;
      if (wasHidden && banner.getClientRects().length && window.AtelierMotion?.springs?.frames) {
        const frames = window.AtelierMotion.springs.frames(v => ({
          clipPath: `inset(${Math.max(0, (1 - v) * 100).toFixed(1)}% -12px -12px -12px)`,
          translate: `0 ${((v - 1) * 100).toFixed(1)}%`,
        }), {preset: 'snappy', steps: 20});
        const anim = window.AtelierMotion.animate(banner, frames, {duration: 300, easing: 'linear'}, 'banner-toggle');
        if (anim) {
          const dispose = () => {
            if (bannerStates.get(banner) === dispose) bannerStates.delete(banner);
            drains.delete(dispose);
            try { anim.cancel(); } catch (_) {}
          };
          bannerStates.set(banner, dispose);
          drains.add(dispose);
          anim.finished.then(() => {
            if (bannerStates.get(banner) === dispose) bannerStates.delete(banner);
            drains.delete(dispose);
          }, dispose);
        }
      }
      return;
    }
    if (banner.hidden) return;
    const rect = banner.getBoundingClientRect();
    banner.hidden = true;
    if (!rect.width || !rect.height || typeof banner.animate !== 'function') return;
    const ghost = banner.cloneNode(true);
    ghost.hidden = false;
    ghost.inert = true;
    ghost.setAttribute('aria-hidden', 'true');
    ghost.dataset.bannerGhost = 'true';
    ghost.classList.remove('notice-banner');
    for (const node of [ghost, ...ghost.querySelectorAll('*')]) {
      for (const attr of [...node.attributes]) {
        if (attr.name === 'id' || attr.name === 'name' || attr.name === 'role' || attr.name.startsWith('aria-') || (node !== ghost && attr.name.startsWith('data-'))) {
          node.removeAttribute(attr.name);
        }
      }
    }
    const cs = getComputedStyle(banner);
    Object.assign(ghost.style, {
      position: 'fixed', left: `${rect.left}px`, top: `${rect.top}px`,
      width: `${rect.width}px`, height: `${rect.height}px`,
      margin: '0', display: cs.display, alignItems: cs.alignItems, gap: cs.gap,
      padding: cs.padding, background: cs.background, borderBottom: cs.borderBottom,
      color: cs.color, font: cs.font, overflow: 'hidden', pointerEvents: 'none',
      zIndex: 'calc(var(--studio-layer-float, 150) + 10)',
    });
    document.body.append(ghost);
    let anim = null, timer = 0, cleaned = false;
    const dispose = () => {
      if (cleaned) return;
      cleaned = true;
      clearTimeout(timer);
      if (bannerStates.get(banner) === dispose) bannerStates.delete(banner);
      drains.delete(dispose);
      try { anim?.cancel(); } catch (_) {}
      ghost.remove();
    };
    bannerStates.set(banner, dispose);
    drains.add(dispose);
    try {
      anim = ghost.animate([
        {clipPath: 'inset(0 0 0 0)', transform: 'translate3d(0, 0, 0)'},
        {clipPath: 'inset(0 0 100% 0)', transform: 'translate3d(0, -100%, 0)'},
      ], {duration: 160, easing: 'cubic-bezier(0.3, 0, 1, 1)', fill: 'forwards'});
      anim.finished.then(dispose, dispose);
      timer = setTimeout(dispose, 220);
    } catch (_) { dispose(); }
  }

  window.addEventListener('atelier:preferences', () => { if (!window.AtelierMotion?.isExpressive?.()) clearAllConfirms(); });
  document.addEventListener('visibilitychange', () => { if (document.hidden) clearAllConfirms(); });
  window.addEventListener('pagehide', clearAllConfirms);
  window.addEventListener('pagehide', () => { rangeObserver.disconnect(); });
  window.AtelierPolish=Object.freeze({count,sample,samplePalette,accent,artwork,fly,seat,catchBounce,foldAway,swapImage,sidebarBefore,sidebarAfter,swatchesBefore,swatchesAfter,empty,importStart,importProgress,startup,startupDone,play,leave,confirmAction,nudge,bannerToggle});
})();
