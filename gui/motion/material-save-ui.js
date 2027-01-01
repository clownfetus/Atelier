// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Opt-in notification ownership. Application code alone decides whether a save succeeded.
(() => {
  function toast(msg, state = 'success', duration = 4000) {
    const area = document.getElementById('toast-area');
    if (!area) return null;
    const tone = ['success', 'warning', 'error'].includes(state) ? state : 'info';
    const el = document.createElement('div');
    el.className = `toast material-save-toast ${tone}`;
    const slot = document.createElement('span');
    slot.className = 'material-save-slot';
    slot.setAttribute('aria-hidden', 'true');
    const icon = state === 'success' ? 'check-circle'
      : state === 'warning' || state === 'error' ? 'alert-triangle' : 'save';
    // Bundled trusted glyphs; this fallback works even if the animation script is absent.
    const artwork = window.AtelierSymbolPaths?.[icon];
    const fallback = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    fallback.setAttribute('class', 'material-save-fallback studio-icon');
    fallback.setAttribute('viewBox', artwork?.viewBox || '0 0 24 24');
    fallback.setAttribute('width', '24'); fallback.setAttribute('height', '24');
    fallback.setAttribute('fill', 'currentColor');
    fallback.setAttribute('aria-hidden', 'true'); fallback.setAttribute('focusable', 'false');
    fallback.innerHTML = artwork?.body || '<circle cx="12" cy="12" r="9" fill="none" stroke="currentColor" stroke-width="2"/><path d="M12 7v6" stroke="currentColor" stroke-width="2"/><circle cx="12" cy="17" r="1"/>';
    const host = document.createElement('span');
    slot.append(fallback, host);
    const label = document.createElement('span');
    label.className = 'material-save-message';
    label.textContent = String(msg ?? '');
    el.append(slot, label);

    let motion = null, disposed = false, timer = null;
    let remaining = duration, started = 0, hovered = false;
    const nativeRemove = el.remove.bind(el);
    function stopMotion() {
      try { motion?.destroy(); }
      catch (error) { console.warn('Material save animation cleanup unavailable', error); }
      finally {
        motion = null;
        host.replaceChildren();
        delete slot.dataset.amMounted;
      }
    }
    function dispose() {
      if (disposed) return;
      disposed = true;
      clearTimeout(timer);
      const finish = () => { stopMotion(); nativeRemove(); };
      try { if (window.AtelierPolish?.leave) { window.AtelierPolish.leave(el, finish); return; } } catch (_) { /* Fall through. */ }
      finish();
    }
    // All application removal paths use this element's remove(), never a last-toast query.
    el.remove = dispose;
    area.appendChild(el);
    if (duration > 0) { el.classList.add('toast-timed'); el.style.setProperty('--toast-duration', duration+'ms'); }
    try {
      if (window.AtelierMotion?.glyph) {
        motion = window.AtelierMotion.glyph.mount(host, {state: state === 'saving' ? 'busy' : tone});
        slot.dataset.amMounted = 'true';
      }
    } catch (error) {
      console.warn('Material save animation unavailable', error);
      stopMotion();
    }
    if (duration > 0) {
      const schedule = () => {
        started = Date.now();
        timer = setTimeout(dispose, remaining);
      };
      schedule();
      el.addEventListener('mouseenter', () => {
        if (disposed || hovered) return;
        hovered = true;
        clearTimeout(timer);
        remaining = Math.max(0, remaining - (Date.now() - started));
      });
      el.addEventListener('mouseleave', () => {
        if (disposed || !hovered) return;
        hovered = false;
        schedule();
      });
    }
    el.addEventListener('click', dispose);
    return el;
  }

  // The glyph beside a Save button for as long as that save runs. It reports the wait and nothing else: the
  // toast carries the result. It goes when the save ends or its editor is no longer the current one.
  // asset is 'material' only where the save really is a material's (D16).
  function saving(anchor, current, asset) {
    if (!anchor?.isConnected || !window.AtelierMotion?.glyph) return () => {};
    const badge = document.createElement('span');
    badge.className = 'material-save-badge';
    badge.setAttribute('aria-hidden', 'true');
    anchor.before(badge);
    let glyph = null, watch = null;
    const stop = () => {
      watch?.disconnect(); watch = null;
      try { glyph?.destroy(); } catch (_) { /* Presentation is optional. */ }
      glyph = null;
      badge.remove();
    };
    try { glyph = window.AtelierMotion.glyph.mount(badge, {state: 'busy', asset}); }
    catch (_) { stop(); return () => {}; }
    const overlay = anchor.closest('.overlay');
    if (overlay && current) {
      watch = new MutationObserver(() => { if (!current()) stop(); });
      watch.observe(overlay, {attributes: true, attributeFilter: ['class']});
    }
    return stop;
  }

  // A save may acknowledge one visible destination thumbnail. Nothing below
  // owns tray navigation, the confirmed result, or the working/success glyph.
  const dock = document.getElementById('workspace-dock');
  const tray = document.getElementById('sidebar');
  const presentation = () => document.body.dataset.page === 'workspace'
    ? {list: document.getElementById('workspace-dock-list'), row:'.workspace-slot', thumb:'.workspace-slot-visual'}
    : {list: document.getElementById('sidebar-list'), row:'.sb-item', thumb:'.sb-thumb'};
  let epoch = 0, activeReceipt = null;
  const full = () => !document.hidden && (window.AtelierMotion?.isExpressive
    ? window.AtelierMotion.isExpressive()
    : window.AtelierMotionPolicy?.mode?.() === 'full');
  function visible(node, piece) {
    if (!node?.isConnected || node.checkVisibility?.({visibilityProperty:true, opacityProperty:true}) === false) return false;
    const rect = node.getBoundingClientRect();
    if (!rect.width || !rect.height) return false;
    const x = rect.left + rect.width / 2, y = rect.top + rect.height / 2;
    // A fit can return to Model Studio, or leave its chooser open. Only
    // their translucent scrims allow sight of the tray through them.
    const hit = piece === 'mesh'
      ? document.elementsFromPoint(x,y).find(el => !el.matches('#mesh-edit-overlay, #viewport-overlay'))
      : document.elementFromPoint(x,y);
    return !!hit && node.contains(hit);
  }
  const foreground = () => [...document.querySelectorAll('[data-north-star="playing"], [data-glyph-tier="stage"][data-glyph-state="busy"], #toast-area .material-save-toast')]
    .some(visible);
  function cancelReceipt() {
    activeReceipt?.cancel();
    activeReceipt = null;
  }
  function interrupt() { epoch++; cancelReceipt(); }
  document.addEventListener('visibilitychange', interrupt);
  window.addEventListener('atelier:preferences', interrupt);
  window.addEventListener('pagehide', interrupt);
  const visibility = new MutationObserver(interrupt);
  if (tray) visibility.observe(tray, {attributes:true, attributeFilter:['hidden','inert','style','class']});
  const stage = document.getElementById('workspace-stage');
  for (const surface of [stage, dock]) if (surface)
    visibility.observe(surface, {attributes:true, attributeFilter:['hidden','inert','style']});
  visibility.observe(document.body, {attributes:true, attributeFilter:['data-page']});

  function beginTrayReceipt(project, gameRel, current, originEl = null) {
    const {list, row, thumb:thumbnail} = presentation();
    const surface = document.body.dataset.page === 'workspace' ? dock : tray;
    const motion = window.AtelierAssetHandoff;
    if (!project || !gameRel || !full() || !motion?.enabled?.()) return null;
    const surfaceVisibleAtStart = !!(surface?.getClientRects().length && list && visible(surface));
    const begun = epoch;
    const origin = document.getElementById('viewport-overlay');
    let interrupted = false;
    const originChanges = new MutationObserver(records => {
      if (records.some(record => !record.oldValue?.split(/\s+/).includes('active') ||
          !record.oldValue?.split(/\s+/).includes('mounted'))) interrupted = true;
    });
    if (origin) originChanges.observe(origin, {attributes:true, attributeFilter:['class'], attributeOldValue:true});
    let consumed = false;
    const complete = () => {
      if (consumed) return;
      complete.dispose();
      if (interrupted || begun !== epoch || !full() || !motion.enabled() || !current() ||
          window.atelierProject?.() !== project || foreground() || document.querySelector('[data-asset-flight]')) return;
      let to = null, targetEl = null, clipNodes = [];
      if (surfaceVisibleAtStart) {
        if (!visible(surface) || !list?.isConnected) return;
        const rows = [...list.querySelectorAll(row + '[data-file-type="material"]')].filter(node => node.dataset.gameRel === gameRel);
        const thumb = rows.length === 1 && rows[0].querySelector(thumbnail);
        if (!visible(thumb)) return;
        to = motion.visiblePoint(thumb, {clip:[list]});
        if (!to) return;
        targetEl = rows[0];
        clipNodes = [list, thumb];
      } else {
        // Tray is hidden/covered: pop the copper disc to the visible local Saved badge.
        const localBadge = [document.getElementById('viewport-status'), document.getElementById('viewport-save-feedback'), document.getElementById('viewport-head')]
          .find(node => node && motion.visiblePoint(node));
        to = localBadge && motion.visiblePoint(localBadge);
        if (!to) return;
        targetEl = localBadge;
        clipNodes = [localBadge];
      }
      const fromCandidates = [originEl, document.getElementById('viewport-mat-save'), document.getElementById('viewport-stage'), document.getElementById('viewport-head')];
      let from = null;
      for (const candidate of fromCandidates) {
        const pt = candidate && motion.visiblePoint(candidate);
        if (pt && Math.hypot(to.x - pt.x, to.y - pt.y) >= 12) { from = pt; break; }
      }
      if (!from) return;
      cancelReceipt();
      const flight = motion.fly({
        piece: 'material', from, to, destination: gameRel, targetEl,
        valid: () => begun === epoch && full() && current() && window.atelierProject?.() === project &&
          (!surfaceVisibleAtStart || (visible(surface) && !!motion.visiblePoint(targetEl))),
        stateValid: () => begun === epoch && current() && window.atelierProject?.() === project,
        observe: [origin, ...clipNodes].filter(Boolean),
        onDone: () => { if (activeReceipt?.cancel === stop) activeReceipt = null; },
      });
      if (!flight) return;
      const stop = () => {
        flight();
        if (activeReceipt?.cancel === stop) activeReceipt = null;
      };
      activeReceipt = {cancel: stop};
    };
    complete.dispose = () => { consumed = true; originChanges.disconnect(); };
    return complete;
  }

  // No cloned controls or deferred close. Hold only the already dismissed
  // panel's paint, and give it back synchronously on any new interaction.
  const retiringEditors = new WeakMap();
  const stopRetiring = overlay => retiringEditors.get(overlay)?.();
  function beginSphereReceipt(project, gameRel, host, stillCurrent) {
    const motion = window.AtelierAssetHandoff;
    if (!full() || !motion?.enabled() || foreground()) return null;
    const sample = window.AtelierMaterialBallUI?.snapshot(host) || null;
    const panel = host?.closest('.modal');
    const bounds = motion.foldBounds(panel);
    return bounds && beginCapturedReceipt(project, gameRel, 'material', sample, stillCurrent, bounds, {pixelOptional: true});
  }

  function beginCapturedReceipt(project, gameRel, piece, sample, stillCurrent, packageBounds, options = {}) {
    const motion = window.AtelierAssetHandoff;
    const allowNoSample = !!options.pixelOptional && !!packageBounds;
    if (!full() || !motion?.enabled() || !gameRel || (!sample && !allowNoSample) || foreground()) return null;
    const {list, row, thumb:thumbnail} = presentation();
    if (!list?.getClientRects().length || list.closest('[hidden]')) return null;
    const begun = epoch;
    const intent = new AbortController();
    let frame, timer, waitFrames = 0, releasePaint, flight;
    const retiring = packageBounds?.retiringRoot;
    let settle;
    const finished = new Promise(resolve => { settle = resolve; });
    const release = () => {
      // Both a sample and a retiring panel can own the last frame. Releasing
      // either one also unblocks deferred work if a user interrupts the trip.
      settle();
      if (!releasePaint) return;
      const clean = releasePaint;
      releasePaint = null;
      retiringEditors.delete(retiring);
      retiring.removeAttribute('data-asset-composed');
      // This panel already exited. Do not start a second discrete display
      // transition when relinquishing its last frame.
      for (const animation of retiring.getAnimations()) {
        if (animation.transitionProperty === 'display') animation.cancel();
      }
      retiring.inert = false;
      clean();
    };
    const retirements = retiring && new MutationObserver(() => {
      if (releasePaint && (retiring.classList.contains('active') || retiring.classList.contains('mounted'))) abandon();
    });
    const finishWait = () => {
      cancelAnimationFrame(frame);
      clearTimeout(timer);
      retirements?.disconnect();
      intent.abort();
    };
    const abandon = () => {
      finishWait();
      flight?.();
      release();
    };
    window.addEventListener('atelier:project-assets', event => {
      if (event.detail?.project !== project || event.detail.quietTrayPath !== gameRel) abandon();
    }, {signal:intent.signal});
    for (const type of ['keydown','pointerdown','wheel','resize','pagehide','visibilitychange','atelier:preferences'])
      window.addEventListener(type, abandon, {capture:true, signal:intent.signal});
    timer = setTimeout(abandon, piece === 'mesh' ? 2000 : 600);
    const currentState = () => begun === epoch && stillCurrent() && window.atelierProject?.() === project &&
      presentation().list === list;
    const current = () => currentState() && !foreground();
    const complete = () => {
      if (intent.signal.aborted) return;
      if (!current() || !motion.enabled() || (packageBounds && !releasePaint) || document.querySelector('[data-asset-flight]')) {
        abandon(); return;
      }
      const rows = [...list.querySelectorAll(row + '[data-file-type="' + piece + '"]')].filter(node => node.dataset.gameRel === gameRel);
      const matchedRow = rows.length === 1 ? rows[0] : null;
      const thumb = matchedRow && matchedRow.querySelector(thumbnail);
      if (!thumb?.isConnected) { abandon(); return; }
      const point = () => visible(thumb, piece) && motion.visiblePoint(thumb, {clip:[list]});
      // A closing overlay can still paint above the new row for a frame or two.
      // Wait at most three frames before concluding the row is offscreen/clipped.
      const to = point();
      if (!to) {
        if (++waitFrames < 3) { frame = requestAnimationFrame(complete); return; }
        abandon(); return;
      }
      finishWait();
      const from = sample?.from || {x: packageBounds.left + packageBounds.width / 2, y: packageBounds.top + packageBounds.height / 2};
      const valid = () => {
        if (!current()) return false;
        const anchor = point();
        return !!anchor && Math.hypot(anchor.x - to.x, anchor.y - to.y) <= 2;
      };
      flight = motion.fly({
        piece, from, to, valid, packageBounds, onDone: release,
        stateValid: () => currentState() && thumb.isConnected,
        observe: [list, thumb, document.getElementById('toast-area')].filter(Boolean),
        sample: sample || undefined, destination:gameRel, targetEl: matchedRow,
      });
      if (!flight) release();
    };
    complete.dispose = abandon;
    complete.finished = finished;
    complete.ready = () => !intent.signal.aborted && begun === epoch && motion.enabled();
    complete.retire = clean => {
      if (!complete.ready() || !retiring?.classList.contains('active') || retiring.inert ||
          !packageBounds.panel?.isConnected || retiringEditors.has(retiring)) return false;
      releasePaint = clean;
      retiringEditors.set(retiring, abandon);
      retiring.setAttribute('data-asset-composed','');
      retiring.inert = true;
      retirements.observe(retiring, {attributes:true,attributeFilter:['class']});
      clearTimeout(timer);
      // A slow or failed tray never delays the save or revives a closed panel.
      timer = setTimeout(abandon, 480);
      return true;
    };
    return complete;
  }

  // Pixel-optional retiring contour receipt for editors without a mandatory pixel sample
  // (Curve, VFX/MPC, TexOpt, Add Asset). Falls back to a visible tray landmark when the row
  // is new or scrolled out of view so confirmed saves still arc into the Mod tray.
  function beginRetiringReceipt(project, gameRel, piece, overlay, stillCurrent, sample = null) {
    const motion = window.AtelierAssetHandoff;
    if (!full() || !motion?.enabled() || !gameRel || !overlay?.classList.contains('active') || foreground()) return null;
    const panel = overlay.querySelector('.modal');
    const bounds = motion.foldBounds(panel);
    if (!bounds || !bounds.retiringRoot) return null;
    const retiring = bounds.retiringRoot;
    const {list, row, thumb:thumbnail} = presentation();
    const begun = epoch;
    const intent = new AbortController();
    let timer, releasePaint, flight;
    let settle;
    const finished = new Promise(resolve => { settle = resolve; });
    const release = () => {
      settle();
      if (!releasePaint) return;
      const clean = releasePaint;
      releasePaint = null;
      retiringEditors.delete(retiring);
      retiring.removeAttribute('data-asset-composed');
      for (const animation of retiring.getAnimations()) {
        if (animation.transitionProperty === 'display') animation.cancel();
      }
      retiring.inert = false;
      clean();
    };
    const retirements = new MutationObserver(() => {
      if (releasePaint && (retiring.classList.contains('active') || retiring.classList.contains('mounted'))) abandon();
    });
    const finishWait = () => {
      clearTimeout(timer);
      retirements.disconnect();
      intent.abort();
    };
    const abandon = () => {
      finishWait();
      flight?.();
      release();
    };
    window.addEventListener('atelier:project-assets', event => {
      if (event.detail?.project !== project) abandon();
    }, {signal:intent.signal});
    for (const type of ['keydown','pointerdown','wheel','resize','pagehide','visibilitychange','atelier:preferences'])
      window.addEventListener(type, abandon, {capture:true, signal:intent.signal});
    const currentState = () => begun === epoch && stillCurrent() && window.atelierProject?.() === project;
    const current = () => currentState() && !foreground();
    const findTarget = () => {
      if (list?.isConnected && list.getClientRects().length) {
        const rows = [...list.querySelectorAll(row)].filter(node => node.dataset.gameRel === gameRel);
        if (rows.length === 1) {
          const thumb = rows[0].querySelector(thumbnail) || rows[0];
          const pt = motion.visiblePoint(thumb, {clip:[list]});
          if (pt) return {to: pt, targetEl: rows[0], anchorEl: thumb, isRow: true};
        }
      }
      const landmarks = [
        document.getElementById('tray-composition'),
        document.querySelector('#sidebar .sb-head'),
        document.getElementById('sidebar'),
        document.getElementById('workspace-dock'),
        document.getElementById('sel-count'),
        document.getElementById('nav-tray-btn'),
      ];
      for (const el of landmarks) {
        const pt = el && motion.visiblePoint(el);
        if (pt) return {to: pt, targetEl: el, anchorEl: el, isRow: false};
      }
      return null;
    };
    const complete = () => {
      if (intent.signal.aborted) return;
      if (!current() || !motion.enabled() || !releasePaint) { abandon(); return; }
      const target = findTarget();
      if (!target) { abandon(); return; }
      // Use the resting post-close bounds when no pixel sample anchors the origin
      // (a quick Ctrl+S save can still be mid-entrance slide of 6 px).
      const liveBounds = !sample ? (motion.foldBounds(panel) || bounds) : bounds;
      const from = sample?.from || {x: liveBounds.left + liveBounds.width / 2, y: liveBounds.top + liveBounds.height / 2};
      if (Math.hypot(target.to.x - from.x, target.to.y - from.y) < 12) { abandon(); return; }
      finishWait();
      const anchorStillValid = () => {
        const pt = motion.visiblePoint(target.anchorEl, target.isRow && list ? {clip: [list]} : undefined);
        return !!pt && Math.hypot(pt.x - target.to.x, pt.y - target.to.y) <= 2;
      };
      flight = motion.fly({
        piece, from, to: target.to, packageBounds: liveBounds, sample: sample || undefined,
        destination: gameRel, targetEl: target.targetEl, onDone: release,
        valid: () => current() && !!target.targetEl?.isConnected && anchorStillValid(),
        stateValid: () => currentState(),
        observe: [document.getElementById('toast-area'), target.targetEl].filter(Boolean),
      });
      if (!flight) release();
    };
    complete.dispose = abandon;
    complete.finished = finished;
    complete.ready = () => !intent.signal.aborted && begun === epoch && motion.enabled();
    complete.retire = clean => {
      if (!complete.ready() || !retiring.classList.contains('active') || retiring.inert ||
          !bounds.panel?.isConnected || retiringEditors.has(retiring)) return false;
      releasePaint = clean;
      retiringEditors.set(retiring, abandon);
      retiring.setAttribute('data-asset-composed','');
      retiring.inert = true;
      retirements.observe(retiring, {attributes:true,attributeFilter:['class']});
      timer = setTimeout(abandon, 480);
      return true;
    };
    return complete;
  }

  window.AtelierMaterialSaveFeedback = Object.freeze({toast, saving, beginTrayReceipt, beginSphereReceipt, beginCapturedReceipt, beginRetiringReceipt, stopRetiring});
})();
