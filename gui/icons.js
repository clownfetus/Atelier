// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Atelier's own symbols sit alongside the bundled Material Symbols Sharp.
// Retain the old marker/API as a small compatibility bridge for existing editors.
// No network requests or icon font are needed to render controls.
(() => {
  // Material Symbols Sharp visibility_off, same pinned Google source as the local eye.
  // https://raw.githubusercontent.com/google/material-design-icons/49d4db35df873165d6bd6ba09b063c7dafbac2f4/symbols/web/visibility_off/materialsymbolssharp/visibility_off_24px.svg
  const visibilityOff={"viewBox": "0 -960 960 960", "body": "<path d=\"m644-428-58-58q9-47-27-88t-93-32l-58-58q17-8 34.5-12t37.5-4q75 0 127.5 52.5T660-500q0 20-4 37.5T644-428Zm128 126-58-56q38-29 67.5-63.5T832-500q-50-101-143.5-160.5T480-720q-29 0-57 4t-55 12l-62-62q41-17 84-25.5t90-8.5q151 0 269 83.5T920-500q-23 59-60.5 109.5T772-302Zm20 246L624-222q-35 11-70.5 16.5T480-200q-151 0-269-83.5T40-500q21-53 53-98.5t73-81.5L56-792l56-56 736 736-56 56ZM222-624q-29 26-53 57t-41 67q50 101 143.5 160.5T480-280q20 0 39-2.5t39-5.5l-36-38q-11 3-21 4.5t-21 1.5q-75 0-127.5-52.5T300-500q0-11 1.5-21t4.5-21l-84-82Zm319 93Zm-151 75Z\"/>"};
  const atelierSymbols = {
    'link-2': {
      viewBox: '0 0 16 16',
      body: '<path d="M7 4H5a4 4 0 0 0 0 8h2v-1.75H5a2.25 2.25 0 0 1 0-4.5h2ZM9 4h2a4 4 0 0 1 0 8H9v-1.75h2a2.25 2.25 0 0 0 0-4.5H9ZM5 7.2h6v1.6H5Z"/>',
    },
    'external-link': {
      viewBox: '0 0 16 16',
      body: '<path d="M2 2h5v1.75H3.75v8.5h8.5V9H14v5H2ZM9 1h6v6h-1.75V4L7 10.25 5.75 9 12 2.75H9Z"/>',
    },
    'keyboard': {
      viewBox: '0 0 16 16',
      body: '<path fill-rule="evenodd" d="M.5 3h15v10H.5ZM2 4.5v7h12v-7Z"/><path d="M3 5.5h1.5V7H3Zm2.8 0h1.5V7H5.8Zm2.9 0h1.5V7H8.7Zm2.8 0H13V7h-1.5ZM4 9h8v1.5H4Z"/>',
    },
    'heart': {
      viewBox: '0 0 16 16',
      body: '<path d="M8 14 2.4 8.5C-1.6 4.4 3.7-.9 7.6 3L8 3.4l.4-.4c3.9-3.9 9.2 1.4 5.2 5.5Z"/>',
    },
    // Report a problem and Share an idea in the top bar.
    'flag': {
      viewBox: '0 0 16 16',
      body: '<path d="M3 1.5h1.6V2h8.9l-2.3 3.75L13.5 9.5H4.6v5H3Zm1.6 2.1v4.3h6.1L9.3 5.75l1.4-2.15Z"/>',
    },
    'lightbulb': {
      viewBox: '0 0 16 16',
      body: '<path d="M8 1a5 5 0 0 1 3 9v1.5H5V10a5 5 0 0 1 3-9Zm0 1.6A3.4 3.4 0 0 0 6 8.75l.6.45v.7h2.8v-.7l.6-.45A3.4 3.4 0 0 0 8 2.6ZM5.75 12.5h4.5V14h-4.5Z"/>',
    },
    'mod-tray': {
      viewBox: '0 0 16 16',
      body: '<path d="M4 2.25h4a.5.5 0 0 1 .5.5V7.5h-5V2.75a.5.5 0 0 1 .5-.5ZM9.75 4.25h2.5a.5.5 0 0 1 .5.5V7.5h-3V4.25Z"/>'
          + '<path d="M3 8.75h1.55l.85 1.75h5.2l.85-1.75H13l1.5 2V13a1 1 0 0 1-1 1h-11a1 1 0 0 1-1-1v-2.25L3 8.75Z"/>',
    },
    'audio-waveform': {
      viewBox: '0 0 16 16',
      body: '<path d="M1 7.2h1.7l1.65-2.5q.3-.45.55 0L6 6.4l1.65-4.1q.35-.85.7 0l1.75 3.8 1.15-1.95q.3-.45.55 0l1.75 3.05H15v1.6h-1.45l-1.75 3.05q-.25.45-.55 0L10.1 9.9l-1.75 3.8q-.35.85-.7 0L6 9.6l-1.1 1.7q-.25.45-.55 0L2.7 8.8H1Z"/>',
      large: {
        viewBox: '0 0 48 48',
        body: '<path d="M4 22.75h5L12.5 16q.6-1 1.2 0l3.55 5.25L23 5.75q1-2 2 0l5.15 14.6 3.6-6.7q.65-1.15 1.35 0l4.6 9.1H44v2.5h-4.3l-4.6 9.1q-.7 1.15-1.35 0l-3.6-6.7L25 42.25q-1 2-2 0l-5.75-15.5L13.7 32q-.6 1-1.2 0L9 25.25H4Z"/>',
      },
    },
    'animation-keyframes': {
      viewBox: '0 0 16 16',
      body: '<path d="M4.45 4.2l3 3-3 3-3-3ZM11.55 2.2l3 3-3 3-3-3Z"/>'
          + '<path d="M1.5 11.5h13V13h-13Z"/>',
      large: {
        viewBox: '0 0 48 48',
        body: '<path d="M14 13l8 8-8 8-8-8ZM34 6l8 8-8 8-8-8Z"/>'
            + '<path d="M4.5 34h8v-3h3v3h17v-3h3v3h8v3h-39Z"/>',
      },
    },
  };

  function symbolFor(name) {
    if (name === 'eye-off' || name === 'visibility_off') return visibilityOff;
    if (name === 'visibility') name = 'eye';
    if (Object.hasOwn(atelierSymbols, name)) return atelierSymbols[name];
    const materialSymbols = window.AtelierSymbolPaths;
    return Object.hasOwn(materialSymbols, name) ? materialSymbols[name] : undefined;
  }

  function createIcons({ nodes = [document] } = {}) {
    for (const root of nodes) {
      const candidates = [...root.querySelectorAll('i[data-lucide]')];
      if (root.matches?.('i[data-lucide]')) candidates.unshift(root);
      for (const node of candidates) {
        const name = node.dataset.lucide;
        const symbol = symbolFor(name) || symbolFor('file-question');
        const size = Number(node.getAttribute('size') || 20);
        // Use the optical-size drawing for large asset artwork when one is available.
        const artwork = size >= 32 && symbol.large ? symbol.large : symbol;
        const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        for (const attr of node.attributes) {
          if (!['size', 'class'].includes(attr.name)) svg.setAttribute(attr.name, attr.value);
        }
        svg.setAttribute('viewBox', artwork.viewBox);
        svg.setAttribute('width', node.getAttribute('size') || '20');
        svg.setAttribute('height', node.getAttribute('size') || '20');
        svg.setAttribute('class', `studio-icon lucide ${node.className}`);
        svg.setAttribute('fill', 'currentColor');
        svg.setAttribute('aria-hidden', 'true');
        svg.setAttribute('focusable', 'false');
        // Static SVG path data only. Asset names and API data never enter this markup.
        svg.innerHTML = artwork.body;
        // Folder emblems: generated markup is inlined (not an <image>) so the theme's colour reaches it.
        const emblems = window.AtelierFolderEmblems, folder = emblems?.names.find(cls => node.classList.contains(cls));
        if (folder) {
          svg.innerHTML = emblems.markup(folder, size);
          svg.setAttribute('viewBox', '0 0 24 24');
          svg.setAttribute('data-emblem', folder);
        }
        node.replaceWith(svg);
      }
    }
  }
  window.AtelierIcons = Object.freeze({ createIcons, hasSymbol: name => Boolean(symbolFor(name)) });
  window.lucide = window.AtelierIcons;
})();
