// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// The still glyph for a place with nothing in it: the three pieces at rest (D4), or the X when the place
// couldn't load. It's decorative, and whatever it's mounted in keeps its own text and fallback icon.
(() => {
  'use strict';
  // These hosts usually leave when their container is rebuilt, so the glyph is cleaned up when that happens.
  const live = new Map();
  const watcher = new MutationObserver(() => {
    for (const [host, entry] of live) {
      if (host.isConnected) entry.attached = true;
      else if (entry.attached) { live.delete(host); entry.glyph.destroy(); }
    }
    if (!live.size) watcher.disconnect();
  });

  const HOP_ORDER = ['teal', 'blue', 'disc'];
  const HOP_FRAMES = [
    {translate: '0px 0px', scale: '1 1', offset: 0},
    {translate: '0px 2px', scale: '1.05 0.94', offset: 0.14},
    {translate: '0px -12px', scale: '0.97 1.04', offset: 0.44},
    {translate: '0px 0px', scale: '1.05 0.95', offset: 0.72},
    {translate: '0px -2px', scale: '0.985 1.015', offset: 0.86},
    {translate: '0px 0px', scale: '1 1', offset: 1},
  ];

  function playHop(host) {
    const motion = window.AtelierMotion;
    if (!motion?.isExpressive?.() || typeof motion.animate !== 'function') return;
    HOP_ORDER.forEach((piece, idx) => {
      const el = host.querySelector(`[data-piece="${piece}"]`);
      if (!el) return;
      el.style.transformBox = 'fill-box';
      el.style.transformOrigin = 'center bottom';
      motion.animate(el, HOP_FRAMES, {
        duration: 340,
        delay: idx * 45,
        easing: 'cubic-bezier(0.22, 1, 0.36, 1)',
      }, 'empty-hop');
    });
  }

  function cancelHop(host) {
    for (const el of host.querySelectorAll('[data-piece]')) {
      for (const anim of el.getAnimations?.() || []) anim.cancel();
    }
  }

  function mount(container, state = 'info', options = {}) {
    const glyph = window.AtelierMotion?.glyph;
    if (!container || !glyph) return null;
    const shouldHop = options?.hop !== false && state === 'info';
    const host = document.createElement('span');
    host.className = 'empty-state-glyph';
    host.setAttribute('aria-hidden', 'true');
    let destroyed = false;
    try {
      container.prepend(host);
      const handle = glyph.mount(host, {state, still: true});
      // The inline frame leaves the disc room to travel, so the still pose sits off its middle. It never
      // moves, so the drawing is measured once and nudged until its own bounds are centred in the box.
      const centre = () => {
        const svg = host.querySelector('svg'), shape = svg?.querySelector('g'), view = svg?.viewBox.baseVal;
        const bounds = shape?.getBBox();
        if (!bounds?.width || !view?.width) return false;
        const dx = view.x + view.width / 2 - (bounds.x + bounds.width / 2);
        const dy = view.y + view.height / 2 - (bounds.y + bounds.height / 2);
        svg.style.transform = `translate(${(dx / view.width * 100).toFixed(2)}%, ${(dy / view.height * 100).toFixed(2)}%)`;
        return true;
      };
      const settleAndHop = () => {
        if (destroyed || !host.isConnected) return;
        if (!centre()) {
          requestAnimationFrame(() => {
            if (destroyed || !host.isConnected) return;
            centre();
            if (shouldHop) playHop(host);
          });
          return;
        }
        if (shouldHop) playHop(host);
      };
      requestAnimationFrame(settleAndHop);
      if (!live.size) watcher.observe(document.documentElement, {childList: true, subtree: true});
      live.set(host, {glyph: handle, attached: host.isConnected});
      return {
        destroy() {
          if (destroyed) return;
          destroyed = true;
          cancelHop(host);
          live.delete(host);
          handle.destroy();
          host.remove();
        },
      };
    } catch (error) {
      destroyed = true;
      host.remove();
      console.warn('Empty state glyph unavailable', error);
      return null;
    }
  }

  window.AtelierEmptyGlyph = Object.freeze({mount});
})();
