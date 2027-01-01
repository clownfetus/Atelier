// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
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
    if (mode() !== 'full') return;
    if (window.AtelierMotion?.isExpressive?.() && window.AtelierMotion?.springs?.frames) {
      const frames = window.AtelierMotion.springs.frames(v => ({
        translate: `0 ${((1 - v) * 10).toFixed(2)}px`,
        scale: (0.90 + 0.10 * v).toFixed(4),
      }), {preset: 'pop', steps: 20});
      const animation = node.animate(frames, {duration: 280, easing: 'linear'});
      stop(node);
      tracked.set(node, animation);
      animation.onfinish = animation.oncancel = () => {
        if (tracked.get(node) === animation) tracked.delete(node);
      };
      window.AtelierFoley?.pop?.();
      return;
    }
    move(node, [{translate:'0 4px'}, {translate:'0 0'}], 150);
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
    const delta = Math.max(0, final - initial);
    if (!delta) return;
    move(node, [{clipPath:`inset(0 0 ${delta}px 0)`}, {clipPath:'inset(0)'}], 180);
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
    let animation;
    if (window.AtelierMotion?.isExpressive?.() && window.AtelierMotion?.springs?.frames) {
      const frames = window.AtelierMotion.springs.frames(v => {
        const k = Math.max(0, 1 - v);
        return {
          clipPath: `inset(${(top * k).toFixed(1)}px ${(right * k).toFixed(1)}px ${(bottom * k).toFixed(1)}px ${(left * k).toFixed(1)}px round 14px)`,
          scale: (0.94 + 0.06 * v).toFixed(4),
        };
      }, {preset: 'pop', steps: 22});
      stop(panel);
      animation = panel.animate(frames, {duration: 280, easing: 'linear'});
      tracked.set(panel, animation);
      animation.onfinish = animation.oncancel = () => {
        if (tracked.get(panel) === animation) tracked.delete(panel);
      };
      window.AtelierFoley?.pop?.();
    } else {
      animation = move(panel, [
        {clipPath:`inset(${top}px ${right}px ${bottom}px ${left}px round 14px)`},
        {clipPath:'inset(0 round 14px)'}
      ], 205);
    }
    if (!animation) delete overlay.dataset.northOpen;
  }
  window.addEventListener('atelier:preferences', stopAll);
  window.addEventListener('pagehide', stopAll);
  document.addEventListener('visibilitychange', stopAll);
  forced.addEventListener('change', stopAll);
  window.AtelierNorthContinuity = Object.freeze({acknowledge, destination, resize, fromCard, stop, mode});
})();
