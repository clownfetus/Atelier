// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
/* Startup presentation only. Never delays init(), APIs, projects or indexing.
   Expressive Full launches play the 2.2 s B1 Pixel boot stage (1A) once, skipping any duplicate 32 px entrance.
   If North Star boot is absent, the miniature ~1.1 s B1 header entrance hands over to the still mark. */
(() => {
  'use strict';
  if (window.AtelierLogoEntranceUI) return;
  let started = false, destroyed = false, held = false, waiting = false, restarted = false, didBoot = false;
  let entrance = null, host = null, mark = null, stopBoot = null;

  function clear() {
    entrance?.destroy(); entrance = null;
    host?.remove(); host = null;
  }
  function clearBoot() {
    const stop = stopBoot;
    stopBoot = null;
    stop?.();
  }
  // The mark stays in place, unseen, until the pieces have built it, so it never shows twice.
  function showMark() {
    if (mark) { mark.hidden = false; mark.style.visibility = ''; }
  }
  const handOver = (ignited = false) => {
    clear();
    showMark();
    if (ignited) window.AtelierAIMotion?.igniteLogo?.();
  };

  function enter() {
    if (destroyed || !waiting || held || didBoot) return;
    waiting = false;
    if (document.hidden || !window.AtelierMotion?.glyph || document.querySelector('#setup-overlay.active')) { showMark(); return; }
    host = document.createElement('span');
    host.setAttribute('aria-hidden', 'true');
    mark.after(host);
    try {
      const size = parseFloat(getComputedStyle(mark).height) || 32.4;
      entrance = window.AtelierMotion.glyph.entrance(host, {size, preview: restarted, onDone: () => handOver(true)});
      if (entrance) {
        // The mark's own width, so the wordmark beside it doesn't move at the handover.
        host.style.width = `${size * mark.naturalWidth / mark.naturalHeight}px`;
        host.style.flex = 'none';
        mark.hidden = true;
      }
    } catch (_) { handOver(); }
  }
  // The launch stage goes first when the miniature header entrance is used.
  // Once 1A boot has played, no duplicate 32 px entrance ever follows.
  function holdStartup() {
    if (destroyed || held || didBoot) return;
    held = true;
    if (entrance) {
      clear();
      mark.hidden = false; mark.style.visibility = 'hidden';
      waiting = restarted = true;
    }
  }
  function startupDone() {
    held = false;
    if (!didBoot) enter();
  }
  function onVisibility() {
    if (document.hidden && waiting) { waiting = false; showMark(); }
  }
  function destroy() {
    if (destroyed) return;
    destroyed = true;
    waiting = false;
    clearBoot();
    document.removeEventListener('DOMContentLoaded', start);
    document.removeEventListener('visibilitychange', onVisibility);
    window.removeEventListener('pagehide', destroy);
    mark?.removeEventListener('load', ready);
    mark?.removeEventListener('error', failed);
    handOver();
  }
  function failed() { waiting = false; showMark(); }
  function ready() {
    if (mark.naturalWidth) enter();
    else failed();
  }
  function canExpressiveLaunch() {
    if (document.hidden || document.querySelector('#setup-overlay.active')) return false;
    if (window.AtelierMotion?.isExpressive) return window.AtelierMotion.isExpressive();
    return !window.AtelierMotionPolicy || window.AtelierMotionPolicy.mode() === 'full';
  }
  function start() {
    if (started || destroyed) return;
    started = true; // Record before waiting: a hidden startup never plays later.
    mark = document.querySelector('#topbar .studio-brand > img');
    if (!mark || !canExpressiveLaunch()) return;
    // Prefer the 2.2 s centre-stage B1 Pixel boot (1A) on expressive Full launches.
    if (window.AtelierNorthStar?.playBoot) {
      showMark();
      didBoot = true;
      stopBoot = window.AtelierNorthStar.playBoot({
        onDone: ({cancelled} = {}) => {
          stopBoot = null;
          if (!cancelled) window.AtelierAIMotion?.igniteLogo?.();
        },
      });
      return;
    }
    if (!window.AtelierMotion?.glyph) return;
    waiting = true;
    mark.style.visibility = 'hidden';
    if (mark.complete) ready();
    else {
      mark.addEventListener('load', ready, {once: true});
      mark.addEventListener('error', failed, {once: true});
    }
  }
  window.AtelierLogoEntranceUI = Object.freeze({start, destroy, holdStartup, startupDone, bootPlayed: () => didBoot});
  document.addEventListener('visibilitychange', onVisibility);
  window.addEventListener('pagehide', destroy, {once: true});
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, {once: true});
  else start();
})();
