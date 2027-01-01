// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
/* The saved material still is a deliberate view, not an exhaustive Library renderer. */
(() => {
  'use strict';
  const state = new WeakMap();
  function retryButton(refresh) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'btn btn-small material-ball-retry';
    button.textContent = 'Retry preview';
    button.hidden = true;
    button.addEventListener('click', () => {
      if (!button.hasAttribute('aria-disabled')) refresh();
    });
    return button;
  }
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
    const retry = retryButton(() => refresh(true));
    const details = document.createElement('div');
    details.append(caption, retry);
    stage.append(figure, details);
    node.append(summary, stage);
    const owner = {gameRel, project, current, controller:null};
    state.set(node, owner);

    function reset() {
      still.onerror = still.onload = null;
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
      function finish(message, retryable) {
        stage.removeAttribute('aria-busy');
        caption.textContent = message;
        retry.removeAttribute('aria-disabled');
        if (!retryable && document.activeElement === retry) summary.focus({preventScroll:true});
        retry.hidden = !retryable;
      }
      if (!result?.ok || !result.src) {
        finish(result?.reason || 'A sphere preview is not available for this material.', result?.retryable);
        return;
      }
      still.onerror = () => {
        if (!owns(controller)) return;
        reset();
        finish('The saved material preview could not be displayed.', true);
      };
      still.onload = () => {
        if (!owns(controller)) return;
        still.hidden = false; fallback.setAttribute('hidden', '');
        finish('Saved material · preview lighting. Unsaved edits are not included.' + (result.note ? ' ' + result.note : ''));
        window.dispatchEvent(new CustomEvent('atelier:material-ball-ready', {detail:{gameRel, project}}));
      };
      still.alt = 'Approximate preview of the saved material on a sphere';
      still.src = result.src;
    }

    async function refresh(retryLoad = false) {
      owner.controller?.abort();
      const controller = owner.controller = new AbortController();
      reset();
      stage.removeAttribute('aria-busy');
      if (!owns(controller)) return;
      const renderer = window.AtelierMaterialBall;
      const cached = renderer?.cached(gameRel, project);
      retry.setAttribute('aria-disabled', 'true');
      if (cached && !retryLoad) { show(cached, controller); return; }
      if (!renderer) { show(null, controller); return; }
      caption.textContent = 'Preparing the saved material…';
      stage.setAttribute('aria-busy', 'true');
      try { show(await renderer.open(gameRel, project, {signal:controller.signal, retryLoad}), controller); }
      catch (_) { show({reason:'The saved preview could not load.', retryable:true}, controller); }
    }
    node.addEventListener('toggle', () => refresh());
    owner.invalidate = () => { if (node.open) refresh(); };
    return node;
  }

  const heroes = new WeakMap();
  const stillMedia = typeof matchMedia === 'function'
    ? matchMedia('(prefers-reduced-motion: reduce), (forced-colors: active)') : null;
  const DEFAULT_YAW = .22;
  const paramKey = name => String(name).toLowerCase().replace(/[^a-z0-9]/g, '');
  function findParam(rows, names) {
    for (const name of names) {
      const row = rows?.findLast(item => paramKey(item.name) === name);
      if (row) return row;
    }
  }
  const findScalar = (values, names) => findParam(values?.scalars, names);
  const normalNames = ['normalintensity', 'normalintensityb'];
  const findTint = values => findParam(values?.colors, ['basecolortint', 'basetint', 'basecolormul', 'tint']);
  function liveSignature(values) {
    const tint = findTint(values)?.rgba;
    const rough = findScalar(values, ['roughness'])?.value;
    const metal = findScalar(values, ['metallic', 'metailic'])?.value;
    const normal = findScalar(values, normalNames)?.value;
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
    const normalRow = findScalar(values, normalNames);
    return {
      tint: tintRow?.rgba?.slice(0, 3).map(v => Number.isFinite(v) ? Math.max(0, Math.min(8, v)) : 1) || null,
      roughness: Number.isFinite(roughRow?.value) ? Math.max(0, Math.min(1, roughRow.value)) : null,
      metallic: Number.isFinite(metalRow?.value) ? Math.max(0, Math.min(1, metalRow.value)) : null,
      normalIntensity: Number.isFinite(normalRow?.value) ? Math.max(0, Math.min(2, normalRow.value)) : null,
    };
  }
  function clearHero(host, keepPaint = false) {
    if (!host) return;
    heroes.get(host)?.dispose();
    heroes.delete(host);
    // Release maps and listeners immediately. The inert editor may still
    // own its last 2D frame until the verified save finishes folding.
    if (keepPaint) return;
    host.replaceChildren();
    host.hidden = true;
  }

  function hero(host, {gameRel, project, current, draft, savedSurface}) {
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
    const retry = retryButton(refresh);
    const inspect = document.createElement('button');
    inspect.className = 'btn btn-small';
    inspect.type = 'button';
    inspect.textContent = 'Inspect saved surface';
    inspect.hidden = !savedSurface?.current();
    controls.append(resetAngle, peek, trial, retry, inspect);
    head.append(heading, controls);
    const plate = document.createElement('div');
    plate.className = 'material-hero-plate';
    const canvas = document.createElement('canvas');
    const dpr = Math.min(2, Math.max(1, window.devicePixelRatio || 1));
    canvas.width = canvas.height = Math.round(384 * dpr);
    canvas.setAttribute('role', 'img');
    canvas.setAttribute('aria-label', 'Live material sphere under preview lighting');
    canvas.tabIndex = 0;
    canvas.setAttribute('aria-keyshortcuts', 'ArrowLeft ArrowRight ArrowUp ArrowDown Home');
    canvas.title = 'Drag or use the arrow keys to turn. Double-click or press Home to reset.';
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
    note.hidden = true;
    const limits = document.createElement('span');
    const hint = document.createElement('span');
    hint.textContent = 'Drag or use the arrow keys to turn. Hold P on Peek at saved to compare.';
    canvas.setAttribute('aria-description', canvas.title);
    note.append(limits, document.createElement('br'), hint);
    stage.append(head, plate, status, note);
    host.append(stage);
    host.hidden = false;

    const lifecycle = new AbortController();
    const events = {signal:lifecycle.signal};
    let controller, live, frame, ready = false, dirty = false, lastDraft;
    let peekMode, peekSignature, draftFrame, snapback, paintedState;
    let yaw = DEFAULT_YAW, pitch = 0, viewRevision = 0, lastView = -1, drag = null, orbitReturn = null;
    let peekWipe = null, lightSweep = null, stillLight = false;
    const allowFullMotion = () => !document.hidden && !stillMedia?.matches &&
      window.AtelierMotionPolicy?.mode?.() === 'full' &&
      document.documentElement?.dataset?.palette !== 'contrast';
    const owner = {project, refresh, snapshot, undoRoughness, snapbackDraft, update(changed) {
      dirty = changed;
      updateSurface();
      settleLight();
      if (peekMode && peekSignature !== liveSignature(draft())) stopPeek();
      schedule();
    }, dispose};
    heroes.set(host, owner);
    const owns = () => heroes.get(host) === owner && host.isConnected && current() &&
      window.atelierProject?.() === project;
    const announce = message => { if (status.textContent !== message) status.textContent = message; };
    function updateSurface() {
      if (!savedSurface || inspect.hidden) return;
      inspect.disabled = dirty || !savedSurface.current();
      inspect.title = dirty ? 'Save or revert your draft to inspect the saved surface.' : '';
      if (!ready && canvas.hidden) {
        announce(dirty ? 'Unsaved colour edits stay here. Save or revert them to inspect the saved surface.'
          : 'Inspect saved values on the selected model section. This preserves its texture coordinates.');
      }
    }
    inspect.addEventListener('click', () => {
      if (!owns() || !savedSurface || dirty) return;
      if (!savedSurface.current()) {
        inspect.disabled = true;
        announce('This model selection has changed. Select the surface again in Assembly.');
        return;
      }
      savedSurface.inspect();
    }, events);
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

    // Interactive on-demand sphere orbit. No idle render loop.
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
    resetAngle.addEventListener('click', () => {
      if (document.activeElement === resetAngle) canvas.focus({preventScroll:true});
      resetSphereView();
    }, events);
    canvas.addEventListener('keydown', event => {
      if (!ready || drag || event.defaultPrevented || event.isComposing ||
          event.ctrlKey || event.altKey || event.metaKey || event.shiftKey ||
          !['ArrowLeft','ArrowRight','ArrowUp','ArrowDown','Home'].includes(event.key)) return;
      event.preventDefault();
      event.stopPropagation();
      if (event.key === 'Home') { resetSphereView(); return; }
      settleLight();
      orbitReturn = null;
      const step = Math.PI / 12;
      if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
        yaw += event.key === 'ArrowLeft' ? -step : step;
      } else {
        pitch = Math.max(-1.05, Math.min(1.05, pitch + (event.key === 'ArrowUp' ? -step : step)));
      }
      viewRevision++;
      syncResetAngle();
      schedule();
    }, events);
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
      return {canvas, width:rect.width, height:rect.height, from:{x,y}};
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
      syncTrial(); endDrag();
    }

    function dispose() {
      lifecycle.abort();
      draftFrame = null;
      drop();
    }
    function fallbackOnly(message, retryable = false) {
      const moveFocus = controls.contains(document.activeElement) || document.activeElement === canvas;
      stopPeek(false);
      ready = false;
      drop();
      stage.dataset.state = retryable ? 'error' : 'unsupported';
      plate.removeAttribute('aria-busy');
      retry.hidden = !retryable;
      retry.removeAttribute('aria-disabled');
      if (moveFocus && (retryable || document.activeElement !== peek)) {
        if (!retryable) status.tabIndex = -1;
        (retryable ? retry : status).focus({preventScroll:true});
      }
      peek.setAttribute('aria-disabled', 'true');
      peek.hidden = document.activeElement !== peek;
      resetAngle.hidden = trial.hidden = note.hidden = true;
      canvas.hidden = true;
      fallback.removeAttribute('hidden');
      announce(message);
      if (savedSurface && !retryable) updateSurface();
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
          const rgb = a.map((v, i) => Math.max(0, Math.min(8, v + (b[i] - v) * ease)));
          colors = values.colors.map(row => row === targetRow ? {...row, rgba:[rgb[0], rgb[1], rgb[2], row.rgba?.[3] ?? 1]} : row);
        }
      }
      const scalarDefs = [
        ['roughness', ['roughness'], 1],
        ['metallic', ['metallic', 'metailic'], 1],
        ['normalIntensity', normalNames, 2],
      ];
      const replacements = new Map();
      for (const [field, names, maxVal] of scalarDefs) {
        if (!changed[field]) continue;
        const row = findScalar(values, names);
        if (row) replacements.set(row, Math.max(0, Math.min(maxVal, changed[field][0] + (changed[field][1] - changed[field][0]) * ease)));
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
          const springSolve = window.AtelierMotion?.isExpressive?.() ? window.AtelierMotion?.springs?.solve : null;
          if (lightSweep && !allowFullMotion()) { lightSweep = null; viewRevision++; }
          let light = stillLight ? .72 : 0;
          if (lightSweep) {
            lightSweep.start ??= now;
            const t = Math.min(1,Math.max(0,(now-lightSweep.start)/620));
            if (t >= 1) {
              light = 0;
            } else if (typeof springSolve === 'function') {
              // Rising half springs crisply to 1.08353 * 0.92 ≈ 0.997 (inside shader [0, 1]);
              // falling half uses a smooth monotonic decay so it never clamps flat at 0 early.
              light = t < 0.5
                ? Math.max(0, Math.min(1, 0.92 * springSolve(t * 2, 0.62, 17)))
                : 0.92 * Math.pow(1 - (t - 0.5) * 2, 2.2);
            } else {
              light = Math.sin(Math.PI*t) ** 2;
            }
            viewRevision++;
            if (t === 1) lightSweep = null;
            else schedule();
          }
          const view = {yaw, pitch, light};
          if (snapback && (snapback.signature !== signature || !allowFullMotion() || peekMode)) snapback = null;
          if (snapback) {
            snapback.start ??= now;
            const useSpring = typeof springSolve === 'function';
            const t = Math.min(1, Math.max(0, (now - snapback.start) / (useSpring ? 280 : 180)));
            const ease = t === 1 ? 1 : (useSpring ? springSolve(t, 0.62, 17) : 1 - (1 - t) ** 3);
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
          const firstFrame = stage.dataset.state !== 'ready';
          if (firstFrame) {
            stage.dataset.state = 'ready';
            plate.removeAttribute('aria-busy');
            peek.hidden = note.hidden = false;
            peek.removeAttribute('aria-disabled');
            if (document.activeElement === retry) peek.focus({preventScroll:true});
            retry.hidden = true;
          }
          syncResetAngle(); syncTrial();
          announce(peekMode ? 'Saved preview · your draft is unchanged' : draftLabel());
          if (firstFrame) window.dispatchEvent(new CustomEvent('atelier:material-ball-ready', {detail:{gameRel, project}}));
        } catch (_) {
          if (ready && owns()) fallbackOnly('Preview unavailable. Your material edits are unchanged.', true);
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
      stage.dataset.state = 'loading';
      plate.setAttribute('aria-busy', 'true');
      retry.setAttribute('aria-disabled', 'true');
      resetAngle.hidden = note.hidden = true;
      // An invalidated Peek already restored this exact editor's draft.
      // A different asset always starts with a fresh hidden canvas.
      announce(canvas.hidden ? 'Preparing material preview…' : 'Refreshing material preview…');
      try {
        const result = await window.AtelierMaterialBall?.live(gameRel, project, {signal:next.signal, canvas});
        if (next.signal.aborted || !owns()) { result?.dispose?.(); return; }
        if (!result?.ok) {
          fallbackOnly(result?.reason || 'A sphere preview is not available for this material.', result?.retryable);
          return;
        }
        live = result;
        const lost = () => {
          if (owns() && !next.signal.aborted)
            fallbackOnly('The preview lost its graphics context. Your edits are unchanged.', true);
        };
        if (live.signal?.aborted) { lost(); return; }
        live.signal?.addEventListener('abort', lost, {once:true, signal:next.signal});
        limits.textContent = live.note || 'Preview lighting · supported surface settings only';
        ready = true;
        schedule();
      } catch (_) {
        if (!next.signal.aborted && owns())
          fallbackOnly('Preview unavailable. Your material edits are unchanged.', true);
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
