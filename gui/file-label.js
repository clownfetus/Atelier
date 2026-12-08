// Visual shortening only: preserve the full filename as text and tooltip.
(() => {
  const segmenter = typeof Intl.Segmenter === 'function' ? new Intl.Segmenter(undefined, { granularity: 'grapheme' }) : null;
  window.AtelierFileLabel = function (element, name) {
    const value = String(name ?? '');
    const chars = segmenter ? Array.from(segmenter.segment(value), part => part.segment) : Array.from(value);
    const split = chars.length - Math.min(13, Math.floor(chars.length / 2));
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
