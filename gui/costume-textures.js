(() => {
  'use strict';
  let dialog, state;
  const node = (tag, text, className) => {
    const element = document.createElement(tag);
    if (text) element.textContent = text;
    if (className) element.className = className;
    return element;
  };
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
    const rows = state.rows.filter(row => (!shared || row.shared) && (!query ||
      [row.path, ...row.roles, ...row.materials].some(text => text.toLocaleLowerCase().includes(query))));
    at('list').replaceChildren();
    if (!rows.length) {
      at('status').textContent = (query || shared) && state.rows.length ? 'No textures match those filters.'
        : 'No texture links could be verified for this view. Try the other view, or check the game mapping in Settings.';
      return;
    }
    const partial = state.partial ? ' Some material links could not be verified.' : '';
    at('status').textContent = `${rows.length} ${rows.length === 1 ? 'texture link' : 'texture links'}. Shared maps can affect other costumes.${partial}`;
    for (const group of ['Body', 'Head', 'Equipment']) {
      const visible = rows.filter(row => row.group === group);
      if (!visible.length) continue;
      const section = node('section');
      section.append(node('h3', group));
      const items = node('ul', '', 'ct-items');
      for (const row of visible) {
        const item = node('li');
        const action = node('button', '', 'ct-asset');
        action.type = 'button';
        action.title = row.path;
        const name = row.path.split('/').at(-1);
        const line = node('span', '', 'ct-asset-line');
        line.append(node('strong', name));
        if (row.shared) line.append(node('span', 'Shared', 'ar-chip'));
        action.append(line, node('span', row.roles.join(' · '), 'muted'));
        action.setAttribute('aria-label', `Open ${name} in Library${row.shared ? ', shared texture' : ''}`);
        action.addEventListener('click', () => jump(row.path));
        item.append(action);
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
      current.views.set(view, data);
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

  async function jump(path) {
    const current = state;
    if (!current || !dialog.open) return;
    current.restore = false;
    dialog.close();
    try {
      if (current.project !== window.atelierProject?.()) return;
      if (await current.openAsset(path, current.project) === 'unavailable')
        window.toast?.('This exact texture could not be found in Library.', 'warning');
    } catch (_) {
      window.toast?.('This exact texture could not be found in Library.', 'warning');
    }
  }

  function open({skin, name, view = 'gameplay', opener, returnFocus, openAsset}) {
    if (!/^[0-9]{7}$/.test(skin || '') || typeof openAsset !== 'function') return;
    setup();
    state?.request?.abort();
    state = {skin, openAsset, opener, returnFocus, restore:true, views:new Map(), project:window.atelierProject?.()};
    at('costume').textContent = (name || skin) + ' · Installed game materials';
    at('view').value = view;
    at('filter').value = '';
    at('shared').checked = false;
    if (!dialog.open) dialog.showModal();
    at('filter').focus();
    load();
  }

  window.AtelierCostumeTextures = Object.freeze({open});
})();
