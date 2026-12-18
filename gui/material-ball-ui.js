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

  window.addEventListener('atelier:material-ball-invalidated', event => {
    for (const node of document.querySelectorAll('.material-ball-panel')) {
      const owner = state.get(node);
      if (owner?.project === event.detail?.project) owner.invalidate();
    }
  });
  window.AtelierMaterialBallUI = Object.freeze({panel, unmount});
})();
