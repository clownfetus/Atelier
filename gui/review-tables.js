/* Optional, read-only checks within Review mod. Data stays scoped to the open project. */
(function () {
  'use strict';
  function el(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function reviewTable(label, headings) {
    const region = el('div', undefined, 'review-table-scroll');
    region.setAttribute('role', 'region');
    region.setAttribute('aria-label', label);
    region.tabIndex = 0;
    const table = el('table');
    table.setAttribute('aria-label', label);
    const head = table.createTHead().insertRow();
    for (const heading of headings) {
      const th = el('th'); th.scope = 'col'; th.append(heading); head.append(th);
    }
    const rows = table.createTBody();
    region.append(table);
    return {region, add(path, cells) {
      const tr = rows.insertRow(), th = el('th');
      th.scope = 'row'; th.append(path); tr.append(th);
      for (const cell of cells) tr.insertCell().append(cell);
    }};
  }

  function profileGrid(host, data) {
    const variants = data.variants.map(v => ({
      ...v, included: new Set(v.items), bundled: new Set(v.bundled),
      added: v.added && new Set(v.added),
    }));
    const headings = variants.map(v => {
      const name = el('div', v.profile);
      name.append(el('small', v.skipped_reason ? 'Empty · skipped' : v.mod_stem + '.zip'));
      name.append(el('small', v.included.size + ' included · ' + (v.added ? v.added.size + ' new' : 'No history')));
      return name;
    });
    const grid = reviewTable('Effective profile selections', ['Edit path', ...headings]);
    let addedCount = 0;
    for (const path of data.paths) {
      const label = el('div', path);
      const total = variants.filter(v => v.included.has(path)).length;
      label.append(el('small', total + ' of ' + variants.length + ' variants'));
      if (variants.some(v => v.added?.has(path))) addedCount++;
      grid.add(label, variants.map(v => {
        const status = v.bundled.has(path) ? 'With model' : v.included.has(path) ? 'Included' : 'Excluded';
        const cell = el('span', status);
        if (v.added?.has(path)) cell.append(el('strong', 'New', 'review-table-new'));
        return cell;
      }));
    }
    const description = el('p', 'ZIPs are created only with Write release kit.');
    if (addedCount) description.prepend(el('strong', addedCount === 1 ? '1 path added since saving. ' : addedCount + ' paths added since saving. '));
    if (variants.some(v => !v.added)) description.append(' Older profiles have no history.');
    host.replaceChildren(description, grid.region);
    for (const v of variants) {
      if (v.missing?.length) host.append(el('p', v.profile + ' needs linked textures · ' + v.missing.join(', '), 'export-review-notice'));
    }
    if (host.parentElement.contains(document.activeElement)) {
      grid.region.scrollIntoView({block:'nearest', behavior:'instant'});
    }
  }

  function profiles(review, batch) {
    const details = el('details', undefined, 'review-table');
    details.id = 'export-review-profiles';
    const host = el('div');
    details.append(el('summary', 'Compare profile contents'), host);
    let version = 0, timer;
    function refresh(delay = 0) {
      clearTimeout(timer);
      const request = ++version;
      batch.disabled = true;
      const status = el('p', 'Reading saved profiles…');
      status.setAttribute('role', 'status');
      host.replaceChildren(status);
      timer = setTimeout(async () => {
        if (!details.isConnected || request !== version) return;
        try {
          const data = await review.callbacks.compareProfiles(review.snapshot);
          if (!details.isConnected || request !== version || window.atelierProject() !== review.snapshot.project) return;
          if (!data.ok || data.variants.length < 2) throw Error(data.error || 'Profiles changed. Refresh the review.');
          profileGrid(host, data);
          review.profileRevision = data.revision;
          batch.disabled = false;
        } catch (error) {
          if (request === version) status.textContent = error.message || 'Could not compare profiles. Refresh the review to retry.';
        }
      }, delay);
    }
    details.addEventListener('toggle', () => { if (details.open) refresh(); });
    review.renameProfilePreview = () => {
      if (details.isConnected && (details.open || version)) refresh(200);
    };
    return details;
  }

  window.AtelierReviewTables = {profiles};
})();
