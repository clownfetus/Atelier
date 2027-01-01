// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Lazy theme-adaptive inline SVG reference diagrams.
(() => {
  'use strict';

  const svgCache = new Map();
  async function loadDiagram(name, host) {
    if (!name || !host || host.dataset.loaded === name) return;
    host.dataset.loaded = name;
    try {
      let markup = svgCache.get(name);
      if (!markup) {
        const res = await fetch(`/static/brand/diagrams/${encodeURIComponent(name)}.svg`, { cache: 'force-cache' });
        if (!res.ok) throw new Error(String(res.status));
        markup = await res.text();
        svgCache.set(name, markup);
      }
      const doc = new DOMParser().parseFromString(markup, 'image/svg+xml');
      const svg = doc.documentElement;
      if (svg && svg.nodeName.toLowerCase() === 'svg') {
        host.replaceChildren(document.importNode(svg, true));
        return;
      }
    } catch (_) { /* Fall back to plain <img> if inline SVG parse is unavailable. */ }
    const img = document.createElement('img');
    img.className = 'at-diagram-img';
    img.src = `/static/brand/diagrams/${encodeURIComponent(name)}.svg`;
    img.alt = '';
    host.replaceChildren(img);
  }

  function createDiagramDisclosure(name, summaryText, className = '') {
    const details = document.createElement('details');
    details.className = className ? `at-diagram-disclosure ${className}` : 'at-diagram-disclosure';
    details.dataset.diagram = name;
    const summary = document.createElement('summary');
    summary.textContent = summaryText;
    const host = document.createElement('div');
    host.className = 'at-diagram-host';
    details.append(summary, host);
    details.addEventListener('toggle', () => {
      if (details.open) loadDiagram(name, host);
    });
    return details;
  }

  // Hydrate any static <details class="at-diagram-disclosure" data-diagram="..."> declared in index.html
  document.addEventListener('toggle', event => {
    const target = event.target;
    if (!(target instanceof HTMLDetailsElement)) return;
    if (!target.open || !target.dataset.diagram) return;
    const host = target.querySelector('.at-diagram-host');
    if (host) loadDiagram(target.dataset.diagram, host);
  }, true);

  window.AtelierVisualAssets = Object.freeze({
    createDiagramDisclosure,
  });
})();
