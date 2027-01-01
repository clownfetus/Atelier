// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Short, replaceable display-only cues. No frame loop exists at rest.
let stillMedia = null;
let stillMediaSource = null;
function getStillMedia() {
  if (typeof globalThis.matchMedia !== 'function') return null;
  if (stillMediaSource !== globalThis.matchMedia) {
    stillMediaSource = globalThis.matchMedia;
    stillMedia = stillMediaSource('(prefers-reduced-motion: reduce), (forced-colors: active)');
  }
  return stillMedia;
}
export function reviewMotionAllowed(tier = 1) {
  if (typeof window === 'undefined' || typeof document === 'undefined') return false;
  return !document.hidden &&
    !getStillMedia()?.matches &&
    (window.AtelierMotionPolicy?.allows?.(tier) ??
      (document.documentElement.dataset.motionMode !== 'off' &&
       (tier < 3 || document.documentElement.dataset.motionMode !== 'calm')));
}
export function createReviewTween() {
  let frame = 0, settle = null;
  const still = getStillMedia();
  const events = [[globalThis.window,'atelier:preferences'],[globalThis.window,'pagehide'],[globalThis.document,'visibilitychange'],[still,'change']];
  const cut = () => {
    const end = settle;
    cancel();
    end?.();
  };
  function cancel() {
    if (frame) cancelAnimationFrame(frame);
    frame = 0; settle = null;
    for (const [target,name] of events) target?.removeEventListener(name,cut);
  }
  function run(duration, paint, tier = 1) {
    cancel();
    if (!reviewMotionAllowed(tier)) { paint(1); return; }
    const start = performance.now();
    settle = () => paint(1);
    for (const [target,name] of events) target?.addEventListener(name,cut);
    const tick = now => {
      if (!reviewMotionAllowed(tier)) { cut(); return; }
      const raw = Math.max(0, Math.min(1,(now-start)/duration));
      if (raw === 1) { cut(); return; }
      paint(1-(1-raw)*(1-raw));
      frame = requestAnimationFrame(tick);
    };
    paint(0);
    frame = requestAnimationFrame(tick);
  }
  return {run,cancel};
}
