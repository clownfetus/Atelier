/* Earned Google AI-era micro-motion triggers (Motion v2 compliant).
   Everything is silent unless Full motion is active and reduced motion / forced colors are off. */
(() => {
  'use strict';

  if (window.AtelierAIMotion) return;

  const timers = new WeakMap();

  function isFull() {
    if (document.hidden) return false;
    const mode = window.AtelierMotionPolicy?.mode?.() || document.documentElement.dataset.motionMode || 'full';
    if (mode !== 'full') return false;
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches) return false;
    if (window.matchMedia?.('(forced-colors: active)')?.matches) return false;
    return true;
  }

  function pulseClass(el, cls, ms = 600) {
    if (!el || !isFull()) return;
    const map = timers.get(el) || {};
    if (map[cls]) clearTimeout(map[cls]);
    el.classList.remove(cls);
    void el.offsetWidth;
    el.classList.add(cls);
    map[cls] = setTimeout(() => {
      el.classList.remove(cls);
      delete map[cls];
    }, ms);
    timers.set(el, map);
  }

  function igniteLogo() {
    pulseClass(document.getElementById('topbar'), 'is-logo-ignited', 600);
  }

  function transferColour(barEl, chipEl, hex) {
    if (!isFull()) return;
    if (barEl && hex) barEl.style.setProperty('--transfer-hex', hex);
    pulseClass(barEl, 'is-colour-transfer', 460);
    pulseClass(chipEl, 'is-transfer-pop', 420);
  }

  function lookSweep(headEl, colours = []) {
    if (!headEl || !isFull()) return;
    const list = colours.filter(Boolean);
    headEl.style.setProperty('--ht-sweep-1', list[0] || 'var(--acc)');
    headEl.style.setProperty('--ht-sweep-2', list[1] || list[0] || 'var(--energy-sky)');
    headEl.style.setProperty('--ht-sweep-3', list[2] || list[1] || 'var(--energy-emerald)');
    headEl.style.setProperty('--ht-sweep-4', list[3] || list[2] || 'var(--energy-amber)');
    pulseClass(headEl, 'is-look-sweep', 640);
  }

  function pinArc(fromBtn, path, hex = '') {
    if (!fromBtn || !path || !isFull()) return;
    const colour = hex || getComputedStyle(fromBtn.closest('.folder-card-wrap')?.querySelector('.card-icon') || fromBtn).color || '#69c9ff';
    requestAnimationFrame(() => {
      const escaped = typeof CSS !== 'undefined' && CSS.escape ? CSS.escape(path) : path.replace(/"/g, '\\"');
      const chip = document.querySelector(`#home-pins .library-pin-chip[data-pin-path="${escaped}"]`);
      if (!chip) return;
      window.AtelierMotion?.elasticSwatch?.(fromBtn, chip, colour);
      pulseClass(chip, 'is-pin-arrived', 480);
    });
  }

  const LIGHTING_SWEEPS = Object.freeze({
    tokyo2099: 'linear-gradient(90deg, transparent, #38e2e8, #ff5d8f, #69c9ff, transparent)',
    klyntar: 'linear-gradient(90deg, transparent, #6f42c1, #d85bff, #4f80cc, transparent)',
    wakanda: 'linear-gradient(90deg, transparent, #f5b942, #ffd014, #eb9a72, transparent)',
    yggsgard: 'linear-gradient(90deg, transparent, #69c9ff, #ffd014, #45ab91, transparent)',
    emissive: 'linear-gradient(90deg, transparent, #69c9ff, #00c868, #69c9ff, transparent)',
    'hero-gallery': 'linear-gradient(90deg, transparent, #69c9ff, #ffffff, #eb9a72, transparent)',
    showcase: 'linear-gradient(90deg, transparent, #2b7fff, #00c868, #ffd014, #ff5d8f, transparent)',
    studio: 'linear-gradient(90deg, transparent, var(--energy-sky), var(--acc), transparent)',
  });

  function sweepViewportHead(kind) {
    if (!isFull()) return;
    const head = document.getElementById('viewport-head');
    if (!head) return;
    head.querySelectorAll(':scope > .ai-head-sweep').forEach(node => node.remove());
    const sweep = document.createElement('span');
    sweep.className = 'ai-head-sweep';
    sweep.setAttribute('aria-hidden', 'true');
    sweep.style.setProperty('--vp-lighting-sweep', LIGHTING_SWEEPS[kind] || LIGHTING_SWEEPS.studio);
    head.append(sweep);
    const clean = () => sweep.remove();
    sweep.addEventListener('animationend', clean, { once: true });
    setTimeout(clean, 540);
  }

  function wirePointerRim(el) {
    if (!el) return;
    let raf = 0;
    let latestX = '50%';
    el.addEventListener('pointermove', event => {
      if (!isFull() || document.documentElement.dataset.finish !== 'atmospheric') {
        if (el.classList.contains('has-pointer')) el.classList.remove('has-pointer');
        return;
      }
      const rect = el.getBoundingClientRect();
      if (!rect.width) return;
      const pct = Math.max(0, Math.min(100, ((event.clientX - rect.left) / rect.width) * 100));
      latestX = `${pct.toFixed(1)}%`;
      el.classList.add('has-pointer');
      if (raf) return;
      raf = requestAnimationFrame(() => {
        raf = 0;
        el.style.setProperty('--pointer-x', latestX);
      });
    }, { passive: true });
    el.addEventListener('pointerleave', () => {
      el.classList.remove('has-pointer');
    });
  }

  function pieceColourFromElement(itemEl) {
    const icon = itemEl?.querySelector('.sb-item-badge, [data-piece], .sb-icon');
    const type = itemEl?.dataset?.fileType || itemEl?.dataset?.type || icon?.dataset?.piece || '';
    if (type === 'texture') return 'var(--atelier-texture)';
    if (type === 'mesh') return 'var(--atelier-mesh)';
    if (type === 'material') return 'var(--atelier-material)';
    if (type === 'vfx' || type === 'curve') return 'var(--studio-emblem-vfx)';
    return 'var(--energy-sky)';
  }

  function init() {
    wirePointerRim(document.getElementById('topbar'));
    wirePointerRim(document.getElementById('sidebar-footer'));

    // Compare wipe seam illumination while dragging
    const comparison = document.getElementById('viewport-comparison');
    const wipeRange = document.getElementById('viewport-wipe-range');
    const wipeLine = document.getElementById('viewport-wipe-line');
    if (comparison && (wipeRange || wipeLine)) {
      const startWipe = () => { if (isFull()) comparison.classList.add('is-wiping'); };
      const endWipe = () => comparison.classList.remove('is-wiping');
      for (const target of [wipeRange, wipeLine].filter(Boolean)) {
        target.addEventListener('pointerdown', startWipe);
        target.addEventListener('input', startWipe);
      }
      window.addEventListener('pointerup', endWipe, { passive: true });
      window.addEventListener('pointercancel', endWipe, { passive: true });
      wipeRange?.addEventListener('change', endWipe);
    }

    // Viewport capture shutter flash & recording indicator
    const stage = document.getElementById('viewport-stage');
    for (const id of ['viewport-poster', 'viewport-share-card', 'viewport-spec-sheet', 'viewport-turnaround', 'viewport-galacta-portrait']) {
      document.getElementById(id)?.addEventListener('click', () => pulseClass(stage, 'is-capturing', 520));
    }
    const captureCancel = document.getElementById('viewport-capture-cancel');
    const captureMenu = document.getElementById('viewport-capture-menu');
    if (captureCancel && captureMenu) {
      new MutationObserver(() => {
        captureMenu.classList.toggle('is-recording', !captureCancel.hidden && isFull());
      }).observe(captureCancel, { attributes: true, attributeFilter: ['hidden'] });
    }

    // Viewport Blender live send state
    const blenderSend = document.getElementById('viewport-blender-send');
    const vpStatus = document.getElementById('viewport-status');
    let sendingTimer = 0;
    if (blenderSend) {
      blenderSend.addEventListener('click', () => {
        if (!isFull()) return;
        blenderSend.classList.remove('is-sent');
        blenderSend.classList.add('is-sending');
        if (sendingTimer) clearTimeout(sendingTimer);
        sendingTimer = setTimeout(() => blenderSend.classList.remove('is-sending'), 5000);
      });
    }
    if (vpStatus && blenderSend) {
      new MutationObserver(() => {
        if (!blenderSend.classList.contains('is-sending')) return;
        const kind = vpStatus.dataset.kind || '';
        const text = vpStatus.textContent || '';
        if (kind === 'success' || /sent|blender/i.test(text) && kind !== 'error') {
          if (sendingTimer) { clearTimeout(sendingTimer); sendingTimer = 0; }
          blenderSend.classList.remove('is-sending');
          if (kind === 'success') pulseClass(blenderSend, 'is-sent', 600);
        } else if (kind === 'error' || kind === 'warning') {
          if (sendingTimer) { clearTimeout(sendingTimer); sendingTimer = 0; }
          blenderSend.classList.remove('is-sending');
        }
      }).observe(vpStatus, { attributes: true, childList: true, characterData: true, subtree: true });
    }

    // Lighting / Showcase sweep on #viewport-head
    document.getElementById('viewport-lighting')?.addEventListener('change', e => sweepViewportHead(e.target.value));
    document.getElementById('viewport-showcase')?.addEventListener('click', e => {
      if (e.currentTarget.getAttribute('aria-pressed') !== 'true') sweepViewportHead('showcase');
    });

    // Diagnostic edge scan (UV X-Ray & Mesh QA)
    const uvBar = document.querySelector('#viewport-materials .vp-uv-toggle');
    for (const id of ['viewport-uv-toggle', 'viewport-qa-ghost', 'viewport-qa-backfaces', 'viewport-qa-stress']) {
      document.getElementById(id)?.addEventListener('click', () => {
        pulseClass(uvBar, 'is-diagnostic-scan', 480);
      });
    }

    // First-run setup row lock-in trace
    const setupRows = document.getElementById('setup-rows');
    if (setupRows) {
      new MutationObserver(records => {
        for (const r of records) {
          if (r.type === 'attributes' && r.attributeName === 'data-state') {
            const row = r.target;
            if (row.dataset?.state === 'ok') pulseClass(row, 'is-locked-in', 600);
          }
        }
      }).observe(setupRows, { attributes: true, subtree: true, attributeFilter: ['data-state'], attributeOldValue: true });
    }

    // Mod tray item arrival ripple
    const trayList = document.getElementById('sidebar-list');
    const trayFooter = document.getElementById('sidebar-footer');
    if (trayList && trayFooter) {
      let trayReady = false;
      requestAnimationFrame(() => { trayReady = true; });
      new MutationObserver(records => {
        if (!trayReady || !isFull()) return;
        const addedItem = records.flatMap(r => [...r.addedNodes]).find(n => n.nodeType === 1 && n.classList?.contains('sb-item'));
        if (!addedItem) return;
        const colour = pieceColourFromElement(addedItem);
        trayFooter.style.setProperty('--tray-impact-colour', colour);
        pulseClass(trayFooter, 'is-tray-impact', 460);
        const type = addedItem.dataset?.fileType || addedItem.dataset?.type;
        if (type) {
          const seg = document.querySelector(`#tray-composition .mod-comp-seg[data-piece="${CSS.escape(type)}"]`);
          pulseClass(seg, 'is-ripple', 460);
        }
      }).observe(trayList, { childList: true });
    }

    // VFX Motionboard channel tint sync on toolbar rim
    document.getElementById('vfx-overlay')?.addEventListener('click', event => {
      const pill = event.target?.closest?.('.mb-channel-pill');
      if (!pill) return;
      const board = pill.closest('.motionboard');
      const dot = pill.querySelector('.mb-channel-dot');
      const col = dot?.style.getPropertyValue('--mb-ch-color') || getComputedStyle(dot || pill).getPropertyValue('--mb-ch-color');
      if (board && col) board.style.setProperty('--mb-active-ch-color', col.trim());
    });

    // Drop target illumination for Mod Open, Repatcher, and Material Texture rows
    for (const selector of ['#mod-open-file-row', '#repatch-overlay .repatch-pickers']) {
      const el = document.querySelector(selector);
      if (!el) continue;
      el.addEventListener('dragenter', () => { if (isFull()) el.classList.add('is-drop-hover'); });
      el.addEventListener('dragover', () => { if (isFull()) el.classList.add('is-drop-hover'); });
      el.addEventListener('dragleave', event => {
        if (!el.contains(event.relatedTarget)) el.classList.remove('is-drop-hover');
      });
      el.addEventListener('drop', () => el.classList.remove('is-drop-hover'));
    }
    const matBody = document.getElementById('mat-body');
    if (matBody) {
      matBody.addEventListener('dragover', event => {
        const row = event.target?.closest?.('.mat-texture');
        if (row && isFull()) row.classList.add('is-drop-hover');
      });
      matBody.addEventListener('dragleave', event => {
        const row = event.target?.closest?.('.mat-texture');
        if (row && !row.contains(event.relatedTarget)) row.classList.remove('is-drop-hover');
      });
      matBody.addEventListener('drop', event => {
        const row = event.target?.closest?.('.mat-texture');
        if (row) row.classList.remove('is-drop-hover');
      });
    }
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, { once: true });
  else init();

  window.AtelierAIMotion = Object.freeze({
    igniteLogo,
    transferColour,
    lookSweep,
    pinArc,
    sweepViewportHead,
    pulseClass,
  });
})();
