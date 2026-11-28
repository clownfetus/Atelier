// Opt-in synthesized motion sounds. No files, no audio until an enabled gesture.
(() => {
  'use strict';
  let enabled=false,context=null;const active=new Set();
  try{enabled=localStorage.getItem('atelier.foley')==='1';}catch(_){}
  const allowed=()=>enabled&&AtelierMotionPolicy.mode()==='full'&&!document.hidden;
  function audio(){
    if(!context){const Audio=window.AudioContext||window.webkitAudioContext;if(!Audio)return null;context=new Audio();}
    if(context.state==='suspended')context.resume().catch(()=>{});return context;
  }
  document.addEventListener('pointerdown',()=>{if(allowed())try{audio();}catch(_){}},{capture:true,passive:true});

  const lastAt = Object.create(null);
  function playVoice(key, cooldown, build) {
    if (!allowed() || !context) return false;
    try {
      const ctx = audio();
      if (!ctx || ctx.state !== 'running') return false;
      const time = ctx.currentTime;
      if (lastAt[key] >= 0 && time - lastAt[key] < cooldown) return false;
      lastAt[key] = time;
      const out = ctx.createGain();
      out.gain.value = 0.48;
      out.connect(ctx.destination);
      const sources = build(ctx, time, out) || [];
      let playing = sources.length;
      if (!playing) { out.disconnect(); return false; }
      for (const source of sources) {
        const sound = { source, gain: out };
        active.add(sound);
        source.onended = () => {
          active.delete(sound);
          try { source.disconnect(); } catch (_) {}
          if (--playing === 0) try { out.disconnect(); } catch (_) {}
        };
      }
      return true;
    } catch (_) { return false; }
  }

  function makeNoise(ctx, dur, power = 4) {
    const src = ctx.createBufferSource();
    const len = Math.max(1, Math.ceil(ctx.sampleRate * dur));
    const buf = ctx.createBuffer(1, len, ctx.sampleRate);
    const data = buf.getChannelData(0);
    for (let i = 0; i < len; i++) data[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / len, power);
    src.buffer = buf;
    return src;
  }

  // The success click (SPEC section 6): a tick, a thump and a two-note chime, once per moment,
  // however many glyphs reach the same success together.
  function click() {
    return playVoice('click', 0.2, (ctx, time, out) => {
      out.gain.value = 0.5;
      const sources = [];
      const noise = makeNoise(ctx, 0.03, 4);
      const band = ctx.createBiquadFilter(); band.type = 'bandpass'; band.frequency.value = 3200; band.Q.value = 1.2;
      noise.connect(band).connect(out); noise.start(time); sources.push(noise);
      const thump = ctx.createOscillator(), body = ctx.createGain(); thump.type = 'sine';
      thump.frequency.setValueAtTime(180, time); thump.frequency.exponentialRampToValueAtTime(70, time + 0.12);
      body.gain.setValueAtTime(0.0001, time); body.gain.exponentialRampToValueAtTime(0.9, time + 0.004); body.gain.exponentialRampToValueAtTime(0.0001, time + 0.16);
      thump.connect(body).connect(out); thump.start(time); thump.stop(time + 0.18); sources.push(thump);
      for (const [frequency, delay] of [[880, 0.16], [1318.5, 0.24]]) {
        const chime = ctx.createOscillator(), level = ctx.createGain(); chime.type = 'triangle'; chime.frequency.value = frequency;
        level.gain.setValueAtTime(0.0001, time + delay); level.gain.exponentialRampToValueAtTime(0.18, time + delay + 0.01); level.gain.exponentialRampToValueAtTime(0.0001, time + delay + 0.5);
        chime.connect(level).connect(out); chime.start(time + delay); chime.stop(time + delay + 0.55); sources.push(chime);
      }
      return sources;
    });
  }

  // Mod tray piece seating latch: crisp mechanical micro-click + damped seat.
  function seat() {
    return playVoice('seat', 0.09, (ctx, time, out) => {
      out.gain.value = 0.36;
      const noise = makeNoise(ctx, 0.018, 5);
      const hp = ctx.createBiquadFilter(); hp.type = 'bandpass'; hp.frequency.value = 3900; hp.Q.value = 1.8;
      noise.connect(hp).connect(out); noise.start(time);
      const body = ctx.createOscillator(), gain = ctx.createGain();
      body.type = 'sine';
      body.frequency.setValueAtTime(155, time); body.frequency.exponentialRampToValueAtTime(84, time + 0.055);
      gain.gain.setValueAtTime(0.0001, time); gain.gain.exponentialRampToValueAtTime(0.55, time + 0.003); gain.gain.exponentialRampToValueAtTime(0.0001, time + 0.07);
      body.connect(gain).connect(out); body.start(time); body.stop(time + 0.08);
      return [noise, body];
    });
  }

  // Tile · Register: dry print-registration snap.
  function texture() {
    return playVoice('texture', 0.09, (ctx, time, out) => {
      out.gain.value = 0.3;
      const noise = makeNoise(ctx, 0.024, 6);
      const band = ctx.createBiquadFilter(); band.type = 'bandpass'; band.frequency.value = 5100; band.Q.value = 2.4;
      noise.connect(band).connect(out); noise.start(time);
      return [noise];
    });
  }

  // Mesh · Weighted: low damped chassis settle.
  function mesh() {
    return playVoice('mesh', 0.14, (ctx, time, out) => {
      out.gain.value = 0.42;
      const osc = ctx.createOscillator(), gain = ctx.createGain();
      osc.type = 'sine';
      osc.frequency.setValueAtTime(132, time); osc.frequency.exponentialRampToValueAtTime(56, time + 0.1);
      gain.gain.setValueAtTime(0.0001, time); gain.gain.exponentialRampToValueAtTime(0.75, time + 0.005); gain.gain.exponentialRampToValueAtTime(0.0001, time + 0.12);
      osc.connect(gain).connect(out); osc.start(time); osc.stop(time + 0.13);
      return [osc];
    });
  }

  // Disc · Elastic: muted copper-disc harmonic tap.
  function material() {
    return playVoice('material', 0.08, (ctx, time, out) => {
      out.gain.value = 0.28;
      const sources = [];
      for (const [freq, amp, dur] of [[640, 0.35, 0.09], [960, 0.14, 0.065]]) {
        const osc = ctx.createOscillator(), gain = ctx.createGain();
        osc.type = 'triangle'; osc.frequency.value = freq;
        gain.gain.setValueAtTime(0.0001, time); gain.gain.exponentialRampToValueAtTime(amp, time + 0.004); gain.gain.exponentialRampToValueAtTime(0.0001, time + dur);
        osc.connect(gain).connect(out); osc.start(time); osc.stop(time + dur + 0.01);
        sources.push(osc);
      }
      return sources;
    });
  }

  // Warning glyph formed: two-step amber knock.
  function warning() {
    return playVoice('warning', 0.22, (ctx, time, out) => {
      out.gain.value = 0.34;
      const sources = [];
      for (const [freq, delay] of [[420, 0], [365, 0.095]]) {
        const osc = ctx.createOscillator(), gain = ctx.createGain();
        osc.type = 'triangle'; osc.frequency.value = freq;
        gain.gain.setValueAtTime(0.0001, time + delay); gain.gain.exponentialRampToValueAtTime(0.38, time + delay + 0.005); gain.gain.exponentialRampToValueAtTime(0.0001, time + delay + 0.085);
        osc.connect(gain).connect(out); osc.start(time + delay); osc.stop(time + delay + 0.095);
        sources.push(osc);
      }
      return sources;
    });
  }

  // Error glyph clamped: damped minor-second stop.
  function error() {
    return playVoice('error', 0.22, (ctx, time, out) => {
      out.gain.value = 0.38;
      const sources = [];
      for (const freq of [196, 148]) {
        const osc = ctx.createOscillator(), gain = ctx.createGain();
        osc.type = 'triangle';
        osc.frequency.setValueAtTime(freq, time); osc.frequency.exponentialRampToValueAtTime(freq * 0.78, time + 0.12);
        gain.gain.setValueAtTime(0.0001, time); gain.gain.exponentialRampToValueAtTime(0.45, time + 0.004); gain.gain.exponentialRampToValueAtTime(0.0001, time + 0.14);
        osc.connect(gain).connect(out); osc.start(time); osc.stop(time + 0.15);
        sources.push(osc);
      }
      return sources;
    });
  }

  function sync(){const control=document.getElementById('settings-foley');if(control)control.checked=enabled;}
  document.addEventListener('DOMContentLoaded',()=>{sync();document.getElementById('settings-foley')?.addEventListener('change',event=>{enabled=event.target.checked;try{localStorage.setItem('atelier.foley',enabled?'1':'0');}catch(_){}if(!enabled)stop();});});
  window.addEventListener('storage',event=>{if(event.key==='atelier.foley'){enabled=event.newValue==='1';sync();}});
  const stop=()=>{for(const {source,gain} of active){try{source.stop();}catch(_){}try{gain.disconnect();}catch(_){}}active.clear();if(context?.state==='running')context.suspend().catch(()=>{});};
  document.addEventListener('visibilitychange',()=>{if(document.hidden)stop();});
  AtelierMotionPolicy.query().addEventListener('change',()=>{if(!allowed())stop();});
  window.addEventListener('pagehide',()=>{stop();context?.close().catch(()=>{});context=null;});
  window.AtelierFoley=Object.freeze({click,seat,texture,mesh,material,warning,error,enabled:()=>enabled});
})();
