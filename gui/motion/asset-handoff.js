/* One short, decorative canonical piece per deliberate, verified hand-off. */
(() => {
  'use strict';
  const systemOff = matchMedia('(prefers-reduced-motion: reduce), (forced-colors: active)');
  let active;
  const enabled = () => !document.hidden && !systemOff.matches &&
    (window.AtelierNorthContinuity ? window.AtelierNorthContinuity.mode() === 'full'
      : window.AtelierMotionPolicy?.mode?.() === 'full');
  const stop = () => active?.();

  function visiblePoint(node, {clip = []} = {}) {
    if (!node?.isConnected || !node.getClientRects().length || node.closest('[hidden]')) return null;
    const style = getComputedStyle(node);
    if (style.visibility !== 'visible' || Number(style.opacity) === 0) return null;
    const rect = node.getBoundingClientRect();
    const x = rect.left + rect.width / 2, y = rect.top + rect.height / 2;
    if (!rect.width || !rect.height || x <= 8 || y <= 8 || x >= innerWidth - 8 || y >= innerHeight - 8) return null;
    for (const container of clip) {
      if (!container?.isConnected || !container.getClientRects().length) return null;
      const bounds = container.getBoundingClientRect();
      if (x <= bounds.left + 8 || x >= bounds.right - 8 || y <= bounds.top + 8 || y >= bounds.bottom - 8) return null;
    }
    return {x, y};
  }

  // Capture only verified pixels from the /same/ visible asset. Never copy an
  // interactive window, viewport controls, or an unresolved image into the flight.
  function samplePixels(node, {rect = node?.getBoundingClientRect(), crop} = {}) {
    if (!enabled() || !rect?.width || !rect.height) return null;
    const rawWidth = node.naturalWidth || node.width, rawHeight = node.naturalHeight || node.height;
    if (!rawWidth || !rawHeight || (node.tagName === 'IMG' && !node.complete)) return null;
    const [sx, sy, sw, sh] = crop || [0, 0, rawWidth, rawHeight];
    let width = rect.width, height = rect.height;
    // Match the crop used by Library artwork, rather than making its pixels
    // jump to an unrelated thumbnail aspect before they have started folding.
    const fit = node.tagName === 'IMG' ? getComputedStyle(node).objectFit : 'fill';
    if (fit === 'contain' || fit === 'scale-down') {
      const scale = Math.min(width / sw, height / sh, fit === 'scale-down' ? 1 : Infinity);
      width = sw * scale; height = sh * scale;
    }
    const x = rect.left + rect.width / 2, y = rect.top + rect.height / 2;
    if (!node.isConnected || !node.contains(document.elementFromPoint(x,y))) return null;
    const ratio = Math.min(1, 240 / Math.max(sw, sh));
    const canvas = document.createElement('canvas');
    canvas.width=Math.max(1, Math.round(sw*ratio)); canvas.height=Math.max(1, Math.round(sh*ratio));
    const ctx=canvas.getContext('2d');
    if (!ctx) return null;
    if (fit === 'cover' && Math.abs(width / height - sw / sh) > .001) {
      const stretch = Math.max(width / sw, height / sh), ax = width / stretch, ay = height / stretch;
      ctx.drawImage(node, sx+(sw-ax)/2, sy+(sh-ay)/2, ax, ay, 0, 0, canvas.width, canvas.height);
    } else ctx.drawImage(node, sx, sy, sw, sh, 0, 0, canvas.width, canvas.height);
    return {canvas,width,height,from:{x,y}};
  }

  function foldBounds(node) {
    if (!node?.isConnected || !node.getClientRects().length) return null;
    const rect=node.getBoundingClientRect();
    const left=Math.max(0,rect.left), top=Math.max(0,rect.top);
    const right=Math.min(innerWidth,rect.right), bottom=Math.min(innerHeight,rect.bottom);
    if (right-left<24 || bottom-top<24) return null;
    const header=node.querySelector('.mat-head, .mesh-edit-head, #mesh-edit-title, header')?.getBoundingClientRect();
    const footer=node.querySelector('.mat-foot, .mesh-edit-footer, .modal-foot, footer')?.getBoundingClientRect();
    const style=getComputedStyle(node);
    return {left,top,width:right-left,height:bottom-top, radius:style.borderRadius,
      retiringRoot:node.closest('.overlay'),
      header: Math.min(bottom-top, Math.max(0, header ? header.bottom-top : 46)),
      footer: Math.min(bottom-top, Math.max(0, footer ? bottom-footer.top : 42))};
  }

  const fold = {
    texture: {clip:'polygon(0 0,100% 0,100% 100%,0 100%)',
      crease:'polygon(22% 2%,78% 2%,88% 84%,32% 98%)',
      seal:'polygon(90% 0,100% 0,100% 100%,90% 100%)', transform:'rotate(-8deg) skewY(-9deg)'},
    mesh: {clip:'polygon(0 0,100% 0,100% 100%,0 100%)',
      crease:'polygon(25% 7%,57% 0,94% 100%,47% 86%)',
      seal:'polygon(52% 0,52% 0,94% 100%,94% 100%)', transform:'rotate(9deg) skewX(8deg)'},
    material: {clip:'circle(52% at 50% 50%)',
      crease:'circle(52% at 50% 50%)', seal:'circle(0% at 50% 50%)', transform:'scale(.98,1.02)'},
  };

  function fly({piece, from, to, host = document.body, valid = () => true, stateValid = null, observe = [], direction = 'in', onDone, sample, packageBounds, destination}) {
    stop();
    const inView = point => Number.isFinite(point?.x) && Number.isFinite(point?.y) &&
      point.x >= 8 && point.y >= 8 && point.x <= innerWidth - 8 && point.y <= innerHeight - 8;
    if (!enabled() || !host?.isConnected || !valid() || !inView(from) || !inView(to) ||
        Math.hypot(to.x - from.x, to.y - from.y) < 12) return null;
    const disk = window.AtelierMotion?.microPiece?.(piece, 16);
    if (!disk || typeof disk.animate !== 'function') return null;
    const choreography = sample && fold[piece], retiring = packageBounds?.retiringRoot;
    const isRetired = () => retiring?.isConnected && !retiring.classList.contains('active') &&
      !retiring.classList.contains('mounted');
    if (sample && (!choreography || !sample.canvas || !(sample.width > 0))) return null;
    if (retiring && !isRetired()) return null;
    const shape = sample ? document.createElement('span') : disk;
    shape.dataset.assetFlight = sample ? (piece === 'material' ? 'sphere' : piece) : '';
    shape.dataset.direction = direction;
    if (destination) shape.dataset.destination = destination;
    let contact, shell;
    if (sample) {
      shape.dataset.piece = piece;
      shape.setAttribute('aria-hidden', 'true');
      Object.assign(shape.style, {display:'grid', width:'16px', height:'16px', isolation:'isolate'});
      contact = document.createElement('span');
      contact.dataset.assetContact = '';
      Object.assign(contact.style, {gridArea:'1 / 1', width:'16px', height:'16px', borderRadius:piece==='material'?'50%':'5px',
        border:'1px solid currentColor', color:'var(--atelier-'+piece+')', boxSizing:'border-box',
        pointerEvents:'none', visibility:'hidden'});
      for (const child of [disk, sample.canvas])
        Object.assign(child.style, {gridArea:'1 / 1', width:'16px', height:'16px', pointerEvents:'none'});
      disk.style.visibility = 'hidden';
      sample.canvas.dataset.assetSample = '';
      if (piece === 'material') sample.canvas.style.borderRadius = '50%';
      shape.append(disk, sample.canvas, contact);
      // Only a window that has already retired may leave this empty edge.
      // Paint an inert shell, not a second screenshot of the UI or its text.
      if (packageBounds) {
        shell = document.createElement('span');
        shell.dataset.assetPackage = piece;
        shell.setAttribute('aria-hidden','true');
        Object.assign(shell.style, {position:'fixed', zIndex:'var(--studio-layer-top, 10000)', pointerEvents:'none',
          left:packageBounds.left+'px', top:packageBounds.top+'px', width:packageBounds.width+'px',
          height:packageBounds.height+'px', boxSizing:'border-box', border:'1px solid var(--atelier-'+piece+')',
          borderRadius:packageBounds.radius || 'var(--studio-shape-medium, 12px)', overflow:'hidden',
          background:'color-mix(in srgb, var(--studio-surface, #20202a) 88%, transparent)'});
        for (const [edge, height] of [['top',packageBounds.header],['bottom',packageBounds.footer]]) {
          const rail=document.createElement('span');
          rail.dataset.assetPackageEdge=edge;
          Object.assign(rail.style,{position:'absolute',left:0,right:0,[edge]:0,height:height+'px',
            background:'color-mix(in srgb, var(--atelier-'+piece+') 13%, transparent)',
            [edge==='top'?'borderBottom':'borderTop']:'1px solid color-mix(in srgb, var(--atelier-'+piece+') 35%, transparent)'});
          shell.append(rail);
        }
        host.append(shell);
      }
    }
    Object.assign(shape.style, {position:'fixed', zIndex:'var(--studio-layer-top, 10000)', left:'0', top:'0', pointerEvents:'none'});
    const pose = (x, y, scale, scaleY = scale) => 'translate3d('+(x - 8)+'px, '+(y - 8)+'px, 0) '+
      (scaleY === scale ? 'scale('+scale+')' : 'scale('+scale+', '+scaleY+')');
    const transform = pose(from.x, from.y, sample ? sample.width / 16 : .85,
      sample ? (sample.height || sample.width) / 16 : .85);
    shape.style.transform = transform;
    host.append(shape);
    // Take paint ownership only from an editor already dismissed by its real
    // action. Its discrete CSS exit must not paint behind the moving package.
    const ownsRetirement = !!shell && isRetired();
    if (ownsRetirement) retiring.setAttribute('data-asset-package-retired', '');
    let animation, raf, finished = false;
    const layers = [];
    const lifecycle = new AbortController();
    const observers = [];
    function cancel() {
      if (finished) return;
      finished = true;
      if (active === cancel) active = null;
      cancelAnimationFrame(raf);
      lifecycle.abort();
      for (const observer of observers) observer.disconnect();
      animation?.cancel();
      for (const layer of layers) layer.cancel();
      shape.remove();
      shell?.remove();
      if (ownsRetirement) retiring.removeAttribute('data-asset-package-retired');
      onDone?.();
    }
    try {
      const duration = sample ? 430 : direction === 'back' ? 180 : 235;
      const leg = sample ? .48 : .78;
      animation = shape.animate([
        {transform},
        ...(sample ? [{transform:pose(from.x, from.y, 1), offset:leg, easing:'cubic-bezier(.35, .06, .47, 1)'}] : []),
        {transform:pose(from.x + (to.x - from.x) * .85, from.y + (to.y - from.y) * .85, 1), offset:sample ? .84 : .78},
        {transform:pose(to.x, to.y, .68)},
      ], {duration, easing:sample ? 'linear' : window.AtelierMotion.ease.standard});
      if (sample) {
        // The moving owner is the same before, during and after the fold.
        // First shrink / crease the real frame, then seal with exact micro art.
        const {clip,crease,seal,transform:foldTransform} = choreography;
        const reveal = piece === 'material'
          ? ['circle(0% at 50% 50%)','circle(56% at 50% 50%)']
          : piece === 'mesh' ? ['inset(0 100% 0 0)','inset(0)'] : ['inset(0 0 100% 0)','inset(0)'];
        layers.push(
          sample.canvas.animate([
            {clipPath:clip, transform:'none', visibility:'visible'},
            {clipPath:clip, transform:'none', visibility:'visible', offset:.14},
            {clipPath:crease, transform:foldTransform, visibility:'visible', offset:.30},
            {clipPath:seal, transform:foldTransform, visibility:'visible', offset:.41},
            {clipPath:seal, transform:foldTransform, visibility:'hidden', offset:.415},
            {clipPath:seal, transform:foldTransform, visibility:'hidden'},
          ], {duration, fill:'both'}),
          disk.animate([
            {clipPath:reveal[0], visibility:'hidden'},
            {clipPath:reveal[0], visibility:'hidden', offset:.385},
            {clipPath:reveal[1], visibility:'visible', offset:leg},
            {clipPath:reveal[1], visibility:'visible'},
          ], {duration, fill:'both'}),
          contact.animate([
            {visibility:'hidden', opacity:0},
            {visibility:'hidden', opacity:0, offset:.92},
            {visibility:'visible', opacity:.68, transform:'scale(1.08)', offset:.96},
            {visibility:'visible', opacity:0, transform:'scale(1.4)'},
          ], {duration, fill:'both'}),
        );
        if (shell) {
          const centreX=packageBounds.left+packageBounds.width/2, centreY=packageBounds.top+packageBounds.height/2;
          layers.push(shell.animate([
            {transform:'none', clipPath:'inset(0)', opacity:.94, easing:'cubic-bezier(.28,.06,.74,.29)'},
            {transform:'translate('+((from.x-centreX)*.65)+'px, '+((from.y-centreY)*.65)+'px) scale(.59, .34)',
              clipPath:'inset(10% 0)', opacity:.88, offset:.17, easing:'cubic-bezier(.3,.08,.28,1)'},
            {transform:'translate('+(from.x-centreX)+'px, '+(from.y-centreY)+'px) scale(.15, .09)',
              clipPath:'inset(24% 10%)', opacity:.45, offset:.33},
            {transform:'translate('+(from.x-centreX)+'px, '+(from.y-centreY)+'px) scale(.035)', clipPath:'inset(47%)', opacity:0, offset:leg},
            {opacity:0},
          ], {duration, fill:'both'}));
        }
      }
    } catch (_) { cancel(); return null; }
    active = cancel;
    animation.finished.then(cancel, cancel);
    // Avoid per-frame layout/hit-test thrashing: re-run full geometric validation
    // only on scroll, DOM mutations, or endpoint resize; keep rAF layout-free.
    const checkFull = () => {
      if (active !== cancel) return;
      if (!enabled() || !shape.isConnected || (ownsRetirement && !isRetired()) || !valid()) cancel();
    };
    window.addEventListener('scroll', checkFull, {capture:true, passive:true, signal:lifecycle.signal});
    const watched = new Set([...observe, ...(ownsRetirement ? [retiring] : [])].filter(node => node?.isConnected));
    if (watched.size) {
      const mutation = new MutationObserver(checkFull);
      for (const node of watched) mutation.observe(node, {attributes:true, childList:true, subtree:true, attributeFilter:['class','hidden','style','open','inert','data-north-star','data-glyph-state']});
      observers.push(mutation);
      if (typeof ResizeObserver === 'function') {
        const resize = new ResizeObserver(checkFull);
        for (const node of watched) resize.observe(node);
        observers.push(resize);
      }
    }
    if (stateValid || !watched.size) {
      const poll = stateValid || valid;
      const verify = () => {
        if (active !== cancel) return;
        if (!enabled() || !shape.isConnected || (ownsRetirement && !isRetired()) || !poll()) cancel();
        else raf = requestAnimationFrame(verify);
      };
      raf = requestAnimationFrame(verify);
    }
    return cancel;
  }

  for (const event of ['pointerdown', 'keydown', 'wheel']) document.addEventListener(event, stop, {capture:true, passive:true});
  for (const event of ['resize', 'pagehide', 'atelier:preferences']) window.addEventListener(event, stop);
  systemOff.addEventListener('change', stop);
  document.addEventListener('visibilitychange', stop);
  window.AtelierAssetHandoff = Object.freeze({enabled, fly, visiblePoint, samplePixels, foldBounds, stop});
})();
