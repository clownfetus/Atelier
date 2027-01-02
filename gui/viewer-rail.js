// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Both viewers use native disclosures. Keep their content in place, so the
// active tool can change without moving a focused control or reloading a preview.
(() => {
  'use strict';
  function bind(rail, onOpen) {
    const menus = [...rail.querySelectorAll(':scope > details')];
    function dismiss(restore = false) {
      const menu = menus.find(item => item.open);
      if (!menu) return false;
      menu.open = false;
      if (restore) menu.querySelector('summary').focus({preventScroll:true});
      return true;
    }
    for (const menu of menus) {
      menu.addEventListener('toggle', () => {
        if (!menu.open) return;
        for (const other of menus) if (other !== menu) other.open = false;
        onOpen?.(menu);
      });
    }
    rail.addEventListener('keydown', event => {
      if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey ||
          !['ArrowUp','ArrowDown','Home','End'].includes(event.key)) return;
      const nodes = [...rail.querySelectorAll(':scope > button, :scope > details > summary')]
        .filter(node => !node.disabled && node.getClientRects().length);
      const i = nodes.indexOf(event.target);
      if (i < 0) return;
      event.preventDefault();
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? nodes.length - 1
        : (i + (event.key === 'ArrowUp' ? -1 : 1) + nodes.length) % nodes.length;
      nodes[next].focus();
    });
    return {dismiss};
  }

  function bindHistory(menu) {
    const summary = menu.querySelector('summary');
    const panel = menu.querySelector('div');
    function alignPanel() {
      if (!menu.open) return;
      const left = menu.closest('footer, .mat-foot').getBoundingClientRect().left;
      const end = menu.getBoundingClientRect().right;
      panel.style.right = Math.min(0, end - panel.offsetWidth - left - 8) + 'px';
    }
    menu.addEventListener('toggle', alignPanel);
    window.addEventListener('resize', alignPanel);
    menu.addEventListener('keydown', event => {
      if (event.key !== 'Escape' || !menu.open) return;
      event.preventDefault();
      event.stopPropagation();
      menu.open = false;
      summary.focus();
    });
    menu.addEventListener('click', event => {
      const button = event.target.closest('button');
      if (!button) return;
      menu.open = false;
      if (document.activeElement === button || document.activeElement === document.body) summary.focus();
    });
    menu.addEventListener('focusout', event => {
      if (event.relatedTarget && !menu.contains(event.relatedTarget)) menu.open = false;
    });
    document.addEventListener('pointerdown', event => {
      if (menu.open && !menu.contains(event.target)) menu.open = false;
    });
  }

  document.querySelectorAll('.editor-history').forEach(bindHistory);

  // A mounted editor keeps one copy of each field and one preview. Change
  // visibility separately from the hidden state owned by filters and loaders.
  const mounted = new WeakMap();
  function clear(host) {
    mounted.get(host)?.destroy();
  }
  function mount(host, {label, controls, tools, initial, onChange}) {
    const previous = mounted.get(host);
    const selected = initial ?? previous?.active;
    previous?.destroy();
    const events = new AbortController();
    const rail = document.createElement('nav');
    rail.className = 'viewer-rail';
    rail.setAttribute('aria-label', label);
    const heading = document.createElement('header');
    heading.className = 'editor-heading';
    const title = document.createElement('h3');
    const hint = document.createElement('p');
    heading.append(title, hint);
    controls.prepend(heading);
    controls.classList.add('editor-controls');
    host.classList.add('viewer-workarea', 'editor-workarea');
    host.prepend(rail);
    const buttons = new Map();
    for (const tool of tools) {
      const button = document.createElement('button');
      button.type = 'button';
      button.dataset.tool = tool.key;
      button.setAttribute('aria-controls', controls.id);
      const icon = document.createElement('i');
      icon.dataset.lucide = tool.icon;
      icon.setAttribute('aria-hidden','true');
      const caption = document.createElement('span');
      caption.textContent = tool.label;
      button.append(icon, caption);
      rail.append(button);
      buttons.set(tool.key, button);
    }
    window.lucide?.createIcons({nodes:[rail]});
    bind(rail);
    let active;
    function show(key, focus = false) {
      const tool = tools.find(item => item.key === key);
      const last = active;
      active = tool?.key || '';
      host.dataset.activeTool = active;
      for (const [id, button] of buttons) button.setAttribute('aria-expanded', String(active === id));
      title.textContent = tool?.title || tool?.label || '';
      hint.textContent = tool?.hint || '';
      controls.toggleAttribute('data-tool-hidden', !active);
      for (const part of controls.querySelectorAll('[data-tool-pane]')) {
        part.toggleAttribute('data-tool-hidden', !part.dataset.toolPane.split(' ').includes(active));
      }
      if (last !== active) controls.scrollTop = 0;
      onChange?.(active, last);
      if (focus) buttons.get(active || last)?.focus({preventScroll:true});
    }
    function dismiss() {
      if (!active) return false;
      show('', true);
      return true;
    }
    rail.addEventListener('click', event => {
      const button = event.target.closest('button[data-tool]');
      if (!button) return;
      show(active === button.dataset.tool ? '' : button.dataset.tool, true);
    });
    const shell = host.closest('[role="dialog"], dialog') || host;
    shell.addEventListener('keydown', event => {
      // A freshly opened dialog focuses Close. Keep its one-key exit and
      // unsaved-changes prompt until the user actually enters a tool.
      if (event.key !== 'Escape' || event.defaultPrevented || event.target.matches('[data-editor-close]')) return;
      if (event.isComposing || event.target.matches('input[type="search"]') && event.target.value ||
          CSS.supports('selector(select:open)') && shell.querySelector('select:open')) {
        event.stopPropagation();
        return;
      }
      if (!active) return;
      event.preventDefault();
      event.stopPropagation();
      dismiss();
    }, {signal:events.signal});
    const api = {
      get active() { return active; },
      show, dismiss,
      destroy() {
        events.abort();
        rail.remove();
        heading.remove();
        controls.removeAttribute('data-tool-hidden');
        controls.querySelectorAll('[data-tool-hidden]').forEach(part => part.removeAttribute('data-tool-hidden'));
        controls.classList.remove('editor-controls');
        host.classList.remove('editor-workarea', 'viewer-workarea');
        delete host.dataset.activeTool;
        mounted.delete(host);
      },
    };
    mounted.set(host, api);
    show(selected === '' || buttons.has(selected) ? selected : tools[0]?.key);
    return api;
  }
  window.AtelierViewerRail = Object.freeze({bind, mount, clear, bindHistory});
})();
