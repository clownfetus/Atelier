/* One short, decorative canonical piece per deliberate, verified hand-off. */
(() => {
  'use strict';
  const systemOff = matchMedia('(prefers-reduced-motion: reduce), (forced-colors: active)');
  let active;
  const enabled = () => !document.hidden && !systemOff.matches &&
    (window.AtelierNorthContinuity ? window.AtelierNorthContinuity.mode() === 'full'
      : window.AtelierMotionPolicy?.mode?.() === 'full');
  const stop = () => active?.();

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
    // Match the crop used by Library artwork, rather than making its pixels
    // jump to an unrelated thumbnail aspect before they have started folding.
    const fit = node.tagName === 'IMG' ? getComputedStyle(node).objectFit : 'fill';
    if (fit === 'contain' || fit === 'scale-down') {
      const scale = Math.min(width / sw, height / sh, fit === 'scale-down' ? 1 : Infinity);
      width = sw * scale; height = sh * scale;
    }
    const x = rect.left + rect.width / 2, y = rect.top + rect.height / 2;
    if (!node.isConnected || !node.contains(document.elementFromPoint(x,y))) return null;
    const ratio = Math.min(1, 240 / Math.max(sw, sh));
    const canvas = document.createElement('canvas');
    canvas.width=Math.max(1, Math.round(sw*ratio)); canvas.height=Math.max(1, Math.round(sh*ratio));
    const ctx=canvas.getContext('2d');
    if (!ctx) return null;
    if (fit === 'cover' && Math.abs(width / height - sw / sh) > .001) {
      const stretch = Math.max(width / sw, height / sh), ax = width / stretch, ay = height / stretch;
      ctx.drawImage(node, sx+(sw-ax)/2, sy+(sh-ay)/2, ax, ay, 0, 0, canvas.width, canvas.height);
    } else ctx.drawImage(node, sx, sy, sw, sh, 0, 0, canvas.width, canvas.height);
    return {canvas,width,height,from:{x,y}};
  }

  function foldBounds(node) {
    if (!node?.isConnected || !node.getClientRects().length) return null;
    const rect=node.getBoundingClientRect();
    const left=Math.max(0,rect.left), top=Math.max(0,rect.top);
    const right=Math.min(innerWidth,rect.right), bottom=Math.min(innerHeight,rect.bottom);
    if (right-left<24 || bottom-top<24) return null;
    const style=getComputedStyle(node);
    return {left,top,width:right-left,height:bottom-top,
      radius: Math.max(0, parseFloat(style.borderTopLeftRadius)||0),
      panel:node, retiringRoot:node.closest('.overlay')};
  }

  // Planes are cut from one decoded preview. The pinned side stays flat
  // while the free side visibly rotates around the crease. The shape doesn't
  // move across the screen until the three brand-specific folds have sealed.
  const packageTimings = Object.freeze({texture:570,mesh:610,material:570});
  const sealAt=.55, launchAt=.64;
  const planes = {
    texture: [
      ['paper-back','polygon(0 0,56% 0,56% 100%,0 100%)','56% 50%',.24,
        'perspective(19px) rotateY(0deg)','perspective(19px) rotateY(-38deg) translateX(1px)'],
      ['paper-flap','polygon(56% 0,100% 0,100% 100%,56% 100%)','56% 50%',.035,
        'perspective(19px) rotateY(67deg)','perspective(19px) rotateY(168deg)'],
    ],
    mesh: [
      ['chassis','polygon(34% 0,68% 0,78% 100%,43% 100%)','54% 50%',.29,
        'perspective(20px) rotateZ(0deg)','perspective(20px) rotateZ(-13deg) scale(.87,1)'],
      ['near-wing','polygon(0 0,34% 0,43% 100%,0 100%)','38% 52%',.035,
        'perspective(19px) rotateY(-60deg) rotateZ(-11deg)','perspective(19px) rotateY(-133deg) rotateZ(-19deg) translateX(1px)'],
      ['far-wing','polygon(68% 0,100% 0,100% 100%,78% 100%)','73% 49%',.1,
        'perspective(19px) rotateY(54deg) rotateZ(8deg)','perspective(19px) rotateY(122deg) rotateZ(15deg) translateX(-1px)'],
    ],
    material: [
      ['equator','inset(34% 0 34% 0)','50% 50%',.23,
        'perspective(18px) rotateX(0deg)','perspective(18px) rotateX(20deg) scale(1,.43)'],
      ['crown','inset(0 0 66% 0)','50% 34%',.045,
        'perspective(18px) rotateX(59deg)','perspective(18px) rotateX(149deg)'],
      ['base','inset(66% 0 0 0)','50% 66%',.10,
        'perspective(18px) rotateX(-54deg)','perspective(18px) rotateX(-141deg)'],
    ],
  };

  const score = {
    texture:'M8.8 0v16', mesh:'M5.6 0l1.45 16 M10.7 0l1.6 16',
    material:'M1 5.6h14 M1 10.4h14',
  };

  function packageFaces(sample, piece) {
    const face = sample.canvas, faces = [];
    for (const [index, [name, clipPath, transformOrigin, lead, hinged, closed]] of planes[piece].entries()) {
      const hinge = document.createElement('span'), pixels = index ? document.createElement('canvas') : face;
      hinge.dataset.assetFacet = name;
      Object.assign(hinge.style, {gridArea:'1 / 1', width:'16px', height:'16px', position:'relative', clipPath, transformOrigin, pointerEvents:'none'});
      if (index) {
        pixels.width=face.width; pixels.height=face.height;
        const ctx=pixels.getContext('2d');
        if (!ctx) return null;
        ctx.drawImage(face, 0, 0);
      } else pixels.dataset.assetSample = '';
      Object.assign(pixels.style, {display:'block', width:'16px', height:'16px',
        borderRadius:piece === 'material' ? '50%' : '0', pointerEvents:'none'});
      hinge.append(pixels);
      let mark;
      if (!index) {
        const svg='http://www.w3.org/2000/svg', path=document.createElementNS(svg,'path');
        mark=document.createElementNS(svg,'svg');
        mark.dataset.assetCrease='';
        mark.setAttribute('viewBox','0 0 16 16');
        path.setAttribute('d',score[piece]);
        path.setAttribute('fill','none');
        path.setAttribute('stroke','var(--atelier-'+piece+')');
        path.setAttribute('stroke-width','.23');
        mark.append(path);
        Object.assign(mark.style,{position:'absolute',inset:'0',width:'16px',height:'16px',visibility:'hidden'});
        hinge.append(mark);
      }
      faces.push({hinge,mark,lead,hinged,closed});
    }
    return faces;
  }

  const contourSizes = Object.freeze({texture:42,mesh:46,material:42});
  const contourSeal = .56, contourLaunch = .735;
  const SVG_NS = 'http://www.w3.org/2000/svg';
  const contourPoints = 96;

  // Use the actual canonical SVG outline as the final contour. Sampling both
  // perimeters clockwise from their top edge keeps corners matched instead of
  // twisting or splitting the editor into separate shutters.
  function perimeter(path, topCentre) {
    const length = path.getTotalLength();
    if (!length) return null;
    let start = 0, distance = Infinity;
    for (let i=0; i<contourPoints; i++) {
      const at = length*i/contourPoints, point = path.getPointAtLength(at);
      const delta = Math.hypot(point.x-topCentre.x, point.y-topCentre.y);
      if (delta<distance) { start=at; distance=delta; }
    }
    let points = Array.from({length:contourPoints}, (_,i)=>path.getPointAtLength((start+length*i/contourPoints)%length));
    const area=points.reduce((sum,{x,y},i)=>{const next=points[(i+1)%points.length];return sum+x*next.y-y*next.x;},0);
    if (area<0) points=[points[0],...points.slice(1).reverse()];
    return points;
  }

  function contourShell(bounds, sample, disk, piece) {
    const contourSize=contourSizes[piece], contourScale=contourSize/16;
    const {width:w,height:h}=bounds, radius=Math.min(w/2,h/2,bounds.radius);
    const rectangle=document.createElementNS(SVG_NS,'rect');
    for(const [key,value] of Object.entries({width:w,height:h,rx:radius})) rectangle.setAttribute(key,value);
    const primitive=disk.firstElementChild?.cloneNode();
    if(!primitive) return null;
    const measure=document.createElementNS(SVG_NS,'svg');
    Object.assign(measure.style,{position:'fixed',left:'0',top:'0',width:'0',height:'0',visibility:'hidden',pointerEvents:'none'});
    measure.setAttribute('aria-hidden','true');
    measure.append(rectangle,primitive);
    document.body.append(measure);
    let start, outline;
    try {
      start=perimeter(rectangle,{x:w/2,y:0});
      outline=perimeter(primitive,{x:8,y:primitive.hasAttribute('r') ? 1.8 : 1.5});
    } catch (_) { return null; }
    finally { measure.remove(); }
    if(!start||!outline) return null;
    // Cut the real, already inert editor. Both panes stay in their original
    // layout until the moving edge meets the exact rendered sample.
    const shell = bounds.panel, pixels = sample.canvas;
    const rect = shell.getBoundingClientRect();
    if (['left','top','width','height'].some(k => Math.abs(rect[k] - bounds[k]) > 2)) return null;
    const cx = sample.from.x - bounds.left, cy = sample.from.y - bounds.top;
    const edge = document.createElement('span');
    const left = shell.clientLeft, top = shell.clientTop;
    Object.assign(edge.style, {position:'absolute', left:-left+'px', top:-top+'px',
      width:w+'px', height:h+'px', pointerEvents:'none', zIndex:10,
      background:'var(--atelier-'+piece+')'});
    edge.setAttribute('aria-hidden','true');
    // The material is a retained 2D canvas. Fit captures just the approved
    // half of a non-preserved WebGL buffer, aligned over its exact old bounds.
    const insert = !shell.contains(pixels);
    if (insert) {
      Object.assign(pixels.style, {position:'absolute', display:'block', pointerEvents:'none',
        left:cx-left-sample.width/2+'px', top:cy-top-sample.height/2+'px',
        width:sample.width+'px', height:sample.height+'px'});
      shell.append(pixels);
    }
    shell.dataset.assetPackage = piece;
    shell.dataset.assetContour = '';
    pixels.dataset.assetSample = '';
    shell.append(edge);

    const around = scale => outline.map(({x,y}) => ({x:cx+(x-8)*scale, y:cy+(y-8)*scale}));
    const seal = around(contourScale);
    const rim = around(Math.max(contourScale, Math.min(sample.width,sample.height)/14));
    const coords = points => points.map(({x,y}) => x.toFixed(2)+'px '+y.toFixed(2)+'px').join(',');
    const path = points => 'polygon('+coords(points)+')';
    // An opaque edge rolls in from the outside. The last opening seals
    // against the exact same SVG perimeter that starts the flight.
    const ring = points => 'polygon(evenodd, 0 0,100% 0,100% 100%,0 100%,0 0,'+
      coords([...points,points[0]])+')';
    const fold = start.map(({x,y},i) => ({
      x:x+(rim[i].x-x)*.32-(y/h-.5)*w*.075,
      y:y+(rim[i].y-y)*.32-(x/w-.5)*h*.032,
    }));
    const steps = [
      {points:start, offset:0, ease:'cubic-bezier(.3,.03,.46,1)'},
      {points:fold, offset:.155, ease:'cubic-bezier(.35,0,.37,1)'},
      {points:rim, offset:.34, ease:'cubic-bezier(.34,.1,.28,1)'},
      {points:seal, offset:contourSeal-.005},
    ];
    return {shell, scale:contourScale,
      remove() {
        delete shell.dataset.assetPackage;
        delete shell.dataset.assetContour;
        delete pixels.dataset.assetSample;
        if (insert) pixels.remove();
        edge.remove();
      },
      animate(duration, layers) {
        const options={duration,fill:'both'};
        layers.push(shell.animate([
          ...steps.map(({points,offset,ease})=>({clipPath:path(points),offset,easing:ease||'linear',visibility:'visible'})),
          {clipPath:path(seal), visibility:'hidden', offset:contourSeal},
          {clipPath:path(seal), visibility:'hidden'},
        ],options));
        layers.push(edge.animate(steps.map(({points,offset,ease},index) => {
          const inset = [0,.013,.08,1][index];
          const inner = points.map(({x,y}) => ({x:x+(cx-x)*inset,y:y+(cy-y)*inset}));
          return {clipPath:ring(inner),offset,easing:ease||'linear'};
        }),options));
      }};
  }

  function fly({piece, from, to, host = document.body, valid = () => true, stateValid = null, observe = [], direction = 'in', onDone, sample, sourceArt, packageBounds, destination}) {
    stop();
    const inView = point => Number.isFinite(point?.x) && Number.isFinite(point?.y) &&
      point.x >= 8 && point.y >= 8 && point.x <= innerWidth - 8 && point.y <= innerHeight - 8;
    if (!enabled() || !host?.isConnected || !valid() || !inView(from) || !inView(to) ||
        Math.hypot(to.x - from.x, to.y - from.y) < 12) return null;
    const disk = window.AtelierMotion?.microPiece?.(piece, 16);
    if (!disk || typeof disk.animate !== 'function') return null;
    const choreography = sample && planes[piece], retiring = packageBounds?.retiringRoot;
    const isRetired = () => retiring?.isConnected && retiring.inert && !retiring.classList.contains('active') &&
      !retiring.classList.contains('mounted');
    if (sample && (!choreography || !sample.canvas || !(sample.width > 0))) return null;
    if (packageBounds && !isRetired()) return null;
    const contour=packageBounds && sample ? contourShell(packageBounds,sample,disk,piece) : null;
    if (packageBounds && !contour) return null;
    const shape = sample ? document.createElement('span') : disk;
    shape.dataset.assetFlight = sample ? (piece === 'material' ? 'sphere' : piece) : '';
    shape.dataset.direction = direction;
    if (destination) shape.dataset.destination = destination;
    let contact, faces;
    const shell=contour?.shell;
    if (sample) {
      faces=contour ? [] : packageFaces(sample,piece);
      if (!faces) return null;
      shape.dataset.piece = piece;
      shape.setAttribute('aria-hidden', 'true');
      Object.assign(shape.style, {display:'grid', width:'16px', height:'16px', isolation:'isolate'});
      contact = document.createElement('span');
      contact.dataset.assetContact = '';
      Object.assign(contact.style, {gridArea:'1 / 1', width:'16px', height:'16px', borderRadius:piece==='material'?'50%':'5px',
        border:'1px solid currentColor', color:'var(--atelier-'+piece+')', boxSizing:'border-box',
        pointerEvents:'none', visibility:'hidden'});
      Object.assign(disk.style, {gridArea:'1 / 1', width:'16px', height:'16px', pointerEvents:'none', visibility:'hidden'});
      shape.append(disk, ...faces.map(face=>face.hinge), contact);
    }
    Object.assign(shape.style, {position:'fixed', zIndex:'var(--studio-layer-top, 10000)', left:'0', top:'0', pointerEvents:'none'});
    const pose = (x, y, scale, scaleY = scale) => 'translate3d('+(x - 8)+'px, '+(y - 8)+'px, 0) '+
      (scaleY === scale ? 'scale('+scale+')' : 'scale('+scale+', '+scaleY+')');
    const transform = contour ? pose(from.x,from.y,contour.scale) : pose(from.x, from.y, sample ? sample.width / 16 : .85,
      sample ? (sample.height || sample.width) / 16 : .85);
    shape.style.transform = transform;
    host.append(shape);
    // Take paint ownership only from an editor already dismissed by its real
    // action. Its discrete CSS exit must not paint behind the moving package.
    const ownsRetirement = !!shell && isRetired();
    if (ownsRetirement) retiring.setAttribute('data-asset-package-retired', '');
    let animation, raf, finished = false, borrowing = false;
    const layers = [];
    const lifecycle = new AbortController();
    const observers = [];
    function cancel() {
      if (finished) return;
      finished = true;
      if (active === cancel) active = null;
      cancelAnimationFrame(raf);
      lifecycle.abort();
      for (const observer of observers) observer.disconnect();
      animation?.cancel();
      for (const layer of layers) layer.cancel();
      shape.remove();
      contour?.remove();
      if (borrowing) sourceArt.removeAttribute('data-asset-borrowed');
      if (ownsRetirement) retiring.removeAttribute('data-asset-package-retired');
      onDone?.();
    }
    try {
      const duration = sample ? packageTimings[piece] : direction === 'back' ? 180 : 235;
      animation = shape.animate([
        {transform},
        ...(contour ? [
          {transform,offset:contourSeal},
          {transform,offset:contourLaunch,easing:'cubic-bezier(.20,.61,.34,1)'},
          {transform:pose(from.x+(to.x-from.x)*.81,from.y+(to.y-from.y)*.81,contour.scale*.89),offset:.91},
        ] : sample ? [
          {transform, offset:.29, easing:'cubic-bezier(.37,.04,.32,1)'},
          {transform:pose(from.x, from.y, 1), offset:sealAt},
          {transform:pose(from.x, from.y, 1), offset:launchAt, easing:'cubic-bezier(.18,.62,.39,1)'},
        ] : []),
        ...(!contour ? [{transform:pose(from.x + (to.x - from.x) * .89, from.y + (to.y - from.y) * .89, 1), offset:sample ? .89 : .78}] : []),
        {transform:pose(to.x, to.y, contour ? .83 : .68)},
      ], {duration, easing:sample ? 'linear' : window.AtelierMotion.ease.standard});
      if (sample) {
        // A Library card stays live. Only its exact pixels are borrowed for
        // the fold beat. Restore them on the seal or immediately on cancel.
        if (sourceArt?.isConnected) {
          borrowing = true;
          sourceArt.setAttribute('data-asset-borrowed', '');
          layers.push(sourceArt.animate([
            {visibility:'hidden'}, {visibility:'hidden',offset:sealAt},
            {visibility:'visible',offset:sealAt+.002}, {visibility:'visible'},
          ], {duration,fill:'both'}));
        }
        const reveal = piece === 'material'
          ? ['circle(0% at 50% 50%)','circle(56% at 50% 50%)']
          : piece === 'mesh' ? ['inset(0 100% 0 0)','inset(0)'] : ['inset(0 0 100% 0)','inset(0)'];
        for (const {hinge,mark,lead,hinged,closed} of faces) {
          layers.push(hinge.animate([
            {transform:'none', visibility:'visible'},
            {transform:'none', visibility:'visible', offset:lead, easing:'cubic-bezier(.27,.04,.48,.87)'},
            {transform:hinged, visibility:'visible', offset:.31},
            {transform:closed, visibility:'visible', offset:.47},
            {transform:closed, visibility:'visible', offset:.507},
            {transform:closed, visibility:'hidden', offset:.51},
            {transform:closed, visibility:'hidden'},
          ], {duration, fill:'both'}));
          if (mark) layers.push(mark.animate([
            {visibility:'hidden'}, {visibility:'hidden',offset:.055}, {visibility:'visible',offset:.06},
            {visibility:'visible',offset:.49}, {visibility:'hidden',offset:.51}, {visibility:'hidden'},
          ], {duration,fill:'both'}));
        }
        layers.push(
          disk.animate(contour ? [
            {visibility:'hidden'},
            {visibility:'hidden',offset:contourSeal-.001},
            {visibility:'visible',offset:contourSeal},
            {visibility:'visible'},
          ] : [
            {clipPath:reveal[0], visibility:'hidden'},
            {clipPath:reveal[0], visibility:'hidden', offset:.50},
            {clipPath:reveal[1], visibility:'visible', offset:sealAt},
            {clipPath:reveal[1], visibility:'visible'},
          ], {duration, fill:'both'}),
          contact.animate([
            {visibility:'hidden', opacity:0},
            {visibility:'hidden', opacity:0, offset:.92},
            {visibility:'visible', opacity:.68, transform:'scale(1.08)', offset:.96},
            {visibility:'visible', opacity:0, transform:'scale(1.4)'},
          ], {duration, fill:'both'}),
        );
        contour?.animate(duration, layers);
      }
    } catch (_) { cancel(); return null; }
    active = cancel;
    animation.finished.then(cancel, cancel);
    // Avoid per-frame layout/hit-test thrashing: re-run full geometric validation
    // only on scroll, DOM mutations, or endpoint resize; keep rAF layout-free.
    const checkFull = () => {
      if (active !== cancel) return;
      if (!enabled() || !shape.isConnected || (ownsRetirement && !isRetired()) || !valid()) cancel();
    };
    window.addEventListener('scroll', checkFull, {capture:true, passive:true, signal:lifecycle.signal});
    const watched = new Set([...observe, ...(ownsRetirement ? [retiring] : [])].filter(node => node?.isConnected));
    if (watched.size) {
      const mutation = new MutationObserver(checkFull);
      for (const node of watched) mutation.observe(node, {attributes:true, childList:true, subtree:true, attributeFilter:['class','hidden','style','open','inert','data-north-star','data-glyph-state']});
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
        if (active !== cancel) return;
        if (!enabled() || !shape.isConnected || (ownsRetirement && !isRetired()) || !poll()) cancel();
        else raf = requestAnimationFrame(verify);
      };
      raf = requestAnimationFrame(verify);
    }
    return cancel;
  }

  for (const event of ['pointerdown', 'keydown', 'wheel']) document.addEventListener(event, stop, {capture:true, passive:true});
  for (const event of ['resize', 'pagehide', 'atelier:preferences']) window.addEventListener(event, stop);
  systemOff.addEventListener('change', stop);
  document.addEventListener('visibilitychange', stop);
  window.AtelierAssetHandoff = Object.freeze({enabled, fly, visiblePoint, samplePixels, foldBounds, stop});
})();
