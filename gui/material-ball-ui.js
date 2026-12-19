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
  const stillMedia = typeof matchMedia === 'function'
    ? matchMedia('(prefers-reduced-motion: reduce), (forced-colors: active)') : null;
  const DEFAULT_YAW = .22;
  const paramKey = name => String(name).toLowerCase().replace(/[^a-z0-9]/g, '');
  const findScalar = (values, names) => values?.scalars?.findLast(row => names.includes(paramKey(row.name)));
  const findTint = values => values?.colors?.findLast(row => {
    const id = paramKey(row.name);
    return id === 'basecolortint' || id === 'basetint' || id === 'tint';
  });
  function liveSignature(values) {
    const tint = findTint(values)?.rgba;
    const rough = findScalar(values, ['roughness'])?.value;
    const metal = findScalar(values, ['metallic', 'metailic'])?.value;
    const normal = findScalar(values, ['normalintensity'])?.value;
    return [
      tint ? `${tint[0]},${tint[1]},${tint[2]}` : '',
      rough ?? '',
      metal ?? '',
      normal ?? '',
    ].join('|');
  }
  function liveValues(values) {
    const tintRow = findTint(values);
    const roughRow = findScalar(values, ['roughness']);
    const metalRow = findScalar(values, ['metallic', 'metailic']);
    const normalRow = findScalar(values, ['normalintensity']);
    return {
      tint: tintRow?.rgba?.slice(0, 3).map(v => Number.isFinite(v) ? Math.max(0, Math.min(8, v)) : 1) || null,
      roughness: Number.isFinite(roughRow?.value) ? Math.max(0, Math.min(1, roughRow.value)) : null,
      metallic: Number.isFinite(metalRow?.value) ? Math.max(0, Math.min(1, metalRow.value)) : null,
      normalIntensity: Number.isFinite(normalRow?.value) ? Math.max(0, Math.min(2, normalRow.value)) : null,
    };
  }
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
    const controls = document.createElement('div');
    controls.className = 'material-hero-actions';
    const resetAngle = document.createElement('button');
    resetAngle.type = 'button';
    resetAngle.className = 'btn btn-small material-hero-reset';
    resetAngle.textContent = 'Reset view';
    resetAngle.hidden = true;
    const peek = document.createElement('button');
    peek.type = 'button';
    peek.className = 'btn btn-small material-hero-peek';
    peek.textContent = 'Peek at saved';
    peek.hidden = true;
    peek.setAttribute('aria-pressed', 'false');
    peek.setAttribute('aria-keyshortcuts', 'P');
    const trial = document.createElement('button');
    trial.type = 'button';
    trial.className = 'btn btn-small material-hero-light';
    trial.hidden = true;
    controls.append(resetAngle, peek, trial);
    head.append(heading, controls);
    const plate = document.createElement('div');
    plate.className = 'material-hero-plate';
    const canvas = document.createElement('canvas');
    const dpr = Math.min(2, Math.max(1, window.devicePixelRatio || 1));
    canvas.width = canvas.height = Math.round(384 * dpr);
    canvas.setAttribute('role', 'img');
    canvas.setAttribute('aria-label', 'Live material sphere under preview lighting');
    canvas.title = 'Drag to inspect lighting angle · double-click to reset';
    canvas.hidden = true;
    const peekBadge = document.createElement('span');
    peekBadge.className = 'material-peek-badge';
    peekBadge.setAttribute('aria-hidden', 'true');
    peekBadge.textContent = 'Saved';
    peekBadge.hidden = true;
    const fallback = window.AtelierMotion?.microPiece?.('material', 62) || document.createElement('span');
    fallback.classList.add('material-ball-fallback');
    fallback.setAttribute('aria-hidden', 'true');
    plate.append(canvas, peekBadge, fallback);
    const status = document.createElement('p');
    status.className = 'material-ball-caption';
    status.setAttribute('role', 'status');
    const note = document.createElement('p');
    note.className = 'material-hero-note';
    note.textContent = 'Preview lighting · supported surface settings only';
    const hint = document.createElement('span');
    hint.textContent = ' · Drag sphere to inspect light · Focus Peek at saved and hold P, or toggle it.';
    hint.hidden = true;
    note.append(hint);
    const comparison = document.createElement('details');
    comparison.className = 'material-hero-readout';
    comparison.hidden = true;
    comparison.innerHTML = '<summary>Preview values and maps</summary><div></div>';
    const readout = comparison.lastElementChild;
    stage.append(head, plate, status, note, comparison);
    host.append(stage);
    host.hidden = false;

    const lifecycle = new AbortController();
    const events = {signal:lifecycle.signal};
    let controller, live, frame, ready = false, dirty = false, lastDraft;
    let peekMode, peekSignature, draftFrame, snapback, paintedState;
    let yaw = DEFAULT_YAW, pitch = 0, viewRevision = 0, lastView = -1, drag = null, orbitReturn = null;
    let peekWipe = null, lightSweep = null, stillLight = false, readoutStamp = '';
    const labels = {basecolour:'Base colour', normal:'Normal', orm:'Occlusion / roughness / metallic'};
    function paintReadout(values) {
      if (!comparison.open || !live?.describe) return;
      const saved = live.describe(null), draft = live.describe(values), sources = live.mapSources;
      const stamp = JSON.stringify([saved,draft,sources]);
      if (stamp === readoutStamp) return;
      readoutStamp = stamp;
      const maps = Object.entries(labels).flatMap(([role,label]) => sources[role] ? [[role,label,sources[role]]] : []);
      const tip = document.createElement('p');
      tip.textContent = 'Saved and draft use the same maps here. These are sphere preview inputs, not final in-game values.';
      const table = document.createElement('table');
      const head = table.createTHead().insertRow();
      for (const title of ['Preview input','Saved','Draft']) {
        const column = document.createElement('th');
        column.scope = 'col'; column.textContent = title; head.append(column);
      }
      const body = table.createTBody();
      const fmt = value => Array.isArray(value) ? value.join(' / ') : String(value);
      const fields = [['tint','Base tint (linear RGB)'],
        ['roughness',sources.orm ? 'Roughness multiplier' : 'Roughness'],
        ['metallic',sources.orm ? 'Metallic multiplier' : 'Metallic']];
      if (sources.normal) fields.push(['normalStrength','Normal strength']);
      for (const [key,title] of fields) {
        const row = body.insertRow(), name = document.createElement('th');
        name.scope = 'row'; name.textContent = title; row.append(name);
        row.insertCell().textContent = fmt(saved[key]);
        row.insertCell().textContent = fmt(draft[key]);
      }
      const paths = document.createElement('dl');
      for (const [,label,map] of maps) {
        const name = document.createElement('dt'), path = document.createElement('dd');
        name.textContent = label + (map.custom ? ' · Custom' : '');
        path.textContent = map.path;
        paths.append(name,path);
      }
      readout.replaceChildren(tip,table,paths);
    }
    const allowFullMotion = () => !document.hidden && !stillMedia?.matches &&
      window.AtelierMotionPolicy?.mode?.() === 'full';
    const owner = {project, refresh, snapshot, undoRoughness, snapbackDraft, update(changed) {
      dirty = changed;
      settleLight();
      if (peekMode && peekSignature !== liveSignature(draft())) stopPeek();
      schedule();
    }, dispose};
    heroes.set(host, owner);
    const owns = () => heroes.get(host) === owner && host.isConnected && current() &&
      window.atelierProject?.() === project;
    const announce = message => { if (status.textContent !== message) status.textContent = message; };
    const draftLabel = () => dirty ? 'Live preview · unsaved changes' : 'Live preview · saved values';
    const isRotated = () => Math.abs(yaw - DEFAULT_YAW) > .01 || Math.abs(pitch) > .01;
    function syncResetAngle() {
      resetAngle.hidden = !ready || canvas.hidden || !isRotated();
    }

    function clearPeekWipe() {
      peekWipe?.cancel?.();
      peekWipe = null;
    }
    function playPeekWipe(previousCanvas, reverse = false) {
      clearPeekWipe();
      if (!allowFullMotion() || !previousCanvas || canvas.hidden) return;
      previousCanvas.className = 'material-peek-wipe';
      previousCanvas.setAttribute('aria-hidden', 'true');
      plate.append(previousCanvas);
      const fromClip = 'inset(0 0 0 0)';
      const toClip = reverse ? 'inset(0 100% 0 0)' : 'inset(0 0 0 100%)';
      let anim;
      try {
        anim = previousCanvas.animate([{clipPath:fromClip}, {clipPath:toClip}],
          {duration:135, easing:window.AtelierMotion?.ease?.unfold || 'cubic-bezier(.16,1,.3,1)', fill:'forwards'});
      } catch (_) { previousCanvas.remove(); return; }
      const stop = () => {
        anim?.cancel();
        previousCanvas.remove();
        if (peekWipe?.cancel === stop) peekWipe = null;
      };
      peekWipe = {cancel:stop};
      anim.finished.then(stop, stop);
    }

    function syncTrial() {
      const full = allowFullMotion();
      trial.textContent = full ? 'Sweep light' : 'Change preview light';
      trial.hidden = !ready || canvas.hidden;
      trial.setAttribute('aria-disabled',String(!!lightSweep || !!peekMode));
      if (full) trial.removeAttribute('aria-pressed');
      else trial.setAttribute('aria-pressed',String(stillLight));
    }
    function settleLight() {
      if (lightSweep || stillLight) {
        lightSweep = null; stillLight = false; viewRevision++; schedule();
      }
      syncTrial();
    }
    trial.addEventListener('click',event => {
      if (!event.isTrusted || !ready || !owns() || lightSweep || peekMode || stage.closest('[inert]')) return;
      if (allowFullMotion()) lightSweep = {start:null};
      else stillLight = !stillLight;
      viewRevision++;
      syncTrial(); schedule();
    },events);
    stage.addEventListener('keydown',event => {
      if (event.key === 'Escape' && (lightSweep || stillLight)) {
        event.preventDefault(); event.stopPropagation(); settleLight();
      }
    },events);
    comparison.addEventListener('toggle',() => paintReadout(draft()),events);
    function startPeek(mode) {
      if (peekMode || !ready || peek.hidden || !owns() || canvas.hidden || document.hidden) return;
      settleLight();
      snapback = null;
      orbitReturn = null;
      peekMode = mode;
      syncTrial();
      peekSignature = liveSignature(draft());
      peek.setAttribute('aria-pressed', 'true');
      plate.dataset.peeking = 'true';
      peekBadge.hidden = false;
      schedule();
    }
    function stopPeek(repaint = true) {
      if (!peekMode) return;
      clearPeekWipe();
      let outgoing = null;
      if (repaint && allowFullMotion() && !canvas.hidden) {
        outgoing = document.createElement('canvas');
        outgoing.width = canvas.width; outgoing.height = canvas.height;
        outgoing.getContext('2d').drawImage(canvas, 0, 0);
      }
      peekMode = null;
      syncTrial();
      peekSignature = null;
      peek.setAttribute('aria-pressed', 'false');
      delete plate.dataset.peeking;
      peekBadge.hidden = true;
      if (draftFrame && owns()) {
        // A saved manifest can be invalidated before its replacement arrives.
        // Restore the draft pixels without asking the now-stale renderer.
        const context = canvas.getContext('2d');
        context.clearRect(0, 0, canvas.width, canvas.height);
        context.drawImage(draftFrame, 0, 0);
        if (outgoing) playPeekWipe(outgoing, true);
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
    window.addEventListener('blur', () => { stopPeek(); settleLight(); }, events);
    document.addEventListener('visibilitychange', () => { if (document.hidden) { clearPeekWipe(); stopPeek(); settleLight(); } }, events);
    window.addEventListener('atelier:preferences', clearPeekWipe, events);
    stillMedia?.addEventListener('change', clearPeekWipe, events);
    window.addEventListener('atelier:preferences', settleLight, events);
    stillMedia?.addEventListener('change', settleLight, events);

    // Interactive on-demand sphere orbit: renders strictly on drag frames, zero idle loop.
    function resetSphereView() {
      settleLight();
      if (!isRotated()) return;
      if (!allowFullMotion()) {
        yaw = DEFAULT_YAW; pitch = 0; viewRevision++; orbitReturn = null;
        syncResetAngle();
        schedule();
        return;
      }
      orbitReturn = {fromYaw:yaw, fromPitch:pitch, start:null};
      schedule();
    }
    resetAngle.addEventListener('click', resetSphereView, events);
    canvas.addEventListener('dblclick', () => { if (ready && !canvas.hidden) resetSphereView(); }, events);
    canvas.addEventListener('pointerdown', event => {
      if (!ready || canvas.hidden || event.button !== 0 || !event.isPrimary) return;
      settleLight();
      orbitReturn = null;
      drag = {id:event.pointerId, x:event.clientX, y:event.clientY, yaw, pitch};
      try { canvas.setPointerCapture?.(event.pointerId); } catch (_) {}
      plate.dataset.dragging = 'true';
    }, events);
    canvas.addEventListener('pointermove', event => {
      if (!drag || event.pointerId !== drag.id) return;
      const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
      yaw = drag.yaw + dx * .011;
      pitch = Math.max(-1.05, Math.min(1.05, drag.pitch + dy * .009));
      viewRevision++;
      syncResetAngle();
      schedule();
    }, events);
    const endDrag = event => {
      if (!drag || (event?.pointerId != null && event.pointerId !== drag.id)) return;
      if (canvas.hasPointerCapture?.(drag.id)) canvas.releasePointerCapture(drag.id);
      drag = null;
      delete plate.dataset.dragging;
    };
    canvas.addEventListener('pointerup', endDrag, events);
    canvas.addEventListener('pointercancel', endDrag, events);
    canvas.addEventListener('lostpointercapture', () => endDrag(), events);

    function snapshot() {
      if (!owns() || !ready || peekMode || canvas.hidden) return null;
      const rect = canvas.getBoundingClientRect();
      const x = rect.left + rect.width/2, y = rect.top + rect.height/2;
      if (!rect.width || !canvas.contains(document.elementFromPoint(x,y))) return null;
      const values = draft(), signature = liveSignature(values);
      // A confirmed save may arrive mid-Undo. Its receipt must never sample
      // interpolated pixels or compete with the newly confirmed tray flight.
      if (snapback?.signature === signature || orbitReturn || lightSweep || stillLight) {
        settleLight();
        if (orbitReturn) { yaw = DEFAULT_YAW; pitch = 0; orbitReturn = null; viewRevision++; }
        try { live.draw(values, {yaw, pitch}); } catch (_) { return null; }
        lastDraft = signature;
        lastView = viewRevision;
        paintedState = liveValues(values);
        snapback = null;
      }
      if (lastDraft !== signature) return null;
      const copy = document.createElement('canvas');
      copy.width = copy.height = 160;
      copy.getContext('2d').drawImage(canvas, 0, 0, 160, 160);
      return {canvas:copy, width:rect.width, from:{x,y}};
    }

    function drop() {
      clearPeekWipe();
      controller?.abort();
      live?.dispose();
      live = null;
      cancelAnimationFrame(frame);
      frame = null;
      lastDraft = undefined;
      lastView = -1;
      paintedState = null;
      snapback = null;
      orbitReturn = null;
      lightSweep = null; stillLight = false;
      readoutStamp = ''; comparison.hidden = true; readout.replaceChildren();
      syncTrial(); endDrag();
    }

    function dispose() {
      lifecycle.abort();
      draftFrame = null;
      drop();
    }
    function fallbackOnly(message) {
      peek.setAttribute('aria-disabled', 'true');
      resetAngle.hidden = trial.hidden = comparison.hidden = true;
      canvas.hidden = true;
      fallback.removeAttribute('hidden');
      announce(message);
    }
    function beginSnapback(fromState) {
      const next = draft(), toState = liveValues(next);
      if (!owns() || !ready || canvas.hidden || peekMode || !allowFullMotion() || !fromState) return;
      const changed = {};
      if (fromState.tint && toState.tint &&
          fromState.tint.some((v, i) => Math.abs(v - toState.tint[i]) > 1e-4))
        changed.tint = [fromState.tint, toState.tint];
      for (const field of ['roughness', 'metallic', 'normalIntensity']) {
        if (Number.isFinite(fromState[field]) && Number.isFinite(toState[field]) &&
            Math.abs(fromState[field] - toState[field]) > 1e-4)
          changed[field] = [fromState[field], toState[field]];
      }
      if (!Object.keys(changed).length) return;
      snapback = {changed, signature:liveSignature(next), start:null};
      schedule();
    }
    function undoRoughness(previous) {
      const next = draft(), target = findScalar(next, ['roughness'])?.value;
      if (!Number.isFinite(previous) || !Number.isFinite(target) || previous === target ||
          !Number.isFinite(paintedState?.roughness)) return;
      beginSnapback({...paintedState, roughness:Math.max(0, Math.min(1, paintedState.roughness))});
    }
    function snapbackDraft(previousDraft) {
      if (!previousDraft) return;
      beginSnapback(paintedState || liveValues(previousDraft));
    }
    function interpolateDraft(values, changed, ease) {
      let colors = values.colors, scalars = values.scalars;
      if (changed.tint) {
        const [a, b] = changed.tint;
        const targetRow = findTint(values);
        if (targetRow) {
          const rgb = a.map((v, i) => v + (b[i] - v) * ease);
          colors = values.colors.map(row => row === targetRow ? {...row, rgba:[rgb[0], rgb[1], rgb[2], row.rgba?.[3] ?? 1]} : row);
        }
      }
      const scalarDefs = [
        ['roughness', ['roughness']],
        ['metallic', ['metallic', 'metailic']],
        ['normalIntensity', ['normalintensity']],
      ];
      const replacements = new Map();
      for (const [field, names] of scalarDefs) {
        if (!changed[field]) continue;
        const row = findScalar(values, names);
        if (row) replacements.set(row, changed[field][0] + (changed[field][1] - changed[field][0]) * ease);
      }
      if (replacements.size) {
        scalars = values.scalars.map(row => replacements.has(row) ? {...row, value:replacements.get(row)} : row);
      }
      return {...values, colors, scalars};
    }
    function schedule() {
      if (!ready || frame != null || !owns()) return;
      frame = requestAnimationFrame(now => {
        frame = null;
        if (!ready || !owns()) return;
        const values = draft();
        const signature = liveSignature(values);
        try {
          if (orbitReturn) {
            if (!allowFullMotion()) {
              yaw = DEFAULT_YAW; pitch = 0; orbitReturn = null; viewRevision++;
            } else {
              orbitReturn.start ??= now;
              const t = Math.min(1, Math.max(0, (now - orbitReturn.start) / 180));
              const e = 1 - (1 - t) ** 3;
              yaw = orbitReturn.fromYaw + (DEFAULT_YAW - orbitReturn.fromYaw) * e;
              pitch = orbitReturn.fromPitch * (1 - e);
              viewRevision++;
              if (t === 1) orbitReturn = null;
            }
            syncResetAngle();
          }
          if (lightSweep && !allowFullMotion()) { lightSweep = null; viewRevision++; }
          let light = stillLight ? .72 : 0;
          if (lightSweep) {
            lightSweep.start ??= now;
            const t = Math.min(1,Math.max(0,(now-lightSweep.start)/620));
            light = t < 1 ? Math.sin(Math.PI*t) ** 2 : 0;
            viewRevision++;
            if (t === 1) lightSweep = null;
            else schedule();
          }
          const view = {yaw, pitch, light};
          if (snapback && (snapback.signature !== signature || !allowFullMotion() || peekMode)) snapback = null;
          if (snapback) {
            snapback.start ??= now;
            const t = Math.min(1, Math.max(0, (now - snapback.start) / 180));
            const ease = 1 - (1 - t) ** 3;
            const currentDraft = t === 1 ? values : interpolateDraft(values, snapback.changed, ease);
            live.draw(currentDraft, view);
            paintedState = liveValues(currentDraft);
            lastDraft = t === 1 ? signature : undefined;
            lastView = viewRevision;
            if (t === 1) snapback = null;
            else schedule();
          } else if (peekMode && draftFrame && viewRevision !== lastView) {
            live.draw(null, view);
            lastView = viewRevision;
          } else if (!draftFrame && (signature !== lastDraft || viewRevision !== lastView)) {
            live.draw(values, view);
            lastDraft = signature;
            lastView = viewRevision;
            paintedState = liveValues(values);
          }
          if (peekMode && !draftFrame) {
            const copy = document.createElement('canvas');
            copy.width = canvas.width;
            copy.height = canvas.height;
            copy.getContext('2d').drawImage(canvas, 0, 0);
            // No draft overrides: draw this exact saved manifest with the
            // same maps, camera and lighting as the working sphere.
            live.draw(null, view);
            lastView = viewRevision;
            draftFrame = copy;
            if (allowFullMotion()) {
              const wipeCopy = document.createElement('canvas');
              wipeCopy.width = copy.width; wipeCopy.height = copy.height;
              wipeCopy.getContext('2d').drawImage(copy, 0, 0);
              playPeekWipe(wipeCopy, false);
            }
          }
          if (orbitReturn) schedule();
          canvas.hidden = false;
          fallback.setAttribute('hidden', '');
          if (peek.hidden) peek.hidden = hint.hidden = false;
          if (peek.hasAttribute('aria-disabled')) peek.removeAttribute('aria-disabled');
          comparison.hidden = !live?.describe;
          paintReadout(values);
          syncResetAngle(); syncTrial();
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
    snapshot:host => heroes.get(host)?.snapshot(),
    undoRoughness:(host, value) => heroes.get(host)?.undoRoughness(value),
    snapbackDraft:(host, previous) => heroes.get(host)?.snapbackDraft(previous),
    update:(host, dirty) => heroes.get(host)?.update(dirty)});
})();
