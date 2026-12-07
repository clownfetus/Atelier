// The selected costume's installed full-body render sits behind the model loader, then behind the arriving geometry.
// Artwork is optional and the model never waits for it.
(() => {
  'use strict';
  const motion = window.AtelierMotion ||= {};
  const allowsMotion = () => window.AtelierMotionPolicy
    ? AtelierMotionPolicy.allows(1)
    : !matchMedia('(prefers-reduced-motion: reduce)').matches;
  let current = null;

  function begin({skinId, loading, canvas}) {
    end();
    if (!loading || !canvas || !/^\d{7}$/.test(skinId || '')) return;

    const poster = document.createElement('figure');
    poster.className = 'vp-poster';
    poster.dataset.phase = 'loading';
    poster.setAttribute('aria-hidden', 'true');
    const image = new Image();
    image.alt = '';
    image.decoding = 'async';
    image.fetchPriority = 'high';
    image.draggable = false;
    poster.append(image);

    const state = current = {poster, image, loading, canvas};
    image.onload = () => {
      if (current !== state || !loading.isConnected) return;
      if (loading.style.display === 'none') {
        // Geometry and artwork load independently. If appearance is still coming
        // in, late artwork can settle behind the model without interrupting it.
        if (!canvas.closest('.vp-assets-loading')) return end();
        poster.dataset.phase = 'geometry';
        canvas.before(poster);
        return;
      }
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

  // The inspection renderer calls this as the geometry and its appearance arrive.
  function frame(assetsLoading) {
    const state = current;
    if (!state || state.poster.hasAttribute('data-leaving')) return;
    const {poster, loading, canvas} = state;
    if (loading.style.display !== 'none') {
      // A visible loader with no active work is showing an error or empty result.
      if (!assetsLoading) end();
      return;
    }
    if (!poster.isConnected) { if (!assetsLoading) end(); return; }
    if (poster.dataset.phase === 'loading') {
      poster.dataset.phase = 'geometry';
      canvas.before(poster);
    }
    if (assetsLoading) return;
    if (!allowsMotion() || document.hidden) { end(); return; }
    poster.dataset.leaving = '';
    setTimeout(() => { if (current === state) end(); }, (motion.foldMs || 190) + 50);
  }

  function end() {
    const state = current;
    current = null;
    if (!state) return;
    state.image.onload = state.image.onerror = null;
    state.poster.remove();
  }

  window.addEventListener('pagehide', end);
  motion.viewportPoster = Object.freeze({begin, frame, end});
})();
