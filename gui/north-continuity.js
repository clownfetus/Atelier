/* Small, cancellable presentation responses. The owning controller changes state first. */
(() => {
  'use strict';
  const tracked = new Map();
  const forced = matchMedia('(forced-colors: active)');
  const mode = () => document.hidden || forced.matches ? 'off' : window.AtelierNorthStar?.mode() || 'off';
  function stop(node) { tracked.get(node)?.cancel(); tracked.delete(node); }
  function stopAll() { for (const node of tracked.keys()) stop(node); }
  function move(node, frames, duration = 200) {
    if (!node || !node.animate) return;
    stop(node);
    const level = mode();
    if (level === 'off' || !node.getClientRects().length) return;
    const animation = node.animate(frames, {duration:level === 'full' ? duration : Math.min(duration, 120), easing:'cubic-bezier(.17,.84,.27,1)'});
    tracked.set(node, animation);
    animation.onfinish = animation.oncancel = () => {
      if (tracked.get(node) === animation) tracked.delete(node);
    };
    return animation;
  }
  function acknowledge(node) {
    if (mode() === 'full') move(node, [{translate:'0 4px'}, {translate:'0 0'}], 150);
  }
  // Deliberate jumps already moved focus; acknowledge the destination without
  // moving either the control or its focus ring. The next interaction wins.
  function destination(node, focusTarget = node) {
    if (!node || !focusTarget || document.activeElement !== focusTarget) return;
    let animation;
    try {
      animation = move(node, [
        {boxShadow:'inset 0 -2px 0 var(--acc)'},
        {boxShadow:'inset 0 -2px 0 transparent'},
      ], 180);
    } catch (_) { return; } // The target is already visible and focused.
    if (!animation) return;
    animation.id = 'atelier-destination';
    const lifecycle = new AbortController();
    const stopCue = () => animation.cancel();
    for (const type of ['keydown', 'pointerdown', 'wheel', 'resize']) {
      window.addEventListener(type, stopCue, {capture:true, signal:lifecycle.signal});
    }
    focusTarget.addEventListener('blur', stopCue, {signal:lifecycle.signal});
    animation.addEventListener('finish', () => lifecycle.abort(), {once:true});
    animation.addEventListener('cancel', () => lifecycle.abort(), {once:true});
  }
  function resize(node, initial) {
    stop(node);
    const final = node?.offsetHeight;
    if (!initial || !final || Math.abs(initial - final) < 2 || node.scrollHeight > final + 1) return;
    move(node, [{height:initial+'px'}, {height:final+'px'}], 180);
  }
  function fromCard(overlay, card) {
    const panel = overlay.querySelector('.mat-modal');
    if (!panel || !card?.getClientRects().length || mode() !== 'full') return;
    const from = card.getBoundingClientRect();
    const to = panel.getBoundingClientRect();
    if (!to.width || !to.height) return;
    const x = Math.min(to.width - 1, Math.max(0, from.x + from.width/2 - to.x));
    const y = Math.min(to.height - 1, Math.max(0, from.y + from.height/2 - to.y));
    const left = Math.max(0, x - from.width/2), right = Math.max(0, to.width-x-from.width/2);
    const top = Math.max(0, y - from.height/2), bottom = Math.max(0, to.height-y-from.height/2);
    overlay.dataset.northOpen = '';
    const animation = move(panel, [
      {clipPath:`inset(${top}px ${right}px ${bottom}px ${left}px round 14px)`},
      {clipPath:'inset(0 round 14px)'}
    ], 205);
    if (!animation) delete overlay.dataset.northOpen;
  }
  function trackSelection(group, selected) {
    if (!group) return;
    let previous = group.querySelector(selected);
    new MutationObserver(() => {
      const next = group.querySelector(selected);
      if (previous === next) return;
      previous = next;
      // A tiny accent on the owning selection; the labels, focus ring and
      // hit targets do not travel. Use the existing theme's accent.
      if (mode() !== 'off') move(next, [
        {boxShadow:'inset 0 -2px 0 var(--acc)'},
        {boxShadow:'inset 0 -2px 0 transparent'},
      ], 230);
    }).observe(group,{subtree:true,attributes:true,attributeFilter:['aria-pressed','aria-current','aria-selected']});
  }
  trackSelection(document.getElementById('app-pages'), '[aria-current=page]');
  trackSelection(document.querySelector('#viewport-inspect-tools .vp-segment'), '[aria-pressed=true]');
  trackSelection(document.getElementById('settings-tabs'), '[aria-selected=true]');
  window.addEventListener('atelier:preferences', stopAll);
  window.addEventListener('pagehide', stopAll);
  document.addEventListener('visibilitychange', stopAll);
  forced.addEventListener('change', stopAll);
  window.AtelierNorthContinuity = Object.freeze({acknowledge, destination, resize, fromCard, stop, mode});
})();
