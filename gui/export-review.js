// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
/* Export review and read-only job receipts. No build logic or credentials live here. */
(function () {
  'use strict';
  let overlay, panel, banner, body, title, count, report, actions, opener, stageHost, phaseRail, glyph = null;
  let current = null, busy = false, lastResult = null, preferredFormat = 'standard', includeReleaseKit = false, bannerToken = 0;
  let hiddenByUser = false, glyphStill = false, endNorthStar = null, endLinkedTrace = null;
  let bannerOwner = null, bannerSource = '', inlineOverwrite = null;
  function restoreOverwrite() {
    if (!inlineOverwrite) return;
    const {node, home, group, placeholder} = inlineOverwrite;
    node.classList.remove('active', 'north-inline-overwrite');
    group.setAttribute('role','alertdialog');
    group.setAttribute('aria-modal','true');
    if (placeholder.parentNode === home) placeholder.replaceWith(node);
    else home.append(node);
    inlineOverwrite = null;
  }
  function settleNorthStar() { endNorthStar?.(); endNorthStar = null; endLinkedTrace?.(); endLinkedTrace = null; }
  const playingNorthStar = () => stageHost?.dataset.northStar === 'playing';
  const relayParts = new Set(['texture', 'mesh', 'material']);
  const relayKindOrder = ['texture', 'mesh', 'material'];
  const relayDuoOrder = ['texture', 'material', 'mesh'];
  const relayGlyphId = {texture: 'blue', mesh: 'teal', material: 'disc'};
  const relayPivots = {texture: [96, 130], mesh: [300, 130], material: [202, 146]};
  const RELAY_CENTER_X = 197.615, RELAY_CENTER_Y = 130;
  const RELAY_TO_GLYPH = (0.78 * 400) / 310;
  const svgNS = 'http://www.w3.org/2000/svg';
  const relayPolicy = matchMedia('(prefers-reduced-motion: reduce), (forced-colors: active)');
  let relayLayer, relayFlight, relayFit, relayFinal, relayPending, relaySeat, relayChoreo;
  const protectedFinal = () => playingNorthStar() || !!relayFinal;
  function canRelay() {
    return !relayPolicy.matches && !document.hidden && window.AtelierNorthStar?.mode() === 'full'
      && overlay.classList.contains('active');
  }
  function clearRelay() {
    relayFinal = relayPending = null;
    relayChoreo?.stop(); relayChoreo = null;
    relaySeat?.cancel(); relaySeat = null;
    relayFit?.cancel(); relayFlight?.stop();
    relayLayer?.remove(); relayLayer = null;
    stageHost?.removeAttribute('data-relaying');
    stageHost?.removeAttribute('data-relay-complexity');
    stageHost?.removeAttribute('data-relay-count');
  }
  function relaySvg() {
    const svg = document.createElementNS(svgNS, 'svg');
    svg.setAttribute('viewBox', '0 0 440 310');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('focusable', 'false');
    return svg;
  }
  function makeRelayLayer() {
    const fitPiece = window.AtelierNorthStar?.stageFitPiece;
    if (!fitPiece) return null;
    const svg = relaySvg();
    svg.classList.add('export-relay-layer');
    for (const kind of relayParts) {
      const piece = fitPiece(kind);
      piece.dataset.relaySocket = kind;
      svg.append(piece);
    }
    stageHost.append(svg);
    return svg;
  }
  function createRelayChoreography() {
    const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
    const lerp = (a, b, t) => a + (b - a) * t;
    const easeOut = t => 1 - Math.pow(1 - clamp(t, 0, 1), 3);
    const docked = new Set();
    let addedCount = 0, displayExtra = 0;
    let raf = 0, lastNow = 0, elapsedMs = 0, triadStartSec = 0;
    let blendStart = 0, blendDur = 420, blendFrom = null;
    const feedKick = {texture: 0, mesh: 0, material: 0};
    const live = {};
    const renderedMorph = {texture: '', mesh: ''};
    const defaultPose = kind => {
      const base = window.AtelierNorthStar?.stageFitPose?.(kind) || {x: 0, y: 0, rot: 0};
      return {x: base.x, y: base.y, rot: base.rot, sx: 1, sy: 1, bendAng: 0, morph: null, morphAmt: 0};
    };
    for (const kind of relayKindOrder) live[kind] = defaultPose(kind);

    function discDuoPos(side, th, richness) {
      return [
        side * (104 + 22 * Math.cos(th) - 14 * Math.sin(2 * th)),
        (36 + 12 * richness) * Math.sin(th) + (14 + 8 * richness) * Math.sin(2 * th),
      ];
    }
    function discTriadPos(th, richness) {
      const breath = 1.02 + 0.06 * Math.sin(2 * th) + 0.03 * richness * Math.cos(3 * th);
      const petal = 1 + (0.14 + 0.08 * richness) * Math.sin(3 * th);
      const rx = 128 * breath * petal, ry = 86 * breath * petal;
      const a = th + Math.PI / 3 + (0.14 + 0.05 * richness) * Math.sin(2 * th);
      return [Math.cos(a) * rx, Math.sin(a) * ry];
    }

    function targetPose(kind, tSec, activeKinds, extra) {
      const [px, py] = relayPivots[kind];
      const cx = RELAY_CENTER_X - px, cy = RELAY_CENTER_Y - py;
      const k = activeKinds.length;
      const richness = 1 - Math.exp(-0.42 * Math.max(0, extra));
      const tempo = 1 + 0.16 * richness;
      const kick = feedKick[kind] || 0;
      const kickScale = 1 + 0.12 * kick;

      if (k <= 1) {
        const w = (2 * Math.PI / 2.2) * tempo, th = w * tSec;
        if (kind === 'texture') {
          const dx = 6 * richness * Math.sin(th * 0.5);
          const dy = -11 * Math.sin(th) - 3 * richness * Math.sin(2 * th);
          const rot = 3.5 * Math.sin(th + 0.6) + 2.8 * richness * Math.sin(2 * th) - 7 * kick;
          const breath = 1 + (0.028 + 0.02 * richness) * Math.cos(th);
          const s = 0.86 * kickScale;
          const morphAmt = richness > 0.45 ? 0.24 * richness * Math.pow(Math.sin(th * 0.5), 2) : 0;
          return {x: cx + dx, y: cy + dy, rot, sx: s * breath, sy: s / breath, bendAng: 0,
            morph: morphAmt > 0.002 ? 'squircle' : null, morphAmt};
        }
        if (kind === 'mesh') {
          const dx = (10 + 6 * richness) * Math.sin(th);
          const dy = -(7 + 4 * richness) * Math.abs(Math.sin(th)) + 3;
          const rot = (6.2 + 3.5 * richness) * Math.sin(th) + 2.4 * richness * Math.sin(2 * th - 0.5) + 8 * kick;
          const breath = 1 + (0.025 + 0.02 * richness) * Math.cos(2 * th);
          const s = 0.86 * kickScale;
          const morphAmt = richness > 0.45 ? 0.22 * richness * Math.pow(Math.sin(th * 0.5), 2) : 0;
          return {x: cx + dx, y: cy + dy, rot, sx: s * breath, sy: s / breath, bendAng: 0,
            morph: morphAmt > 0.002 ? 'pill' : null, morphAmt};
        }
        const dx = 16 * richness * Math.sin(th * 0.5);
        const dy = -(15 + 5 * richness) * Math.abs(Math.sin(th)) + 6;
        const sq = 1 + (0.08 + 0.05 * richness) * Math.cos(2 * th);
        const s = 0.94 * kickScale;
        return {x: cx + dx, y: cy + dy, rot: 0, sx: s * sq, sy: s / sq, bendAng: 0, morph: null, morphAmt: 0};
      }

      if (k === 2) {
        const ordered = relayDuoOrder.filter(name => activeKinds.includes(name));
        const idx = ordered.indexOf(kind);
        const side = idx === 0 ? -1 : 1;
        const hasDisc = ordered.includes('material');
        const w = (2 * Math.PI / 2.55) * tempo, th = w * tSec;
        if (hasDisc && kind === 'material') {
          const [ux, uy] = discDuoPos(side, th, richness);
          const dth = 0.015;
          const [ux0, uy0] = discDuoPos(side, th - dth, richness);
          const [ux1, uy1] = discDuoPos(side, th + dth, richness);
          const vx = (ux1 - ux0) / (2 * dth), vy = (uy1 - uy0) / (2 * dth);
          const speed = Math.min(1.25, Math.hypot(vx, vy) / 72);
          const bendAng = Math.atan2(vy, vx) * 180 / Math.PI;
          const stretch = 1 + (0.12 + 0.06 * richness) * speed;
          const s = 0.80 * kickScale;
          return {x: cx + ux, y: cy + uy, rot: 0, sx: s * stretch, sy: s / stretch, bendAng, morph: null, morphAmt: 0};
        }
        if (hasDisc) {
          const ux = side * (94 + 14 * Math.cos(th + 0.35) - 10 * Math.sin(2 * th));
          const uy = -(24 + 8 * richness) * Math.sin(th) + 10 * Math.cos(2 * th);
          const rot = side * (9 + 4 * richness) * Math.sin(th + 0.4) - side * 5 * Math.cos(2 * th) + side * 8 * kick;
          const st = 1 + (0.06 + 0.04 * richness) * Math.sin(2 * th);
          const s = 0.72 * kickScale;
          const morph = kind === 'texture' ? 'squircle' : 'pill';
          const morphAmt = (0.16 + 0.34 * richness) * Math.pow(Math.sin(th * 0.5), 2);
          return {x: cx + ux, y: cy + uy, rot, sx: s * st, sy: s / st, bendAng: 0,
            morph: morphAmt > 0.002 ? morph : null, morphAmt};
        }
        // texture + mesh duo: opposing crescent arcs and fit-testing seesaw probe
        const ux = side * (104 + 18 * Math.cos(th) - 10 * Math.sin(2 * th));
        const uy = side * (28 + 10 * richness) * Math.sin(th) - 10 * Math.cos(2 * th);
        const rot = side * (11 + 5 * richness) * Math.sin(th + 0.35) + side * 4.5 * Math.cos(2 * th) + side * 8 * kick;
        const st = 1 + (0.065 + 0.04 * richness) * Math.sin(2 * th + (idx ? Math.PI * 0.5 : 0));
        const s = 0.70 * kickScale;
        const morph = kind === 'texture' ? 'squircle' : 'pill';
        const morphAmt = (0.18 + 0.36 * richness) * Math.pow(Math.sin(th * 0.5 + (idx ? Math.PI * 0.5 : 0)), 2);
        return {x: cx + ux, y: cy + uy, rot, sx: s * st, sy: s / st, bendAng: 0,
          morph: morphAmt > 0.002 ? morph : null, morphAmt};
      }

      // Tier 3 (Triad): full 3-body Pixel epicyclic orbit, 3-petal radial disc weave & smooth geometric morphs.
      // Equal 120° sector spacing (texture π, material π/3, mesh -π/3) keeps every pair clear at every phase.
      const w = (2 * Math.PI / 2.35) * tempo, th = w * Math.max(0, tSec - triadStartSec);
      const breath = 1.02 + 0.06 * Math.sin(2 * th) + 0.03 * richness * Math.cos(3 * th);
      const rx = 128 * breath, ry = 86 * breath;
      const cyc = ((th / (2 * Math.PI)) % 1 + 1) % 1;
      if (kind === 'texture') {
        const a = th + Math.PI;
        const ux = Math.cos(a) * rx;
        const uy = Math.sin(a) * ry;
        const rot = 18 * Math.sin(a) + (22 + 8 * richness) * Math.cos(2 * a) - 12 * kick;
        const spd = Math.hypot(-rx * Math.sin(a), ry * Math.cos(a)) / Math.max(1, rx);
        const st = 1 + (0.11 + 0.04 * richness) * spd;
        const s = 0.50 * kickScale;
        const wave = Math.sin(Math.PI * ((cyc * 2) % 1));
        const morph = cyc < 0.5 ? 'squircle' : 'pill';
        const morphAmt = (0.76 + 0.16 * richness) * wave * wave;
        return {x: cx + ux, y: cy + uy, rot, sx: s * st, sy: s / st, bendAng: 0,
          morph: morphAmt > 0.002 ? morph : null, morphAmt};
      }
      if (kind === 'mesh') {
        const a = th - Math.PI / 3;
        const ux = Math.cos(a) * rx;
        const uy = Math.sin(a) * ry;
        const rot = -20 * Math.sin(a) - (20 + 8 * richness) * Math.cos(2 * a) + 12 * kick;
        const spd = Math.hypot(-rx * Math.sin(a), ry * Math.cos(a)) / Math.max(1, rx);
        const st = 1 + (0.11 + 0.04 * richness) * spd;
        const s = 0.50 * kickScale;
        const wave = Math.sin(Math.PI * ((cyc * 2 + 0.5) % 1));
        const morph = (cyc < 0.25 || cyc >= 0.75) ? 'pill' : 'squircle';
        const morphAmt = (0.76 + 0.16 * richness) * wave * wave;
        return {x: cx + ux, y: cy + uy, rot, sx: s * st, sy: s / st, bendAng: 0,
          morph: morphAmt > 0.002 ? morph : null, morphAmt};
      }
      const [ux, uy] = discTriadPos(th, richness);
      const dth = 0.015;
      const [ux0, uy0] = discTriadPos(th - dth, richness);
      const [ux1, uy1] = discTriadPos(th + dth, richness);
      const vx = (ux1 - ux0) / (2 * dth), vy = (uy1 - uy0) / (2 * dth);
      const speed = Math.min(1.3, Math.hypot(vx, vy) / 140);
      const bendAng = Math.atan2(vy, vx) * 180 / Math.PI;
      const st = 1 + (0.16 + 0.06 * richness) * speed;
      const s = 0.68 * kickScale;
      return {x: cx + ux, y: cy + uy, rot: 0, sx: s * st, sy: s / st, bendAng, morph: null, morphAmt: 0};
    }

    function blendPose(a, b, e) {
      let morph = null, morphAmt = 0;
      const am = a.morph && a.morphAmt > 0.002 ? a.morph : null;
      const bm = b.morph && b.morphAmt > 0.002 ? b.morph : null;
      if (am && bm && am === bm) { morph = am; morphAmt = lerp(a.morphAmt, b.morphAmt, e); }
      else if (am && !bm) { morph = am; morphAmt = lerp(a.morphAmt, 0, e); }
      else if (!am && bm) { morph = bm; morphAmt = lerp(0, b.morphAmt, e); }
      else if (am && bm) {
        if (e < 0.4) { morph = am; morphAmt = lerp(a.morphAmt, 0, e / 0.4); }
        else { morph = bm; morphAmt = lerp(0, b.morphAmt, (e - 0.4) / 0.6); }
      }
      let angDiff = b.bendAng - a.bendAng;
      while (angDiff > 180) angDiff -= 360;
      while (angDiff < -180) angDiff += 360;
      return {
        x: lerp(a.x, b.x, e),
        y: lerp(a.y, b.y, e),
        rot: lerp(a.rot, b.rot, e),
        sx: lerp(a.sx, b.sx, e),
        sy: lerp(a.sy, b.sy, e),
        bendAng: a.bendAng + angDiff * e,
        morph: morphAmt > 0.002 ? morph : null,
        morphAmt,
      };
    }

    function paint() {
      if (!relayLayer || !docked.size) return;
      const activeKinds = [...docked];
      const tSec = elapsedMs / 1000;
      const bp = blendFrom ? clamp((elapsedMs - blendStart) / blendDur, 0, 1) : 1;
      const be = easeOut(bp);
      if (bp >= 1) blendFrom = null;
      const morphPath = window.AtelierNorthStar?.stageMorphPath;
      for (const kind of activeKinds) {
        const socket = relayLayer.querySelector('[data-relay-socket="' + kind + '"]');
        const shape = socket?.querySelector('.export-relay-piece');
        if (!shape) continue;
        const tgt = targetPose(kind, tSec, activeKinds, displayExtra);
        const cur = blendFrom && blendFrom[kind] ? blendPose(blendFrom[kind], tgt, be) : tgt;
        live[kind] = cur;
        const [px, py] = relayPivots[kind];
        let tf = 'translate(' + cur.x.toFixed(2) + ' ' + cur.y.toFixed(2) + ') translate(' + px + ' ' + py + ')';
        if (kind === 'material') {
          if (Math.abs(cur.sx - 1) > 0.001 || Math.abs(cur.sy - 1) > 0.001) {
            tf += ' rotate(' + cur.bendAng.toFixed(1) + ') scale(' + cur.sx.toFixed(4) + ' ' + cur.sy.toFixed(4) +
              ') rotate(' + (-cur.bendAng).toFixed(1) + ')';
          }
        } else {
          if (Math.abs(cur.rot) > 0.01) tf += ' rotate(' + cur.rot.toFixed(2) + ')';
          if (Math.abs(cur.sx - 1) > 0.001 || Math.abs(cur.sy - 1) > 0.001) {
            tf += ' scale(' + cur.sx.toFixed(4) + ' ' + cur.sy.toFixed(4) + ')';
          }
        }
        tf += ' translate(' + (-px) + ' ' + (-py) + ')';
        shape.setAttribute('transform', tf);
        if (kind !== 'material' && morphPath) {
          const key = cur.morph ? cur.morph + ':' + cur.morphAmt.toFixed(2) : '';
          if (key !== renderedMorph[kind]) {
            renderedMorph[kind] = key;
            const d = morphPath(kind, cur.morph, cur.morphAmt);
            if (d) shape.setAttribute('d', d);
          }
        }
      }
    }

    function tick(now) {
      raf = 0;
      if (!relayLayer || !relayLayer.isConnected || !canRelay()) { stop(); return; }
      const dt = lastNow ? Math.max(0, Math.min(64, now - lastNow)) : 0;
      lastNow = now;
      elapsedMs += dt;
      const targetExtra = Math.max(0, addedCount - docked.size);
      displayExtra += (targetExtra - displayExtra) * Math.min(1, dt * 0.0045);
      for (const kind of relayKindOrder) {
        if (feedKick[kind] > 0.002) feedKick[kind] *= Math.exp(-dt / 130);
        else feedKick[kind] = 0;
      }
      paint();
      raf = requestAnimationFrame(tick);
    }

    function ensureRunning() {
      if (!raf && docked.size && canRelay()) {
        lastNow = performance.now();
        raf = requestAnimationFrame(tick);
      }
    }

    function syncAttrs() {
      if (!stageHost) return;
      stageHost.dataset.relayComplexity = String(docked.size);
      stageHost.dataset.relayCount = String(addedCount);
    }

    function springOffset(kind) {
      const spring = relayLayer?.querySelector('[data-relay-socket="' + kind + '"] [data-relay-spring]');
      if (!spring) return {dx: 0, dy: 0, sx: 1, sy: 1};
      const raw = getComputedStyle(spring).transform;
      if (!raw || raw === 'none') return {dx: 0, dy: 0, sx: 1, sy: 1};
      try {
        const m = new DOMMatrixReadOnly(raw);
        return {dx: m.e, dy: m.f, sx: Math.hypot(m.a, m.b) || 1, sy: Math.hypot(m.c, m.d) || 1};
      } catch (_) { return {dx: 0, dy: 0, sx: 1, sy: 1}; }
    }

    function onDock(kind) {
      if (!relayParts.has(kind)) return;
      const snap = {};
      for (const existing of docked) snap[existing] = {...live[existing]};
      if (!docked.has(kind)) {
        const wasTwo = docked.size === 2;
        docked.add(kind);
        if (wasTwo && docked.size === 3) triadStartSec = elapsedMs / 1000;
        live[kind] = defaultPose(kind);
        snap[kind] = {...live[kind]};
      }
      addedCount += 1;
      blendFrom = snap;
      blendStart = elapsedMs;
      syncAttrs();
      paint();
      ensureRunning();
    }

    function onFeed(kind) {
      if (!relayParts.has(kind)) return;
      if (!docked.has(kind)) { onDock(kind); return; }
      addedCount += 1;
      feedKick[kind] = 1;
      syncAttrs();
      ensureRunning();
    }

    // Exact live brand-space pose array [texture, mesh, material] for AtelierNorthStar.playStage().
    function snapshotBrandPose() {
      return relayKindOrder.map(kind => {
        const isDocked = docked.has(kind);
        const cur = live[kind] || defaultPose(kind);
        const sp = isDocked ? springOffset(kind) : {dx: 0, dy: 0, sx: 1, sy: 1};
        return {
          docked: isDocked,
          x: cur.x + sp.dx,
          y: cur.y + sp.dy,
          rot: (cur.rot || 0) * Math.PI / 180,
          sx: (cur.sx ?? 1) * sp.sx,
          sy: (cur.sy ?? 1) * sp.sy,
          morph: cur.morph || null,
          morphAmt: cur.morphAmt || 0,
        };
      });
    }

    // Exact live 480x400 glyph-canvas pose for seamless warning (!) / error (X) / info handoff.
    function snapshotGlyphPose(flightSnapshot = null) {
      const pieces = window.AtelierMotion?.assembly?.pieces;
      if (!pieces?.POSES?.master) return null;
      const M = pieces.POSES.master;
      const entry = {
        blue: {...M.blue, x: 112, y: 172, rot: -14, sx: 0.06, sy: 0.06},
        teal: {...M.teal, x: 368, y: 172, rot: 14, sx: 0.06, sy: 0.06},
        disc: {...M.disc, x: 240, y: 268, r: 4},
      };
      const out = {};
      for (const kind of relayKindOrder) {
        const id = relayGlyphId[kind];
        if (docked.has(kind)) {
          const cur = live[kind] || defaultPose(kind);
          const sp = springOffset(kind);
          const [px, py] = relayPivots[kind];
          const gx = 240 + (px + cur.x + sp.dx - RELAY_CENTER_X) * RELAY_TO_GLYPH;
          const gy = 200 + (py + cur.y + sp.dy - RELAY_CENTER_Y) * RELAY_TO_GLYPH;
          const sx = (cur.sx ?? 1) * sp.sx * RELAY_TO_GLYPH;
          const sy = (cur.sy ?? 1) * sp.sy * RELAY_TO_GLYPH;
          if (id === 'disc') {
            out.disc = {...M.disc, x: gx, y: gy, r: Math.max(6, M.disc.r * Math.sqrt(Math.max(0.01, sx * sy)))};
          } else {
            out[id] = {...M[id], x: gx, y: gy, rot: cur.rot || 0, sx, sy,
              ...(cur.morph && cur.morphAmt > 0.002 ? {morph: cur.morph, morphAmt: cur.morphAmt} : {})};
          }
        } else if (flightSnapshot && flightSnapshot.kind === kind) {
          if (id === 'disc') {
            out.disc = {...M.disc, x: flightSnapshot.x, y: flightSnapshot.y, r: Math.max(8, M.disc.r * flightSnapshot.scale)};
          } else {
            out[id] = {...M[id], x: flightSnapshot.x, y: flightSnapshot.y, rot: 0,
              sx: flightSnapshot.scale, sy: flightSnapshot.scale};
          }
        } else {
          out[id] = {...entry[id]};
        }
      }
      return out;
    }

    function stop() {
      cancelAnimationFrame(raf);
      raf = 0;
      lastNow = 0;
      blendFrom = null;
    }

    return {
      onDock, onFeed, snapshotBrandPose, snapshotGlyphPose, stop,
      get complexity() { return docked.size; },
      get count() { return addedCount; },
    };
  }
  function snapshotActiveFlight() {
    if (!relayFlight?.node || !stageHost) return null;
    const sRect = stageHost.getBoundingClientRect();
    const shape = relayFlight.node.querySelector('path, circle');
    const fRect = shape?.getBoundingClientRect();
    if (!sRect?.height || !fRect?.width) return null;
    const scalePx = sRect.height / 400;
    const cx = fRect.left + fRect.width / 2, cy = fRect.top + fRect.height / 2;
    const x = Math.max(-60, Math.min(540, 240 + (cx - (sRect.left + sRect.width / 2)) / scalePx));
    const y = Math.max(-40, Math.min(440, 200 + (cy - (sRect.top + sRect.height / 2)) / scalePx));
    const baseH = relayFlight.kind === 'material' ? 100 : 260;
    const scale = Math.max(0.25, Math.min(1.15, fRect.height / (baseH * scalePx)));
    return {kind: relayFlight.kind, x, y, scale};
  }
  function continueRelay() {
    if (relayFlight || relayFit) return;
    if (relayFinal) relayFinal.play();
    else flushRelay();
  }
  function makeRoom(arriving) {
    // Give the already landed pieces a punchier spring-driven response to the
    // new piece. They overshoot slightly and settle cleanly on top of the dance.
    const nudge = {texture:[-16, 9], mesh:[19, -15], material:[7, 18]};
    const moves = [];
    const springFrames = window.AtelierMotion?.springs?.frames;
    for (const socket of relayLayer.querySelectorAll('[data-docked]')) {
      if (socket === arriving) continue;
      const [x, y] = nudge[socket.dataset.relaySocket];
      const spring = socket.querySelector('[data-relay-spring]');
      const frames = springFrames
        ? springFrames(v => {
            const k = v < 0.35 ? v / 0.35 : 1 - (v - 0.35) / 0.65;
            return {transform:'translate(' + (x * k).toFixed(2) + 'px,' + (y * k).toFixed(2) + 'px)'};
          }, {preset:'pop', steps:16})
        : [
            {transform:'translate(0px,0px)', easing:'cubic-bezier(.22,.68,.4,1)'},
            {transform:'translate(' + x + 'px,' + y + 'px)', offset:.36, easing:'ease-in-out'},
            {transform:'translate(' + (-x * .18).toFixed(2) + 'px,' + (-y * .18).toFixed(2) + 'px)', offset:.74, easing:'ease-out'},
            {transform:'translate(0px,0px)'},
          ];
      moves.push(spring.animate(frames, {duration:220}));
    }
    if (!moves.length) return;
    stageHost.dataset.relayFitting = '';
    const fit = {
      speed:() => moves.forEach(move => move.updatePlaybackRate(2.4)),
      cancel:() => {
        relayFit = null;
        stageHost.removeAttribute('data-relay-fitting');
        moves.forEach(move => move.cancel());
      },
    };
    relayFit = fit;
    Promise.allSettled(moves.map(move => move.finished)).then(() => {
      if (relayFit !== fit) return;
      fit.cancel();
      continueRelay();
    });
  }
  function seatLanding(arriving) {
    const spring = arriving?.querySelector('[data-relay-spring]');
    if (!spring || typeof spring.animate !== 'function') return;
    relaySeat?.cancel();
    const springFrames = window.AtelierMotion?.springs?.frames;
    const frames = springFrames
      ? springFrames(v => {
          const dy = 4.6 * (1 - v);
          const sx = 1.10 - 0.10 * v;
          const sy = 0.90 + 0.10 * v;
          return {transform:'translate(0px,' + dy.toFixed(2) + 'px) scale(' + sx.toFixed(4) + ',' + sy.toFixed(4) + ')'};
        }, {preset:'pop', steps:16})
      : [
          {transform:'translate(0px,4.6px) scale(1.10,0.90)', easing:'cubic-bezier(.22,.68,.4,1)'},
          {transform:'translate(0px,-1.2px) scale(.97,1.03)', offset:.56, easing:'ease-out'},
          {transform:'translate(0px,0px) scale(1,1)'},
        ];
    const anim = spring.animate(frames, {duration:240});
    relaySeat = anim;
    anim.finished.then(() => { if (relaySeat === anim) relaySeat = null; }, () => {});
  }
  function flyRelay(source, kind, valid) {
    if (relayFlight || relayFit || !canRelay() || typeof Element.prototype.animate !== 'function') return;
    const helper = window.AtelierAssetHandoff;
    const scroll = panel.querySelector('.export-review-scroll');
    const point = helper?.visiblePoint(source, {clip:[panel, scroll]});
    if (!point || !source.parentElement.contains(document.elementFromPoint(point.x, point.y))) return;
    if (!helper?.visiblePoint(stageHost, {clip:[panel]})) return;
    const createdLayer = !relayLayer;
    relayLayer ||= makeRelayLayer();
    const socket = relayLayer?.querySelector('[data-relay-socket="' + kind + '"]');
    const box = stageHost.getBoundingClientRect();
    const alreadyDocked = !!socket?.hasAttribute('data-docked');
    const targetNode = alreadyDocked ? (socket.querySelector('.export-relay-piece') || socket) : socket;
    const target = targetNode?.getBoundingClientRect();
    const bail = () => {
      if (createdLayer && relayLayer) { relayLayer.remove(); relayLayer = null; }
    };
    if (!target?.width) { bail(); return; }
    const x = target.left + target.width / 2, y = target.top + target.height / 2;
    const dist = Math.hypot(point.x - x, point.y - y);
    if (dist < 24) { bail(); return; }
    const flight = relaySvg();
    flight.dataset.exportRelayFlight = kind;
    const arriving = socket.cloneNode(true);
    arriving.removeAttribute('data-relay-socket');
    arriving.removeAttribute('data-docked');
    const arrivingSpring = arriving.querySelector('[data-relay-spring]');
    if (arrivingSpring) arrivingSpring.style.transform = '';
    flight.append(arriving);
    const endScale = alreadyDocked ? 0.72 : 1;
    const startScale = Math.min(.55, 17 / Math.max(target.width, target.height));
    const dx = x - point.x, dy = y - point.y;
    const ctrlX = point.x + dx * .52;
    const ctrlY = Math.min(point.y, y) - Math.min(82, Math.max(32, dist * .28));
    const tilt = Math.max(-10, Math.min(10, (dx >= 0 ? -1 : 1) * Math.min(9.5, dist / 40)));
    const sampleTs = [0, 0.14, 0.28, 0.42, 0.56, 0.70, 0.82, 0.92, 1];
    let prevTang = null;
    const keyframes = sampleTs.map(t => {
      const u = 1 - t;
      const bx = u * u * point.x + 2 * u * t * ctrlX + t * t * x;
      const by = u * u * point.y + 2 * u * t * ctrlY + t * t * y;
      const vx = 2 * u * (ctrlX - point.x) + 2 * t * (x - ctrlX);
      const vy = 2 * u * (ctrlY - point.y) + 2 * t * (y - ctrlY);
      let tangDeg = Math.atan2(vy, vx) * 180 / Math.PI;
      if (prevTang !== null) {
        while (tangDeg - prevTang > 180) tangDeg -= 360;
        while (tangDeg - prevTang < -180) tangDeg += 360;
      }
      prevTang = tangDeg;
      const env = Math.sin(Math.PI * t);
      const s = startScale + (endScale - startScale) * (1 - u * u);
      const stretch = 1 + 0.20 * env;
      const squash = 1 - 0.16 * env;
      const rot = tilt * u * u;
      const tx = (t >= 1 ? 0 : bx - x).toFixed(2);
      const ty = (t >= 1 ? 0 : by - y).toFixed(2);
      const transform = 'translate3d(' + tx + 'px,' + ty + 'px,0) rotate(' + tangDeg.toFixed(1) +
        'deg) scale(' + (s * stretch).toFixed(4) + ',' + (s * squash).toFixed(4) +
        ') rotate(' + (-tangDeg + rot).toFixed(1) + 'deg)';
      return t > 0 && t < 1 ? {transform, offset: t} : {transform};
    });
    const origin = keyframes[0].transform;
    Object.assign(flight.style, {left:box.left+'px', top:box.top+'px', width:box.width+'px', height:box.height+'px',
      transformOrigin:(x-box.left)+'px '+(y-box.top)+'px', transform:origin});
    stageHost.dataset.relaying = '';
    document.body.append(flight);
    let animation, frame, finished = false;
    const stillValid = () => (relayFinal ? relayFinal.valid() : valid()) && canRelay();
    const done = (landed = false) => {
      if (finished) return;
      finished = true;
      relayFlight = null;
      cancelAnimationFrame(frame);
      if (landed && stillValid()) {
        relayChoreo ||= createRelayChoreography();
        if (alreadyDocked) {
          relayChoreo.onFeed(kind);
        } else {
          socket.dataset.docked = '';
          relayChoreo.onDock(kind);
        }
        if (!relayFinal) {
          seatLanding(socket);
          makeRoom(socket);
        }
      }
      flight.remove();
      animation?.cancel();
      continueRelay();
    };
    relayFlight = {kind, node: flight, stop:() => done(), speed:() => animation?.updatePlaybackRate(2.4)};
    try {
      animation = flight.animate(keyframes, {duration: alreadyDocked ? 290 : 340, fill:'forwards', easing:'cubic-bezier(.20,.74,.22,1)'});
      animation.finished.then(() => done(true), () => done());
      const verify = () => {
        if (!stillValid()) return done();
        frame = requestAnimationFrame(verify);
      };
      frame = requestAnimationFrame(verify);
    } catch (_) { done(); }
  }
  function flushRelay() {
    if (relayFlight || relayFit || !relayPending) return;
    const {owner, jobId, item, sequence, marker} = relayPending;
    relayPending = null;
    if (!canRelay() || owner !== current || owner.relayActive !== sequence) return;
    const row = [...owner.slip.querySelectorAll('[data-relay-path]')].find(node =>
      node.dataset.relayPath === item.game_rel && node.dataset.relayKind === item.file_type);
    const view = panel.querySelector('.export-review-scroll');
    const point = window.AtelierAssetHandoff?.visiblePoint(row, {clip:[panel, view]});
    const visible = point && row.parentElement.contains(document.elementFromPoint(point.x, point.y));
    flyRelay(visible ? row : marker, item.file_type, () =>
      current === owner && owner.jobId === jobId && owner.snapshot.project === window.atelierProject() && busy);
  }
  function updateRelay(job) {
    if (current.format !== 'standard' || current.snapshot.batch || !current.slip ||
        !Number.isFinite(job.updated) || job.updated < (current.relayUpdated ?? -Infinity)) return;
    current.relayUpdated = job.updated;
    const event = job.state === 'running' ? job.export_asset : null;
    const stage = document.getElementById('export-job-stage');
    if (!stage) return;
    if (!event || !relayParts.has(event.kind) || !Number.isSafeInteger(event.sequence) || event.sequence < 1) {
      // Packing/publication has no asset identity. Let the last observed
      // departure finish rather than claiming a new item or tearing it down.
      relayPending = null;
      if (stage.textContent !== job.stage) stage.textContent = job.stage;
      return;
    }
    if (event.sequence <= (current.relaySeen ?? 0)) {
      // Detail-level progress keeps the same departure and disambiguating path.
      const label = stage.querySelector('.export-relay-label');
      if (event.sequence === current.relayActive && label?.title === event.game_rel) {
        const text = job.stage + (label.dataset.suffix || '');
        if (label.textContent !== text) label.textContent = text;
      }
      return;
    }
    current.relaySeen = event.sequence;
    const matches = current.snapshot.included.filter(item =>
      item.file_type === event.kind && item.game_rel === event.game_rel && !item.reason);
    const item = matches.length === 1 ? matches[0] : null;
    current.relayActive = item ? event.sequence : null;
    relayPending = null;
    if (!item) {
      stage.textContent = job.stage;
      return;
    }
    const marker = window.AtelierMotion?.microPiece?.(event.kind, 16);
    const label = el('span', job.stage, 'export-relay-label');
    label.title = item.game_rel;
    const sameName = current.snapshot.included.some(other => other !== item &&
      other.file_type === item.file_type && fileName(other.game_rel) === fileName(item.game_rel));
    if (sameName) {
      label.dataset.suffix = ' · ' + item.game_rel;
      label.textContent = job.stage + label.dataset.suffix;
    }

    stage.replaceChildren(...(marker ? [marker, label] : [label]));
    if (!canRelay() || job.updated < (current.relayAfter ?? -Infinity)) return;
    // Keep the accepted departure continuous. One pending slot holds only
    // the latest still-current start; misses are never replayed or queued.
    relayPending = {owner:current, jobId:job.id, item, sequence:event.sequence, marker};
    flushRelay();
  }
  const receiptButtons = [];
  const recent = new Map();
  const keyOf = job => JSON.stringify([job.project, job.id]);
  const working = new Set(['queued', 'running', 'cancelling']);
  let returnToActivity, context;
  let dependencyRequest;

  function el(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  }
  function phaseIcon(state) {
    const svg = document.createElementNS(svgNS, 'svg');
    svg.setAttribute('class', 'export-phase-icon');
    svg.setAttribute('viewBox', '0 0 12 12');
    svg.setAttribute('width', '12');
    svg.setAttribute('height', '12');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('focusable', 'false');
    if (state === 'running') {
      const dot = document.createElementNS(svgNS, 'circle');
      dot.setAttribute('cx', '6');
      dot.setAttribute('cy', '6');
      dot.setAttribute('r', '2.75');
      dot.setAttribute('fill', 'currentColor');
      svg.append(dot);
    } else {
      const path = document.createElementNS(svgNS, 'path');
      path.setAttribute('d', state === 'ended' ? 'M2.4 6.2 4.9 8.7 9.6 3.3'
        : state === 'failed' ? 'M3.1 3.1 8.9 8.9M8.9 3.1 3.1 8.9'
        : 'M2.8 6h6.4');
      path.setAttribute('fill', 'none');
      path.setAttribute('stroke', 'currentColor');
      path.setAttribute('stroke-width', '1.65');
      path.setAttribute('stroke-linecap', 'round');
      path.setAttribute('stroke-linejoin', 'round');
      svg.append(path);
    }
    return svg;
  }
  // This rail is a record, not a progress estimate: no step appears until the
  // worker reports it. The North Star stage and live asset text remain separate.
  function renderPhases(phases = [], terminal = false, animate = false) {
    phaseRail.hidden = !phases.length;
    const existing = new Map([...phaseRail.children].map(node => [node.dataset.phaseKey, node]));
    for (const phase of phases) {
      let stop = existing.get(phase.phase);
      existing.delete(phase.phase);
      const state = terminal && phase.state === 'running' ? 'last-seen' : phase.state;
      const outcome = state === 'last-seen' ? 'Last seen here' : phase.outcome;
      if (!stop) {
        stop = el('li', undefined, 'export-phase-stop');
        stop.dataset.phaseKey = phase.phase;
        const marker = el('span', undefined, 'export-phase-mark');
        marker.setAttribute('aria-hidden','true');
        stop.append(marker, el('span', phase.short, 'export-phase-name'), el('span', '', 'export-phase-outcome'));
        if (animate) {
          stop.setAttribute('data-seating', '');
          const clearSeat = event => {
            if (event.animationName === 'export-phase-seat') stop.removeAttribute('data-seating');
          };
          stop.addEventListener('animationend', clearSeat);
          stop.addEventListener('animationcancel', clearSeat);
        }
        phaseRail.append(stop);
      }
      const prevState = stop.dataset.phaseState;
      if (prevState === state) continue;
      stop.dataset.phaseState = state;
      if (state === 'running') stop.setAttribute('aria-current','step');
      else stop.removeAttribute('aria-current');
      if (animate && state === 'ended' && prevState === 'running') {
        stop.setAttribute('data-connector-seating', '');
        const clearConn = event => {
          if (event.animationName === 'export-phase-connector-draw') stop.removeAttribute('data-connector-seating');
        };
        stop.addEventListener('animationend', clearConn);
        stop.addEventListener('animationcancel', clearConn);
      } else if (state !== 'ended') {
        stop.removeAttribute('data-connector-seating');
      }
      stop.firstElementChild.replaceChildren(phaseIcon(state));
      stop.lastElementChild.textContent = outcome;
    }
    for (const stop of existing.values()) stop.remove();
  }
  function button(label, action, primary = false, purpose = 'utility') {
    const node = el('button', label, 'btn' + (primary ? ' primary' : ''));
    node.dataset.purpose = action === hide ? 'close' : primary ? 'commit' : purpose;
    node.type = 'button'; node.addEventListener('click', action);
    actions.append(node); return node;
  }
  function ensure() {
    if (overlay) return;
    overlay = el('div', undefined, 'overlay export-review-overlay');
    overlay.id = 'export-review-overlay';
    panel = el('section', undefined, 'modal export-review-modal');
    panel.setAttribute('role', 'dialog'); panel.setAttribute('aria-modal', 'false');
    panel.setAttribute('aria-labelledby', 'export-review-title'); panel.tabIndex = -1;
    banner = el('div', undefined, 'export-review-banner');
    banner.setAttribute('aria-hidden', 'true'); banner.hidden = true;
    const header = el('div', undefined, 'export-review-header');
    const clearWorklight = event => {
      if (event.animationName === 'export-worklight') panel.removeAttribute('data-worklight');
    };
    header.addEventListener('animationend', clearWorklight);
    header.addEventListener('animationcancel', clearWorklight);
    relayPolicy.addEventListener('change', clearRelay);
    if (typeof MutationObserver === 'function') {
      new MutationObserver(() => { if (!canRelay()) clearRelay(); }).observe(document.documentElement, {
        attributes: true, attributeFilter: ['data-palette', 'data-motion-mode'],
      });
    }
    document.addEventListener('visibilitychange', () => {
      if (busy && current) current.relayAfter = Date.now() / 1000;
      if (document.hidden) clearRelay();
    });
    window.addEventListener('resize', clearRelay);
    window.addEventListener('atelier:preferences', () => {
      if (!canRelay()) clearRelay();
      panel.removeAttribute('data-worklight');
      // A density/theme refresh is not a motion cut. Let the exact-row
      // acknowledgement keep playing unless Full has actually been disabled.
      if (window.AtelierMotionPolicy?.mode() !== 'full') {
        body.querySelector('.export-review-stitch[data-joining]')?.removeAttribute('data-joining');
      }
    });
    title = el('h2'); title.id = 'export-review-title';
    title.setAttribute('aria-live', 'polite');
    count = el('span', undefined, 'export-review-count'); count.hidden = true;
    header.append(title, count);
    context = el('div', undefined, 'export-review-context');
    const content = el('div', undefined, 'export-review-content');
    body = el('div', undefined, 'export-review-body');
    report = el('div', undefined, 'export-review-report'); report.hidden = true;
    actions = el('div', undefined, 'modal-row export-review-actions');
    actions.setAttribute('role', 'group');
    actions.setAttribute('aria-label', 'Export actions');
    stageHost = el('div', undefined, 'export-review-stage');
    const scroll = el('div', undefined, 'export-review-scroll');
    phaseRail = el('ol', undefined, 'export-phase-rail');
    phaseRail.setAttribute('role','list');
    phaseRail.setAttribute('aria-label','Recorded export stages');
    phaseRail.hidden = true;
    scroll.append(banner, phaseRail, body, report);
    content.append(stageHost, scroll);
    panel.append(header, context, content, actions); overlay.append(panel); document.body.append(overlay);
    addReceiptButton('install-btn', 'export-last-result', 'btn export-last-result');
    addReceiptButton('workspace-review', 'workspace-export-result', 'at-btn at-btn--quiet');
    overlay.addEventListener('keydown', event => {
      if (event.defaultPrevented) return;
      if (event.key === 'Escape') {
        if (CSS.supports('selector(select:open)') && panel.querySelector('select:open')) return;
        event.preventDefault(); event.stopPropagation(); hide(); return;
      }
      if (event.key !== 'Tab') return;
      const focusable = [...panel.querySelectorAll('button:not(:disabled), summary, a[href], input:not(:disabled), select:not(:disabled)')]
        .filter(node => node.getClientRects().length);
      const first = focusable[0], last = focusable[focusable.length - 1];
      if (!first) { event.preventDefault(); panel.focus(); }
      else if (event.shiftKey && document.activeElement === panel) {
        event.preventDefault(); last.focus();
      } else if (event.shiftKey && document.activeElement === first || !event.shiftKey && document.activeElement === last) {
        if (protectedFinal()) return;
        event.preventDefault();
        if (panel.getAttribute('aria-modal') === 'true') (event.shiftKey ? last : first).focus();
        else hide();
      }
    });
    // Ordinary review is a supporting pane. A deliberate click in the editor
    // returns to that exact tool; only an explicit close cuts the final click.
    document.addEventListener('pointerdown', event => {
      if (!overlay.classList.contains('active') || protectedFinal() || panel.contains(event.target) ||
          panel.getAttribute('aria-modal') === 'true' || event.target.closest('.overlay.active')) return;
      if (busy) hiddenByUser = true;
      returnToActivity = null;
      closeDialog(false);
    }, true);
  }
  // Export feedback elsewhere (toast, button) holds still while this dialog's stage carries the job.
  const announce = () => document.dispatchEvent(new Event('atelier:export-review'));
  function addReceiptButton(anchorId, id, className) {
    const anchor = document.getElementById(anchorId);
    if (!anchor) return;
    const receipt = el('button', '', className);
    receipt.id = id; receipt.type = 'button'; receipt.hidden = true;
    receipt.addEventListener('click', () => {
      returnToActivity = null;
      if (busy) {
        if (current.snapshot.project !== window.atelierProject()) return;
        const resume = current.resume;
        current.resume = null;
        show();
        resume?.();
      } else if (lastResult?.snapshot.project === window.atelierProject()) {
        if (current === lastResult && overlay.classList.contains('active')) { panel.focus(); return; }
        current = lastResult; renderResult(); show();
      }
    });
    if (id === 'workspace-export-result') {
      // Review moves into the editor as the next action. Its earlier receipt
      // belongs to the project and must stay available in the Mod tray.
      document.querySelector('.workspace-dock-head').append(receipt);
    } else anchor.insertAdjacentElement('afterend', receipt);
    receiptButtons.push(receipt);
  }
  function updateReceipt(label) {
    for (const receipt of receiptButtons) {
      receipt.hidden = !label;
      receipt.textContent = label;
    }
    announce();
  }
  function resultLabel(result) {
    if (!result) return '';
    if (result.install_token) return 'Review install warnings';
    return result.ok ? 'Previous export' : 'Review export issue';
  }
  function show() {
    const opening = !overlay.classList.contains('active');
    if (opening) {
      opener = document.activeElement;
      if (busy && current?.relayAfter) current.relayAfter = Date.now() / 1000;
    }
    hiddenByUser = false;
    overlay.classList.add('active'); panel.focus();
    if (opening) announce();
  }
  function hide() {
    if (busy) hiddenByUser = true;
    closeDialog();
    const restore = returnToActivity;
    returnToActivity = null;
    restore?.();
  }
  function closeDialog(restoreFocus = true) {
    if (!overlay.classList.contains('active')) return;
    dependencyRequest?.abort();
    window.AtelierConflictCompare?.close();
    settleNorthStar(); clearRelay();
    if (busy && current) current.relayAfter = Date.now() / 1000;
    overlay.classList.remove('active');
    panel.removeAttribute('data-worklight');
    announce();
    if (!restoreFocus) return;
    if (opener?.getClientRects().length && !opener.disabled) opener.focus();
    else (receiptButtons.find(receipt => receipt.getClientRects().length) ||
      document.getElementById('install-btn'))?.focus();
  }
  function updateBanner(snapshot) {
    const token = ++bannerToken;
    if (snapshot !== bannerOwner) {
      bannerOwner = snapshot;
      bannerSource = '';
      banner.hidden = true;
      banner.style.removeProperty('--export-banner');
    }
    const items = snapshot?.included || [];
    const heroes = new Set(), skins = new Set();
    for (const item of items) {
      const desc = window.AtelierCatalogueArt?.describe(item.game_rel || '');
      const sid = /^\d{7}$/.test(item.skin_id || '') ? item.skin_id : (desc?.skin_id || '');
      const cid = sid ? sid.slice(0, 4) : (/^\d{4}$/.test(item.char_id || '') ? item.char_id : (window.AtelierCatalogueArt?.heroId(item) || ''));
      if (/^\d{4}$/.test(cid)) heroes.add(cid);
      if (/^\d{7}$/.test(sid)) skins.add(sid);
    }
    if (!heroes.size) return;
    const hero = [...heroes][0];
    const singleHero = heroes.size === 1;
    const singleSkin = singleHero && skins.size === 1 ? [...skins][0] : '';
    const bannerUrl = window.AtelierCatalogueArt?.bannerUrl || (u => u);
    const sources = [
      singleSkin && bannerUrl('/api/catalogue/banner/' + singleSkin),
      bannerUrl('/api/catalogue/banner/' + hero),
      '/api/catalogue/hero/' + hero + '/story',
    ].filter(Boolean);
    const probe = new Image(); probe.decoding = 'async';
    const next = () => {
      if (token !== bannerToken) return;
      if (!sources.length) return;
      probe.src = sources.shift();
    };
    probe.onload = () => {
      if (token !== bannerToken) return;
      const loaded = probe.getAttribute('src');
      if (loaded) {
        bannerSource = loaded;
        banner.style.setProperty('--export-banner', `url("${loaded}")`);
        banner.hidden = false;
      }
    };
    probe.onerror = next;
    if (!bannerSource) next();
  }
  function updateContext(state = panel.dataset.state) {
    const {project, modName, included} = current.snapshot;
    const costume = [...new Set(included.map(item => item.skin_name).filter(Boolean))];
    const name = [project || 'Default project', costume.length === 1 && costume[0],
      state !== 'review' && modName].filter(Boolean).join(' / ');
    context.textContent = current.jobId ? name + ' / Job ' + current.jobId.slice(0,8) : name;
    context.title = current.jobId ? name + ' / Job ' + current.jobId : name;
  }
  function reviewedSelection() {
    if (current.format !== 'standard' || current.snapshot.batch) return;
    if (current.history && !current.slip) packingSlip(current.snapshot);
    if (!current.slip) return;
    const details = el('details', undefined, 'export-reviewed-selection');
    details.append(el('summary', 'Reviewed selection'), current.slip);
    body.append(details);
  }
  function reset(heading, state, {stageState = state, result = false, complete = false} = {}) {
    dependencyRequest?.abort();
    settleNorthStar();
    const hasRelayVisual = !!(relayLayer && (relayFlight || relayLayer.querySelector('[data-docked]')));
    const preserveRelay = complete && current?.fresh && canRelay() && hasRelayVisual;
    const motionMode = document.documentElement.dataset.palette === 'contrast' || relayPolicy.matches
      ? 'off' : (window.AtelierMotionPolicy?.mode() || document.documentElement.dataset.motionMode || 'full');
    const freshOutcome = !complete && /^(warning|error|info)$/.test(stageState) &&
      current?.fresh && !current?.history && overlay.classList.contains('active') &&
      !document.hidden && motionMode !== 'off' && glyph?.state === 'busy';
    const outcomeFromPose = freshOutcome && hasRelayVisual
      ? (relayChoreo || createRelayChoreography()).snapshotGlyphPose(snapshotActiveFlight())
      : null;
    if (preserveRelay) { relayPending = null; relayLayer.remove(); } // glyph remounts in the same box
    else clearRelay();
    restoreOverwrite();
    title.textContent = heading; body.replaceChildren(); actions.replaceChildren();
    renderPhases(current.phases, result);
    count.hidden = true; report.hidden = true; report.replaceChildren();
    panel.classList.toggle('export-review-result', result);
    const decision = !!(result && !current.history && current.result?.install_token);
    panel.setAttribute('aria-modal',String(decision));
    overlay.toggleAttribute('data-decision',decision);
    updateContext(state);
    panel.removeAttribute('aria-describedby');
    panel.querySelector('.export-review-scroll').scrollTop = 0;
    // The job phase is a live status inside this pane: an aria-busy ancestor
    // would defer those announcements until after the live status was removed.
    panel.dataset.state = state;
    panel.toggleAttribute('data-history', !!current?.history);
    panel.toggleAttribute('data-still', !!result && !current?.fresh);
    panel.dataset.jobId = current?.jobId || '';
    // Costume art belongs to review; it must not load in or compete on the click stage.
    if (state === 'review' && current.bannerState !== state) updateBanner(current.snapshot);
    current.bannerState = state;
    panel.removeAttribute('data-worklight');
    const mode = complete && current?.fresh && overlay.classList.contains('active') &&
      !document.hidden && !relayPolicy.matches
        ? window.AtelierMotionPolicy?.mode() : 'off';
    const freshWorking = mode === 'full' && glyph?.state === 'busy';
    showStage(stageState, result && !freshOutcome, outcomeFromPose);
    const eligible = freshWorking && window.AtelierNorthStar?.stageEligible(stageHost);
    if (!eligible) clearRelay();
    if (eligible && preserveRelay && relayLayer) {
      stageHost.append(relayLayer);
      const owner = current;
      const valid = () => current === owner && owner.snapshot.project === window.atelierProject();
      const play = () => {
        const contacts = relayLayer
          ? [...relayLayer.querySelectorAll('[data-docked]')].map(node => node.dataset.relaySocket)
          : [];
        const fromPose = contacts.length && relayChoreo ? relayChoreo.snapshotBrandPose() : null;
        clearRelay();
        if (valid() && canRelay()) {
          endNorthStar = contacts.length
            ? window.AtelierNorthStar?.playStage(stageHost, {contacts, stageSuccess: true, fromPose})
            : window.AtelierNorthStar?.playStage(stageHost, {stageSuccess: true});
        }
      };
      if (relayFlight || relayFit) {
        relayFinal = {valid, play};
        // Expose the receipt immediately. Finish the movement already on screen,
        // then continue through the original fitting and contact from that pose.
        relayFlight?.speed();
        relayFit?.speed();
      } else play();
    } else if (eligible) endNorthStar = window.AtelierNorthStar?.playStage(stageHost, {stageSuccess: true});
    if (mode === 'calm') panel.dataset.worklight = mode;
  }
  // The glyph is decorative; status text stays the accessible record of the build.
  function showStage(state, terminal = false, fromPose = null) {
    if (!/^(busy|success|warning|error|info)$/.test(state) || !window.AtelierMotion?.glyph) {
      glyph?.destroy(); glyph = null;
      panel.removeAttribute('data-stage');
      return;
    }
    panel.setAttribute('data-stage', '');
    // Full motion carries the working glyph into a fresh result (North Star for clean success,
    // smooth glyph morph/assembly for warning !, error X, and cancelled info). Reopened and
    // recorded receipts always mount settled.
    const still = state !== 'busy' && (terminal || !current?.fresh);
    try {
      if (glyph && glyphStill === still && (!still || glyph.state === state)) {
        if (!still) glyph.set(state, fromPose ? {fromPose} : undefined);
        return;
      }
      glyph?.destroy();
      glyph = window.AtelierMotion.glyph.mount(stageHost, {
        state, size: state === 'busy' ? 216 : 156, still,
        ...(!still && fromPose ? {fromPose} : {}),
      });
      glyphStill = still;
    } catch (_) {
      glyph = null; stageHost.replaceChildren(); panel.removeAttribute('data-stage');
    }
  }
  const exportLabel = copyToMods => copyToMods ? 'Export and install' : 'Export mod';
  const destinationSummary = snapshot => snapshot.copyToMods
    ? `Export folder and ${snapshot.modsPath}` : 'Export folder only · Installed mods stay unchanged';

  function destinationChoice(snapshot) {
    const field = el('div', undefined, 'export-review-destination');
    const select = el('select', undefined, 'setup-input');
    select.setAttribute('aria-label', 'Destination');
    const exportOnly = el('option', 'Export only'); exportOnly.value = 'export';
    const install = el('option', 'Export and install'); install.value = 'install';
    install.disabled = !snapshot.modsPath;
    select.append(exportOnly, install); select.value = snapshot.copyToMods ? 'install' : 'export';
    // The standard review already pins the full install path above the action.
    const pathInFooter = current.format === 'standard' && snapshot.included.length && !snapshot.missingLinks?.length;
    const path = el('small', snapshot.modsPath, 'export-review-path');
    path.hidden = !snapshot.copyToMods || pathInFooter;
    select.addEventListener('change', () => {
      const copyToMods = select.value === 'install';
      current.snapshot = Object.freeze({...current.snapshot, copyToMods});
      current.callbacks.rememberDestination?.(copyToMods);
      path.hidden = !copyToMods || pathInFooter;
      actions.querySelector('#export-review-confirm').textContent = exportLabel(copyToMods);
      const scope = actions.querySelector('.export-review-action-scope:not(#export-review-link-scope)');
      if (scope && snapshot.included.length) scope.textContent = destinationSummary(current.snapshot);
    });
    field.append(select, path);
    if (!snapshot.modsPath) {
      const settings = el('button', 'Set mods folder…', 'btn'); settings.type = 'button';
      settings.addEventListener('click', () => {
        const {snapshot, callbacks} = current;
        hide();
        callbacks.settings({
          field: 'setup-mods',
          onSave: () => {
            if (window.atelierProject() === snapshot.project) return callbacks.refresh();
          },
        });
      });
      field.append(settings);
    }
    return field;
  }

  function filenameChoice(snapshot) {
    const input = el('input', undefined, 'setup-input');
    input.type = 'text'; input.id = 'export-review-filename';
    input.value = snapshot.modName; input.spellcheck = false; input.autocomplete = 'off';
    const review = current;
    review.callbacks.editFilename(input, modName => {
      if (current === review) {
        review.snapshot = Object.freeze({...review.snapshot, modName});
        review.renameProfilePreview?.();
        updateContext();
      }
    });
    return input;
  }

  function reviewFields(snapshot, destination = snapshot.recordedDestination ||
                          (snapshot.copyToMods ? 'Export folder + ' + snapshot.modsPath : 'Export folder')) {
    return [
      ['Project', snapshot.project || 'Default project'], ['Mod filename', snapshot.modName],
      ['Destination', destination],
    ];
  }
  function metadata(snapshot, editable = false, parent = body) {
    const dl = el('dl', undefined, 'export-review-meta');
    const fields = reviewFields(snapshot, editable ? destinationChoice(snapshot) : undefined);
    if (editable) dl.classList.add('export-review-fields');
    for (const [label, value] of fields) {
      if (editable && label === 'Project') continue; // Pinned in the review header.
      const term = el('dt', label), detail = el('dd');
      if (editable && label === 'Mod filename' && current.callbacks.editFilename) {
        const field = filenameChoice(snapshot);
        const caption = el('label', label); caption.htmlFor = field.id;
        term.replaceChildren(caption); detail.append(field);
      } else detail.append(value);
      dl.append(term, detail);
    }
    parent.append(dl);
  }
  function renderTargetCostume(included) {
    const art = window.AtelierCatalogueArt;
    if (!art || !included?.length) return;
    const skinIds = new Set();
    for (const item of included) {
      const pathId = art.skinAssetId(item.game_rel);
      const metadataId = typeof item.skin_id === 'string' && /^\d{7}$/.test(item.skin_id)
        && (!item.char_id || item.skin_id.startsWith(item.char_id)) ? item.skin_id : null;
      if (pathId && metadataId && pathId !== metadataId) return;
      const id = pathId || metadataId;
      if (!id) return;
      skinIds.add(id);
      if (skinIds.size > 1) return;
    }
    const [id] = skinIds;
    const source = art.framedFullSkin(art.fullSkinPath(id));
    const target = el('figure', undefined, 'export-review-target-costume');
    target.hidden = true;
    const image = el('img'); image.alt = ''; image.decoding = 'async';
    const caption = el('figcaption');
    const title = included.find(item => item.skin_name)?.skin_name ||
      art.describe('Characters/' + id.slice(0,4) + '/' + id)?.skin?.name || id;
    caption.append(el('span', 'Target costume'), el('strong', title), el('span', 'Game original'));
    image.onload = () => { target.hidden = false; };
    image.onerror = () => target.remove();
    target.append(image, caption); body.append(target);
    image.src = source;
  }
  function list(heading, items, getContent, open = false, parent = body) {
    if (!items.length) return;
    const details = el(heading ? 'details' : 'div', undefined, 'export-review-list');
    if (heading) {
      details.open = open;
      details.append(el('summary', heading + ' · ' + items.length));
    }
    const ul = el('ul');
    items.forEach((item, index) => {
      const row = el('li'); row.append(getContent(item, index)); ul.append(row);
    });
    details.append(ul); parent.append(details);
  }
  const fileName = (path = '') => path.split(/[\\/]/).pop();
  function assetName(item) {
    if (item.display_name) return item.display_name;
    const name = item.name || fileName(item.game_rel) || 'Unnamed asset';
    if (item.file_type === 'material' && /^(?:MI|M|Mat)[_-]/i.test(name)) {
      const part = window.AtelierViewport?.label?.(name);
      if (part && part !== 'Material') return /\bmaterial$/i.test(part) ? part : part + ' material';
    }
    if (item.file_type === 'texture') {
      const part = /^T_(?:\d{4}_)?\d{7}_([a-z][a-z0-9_]+)$/i.exec(name)?.[1];
      if (part) return part.replace(/_D$/i, '').replace(/([a-z])([A-Z])/g, '$1 $2').replace(/_/g, ' ') + ' texture';
    }
    return name;
  }
  // Only the explicit Include action carries the originating review. A normal
  // refresh, a later receipt or a similarly named file must never earn a cue.
  function confirmedLinks(previous, snapshot) {
    if (!previous) return;
    const before = new Map(previous.excluded.map(item => [item.game_rel, item]));
    const after = new Map(snapshot.included.map(item => [item.game_rel, item]));
    const missing = new Set(snapshot.missingLinks.map(link => link.target));
    const confirmed = new Set();
    for (const {material, target, available} of previous.missingLinks) {
      if (!available || missing.has(target) || !after.get(material)?.export_links?.includes(target)) continue;
      const old = before.get(target), row = after.get(target);
      if (old?.file_type === 'texture' && !old.selected && row?.file_type === 'texture'
          && row.selected && row.token === old.token) confirmed.add(row);
    }
    return confirmed;
  }
  function assetRow(item, linked = false) {
    const row = document.createDocumentFragment();
    const heading = el('div', undefined, 'export-review-asset');
    const state = item.reason ? (item.selected ? 'Cannot export' : 'Not selected')
      : item.includedWithModel ? 'Included with model' : 'Included';
    const label = el('span', linked ? 'Texture included' : state, 'export-review-asset-state');
    if (!linked && !item.reason && !item.includedWithModel) label.classList.add('sr-only');
    if (linked) {
      const mark = el('span', undefined, 'export-review-stitch');
      mark.setAttribute('aria-hidden', 'true');
      label.prepend(mark);
    }
    if (!item.reason && relayParts.has(item.file_type)) {
      const marker = window.AtelierMotion?.microPiece?.(item.file_type, 16);
      if (marker) {
        marker.dataset.relayPath = item.game_rel;
        marker.dataset.relayKind = item.file_type;
        heading.append(marker);
      }
    }
    if (item.reason && item.selected) label.classList.add('export-review-asset-blocked');
    heading.append(el('strong', assetName(item)), label);
    row.append(heading);
    if (item.game_rel) row.append(el('code', item.game_rel, 'export-review-asset-path'));
    if (!item.reason && item.file_type === 'mesh') {
      for (const material of item.export_links || []) {
        const detail = el('span', 'Includes material ', 'export-review-asset-reason');
        detail.append(el('code', material, 'export-review-asset-path'));
        row.append(detail);
      }
    }
    if (item.reason && item.selected) row.append(el('span', item.reason, 'export-review-asset-reason'));
    return row;
  }
  function linkedTextureWarning(links) {
    const warning = el('section', undefined, 'export-review-warning');
    warning.id = 'export-review-links';
    warning.setAttribute('aria-labelledby', 'export-review-links-heading');
    const heading = el('strong', 'Linked textures needed');
    heading.id = 'export-review-links-heading';
    warning.append(heading);
    if (links.some(link => link.available)) {
      const find = el('button', 'Find the fix', 'btn');
      find.type = 'button';
      const review = current;
      find.addEventListener('click', () => {
        const target = actions.querySelector('#export-review-include-links');
        if (current !== review || review.snapshot.project !== window.atelierProject?.() || panel.dataset.state !== 'review' ||
            !target || target.disabled || target.hidden) return;
        target.focus();
        if (document.activeElement === target)
          window.AtelierAIMotion?.pulseClass(target, 'is-export-fix-target', 250);
      });
      warning.append(find);
    }
    for (const link of links) {
      const line = el('p');
      line.append(el('code', link.material), ' needs ', el('code', link.target),
        link.available ? ' (not selected).' : ' (missing from the Mod tray).');
      warning.append(line);
    }
    if (links.some(link => !link.available)) {
      warning.append(el('p', 'Open the same mod and add the missing textures to the Mod tray. You can also untick the affected material and any model that includes it.'));
    }
    body.prepend(warning);
  }
  function packingSlip(snapshot, linked) {
    const slip = el('section', undefined, 'export-review-packing-slip');
    const heading = el('h3', 'Package contents');
    heading.id = 'export-review-package-contents';
    slip.setAttribute('aria-labelledby', heading.id);
    slip.append(heading);
    if (current.history || !snapshot.included.length || snapshot.included.some(item => item.includedWithModel)) {
      slip.append(el('p', current.history ? 'Saved edits at the time of this review.' : snapshot.included.length
        ? 'Check the saved edits and any materials included with models.'
        : 'No saved edits can be exported with this selection.', 'export-review-summary'));
    }
    const solo = snapshot.included.length === 1 && !snapshot.excluded.length;
    list(solo ? '' : 'Included changes', snapshot.included, item => assetRow(item, linked?.has(item)), true, slip);
    const skipped = snapshot.excluded.some(item => item.selected);
    list('Excluded changes', snapshot.excluded, item => assetRow(item), skipped || !!current.history, slip);
    current.slip = slip;
    body.append(slip);
  }
  function excludedText(item) {
    return (item.name || 'Unnamed asset') + ' · ' + (item.file_type || 'unknown') +
      ' · ' + item.reason + (item.game_rel ? '\n' + item.game_rel : '');
  }
  // Project Galacta Skin Swapper: app.js passes `skinSwapper` only when the included edits hold a
  // character mesh. Hero and skin are read-only (they come from the mesh); the server checks every
  // rule again before and after building, so the checks here only explain and gate the button.
  function formatChoice(offer) {
    const field = el('fieldset', undefined, 'export-format');
    field.append(el('legend', 'Format'));
    const option = (value, label, hint, disabled) => {
      const row = el('label', undefined, 'export-format-option');
      const input = document.createElement('input');
      input.type = 'radio'; input.name = 'export-format'; input.value = value; input.disabled = !!disabled;
      input.checked = current.format === value;
      input.addEventListener('change', () => {
        current.retry = null;
        current.format = preferredFormat = value; renderReview();
        body.querySelector('input[name="export-format"]:checked')?.focus();
      });
      row.title = hint;
      input.setAttribute('aria-description', hint);
      row.append(input, label); field.append(row);
    };
    option('standard', 'Standard mod', 'Replaces the edited game assets.');
    const swapperHint = offer.status.available
      ? 'Choose your edited mesh in the in-game Skin Swapper with Project Galacta.'
      : 'Unavailable: ' + offer.status.reasons.join(' ');
    option('skin-swapper', 'Skin Swapper mod (Project Galacta)', swapperHint, !offer.status.available);
    if (!offer.status.available) field.append(el('small', swapperHint));
    body.append(field);
  }
  function renderSkinSwapper(offer, note) {
    const { snapshot, callbacks } = current;
    const state = current.swapper || (current.swapper = {
      skinName: offer.defaults.skinName || '', author: offer.defaults.author || '',
    });
    const options = () => ({ skin_name: state.skinName, author: state.author,
      meshes: offer.meshes.map(mesh => ({ game_rel: mesh.game_rel })) });
    const target = el('dl', undefined, 'export-review-meta');
    const folderPath = () => `/Game/Marvel/ProjectGalacta/Meshes/${offer.hero}/${offer.skin}/${current.snapshot.modName}/`;
    const folder = el('dd', folderPath());
    for (const [label, value] of [
      ['Hero', (offer.heroLabel ? offer.heroLabel + ' · ' : '') + offer.hero],
      ['Skin', (offer.skinLabel ? offer.skinLabel + ' · ' : '') + offer.skin],
    ]) target.append(el('dt', label), el('dd', value));
    target.append(el('dt', 'Galacta folder'), folder);
    body.querySelector('#export-review-filename')?.addEventListener('input', () => {
      folder.textContent = folderPath();
      schedule();
    });
    body.append(target, el('p', 'Hero, skin and form come from the edited mesh and cannot be changed. The mod filename is the folder name.', 'export-review-summary'));
    const field = (id, label, key) => {
      const wrap = el('label', undefined, 'skin-swapper-field'); wrap.htmlFor = id;
      const input = document.createElement('input');
      input.type = 'text'; input.id = id; input.className = 'setup-input'; input.maxLength = 64; input.value = state[key];
      input.addEventListener('input', () => { state[key] = input.value; schedule(); });
      wrap.append(el('span', label), input); body.append(wrap);
    };
    field('skin-swapper-name', 'Skin name in Galacta', 'skinName');
    field('skin-swapper-author', 'Author', 'author');
    const meshes = el('div', undefined, 'skin-swapper-meshes'), forms = new Map();
    for (const mesh of offer.meshes) {
      const name = mesh.name || mesh.game_rel.split('/').pop();
      const row = el('div', undefined, 'skin-swapper-mesh');
      const form = el('span', 'Reading form…', 'skin-swapper-form');
      form.setAttribute('aria-label', 'Hero form for ' + name);
      forms.set(mesh.game_rel, form);
      row.append(el('span', name), form); meshes.append(row);
    }
    body.append(meshes);
    const others = snapshot.included.filter(item => !offer.meshes.includes(item));
    list('Left out of this Skin Swapper mod', others, item =>
      (item.name || item.game_rel.split('/').pop()) + ' · ' + item.file_type + '\nOnly meshes and their configs go into a Skin Swapper mod.');
    const checks = el('ul', undefined, 'skin-swapper-problems'); checks.setAttribute('role', 'status'); checks.hidden = true;
    body.append(checks);
    if (note) {
      const alert = el('p', note, 'export-review-notice'); alert.setAttribute('role', 'alert'); body.append(alert);
    }
    button('Cancel', hide);
    button('Refresh review', callbacks.refresh).id = 'export-review-refresh';
    const build = button(exportLabel(snapshot.copyToMods), () => {
      const chosen = options(), reviewed = current.snapshot;
      current.retry = () => offer.build(chosen, reviewed); current.retry();
    }, true);
    build.id = 'export-review-confirm'; build.disabled = true;
    let timer = 0, request = 0;
    function schedule() {
      clearTimeout(timer);
      build.disabled = true;
      const id = ++request;
      timer = setTimeout(() => check(id), 250);
    }
    async function check(id) {
      let result;
      if (!checks.isConnected) return;
      try { result = await offer.plan(options(), current.snapshot.modName); } catch (error) { result = { error: error.message }; }
      if (id !== request || !checks.isConnected) return;
      const entries = Array.isArray(result?.entries) ? result.entries : [];
      for (const [gameRel, form] of forms) {
        const entry = entries.find(entry => entry?.game_rel === gameRel);
        form.textContent = Number.isInteger(entry?.sculpt)
          ? entry.sculpt === 0 ? 'Form 0 (default)' : 'Form ' + entry.sculpt
          : 'Form unavailable';
      }
      const problems = Array.isArray(result?.problems) ? [...result.problems] : [];
      if (result?.status?.available === false && Array.isArray(result.status.reasons)) problems.push(...result.status.reasons);
      const complete = result?.ok !== false && result?.status?.available === true && Array.isArray(result.problems)
        && offer.meshes.every(mesh => entries.some(entry => entry?.game_rel === mesh.game_rel && Number.isInteger(entry.sculpt)));
      if (!problems.length && !complete) problems.push(result?.error || 'Could not validate all meshes. Refresh the review to try again.');
      checks.replaceChildren(...problems.map(problem => el('li', problem)));
      checks.hidden = !problems.length;
      build.disabled = problems.length > 0;
    }
    check(++request);
  }
  function syncBatchExport(profileCount) {
    const {callbacks} = current;
    if (!callbacks.batchExport || panel.dataset.state !== 'review' || current.format !== 'standard') return;
    let batch = actions.querySelector('#export-review-batch');
    if (profileCount < 2) {
      if (batch === document.activeElement) actions.querySelector('#export-review-refresh')?.focus();
      batch?.remove();
      body.querySelector('#export-review-batch-note')?.remove();
      body.querySelector('#export-review-profiles')?.remove();
      body.querySelector('#export-review-profile-shared')?.remove();
      return;
    }
    const label = `Build all profiles (${profileCount})`;
    if (batch) {
      batch.textContent = label;
      return;
    }
    const note = el('p', 'Build all profiles exports each saved selection separately. No variants are installed.', 'export-review-summary');
    note.id = 'export-review-batch-note';
    body.append(note);
    batch = button(label, () => {
      const reviewed = Object.freeze({...current.snapshot, releaseKit: includeReleaseKit, copyToMods: false,
        batch: true, profileRevision:current.profileRevision});
      current.snapshot = reviewed;
      current.retry = () => callbacks.batchExport(reviewed); current.retry();
    });
    batch.id = 'export-review-batch';
    if (callbacks.compareProfiles) note.before(window.AtelierReviewTables.profiles(current, batch));
    actions.insertBefore(batch, actions.querySelector('#export-review-confirm'));
  }

  window.addEventListener('atelier:profile-count', event => {
    const {project, count} = event.detail;
    if (current?.snapshot.project === project && window.atelierProject() === project) syncBatchExport(count);
  });

  function donorReview(rows) {
    const section = el('section', undefined, 'review-table');
    section.id = 'export-review-hair';
    section.append(el('p', 'Hair edits also affect the donor costume and other swaps that use the same files.'));
    if (rows.some(row => row.kind === 'unknown')) {
      section.append(el('p', 'Some hair colours could not be checked. Inspect the listed materials in Model Studio before exporting.', 'export-review-notice'));
    }
    if (rows.some(row => row.kind !== 'unknown' && !row.selected)) {
      section.append(el('p', 'Unticked edits use the installed colours. To include them, tick the files in the Mod tray and refresh this review.', 'export-review-notice'));
    }
    const details = el('details');
    details.append(el('summary', 'Hair materials and textures'));
    for (const row of rows) {
      const label = row.kind === 'unknown' ? 'Could not check' :
        row.bundled ? 'Included with material' : row.selected ? 'Selected' : 'Not selected';
      const line = el('p', label);
      const chain = [row.owner, row.donor];
      if (row.path !== row.donor) chain.push(row.path);
      line.append(el('small', chain.join(' → ')));
      details.append(line);
    }
    section.append(details);
    return section;
  }

  async function reviewDependencies(review, build) {
    const {snapshot, callbacks} = review;
    if (!callbacks.dependencies || !snapshot.included.length || snapshot.missingLinks?.length) return;
    // Compare the actual checkboxes. A bundled material is a dependency of
    // the model, even when the packing slip shows it beside selected edits.
    const items = snapshot.included.filter(item => !item.includedWithModel).map(item => item.game_rel);
    const request = dependencyRequest = new AbortController();
    const status = el('div', 'Checking selected files and linked assets…', 'export-review-summary');
    status.id = 'export-review-dependencies';
    status.setAttribute('role', 'status');
    body.append(status);
    build.disabled = true;
    let result;
    try { result = await callbacks.dependencies(items, request.signal); }
    catch { /* Keep Export unavailable until this exact selection has been checked. */ }
    if (request.signal.aborted || request !== dependencyRequest || current !== review ||
        !status.isConnected || !overlay.classList.contains('active')) return;
    dependencyRequest = null;
    const valid = callbacks.reviewCurrent(review.snapshot);
    const paths = new Set(items);
    const exact = result?.ok === true && Array.isArray(result.selected) &&
      result.selected.length === paths.size && result.selected.every(path => paths.delete(path));
    const hair = result?.hair_edits ?? [];
    const validHair = Array.isArray(hair) && hair.every(row => items.includes(row?.owner) &&
      [row.path, row.donor].every(path => typeof path === 'string' && path.length) &&
      ['material', 'texture', 'unknown'].includes(row.kind) && typeof row.selected === 'boolean' &&
      (row.bundled === undefined || (row.bundled === true && row.selected)));
    if (!valid || !exact || !validHair || result.action !== 'allow' || result.outcome !== 'complete' ||
        !Array.isArray(result.issues) || result.issues.length || !Array.isArray(result.dependencies) ||
        !/^[0-9a-f]{64}$/.test(result.dependency_check)) {
      status.className = 'export-review-notice';
      body.prepend(status);
      status.dataset.outcome = 'blocked';
      status.textContent = valid ? 'Check the selected files, then choose Refresh review.'
        : 'The project or selection changed. Choose Refresh review.';
      if (!valid) return;
      if (result?.error) status.append(el('p', result.error));
      if (exact && Array.isArray(result.issues)) for (const issue of result.issues) {
        const line = el('p', [issue.reason, issue.recovery].filter(Boolean).join(' '));
        line.append(el('small', [issue.owner, issue.path].filter(Boolean).join(' → ')));
        status.append(line);
      }
      return;
    }
    review.snapshot = Object.freeze({...review.snapshot, dependency_check: result.dependency_check});
    status.dataset.outcome = 'complete';
    status.replaceChildren();
    if (hair.length) {
      status.append(donorReview(hair));
      body.querySelector('#export-review-options').before(status);
    }
    if (result.dependencies.length) {
      const details = el('details', undefined, 'review-table');
      details.append(el('summary', 'Linked assets checked · ' + result.dependencies.length));
      for (const edge of result.dependencies) {
        const state = edge.kind === 'stock' ? 'Installed' : edge.selected ? 'Selected' :
          edge.kind === 'custom' ? 'Custom texture' : 'Included with model';
        const line = el('p', state);
        line.append(el('small', edge.owner + ' → ' + edge.target));
        details.append(line);
      }
      status.append(details);
    } else if (!hair.length) status.hidden = true;
    build.disabled = false;
  }

  // Companion decides which costumes and forms it can convert. Only offer
  // the handoff for the game's hero head textures, never a whole UI folder.
  const heroIcon = /^UI\/Textures\/HeroPortrait\/(?:SquareHeroHead\/(?:Proficiency\/)?img_squarehead|TransverseHeroHead\/(?:Proficiency\/)?img_commontransverse)_\d{8}_avatar$/i;
  function heroIconsOnly(items) {
    return items.length > 0 && items.every(item =>
      item.file_type === 'texture' && heroIcon.test(item.game_rel));
  }

  function exportOptions(snapshot, callbacks) {
    const options = el('details');
    options.id = 'export-review-options';
    const summary = el('summary', 'Export options');
    const hint = el('span');
    const coverage = callbacks.coverage && [...snapshot.included, ...snapshot.excluded].some(
      row => ['texture','material'].includes(row.file_type));
    const kitRow = el('label', undefined, 'export-kit-option');
    const kitCheck = document.createElement('input');
    kitCheck.type = 'checkbox'; kitCheck.id = 'export-review-kit'; kitCheck.checked = includeReleaseKit;
    const updateHint = () => {
      const kit = includeReleaseKit ? 'Release kit on' : 'Release kit';
      hint.textContent = kit + (coverage ? ', coverage and help' : ' and help');
    };
    updateHint();
    kitCheck.addEventListener('change', () => { includeReleaseKit = kitCheck.checked; updateHint(); });
    kitRow.append(kitCheck, el('span', 'Write release kit (ZIP archive + README.md in the export folder)'));
    summary.append(hint);
    options.append(summary, kitRow);
    if (coverage) options.append(window.AtelierReviewTables.coverage(current, hide));
    const flowDiagram = window.AtelierVisualAssets?.createDiagramDisclosure?.('export-flow', 'How Atelier builds and installs a mod');
    if (flowDiagram) options.append(flowDiagram);
    body.append(options);
  }

  function renderReview(note, linked) {
    const { snapshot, callbacks } = current; busy = false;
    const offer = callbacks.skinSwapper, swapper = !!offer && current.format === 'skin-swapper';
    reset(swapper ? 'Review Skin Swapper mod' : 'Review mod', 'review'); metadata(snapshot, true);
    renderTargetCostume(swapper ? offer.meshes : snapshot.included);
    if (offer) formatChoice(offer);
    if (swapper) { renderSkinSwapper(offer, note); return; }
    if (!snapshot.batch && heroIconsOnly(snapshot.included)) {
      body.append(el('p', 'For costume-specific icons in Galacta Hero UI, choose Export only. Convert the mod in Companion before installing it.'));
    }
    if (snapshot.missingLinks?.length) linkedTextureWarning(snapshot.missingLinks);
    const shared = window.AtelierReviewTables.textureNotice(snapshot.included);
    if (shared) body.append(shared);
    if (note) {
      const alert = el('p', note, 'export-review-notice'); alert.setAttribute('role', 'alert'); body.prepend(alert);
    }
    const skipped = snapshot.excluded.filter(item => item.selected);
    if (skipped.length) {
      const message = skipped.length === 1 ? 'Cannot export ' + assetName(skipped[0]) + ' · ' + skipped[0].reason
        : skipped.length + ' selected edits cannot be exported. See Excluded changes for details.';
      body.append(el('p', message, 'export-review-notice'));
    }
    exportOptions(snapshot, callbacks);
    const types = new Set(snapshot.included.map(item => item.file_type));
    const n = snapshot.included.length;
    const singular = {mesh:'mesh', texture:'texture', material:'material', curve:'curve',
      audio:'audio edit', vfx:'effect', widget:'widget', world:'world edit', text:'text edit'};
    count.textContent = n === 1 && !snapshot.excluded.length
      ? '1 ' + (singular[snapshot.included[0].file_type] || 'edit')
      : n + ' of ' + (n + snapshot.excluded.length) + ' included';
    count.hidden = false;
    if (types.size > 1 && window.AtelierMotion?.compositionStrip) {
      const comp = el('div', undefined, 'export-review-comp');
      comp.setAttribute('role', 'group');
      window.AtelierMotion.compositionStrip(comp, snapshot.included);
      body.append(comp);
    }
    packingSlip(snapshot, linked);
    const links = snapshot.missingLinks || [];
    const available = new Set(links.filter(link => link.available).map(link => link.target)).size;
    if (!links.length || available) button('Cancel', hide);
    button('Refresh review', callbacks.refresh).id = 'export-review-refresh';
    const build = button(exportLabel(snapshot.copyToMods), () => {
      const reviewed = Object.freeze({...current.snapshot, releaseKit: includeReleaseKit});
      current.snapshot = reviewed;
      current.retry = () => callbacks.confirm(reviewed); current.retry();
    }, !links.length && !!snapshot.included.length);
    build.id = 'export-review-confirm';
    if (shared) build.setAttribute('aria-describedby', shared.id);
    build.disabled = !snapshot.included.length || !!links.length;
    build.hidden = !!links.length;
    const scope = el('p', n ? destinationSummary(snapshot) : 'Include an edit to export this mod.', 'export-review-action-scope');
    if (links.length) {
      // Keep the next usable action in the same footer slot, even with a long package list.
      scope.id = 'export-review-link-scope';
      const absent = new Set(links.filter(link => !link.available).map(link => link.target)).size;
      scope.textContent = absent
        ? (available ? available + ' to select · ' : '') + absent + ' missing from the Mod tray.'
        : available + ' linked texture' + (available === 1 ? '' : 's') + ' needed for export.';
      const next = available
        ? button('Include linked textures', () => callbacks.includeLinkedTextures(current.snapshot), true)
        : button('Back to Mod tray', hide, true);
      if (available) next.id = 'export-review-include-links';
      next.setAttribute('aria-describedby', scope.id);
    }
    actions.prepend(scope);
    syncBatchExport(window.AtelierTrayFilters?.profileCount(snapshot.project) ?? snapshot.profileCount ?? 0);
    void reviewDependencies(current, build);
  }

  function resultMessage(text) {
    const message = el('p', text, 'export-review-summary');
    message.setAttribute('role', 'status');
    return message;
  }
  function recoveryMessage(text) {
    const reason = resultMessage(text);
    if (text) reason.id = 'export-review-recovery';
    return reason;
  }
  function warningMessage(snapshot, skipped, copyError, kitFailed) {
    const note = el('div', undefined, 'export-review-warning');
    let heading, message, nextStep, texture;
    if (kitFailed) {
      heading = 'Could not save the release kit';
      message = copyError;
      nextStep = (snapshot.copyToMods ? 'The mod was not installed. ' : '') +
        'Check the filename and export folder before trying again.';
    } else if (copyError) {
      heading = 'The mod was exported but not installed.';
      message = copyError;
      nextStep = 'Check the mods folder in Settings, then retry the export and install.';
    } else if (skipped.length) {
      const first = String(skipped[0]);
      const unreadable = /^(.+?): (could not read (?:the )?replacement texture|PNG missing and decode failed)\b/i.exec(first);
      const matching = unreadable && snapshot.included.filter(item =>
        fileName(item.game_rel) === unreadable[1] && item.file_type === 'texture');
      if (skipped.length === 1 && !snapshot.skipped && matching?.length === 1) {
        texture = matching[0];
        heading = '1 texture skipped';
        message = assetName(matching[0]) + ' could not be read.';
        nextStep = /^PNG missing/i.test(unreadable[2]) ? 'Re-import this texture and export again.' :
          'Check the replacement image and export again.';
      } else {
        heading = skipped.length === 1 ? '1 build warning' : skipped.length + ' build warnings';
        message = first;
        nextStep = 'Review the build report before testing this mod.';
      }
    } else {
      const selected = snapshot.excluded.find(item => item.selected);
      heading = snapshot.skipped === 1 ? '1 selected edit excluded' : snapshot.skipped + ' selected edits excluded';
      message = selected ? assetName(selected) + ' · ' + selected.reason : '';
      nextStep = 'Review the build report before testing this mod.';
    }
    note.append(el('strong', heading), recoveryMessage(message), el('p', nextStep));
    const resolve = current.callbacks.locateTexture;
    if (texture?.game_rel && resolve?.(texture)) {
      const jump = el('button', 'Go to texture', 'btn primary export-warning-jump'); jump.type = 'button';
      jump.setAttribute('aria-describedby', 'export-review-recovery');
      jump.addEventListener('click', () => {
        const open = resolve(texture);
        if (!open) {
          jump.disabled = true;
          jump.classList.remove('primary');
          actions.querySelector('#export-review-refresh')?.classList.add('primary');
          note.append(resultMessage('This texture is no longer in this project. Use the build report for its path.'));
          return;
        }
        closeDialog();
        open();
      });
      note.append(jump);
    }
    return note;
  }
  function copyWithSelection(text) {
    const field = el('textarea', undefined, 'export-review-copy-field');
    const previous = document.activeElement;
    field.value = text; field.readOnly = true; field.tabIndex = -1;
    panel.append(field); field.select();
    try { return document.execCommand('copy'); }
    catch (_) { return false; }
    finally { field.remove(); previous?.focus({preventScroll: true}); }
  }
  function buildReport(snapshot, result, paths, installSections) {
    const applied = result.applied || [], skipped = result.skipped || [];
    const sections = [
      ['Skin Swapper checks that failed', result.problems || []],
      ['Applied operations', applied],
      ['Game Patch Radar', result.radar_warning ? [result.radar_warning] : []],
      ['Game compatibility check', window.AtelierJobs?.compatibilityLines(result) || []],
      ['Skipped or warnings', skipped],
      ['Excluded before export', snapshot.excluded.map(excludedText)],
      ...installSections,
    ];
    const totals = [applied.length && applied.length + ' applied', skipped.length && skipped.length + ' skipped',
      snapshot.excluded.length && snapshot.excluded.length + ' excluded'].filter(Boolean);
    const build = el('details', undefined, 'export-review-list');
    const summary = el('summary', 'Build report');
    if (totals.length) summary.append(el('span', ' · ' + totals.join(', '), 'export-review-report-count'));
    const details = el('div', undefined, 'export-review-report-details');
    metadata(snapshot, false, details);
    if (current.jobId) details.append(el('p', 'Job ' + current.jobId, 'export-review-path'));
    if (result.error) details.append(el('p', result.error, 'export-review-path'));
    for (const [heading, items] of sections) list(heading, items, String, true, details);
    build.append(summary, details);

    const receipt = ['Atelier export diagnostics', title.textContent,
      ...[...reviewFields(snapshot), ...paths].map(([label, value]) => label + ': ' + value)];
    if (result.error) receipt.push('', String(result.error));
    for (const [heading, items] of sections) {
      if (items.length) receipt.push('', heading, ...items.map(item => '• ' + item));
    }
    const text = receipt.join('\n');
    const copied = el('p', '', 'export-review-copy-status'); copied.setAttribute('role', 'status');
    const copy = el('button', 'Copy diagnostics', 'btn export-review-copy');
    copy.type = 'button';
    copy.addEventListener('click', async () => {
      let ok = true;
      try { await navigator.clipboard.writeText(text); }
      catch (_) {
        if (!copy.isConnected || !overlay.classList.contains('active')) return;
        ok = copyWithSelection(text);
      }
      if (!copy.isConnected) return;
      copied.textContent = ok ? 'Diagnostics copied.' : 'Could not copy diagnostics. Select the text in the build report to copy it.';
      if (!ok) build.open = true;
    });
    report.append(build, copy, copied);
    report.hidden = false;
  }
  function copyablePath(label, path, copyLabel) {
    const row = document.createDocumentFragment();
    const controls = el('div', undefined, 'skin-swapper-mesh');
    const copy = el('button', 'Copy path', 'btn');
    copy.type = 'button';
    copy.setAttribute('aria-label', copyLabel);
    const status = el('span');
    status.setAttribute('role', 'status');
    copy.addEventListener('click', async () => {
      try { await navigator.clipboard.writeText(path); }
      catch {
        if (!copy.isConnected || !overlay.classList.contains('active')) return;
        if (!copyWithSelection(path)) {
          status.textContent = 'Select the path below to copy it.';
          return;
        }
      }
      status.textContent = 'Copied.';
    });
    controls.append(el('strong', label), status, copy);
    row.append(controls, el('code', path, 'export-review-path'));
    return row;
  }

  // Activity keeps the actual build selection without retaining live callbacks,
  // form data or any authority to retry an earlier installation.
  function receiptSelection({snapshot, callbacks, format, result}) {
    const swapper = (result.galacta_folder || format === 'skin-swapper') && callbacks.skinSwapper;
    if (!swapper) return snapshot;
    const included = swapper.meshes;
    const leftOut = snapshot.included.filter(item => !included.includes(item));
    return {...snapshot, included, excluded:[...snapshot.excluded,
      ...leftOut.map(item => ({...item, reason:'Outside the Skin Swapper mesh export'}))]};
  }

  function renderResult() {
    const { result, callbacks } = current;
    const snapshot = receiptSelection(current);
    const { included } = snapshot;
    const built = result.ok || result.built;
    const pending = !!result.install_token && !current.history;
    const installWarning = result.install_warning;
    const skipped = result.skipped || [];
    const buildWarnings = snapshot.skipped || skipped.length;
    const compatibilityWarning = window.AtelierJobs?.compatibilityWarning(result);
    const warning = built && (!result.ok || result.kit_failed || result.radar_warning || buildWarnings || pending || current.awaitedDecision || compatibilityWarning ||
      Object.values(installWarning || {}).some(items => items.length));
    const suffix = warning && result.ok ? ' with warnings' : '';
    const builtHeading = result.batch
      ? `${result.built_count || 0} of ${result.total_count || 0} variants exported` + suffix
      : result.kit_failed ? 'Mod exported, release kit failed'
      : result.installed_dir ? 'Mod installed' + suffix : result.ok ? 'Mod exported' + suffix : 'Export built; copy failed';
    reset(current.awaitedDecision ? 'Install decision requested' : pending ? 'Review install warnings' : built ? builtHeading : result.cancelled ? 'Export cancelled' : 'Export failed',
      built ? warning ? 'warning' : 'success' : 'error', {result: true, stageState: result.cancelled && !built ? 'info' : undefined, complete: Boolean(built && !warning && !result.cancelled && !result.kit_failed)});
    if (current.history) {
      count.textContent = 'Recorded result';
      count.hidden = false;
    }
    if (result.radar_warning) body.append(el('p', result.radar_warning, 'export-review-notice'));
    if (result.compatibility) {
      body.append(el('p', result.compatibility.message, compatibilityWarning ? 'export-review-notice' : 'muted'));
    } else if (compatibilityWarning) {
      body.append(el('p', 'Some variants have game compatibility findings. Review the build report.', 'export-review-notice'));
    }
    if (current.awaitedDecision) {
      body.append(resultMessage('This build paused for an install decision. The build record does not confirm a later installation.'));
    } else if (pending) {
      body.append(resultMessage('The mod was exported. Installation is waiting for your decision.'));
      if (result.error) body.append(el('p', result.error, 'export-review-notice'));
    } else if (built && (!result.ok || buildWarnings)) {
      const copyError = !result.ok ? result.error || (result.kit_failed
        ? 'Check that the export folder is writable.' : 'The mod could not be copied to your mods folder.') : '';
      body.append(warningMessage(snapshot, skipped, copyError, result.kit_failed));
    } else if (!built) {
      if (result.cancelled) {
        body.append(resultMessage('Your project edits are preserved.'));
        if (result.error && !/^Export cancelled\.?$/i.test(result.error)) body.append(el('p', result.error));
      } else {
        body.append(recoveryMessage(result.error || (result.need_mods_folder ? 'Set the mods folder in Settings before installing.' :
          'The build could not finish.')));
        body.append(el('p', 'Your project edits are preserved. Fix the problem, then retry. Atelier checks for existing files first.'));
      }
    } else if (result.kept_export) {
      body.append(resultMessage(result.compatibility?.block_install
        ? 'The files are saved in the export folder. Installation was withheld because of the game checker finding.'
        : 'The files are saved in the export folder. Nothing was installed.'));
    } else if (!result.batch && !result.galacta_folder) {
      body.append(resultMessage(result.installed_dir ? 'The mod was exported and installed.' : 'The mod is saved in the export folder.'));
    }
    if (built && included.length && window.AtelierMotion?.compositionStrip) {
      const comp = el('div', undefined, 'export-review-comp');
      comp.setAttribute('role', 'group');
      window.AtelierMotion.compositionStrip(comp, included);
      body.append(comp);
    }
    const paths = [
      ['Exported file', result.pak_path],
      ['Installed to', result.installed_dir],
      ['Release kit', result.release_kit?.kit_dir],
    ].filter(([, path]) => path);
    const heroUI = !current.history && result.ok && !warning && !result.batch && !result.galacta_folder && !result.installed_dir &&
      heroIconsOnly(included) && Array.isArray(result.applied_paths) && result.applied_paths.length === included.length &&
      included.every(item => result.applied_paths.includes(item.game_rel));
    for (const [label, path] of paths) {
      const output = el('div', undefined, 'export-review-output');
      if (heroUI && path === result.pak_path) {
        output.append(copyablePath(label, path, 'Copy hero icon mod path'),
          el('p', 'Open Convert in Galacta Companion 1.8 and select this mod. Check the costume and form, then manage the pack under Heroes → Hero UI.'));
      } else {
        output.append(el('p', label), el('code', path, 'export-review-path'));
      }
      body.append(output);
    }
    if (result.batch && Array.isArray(result.variants) && result.variants.length) {
      list('Built profile variants', result.variants, v =>
        `${v.profile} · ${v.mod_stem} (${(v.items || []).length} edits) — ${v.ok ? (v.zip_path || v.pak_path || 'exported') : (v.error || v.skipped_reason || 'skipped')}`, true);
    }
    if (result.galacta_folder) {
      const swapper = callbacks.skinSwapper;
      paths.push(['Galacta folder', result.galacta_folder]);
      body.append(el('p', 'Galacta folder: ' + result.galacta_folder, 'export-review-path'));
      if (!pending && !result.compatibility?.block_install) {
        const install = result.installed_dir ? '' : 'Copy the exported .pak, .utoc and .ucas files into your mods folder. ';
        const costume = swapper?.skinLabel || (swapper?.skin ? 'costume ' + swapper.skin : 'the target costume');
        body.append(el('p', install + 'Scan mods in the Galacta Companion App, then choose Write to game in Manifest. ' +
          'Equip ' + costume + ' and select your mod in the Skin Swapper.'));
      }
      list('Mesh paths for Skin VFX', result.galacta_meshes || [], mesh =>
        copyablePath('Form ' + mesh.form, mesh.path, 'Copy mesh path for form ' + mesh.form));
    }
    if (installWarning?.conflicts?.length) {
      body.append(el('p', 'Other enabled mods contain the same packages. The game may load a different version of these packages.'));
    }
    if (installWarning?.unreadable?.length) {
      body.append(el('p', 'The conflict scan is incomplete.', 'export-review-notice'));
    }
    const installSections = [
      ...(installWarning?.conflicts || []).map(conflict => [conflict.mod, conflict.paths]),
      ['Unreadable containers', (installWarning?.unreadable || []).map(item =>
        (item.source === 'export' ? 'Built export · ' : '') + item.file + '\n' + item.reason)],
      ['Matching filenames in your mods folder', installWarning?.replacements || []],
    ];
    installSections.forEach(([heading, items], conflict) => {
      const compare = pending && conflict < (installWarning?.conflicts?.length || 0);
      list(heading, items, compare ? (path, path_index) => {
        if (!/\.uasset$/i.test(path) || /^(?:MI|M|SK|SM|A|BP|NS|PS)_/i.test(fileName(path))) return path;
        const row = el('div', undefined, 'export-review-asset');
        const action = el('button', 'Compare texture', 'btn');
        action.type = 'button';
        action.setAttribute('aria-label', 'Compare texture · ' + fileName(path));
        action.onclick = () => window.AtelierConflictCompare.open(snapshot.project, heading, path,
          {token:result.install_token, conflict, path_index});
        row.append(el('span', path), action);
        return row;
      } : String, true);
    });
    list('Skin Swapper checks that failed', result.problems || [], String, true);
    const reportSnapshot = {...snapshot, copyToMods: snapshot.copyToMods && !result.kept_export};
    buildReport(reportSnapshot, result, paths, installSections);
    reviewedSelection();
    current.fresh = false;
    if (current.history) {
      // Never reuse a live retry, an install token, or an unrelated latest export.
      button('Back to Activity', hide);
      if (built && result.pak_path) button('Show exported files', callbacks.reveal);
      button('Review current selection', callbacks.refresh, true);
      return;
    }
    if (pending) {
      button('Show exported files', callbacks.reveal).id = 'export-review-reveal';
      button('Install anyway', () => decideInstall(true), false, 'risk');
      button('Keep export only', () => decideInstall(false), true);
      return;
    }
    button('Close', hide);
    const reveal = built && button('Show exported files', callbacks.reveal);
    if (reveal) reveal.id = 'export-review-reveal';
    if (built && window.AtelierMotion?.composeSpecSheet) {
      const specBtn = button('Save spec sheet', () => {
        const swatches = [...(window.AtelierProjectPalette?.colours?.() || [])];
        for (const item of included) {
          for (const c of item.ui_preview?.colors || []) {
            if (!Array.isArray(c) || c.length < 3) continue;
            const peak = Math.max(1, c[0], c[1], c[2]);
            swatches.push('#' + c.slice(0, 3).map(v => Math.max(0, Math.min(255, Math.round((v / peak) * 255))).toString(16).padStart(2, '0')).join(''));
          }
        }
        const counts = window.AtelierMotion.countPieces(included);
        const canvas = window.AtelierMotion.composeSpecSheet({
          title: snapshot.modName || snapshot.project || 'Atelier Mod',
          subtitle: `${snapshot.project || 'Default project'} · ${included.length} ${included.length === 1 ? 'edit' : 'edits'}`,
          swatches,
          counts,
        });
        canvas.toBlob(blob => {
          if (!blob) return;
          const url = URL.createObjectURL(blob), anchor = document.createElement('a');
          anchor.href = url;
          anchor.download = (snapshot.modName || 'atelier-mod').replace(/[<>:"/\\|?*\x00-\x1f]/g, '_').slice(0, 80) + '-spec-sheet.png';
          anchor.click();
          setTimeout(() => URL.revokeObjectURL(url), 15000);
        }, 'image/png');
      });
      specBtn.id = 'export-review-spec-sheet';
    }
    const checkFolder = result.need_mods_folder || (built && !result.ok && !result.kit_failed && !result.batch);
    const settings = (!result.ok || checkFolder) && button(checkFolder ? 'Check mods folder' : 'Settings', () => {
      hide();
      callbacks.settings(checkFolder ? {field: 'setup-mods', onSave: () => {
        if (snapshot.project === window.atelierProject()) return callbacks.refresh();
      }} : {});
    });
    const refresh = button('Review current selection', callbacks.refresh);
    refresh.id = 'export-review-refresh';
    const retry = !result.ok && button('Retry export', current.retry || (() => callbacks.confirm(snapshot)), false, 'retry');
    if (retry) retry.id = 'export-review-retry';
    // Prioritise recovery, not a blind rebuild. The safe action is also last in tab order.
    const next = checkFolder ? settings : result.cancelled ? refresh : retry || (buildWarnings ? refresh : reveal);
    if (next && !body.querySelector('.export-warning-jump')) {
      next.classList.add('primary');
      next.dataset.purpose = 'commit';
      if (body.querySelector('#export-review-recovery')) next.setAttribute('aria-describedby','export-review-recovery');
      actions.append(next);
    }
  }
  async function decideInstall(install) {
    if (busy || !current.result?.install_token) return;
    const {snapshot, result, callbacks} = current;
    busy = true;
    reset(install ? 'Checking install warnings…' : 'Keeping export…', 'busy');
    updateReceipt('View install progress');
    metadata(snapshot);
    button('Hide', hide); panel.focus();
    let next;
    try {
      const response = await callbacks.decideInstall(result.install_token, install);
      next = {...result, install_token: null, ...response, built: true};
    } catch (error) {
      next = {...result, ok: false, built: true, error: error.message};
    }
    window.AtelierExportReview.finish(snapshot, next);
  }
  function showLinkedRow() {
    // Partial inclusion must not scroll the remaining blocker out of view.
    const remaining = body.querySelector('#export-review-links');
    if (remaining) {
      panel.setAttribute('aria-describedby', 'export-review-link-scope');
      remaining.scrollIntoView({block: 'nearest', inline: 'nearest', behavior: 'instant'});
      return;
    }
    // Give every confirmed row a readable label, but only the first one moves.
    const mark = body.querySelector('.export-review-stitch');
    if (!mark) return;
    const row = mark.closest('li');
    row.id = 'export-review-linked-row';
    panel.setAttribute('aria-describedby', row.id);
    row.scrollIntoView({block: 'nearest', inline: 'nearest', behavior: 'instant'});
    if (document.hidden || window.AtelierNorthStar?.mode() !== 'full') return;
    endLinkedTrace?.();
    endLinkedTrace = window.AtelierAIMotion?.trace(row, 'inclusion', panel.querySelector('.export-review-scroll'));
    const halves = new Set(['::before', '::after']);
    const finish = () => {
      clearTimeout(deadline);
      mark.removeEventListener('animationend', settle);
      mark.removeEventListener('animationcancel', settle);
      mark.removeAttribute('data-joining');
    };
    const settle = event => {
      if (event.animationName !== 'export-link-stitch' || !halves.delete(event.pseudoElement)) return;
      if (!halves.size) finish();
    };
    // Both pieces own their 180 ms animation. One end event (including
    // after a slow frame) must not reset its peer's computed animation.
    const deadline = setTimeout(finish, 600);
    mark.addEventListener('animationend', settle);
    mark.addEventListener('animationcancel', settle);
    mark.dataset.joining = '';
  }
  window.AtelierExportReview = {
    openResult(job, back) {
      if (busy || job.project !== window.atelierProject() || job.kind !== 'export' ||
          !['succeeded','failed','cancelled','interrupted'].includes(job.state)) return;
      ensure();
      const saved = recent.get(keyOf(job));
      const {install_token, ...record} = job.result || {};
      const result = saved?.result || {...record, cancelled:job.state === 'cancelled',
        error:record.error || job.error, ok:job.state === 'succeeded' && !!record.ok};
      const snapshot = saved?.snapshot || {project:job.project, included:[], excluded:[],
        modName:fileName(result.pak_path || '') || job.label,
        recordedDestination:result.installed_dir || result.pak_path || result.galacta_folder || 'No destination recorded'};
      const callbacks = {
        async reveal() {
          try {
            const response = await window.atelierFetch('/api/open_export_folder', {
              method:'POST', body:JSON.stringify({select:result.pak_path}),
            }, job.project);
            const data = await response.json();
            if (!data.ok) throw Error(data.error || 'Could not show the recorded file.');
          } catch (error) {
            if (current?.jobId === job.id && current.snapshot.project === job.project) {
              window.AtelierExportReview.notice(error.message);
            }
          }
        },
        refresh() {
          const install = document.getElementById('install-btn');
          if (job.project !== window.atelierProject() || !install || install.disabled || !window.AtelierModTray?.review) {
            window.AtelierExportReview.notice('Include an edit in the current project before reviewing it.');
          } else window.AtelierModTray.review({returnToActivity:back});
        },
      };
      current = {snapshot, result, callbacks, history:true, jobId:job.id, format:saved?.format,
        phases: window.AtelierJobs?.exportTrace(job),
        awaitedDecision:saved ? saved.awaitedDecision : !!install_token, fresh:false};
      returnToActivity = back;
      renderResult();
      show();
    },
    projectChanged(project) {
      if (!overlay) return;
      if (current?.snapshot.project !== project) {
        clearRelay();
        dependencyRequest?.abort();
        if (panel.dataset.state === 'review') closeDialog(false);
      }
      updateReceipt(busy && current?.snapshot.project === project ? 'View export progress'
        : lastResult?.snapshot.project === project ? resultLabel(lastResult.result) : '');
    },
    canResume(job) {
      return busy && job.project === window.atelierProject() && current.snapshot.project === job.project &&
        current.jobId === job.id;
    },
    resume(job, back) {
      if (!this.canResume(job)) return;
      returnToActivity = back;
      this.jobProgress(job);
      show();
    },
    open(snapshot, callbacks, note, linkedFrom) {
      ensure(); if (busy) return;
      if (linkedFrom && (!overlay.classList.contains('active') || panel.dataset.state !== 'review' ||
          current?.snapshot !== linkedFrom || current.format !== 'standard' || linkedFrom.project !== snapshot.project)) return;
      if (!overlay.classList.contains('active') || callbacks.returnToActivity) returnToActivity = callbacks.returnToActivity;
      const offer = callbacks.skinSwapper;
      const previous = current?.callbacks.skinSwapper;
      const sameCostume = offer && previous && previous.hero === offer.hero && previous.skin === offer.skin;
      const refreshing = overlay.classList.contains('active') && panel.dataset.state === 'review'
        && current?.snapshot.project === snapshot.project && sameCostume;
      const format = offer?.status.available && preferredFormat === 'skin-swapper' ? 'skin-swapper' : 'standard';
      current = {snapshot, callbacks, format, swapper: refreshing ? current.swapper : null};
      renderReview(note, confirmedLinks(linkedFrom, snapshot));
      if (linkedFrom) showLinkedRow();
      show();
    },
    checking(snapshot) {
      if (current?.snapshot !== snapshot) return;
      // A cancelled retry must leave the original receipt and its job intact.
      if (current === lastResult) current = {...current, result:null};
      current.jobId = null;
      busy = true; reset('Checking export destinations…', 'busy'); metadata(snapshot);
      updateReceipt('View export progress');
      body.append(el('p', 'Checking whether this mod would replace existing output.'));
      reviewedSelection();
      button('Hide', hide); show();
    },
    confirmOverwrite(snapshot, prompt) {
      if (current?.snapshot !== snapshot) return false;
      const openPrompt = () => {
        const node = document.getElementById('confirm-overwrite-overlay');
        const group = node?.firstElementChild;
        if (!group || !overlay.classList.contains('active')) { closeDialog(); prompt(); return; }
        const home = node.parentNode;
        const placeholder = document.createComment('overwrite confirmation location');
        reset('Replace existing mod?', 'warning', {stageState:'none'});
        overlay.dataset.decision = '';
        panel.setAttribute('aria-modal', 'true');
        node.before(placeholder);
        inlineOverwrite = {node, group, home, placeholder};
        node.classList.add('north-inline-overwrite');
        group.setAttribute('role','group');
        group.removeAttribute('aria-modal');
        body.append(node);
        prompt();
        window.AtelierNorthContinuity?.acknowledge(group);
      };
      if (hiddenByUser) {
        current.resume = openPrompt;
        updateReceipt('Review overwrite');
      } else openPrompt();
      return true;
    },
    cancelCheck(snapshot) {
      if (current?.snapshot !== snapshot) return;
      // A draft can also stop a retry before checking(). Give the returned
      // review its own identity before a filename edit or dependency reply.
      const {callbacks, format, swapper} = current;
      const selection = {...snapshot};
      delete selection.dependency_check;
      current = {snapshot:Object.freeze(selection), callbacks, format, swapper:swapper && {...swapper}};
      busy = false;
      updateReceipt(resultLabel(lastResult?.result));
      renderReview();
      if (!hiddenByUser) show();
    },
    start(snapshot) {
      if (current?.snapshot !== snapshot) return;
      busy = true;
      current.jobId = null;
      current.progressUpdated = -Infinity;
      current.phases = [];
      current.relaySeen = 0; current.relayUpdated = -Infinity; current.relayActive = null;
      reset(snapshot.batch ? 'Building profile variants…' : 'Building mod…', 'busy');
      const stage = el('p', 'Starting…'); stage.id = 'export-job-stage'; stage.setAttribute('role','status');
      const progress = el('p', undefined, 'export-review-progress');
      progress.id = 'export-job-count'; progress.hidden = true;
      const cancelIssue = el('p', undefined, 'export-review-notice');
      cancelIssue.id = 'export-job-cancel-issue'; cancelIssue.setAttribute('role', 'alert'); cancelIssue.hidden = true;
      body.append(stage, progress, cancelIssue);
      metadata(snapshot);
      const message = snapshot.batch ? 'Building each saved selection profile in the export folder.'
        : snapshot.copyToMods ? 'Building the selected saved edits, then checking for conflicts in your mods folder.'
        : 'Building the selected saved edits in the export folder.';
      body.append(el('p', message));
      body.append(el('p', 'You can hide this pane; the build will continue.'));
      reviewedSelection();
      const owner = current;
      let cancelPending = false;
      const cancel = button('Cancel export', async () => {
        const jobId = owner.jobId;
        const sameJob = () => busy && current === owner && owner.jobId === jobId &&
          window.atelierProject() === snapshot.project && cancel.isConnected;
        if (cancelPending || cancel.disabled || !jobId || !sameJob()) return;
        cancelPending = true;
        cancel.setAttribute('aria-disabled', 'true');
        cancel.removeAttribute('aria-describedby');
        cancelIssue.hidden = true;
        const reportIssue = message => {
          if (!sameJob()) return;
          cancelIssue.hidden = false;
          cancelIssue.textContent = message;
          cancel.setAttribute('aria-describedby', cancelIssue.id);
        };
        try {
          const result = await window.AtelierJobs?.cancelCurrent('export', snapshot.project, jobId);
          if (!result?.ok) reportIssue(result?.error || 'Job controls are unavailable.');
        } catch (error) { reportIssue(error.message); }
        finally {
          cancelPending = false;
          if (sameJob()) cancel.removeAttribute('aria-disabled');
        }
      });
      cancel.id = 'export-job-cancel'; cancel.disabled = true;
      button('Hide', hide);
      updateReceipt('View export progress');
      if (!hiddenByUser) {
        show();
        window.AtelierNorthStar?.prepareStage?.(stageHost);
      }
    },
    attachJob(snapshot, job) {
      if (!busy || current?.snapshot !== snapshot || snapshot?.project !== job.project ||
          job.kind !== 'export' || (current.jobId && current.jobId !== job.id)) return;
      if (current.jobId !== job.id) {
        current.jobId = panel.dataset.jobId = job.id;
        updateContext();
        window.AtelierJobs?.bindHandoff?.(job);
      }
      this.jobProgress(job);
      if (working.has(job.state)) updateRelay(job);
    },
    jobProgress(job) {
      if (!busy || current?.snapshot?.project !== job.project || current.jobId !== job.id ||
          window.atelierProject() !== job.project) return;
      if (Number.isFinite(job.updated)) {
        if (job.updated < (current.progressUpdated ?? -Infinity)) return;
        current.progressUpdated = job.updated;
      }
      const stage = document.getElementById('export-job-stage');
      const active = working.has(job.state);
      current.phases = window.AtelierJobs?.exportTrace(job) || [];
      renderPhases(current.phases, !active, active && overlay.classList.contains('active'));
      // The terminal receipt supplies the result; do not announce a second result
      // here just before replacing the status. Unchanged phases stay silent.
      if (active && stage && typeof job.stage === 'string' && job.stage &&
          !stage.querySelector('.export-relay-label') && stage.textContent !== job.stage) stage.textContent = job.stage;
      const progress = document.getElementById('export-job-count');
      if (progress) {
        const {current:processed, total} = job;
        const measured = current.snapshot.batch && job.state === 'running' && job.can_cancel &&
          Number.isSafeInteger(total) && total > 0 && Number.isSafeInteger(processed) && processed >= 0 && processed <= total;
        const line = measured ? `${processed} of ${total} profile variants processed` : '';
        if (progress.textContent !== line) progress.textContent = line;
        progress.hidden = !measured;
      }
      const cancel = document.getElementById('export-job-cancel');
      if (cancel) cancel.disabled = !job.can_cancel || job.state === 'cancelling';
    },
    finish(snapshot, result) {
      if (current?.snapshot !== snapshot || (!busy && current.result)) return;
      const visible = overlay.classList.contains('active');
      const focusInPane = panel.contains(document.activeElement);
      busy = false; current.resume = null; current.result = result; current.fresh = visible; lastResult = current;
      if (current.jobId) {
        const {install_token, ...record} = result;
        // Retain just the reviewed identity and outcome; do not retain run capabilities.
        const {project, modName, copyToMods, modsPath, skipped, included, excluded} = receiptSelection(current);
        const describe = ({game_rel, name, display_name, file_type, selected, reason, includedWithModel, export_links, skin_name}) =>
          ({game_rel, name, display_name, file_type, selected, reason, includedWithModel, skin_name,
            export_links: Array.isArray(export_links) ? [...export_links] : []});
        recent.set(keyOf({project, id:current.jobId}), {
          format:current.format === 'standard' && !snapshot.batch && current.slip ? 'standard' : undefined,
          snapshot:{project, modName, copyToMods, modsPath, skipped,
            included:included.map(describe), excluded:excluded.map(describe)},
          result:record, awaitedDecision:!!install_token,
        });
        if (recent.size > 24) recent.delete(recent.keys().next().value);
      }
      updateReceipt(snapshot.project === window.atelierProject() ? resultLabel(result) : '');
      renderResult();
      current.fresh = false;
      if (visible && !panel.contains(document.activeElement) &&
          (focusInPane || panel.getAttribute('aria-modal') === 'true')) {
        // A replaced control needs a readable focus anchor. Ordinary receipts
        // should not pull someone back from work in the Library.
        panel.focus({preventScroll:true});
      }
    },
    isBusy: () => busy,
    presenting: snapshot => current?.snapshot === snapshot && !!overlay?.classList.contains('active'),
    // The toast carries feedback for a hidden job. The stage displays the settled receipt on reopen.
    staging() {
      return !!glyph && stageHost.isConnected && overlay.classList.contains('active');
    },
    linksChanged(snapshot) {
      if (current?.snapshot !== snapshot || !overlay.classList.contains('active')) return;
      const include = actions.querySelector('#export-review-include-links');
      if (!include) return;
      const scope = actions.querySelector('#export-review-link-scope');
      scope.setAttribute('role', 'alert');
      scope.textContent = 'Project or selection changed. Refresh the review.';
      const refresh = actions.querySelector('#export-review-refresh');
      refresh.classList.add('primary');
      refresh.setAttribute('aria-describedby', scope.id);
      actions.append(refresh);
      if (document.activeElement === include) refresh.focus();
      include.remove();
    },
    notice(message) {
      if (!current) return;
      const note = el('p', message, 'export-review-notice'); note.setAttribute('role', 'alert'); body.append(note);
    },
  };
})();
