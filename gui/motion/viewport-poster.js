// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Optional exact costume art belongs only to the mesh loader.
// Artwork is optional and the model never waits for it.
(() => {
  'use strict';
  const motion = window.AtelierMotion ||= {};
  const still = matchMedia('(prefers-reduced-motion: reduce), (forced-colors: active)');
  const allowsMotion = () => !document.hidden && !still.matches && window.AtelierMotionPolicy?.mode() === 'full';
  let current = null;

  function revealFrames(origin, poster) {
    const stage = poster.getBoundingClientRect();
    if (!origin?.width || !origin.height || !stage.width || !stage.height) {
      return [{clipPath:'inset(100% 0 0)'}, {clipPath:'inset(0)'}];
    }
    const percent = n => Math.round(100 * Math.max(0, Math.min(1, n))) + '%';
    const x = percent((origin.left + origin.width / 2 - stage.left) / stage.width);
    const y = percent((origin.top + origin.height / 2 - stage.top) / stage.height);
    // 150% of the normalised diagonal reaches every corner, even from a side card.
    return ['0%', '150%'].map(radius => ({clipPath:'circle(' + radius + ' at ' + x + ' ' + y + ')'}));
  }

  function begin({skinId, loading, origin}) {
    end();
    if (!loading || !/^\d{7}$/.test(skinId || '')) return;

    const poster = document.createElement('figure');
    poster.className = 'vp-poster';
    poster.setAttribute('aria-hidden', 'true');
    const image = new Image();
    image.alt = '';
    image.decoding = 'async';
    image.fetchPriority = 'high';
    image.draggable = false;
    poster.append(image);

    const state = current = {poster, image};
    image.onload = () => {
      if (current !== state) return;
      if (!loading.isConnected || loading.style.display === 'none') return end();
      loading.prepend(poster);
      if (allowsMotion() && poster.animate) {
        state.reveal = poster.animate(revealFrames(origin, poster), {
          duration:motion.unfoldMs || 280, easing:motion.ease?.unfold || 'cubic-bezier(.16,1,.3,1)',
        });
      }
    };
    image.onerror = () => { if (current === state) end(); };
    image.src = AtelierCatalogueArt.framedFullSkin(AtelierCatalogueArt.fullSkinPath(skinId));
  }

  function end() {
    const state = current;
    current = null;
    if (!state) return;
    state.image.onload = state.image.onerror = null;
    state.reveal?.cancel();
    state.poster.remove();
  }

  function settle() {
    if (!allowsMotion()) current?.reveal?.cancel();
  }
  window.addEventListener('atelier:preferences', settle);
  still.addEventListener('change', settle);
  document.addEventListener('visibilitychange', settle);
  window.addEventListener('pagehide', end);
  motion.viewportPoster = Object.freeze({begin, end});
})();
