// Optional exact costume art belongs only to the mesh loader.
// Artwork is optional and the model never waits for it.
(() => {
  'use strict';
  const motion = window.AtelierMotion ||= {};
  const allowsMotion = () => window.AtelierMotionPolicy
    ? AtelierMotionPolicy.allows(1)
    : !matchMedia('(prefers-reduced-motion: reduce)').matches;
  let current = null;

  function begin({skinId, loading}) {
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
      if (allowsMotion() && !document.hidden) {
        poster.animate([
          {clipPath: 'inset(100% 0 0)', translate: '0 6px'},
          {clipPath: 'inset(0)', translate: '0 0'},
        ], {duration: motion.unfoldMs || 280, easing: motion.ease?.unfold || 'cubic-bezier(.16,1,.3,1)'});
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
    state.poster.remove();
  }

  window.addEventListener('pagehide', end);
  motion.viewportPoster = Object.freeze({begin, end});
})();
