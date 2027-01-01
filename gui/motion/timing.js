// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Shared motion timing. Load after tokens.css and before the motion controllers.
(() => {
  'use strict';
  const motion = window.AtelierMotion ||= {};
  const tokens = getComputedStyle(document.documentElement);
  function milliseconds(name, fallback) {
    const value = tokens.getPropertyValue(name).trim();
    const amount = parseFloat(value) * (value.endsWith('ms') ? 1 : 1000);
    return Number.isFinite(amount) && amount > 0 ? amount : fallback;
  }
  motion.beatMs = milliseconds('--motion-beat', 1040);
  motion.standardMs = milliseconds('--studio-motion-standard', 200);
  motion.exitMs = milliseconds('--studio-motion-exit', 120);
  motion.panelMs = milliseconds('--studio-motion-panel', 320);
  motion.travelMs = milliseconds('--studio-motion-travel', 520);
  motion.unfoldMs = milliseconds('--studio-motion-unfold', 280);
  motion.foldMs = milliseconds('--studio-motion-fold', 190);
  motion.fastMs = milliseconds('--studio-motion-fast', 120);
  motion.unfoldLargeMs = milliseconds('--studio-motion-unfold-large', 400);
  motion.springMs = Object.freeze({
    snappy: milliseconds('--studio-spring-snappy-duration', 340),
    bouncy: milliseconds('--studio-spring-bouncy-duration', 420),
  });
  motion.ease = Object.freeze({
    standard: tokens.getPropertyValue('--studio-easing').trim() || 'cubic-bezier(0.2, 0, 0, 1)',
    exit: tokens.getPropertyValue('--studio-easing-exit').trim() || 'cubic-bezier(0.3, 0, 1, 1)',
    emphasized: tokens.getPropertyValue('--studio-easing-emphasized').trim() || 'cubic-bezier(0.05, 0.7, 0.1, 1)',
    snappy: tokens.getPropertyValue('--studio-spring-snappy').trim() || 'cubic-bezier(0.22, 0.8, 0.32, 1.12)',
    bouncy: tokens.getPropertyValue('--studio-spring-bouncy').trim() || 'cubic-bezier(0.24, 1.32, 0.36, 1)',
    unfold: tokens.getPropertyValue('--studio-easing-unfold').trim() || 'cubic-bezier(0.16, 1, 0.3, 1)',
  });
  // The glyph's curves (move, out, snap, recoil and the rest) live in assembly/pieces.js, as assembly.curves.

  // Pop-ups (P4b.7): a menu, tooltip or caption opens out of the edge it belongs to and folds back into it.
  // The edge anchors the pop-up; spare clip space lets its shadow travel with it.
  const CLOSED = {
    top: 'inset(0 -40px 100% -40px)', bottom: 'inset(100% -40px 0 -40px)',
    left: 'inset(-40px 100% -40px 0)', right: 'inset(-40px 0 -40px 100%)',
    centre: 'inset(50% -40px 50% -40px)',
  };
  const NUDGE = {top: '0 -6px', bottom: '0 6px', left: '-6px 0', right: '6px 0', centre: '0 6px'};
  const NUDGE_SPRING = {top: '0 -10px', bottom: '0 10px', left: '-6px 0', right: '6px 0', centre: '0 10px'};
  const OPEN = 'inset(-40px)';
  const playing = new Map();
  const reduced = window.AtelierMotionPolicy?.query?.() || matchMedia('(prefers-reduced-motion: reduce)');
  const isContrast = () => document.documentElement?.dataset?.palette === 'contrast';
  const springPop = () => getComputedStyle(document.documentElement).getPropertyValue('--spring-pop').trim() || motion.ease.bouncy;

  // Reopening abandons the previous close, including its callback and safety timer.
  function stop(el) {
    const current = playing.get(el);
    if (!current) return;
    playing.delete(el);
    clearTimeout(current.timer);
    current.animation.cancel();
  }
  function run(el, frames, duration, easing, done) {
    if (!el?.isConnected || typeof el.animate !== 'function' || reduced.matches || isContrast() || document.hidden) {
      stop(el);
      done?.();
      return null;
    }
    // Retarget the currently painted pose, not an assumed fully-open or closed
    // endpoint. Copy the computed values before cancelling the previous owner.
    if (playing.has(el)) {
      const {clipPath, translate, scale} = getComputedStyle(el);
      if (clipPath !== 'none') frames[0] = frames[0].scale !== undefined
        ? {clipPath, translate, scale: scale && scale !== 'none' ? scale : '1'}
        : {clipPath, translate};
      stop(el);
    }
    let animation;
    try { animation = el.animate(frames, {duration, easing, fill: done ? 'forwards' : 'none'}); }
    catch (_) { done?.(); return null; }
    const finish = () => {
      if (playing.get(el)?.animation !== animation) return;
      stop(el);
      done?.();
    };
    playing.set(el, {animation, finish, timer: setTimeout(finish, duration + 80)});
    animation.finished.then(finish, finish);
    return animation;
  }
  // A policy cut is different from a reopen: commit each surface's intended end state now.
  function settle() {
    for (const handle of [...playing.values()]) handle.finish();
  }
  const settleIfStill = () => { if (reduced.matches || isContrast() || document.hidden) settle(); };
  const paletteObs = new MutationObserver(() => { if (isContrast()) settle(); });
  paletteObs.observe(document.documentElement, {attributes: true, attributeFilter: ['data-palette']});
  reduced.addEventListener('change', settleIfStill);
  window.addEventListener('atelier:inks', settleIfStill);
  document.addEventListener('visibilitychange', settleIfStill);
  window.addEventListener('pagehide', () => { paletteObs.disconnect(); settle(); });

  const UNFOLD_EASE = 'cubic-bezier(0.16, 1.06, 0.3, 1)';
  const FOLD_EASE = 'cubic-bezier(0.2, 0, 0.8, 1)';
  motion.unfold = (el, edge = 'top', duration) => {
    const expressive = !!motion.isExpressive?.();
    const dur = Number.isFinite(duration) ? duration : (expressive ? 240 : motion.unfoldMs);
    if (expressive) {
      return run(el,
        [{clipPath: CLOSED[edge] || CLOSED.top, translate: NUDGE_SPRING[edge] || NUDGE_SPRING.top, scale: '0.96'},
         {clipPath: OPEN, translate: '0 0', scale: '1'}],
        dur, UNFOLD_EASE);
    }
    return run(el,
      [{clipPath: CLOSED[edge] || CLOSED.top, translate: NUDGE[edge] || NUDGE.top}, {clipPath: OPEN, translate: '0 0'}],
      dur, motion.ease.unfold);
  };
  motion.fold = (el, edge = 'top', done = () => {}, duration) => {
    const expressive = !!motion.isExpressive?.();
    const dur = Number.isFinite(duration) ? duration : (expressive ? 150 : motion.foldMs);
    if (expressive) {
      return run(el,
        [{clipPath: OPEN, translate: '0 0', scale: '1'},
         {clipPath: CLOSED[edge] || CLOSED.top, translate: NUDGE[edge] || NUDGE.top, scale: '0.96'}],
        dur, FOLD_EASE, done);
    }
    return run(el,
      [{clipPath: OPEN, translate: '0 0'}, {clipPath: CLOSED[edge] || CLOSED.top, translate: NUDGE[edge] || NUDGE.top}],
      dur, motion.ease.exit, done);
  };
  motion.unfoldStop = stop;
})();
