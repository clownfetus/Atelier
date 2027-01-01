// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
/* 4-phase Pixel morph-shrink, parabolic Bezier arc, top-layer host, and concurrent cascade flights. */
(() => {
  'use strict';
  const systemOff = matchMedia('(prefers-reduced-motion: reduce), (forced-colors: active)');
  const MAX_CONCURRENT = 3;
  const activePool = new Set();
  const cascadeTimers = new Set();

  const enabled = () => {
    if (document.hidden || systemOff.matches) return false;
    if (document.documentElement?.dataset?.palette === 'contrast') return false;
    if (window.AtelierMotion?.isExpressive) return window.AtelierMotion.isExpressive();
    return (window.AtelierNorthContinuity ? window.AtelierNorthContinuity.mode() === 'full'
      : window.AtelierMotionPolicy?.mode?.() === 'full');
  };

  function stop() {
    for (const id of [...cascadeTimers]) clearTimeout(id);
    cascadeTimers.clear();
    for (const cancel of [...activePool]) cancel();
    activePool.clear();
    window.AtelierMotion?.sparks?.clear?.();
  }

  function resolveHost(explicitHost) {
    if (explicitHost?.isConnected) return explicitHost;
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

  function pieceColour(piece) {
    if (piece === 'texture') return 'var(--atelier-texture, #4F80CC)';
    if (piece === 'mesh') return 'var(--atelier-mesh, #45AB91)';
    if (piece === 'material') return 'var(--atelier-material, #EB9A72)';
    if (piece === 'vfx' || piece === 'curve') return 'var(--atelier-vfx, var(--studio-emblem-vfx, #A95199))';
    if (piece === 'audio') return 'var(--atelier-audio, #AA98E8)';
    return 'var(--acc, #69C9FF)';
  }

  function visiblePoint(node, {clip = []} = {}) {
    if (!node?.isConnected || !node.getClientRects().length || node.closest('[hidden]')) return null;
    const style = getComputedStyle(node);
    if (style.visibility !== 'visible' || Number(style.opacity) === 0) return null;
    const rect = node.getBoundingClientRect();
    const x = rect.left + rect.width / 2, y = rect.top + rect.height / 2;
    if (!rect.width || !rect.height || x <= 8 || y <= 8 || x >= innerWidth - 8 || y >= innerHeight - 8) return null;
    for (const container of clip) {
      if (!container?.isConnected || !container.getClientRects().length) return null;
      const bounds = container.getBoundingClientRect();
      if (x <= bounds.left + 8 || x >= bounds.right - 8 || y <= bounds.top + 8 || y >= bounds.bottom - 8) return null;
    }
    return {x, y};
  }

  // Capture only verified pixels from the /same/ visible asset. Never copy an
  // interactive window, viewport controls, or an unresolved image into the flight.
  function samplePixels(node, {rect = node?.getBoundingClientRect(), crop} = {}) {
    if (!enabled() || !rect?.width || !rect.height) return null;
    const rawWidth = node.naturalWidth || node.width, rawHeight = node.naturalHeight || node.height;
    if (!rawWidth || !rawHeight || (node.tagName === 'IMG' && !node.complete)) return null;
    const [sx, sy, sw, sh] = crop || [0, 0, rawWidth, rawHeight];
    let width = rect.width, height = rect.height;
    const fit = node.tagName === 'IMG' ? getComputedStyle(node).objectFit : 'fill';
    if (fit === 'contain' || fit === 'scale-down') {
      const scale = Math.min(width / sw, height / sh, fit === 'scale-down' ? 1 : Infinity);
      width = sw * scale; height = sh * scale;
    }
    const x = rect.left + rect.width / 2, y = rect.top + rect.height / 2;
    if (!node.isConnected || !node.contains(document.elementFromPoint(x, y))) return null;
    const ratio = Math.min(1, 240 / Math.max(sw, sh));
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(sw * ratio)); canvas.height = Math.max(1, Math.round(sh * ratio));
    const ctx = canvas.getContext('2d');
    if (!ctx) return null;
    if (fit === 'cover' && Math.abs(width / height - sw / sh) > .001) {
      const stretch = Math.max(width / sw, height / sh), ax = width / stretch, ay = height / stretch;
      ctx.drawImage(node, sx + (sw - ax) / 2, sy + (sh - ay) / 2, ax, ay, 0, 0, canvas.width, canvas.height);
    } else ctx.drawImage(node, sx, sy, sw, sh, 0, 0, canvas.width, canvas.height);
    return {canvas, width, height, from: {x, y}};
  }

  function foldBounds(node) {
    if (!node?.isConnected || !node.getClientRects().length) return null;
    const rect = node.getBoundingClientRect();
    const left = Math.max(0, rect.left), top = Math.max(0, rect.top);
    const right = Math.min(innerWidth, rect.right), bottom = Math.min(innerHeight, rect.bottom);
    if (right - left < 24 || bottom - top < 24) return null;
    const style = getComputedStyle(node);
    return {
      left, top, width: right - left, height: bottom - top,
      radius: Math.max(0, parseFloat(style.borderTopLeftRadius) || 0),
      panel: node, retiringRoot: node.closest('.overlay'),
    };
  }

  // 4-phase Pixel timings (~680–740 ms for morph/fold flights, 460 ms for pop flights).
  const packageTimings = Object.freeze({texture: 700, mesh: 740, material: 700, vfx: 700, audio: 680, other: 680});
  const contourSizes = Object.freeze({texture: 42, mesh: 46, material: 42, vfx: 44, audio: 44, other: 42});
  const sealAt = 0.44, launchAt = 0.58, landAt = 0.92;
  const contourSeal = 0.44, contourLaunch = 0.58;

  const planes = {
    texture: [
      ['paper-back', 'polygon(0 0,56% 0,56% 100%,0 100%)', '56% 50%', 0.18,
        'perspective(19px) rotateY(0deg)', 'perspective(19px) rotateY(-38deg) translateX(1px)'],
      ['paper-flap', 'polygon(56% 0,100% 0,100% 100%,56% 100%)', '56% 50%', 0.04,
        'perspective(19px) rotateY(67deg)', 'perspective(19px) rotateY(168deg)'],
    ],
    mesh: [
      ['chassis', 'polygon(34% 0,68% 0,78% 100%,43% 100%)', '54% 50%', 0.22,
        'perspective(20px) rotateZ(0deg)', 'perspective(20px) rotateZ(-13deg) scale(.87,1)'],
      ['near-wing', 'polygon(0 0,34% 0,43% 100%,0 100%)', '38% 52%', 0.04,
        'perspective(19px) rotateY(-60deg) rotateZ(-11deg)', 'perspective(19px) rotateY(-133deg) rotateZ(-19deg) translateX(1px)'],
      ['far-wing', 'polygon(68% 0,100% 0,100% 100%,78% 100%)', '73% 49%', 0.09,
        'perspective(19px) rotateY(54deg) rotateZ(8deg)', 'perspective(19px) rotateY(122deg) rotateZ(15deg) translateX(-1px)'],
    ],
    material: [
      ['equator', 'inset(34% 0 34% 0)', '50% 50%', 0.19,
        'perspective(18px) rotateX(0deg)', 'perspective(18px) rotateX(20deg) scale(1,.43)'],
      ['crown', 'inset(0 0 66% 0)', '50% 34%', 0.045,
        'perspective(18px) rotateX(59deg)', 'perspective(18px) rotateX(149deg)'],
      ['base', 'inset(66% 0 0 0)', '50% 66%', 0.09,
        'perspective(18px) rotateX(-54deg)', 'perspective(18px) rotateX(-141deg)'],
    ],
    vfx: [
      ['star-left', 'polygon(0 0,50% 0,50% 100%,0 100%)', '50% 50%', 0.14,
        'perspective(19px) rotateY(0deg)', 'perspective(19px) rotateY(-34deg)'],
      ['star-right', 'polygon(50% 0,100% 0,100% 100%,50% 100%)', '50% 50%', 0.04,
        'perspective(19px) rotateY(64deg)', 'perspective(19px) rotateY(162deg)'],
    ],
    audio: [
      ['cap-left', 'polygon(0 0,50% 0,50% 100%,0 100%)', '50% 50%', 0.14,
        'perspective(19px) rotateY(0deg)', 'perspective(19px) rotateY(-34deg)'],
      ['cap-right', 'polygon(50% 0,100% 0,100% 100%,50% 100%)', '50% 50%', 0.04,
        'perspective(19px) rotateY(64deg)', 'perspective(19px) rotateY(162deg)'],
    ],
    other: [
      ['left', 'polygon(0 0,50% 0,50% 100%,0 100%)', '50% 50%', 0.14,
        'perspective(19px) rotateY(0deg)', 'perspective(19px) rotateY(-34deg)'],
      ['right', 'polygon(50% 0,100% 0,100% 100%,50% 100%)', '50% 50%', 0.04,
        'perspective(19px) rotateY(64deg)', 'perspective(19px) rotateY(162deg)'],
    ],
  };

  const score = {
    texture: 'M8.8 0v16',
    mesh: 'M5.6 0l1.45 16 M10.7 0l1.6 16',
    material: 'M1 5.6h14 M1 10.4h14',
    vfx: 'M8 0v16',
    audio: 'M8 0v16',
    other: 'M8 0v16',
  };

  const SVG_NS = 'http://www.w3.org/2000/svg';
  const contourPoints = 96;

  function packageFaces(sample, piece) {
    const face = sample.canvas, faces = [];
    const defs = planes[piece] || planes.other;
    for (const [index, [name, clipPath, transformOrigin, lead, hinged, closed]] of defs.entries()) {
      const hinge = document.createElement('span'), pixels = index ? document.createElement('canvas') : face;
      hinge.dataset.assetFacet = name;
      Object.assign(hinge.style, {gridArea: '1 / 1', width: '16px', height: '16px', position: 'relative', clipPath, transformOrigin, pointerEvents: 'none'});
      if (index) {
        pixels.width = face.width; pixels.height = face.height;
        const ctx = pixels.getContext('2d');
        if (!ctx) return null;
        ctx.drawImage(face, 0, 0);
      } else pixels.dataset.assetSample = '';
      Object.assign(pixels.style, {
        display: 'block', width: '16px', height: '16px',
        borderRadius: piece === 'material' ? '50%' : piece === 'audio' ? '4.5px' : '0',
        pointerEvents: 'none',
      });
      hinge.append(pixels);
      let mark;
      if (!index) {
        const path = document.createElementNS(SVG_NS, 'path');
        mark = document.createElementNS(SVG_NS, 'svg');
        mark.dataset.assetCrease = '';
        mark.setAttribute('viewBox', '0 0 16 16');
        path.setAttribute('d', score[piece] || score.other);
        path.setAttribute('fill', 'none');
        path.setAttribute('stroke', pieceColour(piece));
        path.setAttribute('stroke-width', '.23');
        mark.append(path);
        Object.assign(mark.style, {position: 'absolute', inset: '0', width: '16px', height: '16px', visibility: 'hidden'});
        hinge.append(mark);
      }
      faces.push({hinge, mark, lead, hinged, closed});
    }
    return faces;
  }

  function perimeter(path, topCentre) {
    const length = path.getTotalLength();
    if (!length) return null;
    let start = 0, distance = Infinity;
    for (let i = 0; i < contourPoints; i++) {
      const at = length * i / contourPoints, point = path.getPointAtLength(at);
      const delta = Math.hypot(point.x - topCentre.x, point.y - topCentre.y);
      if (delta < distance) { start = at; distance = delta; }
    }
    let points = Array.from({length: contourPoints}, (_, i) => path.getPointAtLength((start + length * i / contourPoints) % length));
    const area = points.reduce((sum, {x, y}, i) => {
      const next = points[(i + 1) % points.length];
      return sum + x * next.y - y * next.x;
    }, 0);
    if (area < 0) points = [points[0], ...points.slice(1).reverse()];
    return points;
  }

  function contourShell(bounds, sample, disk, piece) {
    const contourSize = contourSizes[piece] || 42, contourScale = contourSize / 16;
    const {width: w, height: h} = bounds, radius = Math.min(w / 2, h / 2, bounds.radius);
    const rectangle = document.createElementNS(SVG_NS, 'rect');
    for (const [key, value] of Object.entries({width: w, height: h, rx: radius})) rectangle.setAttribute(key, value);
    const primitive = disk.firstElementChild?.cloneNode();
    if (!primitive) return null;
    const measure = document.createElementNS(SVG_NS, 'svg');
    Object.assign(measure.style, {position: 'fixed', left: '0', top: '0', width: '0', height: '0', visibility: 'hidden', pointerEvents: 'none'});
    measure.setAttribute('aria-hidden', 'true');
    measure.append(rectangle, primitive);
    document.body.append(measure);
    let start, outline;
    try {
      const tag = primitive.tagName.toLowerCase();
      const topCentre = {
        x: 8,
        y: primitive.hasAttribute('r') ? 1.8 : tag === 'rect' ? (parseFloat(primitive.getAttribute('y')) || 3.5) : 1.5,
      };
      start = perimeter(rectangle, {x: w / 2, y: 0});
      outline = perimeter(primitive, topCentre);
    } catch (_) { return null; }
    finally { measure.remove(); }
    if (!start || !outline) return null;
    const shell = bounds.panel;
    const rect = shell.getBoundingClientRect();
    if (['left', 'top', 'width', 'height'].some(k => Math.abs(rect[k] - bounds[k]) > 2)) return null;
    const cx = sample ? sample.from.x - bounds.left : w / 2;
    const cy = sample ? sample.from.y - bounds.top : h / 2;
    const edge = document.createElement('span');
    const left = shell.clientLeft, top = shell.clientTop;
    const colour = pieceColour(piece);
    Object.assign(edge.style, {
      position: 'absolute', left: -left + 'px', top: -top + 'px',
      width: w + 'px', height: h + 'px', pointerEvents: 'none', zIndex: 10,
      background: colour,
    });
    edge.setAttribute('aria-hidden', 'true');
    let sampleEl, insert = false;
    if (sample?.canvas) {
      sampleEl = sample.canvas;
      insert = !shell.contains(sampleEl);
      if (insert) {
        Object.assign(sampleEl.style, {
          position: 'absolute', display: 'block', pointerEvents: 'none',
          left: cx - left - sample.width / 2 + 'px', top: cy - top - sample.height / 2 + 'px',
          width: sample.width + 'px', height: sample.height + 'px',
        });
        shell.append(sampleEl);
      }
    } else {
      // Pixel-optional retiring editor plate: clean opaque piece-tinted drafting card.
      insert = true;
      sampleEl = document.createElement('span');
      const plateSize = Math.max(contourSize, Math.min(w, h) * 0.44);
      Object.assign(sampleEl.style, {
        position: 'absolute', display: 'grid', placeItems: 'center', pointerEvents: 'none',
        left: cx - left - plateSize / 2 + 'px', top: cy - top - plateSize / 2 + 'px',
        width: plateSize + 'px', height: plateSize + 'px',
        borderRadius: piece === 'material' ? '50%' : piece === 'audio' ? '999px' : '16px',
        background: colour,
        zIndex: 9,
      });
      const emblem = disk.cloneNode(true);
      emblem.style.width = '56%';
      emblem.style.height = '56%';
      emblem.style.color = 'var(--bg, #14161d)';
      if (piece === 'audio') emblem.style.setProperty('--at-audio-bar', 'var(--atelier-audio, #AA98E8)');
      emblem.removeAttribute('data-asset-flight');
      sampleEl.append(emblem);
      shell.append(sampleEl);
    }
    shell.dataset.assetPackage = piece;
    shell.dataset.assetContour = '';
    sampleEl.dataset.assetSample = '';
    shell.append(edge);

    const around = scale => outline.map(({x, y}) => ({x: cx + (x - 8) * scale, y: cy + (y - 8) * scale}));
    const seal = around(contourScale);
    const rimScale = sample
      ? Math.max(contourScale, Math.min(sample.width, sample.height) / 14)
      : Math.max(contourScale, Math.min(w, h) * 0.42 / 16);
    const rim = around(rimScale);
    const coords = points => points.map(({x, y}) => x.toFixed(2) + 'px ' + y.toFixed(2) + 'px').join(',');
    const path = points => 'polygon(' + coords(points) + ')';
    const ring = points => 'polygon(evenodd, 0 0,100% 0,100% 100%,0 100%,0 0,' +
      coords([...points, points[0]]) + ')';
    const fold = start.map(({x, y}, i) => ({
      x: x + (rim[i].x - x) * 0.32 - (y / h - 0.5) * w * 0.075,
      y: y + (rim[i].y - y) * 0.32 - (x / w - 0.5) * h * 0.032,
    }));
    const steps = [
      {points: start, offset: 0, ease: 'cubic-bezier(.3,.03,.46,1)'},
      {points: fold, offset: 0.125, ease: 'cubic-bezier(.35,0,.37,1)'},
      {points: rim, offset: 0.275, ease: 'cubic-bezier(.34,.1,.28,1)'},
      {points: seal, offset: contourSeal - 0.004},
    ];
    return {
      shell, scale: contourScale,
      remove() {
        delete shell.dataset.assetPackage;
        delete shell.dataset.assetContour;
        delete sampleEl.dataset.assetSample;
        if (insert) sampleEl.remove();
        edge.remove();
      },
      animate(duration, layers) {
        const options = {duration, fill: 'both'};
        layers.push(shell.animate([
          ...steps.map(({points, offset, ease}) => ({clipPath: path(points), offset, easing: ease || 'linear', visibility: 'visible'})),
          {clipPath: path(seal), visibility: 'hidden', offset: contourSeal},
          {clipPath: path(seal), visibility: 'hidden'},
        ], options));
        layers.push(edge.animate(steps.map(({points, offset, ease}, index) => {
          const inset = [0, 0.013, 0.08, 1][index];
          const inner = points.map(({x, y}) => ({x: x + (cx - x) * inset, y: y + (cy - y) * inset}));
          return {clipPath: ring(inner), offset, easing: ease || 'linear'};
        }), options));
      },
    };
  }

  // Identical transform function list on every keyframe prevents matrix-decomposition jumps.
  const pose = (x, y, sx, sy = sx, rot = 0) =>
    `translate3d(${(x - 8).toFixed(2)}px, ${(y - 8).toFixed(2)}px, 0) rotate(${rot.toFixed(2)}deg) scale(${Number(sx.toFixed(4))}, ${Number(sy.toFixed(4))})`;

  function buildArcKeyframes(p0, p2, offsetY, startOffset, endOffset, startScale, endScale, prevRot = 0) {
    const dist = Math.hypot(p2.x - p0.x, p2.y - p0.y);
    const lift = Math.max(36, Math.min(78, dist * 0.22));
    const cx = (p0.x + p2.x) * 0.5;
    // Clamp control point inside viewport ceiling so the entire Bezier convex hull stays visible.
    const viewportTop = 12 - offsetY;
    const cy = Math.max(viewportTop, Math.min(p0.y, p2.y) - lift * 2);
    const dirSign = p2.x >= p0.x ? 1 : -1;
    const frames = [];
    const segments = 7; // 8 keyframes along the parabolic arc (start..land)
    for (let k = 1; k < segments; k++) {
      const u = k / segments;
      const omt = 1 - u;
      const bx = omt * omt * p0.x + 2 * omt * u * cx + u * u * p2.x;
      const by = omt * omt * p0.y + 2 * omt * u * cy + u * u * p2.y;
      const tx = 2 * omt * (cx - p0.x) + 2 * u * (p2.x - cx);
      const ty = 2 * omt * (cy - p0.y) + 2 * u * (p2.y - cy);
      let bank = Math.atan2(ty, Math.abs(tx) + 1) * (180 / Math.PI) * 0.28 * dirSign;
      bank = Math.max(-14, Math.min(14, bank));
      while (bank - prevRot > 180) bank -= 360;
      while (bank - prevRot < -180) bank += 360;
      prevRot = bank;
      const env = Math.sin(Math.PI * u);
      const baseScale = startScale + (endScale - startScale) * u;
      const sx = baseScale * (1 + 0.26 * env);
      const sy = baseScale * (1 - 0.22 * env);
      const offset = startOffset + (endOffset - startOffset) * u;
      frames.push({transform: pose(bx, by, sx, sy, bank), offset, easing: 'linear'});
    }
    return frames;
  }

  function fly({piece, from, to, host, valid = () => true, stateValid = null, observe = [], direction = 'in', onDone, sample, sourceArt, packageBounds, destination, targetEl, allowConcurrent = false}) {
    if (!allowConcurrent) stop();
    else if (activePool.size >= MAX_CONCURRENT) return null;
    const inView = point => Number.isFinite(point?.x) && Number.isFinite(point?.y) &&
      point.x >= 8 && point.y >= 8 && point.x <= innerWidth - 8 && point.y <= innerHeight - 8;
    const targetHost = resolveHost(host);
    if (!enabled() || !targetHost?.isConnected || !valid() || !inView(from) || !inView(to) ||
        Math.hypot(to.x - from.x, to.y - from.y) < 12) return null;
    const normPiece = window.AtelierMotion?.normalisePieceType?.(piece) || piece || 'other';
    const disk = window.AtelierMotion?.microPiece?.(normPiece, 16);
    if (!disk || typeof disk.animate !== 'function') return null;
    const hasSample = !!(sample && sample.canvas && sample.width > 0);
    const retiring = packageBounds?.retiringRoot;
    const isRetired = () => retiring?.isConnected && retiring.inert && !retiring.classList.contains('active') &&
      !retiring.classList.contains('mounted');
    if (sample && (!planes[normPiece] || !hasSample)) return null;
    if (packageBounds && !isRetired()) return null;
    const contour = packageBounds ? contourShell(packageBounds, hasSample ? sample : null, disk, normPiece) : null;
    if (packageBounds && !contour) return null;

    const hostOffset = fixedContainingOffset(targetHost);
    const localFrom = {x: from.x - hostOffset.x, y: from.y - hostOffset.y};
    const localTo = {x: to.x - hostOffset.x, y: to.y - hostOffset.y};
    const isPackaged = hasSample || !!contour;
    const shape = isPackaged ? document.createElement('span') : disk;
    shape.dataset.assetFlight = isPackaged ? (normPiece === 'material' ? 'sphere' : normPiece) : '';
    shape.dataset.direction = direction;
    shape.dataset.piece = normPiece;
    if (destination) shape.dataset.destination = destination;

    let contact, faces;
    const shell = contour?.shell;
    if (isPackaged) {
      faces = contour ? [] : packageFaces(sample, normPiece);
      if (!faces) { contour?.remove(); return null; }
      shape.setAttribute('aria-hidden', 'true');
      Object.assign(shape.style, {display: 'grid', width: '16px', height: '16px', isolation: 'isolate'});
      contact = document.createElement('span');
      contact.dataset.assetContact = '';
      Object.assign(contact.style, {
        gridArea: '1 / 1', width: '16px', height: '16px',
        borderRadius: normPiece === 'material' ? '50%' : normPiece === 'audio' ? '999px' : '5px',
        border: '1.5px solid currentColor', color: pieceColour(normPiece), boxSizing: 'border-box',
        pointerEvents: 'none', visibility: 'hidden',
      });
      Object.assign(disk.style, {gridArea: '1 / 1', width: '16px', height: '16px', pointerEvents: 'none', visibility: 'hidden'});
      shape.append(disk, ...faces.map(face => face.hinge), contact);
    }
    if (destination) window.AtelierAIMotion?.claimTrayLanding?.(destination, 1200);
    Object.assign(shape.style, {position: 'fixed', zIndex: 'var(--studio-layer-top, 10000)', left: '0', top: '0', pointerEvents: 'none', transformOrigin: '8px 8px'});

    const startScale = contour ? contour.scale : hasSample ? sample.width / 16 : 0.92;
    const startScaleY = contour ? contour.scale : hasSample ? (sample.height || sample.width) / 16 : 0.92;
    const sealScale = contour ? contour.scale : 1.05;
    const initialTransform = pose(localFrom.x, localFrom.y, startScale, startScaleY, 0);
    shape.style.transform = initialTransform;
    targetHost.append(shape);

    const ownsRetirement = !!shell && isRetired();
    if (ownsRetirement) retiring.setAttribute('data-asset-package-retired', '');

    let animation, raf, finished = false, borrowing = false, landed = false;
    let whooshTimer = 0, catchTimer = 0, clearSparks = null;
    const layers = [];
    const lifecycle = new AbortController();
    const observers = [];

    function fireLanding() {
      if (landed || !enabled()) return;
      landed = true;
      window.AtelierFoley?.catch?.();
      const col = pieceColour(normPiece);
      clearSparks = window.AtelierMotion?.sparks?.burst?.({
        x: to.x, y: to.y, count: 5, radius: 24, host: targetHost,
        colours: [col, 'var(--energy-sky, #69C9FF)', 'var(--energy-amber, #FFD014)', col, 'var(--energy-cobalt, #2B7FFF)'],
      }) || null;
      if (targetEl?.isConnected) window.AtelierPolish?.catchBounce?.(targetEl);
    }

    function cancel(interrupted = true) {
      if (finished) return;
      if (!interrupted) fireLanding();
      finished = true;
      activePool.delete(interrupt);
      clearTimeout(whooshTimer);
      clearTimeout(catchTimer);
      cancelAnimationFrame(raf);
      lifecycle.abort();
      for (const observer of observers) observer.disconnect();
      animation?.cancel();
      for (const layer of layers) layer.cancel();
      if (interrupted) clearSparks?.();
      shape.remove();
      contour?.remove();
      if (borrowing) sourceArt.removeAttribute('data-asset-borrowed');
      if (ownsRetirement) retiring.removeAttribute('data-asset-package-retired');
      onDone?.();
    }
    const interrupt = () => cancel(true);
    const finish = () => cancel(false);

    try {
      const duration = isPackaged
        ? (packageTimings[normPiece] || 700)
        : (direction === 'back' ? 280 : 480);
      const dirSign = localTo.x >= localFrom.x ? 1 : -1;
      const cockDeg = -10 * dirSign;

      let keyframes;
      const arcStart = isPackaged ? launchAt : 0.20;
      const arcEnd = landAt;
      const travelStartScale = isPackaged ? sealScale : 1.0;
      const travelEndScale = contour ? 1.05 : 0.95;
      const settleScale = contour ? 0.83 : 0.68;

      if (contour) {
        // Phase 1 (0 -> 0.44): anchored at source while contour morph-shrinks into exact piece.
        // Phase 2 (0.44 -> 0.58): seal pop (1.24 -> 0.92) + tilt cock (+/-10 deg), returning front-facing at 0.58.
        keyframes = [
          {transform: initialTransform, offset: 0, easing: 'linear'},
          {transform: initialTransform, offset: contourSeal, easing: 'cubic-bezier(.22,1,.36,1)'},
          {transform: pose(localFrom.x, localFrom.y, contour.scale * 1.24, contour.scale * 1.24, cockDeg * 0.4), offset: 0.48, easing: 'cubic-bezier(.34,1.56,.64,1)'},
          {transform: pose(localFrom.x, localFrom.y, contour.scale * 0.92, contour.scale * 0.92, cockDeg), offset: 0.54, easing: 'cubic-bezier(.22,1,.36,1)'},
          {transform: initialTransform, offset: contourLaunch, easing: 'linear'},
          ...buildArcKeyframes(localFrom, localTo, hostOffset.y, arcStart, arcEnd, travelStartScale, travelEndScale, 0),
          {transform: pose(localTo.x, localTo.y, 0.76, 1.28, 0), offset: landAt, easing: 'cubic-bezier(.34,1.56,.64,1)'},
          {transform: pose(localTo.x, localTo.y, 1.12, 0.90, 0), offset: 0.96, easing: 'cubic-bezier(.22,1,.36,1)'},
          {transform: pose(localTo.x, localTo.y, settleScale, settleScale, 0), offset: 1},
        ];
      } else if (hasSample) {
        // Library card 3D origami fold + Phase 2 seal pop + Phase 3 parabolic arc + Phase 4 squash.
        const foldTransform = pose(localFrom.x, localFrom.y, sealScale, sealScale, 0);
        keyframes = [
          {transform: initialTransform, offset: 0, easing: 'linear'},
          {transform: pose(localFrom.x, localFrom.y, startScale * 1.015, startScaleY * 1.015, 0), offset: 0.05, easing: 'cubic-bezier(.37,.04,.32,1)'},
          {transform: initialTransform, offset: 0.24, easing: 'cubic-bezier(.37,.04,.32,1)'},
          {transform: foldTransform, offset: sealAt, easing: 'cubic-bezier(.22,1,.36,1)'},
          {transform: pose(localFrom.x, localFrom.y, sealScale * 1.24, sealScale * 1.24, cockDeg * 0.4), offset: 0.48, easing: 'cubic-bezier(.34,1.56,.64,1)'},
          {transform: pose(localFrom.x, localFrom.y, sealScale * 0.92, sealScale * 0.92, cockDeg), offset: 0.54, easing: 'cubic-bezier(.22,1,.36,1)'},
          {transform: foldTransform, offset: launchAt, easing: 'linear'},
          ...buildArcKeyframes(localFrom, localTo, hostOffset.y, arcStart, arcEnd, travelStartScale, travelEndScale, 0),
          {transform: pose(localTo.x, localTo.y, 0.76, 1.28, 0), offset: landAt, easing: 'cubic-bezier(.34,1.56,.64,1)'},
          {transform: pose(localTo.x, localTo.y, 1.12, 0.90, 0), offset: 0.96, easing: 'cubic-bezier(.22,1,.36,1)'},
          {transform: pose(localTo.x, localTo.y, settleScale, settleScale, 0), offset: 1},
        ];
      } else {
        // Lightweight piece pop flight (Model Studio Recolour, Inline Material, Audio Studio, Bulk/S-Maps).
        keyframes = [
          {transform: pose(localFrom.x, localFrom.y, 0.85, 0.85, 0), offset: 0, easing: 'cubic-bezier(.34,1.56,.64,1)'},
          {transform: pose(localFrom.x, localFrom.y, 1.24, 1.24, cockDeg * 0.5), offset: 0.11, easing: 'cubic-bezier(.22,1,.36,1)'},
          {transform: pose(localFrom.x, localFrom.y, 0.92, 0.92, cockDeg), offset: 0.16, easing: 'cubic-bezier(.22,1,.36,1)'},
          {transform: pose(localFrom.x, localFrom.y, 1.0, 1.0, 0), offset: arcStart, easing: 'linear'},
          ...buildArcKeyframes(localFrom, localTo, hostOffset.y, arcStart, arcEnd, travelStartScale, travelEndScale, 0),
          {transform: pose(localTo.x, localTo.y, 0.76, 1.28, 0), offset: landAt, easing: 'cubic-bezier(.34,1.56,.64,1)'},
          {transform: pose(localTo.x, localTo.y, 1.12, 0.90, 0), offset: 0.96, easing: 'cubic-bezier(.22,1,.36,1)'},
          {transform: pose(localTo.x, localTo.y, settleScale, settleScale, 0), offset: 1},
        ];
      }

      animation = shape.animate(keyframes, {duration, easing: 'linear'});

      if (isPackaged) {
        if (hasSample && sourceArt?.isConnected) {
          borrowing = true;
          sourceArt.setAttribute('data-asset-borrowed', '');
          layers.push(sourceArt.animate([
            {visibility: 'hidden'}, {visibility: 'hidden', offset: sealAt},
            {visibility: 'visible', offset: sealAt + 0.002}, {visibility: 'visible'},
          ], {duration, fill: 'both'}));
        }
        const reveal = normPiece === 'material'
          ? ['circle(0% at 50% 50%)', 'circle(56% at 50% 50%)']
          : normPiece === 'mesh' ? ['inset(0 100% 0 0)', 'inset(0)'] : ['inset(0 0 100% 0)', 'inset(0)'];
        for (const {hinge, mark, lead, hinged, closed} of faces) {
          layers.push(hinge.animate([
            {transform: 'none', visibility: 'visible'},
            {transform: 'none', visibility: 'visible', offset: lead, easing: 'cubic-bezier(.27,.04,.48,.87)'},
            {transform: hinged, visibility: 'visible', offset: 0.25},
            {transform: closed, visibility: 'visible', offset: 0.38},
            {transform: closed, visibility: 'visible', offset: 0.41},
            {transform: closed, visibility: 'hidden', offset: 0.415},
            {transform: closed, visibility: 'hidden'},
          ], {duration, fill: 'both'}));
          if (mark) layers.push(mark.animate([
            {visibility: 'hidden'}, {visibility: 'hidden', offset: 0.045}, {visibility: 'visible', offset: 0.05},
            {visibility: 'visible', offset: 0.40}, {visibility: 'hidden', offset: 0.415}, {visibility: 'hidden'},
          ], {duration, fill: 'both'}));
        }
        layers.push(
          disk.animate(contour ? [
            {visibility: 'hidden'},
            {visibility: 'hidden', offset: contourSeal - 0.001},
            {visibility: 'visible', offset: contourSeal},
            {visibility: 'visible'},
          ] : [
            {clipPath: reveal[0], visibility: 'hidden'},
            {clipPath: reveal[0], visibility: 'hidden', offset: 0.40},
            {clipPath: reveal[1], visibility: 'visible', offset: sealAt},
            {clipPath: reveal[1], visibility: 'visible'},
          ], {duration, fill: 'both'}),
          contact.animate([
            {visibility: 'hidden', opacity: 0},
            {visibility: 'hidden', opacity: 0, offset: 0.91},
            {visibility: 'visible', opacity: 0.78, transform: 'scale(1.08)', offset: 0.94},
            {visibility: 'visible', opacity: 0, transform: 'scale(1.85)'},
          ], {duration, fill: 'both'}),
        );
        contour?.animate(duration, layers);
      }

      whooshTimer = setTimeout(() => {
        if (!finished && enabled()) window.AtelierFoley?.whoosh?.();
      }, Math.round(duration * arcStart));

      catchTimer = setTimeout(() => {
        if (finished || !enabled()) return;
        fireLanding();
      }, Math.round(duration * arcEnd));
    } catch (_) { cancel(); return null; }

    activePool.add(interrupt);
    animation.finished.then(finish, interrupt);
    const checkFull = () => {
      if (!activePool.has(interrupt)) return;
      if (!enabled() || !shape.isConnected || (ownsRetirement && !isRetired()) || !valid()) interrupt();
    };
    const watched = new Set([...observe, ...(ownsRetirement ? [retiring] : [])].filter(node => node?.isConnected));
    if (watched.size) {
      const mutation = new MutationObserver(checkFull);
      for (const node of watched) mutation.observe(node, {attributes: true, childList: true, subtree: true, attributeFilter: ['class', 'hidden', 'style', 'open', 'inert', 'data-north-star', 'data-glyph-state']});
      observers.push(mutation);
      if (typeof ResizeObserver === 'function') {
        const resize = new ResizeObserver(checkFull);
        for (const node of watched) resize.observe(node);
        observers.push(resize);
      }
    }
    if (stateValid || !watched.size) {
      const poll = stateValid || valid;
      const verify = () => {
        if (!activePool.has(interrupt)) return;
        if (!enabled() || !shape.isConnected || (ownsRetirement && !isRetired()) || !poll()) interrupt();
        else raf = requestAnimationFrame(verify);
      };
      raf = requestAnimationFrame(verify);
    }
    return interrupt;
  }

  function flyCascade(specs, staggerMs = 60) {
    stop();
    if (!enabled() || !Array.isArray(specs) || !specs.length) return () => {};
    const batch = specs.slice(0, MAX_CONCURRENT);
    const cancels = [];
    const localTimers = [];
    let stopped = false;
    const delay = Number.isFinite(staggerMs) && staggerMs >= 0 ? staggerMs : 60;
    batch.forEach((spec, index) => {
      const launch = () => {
        if (stopped || !enabled()) return;
        const c = fly({...spec, allowConcurrent: true});
        if (c) cancels.push(c);
      };
      if (index === 0 || delay === 0) launch();
      else {
        const id = setTimeout(() => {
          cascadeTimers.delete(id);
          launch();
        }, index * delay);
        cascadeTimers.add(id);
        localTimers.push(id);
      }
    });
    return () => {
      stopped = true;
      for (const id of localTimers) {
        clearTimeout(id);
        cascadeTimers.delete(id);
      }
      for (const c of [...cancels]) c();
    };
  }

  for (const event of ['pointerdown', 'keydown', 'wheel']) document.addEventListener(event, stop, {capture: true, passive: true});
  window.addEventListener('scroll', stop, {capture: true, passive: true});
  for (const event of ['resize', 'pagehide', 'atelier:preferences']) window.addEventListener(event, stop);
  systemOff.addEventListener('change', stop);
  document.addEventListener('visibilitychange', stop);
  new MutationObserver(() => { if (!enabled()) stop(); }).observe(document.documentElement, {
    attributes: true, attributeFilter: ['data-palette', 'data-motion-mode'],
  });

  window.AtelierAssetHandoff = Object.freeze({enabled, fly, flyCascade, visiblePoint, samplePixels, foldBounds, stop});
})();
