// The virtualizer owns rows. Card creation, actions and filters stay with the Library.
(() => {
  'use strict';
  if (!window.AtelierVirtualCore) return;
  const {Virtualizer, observeElementRect, observeElementOffset, elementScroll, defaultRangeExtractor} = AtelierVirtualCore;
  const pathFor = card => card.rel_path || card.game_rel || card.label;
  const cardButton = root => root?.matches('button.card') ? root : root?.querySelector('button.card');

  function measureCardHeights(grid, width) {
    // Measure folder, artwork and specimen layouts with/without secondary context.
    const probe = document.createElement('div');
    probe.style.cssText = 'position:absolute;visibility:hidden;pointer-events:none';
    probe.setAttribute('aria-hidden', 'true');
    for (const kind of ['folder', 'artwork', 'asset']) {
      for (const context of [false, true]) {
        const card = document.createElement('button');
        card.type = 'button';
        card.tabIndex = -1;
        card.className = kind === 'artwork' ? 'card artwork-card' : 'card';
        const thumb = document.createElement('div');
        thumb.className = 'card-thumb';
        card.append(thumb);
        if (context) {
          const label = document.createElement('div');
          label.className = 'card-context';
          label.textContent = 'M';
          card.append(label);
        }
        if (kind === 'asset') {
          card.dataset.libraryKind = 'texture';
          const meta = document.createElement('span');
          meta.className = 'card-specimen-meta';
          const badge = document.createElement('span');
          badge.className = 'card-type-badge';
          meta.append(badge, 'Texture');
          card.append(meta);
        }
        const name = document.createElement('div');
        name.className = 'card-name';
        name.textContent = 'M';
        card.append(name);
        probe.append(card);
      }
    }
    grid.append(probe);
    const heights = [...probe.children].map(card => parseFloat(getComputedStyle(card).height) || width + 60);
    probe.remove();
    return heights;
  }

  function mount({area, grid, cards, drawCard, forgetCard, onVisible, position, focusPath}) {
    const indexes = new Map(cards.map((card, index) => [pathFor(card), index]));
    const rows = new Map();
    let columns = 0, width = 0, gap = 0, margin = 0, heights = [];
    let activeIndex = indexes.get(focusPath || position?.focusPath) ?? 0;
    let renderFrame = 0, resizeFrame = 0;
    let reportOffset;

    function observeOffset(instance, callback) {
      reportOffset = callback;
      return observeElementOffset(instance, callback);
    }

    function options() {
      const activeRow = Math.floor(activeIndex / columns);
      return {
        count: heights.length, getScrollElement: () => area,
        estimateSize: index => heights[index], gap, scrollMargin: margin, overscan: 2,
        observeElementRect, observeElementOffset: observeOffset, scrollToFn: elementScroll,
        onChange: scheduleRender,
        rangeExtractor(range) {
          const visible = defaultRangeExtractor(range);
          // Dialogs and the context menu need a connected opener to return focus to.
          if (!visible.includes(activeRow)) visible.push(activeRow);
          return visible.sort((a, b) => a - b);
        },
      };
    }

    const virtualizer = new Virtualizer(options());
    const unmount = virtualizer._didMount();

    function discard(row) {
      for (const root of row.children) forgetCard(root);
      row.remove();
    }

    function render() {
      cancelAnimationFrame(renderFrame);
      renderFrame = 0;
      if (!grid.isConnected || !columns) return;
      const items = virtualizer.getVirtualItems();
      const keep = new Set(items.map(item => item.index));
      for (const [index, row] of rows) {
        if (!keep.has(index)) { discard(row); rows.delete(index); }
      }
      let cursor = grid.firstElementChild;
      const added = [];
      for (const item of items) {
        let row = rows.get(item.index);
        if (!row) {
          row = document.createElement('div');
          row.className = 'library-window-row';
          const start = item.index * columns;
          const end = Math.min(start + columns, cards.length);
          for (let index = start; index < end; index++) {
            const root = drawCard(cards[index]);
            root.dataset.libraryIndex = index;
            cardButton(root).tabIndex = index === activeIndex ? 0 : -1;
            row.append(root);
          }
          rows.set(item.index, row);
          added.push(row);
        }
        row.style.transform = `translateY(${item.start - margin}px)`;
        if (row !== cursor) grid.insertBefore(row, cursor);
        cursor = row.nextElementSibling;
      }
      if (added.length) lucide.createIcons({nodes: added});
      grid.style.height = `${virtualizer.getTotalSize()}px`;
      const range = virtualizer.range;
      if (range) onVisible(cards.slice(range.startIndex * columns, (range.endIndex + 1) * columns));
    }

    function scheduleRender() {
      if (!renderFrame) renderFrame = requestAnimationFrame(render);
    }

    function capture() {
      const offset = area.scrollTop;
      const item = virtualizer.getVirtualItemForOffset(Math.max(offset, margin));
      return {
        offset, path: item ? pathFor(cards[item.index * columns]) : null,
        delta: item ? offset - item.start : 0, focusPath: pathFor(cards[activeIndex]),
      };
    }

    function positionTo(snapshot) {
      if (!snapshot) return;
      const index = indexes.get(snapshot.path);
      const row = index === undefined ? null : virtualizer.getMeasurements()[Math.floor(index / columns)];
      jumpTo(row ? row.start + snapshot.delta : snapshot.offset);
    }

    function jumpTo(offset) {
      area.scrollTop = offset;
      // Draw the destination before navigation snapshots it or moves keyboard focus.
      reportOffset?.(area.scrollTop, false);
    }

    function focusAt(index, reveal) {
      activeIndex = index;
      virtualizer.setOptions(options());
      const row = Math.floor(index / columns);
      if (reveal) {
        const offset = virtualizer.getOffsetForIndex(row, 'auto')?.[0];
        if (offset !== undefined) jumpTo(offset);
      }
      render();
      const root = rows.get(row)?.children[index % columns];
      const card = cardButton(root);
      card?.focus({preventScroll: true});
      if (card && reveal) {
        // Focus can reveal the exact-path specimen strip, changing the grid height
        // before ResizeObserver reports the new rectangle. Keep the actual card in view.
        const content = area.getBoundingClientRect();
        const target = card.getBoundingClientRect();
        const correction = target.top < content.top ? target.top - content.top
          : target.bottom > content.bottom ? target.bottom - content.bottom : 0;
        if (correction) jumpTo(area.scrollTop + correction);
      }
    }

    function resize() {
      cancelAnimationFrame(resizeFrame);
      resizeFrame = 0;
      const gridStyle = getComputedStyle(grid), areaStyle = getComputedStyle(area);
      const nextWidth = parseFloat(gridStyle.getPropertyValue('--card-w'));
      const nextGap = parseFloat(gridStyle.columnGap) || 0;
      const nextMargin = parseFloat(areaStyle.paddingTop);
      const available = area.clientWidth - parseFloat(areaStyle.paddingLeft) - parseFloat(areaStyle.paddingRight);
      const nextColumns = Math.max(1, Math.floor((available + nextGap + .01) / (nextWidth + nextGap)));
      if (columns === nextColumns && width === nextWidth && gap === nextGap && margin === nextMargin) return;
      const initial = !columns;
      const snapshot = initial ? position : capture();
      const returnFocus = grid.contains(document.activeElement);
      for (const row of rows.values()) discard(row);
      rows.clear();
      columns = nextColumns; width = nextWidth; gap = nextGap; margin = nextMargin;
      const sizes = measureCardHeights(grid, width);
      heights = [];
      for (const [index, card] of cards.entries()) {
        const row = Math.floor(index / columns);
        const kind = card.type === 'asset' ? 4 : card.thumbnail ? 2 : 0;
        const sample = sizes[kind + (card.contextLabel ? 1 : 0)];
        heights[row] = Math.max(heights[row] || 0, sample);
      }
      virtualizer.setOptions(options());
      virtualizer._willUpdate();
      virtualizer.measure();
      grid.style.height = `${virtualizer.getTotalSize()}px`;
      positionTo(snapshot);
      if (initial && focusPath) focusAt(activeIndex, !position);
      else if (returnFocus) focusAt(activeIndex, false);
      else render();
    }

    const observer = new ResizeObserver(() => {
      if (!resizeFrame) resizeFrame = requestAnimationFrame(resize);
    });
    const indexOf = button => Number(button.closest('[data-library-index]')?.dataset.libraryIndex);
    grid.classList.add('library-window');
    const view = {
      capture, resize,
      card(path) { return cards[indexes.get(path)]; },
      focusPath(path) {
        const index = indexes.get(path);
        if (index === undefined) return false;
        focusAt(index, true);
        return true;
      },
      rememberFocus(button) {
        const index = indexOf(button);
        if (!Number.isInteger(index) || index === activeIndex) return;
        const movedRow = Math.floor(index / columns) !== Math.floor(activeIndex / columns);
        activeIndex = index;
        if (movedRow) {
          virtualizer.setOptions(options());
          scheduleRender();
        }
      },
      moveFocus(key, button) {
        const index = indexOf(button);
        let next;
        switch (key) {
          case 'Home': next = 0; break;
          case 'End': next = cards.length - 1; break;
          case 'ArrowLeft': next = Math.max(0, index - 1); break;
          case 'ArrowRight': next = Math.min(cards.length - 1, index + 1); break;
          case 'ArrowUp': next = index >= columns ? index - columns : index; break;
          case 'ArrowDown': next = Math.floor(index / columns) + 1 < heights.length ? Math.min(cards.length - 1, index + columns) : index; break;
          default: return false;
        }
        if (next !== index) focusAt(next, true);
        return true;
      },
      destroy({preserveRows = false} = {}) {
        observer.disconnect();
        cancelAnimationFrame(renderFrame);
        cancelAnimationFrame(resizeFrame);
        if (!preserveRows) {
          for (const row of rows.values()) discard(row);
        }
        rows.clear();
        unmount();
        delete grid._libraryWindow;
      },
    };
    grid._libraryWindow = view;
    resize();
    observer.observe(area);
    return view;
  }

  window.AtelierLibraryWindow = Object.freeze({mount});
})();
