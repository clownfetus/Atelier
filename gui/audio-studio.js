// Audio & Voice Line Studio — zero-CLI Wwise .bnk / .wem browser, waveform editor & subtitle linker.
(() => {
  'use strict';

  const DEFAULT_DSP = Object.freeze({
    match_lufs: true,
    gain_db: 0,
    trim_start: 0,
    trim_end: 0,
    fade_in_ms: 0,
    fade_out_ms: 15,
  });

  // ── Pure testable audio & filter helpers ───────────────────────────────────
  function encodePcm16Wav(channels, sampleRate) {
    const chList = Array.isArray(channels) && channels.length ? channels : [new Float32Array(0)];
    const numCh = chList.length;
    const rate = Math.max(8000, Math.round(Number(sampleRate) || 48000));
    const numFrames = chList[0].length;
    const dataBytes = numFrames * numCh * 2;
    const buf = new ArrayBuffer(44 + dataBytes);
    const view = new DataView(buf);
    const writeStr = (off, s) => { for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i)); };
    writeStr(0, 'RIFF');
    view.setUint32(4, 36 + dataBytes, true);
    writeStr(8, 'WAVE');
    writeStr(12, 'fmt ');
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true); // PCM
    view.setUint16(22, numCh, true);
    view.setUint32(24, rate, true);
    view.setUint32(28, rate * numCh * 2, true);
    view.setUint16(32, numCh * 2, true);
    view.setUint16(34, 16, true);
    writeStr(36, 'data');
    view.setUint32(40, dataBytes, true);

    let offset = 44;
    for (let i = 0; i < numFrames; i++) {
      for (let c = 0; c < numCh; c++) {
        let s = chList[c][i] || 0;
        if (s > 1) s = 1;
        else if (s < -1) s = -1;
        view.setInt16(offset, s < 0 ? Math.round(s * 32768) : Math.round(s * 32767), true);
        offset += 2;
      }
    }
    return new Uint8Array(buf);
  }

  function peaksFromChannels(channels, sampleRate, bars = 120) {
    const chList = Array.isArray(channels) && channels.length ? channels : [new Float32Array(0)];
    const numCh = chList.length;
    const frames = chList[0].length;
    const rate = Math.max(1, Number(sampleRate) || 48000);
    const duration = frames / rate;
    if (!frames) return { peaks: [], duration: 0, peak_db: -120, lufs: null };
    const n = Math.max(8, Math.min(bars, frames));
    const peaks = new Array(n);
    let globalPeak = 0;
    for (let i = 0; i < n; i++) {
      const start = Math.floor((i * frames) / n);
      const end = Math.max(start + 1, Math.floor(((i + 1) * frames) / n));
      let mx = 0;
      for (let j = start; j < end; j++) {
        let sum = 0;
        for (let c = 0; c < numCh; c++) sum += Math.abs(chList[c][j] || 0);
        const avg = sum / numCh;
        if (avg > mx) mx = avg;
      }
      if (mx > globalPeak) globalPeak = mx;
      peaks[i] = Math.round(Math.min(1, mx) * 10000) / 10000;
    }
    const peakDb = globalPeak > 1e-6 ? Math.round(20 * Math.log10(globalPeak) * 100) / 100 : -120;
    return { peaks, duration: Math.round(duration * 1000) / 1000, peak_db: peakDb, lufs: null };
  }

  function uint8ToBase64(bytes) {
    let bin = '';
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) {
      bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
    }
    return typeof btoa === 'function' ? btoa(bin) : Buffer.from(bytes).toString('base64');
  }

  function formatTime(sec) {
    const s = Math.max(0, Number(sec) || 0);
    const mins = Math.floor(s / 60);
    const rem = s - mins * 60;
    const whole = Math.floor(rem);
    const hundredths = Math.floor((rem - whole) * 100);
    return `${mins}:${String(whole).padStart(2, '0')}.${String(hundredths).padStart(2, '0')}`;
  }

  function searchTerms(query) {
    return String(query || '').trim().toLowerCase().split(/\s+/).filter(Boolean);
  }

  function termsOutsideBank(bank, terms) {
    if (!terms.length) return terms;
    const text = [bank.stem, bank.group_label, bank.bank_type, bank.hero_id, bank.skin_id, bank.locale,
      bank.source_folder || bank.bank_rel]
      .join(' ').toLowerCase();
    return terms.filter(term => !text.includes(term));
  }

  function clipMatches(clip, terms) {
    const text = [clip.media_id, clip.subtitle, clip.label, clip.group_label, clip.bank_stem, clip.locale,
      clip.voice_category, clip.event, clip.codec, ...(clip.event_names || [])]
      .join(' ').toLowerCase();
    return terms.every(term => text.includes(term));
  }

  function labelContext(clip) {
    return [clip.label_source === 'sheet' ? 'Community spreadsheet label' : '', ...(clip.event_names || [])]
      .filter(Boolean).join('\n');
  }

  function displayClipHeading(heading, clip) {
    heading.textContent = clip.label || (clip.subtitle ? clip.subtitle.slice(0, 48) : `Clip #${clip.media_id}`);
    heading.title = labelContext(clip);
  }

  function filterClips(clips, rawQuery, bank) {
    const query = searchTerms(rawQuery);
    const terms = bank ? termsOutsideBank(bank, query) : query;
    if (!terms.length) return clips || [];
    return (clips || []).filter(clip => clipMatches(clip, terms));
  }

  function bankKey(bank) {
    return bank?.bank_id || bank?.bank_rel || '';
  }

  function filterBanks(banks, rawQuery, category, clipsByBank = {}) {
    const terms = searchTerms(rawQuery);
    return (banks || []).filter(bank => {
      if (category && category !== 'all' && category !== 'edited' && bank.category !== category) return false;
      const remaining = termsOutsideBank(bank, terms);
      return !remaining.length || clipsByBank[bankKey(bank)]?.some(clip => clipMatches(clip, remaining));
    });
  }

  // Export pure helpers immediately in Node test environments.
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {
      DEFAULT_DSP,
      encodePcm16Wav,
      peaksFromChannels,
      uint8ToBase64,
      formatTime,
      filterClips,
      filterBanks,
    };
  }
  if (typeof window === 'undefined' || typeof document === 'undefined') return;

  // ── Browser Studio UI ──────────────────────────────────────────────────────
  const fetchApi = (path, opts, project) => (
    window.atelierFetch ? window.atelierFetch(path, opts, project) : fetch(path, opts)
  );
  const notify = (msg, kind = 'info', ms = 3200) => window.toast?.(msg, kind, ms);
  const BANK_PAGE_SIZE = 120;
  const SHEET_PAGE_SIZE = 100;

  const PLAY_SVG = '<svg width="13" height="13" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M4 2.5v11l9.5-5.5L4 2.5z"/></svg>';
  const PAUSE_SVG = '<svg width="13" height="13" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><rect x="3.5" y="2.5" width="3.5" height="11" rx="0.8"/><rect x="9" y="2.5" width="3.5" height="11" rx="0.8"/></svg>';

  let dlg = null;
  let audioEl = null;
  let rafId = 0;
  let catalogTask = null;
  let catalogueId;
  let initialSheetLoad;
  let sheetClipTask = null;
  let clipRevision = 0;
  let dropRevision = 0;
  let subtitleSearchRevision = 0;

  const state = {
    project: null,
    catalog: null,
    catalogError: '',
    loadingCatalog: false,
    category: 'all',
    language: 'english',
    query: '',
    visibleBanks: BANK_PAGE_SIZE,
    visibleSheetClips: SHEET_PAGE_SIZE,
    sheetResults: null,
    sheetError: '',
    openBanks: new Set(),
    clipsByBank: {},
    loadingBanks: new Map(),
    selectedGameRel: '',
    clip: null,
    loadingClip: false,
    version: 'original', // 'original' | 'edited'
    loop: false,
    auditionTime: 0,
    pendingWavBytes: null,
    pendingWavUrl: '',
    pendingFileName: '',
    pendingWave: null,
    dsp: { ...DEFAULT_DSP },
    subEditorOpen: false,
    subSearchOpen: false,
    subSearchQuery: '',
    subSearchHits: [],
    subSearchLoading: false,
    saving: false,
    statusText: '',
  };

  function clipContext() {
    const clip = state.clip;
    const project = state.project;
    const revision = clipRevision;
    const sameProject = () => project === window.atelierProject?.();
    const current = () => sameProject() && revision === clipRevision && state.clip?.game_rel === clip?.game_rel;
    return { clip, project, sameProject, current };
  }

  function syncProject() {
    const project = window.atelierProject?.();
    if (state.project === project) return project;
    state.project = project;
    ++clipRevision;
    state.catalog = null;
    state.catalogError = '';
    state.loadingCatalog = false;
    state.openBanks.clear();
    state.loadingBanks.clear();
    state.clipsByBank = {};
    state.visibleBanks = BANK_PAGE_SIZE;
    state.selectedGameRel = '';
    state.clip = null;
    state.loadingClip = false;
    state.version = 'original';
    state.dsp = { ...DEFAULT_DSP };
    state.subEditorOpen = false;
    state.subSearchOpen = false;
    state.subSearchQuery = '';
    state.subSearchHits = [];
    state.subSearchLoading = false;
    stopPlayback();
    clearReplacement();
    setStatus('');
    return project;
  }

  function revokePendingUrl() {
    if (state.pendingWavUrl) {
      URL.revokeObjectURL(state.pendingWavUrl);
      state.pendingWavUrl = '';
    }
  }

  function clearReplacement() {
    ++dropRevision;
    revokePendingUrl();
    state.pendingWavBytes = null;
    state.pendingFileName = '';
    state.pendingWave = null;
  }

  let audioVersion = 0;
  let pendingSeek = null;

  function stopPlayback({ keepPosition = false } = {}) {
    state.auditionTime = keepPosition ? auditionPosition() : 0;
    pendingSeek = null;
    ++audioVersion;
    if (rafId) {
      cancelAnimationFrame(rafId);
      rafId = 0;
    }
    if (audioEl) {
      audioEl.pause();
      audioEl.currentTime = 0;
      audioEl.dataset.srcKey = '';
    }
    updateTransportReadout();
  }

  function ensureAudioEl() {
    if (audioEl) return audioEl;
    audioEl = new Audio();
    audioEl.preload = 'auto';
    audioEl.addEventListener('play', () => {
      updateTransportReadout();
      startPlayheadLoop();
    });
    audioEl.addEventListener('pause', () => {
      if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
      updateTransportReadout();
      drawWaveform();
    });
    audioEl.addEventListener('ended', () => {
      if (audioEl.dataset.srcKey === auditionKey()) state.auditionTime = audioEl.currentTime || 0;
      if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
      updateTransportReadout();
      drawWaveform();
    });
    audioEl.addEventListener('timeupdate', () => {
      if (!audioEl.paused && audioEl.dataset.srcKey === auditionKey()) state.auditionTime = auditionPosition();
      updateTransportReadout();
    });
    audioEl.addEventListener('loadedmetadata', () => {
      applyAuditionSeek();
      updateTransportReadout();
      drawWaveform();
    });
    audioEl.addEventListener('error', () => {
      if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
      updateTransportReadout();
    });
    return audioEl;
  }

  function startPlayheadLoop() {
    if (rafId) cancelAnimationFrame(rafId);
    const tick = () => {
      drawWaveform();
      updateTransportReadout();
      if (audioEl && !audioEl.paused && !audioEl.ended) {
        rafId = requestAnimationFrame(tick);
      } else {
        rafId = 0;
      }
    };
    rafId = requestAnimationFrame(tick);
  }

  function activeWave() {
    if (state.version === 'edited') {
      if (state.pendingWave) return state.pendingWave;
      if (state.clip?.edited_wave) return state.clip.edited_wave;
    }
    return state.clip?.original_wave || null;
  }

  function activeAudioUrl() {
    if (!state.clip || state.project !== window.atelierProject?.()) return '';
    if (state.version === 'edited') {
      if (state.pendingWavUrl) return state.pendingWavUrl;
      if (state.clip.edited) {
        const proj = encodeURIComponent(window.atelierProject?.() || '');
        return `/api/audio/wav?game_rel=${encodeURIComponent(state.clip.game_rel)}&version=edited&_project=${proj}&t=${Date.now()}`;
      }
      return '';
    }
    if (!state.clip.original_wave) return '';
    const proj = encodeURIComponent(window.atelierProject?.() || '');
    return `/api/audio/wav?game_rel=${encodeURIComponent(state.clip.game_rel)}&version=original&_project=${proj}`;
  }

  const auditionKey = () => state.clip && `${state.clip.game_rel}:${state.version}:${audioVersion}:${state.pendingWavUrl || state.clip.edited}`;
  function auditionDuration() {
    return audioEl?.dataset.srcKey && audioEl.dataset.srcKey === auditionKey() && Number.isFinite(audioEl.duration) && audioEl.duration > 0
      ? audioEl.duration : activeWave()?.duration || state.clip?.wem?.duration || 0;
  }

  function auditionPosition() {
    const key = auditionKey();
    const cursor = pendingSeek?.key === key ? pendingSeek.at
      : audioEl?.dataset.srcKey && audioEl.dataset.srcKey === key && audioEl.readyState >= 1 && !audioEl.paused
        ? audioEl.currentTime : state.auditionTime;
    const duration = auditionDuration();
    return duration > 0 ? Math.min(duration, cursor || 0) : (cursor || 0);
  }

  function applyAuditionSeek() {
    if (!pendingSeek || pendingSeek.key !== auditionKey() || audioEl.dataset.srcKey !== pendingSeek.key ||
        audioEl.readyState < 1) return;
    const offset = auditionPosition();
    pendingSeek = null;
    audioEl.currentTime = offset;
  }

  function prepareAudition(el, url) {
    const key = auditionKey();
    if (el.dataset.srcKey === key) return;
    pendingSeek = {key, at: auditionPosition()};
    el.dataset.srcKey = key;
    el.src = url;
  }

  async function togglePlay() {
    const el = ensureAudioEl();
    if (!el.paused) {
      state.auditionTime = auditionPosition();
      el.pause();
      return;
    }
    const url = activeAudioUrl();
    if (!url) {
      setStatus('No preview audio available for this version yet.');
      return;
    }
    prepareAudition(el, url);
    el.loop = state.loop;
    try { await el.play(); }
    catch (err) { setStatus(`Playback unavailable: ${err.message}`); }
  }

  function seekToFraction(frac) {
    const dur = auditionDuration();
    if (!dur) return;
    const url = activeAudioUrl();
    if (!url) return;
    const el = ensureAudioEl();
    const at = Math.max(0, Math.min(1, frac)) * dur;
    prepareAudition(el, url);
    state.auditionTime = at;
    pendingSeek = {key: auditionKey(), at};
    applyAuditionSeek();
    drawWaveform();
    updateTransportReadout();
  }

  function chooseAudition(version, focusId) {
    if (version === state.version) return;
    stopPlayback({keepPosition: true});
    state.version = version;
    renderStage();
    dlg.querySelector('#' + focusId)?.focus({preventScroll: true});
  }

  let _cachedWaveThemeKey = '';
  let _cachedWaveTheme = null;
  window.addEventListener('atelier:inks', () => {
    _cachedWaveTheme = null;
    if (dlg?.open) requestAnimationFrame(drawWaveform);
  });

  function getWaveTheme() {
    const key = document.documentElement.dataset.theme || 'dark';
    if (_cachedWaveTheme && _cachedWaveThemeKey === key) return _cachedWaveTheme;
    const css = getComputedStyle(dlg);
    _cachedWaveThemeKey = key;
    _cachedWaveTheme = {
      bg: css.getPropertyValue('--bg').trim() || '#141517',
      border: css.getPropertyValue('--border').trim() || '#2c2f36',
      acc: css.getPropertyValue('--acc').trim() || '#7c9cff',
      muted: css.getPropertyValue('--muted').trim() || '#8a8f98',
      text: css.getPropertyValue('--text').trim() || '#eceef2',
    };
    return _cachedWaveTheme;
  }

  function updateTransportReadout() {
    if (!dlg) return;
    const btn = dlg.querySelector('#as-play-btn');
    const timeEl = dlg.querySelector('#as-time');
    const playing = !!(audioEl && !audioEl.paused && !audioEl.ended);
    if (btn) {
      const wantState = playing ? 'playing' : 'paused';
      if (btn.dataset.playState !== wantState) {
        btn.dataset.playState = wantState;
        btn.innerHTML = playing ? `${PAUSE_SVG}<span>Pause</span>` : `${PLAY_SVG}<span>Play</span>`;
      }
      btn.disabled = !activeAudioUrl();
    }
    if (timeEl) {
      const dur = auditionDuration();
      const cur = auditionPosition();
      timeEl.textContent = `${formatTime(cur)} / ${formatTime(dur)}`;
    }
  }

  function drawWaveform() {
    if (!dlg) return;
    const canvas = dlg.querySelector('#as-wave-canvas');
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.round(rect.width * dpr);
    const h = Math.round(rect.height * dpr);
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    const ctx = canvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const { bg, border, acc, muted, text } = getWaveTheme();

    const cw = rect.width;
    const ch = rect.height;
    const mid = ch / 2;
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, cw, ch);

    // Subtle centre acoustic baseline
    ctx.strokeStyle = border;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(0, mid + 0.5);
    ctx.lineTo(cw, mid + 0.5);
    ctx.stroke();

    const wave = activeWave();
    const peaks = wave?.peaks || [];
    const dur = auditionDuration();
    const progress = dur > 0 ? auditionPosition() / dur : 0;

    if (!peaks.length) {
      ctx.fillStyle = muted;
      ctx.font = '12px system-ui, sans-serif';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(
        state.version === 'edited'
          ? 'Drop any WAV, MP3, OGG or FLAC file below to preview your replacement waveform'
          : 'Waveform preview unavailable for this compressed Wwise clip',
        cw / 2,
        mid,
      );
      return;
    }

    const padX = 10;
    const usableW = Math.max(10, cw - padX * 2);
    const maxAmp = (ch - 26) / 2;
    const step = usableW / peaks.length;
    const barW = Math.max(1.5, step * 0.64);

    for (let i = 0; i < peaks.length; i++) {
      const frac = i / peaks.length;
      const amp = Math.max(2, peaks[i] * maxAmp);
      const x = padX + i * step;
      ctx.fillStyle = frac <= progress ? acc : (state.version === 'edited' ? text : muted);
      ctx.globalAlpha = frac <= progress ? 0.96 : 0.62;
      ctx.fillRect(x, mid - amp, barW, amp * 2);
    }
    ctx.globalAlpha = 1;

    // Trim overlay shading when previewing edited version
    if (state.version === 'edited' && dur > 0) {
      const tStart = Math.max(0, Number(state.dsp.trim_start) || 0);
      const tEnd = Math.max(0, Number(state.dsp.trim_end) || 0);
      ctx.fillStyle = 'rgba(0, 0, 0, 0.42)';
      if (tStart > 0) {
        const xStart = padX + Math.min(1, tStart / dur) * usableW;
        ctx.fillRect(padX, 0, xStart - padX, ch);
      }
      if (tEnd > 0) {
        const endFrac = Math.max(0, 1 - tEnd / dur);
        const xEnd = padX + endFrac * usableW;
        ctx.fillRect(xEnd, 0, padX + usableW - xEnd, ch);
      }
      // Subtle fade ramps
      const fi = Math.max(0, Number(state.dsp.fade_in_ms) || 0) / 1000;
      const fo = Math.max(0, Number(state.dsp.fade_out_ms) || 0) / 1000;
      ctx.strokeStyle = acc;
      ctx.lineWidth = 1.5;
      if (fi > 0) {
        const x0 = padX + Math.min(1, tStart / dur) * usableW;
        const x1 = padX + Math.min(1, (tStart + fi) / dur) * usableW;
        ctx.beginPath();
        ctx.moveTo(x0, ch - 8);
        ctx.lineTo(x1, 10);
        ctx.stroke();
      }
      if (fo > 0) {
        const endT = Math.max(0, dur - tEnd);
        const x1 = padX + Math.min(1, endT / dur) * usableW;
        const x0 = padX + Math.max(0, (endT - fo) / dur) * usableW;
        ctx.beginPath();
        ctx.moveTo(x0, 10);
        ctx.lineTo(x1, ch - 8);
        ctx.stroke();
      }
    }

    // Playhead cursor
    if (dur > 0) {
      const px = padX + progress * usableW;
      ctx.strokeStyle = acc;
      ctx.lineWidth = 1.75;
      ctx.beginPath();
      ctx.moveTo(px, 6);
      ctx.lineTo(px, ch - 6);
      ctx.stroke();
      ctx.fillStyle = acc;
      ctx.beginPath();
      ctx.arc(px, 6, 3.5, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  function setStatus(text) {
    state.statusText = text || '';
    const el = dlg?.querySelector('#as-status');
    if (el) el.textContent = state.statusText;
  }

  // ── Seamless browser-native decoding (WAV / MP3 / OGG / FLAC / M4A) ────────
  async function decodeDroppedAudioFile(file) {
    let rawBuf = await file.arrayBuffer();
    if (/\.wem$/i.test(file.name)) {
      const response = await fetchApi('/api/audio/wem/decode', {
        method: 'POST', body: rawBuf, headers: { 'Content-Type': 'application/octet-stream' },
      });
      if (!response.ok) throw new Error((await response.json()).error || 'Could not decode the WEM.');
      rawBuf = await response.arrayBuffer();
    }
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (AudioCtx) {
      const ctx = new AudioCtx();
      try {
        const decoded = await ctx.decodeAudioData(rawBuf.slice(0));
        const channels = [];
        for (let c = 0; c < decoded.numberOfChannels; c++) {
          channels.push(decoded.getChannelData(c));
        }
        const wavBytes = encodePcm16Wav(channels, decoded.sampleRate);
        const wave = peaksFromChannels(channels, decoded.sampleRate);
        return { wavBytes, wave, sampleRate: decoded.sampleRate, channels: decoded.numberOfChannels };
      } finally {
        ctx.close?.().catch?.(() => {});
      }
    }
    // Fallback if WebAudio isn't available: accept plain WAV directly.
    const u8 = new Uint8Array(rawBuf);
    const sig = String.fromCharCode(u8[0], u8[1], u8[2], u8[3]);
    if (sig === 'RIFF') {
      return { wavBytes: u8, wave: null, sampleRate: 48000, channels: 2 };
    }
    throw new Error('Could not decode this audio format in this browser — try a .wav or .mp3 file.');
  }

  async function handleDroppedFile(file) {
    const context = clipContext();
    if (!context.clip || !context.current() || !file) return;
    const revision = ++dropRevision;
    const current = () => revision === dropRevision && context.current();
    setStatus(`Decoding ${file.name}…`);
    try {
      const decoded = await decodeDroppedAudioFile(file);
      if (!current()) return;
      stopPlayback();
      revokePendingUrl();
      state.pendingWavBytes = decoded.wavBytes;
      state.pendingFileName = file.name;
      state.pendingWave = decoded.wave;
      state.pendingWavUrl = URL.createObjectURL(new Blob([decoded.wavBytes], { type: 'audio/wav' }));
      state.version = 'edited';
      setStatus(`Ready: ${file.name} — audition above, then click Save edit to add to your Mod tray.`);
      renderStage();
    } catch (err) {
      if (!current()) return;
      setStatus(`Could not load ${file.name}: ${err.message}`);
      notify(`Could not decode ${file.name}: ${err.message}`, 'warning', 5000);
    }
  }

  // ── API Actions ────────────────────────────────────────────────────────────
  function loadCatalog({ refreshClips = false, project = window.atelierProject?.() } = {}) {
    if (catalogTask && catalogTask.project === project) return catalogTask.promise;
    const task = { project };
    catalogTask = task;
    task.promise = readCatalog(refreshClips, task).finally(() => {
      if (catalogTask === task) catalogTask = null;
    });
    return task.promise;
  }

  async function readCatalog(refreshClips, task) {
    const { project } = task;
    const current = () => catalogTask === task && project === window.atelierProject?.();
    state.catalogError = '';
    state.loadingCatalog = true;
    updateToolBadge();
    renderBrowser();
    try {
      const res = await fetchApi('/api/audio/catalog', {}, project);
      const data = await res.json();
      if (!current()) return;
      if (!res.ok || !data.ok) throw new Error(data.error || 'Could not scan audio banks.');
      const catalogueChanged = catalogueId !== data.catalogue_id;
      catalogueId = data.catalogue_id;
      if (catalogueChanged) invalidateSheetClips();
      state.catalog = data;
      const banks = data.banks || [];
      const bankRels = new Set(banks.map(bankKey));
      if (refreshClips || catalogueChanged) {
        state.clipsByBank = {};
        state.loadingBanks.clear();
      }
      for (const bankRel of state.openBanks) {
        if (!bankRels.has(bankRel)) state.openBanks.delete(bankRel);
      }
      if (state.openBanks.size === 0) {
        const firstBank = banks.find(matchesLanguage);
        if (firstBank) state.openBanks.add(bankKey(firstBank));
      }
      for (const bankRel of state.openBanks) {
        if (!state.clipsByBank[bankRel]) loadBankClips(bankRel, { project });
      }
    } catch (err) {
      if (current()) state.catalogError = err.message;
    } finally {
      if (current()) {
        state.loadingCatalog = false;
        updateToolBadge();
        renderBrowser();
        if (dlg?.open) void loadSheetClips();
      }
    }
  }

  async function loadBankClips(bankRel, { force = false, project = window.atelierProject?.(), reportError = () => true } = {}) {
    if (!bankRel) return;
    if (!force && (state.clipsByBank[bankRel] || state.loadingBanks.has(bankRel))) {
      renderBrowser();
      return;
    }
    const load = {};
    const current = () => state.loadingBanks.get(bankRel) === load && project === window.atelierProject?.();
    state.loadingBanks.set(bankRel, load);
    renderBrowser();
    try {
      const res = await fetchApi(`/api/audio/bank?bank_rel=${encodeURIComponent(bankRel)}`, {}, project);
      const data = await res.json();
      if (!current()) return;
      if (!res.ok || !data.ok) throw new Error(data.error || 'Could not read SoundBank.');
      state.clipsByBank[bankRel] = data.clips || [];
    } catch (err) {
      if (current() && reportError()) setStatus(err.message);
    } finally {
      if (current()) {
        state.loadingBanks.delete(bankRel);
        renderBrowser();
      }
    }
  }

  async function selectClip(gameRel) {
    if (!gameRel) return;
    const project = syncProject();
    const revision = ++clipRevision;
    const current = () => revision === clipRevision && project === window.atelierProject?.();
    stopPlayback();
    clearReplacement();
    state.selectedGameRel = gameRel;
    state.clip = null;
    state.loadingClip = true;
    state.subEditorOpen = false;
    state.subSearchOpen = false;
    state.subSearchHits = [];
    setCompactPane('editor', true);
    renderBrowser();
    renderStage();
    try {
      const res = await fetchApi(`/api/audio/clip?game_rel=${encodeURIComponent(gameRel)}`, {}, project);
      const data = await res.json();
      if (!current()) return;
      if (!res.ok || !data.ok) throw new Error(data.error || 'Could not inspect audio clip.');
      state.clip = data;
      state.selectedGameRel = data.game_rel || gameRel;
      state.dsp = { ...DEFAULT_DSP, ...(data.dsp || {}) };
      state.version = data.edited ? 'edited' : 'original';
      setStatus(
        data.edited
          ? 'Saved in your Mod tray — tweak mix or drop a new file anytime.'
          : 'Drop any WAV, MP3, OGG or FLAC file to replace this clip.',
      );
      renderBrowser();
      return data;
    } catch (err) {
      if (current()) setStatus(err.message);
    } finally {
      if (current()) {
        state.loadingClip = false;
        renderStage();
      }
    }
  }

  async function saveCurrentClip() {
    const context = clipContext();
    const { clip, project, current, sameProject } = context;
    if (!clip || !sameProject() || state.saving) return;
    if (!state.pendingWavBytes && !clip.edited) {
      setStatus('Drop or choose a replacement audio file first.');
      notify('Drop or choose a replacement audio file first.', 'info');
      return;
    }
    state.saving = true;
    const submittedDrop = dropRevision;
    const submittedDsp = { ...state.dsp };
    const submittedWav = state.pendingWavBytes;
    renderFooterButtons();
    setStatus('Processing volume matching and saving to Mod tray…');
    try {
      const payload = {
        game_rel: clip.game_rel,
        dsp: submittedDsp,
        label: clip.label_source === 'sheet' ? undefined : clip.label || '',
        subtitle: clip.subtitle_source === 'hero_voice' ? undefined : clip.subtitle || '',
      };
      if (submittedWav) {
        payload.wav_b64 = uint8ToBase64(submittedWav);
      }
      const res = await fetchApi('/api/audio/save', {
        method: 'POST',
        body: JSON.stringify(payload),
      }, project);
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error(data.error || 'Save failed.');
      if (current()) {
        const newerReplacement = submittedDrop !== dropRevision || submittedWav !== state.pendingWavBytes;
        const newerMix = Object.keys(submittedDsp).some(key => submittedDsp[key] !== state.dsp[key]);
        if (!newerReplacement) {
          stopPlayback();
          clearReplacement();
        }
        if (data.clip) {
          state.clip = data.clip;
          if (!newerMix) state.dsp = { ...DEFAULT_DSP, ...(data.clip.dsp || {}) };
          state.version = 'edited';
        }
        setStatus(newerReplacement || newerMix
          ? 'Submitted audio saved. Newer changes are still in the editor.'
          : 'Saved to Mod tray — exports automatically in your mod .pak.');
        renderStage();
      }
      if (sameProject()) notify('Audio edit saved to Mod tray', 'success');
      await refreshClipSources(context);
    } catch (err) {
      if (current()) setStatus(`Save error: ${err.message}`);
      if (sameProject()) notify(`Could not save audio edit: ${err.message}`, 'warning', 5000);
    } finally {
      state.saving = false;
      renderFooterButtons();
    }
  }

  async function resetCurrentClip() {
    const context = clipContext();
    const { clip, project, current, sameProject } = context;
    if (!clip || !sameProject() || state.saving) return;
    state.saving = true;
    renderFooterButtons();
    setStatus('Restoring original clip…');
    try {
      const res = await fetchApi('/api/audio/reset', {
        method: 'POST',
        body: JSON.stringify({ game_rel: clip.game_rel }),
      }, project);
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error(data.error || 'Reset failed.');
      await refreshClipSources(context);
      if (current()) await selectClip(clip.game_rel);
      if (sameProject()) notify('Audio clip restored to original', 'success');
    } catch (err) {
      if (current()) setStatus(err.message);
      else if (sameProject()) notify(err.message, 'warning');
    } finally {
      state.saving = false;
      renderFooterButtons();
    }
  }

  async function refreshClipSources({ clip, project, current, sameProject }) {
    if (!sameProject()) return;
    const bank = bankKey(clip);
    if (bank) await loadBankClips(bank, { force: true, project, reportError: current });
    if (!sameProject()) return;
    await loadCatalog({ project });
    if (sameProject()) window.loadSidebar?.();
  }

  async function saveSubtitleNote(subtitle, label) {
    const { clip, project, current, sameProject } = clipContext();
    if (!clip || !sameProject()) return;
    const gameSubtitle = clip.subtitle_source === 'hero_voice' ? clip.subtitle : '';
    const customSubtitle = subtitle === gameSubtitle ? '' : subtitle;
    try {
      const res = await fetchApi('/api/audio/subtitle', {
        method: 'POST',
        body: JSON.stringify({
          media_id: clip.media_id,
          game_rel: clip.game_rel,
          subtitle: customSubtitle || '',
          label: label || '',
          event: clip.event || '',
        }),
      }, project);
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error(data.error || 'Could not save subtitle.');
      if (!sameProject()) return;
      const sheetLabel = !label && clip.label_source === 'sheet';
      const note = {
        subtitle: customSubtitle || gameSubtitle,
        label: sheetLabel ? clip.label : label || '',
        subtitle_source: customSubtitle ? 'custom' : gameSubtitle ? 'hero_voice' : '',
        label_source: sheetLabel ? 'sheet' : '',
      };
      // Update cached bank clip label/subtitle immediately so left pane stays in sync.
      const bankClips = state.clipsByBank[bankKey(clip)];
      const hit = bankClips?.find(c => c.game_rel === clip.game_rel);
      if (hit) Object.assign(hit, note);
      renderBrowser();
      if (current()) {
        Object.assign(state.clip, note);
        state.subEditorOpen = false;
        renderStage();
      }
      notify('Subtitle saved for this clip', 'success');
    } catch (err) {
      if (sameProject()) notify(err.message, 'warning');
    }
  }

  async function searchHeroSubtitles(query, delay = 0) {
    const { clip, project, current } = clipContext();
    const revision = ++subtitleSearchRevision;
    const ownsSearch = () => revision === subtitleSearchRevision && state.subSearchOpen && current();
    if (!clip || !ownsSearch()) return;
    state.subSearchQuery = query;
    state.subSearchLoading = true;
    renderSubtitleSearchResults();
    if (delay) {
      await new Promise(resolve => setTimeout(resolve, delay));
      if (!ownsSearch()) return;
    }
    let hits = [];
    try {
      const hero = encodeURIComponent(clip.hero_id || '');
      const q = encodeURIComponent(query);
      const res = await fetchApi(`/api/audio/subtitles/search?hero_id=${hero}&q=${q}`, {}, project);
      const data = await res.json();
      if (res.ok && data.ok) hits = data.lines || [];
    } catch (_) { /* Search may be retried. */ }
    if (!ownsSearch()) return;
    state.subSearchHits = hits;
    state.subSearchLoading = false;
    renderSubtitleSearchResults();
  }

  async function handleSubtitleImport(file) {
    if (!file) return;
    try {
      const content = await file.text();
      const res = await fetchApi('/api/audio/subtitles/import', {
        method: 'POST',
        body: JSON.stringify({ content, filename: file.name }),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error(data.error || 'Import failed.');
      notify(`Imported ${data.imported} subtitle entries from ${file.name}`, 'success');
      state.clipsByBank = {};
      for (const bankRel of state.openBanks) {
        await loadBankClips(bankRel, { force: true });
      }
      if (state.selectedGameRel) await selectClip(state.selectedGameRel);
    } catch (err) {
      notify(`Subtitle import failed: ${err.message}`, 'warning', 5000);
    }
  }

  async function loadSheetLabels(button) {
    const initial = !button;
    if (button) {
      button.disabled = true;
      button.setAttribute('aria-busy', 'true');
    }
    try {
      try {
        const response = await fetchApi('/api/audio/labels/sheet', {
          method: 'POST',
          body: JSON.stringify({ initial }),
        }, '');
        const data = await response.json();
        if (!response.ok || !data.ok) throw new Error(data.error || 'Could not load sheet labels.');
        if (initial && (data.cached || !data.labels)) return;
        if (button) {
          notify(data.cached ? `Using ${data.labels} saved sheet entries` : `Loaded ${data.labels} sheet entries`, 'success');
        }
      } catch (err) {
        if (initial) return;
        if (dlg?.open) notify(err.message, 'warning', 5000);
      }
      if (!initial) invalidateSheetClips();
      if (!dlg?.open) return;
      await catalogTask?.promise;
      const project = window.atelierProject?.();
      const active = () => dlg?.open && project === window.atelierProject?.();
      if (!active()) return;
      await loadCatalog({ refreshClips: true, project });

      const clip = state.clip;
      if (!active() || !clip) return;
      const { label, label_source: labelSource } = clip;
      const clipResponse = await fetchApi(`/api/audio/clip?game_rel=${encodeURIComponent(clip.game_rel)}`, {}, project);
      const detail = await clipResponse.json();
      if (active() && state.clip === clip && clip.label === label && clip.label_source === labelSource &&
          clipResponse.ok && detail.ok) {
        Object.assign(clip, { label: detail.label, label_source: detail.label_source });
        const heading = dlg.querySelector('.as-clip-heading');
        if (heading) displayClipHeading(heading, clip);
      }
    } catch (err) {
      if (button && dlg?.open) notify(err.message, 'warning', 5000);
    } finally {
      if (button) {
        button.disabled = false;
        button.removeAttribute('aria-busy');
      }
    }
  }

  function invalidateSheetClips() {
    sheetClipTask = null;
    state.sheetResults = null;
    state.sheetError = '';
  }

  async function loadSheetClips() {
    if (!state.catalog || state.loadingCatalog || state.catalogError || sheetClipTask || state.sheetResults) return;
    const task = sheetClipTask = { catalogueId };
    state.sheetError = '';
    renderBrowser();
    try {
      await initialSheetLoad;
      if (sheetClipTask !== task) return;
      const response = await fetchApi('/api/audio/labels/clips', {}, '');
      const data = await response.json();
      if (sheetClipTask !== task) return;
      if (!response.ok || !data.ok) throw new Error(data.error || 'Could not find clips with sheet labels.');
      if (data.catalogue_id !== task.catalogueId) throw new Error('The audio catalogue changed.');
      state.sheetResults = data;
    } catch (err) {
      if (sheetClipTask === task) state.sheetError = err.message;
    } finally {
      if (sheetClipTask === task) {
        sheetClipTask = null;
        renderBrowser();
      }
    }
  }

  // ── DOM Rendering ──────────────────────────────────────────────────────────
  let compactLayout;

  function setCompactPane(pane, focus = false) {
    if (!dlg) return;
    dlg.dataset.compactPane = pane;
    for (const button of dlg.querySelectorAll('[data-as-pane]')) {
      const selected = button.dataset.asPane === pane;
      button.setAttribute('aria-pressed', String(selected));
      if (selected && focus && compactLayout.matches) button.focus({preventScroll: true});
    }
    if (pane === 'editor' && dlg.open) requestAnimationFrame(drawWaveform);
  }

  function placeTransport() {
    const transport = dlg.querySelector('.as-transport');
    const target = dlg.querySelector(compactLayout.matches ? '.as-compact-transport' : '.as-wave-card');
    if (!target || !transport || transport.parentElement === target) return;
    const focused = transport.contains(document.activeElement) ? document.activeElement : null;
    target.append(transport);
    focused?.focus({preventScroll: true});
  }

  function ensureDialog() {
    if (dlg) return dlg;
    dlg = document.createElement('dialog');
    dlg.id = 'audio-studio-dialog';
    dlg.setAttribute('aria-labelledby', 'as-title');
    dlg.innerHTML = `
      <header class="as-head">
        <div class="as-head-title">
          <span class="as-head-icon" aria-hidden="true"><i data-lucide="folder-audio" size="18"></i></span>
          <div>
            <h2 id="as-title">Audio &amp; Voice Studio</h2>
            <p class="as-head-sub">Pick a clip, drop a replacement file, and save straight to your Mod tray.</p>
          </div>
        </div>
        <div class="as-head-actions">
          <span class="as-tool-pill" id="as-tool-pill"><span class="as-tool-dot" aria-hidden="true"></span><span id="as-tool-label">Checking audio tools…</span></span>
          <button type="button" class="sb-clear" id="as-refresh-btn" title="Refresh audio catalogue and sheet labels" aria-label="Refresh audio catalogue and sheet labels"><i data-lucide="refresh-cw" size="15"></i></button>
          <button type="button" class="sb-clear" id="as-close-btn" title="Close" aria-label="Close Audio Studio"><i data-lucide="x" size="16"></i></button>
        </div>
      </header>
      <div class="as-compact-nav" role="group" aria-label="Audio Studio panels">
        <button class="btn" type="button" data-as-pane="browse" aria-controls="as-browser" aria-pressed="true">Browse sounds</button>
        <button class="btn" type="button" data-as-pane="editor" aria-controls="as-stage" aria-pressed="false">Clip editor</button>
      </div>
      <div class="as-workbench">
        <aside class="as-browser" id="as-browser" aria-label="SoundBank and voice line browser">
          <div class="as-browser-top">
            <div class="as-search-wrap">
              <i data-lucide="search" size="14"></i>
              <input id="as-search-input" type="search" placeholder="Search hero, bank, ID or subtitle…" aria-label="Search audio banks and subtitles" autocomplete="off" spellcheck="false" autofocus>
            </div>
            <div class="as-cats" id="as-cats" role="group" aria-label="Audio categories">
              <button type="button" class="as-cat-pill" data-cat="all" aria-pressed="true">All</button>
              <button type="button" class="as-cat-pill" data-cat="hero" aria-pressed="false">Heroes</button>
              <button type="button" class="as-cat-pill" data-cat="ui" aria-pressed="false">UI &amp; Announcer</button>
              <button type="button" class="as-cat-pill" data-cat="music" aria-pressed="false">Music</button>
              <button type="button" class="as-cat-pill" data-cat="sheet" aria-pressed="false" title="Browse clips with community spreadsheet labels">Sheet labels</button>
              <button type="button" class="as-cat-pill" data-cat="edited" aria-pressed="false" id="as-cat-edited">Edited</button>
            </div>
            <label class="as-language" for="as-language-select">Audio language
              <select id="as-language-select">
                <option value="english">English</option>
                <option value="all">All languages</option>
              </select>
            </label>
          </div>
          <div class="as-browser-list" id="as-browser-list"></div>
          <div class="as-browser-foot">
            <button type="button" class="btn as-subtle-btn" id="as-import-subs-btn" title="Import a JSON, CSV or TSV subtitle mapping sheet"><i data-lucide="folder-open" size="13"></i> Import subtitles</button>
            <input type="file" id="as-import-subs-input" accept=".json,.csv,.tsv,.txt" hidden>
          </div>
        </aside>
        <section class="as-stage" id="as-stage" aria-label="Clip waveform and mix editor"></section>
      </div>
      <div class="as-compact-transport"></div>
      <footer class="as-foot">
        <span class="as-status" id="as-status" role="status"></span>
        <div class="as-foot-actions">
          <button type="button" class="btn as-subtle-btn" id="as-audio-mod-tools">Audio mod tools</button>
          <button type="button" class="btn" id="as-reset-btn" hidden><i data-lucide="rotate-ccw" size="13"></i> Reset to original</button>
          <button type="button" class="btn primary" id="as-save-btn" disabled><i data-lucide="save" size="13"></i> Save edit</button>
        </div>
      </footer>
    `;
    document.body.append(dlg);
    compactLayout = matchMedia('(max-width: 780px) and (max-height: 540px), (max-height: 350px)');
    compactLayout.addEventListener('change', placeTransport);
    setCompactPane('browse');
    dlg.querySelector('.as-compact-nav').addEventListener('click', event => {
      const button = event.target.closest('[data-as-pane]');
      if (button) setCompactPane(button.dataset.asPane);
    });
    dlg.querySelector('#as-audio-mod-tools').addEventListener('click', () => {
      stopPlayback();
      window.AtelierAudioTools.open(state.clip);
    });

    dlg.querySelector('#as-close-btn').addEventListener('click', close);
    dlg.querySelector('#as-refresh-btn').addEventListener('click', e => loadSheetLabels(e.currentTarget));
    dlg.querySelector('#as-import-subs-btn').addEventListener('click', () => {
      dlg.querySelector('#as-import-subs-input').click();
    });
    dlg.querySelector('#as-import-subs-input').addEventListener('change', e => {
      const f = e.target.files?.[0];
      e.target.value = '';
      if (f) handleSubtitleImport(f);
    });
    dlg.querySelector('#as-search-input').addEventListener('input', e => {
      state.query = e.target.value;
      state.visibleBanks = BANK_PAGE_SIZE;
      state.visibleSheetClips = SHEET_PAGE_SIZE;
      renderBrowser();
      if (state.query.trim()) void loadSheetClips();
    });
    dlg.querySelector('#as-browser-list').addEventListener('keydown', e => {
      if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
      const rows = [...dlg.querySelectorAll('#as-browser-list .as-clip-row, #as-browser-list .as-bank-btn')];
      const idx = rows.indexOf(document.activeElement);
      if (idx < 0) return;
      const next = rows[idx + (e.key === 'ArrowDown' ? 1 : -1)];
      if (next) { e.preventDefault(); next.focus(); }
    });
    dlg.querySelector('.as-browser-top').addEventListener('click', e => {
      const btn = e.target.closest('.as-cat-pill');
      if (!btn) return;
      const category = btn.dataset.cat === 'sheet' && state.category === 'sheet' ? 'all' : btn.dataset.cat;
      setCategory(category);
      renderBrowser();
      if (category === 'sheet') void loadSheetClips();
    });
    dlg.querySelector('#as-language-select').addEventListener('change', e => setLanguage(e.target.value));
    dlg.querySelector('#as-save-btn').addEventListener('click', saveCurrentClip);
    dlg.querySelector('#as-reset-btn').addEventListener('click', resetCurrentClip);

    dlg.addEventListener('cancel', e => {
      e.preventDefault();
      close();
    });
    dlg.addEventListener('click', e => {
      if (e.target === dlg) close();
    });
    dlg.addEventListener('keydown', e => {
      if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === 's') {
        const saveBtn = dlg.querySelector('#as-save-btn');
        if (saveBtn && !saveBtn.disabled) {
          e.preventDefault();
          e.stopPropagation();
          saveCurrentClip();
        }
        return;
      }
      if (e.code === 'Space' && !e.ctrlKey && !e.metaKey && !e.altKey) {
        const t = e.target;
        if (!(t instanceof HTMLElement && t.closest('input, textarea, select, button, summary'))) {
          e.preventDefault();
          togglePlay();
        }
      }
    });
    window.addEventListener('resize', () => {
      if (dlg?.open) drawWaveform();
    });
    if (window.lucide) window.lucide.createIcons({ nodes: [dlg] });
    return dlg;
  }

  function updateToolBadge() {
    if (!dlg) return;
    const label = dlg.querySelector('#as-tool-label');
    const pill = dlg.querySelector('#as-tool-pill');
    pill.classList.toggle('is-ready', !!state.catalog);
    if (!state.catalog) {
      label.textContent = state.loadingCatalog ? 'Checking audio tools…' : 'Audio tools unavailable';
      pill.title = label.textContent;
      return;
    }
    const tools = state.catalog.tools || {};
    if (tools.vgmstream && tools.wav2wem) {
      label.textContent = 'Vorbis & preview ready';
      pill.title = 'Full Wwise Vorbis encoding and compressed audio preview are active automatically.';
    } else if (tools.vgmstream) {
      label.textContent = 'Compressed previews ready';
      pill.title = 'Preview compressed originals and match their loudness. Replacements use the built-in PCM encoder.';
    } else if (tools.wav2wem) {
      label.textContent = 'Vorbis encoder ready';
      pill.title = 'Zero-setup Wwise Vorbis encoding is active; PCM clips preview directly.';
    } else {
      label.textContent = 'Built-in PCM · Ready';
      pill.title = 'Zero-setup built-in Wwise PCM engine active — drop any WAV, MP3, OGG or FLAC file.';
    }
    const edBtn = dlg.querySelector('#as-cat-edited');
    if (edBtn) {
      const n = state.catalog.edited_count || 0;
      edBtn.textContent = n ? `Edited (${n})` : 'Edited';
    }
  }

  function renderClipRow(clip, isSelected, showSource = false) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'as-clip-row';
    btn.dataset.audioClip = clip.game_rel;
    btn.title = labelContext(clip);
    if (isSelected) btn.setAttribute('aria-current', 'true');
    const top = document.createElement('span');
    top.className = 'as-clip-row-top';
    if (clip.edited) {
      const dot = document.createElement('span');
      dot.className = 'as-edited-dot';
      dot.title = 'Edited in this project';
      top.append(dot);
    }
    const sheetLabel = clip.label_source === 'sheet' && clip.label;
    const quoteAsTitle = clip.subtitle && !sheetLabel;
    const title = document.createElement('span');
    title.className = 'as-clip-title' + (quoteAsTitle ? ' is-quote' : '');
    title.textContent = quoteAsTitle
      ? `“${clip.subtitle}”`
      : (clip.label || `Clip #${clip.media_id}`);
    top.append(title);
    btn.append(top);
    if (sheetLabel && clip.subtitle) {
      const quote = document.createElement('span');
      quote.className = 'as-clip-title is-quote';
      quote.textContent = `“${clip.subtitle}”`;
      btn.append(quote);
    }

    const sub = document.createElement('span');
    sub.className = 'as-clip-sub';
    const metaBits = [`#${clip.media_id}`];
    if (showSource && clip.group_label) metaBits.unshift(clip.group_label);
    if (clip.voice_category) metaBits.push(clip.voice_category);
    if (clip.locale) metaBits.push(clip.locale);
    if (clip.duration) metaBits.push(`${Number(clip.duration).toFixed(2)}s`);
    if (clip.codec && clip.codec !== 'Unknown') metaBits.push(clip.codec);
    else if (clip.bank_stem) metaBits.push(clip.bank_stem);
    sub.textContent = metaBits.join(' · ');

    btn.append(sub);
    btn.addEventListener('click', () => selectClip(clip.game_rel));
    return btn;
  }

  function renderBrowser() {
    if (!dlg) return;
    const list = dlg.querySelector('#as-browser-list');
    const focused = list.contains(document.activeElement) ? document.activeElement : null;
    const clip = focused?.dataset.audioClip;
    const bank = focused?.dataset.audioBank;
    const scrollTop = list.scrollTop;
    list.replaceChildren();
    renderBrowserList(list);
    list.scrollTop = scrollTop;

    if (clip || bank) {
      const attribute = clip ? 'data-audio-clip' : 'data-audio-bank';
      list.querySelector(`[${attribute}="${CSS.escape(clip || bank)}"]`)?.focus({ preventScroll: true });
    }
  }

  function setCategory(category) {
    state.category = category;
    state.visibleBanks = BANK_PAGE_SIZE;
    state.visibleSheetClips = SHEET_PAGE_SIZE;
    dlg.querySelectorAll('.as-cat-pill').forEach(button =>
      button.setAttribute('aria-pressed', String(button.dataset.cat === category)));
  }

  function setLanguage(language) {
    state.language = language;
    state.visibleBanks = BANK_PAGE_SIZE;
    state.visibleSheetClips = SHEET_PAGE_SIZE;
    dlg.querySelector('#as-language-select').value = language;
    renderBrowser();
  }

  function matchesLanguage(item) {
    return state.language === 'all' || !item.locale || /^English(?:\s*\([a-z]{2}\))?$/i.test(item.locale.trim());
  }

  function matchingBanks() {
    const banks = (state.catalog?.banks || []).filter(matchesLanguage);
    return filterBanks(banks, state.query, state.category, state.clipsByBank);
  }

  function renderSheetClips(list) {
    const category = state.category;
    const browsing = category === 'sheet';
    if (!browsing && (!state.query.trim() || state.loadingCatalog || state.catalogError)) return false;
    const results = state.loadingCatalog || state.catalogError ? null : state.sheetResults;
    const edited = new Set(state.catalog?.edited_rels || []);
    const visible = new Set(Array.from(list.querySelectorAll('[data-audio-clip]'), row => row.dataset.audioClip));
    const candidates = (results?.clips || []).filter(clip => {
      if (visible.has(clip.game_rel) || !matchesLanguage(clip)) return false;
      if (category === 'edited') return edited.has(clip.game_rel);
      return browsing || category === 'all' || clip.category === category;
    });
    const matches = filterClips(candidates, state.query);
    const section = document.createDocumentFragment();
    if (matches.length) {
      const heading = document.createElement('div');
      heading.className = 'as-group-label';
      heading.textContent = `Clips with sheet labels (${matches.length})`;
      section.append(heading);
      for (const clip of matches.slice(0, state.visibleSheetClips)) {
        section.append(renderClipRow({ ...clip, edited: edited.has(clip.game_rel) }, clip.game_rel === state.selectedGameRel, true));
      }
      const next = matches[state.visibleSheetClips];
      if (next) {
        const more = document.createElement('button');
        more.type = 'button';
        more.className = 'btn as-more-banks';
        more.textContent = `Show ${Math.min(SHEET_PAGE_SIZE, matches.length - state.visibleSheetClips)} more clips`;
        more.addEventListener('click', () => {
          state.visibleSheetClips += SHEET_PAGE_SIZE;
          renderBrowser();
          list.querySelector(`[data-audio-clip="${CSS.escape(next.game_rel)}"]`)?.focus();
        });
        section.append(more);
      }
    }
    const showStatus = browsing ? !matches.length || results?.skipped_banks : sheetClipTask || state.sheetError;
    if (showStatus) {
      const status = document.createElement('div');
      status.className = 'as-browser-empty';
      status.setAttribute('role', 'status');
      const error = state.catalogError || (!state.loadingCatalog && state.sheetError);
      if (error) status.textContent = `${error} Use Refresh to try again.`;
      else if (!results) status.textContent = browsing ? 'Finding clips with sheet labels…' : 'Searching sheet labels…';
      else if (!results.has_labels) status.textContent = 'No sheet labels loaded. Use Refresh to try again.';
      else if (results.skipped_banks) status.textContent = 'Some SoundBanks could not be read. Use Refresh to try again.';
      else if (!results.clips.length) status.textContent = 'No clips in your game files match the sheet labels.';
      else status.textContent = 'No sheet-labelled clips match your filters.';
      section.append(status);
    }
    if (!section.childNodes.length) return false;
    list.prepend(section);
    return true;
  }

  function renderBrowserList(list) {
    if (state.category === 'sheet') {
      renderSheetClips(list);
      return;
    }
    if (state.catalogError) {
      const error = document.createElement('div');
      error.className = 'as-browser-empty';
      error.setAttribute('role', 'status');
      error.textContent = `${state.catalogError} Use Refresh audio catalogue to try again.`;
      list.append(error);
      if (!state.catalog) return;
    }

    if (state.loadingCatalog && !state.catalog) {
      const loading = document.createElement('div');
      loading.className = 'as-browser-empty';
      loading.textContent = 'Scanning game SoundBanks & subtitles…';
      list.append(loading);
      return;
    }

    if (!state.catalog) {
      const empty = document.createElement('div');
      empty.className = 'as-browser-empty';
      empty.textContent = 'Set your game Paks folder in Settings to browse audio banks.';
      list.append(empty);
      return;
    }

    // Show saved edits without having to open their banks.
    if (state.category === 'edited') {
      const editedItems = state.catalog.edited_items || [];
      const edited = filterClips(editedItems.filter(matchesLanguage), state.query);
      if (!edited.length) {
        if (renderSheetClips(list)) return;
        const empty = document.createElement('div');
        empty.className = 'as-browser-empty';
        empty.textContent = editedItems.length
          ? 'No edited clips match your filters.'
          : 'No edited audio clips in this project yet. Pick any SoundBank to get started.';
        list.append(empty);
        return;
      }
      const head = document.createElement('div');
      head.className = 'as-group-label';
      head.textContent = `Edited in project (${edited.length})`;
      list.append(head);
      for (const item of edited) {
        list.append(renderClipRow({ ...item, edited: true }, item.game_rel === state.selectedGameRel));
      }
      renderSheetClips(list);
      return;
    }

    const banks = matchingBanks();
    const streams = (state.catalog.streams || []).filter(s => {
      if (!matchesLanguage(s)) return false;
      if (state.category !== 'all' && s.category !== state.category) return false;
      if (!state.query.trim()) return true;
      const hay = [s.media_id, s.group_label, s.label, s.locale, s.source_folder || s.pak_entry].join(' ').toLowerCase();
      return state.query.trim().toLowerCase().split(/\s+/).every(t => hay.includes(t));
    });

    if (!banks.length && !streams.length) {
      if (renderSheetClips(list)) return;
      const empty = document.createElement('div');
      empty.className = 'as-browser-empty';
      empty.textContent = state.catalog.banks?.length || state.catalog.streams?.length
        ? 'No SoundBanks or loaded subtitles match your filter.'
        : 'No Wwise SoundBanks (.bnk) were found in your configured Paks folder.';
      list.append(empty);
      return;
    }

    const editedSet = new Set(state.catalog.edited_rels || []);
    if (banks.length) {
      const head = document.createElement('div');
      head.className = 'as-group-label';
      head.textContent = `SoundBanks (${banks.length})`;
      list.append(head);
    }

    for (const bank of banks.slice(0, state.visibleBanks)) {
      const id = bankKey(bank);
      const isOpen = state.openBanks.has(id);
      const card = document.createElement('div');
      card.className = 'as-bank' + (isOpen ? ' is-open' : '');

      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'as-bank-btn';
      btn.dataset.audioBank = id;
      btn.title = [bank.group_label, bank.source_path || bank.bank_rel].filter(Boolean).join('\n');
      btn.setAttribute('aria-expanded', String(isOpen));
      btn.innerHTML = `
        <span class="as-bank-title">
          <span class="as-bank-name"></span>
          <span class="as-bank-meta"></span>
        </span>
        <i data-lucide="chevron-down" size="14" class="as-bank-chev"></i>
      `;
      btn.querySelector('.as-bank-name').textContent = bank.group_label || bank.stem;
      const clips = state.clipsByBank[id];
      btn.querySelector('.as-bank-meta').textContent =
        [bank.bank_type, bank.locale || bank.source_folder, bank.stem, clips ? `${clips.length} clips` : '']
          .filter(Boolean).join(' · ');
      btn.addEventListener('click', () => {
        if (state.openBanks.has(id)) {
          state.openBanks.delete(id);
          renderBrowser();
        } else {
          state.openBanks.add(id);
          loadBankClips(id);
        }
      });
      card.append(btn);

      if (isOpen) {
        const body = document.createElement('div');
        body.className = 'as-bank-clips';
        if (state.loadingBanks.has(id) && !clips) {
          const msg = document.createElement('div');
          msg.className = 'as-clip-sub';
          msg.style.padding = '6px 8px';
          msg.textContent = 'Reading SoundBank clips…';
          body.append(msg);
        } else {
          const visibleClips = filterClips(clips, state.query, bank);
          if (!visibleClips.length) {
            const msg = document.createElement('div');
            msg.className = 'as-clip-sub';
            msg.style.padding = '6px 8px';
            msg.textContent = clips?.length ? 'No clips match this search.' : 'No embedded clips in this bank.';
            body.append(msg);
          } else {
            for (const clip of visibleClips.slice(0, 150)) {
              body.append(renderClipRow(
                { ...clip, edited: clip.edited || editedSet.has(clip.game_rel) },
                clip.game_rel === state.selectedGameRel,
              ));
            }
          }
        }
        card.append(body);
      }
      list.append(card);
    }

    const nextBank = banks[state.visibleBanks];
    if (nextBank) {
      const more = document.createElement('button');
      more.type = 'button';
      more.className = 'btn as-more-banks';
      more.textContent = `Show ${Math.min(BANK_PAGE_SIZE, banks.length - state.visibleBanks)} more SoundBanks`;
      more.addEventListener('click', () => {
        state.visibleBanks += BANK_PAGE_SIZE;
        renderBrowser();
        list.querySelector(`[data-audio-bank="${CSS.escape(bankKey(nextBank))}"]`)?.focus();
      });
      list.append(more);
    }

    if (streams.length) {
      const head = document.createElement('div');
      head.className = 'as-group-label';
      head.textContent = `Streamed audio (${streams.length})`;
      list.append(head);
      for (const s of streams.slice(0, 80)) {
        list.append(renderClipRow(
          {
            game_rel: s.game_rel,
            media_id: s.media_id,
            locale: s.locale || s.source_folder,
            label: s.label || `${s.group_label} · #${s.media_id}`,
            label_source: s.label_source,
            edited: editedSet.has(s.game_rel),
          },
          s.game_rel === state.selectedGameRel,
        ));
      }
    }

    renderSheetClips(list);
    if (window.lucide) window.lucide.createIcons({ nodes: [list] });
  }

  function renderSubtitleSearchResults() {
    const host = dlg?.querySelector('#as-sub-search-results');
    if (!host) return;
    host.replaceChildren();
    if (state.subSearchLoading) {
      const p = document.createElement('div');
      p.className = 'as-clip-sub';
      p.textContent = 'Searching game subtitles…';
      host.append(p);
      return;
    }
    if (!state.subSearchHits.length) {
      const p = document.createElement('div');
      p.className = 'as-clip-sub';
      p.textContent = 'No matching game subtitles found. You can also import a JSON/CSV subtitle sheet from the header.';
      host.append(p);
      return;
    }
    for (const hit of state.subSearchHits.slice(0, 40)) {
      const row = document.createElement('div');
      row.className = 'as-sub-hit';
      const copy = document.createElement('div');
      copy.className = 'as-sub-hit-text';
      copy.textContent = hit.text;
      const key = document.createElement('span');
      key.className = 'as-sub-hit-key';
      key.textContent = hit.key;
      copy.append(key);

      const linkBtn = document.createElement('button');
      linkBtn.type = 'button';
      linkBtn.className = 'btn';
      linkBtn.textContent = 'Link';
      linkBtn.addEventListener('click', () => {
        saveSubtitleNote(hit.text, state.clip?.label_source === 'sheet' ? '' : state.clip?.label || '');
      });
      row.append(copy, linkBtn);
      host.append(row);
    }
  }

  function renderFooterButtons() {
    if (!dlg) return;
    const saveBtn = dlg.querySelector('#as-save-btn');
    const resetBtn = dlg.querySelector('#as-reset-btn');
    const canSave = !!(state.clip && !state.saving && (state.pendingWavBytes || state.clip.edited));
    if (saveBtn) saveBtn.disabled = !canSave;
    if (resetBtn) {
      resetBtn.hidden = !(state.clip && state.clip.edited);
      resetBtn.disabled = state.saving;
    }
  }

  function renderTestTools(clip) {
    const details = document.createElement('details');
    details.className = 'as-subtitle-card as-test-tools';
    details.innerHTML = `
      <summary>In-game test</summary>
      <div class="as-test-controls">
        <label class="as-field">Test scope
          <select>
            <option value="bank">Number the whole SoundBank</option>
            <option value="clip">Number this clip</option>
            <option value="isolate">Number this clip and mute the rest</option>
            <option value="silent">Mute this clip</option>
          </select>
        </label>
        <button type="button" class="btn as-test-download">Download test package</button>
        <button type="button" class="btn as-test-copy">Copy clip reference</button>
      </div>`;
    details.querySelector('.as-test-copy').addEventListener('click', async () => {
      const event = clip.event || clip.event_names?.[0];
      try {
        await navigator.clipboard.writeText(event ? `${clip.media_id}-${event}` : String(clip.media_id));
        notify('Copied clip reference', 'success');
      } catch (_) {
        notify('Could not copy the clip reference.', 'warning');
      }
    });
    const button = details.querySelector('.as-test-download');
    button.addEventListener('click', async () => {
      const scope = details.querySelector('select').value;
      button.disabled = true;
      button.setAttribute('aria-busy', 'true');
      try {
        const response = await fetchApi('/api/audio/test-build', {
          method: 'POST',
          body: JSON.stringify({ bank_rel: bankKey(clip), media_id: scope === 'bank' ? null : clip.media_id,
            mode: scope === 'silent' ? 'silent' : 'numbered', isolate: scope === 'isolate' }),
        });
        if (!response.ok) throw new Error((await response.json()).error || 'Could not build the audio test.');
        const url = URL.createObjectURL(await response.blob());
        const link = document.createElement('a');
        link.href = url;
        link.download = 'atelier-audio-test.zip';
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        notify('Audio test package downloaded', 'success');
      } catch (error) {
        notify(error.message || 'Could not build the audio test.', 'warning', 5000);
      } finally {
        button.disabled = false;
        button.removeAttribute('aria-busy');
      }
    });
    return details;
  }

  function renderStage() {
    if (!dlg) return;
    const stage = dlg.querySelector('#as-stage');
    dlg.querySelector('.as-compact-transport').replaceChildren();
    stage.replaceChildren();
    renderFooterButtons();

    if (state.loadingClip) {
      const box = document.createElement('div');
      box.className = 'as-empty-stage';
      box.innerHTML = '<span class="spinner" aria-hidden="true"></span><p>Loading clip waveform and subtitle…</p>';
      stage.append(box);
      return;
    }

    if (!state.clip) {
      const box = document.createElement('div');
      box.className = 'as-empty-stage';
      box.innerHTML = `
        <i data-lucide="folder-audio" size="40"></i>
        <h3>Choose a voice line or sound clip</h3>
        <p>Open a SoundBank, then choose a clip to preview or replace it.</p>
      `;
      stage.append(box);
      if (window.lucide) window.lucide.createIcons({ nodes: [box] });
      return;
    }

    const clip = state.clip;
    const hasEdited = !!(clip.edited || state.pendingWavBytes);
    const wem = clip.wem || {};
    const origLufs = clip.original_wave?.lufs;
    const editLufs = clip.edited_wave?.lufs;

    // 1. Clip Header + Original/Edited A/B Toggle
    const head = document.createElement('div');
    head.className = 'as-clip-head';
    head.innerHTML = `
      <div>
        <div class="as-clip-crumb"></div>
        <div class="as-selected-clip">Selected clip</div>
        <h3 class="as-clip-heading"></h3>
        <div class="as-specs"></div>
        <div class="as-edit-state" role="status"></div>
      </div>
      <div class="as-ab-segment" role="group" aria-label="Audio preview source">
        <button type="button" id="as-ver-orig" aria-pressed="${state.version === 'original'}">Original</button>
        <button type="button" id="as-ver-edit" aria-pressed="${state.version === 'edited'}" ${hasEdited ? '' : 'disabled'}>Edited</button>
      </div>
    `;
    head.querySelector('.as-clip-crumb').textContent =
      [clip.kind === 'bank' ? 'SoundBank: ' + (clip.bank_stem || clip.group_label || 'Unknown') : 'Streamed audio',
        clip.group_label === clip.bank_stem ? null : clip.group_label, clip.locale || clip.source_folder, `#${clip.media_id}`]
        .filter(Boolean).join(' · ');
    displayClipHeading(head.querySelector('.as-clip-heading'), clip);
    const specs = head.querySelector('.as-specs');
    const specList = [
      wem.codec || 'WEM',
      wem.sample_rate ? `${Math.round(wem.sample_rate / 1000)} kHz` : '',
      wem.channels === 1 ? 'Mono' : wem.channels ? `${wem.channels} ch` : '',
      wem.duration ? `${Number(wem.duration).toFixed(2)}s` : '',
      clip.voice_category,
    ].filter(Boolean);
    for (const text of specList) {
      const chip = document.createElement('span');
      chip.className = 'as-spec-chip';
      chip.textContent = text;
      specs.append(chip);
    }
    head.querySelector('#as-ver-orig').addEventListener('click', () => chooseAudition('original', 'as-ver-orig'));
    head.querySelector('#as-ver-edit').addEventListener('click', () => {
      if (hasEdited) chooseAudition('edited', 'as-ver-edit');
    });
    const editState = head.querySelector('.as-edit-state');
    const updateEditState = () => {
      const savedDsp = {...DEFAULT_DSP, ...(clip.dsp || {})};
      const dirtyMix = clip.edited && Object.keys(DEFAULT_DSP).some(key => state.dsp[key] !== savedDsp[key]);
      const mode = state.pendingFileName ? 'draft' : dirtyMix ? 'draft' : clip.edited ? 'saved' : 'original';
      const label = state.pendingFileName ? 'Unsaved replacement'
        : dirtyMix ? 'Unsaved mix changes' : clip.edited ? 'Saved to Mod tray' : 'No replacement';
      editState.dataset.state = mode;
      if (editState.textContent !== label) editState.textContent = label;
    };
    updateEditState();
    stage.append(head);

    // 2. Waveform Stage & Transport (immediately playable at the top)
    const waveCard = document.createElement('section');
    waveCard.className = 'as-wave-card';
    waveCard.setAttribute('aria-label', 'Audio waveform preview');
    waveCard.innerHTML = `
      <div class="as-wave-canvas-wrap" id="as-wave-wrap" title="Click anywhere on the waveform to seek">
        <canvas id="as-wave-canvas"></canvas>
      </div>
      ${state.version === 'original' && clip.original_error ? `<div class="as-wave-notice"></div>` : ''}
      <div class="as-transport">
        <div class="as-transport-left">
          <button type="button" class="as-play-btn" id="as-play-btn" title="Play or pause (Space)">${PLAY_SVG}<span>Play</span></button>
          <button type="button" class="btn" id="as-loop-btn" aria-pressed="${state.loop}" title="Loop playback"><i data-lucide="refresh-cw" size="13"></i> Loop</button>
          <span class="as-time" id="as-time">0:00.00 / 0:00.00</span>
        </div>
        <span class="as-lufs-readout" id="as-lufs-readout"></span>
      </div>
    `;
    const noticeEl = waveCard.querySelector('.as-wave-notice');
    if (noticeEl) {
      noticeEl.textContent = `${clip.original_error} You can still drop and audition your replacement clip below.`;
    }
    const lufsParts = [];
    if (typeof origLufs === 'number') lufsParts.push(`Original: ${origLufs.toFixed(1)} LUFS`);
    if (state.version === 'edited' && typeof editLufs === 'number') {
      lufsParts.push(`Edited: ${editLufs.toFixed(1)} LUFS`);
    } else if (state.dsp.match_lufs && typeof origLufs === 'number') {
      lufsParts.push('Auto-match ON');
    }
    waveCard.querySelector('#as-lufs-readout').textContent = lufsParts.join(' · ');

    waveCard.querySelector('#as-play-btn').addEventListener('click', togglePlay);
    waveCard.querySelector('#as-loop-btn').addEventListener('click', e => {
      state.loop = !state.loop;
      e.currentTarget.setAttribute('aria-pressed', String(state.loop));
      if (audioEl) audioEl.loop = state.loop;
    });
    const wrap = waveCard.querySelector('#as-wave-wrap');
    wrap.addEventListener('click', e => {
      const r = wrap.getBoundingClientRect();
      seekToFraction((e.clientX - r.left) / Math.max(1, r.width));
    });
    stage.append(waveCard);

    // 3. Universal Dropzone (WAV / WEM / MP3 / OGG / FLAC / M4A) — directly below playback
    const drop = document.createElement('div');
    drop.className = 'as-dropzone' + (state.pendingFileName ? ' is-staged' : '');
    drop.setAttribute('role', 'button');
    drop.setAttribute('tabindex', '0');
    drop.innerHTML = `
      <div class="as-drop-copy">
        <span class="as-drop-title"></span>
        <span class="as-drop-hint">WAV, WEM, MP3, OGG, FLAC or M4A — converted automatically on save.</span>
      </div>
      <div class="as-drop-actions">
        ${state.pendingFileName ? '<button type="button" class="btn as-subtle-btn" id="as-clear-file-btn" title="Discard staged replacement">Clear</button>' : ''}
        <span class="btn"><i data-lucide="arrow-up-from-line" size="13"></i> Choose file…</span>
      </div>
      <input type="file" id="as-file-input" accept="audio/*,.wav,.wem,.mp3,.ogg,.flac,.m4a" hidden>
    `;
    drop.querySelector('.as-drop-title').textContent = state.pendingFileName
      ? `Replacement ready: ${state.pendingFileName} (drop another to swap)`
      : 'Drop a replacement audio file here, or click to browse';
    const fileInput = drop.querySelector('#as-file-input');
    drop.querySelector('#as-clear-file-btn')?.addEventListener('click', e => {
      e.stopPropagation();
      stopPlayback();
      clearReplacement();
      state.version = clip.edited ? 'edited' : 'original';
      setStatus('Staged replacement cleared.');
      renderStage();
    });
    drop.addEventListener('click', () => fileInput.click());
    drop.addEventListener('keydown', e => {
      if (e.target.closest('button')) return;
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fileInput.click(); }
    });
    fileInput.addEventListener('change', e => {
      const f = e.target.files?.[0];
      e.target.value = '';
      if (f) handleDroppedFile(f);
    });
    drop.addEventListener('dragover', e => { e.preventDefault(); drop.classList.add('is-dragover'); });
    drop.addEventListener('dragleave', () => drop.classList.remove('is-dragover'));
    drop.addEventListener('drop', e => {
      e.preventDefault();
      drop.classList.remove('is-dragover');
      const f = e.dataTransfer?.files?.[0];
      if (f) handleDroppedFile(f);
    });
    stage.append(drop);

    // 4. Loudness Match & Optional Fine-Tuning
    const mix = document.createElement('section');
    mix.className = 'as-mix-card';
    mix.setAttribute('aria-label', 'Loudness and trim controls');
    mix.innerHTML = `
      <label class="as-switch-row">
        <span class="as-switch-copy">
          <strong>Match original loudness (LUFS)</strong>
          <span>Normalises your replacement to match in-game volume with clipping protection.</span>
        </span>
        <input type="checkbox" class="switch" id="as-match-lufs">
      </label>
      <details class="as-advanced">
        <summary>Fine-tune gain, trim &amp; fades</summary>
        <div class="as-advanced-grid">
          <label class="as-gain-row">
            <span class="as-gain-head"><span>Extra gain</span><output id="as-gain-out"></output></span>
            <input type="range" id="as-gain" min="-12" max="12" step="0.5">
          </label>
          <label class="as-field">Trim start (seconds)<input type="number" id="as-trim-start" min="0" step="0.05"></label>
          <label class="as-field">Trim end (seconds)<input type="number" id="as-trim-end" min="0" step="0.05"></label>
          <label class="as-field">Fade in (ms)<input type="number" id="as-fade-in" min="0" max="5000" step="10"></label>
          <label class="as-field">Fade out (ms)<input type="number" id="as-fade-out" min="0" max="5000" step="10"></label>
        </div>
      </details>
    `;
    const lufsChk = mix.querySelector('#as-match-lufs');
    const gainInput = mix.querySelector('#as-gain');
    const gainOut = mix.querySelector('#as-gain-out');
    const trimStart = mix.querySelector('#as-trim-start');
    const trimEnd = mix.querySelector('#as-trim-end');
    const fadeIn = mix.querySelector('#as-fade-in');
    const fadeOut = mix.querySelector('#as-fade-out');

    lufsChk.checked = !!state.dsp.match_lufs;
    gainInput.value = String(state.dsp.gain_db ?? 0);
    gainOut.textContent = `${Number(state.dsp.gain_db || 0) >= 0 ? '+' : ''}${Number(state.dsp.gain_db || 0).toFixed(1)} dB`;
    trimStart.value = String(state.dsp.trim_start ?? 0);
    trimEnd.value = String(state.dsp.trim_end ?? 0);
    fadeIn.value = String(state.dsp.fade_in_ms ?? 0);
    fadeOut.value = String(state.dsp.fade_out_ms ?? 15);

    lufsChk.addEventListener('change', () => { state.dsp.match_lufs = lufsChk.checked; updateEditState(); });
    gainInput.addEventListener('input', () => {
      state.dsp.gain_db = parseFloat(gainInput.value) || 0;
      updateEditState();
      gainOut.textContent = `${state.dsp.gain_db >= 0 ? '+' : ''}${state.dsp.gain_db.toFixed(1)} dB`;
    });
    const syncOverlay = () => {
      state.dsp.trim_start = Math.max(0, parseFloat(trimStart.value) || 0);
      state.dsp.trim_end = Math.max(0, parseFloat(trimEnd.value) || 0);
      state.dsp.fade_in_ms = Math.max(0, parseFloat(fadeIn.value) || 0);
      state.dsp.fade_out_ms = Math.max(0, parseFloat(fadeOut.value) || 0);
      updateEditState();
      drawWaveform();
    };
    trimStart.addEventListener('input', syncOverlay);
    trimEnd.addEventListener('input', syncOverlay);
    fadeIn.addEventListener('input', syncOverlay);
    fadeOut.addEventListener('input', syncOverlay);
    stage.append(mix);

    // 5. Secondary Tools: Subtitle & Notes + In-Game Test
    const secondary = document.createElement('div');
    secondary.className = 'as-secondary-stack';

    const subCard = document.createElement('section');
    subCard.className = 'as-subtitle-card' + (!clip.subtitle && !state.subEditorOpen && !state.subSearchOpen ? ' is-compact' : '');
    subCard.setAttribute('aria-label', 'Associated subtitle');
    const srcLabel = ['soundbanks_info', 'locres', 'hero_voice'].includes(clip.subtitle_source)
      ? 'Game subtitle'
      : clip.subtitle_source === 'custom'
        ? 'Custom note'
        : clip.subtitle ? 'Linked' : '';

    subCard.innerHTML = `
      <div class="as-subtitle-top">
        <span class="as-subtitle-eyebrow">Subtitle &amp; note${srcLabel ? ' <span class="as-sub-source"></span>' : ''}</span>
        <div class="as-subtitle-actions">
          <button type="button" class="btn as-subtle-btn" id="as-find-sub-btn"><i data-lucide="search" size="13"></i> Find hero subtitle</button>
          <button type="button" class="btn as-subtle-btn" id="as-edit-sub-btn"><i data-lucide="pencil" size="13"></i> Edit note</button>
        </div>
      </div>
      <p class="as-subtitle-quote ${clip.subtitle ? '' : 'is-empty'}"></p>
    `;
    const srcBadge = subCard.querySelector('.as-sub-source');
    if (srcBadge) srcBadge.textContent = srcLabel;
    subCard.querySelector('.as-subtitle-quote').textContent = clip.subtitle
      ? `“${clip.subtitle}”`
      : 'No subtitle linked yet.';

    subCard.querySelector('#as-edit-sub-btn').addEventListener('click', () => {
      state.subEditorOpen = !state.subEditorOpen;
      renderStage();
    });
    subCard.querySelector('#as-find-sub-btn').addEventListener('click', () => {
      state.subSearchOpen = !state.subSearchOpen;
      renderStage();
      if (state.subSearchOpen) searchHeroSubtitles(state.subSearchQuery);
    });

    if (state.subEditorOpen) {
      const ed = document.createElement('div');
      ed.className = 'as-subtitle-editor';
      ed.innerHTML = `
        <div class="as-subtitle-fields">
          <label class="as-field">Friendly label<input type="text" id="as-label-input" placeholder="e.g. Ultimate activation"></label>
          <label class="as-field">Subtitle line<input type="text" id="as-subtitle-input" placeholder="Spoken dialogue line…"></label>
        </div>
        <div class="as-subtitle-actions">
          <button type="button" class="btn primary" id="as-save-sub-btn"><i data-lucide="check" size="13"></i> Save note</button>
          <button type="button" class="btn" id="as-cancel-sub-btn">Cancel</button>
        </div>
      `;
      ed.querySelector('#as-label-input').value = clip.label_source === 'sheet' ? '' : clip.label || '';
      ed.querySelector('#as-subtitle-input').value = clip.subtitle || '';
      ed.querySelector('#as-save-sub-btn').addEventListener('click', () => {
        saveSubtitleNote(
          ed.querySelector('#as-subtitle-input').value.trim(),
          ed.querySelector('#as-label-input').value.trim(),
        );
      });
      ed.querySelector('#as-cancel-sub-btn').addEventListener('click', () => {
        state.subEditorOpen = false;
        renderStage();
      });
      subCard.append(ed);
    }

    if (state.subSearchOpen) {
      const drawer = document.createElement('div');
      drawer.className = 'as-sub-search-drawer';
      drawer.innerHTML = `
        <div class="as-search-wrap">
          <i data-lucide="search" size="14"></i>
          <input type="search" id="as-sub-search-input" placeholder="Search hero dialogue lines from game .locres…" autocomplete="off">
        </div>
        <div class="as-sub-search-results" id="as-sub-search-results"></div>
      `;
      const input = drawer.querySelector('#as-sub-search-input');
      input.value = state.subSearchQuery;
      input.addEventListener('input', () => searchHeroSubtitles(input.value, 180));
      subCard.append(drawer);
    }
    secondary.append(subCard);
    if (clip.kind === 'bank' && bankKey(clip)) secondary.append(renderTestTools(clip));
    stage.append(secondary);

    if (window.lucide) window.lucide.createIcons({ nodes: [stage] });
    placeTransport();
    if (state.subSearchOpen) renderSubtitleSearchResults();
    updateTransportReadout();
    requestAnimationFrame(drawWaveform);
  }

  // ── Public lifecycle ───────────────────────────────────────────────────────
  async function open() {
    const dialog = ensureDialog();
    syncProject();
    if (!dialog.open) {
      setCompactPane('browse');
      dialog.showModal();
    }
    renderStage();
    await loadCatalog();
  }

  async function openClip(gameRel) {
    const dialog = ensureDialog();
    if (!dialog.open) dialog.showModal();
    const [clip] = await Promise.all([selectClip(gameRel), loadCatalog()]);
    if (!clip || clip !== state.clip || !dialog.open) return;
    const key = bankKey(clip);
    const bank = state.catalog?.banks?.find(bank => bankKey(bank) === key);
    if (!matchesLanguage(bank || clip)) setLanguage('all');
    if (clip.kind !== 'bank' || !bank) return;

    let index = matchingBanks().indexOf(bank);
    if (index < 0 || state.category === 'edited') {
      state.query = '';
      dialog.querySelector('#as-search-input').value = '';
      setCategory('all');
      index = matchingBanks().indexOf(bank);
    }
    state.visibleBanks = Math.max(state.visibleBanks, BANK_PAGE_SIZE * (Math.floor(index / BANK_PAGE_SIZE) + 1));
    state.openBanks.add(key);
    await loadBankClips(key);
    if (clip === state.clip && dialog.open) {
      dialog.querySelector(`[data-audio-bank="${CSS.escape(key)}"]`)?.scrollIntoView({ block: 'nearest' });
    }
  }

  function close() {
    ++clipRevision;
    ++dropRevision;
    state.loadingClip = false;
    state.subSearchOpen = false;
    stopPlayback();
    clearReplacement();
    if (dlg?.open) dlg.close();
  }

  window.AtelierAudioStudio = Object.freeze({
    open,
    openClip,
    close,
    encodePcm16Wav,
    peaksFromChannels,
    uint8ToBase64,
    formatTime,
    filterClips,
    filterBanks,
  });
  initialSheetLoad = loadSheetLabels();
})();
