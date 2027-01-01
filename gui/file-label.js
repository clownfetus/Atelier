// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Visual shortening only: preserve the full filename as text and tooltip.
(() => {
  const segmenter = typeof Intl.Segmenter === 'function' ? new Intl.Segmenter(undefined, { granularity: 'grapheme' }) : null;
  window.AtelierFileLabel = function (element, name, { twoLines = false } = {}) {
    const value = String(name ?? '');
    const chars = segmenter ? Array.from(segmenter.segment(value), part => part.segment) : Array.from(value);
    let split = chars.length - Math.min(13, Math.floor(chars.length / 2));
    if (twoLines) {
      // Start a wrapped caption at a map/variant boundary, not mid-word.
      const boundary = chars.findIndex((c, i) => i >= Math.max(5, chars.length - 13) &&
        i <= chars.length - 8 && (c === '_' || c === '-'));
      if (boundary !== -1) split = boundary;
    }
    const start = document.createElement('bdi'), end = document.createElement('bdi');
    const ending = document.createElement('bdi');
    start.className = 'file-label-start';
    end.className = 'file-label-end';
    start.textContent = chars.slice(0, split).join('');
    ending.textContent = chars.slice(split).join('');
    end.append(ending);
    element.classList.add('file-label');
    element.title = value;
    element.replaceChildren(start, end);
  };
})();
