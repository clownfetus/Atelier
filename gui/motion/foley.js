// Opt-in synthesized motion sounds. No files, no audio until an enabled gesture.
(() => {
  'use strict';
  let enabled=false,context=null;const active=new Set();
  try{enabled=localStorage.getItem('atelier.foley')==='1';}catch(_){}
  const allowed=()=>enabled&&(window.AtelierMotion?.isExpressive?window.AtelierMotion.isExpressive():window.AtelierMotionPolicy?.mode?.()==='full'&&!document.hidden);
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

  // Dual-transient noise buffer for the twin-jaw mechanical clack (0 ms + 24 ms hitstop sync).
  function makeDualClackNoise(ctx) {
    const dur = 0.046;
    const src = ctx.createBufferSource();
    const len = Math.max(1, Math.ceil(ctx.sampleRate * dur));
    const buf = ctx.createBuffer(1, len, ctx.sampleRate);
    const data = buf.getChannelData(0);
    const split = Math.min(len, Math.floor(ctx.sampleRate * 0.024));
    const decay1 = Math.max(1, ctx.sampleRate * 0.004);
    const decay2 = Math.max(1, ctx.sampleRate * 0.0045);
    for (let i = 0; i < len; i++) {
      let env = Math.exp(-i / decay1) * 0.72;
      if (i >= split) env += Math.exp(-(i - split) / decay2) * 1.12;
      data[i] = (Math.random() * 2 - 1) * Math.min(1, env);
    }
    src.buffer = buf;
    return src;
  }

  // The success click (SPEC section 6): twin-jaw clack (0 ms + 24 ms hitstop sync),
  // tight thump and bright two-note marimba/bell chime, once per moment.
  function click() {
    return playVoice('click', 0.2, (ctx, time, out) => {
      out.gain.value = 0.5;
      const sources = [];
      const noise = makeDualClackNoise(ctx);
      const band = ctx.createBiquadFilter(); band.type = 'bandpass'; band.frequency.value = 3400; band.Q.value = 1.4;
      noise.connect(band).connect(out); noise.start(time); sources.push(noise);
      const thump = ctx.createOscillator(), body = ctx.createGain(); thump.type = 'sine';
      thump.frequency.setValueAtTime(185, time); thump.frequency.exponentialRampToValueAtTime(68, time + 0.11);
      body.gain.setValueAtTime(0.0001, time); body.gain.exponentialRampToValueAtTime(0.9, time + 0.004); body.gain.exponentialRampToValueAtTime(0.0001, time + 0.14);
      thump.connect(body).connect(out); thump.start(time); thump.stop(time + 0.16); sources.push(thump);
      for (const [frequency, delay] of [[880, 0.024], [1318.5, 0.104]]) {
        const chime = ctx.createOscillator(), level = ctx.createGain(); chime.type = 'triangle'; chime.frequency.value = frequency;
        level.gain.setValueAtTime(0.0001, time + delay); level.gain.exponentialRampToValueAtTime(0.20, time + delay + 0.008); level.gain.exponentialRampToValueAtTime(0.0001, time + delay + 0.42);
        chime.connect(level).connect(out); chime.start(time + delay); chime.stop(time + delay + 0.46); sources.push(chime);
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

  // Filtered airy sweep for card/drawer glide.
  function whoosh() {
    return playVoice('whoosh', 0.12, (ctx, time, out) => {
      out.gain.value = 0.18;
      const noise = makeNoise(ctx, 0.13, 2.2);
      const band = ctx.createBiquadFilter();
      band.type = 'bandpass';
      band.Q.value = 1.6;
      band.frequency.setValueAtTime(620, time);
      band.frequency.exponentialRampToValueAtTime(2200, time + 0.055);
      band.frequency.exponentialRampToValueAtTime(880, time + 0.13);
      const env = ctx.createGain();
      env.gain.setValueAtTime(0.0001, time);
      env.gain.exponentialRampToValueAtTime(0.55, time + 0.025);
      env.gain.exponentialRampToValueAtTime(0.0001, time + 0.13);
      noise.connect(band).connect(env).connect(out);
      noise.start(time);
      return [noise];
    });
  }

  // Crisp tactile catch/snap cue.
  function catchSound() {
    return playVoice('catch', 0.09, (ctx, time, out) => {
      out.gain.value = 0.24;
      const noise = makeNoise(ctx, 0.015, 5);
      const band = ctx.createBiquadFilter(); band.type = 'bandpass'; band.frequency.value = 4200; band.Q.value = 2.0;
      noise.connect(band).connect(out); noise.start(time);
      const osc = ctx.createOscillator(), gain = ctx.createGain();
      osc.type = 'triangle';
      osc.frequency.setValueAtTime(320, time); osc.frequency.exponentialRampToValueAtTime(520, time + 0.035);
      gain.gain.setValueAtTime(0.0001, time); gain.gain.exponentialRampToValueAtTime(0.45, time + 0.003); gain.gain.exponentialRampToValueAtTime(0.0001, time + 0.05);
      osc.connect(gain).connect(out); osc.start(time); osc.stop(time + 0.06);
      return [noise, osc];
    });
  }

  // Elastic Pixel pop cue.
  function pop() {
    return playVoice('pop', 0.08, (ctx, time, out) => {
      out.gain.value = 0.24;
      const osc = ctx.createOscillator(), gain = ctx.createGain();
      osc.type = 'sine';
      osc.frequency.setValueAtTime(260, time); osc.frequency.exponentialRampToValueAtTime(620, time + 0.045);
      gain.gain.setValueAtTime(0.0001, time); gain.gain.exponentialRampToValueAtTime(0.7, time + 0.004); gain.gain.exponentialRampToValueAtTime(0.0001, time + 0.065);
      osc.connect(gain).connect(out); osc.start(time); osc.stop(time + 0.075);
      return [osc];
    });
  }

  // Crisp directional switch toggle cue.
  function toggle(on = true) {
    return playVoice('toggle', 0.06, (ctx, time, out) => {
      out.gain.value = 0.22;
      const osc = ctx.createOscillator(), gain = ctx.createGain();
      osc.type = 'triangle';
      if (on) {
        osc.frequency.setValueAtTime(420, time); osc.frequency.exponentialRampToValueAtTime(680, time + 0.045);
      } else {
        osc.frequency.setValueAtTime(560, time); osc.frequency.exponentialRampToValueAtTime(350, time + 0.045);
      }
      gain.gain.setValueAtTime(0.0001, time); gain.gain.exponentialRampToValueAtTime(0.55, time + 0.004); gain.gain.exponentialRampToValueAtTime(0.0001, time + 0.06);
      osc.connect(gain).connect(out); osc.start(time); osc.stop(time + 0.07);
      return [osc];
    });
  }

  // Tight matte tab-switch tap.
  function tab() {
    return playVoice('tab', 0.06, (ctx, time, out) => {
      out.gain.value = 0.20;
      const noise = makeNoise(ctx, 0.012, 5.5);
      const band = ctx.createBiquadFilter(); band.type = 'bandpass'; band.frequency.value = 4800; band.Q.value = 2.2;
      noise.connect(band).connect(out); noise.start(time);
      const osc = ctx.createOscillator(), gain = ctx.createGain();
      osc.type = 'triangle';
      osc.frequency.setValueAtTime(720, time); osc.frequency.exponentialRampToValueAtTime(480, time + 0.03);
      gain.gain.setValueAtTime(0.0001, time); gain.gain.exponentialRampToValueAtTime(0.42, time + 0.003); gain.gain.exponentialRampToValueAtTime(0.0001, time + 0.04);
      osc.connect(gain).connect(out); osc.start(time); osc.stop(time + 0.05);
      return [noise, osc];
    });
  }

  // Bright 100% progress disc completion sparkle.
  function complete100() {
    return playVoice('complete100', 0.22, (ctx, time, out) => {
      out.gain.value = 0.28;
      const sources = [];
      const blip = ctx.createOscillator(), blipGain = ctx.createGain();
      blip.type = 'sine';
      blip.frequency.setValueAtTime(440, time); blip.frequency.exponentialRampToValueAtTime(660, time + 0.04);
      blipGain.gain.setValueAtTime(0.0001, time); blipGain.gain.exponentialRampToValueAtTime(0.5, time + 0.004); blipGain.gain.exponentialRampToValueAtTime(0.0001, time + 0.065);
      blip.connect(blipGain).connect(out); blip.start(time); blip.stop(time + 0.075); sources.push(blip);
      for (const [freq, delay] of [[1046.5, 0.015], [1568, 0.065]]) {
        const chime = ctx.createOscillator(), gain = ctx.createGain();
        chime.type = 'triangle'; chime.frequency.value = freq;
        gain.gain.setValueAtTime(0.0001, time + delay); gain.gain.exponentialRampToValueAtTime(0.24, time + delay + 0.008); gain.gain.exponentialRampToValueAtTime(0.0001, time + delay + 0.28);
        chime.connect(gain).connect(out); chime.start(time + delay); chime.stop(time + delay + 0.31); sources.push(chime);
      }
      return sources;
    });
  }

  function sync(){const control=document.getElementById('settings-foley');if(control)control.checked=enabled;}
  document.addEventListener('DOMContentLoaded',()=>{sync();document.getElementById('settings-foley')?.addEventListener('change',event=>{enabled=event.target.checked;try{localStorage.setItem('atelier.foley',enabled?'1':'0');}catch(_){}if(!enabled)stop();});});
  window.addEventListener('storage',event=>{if(event.key==='atelier.foley'){enabled=event.newValue==='1';sync();if(!enabled)stop();}});
  const stop=()=>{for(const {source,gain} of active){try{source.stop();}catch(_){}try{gain.disconnect();}catch(_){}}active.clear();if(context?.state==='running')context.suspend().catch(()=>{});};
  document.addEventListener('visibilitychange',()=>{if(document.hidden)stop();});
  AtelierMotionPolicy.query().addEventListener('change',()=>{if(!allowed())stop();});
  window.addEventListener('atelier:preferences',()=>{if(!allowed())stop();});
  new MutationObserver(()=>{if(!allowed())stop();}).observe(document.documentElement,{attributes:true,attributeFilter:['data-palette','data-motion-mode']});
  window.addEventListener('pagehide',()=>{stop();context?.close().catch(()=>{});context=null;});
  window.AtelierFoley=Object.freeze({click,seat,texture,mesh,material,whoosh,'catch':catchSound,pop,toggle,tab,complete100,enabled:()=>enabled});
})();
