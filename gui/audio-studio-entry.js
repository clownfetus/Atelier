// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Audio & Voice Line Studio — zero-CLI Wwise .bnk / .wem browser, waveform editor & subtitle linker.
(() => {
  'use strict';

  const DEFAULT_DSP = Object.freeze({
    match_lufs: true,
    mute: false,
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
    const ticks = Math.round(Math.max(0, Number(sec) || 0) * 100);
    const mins = Math.floor(ticks / 6000);
    const whole = Math.floor(ticks / 100) % 60;
    const hundredths = ticks % 100;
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

  const helpers = { encodePcm16Wav, peaksFromChannels, uint8ToBase64, formatTime, filterClips, filterBanks };
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { DEFAULT_DSP, ...helpers };
  }
  if (typeof window === 'undefined' || typeof document === 'undefined') return;

  let studio;
  let loading;
  let generation = 0;

  function load() {
    if (!loading) {
      const script = document.createElement('script');
      script.src = '/static/audio-studio.js';
      loading = new Promise(resolve => {
        function finish() {
          if (!studio) {
            loading = undefined;
            script.remove();
            window.toast?.('Audio Studio could not load. Open it again to retry.', 'error');
          }
          resolve(studio);
        }
        script.onload = script.onerror = finish;
        document.head.append(script);
      });
    }
    return loading;
  }

  function launch(method, args) {
    if (studio) return studio[method](...args);
    const requested = ++generation;
    return load().then(api => {
      if (api && requested === generation) return api[method](...args);
    });
  }

  window.AtelierAudioStudio = Object.freeze({
    ...helpers,
    open: () => launch('open', []),
    openClip: path => launch('openClip', [path]),
    close() {
      ++generation;
      studio?.close();
    },
    register(createStudio) {
      studio = createStudio({ ...helpers, DEFAULT_DSP, bankKey });
    },
  });
})();
