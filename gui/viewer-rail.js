// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Both viewers use native disclosures. Keep their content in place, so the
// active tool can change without moving a focused control or reloading a preview.
(() => {
  'use strict';
  function bind(rail, onOpen) {
    const menus = [...rail.querySelectorAll(':scope > details')];
    function dismiss(restore = false) {
      const menu = menus.find(item => item.open);
      if (!menu) return false;
      menu.open = false;
      if (restore) menu.querySelector('summary').focus({preventScroll:true});
      return true;
    }
    for (const menu of menus) {
      menu.addEventListener('toggle', () => {
        if (!menu.open) return;
        for (const other of menus) if (other !== menu) other.open = false;
        onOpen?.(menu);
      });
    }
    rail.addEventListener('keydown', event => {
      if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey ||
          !['ArrowUp','ArrowDown','Home','End'].includes(event.key)) return;
      const nodes = [...rail.querySelectorAll(':scope > button, :scope > details > summary')]
        .filter(node => !node.disabled && node.getClientRects().length);
      const i = nodes.indexOf(event.target);
      if (i < 0) return;
      event.preventDefault();
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? nodes.length - 1
        : (i + (event.key === 'ArrowUp' ? -1 : 1) + nodes.length) % nodes.length;
      nodes[next].focus();
    });
    return {dismiss};
  }
  window.AtelierViewerRail = Object.freeze({bind});
})();
