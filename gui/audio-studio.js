// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Audio & Voice Line Studio editor, registered on first use.
'use strict';

if (typeof module !== 'undefined' && module.exports && typeof window === 'undefined') {
  module.exports = require('./audio-studio-entry.js');
}
if (typeof window !== 'undefined') window.AtelierAudioStudio.register(({
  DEFAULT_DSP, bankKey, encodePcm16Wav, formatTime, filterClips, filterBanks,
}) => {

  // Keep untranslated developer identifiers searchable and available on hover.
  const readableCategory = clip => /[\u3400-\u9fff]/u.test(clip.voice_category) ? '' : clip.voice_category;

  function labelContext(clip) {
    return [clip.label_source === 'sheet' ? 'Community spreadsheet label' : '', clip.voice_category, ...(clip.event_names || [])]
      .filter(Boolean).join('\n');
  }

  const showVoiceName = clip => clip.subtitle_source === 'hero_voice' &&
    !clip.label_source && (!clip.label || clip.label === clip.event);

  function displayClipHeading(heading, clip) {
    const name = showVoiceName(clip)
      ? [clip.group_label, readableCategory(clip)].filter(Boolean).join(' · ') : '';
    heading.textContent = name || clip.label || `Clip #${clip.media_id}`;
    heading.title = [heading.textContent, labelContext(clip)].filter(Boolean).join('\n');
  }

  // ── Browser Studio UI ──────────────────────────────────────────────────────
  const fetchApi = (path, opts, project) => (
    window.atelierFetch ? window.atelierFetch(path, opts, project) : fetch(path, opts)
  );
  const notify = (msg, kind = 'info', ms = 3200) => window.toast?.(msg, kind, ms);
  const BANK_PAGE_SIZE = 120;
  const SHEET_PAGE_SIZE = 100;
  const CLIP_PAGE_SIZE = 100;
  const WAVE_INSET = 10;
  let browseRequest;
  let mixRequest;
  let mixTimer;
  let auditionRevision = 0;

  const PLAY_SVG = '<svg width="13" height="13" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M4 2.5v11l9.5-5.5L4 2.5z"/></svg>';
  const PAUSE_SVG = '<svg width="13" height="13" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><rect x="3.5" y="2.5" width="3.5" height="11" rx="0.8"/><rect x="9" y="2.5" width="3.5" height="11" rx="0.8"/></svg>';

  let dlg = null;
  let auditionDetent = null;
  let audioEl = null;
  let rafId = 0, seekWaveformFrame = 0;
  let catalogTask = null;
  let catalogueId;
  let initialSheetLoad;
  let sheetClipTask = null;
  let clipRevision = 0;
  let dropRevision = 0;
  let subtitleSearchRevision = 0;
  // DSP snapshots only. Never duplicate the replacement bytes or treat a
  // project write, Restore original, a bank selection or a seek as a mix edit.
  let mixHistory = null, paintMix = null;
  function startMixHistory(initial, parked) {
    mixHistory = parked || window.AtelierHistory?.create();
    if (!parked) mixHistory?.reset(initial);
  }

  function stepMixHistory(direction) {
    if (!mixHistory || !paintMix || !state.clip || state.loadingClip || state.saving || state.decoding) return false;
    const next = mixHistory[direction]();
    if (!next) return false;
    const focused = document.activeElement;
    state.dsp = next;
    paintMix();
    queueMix(0);
    if (focused?.id === 'as-' + direction && focused.disabled) {
      dlg.querySelector(direction === 'undo' ? '#as-redo' : '#as-undo').focus({preventScroll:true});
    }
    return true;
  }

  const state = {
    project: null,
    catalog: null,
    catalogError: '',
    loadingCatalog: false,
    category: 'all',
    language: 'english',
    hero: '',
    type: '',
    autoplay: false,
    visibleClips: new Map(),
    remoteStreams: null,
    matches: null,
    bankErrors: new Map(),
    query: '',
    visibleBanks: BANK_PAGE_SIZE,
    visibleSheetClips: SHEET_PAGE_SIZE,
    sheetResults: null,
    sheetError: '',
    openBanks: new Set(),
    clipsByBank: {},
    loadingBanks: new Map(),
    selectedGameRel: '',
    drafts: new Map(),
    clip: null,
    loadingClip: false,
    version: 'original', // 'original' | 'edited'
    loop: false,
    auditionTime: 0,
    pendingWavBytes: null,
    pendingWavUrl: '',
    pendingFileName: '',
    pendingWave: null,
    mixBusy: false,
    mixError: '',
    decoding: false,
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
    browseRequest?.abort();
    state.remoteStreams = null;
    state.matches = null;
    state.visibleClips.clear();
    state.bankErrors.clear();
    state.catalog = null;
    state.catalogError = '';
    state.loadingCatalog = false;
    state.openBanks.clear();
    state.loadingBanks.clear();
    state.clipsByBank = {};
    state.visibleBanks = BANK_PAGE_SIZE;
    state.selectedGameRel = '';
    state.drafts.clear();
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

  // Keep uncommitted sources in this project's editor session. Object URLs
  // and rendered WAVs belong only to the selected clip.
  function parkDraft() {
    if (!state.clip || !(state.pendingWavBytes || dirtyMix())) return;
    state.drafts.set(state.clip.game_rel, {
      bytes: state.pendingWavBytes, name: state.pendingFileName, dsp: {...state.dsp}, row: state.clip,
      history:mixHistory,
    });
  }

  function clearReplacement() {
    mixHistory = paintMix = null;
    ++dropRevision;
    state.decoding = false;
    cancelMix();
    state.pendingWavBytes = null;
    state.pendingFileName = '';
    state.pendingWave = null;
  }

  let audioVersion = 0;
  let pendingSeek = null;
  let playbackIssue = null;
  let skim = null;

  function stopPlayback({ keepPosition = false } = {}) {
    closeSkim();
    dlg?.querySelectorAll('.as-seek-pop').forEach(node => node.remove());
    state.auditionTime = keepPosition ? auditionPosition() : 0;
    pendingSeek = null;
    ++audioVersion;
    ++auditionRevision;
    playbackIssue = null;
    cancelAnimationFrame(seekWaveformFrame);
    seekWaveformFrame = 0;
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
      if (audioEl.error && audioEl.dataset.srcKey === auditionKey()) {
        audioEl.pause();
        setPlaybackIssue('This preview could not play. Select Play to retry or switch recording.');
      }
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
      if (state.mixBusy || state.mixError) return null;
      if (state.pendingWave) return state.pendingWave;
      return state.clip?.edited_wave || null;
    }
    return state.clip?.original_wave || null;
  }

  function activeAudioUrl() {
    if (!state.clip || state.project !== window.atelierProject?.()) return '';
    if (state.version === 'edited') {
      if (state.mixBusy || state.mixError || state.decoding) return '';
      if (state.pendingWavUrl) return state.pendingWavUrl;
      if (state.clip.edited && !state.clip.edited_error) {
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
    if (el.dataset.srcKey === key && !el.error) return;
    pendingSeek = {key, at: auditionPosition()};
    el.dataset.srcKey = key;
    el.src = url;
  }

  // Skimming borrows the current audio source, never the transport, mix or
  // playhead. No sound or media request until explicitly enabled and sampled.
  let skimBlobCache = null;
  let skimMoveFrame = 0, pendingSkimFraction = null;
  function clearSkimBlobCache(keepKey = null) {
    if (!skimBlobCache || (keepKey && skimBlobCache.key === keepKey)) return;
    URL.revokeObjectURL(skimBlobCache.objectUrl);
    skimBlobCache = null;
  }
  function skimAvailable() {
    return dlg?.open && !document.hidden && !state.loadingClip && !state.mixBusy && !state.decoding &&
      state.project === window.atelierProject?.() && !!activeWave()?.duration &&
      (!audioEl || audioEl.paused || audioEl.ended) && !!activeAudioUrl();
  }

  function stopSkimSample(session = skim) {
    if (skimMoveFrame) { cancelAnimationFrame(skimMoveFrame); skimMoveFrame = 0; pendingSkimFraction = null; }
    if (!session) return;
    session.sample?.abort();
    session.sample = null;
    clearTimeout(session.start);
    clearTimeout(session.end);
    session.media?.pause();
    session.marker.hidden = true;
    session.label.textContent = '';
  }

  function closeSkim(returnFocus = false) {
    const session = skim;
    if (!session) return false;
    skim = null;
    stopSkimSample(session);
    session.load?.abort();
    if (session.media) {
      session.media.removeAttribute('src');
      session.media.load();
    }
    if (session.objectUrl && skimBlobCache?.objectUrl !== session.objectUrl) {
      URL.revokeObjectURL(session.objectUrl);
    }
    session.controls.hidden = true;
    session.button.setAttribute('aria-pressed', 'false');
    if (returnFocus && session.button.isConnected && !session.button.disabled) {
      session.button.focus({preventScroll:true});
    }
    return true;
  }

  function openSkim(button) {
    if (skim) return closeSkim(true);
    if (!skimAvailable()) return;
    const duration = auditionDuration();
    if (!duration) return;
    const controls = dlg.querySelector('#as-skim-controls');
    const range = controls.querySelector('input');
    const wrap = dlg.querySelector('#as-wave-wrap');
    const marker = dlg.querySelector('#as-skim-marker');
    const key = auditionKey();
    clearSkimBlobCache(key);
    skim = {button, controls, range, wrap, duration, key, url:activeAudioUrl(), project:state.project,
      marker, slice:marker.querySelector('.as-skim-slice'), pill:marker.querySelector('.as-skim-pill'),
      label:controls.querySelector('output')};
    range.value = String(Math.round(100 * auditionPosition() / duration));
    range.setAttribute('aria-valuetext', formatTime(auditionPosition()));
    controls.hidden = false;
    button.setAttribute('aria-pressed', 'true');
  }

  async function skimSource(session) {
    if (session.url.startsWith('blob:')) return session.url;
    if (skimBlobCache?.key === session.key) {
      session.objectUrl = skimBlobCache.objectUrl;
      return session.objectUrl;
    }
    if (!session.source) {
      session.load = new AbortController();
      session.source = (async () => {
        // The WAV endpoint returns a whole response, not byte ranges. Use a
        // bounded local Blob so a preview can't silently fall back to time 0.
        const limit = 24 * 1024 * 1024;
        const response = await fetchApi(session.url, {signal:session.load.signal}, session.project);
        if (!response.ok || !response.body) throw new Error('Preview unavailable');
        if (Number(response.headers.get('Content-Length')) > limit) {
          session.load.abort(); throw new Error('Recording is too large to skim');
        }
        const reader = response.body.getReader();
        const chunks = [];
        let count = 0;
        try {
          while (true) {
            const {done, value} = await reader.read();
            if (done) break;
            count += value.byteLength;
            if (count > limit) {
              await reader.cancel();
              throw new Error('Recording is too large to skim');
            }
            chunks.push(value);
          }
        } finally { reader.releaseLock(); }
        if (!count || skim !== session) throw new Error('Preview unavailable');
        const objectUrl = URL.createObjectURL(new Blob(chunks, {type:'audio/wav'}));
        clearSkimBlobCache();
        skimBlobCache = {key:session.key, objectUrl};
        return (session.objectUrl = objectUrl);
      })().catch(error => {
        session.source = null;
        throw error;
      });
    }
    return session.source;
  }

  function skimAt(fraction) {
    const session = skim;
    if (!session) return;
    if (!skimAvailable() || session.key !== auditionKey()) return closeSkim();
    if (!Number.isFinite(fraction)) return;
    fraction = Math.max(0, Math.min(1, fraction));
    stopSkimSample(session);
    const at = session.duration * fraction;
    const caption = formatTime(at);
    session.range.value = String(Math.round(fraction * 100));
    session.range.setAttribute('aria-valuetext', caption);
    const wrapWidth = session.wrap?.clientWidth || 0;
    const innerWidth = Math.max(1, wrapWidth - WAVE_INSET * 2);
    const x = WAVE_INSET + fraction * innerWidth;
    session.marker.style.transform = `translate3d(${x.toFixed(2)}px, 0, 0)`;
    if (session.slice) {
      const slicePx = Math.max(4, Math.min(innerWidth - fraction * innerWidth, (0.2 / Math.max(0.2, session.duration)) * innerWidth));
      session.slice.style.width = `${slicePx.toFixed(1)}px`;
    }
    if (session.pill) {
      if (session.pill.textContent !== caption) session.pill.textContent = caption;
      session.pill.dataset.align = fraction > .84 ? 'end' : fraction < .16 ? 'start' : 'center';
    }
    session.marker.hidden = false;
    session.label.textContent = caption;

    const sample = new AbortController();
    session.sample = sample;
    const current = () => skim === session && !sample.signal.aborted &&
      session.key === auditionKey() && skimAvailable();
    const failed = (error) => {
      if (current()) session.label.textContent = error?.message === 'Recording is too large to skim'
        ? error.message : 'Preview unavailable';
    };
    session.start = setTimeout(async () => {
      if (!current()) return;
      let url;
      try { url = await skimSource(session); }
      catch (error) { failed(error); return; }
      if (!current()) return;
      const el = session.media || (session.media = new Audio());
      el.dataset.atelierAudioSkim = 'true';
      el.preload = 'metadata';
      const once = {once:true, signal:sample.signal};
      el.addEventListener('error', failed, once);
      const listen = async () => {
        if (!current()) return;
        try {
          await el.play();
          if (current()) session.end = setTimeout(() => el.pause(), 200);
        } catch (_) { failed(); }
      };
      const seek = () => {
        if (!current()) return;
        if (!Number.isFinite(el.duration) || el.duration <= 0) return failed();
        const next = Math.min(at, Math.max(0, el.duration - .06));
        if (Math.abs(next - el.currentTime) < .01 && !el.seeking) return void listen();
        el.addEventListener('seeked', () => {
          if (Math.abs(next - el.currentTime) >= .04) return failed();
          void listen();
        }, once);
        try { el.currentTime = next; }
        catch (_) { failed(); }
      };
      if (!el.getAttribute('src')) {
        el.addEventListener('loadedmetadata', seek, once);
        el.src = url;
      } else if (el.readyState >= 1) seek();
      else if (el.error) failed();
      else el.addEventListener('loadedmetadata', seek, once);
    }, 100);
  }

  function popPlayButton(btn = dlg?.querySelector('#as-play-btn')) {
    const motion = window.AtelierMotion;
    if (!motion?.isExpressive?.() || typeof motion.animate !== 'function' || !btn?.isConnected) return null;
    return motion.animate(btn, [
      { transform: 'scale(0.84)', offset: 0 },
      { transform: 'scale(1.12)', offset: 0.42 },
      { transform: 'scale(0.985)', offset: 0.74 },
      { transform: 'scale(1)', offset: 1 },
    ], {
      duration: 320,
      easing: 'cubic-bezier(0.22, 1, 0.36, 1)',
    }, 'as-play-pop');
  }

  function popSeekPoint(wrap, fraction, localY = null) {
    const motion = window.AtelierMotion;
    if (!motion?.isExpressive?.() || typeof motion.animate !== 'function' || !wrap?.isConnected) return null;
    wrap.querySelectorAll('.as-seek-pop').forEach(node => node.remove());
    const clamped = Math.max(0, Math.min(1, Number.isFinite(fraction) ? fraction : 0));
    const usableW = Math.max(1, (wrap.clientWidth || 0) - WAVE_INSET * 2);
    const x = WAVE_INSET + clamped * usableW;
    const h = wrap.clientHeight || 0;
    const topCss = Number.isFinite(localY) && h > 0
      ? `${Math.max(14, Math.min(Math.max(14, h - 14), localY)).toFixed(1)}px`
      : '50%';
    const pop = document.createElement('span');
    pop.className = 'as-seek-pop';
    pop.setAttribute('aria-hidden', 'true');
    pop.style.cssText = `position:absolute;box-sizing:border-box;left:${x.toFixed(1)}px;top:${topCss};width:12px;height:12px;border-radius:999px;border:2px solid var(--acc);pointer-events:none;transform-origin:center;transform:translate(-50%,-50%);will-change:transform,opacity;z-index:3;`;
    wrap.appendChild(pop);
    const anim = motion.animate(pop, [
      { transform: 'translate(-50%, -50%) scale(0.45)', opacity: 0.95, offset: 0 },
      { transform: 'translate(-50%, -50%) scale(1.45)', opacity: 0.55, offset: 0.55 },
      { transform: 'translate(-50%, -50%) scale(1.9)', opacity: 0, offset: 1 },
    ], {
      duration: 320,
      easing: 'cubic-bezier(0.22, 1, 0.36, 1)',
    }, 'as-seek-pop');
    if (!anim) { pop.remove(); return null; }
    const cleanup = () => pop.remove();
    anim.finished.then(cleanup, cleanup);
    return anim;
  }

  async function togglePlay() {
    closeSkim();
    const el = ensureAudioEl();
    if (!el.paused && !el.error) {
      popPlayButton();
      state.auditionTime = auditionPosition();
      ++auditionRevision;
      el.pause();
      return;
    }
    const url = activeAudioUrl();
    if (!url) {
      setPlaybackIssue('No preview audio is available for this recording yet.');
      return;
    }
    popPlayButton();
    if (el.ended || auditionPosition() >= auditionDuration()) {
      state.auditionTime = 0;
      if (el.readyState && el.dataset.srcKey === auditionKey()) el.currentTime = 0;
    }
    const revision = ++auditionRevision;
    setPlaybackIssue('');
    prepareAudition(el, url);
    el.loop = state.loop;
    try { await el.play(); }
    catch {
      if (revision === auditionRevision) {
        el.pause();
        updateTransportReadout();
        setPlaybackIssue('This preview could not play. Select Play to retry or switch recording.');
      }
    }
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
    updateTransportReadout();
    scheduleSeekWaveform();
  }

  function scheduleSeekWaveform() {
    // The real seek and its accessible position are immediate. High-rate
    // drag/key input should not redraw the entire waveform between frames.
    if (rafId || seekWaveformFrame) return;
    seekWaveformFrame = requestAnimationFrame(() => {
      seekWaveformFrame = 0;
      if (dlg?.open && !rafId) drawWaveform();
    });
  }

  function chooseAudition(version, focusId) {
    if (version === state.version) return;
    stopPlayback({keepPosition: true});
    state.version = version;
    syncAudition();
    dlg.querySelector('#' + focusId)?.focus({preventScroll: true});
  }

  function syncWaveNotice() {
    const notice = dlg?.querySelector('.as-wave-notice');
    if (!notice) return;
    const clip = state.loadingClip ? null : state.clip;
    const issue = clip && (state.version === 'original' ? clip.original_error
      : state.mixError || (!state.pendingWavUrl && clip.edited_error));
    const text = issue || (clip && playbackIssue?.key === auditionKey() && playbackIssue?.text) || '';
    if (notice.textContent !== text) notice.textContent = text;
  }

  function setPlaybackIssue(text) {
    playbackIssue = text ? {key:auditionKey(), text} : null;
    syncWaveNotice();
  }

  // A/B changes only the preview. Keep the waveform, mix controls and focus in place.
  function syncAudition() {
    const clip = state.clip;
    const original = state.version === 'original';
    dlg.querySelector('#as-source-name').textContent = original ? 'Original' : 'Edited';
    dlg.querySelector('#as-ver-orig').setAttribute('aria-pressed', String(original));
    dlg.querySelector('#as-ver-edit').setAttribute('aria-pressed', String(!original));
    syncWaveNotice();
    const origLufs = clip.original_wave?.lufs;
    const editLufs = activeWave()?.lufs;
    const lufsParts = [];
    if (typeof origLufs === 'number') lufsParts.push(`Original: ${origLufs.toFixed(1)} LUFS`);
    if (!original && state.mixBusy) {
      lufsParts.push('Rendering mix…');
    } else if (!original && typeof editLufs === 'number') {
      lufsParts.push(`Edited: ${editLufs.toFixed(1)} LUFS`);
    } else if (state.dsp.match_lufs && (clip.edited || state.pendingWavBytes) && typeof origLufs === 'number') {
      lufsParts.push('Auto-match ON');
    }
    dlg.querySelector('#as-lufs-readout').textContent = lufsParts.join(' · ');
    updateTransportReadout();
    requestAnimationFrame(drawWaveform);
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
        dlg.querySelector('.as-wave-card')?.classList.toggle('is-playing', playing);
        btn.innerHTML = playing ? `${PAUSE_SVG}<span>Pause</span>` : `${PLAY_SVG}<span>Play</span>`;
      }
      btn.disabled = !activeAudioUrl();
    }
    if (timeEl) {
      const dur = auditionDuration();
      const cur = auditionPosition();
      const time = `${formatTime(cur)} / ${formatTime(dur)}`;
      if (timeEl.textContent !== time) timeEl.textContent = time;
      const seek = dlg.querySelector('#as-wave-wrap');
      const available = dur > 0 && !!activeAudioUrl();
      if (seek && seek.dataset.seekAvailable !== String(available)) {
        seek.dataset.seekAvailable = String(available);
        seek.setAttribute('aria-disabled', String(!available));
        seek.tabIndex = available ? 0 : -1;
      }
      if (seek) {
        const percent = String(dur > 0 ? Math.round(cur / dur * 100) : 0);
        if (seek.getAttribute('aria-valuenow') !== percent) {
          seek.setAttribute('aria-valuenow', percent);
        }
        const spoken = `${formatTime(Math.round(cur * 10) / 10)} of ${formatTime(dur)}`;
        if (seek.getAttribute('aria-valuetext') !== spoken) seek.setAttribute('aria-valuetext', spoken);
      }
      const skimButton = dlg.querySelector('#as-skim-btn');
      if (skimButton) {
        const canSkim = available && !playing && !!activeWave()?.duration;
        if (skim && (!canSkim || skim.key !== auditionKey())) closeSkim();
        skimButton.disabled = !canSkim;
      }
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
    const mid = (ch - 16) / 2;
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, cw, ch);
    if (state.loadingClip) return;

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
          ? state.mixBusy ? 'Rendering mix…' : 'Edited waveform unavailable'
          : 'Waveform preview unavailable for this compressed Wwise clip',
        cw / 2,
        ch / 2,
      );
      return;
    }

    // Show the centre line only behind real samples, never through a status label.
    ctx.strokeStyle = border;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(0, mid + 0.5);
    ctx.lineTo(cw, mid + 0.5);
    ctx.stroke();

    const padX = WAVE_INSET;
    const usableW = Math.max(1, cw - padX * 2);
    // Use the same vertical scale for both sides of the comparison.
    const edited = state.pendingWave || state.clip?.edited_wave;
    const peak = Math.max(0.15, ...(state.clip?.original_wave?.peaks || []), ...(edited?.peaks || []));
    const maxAmp = (mid - 8) / peak;
    const intervals = Math.min(8, Math.max(1, Math.floor(usableW / 92)));
    ctx.font = '11px ui-monospace, monospace';
    ctx.fillStyle = muted;
    ctx.textBaseline = 'bottom';
    for (let tick = 0; tick <= intervals; tick++) {
      const x = padX + tick * usableW / intervals;
      ctx.beginPath();
      ctx.moveTo(x, ch - 22);
      ctx.lineTo(x, ch - 18);
      ctx.stroke();
      ctx.textAlign = tick === 0 ? 'left' : tick === intervals ? 'right' : 'center';
      ctx.fillText(formatTime(dur * tick / intervals), x, ch - 3);
    }
    const step = usableW / peaks.length;
    const barW = Math.max(1.5, step * 0.64);

    for (let i = 0; i < peaks.length; i++) {
      const frac = i / peaks.length;
      const amp = Math.max(0.75, peaks[i] * maxAmp);
      const x = padX + i * step;
      ctx.fillStyle = frac <= progress ? acc : (state.version === 'edited' ? text : muted);
      ctx.globalAlpha = frac <= progress ? 0.96 : 0.62;
      ctx.fillRect(x, mid - amp, barW, amp * 2);
    }
    ctx.globalAlpha = 1;

    // Playhead cursor
    if (dur > 0) {
      const px = padX + progress * usableW;
      ctx.strokeStyle = acc;
      ctx.lineWidth = 1.75;
      ctx.beginPath();
      ctx.moveTo(px, 6);
      ctx.lineTo(px, ch - 19);
      ctx.stroke();
      ctx.fillStyle = acc;
      ctx.beginPath();
      ctx.arc(px, 6, 3.5, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  function setStatus(text) {
    dlg?.querySelector('.as-save-pulse')?.remove();
    state.statusText = text || '';
    const el = dlg?.querySelector('#as-status');
    if (el) el.textContent = el.title = state.statusText;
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
        return encodePcm16Wav(channels, decoded.sampleRate);
      } finally {
        ctx.close?.().catch?.(() => {});
      }
    }
    // Fallback if WebAudio isn't available: accept plain WAV directly.
    const u8 = new Uint8Array(rawBuf);
    const sig = String.fromCharCode(u8[0], u8[1], u8[2], u8[3]);
    if (sig === 'RIFF') {
      return u8;
    }
    throw new Error('Could not decode this audio format in this browser — try a .wav or .mp3 file.');
  }

  function mixBody(options, bytes) {
    if (!bytes) return JSON.stringify(options);
    // A few minutes of uncompressed stereo already exceed the JSON upload limit.
    const body = new FormData();
    body.append('options', JSON.stringify(options));
    body.append('wav', new Blob([bytes], {type: 'audio/wav'}), 'replacement.wav');
    return body;
  }

  function dirtyMix() {
    const saved = { ...DEFAULT_DSP, ...state.clip?.dsp };
    return !!state.clip?.edited && Object.keys(DEFAULT_DSP).some(key => state.dsp[key] !== saved[key]);
  }

  function cancelMix() {
    clearTimeout(mixTimer);
    mixRequest?.abort();
    mixRequest = null;
    revokePendingUrl();
    state.pendingWave = null;
    state.mixBusy = false;
    state.mixError = '';
  }

  function queueMix(delay = 180) {
    if (!state.clip || (!state.pendingWavBytes && !state.clip.edited)) return;
    if (state.version === 'edited') stopPlayback({keepPosition: true});
    if (!state.loadingClip && !state.saving && !state.decoding) {
      setStatus(state.pendingWavBytes || dirtyMix() ? 'Preview only. Save edit applies this mix to the project.'
        : 'Applied to project. Review your mod to export it.');
    }
    cancelMix();
    if (!state.pendingWavBytes && !dirtyMix()) {
      syncAudition();
      renderFooterButtons();
      return;
    }
    const {clip, project, current} = clipContext();
    const task = mixRequest = new AbortController();
    state.mixBusy = true;
    if (!state.loadingClip) syncAudition();
    renderFooterButtons();
    mixTimer = setTimeout(async () => {
      try {
        const body = mixBody({game_rel: clip.game_rel, dsp: state.dsp}, state.pendingWavBytes);
        const res = await fetchApi('/api/audio/mix', {method: 'POST', body, signal: task.signal}, project);
        if (!res.ok) throw new Error((await res.json()).error || 'Could not render the mix.');
        const wave = JSON.parse(res.headers.get('X-Atelier-Wave'));
        const blob = await res.blob();
        if (!current() || task !== mixRequest) return;
        state.pendingWave = wave;
        state.pendingWavUrl = URL.createObjectURL(blob);
        state.auditionTime = Math.min(state.auditionTime, wave.duration);
      } catch (error) {
        if (!current() || task !== mixRequest) return;
        state.mixError = error.message;
      } finally {
        if (current() && task === mixRequest) {
          state.mixBusy = false;
          syncAudition();
          renderFooterButtons();
        }
      }
    }, delay);
  }

  async function handleDroppedFile(file, {mute = false} = {}) {
    const context = clipContext();
    if (!context.clip || !context.current()) return;
    const revision = ++dropRevision;
    const current = () => revision === dropRevision && context.current();
    const name = file?.name || 'Original recording';
    state.decoding = true;
    renderFooterButtons();
    setStatus(`Loading ${name}…`);
    try {
      let bytes;
      if (file) {
        bytes = await decodeDroppedAudioFile(file);
      } else {
        const url = `/api/audio/wav?game_rel=${encodeURIComponent(context.clip.game_rel)}&version=original`;
        const result = await fetchApi(url, {}, context.project);
        if (!result.ok) throw new Error((await result.json()).error || 'Could not read original audio.');
        bytes = new Uint8Array(await result.arrayBuffer());
      }
      if (!current()) return;
      stopPlayback();
      cancelMix();
      state.pendingWavBytes = bytes;
      state.pendingFileName = name;
      state.dsp.mute = mute;
      if (!file) state.dsp = {...DEFAULT_DSP, match_lufs: false, fade_out_ms: 0, mute};
      if (!context.clip.original_wave) state.dsp.match_lufs = false;
      state.version = 'edited';
      startMixHistory(state.dsp);
      setStatus('Preview only. Save edit applies this mix to the project.');
      renderStage();
      queueMix(0);
    } catch (err) {
      if (!current()) return;
      setStatus(`Could not load ${name}: ${err.message}`);
      notify(state.statusText, 'warning', 5000);
    } finally {
      if (current()) {
        state.decoding = false;
        renderFooterButtons();
        updateTransportReadout();
      }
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
      updateFilters();
      renderFooterButtons();
      requestResults();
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
    state.bankErrors.delete(bankRel);
    renderBrowser();
    try {
      const res = await fetchApi(`/api/audio/bank?bank_rel=${encodeURIComponent(bankRel)}`, {}, project);
      const data = await res.json();
      if (!current()) return;
      if (!res.ok || !data.ok) throw new Error(data.error || 'Could not read SoundBank.');
      state.clipsByBank[bankRel] = data.clips || [];
    } catch (err) {
      if (current()) state.bankErrors.set(bankRel, err.message);
      if (current() && reportError()) setStatus(err.message);
    } finally {
      if (current()) {
        state.loadingBanks.delete(bankRel);
        renderBrowser();
      }
    }
  }

  async function selectClip(gameRel, {autoplay = false, row = null} = {}) {
    if (!gameRel) return;
    if (gameRel === state.clip?.game_rel && state.project === window.atelierProject?.() && dlg?.open &&
        (state.pendingWavBytes || dirtyMix())) {
      focusSelectedClip();
      if (autoplay && activeAudioUrl()) void togglePlay();
      return state.clip;
    }
    const project = syncProject();
    const revision = ++clipRevision;
    const current = () => revision === clipRevision && project === window.atelierProject?.();
    dlg?.querySelector('.as-save-pulse')?.remove();
    stopPlayback();
    clearSkimBlobCache();
    parkDraft();
    clearReplacement();
    state.selectedGameRel = gameRel;
    state.clip = null;
    state.loadingClip = true;
    state.subEditorOpen = false;
    state.subSearchOpen = false;
    state.subSearchHits = [];
    focusSelectedClip();
    for (const button of dlg.querySelectorAll('#as-browser-list [data-audio-clip]')) {
      if (button.dataset.audioClip === gameRel) button.setAttribute('aria-current', 'true');
      else button.removeAttribute('aria-current');
    }
    renderStage(row);
    try {
      const res = await fetchApi(`/api/audio/clip?game_rel=${encodeURIComponent(gameRel)}`, {}, project);
      const data = await res.json();
      if (!current()) return;
      if (!res.ok || !data.ok) throw new Error(data.error || 'Could not inspect audio clip.');
      const draft = state.drafts.get(data.game_rel);
      row ||= draft?.row;
      if (data.kind === 'stream' && row?.game_rel === data.game_rel && row.bank_stem) {
        for (const field of ['group_label', 'bank_stem', 'event_names', 'voice_category']) {
          if (row[field]) data[field] = row[field];
        }
        data.event ||= row.event_names?.[0];
        data.label ||= row.label;
        if (!data.subtitle && row.subtitle_source === 'hero_voice') {
          data.subtitle = row.subtitle;
          data.subtitle_source = row.subtitle_source;
        }
      }
      state.clip = data;
      state.selectedGameRel = data.game_rel || gameRel;
      state.dsp = { ...DEFAULT_DSP, ...(data.dsp || {}) };
      state.version = data.edited ? 'edited' : 'original';
      startMixHistory(state.dsp, draft?.history);
      if (draft) {
        state.drafts.delete(data.game_rel);
        state.pendingWavBytes = draft.bytes;
        state.pendingFileName = draft.name;
        state.dsp = draft.dsp;
        state.version = 'edited';
        setStatus('Preview restored. Save the edit to apply it to this project.');
        queueMix(0);
      } else setStatus(
        data.edited
          ? 'Applied to project. Review Mod tray inclusion before export.'
          : 'Use the arrow keys to browse clips and Space to play or pause.',
      );
      return data;
    } catch (err) {
      if (current()) setStatus(err.message);
    } finally {
      if (current()) {
        state.loadingClip = false;
        renderStage();
        if (autoplay && dlg.open && activeAudioUrl()) void togglePlay();
      }
    }
  }

  function pulseSavedClip() {
    if (!dlg?.open || document.documentElement.dataset.motionMode !== 'full' ||
        matchMedia('(prefers-reduced-motion: reduce), (forced-colors: active)').matches) return;
    const pulse = document.createElement('span');
    pulse.className = 'as-save-pulse';
    pulse.setAttribute('aria-hidden', 'true');
    const clear = () => pulse.remove();
    pulse.addEventListener('animationend', clear, {once: true});
    pulse.addEventListener('animationcancel', clear, {once: true});
    dlg.querySelector('#as-save-btn')?.append(pulse);
  }

  function flySavedClip(gameRel, project) {
    const motion = window.AtelierAssetHandoff;
    if (!dlg?.open || !motion?.enabled?.()) return;
    const fromEl = dlg.querySelector('#as-save-btn') || dlg.querySelector('#as-wave-card');
    const toEl = [dlg.querySelector('#as-cat-edited'), dlg.querySelector('#as-review'), dlg.querySelector('#as-status')]
      .find(el => el && motion.visiblePoint?.(el, {clip: [dlg]}));
    const from = fromEl && motion.visiblePoint?.(fromEl, {clip: [dlg]});
    const to = toEl && motion.visiblePoint?.(toEl, {clip: [dlg]});
    if (!from || !to || Math.hypot(to.x - from.x, to.y - from.y) < 12) return;
    motion.fly({
      piece: 'audio', from, to, host: dlg, destination: gameRel, targetEl: toEl,
      valid: () => {
        if (!dlg?.open || !toEl?.isConnected || project !== window.atelierProject?.()) return false;
        const pt = motion.visiblePoint?.(toEl, {clip: [dlg]});
        return !!pt && Math.hypot(pt.x - to.x, pt.y - to.y) <= 2;
      },
      observe: [dlg, toEl],
    });
  }

  async function saveCurrentClip() {
    const context = clipContext();
    const { clip, project, current, sameProject } = context;
    if (!clip || !sameProject() || state.saving || state.decoding) return;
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
    setStatus('Applying mix to project…');
    try {
      const payload = {
        game_rel: clip.game_rel,
        dsp: submittedDsp,
        label: clip.label_source === 'custom' ? clip.label : undefined,
        subtitle: clip.subtitle_source === 'custom' ? clip.subtitle : undefined,
      };
      const res = await fetchApi('/api/audio/save', {
        method: 'POST',
        body: mixBody(payload, submittedWav),
      }, project);
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error(data.error || 'Save failed.');
      const parked = state.drafts.get(clip.game_rel);
      if (parked && sameProject() && parked.bytes === submittedWav &&
          Object.keys(submittedDsp).every(key => parked.dsp[key] === submittedDsp[key])) {
        state.drafts.delete(clip.game_rel);
      }
      if (current()) {
        const newerReplacement = submittedDrop !== dropRevision || submittedWav !== state.pendingWavBytes;
        const newerMix = Object.keys(submittedDsp).some(key => submittedDsp[key] !== state.dsp[key]);
        if (!newerReplacement) {
          stopPlayback();
          clearReplacement();
        }
        state.clip = data.clip || {...state.clip, edited: true, edited_error: '',
          edited_wave: data.edited_wave, dsp: data.meta?.dsp || submittedDsp};
        if (!newerReplacement) {
          const baseline = {...DEFAULT_DSP, ...(state.clip.dsp || submittedDsp)};
          startMixHistory(baseline);
          if (newerMix) mixHistory?.record(state.dsp);
          else state.dsp = baseline;
        }
        state.version = 'edited';
        setStatus(newerReplacement || newerMix
          ? 'Submitted audio saved. Newer changes are still in the editor.'
          : 'Applied to project. Review your mod to export it.');
        renderStage();
        if (!newerReplacement && newerMix) queueMix();
        if (!newerReplacement && !newerMix) {
          pulseSavedClip();
          flySavedClip(clip.game_rel, project);
        }
      }
      if (sameProject()) notify('Audio edit applied to project', 'success');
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
      if (current()) {
        clearReplacement();
        state.clip = null;
        await selectClip(clip.game_rel);
      }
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
    if (sameProject()) await window.loadSidebar?.();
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
        label_source: sheetLabel ? 'sheet' : label ? 'custom' : '',
      };
      requestResults();
      // Update cached bank clip label/subtitle immediately so left pane stays in sync.
      const bankClips = state.clipsByBank[bankKey(clip)];
      const hit = bankClips?.find(c => c.game_rel === clip.game_rel);
      if (hit) Object.assign(hit, note);
      renderBrowser();
      if (current()) {
        Object.assign(state.clip, note);
        state.subEditorOpen = false;
        renderStage();
        dlg.querySelector('#as-edit-sub-btn').focus();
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
      notify(`Imported ${data.imported_count} subtitle entries from ${file.name}`, 'success');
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
  let audioRail;
  const compactAudio = () => dlg.querySelector('.as-workbench').clientWidth <= 675;

  function mountAudioTools() {
    const host = dlg.querySelector('.as-workbench');
    const controls = dlg.querySelector('#as-controls');
    const tools = [
      {key:'browse', label:'Browse', icon:'search', title:'Find a sound'},
      {key:'listen', label:'Listen', icon:'folder-audio', title:'Compare recordings',
        hint:'Switch between the original and your edit at the same point. Click the waveform to seek.'},
      {key:'mix', label:'Mix', icon:'sliders-horizontal', title:'Volume and timing',
        hint:'Listen to the changes before saving. Choose Edit original to start with the game recording.'},
      {key:'replace', label:'Replace', icon:'refresh-cw', title:'Replace recording',
        hint:'Choose a sound from your computer. Listen to it here before saving it to the mod.'},
      {key:'notes', label:'Notes', icon:'pencil', title:'Labels and subtitles',
        hint:'Use the dialogue to identify the clip, or give it a name for this project.'},
      {key:'file', label:'File', icon:'folder', title:'Audio files'},
    ];
    audioRail = window.AtelierViewerRail.mount(host, {
      label:'Audio tools', controls, tools, initial:'browse',
      onChange(key, previous) {
        if (previous === 'listen' && key !== previous) closeSkim();
        requestAnimationFrame(drawWaveform);
      },
    });
    window.AtelierViewerRail.bindHistory(dlg.querySelector('.editor-history'));
    new ResizeObserver(() => {
      if (dlg.open) drawWaveform();
    }).observe(dlg.querySelector('#as-stage'));
  }

  function showAudioControls(ready) {
    for (const button of dlg.querySelectorAll('.viewer-rail [data-tool]')) {
      button.hidden = !ready && !['browse','file'].includes(button.dataset.tool);
    }
    const active = audioRail.active;
    if (!ready && active !== 'file') audioRail.show('browse');
    else audioRail.show(active);
  }

  function focusSelectedClip() {
    if (compactAudio()) {
      audioRail.show('');
      dlg.querySelector('#as-stage').focus({preventScroll:true});
    }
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

          </div>
        </div>
        <div class="as-head-actions">
          <button type="button" class="sb-clear" id="as-close-btn" data-editor-close aria-label="Close Audio Studio"><i data-lucide="x" size="16"></i></button>
        </div>
      </header>
      <div class="as-workbench">
        <aside id="as-controls">
        <section class="as-browser" id="as-browser" data-tool-pane="browse" aria-label="SoundBank and voice line browser">
          <div class="as-browser-top">
            <div class="as-search-wrap">
              <i data-lucide="search" size="14"></i>
              <input id="as-search-input" type="search" placeholder="Search hero, bank, ID or subtitle…" aria-label="Search audio banks and subtitles" autocomplete="off" spellcheck="false" autofocus>
            </div>
            <details id="as-browse-filters" class="editor-disclosure">
            <summary>Filters <span id="as-filter-summary"></span></summary>
            <div class="as-cats" id="as-cats" role="group" aria-label="Audio categories">
              <button type="button" class="as-cat-pill" data-cat="all" aria-pressed="true">All</button>
              <button type="button" class="as-cat-pill" data-cat="hero" aria-pressed="false">Heroes</button>
              <button type="button" class="as-cat-pill" data-cat="ui" aria-pressed="false">UI &amp; Announcer</button>
              <button type="button" class="as-cat-pill" data-cat="music" aria-pressed="false">Music</button>
              <button type="button" class="as-cat-pill" data-cat="streams" aria-pressed="false">Streams</button>
              <button type="button" class="as-cat-pill" data-cat="sheet" aria-pressed="false" title="Browse clips with community spreadsheet labels">Sheet labels</button>
              <button type="button" class="as-cat-pill" data-cat="edited" aria-pressed="false" id="as-cat-edited">Edited</button>
            </div>
            <div class="as-filters">
              <label>Hero<select id="as-hero" aria-label="Filter by hero"><option value="">All heroes</option></select></label>
              <label>Bank<select id="as-type" aria-label="Filter by bank type"><option value="">All banks</option></select></label>
              <label>Language
              <select id="as-language-select" aria-label="Audio language">
                <option value="english">English</option>
                <option value="all">All languages</option>
              </select></label>
            </div>
            </details>
          </div>
          <div class="as-browser-list" id="as-browser-list"></div>
          <div class="as-browser-foot">
            <label class="as-autoplay" title="Play the selected clip, including when you move with the arrow keys">
              <input type="checkbox" id="as-autoplay"> Autoplay
            </label>
            <button type="button" class="btn as-subtle-btn" id="as-drafts" hidden title="Return to the next unsaved clip in this project"></button>
          </div>
        </section>
        <div id="as-clip-controls"></div>
        <div data-tool-pane="listen" id="as-listen-options"></div>
        <section data-tool-pane="file" id="as-file-tools">
          <span class="as-tool-pill" id="as-tool-pill"><span class="as-tool-dot" aria-hidden="true"></span><span id="as-tool-label">Checking audio tools…</span></span>
          <button type="button" class="btn as-subtle-btn" id="as-audio-mod-tools" aria-label="Audio mod tools" title="Audio mod tools"><i data-lucide="wrench" size="14"></i><span>Audio mod tools</span></button>
          <button type="button" class="editor-action" id="as-refresh-btn"><i data-lucide="refresh-cw"></i>Refresh audio catalogue and sheet labels</button>
            <button type="button" class="btn as-subtle-btn" id="as-import-subs-btn" title="Import a JSON, CSV or TSV subtitle mapping sheet"><i data-lucide="folder-open" size="13"></i> Import subtitles</button>
            <input type="file" id="as-import-subs-input" accept=".json,.csv,.tsv,.txt" hidden>
        </section>
        </aside>
        <section class="as-stage" id="as-stage" aria-label="Audio preview" tabindex="-1"></section>
      </div>
      <footer class="as-foot">
        <span class="as-status" id="as-status" role="status"></span>
        <div class="as-foot-actions" role="group" aria-label="Clip actions">
          <details class="editor-history">
            <summary>Edit</summary>
            <div>
          <button type="button" class="btn" id="as-undo" disabled aria-label="Undo" title="Undo mix change (Ctrl+Z)" aria-keyshortcuts="Control+Z Meta+Z">Undo</button>
          <button type="button" class="btn" id="as-redo" disabled aria-label="Redo" title="Redo mix change (Ctrl+Shift+Z)" aria-keyshortcuts="Control+Shift+Z Meta+Shift+Z">Redo</button>
          <button type="button" class="btn" id="as-reset-btn" hidden><i data-lucide="rotate-ccw" size="13"></i> Reset to original</button>
            </div>
          </details>
          <button type="button" class="btn" id="as-review" hidden>Review mod</button>
          <button type="button" class="btn primary" id="as-save-btn" disabled><i data-lucide="save" size="13"></i> Save edit</button>
        </div>
      </footer>
    `;
    document.body.append(dlg);

    dlg.querySelector('#as-audio-mod-tools').addEventListener('click', () => {
      stopPlayback();
      window.AtelierAudioTools.open(state.clip);
    });

    dlg.querySelector('#as-close-btn').addEventListener('click', close);
    dlg.querySelector('#as-refresh-btn').addEventListener('click', e => loadSheetLabels(e.currentTarget));
    dlg.querySelector('#as-drafts').addEventListener('click', () => {
      const [next] = state.drafts.keys();
      if (next) void selectClip(next);
    });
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
      filterChanged();
      if (state.query.trim()) void loadSheetClips();
    });
    dlg.querySelector('#as-autoplay').addEventListener('change', e => { state.autoplay = e.target.checked; });
    dlg.querySelector('#as-hero').addEventListener('change', e => {
      const hero = e.target.value;
      if (hero && !['all', 'hero'].includes(state.category)) setCategory('all');
      state.hero = e.target.value = hero;
      filterChanged();
    });
    dlg.querySelector('#as-type').addEventListener('change', e => {
      const type = e.target.value;
      if (type && !['all', 'hero'].includes(state.category)) setCategory('all');
      state.type = e.target.value = type;
      filterChanged();
    });
    dlg.querySelector('#as-browser-list').addEventListener('keydown', e => {
      if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
      const rows = [...dlg.querySelectorAll('#as-browser-list .as-clip-row, #as-browser-list .as-bank-btn')];
      const idx = rows.indexOf(e.target.closest('button'));
      if (idx < 0) return;
      const next = rows[idx + (e.key === 'ArrowDown' ? 1 : -1)];
      if (next) {
        e.preventDefault();
        next.focus();
        if (state.autoplay && next.dataset.audioClip) next.click();
      }
    });
    dlg.querySelector('.as-browser-top').addEventListener('click', e => {
      const btn = e.target.closest('.as-cat-pill');
      if (!btn) return;
      const category = btn.dataset.cat === 'sheet' && state.category === 'sheet' ? 'all' : btn.dataset.cat;
      setCategory(category);
      filterChanged();
      if (category === 'sheet') void loadSheetClips();
    });
    dlg.querySelector('#as-language-select').addEventListener('change', e => setLanguage(e.target.value));
    dlg.querySelector('#as-review').addEventListener('click', async () => {
      const project = state.project;
      await window.loadSidebar?.();
      if (project !== window.atelierProject?.() || !dlg.open || dlg.querySelector('#as-review').disabled) return;
      close();
      window.doInstallMod?.();
    });
    dlg.querySelector('#as-save-btn').addEventListener('click', saveCurrentClip);
    dlg.querySelector('#as-reset-btn').addEventListener('click', resetCurrentClip);

    dlg.addEventListener('cancel', e => {
      e.preventDefault();
      if (!closeSkim(true)) close();
    });
    dlg.addEventListener('click', e => {
      if (e.target === dlg) close();
    });
    dlg.querySelector('#as-undo').addEventListener('click', () => stepMixHistory('undo'));
    dlg.querySelector('#as-redo').addEventListener('click', () => stepMixHistory('redo'));
    dlg.addEventListener('keydown', e => {
      if (e.key === 'Escape' && !e.defaultPrevented) {
        const note = e.target.closest('.as-subtitle-editor, #as-edit-sub-btn');
        const search = e.target.closest('.as-sub-search-drawer, #as-find-sub-btn');
        if ((note && state.subEditorOpen) || (search && state.subSearchOpen)) {
          e.preventDefault(); e.stopPropagation();
          if (note) dlg.querySelector('#as-cancel-sub-btn').click();
          else dlg.querySelector('#as-find-sub-btn').click();
          return;
        }
        if (closeSkim(true)) { e.preventDefault(); e.stopPropagation(); return; }
      }
      if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.defaultPrevented &&
          !e.target.closest('textarea, input:not([type=range]):not([type=checkbox]), [contenteditable], .as-browser')) {
        const key = e.key.toLowerCase();
        if ((key === 'z' || key === 'y') && stepMixHistory(key === 'y' || e.shiftKey ? 'redo' : 'undo')) {
          e.preventDefault(); e.stopPropagation(); return;
        }
      }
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
    window.addEventListener('blur', () => closeSkim());
    window.addEventListener('pagehide', () => { closeSkim(); clearSkimBlobCache(); });
    document.addEventListener('visibilitychange', () => { if (document.hidden) closeSkim(); });
    mountAudioTools();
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
    btn.title = [clip.subtitle, labelContext(clip)].filter(Boolean).join('\n');
    if (isSelected) btn.setAttribute('aria-current', 'true');
    const top = document.createElement('span');
    top.className = 'as-clip-row-top';
    if (clip.edited) {
      const dot = document.createElement('span');
      dot.className = 'as-edited-dot';
      dot.title = 'Edited in this project';
      top.append(dot);
    }
    const verified = clip.subtitle_source === 'hero_voice';
    const quoteAsTitle = verified && clip.subtitle && !clip.label_source;
    const title = document.createElement('span');
    title.className = 'as-clip-title' + (quoteAsTitle ? ' is-quote' : '');
    title.textContent = quoteAsTitle
      ? `“${clip.subtitle}”`
      : (clip.label || `Clip #${clip.media_id}`);
    top.append(title);
    btn.append(top);
    if (!quoteAsTitle && clip.subtitle) {
      const quote = document.createElement('span');
      quote.className = 'as-clip-title is-quote';
      quote.textContent = verified ? `“${clip.subtitle}”` : `Note · ${clip.subtitle}`;
      btn.append(quote);
    }

    const sub = document.createElement('span');
    sub.className = 'as-clip-sub';
    const metaBits = [`#${clip.media_id}`];
    if (clip.edited) metaBits.unshift('Edited');
    if (clip.kind === 'stream') metaBits.push('Stream');
    if (showSource && clip.group_label) metaBits.unshift(clip.group_label);
    if (readableCategory(clip)) metaBits.push(readableCategory(clip));
    if (clip.locale && (showSource || state.language === 'all')) metaBits.push(clip.locale);
    if (clip.duration) metaBits.push(`${Number(clip.duration).toFixed(2)}s`);
    if (showSource && clip.bank_stem) metaBits.push(clip.bank_stem);
    sub.textContent = metaBits.join(' · ');

    btn.append(sub);
    btn.addEventListener('click', () => selectClip(clip.game_rel, {autoplay: state.autoplay, row: clip}));
    btn.addEventListener('keydown', e => {
      if (e.code !== 'Space') return;
      e.preventDefault();
      if (clip.game_rel === state.clip?.game_rel) void togglePlay();
      else void selectClip(clip.game_rel, {autoplay: true, row: clip});
    });
    return btn;
  }

  function renderBrowser() {
    if (!dlg) return;
    const list = dlg.querySelector('#as-browser-list');
    const label = id => dlg.querySelector('#as-' + id)?.selectedOptions?.[0]?.textContent;
    dlg.querySelector('#as-filter-summary').textContent = [
      state.category !== 'all' && dlg.querySelector('.as-cat-pill[aria-pressed=true]')?.textContent,
      state.hero && label('hero'), state.type && label('type'), label('language-select'),
    ].filter(Boolean).join(' · ');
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
    if (category !== 'hero') {
      state.hero = '';
      dlg.querySelector('#as-hero').value = '';
    }
    state.type = '';
    dlg.querySelector('#as-type').value = '';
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
    filterChanged();
  }

  function matchesLanguage(item) {
    return state.language === 'all' || !item.locale || item.locale === state.language || state.language === 'english' && /^English(?:\s*\([a-z]{2}\))?$/i.test(item.locale.trim());
  }

  function matchingBanks() {
    const banks = (state.catalog?.banks || []).filter(bank => matchesLanguage(bank)
      && (!state.hero || bank.hero_id === state.hero) && (!state.type || bank.bank_type === state.type));
    return filterBanks(banks, state.query, state.category, state.clipsByBank);
  }

  function updateFilters() {
    const banks = state.catalog.banks || [];
    const options = (id, entries, value, fixed = 1) => {
      const select = dlg.querySelector(id);
      select.options.length = fixed;
      for (const [key, label] of entries) select.add(new Option(label, key));
      select.value = value;
      if (select.selectedIndex === -1) select.selectedIndex = 0;
      return select.value;
    };
    const heroes = new Map(banks.filter(b => b.hero_id).map(b =>
      [b.hero_id, (b.group_label || b.hero_id).split(' · ')[0]]));
    const types = new Set(banks.map(b => b.bank_type).filter(Boolean));
    state.hero = options('#as-hero', [...heroes].sort((a,b) => a[1].localeCompare(b[1])), state.hero);
    state.type = options('#as-type', [...types].sort().map(t => [t,t]), state.type);
    state.language = options('#as-language-select', (state.catalog.languages || [])
      .filter(name => !/^English/i.test(name)).map(name => [name, name.split('(')[0].trim()]), state.language, 2);
  }

  function filterChanged() {
    state.visibleBanks = BANK_PAGE_SIZE;
    state.visibleSheetClips = SHEET_PAGE_SIZE;
    state.visibleClips.clear();
    dlg.querySelector('#as-browser-list').scrollTop = 0;
    requestResults();
    renderBrowser();
  }

  function requestResults() {
    browseRequest?.abort();
    state.remoteStreams = state.matches = null;
    if (!dlg?.open || state.catalog?.stream_count == null || ['sheet', 'edited'].includes(state.category)) return;
    const controller = browseRequest = new AbortController();
    if (!state.type && !state.hero) {
      state.remoteStreams = {clips: [], total: 0, loading: true, skipped: 0};
    }
    const query = state.query.trim();
    const exactBank = query && matchingBanks().some(bank => bank.stem?.toLowerCase() === query.toLowerCase());
    if (query.length >= 2 && state.category !== 'streams' && !exactBank) {
      state.matches = {clips: [], next: '0.0', loading: true, skipped: 0};
    }
    setTimeout(() => {
      if (controller.signal.aborted) return;
      if (state.remoteStreams) void requestPage('streams', controller);
      if (state.matches) void requestPage('search', controller);
    }, query ? 220 : 0);
  }

  async function requestPage(kind, controller) {
    const project = state.project;
    const results = kind === 'search' ? state.matches : state.remoteStreams;
    if (!results || controller.signal.aborted || results.pending) return;
    results.loading = results.pending = true;
    results.error = '';
    const params = new URLSearchParams({q: state.query, language: state.language,
      category: state.category === 'streams' ? 'all' : state.category, hero: state.hero, type: state.type});
    const initial = results.clips.length;
    const active = () => !controller.signal.aborted && project === window.atelierProject?.() && dlg?.open;
    try {
      do {
        if (kind === 'search') params.set('cursor', results.next);
        else params.set('offset', results.clips.length);
        const res = await fetchApi(`/api/audio/${kind}?${params}`, {signal: controller.signal}, project);
        const data = await res.json();
        if (!active()) return;
        if (!res.ok || !data.ok) throw new Error(data.error || 'Could not search audio.');
        if (data.catalogue_id !== catalogueId) throw new Error('Game files changed. Refresh the catalogue.');
        results.clips.push(...data.clips);
        results.total = data.total;
        results.next = data.next;
        results.searched = data.searched;
        results.skipped += data.skipped || 0;
        if (data.clips.length) renderBrowser();
        else {
          const progress = dlg.querySelector('#as-search-progress');
          if (progress) progress.textContent = searchProgress();
        }
      } while (results.next && results.clips.length - initial < CLIP_PAGE_SIZE && active());
    } catch (error) {
      if (active()) results.error = error.message;
    } finally {
      results.loading = results.pending = false;
      if (active()) {
        renderBrowser();
        if (initial && results.clips[initial]) focusClip(results.clips[initial].game_rel);
      }
    }
  }

  function searchProgress() {
    const hits = state.matches;
    if (!hits?.loading) return '';
    return hits.searched ? `Searching banks · ${hits.searched} of ${hits.total}` : 'Searching all matching banks…';
  }

  function addMore(parent, title, action) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'btn as-more-banks';
    button.textContent = title;
    button.addEventListener('click', action);
    parent.append(button);
  }

  function focusClip(rel) {
    dlg.querySelector(`[data-audio-clip="${CSS.escape(rel)}"]`)?.focus();
  }

  function renderResults(list) {
    const section = document.createDocumentFragment();
    const hits = state.matches;
    const visible = new Set(Array.from(list.querySelectorAll('[data-audio-clip]'), row => row.dataset.audioClip));
    const rows = hits?.clips.filter(c => !visible.has(c.game_rel)) || [];
    if (rows.length) {
      const heading = document.createElement('div');
      heading.className = 'as-group-label';
      heading.textContent = `Matching clips (${rows.length})`;
      section.append(heading);
      const edited = new Set(state.catalog.edited_rels);
      for (const clip of rows) {
        section.append(renderClipRow({...clip, edited: edited.has(clip.game_rel)}, clip.game_rel === state.selectedGameRel, true));
      }
    }
    if (hits?.next && !hits.loading && !hits.error) addMore(section, 'Show more matching clips', () => requestPage('search', browseRequest));
    const status = hits?.error || state.remoteStreams?.error || searchProgress() ||
      (hits?.skipped ? `Incomplete results · ${hits.skipped} banks could not be fully read.` :
        state.remoteStreams?.loading && !list.children.length ? 'Finding streams…' : '');
    if (status) {
      const label = document.createElement('div');
      label.className = 'as-progress';
      label.id = 'as-search-progress';
      label.setAttribute('role', 'status');
      label.textContent = status;
      section.append(label);
      if (hits?.error || state.remoteStreams?.error) addMore(section, 'Retry search', filterChanged);
    }
    if (!section.childNodes.length) return false;
    list.prepend(section);
    return true;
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
      if (state.hero || state.type) {
        const bank = state.catalog.banks.find(b => bankKey(b) === clip.game_rel.split('/')[2]);
        if (!bank || (state.hero && bank.hero_id !== state.hero) || (state.type && bank.bank_type !== state.type)) return false;
      }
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
    const showStatus = browsing ? !matches.length || results?.skipped_banks : !list.childNodes.length && (sheetClipTask || state.sheetError);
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
      const edited = filterClips(editedItems.filter(item => matchesLanguage(item)
        && (!state.hero || item.hero_id === state.hero) && (!state.type || item.bank_type === state.type)), state.query);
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
        list.append(renderClipRow({ ...item, edited: true }, item.game_rel === state.selectedGameRel, true));
      }
      renderSheetClips(list);
      return;
    }

    const banks = matchingBanks();
    const streams = state.remoteStreams?.clips || (state.catalog.streams || []).filter(s => {
      if (!matchesLanguage(s)) return false;
      if (!['all', 'streams'].includes(state.category) && s.category !== state.category) return false;
      if (!state.query.trim()) return true;
      const hay = [s.media_id, s.group_label, s.label, s.locale, s.source_folder || s.pak_entry].join(' ').toLowerCase();
      return state.query.trim().toLowerCase().split(/\s+/).every(t => hay.includes(t));
    });

    if (!banks.length && !streams.length) {
      const matched = renderResults(list);
      if (renderSheetClips(list) || matched) return;
      const empty = document.createElement('div');
      empty.className = 'as-browser-empty';
      empty.textContent = state.catalog.banks?.length || state.catalog.stream_count || state.catalog.streams?.length
        ? 'No sounds match these filters.'
        : state.catalog.warnings?.[0] || 'No SoundBanks found. Check your game Paks folder in Settings.';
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
        [bank.bank_type, bank.locale, bank.stem, clips ? `${clips.length} clips` : '']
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
            msg.textContent = state.bankErrors.get(id) || (clips?.length ? 'No clips match this search.' : 'No playable clips in this bank.');
            if (state.bankErrors.has(id)) {
              const retry = document.createElement('button');
              retry.type = 'button';
              retry.className = 'btn';
              retry.textContent = 'Try again';
              retry.onclick = () => loadBankClips(id);
              msg.append(retry);
            }
            body.append(msg);
          } else {
            const limit = state.visibleClips.get(id) || CLIP_PAGE_SIZE;
            for (const clip of visibleClips.slice(0, limit)) {
              body.append(renderClipRow(
                { ...clip, edited: clip.edited || editedSet.has(clip.game_rel) },
                clip.game_rel === state.selectedGameRel,
              ));
            }
            if (visibleClips.length > limit) {
              addMore(body, `Show ${Math.min(visibleClips.length - limit, CLIP_PAGE_SIZE)} more clips`, () => {
                state.visibleClips.set(id, limit + CLIP_PAGE_SIZE);
                renderBrowser();
                focusClip(visibleClips[limit].game_rel);
              });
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
      const count = state.remoteStreams?.total || streams.length;
      head.textContent = `Streamed audio (${count})`;
      list.append(head);
      for (const s of streams) {
        list.append(renderClipRow({...s, label: s.label || `${s.group_label} · #${s.media_id}`,
          edited: editedSet.has(s.game_rel)}, s.game_rel === state.selectedGameRel));
      }
      if (count > streams.length) {
        addMore(list, 'Show more streams', () => requestPage('streams', browseRequest));
      }
    }
    renderResults(list);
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
    const drafts = dlg.querySelector('#as-drafts');
    drafts.hidden = !state.drafts.size;
    drafts.textContent = `Drafts (${state.drafts.size})`;
    const busy = !state.clip || state.loadingClip || state.saving || state.decoding;
    dlg.querySelector('#as-undo').disabled = busy || !mixHistory?.canUndo();
    dlg.querySelector('#as-redo').disabled = busy || !mixHistory?.canRedo();
    const canSave = !!(state.clip && !state.saving && (state.pendingWavBytes || state.clip.edited));
    if (saveBtn) saveBtn.disabled = !canSave || state.decoding || !!state.mixError;
    const review = dlg.querySelector('#as-review');
    if (review) {
      review.hidden = !state.catalog?.edited_count;
      review.disabled = state.saving || state.decoding || !!state.pendingWavBytes || dirtyMix();
      const reviewReady = !review.hidden && !state.pendingWavBytes && !dirtyMix();
      review.classList.toggle('primary', reviewReady);
      saveBtn.classList.toggle('primary', !reviewReady);
    }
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

  async function extractOriginal(button, clip) {
    const {project, current} = clipContext();
    const format = button.dataset.format;
    button.disabled = true;
    try {
      const result = await fetchApi(`/api/audio/extract?game_rel=${encodeURIComponent(clip.game_rel)}&format=${format}`, {}, project);
      if (!result.ok) throw new Error((await result.json()).error || 'Could not extract this recording.');
      const blob = await result.blob();
      if (!current() || !dlg.open) return;
      const link = document.createElement('a');
      link.download = result.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1] ||
        `${clip.media_id}.${format}`;
      link.href = URL.createObjectURL(blob);
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    } catch (error) {
      if (current()) setStatus(error.message);
    } finally { button.disabled = false; }
  }

  // The player owns its listeners once. Clip, mix and note refreshes only replace its siblings.
  function createWaveCard() {
    const waveCard = document.createElement('section');
    waveCard.className = 'as-wave-card';
    waveCard.setAttribute('aria-label', 'Audio waveform preview');
    waveCard.innerHTML = `
      <div class="as-wave-canvas-wrap" id="as-wave-wrap" role="slider" aria-label="Playback position"
           aria-valuemin="0" aria-valuemax="100" aria-valuenow="0" aria-disabled="true" tabindex="-1"
           title="Click, drag or use the arrow keys to seek">
        <canvas id="as-wave-canvas" aria-hidden="true"></canvas>
        <span id="as-skim-marker" class="as-skim-marker" aria-hidden="true" hidden>
          <span class="as-skim-slice"></span>
          <span class="as-skim-pill"></span>
        </span>
      </div>
      <div id="as-skim-controls" class="as-skim-controls" hidden>
        <label for="as-skim-range">Skim position</label>
        <input id="as-skim-range" type="range" min="0" max="100" value="0" aria-describedby="as-skim-hint">
        <output for="as-skim-range" aria-live="off"></output>
        <small id="as-skim-hint">Preview only. The playback position stays put.</small>
      </div>
      <span class="as-wave-loading" role="status" hidden><span class="spinner" aria-hidden="true"></span>Loading waveform and subtitle…</span>
      <div class="as-transport">
        <div class="as-transport-left">
          <button type="button" class="as-play-btn" id="as-play-btn" title="Play or pause (Space)" aria-describedby="as-wave-notice">${PLAY_SVG}<span>Play</span></button>
          <button type="button" class="btn" id="as-loop-btn" aria-pressed="${state.loop}" title="Loop playback"><i data-lucide="refresh-cw" size="13"></i> Loop</button>
          <button type="button" class="btn" id="as-skim-btn" aria-label="Skim audio" aria-pressed="false"
            aria-controls="as-skim-controls" title="Preview another moment without moving the playback position" disabled>Skim</button>
          <span class="as-time" id="as-time">0:00.00 / 0:00.00</span>
        </div>
        <span class="as-lufs-readout" id="as-lufs-readout"></span>
      </div>
      <div id="as-wave-notice" class="as-wave-notice" role="status" aria-atomic="true"></div>
    `;

    waveCard.querySelector('#as-play-btn').addEventListener('click', togglePlay);
    waveCard.querySelector('#as-skim-btn').addEventListener('click', e => openSkim(e.currentTarget));
    const skimRange = waveCard.querySelector('#as-skim-range');
    skimRange.addEventListener('input', e => skimAt(Number(e.target.value) / 100));
    skimRange.addEventListener('blur', () => stopSkimSample());
    waveCard.querySelector('#as-loop-btn').addEventListener('click', e => {
      state.loop = !state.loop;
      e.currentTarget.setAttribute('aria-pressed', String(state.loop));
      if (audioEl) audioEl.loop = state.loop;
    });
    const wrap = waveCard.querySelector('#as-wave-wrap');
    const pointerFraction = e => {
      const r = wrap.getBoundingClientRect();
      return (e.clientX - r.left - WAVE_INSET) / Math.max(1, r.width - WAVE_INSET * 2);
    };
    const seekPointer = e => seekToFraction(pointerFraction(e));
    wrap.addEventListener('pointerdown', e => {
      if (!e.isPrimary || e.button !== 0 || wrap.dataset.seekAvailable !== 'true') return;
      stopSkimSample();
      wrap.setPointerCapture(e.pointerId);
      const r = wrap.getBoundingClientRect();
      const frac = (e.clientX - r.left - WAVE_INSET) / Math.max(1, r.width - WAVE_INSET * 2);
      seekToFraction(frac);
      popSeekPoint(wrap, frac, e.clientY - r.top);
    });
    wrap.addEventListener('pointermove', e => {
      if (wrap.hasPointerCapture(e.pointerId)) seekPointer(e);
      else if (skim && e.pointerType !== 'touch' && e.buttons === 0) {
        pendingSkimFraction = pointerFraction(e);
        if (!skimMoveFrame) {
          skimMoveFrame = requestAnimationFrame(() => {
            const next = pendingSkimFraction;
            skimMoveFrame = 0; pendingSkimFraction = null;
            if (next != null) skimAt(next);
          });
        }
      }
    });
    wrap.addEventListener('pointerleave', () => stopSkimSample());
    wrap.addEventListener('pointercancel', () => stopSkimSample());
    wrap.addEventListener('keydown', e => {
      if (e.altKey || e.ctrlKey || e.metaKey || wrap.dataset.seekAvailable !== 'true') return;
      if (e.key.toLowerCase() === 'c' && !e.repeat && !e.shiftKey) {
        const target = dlg.querySelector(state.version === 'original' ? '#as-ver-edit' : '#as-ver-orig');
        if (target && !target.disabled) {
          e.preventDefault(); target.click(); wrap.focus({preventScroll:true});
        }
        return;
      }
      const dur = auditionDuration();
      if (!dur) return;
      const current = auditionPosition() / dur;
      const target = {
        ArrowLeft: current - .01, ArrowDown: current - .01,
        ArrowRight: current + .01, ArrowUp: current + .01,
        PageDown: current - .1, PageUp: current + .1, Home: 0, End: 1,
      }[e.key];
      if (target === undefined) return;
      e.preventDefault();
      seekToFraction(target);
    });
    dlg.querySelector('#as-listen-options').replaceChildren(
      waveCard.querySelector('#as-loop-btn'), waveCard.querySelector('#as-skim-btn'));
    return waveCard;
  }

  function renderStage(pendingRow = null) {
    if (!dlg) return;
    const stage = dlg.querySelector('#as-stage');
    const clipControls = dlg.querySelector('#as-clip-controls');
    clipControls.replaceChildren();
    function panel(key, ...parts) {
      const section = document.createElement('div');
      section.dataset.toolPane = key;
      section.append(...parts);
      clipControls.append(section);
    }
    auditionDetent?.destroy();
    auditionDetent = null;
    renderFooterButtons();

    if (!state.loadingClip && !state.clip) {
      dlg.querySelector('#as-listen-options').replaceChildren();
      showAudioControls(false);
      stage.replaceChildren();
      const box = document.createElement('div');
      box.className = 'as-empty-stage';
      box.dataset.emptyArt = 'audio';
      box.innerHTML = `
        <i data-lucide="folder-audio" size="40"></i>
        <h3>Choose a sound to preview</h3>
        <p>Open a bank or search for a character, line of dialogue or media ID.</p>
        <button type="button" class="btn" id="as-find-clip">Browse sounds</button>
      `;
      box.querySelector('button').addEventListener('click', () => {
        audioRail.show('browse');
        dlg.querySelector('#as-search-input').focus();
      });
      stage.append(box);
      if (window.lucide) window.lucide.createIcons({ nodes: [box] });
      return;
    }

    const waveCard = stage.querySelector('.as-wave-card') || createWaveCard();
    for (const child of [...stage.children]) if (child !== waveCard) child.remove();
    if (!waveCard.isConnected) stage.append(waveCard);
    const wasLoading = waveCard.getAttribute('aria-busy') === 'true';
    waveCard.setAttribute('aria-busy', String(state.loadingClip));
    waveCard.querySelector('.as-wave-loading').hidden = !state.loadingClip;
    if (state.loadingClip) {
      const heading = document.createElement('div');
      heading.className = 'as-clip-head';
      const label = document.createElement('span');
      label.className = 'as-pending-name';
      if (pendingRow) displayClipHeading(label, pendingRow);
      else label.textContent = 'Loading clip…';
      heading.append(label);
      stage.prepend(heading);
      stage.scrollTop = 0;
      syncWaveNotice();
      dlg.querySelector('#as-lufs-readout').textContent = '';
      window.AtelierIcons?.createIcons({nodes:[waveCard]});
      if (audioRail.active && !['browse','file'].includes(audioRail.active)) {
        panel(audioRail.active, 'Loading recording…');
        audioRail.show(audioRail.active);
      }
      updateTransportReadout();
      drawWaveform();
      return;
    }
    const clip = state.clip;
    const hasEdited = !!(clip.edited || state.pendingWavBytes);
    const wem = clip.wem || {};

    // 1. Clip Header + Original/Edited A/B Toggle
    const head = document.createElement('div');
    head.className = 'as-clip-head';
    head.innerHTML = `
      <h3 class="as-clip-heading"></h3>
      <span id="as-source-name"></span>
      <div class="as-ab-segment" role="group" aria-label="Audio preview source" title="Compare recordings (C)">
        <button type="button" id="as-ver-orig" aria-pressed="${state.version === 'original'}">Original</button>
        <button type="button" id="as-ver-edit" aria-pressed="${state.version === 'edited'}" ${hasEdited ? '' : 'disabled'}>Edited</button>
      </div>
    `;
    const details = document.createElement('div');
    details.className = 'as-clip-details';
    details.innerHTML = '<div class="as-clip-crumb"></div><div class="as-specs"></div><div class="as-edit-state" role="status"></div>';
    details.querySelector('.as-clip-crumb').textContent =
      [clip.kind === 'bank' ? 'SoundBank: ' + (clip.bank_stem || clip.group_label || 'Unknown') : 'Streamed audio',
        showVoiceName(clip) ? clip.event :
          clip.group_label === clip.bank_stem ? null : clip.group_label,
        clip.locale || clip.source_folder, `#${clip.media_id}`]
        .filter(Boolean).join(' · ');
    displayClipHeading(head.querySelector('.as-clip-heading'), clip);
    const specs = details.querySelector('.as-specs');
    const specList = [
      wem.codec || 'WEM',
      wem.sample_rate ? `${wem.sample_rate / 1000} kHz` : '',
      clip.kind === 'stream' ? 'Streamed' : '',
      wem.channels === 1 ? 'Mono' : wem.channels ? `${wem.channels} ch` : '',
      wem.duration ? `${Number(wem.duration).toFixed(2)}s` : '',
      showVoiceName(clip) ? '' : readableCategory(clip),
    ].filter(Boolean);
    for (const text of specList) {
      const chip = document.createElement('span');
      chip.className = 'as-spec-chip';
      chip.textContent = text;
      specs.append(chip);
    }
    window.AtelierCompare?.bind({original:head.querySelector('#as-ver-orig'), edited:head.querySelector('#as-ver-edit')});
    head.querySelector('#as-ver-orig').addEventListener('click', () => chooseAudition('original', 'as-ver-orig'));
    head.querySelector('#as-ver-edit').addEventListener('click', () => {
      if (hasEdited) chooseAudition('edited', 'as-ver-edit');
    });
    const editState = details.querySelector('.as-edit-state');
    const updateEditState = () => {
      const unsaved = dirtyMix();
      const mode = state.pendingFileName || unsaved ? 'draft' : clip.edited ? 'saved' : 'original';
      const label = state.pendingFileName === 'Original recording' ? 'Unsaved mix changes' : state.pendingFileName ? 'Unsaved replacement'
        : unsaved ? 'Unsaved mix changes' : clip.edited ? 'Applied to project' : 'No replacement';
      const clear = dlg.querySelector('#as-clear-file-btn');
      if (clear) clear.hidden = !state.pendingFileName && !unsaved;
      editState.dataset.state = mode;
      if (editState.textContent !== label) editState.textContent = label;
    };
    updateEditState();
    head.append(editState);
    const compare = head.querySelector('.as-ab-segment');
    panel('listen', compare);
    stage.prepend(head);
    auditionDetent = window.AtelierMotion?.detent?.attach?.(compare);

    const sources = document.createElement('div');
    sources.className = 'as-source-actions';
    sources.innerHTML = `
      <span>Extract original</span>
      <button type="button" class="btn as-subtle-btn" data-format="wav" aria-label="Extract original WAV">WAV</button>
      <button type="button" class="btn as-subtle-btn" data-format="wem" aria-label="Extract original WEM">WEM</button>
      <span class="as-source-spacer"></span>
      <button type="button" class="btn as-subtle-btn" id="as-use-original" title="Adjust the original recording without importing a file">Edit original</button>
      <button type="button" class="btn as-subtle-btn" id="as-mute" aria-pressed="${!!state.dsp.mute}">${state.dsp.mute ? 'Unmute' : 'Mute'}</button>`;
    for (const button of sources.querySelectorAll('[data-format]')) {
      button.addEventListener('click', () => extractOriginal(button, clip));
    }
    const useOriginal = sources.querySelector('#as-use-original');
    useOriginal.disabled = !clip.original_wave;
    useOriginal.addEventListener('click', () => handleDroppedFile(null));
    const mute = sources.querySelector('#as-mute');
    mute.disabled = !clip.original_wave && !hasEdited;
    mute.addEventListener('click', () => {
      if (!hasEdited) return handleDroppedFile(null, {mute: true});
      state.dsp.mute = !state.dsp.mute;
      mixHistory?.record(state.dsp);
      mute.setAttribute('aria-pressed', String(state.dsp.mute));
      mute.textContent = state.dsp.mute ? 'Unmute' : 'Mute';
      updateEditState();
      if (state.version !== 'edited') chooseAudition('edited', 'as-mute');
      queueMix(0);
    });
    const editActions = document.createElement('div');
    editActions.className = 'as-mix-actions';
    editActions.append(useOriginal, mute);

    // Replacement files are staged until Save edit.
    const drop = document.createElement('div');
    drop.className = 'as-dropzone' + (state.pendingFileName ? ' is-staged' : '');
    drop.setAttribute('role', 'button');
    drop.setAttribute('tabindex', '0');
    drop.innerHTML = `
      <div class="as-drop-copy">
        <span class="as-drop-title"></span>
        <span class="as-drop-hint">WAV, WEM, MP3, OGG, FLAC or M4A</span>
      </div>
      <div class="as-drop-actions">
        <button type="button" class="btn as-subtle-btn" id="as-clear-file-btn" title="Discard unsaved audio changes" ${state.pendingFileName || dirtyMix() ? '' : 'hidden'}>Clear</button>
        <span class="btn"><i data-lucide="arrow-up-from-line" size="13"></i> Choose file…</span>
      </div>
      <input type="file" id="as-file-input" accept="audio/*,.wav,.wem,.mp3,.ogg,.flac,.m4a" hidden>
    `;
    drop.querySelector('.as-drop-title').textContent = state.pendingFileName === 'Original recording'
      ? 'Editing the original recording' : state.pendingFileName
      ? `Replacement ready: ${state.pendingFileName} (drop another to swap)`
      : 'Drop a replacement recording here';
    const fileInput = drop.querySelector('#as-file-input');
    drop.querySelector('#as-clear-file-btn')?.addEventListener('click', e => {
      e.stopPropagation();
      stopPlayback();
      clearReplacement();
      state.version = clip.edited ? 'edited' : 'original';
      state.dsp = {...DEFAULT_DSP, ...clip.dsp};
      startMixHistory(state.dsp);
      setStatus('Unsaved audio changes cleared.');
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
    panel('replace', drop);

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
      <div class="as-advanced">
        <div class="as-advanced-grid">
          <label class="as-gain-row">
            <span class="as-gain-head"><span>Extra gain</span><output id="as-gain-out"></output></span>
            <input type="range" id="as-gain" min="-12" max="12" step="0.5">
          </label>
          <label class="as-field">Start at (seconds)<input type="number" id="as-trim-start" min="0" step="0.05"></label>
          <label class="as-field">End at (seconds, 0 for full length)<input type="number" id="as-trim-end" min="0" step="0.05"></label>
          <label class="as-field">Fade in (ms)<input type="number" id="as-fade-in" min="0" max="5000" step="10"></label>
          <label class="as-field">Fade out (ms)<input type="number" id="as-fade-out" min="0" max="5000" step="10"></label>
        </div>
      </div>
    `;
    const lufsChk = mix.querySelector('#as-match-lufs');
    const gainInput = mix.querySelector('#as-gain');
    const gainOut = mix.querySelector('#as-gain-out');
    const trimStart = mix.querySelector('#as-trim-start');
    const trimEnd = mix.querySelector('#as-trim-end');
    const fadeIn = mix.querySelector('#as-fade-in');
    const fadeOut = mix.querySelector('#as-fade-out');

    lufsChk.disabled = !clip.original_wave || !hasEdited;
    if (!hasEdited) {
      for (const input of mix.querySelectorAll('.as-advanced input')) input.disabled = true;
      mix.querySelector('.as-switch-copy span').textContent = 'Choose Edit original or add a recording to adjust the mix.';
    }
    paintMix = () => {
      lufsChk.checked = !!state.dsp.match_lufs && !!clip.original_wave;
      gainInput.value = String(state.dsp.gain_db ?? 0);
      gainOut.textContent = `${Number(state.dsp.gain_db || 0) >= 0 ? '+' : ''}${Number(state.dsp.gain_db || 0).toFixed(1)} dB`;
      trimStart.value = String(state.dsp.trim_start ?? 0);
      trimEnd.value = String(state.dsp.trim_end ?? 0);
      fadeIn.value = String(state.dsp.fade_in_ms ?? 0);
      fadeOut.value = String(state.dsp.fade_out_ms ?? 15);
      mute.setAttribute('aria-pressed', String(!!state.dsp.mute));
      mute.textContent = state.dsp.mute ? 'Unmute' : 'Mute';
      updateEditState();
    };
    paintMix();
    gainInput.addEventListener('pointerdown', () => mixHistory?.beginGesture('as-gain'));
    for (const event of ['pointerup', 'pointercancel', 'blur', 'change']) {
      gainInput.addEventListener(event, () => mixHistory?.endStep());
    }

    lufsChk.addEventListener('change', () => {
      state.dsp.match_lufs = lufsChk.checked;
      mixHistory?.record(state.dsp);
      updateEditState(); queueMix();
    });
    gainInput.addEventListener('input', () => {
      state.dsp.gain_db = parseFloat(gainInput.value) || 0;
      mixHistory?.record(state.dsp, gainInput.id);
      updateEditState();
      queueMix();
      gainOut.textContent = `${state.dsp.gain_db >= 0 ? '+' : ''}${state.dsp.gain_db.toFixed(1)} dB`;
    });
    const syncOverlay = event => {
      state.dsp.trim_start = Math.max(0, parseFloat(trimStart.value) || 0);
      state.dsp.trim_end = Math.max(0, parseFloat(trimEnd.value) || 0);
      state.dsp.fade_in_ms = Math.max(0, parseFloat(fadeIn.value) || 0);
      state.dsp.fade_out_ms = Math.max(0, parseFloat(fadeOut.value) || 0);
      mixHistory?.record(state.dsp, event.target.id);
      updateEditState();
      queueMix();
    };
    trimStart.addEventListener('input', syncOverlay);
    trimEnd.addEventListener('input', syncOverlay);
    fadeIn.addEventListener('input', syncOverlay);
    fadeOut.addEventListener('input', syncOverlay);
    panel('mix', editActions, mix);

    // Subtitle and note drafts live with the clip, even while the panel is closed.
    const subCard = document.createElement('section');
    subCard.className = 'as-subtitle-card' + (!clip.subtitle && !state.subEditorOpen && !state.subSearchOpen ? ' is-compact' : '');
    subCard.setAttribute('aria-label', 'Associated subtitle');
    const srcLabel = clip.subtitle_source === 'hero_voice'
      ? 'Verified game subtitle'
      : clip.subtitle_source === 'custom'
        ? 'Custom note'
        : clip.subtitle ? 'Project note' : '';

    subCard.innerHTML = `
      <div class="as-subtitle-top">
        <span class="as-subtitle-eyebrow">${srcLabel ? '<span class="as-sub-source"></span>' : 'Project note'}</span>
        <div class="as-subtitle-actions">
          <button type="button" class="btn as-subtle-btn" id="as-find-sub-btn"><i data-lucide="search" size="13"></i> Find hero subtitle</button>
          <button type="button" class="btn as-subtle-btn" id="as-edit-sub-btn"><i data-lucide="pencil" size="13"></i> Edit note</button>
        </div>
      </div>
      <p class="as-subtitle-quote ${clip.subtitle ? '' : 'is-empty'}"></p>
    `;
    const srcBadge = subCard.querySelector('.as-sub-source');
    if (srcBadge) srcBadge.textContent = srcLabel;
    subCard.querySelector('.as-subtitle-quote').textContent = clip.subtitle_source === 'hero_voice' && clip.subtitle
      ? `“${clip.subtitle}”` : clip.subtitle || '';
    subCard.querySelector('.as-subtitle-quote').hidden = !clip.subtitle;

    subCard.querySelector('#as-edit-sub-btn').addEventListener('click', () => {
      state.subEditorOpen = !state.subEditorOpen;
      renderStage();
      dlg.querySelector(state.subEditorOpen ? '#as-label-input' : '#as-edit-sub-btn').focus();
    });
    subCard.querySelector('#as-find-sub-btn').addEventListener('click', () => {
      state.subSearchOpen = !state.subSearchOpen;
      renderStage();
      if (state.subSearchOpen) {
        dlg.querySelector('#as-sub-search-input').focus();
        searchHeroSubtitles(state.subSearchQuery);
      } else dlg.querySelector('#as-find-sub-btn').focus();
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
      ed.querySelector('#as-label-input').value = clip.label_source === 'custom' ? clip.label : '';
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
        dlg.querySelector('#as-edit-sub-btn').focus();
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
    panel('notes', subCard);
    panel('file', details, sources);
    if (clip.kind === 'bank' && bankKey(clip)) panel('file', renderTestTools(clip));
    showAudioControls(true);
    window.lucide?.createIcons({nodes:[stage,clipControls,dlg.querySelector('#as-listen-options')]});
    if (state.subSearchOpen) renderSubtitleSearchResults();
    syncAudition();
    if (wasLoading && activeWave()?.peaks?.length && window.AtelierMotionPolicy?.allows(3)) {
      window.AtelierPolish?.play(waveCard.querySelector('canvas'), [
        {clipPath:'inset(45% 0)'}, {clipPath:'inset(0)'},
      ], 130);
    }
  }

  // ── Public lifecycle ───────────────────────────────────────────────────────
  async function open() {
    const dialog = ensureDialog();
    syncProject();
    if (!dialog.open) {
      audioRail.show('browse');
      dialog.showModal();
    }
    if (!state.clip && state.selectedGameRel) {
      await Promise.all([selectClip(state.selectedGameRel), loadCatalog()]);
    } else {
      renderStage();
      await loadCatalog();
    }
  }

  async function openClip(gameRel) {
    const dialog = ensureDialog();
    if (!dialog.open) dialog.showModal();
    const [clip] = await Promise.all([selectClip(gameRel), loadCatalog()]);
    if (!clip || clip !== state.clip || !dialog.open) return;
    if (!compactAudio()) audioRail.show('listen');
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
      const at = filterClips(state.clipsByBank[key], state.query, bank).findIndex(c => c.game_rel === clip.game_rel);
      if (at >= CLIP_PAGE_SIZE) {
        state.visibleClips.set(key, at + CLIP_PAGE_SIZE);
        renderBrowser();
      }
      dialog.querySelector(`[data-audio-clip="${CSS.escape(clip.game_rel)}"]`)?.scrollIntoView({ block: 'nearest' });
    }
  }

  function close() {
    auditionDetent?.destroy();
    auditionDetent = null;
    dlg?.querySelector('.as-save-pulse')?.remove();
    if (dlg) dlg.querySelector('.editor-history').open = false;
    ++clipRevision;
    ++dropRevision;
    state.loadingClip = false;
    state.subSearchOpen = false;
    stopPlayback();
    clearSkimBlobCache();
    parkDraft();
    clearReplacement();
    state.clip = null;
    browseRequest?.abort();
    if (dlg?.open) dlg.close();
  }

  initialSheetLoad = loadSheetLabels();
  return { open, openClip, close };
});
