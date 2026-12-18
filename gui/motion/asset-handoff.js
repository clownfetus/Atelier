/* One short, decorative canonical piece per deliberate, verified hand-off. */
(() => {
  'use strict';
  const systemOff = matchMedia('(prefers-reduced-motion: reduce), (forced-colors: active)');
  let active;
  const enabled = () => !document.hidden && !systemOff.matches &&
    window.AtelierNorthContinuity?.mode() === 'full';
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

  function fly({piece, from, to, host = document.body, valid = () => true, direction = 'in', onDone}) {
    stop();
    const inView = point => Number.isFinite(point?.x) && Number.isFinite(point?.y) &&
      point.x >= 8 && point.y >= 8 && point.x <= innerWidth - 8 && point.y <= innerHeight - 8;
    if (!enabled() || !host?.isConnected || !valid() || !inView(from) || !inView(to) ||
        Math.hypot(to.x - from.x, to.y - from.y) < 12) return null;
    const shape = window.AtelierMotion?.microPiece?.(piece, 16);
    if (!shape || typeof shape.animate !== 'function') return null;
    shape.dataset.assetFlight = '';
    shape.dataset.direction = direction;
    Object.assign(shape.style, {position:'fixed', zIndex:'10000', left:'0', top:'0', pointerEvents:'none'});
    const pose = (x, y, scale) => `translate3d(${x - 8}px, ${y - 8}px, 0) scale(${scale})`;
    const transform = pose(from.x, from.y, .85);
    shape.style.transform = transform;
    host.append(shape);
    let animation, raf, finished = false;
    function cancel() {
      if (finished) return;
      finished = true;
      if (active === cancel) active = null;
      cancelAnimationFrame(raf);
      animation?.cancel();
      shape.remove();
      onDone?.();
    }
    try {
      animation = shape.animate([
        {transform},
        {transform:pose(from.x + (to.x - from.x) * .83, from.y + (to.y - from.y) * .83, 1), offset:.78},
        {transform:pose(to.x, to.y, .68)},
      ], {duration:direction === 'back' ? 180 : 235, easing:window.AtelierMotion.ease.standard});
    } catch (_) { shape.remove(); return null; }
    active = cancel;
    animation.finished.then(cancel, cancel);
    function verify() {
      if (active !== cancel) return;
      if (!enabled() || !shape.isConnected || !valid()) cancel();
      else raf = requestAnimationFrame(verify);
    }
    raf = requestAnimationFrame(verify);
    return cancel;
  }

  for (const event of ['pointerdown', 'keydown', 'wheel']) document.addEventListener(event, stop, {capture:true, passive:true});
  for (const event of ['resize', 'pagehide', 'atelier:preferences']) window.addEventListener(event, stop);
  systemOff.addEventListener('change', stop);
  document.addEventListener('visibilitychange', stop);
  window.AtelierAssetHandoff = Object.freeze({enabled, fly, visiblePoint, stop});
})();
