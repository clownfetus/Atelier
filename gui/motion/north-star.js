// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
/*
 * Atelier | compact header adapter for the original interactive identity sheet.
 * Source atelier_brand_identity_sheet.html
 * SHA-256 a5b5bbe5324a032971234af3dd72c6f75bc7ad4532117c0c3800bbe44fbacd59
 *
 * Geometry, pose, gradients, colour fields, impact and screen functions come
 * from that sheet. The host keeps its real SVG, exposes a cancellable click,
 * and stops drawing after contact. No other topbar element needs to move.
 */
(() => {
  'use strict';

  /* ========================================================================
     1. EXACT 3-PIECE PATH2D LOGO GEOMETRY
     ======================================================================== */
  const SVG_PATHS = [
    'M57.5 0L180.66 0.06L185.41 0.79L188.23 2.03L190.24 3.91L191.68 7.26L192.04 10.8L191.75 15.16L184.41 74.28L183.3 78.63L181.16 82.57L178.1 85.86L168.05 91.74L162.2 95.88L156.22 101.27L150.97 107.38L146.52 114.1L142.95 121.32L140.08 129.8L138.54 137.71L138.01 144.85L138.37 152.9L139.54 159.97L141.49 166.86L144.59 174.29L149.1 182.03L154.05 188.39L161.54 196.09L164.09 200.12L165.4 203.45L166.27 208.13L166.11 212.9L165.11 217.55L162.87 224.31L159.8 230.73L155.24 237.68L150.56 243.05L144.31 248.52L138.37 252.44L130.88 256.04L124.1 258.23L117.11 259.56L111.19 259.99L49.5 260L39.67 259.55L31 258.19L25.86 256.76L20.49 254.54L16.41 252.16L12.26 248.81L8.73 244.84L6.21 240.92L4.12 236.52L2.24 230.76L0.67 222.36L0.02 212.79L0 57.5L0.46 51.99L1.58 48.75L2.93 46.93L4.75 45.58L7.99 44.46L12.26 44.02L35.76 43.98L39.66 43.34L41.68 42.2L43.34 39.66L43.9 36.87L44.02 12.26L44.93 6.25L46.43 3.48L48.75 1.58L51.99 0.46L57.5 0Z',
    'M221.29 0L266.22 0.04L274.24 0.51L281.22 1.57L288.11 3.6L294.68 7.11L299.7 11.45L304.15 17.09L308.21 24.14L312.1 32.75L392.7 234.35L394.82 241.91L395.13 248.07L393.59 252.9L390.16 256.43L384 258.94L375.36 259.97L296.22 259.99L290.66 259.41L287.21 258.21L284.37 256.16L281.88 253.11L254.37 199.3L252.61 193.68L252.46 190.14L253.35 185.5L261.24 170.22L263.81 162.61L265.27 155.62L265.98 147.62L265.76 140.48L264.75 133.41L262.96 126.5L259.26 117.41L254.76 109.55L209.25 19.6L206.45 12.4L206.01 9.44L206.22 6.9L207.08 4.76L208.6 3.03L210.77 1.7L213.61 0.75L221.29 0Z'
  ];

  const P = [new Path2D(SVG_PATHS[0]), new Path2D(SVG_PATHS[1]), new Path2D()];
  P[2].arc(202, 146, 50, 0, Math.PI * 2);

  /* ========================================================================
     3. MATH, COLOUR & PRECOMPUTED 26-DEGREE HALFTONE GRID
     ======================================================================== */
  const IMPACT = 1670;
  const SCREEN = IMPACT + 140;
  const T = 2200;
  const STAGE_FIT = 1180;
  const STAGE_W = 600;
  const STAGE_H = 480;
  const SEAM_X = 202;
  const SEAM_Y = 146;
  const BASE_RGB = [[79, 128, 204], [69, 171, 145], [235, 154, 114]];
  const SUCCESS_RING_RGB = [182, 235, 168];
  const BRAND_RING_RGB = [235, 154, 114];
  const SPARK_PALETTE = [
    [79, 128, 204], [69, 171, 145], [235, 154, 114],
    [105, 201, 255], [56, 226, 232], [255, 208, 20],
  ];
  const SPARKS = Object.freeze(Array.from({length: 16}, (_, i) => {
    const kinds = ['circle', 'pill', 'diamond'];
    const ang = (i / 16) * Math.PI * 2 + (i % 2 === 0 ? 0.14 : -0.16);
    return Object.freeze({
      kind: kinds[i % 3],
      ang,
      speed: 220 + (i % 3) * 86,
      size: 9 + (i % 3) * 3.5,
      spin: (i % 2 === 0 ? 1 : -1) * (1.8 + (i % 4) * 0.55),
      life: 440 + (i % 4) * 32,
      col: SPARK_PALETTE[i % SPARK_PALETTE.length],
    });
  }));
  const JAW_SPREAD = 108;
  const JAW_EXTRA = 10;
  const JAW_ROT = 5.5 * Math.PI / 180;
  const FIT_SPREAD = 65;
  const FIT_ROT = 3.3 * Math.PI / 180;
  const PIVOTS = [[96, 130], [300, 130], [SEAM_X, SEAM_Y]];

  const clamp = x => Math.max(0, Math.min(1, x));
  const smooth = x => { x = clamp(x); return x * x * (3 - 2 * x); };
  const easeOut = x => 1 - (1 - clamp(x)) ** 3;
  const easeIn = x => { x = clamp(x); return x * x * x; };
  const lerp = (a, b, t) => a + (b - a) * t;
  const springSolve = (t, zeta = 0.48, omega = 15) => {
    if (window.AtelierMotion?.springs?.solve) return window.AtelierMotion.springs.solve(t, zeta, omega);
    if (t <= 0) return 0;
    if (t >= 1) return 1;
    const wd = omega * Math.sqrt(Math.max(1e-6, 1 - zeta * zeta));
    return 1 - Math.exp(-zeta * omega * t) * (Math.cos(wd * t) + ((zeta * omega) / wd) * Math.sin(wd * t));
  };
  const mixRgb = (a, b, t) => [
    Math.round(lerp(a[0], b[0], t)),
    Math.round(lerp(a[1], b[1], t)),
    Math.round(lerp(a[2], b[2], t))
  ];
  const rgbCss = (c, a = 1) =>
    a >= 0.999 ? `rgb(${c[0]},${c[1]},${c[2]})` : `rgba(${c[0]},${c[1]},${c[2]},${a.toFixed(3)})`;
  const gainAt = t => 1 - smooth((t - 1900) / (T - 1900));

  // 84-point clockwise contours (aligned from top-centre) for crisp 430-1180 ms geometric morphs.
  const MORPH_N = 84;
  function resampleCW(pts, n = MORPH_N) {
    let area = 0;
    for (let i = 0; i < pts.length; i++) {
      const a = pts[i], b = pts[(i + 1) % pts.length];
      area += a[0] * b[1] - b[0] * a[1];
    }
    const ring = area < 0 ? [...pts].reverse() : pts;
    const closed = [...ring, ring[0]];
    const seg = [];
    let total = 0;
    for (let i = 0; i < closed.length - 1; i++) {
      const l = Math.hypot(closed[i + 1][0] - closed[i][0], closed[i + 1][1] - closed[i][1]);
      seg.push(l); total += l;
    }
    const out = [];
    let idx = 0, run = 0;
    for (let k = 0; k < n; k++) {
      const tg = total * k / n;
      while (idx < seg.length - 1 && run + seg[idx] < tg) { run += seg[idx]; idx++; }
      const u = seg[idx] ? (tg - run) / seg[idx] : 0;
      out.push([
        closed[idx][0] + (closed[idx + 1][0] - closed[idx][0]) * u,
        closed[idx][1] + (closed[idx + 1][1] - closed[idx][1]) * u,
      ]);
    }
    let best = 0, bestAng = Infinity;
    for (let i = 0; i < out.length; i++) {
      const ang = Math.abs(Math.atan2(out[i][0], -out[i][1]));
      if (ang < bestAng) { bestAng = ang; best = i; }
    }
    return best ? [...out.slice(best), ...out.slice(0, best)] : out;
  }
  function parseCanonPoly(d, cx, cy) {
    const nums = d.match(/-?\d+(?:\.\d+)?/g);
    const pts = [];
    for (let i = 0; i < nums.length - 1; i += 2) {
      pts.push([Number(nums[i]) - cx, Number(nums[i + 1]) - cy]);
    }
    return resampleCW(pts, MORPH_N);
  }
  function makeSquircle(rx, ry, exp = 3.8) {
    const pts = [];
    for (let i = 0; i < MORPH_N; i++) {
      const a = (i / MORPH_N) * Math.PI * 2 - Math.PI / 2;
      const ca = Math.cos(a), sa = Math.sin(a);
      pts.push([Math.sign(ca) * rx * Math.pow(Math.abs(ca), 2 / exp), Math.sign(sa) * ry * Math.pow(Math.abs(sa), 2 / exp)]);
    }
    return resampleCW(pts, MORPH_N);
  }
  function makePill(rx, ry) {
    const pts = [], straight = Math.max(0, ry - rx);
    for (let i = 0; i < MORPH_N; i++) {
      const a = (i / MORPH_N) * Math.PI * 2 - Math.PI / 2;
      const ca = Math.cos(a), sa = Math.sin(a);
      pts.push([ca * rx, sa * rx + (sa >= 0 ? straight : -straight) * Math.pow(Math.abs(sa), 0.7)]);
    }
    return resampleCW(pts, MORPH_N);
  }
  const CANON_CONTOURS = [
    parseCanonPoly(SVG_PATHS[0], PIVOTS[0][0], PIVOTS[0][1]),
    parseCanonPoly(SVG_PATHS[1], PIVOTS[1][0], PIVOTS[1][1]),
  ];
  const MORPH_CONTOURS = {
    squircle: makeSquircle(58, 58, 3.8),
    pill: makePill(40, 72),
  };
  function morphPathData(i, morph, morphAmt) {
    const canon = CANON_CONTOURS[i];
    const target = MORPH_CONTOURS[morph];
    if (!canon || !target || morphAmt <= 0.002) return SVG_PATHS[i];
    const [px, py] = PIVOTS[i];
    let d = '';
    for (let k = 0; k < MORPH_N; k++) {
      const x = px + lerp(canon[k][0], target[k][0], morphAmt);
      const y = py + lerp(canon[k][1], target[k][1], morphAmt);
      d += (k === 0 ? 'M' : 'L') + x.toFixed(2) + ' ' + y.toFixed(2);
    }
    return d + 'Z';
  }
  function drawMorphShape(c, i, morph, morphAmt, fill) {
    const canon = CANON_CONTOURS[i];
    const target = MORPH_CONTOURS[morph];
    if (!canon || !target || morphAmt <= 0.002) {
      c.fillStyle = fill;
      c.fill(P[i]);
      return;
    }
    const [px, py] = PIVOTS[i];
    c.beginPath();
    for (let k = 0; k < MORPH_N; k++) {
      const x = px + lerp(canon[k][0], target[k][0], morphAmt);
      const y = py + lerp(canon[k][1], target[k][1], morphAmt);
      if (k === 0) c.moveTo(x, y);
      else c.lineTo(x, y);
    }
    c.closePath();
    c.fillStyle = fill;
    c.fill();
  }

  // At header size a 7.5u cell would be 0.93 CSS pixels. Resample the
  // original screen and proportional radii in local space for the click only.
  function* buildHalftone(step) {
    const pieceDots = [[], [], []];
    const hCtx = document.createElement('canvas').getContext('2d');
    const angle = 26 * Math.PI / 180;
    const cosA = Math.cos(angle), sinA = Math.sin(angle);


    hCtx.save();
    hCtx.setTransform(1, 0, 0, 1, 0, 0);

    for (let u = -80; u <= 500; u += step) {
      for (let v = -210; v <= 350; v += step) {
        const x = u * cosA - v * sinA;
        const y = u * sinA + v * cosA;
        if (x < -10 || x > 406 || y < -10 || y > 270) continue;

        const dist = Math.hypot(x - SEAM_X, y - SEAM_Y);
        const diag = (x * 0.65 + y * 0.76) / 280;

        let target = -1;
        for (let i = 0; i < 3; i++) {
          if (
            hCtx.isPointInPath(P[i], x, y) ||
            hCtx.isPointInPath(P[i], x + 3.5, y) ||
            hCtx.isPointInPath(P[i], x - 3.5, y) ||
            hCtx.isPointInPath(P[i], x, y + 3.5) ||
            hCtx.isPointInPath(P[i], x, y - 3.5)
          ) {
            target = i;
            break;
          }
        }

        if (target === 0) {
          const edgeBias = Math.max(
            clamp(1 - Math.hypot(x - 165, y - 48) / 112) * 0.96,
            clamp(1 - Math.hypot(x - 28, y - 218) / 122) * 0.88,
            clamp(1 - Math.hypot(x - 118, y - 235) / 116) * 0.95,
            clamp(1 - Math.hypot(x - 150, y - 146) / 72) * 0.72
          );
          const baseR = 0.35 + (edgeBias ** 1.25) * 2.35;
          const magMix = smooth((y - 120) / 130) * smooth((x - 12) / 108);
          pieceDots[0].push({ x, y, baseR, dist, diag, col: mixRgb([105, 201, 255], [216, 91, 255], magMix) });
        } else if (target === 1) {
          const edgeBias = Math.max(
            clamp(1 - Math.hypot(x - 265, y - 34) / 108) * 0.92,
            clamp(1 - Math.hypot(x - 355, y - 224) / 126) * 0.98,
            clamp(1 - Math.hypot(x - 252, y - 146) / 70) * 0.68
          );
          const baseR = 0.35 + (edgeBias ** 1.25) * 2.35;
          const limeMix = smooth((y - 115) / 135) * smooth((x - 245) / 122);
          pieceDots[1].push({ x, y, baseR, dist, diag, col: mixRgb([56, 226, 232], [226, 255, 84], limeMix) });
        } else if (target === 2) {
          const edgeBias = Math.max(
            clamp(1 - Math.hypot(x - 184, y - 122) / 74) * 0.96,
            clamp((dist - 24) / 26) * 0.50
          );
          const baseR = 0.35 + (edgeBias ** 1.2) * 2.20;
          const blushMix = smooth((y - 155) / 45) * 0.55;
          pieceDots[2].push({ x, y, baseR, dist, diag, col: mixRgb([255, 208, 20], [255, 194, 226], blushMix) });
        }
      }
      yield; // A complete grid column is a safe point to return to the browser.
    }
    hCtx.restore();
    return pieceDots;
  }
  const screens = new Map();
  function screenFor(compact, pause) {
    const step = compact ? 25 : 7.5;
    if (!screens.has(step)) screens.set(step, {columns:buildHalftone(step)});
    const screen = screens.get(step);
    while (!screen.dots && !pause?.()) {
      const next = screen.columns.next();
      if (next.done) screen.dots = next.value;
    }
    return screen.dots;
  }

  // Calculate the screen during a visible build, without painting a result.
  // An immediate finish (or a host without idle callbacks) uses the same
  // iterator synchronously. No timer or worker milestone gates the receipt.
  function prepareStage(host) {
    if (!window.requestIdleCallback || screens.get(7.5)?.dots) return;
    function prepare(deadline) {
      if (document.hidden || mode() !== 'full' || host.dataset.glyphState !== 'busy' || !stageEligible(host)) return;
      const until = performance.now() + 3;
      if (!screenFor(false, () => deadline.timeRemaining() < 1 || performance.now() >= until)) {
        window.requestIdleCallback(prepare);
      }
    }
    window.requestIdleCallback(prepare);
  }

  /* ========================================================================
     4. B1 TWIN-JAW SIDE CLAMP POSE & RENDERER
     ======================================================================== */
  function pose(t, fromPose = null) {
    t = Math.max(0, Math.min(T, t));
    const p0 = { x: 0, y: 0, rot: 0, px: PIVOTS[0][0], py: PIVOTS[0][1], sx: 1, sy: 1, alpha: 1, morph: null, morphAmt: 0 };
    const p1 = { x: 0, y: 0, rot: 0, px: PIVOTS[1][0], py: PIVOTS[1][1], sx: 1, sy: 1, alpha: 1, morph: null, morphAmt: 0 };
    const p2 = { x: 0, y: 0, rot: 0, px: SEAM_X, py: SEAM_Y, sx: 1, sy: 1, alpha: 1, morph: null, morphAmt: 0 };

    if (t < 430) {
      // 0-430 ms: copper disc drops from above and squashes (1.36 x 0.70) at centre.
      p0.alpha = 0; p1.alpha = 0;
      p0.x = SEAM_X - PIVOTS[0][0]; p0.y = SEAM_Y - PIVOTS[0][1]; p0.sx = 0.28; p0.sy = 0.28;
      p1.x = SEAM_X - PIVOTS[1][0]; p1.y = SEAM_Y - PIVOTS[1][1]; p1.sx = 0.28; p1.sy = 0.28;
      if (t < 210) {
        const dp = easeIn(t / 210);
        p2.y = lerp(-240, 0, dp);
        p2.sx = lerp(1, 0.86, dp);
        p2.sy = lerp(1, 1.18, dp);
      } else if (t < 260) {
        const sq = easeOut((t - 210) / 50);
        p2.sx = lerp(0.86, 1.36, sq);
        p2.sy = lerp(1.18, 0.70, sq);
      } else {
        const rb = springSolve((t - 260) / 170, 0.42, 16);
        p2.sx = lerp(1.36, 1, rb);
        p2.sy = lerp(0.70, 1, rb);
      }
      return [p0, p1, p2];
    }

    if (t < STAGE_FIT) {
      // 430-1180 ms: disc splits into 3 morphing shapes orbiting playfully into pre-cocked ±65u triad.
      const p = (t - 430) / (STAGE_FIT - 430);
      const env = Math.sin(Math.PI * Math.pow(p, 0.85));
      const settle = smooth((p - 0.56) / 0.44);
      const burst = easeOut(clamp(p / 0.22));
      const th = p * Math.PI * 2.1;
      const rx = 114 * env;
      const ry = 54 * env;

      const bOx = SEAM_X + Math.cos(th + Math.PI) * rx;
      const bOy = SEAM_Y + Math.sin(th + Math.PI) * ry;
      const tOx = SEAM_X + Math.cos(th) * rx;
      const tOy = SEAM_Y + Math.sin(th) * ry;
      const dOx = SEAM_X + Math.cos(th + Math.PI * 0.55) * (rx * 0.62);
      const dOy = SEAM_Y + Math.sin(th + Math.PI * 0.55) * (ry * 0.72);

      const bEndX = PIVOTS[0][0] - FIT_SPREAD, bEndY = PIVOTS[0][1];
      const tEndX = PIVOTS[1][0] + FIT_SPREAD, tEndY = PIVOTS[1][1];

      p0.x = lerp(bOx, bEndX, settle) - PIVOTS[0][0];
      p0.y = lerp(bOy, bEndY, settle) - PIVOTS[0][1];
      p0.rot = lerp(0.38 * Math.sin(th), -FIT_ROT, settle);
      const bScale = lerp(lerp(0.32, 0.78, burst), 1, settle);
      p0.sx = bScale * (1 + 0.09 * Math.sin(th * 2) * env);
      p0.sy = bScale / (1 + 0.09 * Math.sin(th * 2) * env);
      p0.morph = 'squircle';
      p0.morphAmt = 1 - smooth((p - 0.48) / 0.52);

      p1.x = lerp(tOx, tEndX, settle) - PIVOTS[1][0];
      p1.y = lerp(tOy, tEndY, settle) - PIVOTS[1][1];
      p1.rot = lerp(-0.36 * Math.sin(th), FIT_ROT, settle);
      const tScale = lerp(lerp(0.32, 0.78, burst), 1, settle);
      p1.sx = tScale * (1 + 0.09 * Math.cos(th * 2) * env);
      p1.sy = tScale / (1 + 0.09 * Math.cos(th * 2) * env);
      p1.morph = 'pill';
      p1.morphAmt = 1 - smooth((p - 0.48) / 0.52);

      p2.x = lerp(dOx, SEAM_X, settle) - SEAM_X;
      p2.y = lerp(dOy, SEAM_Y, settle) - SEAM_Y;
      p2.sx = lerp(lerp(1, 0.84, burst) * (1 + 0.12 * env), 1, settle);
      p2.sy = lerp(lerp(1, 0.84, burst) / (1 + 0.12 * env), 1, settle);
      return [p0, p1, p2];
    }

    if (t < 1500) {
      // 1180-1500 ms: disc seats at centre; blue draws left (-108u, -5.5°), teal draws right (+108u, +5.5°).
      const p = easeOut((t - STAGE_FIT) / (1500 - STAGE_FIT));
      if (fromPose) {
        const targets = [
          { x: -JAW_SPREAD, y: 0, rot: -JAW_ROT },
          { x: JAW_SPREAD, y: 0, rot: JAW_ROT },
          { x: 0, y: 0, rot: 0 },
        ];
        const out = [p0, p1, p2];
        const unwind = 1 - smooth(p / 0.72);
        for (let i = 0; i < 3; i++) {
          const src = fromPose[i], dst = targets[i], cur = out[i];
          if (src?.docked) {
            cur.x = lerp(src.x, dst.x, p);
            cur.y = lerp(src.y, dst.y, p);
            cur.rot = lerp(src.rot, dst.rot, p);
            cur.sx = lerp(src.sx ?? 1, 1, p);
            cur.sy = lerp(src.sy ?? 1, 1, p);
            if (i < 2 && src.morph && (src.morphAmt ?? 0) > 0.002) {
              cur.morph = src.morph;
              cur.morphAmt = src.morphAmt * unwind;
            }
          } else {
            const entryX = i === 0 ? -(JAW_SPREAD + 28) : i === 1 ? JAW_SPREAD + 28 : 0;
            const entryY = i === 2 ? 64 : -22;
            const entryRot = i === 0 ? -0.18 : i === 1 ? 0.18 : 0;
            const sc = lerp(0.08, 1, easeOut(clamp(p / 0.85)));
            cur.x = lerp(entryX, dst.x, p);
            cur.y = lerp(entryY, dst.y, p);
            cur.rot = lerp(entryRot, dst.rot, p);
            cur.sx = sc;
            cur.sy = sc;
          }
        }
        return out;
      }
      p0.x = lerp(-FIT_SPREAD, -JAW_SPREAD, p);
      p0.rot = lerp(-FIT_ROT, -JAW_ROT, p);
      p1.x = lerp(FIT_SPREAD, JAW_SPREAD, p);
      p1.rot = lerp(FIT_ROT, JAW_ROT, p);
      return [p0, p1, p2];
    }

    if (t < 1575) {
      // 1500-1575 ms: 75 ms anticipation cock (±10u extra pull-back).
      const p = smooth((t - 1500) / 75);
      p0.x = lerp(-JAW_SPREAD, -(JAW_SPREAD + JAW_EXTRA), p);
      p0.rot = lerp(-JAW_ROT, -6.1 * Math.PI / 180, p);
      p1.x = lerp(JAW_SPREAD, JAW_SPREAD + JAW_EXTRA, p);
      p1.rot = lerp(JAW_ROT, 6.1 * Math.PI / 180, p);
      return [p0, p1, p2];
    }

    if (t < IMPACT) {
      // 1575-1670 ms: 95 ms accelerating easeIn inward twin-jaw side clamp overshooting +6u/-6u, pinching disc 0.76 x 1.28.
      const p = (t - 1575) / (IMPACT - 1575);
      const c = easeIn(p);
      p0.x = lerp(-(JAW_SPREAD + JAW_EXTRA), 6, c);
      p0.rot = lerp(-6.1 * Math.PI / 180, 0, c);
      p1.x = lerp(JAW_SPREAD + JAW_EXTRA, -6, c);
      p1.rot = lerp(6.1 * Math.PI / 180, 0, c);
      const pinch = clamp((p - 0.25) / 0.65);
      p2.sx = lerp(1, 0.76, pinch);
      p2.sy = lerp(1, 1.28, pinch);
      return [p0, p1, p2];
    }

    // 1670-2200 ms: 24 ms hitstop, outward recoil (-3.5u/+3.5u) & spring lock home.
    const age = t - IMPACT;
    if (age < 24) {
      p0.x = 6; p1.x = -6;
      p2.sx = 0.76; p2.sy = 1.28;
      return [p0, p1, p2];
    }
    const after = age - 24;
    if (after < 75) {
      const rp = easeOut(after / 75);
      p0.x = lerp(6, -3.5, rp);
      p1.x = lerp(-6, 3.5, rp);
    } else {
      const sp = springSolve(clamp((after - 75) / 310), 0.48, 15);
      p0.x = lerp(-3.5, 0, sp);
      p1.x = lerp(3.5, 0, sp);
    }
    const dp = springSolve(clamp(after / 340), 0.38, 16);
    p2.sx = lerp(0.76, 1, dp);
    p2.sy = lerp(1.28, 1, dp);
    return [p0, p1, p2];
  }

  function createPieceGradient(c, i, light) {
    if (i === 0) {
      const g = c.createLinearGradient(15, 0, 175, 260);
      if (light) {
        g.addColorStop(0.00, '#2464E0'); g.addColorStop(0.36, '#1849C6');
        g.addColorStop(0.72, '#2B35A8'); g.addColorStop(1.00, '#7A2CC7');
      } else {
        g.addColorStop(0.00, '#1D56D8'); g.addColorStop(0.34, '#0D2B8A');
        g.addColorStop(0.70, '#1C228E'); g.addColorStop(1.00, '#6B22B8');
      }
      return g;
    }
    if (i === 1) {
      const g = c.createLinearGradient(225, 0, 385, 260);
      if (light) {
        g.addColorStop(0.00, '#0D9A80'); g.addColorStop(0.38, '#066946');
        g.addColorStop(0.74, '#0A7A4A'); g.addColorStop(1.00, '#3C9E2C');
      } else {
        g.addColorStop(0.00, '#098B78'); g.addColorStop(0.36, '#044732');
        g.addColorStop(0.72, '#076140'); g.addColorStop(1.00, '#3D8F22');
      }
      return g;
    }
    const g = c.createRadialGradient(184, 124, 6, 202, 146, 56);
    if (light) {
      g.addColorStop(0.00, '#FF8C1A'); g.addColorStop(0.40, '#D44800');
      g.addColorStop(0.82, '#B53500'); g.addColorStop(1.00, '#CC4200');
    } else {
      g.addColorStop(0.00, '#F58216'); g.addColorStop(0.38, '#C93B00');
      g.addColorStop(0.82, '#9E2600'); g.addColorStop(1.00, '#BD3500');
    }
    return g;
  }

  function createRimGradient(c, i) {
    if (i === 0) {
      const g = c.createLinearGradient(0, 0, 180, 260);
      g.addColorStop(0, '#69C9FF'); g.addColorStop(0.5, '#2B7FFF'); g.addColorStop(1, '#D85BFF');
      return g;
    }
    if (i === 1) {
      const g = c.createLinearGradient(210, 0, 395, 260);
      g.addColorStop(0, '#38E2E8'); g.addColorStop(0.55, '#00C868'); g.addColorStop(1, '#E2FF54');
      return g;
    }
    const g = c.createLinearGradient(160, 100, 245, 195);
    g.addColorStop(0, '#FFC2E2'); g.addColorStop(0.5, '#FFD014'); g.addColorStop(1, '#FF6A00');
    return g;
  }

  const gradientCache = new WeakMap();
  function contextGradients(c) {
    let entry = gradientCache.get(c);
    if (!entry) {
      entry = { light: [null, null, null], dark: [null, null, null], rim: [null, null, null] };
      gradientCache.set(c, entry);
    }
    return entry;
  }
  function getPieceGradient(c, i, light) {
    const bucket = light ? contextGradients(c).light : contextGradients(c).dark;
    return bucket[i] || (bucket[i] = createPieceGradient(c, i, light));
  }
  function getRimGradient(c, i) {
    const bucket = contextGradients(c).rim;
    return bucket[i] || (bucket[i] = createRimGradient(c, i));
  }

  function drawAuras(c, gain, light, waveTime, age) {
    if (gain <= 0.004) return;
    const breathe = 1 + 0.05 * Math.sin(waveTime * 2.1);
    c.save();
    c.globalCompositeOperation = light ? 'source-over' : 'lighter';
    const alphaScale = light ? 0.30 : 0.72;

    const auras = [
      { x: 92,  y: 70,  r: 175 * breathe, stops: [[0, [43, 127, 255], 0.55], [0.55, [43, 127, 255], 0.16], [1, [43, 127, 255], 0]] },
      { x: 95,  y: 235, r: 165 * breathe, stops: [[0, [215, 62, 232], 0.58], [0.52, [158, 75, 255], 0.20], [1, [158, 75, 255], 0]] },
      { x: 202, y: 185, r: 135 * breathe, stops: [[0, [255, 138, 0], 0.58], [0.5, [255, 93, 143], 0.18], [1, [255, 138, 0], 0]] },
      { x: 292, y: 78,  r: 168 * breathe, stops: [[0, [0, 212, 138], 0.52], [0.55, [56, 226, 232], 0.15], [1, [0, 212, 138], 0]] },
      { x: 348, y: 232, r: 150 * breathe, stops: [[0, [217, 255, 77], 0.52], [0.55, [0, 212, 138], 0.16], [1, [217, 255, 77], 0]] }
    ];

    for (const a of auras) {
      const g = c.createRadialGradient(a.x, a.y, 4, a.x, a.y, a.r);
      for (const [stop, rgb, op] of a.stops) {
        g.addColorStop(stop, rgbCss(rgb, op * alphaScale * gain));
      }
      c.fillStyle = g;
      c.beginPath();
      c.arc(a.x, a.y, a.r, 0, Math.PI * 2);
      c.fill();
    }

    if (age >= 0 && age < 720) {
      const bridgeFlash = smooth(age / 75) * (1 - smooth((age - 140) / 560));
      if (bridgeFlash > 0.004) {
        c.save();
        c.translate(202, 222);
        c.scale(1.55, 0.55);
        const bgGrad = c.createRadialGradient(0, 0, 2, 0, 0, 72);
        const op = bridgeFlash * (light ? 0.38 : 0.80) * gain;
        bgGrad.addColorStop(0.00, rgbCss([255, 198, 92], op));
        bgGrad.addColorStop(0.42, rgbCss([255, 120, 48], op * 0.68));
        bgGrad.addColorStop(0.75, rgbCss([255, 93, 143], op * 0.30));
        bgGrad.addColorStop(1.00, rgbCss([255, 93, 143], 0));
        c.fillStyle = bgGrad;
        c.beginPath();
        c.arc(0, 0, 72, 0, Math.PI * 2);
        c.fill();
        c.restore();
      }
    }
    c.restore();
  }

  function drawRippleAndSparks(c, age, gain, stageSuccess, showRipple, showSparks) {
    if (age < 0) return;
    if (showRipple && age < 520) {
      const p = clamp(age / 520), e = easeOut(p);
      const r = 56 + e * 145;
      const lw = 11 * Math.pow(1 - p, 0.65);
      const op = Math.pow(1 - p, 1.45) * 0.85 * Math.max(0.25, gain);
      if (op > 0.005 && lw > 0.2) {
        c.save();
        c.strokeStyle = rgbCss(stageSuccess ? SUCCESS_RING_RGB : BRAND_RING_RGB, op);
        c.lineWidth = lw;
        c.beginPath();
        c.arc(SEAM_X, SEAM_Y, r, 0, Math.PI * 2);
        c.stroke();
        c.restore();
      }
    }
    if (!showSparks || age >= 540) return;
    const sec = age / 1000;
    c.save();
    for (let i = 0; i < SPARKS.length; i++) {
      const s = SPARKS[i];
      if (age >= s.life) continue;
      const p = age / s.life;
      const drag = 1 - 0.34 * p;
      const x = SEAM_X + Math.cos(s.ang) * (26 + s.speed * sec * drag);
      const y = SEAM_Y + Math.sin(s.ang) * (26 + s.speed * sec * drag) - 24 * p + 128 * sec * sec;
      const sc = p < 0.2 ? lerp(0.45, 1.15, p / 0.2) : lerp(1.15, 0.15, (p - 0.2) / 0.8);
      const op = (1 - p * p) * Math.max(0.35, gain);
      if (op <= 0.01) continue;
      c.save();
      c.translate(x, y);
      c.rotate(s.ang + s.spin * p);
      c.scale(sc, sc);
      c.fillStyle = rgbCss(s.col, clamp(op));
      const sz = s.size;
      if (s.kind === 'circle') {
        c.beginPath(); c.arc(0, 0, sz * 0.5, 0, Math.PI * 2); c.fill();
      } else if (s.kind === 'pill') {
        const w = sz * 1.35, h = sz * 0.52, r = h * 0.5;
        c.beginPath();
        c.roundRect(-w * 0.5, -h * 0.5, w, h, r);
        c.fill();
      } else {
        const h = sz * 0.56;
        c.beginPath();
        c.moveTo(0, -h); c.lineTo(h, 0); c.lineTo(0, h); c.lineTo(-h, 0);
        c.closePath(); c.fill();
      }
      c.restore();
    }
    c.restore();
  }

  function draw(c, {w = 680, h = 410, t = T, liveSec = 0, scale = 0.94,
                    bgColor = null, light = false, compact = false, gain = 1,
                    useHalftone = true, showAuras = true, auraMask = false, showRipple = false,
                    showSparks = false, stageSuccess = false, focus = 0, fromPose = null,
                    DPR = c.canvas.width / w} = {}) {
    const pieceDots = screenFor(compact);
    const dotGain = compact ? 25 / 7.5 : 1;
    const rimGain = compact ? 2.2 : 1;
    c.save();
    c.setTransform(DPR, 0, 0, DPR, 0, 0);
    if (bgColor) {
      c.fillStyle = bgColor;
      c.fillRect(0, 0, w, h);
    } else c.clearRect(0, 0, w, h);

    const age = t - IMPACT;
    const pos = pose(t, fromPose);
    const aiGain = useHalftone && age >= 0 ? smooth(age / 140) * gain : 0;

    // Whole-mark punch: peak 1.10 at impact, spring settle back to 1.00.
    const punch = age < 0 ? 0
                : age < 24 ? 0.10 * easeOut(Math.max(0.45, age / 24))
                : 0.10 * (1 - springSolve(clamp((age - 24) / 320), 0.48, 15));

    // Only the opt-in Settings close-up moves the camera towards the disc.
    scale *= Math.pow(2.65, focus);
    c.translate(w / 2 - focus * scale * 4.385, h / 2 - focus * scale * 16);
    c.scale(scale * (1 + punch), scale * (1 + punch));
    c.translate(-197.615, -130);

    const waveTime = (Math.max(0, age) / 1000) + liveSec;

    if (showAuras && aiGain > 0.005) {
      drawAuras(c, aiGain, light, waveTime, age);
      if (auraMask) {
        c.save();
        c.setTransform(DPR, 0, 0, DPR, 0, 0);
        c.globalCompositeOperation = 'destination-in';
        c.translate(w / 2, h / 2);
        c.scale(w / 2, h / 2);
        const mask = c.createRadialGradient(0, 0, 0.56, 0, 0, 0.98);
        mask.addColorStop(0, 'rgba(0,0,0,1)');
        mask.addColorStop(1, 'rgba(0,0,0,0)');
        c.fillStyle = mask;
        c.fillRect(-1, -1, 2, 2);
        c.restore();
      }
    }
    if (!compact && age >= 0 && (showRipple || showSparks)) {
      drawRippleAndSparks(c, age, gain, stageSuccess, showRipple, showSparks);
    }

    for (let i = 0; i < 3; i++) {
      const tf = pos[i];
      if (tf.alpha <= 0.004) continue;
      c.save();
      c.globalAlpha = tf.alpha;
      c.translate(tf.x, tf.y);
      c.translate(tf.px, tf.py);
      if (tf.rot !== 0) c.rotate(tf.rot);
      if (tf.sx !== 1 || tf.sy !== 1) c.scale(tf.sx, tf.sy);
      c.translate(-tf.px, -tf.py);

      if (i < 2 && tf.morph && tf.morphAmt > 0.002) {
        drawMorphShape(c, i, tf.morph, tf.morphAmt, rgbCss(BASE_RGB[i]));
        c.restore();
        continue;
      }

      // Base flat fill
      c.fillStyle = rgbCss(BASE_RGB[i]);
      c.fill(P[i]);

      if (aiGain > 0.005) {
        c.save();
        c.clip(P[i]);

        c.globalAlpha = aiGain;
        c.fillStyle = getPieceGradient(c, i, light);
        c.fill(P[i]);

        // Masked 26-degree halftone dots
        const dots = pieceDots[i];
        const seamFront = age * 0.68;
        c.save();
        c.globalCompositeOperation = light ? 'source-over' : 'lighter';
        for (let k = 0; k < dots.length; k++) {
          const d = dots[k];
          const seamReveal = smooth((seamFront - (d.dist - 36)) / 62);
          if (seamReveal <= 0.004) continue;
          const phase = d.dist * 0.052 - waveTime * 4.4 + d.diag * 1.15;
          const pulse = 0.5 + 0.5 * Math.sin(phase);
          let impactBoost = 0;
          if (age >= 0 && age < 680) {
            const delta = Math.abs(d.dist - seamFront);
            impactBoost = Math.max(0, 1 - delta / 68) * (1 - age / 680) * 0.45;
          }
          const r = dotGain * Math.min(3.35, d.baseR * (0.64 + 0.42 * pulse + impactBoost) * seamReveal);
          if (r < 0.28) continue;
          const dotCol = light ? mixRgb(d.col, [255, 255, 255], 0.26) : d.col;
          const alpha = (light ? 0.92 : 0.94) * (0.58 + 0.42 * pulse + impactBoost * 0.35) * seamReveal * aiGain;
          c.fillStyle = rgbCss(dotCol, clamp(alpha));
          c.beginPath();
          c.arc(d.x, d.y, r, 0, Math.PI * 2);
          c.fill();
        }
        c.restore();

        c.globalAlpha = 0.22 * aiGain;
        c.strokeStyle = '#FFFFFF';
        c.lineWidth = rimGain * 3.0;
        c.stroke(P[i]);
        c.restore();

        // Double-stroke specular rim
        c.save();
        c.strokeStyle = getRimGradient(c, i);
        c.lineJoin = 'round';
        c.globalAlpha = (light ? 0.18 : 0.26) * aiGain;
        c.lineWidth = rimGain * 6.5;
        c.stroke(P[i]);
        c.globalAlpha = aiGain;
        c.lineWidth = rimGain * 2.2;
        c.stroke(P[i]);
        c.restore();
      }

      c.restore();
    }

    c.restore();
  }

  const mounts = new WeakMap();
  const root = document.documentElement;
  const still = matchMedia('(prefers-reduced-motion: reduce), (forced-colors: active)');
  const mode = () => {
    if (still.matches || root.dataset.palette === 'contrast' || root.dataset.motionMode === 'off') return 'off';
    if (root.dataset.motionMode === 'calm') return 'calm';
    return window.AtelierMotionPolicy?.mode?.() || root.dataset.motionMode || 'full';
  };

  // Use the existing .studio-brand, or an empty host with a mark-sized box.
  function mount(host) {
    if (!host) return;
    if (mounts.has(host)) return mounts.get(host);
    const mark = host.querySelector(':scope > img');
    const canvas = document.createElement('canvas');
    const context = canvas.getContext('2d');
    if (!context) return;
    canvas.className = 'north-star-replay';
    canvas.setAttribute('aria-hidden', 'true');
    canvas.style.cssText = 'position:absolute;display:none;pointer-events:none;max-width:none';
    const saved = ['role', 'tabindex', 'aria-label', 'title'].map(name => [name, host.getAttribute(name)]);
    const was = {cursor: host.style.cursor, position: host.style.position};
    if (getComputedStyle(host).position === 'static') host.style.position = 'relative';
    function restoreSemantics() {
      host.style.cursor = was.cursor;
      for (const [attr,v] of saved) v === null ? host.removeAttribute(attr) : host.setAttribute(attr, v);
    }
    function syncMotion() {
      if (mode() === 'off') {
        stop();
        restoreSemantics();
        return;
      }
      host.style.cursor = 'pointer';
      host.title = 'Replay the Atelier mark';
      host.setAttribute('role', 'button');
      host.setAttribute('aria-label', 'Atelier. Replay logo assembly');
      host.tabIndex = 0;
    }
    host.append(canvas);
    const signal = new AbortController();
    const options = { signal: signal.signal };
    let frame = 0, time = 0, active = false, size, ready = false;

    function measure() {
      const h = parseFloat(getComputedStyle(mark || host).height) || 32;
      const w = parseFloat(getComputedStyle(mark || host).width) || h * 395.23 / 260;
      const scale = Math.min(h / 260, w / 395.23);
      const W = Math.ceil(680 * scale), H = Math.ceil(520 * scale);
      const DPR = Math.min(2, window.devicePixelRatio || 1);
      canvas.width = W * DPR;
      canvas.height = H * DPR;
      const x = (mark ? mark.offsetLeft : 0) + (w - W) / 2;
      const y = (mark ? mark.offsetTop : 0) + (h - H) / 2;
      Object.assign(canvas.style, {left:x+'px',top:y+'px',width:W+'px',height:H+'px'});
      size = { w: W, h: H, scale, compact: h < 64, DPR };
    }

    function paint(t, gain) {
      if (!size) measure();
      draw(context, { ...size, t, gain, light: (root.dataset.glyphSurface || root.dataset.theme) === 'light' });
    }

    function stop() {
      cancelAnimationFrame(frame);
      active = false;
      time = 0;
      if (mark) {
        if (ready) mark.style.opacity = '';
        canvas.style.display = 'none';
      } else {
        canvas.style.display = 'block';
        paint(T, 0);
      }
      ready = false;
    }

    function play() {
      if (signal.signal.aborted || document.hidden || !host.isConnected) return;
      const level = mode();
      if (level === 'off') return stop();
      // The app's own one-shot entrance may still hold the image at launch.
      window.AtelierLogoEntranceUI?.destroy?.();
      const restart = active && level === 'full' ? time : 0;
      const rewind = 105 * Math.min(1, restart / 380);
      cancelAnimationFrame(frame);
      measure();
      canvas.style.display = 'block';
      if (mark) mark.style.opacity = '0';
      ready = active = true;
      const start = performance.now();
      function tick(now) {
        if (!active || document.hidden || !host.isConnected || mode() !== level) return stop();
        const elapsed = Math.max(0, now - start);
        if (level === 'calm') {
          // A single change in chroma at the seated pose, no travelling screen.
          if (elapsed >= 320) return stop();
          paint(T, 0.56 * smooth(elapsed / 80) * (1 - smooth((elapsed - 90) / 230)));
        } else {
          time = elapsed < rewind ? restart * (1 - smooth(elapsed / rewind)) : elapsed - rewind;
          if (time >= T) return stop();
          // Return to the app's original flat vector and stop drawing at rest.
          paint(time, gainAt(time));
        }
        frame = requestAnimationFrame(tick);
      }
      tick(start);
    }

    function destroy() {
      stop();
      signal.abort();
      resize.disconnect();
      policy.disconnect();
      canvas.remove();
      host.style.position = was.position;
      restoreSemantics();
      mounts.delete(host);
    }

    const resize = new ResizeObserver(() => {
      if (active || !mark) {
        measure();
        if (!active) paint(T, 0);
      }
    });
    resize.observe(host);
    host.addEventListener('click', play, options);
    host.addEventListener('keydown', e => {
      if (e.key === 'Escape' && active) { e.preventDefault(); e.stopPropagation(); stop(); return; }
      if (host.tagName !== 'BUTTON' && (e.key === 'Enter' || e.key === ' ')) {
        e.preventDefault();
        if (!e.repeat) play();
      }
    }, options);
    document.addEventListener('visibilitychange', () => { if (document.hidden) stop(); }, options);
    // Remove the replay action in the same turn as the dial, including native Settings.
    window.addEventListener('atelier:preferences', syncMotion, options);
    const policy = new MutationObserver(syncMotion);
    policy.observe(root, {attributes:true, attributeFilter:['data-palette', 'data-motion-mode']});
    still.addEventListener('change', syncMotion, options);
    window.addEventListener('pagehide', destroy, {once:true, signal:signal.signal});
    syncMotion();
    const api = Object.freeze({play, stop, destroy});
    mounts.set(host, api);
    if (!mark) stop();
    return api;
  }

  const stageKinds = ['texture', 'mesh', 'material'];
  // Pre-cocked ±65u triad matching B1 pose(1180). Both SVG and Canvas share this exact pose.
  function stageFitPiece(kind) {
    const id = stageKinds.indexOf(kind);
    if (id < 0) return null;
    const ns = 'http://www.w3.org/2000/svg', tf = pose(STAGE_FIT)[id];
    const group = document.createElementNS(ns, 'g');
    group.setAttribute('transform', 'translate(220 155) scale(.78) translate(-197.615 -130)');
    const spring = document.createElementNS(ns, 'g');
    spring.setAttribute('data-relay-spring', '');
    const dance = document.createElementNS(ns, 'g');
    dance.setAttribute('data-relay-dance', '');
    const shape = document.createElementNS(ns, id < 2 ? 'path' : 'circle');
    shape.setAttribute('class', 'export-relay-piece');
    shape.setAttribute('fill', rgbCss(BASE_RGB[id]));
    shape.setAttribute('transform', 'translate(' + tf.x + ' ' + tf.y + ') rotate(' +
      (tf.rot * 180 / Math.PI) + ' ' + tf.px + ' ' + tf.py + ')');
    if (id < 2) {
      shape.setAttribute('d', SVG_PATHS[id]);
    } else {
      shape.setAttribute('r', '50');
      shape.setAttribute('cx', SEAM_X);
      shape.setAttribute('cy', SEAM_Y);
    }
    dance.append(shape);
    spring.append(dance);
    group.append(spring);
    return group;
  }
  function stageMorphPath(kind, morph, morphAmt) {
    const id = stageKinds.indexOf(kind);
    if (id < 0 || id > 1) return null;
    return morphPathData(id, morph, morphAmt);
  }
  function stageFitPose(kind) {
    const id = stageKinds.indexOf(kind);
    if (id < 0) return null;
    const tf = pose(STAGE_FIT)[id];
    return {x: tf.x, y: tf.y, rot: tf.rot * 180 / Math.PI, px: tf.px, py: tf.py};
  }

  // One playhead drives the pose, screen, light and camera, including manual seeks.
  function drawPreview(context, t, closeUp) {
    const focus = closeUp ? smooth((t - 1180) / 420) * (1 - smooth((t - 1960) / 240)) : 0;
    draw(context, {w:660, h:378, t, focus, scale:.78 + .08 * smooth((t - 430) / 750),
      gain:gainAt(t),
      auraMask:true,
      showRipple:true,
      showSparks:true,
      stageSuccess:false,
      light:(root.dataset.glyphSurface || root.dataset.theme) === 'light'});
  }

  // Paint on the same stage as the settled SVG. The receipt's controls and live
  // text are not coupled to the renderer and stay available from the first frame.
  function stageEligible(host) {
    if (!host?.isConnected || host.dataset.glyphTier !== 'stage') return false;
    const {width,height} = host.getBoundingClientRect();
    return width >= 96 && height >= 96;
  }
  function playStage(host, {contacts = [], stageSuccess = true, fromPose = null} = {}) {
    if (!stageEligible(host) || mode() !== 'full' || document.hidden) return null;
    const canvas = document.createElement('canvas');
    // Only the small, one-shot receipt surface needs a software backing
    // hint. On a cold WebView2 the first gradients and clipped dots otherwise
    // stall presentation at contact. Keep the reference drawing unchanged.
    const context = canvas.getContext('2d', {willReadFrequently:true});
    if (!context) return null;
    canvas.className = 'north-star-stage';
    canvas.setAttribute('aria-hidden', 'true');
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = STAGE_W * dpr;
    canvas.height = STAGE_H * dpr;
    host.append(canvas);
    host.dataset.northStar = 'playing';
    // Once success is confirmed, fit the full opaque mark even when only
    // one kind travelled. Missing kinds never make a catch-up flight.
    const offset = contacts.some(kind => stageKinds.includes(kind)) ? STAGE_FIT : 0;
    const liveFrom = offset && Array.isArray(fromPose) && fromPose.length === 3 ? fromPose : null;
    host.dataset.northStarBeat = offset ? 'fitting' : 'assembly';
    const control = new AbortController();
    const options = {signal: control.signal};
    let frame = 0;
    const stop = () => {
      cancelAnimationFrame(frame);
      frame = 0;
      control.abort();
      policyObs.disconnect();
      canvas.remove();
      delete host.dataset.northStar;
      delete host.dataset.northStarBeat;
    };
    const policy = () => { if (mode() !== 'full' || document.hidden) stop(); };
    const policyObs = new MutationObserver(policy);
    policyObs.observe(root, {attributes:true, attributeFilter:['data-palette', 'data-motion-mode']});
    still.addEventListener('change', policy, options);
    document.addEventListener('visibilitychange', policy, options);
    window.addEventListener('atelier:preferences', policy, options);
    window.addEventListener('pagehide', stop, options);
    const start = performance.now();
    let previous = offset;
    function tick(now) {
      const elapsed = offset + Math.max(0, now - start);
      if (elapsed >= T || !stageEligible(host) || mode() !== 'full' || document.hidden) return stop();
      // Sample contact and the full screen in order, even across a missed
      // frame. The next frame rejoins the same clock and never extends T.
      const contact = previous < IMPACT && elapsed >= IMPACT;
      const t = contact ? IMPACT
        : previous < SCREEN && elapsed >= SCREEN ? SCREEN : elapsed;
      previous = t;
      if (contact) {
        if (offset) host.dataset.northStarBeat = 'contact';
        if (stageSuccess) window.AtelierFoley?.click?.();
      }
      draw(context, {w:STAGE_W, h:STAGE_H, DPR:dpr, scale:.78, t,
        gain:gainAt(t),
        showRipple:Boolean(stageSuccess),
        showSparks:Boolean(stageSuccess),
        stageSuccess:Boolean(stageSuccess),
        fromPose:liveFrom,
        light:(root.dataset.glyphSurface || root.dataset.theme) === 'light'});
      frame = requestAnimationFrame(tick);
    }
    try { tick(start); } catch (_) { stop(); return null; }
    return stop;
  }

  // True Pixel Boot (1A): non-blocking centre-stage B1 Twin-Jaw Side Clamp overlay.
  let activeBootStop = null;
  function playBoot({preview = false, onDone} = {}) {
    let told = false;
    const notify = (cancelled = false) => { if (!told) { told = true; onDone?.({cancelled}); } };
    if (document.hidden || mode() !== 'full' || (!preview && document.querySelector('#setup-overlay.active'))) {
      notify(true);
      return () => {};
    }
    if (activeBootStop) activeBootStop();
    const overlay = document.createElement('div');
    overlay.id = 'atelier-boot-stage';
    overlay.dataset.bootMode = preview ? 'preview' : 'launch';
    overlay.setAttribute('aria-hidden', 'true');
    const canvas = document.createElement('canvas');
    canvas.className = 'atelier-boot-canvas';
    const context = canvas.getContext('2d');
    if (!context) { notify(true); return () => {}; }
    overlay.append(canvas);
    root.setAttribute('data-boot-active', '');
    document.body.append(overlay);

    let frame = 0, dissolveTimer = 0, dissolveAnim = null, active = true, clicked = false;
    let size = null;
    const control = new AbortController();
    const options = {signal: control.signal};
    const captureOpts = {signal: control.signal, capture: true, passive: true};

    function measure() {
      const vw = Math.max(240, window.innerWidth || 960);
      const vh = Math.max(180, window.innerHeight || 640);
      const w = vw;
      const h = vh;
      const scale = Math.min(Math.min(vw * 0.76, 720) / 680, Math.min(vh * 0.60, 420) / 420);
      const DPR = Math.min(2, window.devicePixelRatio || 1);
      canvas.width = Math.round(w * DPR);
      canvas.height = Math.round(h * DPR);
      canvas.style.width = w + 'px';
      canvas.style.height = h + 'px';
      size = {w, h, scale, DPR};
    }

    function teardown(cancelled = true) {
      if (!active) return;
      active = false;
      cancelAnimationFrame(frame);
      frame = 0;
      clearTimeout(dissolveTimer);
      dissolveTimer = 0;
      try { dissolveAnim?.cancel(); } catch (_) {}
      dissolveAnim = null;
      control.abort();
      policyObs.disconnect();
      setupObs?.disconnect();
      overlay.remove();
      root.removeAttribute('data-boot-active');
      if (activeBootStop === teardown) activeBootStop = null;
      window.dispatchEvent(new Event('atelier:boot-done'));
      notify(cancelled);
    }

    function dissolve() {
      if (!active) return;
      cancelAnimationFrame(frame);
      frame = 0;
      overlay.setAttribute('data-boot-dissolving', '');
      if (typeof overlay.animate === 'function' && mode() === 'full' && !document.hidden) {
        try {
          dissolveAnim = overlay.animate([
            {opacity: 1, transform: 'scale(1)'},
            {opacity: 0, transform: 'scale(1.03)'},
          ], {duration: 180, easing: 'cubic-bezier(0.16, 1, 0.3, 1)', fill: 'forwards'});
          const complete = () => teardown(false);
          dissolveAnim.finished.then(complete, complete);
          dissolveTimer = setTimeout(complete, 240);
          return;
        } catch (_) {}
      }
      teardown(false);
    }

    const policy = () => { if (mode() !== 'full' || document.hidden) teardown(); };
    const policyObs = new MutationObserver(policy);
    policyObs.observe(root, {attributes: true, attributeFilter: ['data-palette', 'data-motion-mode']});
    const overlayEls = !preview
      ? [...document.querySelectorAll('#setup-overlay, #viewport-overlay, #material-overlay, #repatch-overlay, #export-review-overlay, #project-overlay, #command-overlay, #changelog-overlay, #texopt-overlay, #curve-overlay, #vfx-overlay, #mod-open-overlay')]
      : [];
    const setupObs = overlayEls.length ? new MutationObserver(() => {
      if (overlayEls.some(el => el.classList.contains('active'))) teardown();
    }) : null;
    for (const el of overlayEls) setupObs.observe(el, {attributes: true, attributeFilter: ['class']});

    const cancelBoot = () => teardown(true);
    still.addEventListener('change', policy, options);
    document.addEventListener('visibilitychange', policy, options);
    window.addEventListener('atelier:preferences', policy, options);
    window.addEventListener('pagehide', cancelBoot, options);
    window.addEventListener('pointerdown', cancelBoot, captureOpts);
    window.addEventListener('click', cancelBoot, captureOpts);
    window.addEventListener('keydown', cancelBoot, captureOpts);
    window.addEventListener('wheel', cancelBoot, captureOpts);
    window.addEventListener('resize', measure, options);

    activeBootStop = teardown;
    measure();
    const start = performance.now();
    let previous = 0;
    function tick(now) {
      if (!active) return;
      if (mode() !== 'full' || document.hidden || overlayEls.some(el => el.classList.contains('active'))) {
        return teardown();
      }
      const elapsed = Math.max(0, now - start);
      if (elapsed >= T) return dissolve();
      const t = previous < IMPACT && elapsed >= IMPACT ? IMPACT
        : previous < SCREEN && elapsed >= SCREEN ? SCREEN : elapsed;
      previous = t;
      if (!clicked && t >= IMPACT) {
        clicked = true;
        window.AtelierFoley?.click?.();
      }
      draw(context, {
        ...size,
        t,
        gain: gainAt(t),
        showRipple: true,
        showSparks: true,
        stageSuccess: false,
        light: (root.dataset.glyphSurface || root.dataset.theme) === 'light',
      });
      frame = requestAnimationFrame(tick);
    }
    try { tick(start); } catch (_) { teardown(); return () => {}; }
    return teardown;
  }

  window.AtelierNorthStar = Object.freeze({
    mount, prepareStage, playStage, playBoot, stageFitPiece, stageMorphPath, stageFitPose, stageEligible,
    mode, drawPreview, duration: T, impactMs: IMPACT, screenMs: SCREEN,
  });
  window.AtelierNorthStar.mount(document.querySelector('#topbar .studio-brand'));
})();
