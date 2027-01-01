// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
(() => {
  'use strict';
  let dialog, state;
  const node = (tag, text, className) => {
    const element = document.createElement(tag);
    if (text) element.textContent = text;
    if (className) element.className = className;
    return element;
  };
  const isShared = row => row?.ownership === 'shared' || (!row?.ownership && row?.shared === true);

  function impactReview(path, project, replacing = false) {
    const element = node('div', '', 'ct-impact');
    const request = new AbortController();
    element.setAttribute('role', 'status');
    const current = () => !request.signal.aborted && project === window.atelierProject();
    return {
      element,
      dispose:() => request.abort(),
      async prepare() {
        if (!current()) return false;
        element.textContent = 'Checking which installed packages use this texture…';
        let data;
        try {
          data = await api('/api/texture_impact', {method:'POST', project, signal:request.signal,
            headers:{'Content-Type':'application/json'}, body:JSON.stringify({game_rel:path})});
        } catch { /* A direct edit still needs the explicit whole-texture decision below. */ }
        if (!current()) {
          element.textContent = 'The project changed. Reopen the texture in the current project.';
          return false;
        }
        const linked = data?.ok === true && data.path === path && Array.isArray(data.importers) &&
          data.importers.every(name => typeof name === 'string' && name.length) &&
          Number.isSafeInteger(data.importer_count) && data.importer_count >= data.importers.length &&
          (data.importer_count === data.importers.length || data.importers_truncated === true) &&
          ['complete','partial'].includes(data.outcome);
        const users = linked ? data.importers : [];
        const shared = linked && isShared(data) && data.importer_count > 1;
        const known = linked && data.outcome === 'complete' && data.importer_count === 1 &&
          data.ownership === 'exclusive_within_scope';
        element.replaceChildren(node('strong', shared || known ? data.reason : 'Unknown texture use'));
        if (!linked || !known && !shared) element.append(node('span',
          'Other costumes may use this texture. Check the material links or refresh the game index.'));
        this.shared = shared;
        if (shared && replacing) element.append(node('span', 'Choose Make private to change just one costume.'));
        else if (shared || known) element.append(node('span', data.recovery));
        if (users.length) {
          const list = node('div', '', 'ct-users');
          list.tabIndex = 0;
          list.setAttribute('role','region');
          list.setAttribute('aria-label','Installed packages using this texture');
          for (const name of users) list.append(node('code', name));
          element.append(list);
        }
        if (linked) {
          const count = data.importers_truncated ? 'Showing ' + users.length + ' of ' + data.importer_count + '. ' : '';
          const partial = data.outcome !== 'complete' ? ' The scan is incomplete.' : '';
          element.append(node('small', count + 'Direct imports only. Other uses may exist.' + partial, 'muted'));
        }
        return true;
      },
    };
  }

  async function confirmImpact(path, project, recolour = false, donorHair = false) {
    if (project !== window.atelierProject()) return false;
    const accepted = await window.AtelierDialog.confirm({
      title:recolour ? 'Apply to the whole texture?' : 'Edit this texture in the project?',
      body:path + '\nA change to this file affects every surface that uses it.' +
        (donorHair ? ' This includes the donor costume and other swaps that use this texture.' : ''),
      confirmLabel:recolour ? 'Apply everywhere' : 'Open image editor', tone:'danger',
      review:impactReview(path, project),
    });
    return accepted && project === window.atelierProject();
  }
  function linkIcon(description) {
    const mark = node('span', '', 'texture-link-icon');
    mark.title = description;
    mark.setAttribute('role', 'img');
    mark.setAttribute('aria-label', description);
    mark.innerHTML = '<i data-lucide="link-2" size="14" aria-hidden="true"></i>';
    return mark;
  }
  const at = id => dialog.querySelector('#ct-' + id);

  function setup() {
    if (dialog) return;
    dialog = node('dialog');
    dialog.id = 'costume-textures-dialog';
    dialog.setAttribute('aria-labelledby', 'ct-title');
    dialog.innerHTML = `
      <header class="ar-head">
        <div><h2 id="ct-title">Textures used by this costume</h2><p id="ct-costume" class="ar-path"></p></div>
        <button type="button" id="ct-close" class="sb-clear" aria-label="Close costume textures">×</button>
      </header>
      <div class="ct-controls">
        <label>Material view<select id="ct-view" class="setup-input"><option value="gameplay">Gameplay</option><option value="lobby">Lobby</option></select></label>
        <label>Find a texture<input id="ct-filter" type="search" class="setup-input" placeholder="Name or map type" maxlength="100"></label>
        <label class="ct-shared-filter"><input id="ct-shared" type="checkbox"> Shared only</label>
      </div>
      <p id="ct-status" role="status" class="ct-status muted"></p>
      <div id="ct-list" class="ar-body"></div>
    `;
    document.body.append(dialog);
    at('close').addEventListener('click', () => dialog.close());
    dialog.addEventListener('keydown', event => {
      if (event.key !== 'Escape' || (CSS.supports('selector(select:open)') && dialog.querySelector('select:open'))) return;
      event.preventDefault();
      event.stopPropagation();
      dialog.close();
    });
    at('view').addEventListener('change', load);
    at('filter').addEventListener('input', render);
    at('shared').addEventListener('change', render);
    dialog.addEventListener('close', () => {
      if (dialog.open) return;
      const closed = state;
      state = null;
      closed?.request?.abort();
      if (closed?.restore && closed.project === window.atelierProject?.()) {
        const trigger = closed.opener?.isConnected ? closed.opener : closed.returnFocus?.();
        trigger?.focus({preventScroll:true});
      }
    });
  }

  function render() {
    if (!state?.rows) return;
    const query = at('filter').value.trim().toLocaleLowerCase();
    const shared = at('shared').checked;
    const rows = state.rows.filter(row => (!shared || isShared(row)) && (!query ||
      [row.path, ...row.roles, ...row.materials].some(text => text.toLocaleLowerCase().includes(query))));
    at('list').replaceChildren();
    window.AtelierReviewTables.appendIssues(at('list'), state.issues);
    if (!rows.length) {
      at('status').textContent = (query || shared) && state.rows.length ? 'No textures match those filters.'
        : 'No texture links could be verified for this view. Try the other view, or check the game mapping in Settings.';
      return;
    }
    const partial = state.partial ? ' Some material links could not be verified.' : '';
    at('status').textContent = `${rows.length} ${rows.length === 1 ? 'texture reference' : 'texture references'}. Shared maps can affect other costumes.${partial}`;
    for (const group of ['Body', 'Head', 'Equipment', 'Ability equipment']) {
      const visible = rows.filter(row => row.group === group);
      if (!visible.length) continue;
      const section = node('section');
      section.append(node('h3', group));
      if (group === 'Ability equipment') section.append(node('p', 'Summoned equipment with installed material links.', 'ct-section-note muted'));
      const items = node('ul', '', 'ct-items');
      for (const row of visible) {
        const item = node('li');
        const canOpen = row.library_link !== false;
        const action = node(canOpen ? 'button' : 'div', '', 'ct-asset');
        if (canOpen) action.type = 'button';
        action.title = row.path;
        const name = row.path.split('/').at(-1);
        const line = node('span', '', 'ct-asset-line');
        line.append(node('strong', name));
        if (isShared(row)) line.append(node('span', 'Shared', 'ar-chip'));
        else if (row.ownership === 'unknown') line.append(node('span', 'Use unknown', 'ar-chip'));
        action.append(line, node('span', row.roles.join(' · '), 'muted'));
        if (isShared(row) && row.materials.length) {
          action.append(node('span', 'Used by: ' + row.materials.join(', '), 'ct-source muted'));
        }
        if (row.reason) action.append(node('span', row.reason, 'ct-source muted'));
        if (canOpen) {
          action.setAttribute('aria-label', 'Open ' + name + ' in Library' + (isShared(row) ? ', shared texture' : ''));
          action.addEventListener('click', () => jump(row));
          item.append(action);
        } else {
          item.className = 'ct-reference';
          line.append(node('span', 'Not editable in Atelier', 'ar-chip'));
          const copy = node('button', 'Copy path', 'btn ct-copy');
          copy.type = 'button';
          copy.setAttribute('aria-label', 'Copy path for ' + name);
          const feedback = node('span', '', 'ct-copy-status muted');
          feedback.setAttribute('role', 'status');
          copy.addEventListener('click', async () => {
            const path = 'Marvel/Content/Marvel/' + row.path + '.uasset';
            try {
              await navigator.clipboard.writeText(path);
              feedback.textContent = 'Path copied.';
            } catch {
              const field = node('input', '', 'setup-input ct-copy-field');
              field.readOnly = true;
              field.value = path;
              field.setAttribute('aria-label', 'Asset path for ' + name);
              feedback.textContent = 'Select and copy this path.';
              feedback.append(field);
              field.focus();
              field.select();
            }
          });
          item.append(action, copy, feedback);
        }
        items.append(item);
      }
      section.append(items);
      at('list').append(section);
    }
  }

  async function load() {
    const current = state;
    current.request?.abort();
    const controller = new AbortController();
    current.request = controller;
    const view = at('view').value;
    current.rows = null;
    if (current.views.has(view)) {
      const data = current.views.get(view);
      current.issues = data.issues;
      current.rows = data.textures;
      current.partial = data.partial;
      render();
      return;
    }
    at('list').replaceChildren();
    at('status').textContent = 'Reading installed material links…';
    try {
      const params = new URLSearchParams({skin_id:current.skin, view});
      const response = await fetch('/api/costume_textures?' + params, {signal:controller.signal});
      const data = await response.json();
      if (current !== state || controller.signal.aborted || !dialog.open) return;
      if (!response.ok || !data.ok || !Array.isArray(data.textures)) throw Error(data.error || 'Could not read costume textures.');
      if (!data.partial) current.views.set(view, data);
      current.issues = data.issues;
      current.rows = data.textures;
      current.partial = data.partial;
      render();
    } catch (error) {
      if (current === state && dialog.open && !controller.signal.aborted) {
        at('status').textContent = error.message || 'Could not read costume textures.';
        const retry = node('button', 'Try again', 'btn');
        retry.type = 'button';
        retry.addEventListener('click', () => { at('view').focus(); load(); });
        at('list').append(retry);
      }
    }
  }

  async function jump(row) {
    const current = state;
    if (!current || !dialog.open) return;
    const parts = isShared(row)
      ? [...new Set(current.rows.filter(other => other.path === row.path).map(other => other.group))]
      : [];
    current.restore = false;
    dialog.close();
    try {
      if (current.project !== window.atelierProject?.()) return;
      const result = await current.openAsset(row.path, current.project);
      if (result === 'unavailable')
        window.toast?.('This exact texture could not be found in Library.', 'warning');
      else if (result === 'found' && isShared(row)) {
        window.toast?.('Shared map used by ' + parts.join(', ') + '. Replacing it may affect other costumes.', 'warning', 5600);
      }
    } catch (_) {
      window.toast?.('This exact texture could not be found in Library.', 'warning');
    }
  }

  function open({skin, name, view = 'gameplay', opener, returnFocus, openAsset}) {
    if (!/^[0-9]{7}$/.test(skin || '') || typeof openAsset !== 'function') return;
    setup();
    state?.request?.abort();
    state = {skin, openAsset, opener, returnFocus, restore:true, views:new Map(), project:window.atelierProject?.()};
    at('costume').textContent = (name || skin) + ' · Installed game materials only. Check Form coverage for project changes.';
    at('view').value = view;
    at('filter').value = '';
    at('shared').checked = false;
    if (!dialog.open) dialog.showModal();
    at('filter').focus();
    load();
  }

  // Keep moved files outside the grid. Selecting a former name reveals the
  // installed card, without adding a shared texture to folder-wide edits.
  let folderRequest;
  function clearMoved() {
    folderRequest?.abort();
    folderRequest = null;
    const row = document.getElementById('library-moved-textures');
    if (row) { row.hidden = true; row.replaceChildren(); }
  }

  async function showMoved(folder, current, reveal) {
    const row = document.getElementById('library-moved-textures');
    if (!row || !/^(?:Characters|VFX)\/[^/]+\/[^/]+/i.test(folder)) return;
    const request = new AbortController();
    folderRequest = request;
    const active = () => !request.signal.aborted && current();
    try {
      const response = await fetch('/api/moved_textures?' + new URLSearchParams({folder}), {signal:request.signal});
      if (!response.ok) return;
      const data = await response.json();
      if (!active() || !data.ok || !data.textures?.length) return;
      const links = node('div', '', 'ct-moved-links');
      const names = new Set(), ambiguous = new Set();
      for (const {previous} of data.textures) {
        const name = previous.split('/').pop();
        if (names.has(name)) ambiguous.add(name);
        names.add(name);
      }
      for (const moved of data.textures) {
        const {previous, path} = moved;
        const name = previous.split('/').pop();
        const label = ambiguous.has(name) ? name + ' → ' + path : name;
        const button = node('button', label, 'btn');
        button.type = 'button';
        const icon = linkIcon('Show current texture in Library');
        icon.setAttribute('aria-hidden', 'true');
        button.prepend(icon);
        button.title = previous + '\nShow current texture in Library\n' + path;
        button.addEventListener('click', async () => {
          if (!active()) return;
          try {
            const result = await reveal(path);
            if (result === 'found' && isShared(moved)) {
              window.toast?.('Editing a shared texture can affect other costumes. Use Make private in Assembly for just this costume.', 'warning', 7000);
            } else if (result === 'unavailable') {
              window.toast?.('The current texture is no longer available in Library.', 'warning');
            }
          } catch (_) {
            window.toast?.('Could not open the current texture in Library.', 'warning');
          }
        });
        links.append(button);
      }
      const shared = data.textures.every(isShared);
      row.replaceChildren(node('strong', shared ? 'Now shared' : 'Moved textures'), links);
      lucide.createIcons({nodes:[links]});
      row.hidden = false;
      row.scrollLeft = 0;
    } catch (_) {
      // An unavailable reader must leave the normal folder and Used textures usable.
    }
  }

  window.AtelierCostumeTextures = Object.freeze({open, clearMoved, showMoved, linkIcon, isShared, impactReview, confirmImpact});
})();
