// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
const SVG = 'http://www.w3.org/2000/svg';
const svg = (tag, attributes) => {
  const node = document.createElementNS(SVG, tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  return node;
};

export function worklightTarget(card, piece) {
  const surface = piece === 'material' ? card?.querySelector('.assembly-material-swatch') : card;
  if (!surface?.getClientRects().length) return null;
  const bounds = surface.getBoundingClientRect();
  const clip = card.closest('#viewport-mat-section, #assembly-texture-cards').getBoundingClientRect();
  if (bounds.left < clip.left || bounds.right > clip.right || bounds.top < clip.top || bounds.bottom > clip.bottom) return null;
  return bounds;
}

const overlap = (a, b, min, max) => Math.max(0, Math.min(Math.max(a, b), max) - Math.max(Math.min(a, b), min));

function route({point, canvas, bounds}, target, breadcrumbTop) {
  const end = {x:target.left + 1, y:target.top + target.height / 2};
  // A stacked inspector has the texture shelf between it and the model.
  if (target.left < canvas.right || end.y < canvas.top || end.y >= breadcrumbTop || point.x < canvas.left ||
      point.x > canvas.right || point.y < canvas.top || point.y >= breadcrumbTop) return null;

  const lanes = [point.y];
  const across = bounds.filter(part => part.left > point.x && part.top <= point.y && part.bottom >= point.y);
  for (const parts of [across, bounds]) {
    if (!parts.length) continue;
    const upper = Math.min(...parts.map(part => part.top)) - 10;
    const lower = Math.max(...parts.map(part => part.bottom)) + 10;
    if (upper > canvas.top + 8) lanes.push(upper);
    if (lower < breadcrumbTop - 8) lanes.push(lower);
  }

  let best = null, bestCost = Infinity;
  for (const y of lanes) {
    const obstacles = bounds.filter(part => part.top <= Math.max(y, end.y) && part.bottom >= Math.min(y, end.y));
    const right = Math.min(target.left - 8, Math.max(point.x + 8, ...obstacles.map(part => part.right + 12)));
    const points = [point, {x:point.x, y}, {x:right, y}, {x:right, y:end.y}, end];
    // Leave the clicked part before routing around its neighbours. Prefer a short route through free space.
    let cost = 0;
    for (let i = 1; i < points.length; i++) {
      const a = points[i - 1], b = points[i];
      cost += Math.hypot(a.x - b.x, a.y - b.y) * .12;
      for (const part of bounds) {
        const source = point.x >= part.left && point.x <= part.right && point.y >= part.top && point.y <= part.bottom;
        const weight = source ? 1 : 3;
        if (a.x === b.x && a.x >= part.left && a.x <= part.right) {
          cost += weight * overlap(a.y, b.y, part.top, part.bottom);
        } else if (a.y === b.y && a.y >= part.top && a.y <= part.bottom) {
          cost += weight * overlap(a.x, b.x, part.left, part.right);
        }
      }
    }
    if (cost < bestCost) { best = points; bestCost = cost; }
  }
  return best;
}

function pathAlong(points, origin, cornerRadius) {
  const vertices = points.filter((p, i) => !i || p.x !== points[i-1].x || p.y !== points[i-1].y);
  const coords = ({x,y}) => `${x - origin.left},${y - origin.top}`;
  let d = `M${coords(vertices[0])}`, length = 0;
  for (let i = 1; i < vertices.length; i++) {
    const p = vertices[i], prev = vertices[i-1], next = vertices[i+1];
    const dx = p.x - prev.x, dy = p.y - prev.y;
    const incoming = Math.hypot(dx, dy);
    length += incoming;
    const nx = next ? next.x - p.x : 0, ny = next ? next.y - p.y : 0;
    const turn = dx * ny - dy * nx;
    if (!cornerRadius || !turn) { d += ` L${coords(p)}`; continue; }
    const outgoing = Math.hypot(nx, ny);
    const r = Math.min(cornerRadius, incoming / 2, outgoing / 2);
    const from = {x:p.x - r*dx/incoming, y:p.y - r*dy/incoming};
    const to = {x:p.x + r*nx/outgoing, y:p.y + r*ny/outgoing};
    d += ` L${coords(from)} A${r},${r} 0 0 ${turn > 0 ? 1 : 0} ${coords(to)}`;
    length -= r * (2 - Math.PI / 2);
  }
  return {d, length};
}

function findWorklightSwatch(body, target, piece) {
  if (!body || !target) return null;
  const matches = rect =>
    Math.abs(rect.left - target.left) <= 2 &&
    Math.abs(rect.top - target.top) <= 2 &&
    Math.abs(rect.width - target.width) <= 2 &&
    Math.abs(rect.height - target.height) <= 2;
  if (piece === 'material') {
    const swatch = body.querySelector('.assembly-material-card:not(:disabled) .assembly-material-swatch');
    return swatch && matches(swatch.getBoundingClientRect()) ? swatch : null;
  }
  if (piece === 'texture') {
    for (const card of body.querySelectorAll('.assembly-texture-card')) {
      if (matches(card.getBoundingClientRect())) {
        return card.querySelector('.assembly-texture-preview') || card;
      }
    }
  }
  return null;
}

export function popWorklightTarget(body, target, piece, delayMs = 0) {
  const motion = window.AtelierMotion;
  if (!motion?.isExpressive?.() || typeof motion.animate !== 'function') return null;
  const el = findWorklightSwatch(body, target, piece);
  if (!el || !el.isConnected) return null;
  return motion.animate(el, [
    { transform: 'scale(1)', offset: 0 },
    { transform: 'scale(1.13)', offset: 0.34 },
    { transform: 'scale(0.975)', offset: 0.72 },
    { transform: 'scale(1)', offset: 1 },
  ], {
    duration: 280,
    delay: Math.max(0, delayMs),
    easing: 'cubic-bezier(0.22, 1, 0.36, 1)',
  }, 'worklight-pop');
}

export function drawWorklight(body, target, piece, mode, hit, breadcrumbTop) {
  const origin = body.getBoundingClientRect();
  const cue = svg('svg', {class:'assembly-worklight', 'data-piece':piece, 'data-mode':mode, 'aria-hidden':'true'});
  const points = hit && route(hit, target, breadcrumbTop);
  if (points) {
    const {d, length} = pathAlong(points, origin, mode === 'full' ? 8 : 0);
    cue.append(svg('path', {class:'assembly-worklight-route', d}));
    if (mode === 'full') {
      // The leading cell reaches the swatch at 94% of the eased distance on any route.
      // Round, near-zero-length dashes read as lights rather than bars.
      // Short paths get fewer lights without squeezing them into a solid stroke.
      const cellCount = Math.min(7, Math.max(2, Math.floor(length / 22)));
      const cells = Array.from({length: cellCount * 2 - 1}, (_, i) => i % 2 ? 12 : .15);
      const span = cells.reduce((total, value) => total + value, 0);
      const travel = length / .94;
      const flight = svg('path', {class:'assembly-worklight-flight', d,
        'stroke-dasharray':[...cells, travel].join(' ')});
      flight.style.setProperty('--worklight-span', `${span}px`);
      flight.style.setProperty('--worklight-end', `${span - travel}px`);
      cue.append(flight);
    }
    cue.append(svg('circle', {class:'assembly-worklight-source', cx:points[0].x - origin.left,
      cy:points[0].y - origin.top, r:4}));
  }

  const material = piece === 'material';
  const width = material ? target.width : Math.min(65, target.width);
  const height = Math.min(material ? target.height : 24, target.height);
  const cells = svg('svg', {class:'assembly-worklight-cells', x:target.right - origin.left - width + (material ? 0 : -4),
    y:target.bottom - origin.top - height + (material ? 0 : -4), width, height});
  const dots = material ? [[4,13,3.5], [12,6,2.5], [12,21,3], [20,13,4], [25,24,2.5]]
    : [[9,17,2.5], [19,9,3], [27,19,4], [37,9,4], [47,19,4.5], [58,9,4.5]];
  for (const [cx, cy, r] of dots) cells.append(svg('circle', {cx, cy, r}));
  cue.append(cells); body.append(cue);
  if (mode === 'full') popWorklightTarget(body, target, piece, points ? 140 : 0);
  return cue;
}
