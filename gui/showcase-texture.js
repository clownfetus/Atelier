// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// The server only supplies original, already-compressed sRGB mip chains.
export function createCompressedTextureLoader(renderer, request) {
  const extensions = renderer?.extensions;
  const formats = new Map();
  if (extensions?.has('WEBGL_compressed_texture_s3tc_srgb')) formats.set('s3tc', [134, 138]);
  if (extensions?.has('EXT_texture_compression_bptc')) formats.set('bptc', [146]);
  if (!formats.size || !request) return null;

  const families = [...formats.keys()].join(',');
  const supported = new Set([...formats.values()].flat());
  let loader;
  return async (gameRel, signal) => {
    if (!/^characters\//i.test(gameRel)) return null;
    const requestSignal = AbortSignal.any([signal, AbortSignal.timeout(6000)]);
    const response = await request(
      '/api/showcase_texture_ktx2?' + new URLSearchParams({game_rel: gameRel, formats: families}),
      {signal: requestSignal},
    );
    if (!response.ok) return null;
    const data = await response.arrayBuffer();
    requestSignal.throwIfAborted();
    // Restrict the loader to formats uploaded by this GPU. VkFormat zero would
    // request a Basis transcode, for which this path has no need.
    if (data.byteLength < 80 || !supported.has(new DataView(data).getUint32(12, true))) return null;
    loader ||= import('three/addons/loaders/KTX2Loader.js').then(
      ({KTX2Loader}) => new KTX2Loader().detectSupport(renderer),
    );
    const ktx = await loader;
    requestSignal.throwIfAborted();
    return new Promise((resolve, reject) => ktx.parse(data, resolve, reject));
  };
}

export function createComparisonTextures(loadPng, loadCompressed, pngDelay = 150) {
  const controller = new AbortController();
  const {signal} = controller;
  const entries = new Map(), queue = [];
  let pendingCompressed = 0;

  function advance() {
    if (signal.aborted || pendingCompressed >= 2 || !queue.length) return;
    const {path, done} = queue.shift();
    pendingCompressed++;
    Promise.resolve().then(() => {
      signal.throwIfAborted();
      return loadCompressed(path, signal);
    }).then(done, () => done(null)).finally(() => {
      pendingCompressed--;
      advance();
    });
  }

  function load(path, bind) {
    if (signal.aborted) return Promise.resolve();
    if (entries.has(path)) {
      const entry = entries.get(path);
      entry.bindings.push(bind);
      if (entry.texture) bind(entry.texture);
      return entry.ready;
    }

    const entry = {bindings: [bind], texture: null, timer: null};
    entries.set(path, entry);
    entry.ready = new Promise(resolve => { entry.finish = resolve; });
    let pngStarted = false, pngFinished = false, compressedFinished = !loadCompressed;
    function show(texture, compressed = false) {
      if (signal.aborted || (entry.texture && !compressed)) {
        texture.dispose();
        return;
      }
      clearTimeout(entry.timer);
      const previous = entry.texture;
      entry.texture = texture;
      entry.bindings.forEach(apply => apply(texture));
      previous?.dispose();
      entry.finish();
    }
    function startPng() {
      if (signal.aborted || pngStarted || entry.texture) return;
      pngStarted = true;
      clearTimeout(entry.timer);
      Promise.resolve().then(() => {
        signal.throwIfAborted();
        return loadPng(path);
      }).then(texture => show(texture)).catch(() => {}).finally(() => {
        pngFinished = true;
        if (compressedFinished) entry.finish();
      });
    }
    if (loadCompressed) {
      entry.timer = setTimeout(startPng, pngDelay);
      queue.push({path, done(texture) {
        compressedFinished = true;
        if (texture) show(texture, true);
        else startPng();
        if (pngFinished) entry.finish();
      }});
      advance();
    } else {
      startPng();
    }
    return entry.ready;
  }

  function close() {
    controller.abort();
    queue.length = 0;
    for (const entry of entries.values()) {
      clearTimeout(entry.timer);
      entry.bindings.length = 0;
      entry.texture?.dispose();
      entry.finish();
    }
    entries.clear();
  }
  return {load, close};
}
