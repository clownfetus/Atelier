// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Mod tray local filtering (search, type pills, hero chips) and saved export selection profiles.
(() => {
  'use strict';

  const TYPE_LABELS = {
    all: 'All',
    texture: 'Textures',
    mesh: 'Meshes',
    material: 'Materials',
    vfx: 'VFX',
    curve: 'Curves',
    widget: 'Widgets',
    audio: 'Audio',
    other: 'Other',
  };

  let query = '';
  let searchTimer = 0;
  let type = 'all';
  let hero = '';
  let lastLibraryQuery = '';
  let reveal = ''; // A temporary tray view. Never rewrite the two search inputs.
  let summaryState = null;
  let activeProject = '';
  let profilesOverlay = null;
  let profilesOpener = null;
  let profilesSession = null;
  let knownProfileCount = 0;
  let profileRequest = null;
  let profileRevision = 0;

  function itemType(item) {
    const ft = item?.file_type || 'other';
    return TYPE_LABELS[ft] ? ft : 'other';
  }

  function hasActiveFilter() {
    return !!(query.trim() || type !== 'all' || hero);
  }

  function renderFilter() {
    window.renderSidebar?.({filterOnly: true});
  }

  function clear() {
    const fromActions = document.activeElement?.closest('.tray-filter-summary');
    clearTimeout(searchTimer);
    searchTimer = 0;
    query = '';
    type = 'all';
    hero = '';
    // Clearing the Mod tray must never erase the parked Library search.
    reveal = '';
    const input = document.getElementById('tray-search');
    if (input) input.value = '';
    syncHeroChips();
    renderFilter();
    if (fromActions) (input?.getClientRects().length ? input : document.getElementById('tray-controls-toggle'))?.focus();
  }

  function toggleHero(heroId) {
    reveal = '';
    hero = hero === heroId ? '' : (heroId || '');
    syncHeroChips();
    renderFilter();
  }

  function syncHeroChips() {
    document.querySelectorAll('#mod-tray-heroes button.tray-hero-chip').forEach(btn => {
      btn.setAttribute('aria-pressed', String(!!hero && btn.dataset.heroId === hero));
    });
  }

  function filter(allItems, libraryQuery = '') {
    if (type !== 'all' && !allItems.some(item => itemType(item) === type)) type = 'all';
    if (hero && !allItems.some(item => window.AtelierCatalogueArt?.heroId(item) === hero)) hero = '';
    const libQ = String(libraryQuery || '').trim();
    if (libQ !== lastLibraryQuery || (!libQ && !hasActiveFilter()) || !allItems.length) reveal = '';
    if (reveal === 'all') return allItems;
    if (reveal === 'included') {
      const included = allItems.filter(item => item.selected);
      if (included.length) return included;
      reveal = '';
    }
    let result = allItems;
    if (libQ) {
      result = result.filter(i => window.AtelierLibraryTools?.matches(i, libQ));
    }
    const q = query.trim().toLowerCase();
    if (q) {
      result = result.filter(i => window.AtelierLibraryTools?.matches(i, q));
    }
    if (type !== 'all') {
      result = result.filter(i => itemType(i) === type);
    }
    if (hero) {
      result = result.filter(i => window.AtelierCatalogueArt?.heroId(i) === hero);
    }
    return result;
  }

  // A visible checkbox changes the total, not the hidden set. Keep the count
  // immediate without re-running search, redrawing the list or moving focus.
  function updateSelection(included) {
    const status = document.getElementById('tray-hidden-included');
    if (!status) return;
    let message = '';
    if (reveal === 'included') {
      message = 'Showing ' + included + (included === 1 ? ' included edit' : ' included edits');
    } else if (summaryState) {
      const {visible, hidden, source} = summaryState;
      let detail;
      if (reveal) detail = 'Showing all edits';
      else if (!visible) detail = '0 visible with ' + (source === 'Library search' ? 'this search' : source);
      else if (hidden) detail = hidden + ' hidden by ' + source;
      else detail = visible + (visible === 1 ? ' edit visible' : ' edits visible');
      message = included + ' included · ' + detail;
    }
    if (status.textContent !== message) status.textContent = message;
  }

  function updateControls(allItems, visibleItems, libraryQuery = '') {
    const bar = document.getElementById('tray-filter-bar');
    if (!bar) return;
    const libQ = String(libraryQuery || '').trim();
    lastLibraryQuery = libQ;
    const local = hasActiveFilter();
    const scoped = !!allItems.length && (local || !!libQ);
    const filtered = scoped && !reveal;
    const visibility = document.getElementById('tray-visibility');
    if (visibility) {
      const toggle = document.getElementById('tray-show-all');
      // Count the final intersection once, even when both searches hide a row.
      const count = items => items.reduce((total, item) => total + (item.selected ? 1 : 0), 0);
      const included = scoped ? count(allItems) : 0;
      summaryState = scoped ? {
        visible: visibleItems.length,
        hidden: included - count(visibleItems),
        source: local ? (libQ ? 'both filters' : 'tray filters') : 'Library search',
        offer: libQ && included && !visibleItems.length ? 'included' : 'all',
      } : null;
      const canReveal = scoped && (reveal || visibleItems.length < allItems.length);
      if (!canReveal && document.activeElement === toggle) document.getElementById('tray-controls-toggle')?.focus();
      visibility.hidden = !scoped;
      toggle.hidden = !canReveal;
      updateSelection(included);
      const label = reveal ? 'Return to filtered tray'
        : summaryState?.offer === 'included' ? 'Show included edits' : 'Show all tray assets';
      if (toggle.textContent !== label) toggle.textContent = label;
    }
    const status = document.getElementById('tray-controls-status');
    if (status) status.textContent = reveal ? 'Filters paused' : filtered ? 'Filters active' : '';
    if (allItems.length < 2 && !filtered) {
      bar.hidden = true;
      return;
    }
    bar.hidden = false;
    const searchRow = bar.querySelector('.tray-search-row');
    if (searchRow) searchRow.hidden = allItems.length < 2 && !hasActiveFilter();
    const pills = bar.querySelector('.tray-type-pills');
    const types = new Set(allItems.map(itemType));
    if (pills) {
      if (types.size <= 1) {
        pills.hidden = true;
        pills.replaceChildren();
        delete pills.dataset.sig;
      } else {
        pills.hidden = false;
        const keys = ['all', ...Object.keys(TYPE_LABELS).filter(k => k !== 'all' && types.has(k))];
        const sig = keys.join(',');
        if (pills.dataset.sig !== sig) {
          pills.dataset.sig = sig;
          pills.replaceChildren();
          for (const key of keys) {
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'tray-type-pill';
            btn.dataset.type = key;
            btn.textContent = TYPE_LABELS[key];
            btn.addEventListener('click', () => {
              reveal = '';
              type = key;
              renderFilter();
            });
            pills.append(btn);
          }
        }
        for (const btn of pills.querySelectorAll('button')) {
          btn.setAttribute('aria-pressed', String(type === btn.dataset.type));
        }
      }
    }
    const summary = bar.querySelector('.tray-filter-summary');
    if (summary) {
      summary.hidden = !filtered || !visibleItems.length;
      summary.replaceChildren();
      if (!summary.hidden) {
        const action = (label, handler) => {
          const btn = document.createElement('button');
          btn.type = 'button';
          btn.className = 'tray-filter-link';
          btn.textContent = label;
          btn.addEventListener('click', handler);
          summary.append(btn);
        };
        action('Include shown', () => setShownSelection(visibleItems, true));
        action('Exclude shown', () => setShownSelection(visibleItems, false));
        if (local) action('Clear tray filters', clear);
      }
    }
    syncHeroChips();
  }

  function setShownSelection(items, selected) {
    for (const item of items) item.selected = selected;
    window.renderSidebar?.();
    window.saveSelection?.();
  }

  // ── Selection Profiles modal ────────────────────────────────────────────────
  function isCurrentProfiles(session) {
    return session && session === profilesSession && session.project === window.atelierProject?.();
  }

  function setProfilesBusy(session, busy) {
    session.busy = busy;
    const controls = profilesOverlay.querySelectorAll('#profiles-form button, #profiles-list button');
    for (const button of controls) button.disabled = busy;
  }

  function ensureProfilesOverlay() {
    if (profilesOverlay) return profilesOverlay;
    profilesOverlay = document.createElement('div');
    profilesOverlay.id = 'profiles-overlay';
    profilesOverlay.className = 'overlay';
    profilesOverlay.innerHTML = `
      <section class="modal profiles-modal" role="dialog" aria-modal="true" aria-labelledby="profiles-title" tabindex="-1">
        <div class="trash-head">
          <h2 id="profiles-title"><i data-lucide="layers" size="18" aria-hidden="true"></i> Selection profiles</h2>
          <button type="button" class="sb-clear" id="profiles-close" aria-label="Close selection profiles" title="Close"><i data-lucide="x" size="16" aria-hidden="true"></i></button>
        </div>
        <p class="trash-note">Save the current Mod tray checkboxes and mod filename as a reusable preset for this project.</p>
        <form class="profiles-create" id="profiles-form">
          <input id="profiles-name-input" type="text" maxlength="48" placeholder="Profile name (e.g. Body only, No VFX)" aria-label="New profile name" autocomplete="off">
          <button type="submit" class="btn primary">Save current</button>
        </form>
        <div class="profiles-list" id="profiles-list" aria-live="polite"></div>
        <div class="trash-foot">
          <span class="trash-status" id="profiles-status" role="status"></span>
          <div class="trash-foot-actions">
            <button type="button" class="btn" id="profiles-done">Close</button>
          </div>
        </div>
      </section>
    `;
    document.body.append(profilesOverlay);
    profilesOverlay.querySelector('#profiles-close').addEventListener('click', closeProfiles);
    profilesOverlay.querySelector('#profiles-done').addEventListener('click', closeProfiles);
    profilesOverlay.addEventListener('click', event => {
      if (event.target === profilesOverlay) closeProfiles();
    });
    profilesOverlay.addEventListener('keydown', event => {
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        closeProfiles();
      }
    });
    profilesOverlay.querySelector('#profiles-form').addEventListener('submit', async event => {
      event.preventDefault();
      const input = profilesOverlay.querySelector('#profiles-name-input');
      const name = (input.value || '').trim();
      if (!name) { input.focus(); return; }
      const session = profilesSession;
      if (!isCurrentProfiles(session) || session.busy) return;
      const items = window.AtelierAssetEditors?.projectAssets?.() || [];
      const deselected = items.filter(i => !i.selected && i.game_rel).map(i => i.game_rel);
      const selected = items.filter(i => i.selected && i.game_rel).map(i => i.game_rel);
      const modName = document.getElementById('mod-name-input')?.value?.trim() || '';
      setProfilesBusy(session, true);
      try {
        const res = await window.atelierFetch('/api/project/profiles', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ name, deselected, selected, mod_name: modName }),
        }, session.project);
        const data = await res.json();
        if (!isCurrentProfiles(session)) return;
        if (!data.ok) throw new Error(data.error || 'Could not save profile.');
        input.value = '';
        renderProfiles(data.profiles || {}, session);
        window.toast?.(`Saved profile “${name}”`, 'success');
      } catch (error) {
        if (isCurrentProfiles(session)) window.toast?.(error.message, 'warning');
      } finally {
        if (isCurrentProfiles(session)) setProfilesBusy(session, false);
      }
    });
    if (window.lucide) window.lucide.createIcons({ nodes: [profilesOverlay] });
    return profilesOverlay;
  }

  function fetchProfiles(project) {
    if (profileRequest?.project === project) return profileRequest.promise;
    const request = {project};
    request.promise = window.atelierFetch('/api/project/profiles', {}, project)
      .then(res => res.json()).finally(() => { if (profileRequest === request) profileRequest = null; });
    profileRequest = request;
    return request.promise;
  }

  function setProfileCount(project, count) {
    if (knownProfileCount === count) return;
    knownProfileCount = count;
    window.updateInstallBtn?.();
    window.dispatchEvent(new CustomEvent('atelier:profile-count', {detail: {project, count}}));
  }

  async function refreshProfileCount(project) {
    const revision = ++profileRevision;
    try {
      const data = await fetchProfiles(project);
      if (project !== activeProject || revision !== profileRevision || !data.ok) return;
      setProfileCount(project, Object.keys(data.profiles || {}).length);
    } catch (_) { /* The single-build controls remain usable. */ }
  }

  function renderProfiles(profiles, session) {
    const list = profilesOverlay.querySelector('#profiles-list');
    const status = profilesOverlay.querySelector('#profiles-status');
    const entries = Object.entries(profiles || {});
    ++profileRevision;
    setProfileCount(session.project, entries.length);
    list.replaceChildren();
    status.textContent = entries.length ? `${entries.length} saved profile${entries.length === 1 ? '' : 's'}` : '';
    if (!entries.length) {
      const empty = document.createElement('div');
      empty.className = 'trash-empty';
      empty.innerHTML = '<strong>No selection profiles yet</strong><span>Save your current Mod tray checkboxes above to switch between mod variants quickly.</span>';
      list.append(empty);
      return;
    }
    // Apply only the rows counted in this dialog. A Blender extraction may
    // have added unticked images while the profiles were loading or open.
    const allAssets = session.assets;
    for (const [name, entry] of entries) {
      const card = document.createElement('div');
      card.className = 'profile-card';
      const desel = new Set(entry.deselected || []);
      const includedCount = allAssets.filter(a => !desel.has(a.game_rel)).length;
      const meta = document.createElement('div');
      meta.className = 'profile-meta';
      const title = document.createElement('div');
      title.className = 'profile-name';
      title.textContent = name;
      const sub = document.createElement('div');
      sub.className = 'profile-sub';
      sub.textContent = `${includedCount} of ${allAssets.length} included` + (entry.mod_name ? ` · ${entry.mod_name}` : '');
      meta.append(title, sub);

      const actions = document.createElement('div');
      actions.className = 'profile-actions';
      const applyBtn = document.createElement('button');
      applyBtn.type = 'button';
      applyBtn.className = 'btn primary';
      applyBtn.textContent = 'Apply';
      applyBtn.addEventListener('click', () => {
        if (!isCurrentProfiles(session) || session.busy) return;
        window.applySelectionProfile?.(name, entry, allAssets);
        closeProfiles();
      });
      const delBtn = document.createElement('button');
      delBtn.type = 'button';
      delBtn.className = 'btn danger';
      delBtn.textContent = 'Delete';
      delBtn.addEventListener('click', async () => {
        if (!isCurrentProfiles(session) || session.busy) return;
        setProfilesBusy(session, true);
        try {
          const res = await window.atelierFetch('/api/project/profiles/delete', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ name }),
          }, session.project);
          const data = await res.json();
          if (!isCurrentProfiles(session)) return;
          if (!data.ok) throw new Error(data.error || 'Could not delete profile.');
          renderProfiles(data.profiles || {}, session);
        } catch (error) {
          if (isCurrentProfiles(session)) window.toast?.(error.message, 'warning');
        } finally {
          if (isCurrentProfiles(session)) setProfilesBusy(session, false);
        }
      });
      actions.append(applyBtn, delBtn);
      card.append(meta, actions);
      list.append(card);
    }
  }

  async function openProfiles() {
    const project = window.atelierProject?.();
    if (!project) return;
    const root = ensureProfilesOverlay();
    if (!root.classList.contains('active')) profilesOpener = document.activeElement;
    const session = {project, busy: false, assets: window.AtelierAssetEditors?.projectAssets?.() || []};
    profilesSession = session;
    const input = root.querySelector('#profiles-name-input');
    const status = root.querySelector('#profiles-status');
    root.querySelector('#profiles-list').replaceChildren();
    input.value = '';
    status.textContent = 'Loading selection profiles…';
    setProfilesBusy(session, true);
    root.classList.add('active');
    input.focus();
    try {
      const data = await fetchProfiles(project);
      if (!isCurrentProfiles(session)) return;
      if (!data.ok) throw new Error(data.error || 'Could not load selection profiles.');
      renderProfiles(data.profiles || {}, session);
    } catch (error) {
      if (isCurrentProfiles(session)) status.textContent = error.message;
    } finally {
      if (isCurrentProfiles(session)) setProfilesBusy(session, false);
    }
  }

  function closeProfiles() {
    if (!profilesOverlay) return;
    profilesSession = null;
    profilesOverlay.classList.remove('active');
    if (profilesOpener?.isConnected) profilesOpener.focus();
    profilesOpener = null;
  }

  function init() {
    const toggle = document.getElementById('tray-controls-toggle');
    if (toggle) {
      const panels = [document.getElementById('tray-controls'), document.getElementById('tray-filename')];
      const shortWindow = matchMedia('(max-height: 500px)');
      const setExpanded = (expanded, animate = false) => {
        if (!expanded && panels.some(panel => panel.contains(document.activeElement))) toggle.focus();
        toggle.setAttribute('aria-expanded', String(expanded));
        toggle.title = expanded ? 'Collapse tray controls' : 'Expand tray controls';
        for (const panel of panels) panel.hidden = !expanded;
        if (expanded && animate && window.AtelierMotion?.unfold) {
          const tools = document.querySelector('#tray-controls .mod-tray-tools');
          if (tools) window.AtelierMotion.unfold(tools, 'top', 220);
        }
      };
      const useDefault = () => setExpanded(!shortWindow.matches, false);
      toggle.addEventListener('click', () => setExpanded(toggle.getAttribute('aria-expanded') !== 'true', true));
      shortWindow.addEventListener('change', useDefault);
      useDefault();
    }
    document.getElementById('tray-show-all')?.addEventListener('click', () => {
      if (!summaryState) return;
      reveal = reveal ? '' : summaryState.offer;
      renderFilter();
    });
    const input = document.getElementById('tray-search');
    if (input) {
      input.addEventListener('input', () => {
        query = input.value;
        reveal = '';
        clearTimeout(searchTimer);
        searchTimer = setTimeout(() => { searchTimer = 0; renderFilter(); }, 100);
      });
    }
  }

  // The first tray render can precede DOMContentLoaded while Studio modules load.
  // Missing it would treat the first checkbox edit as a change of project.
  window.addEventListener('atelier:project-assets', event => {
    const next = event.detail?.project || '';
    if (profilesSession && profilesSession.project !== next) closeProfiles();
    if (next !== activeProject) {
      clearTimeout(searchTimer);
      searchTimer = 0;
      activeProject = next;
      reveal = '';
      knownProfileCount = 0;
      if (next) refreshProfileCount(next);
      query = '';
      type = 'all';
      hero = '';
      const input = document.getElementById('tray-search');
      if (input) input.value = '';
    }
  });

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, { once: true });
  else init();

  window.AtelierTrayFilters = Object.freeze({
    filter,
    updateControls,
    updateSelection,
    showingIncluded: () => reveal === 'included',
    toggleHero,
    clear,
    hasActiveFilter,
    selectedHero: () => hero,
    openProfiles,
    closeProfiles,
    profileCount: project => project === activeProject ? knownProfileCount : 0,
  });
})();
