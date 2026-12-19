/* The saved material still is a deliberate view, not an exhaustive Library renderer. */
(() => {
  'use strict';
  const state = new WeakMap();
  function unmount(node) {
    if (!node) return;
    state.get(node)?.controller?.abort();
    state.delete(node);
    node.remove();
  }

  function panel(existing, {gameRel, project, current}) {
    const previous = state.get(existing);
    if (previous && previous.project === project && previous.gameRel === gameRel) {
      previous.current = current;
      return existing;
    }
    unmount(existing);
    if (!gameRel || !project) return null;
    const node = document.createElement('details');
    node.className = 'material-ball-panel inspector-section';
    const summary = document.createElement('summary');
    summary.textContent = 'Material sphere';
    const stage = document.createElement('div');
    stage.className = 'material-ball-stage';
    const figure = document.createElement('figure');
    const still = document.createElement('img');
    still.decoding = 'async'; still.alt = 'Saved material on a sphere'; still.hidden = true;
    const fallback = window.AtelierMotion?.microPiece?.('material', 36) || document.createElement('span');
    fallback.classList.add('material-ball-fallback');
    fallback.setAttribute('aria-hidden', 'true');
    figure.append(still, fallback);
    const caption = document.createElement('p');
    caption.className = 'material-ball-caption';
    caption.setAttribute('role', 'status');
    stage.append(figure, caption);
    node.append(summary, stage);
    const owner = {gameRel, project, current, controller:null};
    state.set(node, owner);

    function reset() {
      still.hidden = true;
      still.removeAttribute('src');
      fallback.removeAttribute('hidden');
    }
    function owns(controller) {
      return node.isConnected && node.open && owner.controller === controller && !controller.signal.aborted &&
        owner.current() && window.atelierProject?.() === project;
    }
    function show(result, controller) {
      if (!owns(controller)) return;
      stage.removeAttribute('aria-busy');
      if (!result?.ok || !result.src) {
        caption.textContent = result?.reason || 'A sphere preview is not available for this material.';
        return;
      }
      still.onerror = () => {
        if (!owns(controller)) return;
        reset();
        caption.textContent = 'The saved material preview could not be displayed.';
      };
      still.onload = () => {
        if (!owns(controller)) return;
        still.hidden = false; fallback.setAttribute('hidden', '');
      };
      still.alt = 'Approximate preview of the saved material on a sphere';
      still.src = result.src;
      caption.textContent = 'Saved material · preview lighting. Unsaved edits are not included.';
      window.dispatchEvent(new CustomEvent('atelier:material-ball-ready', {detail:{gameRel, project}}));
    }

    async function refresh() {
      owner.controller?.abort();
      const controller = owner.controller = new AbortController();
      reset();
      stage.removeAttribute('aria-busy');
      if (!owns(controller)) return;
      const renderer = window.AtelierMaterialBall;
      const cached = renderer?.cached(gameRel, project);
      if (cached) { show(cached, controller); return; }
      if (!renderer) { show(null, controller); return; }
      caption.textContent = 'Preparing the saved material…';
      stage.setAttribute('aria-busy', 'true');
      try { show(await renderer.open(gameRel, project, {signal:controller.signal}), controller); }
      catch (error) {
        if (error?.name === 'AbortError') {
          if (owns(controller)) {
            stage.removeAttribute('aria-busy');
            caption.textContent = 'Close and reopen Material sphere to load the latest saved values.';
          }
        } else show(null, controller);
      }
    }
    node.addEventListener('toggle', refresh);
    owner.invalidate = () => { if (node.open) refresh(); };
    return node;
  }

  const heroes = new WeakMap();
  function clearHero(host) {
    if (!host) return;
    heroes.get(host)?.dispose();
    heroes.delete(host);
    host.replaceChildren();
    host.hidden = true;
  }

  function hero(host, {gameRel, project, current, draft}) {
    clearHero(host);
    if (!gameRel || !project) return;
    const stage = document.createElement('section');
    stage.className = 'material-ball-hero';
    stage.setAttribute('aria-label', 'Material preview');
    const head = document.createElement('div');
    head.className = 'material-hero-head';
    const heading = document.createElement('h3');
    heading.textContent = 'Material preview';
    const peek = document.createElement('button');
    peek.type = 'button';
    peek.className = 'btn btn-small material-hero-peek';
    peek.textContent = 'Peek at saved';
    peek.hidden = true;
    peek.setAttribute('aria-pressed', 'false');
    peek.setAttribute('aria-keyshortcuts', 'P');
    head.append(heading, peek);
    const plate = document.createElement('div');
    plate.className = 'material-hero-plate';
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 384;
    canvas.setAttribute('role', 'img');
    canvas.setAttribute('aria-label', 'Live material sphere under preview lighting');
    canvas.hidden = true;
    const fallback = window.AtelierMotion?.microPiece?.('material', 62) || document.createElement('span');
    fallback.classList.add('material-ball-fallback');
    fallback.setAttribute('aria-hidden', 'true');
    plate.append(canvas, fallback);
    const status = document.createElement('p');
    status.className = 'material-ball-caption';
    status.setAttribute('role', 'status');
    const note = document.createElement('p');
    note.className = 'material-hero-note';
    note.textContent = 'Preview lighting · supported surface settings only';
    const hint = document.createElement('span');
    hint.textContent = ' · Focus Peek at saved and hold P, or toggle it.';
    hint.hidden = true;
    note.append(hint);
    stage.append(head, plate, status, note);
    host.append(stage);
    host.hidden = false;

    const lifecycle = new AbortController();
    const events = {signal:lifecycle.signal};
    let controller, live, frame, ready = false, dirty = false, lastDraft;
    let peekMode, peekSignature, draftFrame, snapback, paintedRoughness;
    const allowSnapback = () => !document.hidden && window.AtelierMotionPolicy?.mode?.() === 'full' &&
      !matchMedia('(prefers-reduced-motion: reduce), (forced-colors: active)').matches;
    const roughness = values => values?.scalars?.findLast(row =>
      String(row.name).toLowerCase().replace(/[^a-z0-9]/g, '') === 'roughness');
    const owner = {project, refresh, snapshot, undoRoughness, update(changed) {
      dirty = changed;
      if (peekMode && peekSignature !== JSON.stringify(draft())) stopPeek();
      schedule();
    }, dispose};
    heroes.set(host, owner);
    const owns = () => heroes.get(host) === owner && host.isConnected && current() &&
      window.atelierProject?.() === project;
    const announce = message => { if (status.textContent !== message) status.textContent = message; };
    const draftLabel = () => dirty ? 'Live preview · unsaved changes' : 'Live preview · saved values';

    function startPeek(mode) {
      if (peekMode || !ready || peek.hidden || !owns() || canvas.hidden || document.hidden) return;
      snapback = null;
      peekMode = mode;
      peekSignature = JSON.stringify(draft());
      peek.setAttribute('aria-pressed', 'true');
      schedule();
    }
    function stopPeek(repaint = true) {
      if (!peekMode) return;
      peekMode = null;
      peekSignature = null;
      peek.setAttribute('aria-pressed', 'false');
      if (draftFrame && owns()) {
        // A saved manifest can be invalidated before its replacement arrives.
        // Restore the draft pixels without asking the now-stale renderer.
        const context = canvas.getContext('2d');
        context.clearRect(0, 0, canvas.width, canvas.height);
        context.drawImage(draftFrame, 0, 0);
      }
      draftFrame = null;
      if (ready && owns()) announce(draftLabel());
      if (repaint) schedule();
    }
    peek.addEventListener('click', () => peekMode ? stopPeek() : startPeek('toggle'), events);
    peek.addEventListener('keydown', event => {
      if (event.defaultPrevented || event.isComposing || event.altKey || event.ctrlKey ||
          event.metaKey || event.shiftKey || stage.closest('[inert]')) return;
      if (event.key === 'Escape' && peekMode) {
        event.preventDefault();
        event.stopPropagation();
        stopPeek();
      } else if (event.key.toLowerCase() === 'p' && !event.repeat) {
        event.preventDefault();
        startPeek('hold');
      }
    }, events);
    peek.addEventListener('keyup', event => {
      if (event.key.toLowerCase() === 'p' && peekMode === 'hold') stopPeek();
    }, events);
    peek.addEventListener('blur', () => stopPeek(), events);
    window.addEventListener('blur', () => stopPeek(), events);
    document.addEventListener('visibilitychange', () => { if (document.hidden) stopPeek(); }, events);

    function snapshot() {
      if (!owns() || !ready || peekMode || canvas.hidden) return null;
      const rect = canvas.getBoundingClientRect();
      const x = rect.left + rect.width/2, y = rect.top + rect.height/2;
      if (!rect.width || !canvas.contains(document.elementFromPoint(x,y))) return null;
      const values = draft(), signature = JSON.stringify(values);
      // A confirmed save may arrive mid-Undo. Its receipt must never sample
      // interpolated pixels or compete with the newly confirmed tray flight.
      if (snapback?.signature === signature) {
        try { live.draw(values); } catch (_) { return null; }
        lastDraft = signature;
        paintedRoughness = roughness(values)?.value;
        snapback = null;
      }
      if (lastDraft !== signature) return null;
      const copy = document.createElement('canvas');
      copy.width = copy.height = 160;
      copy.getContext('2d').drawImage(canvas, 0, 0, 160, 160);
      return {canvas:copy, width:rect.width, from:{x,y}};
    }

    function drop() {
      controller?.abort();
      live?.dispose();
      live = null;
      cancelAnimationFrame(frame);
      frame = null;
      lastDraft = undefined;
      paintedRoughness = undefined;
      snapback = null;
    }

    function dispose() {
      lifecycle.abort();
      draftFrame = null;
      drop();
    }
    function fallbackOnly(message) {
      peek.setAttribute('aria-disabled', 'true');
      canvas.hidden = true;
      fallback.removeAttribute('hidden');
      announce(message);
    }
    function undoRoughness(previous) {
      const next = draft(), target = roughness(next)?.value;
      if (!owns() || !ready || canvas.hidden || peekMode || !allowSnapback() ||
          !Number.isFinite(previous) || !Number.isFinite(target) || previous === target ||
          !Number.isFinite(paintedRoughness)) return;
      const from = Math.max(0, Math.min(1, paintedRoughness));
      const to = Math.max(0, Math.min(1, target));
      if (from === to) return;
      snapback = {from, to, signature:JSON.stringify(next), start:null};
      schedule();
    }
    function schedule() {
      if (!ready || frame != null || !owns()) return;
      frame = requestAnimationFrame(now => {
        frame = null;
        if (!ready || !owns()) return;
        const values = draft();
        const signature = JSON.stringify(values);
        try {
          if (snapback && (snapback.signature !== signature || !allowSnapback() || peekMode)) snapback = null;
          if (snapback) {
            snapback.start ??= now;
            const t = Math.min(1, Math.max(0, (now - snapback.start) / 180));
            const next = snapback.from + (snapback.to - snapback.from) * (1 - (1 - t) ** 3);
            const targetRow = roughness(values);
            live.draw(t === 1 ? values : {...values, scalars:values.scalars.map(row =>
              row === targetRow ? {...row, value:next} : row)});
            paintedRoughness = next;
            lastDraft = t === 1 ? signature : undefined;
            if (t === 1) snapback = null;
            else schedule();
          } else if (!draftFrame && signature !== lastDraft) {
            live.draw(values);
            lastDraft = signature;
            paintedRoughness = roughness(values)?.value;
          }
          if (peekMode && !draftFrame) {
            const copy = document.createElement('canvas');
            copy.width = canvas.width;
            copy.height = canvas.height;
            copy.getContext('2d').drawImage(canvas, 0, 0);
            // No draft overrides: draw this exact saved manifest with the
            // same maps, camera and lighting as the working sphere.
            live.draw(null);
            draftFrame = copy;
          }
          canvas.hidden = false;
          fallback.setAttribute('hidden', '');
          if (peek.hidden) peek.hidden = hint.hidden = false;
          if (peek.hasAttribute('aria-disabled')) peek.removeAttribute('aria-disabled');
          announce(peekMode ? 'Saved preview · your draft is unchanged' : draftLabel());
        } catch (_) {
          stopPeek(false);
          ready = false;
          drop();
          fallbackOnly('Preview unavailable. Your material edits are unchanged.');
        }
      });
    }
    async function refresh() {
      stopPeek(false);
      peek.setAttribute('aria-disabled', 'true');
      ready = false;
      drop();
      if (!owns()) return;
      const next = controller = new AbortController();
      // Keep the last exact frame visible during a save on the same editor.
      if (canvas.hidden) announce('Preparing material preview…');
      try {
        const result = await window.AtelierMaterialBall?.live(gameRel, project, {signal:next.signal, canvas});
        if (next.signal.aborted || !owns()) { result?.dispose?.(); return; }
        if (!result?.ok) {
          fallbackOnly(result?.reason || 'A sphere preview is not available for this material.');
          return;
        }
        live = result;
        ready = true;
        schedule();
        window.dispatchEvent(new CustomEvent('atelier:material-ball-ready', {detail:{gameRel, project}}));
      } catch (error) {
        if (!next.signal.aborted && owns() && error?.name !== 'AbortError')
          fallbackOnly('Preview unavailable. Your material edits are unchanged.');
      }
    }
    refresh();
  }

  function projectChanged(project) {
    const host = document.getElementById('mat-stage'), owner = heroes.get(host);
    if (owner && owner.project !== project) clearHero(host);
  }

  window.addEventListener('atelier:material-ball-invalidated', event => {
    const main = heroes.get(document.getElementById('mat-stage'));
    if (main?.project === event.detail?.project) main?.refresh();
    for (const node of document.querySelectorAll('.material-ball-panel')) {
      const owner = state.get(node);
      if (owner?.project === event.detail?.project) owner.invalidate();
    }
  });
  window.AtelierMaterialBallUI = Object.freeze({panel, unmount, hero, clearHero, projectChanged,
    snapshot:host => heroes.get(host)?.snapshot(), undoRoughness:(host, value) => heroes.get(host)?.undoRoughness(value), update:(host, dirty) => heroes.get(host)?.update(dirty)});
})();
