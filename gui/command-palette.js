// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Command Palette (Ctrl+K) and Keyboard Shortcuts reference sheet (?).
(() => {
  'use strict';

  let cmdOverlay = null;
  let shortcutsOverlay = null;
  let cmdOpener = null;
  let shortcutsOpener = null;
  let filtered = [];
  let activeIndex = 0;

  const SHORTCUT_GROUPS = [
    {
      title: 'Library & navigation',
      items: [
        ['Command palette', 'Ctrl+K'],
        ['Search heroes, skins and assets', 'Ctrl+F'],
        ['Quick preview selected card', 'Space / P'],
        ['Open context menu on focused card', 'Shift+F10'],
        ['Go to parent folder', 'Backspace / Alt+↑'],
        ['History back / forward', 'Alt+← / Alt+→'],
        ['Increase / decrease interface scale', 'Ctrl+Plus / Ctrl+Minus'],
        ['Reset interface scale', 'Ctrl+0'],
        ['Keyboard shortcuts', '?'],
      ],
    },
    {
      title: 'Editors',
      items: [
        ['Save changes in active editor', 'Ctrl+S'],
        ['Undo parameter edit', 'Ctrl+Z'],
        ['Redo parameter edit', 'Ctrl+Shift+Z'],
        ['Dismiss open dialog or preview', 'Escape'],
      ],
    },
    {
      title: 'Mod tray',
      items: [
        ['Mark multiple edits for delete', 'Ctrl+Click'],
        ['Mark range of edits', 'Shift+Click'],
        ['Delete edit without confirmation', 'Shift+Click ×'],
      ],
    },
    {
      title: 'Model Studio & Assembly',
      items: [
        ['Fit model to view', 'F'],
        ['Toggle wireframe', 'W'],
        ['Toggle floor grid', 'G'],
        ['Front / Right / Top camera', '1 / 3 / 7'],
        ['Frame clicked part', 'Double-click'],
      ],
    },
  ];

  // The shortcut and the palette share one destination. A mounted Studio may
  // still exist behind the costume chooser while the workspace changes page.
  function currentSearchField(origin) {
    const tray = origin?.closest?.('#sidebar') && document.getElementById('tray-search');
    if (tray?.getClientRects?.().length) return tray;
    const chooser = document.querySelector('body[data-page="workspace"] #workspace-choice:not([hidden]) #workspace-search');
    if (chooser?.getClientRects().length) return chooser;
    if (document.getElementById('viewport-overlay')?.classList.contains('active')) {
      const parts = document.getElementById('assembly-search');
      if (parts?.getClientRects().length) return parts;
      const materials = document.getElementById('viewport-material-search');
      if (materials?.getClientRects().length || materials?.closest('#viewport-guided-advanced:not([hidden])')) return materials;
      return parts?.closest('#viewport-box.is-assembly') ? parts : null;
    }
    return document.body.dataset.page === 'workspace' ? null : document.getElementById('search-input');
  }

  function focusSearch(field) {
    if (!field || field.disabled) return;
    if (!field.getClientRects().length && field.closest('#viewport-box')) {
      const pane = field.id === 'assembly-search' ? 'parts' : 'material';
      const tab = document.querySelector('#viewport-tools [data-studio-open="' + pane + '"]');
      if (tab?.getAttribute('aria-expanded') === 'false') tab.click();
      if (pane === 'parts') document.getElementById('assembly-geometry-tab')?.click();
    }
    const advanced = field.closest('details#viewport-guided-advanced');
    if (advanced) advanced.open = true;
    field.focus();
    field.select();
    window.AtelierNorthContinuity?.destination(field);
  }

  function staticCommands() {
    const project = window.atelierProject?.() || '';
    const search = currentSearchField(cmdOpener);
    const cmds = [
      { group: 'Navigation', icon: 'layout-grid', label: 'Open Library', keywords: 'assets home browse', action: () => document.getElementById('page-library')?.click() },
      { group: 'Navigation', icon: 'palette', label: 'Open Recolour costume workspace', keywords: 'workspace skin studio', action: () => document.getElementById('page-workspace')?.click() },
      { group: 'Navigation', icon: 'folder-open', label: 'Switch project…', keywords: 'projects open create', action: () => window.openProjectPicker?.() },
      { group: 'Navigation', icon: 'search', label: 'Focus search', shortcut: 'Ctrl+F', keywords: 'find filter',
        disabled: () => !search || search.disabled, action: () => focusSearch(search) },
      { group: 'Navigation', icon: 'refresh-cw', label: 'Refresh library view', keywords: 'reload grid', action: () => window.renderGrid?.() },
      { group: 'Mod tray', icon: 'download', label: 'Review & build mod…', keywords: 'export install pak', disabled: () => document.getElementById('install-btn')?.disabled, action: () => document.getElementById('install-btn')?.click() },
      { group: 'Mod tray', icon: 'plus', label: 'Add custom asset…', keywords: 'new texture mesh material', action: () => document.getElementById('add-asset-open')?.click() },
      { group: 'Mod tray', icon: 'layers', label: 'Selection profiles…', keywords: 'presets variants checkboxes', disabled: () => !project, action: () => window.AtelierTrayFilters?.openProfiles() },
      { group: 'Mod tray', icon: 'palette', label: 'Looks & themes…', keywords: 'look presets hero theme colours swatches recolour gold symbiote neon', disabled: () => !project, action: () => window.AtelierHeroThemes?.open() },
      { group: 'Mod tray', icon: 'trash-2', label: 'Recently deleted (Project trash)…', keywords: 'trash undo restore recover', disabled: () => !project, action: () => window.AtelierTrash?.open() },
      { group: 'Mod tray', icon: 'sparkles', label: 'Process S maps', keywords: 'specular diffuse blend', disabled: () => document.getElementById('process-s-maps')?.disabled || document.getElementById('process-s-maps-wrap')?.hidden, action: () => document.getElementById('process-s-maps')?.click() },
      { group: 'Tools', icon: 'folder-open', label: 'Open a mod…', keywords: 'inspect pak utoc zip', action: () => window.AtelierModOpen?.open() },
      { group: 'Tools', icon: 'package', label: 'Installed mods & clean-test…', keywords: 'mods folder enable disable sandbox pause', action: () => window.AtelierModsDrawer?.open() },
      { group: 'Tools', icon: 'wrench', label: 'Repatch a mod…', keywords: 'fix repair broken patch', action: () => window.openRepatcher?.() },
      { group: 'Tools', icon: 'shield-alert', label: 'Game patch radar…', keywords: 'update diff broken changed baseline season', action: () => window.AtelierPatchRadar?.open() },
      { group: 'Tools', icon: 'audio-waveform', label: 'Audio & Voice Studio…', keywords: 'audio voice line wwise bnk wem sound subtitle music', action: () => window.AtelierAudioStudio?.open() },
      { group: 'Tools', icon: 'sliders-horizontal', label: 'Settings…', keywords: 'appearance theme palette scale zoom paths blender motion', action: () => window.openPaths?.() },
      { group: 'Tools', icon: 'link-2', label: 'Set up agent connection (MCP)', keywords: 'codex model context protocol stdio', action: () => window.openPaths?.({field: 'agent-setup-open'}) },
      { group: 'Tools', icon: 'folder', label: 'Show project folder in Explorer', keywords: 'files folder open', action: () => window.showProjectFolder?.() },
      { group: 'Tools', icon: 'external-link', label: 'Open export folder', keywords: 'exported mods paks', action: async () => {
        try {
          const response = await window.atelierFetch?.('/api/open_export_folder', {method:'POST', body:'{}'});
          if (!response) return;
          const result = await response.json();
          if (!result.ok) window.toast?.(result.error || 'Could not open the export folder.', 'warning');
        } catch (_) { window.toast?.('Could not open the export folder.', 'warning'); }
      } },
      { group: 'Tools', icon: 'sparkles', label: 'What’s new…', keywords: 'changelog release notes', action: () => window.AtelierChangelog?.show() },
      { group: 'Tools', icon: 'keyboard', label: 'Keyboard shortcuts…', shortcut: '?', keywords: 'keys hotkeys help', action: () => openShortcuts() },
    ];
    const assets = window.AtelierAssetEditors?.projectAssets?.() || [];
    for (const item of assets) {
      cmds.push({
        group: 'Mod tray assets',
        asset: item,
        label: item.name || item.game_rel,
        sub: item.game_rel || '',
        keywords: `${item.file_type || ''} ${item.char_name || ''} ${item.skin_name || ''} ${item.game_rel || ''}`,
        action: () => window.handleImportedFileAction?.(item),
      });
    }
    return cmds.filter(c => !c.disabled?.());
  }

  function ensureCmdOverlay() {
    if (cmdOverlay) return cmdOverlay;
    cmdOverlay = document.createElement('div');
    cmdOverlay.id = 'command-overlay';
    cmdOverlay.className = 'overlay';
    cmdOverlay.innerHTML = `
      <section class="modal cmd-modal" role="dialog" aria-modal="true" aria-label="Command palette" tabindex="-1">
        <div class="cmd-search-bar">
          <i data-lucide="search" size="16" aria-hidden="true"></i>
          <input id="cmd-input" type="search" role="combobox" aria-expanded="true" aria-controls="cmd-list" aria-autocomplete="list" placeholder="Type a command or edited asset…" aria-label="Search commands" autocomplete="off" spellcheck="false">
          <span class="cmd-kbd">Esc</span>
        </div>
        <div class="cmd-body">
          <div class="cmd-list" id="cmd-list" role="listbox" aria-label="Commands"></div>
          <aside class="cmd-preview" id="cmd-preview" aria-label="Asset preview" hidden></aside>
        </div>
        <div class="cmd-footer" aria-hidden="true">
          <span><kbd class="cmd-kbd">↑↓</kbd> Navigate</span>
          <span><kbd class="cmd-kbd">↵</kbd> Run</span>
          <span><kbd class="cmd-kbd">Esc</kbd> Close</span>
        </div>
      </section>
    `;
    document.body.append(cmdOverlay);
    const input = cmdOverlay.querySelector('#cmd-input');
    input.addEventListener('input', () => renderCommands(input.value));
    cmdOverlay.addEventListener('click', event => {
      if (event.target === cmdOverlay) closePalette();
    });
    cmdOverlay.addEventListener('keydown', event => {
      if (event.defaultPrevented || event.isComposing) return;
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        closePalette();
      } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        if (!filtered.length) return;
        const step = event.key === 'ArrowDown' ? 1 : -1;
        activeIndex = (activeIndex + step + filtered.length) % filtered.length;
        syncActive();
        if (event.target !== input) document.getElementById(`cmd-option-${activeIndex}`)?.focus();
      } else if (event.key === 'Enter' && event.target === input) {
        event.preventDefault();
        const chosen = filtered[activeIndex];
        if (chosen) { closePalette(); chosen.action?.(); }
      }
    });
    if (window.lucide) window.lucide.createIcons({ nodes: [cmdOverlay] });
    return cmdOverlay;
  }

  function updateRail(selected) {
    const list = cmdOverlay?.querySelector('#cmd-list');
    const rail = list?.querySelector('.cmd-rail');
    if (!list || !rail) return;
    if (!selected) {
      rail.hidden = true;
      list.classList.remove('has-rail');
      return;
    }
    list.classList.add('has-rail');
    rail.hidden = false;
    const scaleY = (Math.max(16, selected.offsetHeight - 8) / 24).toFixed(4);
    rail.style.transform = `translate3d(0, ${selected.offsetTop + 4}px, 0) scaleY(${scaleY})`;
  }

  function updatePreview(cmd) {
    const pane = cmdOverlay?.querySelector('#cmd-preview');
    if (!pane) return;
    const asset = cmd?.asset;
    if (!asset) {
      window.AtelierMotion?.unfoldStop?.(pane);
      pane.hidden = true;
      pane.replaceChildren();
      return;
    }
    const wasHidden = pane.hidden;
    pane.hidden = false;
    pane.replaceChildren();

    const typeRow = document.createElement('div');
    typeRow.className = 'cmd-preview-type';
    if (window.AtelierMotion?.microPiece) {
      typeRow.append(window.AtelierMotion.microPiece(asset.file_type, 11));
    }
    const typeLabel = document.createElement('span');
    typeLabel.textContent = (asset.file_type || 'asset').toUpperCase();
    typeRow.append(typeLabel);

    const stage = document.createElement('div');
    stage.className = 'cmd-preview-stage';
    const colors = asset.ui_preview?.colors;
    if (Array.isArray(colors) && colors.length) {
      const strip = document.createElement('div');
      strip.className = 'cmd-preview-swatches';
      for (const c of colors.slice(0, 6)) {
        if (!Array.isArray(c) || c.length < 3) continue;
        const max = Math.max(1, c[0], c[1], c[2]);
        const hex = '#' + c.slice(0, 3).map(v => Math.max(0, Math.min(255, Math.round((v / max) * 255))).toString(16).padStart(2, '0')).join('');
        const chip = document.createElement('span');
        chip.style.background = hex;
        strip.append(chip);
      }
      if (strip.childElementCount) stage.append(strip);
    } else if (asset.file_type === 'texture' && asset.token && asset.game_rel) {
      const img = document.createElement('img');
      img.alt = '';
      img.src = `/api/preview?token=${encodeURIComponent(asset.token)}&game_rel=${encodeURIComponent(asset.game_rel)}`;
      stage.append(img);
    } else {
      const chip = window.AtelierCatalogueArt?.identityChip(asset);
      if (chip) stage.append(chip);
      else if (window.AtelierMotion?.microPiece) stage.append(window.AtelierMotion.microPiece(asset.file_type, 44));
    }

    const title = document.createElement('p');
    title.className = 'cmd-preview-title';
    title.textContent = asset.name || asset.game_rel || 'Asset';

    const meta = document.createElement('div');
    meta.className = 'cmd-preview-meta';
    const parts = [asset.char_name, asset.skin_name, asset.selected === false ? 'Excluded from build' : 'Included in build'].filter(Boolean);
    meta.textContent = parts.join(' · ');

    const path = document.createElement('div');
    path.className = 'cmd-preview-path';
    path.textContent = asset.game_rel || '';

    pane.append(typeRow, stage, title, meta, path);
    // The preview opens from the list divider once; changing selection settles cleanly.
    if (wasHidden && pane.getClientRects().length) {
      window.AtelierMotion?.unfold?.(pane, 'left');
    } else if (!wasHidden && window.AtelierMotion?.isExpressive?.()) {
      const frames = [{scale: '0.975', opacity: 0.75}, {scale: '1', opacity: 1}];
      const opts = {duration: 140, easing: 'cubic-bezier(0.2, 0, 0, 1)'};
      window.AtelierMotion.animate(stage, frames, opts, 'preview-pop');
      window.AtelierMotion.animate(title, frames, opts, 'preview-pop');
    }
  }

  function syncActive() {
    const buttons = [...cmdOverlay.querySelectorAll('.cmd-item')];
    buttons.forEach((btn, idx) => {
      const on = idx === activeIndex;
      btn.classList.toggle('is-active', on);
      btn.setAttribute('aria-selected', String(on));
    });
    const selected = buttons[activeIndex];
    const input = cmdOverlay.querySelector('#cmd-input');
    if (selected) {
      input.setAttribute('aria-activedescendant', selected.id);
      selected.scrollIntoView({ block: 'nearest' });
    } else input.removeAttribute('aria-activedescendant');
    updateRail(selected || null);
    updatePreview(filtered[activeIndex] || null);
  }

  function renderCommands(rawQuery = '', { cascade = false } = {}) {
    const list = cmdOverlay.querySelector('#cmd-list');
    const q = rawQuery.trim().toLowerCase();
    const terms = q ? q.split(/\s+/).filter(Boolean) : [];
    const all = staticCommands();
    // Size for this project, not the current match. Typing should not resize a dialog.
    cmdOverlay.querySelector('.cmd-modal').classList.toggle('can-preview', all.some(cmd => cmd.asset));
    filtered = terms.length
      ? all.filter(cmd => {
          const hay = `${cmd.group} ${cmd.label} ${cmd.sub || ''} ${cmd.keywords || ''}`.toLowerCase();
          return terms.every(t => hay.includes(t));
        })
      : all.filter(cmd => cmd.group !== 'Mod tray assets').concat(all.filter(cmd => cmd.group === 'Mod tray assets').slice(0, 8));
    activeIndex = 0;
    list.replaceChildren();
    const rail = document.createElement('span');
    rail.className = 'cmd-rail';
    rail.setAttribute('aria-hidden', 'true');
    rail.hidden = true;
    list.append(rail);
    if (!filtered.length) {
      const empty = document.createElement('div');
      empty.className = 'cmd-empty';
      empty.textContent = 'No matching commands or assets.';
      list.append(empty);
      syncActive();
      return;
    }
    let lastGroup = '';
    filtered.forEach((cmd, index) => {
      if (cmd.group !== lastGroup) {
        lastGroup = cmd.group;
        const heading = document.createElement('div');
        heading.className = 'cmd-group-label';
        heading.textContent = cmd.group;
        list.append(heading);
      }
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'cmd-item';
      btn.id = `cmd-option-${index}`;
      btn.setAttribute('role', 'option');
      const main = document.createElement('span');
      main.className = 'cmd-item-main';
      const lead = document.createElement('span');
      lead.className = 'cmd-item-icon';
      lead.setAttribute('aria-hidden', 'true');
      if (cmd.asset) {
        const chip = window.AtelierCatalogueArt?.identityChip(cmd.asset);
        if (chip) {
          chip.classList.add('cmd-item-art');
          const img = chip.tagName === 'IMG' ? chip : chip.querySelector?.('img');
          if (img && window.AtelierMotion?.microPiece) {
            img.addEventListener('error', () => {
              lead.replaceChildren(window.AtelierMotion.microPiece(cmd.asset.file_type, 11));
            }, { once: true });
          }
          lead.append(chip);
        } else if (window.AtelierMotion?.microPiece) {
          lead.append(window.AtelierMotion.microPiece(cmd.asset.file_type, 11));
        } else {
          const dot = document.createElement('span');
          dot.className = 'cmd-item-dot';
          dot.dataset.fileType = cmd.asset.file_type || '';
          lead.append(dot);
        }
      } else if (cmd.icon) {
        const icon = document.createElement('i');
        icon.setAttribute('data-lucide', cmd.icon);
        icon.setAttribute('size', '14');
        lead.append(icon);
      }
      const copy = document.createElement('span');
      copy.className = 'cmd-item-copy';
      const label = document.createElement('span');
      label.className = 'cmd-item-label';
      label.textContent = cmd.label;
      copy.append(label);
      if (cmd.sub) {
        const sub = document.createElement('span');
        sub.className = 'cmd-item-sub';
        sub.textContent = cmd.sub;
        copy.append(sub);
      }
      main.append(lead, copy);
      btn.append(main);
      if (cmd.shortcut) {
        const kbd = document.createElement('span');
        kbd.className = 'cmd-kbd';
        kbd.textContent = cmd.shortcut;
        btn.append(kbd);
      }
      function selectOption() {
        if (activeIndex === index) return;
        activeIndex = index;
        syncActive();
      }
      btn.addEventListener('focus', selectOption);
      btn.addEventListener('mouseenter', () => {
        if (!list.contains(document.activeElement)) selectOption();
      });
      btn.addEventListener('click', () => {
        if (!cmdOverlay.classList.contains('active') || !list.contains(btn)) return;
        closePalette();
        cmd.action?.();
      });
      list.append(btn);
    });
    if (window.lucide) window.lucide.createIcons({ nodes: [list] });
    if (cascade && window.AtelierMotion?.isExpressive?.() && window.AtelierMotion?.springs?.frames) {
      const top = [...list.querySelectorAll('.cmd-item')].slice(0, 8);
      if (top.length) {
        const frames = window.AtelierMotion.springs.frames(v => ({
          translate: `0 ${((1 - v) * 10).toFixed(2)}px`,
          scale: (0.94 + 0.06 * v).toFixed(4),
        }), {preset: 'snappy', steps: 14});
        top.forEach((btn, idx) => {
          window.AtelierMotion.animate(btn, frames, {
            duration: 160,
            delay: idx * 14,
            easing: 'linear',
            fill: 'backwards',
          }, 'cmd-cascade');
        });
      }
    }
    syncActive();
  }

  function openPalette() {
    cmdOpener = document.activeElement;
    const root = ensureCmdOverlay();
    root.classList.add('active');
    const input = root.querySelector('#cmd-input');
    input.value = '';
    renderCommands('', { cascade: true });
    input.focus();
    window.AtelierFoley?.pop?.();
  }

  function closePalette() {
    if (!cmdOverlay) return;
    window.AtelierMotion?.unfoldStop?.(cmdOverlay.querySelector('#cmd-preview'));
    cmdOverlay.classList.remove('active');
    if (cmdOpener?.isConnected) cmdOpener.focus();
    cmdOpener = null;
  }

  function ensureShortcutsOverlay() {
    if (shortcutsOverlay) return shortcutsOverlay;
    shortcutsOverlay = document.createElement('div');
    shortcutsOverlay.id = 'shortcuts-overlay';
    shortcutsOverlay.className = 'overlay';
    const sections = SHORTCUT_GROUPS.map(group => `
      <div class="shortcuts-section">
        <h3>${group.title}</h3>
        <ul class="shortcuts-list">
          ${group.items.map(([label, key]) => `<li><span>${label}</span><span class="cmd-kbd">${key}</span></li>`).join('')}
        </ul>
      </div>
    `).join('');
    shortcutsOverlay.innerHTML = `
      <section class="modal shortcuts-modal" role="dialog" aria-modal="true" aria-labelledby="shortcuts-title" tabindex="-1">
        <div class="trash-head">
          <h2 id="shortcuts-title">Keyboard shortcuts</h2>
          <button type="button" class="sb-clear" id="shortcuts-close" aria-label="Close keyboard shortcuts" title="Close"><i data-lucide="x" size="16" aria-hidden="true"></i></button>
        </div>
        <div class="shortcuts-grid">${sections}</div>
        <div class="trash-foot">
          <span class="trash-status">Press Ctrl+K to search commands.</span>
          <div class="trash-foot-actions">
            <button type="button" class="btn" id="shortcuts-done">Close</button>
          </div>
        </div>
      </section>
    `;
    document.body.append(shortcutsOverlay);
    shortcutsOverlay.querySelector('#shortcuts-close').addEventListener('click', closeShortcuts);
    shortcutsOverlay.querySelector('#shortcuts-done').addEventListener('click', closeShortcuts);
    shortcutsOverlay.addEventListener('click', event => {
      if (event.target === shortcutsOverlay) closeShortcuts();
    });
    shortcutsOverlay.addEventListener('keydown', event => {
      if (event.key === 'Escape' && !event.defaultPrevented) {
        event.preventDefault();
        event.stopPropagation();
        closeShortcuts();
      }
    });
    if (window.lucide) window.lucide.createIcons({ nodes: [shortcutsOverlay] });
    return shortcutsOverlay;
  }

  function openShortcuts() {
    shortcutsOpener = document.activeElement;
    const root = ensureShortcutsOverlay();
    root.classList.add('active');
    root.querySelector('.shortcuts-modal')?.focus();
  }

  function closeShortcuts() {
    if (!shortcutsOverlay) return;
    shortcutsOverlay.classList.remove('active');
    if (shortcutsOpener?.isConnected) shortcutsOpener.focus();
    shortcutsOpener = null;
  }

  document.addEventListener('keydown', event => {
    if (event.defaultPrevented || event.isComposing) return;
    const otherSurface = '.overlay.active:not(.mounted), dialog[open], #ctx-menu.active:not([data-folding])';
    if ((event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey && event.key.toLowerCase() === 'f') {
      if (document.querySelector('.overlay.active:not(#viewport-overlay), dialog[open], #ctx-menu.active:not([data-folding])')) return;
      event.preventDefault();
      focusSearch(currentSearchField(event.target));
      return;
    }
    if ((event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey && event.key.toLowerCase() === 'k') {
      if (cmdOverlay?.classList.contains('active')) {
        event.preventDefault();
        closePalette();
        return;
      }
      if (document.querySelector(otherSurface)) return;
      event.preventDefault();
      openPalette();
      return;
    }
    if (event.key === '?' && !event.ctrlKey && !event.metaKey && !event.altKey) {
      const target = event.target;
      if (target instanceof HTMLElement && target.closest('input, textarea, select, [contenteditable="true"]')) return;
      if (document.querySelector(otherSurface)) return;
      event.preventDefault();
      openShortcuts();
    }
  });

  window.AtelierCommands = Object.freeze({ openPalette, closePalette, openShortcuts, closeShortcuts });
})();
