// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
/* Earned Google AI-era micro-motion triggers (Motion v2 compliant).
   Everything is silent unless Full motion is active and reduced motion / forced colors are off. */
(() => {
  'use strict';

  if (window.AtelierAIMotion) return;

  const timers = new WeakMap();

  function isFull() {
    if (document.hidden) return false;
    if (document.documentElement?.dataset?.palette === 'contrast') return false;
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
      if (window.AtelierMotion?.isExpressive?.() && window.AtelierMotion?.springs?.frames) {
        const frames = window.AtelierMotion.springs.frames(v => ({
          scale: (0.82 + 0.18 * v).toFixed(4),
        }), {preset: 'bouncy', steps: 20});
        window.AtelierMotion.animate(chip, frames, {duration: 360, easing: 'linear'}, 'pin-pop');
      }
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

  function pieceColour(type) {
    if (type === 'texture') return 'var(--atelier-texture)';
    if (type === 'mesh') return 'var(--atelier-mesh)';
    if (type === 'material') return 'var(--atelier-material)';
    if (type === 'vfx' || type === 'curve') return 'var(--atelier-vfx, var(--studio-emblem-vfx))';
    if (type === 'audio') return 'var(--atelier-audio, #AA98E8)';
    return 'var(--energy-sky)';
  }

  // Each cue owns a single clipped layer. The checked state, artwork, row box and text stay put.
  const canTrace = () => !document.hidden &&
    document.documentElement?.dataset?.palette !== 'contrast' &&
    window.AtelierNorthStar?.mode() === 'full';
  function trace(owner, kind, scroller, colour) {
    if (!owner?.isConnected || !owner.animate || !canTrace()) return;
    const linked = kind === 'links', update = kind === 'update';
    const {standardMs, panelMs, travelMs, ease} = window.AtelierMotion;
    const duration = update ? standardMs : kind === 'arrival' ? travelMs : panelMs;
    const clip = document.createElement('span'), ink = document.createElement('span');
    clip.className = 'north-trace';
    clip.dataset.trace = kind;
    clip.setAttribute('aria-hidden', 'true');
    if (colour) clip.style.color = colour;
    const scrollTop = scroller?.scrollTop;
    if (linked) {
      // A review may contain 128 edits. Bound the animated layer to the visible links.
      const height = scroller.getBoundingClientRect().bottom - owner.getBoundingClientRect().top;
      if (height <= 0) return;
      clip.style.maxHeight = height + 'px';
    }
    clip.append(ink);
    owner.append(clip);
    const frames = linked ? [{transform:'scaleY(0)'}, {transform:'scaleY(1)'}]
      : update ? [{opacity:0}, {opacity:1, offset:.25}, {opacity:0}]
      : [{transform:'translateX(-100%)'}, {transform:'translateX(0)'}, {transform:'translateX(24%)'}];
    const animation = ink.animate(frames, {duration, easing: linked ? ease.standard : 'linear'});
    const controller = new AbortController();
    const options = {signal:controller.signal};
    function stop() {
      controller.abort();
      animation.cancel();
      clip.remove();
    }
    function cut() { if (!canTrace()) stop(); }
    window.addEventListener('atelier:preferences', cut, options);
    window.addEventListener('atelier:inks', cut, options);
    window.addEventListener('resize', stop, options);
    document.addEventListener('visibilitychange', cut, options);
    scroller?.addEventListener('scroll', () => { if (scroller.scrollTop !== scrollTop) stop(); }, options);
    animation.finished.then(stop, stop);
    return stop;
  }

  // A render can detach and re-append every row. Compare saved project paths, never rendered rows,
  // display names, or a server token that may be refreshed for the same asset.
  let traySnapshot = null, arrival = null, arrivalRevision = 0;
  const claimedLandings = new Map();
  function claimTrayLanding(path, ttlMs = 1200) {
    if (!path) return;
    claimedLandings.set(path, performance.now() + Math.max(0, Number(ttlMs) || 1200));
  }
  function isLandingClaimed(path) {
    if (!path) return false;
    const until = claimedLandings.get(path);
    if (!until) return false;
    if (until < performance.now()) { claimedLandings.delete(path); return false; }
    return true;
  }
  function stopArrival() {
    ++arrivalRevision;
    arrival?.();
    arrival = null;
  }
  function trayRow(path, kind, colour) {
    const list = document.getElementById('sidebar-list');
    if (!path || isLandingClaimed(path) || !list || document.getElementById('tray-controls')?.hidden) return;
    const matches = [...list.querySelectorAll('.sb-item')].filter(row => row.dataset.gameRel === path);
    if (matches.length !== 1) return;
    const row = matches[0];
    const bounds = list.getBoundingClientRect(), rect = row.getBoundingClientRect();
    if (!rect.height || rect.top < bounds.top || rect.bottom > bounds.bottom) return;
    return trace(row, kind, list, colour);
  }
  function trayUpdate(path) {
    if (!canTrace() || isLandingClaimed(path) || !traySnapshot?.paths.has(path) || traySnapshot.project !== window.atelierProject()) return;
    stopArrival();
    arrival = trayRow(path, 'update');
  }
  function trayItems(project, items, {savedPath, quietTrayPath} = {}) {
    const before = project && traySnapshot?.project === project ? traySnapshot.paths : null;
    stopArrival();
    if (!project) { traySnapshot = null; return; }
    const paths = new Set();
    let added, count = 0;
    for (const item of items) {
      const path = item.game_rel || item.token;
      if (!path || paths.has(path)) continue;
      paths.add(path);
      if (!before || path === quietTrayPath || isLandingClaimed(path) || before.has(path)) continue;
      count++;
      if (!added || (!added.selected && item.selected)) added = item;
    }
    traySnapshot = {project, paths};
    const effectiveSaved = savedPath && savedPath !== quietTrayPath && !isLandingClaimed(savedPath) ? savedPath : null;
    if (!before || (!added && !effectiveSaved) || !canTrace()) return;
    const revision = arrivalRevision;
    // renderSidebar restores scroll and focus in its preceding microtask.
    queueMicrotask(() => {
      if (revision !== arrivalRevision || traySnapshot?.paths !== paths || !canTrace() || project !== window.atelierProject()) return;
      if (!added) return trayUpdate(effectiveSaved);
      const type = window.AtelierMotion?.normalisePieceType?.(added.file_type) || 'other';
      if (count === 1) {
        arrival = trayRow(added.game_rel, 'arrival', pieceColour(type));
        if (arrival) return;
      }
      // A batch or an unavailable destination gets just one existing summary cue.
      const segment = added.selected && !document.getElementById('tray-controls')?.hidden &&
        document.querySelector(`#tray-composition .mod-comp-seg[data-piece="${type}"]`);
      const owner = segment || document.getElementById('sidebar-footer');
      if (!owner) return;
      const cue = segment ? 'is-ripple' : 'is-tray-impact';
      if (!segment) owner.style.setProperty('--tray-impact-colour', pieceColour(type));
      owner.classList.add(cue);
      const timer = setTimeout(stopArrival, window.AtelierMotion.standardMs + 80);
      arrival = () => {
        clearTimeout(timer);
        owner.classList.remove(cue);
        owner.style.removeProperty('--tray-impact-colour');
      };
    });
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

    const cutArrival = () => {
      if (!canTrace()) stopArrival();
      if (!isFull()) {
        document.querySelectorAll('.ai-head-sweep').forEach(node => node.remove());
        document.querySelectorAll('.is-wiping, .is-recording, .is-sending, .is-region-highlight, .is-region-linked, .is-drop-hover').forEach(node => {
          node.classList.remove('is-wiping', 'is-recording', 'is-sending', 'is-region-highlight', 'is-region-linked', 'is-drop-hover');
        });
      }
    };
    window.addEventListener('atelier:inks', cutArrival);
    window.AtelierMotionPolicy?.query?.().addEventListener('change', cutArrival);
    matchMedia('(forced-colors: active)').addEventListener('change', cutArrival);
    document.addEventListener('visibilitychange', cutArrival);
    new MutationObserver(cutArrival).observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['data-palette', 'data-motion-mode'],
    });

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
        if (row) {
          row.classList.remove('is-drop-hover');
          if (isFull()) {
            window.AtelierMotion?.registerFlash?.(row);
            pulseClass(row, 'is-texture-edited-flash', 560);
          }
        }
      });
    }

    // Dye region 0-7 isolation highlight synced between inspector rows and #viewport-region-legend
    const matInspector = document.getElementById('viewport-material-editor');
    const regionLegend = document.getElementById('viewport-region-legend');
    const syncRegionLegend = id => {
      if (!regionLegend) return;
      regionLegend.querySelectorAll('.is-region-highlight').forEach(el => el.classList.remove('is-region-highlight'));
      if (!id || !isFull()) return;
      for (const badge of regionLegend.querySelectorAll('b, span')) {
        if (badge.textContent.trim() === String(id)) badge.classList.add('is-region-highlight');
      }
    };
    const regionIdFromTarget = target => {
      const colorRow = target?.closest?.('.vp-color-field');
      if (colorRow) {
        if (colorRow.dataset.dyeRegion) return colorRow.dataset.dyeRegion;
        const m = colorRow.dataset.parameter?.match(/^Region\s+([0-7])\b/i);
        if (m) return m[1];
      }
      const regRow = target?.closest?.('.vp-recolour-region');
      if (regRow && regionLegend && !regionLegend.hidden) {
        const idx = Number(regRow.dataset.regionIndex);
        if (Number.isInteger(idx) && idx >= 0 && idx < 7) return String(idx + 1);
      }
      return '';
    };
    if (matInspector && regionLegend) {
      matInspector.addEventListener('pointerover', event => syncRegionLegend(regionIdFromTarget(event.target)));
      matInspector.addEventListener('focusin', event => syncRegionLegend(regionIdFromTarget(event.target)));
      matInspector.addEventListener('pointerout', event => {
        if (!matInspector.contains(event.relatedTarget)) syncRegionLegend('');
      });
      matInspector.addEventListener('focusout', event => {
        if (!matInspector.contains(event.relatedTarget)) syncRegionLegend('');
      });
      regionLegend.addEventListener('pointerover', event => {
        const badge = event.target?.closest?.('b, span');
        if (!badge || !isFull()) return;
        const id = badge.textContent.trim();
        if (!/^[0-7]$/.test(id)) return;
        syncRegionLegend(id);
        matInspector.querySelectorAll('.vp-color-field.is-region-linked').forEach(el => el.classList.remove('is-region-linked'));
        const linked = matInspector.querySelector(`.vp-color-field[data-dye-region="${id}"]`);
        linked?.classList.add('is-region-linked');
      });
      regionLegend.addEventListener('pointerout', event => {
        if (regionLegend.contains(event.relatedTarget)) return;
        syncRegionLegend('');
        matInspector.querySelectorAll('.vp-color-field.is-region-linked').forEach(el => el.classList.remove('is-region-linked'));
      });
    }

    // Texture card & Signal Rail "Edited" border signature on asset update
    const normAsset = path => String(path || '').toLowerCase().replaceAll('\\', '/');
    window.addEventListener('atelier:asset-updated', event => {
      if (!isFull()) return;
      const key = normAsset(event.detail?.game_rel);
      if (!key) return;
      document.querySelectorAll('.assembly-texture-card[data-asset]').forEach(card => {
        if (normAsset(card.dataset.asset) === key) {
          window.AtelierMotion?.registerFlash?.(card);
          pulseClass(card, 'is-texture-edited-flash', 560);
        }
      });
    });
    // S-Map pairing confirmation sweep on #sidebar-footer & #process-s-maps
    window.addEventListener('atelier-s-maps-processed', event => {
      if (!isFull() || !event.detail?.processed?.length) return;
      pulseClass(document.getElementById('sidebar-footer'), 'is-smap-confirmed', 740);
      pulseClass(document.getElementById('process-s-maps'), 'is-smap-confirmed', 640);
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, { once: true });
  else init();

  window.AtelierAIMotion = Object.freeze({
    igniteLogo,
    lookSweep,
    pinArc,
    sweepViewportHead,
    trayItems,
    trayUpdate,
    claimTrayLanding,
    stopArrival,
    trace,
    pulseClass,
  });
})();
