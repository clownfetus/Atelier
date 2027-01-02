// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
/* Review each affected file before committing a recoverable batch save. */
(function () {
  'use strict';
  let overlay, panel, content, body, controls, choices, status, applyButton, previewButton, title, intro, hint, reviewedCount, errorAction;
  let source, operation, scope, factor, color, value, parameter, materialSource, sourceResults;
  let preserveIntensity, propertyFilter;
  let selectAll, selectNone, selectionCount, sourceTimer, searchRevision = 0;
  let project, sources, items = [], previewId, busy = false, opener, projectLine, materials = false, widgets = false;
  let phase, counted, progress, stopWorking;
  let reviewedAssets = [];
  const checkedBySource = new Map();
  let previousSource = '';
  const el = (...args) => window.AtelierJobDialogs.el(...args);
  function select(id, label, values) {
    const wrapper = el('label', label), input = el('select'); input.id = id;
    values.forEach(([value, text]) => { const option = el('option', text); option.value = value; input.append(option); });
    wrapper.append(input); controls.append(wrapper); input.addEventListener('change', invalidate); return input;
  }
  function invalidate() {
    previewId = null; applyButton.disabled = true;
    reviewedAssets = []; reviewedCount.textContent = ''; reviewedCount.hidden = true; status.removeAttribute('title'); errorAction.hidden = true;
    panel.removeAttribute('data-batch-result');
    factor.parentElement.hidden = operation.value !== 'multiply';
    scope.parentElement.hidden = operation.value !== 'multiply';
    color.parentElement.hidden = operation.value !== 'recolor';
    preserveIntensity.parentElement.hidden = operation.value !== 'recolor';
    propertyFilter.parentElement.hidden = !widgets;
    value.parentElement.hidden = !['set_opacity', 'set_scalar'].includes(operation.value);
    parameter.parentElement.hidden = operation.value !== 'set_scalar';
    materialSource.parentElement.hidden = !['reparent', 'replace_material'].includes(operation.value);
    value.min = operation.value === 'set_opacity' ? '0' : '';
    value.max = operation.value === 'set_opacity' ? '1' : '';
    hint.textContent = ({
      find_colours: 'Find editable colours by property or widget name. Leave the filter blank to see all matches.',
      recolor: 'RGB edits keep alpha. Preserve intensity keeps each colour’s strongest RGB channel value, including HDR.',
      set_opacity: 'Updates existing Opacity and OpacityMultiplier scalar overrides. Materials without either stay unchanged. Choose Set scalar for another parameter name.',
      set_scalar: 'Matches an existing scalar override by its full name, ignoring letter case. Missing parameters are listed as unchanged.',
      reparent: 'Changes the parent while keeping this material’s parameters and textures. Choose a parent whose shader supports those overrides.',
      replace_material: 'Copies the source material and keeps each target’s original _D texture if it’s in this project and the new base-colour slot can use it. Clears custom slot images, dye and intensity options.',
    })[operation.value] || (widgets ? 'Multiply the selected colour channels.' : 'RGB edits preserve alpha. Multiply all channels also changes scalar values.');
    body.replaceChildren();
    const count = choices.querySelectorAll('input:checked').length;
    selectionCount.textContent = count + ' of ' + items.length + ' selected';
    selectAll.disabled = busy || count === items.length;
    selectNone.disabled = busy || count === 0;
    status.textContent = count > 1000 ? 'Choose up to 1,000 assets per batch.' : 'Review the batch before saving.';
    previewButton.disabled = busy || count === 0 || count > 1000;
  }
  function selectItems(checked) {
    choices.querySelectorAll('input').forEach(input => { input.checked = checked; }); invalidate();
  }
  function listItems() {
    if (previousSource) {
      checkedBySource.set(previousSource, new Set([...choices.querySelectorAll('input:checked')].map(input => input.value)));
    }
    previousSource = source.value;
    const checked = checkedBySource.get(source.value);
    items = sources[source.value] || [];
    choices.replaceChildren();
    for (const item of items) {
      const label = el('label', undefined, 'bulk-choice'), input = el('input');
      input.type = 'checkbox'; input.checked = !checked || checked.has(item.game_rel); input.value = item.game_rel;
      input.addEventListener('change', invalidate);
      const text = el('span', item.name || item.game_rel.split('/').pop()); text.append(el('div', item.game_rel, 'bulk-path'));
      label.append(input, text); choices.append(label);
    }
    if (!items.length) choices.append(el('p', materials ? 'No materials in this selection. Choose another asset source or browse a material folder.'
      : widgets ? 'No Widget Blueprints in this selection. Choose another asset source or browse a widget folder.'
      : 'No VFX or curve assets in this selection. Browse a VFX/curve folder or edit assets first.'));
    invalidate();
  }
  function hide() {
    clearTimeout(sourceTimer); ++searchRevision;
    stopMotion();
    panel.removeAttribute('data-batch-result');
    overlay.classList.remove('active');
    if (opener?.isConnected) {
      const edit = opener.closest('.editor-history');
      if (edit && !opener.hidden) edit.open = true;
      opener.focus();
    }
  }
  function stopMotion() {
    stopWorking?.(); stopWorking = null;
    progress?.remove(); progress = null;
  }
  function showMotion() {
    stopMotion();
    if (!busy || !overlay.classList.contains('active') || project !== window.atelierProject()) return;
    if (phase === 'review' && counted) {
      progress = el('div', undefined, 'bulk-review-progress');
      const bar = el('progress'); bar.setAttribute('aria-label', 'Assets reviewed');
      const count = el('span'); count.setAttribute('aria-hidden', 'true');
      progress.append(bar, count); status.parentElement.before(progress);
      updateCount();
    } else {
      stopWorking = window.AtelierMaterialSaveFeedback?.saving(phase === 'save' ? applyButton : status,
        () => busy && overlay.classList.contains('active') && project === window.atelierProject(),
        phase === 'save' && materials ? 'material' : undefined);
    }
  }
  function updateCount() {
    if (!progress || !counted) return;
    const bar = progress.querySelector('progress'), label = `${counted.current} of ${counted.total} assets reviewed`;
    bar.max = counted.total; bar.value = counted.current; bar.setAttribute('aria-valuetext', label);
    progress.querySelector('span').textContent = label;
  }
  function updateJob(job) {
    if (!busy || project !== window.atelierProject()) { stopMotion(); return; }
    status.textContent = job.stage;
    if (phase !== 'review') return;
    const total = Number(job.total), current = Number(job.current);
    const wasCounted = !!counted;
    counted = total > 0 && Number.isFinite(total) && Number.isFinite(current)
      ? {total, current: Math.max(0, Math.min(total, current))} : null;
    if (wasCounted !== !!counted) showMotion(); else updateCount();
  }
  function searchSource() {
    invalidate(); clearTimeout(sourceTimer); const revision = ++searchRevision;
    sourceResults.hidden = true;
    const query = materialSource.value.trim(), owner = project, op = operation.value;
    if (query.length < 2) return;
    sourceTimer = setTimeout(async () => {
      try {
        const response = await window.atelierFetch('/api/material_sources?q=' + encodeURIComponent(query) + (op === 'reparent' ? '&parents=true' : ''), {}, owner);
        const result = await response.json();
        if (revision !== searchRevision || owner !== project || !overlay.classList.contains('active')) return;
        if (!result.ok) throw new Error(result.error || 'Could not search materials');
        sourceResults.replaceChildren(...(result.materials || []).map(path => {
          const option = el('option', path); option.value = path; option.title = path; return option;
        }));
        sourceResults.selectedIndex = -1; sourceResults.hidden = !sourceResults.options.length;
      } catch (error) { if (revision === searchRevision) status.textContent = error.message + '. You can paste a full material path.'; }
    }, 250);
  }
  function init() {
    overlay = el('div', undefined, 'overlay bulk-overlay'); overlay.id = 'bulk-overlay';
    panel = el('section', undefined, 'modal bulk-modal'); panel.tabIndex = -1;
    panel.setAttribute('role', 'dialog'); panel.setAttribute('aria-modal', 'true'); panel.setAttribute('aria-labelledby', 'bulk-title');
    title = el('h2'); title.id = 'bulk-title';
    projectLine = el('p', undefined, 'muted');
    intro = el('p');
    controls = el('div', undefined, 'bulk-controls');
    source = select('bulk-source', 'Assets', [['edited', 'Selected edited assets'], ['folder', 'Current folder']]);
    operation = select('bulk-operation', 'Operation', [['multiply', 'Multiply values'], ['recolor', 'Replace RGB']]);
    scope = select('bulk-scope', 'Channels', [['rgb', 'Colour RGB only'], ['alpha', 'Alpha only'], ['all', 'All channels and scalars']]);
    const factorLabel = el('label', 'Multiplier'); factor = el('input'); factor.id = 'bulk-factor'; factor.type = 'number'; factor.step = 'any'; factor.value = '1.2'; factorLabel.append(factor); controls.append(factorLabel);
    const colorLabel = el('label', 'New RGB'); color = el('input'); color.id = 'bulk-color'; color.type = 'color'; color.value = '#66bbee'; colorLabel.append(color); controls.append(colorLabel);
    const intensityLabel = el('label', undefined, 'bulk-intensity');
    preserveIntensity = el('input'); preserveIntensity.id = 'bulk-preserve-intensity'; preserveIntensity.type = 'checkbox';
    intensityLabel.append(preserveIntensity, el('span', 'Preserve intensity')); controls.append(intensityLabel);
    const filterLabel = el('label', 'Property filter'); propertyFilter = el('input'); propertyFilter.id = 'bulk-property-filter';
    propertyFilter.type = 'search'; propertyFilter.placeholder = 'e.g. ColorAndOpacity'; propertyFilter.maxLength = 256;
    filterLabel.append(propertyFilter); controls.append(filterLabel);
    const valueLabel = el('label', 'New value'); value = el('input'); value.id = 'bulk-value'; value.type = 'number'; value.step = 'any'; value.value = '0'; valueLabel.append(value); controls.append(valueLabel);
    const parameterLabel = el('label', 'Scalar name'); parameter = el('input'); parameter.id = 'bulk-parameter'; parameter.placeholder = 'e.g. OpacityMultiplier'; parameterLabel.append(parameter); controls.append(parameterLabel);
    const sourceLabel = el('label', 'Find or paste a material path', 'bulk-material-source'); materialSource = el('input'); materialSource.id = 'bulk-material-source'; materialSource.type = 'search'; materialSource.placeholder = 'Character, material name or /Game/Marvel/…'; sourceLabel.append(materialSource);
    sourceResults = el('select'); sourceResults.id = 'bulk-source-results'; sourceResults.size = 4; sourceResults.hidden = true; sourceResults.setAttribute('aria-label', 'Matching material sources'); sourceLabel.append(sourceResults); controls.append(sourceLabel);
    materialSource.addEventListener('input', searchSource);
    sourceResults.addEventListener('change', () => { materialSource.value = sourceResults.value; ++searchRevision; clearTimeout(sourceTimer); sourceResults.hidden = true; invalidate(); });
    operation.addEventListener('change', () => { ++searchRevision; clearTimeout(sourceTimer); sourceResults.hidden = true; });
    value.addEventListener('input', invalidate); parameter.addEventListener('input', invalidate);
    factor.addEventListener('input', invalidate); color.addEventListener('input', invalidate);
    preserveIntensity.addEventListener('change', invalidate); propertyFilter.addEventListener('input', invalidate);
    source.addEventListener('change', listItems);
    hint = el('p', undefined, 'bulk-hint');
    const selectionTools = el('div', undefined, 'bulk-selection-tools');
    selectionCount = el('span'); selectionCount.id = 'bulk-selection-count'; selectionCount.setAttribute('aria-live', 'polite');
    selectAll = el('button', 'Select all', 'btn'); selectAll.id = 'bulk-select-all'; selectAll.type = 'button'; selectAll.addEventListener('click', () => selectItems(true));
    selectNone = el('button', 'Clear selection', 'btn'); selectNone.id = 'bulk-select-none'; selectNone.type = 'button'; selectNone.addEventListener('click', () => selectItems(false));
    selectionTools.append(selectionCount, selectAll, selectNone);
    choices = el('div', undefined, 'bulk-list'); choices.id = 'bulk-list';
    choices.setAttribute('role', 'group'); choices.setAttribute('aria-label', 'Assets to edit');
    body = el('div', undefined, 'bulk-body'); body.id = 'bulk-results'; body.tabIndex = -1;
    body.setAttribute('role', 'region'); body.setAttribute('aria-label', 'Reviewed assets');
    status = el('p'); status.id = 'bulk-status'; status.setAttribute('role', 'status');
    content = el('div', undefined, 'bulk-content');
    content.append(projectLine, intro, controls, hint, selectionTools, choices, body);
    const footer = el('div', undefined, 'bulk-footer');
    const feedback = el('div', undefined, 'bulk-feedback'); feedback.append(status);
    errorAction = el('button', 'Show reviewed assets', 'btn');
    errorAction.type = 'button'; errorAction.hidden = true;
    errorAction.addEventListener('click', () => body.focus());
    feedback.append(errorAction);
    const actions = el('div', undefined, 'bulk-actions'), close = el('button', 'Close', 'btn'); close.id = 'bulk-close'; close.addEventListener('click', hide);
    const activity = el('button', 'Activity', 'btn'); activity.addEventListener('click', () => { hide(); document.getElementById('job-activity').click(); });
    previewButton = el('button', 'Review batch', 'btn'); previewButton.id = 'bulk-preview'; previewButton.addEventListener('click', preview);
    applyButton = el('button', 'Save reviewed edits', 'btn primary'); applyButton.id = 'bulk-apply'; applyButton.disabled = true; applyButton.addEventListener('click', apply);
    reviewedCount = el('span', undefined, 'bulk-reviewed-count');
    reviewedCount.id = 'bulk-reviewed-count'; reviewedCount.hidden = true;
    applyButton.setAttribute('aria-describedby', reviewedCount.id);
    for (const eventName of ['animationend', 'animationcancel']) title.addEventListener(eventName, event => {
      if (event.animationName === 'bulk-material-confirmed') panel.removeAttribute('data-batch-result');
    });
    actions.append(activity, close, previewButton, reviewedCount, applyButton); footer.append(feedback, actions);
    panel.append(title, content, footer); overlay.append(panel); document.body.append(overlay);
    panel.addEventListener('keydown', event => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
        event.preventDefault(); event.stopPropagation();
        if (!applyButton.disabled) apply();
      }
      if (!busy && (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'a' &&
          !event.target.closest('input:not([type="checkbox"]), textarea, select, [contenteditable="true"]')) {
        event.preventDefault(); selectItems(true);
      }
    });
    window.AtelierJobDialogs.trap(overlay, panel, hide);
    window.addEventListener('atelier:project-assets', () => { if (project !== window.atelierProject()) stopMotion(); });
    window.addEventListener('pagehide', stopMotion);
  }
  function inputSpec() {
    if (['reparent', 'replace_material'].includes(operation.value)) {
      const source = materialSource.value.trim();
      if (!source) throw new Error('Choose or paste a material path.');
      return {operation: operation.value, source};
    }
    if (['set_opacity', 'set_scalar'].includes(operation.value)) {
      if (!value.value.trim() || !Number.isFinite(Number(value.value))) throw new Error('Enter a finite value.');
      if (operation.value === 'set_opacity' && (Number(value.value) < 0 || Number(value.value) > 1)) throw new Error('Opacity must be between 0 and 1.');
      if (operation.value === 'set_scalar' && !parameter.value.trim()) throw new Error('Enter the full scalar name.');
      return {operation: operation.value, value: Number(value.value), parameter: parameter.value.trim()};
    }
    const filter = widgets ? {property_filter: propertyFilter.value.trim()} : {};
    if (operation.value === 'find_colours') return {operation: 'find_colours', ...filter};
    if (operation.value === 'recolor') return {operation: 'recolor', color: [1,3,5].map(i => parseInt(color.value.slice(i,i+2),16)/255),
      preserve_intensity: preserveIntensity.checked, ...filter};
    const multiplier = factor.value.trim();
    if (!multiplier || !Number.isFinite(Number(multiplier))) throw new Error('Enter a finite multiplier.');
    return {operation: 'multiply', scope: scope.value, factor: Number(multiplier), ...filter};
  }
  function setBusy(value) {
    const focusedInside = panel.contains(document.activeElement);
    busy = value; panel.setAttribute('aria-busy', String(value));
    if (!value) { stopMotion(); phase = null; counted = null; }
    controls.querySelectorAll('input,select').forEach(node => { node.disabled = value; });
    choices.querySelectorAll('input').forEach(node => { node.disabled = value; });
    const count = choices.querySelectorAll('input:checked').length;
    selectAll.disabled = value || count === items.length; selectNone.disabled = value || count === 0;
    previewButton.disabled = value || count === 0 || count > 1000; applyButton.disabled = value || !previewId;
    if (focusedInside && overlay.classList.contains('active') &&
        (!panel.contains(document.activeElement) || document.activeElement.disabled)) panel.focus();
  }
  async function run(path, payload) {
    return window.AtelierJobs.run(path, {project, method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(payload), onUpdate: updateJob});
  }
  function rgbaSample(rgba) {
    const label = el('span', undefined, 'bulk-rgba');
    const swatch = el('span', undefined, 'bulk-swatch');
    const rgb = rgba.slice(0, 3);
    swatch.style.background = _rgbHex(...rgb, Math.max(1, ...rgb));
    swatch.setAttribute('aria-hidden', 'true');
    label.append(swatch, el('span', 'RGBA ' + rgba.map(value => Number(value.toPrecision(5))).join(', ')));
    return label;
  }
  function widgetColours(row, open, discovery) {
    const group = el('details', undefined, 'bulk-colour-details'); group.open = open;
    const count = row.colour_count;
    group.append(el('summary', `${count} editable ${count === 1 ? 'colour' : 'colours'}`));
    const list = el('ul', undefined, 'bulk-colour-list');
    for (const colour of row.colours) {
      const item = el('li'); item.append(el('div', colour.name, 'bulk-path'));
      const swatches = el('div', undefined, 'bulk-colour-samples'); swatches.append(rgbaSample(colour.before));
      if (!discovery && colour.before.some((value, i) => value !== colour.after[i])) {
        swatches.append(el('span', '→'), rgbaSample(colour.after));
      }
      item.append(swatches); list.append(item);
    }
    group.append(list);
    if (count > row.colours.length) group.append(el('p', `Showing ${row.colours.length} of ${count}. Filter by property to see more.`));
    return group;
  }
  async function preview() {
    if (busy) return;
    previewId = null; reviewedAssets = []; reviewedCount.hidden = true; status.removeAttribute('title'); errorAction.hidden = true;
    panel.removeAttribute('data-batch-result');
    try {
      if (project !== window.atelierProject()) throw new Error('Project changed. Close and reopen the batch editor.');
      const selected = [...choices.querySelectorAll('input:checked')].map(input => input.value);
      if (!selected.length) throw new Error('Select at least one asset.');
      const edit = inputSpec(); previewId = null; setBusy(true); status.textContent = 'Reading selected assets…'; body.replaceChildren();
      phase = 'review'; counted = null; showMotion();
      const result = await run('/api/bulk/preview', {items:selected, edit});
      if (!result.ok) throw new Error(result.error || 'Review failed');
      const discovery = edit.operation === 'find_colours';
      const table = el('table', undefined, 'bulk-results'), head = el('tr');
      (discovery ? ['Asset', 'Colours'] : ['Asset', 'Values changed', widgets ? 'Colours' : 'Example']).forEach(text => head.append(el('th', text))); table.append(head);
      for (const row of result.assets) {
        const tr = el('tr'), cell = el('td', row.game_rel.split('/').pop());
        cell.append(el('div', row.game_rel, 'bulk-path'));
        if (row.global) cell.append(el('p', 'Global collection: affects every referencing material.', 'warning'));
        const example = el('td');
        if (row.note) example.append(el('p', row.note));
        if (row.colours?.length) example.append(widgetColours(row, result.assets.length === 1, discovery));
        else if (row.sample) example.append(row.sample.before + ' → ' + row.sample.after);
        else if (!row.note) example.textContent = 'Already at the requested value';
        tr.append(cell);
        if (!discovery) tr.append(el('td', String(row.changes)));
        tr.append(example);
        table.append(tr);
      }
      body.append(table); previewId = result.changed_assets ? result.preview_id : null;
      reviewedAssets = result.assets.filter(asset => asset.changes > 0);
      if (previewId) {
        reviewedCount.textContent = `${result.changed_assets} asset${result.changed_assets === 1 ? '' : 's'} · ${result.changed_values} value${result.changed_values === 1 ? '' : 's'}`;
        reviewedCount.hidden = false;
      }
      if (discovery) {
        const count = result.assets.reduce((sum, row) => sum + (row.colour_count || 0), 0);
        status.textContent = `Found ${count} editable ${count === 1 ? 'colour' : 'colours'}.`;
      } else {
        status.textContent = result.changed_assets + ' assets · ' + result.changed_values + ' values will change. ' + (result.assets.length - result.changed_assets) + ' unchanged. Review expires in 15 minutes.';
      }
    } catch (error) { previewId = null; status.textContent = error.message; }
    finally { setBusy(false); }
  }
  async function apply() {
    if (!previewId || busy) return;
    try {
      if (project !== window.atelierProject()) throw new Error('Project changed. Close and reopen the batch editor.');
      setBusy(true); status.textContent = 'Saving reviewed project edits…';
      phase = 'save'; counted = null; showMotion();
      const result = await run('/api/bulk/apply', {preview_id:previewId});
      previewId = null;
      if (!result.ok) throw new Error(result.error || 'Save failed');
      if (materials && result.changed_assets > 0) window.AtelierMaterialBall?.invalidate(project);
      status.textContent = `Saved ${result.changed_assets} asset${result.changed_assets === 1 ? '' : 's'}. Export the project to build a mod.`;
      reviewedCount.textContent = '';
      reviewedCount.hidden = true;
      const motion = window.AtelierMotionPolicy?.mode?.();
      if (materials && result.changed_assets > 0 && project === window.atelierProject() &&
          overlay.classList.contains('active') && ['full', 'calm'].includes(motion)) panel.dataset.batchResult = motion;
      if (result.changed_assets > 0 && project === window.atelierProject()) {
        const handoff = window.AtelierAssetHandoff;
        if (handoff?.enabled?.() && typeof handoff.flyCascade === 'function') {
          const from = handoff.visiblePoint(applyButton) || handoff.visiblePoint(panel);
          const comp = document.getElementById('tray-composition');
          const targetEl = [comp, document.querySelector('#sidebar .sb-head'), document.getElementById('sidebar'), status]
            .find(node => node && handoff.visiblePoint(node));
          const to = targetEl && handoff.visiblePoint(targetEl);
          if (from && to && Math.hypot(to.x - from.x, to.y - from.y) >= 12) {
            const count = Math.max(1, Math.min(3, Number(result.changed_assets) || 1));
            const piece = materials ? 'material' : 'vfx';
            const specs = Array.from({length: count}, (_, i) => ({
              piece,
              from: {x: from.x + (i - (count - 1) / 2) * 8, y: from.y},
              to, targetEl,
              valid: () => {
                if (project !== window.atelierProject() || !targetEl?.isConnected) return false;
                const pt = handoff.visiblePoint(targetEl);
                return !!pt && Math.hypot(pt.x - to.x, pt.y - to.y) <= 2;
              },
              observe: [targetEl],
            }));
            handoff.flyCascade(specs, 60);
          }
        }
      }
      window.dispatchEvent(new CustomEvent('atelier-bulk-saved', {detail:{project, assets: result.assets}}));
    } catch (error) {
      previewId = null;
      const only = reviewedAssets.length === 1 ? reviewedAssets[0].game_rel : '';
      status.textContent = (only ? only.split('/').pop() + ': ' : '') + String(error.message).replace(/[.!?]?$/, '.') +
        (/review the batch/i.test(error.message) ? '' : ' Review the batch again before saving.');
      status.title = only;
      reviewedCount.textContent = ''; reviewedCount.hidden = true;
      errorAction.hidden = reviewedAssets.length <= 1 || !body.hasChildNodes();
    } finally { setBusy(false); }
  }
  window.AtelierBulkEdit = {
    open(selection, projectName, options = {}) {
      if (!overlay) init();
      if (busy) { overlay.classList.add('active'); showMotion(); panel.focus(); return; }
      opener = document.activeElement; sources = selection; project = projectName;
      checkedBySource.clear();
      previousSource = '';
      ++searchRevision; clearTimeout(sourceTimer); sourceResults.hidden = true;
      materials = options.kind === 'material';
      widgets = options.kind === 'widget';
      title.textContent = materials ? 'Bulk edit materials' : widgets ? 'Widget Blueprint colours' : 'Bulk VFX / curve editing';
      intro.textContent = 'Select assets, choose a change and review every affected file before saving. Export the project separately to build a mod.';
      const operations = [['multiply', 'Multiply values'], ['recolor', 'Replace RGB']];
      if (materials) operations.unshift(['set_opacity', 'Set opacity'], ['set_scalar', 'Set scalar'], ['reparent', 'Change parent'], ['replace_material', 'Replace material']);
      if (widgets) operations.unshift(['find_colours', 'Find colours']);
      function option([value, text]) { const node = el('option', text); node.value = value; return node; }
      operation.replaceChildren(...operations.map(option));
      const sourceOptions = [['edited', options.includesOpen ? 'Open + selected' : 'Selected in Mod tray'], ['folder', 'Current folder']];
      if (selection.current) sourceOptions.unshift(['current', 'Current Widget Blueprint']);
      source.replaceChildren(...sourceOptions.map(option));
      scope.options[2].textContent = widgets ? 'All colour channels' : 'All channels and scalars';
      preserveIntensity.checked = false;
      propertyFilter.value = '';
      projectLine.textContent = projectName || 'Default project';
      source.value = options.source || (selection.edited.length ? 'edited' : 'folder');
      body.replaceChildren(); listItems(); overlay.classList.add('active'); content.scrollTop = 0; panel.focus();
    },
  };
})();
