// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Apply appearance before CSS to avoid a flash. UI colors never enter projects.
(() => {
  'use strict';
  const themeKey = 'atelier.theme', paletteKey = 'atelier.appearance';
  const finishKey = 'atelier.workspaceFinish', defaultPalette = 'atmospheric';
  const readFinish = value => value === 'flat' ? 'flat' : 'atmospheric';
  const modes = ['light', 'dark'], colors = ['background', 'surface', 'foreground', 'accent'];
  const validTheme = value => ['system', ...modes].includes(value);
  const system = window.matchMedia('(prefers-color-scheme: dark)');
  const palettes = {
    studio: {
      light: ['#f4f6f8', '#e6eaef', '#0d151f', '#0d151f'],
      dark: ['#0d151f', '#212e3b', '#f4f6f8', '#f4f6f8'],
    },
    darcula: {
      light: ['#faf8f4', '#ebe6de', '#323232', '#875327'],
      dark: ['#2b2b2b', '#3c3f41', '#a9b7c6', '#e7b176'],
    },
    repak: {
      light: ['#faf7f7', '#ece5e5', '#272326', '#aa2436'],
      dark: ['#101012', '#252527', '#f2eeee', '#ff5c68'],
    },
    contrast: {light:['#ffffff','#ededed','#000000','#003c99'], dark:['#080808','#181818','#ffffff','#afd2ff']},
    blueprint: {light:['#edf4fa','#dce8f2','#152e48','#215f9b'], dark:['#102235','#1b344c','#e4eff9','#88c5ff']},
    comic: {light:['#faf5e8','#e9e0ca','#201d17','#a12b24'], dark:['#201e19','#343028','#fff3d7','#ff9a80']},
    atmospheric: {light:['#f6f8fc','#e7eefc','#111318','#2b7fff'], dark:['#03060e','#141a2b','#f5f7fb','#69c9ff']},
  };
  // Status colours and small category icons (SPEC section 2). Other palettes move only their lightness.
  // The mark's own colours are in tokens.css, and no theme ever touches them.
  const fixed = {
    light: {
      status: {complete: '#419145', warning: '#9e7c18', error: '#e74165'},
      sentence: {complete: '#337136', warning: '#7a6013', error: '#c5193e'},
      icon: {texture: '#3364b1', mesh: '#2d6f5e', material: '#a74718', neutral: '#4e5f73'},
    },
    dark: {
      status: {complete: '#b6eba8', warning: '#e6c35c', error: '#ec6a86'},
      sentence: {complete: '#b6eba8', warning: '#e6c35c', error: '#ec6a86'},
      icon: {texture: '#6b95d4', mesh: '#45ab91', material: '#eb9a72', neutral: '#b4c0ce'},
    },
  };
  const defaults = () => ({preset: defaultPalette, custom: {}, saved: []});
  const validColors = p => p && colors.every(key => typeof p[key] === 'string' && /^#[0-9a-f]{6}$/i.test(p[key]));
  const copyColors = p => Object.fromEntries(colors.map(key => [key, p[key].toLowerCase()]));
  function read(key) {
    try { return localStorage.getItem(key); } catch { return null; }
  }
  function write(key, value) {
    try { localStorage.setItem(key, value); } catch { /* In-session fallback. */ }
  }
  function parseAppearance(value) {
    const clean = defaults();
    try {
      const saved = JSON.parse(value);
      if (!saved || ![1, 2].includes(saved.version)) return clean;
      if (Array.isArray(saved.saved)) {
        for (const entry of saved.saved.slice(0, 24)) {
          if (!entry || !/^palette-[a-z0-9-]{1,80}$/.test(entry.id) || typeof entry.name !== 'string'
              || !entry.name.trim() || !modes.every(mode => validColors(entry.colors?.[mode]))
              || clean.saved.some(p => p.id === entry.id)) continue;
          clean.saved.push({id: entry.id, name: entry.name.trim().slice(0, 40),
            colors: Object.fromEntries(modes.map(mode => [mode, copyColors(entry.colors[mode])]))});
        }
      }
      if ([...Object.keys(palettes), 'custom', ...clean.saved.map(p => p.id)].includes(saved.preset)) clean.preset = saved.preset;
      if (saved.preset === 'dracula') clean.preset = 'darcula';
      for (const mode of modes) {
        const candidate = saved.custom?.[mode];
        if (validColors(candidate)) clean.custom[mode] = copyColors(candidate);
      }
    } catch { /* Invalid storage falls back to the default palette. */ }
    return clean;
  }
  const savedTheme = read(themeKey);
  let preference = validTheme(savedTheme) ? savedTheme : 'system';
  let appearance = parseAppearance(read(paletteKey));
  let finish = readFinish(read(finishKey));
  const applied = new Set();
  const resolvedMode = () => preference === 'system' ? (system.matches ? 'dark' : 'light') : preference;
  let nativeScheduled = false, lastNative = '';
  function syncNative() {
    if (!window.pywebview?.api?.set_window_theme) return;
    if (nativeScheduled) return;
    nativeScheduled = true;
    queueMicrotask(() => {
      nativeScheduled = false;
      const mode = resolvedMode(), payload = [mode, palette(appearance.preset, mode).background, preference,
        palette(appearance.preset, 'light').background, palette(appearance.preset, 'dark').background];
      const signature = JSON.stringify(payload); if (signature === lastNative) return; lastNative = signature;
      window.pywebview.api.set_window_theme(...payload).catch(() => {lastNative = '';});
    });
  }
  window.addEventListener('pywebviewready', syncNative);
  function palette(preset, mode) {
    const saved = appearance.saved.find(p => p.id === preset);
    if (saved) return {...saved.colors[mode]};
    if (preset === 'custom' && appearance.custom[mode]) return {...appearance.custom[mode]};
    return Object.fromEntries(colors.map((key, index) => [key, (palettes[preset] || palettes.studio)[mode][index]]));
  }
  const rgb = hex => hex.slice(1).match(/../g).map(value => parseInt(value, 16));
  const mix = (a, b, weight) => '#' + rgb(a).map((value, index) =>
    Math.round(value * (1 - weight) + rgb(b)[index] * weight).toString(16).padStart(2, '0')).join('');
  const luminance = hex => rgb(hex).map(v => v / 255).map(v => v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4)
    .reduce((total, value, index) => total + value * [.2126, .7152, .0722][index], 0);
  const contrast = (a, b) => (Math.max(luminance(a), luminance(b)) + .05) / (Math.min(luminance(a), luminance(b)) + .05);
  function readable(color, backgrounds, target = 4.5) {
    const score = candidate => Math.min(...backgrounds.map(bg => contrast(candidate, bg)));
    const end = score('#ffffff') > score('#000000') ? '#ffffff' : '#000000';
    for (let step = 0; step <= 100; step++) {
      const candidate = mix(color, end, step / 100);
      if (score(candidate) >= target) return candidate;
    }
    return end;
  }
  // Keep a single ink through pointer travel. Mixing *towards* the label
  // unconditionally took twelve light/dark preset pairs below 4.5:1 on hover.
  // Test the deeper press first; use the same direction for both states.
  function actionFills(primary, ink) {
    const dark = luminance(ink) < luminance(primary);
    const toward = dark ? '#000000' : '#ffffff';
    const away = dark ? '#ffffff' : '#000000';
    const end = contrast(ink, mix(primary, toward, .14)) >= 4.5 ? toward : away;
    return {hover: mix(primary, end, .07), pressed: mix(primary, end, .14)};
  }
  // Two contrasting hues can both support black labels while their
  // intermediate sRGB mixture does not. The pane is also a reading surface.
  const layers = (bg, surface) => [bg, mix(bg, surface, .35), mix(bg, surface, .65), surface];
  const readableOn = (fg, surfaces) => surfaces.every(bg => contrast(fg, bg) >= 4.5);
  function roles(p, mode) {
    const bg = p.background, fg = readable(p.foreground, [bg]);
    let backgrounds = layers(bg, p.surface);
    // Move only the rendered surface. The final step is the known-safe
    // background; never change the stored swatch or the user's canvas.
    for (let step = 1; step <= 100 && !readableOn(fg, backgrounds); step++) {
      backgrounds = layers(bg, mix(p.surface, bg, step / 100));
    }
    const [, low, pane, surface] = backgrounds;
    const primary = readable(p.accent, backgrounds);
    const primaryContainer = mix(surface, primary, .18);
    const secondaryContainer = mix(surface, primary, .08);
    const error = AtelierColourFit.fit(fixed[mode].sentence.error, backgrounds, 4.5);
    const errorContainer = mix(surface, error, .16);
    return {
      'surface': bg,
      'surface-container-lowest': bg,
      'surface-container-low': low,
      'surface-container': pane,
      'surface-container-high': surface,
      'surface-container-highest': surface,
      'on-surface': fg,
      'on-surface-variant': readable(mix(fg, bg, .22), backgrounds),
      'primary': primary,
      'on-primary': contrast(primary, '#ffffff') > contrast(primary, '#000000') ? '#ffffff' : '#000000',
      'primary-container': primaryContainer, 'on-primary-container': readable(fg, [primaryContainer]),
      'secondary-container': secondaryContainer, 'on-secondary-container': readable(fg, [secondaryContainer]),
      'outline': readable(mix(fg, bg, .45), backgrounds, 3),
      'outline-variant': mix(surface, fg, .2),
      'error': error, 'error-container': errorContainer, 'on-error-container': readable(fg, [errorContainer]),
    };
  }
  window.addEventListener('atelier:preferences', () => applyNow());
  function apply() {
    if (!window.AtelierPreferences?.revealTheme(applyNow)) {
      if (document.body) {
        const root = document.documentElement;
        root.dataset.themeSwitching = 'true';
        try {
          applyNow();
          void root.offsetHeight;
        } finally {
          delete root.dataset.themeSwitching;
        }
      } else {
        applyNow();
      }
    }
  }
  function applyNow() {
    const mode = resolvedMode(), p = palette(appearance.preset, mode), root = document.documentElement;
    root.dataset.theme = mode;
    root.dataset.palette = appearance.preset;
    root.dataset.finish = finish;
    applied.forEach(key => root.style.removeProperty(key));
    applied.clear();
    const set = (key, value) => { root.style.setProperty(key, value); applied.add(key); };
    // Catalogue colours belong to artwork decoration. Even a legacy adaptiveAccent preference
    // must never replace the theme's controls, selection colours, text or ownership markers.
    if (appearance.preset !== 'studio') {
      const derived = roles(p, mode);
      for (const [key, value] of Object.entries(derived)) set('--md-sys-color-' + key, value);
      const fills = actionFills(derived.primary, derived['on-primary']);
      set('--action-hover', fills.hover);
      set('--action-pressed', fills.pressed);
      const backgrounds = [derived.surface, derived['surface-container-low'],
        derived['surface-container'], derived['surface-container-high']];
      const fit = (color, target) => AtelierColourFit.fit(color, backgrounds, target);
      const values = fixed[mode];
      for (const role of Object.keys(values.status)) {
        set('--status-' + role, fit(values.status[role], 3));
        set('--status-' + role + '-text', fit(values.sentence[role], 4.5));
      }
      set('--studio-success', fit(values.sentence.complete, 4.5));
      set('--studio-warning', fit(values.sentence.warning, 4.5));
      set('--studio-info', readable(p.accent, backgrounds));
      for (const [role, color] of Object.entries(values.icon)) set('--studio-icon-' + role, fit(color, 4.5));
      const blackSignature = contrast('#000000', derived['surface-container-low']) >= contrast('#ffffff', derived['surface-container-low']);
      set('--library-signature-filter', blackSignature ? 'brightness(0)' : 'brightness(0) invert(1)');
    }
    const surface=getComputedStyle(root).getPropertyValue('--bg2').trim()||p.surface;
    const raised=getComputedStyle(root).getPropertyValue('--bg3').trim()||p.surface;
    const K=window.AtelierInks;
    root.dataset.glyphSurface=K?K.surfaceKind(surface):(luminance(p.surface)<.179?'dark':'light');
    if(K) {
      const defaults=K.defaults(surface);
      set('--charge',K.fit(defaults.charge,surface));
      // Card thumbs paint --bg3, not the card's --bg2; .card-thumb reads this charge (charge.css).
      const lifted=K.defaults(raised);
      set('--charge-raised',K.fit(lifted.charge,raised));
    }
    window.dispatchEvent(new Event('atelier:inks'));
    document.querySelectorAll('[data-theme-picker]').forEach(picker => { picker.value = preference; });
    const finishPicker = document.getElementById('settings-workspace-finish');
    if (finishPicker) finishPicker.value = finish;
    renderSaved();
    document.querySelectorAll('[data-theme-preset]').forEach(button => {
      const preset = button.dataset.themePreset;
      button.setAttribute('aria-pressed', String(preset === appearance.preset));
      if (palettes[preset]) {
        let strip = button.querySelector('.theme-preview-art');
        if (!strip) {
          strip = document.createElement('span');
          strip.className = 'theme-preview-art';
          strip.setAttribute('aria-hidden', 'true');
          button.prepend(strip);
        }
        strip.style.backgroundImage = `url('/static/brand/themes/${preset}-${mode}.webp')`;
      }
      const swatches = button.querySelector('.theme-swatches');
      if (!swatches) return;
      const preview = palette(preset, mode);
      swatches.replaceChildren(...colors.map(key => {
        const dot = document.createElement('i'); dot.style.backgroundColor = preview[key]; return dot;
      }));
    });
    document.querySelectorAll('[data-theme-color]').forEach(input => {
      input.value = p[input.dataset.themeColor];
      input.nextElementSibling.value = input.value;
    });
    const warning = document.getElementById('theme-contrast');
    if (warning) {
      warning.hidden = readableOn(p.foreground, layers(p.background, p.surface));
      warning.textContent = warning.hidden ? '' : 'Text and surface shades have been adjusted for readable contrast. Your chosen colours are kept in the palette.';
    }
    const remove = document.getElementById('theme-palette-delete');
    if (remove) remove.hidden = !appearance.saved.some(p => p.id === appearance.preset);
    syncNative();
  }
  function save() {
    write(paletteKey, JSON.stringify({version: 2, ...appearance}));
    apply();
  }
  function customize() {
    if (appearance.preset === 'custom') return;
    for (const mode of modes) {
      if (mode === resolvedMode() || !appearance.custom[mode]) appearance.custom[mode] = palette(appearance.preset, mode);
    }
    appearance.preset = 'custom';
  }
  function choosePreset(button) {
    if (button.dataset.themePreset === 'custom') {
      if (modes.some(mode => appearance.custom[mode])) appearance.preset = 'custom';
      else customize();
    } else appearance.preset = button.dataset.themePreset;
    save();
    if (appearance.preset === 'custom') document.querySelector('[data-theme-color="background"]').focus();
  }
  function renderSaved() {
    const group = document.querySelector('.theme-palettes');
    if (!group) return;
    const existing = [...group.querySelectorAll('[data-saved-palette]')];
    for (const button of existing) {
      if (!appearance.saved.some(p => p.id === button.dataset.themePreset)) button.remove();
    }
    for (const saved of appearance.saved) {
      if ([...group.children].some(button => button.dataset.themePreset === saved.id)) continue;
      const button = document.createElement('button'); button.type = 'button'; button.className = 'theme-preset';
      button.dataset.themePreset = saved.id; button.dataset.savedPalette = 'true';
      const swatches = document.createElement('span'); swatches.className = 'theme-swatches'; swatches.setAttribute('aria-hidden', 'true');
      const label = document.createElement('span'); label.textContent = saved.name;
      button.append(swatches, label); button.addEventListener('click', () => choosePreset(button));
      group.insertBefore(button, group.querySelector('[data-theme-preset="custom"]'));
    }
  }
  apply();
  system.addEventListener('change', () => { if (preference === 'system') apply(); });
  window.addEventListener('storage', event => {
    if (event.key === themeKey) preference = validTheme(event.newValue) ? event.newValue : 'system';
    else if (event.key === paletteKey) appearance = parseAppearance(event.newValue);
    else if (event.key === finishKey) finish = readFinish(event.newValue);
    else if (event.key === null) { preference = 'system'; appearance = defaults(); finish = readFinish(null); }
    else return;
    apply();
  });
  document.addEventListener('DOMContentLoaded', () => {
    apply();
    document.querySelectorAll('[data-theme-picker]').forEach(picker => {
      picker.addEventListener('change', () => {
        if (!validTheme(picker.value)) return;
        preference = picker.value; write(themeKey, preference); apply();
      });
    });
    document.querySelectorAll('[data-theme-preset]:not([data-saved-palette])').forEach(button => {
      button.addEventListener('click', () => {
        choosePreset(button);
      });
    });
    const finishPicker = document.getElementById('settings-workspace-finish');
    finishPicker?.addEventListener('change', () => {
      finish = readFinish(finishPicker.value);
      write(finishKey, finish);
      apply();
    });
    const name = document.getElementById('theme-palette-name'), store = document.getElementById('theme-palette-save');
    name.addEventListener('input', () => { store.disabled = !name.value.trim() || appearance.saved.length >= 24; });
    store.addEventListener('click', () => {
      if (!name.value.trim() || appearance.saved.length >= 24) return;
      const id = 'palette-' + crypto.randomUUID();
      appearance.saved.push({id, name: name.value.trim().slice(0, 40),
        colors: Object.fromEntries(modes.map(mode => [mode, palette(appearance.preset, mode)]))});
      appearance.preset = id; name.value = ''; store.disabled = true; save();
      document.querySelector('[data-theme-preset="' + id + '"]').focus();
    });
    document.getElementById('theme-palette-delete').addEventListener('click', () => {
      appearance.saved = appearance.saved.filter(p => p.id !== appearance.preset);
      appearance.preset = defaultPalette; save();
      document.querySelector(`[data-theme-preset="${defaultPalette}"]`).focus();
    });
    document.querySelectorAll('[data-theme-color]').forEach(input => {
      const update = () => {
        if (!/^#[0-9a-f]{6}$/i.test(input.value)) return;
        const value = input.value;
        customize();
        appearance.custom[resolvedMode()] ||= palette('studio', resolvedMode());
        appearance.custom[resolvedMode()][input.dataset.themeColor] = value;
        save();
      };
      input.addEventListener('input', update);
      input.addEventListener('change', update);
    });
  });
})();
