// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Shared local keys only. Never steal characters from search, text fields,
// another editor, or a screen reader navigating the document.
(() => {
  'use strict';
  function bind({original, edited, compare, range, handle, surfaces = [], menu}) {
    const pressed = button => button?.getAttribute('aria-pressed') === 'true';
    const toggle = () => compare ? (pressed(compare) ? edited : compare)
      : (pressed(original) ? edited : original);
    const reset = () => {
      if (!range || range.disabled || !range.getClientRects().length) return;
      range.value = '50';
      range.dispatchEvent(new Event('input', {bubbles:true}));
    };
    const controls = [original, edited, compare, range].filter(Boolean);
    const hint = compare ? 'C: Compare / Edited' : 'C: Original / Edited';
    for (const node of [...controls, ...surfaces]) {
      if (!node) continue;
      const isRange = node === range;
      const title = [node.title, hint, isRange && '0: centre split'].filter(Boolean).join(' · ');
      node.setAttribute('aria-keyshortcuts', isRange ? 'C 0' : 'C');
      // A tooltip on a focused rendering surface steals the first Escape.
      // Keep the pointer hint on the selector, not the canvas or playhead.
      if (controls.includes(node) && !isRange) node.title = title;
      else node.setAttribute('aria-description', title);
      node.addEventListener('keydown', event => {
        if (event.defaultPrevented || event.isComposing || event.repeat || event.altKey ||
            event.metaKey || event.ctrlKey || event.shiftKey || event.target !== node) return;
        if (event.key === '0' && isRange) {
          event.preventDefault(); reset();
        } else if (event.key.toLowerCase() === 'c') {
          const next = toggle();
          if (!next || next.disabled) return;
          // Comparison remains a local shortcut when its controls live in a
          // closed disclosure. Hidden or unavailable features still opt out.
          const pane = next.closest('[data-tool-pane]');
          const tools = pane?.closest('.editor-workarea')?.querySelector(':scope > .viewer-rail');
          const trigger = menu && !menu.open && menu.contains(next) ? menu.querySelector('summary')
            : pane?.closest('[data-tool-hidden]') && tools
              ? [...tools.querySelectorAll('[data-tool]')].find(button => pane.dataset.toolPane.split(' ').includes(button.dataset.tool))
              : next;
          if (next.closest('[inert],[hidden]') || !trigger?.getClientRects().length) return;
          event.preventDefault(); next.click();
          if (isRange && !pressed(compare)) trigger.focus({preventScroll:true});
        }
      });
    }
    if (range) {
      range.addEventListener('dblclick', reset);
      handle?.addEventListener('dblclick', reset);
      if (handle) handle.title = 'Drag to compare · Double-click to centre';
    }
  }
  window.AtelierCompare = Object.freeze({bind});
})();
