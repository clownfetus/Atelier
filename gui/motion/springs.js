// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Shared analytical spring solver, interruption-safe WAAPI runner,
// top-layer-safe geometric sparks, and unified expressive policy gate.
(() => {
  'use strict';

  const motion = window.AtelierMotion ||= {};
  const reducedMq = matchMedia('(prefers-reduced-motion: reduce)');
  const forcedMq = matchMedia('(forced-colors: active)');

  function isExpressive() {
    if (document.hidden) return false;
    if (window.AtelierMotionPolicy?.mode?.() !== 'full') return false;
    if (document.documentElement?.dataset?.palette === 'contrast') return false;
    if (reducedMq.matches || forcedMq.matches) return false;
    return true;
  }

  const PRESETS = Object.freeze({
    pop:    Object.freeze({ zeta: 0.66, omega: 14, ms: 340 }),
    snappy: Object.freeze({ zeta: 0.74, omega: 16, ms: 260 }),
    bouncy: Object.freeze({ zeta: 0.56, omega: 13, ms: 420 }),
    jelly:  Object.freeze({ zeta: 0.54, omega: 14, ms: 400 }),
  });

  /**
   * Normalised analytical step response x(t) for a 2nd-order damped oscillator (0 -> 1).
   * Exact 0 at t <= 0 and 1 at t >= 1; overshoots > 1 when 0 <= zeta < 1.
   */
  function solve(t, zeta = PRESETS.pop.zeta, omega = PRESETS.pop.omega) {
    if (!Number.isFinite(t) || t <= 0) return 0;
    if (t >= 1) return 1;
    const z = Number.isFinite(zeta) && zeta >= 0 ? zeta : PRESETS.pop.zeta;
    const w = Number.isFinite(omega) && omega > 0 ? omega : PRESETS.pop.omega;

    if (z < 1 - 1e-6) {
      const wd = w * Math.sqrt(1 - z * z);
      return 1 - Math.exp(-z * w * t) * (Math.cos(wd * t) + ((z * w) / wd) * Math.sin(wd * t));
    }
    if (z <= 1 + 1e-6) {
      return 1 - Math.exp(-w * t) * (1 + w * t);
    }
    const s = w * Math.sqrt(z * z - 1);
    const r1 = -z * w + s;
    const r2 = -z * w - s;
    return 1 - (r2 * Math.exp(r1 * t) - r1 * Math.exp(r2 * t)) / (r2 - r1);
  }

  function frames(builder, opts = {}) {
    if (typeof builder !== 'function') return [];
    const base = (opts?.preset && PRESETS[opts.preset]) || PRESETS.pop;
    const zeta = Number.isFinite(opts?.zeta) ? opts.zeta : base.zeta;
    const omega = Number.isFinite(opts?.omega) ? opts.omega : base.omega;
    const rawSteps = Number(opts?.steps);
    const steps = Number.isFinite(rawSteps) && rawSteps >= 2 ? Math.min(120, Math.round(rawSteps)) : 24;
    const result = [];
    for (let i = 0; i <= steps; i++) {
      const p = i / steps;
      const v = solve(p, zeta, omega);
      result.push(builder(v, p));
    }
    return result;
  }

  // Active WAAPI animations keyed by Element -> slot name.
  // Entries are removed on completion or cancellation so detached DOM nodes are never retained.
  const activeSlots = new Map();

  function cancelSlot(el, slotName) {
    const slots = activeSlots.get(el);
    if (!slots) return;
    const entry = slots.get(slotName);
    if (!entry) return;
    entry.cleanup();
  }

  function cancelAllAnimations() {
    for (const slots of [...activeSlots.values()]) {
      for (const entry of [...slots.values()]) entry.cleanup();
    }
    activeSlots.clear();
  }

  function animate(el, keyframes, opts, slot = 'default') {
    const slotName = String(slot || 'default');
    cancelSlot(el, slotName);
    if (!el || !el.isConnected || typeof el.animate !== 'function') return null;
    if (!isExpressive() || !Array.isArray(keyframes) || keyframes.length === 0) return null;

    const animOpts = typeof opts === 'number' ? { duration: opts } : { ...(opts || {}) };
    let anim;
    try {
      anim = el.animate(keyframes, animOpts);
    } catch (_) {
      return null;
    }

    let cleaned = false;
    const cleanup = () => {
      if (cleaned) return;
      cleaned = true;
      const slots = activeSlots.get(el);
      if (slots && slots.get(slotName)?.anim === anim) {
        slots.delete(slotName);
        if (slots.size === 0) activeSlots.delete(el);
      }
      try { anim.cancel(); } catch (_) {}
    };

    const removeEntryOnly = () => {
      if (cleaned) return;
      cleaned = true;
      const slots = activeSlots.get(el);
      if (slots && slots.get(slotName)?.anim === anim) {
        slots.delete(slotName);
        if (slots.size === 0) activeSlots.delete(el);
      }
    };

    let slots = activeSlots.get(el);
    if (!slots) {
      slots = new Map();
      activeSlots.set(el, slots);
    }
    slots.set(slotName, { anim, cleanup });
    anim.finished.then(removeEntryOnly, removeEntryOnly);
    return anim;
  }

  // Top-layer-safe geometric sparks (GPU-only transform + opacity, zero idle rAF).
  const SPARK_SHAPES = ['circle', 'pill', 'diamond'];
  const DEFAULT_COLOURS = [
    'var(--energy-cobalt, #2B7FFF)',
    'var(--energy-emerald, #00C868)',
    'var(--energy-amber, #FFD014)',
    'var(--energy-sky, #69C9FF)',
    'var(--atelier-material, #EB9A72)',
  ];
  const activeBursts = new Set();

  function resolveSparkHost(explicitHost) {
    if (explicitHost && explicitHost.isConnected) return explicitHost;
    const openDialogs = [...document.querySelectorAll('dialog[open]')];
    return openDialogs.at(-1) || document.body;
  }

  function fixedContainingOffset(host) {
    if (!host || host === document.body || host === document.documentElement) return { x: 0, y: 0 };
    const cs = getComputedStyle(host);
    const createsBlock =
      (cs.transform && cs.transform !== 'none') ||
      (cs.translate && cs.translate !== 'none') ||
      (cs.scale && cs.scale !== 'none') ||
      (cs.rotate && cs.rotate !== 'none') ||
      (cs.filter && cs.filter !== 'none') ||
      (cs.perspective && cs.perspective !== 'none') ||
      (cs.backdropFilter && cs.backdropFilter !== 'none') ||
      (cs.willChange && /\b(?:transform|translate|scale|rotate|filter|perspective|backdrop-filter)\b/.test(cs.willChange)) ||
      (cs.contain && /\b(?:paint|layout|strict|content)\b/.test(cs.contain));
    if (!createsBlock) return { x: 0, y: 0 };
    const rect = host.getBoundingClientRect();
    return { x: rect.left, y: rect.top };
  }

  function burst(opts = {}) {
    if (!isExpressive() || !document.body) return () => {};
    const targetHost = resolveSparkHost(opts?.host);
    if (!targetHost) return () => {};

    const rawCount = Number(opts?.count);
    const count = Math.max(4, Math.min(16, Number.isFinite(rawCount) ? Math.round(rawCount) : 12));
    const rawRadius = Number(opts?.radius);
    const radius = Number.isFinite(rawRadius) && rawRadius > 0 ? rawRadius : 44;
    const colours = Array.isArray(opts?.colours) && opts.colours.length ? opts.colours : DEFAULT_COLOURS;
    const offset = fixedContainingOffset(targetHost);
    const originX = (Number.isFinite(opts?.x) ? opts.x : innerWidth * 0.5) - offset.x;
    const originY = (Number.isFinite(opts?.y) ? opts.y : innerHeight * 0.5) - offset.y;

    const nodes = [];
    const anims = [];
    let maxDuration = 0;

    for (let i = 0; i < count; i++) {
      const shape = SPARK_SHAPES[i % SPARK_SHAPES.length];
      const colour = colours[i % colours.length];
      const angle = (i / count) * Math.PI * 2 + ((i % 2 === 0 ? 1 : -1) * 0.14);
      const dist = radius * (0.65 + 0.45 * ((i % 3) / 2));
      const dx = Math.cos(angle) * dist;
      const dy = Math.sin(angle) * dist;
      const baseRot = shape === 'diamond' ? 45 : (angle * 180) / Math.PI;
      const spin = shape === 'circle' ? 0 : (i % 2 === 0 ? 35 : -35);
      const duration = 320 + (i % 4) * 30;
      if (duration > maxDuration) maxDuration = duration;

      const el = document.createElement('span');
      el.setAttribute('data-pixel-spark', shape);
      el.setAttribute('aria-hidden', 'true');
      const width = shape === 'pill' ? '12px' : '7px';
      const height = shape === 'pill' ? '5px' : '7px';
      const borderRadius = shape === 'diamond' ? '2px' : '999px';
      el.style.cssText =
        'position:fixed;left:0;top:0;pointer-events:none;margin:0;padding:0;' +
        'z-index:var(--studio-layer-top, 10000);transform-origin:center;will-change:transform,opacity;' +
        `width:${width};height:${height};border-radius:${borderRadius};background:${colour};`;

      targetHost.appendChild(el);
      nodes.push(el);

      if (typeof el.animate === 'function') {
        try {
          const anim = el.animate([
            {
              transform: `translate3d(${originX.toFixed(1)}px, ${originY.toFixed(1)}px, 0) translate(-50%, -50%) rotate(${baseRot.toFixed(1)}deg) scale(0.35)`,
              opacity: 1,
              offset: 0,
            },
            {
              transform: `translate3d(${(originX + dx * 0.88).toFixed(1)}px, ${(originY + dy * 0.88).toFixed(1)}px, 0) translate(-50%, -50%) rotate(${(baseRot + spin * 0.7).toFixed(1)}deg) scale(1.05)`,
              opacity: 0.95,
              offset: 0.48,
            },
            {
              transform: `translate3d(${(originX + dx).toFixed(1)}px, ${(originY + dy).toFixed(1)}px, 0) translate(-50%, -50%) rotate(${(baseRot + spin).toFixed(1)}deg) scale(0.15)`,
              opacity: 0,
              offset: 1,
            },
          ], {
            duration,
            easing: 'cubic-bezier(0.16, 1, 0.3, 1)',
            fill: 'forwards',
          });
          anims.push(anim);
        } catch (_) {}
      }
    }

    let done = false;
    let timer = 0;
    const cleanup = () => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      activeBursts.delete(cleanup);
      for (const anim of anims) {
        try { anim.cancel(); } catch (_) {}
      }
      for (const node of nodes) node.remove();
    };

    activeBursts.add(cleanup);
    timer = setTimeout(cleanup, maxDuration + 80);
    if (anims.length) {
      Promise.allSettled(anims.map(a => a.finished)).then(cleanup);
    } else {
      cleanup();
    }

    return cleanup;
  }

  function clearSparks() {
    for (const cleanup of [...activeBursts]) cleanup();
    activeBursts.clear();
    for (const orphan of document.querySelectorAll('[data-pixel-spark]')) orphan.remove();
  }

  function forceClearAll() {
    cancelAllAnimations();
    clearSparks();
  }

  function enforcePolicy() {
    if (!isExpressive()) forceClearAll();
  }

  window.addEventListener('atelier:preferences', enforcePolicy);
  window.AtelierMotionPolicy?.query?.()?.addEventListener?.('change', enforcePolicy);
  reducedMq.addEventListener('change', enforcePolicy);
  forcedMq.addEventListener('change', enforcePolicy);
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) forceClearAll();
    else enforcePolicy();
  });
  window.addEventListener('pagehide', forceClearAll);

  const rootObserver = new MutationObserver(enforcePolicy);
  rootObserver.observe(document.documentElement, {
    attributes: true,
    attributeFilter: ['data-palette', 'data-motion-mode'],
  });

  motion.isExpressive = isExpressive;
  motion.springs = Object.freeze({
    presets: PRESETS,
    solve,
    frames,
  });
  motion.animate = animate;
  motion.sparks = Object.freeze({
    burst,
    clear: clearSparks,
  });
})();
