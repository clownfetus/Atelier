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
  let bodyAnim = null;

  function dialog() {
    return document.getElementById('setup-dialog');
  }

  function bar() {
    return document.getElementById('settings-tabs');
  }

  function select(tabId, { scrollTop = true } = {}) {
    if (!TABS.some(t => t.id === tabId)) tabId = 'all';
    const prevTab = active;
    const prevIdx = TABS.findIndex(t => t.id === prevTab);
    const nextIdx = TABS.findIndex(t => t.id === tabId);
    active = tabId;
    const dlg = dialog();
    if (dlg) dlg.dataset.settingsTab = tabId;
    const body = dlg?.querySelector('.setup-body');
    if (body) {
      body.setAttribute('aria-labelledby', `settings-tab-${tabId}`);
      if (scrollTop) body.scrollTop = 0;
      if (bodyAnim) { try { bodyAnim.cancel(); } catch (_) {} bodyAnim = null; }
      const overlayOpen = document.getElementById('setup-overlay')?.classList.contains('active');
      const allowed = window.AtelierMotionPolicy ? window.AtelierMotionPolicy.allows(1) : !matchMedia('(prefers-reduced-motion: reduce)').matches;
      if (overlayOpen && prevTab !== tabId && allowed && !document.hidden && typeof body.animate === 'function') {
        const dir = nextIdx >= prevIdx ? 1 : -1;
        bodyAnim = body.animate([
          { clipPath: dir > 0 ? 'inset(0 0 0 100%)' : 'inset(0 100% 0 0)', translate: `${6 * dir}px 0` },
          { clipPath: 'inset(0)', translate: '0 0' },
        ], {
          duration: 220,
          easing: window.AtelierMotion?.ease?.unfold || 'cubic-bezier(0.16, 1, 0.3, 1)',
        });
        bodyAnim.onfinish = () => { bodyAnim = null; };
      }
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
    if (!fieldId) {
      select('all', { scrollTop: true });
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
    if (btn) btn.classList.toggle('has-error', !!hasError);
  }

  function init() {
    const nav = bar();
    if (!nav) return;
    const body = dialog()?.querySelector('.setup-body');
    if (!body) return;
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
      btn.addEventListener('click', () => select(tab.id));
      nav.append(btn);
    }
    window.AtelierMotion?.detent?.attach(nav, '.settings-tab');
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
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, { once: true });
  else init();

  window.AtelierSettingsTabs = Object.freeze({ select, revealField, setTabError, current: () => active });
})();
