// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Keep the native details disclosure; Floating UI only positions its contents.
export function bindModelMenu(menu) {
  const anchor = menu.querySelector('summary');
  const panel = menu.querySelector('.vp-popover');
  const popoverSupported = typeof panel.showPopover === 'function' && typeof panel.hidePopover === 'function';
  let stop, pending, ui, generation = 0, layout = 0;
  const load = () => pending ??= import('./vendor/floating-ui/floating-ui-dom.js').then(module => ui = module, () => null);
  anchor.addEventListener('pointerenter', load, {once: true});
  anchor.addEventListener('focus', load, {once: true});
  async function sync() {
    const current = ++generation;
    stop?.(); stop = null;
    if (!menu.open) {
      if (popoverSupported && panel.matches(':popover-open')) panel.hidePopover();
      return;
    }
    if (!(ui || await load()) || generation !== current || !menu.open) return;
    // Preserve the last position for repeat opens, then refine it on this frame.
    panel.dataset.floating = '';
    if (popoverSupported) {
      try {
        panel.setAttribute('popover', 'manual');
        if (!panel.matches(':popover-open')) panel.showPopover();
      } catch {
        panel.removeAttribute('popover');
      }
    }
    const bounds = {padding: 12};
    async function update() {
      const measurement = ++layout;
      const live = () => generation === current && layout === measurement && menu.open;
      const {x, y, placement} = await ui.computePosition(anchor, panel, {
        // Open towards the inspector. The middle of the canvas contains the
        // selected model and the recovery action when every part is hidden.
        strategy: 'fixed', placement: 'bottom-start',
        middleware: [
          ui.offset(10),
          ui.flip({...bounds, fallbackPlacements: ['top-start', 'bottom-end', 'top-end']}),
          ui.shift(bounds),
          ui.size({...bounds, apply({availableWidth, availableHeight}) {
            if (!live()) return;
            panel.style.setProperty('--vp-floating-width', Math.max(0, availableWidth) + 'px');
            panel.style.setProperty('--vp-floating-height', Math.max(0, availableHeight) + 'px');
          }}),
        ],
      });
      if (!live()) return;
      panel.style.left = x + 'px';
      panel.style.top = y + 'px';
      panel.dataset.floatingPlacement = placement;
    }
    stop = ui.autoUpdate(anchor, panel, () => {
      update().catch(() => {
        if (generation !== current) return;
        stop?.(); stop = null;
        if (popoverSupported && panel.matches(':popover-open')) panel.hidePopover();
        panel.removeAttribute('popover');
        delete panel.dataset.floating;
        delete panel.dataset.floatingPlacement;
        panel.style.removeProperty('left');
        panel.style.removeProperty('top');
      });
    });
  }
  new MutationObserver(sync).observe(menu, {attributeFilter: ['open']});
}
