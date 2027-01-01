// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Shared visual & motion language enhancements for Atelier (Motion v2).
// Provides:
//   - AtelierMotion.microPiece(type, size)        Canonical piece SVG silhouettes (#06)
//   - AtelierMotion.compositionStrip(host, items, opts) Live Mod Composition Strip (#06)
//   - AtelierMotion.detent.attach(...)            Physical FLIP detent plates (#04a)
//   - AtelierMotion.registerFlash(container)      Tile · Register 4-corner flash (#02)
//   - AtelierMotion.elasticSwatch(from, to, hex)  Disc · Elastic swatch arc (#02)
//   - AtelierMotion.composeSpecSheet(opts)        Brand-Bible Spec Sheet PNG (#09)
(() => {
  'use strict';

  const SVG_NS = 'http://www.w3.org/2000/svg';

  const PIECE_SHAPES = Object.freeze({
    texture: '<path d="M5 1.5h7.2v4.3a2.4 2.4 0 0 0 0 4.4V14.5H3.8V4.2h1.2z"/>',
    mesh: '<path d="M4.2 1.2h4.2l5.8 13.6H9.6l-1.3-3.1a2.2 2.2 0 0 0 0-3.4z"/>',
    material: '<circle cx="8" cy="8" r="6.2"/>',
    vfx: '<path d="M7.1 2.2l1.6 4.2 4.2 1.6-4.2 1.6-1.6 4.2-1.6-4.2-4.2-1.6 4.2-1.6z"/><circle cx="12.7" cy="3.3" r="1.8"/>',
    audio: '<rect x="2" y="3.5" width="12" height="9" rx="4.5"/><rect x="5" y="6.3" width="1.4" height="3.4" rx=".7" fill="var(--at-audio-bar, var(--bg, #14161d))"/><rect x="7.3" y="4.9" width="1.4" height="6.2" rx=".7" fill="var(--at-audio-bar, var(--bg, #14161d))"/><rect x="9.6" y="6.3" width="1.4" height="3.4" rx=".7" fill="var(--at-audio-bar, var(--bg, #14161d))"/>',
    other: '<rect x="3" y="3" width="10" height="10" rx="2"/>',
  });

  function normalisePieceType(raw) {
    const t = String(raw || '').toLowerCase();
    if (t === 'texture' || t === 'textures') return 'texture';
    if (t === 'mesh' || t === 'meshes' || t === 'geometry') return 'mesh';
    if (t === 'material' || t === 'materials') return 'material';
    if (t === 'vfx' || t === 'curve' || t === 'curves') return 'vfx';
    if (t === 'audio' || t === 'sound' || t === 'voice' || t === 'wem' || t === 'wav') return 'audio';
    return 'other';
  }

  function microPiece(type, size = 10) {
    const kind = normalisePieceType(type);
    const svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('viewBox', '0 0 16 16');
    svg.setAttribute('width', String(size));
    svg.setAttribute('height', String(size));
    svg.setAttribute('fill', 'currentColor');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('focusable', 'false');
    svg.setAttribute('class', 'at-micro-piece');
    svg.dataset.piece = kind;
    svg.innerHTML = PIECE_SHAPES[kind];
    return svg;
  }

  function countPieces(items) {
    const counts = { texture: 0, mesh: 0, material: 0, vfx: 0, other: 0 };
    for (const item of items || []) {
      const k = normalisePieceType(item?.file_type);
      if (k === 'audio') counts.audio = (counts.audio || 0) + 1;
      else counts[k] += 1;
    }
    return counts;
  }

  const PIECE_META = [
    ['texture', 'texture', 'textures'],
    ['mesh', 'mesh', 'meshes'],
    ['material', 'material', 'materials'],
    ['vfx', 'VFX', 'VFX'],
    ['audio', 'audio', 'audio'],
    ['other', 'other', 'other'],
  ];

  const compositions = new WeakMap();
  const segmentMotion = new Map();
  const forced = matchMedia('(forced-colors: active)');
  const canShift = () => !document.hidden && !forced.matches &&
    document.documentElement?.dataset?.palette !== 'contrast' &&
    motionMode() === 'full' && !reducedMotion();
  const activeDetentCancels = new Set();
  const activeSwatchCancels = new Set();
  function settleSegments() {
    if (!canShift()) for (const animation of segmentMotion.values()) animation.cancel();
  }
  function cutTransientEnhancements() {
    settleSegments();
    if (reducedMotion()) {
      for (const cancel of [...activeDetentCancels]) cancel();
      for (const cancel of [...activeSwatchCancels]) cancel();
    }
  }
  window.AtelierMotionPolicy?.query?.().addEventListener('change', cutTransientEnhancements);
  window.addEventListener('atelier:preferences', cutTransientEnhancements);
  window.addEventListener('atelier:inks', cutTransientEnhancements);
  forced.addEventListener('change', cutTransientEnhancements);
  document.addEventListener('visibilitychange', () => {
    settleSegments();
    if (document.hidden) {
      for (const cancel of [...activeDetentCancels]) cancel();
      for (const cancel of [...activeSwatchCancels]) cancel();
    }
  });
  const palettePolicyObs = new MutationObserver(() => {
    if (document.documentElement?.dataset?.palette === 'contrast') {
      cutTransientEnhancements();
      clearChoices();
    }
  });
  palettePolicyObs.observe(document.documentElement, { attributes: true, attributeFilter: ['data-palette'] });
  window.addEventListener('pagehide', () => {
    palettePolicyObs.disconnect();
    for (const cancel of [...activeDetentCancels]) cancel();
    for (const cancel of [...activeSwatchCancels]) cancel();
  });

  // Flex sets the final layout once. Invert only the visible change between those two layouts.
  // Collect all bounds before starting any of the at most five transform animations.
  function shiftSegments(bar, before) {
    const segments = [...bar.children];
    const boxes = segments.map(seg => seg.getBoundingClientRect());
    let edge = before.values().next().value?.left ?? boxes[0]?.left;
    segments.forEach((seg, index) => {
      const box = boxes[index];
      if (!box.width) return;
      const from = before.get(seg) || {left: edge, width: 0};
      edge = from.left + from.width;
      const dx = from.left - box.left;
      if (!dx && from.width === box.width) return;
      const fromScale = from.width / box.width;
      const expressive = !!window.AtelierMotion?.isExpressive?.() && !!window.AtelierMotion?.springs?.frames;
      const animation = expressive
        ? seg.animate(
            window.AtelierMotion.springs.frames(v => ({
              transform: `translateX(${(dx * (1 - v)).toFixed(2)}px) scaleX(${(fromScale + (1 - fromScale) * v).toFixed(4)})`,
            }), {preset: 'snappy', steps: 18}),
            {duration: 300, easing: 'linear'},
          )
        : seg.animate([
            {transform: `translateX(${dx}px) scaleX(${fromScale})`},
            {transform: 'translateX(0) scaleX(1)'},
          ], {duration: AtelierMotion.standardMs, easing: AtelierMotion.ease.standard});
      segmentMotion.set(seg, animation);
      const clear = () => { if (segmentMotion.get(seg) === animation) segmentMotion.delete(seg); };
      animation.finished.then(clear, clear);
    });
  }

  function renderCompositionStrip(host, items, { compact = false, showEmpty = false, project = null } = {}) {
    if (!host) return;
    const list = Array.isArray(items) ? items : [];
    const counts = countPieces(list);
    const total = list.length;
    const previous = compositions.get(host);
    // Curves and VFX share a colour, but not a name. A single type needs a
    // readable caption, even when switching between equal-size selections.
    const single = compact && total && Object.values(counts).filter(Boolean).length === 1;
    const raw = single ? list[0]?.file_type : '';
    const type = raw && list.every(item => item?.file_type === raw) ? raw : '';
    const signature = Object.values(counts).join(':') + ':' + type;
    const reuse = previous?.bar.parentNode === host && previous.project === project && previous.compact === compact;
    if (reuse && previous.signature === signature && (total || showEmpty)) return;
    // Only a live project's tray owns motion. First reads, project switches and receipts are still.
    const shift = reuse && project && compact && canShift() && typeof host.animate === 'function';
    const existing = [...(previous?.bar.children || [])];
    const before = shift ? new Map(existing.map(seg => [seg, seg.getBoundingClientRect()])) : null;
    for (const seg of existing) segmentMotion.get(seg)?.cancel();
    host.classList.add('mod-comp-strip');
    if (!total && !showEmpty) {
      host.hidden = true;
      host.replaceChildren();
      compositions.delete(host);
      return;
    }
    host.hidden = false;
    const bar = reuse ? previous.bar : document.createElement('div');
    bar.className = 'mod-comp-bar';
    bar.setAttribute('aria-hidden', 'true');
    const byType = new Map(existing.map(seg => [seg.dataset.piece, seg]));
    for (const [key, seg] of byType) if (!counts[key]) seg.remove();
    let index = 0;
    const legend = document.createElement('div');
    legend.className = 'mod-comp-legend';
    const summaryParts = [];
    for (const [key, singular, plural] of PIECE_META) {
      const n = counts[key];
      if (!n) continue;
      let seg = reuse && byType.get(key);
      if (!seg) {
        seg = document.createElement('span');
        seg.className = 'mod-comp-seg';
        seg.dataset.piece = key;
        bar.insertBefore(seg, bar.children[index] || null);
      }
      seg.style.flexGrow = String(n);
      index++;

      const chip = document.createElement('span');
      chip.className = 'mod-comp-chip';
      chip.append(microPiece(key, compact ? 9 : 10));
      const num = document.createElement('strong');
      num.textContent = String(n);
      chip.append(num);
      let name = n === 1 ? singular : plural;
      if (single) {
        if (type === 'curve') name = n === 1 ? 'curve' : 'curves';
        else if (key === 'other' || !type) name = n === 1 ? 'edit' : 'edits';
      }
      if (!compact || single) {
        const lbl = document.createElement('span');
        lbl.textContent = name + (single ? ' included' : '');
        chip.append(lbl);
      }
      legend.append(chip);
      summaryParts.push(`${n} ${name}`);
    }
    host.setAttribute('aria-label', summaryParts.length ? `Mod composition: ${summaryParts.join(', ')}` : 'Mod composition: empty');
    if (!total) legend.textContent = 'No edits included';
    if (reuse) previous.legend.replaceWith(legend);
    else host.replaceChildren(bar, legend);
    compositions.set(host, {project, compact, signature, bar, legend});
    if (before) shiftSegments(bar, before);
  }

  function motionMode() {
    if (window.AtelierMotionPolicy?.mode) return window.AtelierMotionPolicy.mode();
    return document.documentElement.dataset.motionMode || 'full';
  }

  function reducedMotion() {
    if (motionMode() === 'off') return true;
    if (document.documentElement?.dataset?.palette === 'contrast') return true;
    if (window.matchMedia?.('(forced-colors: active)')?.matches) return true;
    return !!window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches;
  }

  // ── 04a · Physical Detent Plates ──────────────────────────────────────────
  const attachedDetents = new WeakMap();

  function attachDetent(container, itemSelector = 'button', isActive = null) {
    if (!container || attachedDetents.has(container)) return attachedDetents.get(container) || null;
    const activeFn = isActive || (el =>
      el.getAttribute('aria-current') === 'page' ||
      el.getAttribute('aria-pressed') === 'true' ||
      el.getAttribute('aria-selected') === 'true' ||
      el.classList.contains('active') ||
      el.classList.contains('is-active')
    );
    container.classList.add('at-detent-host');
    const plate = document.createElement('span');
    plate.className = 'at-detent-plate';
    plate.setAttribute('aria-hidden', 'true');
    plate.hidden = true;
    container.prepend(plate);

    let lastTarget = null;
    let lastRect = null;
    let anim = null;
    let rafId = 0;
    let pendingAnimate = false;

    function measureTarget(target) {
      const cRect = container.getBoundingClientRect();
      const tRect = target.getBoundingClientRect();
      if (!cRect.width || !tRect.width) return null;
      const sx = container.offsetWidth ? cRect.width / container.offsetWidth : 1;
      const sy = container.offsetHeight ? cRect.height / container.offsetHeight : 1;
      return {
        x: (tRect.left - cRect.left) / sx - container.clientLeft + container.scrollLeft,
        y: (tRect.top - cRect.top) / sy - container.clientTop + container.scrollTop,
        w: tRect.width / sx,
        h: tRect.height / sy,
      };
    }

    function sync(animate = true) {
      const items = [...container.querySelectorAll(itemSelector)].filter(el => el.parentElement === container && !el.hidden);
      const target = items.find(activeFn) || null;
      if (!target) {
        if (!plate.hidden) plate.hidden = true;
        if (container.classList.contains('is-detent-active')) container.classList.remove('is-detent-active');
        lastTarget = null;
        lastRect = null;
        return;
      }
      const next = measureTarget(target);
      if (!next) return;
      if (plate.hidden) plate.hidden = false;
      if (!container.classList.contains('is-detent-active')) container.classList.add('is-detent-active');
      const mode = motionMode();
      const shouldAnimate = animate && lastRect && lastTarget && lastTarget !== target && !reducedMotion() && typeof plate.animate === 'function';
        if (anim) { try { anim.cancel(); } catch (_) {} anim = null; plate.classList.remove('is-gliding'); }
      plate.style.width = `${next.w}px`;
      plate.style.height = `${next.h}px`;
      plate.style.transform = `translate3d(${next.x}px, ${next.y}px, 0)`;

      if (shouldAnimate) {
        const dx = next.x - lastRect.x;
        const dy = next.y - lastRect.y;
        const heightChanged = Math.abs(next.h - lastRect.h) > 0.5;
        const expressive = mode === 'full' && !!window.AtelierMotion?.isExpressive?.() && !!window.AtelierMotion?.springs?.frames;
        if (expressive) {
          const dist = Math.hypot(dx, dy);
          const stretch = Math.abs(dx) >= 1;
          const stretchCap = stretch ? Math.min(1.18, 1 + (Math.abs(dx) / Math.max(40, next.w)) * 0.18) : 1;
          const frames = window.AtelierMotion.springs.frames((v, p) => {
            const bell = p * 1.35 >= 1 ? 0 : Math.sin(Math.PI * p * 1.35);
            const baseW = lastRect.w + (next.w - lastRect.w) * v;
            const w = stretch ? Math.max(12, baseW * (1 + (Math.max(1.06, stretchCap) - 1) * bell)) : baseW;
            const sy = 1 - 0.06 * bell * Math.min(1, dist / 24);
            const x = lastRect.x + dx * v - (w - baseW) * 0.5;
            const y = lastRect.y + dy * v;
            const frame = {
              transform: `translate3d(${x.toFixed(2)}px, ${y.toFixed(2)}px, 0) scaleY(${sy.toFixed(4)})`,
              width: `${w.toFixed(2)}px`,
            };
            if (heightChanged) frame.height = `${(lastRect.h + (next.h - lastRect.h) * v).toFixed(2)}px`;
            return frame;
          }, {zeta: 0.78, omega: 20, steps: 22});
          plate.classList.add('is-gliding');
          anim = plate.animate(frames, {duration: 240, easing: 'linear'});
          window.AtelierFoley?.tab?.();
        } else {
          const dur = mode === 'full' ? 210 : 140;
          const startFrame = { transform: `translate3d(${lastRect.x}px, ${lastRect.y}px, 0)`, width: `${lastRect.w}px` };
          const endFrame = { transform: `translate3d(${next.x}px, ${next.y}px, 0)`, width: `${next.w}px` };
          if (heightChanged) {
            startFrame.height = `${lastRect.h}px`;
            endFrame.height = `${next.h}px`;
          }
          plate.classList.add('is-gliding');
          anim = plate.animate([startFrame, endFrame], {
            duration: dur,
            easing: 'cubic-bezier(0.22, 1, 0.36, 1)',
          });
        }
        anim.onfinish = () => { anim = null; plate.classList.remove('is-gliding'); };
        anim.oncancel = () => { plate.classList.remove('is-gliding'); };
      }
      lastTarget = target;
      lastRect = next;
    }

    function scheduleSync(animate = true) {
      pendingAnimate = pendingAnimate || animate;
      if (rafId) cancelAnimationFrame(rafId);
      rafId = requestAnimationFrame(() => {
        const shouldAnimate = pendingAnimate;
        pendingAnimate = false;
        rafId = 0;
        sync(shouldAnimate);
      });
    }

    const mo = new MutationObserver(records => {
      if (records.some(r => r.target !== plate && r.target !== container)) scheduleSync(true);
    });
    mo.observe(container, { attributes: true, subtree: true, attributeFilter: ['aria-current', 'aria-pressed', 'aria-selected', 'class', 'hidden'] });
    let ro = null;
    if (typeof ResizeObserver === 'function') {
      ro = new ResizeObserver(() => scheduleSync(false));
      ro.observe(container);
    }
    const cancelActive = () => {
      if (anim) {
        try { anim.cancel(); } catch (_) {}
        anim = null;
      }
      plate.classList.remove('is-gliding');
    };
    activeDetentCancels.add(cancelActive);
    const api = {
      sync,
      destroy() {
        activeDetentCancels.delete(cancelActive);
        if (rafId) cancelAnimationFrame(rafId);
        mo.disconnect();
        ro?.disconnect();
        cancelActive();
        plate.remove();
        container.classList.remove('at-detent-host', 'is-detent-active');
        attachedDetents.delete(container);
      },
    };
    attachedDetents.set(container, api);
    scheduleSync(false);
    return api;
  }

  // ── 02 · Tile · Register 4-Corner Print Flash ─────────────────────────────
  function registerFlash(container) {
    if (!container || reducedMotion()) return;
    const mode = motionMode();
    if (mode === 'off') return;
    container.classList.add('at-register-host');
    container.querySelectorAll(':scope > .at-register-flash').forEach(n => n.remove());
    const overlay = document.createElement('div');
    overlay.className = 'at-register-flash';
    overlay.setAttribute('aria-hidden', 'true');
    for (const pos of ['tl', 'tr', 'bl', 'br']) {
      const tick = document.createElement('span');
      tick.className = `at-register-tick ${pos}`;
      overlay.append(tick);
    }
    container.append(overlay);
    if (typeof overlay.animate === 'function') {
      const expressive = mode === 'full' && !!window.AtelierMotion?.isExpressive?.() && !!window.AtelierMotion?.springs?.frames;
      if (expressive) {
        const dirs = { tl: [-8, -8], tr: [8, -8], bl: [-8, 8], br: [8, 8] };
        const anims = [];
        for (const tick of overlay.querySelectorAll('.at-register-tick')) {
          const key = ['tl', 'tr', 'bl', 'br'].find(k => tick.classList.contains(k));
          const [ox, oy] = dirs[key] || [0, 0];
          const frames = window.AtelierMotion.springs.frames(v => ({
            transform: `translate3d(${(ox * (1 - v)).toFixed(2)}px, ${(oy * (1 - v)).toFixed(2)}px, 0) scale(${(1.22 - 0.22 * v).toFixed(4)})`,
          }), {preset: 'bouncy', steps: 20});
          anims.push(tick.animate(frames, {duration: 340, easing: 'linear'}));
        }
        const hostAnim = overlay.animate(
          window.AtelierMotion.springs.frames(v => ({
            transform: `scale(${(1.06 - 0.06 * v).toFixed(4)})`,
          }), {preset: 'bouncy', steps: 20}),
          {duration: 340, easing: 'linear'},
        );
        anims.push(hostAnim);
        Promise.allSettled(anims.map(a => a.finished)).then(() => overlay.remove());
      } else {
        const dist = mode === 'full' ? 6 : 3;
        const dur = mode === 'full' ? 280 : 180;
        const anim = overlay.animate([
          { transform: `scale(1.03) translateY(-${dist}px)` },
          { transform: 'scale(1) translateY(0)', offset: 0.45 },
          { transform: 'scale(1) translateY(0)' },
        ], {
          duration: dur,
          easing: 'cubic-bezier(0.22, 1, 0.36, 1)',
        });
        anim.onfinish = () => overlay.remove();
      }
    } else {
      setTimeout(() => overlay.remove(), 220);
    }
  }

  // ── 02 · Disc · Elastic Swatch Arc ────────────────────────────────────────
  function elasticSwatch(fromEl, toEl, hex) {
    if (!fromEl || !toEl || !hex) return;
    window.AtelierFoley?.material?.();
    if (reducedMotion()) return;
    const mode = motionMode();
    if (mode === 'off') return;
    const a = fromEl.getBoundingClientRect();
    const b = toEl.getBoundingClientRect();
    if (!a.width || !b.width) return;

    const token = document.createElement('span');
    token.className = 'at-elastic-token';
    token.style.background = hex;
    token.setAttribute('aria-hidden', 'true');
    document.body.append(token);

    const sx = a.left + a.width / 2 - 9;
    const sy = a.top + a.height / 2 - 9;
    const ex = b.left + b.width / 2 - 9;
    const ey = b.top + b.height / 2 - 9;
    const expressive = mode === 'full' && !!window.AtelierMotion?.isExpressive?.();
    const dist = Math.hypot(ex - sx, ey - sy);
    const arcLift = expressive ? Math.min(96, Math.max(36, dist * 0.34)) : Math.min(64, Math.max(22, dist * 0.22));
    const mx = (sx + ex) / 2;
    const my = Math.min(sy, ey) - arcLift;
    const angle = Math.atan2(ey - sy, ex - sx) * (180 / Math.PI);

    if (typeof token.animate !== 'function') {
      token.remove();
      return;
    }
    const frames = expressive
      ? [
          { transform: `translate3d(${sx}px, ${sy}px, 0) scale(0.92)` },
          { transform: `translate3d(${mx}px, ${my}px, 0) rotate(${angle.toFixed(1)}deg) scale(1.28, 0.78)`, offset: 0.46 },
          { transform: `translate3d(${ex}px, ${ey}px, 0) scale(0.78, 1.24)`, offset: 0.80 },
          { transform: `translate3d(${ex}px, ${ey}px, 0) scale(1.12, 0.90)`, offset: 0.91 },
          { transform: `translate3d(${ex}px, ${ey}px, 0) scale(0.55)` },
        ]
      : mode === 'full'
        ? [
            { transform: `translate3d(${sx}px, ${sy}px, 0) scale(0.95)` },
            { transform: `translate3d(${mx}px, ${my}px, 0) rotate(${angle.toFixed(1)}deg) scale(1.18, 0.84)`, offset: 0.48 },
            { transform: `translate3d(${ex}px, ${ey}px, 0) scale(0.86, 1.14)`, offset: 0.84 },
            { transform: `translate3d(${ex}px, ${ey}px, 0) scale(1.04, 0.96)`, offset: 0.93 },
            { transform: `translate3d(${ex}px, ${ey}px, 0) scale(0.6)` },
          ]
        : [
            { transform: `translate3d(${sx}px, ${sy}px, 0) scale(0.95)` },
            { transform: `translate3d(${ex}px, ${ey}px, 0) scale(0.75)` },
          ];
    const anim = token.animate(frames, {
      duration: expressive ? 360 : (mode === 'full' ? 320 : 180),
      easing: 'cubic-bezier(0.22, 1, 0.36, 1)',
    });
    const sparkTimer = expressive ? setTimeout(() => {
      if (document.hidden || !window.AtelierMotion?.isExpressive?.()) return;
      window.AtelierMotion?.sparks?.burst?.({
        x: ex + 9, y: ey + 9, count: 6, radius: 26,
        colours: [hex, 'var(--energy-sky, #69C9FF)', 'var(--energy-amber, #FFD014)'],
      });
    }, 280) : 0;
    const cancelSwatch = () => {
      clearTimeout(sparkTimer);
      activeSwatchCancels.delete(cancelSwatch);
      try { anim.cancel(); } catch (_) {}
      token.remove();
    };
    activeSwatchCancels.add(cancelSwatch);
    anim.onfinish = () => { clearTimeout(sparkTimer); activeSwatchCancels.delete(cancelSwatch); token.remove(); };
    anim.oncancel = () => { clearTimeout(sparkTimer); activeSwatchCancels.delete(cancelSwatch); token.remove(); };
  }

  // ── 09 · Brand-Bible "Spec Sheet" Mod Export Card (1200×675 PNG) ──────────
  function composeSpecSheet({
    title = 'Atelier Mod',
    subtitle = '',
    plate = null,
    heroCanvas = null,
    heroImage = null,
    swatches = [],
    counts = null,
    compositionLabel = 'MOD COMPOSITION',
    meta = '',
  } = {}) {
    const W = 1200, H = 675;
    const canvas = document.createElement('canvas');
    canvas.width = W;
    canvas.height = H;
    const ctx = canvas.getContext('2d');
    const isLight = plate ? plate === 'paper' : document.documentElement.dataset.theme === 'light';

    const bg = isLight ? '#F7F7F8' : '#1A1B1E';
    const panelBg = isLight ? '#EFEFF2' : '#242529';
    const stageBg = isLight ? '#E6E7EC' : '#131417';
    const ink = isLight ? '#141518' : '#F2F3F5';
    const muted = isLight ? '#555A64' : '#9AA0AB';
    const rule = isLight ? '#D4D6DC' : '#353841';
    const cTex = isLight ? '#5182CD' : '#4F80CC';
    const cMesh = isLight ? '#3A8F7A' : '#45AB91';
    const cMat = isLight ? '#D75B1E' : '#EB9A72';
    const cVfx = isLight ? '#A95199' : '#D98BCB';

    // Base drafting plate
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, W, H);

    // Outer drafting frame & corner registration ticks
    ctx.strokeStyle = rule;
    ctx.lineWidth = 1;
    ctx.strokeRect(24.5, 24.5, W - 49, H - 49);
    ctx.strokeStyle = muted;
    ctx.lineWidth = 1.5;
    const ticks = [[24, 24, 1, 1], [W - 24, 24, -1, 1], [24, H - 24, 1, -1], [W - 24, H - 24, -1, -1]];
    for (const [x, y, dx, dy] of ticks) {
      ctx.beginPath();
      ctx.moveTo(x, y + dy * 14);
      ctx.lineTo(x, y);
      ctx.lineTo(x + dx * 14, y);
      ctx.stroke();
    }

    // Left hero render stage (720×555)
    const sx = 48, sy = 48, sw = 716, sh = 579;
    ctx.fillStyle = stageBg;
    ctx.fillRect(sx, sy, sw, sh);
    ctx.strokeStyle = rule;
    ctx.lineWidth = 1;
    ctx.strokeRect(sx + 0.5, sy + 0.5, sw - 1, sh - 1);

    // Subtle drafting crosshairs inside stage
    ctx.strokeStyle = isLight ? 'rgba(20,21,24,0.06)' : 'rgba(242,243,245,0.05)';
    ctx.beginPath();
    ctx.moveTo(sx + sw / 2, sy + 16);
    ctx.lineTo(sx + sw / 2, sy + sh - 16);
    ctx.moveTo(sx + 16, sy + sh / 2);
    ctx.lineTo(sx + sw - 16, sy + sh / 2);
    ctx.stroke();

    const source = heroCanvas || heroImage;
    if (source && (source.width || source.naturalWidth)) {
      const iw = source.width || source.naturalWidth;
      const ih = source.height || source.naturalHeight;
      const scale = Math.min((sw - 16) / iw, (sh - 16) / ih);
      const dw = iw * scale, dh = ih * scale;
      ctx.drawImage(source, sx + (sw - dw) / 2, sy + (sh - dh) / 2, dw, dh);
    } else {
      // Fallback architectural emblem composition when generated without 3D canvas
      const cx = sx + sw / 2, cy = sy + sh / 2;
      ctx.strokeStyle = rule;
      ctx.lineWidth = 1;
      for (const r of [90, 150, 210]) {
        ctx.beginPath(); ctx.arc(cx, cy, r, 0, Math.PI * 2); ctx.stroke();
      }
      // Three-piece Atelier emblem scaled cleanly at centre
      ctx.save();
      ctx.translate(cx - 56, cy - 44);
      ctx.scale(5.2, 5.2);
      ctx.fillStyle = cTex;
      ctx.fill(new Path2D('M5 1.5h7.2v4.3a2.4 2.4 0 0 0 0 4.4V14.5H3.8V4.2h1.2z'));
      ctx.translate(6.6, 0);
      ctx.fillStyle = cMesh;
      ctx.fill(new Path2D('M4.2 1.2h4.2l5.8 13.6H9.6l-1.3-3.1a2.2 2.2 0 0 0 0-3.4z'));
      ctx.fillStyle = cMat;
      ctx.beginPath(); ctx.arc(4.8, 10.6, 2.75, 0, Math.PI * 2); ctx.fill();
      ctx.restore();
    }

    // Stage corner stamp
    ctx.fillStyle = panelBg;
    ctx.fillRect(sx + 12, sy + 12, 118, 22);
    ctx.strokeStyle = rule;
    ctx.strokeRect(sx + 12.5, sy + 12.5, 117, 21);
    ctx.fillStyle = muted;
    ctx.font = '600 10px "Fragment Mono", ui-monospace, monospace';
    ctx.fillText('SPEC PLATE 01', sx + 22, sy + 27);

    // Right column specification panel
    const rx = 796, rw = W - rx - 48;

    // Eyebrow + date/meta
    ctx.fillStyle = cMat;
    ctx.font = '600 11px "Fragment Mono", ui-monospace, monospace';
    ctx.fillText('ATELIER · SPECIFICATION SHEET', rx, 66);

    // Title (clipped cleanly to column)
    ctx.fillStyle = ink;
    ctx.font = '700 32px "Inter Display", "Inter", system-ui, sans-serif';
    const titleLines = wrapText(ctx, String(title || 'Atelier Mod'), rw, 2);
    let ty = 112;
    for (const line of titleLines) {
      ctx.fillText(line, rx, ty);
      ty += 38;
    }

    if (subtitle) {
      ctx.fillStyle = muted;
      ctx.font = '500 14px "Inter", system-ui, sans-serif';
      const subLines = wrapText(ctx, String(subtitle), rw, 2);
      for (const line of subLines) {
        ctx.fillText(line, rx, ty + 4);
        ty += 20;
      }
    }

    // Divider
    const div1 = Math.max(ty + 18, 196);
    ctx.fillStyle = rule;
    ctx.fillRect(rx, div1, rw, 1);

    // Palette section
    const palY = div1 + 26;
    ctx.fillStyle = muted;
    ctx.font = '600 11px "Fragment Mono", ui-monospace, monospace';
    ctx.fillText('COLOUR PALETTE', rx, palY);

    const chipList = [...new Set((swatches || [])
      .map(s => String(s || '').trim().toUpperCase())
      .filter(s => /^#[0-9A-F]{6}$/.test(s)))].slice(0, 8);
    if (!chipList.length) {
      ctx.font = '500 14px "Inter", system-ui, sans-serif';
      ctx.fillText('No colours sampled.', rx, palY + 40);
    }
    const cols = 4;
    const chipGap = 10;
    const chipW = Math.floor((rw - chipGap * (cols - 1)) / cols);
    chipList.forEach((hex, idx) => {
      const col = idx % cols;
      const row = Math.floor(idx / cols);
      const cx = rx + col * (chipW + chipGap);
      const cy = palY + 14 + row * 68;
      ctx.fillStyle = panelBg;
      ctx.fillRect(cx, cy, chipW, 58);
      ctx.strokeStyle = rule;
      ctx.strokeRect(cx + 0.5, cy + 0.5, chipW - 1, 57);
      ctx.fillStyle = hex;
      ctx.fillRect(cx + 6, cy + 6, chipW - 12, 28);
      ctx.fillStyle = ink;
      ctx.font = '500 10px "Fragment Mono", ui-monospace, monospace';
      ctx.fillText(hex, cx + 6, cy + 49);
    });

    // Mod Composition Strip section
    const compY = palY + 14 + Math.max(1, Math.ceil(chipList.length / cols)) * 68 + 20;
    ctx.fillStyle = rule;
    ctx.fillRect(rx, compY - 12, rw, 1);
    ctx.fillStyle = muted;
    ctx.font = '600 11px "Fragment Mono", ui-monospace, monospace';
    ctx.fillText(compositionLabel, rx, compY + 10);

    const c = counts || {};
    const entries = [
      ['texture', c.texture || 0, cTex, 'TEX'],
      ['mesh', c.mesh || 0, cMesh, 'MSH'],
      ['material', c.material || 0, cMat, 'MAT'],
      ['vfx', c.vfx || 0, cVfx, 'VFX'],
      ['other', c.other || 0, muted, 'OTHER'],
    ].filter(([, n]) => n > 0);
    const totalCount = entries.reduce((sum, [, n]) => sum + n, 0) || 1;
    const barY = compY + 24;
    if (!entries.length) {
      ctx.font = '500 14px "Inter", system-ui, sans-serif';
      ctx.fillText(counts ? 'No project edits.' : 'Project counts unavailable.', rx, barY + 14);
    }
    const gap = 3;
    const availW = rw - Math.max(0, entries.length - 1) * gap;
    let bx = rx, remaining = totalCount;
    let width = availW;
    for (const [i, [, n, col]] of entries.entries()) {
      const room = width - 3 * (entries.length - i - 1);
      const segW = Math.min(room, Math.max(3, Math.round((n / remaining) * width)));
      ctx.fillStyle = col;
      ctx.fillRect(bx, barY, segW, 10);
      bx += segW + gap;
      remaining -= n;
      width -= segW;
    }

    let lx = rx, ly = barY + 20;
    ctx.font = '600 11px "Fragment Mono", ui-monospace, monospace';
    for (const [, n, col, label] of entries) {
      const text = `${n} ${label}`;
      const labelWidth = ctx.measureText(text).width + 12;
      if (lx + labelWidth > rx + rw) { lx = rx; ly += 20; }
      ctx.fillStyle = col;
      ctx.fillRect(lx, ly, 8, 8);
      ctx.fillStyle = ink;
      ctx.fillText(text, lx + 12, ly + 8);
      lx += labelWidth + 14;
    }

    // Footer brand mark + metadata
    const footY = H - 56;
    ctx.fillStyle = rule;
    ctx.fillRect(rx, footY - 24, rw, 1);

    // Canonical 3-piece mini mark
    ctx.save();
    ctx.translate(rx, footY - 10);
    ctx.scale(1.4, 1.4);
    ctx.fillStyle = cTex;
    ctx.fill(new Path2D('M2 1h5v3a1.8 1.8 0 0 0 0 3.6V11H1.2V3.2H2z'));
    ctx.translate(5.5, 0);
    ctx.fillStyle = cMesh;
    ctx.fill(new Path2D('M1.5 1h3l4.2 10H5.5l-.9-2.2a1.7 1.7 0 0 0 0-2.6z'));
    ctx.fillStyle = cMat;
    ctx.beginPath(); ctx.arc(1.8, 8.2, 2.2, 0, Math.PI * 2); ctx.fill();
    ctx.restore();

    ctx.fillStyle = ink;
    ctx.font = '700 13px "Inter Display", "Inter", system-ui, sans-serif';
    ctx.fillText('ATELIER', rx + 28, footY + 4);

    const stamp = meta || new Date().toISOString().slice(0, 10);
    ctx.fillStyle = muted;
    ctx.font = '500 11px "Fragment Mono", ui-monospace, monospace';
    const mw = ctx.measureText(stamp).width;
    ctx.fillText(stamp, rx + rw - mw, footY + 4);

    return canvas;
  }

  function wrapText(ctx, text, maxW, maxLines) {
    const words = text.split(/\s+/).filter(Boolean);
    const lines = [];
    let current = '';
    for (const word of words) {
      const test = current ? `${current} ${word}` : word;
      if (ctx.measureText(test).width <= maxW || !current) {
        current = test;
      } else {
        lines.push(current);
        current = word;
        if (lines.length === maxLines - 1) break;
      }
    }
    if (current) lines.push(current);
    return lines.slice(0, maxLines);
  }

  // A choice gets one replaceable accent on its handle, never on the pixels underneath.
  const choices = new Map();
  const stillChoice = matchMedia('(prefers-reduced-motion: reduce), (forced-colors: active)');
  function clearChoice(owner) {
    choices.get(owner)?.cancel();
    choices.delete(owner);
  }
  function markChoice(owner, target, kind = 'pin') {
    clearChoice(owner);
    if (!target?.isConnected || !target.animate ||
        document.documentElement?.dataset?.palette === 'contrast' ||
        motionMode() !== 'full' || document.hidden || stillChoice.matches) return;
    const motion = window.AtelierMotion;
    const swatch = kind === 'swatch';
    const pseudoElement = swatch ? '::before' : '::after';
    let animation;
    try {
      animation = target.animate([{scale:swatch ? '1.16' : '.8'}, {scale:'1'}], {
        id:'atelier-choice-' + kind, pseudoElement, duration:motion.fastMs, easing:motion.ease.standard,
      });
    } catch { return; }
    // Older webviews can silently drop pseudoElement. Don't move the control itself.
    if (animation.effect?.pseudoElement !== pseudoElement) { animation.cancel(); return; }
    choices.set(owner, animation);
    animation.onfinish = animation.oncancel = () => {
      if (choices.get(owner) === animation) choices.delete(owner);
    };
  }
  const clearChoices = () => { for (const owner of choices.keys()) clearChoice(owner); };
  window.addEventListener('atelier:preferences', clearChoices);
  window.addEventListener('atelier:inks', clearChoices);
  document.addEventListener('visibilitychange', clearChoices);
  stillChoice.addEventListener('change', clearChoices);
  window.addEventListener('pagehide', clearChoices);

  // Delegated tactile pop on user checkbox toggles and user <details> opens (avoids initial-mount pops).
  const detailsUserToggle = new WeakMap();
  document.addEventListener('click', event => {
    const summary = event.target?.closest?.('summary');
    const details = summary?.parentElement;
    if (details instanceof HTMLDetailsElement && !details.open) {
      detailsUserToggle.set(details, performance.now());
    }
  }, true);
  document.addEventListener('keydown', event => {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    const summary = event.target?.closest?.('summary');
    const details = summary?.parentElement;
    if (details instanceof HTMLDetailsElement && !details.open) {
      detailsUserToggle.set(details, performance.now());
    }
  }, true);
  document.addEventListener('change', event => {
    const cb = event.target;
    if (!(cb instanceof HTMLInputElement) || cb.type !== 'checkbox' || !cb.checked || cb.closest('.switch')) return;
    if (!window.AtelierMotion?.isExpressive?.() || typeof window.AtelierMotion?.animate !== 'function') return;
    window.AtelierMotion.animate(
      cb,
      [{ transform: 'scale(0.84)' }, { transform: 'scale(1.10)', offset: 0.55 }, { transform: 'scale(1)' }],
      { duration: 240, easing: 'cubic-bezier(0.16, 1, 0.3, 1)' },
      'check-pop',
    );
  });
  document.addEventListener('toggle', event => {
    const el = event.target;
    if (!(el instanceof HTMLDetailsElement) || !el.open || el.matches('.vp-menu')) return;
    const armedAt = detailsUserToggle.get(el);
    detailsUserToggle.delete(el);
    if (!armedAt || performance.now() - armedAt > 250) return;
    if (!window.AtelierMotion?.isExpressive?.() || typeof window.AtelierMotion?.animate !== 'function') return;
    for (const child of el.children) {
      if (child.tagName === 'SUMMARY') continue;
      window.AtelierMotion.animate(
        child,
        [{ transform: 'translateY(-4px) scale(0.99)' }, { transform: 'none' }],
        { duration: 200, easing: 'cubic-bezier(0.16, 1, 0.3, 1)' },
        'details-open',
      );
    }
  }, true);

  // Auto-attach physical detent plates to top-level segmented controls on ready.
  function initDetents() {
    const appPages = document.getElementById('app-pages');
    if (appPages) attachDetent(appPages, 'button');
    document.querySelectorAll('#viewport-inspect-tools .vp-segment').forEach(seg => attachDetent(seg, 'button'));
    document.querySelectorAll('.mb-compare').forEach(seg => attachDetent(seg, 'button'));
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', initDetents);
  else initDetents();

  window.AtelierMotion = Object.assign(window.AtelierMotion || {}, {
    normalisePieceType,
    microPiece,
    countPieces,
    compositionStrip: renderCompositionStrip,
    detent: Object.freeze({ attach: attachDetent }),
    registerFlash,
    elasticSwatch,
    composeSpecSheet,
    choiceDetent: Object.freeze({ mark: markChoice, clear: clearChoice }),
  });
})();
