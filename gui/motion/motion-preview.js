/*
 * Settings: Preview motion. Real glyphs at three sizes, on the production engine. Nothing runs until
 * the panel is first on screen, and glyphs stop by themselves while Settings is closed.
 */
(() => {
  'use strict';
  const SIZES = [16, 48, 128];
  const LOGO_SIZE = 32;
  const BUTTONS = {
    states: [['busy', 'Working'], ['info', 'At rest'], ['success', 'Complete'], ['warning', 'Warning'], ['error', 'Error']],
    loaders: [['mesh', 'Mesh'], ['texture', 'Texture'], ['material', 'Material']],
  };
  function build(root) {
    const stage = root.querySelector('.motion-preview-stage'), glyphs = [];
    for (const size of SIZES) {
      const figure = document.createElement('figure'), host = document.createElement('span'), caption = document.createElement('figcaption');
      caption.textContent = `${size} px`;
      figure.append(host, caption);
      stage.append(figure);
      glyphs.push(window.AtelierMotion.glyph.mount(host, {state: 'info', size}));
    }
    root.dataset.ready = 'true';
    return glyphs;
  }
  // The logo's entrance on its own small stage, because it isn't one of the glyph's states.
  function playLogo(root) {
    const stage = root.querySelector('.motion-preview-logo');
    stage.replaceChildren();
    const host = document.createElement('span');
    stage.append(host);
    if (!window.AtelierMotion.glyph.entrance(host, {size: LOGO_SIZE, preview: true})) {
      host.style.cssText = '';
      window.AtelierMotion.glyph.mount(host, {state: 'info', size: LOGO_SIZE});
    }
  }
  function inspect(view) {
    const renderer = window.AtelierNorthStar;
    const canvas = view.querySelector('canvas');
    const context = canvas.getContext('2d');
    if (!renderer || !context) { view.hidden = true; return; }
    const play = view.querySelector('[data-play]'), contact = view.querySelector('[data-contact]');
    const speed = view.querySelector('select'), slider = view.querySelector('input');
    const clock = view.querySelector('.assembly-time'), note = view.querySelector('.setup-note');
    const end = renderer.duration;
    slider.max = end;
    let time = end, frame = 0, last = 0, nextReadout = 0;
    const allowed = () => renderer.mode() === 'full' && !document.hidden;
    function sizeCanvas() {
      const dpr = Math.min(2, Math.max(1.5, window.devicePixelRatio || 1));
      const targetW = Math.round(660 * dpr), targetH = Math.round(378 * dpr);
      if (canvas.width !== targetW || canvas.height !== targetH) {
        canvas.width = targetW;
        canvas.height = targetH;
      }
    }
    function paint() {
      sizeCanvas();
      renderer.drawPreview(context, time, contact.getAttribute('aria-pressed') === 'true');
      if (frame && time < nextReadout) return;
      nextReadout = time + 80;
      slider.value = Math.round(time);
      clock.textContent = slider.value + ' ms';
    }
    function pause(at = time) {
      cancelAnimationFrame(frame);
      frame = 0;
      time = at;
      play.textContent = time === end ? 'Replay' : 'Resume';
      if (view.open) paint();
    }
    function tick(now) {
      if (!allowed() || !view.open) return pause(end);
      time += Math.max(0, now - last) * Number(speed.value);
      last = now;
      if (time >= end) return pause(end);
      paint();
      frame = requestAnimationFrame(tick);
    }
    function sync() {
      const full = allowed();
      for (const control of view.querySelectorAll('button, select, input')) control.disabled = !full;
      note.textContent = full ? 'Drag to inspect a frame. Escape returns to the finished mark.'
        : 'The finished mark is shown. Playback needs Full motion without reduced motion or high contrast.';
      if (!full || !view.open) pause(end);
      else if (!frame) paint();
    }
    play.addEventListener('click', () => {
      if (frame) return pause();
      if (!allowed()) return;
      if (time === end) time = 0;
      last = performance.now();
      nextReadout = time;
      play.textContent = 'Pause';
      frame = requestAnimationFrame(tick);
    });
    contact.addEventListener('click', () => {
      contact.setAttribute('aria-pressed', String(contact.getAttribute('aria-pressed') !== 'true'));
      if (!frame) paint();
    });
    slider.addEventListener('input', () => pause(slider.valueAsNumber));
    for (const button of view.querySelectorAll('[data-time]')) {
      button.addEventListener('click', () => pause(Number(button.dataset.time)));
    }
    view.addEventListener('keydown', event => {
      if (event.key !== 'Escape' || (!frame && time === end) || event.defaultPrevented) return;
      if (CSS.supports('selector(select:open)') && speed.matches(':open')) return;
      event.preventDefault();
      event.stopPropagation();
      pause(end);
    });
    view.addEventListener('toggle', () => {
      sync();
      if (view.open) view.scrollIntoView({block:'nearest', behavior:'instant'});
    });
    const lifecycle = new AbortController();
    const {signal} = lifecycle;
    const media = window.AtelierMotionPolicy?.query?.() || matchMedia('(prefers-reduced-motion: reduce), (forced-colors: active)');
    document.addEventListener('visibilitychange', sync, {signal});
    window.addEventListener('atelier:preferences', sync, {signal});
    window.addEventListener('atelier:inks', sync, {signal});
    media.addEventListener('change', sync, {signal});
    const observer = new IntersectionObserver(entries => {
      if (!entries.at(-1).isIntersecting && (frame || time !== end)) pause(end);
    });
    observer.observe(canvas);
    window.addEventListener('pagehide', () => {
      cancelAnimationFrame(frame);
      frame = 0;
      lifecycle.abort();
      observer.disconnect();
    }, {once: true});
  }

  function start(root) {
    inspect(root.querySelector('#assembly-preview'));
    let glyphs = null;
    const buttons = [];
    let showing = null;
    const show = (button, state, asset) => {
      glyphs ||= build(root);
      for (const other of buttons) other.setAttribute('aria-pressed', String(other === button));
      for (const glyph of glyphs) {
        if (showing === button) glyph.replay();
        else glyph.set(state, {asset});
      }
      showing = button;
    };
    for (const [group, list] of Object.entries(BUTTONS)) {
      const holder = root.querySelector(`[data-preview-group="${group}"]`);
      for (const [value, label] of list) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'btn';
        button.textContent = label;
        button.setAttribute('aria-pressed', 'false');
        button.dataset.preview = value;
        button.addEventListener('click', () => (group === 'loaders' ? show(button, 'busy', value) : show(button, value, undefined)));
        holder.append(button);
        buttons.push(button);
      }
    }
    root.querySelector('[data-preview-logo]').addEventListener('click', () => playLogo(root));
    const bootBtn = root.querySelector('[data-preview-boot]');
    if (bootBtn) {
      const syncBoot = () => {
        bootBtn.disabled = window.AtelierNorthStar?.mode?.() !== 'full' || document.hidden;
      };
      bootBtn.addEventListener('click', () => {
        window.AtelierNorthStar?.playBoot?.({preview: true});
      });
      const media = window.AtelierMotionPolicy?.query?.() || matchMedia('(prefers-reduced-motion: reduce), (forced-colors: active)');
      const bootObs = new MutationObserver(syncBoot);
      bootObs.observe(document.documentElement, {attributes: true, attributeFilter: ['data-palette', 'data-motion-mode']});
      const lifecycle = new AbortController();
      const {signal} = lifecycle;
      window.addEventListener('atelier:preferences', syncBoot, {signal});
      document.addEventListener('visibilitychange', syncBoot, {signal});
      media.addEventListener('change', syncBoot, {signal});
      window.addEventListener('pagehide', () => {
        lifecycle.abort();
        bootObs.disconnect();
      }, {once: true});
      syncBoot();
    }
    const firstSeen = new IntersectionObserver(entries => {
      if (!entries.some(entry => entry.isIntersecting)) return;
      firstSeen.disconnect();
      glyphs ||= build(root);
    });
    firstSeen.observe(root);
  }
  const root = document.getElementById('motion-preview');
  if (root) start(root);
})();
