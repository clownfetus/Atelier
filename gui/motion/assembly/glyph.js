// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
/*
 * Atelier motion system: the SVG renderer. Fixed layer order: tile, mesh, disc. Nothing ever
 * re-stacks, so nothing can flicker. Each write is skipped when its value hasn't changed, and path
 * strings are only rebuilt when a piece's shape changes, so most frames only move pieces.
 * The loaders' overlays and the ripple are built the first time they're needed. Load after engine.js.
 */
(() => {
  'use strict';
  const assembly = window.AtelierMotion.assembly;
  const {VB, G, IDS, STATUS, SHINE, shapeKey, piecePath} = assembly.pieces;
  const NS = 'http://www.w3.org/2000/svg';
  const BAND_EDGES = [0, .171, .378, .585, .792, 1];
  let UID = 0;

  function mk(name, attrs, parent, cls) {
    const el = document.createElementNS(NS, name);
    for (const k in attrs) el.setAttribute(k, attrs[k]);
    if (cls) el.setAttribute('class', cls);
    if (parent) parent.appendChild(el);
    return el;
  }
  const f = v => v.toFixed(2);
  const rgb = c => `rgb(${c[0]},${c[1]},${c[2]})`;
  function parseColour(text, fallback) {
    const t = (text || '').trim();
    let m = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(t);
    if (m) return [parseInt(m[1], 16), parseInt(m[2], 16), parseInt(m[3], 16)];
    m = /^rgba?\(\s*(\d+)[ ,]+(\d+)[ ,]+(\d+)/i.exec(t);
    return m ? [+m[1], +m[2], +m[3]] : fallback;
  }

  const SHINE_RIM = .18;
  const clamp01 = x => Math.max(0, Math.min(1, x));
  const smooth01 = x => { const c = clamp01(x); return c * c * (3 - 2 * c); };
  const mixRgb = (a, b, t) => [
    Math.round(a[0] + (b[0] - a[0]) * t),
    Math.round(a[1] + (b[1] - a[1]) * t),
    Math.round(a[2] + (b[2] - a[2]) * t),
  ];
  let halftoneCache = null;
  function pointInPoly(pts, x, y) {
    let inside = false;
    for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
      const xi = pts[i][0], yi = pts[i][1], xj = pts[j][0], yj = pts[j][1];
      if (((yi > y) !== (yj > y)) && (x < (xj - xi) * (y - yi) / ((yj - yi) || 1e-9) + xi)) inside = !inside;
    }
    return inside;
  }
  function getHalftoneDots() {
    if (halftoneCache) return halftoneCache;
    const {BRAND} = assembly.pieces;
    const angle = 26 * Math.PI / 180, cosA = Math.cos(angle), sinA = Math.sin(angle), step = 9.5;
    const dots = {blue: [], teal: [], disc: []};
    const seamBlue = [BRAND.cx - BRAND.tcx, BRAND.cy - 130];
    const seamTeal = [BRAND.cx - BRAND.mcx, BRAND.cy - 130];
    const hitPoly = (pts, x, y) => pointInPoly(pts, x, y) || pointInPoly(pts, x + 3, y) || pointInPoly(pts, x - 3, y) || pointInPoly(pts, x, y + 3) || pointInPoly(pts, x, y - 3);
    for (let u = -180; u <= 220; u += step) {
      for (let v = -180; v <= 220; v += step) {
        const x = u * cosA - v * sinA, y = u * sinA + v * cosA;
        if (Math.abs(x) <= 105 && Math.abs(y) <= 136) {
          if (hitPoly(BRAND.tile, x, y)) {
            const dist = Math.hypot(x - seamBlue[0], y - seamBlue[1]);
            const edge = Math.max(
              clamp01(1 - Math.hypot(x - 69, y + 82) / 112) * .96,
              clamp01(1 - Math.hypot(x + 68, y - 88) / 122) * .88,
              clamp01(1 - Math.hypot(x - 22, y - 105) / 116) * .95,
              clamp01(1 - Math.hypot(x - 54, y - 16) / 72) * .72
            );
            const mag = smooth01((y + 10) / 130) * smooth01((x + 84) / 108);
            dots.blue.push({x, y, baseR: .45 + Math.pow(edge, 1.25) * 2.55, dist, diag: (x * .65 + y * .76) / 280, col: mixRgb([105, 201, 255], [216, 91, 255], mag)});
          }
          if (hitPoly(BRAND.mesh, x, y)) {
            const dist = Math.hypot(x - seamTeal[0], y - seamTeal[1]);
            const edge = Math.max(
              clamp01(1 - Math.hypot(x + 35, y + 96) / 108) * .92,
              clamp01(1 - Math.hypot(x - 55, y - 94) / 126) * .98,
              clamp01(1 - Math.hypot(x + 48, y - 16) / 70) * .68
            );
            const lime = smooth01((y + 15) / 135) * smooth01((x + 55) / 122);
            dots.teal.push({x, y, baseR: .45 + Math.pow(edge, 1.25) * 2.55, dist, diag: (x * .65 + y * .76) / 280, col: mixRgb([56, 226, 232], [226, 255, 84], lime)});
          }
        }
        const distD = Math.hypot(x, y);
        if (distD <= BRAND.r + 3) {
          const edge = Math.max(clamp01(1 - Math.hypot(x + 18, y + 24) / 74) * .96, clamp01((distD - 24) / 26) * .5);
          const blush = smooth01((y - 9) / 45) * .55;
          dots.disc.push({x, y, baseR: .45 + Math.pow(edge, 1.2) * 2.4, dist: distD, diag: (x * .65 + y * .76) / 280, col: mixRgb([255, 208, 20], [255, 194, 226], blush)});
        }
      }
    }
    halftoneCache = dots;
    return dots;
  }

  function createView(host) {
    const svg = mk('svg', {viewBox: `0 0 ${VB.w} ${VB.h}`, 'aria-hidden': 'true', focusable: 'false'});
    const g = mk('g', {}, svg), defs = mk('defs', {}, svg);
    const parts = {};
    for (const id of IDS) {
      const el = mk(id === 'disc' ? 'circle' : 'path', id === 'disc' ? {cx: 0, cy: 0} : {}, g, 'glyph-piece');
      el.dataset.piece = id;
      parts[id] = {el};
    }
    host.appendChild(svg);

    let ring = null, bands = null, cuts = null, shine = null, chroma = null, sparks = null, lastChromaLight = null;
    let lastPunch = 1, lastBox = '', lastOpacity = 1;

    function drawRing(fx) {
      if (!ring && !fx.ringOp) return;
      if (!ring) { ring = mk('circle', {fill: 'none'}); g.insertBefore(ring, g.firstChild); }
      const d = parts.disc;
      ring.setAttribute('cx', d.x); ring.setAttribute('cy', d.y);
      ring.setAttribute('r', f(Math.max(0, fx.ringR)));
      ring.setAttribute('stroke-width', f(Math.max(0, fx.ringW)));
      // Off's still poses reset the effects without a ripple colour; the ring is hidden then, so it keeps its last one.
      if (fx.ringC) ring.style.stroke = rgb(fx.ringC);
      ring.style.opacity = fx.ringOp.toFixed(3);
    }
    function drawShape(id, o) {
      const part = parts[id], side = id === 'blue' ? o.taper : o.dx;
      const morph = o.morph && (o.morphAmt ?? 0) > .001 ? o.morph : '';
      const morphAmt = morph ? o.morphAmt : 0;
      if (o.w !== part.w || o.h !== part.h || o.k !== part.k || o.m !== part.m || side !== part.side || o.small !== part.small || morph !== part.morph || morphAmt !== part.morphAmt) {
        part.w = o.w; part.h = o.h; part.k = o.k; part.m = o.m; part.side = side; part.small = o.small; part.morph = morph; part.morphAmt = morphAmt;
        part.d = piecePath(id, o, shapeKey(id, o));
        part.el.setAttribute('d', part.d);
      }
      const sx = o.sx ?? 1, sy = o.sy ?? 1;
      if (o.x !== part.x || o.y !== part.y || o.rot !== part.rot || sx !== part.sx || sy !== part.sy) {
        part.x = o.x; part.y = o.y; part.rot = o.rot; part.sx = sx; part.sy = sy;
        let tf = `translate(${f(o.x)} ${f(o.y)}) rotate(${f(o.rot)})`;
        if (sx !== 1 || sy !== 1) tf += ` scale(${sx.toFixed(3)} ${sy.toFixed(3)})`;
        part.el.setAttribute('transform', tf);
      }
    }
    function drawSparks(fx) {
      const list = fx.sparks;
      if (!list || !list.length) {
        if (sparks) {
          sparks.group.replaceChildren();
          sparks.nodes.length = 0;
          sparks.group.setAttribute('display', 'none');
        }
        return;
      }
      if (!sparks) {
        const group = mk('g', {'pointer-events': 'none', 'aria-hidden': 'true'}, g, 'glyph-sparks');
        sparks = {group, nodes: []};
      }
      sparks.group.removeAttribute('display');
      const count = Math.min(16, list.length);
      for (let i = 0; i < count; i++) {
        const s = list[i], life = Math.max(1, s.life || 600), p = clamp01((s.age || 0) / life);
        const scale = p < 0.65 ? (0.4 + 0.65 * smooth01(p / 0.2)) : Math.max(0.05, 1.05 * (1 - (p - 0.65) / 0.35));
        const sz = s.size || 12;
        let slot = sparks.nodes[i];
        if (!slot || slot.kind !== s.kind) {
          const el = s.kind === 'pill'
            ? mk('rect', {x: f(-sz * 0.9), y: f(-sz * 0.34), width: f(sz * 1.8), height: f(sz * 0.68), rx: f(sz * 0.34), stroke: 'none'})
            : s.kind === 'diamond'
              ? mk('polygon', {points: `0,${f(-sz * 0.72)} ${f(sz * 0.62)},0 0,${f(sz * 0.72)} ${f(-sz * 0.62)},0`, stroke: 'none'})
              : mk('circle', {cx: 0, cy: 0, r: f(sz * 0.5), stroke: 'none'});
          if (slot) sparks.group.replaceChild(el, slot.el);
          else sparks.group.appendChild(el);
          slot = sparks.nodes[i] = {kind: s.kind, el};
        }
        slot.el.setAttribute('fill', s.colour || '#FFD014');
        slot.el.setAttribute('transform', `translate(${f(s.x)} ${f(s.y)}) rotate(${f(s.rot || 0)}) scale(${scale.toFixed(3)})`);
      }
      while (sparks.nodes.length > count) {
        const extra = sparks.nodes.pop();
        extra.el.remove();
      }
    }
    // The disc's own stretch or squash (its gait) runs along the way it's heading; the click's squash is upright.
    function drawDisc(d, fx, bend) {
      const part = parts.disc;
      if (d.r !== part.r) { part.r = d.r; part.el.setAttribute('r', f(d.r)); }
      if (d.x !== part.x || d.y !== part.y || fx.dsx !== part.dsx || fx.dsy !== part.dsy || bend !== part.bend) {
        part.x = d.x; part.y = d.y; part.dsx = fx.dsx; part.dsy = fx.dsy; part.bend = bend;
        let t = `translate(${f(d.x)} ${f(d.y)})`;
        if (bend) {
          const a = f(bend.ang * 180 / Math.PI);
          t += ` rotate(${a}) scale(${bend.sx.toFixed(3)} ${bend.sy.toFixed(3)}) rotate(${-a})`;
        }
        if (fx.dsx !== 1 || fx.dsy !== 1) t += ` scale(${fx.dsx.toFixed(3)} ${fx.dsy.toFixed(3)})`;
        part.el.setAttribute('transform', t);
      }
    }
    function drawColours(cols) {
      for (const id of IDS) {
        const part = parts[id], c = cols[id];
        if (part.c !== c && (!part.c || part.c[0] !== c[0] || part.c[1] !== c[1] || part.c[2] !== c[2])) part.el.style.fill = rgb(c);
        part.c = c;
      }
    }
    function makeBands() {
      const u = ++UID, group = mk('g', {display: 'none'});
      g.insertBefore(group, parts.teal.el);
      const list = [];
      for (let i = 0; i < BAND_EDGES.length - 1; i++) {
        const clip = mk('clipPath', {id: `glyph-band-${u}-${i}`}, defs), rect = mk('rect', {}, clip);
        const outer = mk('g', {}, group), inner = mk('g', {'clip-path': `url(#glyph-band-${u}-${i})`}, outer);
        list.push({rect, outer, path: mk('path', {}, inner, 'glyph-piece')});
      }
      return {group, list};
    }
    function makeCuts() {
      const u = ++UID, clip = mk('clipPath', {id: `glyph-cuts-${u}`}, defs), shape = mk('path', {}, clip);
      const group = mk('g', {'clip-path': `url(#glyph-cuts-${u})`, display: 'none'});
      g.insertBefore(group, parts.disc.el);
      const lines = [];
      for (let i = 0; i < 4; i++) lines.push(mk('line', {}, group, 'glyph-cut'));
      return {shape, group, lines};
    }
    function makeShine() {
      const u = ++UID, clip = mk('clipPath', {id: `glyph-shine-${u}`}, defs), circle = mk('circle', {cx: 0, cy: 0}, clip);
      const group = mk('g', {'clip-path': `url(#glyph-shine-${u})`, display: 'none'}, g), turn = mk('g', {}, group);
      const wide = mk('rect', {}, turn), thin = mk('rect', {}, turn);
      wide.style.fill = rgb(SHINE); thin.style.fill = rgb(SHINE);
      return {circle, group, turn, wide, thin};
    }
    function makeChroma() {
      const u = ++UID, dots = getHalftoneDots();
      const gradDefs = {
        blue: {type: 'linearGradient', attrs: {x1: '-81', y1: '-130', x2: '79', y2: '130', gradientUnits: 'userSpaceOnUse'}},
        teal: {type: 'linearGradient', attrs: {x1: '-75', y1: '-130', x2: '85', y2: '130', gradientUnits: 'userSpaceOnUse'}},
        disc: {type: 'radialGradient', attrs: {cx: '-18', cy: '-22', r: '56', fx: '-18', fy: '-22', gradientUnits: 'userSpaceOnUse'}},
      };
      const rimDefs = {
        blue: {x1: '-96', y1: '-130', x2: '84', y2: '130', stops: [['0%', '#69C9FF'], ['50%', '#2B7FFF'], ['100%', '#D85BFF']]},
        teal: {x1: '-90', y1: '-130', x2: '95', y2: '130', stops: [['0%', '#38E2E8'], ['55%', '#00C868'], ['100%', '#E2FF54']]},
        disc: {x1: '-42', y1: '-46', x2: '43', y2: '49', stops: [['0%', '#FFC2E2'], ['50%', '#FFD014'], ['100%', '#FF6A00']]},
      };
      const auraDefs = [
        {x: 134, y: 140, r: 165, cols: [['0%', '#2B7FFF', '.52'], ['55%', '#2B7FFF', '.14'], ['100%', '#2B7FFF', '0']]},
        {x: 137, y: 305, r: 155, cols: [['0%', '#D73EE8', '.54'], ['52%', '#9E4BFF', '.18'], ['100%', '#9E4BFF', '0']]},
        {x: 244, y: 255, r: 130, cols: [['0%', '#FF8A00', '.52'], ['50%', '#FF5D8F', '.16'], ['100%', '#FF8A00', '0']]},
        {x: 334, y: 148, r: 158, cols: [['0%', '#00D48A', '.48'], ['55%', '#38E2E8', '.14'], ['100%', '#00D48A', '0']]},
        {x: 390, y: 302, r: 142, cols: [['0%', '#D9FF4D', '.48'], ['55%', '#00D48A', '.14'], ['100%', '#D9FF4D', '0']]},
      ];
      const auraGroup = mk('g', {display: 'none'});
      g.insertBefore(auraGroup, parts.blue.el);
      const auras = auraDefs.map((a, idx) => {
        const gid = `glyph-aura-${u}-${idx}`, rg = mk('radialGradient', {id: gid}, defs);
        for (const [off, col, op] of a.cols) mk('stop', {offset: off, 'stop-color': col, 'stop-opacity': op}, rg);
        return mk('circle', {cx: a.x, cy: a.y, r: a.r, fill: `url(#${gid})`}, auraGroup);
      });
      const bridgeGid = `glyph-bridge-${u}`, bridgeRg = mk('radialGradient', {id: bridgeGid}, defs);
      mk('stop', {offset: '0%', 'stop-color': '#FFC65C', 'stop-opacity': '.82'}, bridgeRg);
      mk('stop', {offset: '42%', 'stop-color': '#FF7830', 'stop-opacity': '.55'}, bridgeRg);
      mk('stop', {offset: '75%', 'stop-color': '#FF5D8F', 'stop-opacity': '.24'}, bridgeRg);
      mk('stop', {offset: '100%', 'stop-color': '#FF5D8F', 'stop-opacity': '0'}, bridgeRg);
      const bridge = mk('ellipse', {cx: 244, cy: 292, rx: 108, ry: 38, fill: `url(#${bridgeGid})`}, auraGroup);

      const pieces = {};
      for (const id of IDS) {
        const clipId = `glyph-chroma-clip-${u}-${id}`, clip = mk('clipPath', {id: clipId}, defs);
        const clipShape = mk('path', {}, clip);
        const jewelId = `glyph-chroma-jewel-${u}-${id}`, jewelGrad = mk(gradDefs[id].type, {id: jewelId, ...gradDefs[id].attrs}, defs);
        const jewelStops = [mk('stop', {offset: '0%'}, jewelGrad), mk('stop', {offset: '38%'}, jewelGrad), mk('stop', {offset: '72%'}, jewelGrad), mk('stop', {offset: '100%'}, jewelGrad)];
        const rimId = `glyph-chroma-rim-${u}-${id}`, rimGrad = mk('linearGradient', {id: rimId, x1: rimDefs[id].x1, y1: rimDefs[id].y1, x2: rimDefs[id].x2, y2: rimDefs[id].y2, gradientUnits: 'userSpaceOnUse'}, defs);
        for (const [off, col] of rimDefs[id].stops) mk('stop', {offset: off, 'stop-color': col}, rimGrad);

        const outer = mk('g', {display: 'none'});
        g.insertBefore(outer, parts[id].el.nextSibling);
        const inner = mk('g', {'clip-path': `url(#${clipId})`}, outer);
        const bed = mk('path', {fill: `url(#${jewelId})`}, inner);
        const dotGroup = mk('g', {}, inner);
        const dotEls = dots[id].map(d => ({d, el: mk('circle', {cx: f(d.x), cy: f(d.y), r: '0', fill: rgb(d.col)}, dotGroup)}));
        const innerSpec = mk('path', {fill: 'none', stroke: '#FFFFFF', 'stroke-width': '3', 'stroke-opacity': '.22'}, inner);
        const outerBloom = mk('path', {fill: 'none', stroke: `url(#${rimId})`, 'stroke-width': '6.5', 'stroke-linejoin': 'round'}, outer);
        const outerRim = mk('path', {fill: 'none', stroke: `url(#${rimId})`, 'stroke-width': '2.2', 'stroke-linejoin': 'round'}, outer);
        pieces[id] = {clipShape, jewelStops, outer, bed, dotEls, innerSpec, outerBloom, outerRim, d: ''};
      }
      return {auraGroup, auras, bridge, pieces};
    }
    function syncChromaTheme(light) {
      if (!chroma || lastChromaLight === light) return;
      lastChromaLight = light;
      const palette = light ? {
        blue: ['#2464E0', '#1849C6', '#2B35A8', '#7A2CC7'],
        teal: ['#0D9A80', '#066946', '#0A7A4A', '#3C9E2C'],
        disc: ['#FF8C1A', '#D44800', '#B53500', '#CC4200'],
      } : {
        blue: ['#1D56D8', '#0D2B8A', '#1C228E', '#6B22B8'],
        teal: ['#098B78', '#044732', '#076140', '#3D8F22'],
        disc: ['#F58216', '#C93B00', '#9E2600', '#BD3500'],
      };
      for (const id of IDS) palette[id].forEach((hex, i) => chroma.pieces[id].jewelStops[i].setAttribute('stop-color', hex));
    }
    function drawChroma(fx) {
      const gain = fx.chroma || 0;
      if (gain <= 0.005) {
        if (chroma) {
          chroma.auraGroup.setAttribute('display', 'none');
          for (const id of IDS) chroma.pieces[id].outer.setAttribute('display', 'none');
        }
        host.removeAttribute('data-chroma-active');
        return;
      }
      chroma ||= makeChroma();
      const light = document.documentElement.dataset.theme === 'light';
      syncChromaTheme(light);
      host.setAttribute('data-chroma-active', 'true');

      const age = fx.chromaAge || 0, waveTime = age / 1000, seamFront = age * 0.68;
      chroma.auraGroup.removeAttribute('display');
      chroma.auraGroup.style.opacity = ((light ? 0.34 : 0.68) * gain).toFixed(3);
      const bridgeFlash = age < 720 ? smooth01(age / 75) * (1 - smooth01((age - 140) / 560)) : 0;
      chroma.bridge.style.opacity = (bridgeFlash * (light ? 0.45 : 0.85) * gain).toFixed(3);

      const discR = parts.disc.r || 50;
      const discPath = `M ${f(-discR)} 0 A ${f(discR)} ${f(discR)} 0 1 0 ${f(discR)} 0 A ${f(discR)} ${f(discR)} 0 1 0 ${f(-discR)} 0 Z`;

      for (const id of IDS) {
        const pc = chroma.pieces[id], src = parts[id];
        pc.outer.removeAttribute('display');
        const tf = src.el.getAttribute('transform');
        if (tf) pc.outer.setAttribute('transform', tf);
        else pc.outer.removeAttribute('transform');
        const d = id === 'disc' ? discPath : src.d;
        if (d && pc.d !== d) {
          pc.d = d;
          pc.clipShape.setAttribute('d', d);
          pc.bed.setAttribute('d', d);
          pc.innerSpec.setAttribute('d', d);
          pc.outerBloom.setAttribute('d', d);
          pc.outerRim.setAttribute('d', d);
        }
        pc.bed.style.opacity = clamp01(gain).toFixed(3);
        pc.outerBloom.style.opacity = ((light ? 0.18 : 0.26) * clamp01(gain)).toFixed(3);
        pc.outerRim.style.opacity = clamp01(gain).toFixed(3);

        for (let k = 0; k < pc.dotEls.length; k++) {
          const item = pc.dotEls[k], dInfo = item.d;
          const seamReveal = smooth01((seamFront - (dInfo.dist - 36)) / 62);
          if (seamReveal <= 0.005) { item.el.setAttribute('r', '0'); continue; }
          const phase = dInfo.dist * 0.052 - waveTime * 4.4 + dInfo.diag * 1.15;
          const pulse = 0.5 + 0.5 * Math.sin(phase);
          let impactBoost = 0;
          if (age >= 0 && age < 680) {
            impactBoost = Math.max(0, 1 - Math.abs(dInfo.dist - seamFront) / 68) * (1 - age / 680) * 0.45;
          }
          const rawR = dInfo.baseR * (0.64 + 0.42 * pulse + impactBoost) * seamReveal * Math.min(1.15, 0.42 + 0.62 * gain);
          const r = Math.min(3.45, rawR);
          if (r < 0.28) { item.el.setAttribute('r', '0'); continue; }
          item.el.setAttribute('r', r.toFixed(2));
          const dotAlpha = (light ? 0.92 : 0.94) * (0.58 + 0.42 * pulse + impactBoost * 0.35) * seamReveal * clamp01(gain);
          item.el.setAttribute('fill-opacity', clamp01(dotAlpha).toFixed(2));
        }
      }
    }
    function drawLoad(pose, load) {
      const b = pose.blue, t = pose.teal, d = pose.disc, kind = load && load.kind;
      parts.blue.el.style.display = kind === 'texture' ? 'none' : '';
      if (kind === 'texture') {
        bands ||= makeBands();
        bands.group.removeAttribute('display');
        const H = b.h, half = load.gap / 2, shape = parts.blue.d;
        bands.list.forEach((band, i) => {
          const top = -H / 2 + BAND_EDGES[i] * H, slice = (BAND_EDGES[i + 1] - BAND_EDGES[i]) * H;
          band.rect.setAttribute('x', f(-b.w * 1.2)); band.rect.setAttribute('width', f(b.w * 2.4));
          band.rect.setAttribute('y', f(top + (i ? half : -40)));
          band.rect.setAttribute('height', f(slice - (i ? half : -40) - (i < BAND_EDGES.length - 2 ? half : -40)));
          band.outer.setAttribute('transform', `translate(${f(b.x + load.off[i])} ${f(b.y)}) rotate(${f(b.rot)})`);
          if (band.d !== shape) { band.d = shape; band.path.setAttribute('d', shape); }
          band.path.style.fill = rgb(load.tone[i]);
        });
      } else if (bands) bands.group.setAttribute('display', 'none');
      if (kind === 'mesh') {
        cuts ||= makeCuts();
        cuts.group.removeAttribute('display');
        cuts.group.setAttribute('transform', `translate(${f(t.x)} ${f(t.y)}) rotate(${f(t.rot)})`);
        cuts.shape.setAttribute('d', parts.teal.d);
        cuts.lines.forEach((line, i) => {
          const c = load.lines[i];
          if (!c || load.w <= .05) { line.setAttribute('display', 'none'); return; }
          line.removeAttribute('display');
          line.setAttribute('x1', f((c[0] - .5) * t.w)); line.setAttribute('y1', f((c[1] - .5) * t.h));
          line.setAttribute('x2', f((c[2] - .5) * t.w)); line.setAttribute('y2', f((c[3] - .5) * t.h));
          line.setAttribute('stroke-width', f(load.w));
        });
      } else if (cuts) cuts.group.setAttribute('display', 'none');
      if (kind === 'material') {
        shine ||= makeShine();
        shine.group.removeAttribute('display');
        shine.group.setAttribute('transform', parts.disc.el.getAttribute('transform') || '');
        shine.circle.setAttribute('r', f(d.r * (1 - SHINE_RIM))); // the light stays inside the rim, even when stretched or squashed
        shine.turn.setAttribute('transform', `rotate(${f(load.ang)})`);
        const w = d.r * .56, w2 = d.r * .16, x = load.at * d.r;
        shine.wide.setAttribute('x', f(x - w / 2)); shine.wide.setAttribute('y', f(-d.r * 1.3));
        shine.wide.setAttribute('width', f(w)); shine.wide.setAttribute('height', f(d.r * 2.6));
        shine.thin.setAttribute('x', f(x + w / 2 + d.r * .14)); shine.thin.setAttribute('y', f(-d.r * 1.3));
        shine.thin.setAttribute('width', f(w2)); shine.thin.setAttribute('height', f(d.r * 2.6));
      } else if (shine) shine.group.setAttribute('display', 'none');
    }

    return {
      svg,
      // Status colours follow the theme's lightness, so they're read from the surface each time.
      status() {
        const style = getComputedStyle(host);
        return {
          complete: parseColour(style.getPropertyValue('--status-complete'), STATUS.complete),
          warning: parseColour(style.getPropertyValue('--status-warning'), STATUS.warning),
          error: parseColour(style.getPropertyValue('--status-error'), STATUS.error),
        };
      },
      render(engine) {
        const {cols, fx, load, box} = engine, cur = engine.shown(), opacity = engine.opacity ?? 1;
        if (box) {
          const text = `${f(box[0])} ${f(box[1])} ${f(box[2])} ${f(box[3])}`;
          if (text !== lastBox) { lastBox = text; svg.setAttribute('viewBox', text); }
        }
        if (fx.punch !== lastPunch) {
          lastPunch = fx.punch;
          if (fx.punch === 1) g.removeAttribute('transform');
          else g.setAttribute('transform', `translate(240 200) scale(${fx.punch.toFixed(4)}) translate(-240 -200)`);
        }
        drawShape('blue', cur.blue);
        drawShape('teal', cur.teal);
        drawDisc(cur.disc, fx, engine.bend);
        drawColours(cols);
        drawRing(fx);
        drawChroma(fx);
        drawSparks(fx);
        drawLoad(cur, load);
        if (opacity !== lastOpacity) { lastOpacity = opacity; svg.style.opacity = opacity === 1 ? '' : opacity.toFixed(3); }
      },
    };
  }

  // ---------- the public glyph ----------
  const STATES = new Set(['busy', 'info', 'success', 'warning', 'error']);
  const ASSETS = new Set(['mesh', 'texture', 'material']);
  const mounted = new WeakMap(), resized = new WeakMap();
  // Width for each tier when the glyph sets its own size: the frame it shows most (SPEC section 5).
  const ASPECT = {stage: VB.w / VB.h, inline: 440 / 216, micro: 37 / 24};
  const tierFor = height => (height >= 96 ? 'stage' : height >= 32 ? 'inline' : 'micro');
  // One of each observer and listener for every glyph.
  const live = new Set();
  const seen = typeof IntersectionObserver === 'function' ? new IntersectionObserver(entries => {
    for (const entry of entries) {
      const engine = visible.get(entry.target);
      if (engine) { engine.onScreen = entry.isIntersecting; engine.setVisible(entry.isIntersecting && !document.hidden); }
    }
  }) : null;
  const visible = new WeakMap();
  let listening = false;
  let rootObs = null;
  function listen() {
    if (listening) return;
    listening = true;
    document.addEventListener('visibilitychange', () => { for (const engine of live) engine.setVisible(engine.onScreen !== false && !document.hidden); });
    window.addEventListener('atelier:preferences', () => { for (const engine of live) engine.policyChanged(); });
    window.addEventListener('atelier:inks', () => { for (const engine of live) engine.themeChanged(); });
    if (!window.AtelierMotionPolicy) window.matchMedia?.('(prefers-reduced-motion: reduce)').addEventListener('change', () => { for (const engine of live) engine.policyChanged(); });
    if (typeof MutationObserver === 'function' && document.documentElement) {
      rootObs = new MutationObserver(() => { for (const engine of live) engine.policyChanged(); });
      rootObs.observe(document.documentElement, {attributes: true, attributeFilter: ['data-palette', 'data-motion-mode']});
    }
  }
  const sizes = typeof ResizeObserver === 'function' ? new ResizeObserver(entries => {
    for (const entry of entries) resized.get(entry.target)?.(entry.contentRect.height, entry.contentRect.width);
  }) : null;
  const motion = window.AtelierMotion;

  // mount(host, {state, asset?, size?, reducedMotion?, surface?, still?})
  //   state: busy, info, success, warning or error. Defaults to info.
  //   asset: mesh, texture or material, only with busy, and only when the surface truly knows it.
  //   size: the host's height in pixels, if the host doesn't set its own.
  //   surface: the colour behind the glyph, if it isn't the page background (a CSS colour or var()).
  //   still: a result that has already played, such as a reopened one: its finished shape, with no movement.
  // Success forms the A, so call it only for a real succeeded result (SPEC invariant 5).
  function mount(host, options) {
    if (!host || host.nodeType !== 1) throw new Error('AtelierMotion.glyph.mount requires a DOM host.');
    mounted.get(host)?.destroy();
    if (host.childNodes.length) throw new Error('The glyph needs an empty host.');
    const opts = options || {};
    const assetFor = (state, wanted) => (state === 'busy' && ASSETS.has(wanted) ? wanted : null);
    let state = STATES.has(opts.state) ? opts.state : 'info';
    let asset = assetFor(state, opts.asset);
    let destroyed = false;

    host.setAttribute('data-atelier-motion', 'glyph');
    host.classList.add('atelier-glyph');
    if (opts.surface) host.style.setProperty('--glyph-halo', opts.surface);
    if (opts.size) { host.style.height = `${opts.size}px`; host.style.width = `${Math.round(opts.size * ASPECT[tierFor(opts.size)])}px`; }
    const rect = host.getBoundingClientRect();
    let height = rect.height || opts.size || 48, width = rect.width || height * ASPECT[tierFor(height)];
    let tier = tierFor(height);
    const sync = () => {
      host.setAttribute('data-glyph-tier', tier);
      host.setAttribute('data-glyph-state', state);
      if (asset) host.setAttribute('data-glyph-asset', asset);
      else host.removeAttribute('data-glyph-asset');
    };
    sync();
    const engine = new assembly.Engine(createView(host), tier, height, opts.reducedMotion === 'reduce', width);
    if (opts.fromPose) engine.seedPose(opts.fromPose);
    if (opts.onEntrance) { engine.onEntrance = opts.onEntrance; engine.run('entrance'); }
    else engine.run(state, asset, opts.still && state !== 'busy' ? 'place' : null);
    engine.flush();
    listen();
    live.add(engine);
    visible.set(host, engine);

    const handle = {
      // A busy state that follows the same busy state carries on, and a result doesn't animate twice.
      set(next, nextOptions) {
        if (destroyed || !STATES.has(next)) return handle;
        const nextAsset = assetFor(next, nextOptions && nextOptions.asset);
        const fromPose = nextOptions && nextOptions.fromPose;
        if (next === state && nextAsset === asset && !fromPose) return handle;
        state = next;
        asset = nextAsset;
        sync();
        if (fromPose) engine.seedPose(fromPose);
        engine.run(state, asset);
        if (fromPose) engine.flush();
        return handle;
      },
      replay() {
        if (!destroyed) engine.run(state, asset);
        return handle;
      },
      destroy() {
        if (destroyed) return;
        destroyed = true;
        engine.destroy();
        sizes?.unobserve(host);
        seen?.unobserve(host);
        live.delete(engine);
        mounted.delete(host);
        host.replaceChildren();
        host.classList.remove('atelier-glyph');
        for (const name of ['data-atelier-motion', 'data-glyph-state', 'data-glyph-asset', 'data-glyph-tier']) host.removeAttribute(name);
        if (opts.surface) host.style.removeProperty('--glyph-halo');
        if (opts.size) { host.style.height = ''; host.style.width = ''; }
      },
      get state() { return state; },
    };
    resized.set(host, (next, nextWidth) => {
      if (destroyed || next <= 0 || (next === height && nextWidth === width)) return;
      height = next;
      width = nextWidth;
      tier = tierFor(next);
      sync();
      engine.setSize(tier, height, width);
    });
    if (window.__ATELIER_GLYPH_TEST__) handle.engine = engine;
    mounted.set(host, handle);
    sizes?.observe(host);
    seen?.observe(host);
    return handle;
  }

  // The header logo's entrance (SPEC section 4.8): once per launch, in Full motion only, never while the
  // window is hidden. It isn't a status, so it stays out of mount's states. onDone hands over to the still
  // logo; where the entrance doesn't play, onDone runs straight away and nothing is mounted.
  let entered = false;
  function entrance(host, options) {
    const opts = options || {};
    let told = false;
    const onDone = () => { if (!told) { told = true; opts.onDone?.(); } };
    const policy = window.AtelierMotionPolicy;
    const mode = policy ? policy.mode() : (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ? 'off' : 'full');
    const forced = Boolean(window.matchMedia?.('(forced-colors: active)').matches);
    const rootData = document.documentElement?.dataset;
    const blocked = mode !== 'full' || forced || rootData?.palette === 'contrast' || rootData?.motionMode === 'off' || rootData?.motionMode === 'calm';
    if ((entered && !opts.preview) || blocked || document.hidden) { onDone(); return null; }
    if (!opts.preview) entered = true;
    const size = opts.size || 32, frame = assembly.pieces.frameOf(assembly.pieces.POSES.master);
    host.style.height = `${size}px`;
    host.style.width = `${Math.ceil(size * frame[2] / frame[3])}px`; // whole pixels, like the still logo's image
    const handle = mount(host, {onEntrance: onDone});
    host.setAttribute('data-glyph-entrance', '');
    return handle;
  }

  assembly.createView = createView;
  motion.glyph = Object.freeze({mount, entrance});
})();
