// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Motion sounds are local and opt-in. The motion controllers own the timing.
(() => {
  'use strict';

  // foley.wav regions in milliseconds: start, length, repeat cooldown.
  // Each entry includes its full mix, including the 24 ms second impact on success.
  const cues = {
    tab:         [   0,  85,  60],
    on:          [ 100,  97,  60],
    off:         [ 210, 124,  60],
    pop:         [ 350, 146,  80],
    texture:     [ 510,  90,  90],
    mesh:        [ 610, 192, 140],
    material:    [ 820, 116,  80],
    whoosh:      [ 960, 184, 120],
    catch:       [1160, 185,  90],
    seat:        [1360, 136,  90],
    complete100: [1520, 171, 220],
    click:       [1710, 525, 200],
  };
  let enabled = false;
  try { enabled = localStorage.getItem('atelier.foley') === '1'; } catch (_) {}
  const allowed = () => enabled && window.AtelierMotion?.isExpressive?.();
  const active = new Set();
  const lastAt = new Map();
  let context = null, output = null, bank = null, loading = false;

  async function prepare() {
    if (!allowed()) return;
    try {
      if (!context) {
        const Audio = window.AudioContext || window.webkitAudioContext;
        if (!Audio) return;
        context = new Audio();
        output = context.createGain();
        output.gain.value = 0.32;
        output.connect(context.destination);
      }
      const ctx = context;
      if (ctx.state === 'suspended') ctx.resume().catch(() => {});
      if (bank || loading) return;
      loading = true;
      try {
        const response = await fetch('/static/motion/foley.wav');
        if (!response.ok) return;
        const buffer = await ctx.decodeAudioData(await response.arrayBuffer());
        if (context === ctx) bank = buffer;
      } finally {
        if (context === ctx) loading = false;
      }
    } catch (_) {
      // Audio is optional. A later gesture can retry a failed load.
    }
  }

  function play(name, group = name) {
    // Never queue an old impact while waiting for an audio device or samples.
    if (!allowed() || !bank || !context) return false;
    try {
      if (context.state === 'suspended') context.resume().catch(() => {});
      if (context.state !== 'running') return false;
      const [start, length, cooldown] = cues[name];
      const now = context.currentTime;
      if (lastAt.has(group) && now - lastAt.get(group) < cooldown / 1000) return false;
      const source = context.createBufferSource();
      source.buffer = bank;
      source.connect(output);
      source.onended = () => {
        active.delete(source);
        source.disconnect();
      };
      source.start(now, start / 1000, length / 1000);
      active.add(source);
      lastAt.set(group, now);
      return true;
    } catch (_) { return false; }
  }

  function stop() {
    for (const source of active) {
      try { source.stop(); } catch (_) {}
      source.disconnect();
    }
    active.clear();
    lastAt.clear();
    if (context?.state === 'running') context.suspend().catch(() => {});
  }

  function sync() {
    const control = document.getElementById('settings-foley');
    if (control) control.checked = enabled;
    if (!enabled) stop();
  }
  document.addEventListener('DOMContentLoaded', () => {
    sync();
    document.getElementById('settings-foley')?.addEventListener('change', event => {
      enabled = event.target.checked;
      try { localStorage.setItem('atelier.foley', enabled ? '1' : '0'); } catch (_) {}
      if (!enabled) stop();
      else if (event.isTrusted) prepare();
    });
  });
  window.addEventListener('storage', event => {
    if (event.key !== 'atelier.foley') return;
    enabled = event.newValue === '1';
    sync();
  });
  document.addEventListener('pointerdown', prepare, { capture: true, passive: true });
  document.addEventListener('keydown', prepare, { capture: true, passive: true });

  function checkPolicy() { if (!allowed()) stop(); }
  document.addEventListener('visibilitychange', checkPolicy);
  window.addEventListener('atelier:preferences', checkPolicy);
  new MutationObserver(checkPolicy).observe(document.documentElement, {
    attributes: true, attributeFilter: ['data-palette', 'data-motion-mode'],
  });
  window.addEventListener('pagehide', () => {
    stop();
    context?.close().catch(() => {});
    context = output = bank = null;
    loading = false;
  });

  window.AtelierFoley = Object.freeze({
    click: () => play('click'),
    seat: () => play('seat'),
    texture: () => play('texture'),
    mesh: () => play('mesh'),
    material: () => play('material'),
    whoosh: () => play('whoosh'),
    catch: () => play('catch'),
    pop: () => play('pop'),
    toggle: (on = true) => play(on ? 'on' : 'off', 'toggle'),
    tab: () => play('tab'),
    complete100: () => play('complete100'),
    enabled: () => enabled,
  });
})();
