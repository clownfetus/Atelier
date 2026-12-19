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

  function fly({piece, from, to, host = document.body, valid = () => true, stateValid = null, observe = [], direction = 'in', onDone, sample, destination}) {
    stop();
    const inView = point => Number.isFinite(point?.x) && Number.isFinite(point?.y) &&
      point.x >= 8 && point.y >= 8 && point.x <= innerWidth - 8 && point.y <= innerHeight - 8;
    if (!enabled() || !host?.isConnected || !valid() || !inView(from) || !inView(to) ||
        Math.hypot(to.x - from.x, to.y - from.y) < 12) return null;
    const disk = window.AtelierMotion?.microPiece?.(piece, 16);
    if (!disk || typeof disk.animate !== 'function') return null;
    const shape = sample ? document.createElement('span') : disk;
    shape.dataset.assetFlight = sample ? 'sphere' : '';
    shape.dataset.direction = direction;
    if (destination) shape.dataset.destination = destination;
    let rim;
    if (sample) {
      shape.dataset.piece = piece;
      shape.setAttribute('aria-hidden', 'true');
      Object.assign(shape.style, {display:'grid', width:'16px', height:'16px'});
      rim = document.createElement('span');
      rim.className = 'asset-flight-rim';
      rim.setAttribute('aria-hidden', 'true');
      Object.assign(rim.style, {
        gridArea:'1 / 1', width:'16px', height:'16px', borderRadius:'50%',
        border:'1.5px solid #F0BEA6', boxSizing:'border-box', pointerEvents:'none', visibility:'hidden',
      });
      for (const child of [sample.canvas, disk])
        Object.assign(child.style, {gridArea:'1 / 1', width:'16px', height:'16px', pointerEvents:'none'});
      sample.canvas.style.borderRadius = '50%';
      shape.append(sample.canvas, disk, rim);
    }
    Object.assign(shape.style, {position:'fixed', zIndex:'var(--studio-layer-top, 10000)', left:'0', top:'0', pointerEvents:'none'});
    const pose = (x, y, scale) => `translate3d(${x - 8}px, ${y - 8}px, 0) scale(${scale})`;
    const transform = pose(from.x, from.y, sample ? sample.width / 16 : .85);
    shape.style.transform = transform;
    host.append(shape);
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
      onDone?.();
    }
    try {
      const duration = sample ? 410 : direction === 'back' ? 180 : 235;
      animation = shape.animate([
        {transform},
        ...(sample ? [{transform:pose(from.x, from.y, 1), offset:.45}] : []),
        {transform:pose(from.x + (to.x - from.x) * .83, from.y + (to.y - from.y) * .83, 1), offset:sample ? .83 : .78},
        {transform:pose(to.x, to.y, .68)},
      ], {duration, easing:window.AtelierMotion.ease.standard});
      if (sample) {
        // Forge the sphere into the opaque copper disc with an iris wipe and
        // a brief copper specular rim flash — never an overlapping alpha blend.
        layers.push(
          sample.canvas.animate([
            {clipPath:'circle(52% at 50% 50%)', visibility:'visible'},
            {clipPath:'circle(52% at 50% 50%)', visibility:'visible', offset:.34},
            {clipPath:'circle(0% at 50% 50%)', visibility:'visible', offset:.44},
            {clipPath:'circle(0% at 50% 50%)', visibility:'hidden', offset:.445},
            {clipPath:'circle(0% at 50% 50%)', visibility:'hidden'},
          ], {duration, fill:'both'}),
          disk.animate([
            {clipPath:'circle(0% at 50% 50%)', visibility:'hidden'},
            {clipPath:'circle(0% at 50% 50%)', visibility:'hidden', offset:.435},
            {clipPath:'circle(52% at 50% 50%)', visibility:'visible', offset:.47},
            {clipPath:'circle(52% at 50% 50%)', visibility:'visible'},
          ], {duration, fill:'both'}),
          rim.animate([
            {transform:'scale(.88)', visibility:'hidden'},
            {transform:'scale(.88)', visibility:'hidden', offset:.41},
            {transform:'scale(1.04)', visibility:'visible', offset:.44},
            {transform:'scale(1.42)', visibility:'visible', offset:.53},
            {transform:'scale(1.42)', visibility:'hidden', offset:.54},
            {transform:'scale(1.42)', visibility:'hidden'},
          ], {duration, fill:'both'}),
        );
      }
    } catch (_) { cancel(); return null; }
    active = cancel;
    animation.finished.then(cancel, cancel);
    // Avoid per-frame layout/hit-test thrashing: re-run full geometric validation
    // only on scroll, DOM mutations, or endpoint resize; keep rAF layout-free.
    const checkFull = () => {
      if (active !== cancel) return;
      if (!enabled() || !shape.isConnected || !valid()) cancel();
    };
    window.addEventListener('scroll', checkFull, {capture:true, passive:true, signal:lifecycle.signal});
    const watched = observe.filter(node => node?.isConnected);
    if (watched.length) {
      const mutation = new MutationObserver(checkFull);
      for (const node of watched) mutation.observe(node, {attributes:true, childList:true, subtree:true, attributeFilter:['class','hidden','style','open','inert','data-north-star','data-glyph-state']});
      observers.push(mutation);
      if (typeof ResizeObserver === 'function') {
        const resize = new ResizeObserver(checkFull);
        for (const node of watched) resize.observe(node);
        observers.push(resize);
      }
    }
    if (stateValid || !watched.length) {
      const poll = stateValid || valid;
      const verify = () => {
        if (active !== cancel) return;
        if (!enabled() || !shape.isConnected || !poll()) cancel();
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
  window.AtelierAssetHandoff = Object.freeze({enabled, fly, visiblePoint, stop});
})();
