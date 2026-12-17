// Category folder header banners and lazy theme-adaptive SVG reference diagrams.
(() => {
  'use strict';

  const BANNERS = {
    'texture-folder-icon': { src: '/static/brand/banners/cat-textures.webp', kicker: 'Textures', accent: 'var(--atelier-texture)' },
    'mesh-folder-icon': { src: '/static/brand/banners/cat-meshes.webp', kicker: 'Meshes', accent: 'var(--atelier-mesh)' },
    'material-folder-icon': { src: '/static/brand/banners/cat-materials.webp', kicker: 'Materials', accent: 'var(--atelier-material)' },
    'vfx-folder-icon': { src: '/static/brand/banners/cat-vfx.webp', kicker: 'Visual effects', accent: '#D98BCB' },
    'ui-folder-icon': { src: '/static/brand/banners/cat-ui.webp', kicker: 'Interface & nameplates', accent: '#AA98E8' },
    'nameplate-folder-icon': { src: '/static/brand/banners/cat-ui.webp', kicker: 'Nameplates', accent: '#AA98E8' },
    'char-icon': { src: '/static/brand/banners/cat-characters.webp', kicker: 'Characters', accent: '#62B6CC' },
    'weapon-folder-icon': { src: '/static/brand/banners/cat-meshes.webp', kicker: 'Weapons & props', accent: 'var(--atelier-mesh)' },
  };

  function resolveBanner(path, categoryClass) {
    if (categoryClass && BANNERS[categoryClass]) return BANNERS[categoryClass];
    const lower = String(path || '').toLowerCase();
    if (/\/textures?(?:\/|$)/.test('/' + lower)) return BANNERS['texture-folder-icon'];
    if (/\/materials?(?:\/|$)/.test('/' + lower)) return BANNERS['material-folder-icon'];
    if (/\/mesh(?:es)?(?:\/|$)/.test('/' + lower)) return BANNERS['mesh-folder-icon'];
    if (/\/vfx(?:\/|$)|particles/.test('/' + lower)) return BANNERS['vfx-folder-icon'];
    if (/\/ui(?:\/|$)|nameplate/.test('/' + lower)) return BANNERS['ui-folder-icon'];
    if (/^characters(?:\/|$)/.test(lower)) return BANNERS['char-icon'];
    return null;
  }

  function renderCategoryBanner(path, categoryClass, labels = {}) {
    const host = document.getElementById('library-category-banner');
    const hero = document.getElementById('library-hero');
    if (!host) return;
    if (!path || (hero && !hero.hidden)) {
      host.hidden = true;
      host.replaceChildren();
      return;
    }
    const spec = resolveBanner(path, categoryClass);
    if (!spec) {
      host.hidden = true;
      host.replaceChildren();
      return;
    }
    const tail = path.split('/').filter(Boolean).pop() || path;
    const titleText = (labels[path] || tail).replace(/^\d+\s*[—–-]\s*/, '');

    const copy = document.createElement('div');
    copy.className = 'at-cat-banner-copy';
    const kicker = document.createElement('span');
    kicker.className = 'at-cat-banner-kicker';
    kicker.textContent = spec.kicker;
    const title = document.createElement('span');
    title.className = 'at-cat-banner-title';
    title.textContent = titleText;
    copy.append(kicker, title);

    const art = document.createElement('img');
    art.className = 'at-cat-banner-art';
    art.alt = '';
    art.decoding = 'async';
    art.src = spec.src;

    host.style.borderLeftColor = spec.accent;
    host.style.borderLeftWidth = '3px';
    host.replaceChildren(copy, art);
    host.hidden = false;
  }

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
    renderCategoryBanner,
    createDiagramDisclosure,
  });
})();
