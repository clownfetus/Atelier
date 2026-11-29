function readImage(layer, signal) {
  if (!layer?.texture || signal.aborted) return Promise.resolve(null);
  const query = new URLSearchParams({game_rel: layer.texture, original: '1', max_dim: '1536'});
  return new Promise(resolve => {
    const image = new Image();
    image.decoding = 'async';
    const settle = result => { signal.removeEventListener('abort', cancel); resolve(result); };
    const cancel = () => { image.removeAttribute('src'); settle(null); };
    signal.addEventListener('abort', cancel, {once: true});
    image.onload = () => {
      try { settle(prepareImage(image, layer)); }
      catch { settle(null); }
    };
    image.onerror = () => settle(null);
    image.src = `/api/texture_png?${query}`;
  });
}

function prepareImage(image, layer) {
  if (!layer.channel && !layer.crop) return image;
  const canvas = document.createElement('canvas');
  const [x, y, w, h] = layer.crop || [0, 0, 1, 1];
  canvas.width = Math.max(1, Math.round(image.naturalWidth * w));
  canvas.height = Math.max(1, Math.round(image.naturalHeight * h));
  const ctx = canvas.getContext('2d', {willReadFrequently: true});
  ctx.drawImage(image, x * image.naturalWidth, y * image.naturalHeight, canvas.width, canvas.height,
    0, 0, canvas.width, canvas.height);
  if (layer.channel === 'red') {
    const pixels = ctx.getImageData(0, 0, canvas.width, canvas.height);
    for (let i = 0; i < pixels.data.length; i += 4) pixels.data[i + 3] *= pixels.data[i] / 255;
    ctx.putImageData(pixels, 0, 0);
  }
  if (layer.color) {
    ctx.globalCompositeOperation = 'source-in';
    ctx.fillStyle = layer.color;
    ctx.fillRect(0, 0, canvas.width, canvas.height);
  }
  if (layer.feather) {
    ctx.globalCompositeOperation = 'destination-in';
    for (const [endX, endY] of [[canvas.width, 0], [0, canvas.height]]) {
      const edges = ctx.createLinearGradient(0, 0, endX, endY);
      edges.addColorStop(0, 'transparent');
      edges.addColorStop(layer.feather, 'black');
      edges.addColorStop(1 - layer.feather, 'black');
      edges.addColorStop(1, 'transparent');
      ctx.fillStyle = edges;
      ctx.fillRect(0, 0, canvas.width, canvas.height);
    }
  }
  return canvas;
}

function drawLayer(ctx, layer, x, y, width, height, cover = false) {
  if (!layer?.image) return;
  const image = layer.image;
  const scale = (cover ? Math.max : Math.min)(width / image.width, height / image.height);
  const w = image.width * scale, h = image.height * scale;
  ctx.globalAlpha = layer.opacity ?? 1;
  ctx.drawImage(image, x + (width - w) / 2, y + (height - h) / 2, w, h);
  ctx.globalAlpha = 1;
}

export function createGalleryStage(element, changed) {
  let skin = '', request = null, stage = null, canvas = null;

  function draw(ctx, width, height) {
    if (!stage) return false;
    const wall = ctx.createRadialGradient(width * .5, height * .37, 0, width * .5, height * .41, Math.max(width * .61, height * .71));
    wall.addColorStop(0, stage.top || '#283749');
    wall.addColorStop(1, stage.bottom || '#0e141f');
    ctx.fillStyle = wall;
    ctx.fillRect(0, 0, width, height);
    drawLayer(ctx, stage.art, 0, 0, width, height, true);
    for (const layer of stage.environment || []) {
      const [x, y, w, h] = layer.bounds;
      drawLayer(ctx, layer, x * width, y * height, w * width, h * height, layer.cover);
    }
    if (stage.floor?.color && !stage.environment?.length) {
      const floor = ctx.createLinearGradient(0, height * .69, 0, height);
      floor.addColorStop(0, `${stage.floor.color}00`);
      floor.addColorStop(1, stage.floor.color);
      ctx.fillStyle = floor;
      ctx.fillRect(0, height * .69, width, height * .31);
      drawLayer(ctx, stage.floor, 0, height * .79, width, height * .21);
    }
    drawLayer(ctx, stage.emblem, 0, 0, width, height * .91);
    drawLayer(ctx, stage.emblem_light, 0, 0, width, height * .91);
    return true;
  }

  function redraw() {
    if (!stage) { canvas?.remove(); canvas = null; return; }
    if (!canvas) {
      canvas = document.createElement('canvas');
      canvas.className = 'vp-game-backdrop';
      canvas.setAttribute('aria-hidden', 'true');
      element.prepend(canvas);
    }
    canvas.width = Math.max(1, canvas.clientWidth);
    canvas.height = Math.max(1, canvas.clientHeight);
    draw(canvas.getContext('2d'), canvas.width, canvas.height);
  }

  function use(nextSkin) {
    if (skin === nextSkin) return;
    skin = nextSkin;
    request?.abort();
    request = null;
    stage = null;
    redraw();
    if (!skin) return;
    const active = new AbortController();
    request = active;
    fetch(`/api/gallery_stage?skin_id=${encodeURIComponent(skin)}`, {signal: active.signal})
      .then(res => res.ok ? res.json() : null)
      .then(async result => {
        if (!result?.ok || active.signal.aborted || !Object.keys(result.stage || {}).length) return;
        const loaded = {...result.stage};
        const layers = [loaded.art, loaded.floor, loaded.emblem, loaded.emblem_light, ...(loaded.environment || [])].filter(Boolean);
        await Promise.all(layers.map(async layer => { layer.image = await readImage(layer, active.signal); }));
        if (active.signal.aborted) return;
        if (loaded.environment) loaded.environment = loaded.environment[0]?.image
          ? loaded.environment.filter(layer => layer.image) : [];
        stage = loaded;
        redraw();
        changed();
      })
      .catch(() => {});
  }

  return {use, draw, redraw};
}
