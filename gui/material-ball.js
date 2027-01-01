// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Local previews. No requests until a material editor or preview is opened.
(() => {
  'use strict';
  const retained = new Map(), byRevision = new Map();
  const projectEpoch = new Map();
  const MAX_IMAGES = 24;
  let rendererModule, tail = Promise.resolve();

  const keyFor = (gameRel, project) => JSON.stringify([project, gameRel]);
  const stale = () => new DOMException('Material preview superseded.', 'AbortError');
  const available = value => value?.ok === true && !value.hasColourId &&
    typeof value.revision === 'string' && value.revision.length > 0 &&
    typeof value.maps?.basecolour === 'string' && value.maps.basecolour.length > 0 &&
    Object.keys(value.maps).every(role => ['basecolour','normal','orm'].includes(role)) &&
    Array.isArray(value.options?.tint) && value.options.tint.length === 3 &&
    value.options.tint.every(Number.isFinite) &&
    ['roughness','metallic','normalStrength'].every(key => Number.isFinite(value.options[key]));
  function cached(gameRel, project) {
    return retained.get(keyFor(gameRel, project)) || null;
  }

  function invalidate(project) {
    if (typeof project !== 'string') return;
    projectEpoch.set(project, (projectEpoch.get(project) || 0) + 1);
    for (const [key, item] of retained) if (item.project === project) retained.delete(key);
    for (const [key, item] of byRevision) if (item.project === project) byRevision.delete(key);
    window.dispatchEvent(new CustomEvent('atelier:material-ball-invalidated', {detail:{project}}));
  }

  function retain(assetKey, revisionKey, image) {
    const previous = retained.get(assetKey);
    if (previous && previous.revisionKey !== revisionKey) byRevision.delete(previous.revisionKey);
    byRevision.delete(revisionKey);
    byRevision.set(revisionKey, image);
    retained.set(assetKey, image);
    while (byRevision.size > MAX_IMAGES) {
      const oldest = byRevision.keys().next().value;
      const entry = byRevision.get(oldest);
      byRevision.delete(oldest);
      if (retained.get(entry.assetKey) === entry) retained.delete(entry.assetKey);
    }
    return image;
  }

  async function open(gameRel, project, {signal, canvas, afterFlight, retryLoad} = {}) {
    const epoch = projectEpoch.get(project) || 0;
    const guard = () => {
      if (signal?.aborted || (projectEpoch.get(project) || 0) !== epoch || window.atelierProject?.() !== project) throw stale();
    };
    const assetKey = keyFor(gameRel, project);
    const before = retained.get(assetKey);
    const forget = () => {
      // Another request may have published a newer, valid still.
      if (!before || retained.get(assetKey) !== before) return;
      byRevision.delete(before.revisionKey);
      retained.delete(assetKey);
    };
    const get = async url => {
      guard();
      return window.atelierFetch(url, {signal, cache:'no-store'}, project);
    };
    try {
      guard();
      const response = await get('/api/material_ball?' + new URLSearchParams({game_rel:gameRel}));
      const spec = await response.json();
      guard();
      if (!response.ok || !available(spec) || spec.game_rel !== gameRel) {
        forget();
        const retryable = !response.ok || spec?.retryable || spec?.ok !== false;
        return {ok:false, hasColourId:!!spec?.hasColourId, reason:spec?.reason || 'Material preview unavailable.',
          ...(retryable ? {retryable:true} : {})};
      }
      const revisionKey = JSON.stringify([assetKey, spec.revision]);
      const previous = retained.get(assetKey);
      if (previous && (retryLoad || previous.revisionKey !== revisionKey)) {
        retained.delete(assetKey);
        byRevision.delete(previous.revisionKey);
      }
      const image = byRevision.get(revisionKey);
      if (canvas) {
        rendererModule ||= import('./material-ball-render.js').catch(error => { rendererModule = null; throw error; });
        const renderer = await rendererModule;
        const prepared = await renderer.prepare(spec, get, guard);
        try {
          guard();
          if (!image) {
            const src = prepared.standalone(canvas.width);
            retain(assetKey, revisionKey, Object.freeze({ok:true, src, note:spec.note, hasColourId:false, project, assetKey, revisionKey}));
          }
          return {ok:true, note:spec.note, signal:prepared.signal,
            draw:(draft, view) => prepared.draw(canvas, draft, view), dispose:prepared.dispose};
        } catch (error) { prepared.dispose(); throw error; }
      }
      if (image) return retain(assetKey, revisionKey, image);
      // Fetch the committed recipe immediately. Keep the new offscreen
      // WebGL render and readback out of the closing editor's flight.
      if (afterFlight) { await afterFlight; guard(); }
      const task = tail.then(async () => {
        guard();
        const existing = byRevision.get(revisionKey);
        if (existing) return retain(assetKey, revisionKey, existing);
        rendererModule ||= import('./material-ball-render.js').catch(error => { rendererModule = null; throw error; });
        const renderer = await rendererModule;
        guard();
        const src = await renderer.paint(spec, get, guard);
        guard();
        return retain(assetKey, revisionKey, Object.freeze({ok:true, src, label:'Material sphere preview · approximate',
          note:spec.note, hasColourId:!!spec.hasColourId, project, assetKey, revisionKey}));
      });
      tail = task.catch(() => {});
      return await task;
    } catch (error) {
      if (error?.name === 'AbortError') throw error;
      guard();
      forget();
      const reason = error?.name === 'MaterialTextureError'
        ? 'A preview texture could not load.' : 'The sphere preview could not load.';
      return {ok:false, retryable:true, reason:reason + ' Your material edits are unchanged.'};
    }
  }

  window.addEventListener('atelier:asset-updated', event => invalidate(event.detail?.project));
  window.AtelierMaterialBall = Object.freeze({open, live:open, cached, invalidate});
})();
