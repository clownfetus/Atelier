// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
// Decode the bundled audio in Chromium, with a deterministic clock and silent output.
(() => {
  const audio = window.__audio = {
    created: 0, decoded: 0, started: 0, stopped: 0, suspended: 0, time: 1, slices: [],
  };
  class TestAudioContext {
    constructor() {
      audio.created++;
      this.state = 'running';
      this.destination = {};
    }
    get currentTime() { return audio.time; }
    async resume() { this.state = 'running'; }
    async suspend() { this.state = 'suspended'; audio.suspended++; }
    async close() { this.state = 'closed'; }
    async decodeAudioData(bytes) {
      const buffer = await new OfflineAudioContext(1, 1, 48000).decodeAudioData(bytes);
      audio.decoded++;
      return buffer;
    }
    createGain() {
      return { gain: {}, connect(n) { return n; }, disconnect() {} };
    }
    createBufferSource() {
      return {
        connect(n) { return n; },
        disconnect() {},
        start(when, offset, duration) {
          const rate = this.buffer.sampleRate;
          const from = Math.round(offset * rate);
          const to = from + Math.round(duration * rate);
          const samples = this.buffer.getChannelData(0).subarray(from, to);
          let peak = 0;
          for (const sample of samples) peak = Math.max(peak, Math.abs(sample));
          audio.slices.push({ from, to, peak, length: samples.length, delay: when - audio.time });
          audio.started++;
        },
        stop() { audio.stopped++; this.onended?.(); },
      };
    }
  }
  window.AudioContext = window.webkitAudioContext = TestAudioContext;
})();
