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
  if (!layer.channel) return image;
  const canvas = document.createElement('canvas');
  canvas.width = image.naturalWidth;
  canvas.height = image.naturalHeight;
  const ctx = canvas.getContext('2d', {willReadFrequently: true});
  ctx.drawImage(image, 0, 0);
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

export function createGalleryStage(element, changed, reduced) {
  let skin = '', shape = '0', request = null, stage = null, canvas = null, scene = null;

  function draw(ctx, width, height) {
    if (!stage) return false;
    const wall = ctx.createRadialGradient(width * .5, height * .37, 0, width * .5, height * .41, Math.max(width * .61, height * .71));
    wall.addColorStop(0, stage.top || '#283749');
    wall.addColorStop(1, stage.bottom || '#0e141f');
    ctx.fillStyle = wall;
    ctx.fillRect(0, 0, width, height);
    drawLayer(ctx, stage.art, 0, 0, width, height, true);
    if (stage.floor?.color) {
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

  function use(nextSkin, nextShape = '0') {
    if (skin === nextSkin && shape === nextShape) return;
    skin = nextSkin;
    shape = nextShape;
    request?.abort();
    request = null;
    scene?.dispose();
    scene = null;
    delete element.dataset.gameScene;
    delete element.dataset.gameSceneMeshes;
    delete element.dataset.gameSceneMotion;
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
        const layers = [loaded.art, loaded.floor, loaded.emblem, loaded.emblem_light].filter(Boolean);
        await Promise.all(layers.map(async layer => { layer.image = await readImage(layer, active.signal); }));
        if (active.signal.aborted) return;
        stage = loaded;
        redraw();
        changed();
      })
      .catch(() => {});
    const query = new URLSearchParams({skin_id: skin, shape});
    fetch('/api/gallery_scene?' + query, {signal: active.signal})
      .then(response => response.ok ? response.json() : null)
      .then(async result => {
        if (!result?.ok || active.signal.aborted) return;
        const {loadGalleryScene} = await import('./viewport-gallery-scene.js');
        const loaded = await loadGalleryScene(result.bundle, active.signal, reduced);
        if (active.signal.aborted) { loaded?.dispose(); return; }
        if (!loaded) return;
        scene = loaded;
        element.dataset.gameScene = scene.level;
        element.dataset.gameSceneMeshes = String(scene.ready);
        element.dataset.gameSceneMotion = String(scene.moving);
        redraw();
        changed();
      })
      .catch(() => {});
  }

  function render(renderer) {
    if (!scene) return false;
    scene.render(renderer, renderer.domElement.width, renderer.domElement.height);
    renderer.clearDepth();
    return true;
  }

  return {use, draw, redraw, render};
}
