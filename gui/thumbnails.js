// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Per-grid thumbnail delivery. Cached images load immediately; polling recovers missed SSE.
(() => {
  // Paint at the display's pixel density so a large catalogue image does not alias
  // when the browser scales it into a card. Keep the source image for loading and fallback.
  function resizePortraits(entries) {
    const pixelRatio = window.devicePixelRatio;
    for (const {target: img, contentRect} of entries) {
      const width = Math.round(contentRect.width * pixelRatio);
      const height = Math.round(contentRect.height * pixelRatio);
      if (!width || !height || !img.naturalWidth || !img.naturalHeight) continue;

      const canvas = img.nextElementSibling || document.createElement('canvas');
      if (canvas.isConnected && canvas.width === width && canvas.height === height) continue;
      const context = canvas.getContext('2d');
      if (!context) continue;
      canvas.width = width;
      canvas.height = height;
      context.imageSmoothingQuality = 'high';

      // Match object-fit: cover and object-position: center bottom on the source image.
      const scale = Math.max(width / img.naturalWidth, height / img.naturalHeight);
      const sourceWidth = width / scale;
      const sourceHeight = height / scale;
      context.drawImage(img, (img.naturalWidth - sourceWidth) / 2, img.naturalHeight - sourceHeight,
        sourceWidth, sourceHeight, 0, 0, width, height);
      if (!canvas.isConnected) {
        canvas.setAttribute('aria-hidden', 'true');
        img.after(canvas);
      }
    }
  }

  // Private, per-tab ordering. An AbortController cannot retract a request the
  // server already accepted, and new grids must supersede the tab's old ranges.
  function createViewportId() {
    try {
      const random = window.crypto?.getRandomValues(new Uint8Array(16));
      if (random) return Array.from(random, byte => byte.toString(16).padStart(2, '0')).join('');
    } catch (_) { /* The host can block Web Crypto; use the legacy queue. */ }
    return null;
  }
  const viewportId = createViewportId();
  const visibleLimit = 256;
  let viewportGeneration = 0;
  // A virtual card is disposable; an asset revision is not a fresh arrival
  // every time its row re-enters the viewport. Retain keys, never image data.
  const arrivals = new Set();
  function firstArrival(project, card) {
    const key = JSON.stringify([project, card.game_rel, card.token, card.previewRevision]);
    if (arrivals.has(key)) return false;
    arrivals.add(key);
    if (arrivals.size > 4096) arrivals.delete(arrivals.values().next().value);
    return true;
  }

  function create({project, request, makeFallback}) {
    const entries = new Map(), requests = new Set(), requeued = new Set();
    const portraitSizes = new ResizeObserver(resizePortraits);
    const portraitBox = 'devicePixelContentBoxSize' in ResizeObserverEntry.prototype
      ? 'device-pixel-content-box' : 'content-box';
    let destroyed = false, timer = null, checking = false, deadline = 0, view = null;
    const usesArtwork = entry => entry.card.thumbnail && !entry.card.imported;
    const needsPreview = entry => !usesArtwork(entry) && !entry.loaded && !entry.failed;
    const remaining = () => [...entries.values()].filter(e =>
      e.queued && needsPreview(e) && (!view || view.keys.has(e.card.game_rel)));
    const viewPayload = range => ({
      game_rels: range.names, viewport: viewportId, generation: range.generation,
    });

    function fail(entry, message = 'Preview unavailable — right-click to retry') {
      if (destroyed || entry.loaded) return;
      clearTimeout(entry.imageTimer);
      entry.reading = false;
      entry.failed = true;
      entry.img.style.display = 'none';
      entry.thumb.dataset.previewState = 'error';
      entry.thumb.title = message;
      if (!entry.fallback) {
        entry.fallback = makeFallback(entry.card);
        entry.thumb.appendChild(entry.fallback);
      }
      entry.fallback.hidden = false;
      if (view && !remaining().length) schedule();
    }

    function load(entry, fresh = false) {
      // Repeated cached snapshots must not restart a slow, valid image response.
      if (destroyed || (entry.reading && entry.cacheAttempt && fresh)) return;
      entry.failed = false;
      entry.reading = true;
      entry.cacheAttempt = fresh;
      clearTimeout(entry.imageTimer);
      entry.imageTimer = setTimeout(() => fail(entry, 'Preview timed out — right-click to retry'), 30000);
      if (!entry.loaded) entry.thumb.dataset.previewState = 'loading';
      if (usesArtwork(entry)) {
        entry.img.src = entry.card.thumbnail;
      } else {
        const query = new URLSearchParams({game_rel: entry.card.game_rel, _project: project});
        if (fresh) query.set('_t', String(Date.now()));
        entry.img.src = `/api/thumb?${query}`;
      }
    }

    function attach(card, img, thumb) {
      const entry = {card, img, thumb, loaded: false, failed: false,
        reading: false, cacheAttempt: false, queued: false, imageTimer: null, fallback: null};
      entries.set(card.game_rel, entry);
      thumb.dataset.previewState = 'loading';
      img.style.display = 'none';
      img.onload = () => {
        if (destroyed || entries.get(card.game_rel) !== entry) return;
        const first = !entry.loaded && !usesArtwork(entry) && firstArrival(project, card);
        clearTimeout(entry.imageTimer); entry.reading = false;
        entry.loaded = true; entry.failed = false;
        img.style.display = '';
        entry.fallback?.remove(); entry.fallback = null;
        thumb.dataset.previewState = 'ready';
        thumb.removeAttribute('title');
        // Ready artwork and cache hits are static. Only confirm a successful
        // decode after a real cache miss; edited pixels own their own swap.
        if (first && entry.missed && entry.cacheAttempt) {
          window.AtelierPolish?.play(img, [{clipPath:'inset(0 0 15% 0)'}, {clipPath:'inset(0)'}],
            AtelierMotion.fastMs, AtelierMotion.ease.standard);
        }
        if (!remaining().length) schedule();
      };
      img.onerror = () => {
        if (destroyed || entries.get(card.game_rel) !== entry) return;
        clearTimeout(entry.imageTimer); entry.reading = false;
        entry.loaded = false;
        if (usesArtwork(entry) || entry.cacheAttempt || entry.failed) fail(entry);
        else entry.missed = true;
        // A cache miss while queued is recovered by ready/status, not treated as failure yet.
      };
      load(entry);
    }

    function detach(img) {
      portraitSizes.unobserve(img);
      const path = img.dataset.gameRel, entry = entries.get(path);
      if (entry?.img !== img) return;
      clearTimeout(entry.imageTimer);
      entries.delete(path);
      requeued.delete(path);
    }

    async function post(path, payload) {
      const controller = new AbortController();
      requests.add(controller);
      const timeout = setTimeout(() => controller.abort(), 15000);
      try {
        return await request(path, {method: 'POST', signal: controller.signal,
          headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)});
      } finally { clearTimeout(timeout); requests.delete(controller); }
    }

    function apply(status) {
      for (const gr of status.cached || []) {
        const entry = entries.get(gr);
        if (entry && !entry.loaded) {
          load(entry, true);
        }
      }
      for (const gr of status.failed || []) {
        const entry = entries.get(gr);
        if (entry) fail(entry, status.errors?.[gr] || undefined);
      }
    }

    function schedule() {
      clearTimeout(timer);
      if (destroyed) return;
      if (remaining().length) timer = setTimeout(check, 2000);
      else if (view?.overflow) {
        // Exceptionally large viewports drain one bounded set before asking for
        // the rest. Ordinary grid sizes need just the first visible set.
        const selected = view;
        selected.overflow = false;
        queueMicrotask(() => {
          if (!destroyed && view === selected) start(false, selected.paths, true);
        });
      }
    }

    async function check() {
      if (destroyed || checking || !remaining().length) return;
      if (deadline && Date.now() >= deadline) {
        remaining().forEach(e => fail(e, 'Preview timed out — right-click to retry'));
        return;
      }
      checking = true;
      const selected = view;
      try {
        const status = await post('/api/thumb_status', {game_rels: remaining().map(e => e.card.game_rel)});
        if (destroyed || view !== selected) return;
        if (!status?.ok) throw Error('Thumbnail status unavailable');
        apply(status);
        // A backend restart loses queued jobs, but the visible grid can enqueue them once again.
        const missing = (status.missing || []).filter(gr => entries.has(gr));
        const retry = missing.filter(gr => !requeued.has(gr));
        missing.filter(gr => requeued.has(gr)).forEach(gr => fail(entries.get(gr)));
        if (retry.length) {
          retry.forEach(gr => requeued.add(gr));
          const resumed = await post('/api/prefetch_thumbs', selected ? viewPayload(selected) : {game_rels: retry});
          if (!destroyed && view === selected && resumed?.ok) apply(resumed);
        }
      } catch (_) {
        if (!destroyed && view === selected) {
          // Includes older backends without a status endpoint: one final cache read,
          // then a truthful fallback instead of an unbounded spinner.
          remaining().forEach(e => load(e, true));
        }
      } finally { checking = false; schedule(); }
    }

    async function start(retry = false, paths = null, refill = false) {
      if (destroyed) return;
      const candidates = paths ? paths.map(path => entries.get(path)).filter(Boolean) : [...entries.values()];
      let batch, payload;
      if (paths && viewportId) {
        const selection = candidates.filter(entry => !usesArtwork(entry)).map(e => e.card.game_rel).join('\0');
        if (!refill && view?.selection === selection) return;
        const needed = candidates.filter(needsPreview);
        batch = needed.slice(0, visibleLimit);
        if (!batch.length && !view) return;
        const names = batch.map(entry => entry.card.game_rel);
        view = {selection, paths, names, keys: new Set(names), generation: ++viewportGeneration,
          overflow: needed.length > visibleLimit};
        // Old status replies should not replace the new viewport; releasing
        // their HTTP requests does not cancel any already-running native work.
        requests.forEach(controller => controller.abort());
        payload = viewPayload(view);
      } else {
        batch = candidates.filter(entry => !entry.queued && needsPreview(entry));
        if (!batch.length) return;
        payload = {game_rels: batch.map(entry => entry.card.game_rel)};
      }
      const selected = view;
      for (const entry of batch) entry.queued = true;
      deadline = Date.now() + 180000;
      try {
        const status = await post('/api/prefetch_thumbs', {...payload, ...(retry ? {retry: true} : {})});
        if (destroyed || view !== selected) return;
        if (!status?.ok) throw Error('Thumbnail request unavailable');
        apply(status);
      } catch (_) {
        if (!destroyed && view === selected) {
          batch.filter(e => entries.get(e.card.game_rel) === e && needsPreview(e)).forEach(e => load(e, true));
        }
      }
      if (view === selected) schedule();
    }

    function handleEvent(data) {
      if (destroyed) return;
      const entry = entries.get(data.game_rel);
      if (!entry || usesArtwork(entry)) return;
      if (data.thumb_ready) {
        load(entry, true);
      } else if (data.thumb_failed) fail(entry, data.error || undefined);
    }

    function observePortrait(img) {
      if (!destroyed) portraitSizes.observe(img, {box: portraitBox});
    }

    function destroy() {
      destroyed = true;
      portraitSizes.disconnect();
      clearTimeout(timer);
      requests.forEach(controller => controller.abort());
      if (view?.names.length) {
        // Leaving a virtual grid for an empty/non-virtual surface still retires
        // that tab's unstarted work. Do not await or repaint from this message.
        post('/api/prefetch_thumbs', viewPayload({names: [], generation: ++viewportGeneration})).catch(() => {});
      }
      entries.forEach(entry => {
        clearTimeout(entry.imageTimer);
        entry.img.onload = null; entry.img.onerror = null;
      });
      entries.clear();
    }
    return {attach, detach, observePortrait, start, handleEvent, reconcile: check, destroy};
  }
  window.AtelierThumbnails = Object.freeze({create});
})();
