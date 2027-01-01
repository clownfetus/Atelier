// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Native page zoom gives the interface more layout space at smaller scales.
(() => {
  'use strict';

  const field = document.getElementById('interface-scale-field');
  const picker = document.getElementById('settings-interface-scale');
  const scales = Array.from(picker.options, option => Number(option.value));
  const storageKey = 'atelier.interfaceScale';
  const defaultScale = 100;
  let requested = defaultScale;
  let applied;
  let applying = false;

  try {
    const saved = Number(localStorage.getItem(storageKey));
    if (scales.includes(saved)) requested = saved;
  } catch { /* Keep the default when storage is unavailable. */ }

  async function applyScale() {
    const api = window.pywebview?.api;
    if (!api?.set_window_scale || applying) return;
    applying = true;
    try {
      while (requested !== applied) {
        const scale = requested;
        if (!await api.set_window_scale(scale)) throw new Error('Page zoom unavailable');
        applied = scale;
        try { localStorage.setItem(storageKey, scale); } catch { /* Apply for this session. */ }
      }
      field.hidden = false;
    } catch {
      requested = applied ?? defaultScale;
      if (applied !== undefined) window.toast?.('Could not change the interface scale.', 'error');
    } finally {
      picker.value = requested;
      applying = false;
    }
  }

  picker.addEventListener('change', () => {
    requested = Number(picker.value);
    applyScale();
  });

  window.addEventListener('keydown', event => {
    if (field.hidden || event.defaultPrevented || event.isComposing || event.altKey || !(event.ctrlKey || event.metaKey)) return;
    const index = scales.indexOf(requested);
    if (event.key === '+' || event.key === '=') requested = scales[Math.min(index + 1, scales.length - 1)];
    else if (event.key === '-') requested = scales[Math.max(index - 1, 0)];
    else if (event.key === '0') requested = defaultScale;
    else return;

    event.preventDefault();
    applyScale();
  });

  window.addEventListener('pywebviewready', applyScale, {once: true});
  applyScale();
})();
