// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Category tab navigation for the Settings dialog.
(() => {
  'use strict';

  const TABS = [
    { id: 'all', label: 'All' },
    { id: 'appearance', label: 'Appearance' },
    { id: 'paths', label: 'Paths & keys' },
    { id: 'export', label: 'Export & tools' },
    { id: 'behaviour', label: 'Behaviour & motion' },
    { id: 'about', label: 'About' },
  ];

  let active = 'all';
  const scrollPositions = new Map();

  function dialog() {
    return document.getElementById('setup-dialog');
  }

  function bar() {
    return document.getElementById('settings-tabs');
  }

  function select(tabId, { scrollTop = true, pointer = false } = {}) {
    if (!TABS.some(t => t.id === tabId)) tabId = 'all';
    const previous = active;
    const dlg = dialog();
    const body = dlg?.querySelector('.setup-body');
    if (body && previous !== tabId) scrollPositions.set(previous, body.scrollTop);
    active = tabId;
    if (dlg) dlg.dataset.settingsTab = tabId;
    if (body) {
      body.setAttribute('aria-labelledby', `settings-tab-${tabId}`);
      if (scrollTop && previous !== tabId) body.scrollTop = scrollPositions.get(tabId) || 0;
      const motion = window.AtelierMotion;
      if (pointer && previous !== tabId && window.AtelierMotionPolicy?.allows(2) &&
          !matchMedia('(forced-colors: active)').matches) {
        const index = id => TABS.findIndex(tab => tab.id === id);
        motion?.unfold?.(body, index(previous) < index(tabId) ? 'right' : 'left', motion.exitMs);
      } else motion?.unfoldStop?.(body);
    }
    const nav = bar();
    if (nav) {
      nav.querySelectorAll('.settings-tab').forEach(btn => {
        const selected = btn.dataset.tab === tabId;
        btn.setAttribute('aria-selected', String(selected));
        btn.tabIndex = selected ? 0 : -1;
      });
    }
  }

  function revealField(fieldId) {
    // Opening Settings starts a new visit. A deep link takes precedence over old offsets.
    scrollPositions.clear();
    if (!fieldId) {
      select('all', { scrollTop: false });
      const body = dialog()?.querySelector('.setup-body');
      if (body) body.scrollTop = 0;
      return;
    }
    const el = document.getElementById(fieldId);
    const group = el?.closest('[data-settings-group]')?.dataset.settingsGroup;
    if (group && active !== 'all' && active !== group) {
      select(group, { scrollTop: false });
    }
    el?.scrollIntoView({ block: 'center' });
  }

  function setTabError(tabId, hasError) {
    const btn = document.getElementById(`settings-tab-${tabId}`);
    if (!btn) return;
    btn.classList.toggle('has-error', !!hasError);
    if (hasError) btn.setAttribute('aria-description', 'Contains a setting that needs attention.');
    else btn.removeAttribute('aria-description');
  }

  // A project may opt into a safer starting point, never into automatic installation.
  const defaultKey = project => 'atelier.exportOnly.' + project;
  function startsExportOnly(project) {
    return !!project && _store.get(defaultKey(project)) === '1';
  }
  function projectDefaults(project) {
    const section = document.getElementById('setup-project-defaults');
    if (!section) return;
    section.hidden = !project;
    if (!project) return;
    const field = document.getElementById('settings-project-export-only');
    const status = document.getElementById('settings-project-default-status');
    document.getElementById('settings-project-name').textContent = project;
    status.hidden = true;
    field.checked = startsExportOnly(project);
    field.onchange = () => {
      if (window.atelierProject?.() !== project) return projectDefaults(window.atelierProject?.());
      const requested = field.checked;
      _store.set(defaultKey(project), requested ? '1' : '0');
      field.checked = startsExportOnly(project);
      status.textContent = field.checked !== requested ? 'Could not save the project default on this device.'
        : requested ? 'Applied to the next review.' : 'Reviews will use your last destination.';
      status.hidden = false;
    };
  }

  function init() {
    const nav = bar();
    if (!nav) return;
    const body = dialog()?.querySelector('.setup-body');
    if (!body) return;
    window.addEventListener('atelier:preferences', () => {
      if (!window.AtelierMotionPolicy?.allows(2)) window.AtelierMotion?.unfoldStop?.(body);
    });
    body.id = 'settings-panel';
    body.setAttribute('role', 'tabpanel');
    nav.replaceChildren();
    for (const tab of TABS) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'settings-tab';
      btn.id = `settings-tab-${tab.id}`;
      btn.setAttribute('role', 'tab');
      btn.setAttribute('aria-controls', body.id);
      btn.dataset.tab = tab.id;
      btn.textContent = tab.label;
      btn.addEventListener('click', event => select(tab.id, {pointer:event.detail > 0}));
      nav.append(btn);
    }
    nav.addEventListener('keydown', event => {
      const buttons = [...nav.querySelectorAll('.settings-tab')];
      const idx = buttons.indexOf(document.activeElement);
      if (idx < 0) return;
      let next = -1;
      if (event.key === 'ArrowRight') next = (idx + 1) % buttons.length;
      else if (event.key === 'ArrowLeft') next = (idx - 1 + buttons.length) % buttons.length;
      else if (event.key === 'Home') next = 0;
      else if (event.key === 'End') next = buttons.length - 1;
      if (next >= 0) {
        event.preventDefault();
        buttons[next].focus();
        select(buttons[next].dataset.tab);
      }
    });
    select('all', { scrollTop: false });
    window.AtelierMotion?.detent?.attach(nav, '.settings-tab', el => el.getAttribute('aria-selected') === 'true');
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, { once: true });
  else init();

  window.AtelierSettingsTabs = Object.freeze({ select, revealField, setTabError, projectDefaults, startsExportOnly, current: () => active });
})();
