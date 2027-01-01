// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Step-by-step Undo / Redo snapshot history for Atelier editors (Ctrl+Z / Ctrl+Shift+Z).
(() => {
  'use strict';

  const registry = new Map();

  function clone(value) {
    if (typeof structuredClone === 'function') return structuredClone(value);
    return JSON.parse(JSON.stringify(value));
  }

  function create({ limit = 50, coalesceMs = 350 } = {}) {
    let entries = [];
    let cursor = -1;
    let lastKey = '';
    let lastAt = 0;
    let heldKey = '';

    // A captured pointer can pause longer than the typing window. Explicit
    // gestures remain one step until release, cancellation or a different key.
    function beginGesture(key) {
      endStep();
      heldKey = key;
    }

    function endStep() {
      heldKey = '';
      lastKey = '';
      lastAt = 0;
    }

    function reset(snapshot) {
      entries = snapshot == null ? [] : [clone(snapshot)];
      cursor = entries.length - 1;
      endStep();
    }

    function record(snapshot, key = '') {
      if (snapshot == null) return;
      const now = Date.now();
      if (!key || (heldKey && heldKey !== key)) endStep();
      if (cursor >= 0 && JSON.stringify(snapshot) === JSON.stringify(entries[cursor])) return;
      const copy = clone(snapshot);
      if (cursor >= 0 && key && key === lastKey && (heldKey === key || now - lastAt <= coalesceMs) && cursor === entries.length - 1) {
        entries[cursor] = copy;
        lastAt = now;
        return;
      }
      if (cursor < entries.length - 1) entries = entries.slice(0, cursor + 1);
      entries.push(copy);
      if (entries.length > limit) {
        entries.shift();
      }
      cursor = entries.length - 1;
      lastKey = key || '';
      lastAt = now;
    }

    function undo() {
      if (cursor <= 0) return null;
      cursor--;
      endStep();
      return clone(entries[cursor]);
    }

    function redo() {
      if (cursor < 0 || cursor >= entries.length - 1) return null;
      cursor++;
      endStep();
      return clone(entries[cursor]);
    }

    return {
      reset,
      record,
      beginGesture,
      endStep,
      undo,
      redo,
      canUndo: () => cursor > 0,
      canRedo: () => cursor >= 0 && cursor < entries.length - 1,
      undoCount: () => Math.max(0, cursor),
      redoCount: () => Math.max(0, entries.length - 1 - cursor),
      size: () => entries.length,
    };
  }

  function register(overlayId, handlers) {
    registry.set(overlayId, handlers);
  }

  document.addEventListener('keydown', event => {
    if (event.defaultPrevented || !(event.ctrlKey || event.metaKey) || event.altKey) return;
    const key = event.key.toLowerCase();
    const isUndo = key === 'z' && !event.shiftKey;
    const isRedo = (key === 'z' && event.shiftKey) || (key === 'y' && !event.shiftKey);
    if (!isUndo && !isRedo) return;
    const target = event.target;
    if (target instanceof HTMLElement && (target.isContentEditable || target.matches('input:not([type]), input[type="text"], input[type="search"], textarea'))) {
      return;
    }
    if (document.querySelector('dialog[open], #ctx-menu.active')) return;
    const overlay = window.AtelierModal?.topOverlay();
    if (!overlay?.contains(target)) return;
    const handler = registry.get(overlay.id);
    if (!handler) return;
    const handled = isUndo ? handler.undo?.() : handler.redo?.();
    if (handled) {
      const direction = isUndo ? 'undo' : 'redo';
      const nudgeTarget = target?.closest?.('.mat-row, .vp-color-field, .vp-recolour-region, .mb-field') || target;
      if (nudgeTarget && nudgeTarget !== document.body && nudgeTarget !== overlay) {
        window.AtelierPolish?.nudge?.(nudgeTarget, direction);
      }
      window.dispatchEvent(new CustomEvent('atelier:history-step', {
        detail: { direction, overlayId: overlay.id, target: nudgeTarget },
      }));
      event.preventDefault();
      event.stopPropagation();
    }
  });

  window.AtelierHistory = Object.freeze({ create, register });
})();
