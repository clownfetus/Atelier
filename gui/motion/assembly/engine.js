// Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
/*
 * Atelier motion system: the state machine (SPEC section 4).
 * One engine per glyph, all on one shared animation-frame clock. An engine only asks for frames
 * while it has something to animate, so a settled glyph costs nothing. Moves land: once a piece
 * has started travelling it finishes, and a new state waits for it. Load after planner.js.
 */
(() => {
  'use strict';
  const assembly = window.AtelierMotion.assembly;
  const {CAT, PLATES, G, IDS, E, RISE, POSES, OUT, WREST, STRAIGHT, CONFIGS, PATTERNS, FRAME, clone, lerpObj, mixC, all, warningPose, standOff, nudge, fits, rest, atRest, raised, micro, logoStart, frameOf} = assembly.pieces;
  const {gap, holdsClear, lerpPose, curvePt, pieceAt, pathLen, known, planLive, simulClear, spreadFor, slotsFor, seated} = assembly.planner;

  // ---------- gaits (SPEC section 4.2) ----------
  // Which way a path is heading at u, as a unit vector.
  const heading = (path, u) => {
    const a = curvePt(path, Math.max(0, u - .02)), b = curvePt(path, Math.min(1, u + .02));
    let v = [b[0] - a[0], b[1] - a[1]];
    if (Math.hypot(...v) < 1e-6) v = [path.b.x - path.a.x, path.b.y - path.a.y];
    const l = Math.hypot(...v) || 1;
    return [v[0] / l, v[1] / l];
  };
  // A bottom corner of the mesh, in canvas units: side −1 is its left, +1 its right.
  const cornerOf = (o, side) => {
    const lx = side * o.w / 2 * .92 + side * (o.dx || 0) / 2, ly = o.h / 2, sc = o.s || 1, r = o.rot * Math.PI / 180;
    return [o.x + (lx * Math.cos(r) - ly * Math.sin(r)) * sc, o.y + (lx * Math.sin(r) + ly * Math.cos(r)) * sc];
  };
  // The piece turned by deg about the point P.
  const tilt = (o, deg, P) => {
    if (!deg) return o;
    const r = deg * Math.PI / 180, vx = o.x - P[0], vy = o.y - P[1];
    return {...o, x: P[0] + vx * Math.cos(r) - vy * Math.sin(r), y: P[1] + vx * Math.sin(r) + vy * Math.cos(r), rot: o.rot + deg};
  };
  const MOVE_PEAK = (() => { let m = 0; for (let i = 1; i <= 400; i++) m = Math.max(m, (E.move(i / 400) - E.move((i - 1) / 400)) * 400); return m; })();
  const moveSlope = r => (E.move(Math.min(1, r + .005)) - E.move(Math.max(0, r - .005))) / (Math.min(1, r + .005) - Math.max(0, r - .005));
  const BENDS = [1, .6, .3];

  // One clock for every glyph: 30 glyphs share one frame callback. Time stops when no glyph needs it,
  // and a long gap (a hidden window) moves it on by at most a quarter of a second.
  const clock = (() => {
    const live = new Set();
    let handle = 0, last = 0;
    const frame = stamp => {
      handle = 0;
      const dt = Math.max(0, Math.min(250, stamp - last));
      last = stamp;
      for (const engine of [...live]) engine.tick(dt);
      if (live.size) handle = requestAnimationFrame(frame);
    };
    return {
      add(engine) {
        live.add(engine);
        if (!handle) { last = performance.now(); handle = requestAnimationFrame(frame); }
      },
      remove(engine) { live.delete(engine); },
    };
  })();

  const always = () => true;
  const same = (a, b) => a[0] === b[0] && a[1] === b[1] && a[2] === b[2];
  const clamp01 = x => Math.max(0, Math.min(1, x));
  const lerp = (a, b, t) => a + (b - a) * t;
  const easeIn = p => p * p * p;
  const springSolve = (t, z, w) => window.AtelierMotion?.springs?.solve
    ? window.AtelierMotion.springs.solve(t, z, w)
    : (t <= 0 ? 0 : t >= 1 ? 1 : 1 - Math.pow(1 - t, 3));
  const emptyFx = () => ({punch: 1, dsx: 1, dsy: 1, ringR: 0, ringW: 0, ringOp: 0, chroma: 0, chromaAge: 0, sparks: []});
  const SPARK_COLOURS = ['#2B7FFF', '#00C868', '#FFD014', '#69C9FF', '#D85BFF', '#EB9A72'];
  const BANDS = 5;
  const JOSTLE_PX = 1.5;
  const JOSTLE_MS = 900;
  const HOP_PX = 3.0;
  const HOP_MS = 840;
  const JAW_SPREAD = 100;
  const JAW_EXTRA = 10;
  const JAW_ROT = 5.5;
  const COMPACT_BELOW = 48; // Working needs the whole canvas to come apart, which draws it too small under this.

  // Interpolate pose pieces cleanly, carrying morph/squash fields without pops or self-twist.
  function lerpPieceFull(a, b, t) {
    const o = lerpObj(a, b, t);
    const sx0 = a.sx ?? 1, sx1 = b.sx ?? 1, sy0 = a.sy ?? 1, sy1 = b.sy ?? 1;
    if (sx0 !== 1 || sx1 !== 1) o.sx = lerp(sx0, sx1, t); else delete o.sx;
    if (sy0 !== 1 || sy1 !== 1) o.sy = lerp(sy0, sy1, t); else delete o.sy;
    const am = a.morph && (a.morphAmt ?? 0) > .001 ? a.morph : null;
    const bm = b.morph && (b.morphAmt ?? 0) > .001 ? b.morph : null;
    const aa = am ? a.morphAmt : 0, ba = bm ? b.morphAmt : 0;
    if (am && bm && am === bm) {
      o.morph = am; o.morphAmt = lerp(aa, ba, t);
    } else if (am && !bm) {
      o.morph = am; o.morphAmt = lerp(aa, 0, t);
    } else if (!am && bm) {
      o.morph = bm; o.morphAmt = lerp(0, ba, t);
    } else if (am && bm) {
      if (t < 0.4) { o.morph = am; o.morphAmt = lerp(aa, 0, t / 0.4); }
      else { o.morph = bm; o.morphAmt = lerp(0, ba, (t - 0.4) / 0.6); }
    } else {
      delete o.morph; delete o.morphAmt;
    }
    return o;
  }
  const lerpPoseFull = (a, b, t) => ({
    blue: lerpPieceFull(a.blue, b.blue, t),
    teal: lerpPieceFull(a.teal, b.teal, t),
    disc: lerpPieceFull(a.disc, b.disc, t),
  });
  function cleanPose(p) {
    const q = clone(p);
    for (const id of IDS) { delete q[id].morph; delete q[id].morphAmt; delete q[id].sx; delete q[id].sy; }
    return q;
  }
  function orbitPose(p) {
    const th = 2 * Math.PI * p;
    const rx = 110, ry = 60, S = 0.54;
    const M = POSES.master;
    const at = ang => [240 + Math.cos(ang) * rx, 200 + Math.sin(ang) * ry];
    const spd = ang => Math.hypot(-rx * Math.sin(ang), ry * Math.cos(ang)) / rx;
    const [bx, by] = at(th), [tx, ty] = at(th + (2 * Math.PI) / 3), [dx, dy] = at(th + (4 * Math.PI) / 3);
    const bSx = 1 + 0.12 * spd(th), tSx = 1 + 0.12 * spd(th + (2 * Math.PI) / 3);
    const bWave = Math.sin(Math.PI * ((p * 2) % 1));
    const tWave = Math.sin(Math.PI * ((p * 2 + 0.5) % 1));
    const bMorph = p < 0.5 ? 'squircle' : 'pill';
    const tMorph = (p < 0.25 || p >= 0.75) ? 'pill' : 'star4';
    return {
      blue: {...M.blue, x: bx, y: by, w: M.blue.w * S, h: 260 * S, k: M.blue.k * S, rot: 18 * Math.sin(th) + 32 * Math.cos(2 * th), sx: bSx, sy: 1 / bSx, morph: bMorph, morphAmt: 0.92 * bWave * bWave},
      teal: {...M.teal, x: tx, y: ty, w: M.teal.w * S, h: 260 * S, k: M.teal.k * S, rot: -20 * Math.sin(th + (2 * Math.PI) / 3) - 28 * Math.cos(2 * th), sx: tSx, sy: 1 / tSx, morph: tMorph, morphAmt: 0.92 * tWave * tWave},
      disc: {...M.disc, x: dx, y: dy, r: M.disc.r * 0.72},
    };
  }
  function discVelocityBend(p) {
    const ang = 2 * Math.PI * p + (4 * Math.PI) / 3;
    const vx = -110 * Math.sin(ang), vy = 60 * Math.cos(ang);
    const s = Math.hypot(vx, vy) / 110;
    return {sx: 1 + 0.14 * s, sy: 1 / (1 + 0.14 * s), ang: Math.atan2(vy, vx)};
  }

  class Engine {
    constructor(view, tier = 'inline', height = 48, reduced = false, width = height * 1.5) {
      this.view = view;
      this.width = width;
      this.reduced = reduced;
      this.visible = !document.hidden;
      this.modeNow = this.mode();
      this.formed = false;
      this.tier = tier;
      this.height = height;
      this.time = 0;
      this.pace = 1;
      this.cur = clone(tier === 'micro' ? micro().info : rest());
      this.box = this.frameFor('info');
      this.cols = {...CAT};
      this.fx = emptyFx();
      this.sparkTok = 0;
      this.after = {}; // what runs on after a landing, drawn over the pose: a tip or a nudge
      this.afterTok = {blue: 0, teal: 0, disc: 0};
      this.bend = null; // the disc's stretch or squash: {sx along ang, sy across}
      this.bendTok = 0;
      this.load = null;
      this.token = 0;
      this.colourTok = 0;
      this.frameTok = 0;
      this.moving = null;
      this.tasks = [];
      this.dirty = true;
      this.lastFit = -1;
      this.fresh = true;
      this.state = null;
      this.settled = false;
      this.destroyed = false;
      this.wake();
    }

    // ---------- the clock ----------
    // Time stops for a glyph nobody can see, so a state set meanwhile plays when it comes back into view.
    wake() { if (!this.destroyed && this.visible && (this.dirty || this.tasks.length)) clock.add(this); }
    setVisible(visible) {
      if (visible === this.visible) return;
      this.visible = visible;
      if (visible) this.wake();
      else clock.remove(this);
    }
    // Paint now, not on the next frame, so a new glyph is never blank.
    flush() { this.dirty = false; this.view.render(this); if (!this.tasks.length) clock.remove(this); }
    mode() {
      if (this.reduced) return 'off';
      if (document.documentElement?.dataset?.palette === 'contrast') return 'off';
      if (window.matchMedia?.('(forced-colors: active)').matches) return 'off';
      const dm = document.documentElement?.dataset?.motionMode;
      if (dm === 'off') return 'off';
      const policy = window.AtelierMotionPolicy;
      if (policy) {
        const m = policy.mode();
        if (m === 'off') return 'off';
        if (dm === 'calm' || m === 'calm') return 'calm';
        return m;
      }
      if (dm === 'calm') return 'calm';
      return window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ? 'off' : 'full';
    }
    clearSparks() {
      this.sparkTok++;
      if (this.fx.sparks && this.fx.sparks.length) this.fx.sparks = [];
    }
    cancelNow(targetState = this.state) {
      this.token++;
      this.colourTok++;
      this.frameTok++;
      this.unbend();
      this.clearSparks();
      this.chromaTask = null;
      this.load = null;
      this.nudging = null;
      this.moving = null;
      this.opacity = 1;
      const pending = this.tasks.splice(0);
      for (const task of pending) task.resolve(false);
      clock.remove(this);
      this.modeNow = 'off';
      this.fx = emptyFx();
      if (targetState) {
        this.state = targetState;
        this.cols = this.heldColours(targetState);
        this.frameName = targetState === 'busy' ? (this.asset ? 'row' : 'busy') : targetState === 'warning' || targetState === 'error' ? `${targetState}-formed` : targetState;
        this.box = this.frameFor(this.frameName);
        this.cur = clone(this.stillPose());
        this.formed = targetState !== 'busy';
        this.settled = true;
      }
      this.flush();
      if (targetState === 'entrance') this.onEntrance?.();
    }
    // A change to the Motion setting, palette, or system reduced motion: cutting to Off/High Contrast
    // cancels synchronously with zero active rAF frames. Other changes let Calm land then apply.
    policyChanged() {
      const next = this.mode();
      if (next === this.modeNow || !this.state) return;
      if (next === 'off') {
        this.cancelNow(this.state);
        return;
      }
      if (this.modeNow === 'full' && next !== 'full') {
        this.unbend();
        this.fx.dsx = this.fx.dsy = 1;
        this.fx.punch = 1;
        this.fx.ringOp = 0;
        this.fx.ringR = 0;
        this.fx.chroma = 0;
        this.fx.chromaAge = 0;
        this.clearSparks();
        this.cur = cleanPose(this.cur);
        this.touch();
      }
      this.modeNow = next;
      if (this.state === 'busy' || !this.formed) this.run(this.state, this.asset);
      else if (!this.settled || this.state === 'warning') this.run(this.state, this.asset, 'hold');
    }
    themeChanged() {
      if (!this.settled && this.state !== 'warning') return;
      if (this.state !== 'busy') { this.cols = this.heldColours(this.state); this.touch(); }
    }
    touch() { this.dirty = true; this.wake(); }
    place(pose) { this.cur = pose; this.touch(); }
    tick(dt) {
      this.time += dt;
      for (const task of [...this.tasks]) {
        if (!task.alive()) { this.finish(task, false); continue; }
        const p = task.ms > 0 ? Math.min(1, (this.time - task.t0) / task.ms) : 1;
        if (task.fn) { task.fn(task.ease(p), p); this.dirty = true; }
        if (p >= 1) this.finish(task, true);
      }
      if (this.dirty) { this.dirty = false; this.view.render(this); }
      if (!this.tasks.length) clock.remove(this);
    }
    finish(task, result) {
      this.tasks.splice(this.tasks.indexOf(task), 1);
      task.resolve(result);
    }
    animate(ms, ease, fn, alive = always) {
      return new Promise(resolve => {
        this.tasks.push({t0: this.time, ms, ease, fn, alive, resolve});
        this.wake();
      });
    }
    // A wait ends early once its state has been replaced, so nothing idles on a dead script.
    sleep(ms, tk) { return this.animate(ms, E.linear, null, () => tk === this.token).then(() => tk === this.token); }
    pause(ms) { return this.animate(ms, E.linear, null); }
    destroy() {
      this.destroyed = true;
      this.token++;
      this.colourTok++;
      this.frameTok++;
      this.clearSparks();
      this.chromaTask = null;
      this.moving = null;
      clock.remove(this);
      const pending = this.tasks.splice(0);
      for (const task of pending) task.resolve(false);
    }

    // ---------- size ----------
    // The tier comes from the host's rendered height. Between Stage and Inline the running animation just
    // carries on in its new frame. Micro has its own poses, so crossing into or out of it starts the state again.
    setSize(tier, height, width) {
      const before = this.tier, wasCompact = this.compact();
      this.tier = tier;
      this.height = height;
      this.width = width;
      if ((before === 'micro') !== (tier === 'micro')) this.run(this.state, this.asset, 'place');
      else if (this.state === 'busy' && !this.asset && wasCompact !== this.compact()) this.run('busy', null, 'place');
      else if (before !== tier || tier === 'micro') { this.box = this.frameFor(this.frameName || this.state); this.touch(); }
    }
    compact() { return this.tier === 'inline' && this.height < COMPACT_BELOW; }
    scaleOf(box) { return Math.min(this.height / box[3], this.width / box[2]); }
    // Which part of the canvas the host shows for a shape.
    frameFor(name) {
      if (name === 'entrance') return frameOf(POSES.master);
      if (this.tier === 'stage') return FRAME.canvas;
      if (this.tier === 'micro') {
        const pose = micro()[name] || micro().info;
        if (name !== 'busy') return frameOf(pose);
        // Room for the pieces to jostle, in units at the size they'll be drawn.
        return frameOf(pose, JOSTLE_PX / this.scaleOf(frameOf(pose)));
      }
      if (name === 'row' || name === 'info' || (name === 'busy' && this.compact())) return FRAME.row;
      if (name === 'success' || name === 'brand') return FRAME.a;
      if (name === 'warning-formed') return frameOf(POSES.warning, 8);
      if (name === 'error-formed') return frameOf(POSES.error, 8);
      return FRAME.canvas;
    }
    frameTo(name, fresh) {
      this.frameName = name;
      const to = this.frameFor(name), ft = ++this.frameTok;
      if (fresh || this.tier === 'stage') { this.box = to; this.touch(); return Promise.resolve(true); }
      const from = [...this.box];
      return this.animate(280, E.move, e => { this.box = from.map((v, i) => v + (to[i] - v) * e); }, () => ft === this.frameTok);
    }

    // ---------- moves ----------
    // Every move runs to the end once started; a new state waits for it.
    tweenTo(to, ms, ease, tk) {
      const from = clone(this.cur);
      this.moving = this.animate(ms, ease, e => { this.cur = lerpPose(from, to, e); }).then(() => { this.place(clone(to)); this.moving = null; });
      return this.moving.then(() => tk === this.token);
    }
    moveTo(to, ms, ease) {
      const from = clone(this.cur);
      return this.animate(ms, ease, e => { this.cur = lerpPose(from, to, e); }).then(() => this.place(clone(to)));
    }
    // One piece at a time, along planned curves, each in its own gait.
    async travelTo(to, tk, prefer) {
      const steps = known(this.cur, to, prefer) || await planLive(this.cur, to, prefer);
      if (tk !== this.token) return false; // replaced while planning: nothing has moved
      for (const st of steps) {
        const ms = Math.max(300, Math.min(640, 220 + pathLen(st.path) * .95)) * this.pace;
        const gait = this.modeNow === 'full' ? {blue: this.register, teal: this.weighted, disc: this.elastic}[st.id] : null;
        let after = null;
        this.moving = (gait ? gait.call(this, st, ms) : this.glide(st, ms))
          .then(a => { after = a && a.after; this.place({...this.cur, [st.id]: {...st.path.b}}); this.moving = null; });
        await this.moving;
        if (tk !== this.token) return false; // stop between pieces, never mid-flight; what runs on after a landing finishes by itself
        await Promise.all([this.pause(40 * this.pace), after]);
      }
      this.place(clone(to));
      return tk === this.token;
    }
    glide(st, ms) {
      return this.animate(ms, E.move, e => { this.cur = {...this.cur, [st.id]: pieceAt(st.path, e)}; }).then(() => null);
    }
    // A gait resolves when its piece lands, with {after}: what runs on after the landing (never awaited by a new state).
    // The largest share of a bend that keeps the planned clearance, or 0. bentAt(k) lists [unbent, bent] poses.
    bendable(bentAt) {
      return BENDS.find(k => bentAt(k).every(([base, bent]) => holdsClear(base, bent))) || 0;
    }
    // ---------- gaits (SPEC section 4.2): each lands within 640 ms ----------
    // The tile registers: it lands a touch past its seat and above it, holds, then drops into register.
    async register(st, ms) {
      const {path} = st, hold = 70 * this.pace, drop = 90 * this.pace, T = Math.min(ms * .85, 640 * this.pace - hold - drop);
      const h = heading(path, 1), over = [h[0] * 8, h[1] * 8 - 8], state = this.cur;
      const at = (e, k) => { const o = pieceAt(path, e), w = k * e * e; o.x += over[0] * w; o.y += over[1] * w; return o; };
      const k = this.bendable(k => Array.from({length: 16}, (_, i) => {
        const e = (i + 1) / 16;
        return [{...state, blue: pieceAt(path, e)}, {...state, blue: at(e, k)}];
      }));
      if (!k) return this.glide(st, ms);
      await this.animate(T, E.out, e => { this.cur = {...this.cur, blue: at(e, k)}; });
      await this.pause(hold);
      const from = this.cur.blue, seat = {...path.b};
      await this.animate(drop, E.snap, e => { this.cur = {...this.cur, blue: lerpObj(from, seat, e)}; });
      return null;
    }
    // The mesh is weighted: it rocks back on its trailing corner, travels heavily, then tips onto its
    // leading corner as it lands and nudges what it lands against.
    async weighted(st, ms) {
      const {path} = st, a = path.a, b = path.b, dir = Math.sign(b.x - a.x);
      if (Math.abs(b.x - a.x) < 24) return this.glide(st, ms); // a lean needs a sideways move
      const wind = 110 * this.pace, T = Math.min(ms * .9, 400 * this.pace), state = this.cur;
      const at = (e, lean, back) => { const o = pieceAt(path, e); o.x -= dir * 4 * back; return tilt(o, -dir * 3.5 * lean, cornerOf(o, -dir)); };
      const k = this.bendable(k => [[0, 1, 1], ...Array.from({length: 16}, (_, i) => [(i + 1) / 16])].map(([e, lean, back]) => {
        lean ??= Math.max(0, 1 - e * 2.5); back ??= 1 - e;
        return [{...state, teal: pieceAt(path, e)}, {...state, teal: at(e, k * lean, k * back)}];
      }));
      if (!k) return this.glide(st, ms);
      await this.animate(wind, E.windup, e => { this.cur = {...this.cur, teal: at(0, k * e, k * e)}; });
      await this.animate(T, E.heavy, e => { this.cur = {...this.cur, teal: at(e, k * Math.max(0, 1 - e * 2.5), k * (1 - e))}; });
      // After the landing, drawn over the pose so it never holds up a new state.
      const end = {...this.cur, teal: {...b}}, tipK = this.bendable(k => [[end, {...end, teal: tilt(end.teal, dir * 2.2 * k, cornerOf(end.teal, dir))}]]);
      const tipped = {...end, teal: tilt(end.teal, dir * 2.2 * tipK, cornerOf(end.teal, dir))};
      const near = IDS.filter(id => id !== 'teal' && (end[id].x - b.x) * dir > 0 && gap(end, 'teal', id) < G + 10)
        .sort((p, q) => gap(end, 'teal', p) - gap(end, 'teal', q))[0];
      const pushed = near && holdsClear(tipped, {...tipped, [near]: {...end[near], x: end[near].x + dir * 3}}) ? near : null;
      return {after: Promise.all([
        tipK ? this.runOn('teal', 130 * this.pace, r => ({deg: dir * 2.2 * tipK * Math.sin(Math.PI * r), side: dir})) : null,
        pushed ? this.runOn(pushed, 150 * this.pace, r => ({dx: dir * 3 * Math.sin(Math.PI * r)})) : null,
      ])};
    }
    // The disc is elastic: it stretches along its path as it speeds up and squashes as it lands.
    async elastic(st, ms) {
      const {path} = st, state = this.cur, stretch = (r, k) => 1 + .16 * k * moveSlope(r) / MOVE_PEAK;
      const bent = (r, k) => { const e = E.move(r), d = pieceAt(path, e), h = heading(path, e), sx = stretch(r, k); d.bend = {sx, sy: 1 / sx, ang: Math.atan2(h[1], h[0])}; return d; };
      const k = this.bendable(k => Array.from({length: 15}, (_, i) => {
        const r = (i + 1) / 16;
        return [{...state, disc: pieceAt(path, E.move(r))}, {...state, disc: bent(r, k)}];
      }));
      const end = {...state, disc: {...path.b}}, h = heading(path, 1), ang = Math.atan2(h[1], h[0]);
      const squashK = this.bendable(k => [[end, {...end, disc: {...path.b, bend: {sx: 1 - .12 * k, sy: 1 + .12 * k, ang}}}]]);
      if (!k && !squashK) return this.glide(st, ms);
      const bt = ++this.bendTok;
      await this.animate(ms, E.linear, (_, r) => {
        this.cur = {...this.cur, disc: pieceAt(path, E.move(r))};
        if (bt !== this.bendTok) return;
        const b = k ? bent(r, k).bend : null;
        this.bend = b && b.sx > 1.001 ? b : null;
      });
      if (bt === this.bendTok) this.bend = null;
      if (!squashK) return null;
      return {after: this.animate(300, E.punchBack, e => { this.bend = {sx: 1 - .12 * squashK * (1 - e), sy: 1 + .12 * squashK * (1 - e), ang}; }, () => bt === this.bendTok)
        .then(() => { if (bt === this.bendTok) { this.bend = null; this.touch(); } })};
    }
    // Runs on after a landing, over the pose: {deg, side} tips a piece on a bottom corner, {dx} nudges it.
    runOn(id, ms, at) {
      const t = ++this.afterTok[id];
      return this.animate(ms, E.linear, (_, r) => { this.after[id] = at(r); }, () => t === this.afterTok[id])
        .then(() => { if (t === this.afterTok[id]) { delete this.after[id]; this.touch(); } });
    }
    // The pose as drawn: the pose, with anything running on after a landing.
    shown() {
      const {after} = this;
      if (!after.blue && !after.teal && !after.disc) return this.cur;
      const q = {...this.cur};
      for (const id of IDS) {
        const o = after[id];
        if (!o) continue;
        let p = o.dx ? {...q[id], x: q[id].x + o.dx} : q[id];
        if (o.deg && id !== 'disc') p = tilt(p, o.deg, cornerOf(p, o.side));
        q[id] = p;
      }
      return q;
    }
    // The first move out of an outcome: all three at once. The mesh hops over the tile if they swap sides.
    openTo(target, tk) {
      const from = clone(this.cur), swap = (from.teal.x > from.blue.x) !== (target.teal.x > target.blue.x);
      this.moving = this.animate(420, E.move, e => {
        const q = lerpPose(from, target, e), s = Math.sin(Math.PI * e);
        if (swap) { q.teal.y -= 70 * s; q.blue.y += 30 * s; }
        this.cur = q;
      }).then(() => { this.place(clone(target)); this.moving = null; });
      return this.moving.then(() => tk === this.token);
    }
    // Only the newest colour change runs, so two fades never fight over a frame.
    colourTo(target, ms, delays = {blue: 0, teal: 0, disc: 0}) {
      const ct = ++this.colourTok, from = {...this.cols}, longest = ms + Math.max(...Object.values(delays));
      return this.animate(longest, E.linear, (e, p) => {
        const now = p * longest, next = {};
        for (const k of IDS) next[k] = mixC(from[k], target[k], E.colour(Math.max(0, Math.min(1, (now - delays[k]) / ms))));
        this.cols = next;
      }, () => ct === this.colourTok);
    }
    isCat() { return IDS.every(id => same(this.cols[id], CAT[id])); }
    async assemble(a, target, tk) {
      const open = seated(this.cur);
      if (open && !await this.travelTo(standOff(this.cur), tk, ['teal'])) return false; // out of the A: the mesh opens first
      const sp = spreadFor(a, this.cur, open); // everyone apart at once
      if (simulClear(this.cur, sp)) { if (!await this.tweenTo(sp, 380 * this.pace, E.move, tk)) return false; }
      else if (!await this.travelTo(sp, tk, IDS)) return false;
      const sl = slotsFor(a, this.cur); // dockers round to their sides
      if (!await this.travelTo(sl, tk, a.order.slice(1))) return false;
      return this.travelTo(target, tk, a.order); // anchor to the middle, others in
    }

    // ---------- states ----------
    // How a shape looks once it has finished, in this glyph's geometry.
    heldPose(state) {
      if (state === 'entrance') return POSES.master;
      if (this.tier === 'micro') return micro()[state] || micro().info;
      return {success: POSES.master, warning: POSES.warning, error: POSES.error}[state] || rest();
    }
    heldColours(state) {
      const status = this.view.status();
      if (state === 'warning') return all(status.warning);
      if (state === 'error') return all(status.error);
      return state === 'success' && this.tier === 'micro' ? all(status.complete) : {...CAT};
    }
    // Anything running on after a landing stops where it is drawn: the pose is the pose.
    unbend() {
      this.bend = null; this.bendTok++;
      for (const id of IDS) this.afterTok[id]++;
      this.after = {};
    }
    placeHeld(state) {
      this.unbend();
      this.load = null;
      this.cols = this.heldColours(state);
      this.frameName = state === 'warning' || state === 'error' ? `${state}-formed` : state;
      this.box = this.frameFor(this.frameName);
      this.place(clone(this.heldPose(state)));
    }
    // Hand over a live visual pose (e.g. from the export relay layer) so the next
    // state animates seamlessly from where the pieces are on screen right now.
    seedPose(pose) {
      if (!pose || !pose.blue || !pose.teal || !pose.disc) return;
      this.unbend();
      this.clearSparks();
      this.chromaTask = null;
      this.load = null;
      this.nudging = null;
      this.moving = null;
      this.opacity = 1;
      this.fx = emptyFx();
      this.cols = {...CAT};
      this.cur = clone(pose);
      this.fresh = false;
      this.dirty = true;
    }
    async run(state, asset = null, how = null) {
      const tk = ++this.token;
      const wasMode = this.modeNow;
      const nextMode = this.mode();
      this.state = state;
      this.asset = asset;
      this.settled = false;
      this.formed = false;
      if (nextMode === 'full' && wasMode === 'full' && how !== 'hold' && how !== 'place') {
        // Full mode retargets immediately from the live orbit/morph pose (no blocking 2.4 s wait).
        this.unbend();
        this.clearSparks();
        this.chromaTask = null;
        this.load = null;
        this.nudging = null;
        this.moving = null;
        this.opacity = 1;
        this.colourTok++;
        this.fx = emptyFx();
        const stale = this.tasks.splice(0);
        for (const task of stale) task.resolve(false);
      } else if (this.moving) {
        await this.moving; // Calm/Off: let the piece in flight land first
      }
      if (tk !== this.token) return;
      if (wasMode === 'full' && nextMode !== 'full') {
        this.unbend();
        this.fx.dsx = this.fx.dsy = 1;
        this.fx.punch = 1;
        this.fx.ringOp = 0;
        this.fx.ringR = 0;
        this.fx.chroma = 0;
        this.fx.chromaAge = 0;
        this.clearSparks();
        this.cur = cleanPose(this.cur);
        this.touch();
      }
      if (state !== 'success') { this.fx.chroma = 0; this.fx.chromaAge = 0; this.clearSparks(); }
      // A nudge isn't a move in flight: the pieces just step back to their seats, at most 3 px.
      if (this.nudging) { this.place(cleanPose(this.nudging)); this.nudging = null; }
      this.pace = 1;
      this.modeNow = this.mode();
      if (how === 'place') {
        if (state !== 'busy') { this.placeHeld(state); this.formed = this.settled = true; return; }
        this.fresh = true;
      }
      const fresh = this.fresh;
      this.fresh = false;
      if (how === 'hold') await this.runHold(tk);
      else if (state === 'entrance' && this.modeNow !== 'full') { this.placeHeld(state); this.onEntrance?.(); }
      else if (state === 'entrance') await this.fullEntrance(tk, fresh);
      else if (this.modeNow === 'off') await this.runStill(tk, fresh);
      else if (this.tier === 'micro') await this.runMicro(tk, fresh);
      else if (this.modeNow === 'full') {
        if (state === 'busy') await (asset ? this.runLoader(asset, tk, fresh) : this.compact() ? this.runCompact(tk, fresh) : this.fullBusy(tk, fresh));
        else if (state === 'success') await this.fullSuccess(tk);
        else if (state === 'warning') await this.fullWarning(tk);
        else if (state === 'error') await this.fullError(tk);
        else if (state === 'brand') await this.fullBrand(tk);
        else await this.fullInfo(tk, fresh);
      } else if (state === 'busy') await (asset ? this.runLoader(asset, tk, fresh) : this.compact() ? this.runCompact(tk, fresh) : this.runWorking(tk, fresh));
      else if (state === 'success') await this.runSuccess(tk);
      else if (state === 'warning') await this.runWarning(tk);
      else if (state === 'error') await this.runError(tk);
      else if (state === 'brand') await this.runBrand(tk);
      else await this.runInfo(tk, fresh);
      if (tk === this.token) { this.formed = state !== 'busy'; this.settled = true; }
    }
    // Off, or system reduced motion: no travel. Each state is a still pose, and the whole glyph
    // cross-fades between them. This is the only fade allowed, and only for accessibility.
    async crossFade(tk, change) {
      const from = this.opacity ?? 1;
      this.moving = this.animate(150 * from, E.linear, e => { this.opacity = from * (1 - e); }).then(() => { this.moving = null; });
      await this.moving;
      if (tk !== this.token) return false;
      change();
      this.moving = this.animate(150, E.linear, e => { this.opacity = e; }).then(() => { this.opacity = 1; this.touch(); this.moving = null; });
      await this.moving;
      return tk === this.token;
    }
    stillPose() {
      if (this.state !== 'busy') return this.heldPose(this.state);
      if (this.tier === 'micro') return micro().busy;
      return this.asset || this.compact() ? rest() : fits()[0].contact;
    }
    async runStill(tk, fresh) {
      const state = this.state, pose = this.stillPose();
      const change = () => {
        this.unbend();
        this.clearSparks();
        this.load = null;
        this.fx = emptyFx();
        this.cols = this.heldColours(state);
        this.frameName = state === 'busy' ? (this.asset ? 'row' : 'busy') : state === 'warning' || state === 'error' ? `${state}-formed` : state;
        this.box = this.frameFor(this.frameName);
        this.place(clone(pose));
      };
      if (fresh) change();
      else if (!await this.crossFade(tk, change)) return;
      if (state !== 'success' || this.tier === 'micro') return;
      // Complete still changes colour: green after a beat, then home.
      if (!await this.sleep(120, tk)) return;
      await this.colourTo(all(this.view.status().complete), 240);
      if (!await this.sleep(160, tk)) return;
      await this.colourTo(CAT, 380);
    }
    // The shape is already formed and the setting changed: stay on it, in the new setting's way.
    async runHold(tk) {
      const state = this.state, pose = this.heldPose(state), cols = this.heldColours(state);
      if (this.modeNow === 'off') {
        await this.crossFade(tk, () => { this.cols = cols; this.place(clone(pose)); });
        return;
      }
      this.colourTo(cols, 200);
      if (!await this.tweenTo(pose, 240, E.rest, tk)) return;
      if (state === 'warning' && this.wobbles()) await this.wobble(tk);
    }
    wobbles() { return this.tier === 'stage' && this.modeNow === 'full'; }
    // Micro: a static shape with one short settle, and a small jostle while busy (SPEC section 5).
    async runMicro(tk, fresh) {
      const name = this.state === 'brand' ? 'success' : this.state, base = micro()[name], status = this.view.status();
      const target = {success: all(status.complete), warning: all(status.warning), error: all(status.error)}[name] || CAT;
      this.load = null;
      this.frameTo(name, true);
      const cur = this.cur = clone(base), out = this.outward(base, name === 'busy' || name === 'info');
      const offset = (id, by) => { cur[id].x = base[id].x + out[id][0] * by; cur[id].y = base[id].y + out[id][1] * by; };
      if (name !== 'busy') {
        // Shape first, then colour: the status colour only arrives once the shape has come together.
        if (!fresh && !this.isCat()) this.cols = {...CAT};
        const colour = this.pause(100).then(() => this.colourTo(target, 100));
        await this.animate(200, E.out, e => { for (const id of IDS) offset(id, 1 - e); });
        await colour;
        return;
      }
      this.cols = {...CAT};
      this.touch();
      if (this.modeNow === 'full') await this.fullNudge(base, tk);
      else await this.nudge(base, tk);
    }
    // Sequential Pixel-dot hop wave (mesh -> tile -> disc, 2.5-3.5 px arc + landing squash) in Full mode.
    async fullNudge(base, tk) {
      const cur = this.cur = cleanPose(base);
      const u = HOP_PX / this.scaleOf(this.box);
      const windows = {teal: 0, blue: 0.18, disc: 0.36}, width = 0.48;
      this.nudging = base;
      while (tk === this.token) {
        if (!await this.animate(HOP_MS, E.linear, (_e, p) => {
          for (const id of IDS) {
            const v = (p - windows[id]) / width;
            if (v <= 0 || v >= 1) {
              cur[id].y = base[id].y;
              if (id === 'disc') { this.fx.dsx = 1; this.fx.dsy = 1; }
              else { cur[id].sx = 1; cur[id].sy = 1; }
            } else if (v < 0.72) {
              const air = v / 0.72;
              const h = Math.sin(Math.PI * air);
              const sy = 1 + 0.08 * Math.sin(Math.PI * air);
              cur[id].y = base[id].y - u * h;
              if (id === 'disc') { this.fx.dsx = 1 / sy; this.fx.dsy = sy; }
              else { cur[id].sx = 1 / sy; cur[id].sy = sy; }
            } else {
              const sq = (v - 0.72) / 0.28;
              const sy = 1 - 0.10 * Math.sin(Math.PI * sq);
              cur[id].y = base[id].y;
              if (id === 'disc') { this.fx.dsx = 1 / sy; this.fx.dsy = sy; }
              else { cur[id].sx = 1 / sy; cur[id].sy = sy; }
            }
          }
        }, () => tk === this.token)) return;
      }
    }
    // Which way each piece moves in a nudge, as units at the size it's drawn. In the row the ends move
    // outwards and the tile lifts. Elsewhere each piece moves away from the middle.
    outward(base, row) {
      const cx = (base.blue.x + base.teal.x + base.disc.x) / 3, cy = (base.blue.y + base.teal.y + base.disc.y) / 3;
      const u = JOSTLE_PX / this.scaleOf(this.box), out = {};
      for (const id of IDS) {
        const v = row ? {blue: [0, -1], teal: [-1, 0], disc: [1, 0]}[id] : [base[id].x - cx, base[id].y - cy], l = Math.hypot(...v) || 1;
        out[id] = [v[0] / l * u, v[1] / l * u];
      }
      return out;
    }
    // Each piece moves out and back in turn, so they never line up into a shape.
    async nudge(base, tk) {
      const cur = this.cur = clone(base), out = this.outward(base, true), windows = {blue: 0, teal: .16, disc: .32}, width = .5;
      this.nudging = base;
      while (tk === this.token) {
        if (!await this.animate(JOSTLE_MS, E.linear, (e, p) => {
          for (const id of IDS) {
            const u = (p - windows[id]) / width, s = u > 0 && u < 1 ? Math.sin(Math.PI * u) : 0;
            cur[id].x = base[id].x + out[id][0] * s * s;
            cur[id].y = base[id].y + out[id][1] * s * s;
          }
        }, () => tk === this.token)) return;
      }
    }
    // Working at 32 to 47 px: the hop wave in Full, the nudge in Calm, in the row's own geometry.
    async runCompact(tk, fresh) {
      this.frameTo('busy', fresh);
      if (!this.isCat()) this.colourTo(CAT, 240);
      if (fresh) this.place(clone(rest()));
      else if (!atRest(this.cur)) {
        if (this.modeNow === 'full') { if (!await this.retargetTo(rest(), 320, E.out, tk, {hop: true, clean: true})) return; }
        else if (!await this.openTo(rest(), tk)) return;
      }
      if (this.modeNow === 'full') await this.fullNudge(rest(), tk);
      else await this.nudge(rest(), tk);
    }
    // ---------- Full-mode Pixel choreography (Motion v3 / B1 Twin-Jaw Side Clamp) ----------
    retargetTo(target, ms, easeFn, tk, opts = {}) {
      const from = clone(this.cur), hop = opts.hop, clean = opts.clean !== false;
      this.moving = this.animate(ms, easeFn, e => {
        const q = lerpPoseFull(from, target, e);
        if (hop) {
          const s = Math.sin(Math.PI * e);
          const swap = (from.teal.x > from.blue.x) !== (target.teal.x > target.blue.x);
          if (swap) { q.teal.y -= 76 * s; q.blue.y += 28 * s; }
          else if (opts.hopY) { q.teal.y -= opts.hopY * 0.65 * s; q.blue.y -= opts.hopY * s; q.disc.y -= opts.hopY * 0.35 * s; }
        }
        this.cur = q;
      }, () => tk === this.token).then(ok => {
        if (ok && tk === this.token) this.place(clean ? cleanPose(target) : clone(target));
        this.moving = null;
        return ok;
      });
      return this.moving.then(ok => Boolean(ok) && tk === this.token);
    }
    async fullBusy(tk, fresh) {
      this.frameTo('busy', fresh);
      if (!this.isCat()) this.colourTo(CAT, 220);
      this.lastFit = 0;
      if (fresh) this.place(orbitPose(0));
      else if (!await this.retargetTo(orbitPose(0), 320, E.out, tk, {clean: false})) return;
      const PERIOD = 2400;
      while (tk === this.token) {
        if (!await this.animate(PERIOD, E.linear, (_e, p) => {
          this.cur = orbitPose(p);
          this.bend = discVelocityBend(p);
        }, () => tk === this.token)) {
          if (tk === this.token) this.bend = null;
          return;
        }
      }
    }
    spawnSparks(cx, cy, count, tk) {
      const kinds = ['circle', 'pill', 'diamond'];
      const n = Math.min(16, Math.max(0, count));
      const sparks = [];
      for (let i = 0; i < n; i++) {
        const ang = (i / n) * Math.PI * 2 + (i % 2 === 0 ? 0.12 : -0.14);
        const speed = 220 + (i % 3) * 78;
        sparks.push({
          kind: kinds[i % kinds.length],
          x: cx + Math.cos(ang) * 28,
          y: cy + Math.sin(ang) * 28,
          vx: Math.cos(ang) * speed,
          vy: Math.sin(ang) * speed - 40,
          rot: (ang * 180) / Math.PI + (i % 2 === 0 ? 22 : -22),
          size: 11 + (i % 3) * 4,
          colour: SPARK_COLOURS[i % SPARK_COLOURS.length],
          age: 0,
          life: 520 + (i % 4) * 65,
        });
      }
      this.fx.sparks = sparks;
      const st = ++this.sparkTok;
      const maxLife = Math.max(...sparks.map(s => s.life));
      const base = sparks.map(s => ({x: s.x, y: s.y, rot: s.rot}));
      return this.animate(maxLife, E.linear, (_e, p) => {
        const ms = p * maxLife, alive = [];
        for (let i = 0; i < sparks.length; i++) {
          const s = sparks[i];
          if (ms >= s.life) continue;
          const t = ms / 1000;
          s.age = ms;
          s.x = base[i].x + s.vx * t * (1 - 0.35 * (ms / s.life));
          s.y = base[i].y + s.vy * t + 140 * t * t;
          s.rot = base[i].rot + (i % 2 === 0 ? 110 : -110) * (ms / s.life);
          alive.push(s);
        }
        this.fx.sparks = alive;
      }, () => st === this.sparkTok && tk === this.token && this.modeNow === 'full' && this.tier === 'stage')
        .then(() => { if (st === this.sparkTok) { this.fx.sparks = []; this.touch(); } });
    }
    b1CockPose(M, extra = 0) {
      const jaw = JAW_SPREAD + extra, rot = JAW_ROT + (extra ? 0.5 : 0);
      return {
        blue: {...M.blue, x: M.blue.x - jaw, rot: -rot},
        teal: {...M.teal, x: M.teal.x + jaw, rot},
        disc: {...M.disc},
      };
    }
    async fullSuccess(tk) {
      const M = POSES.master, fx = this.fx;
      const framed = this.frameTo('success');
      if (!this.isCat()) this.colourTo(CAT, 180);
      const cock = this.b1CockPose(M, 0), pulled = this.b1CockPose(M, JAW_EXTRA);
      // Phase 1: arc immediately from live pose into twin-jaw cock stance.
      if (!await this.retargetTo(cock, 360, E.out, tk, {hop: true, clean: true})) return;
      // Phase 2: 65 ms anticipation hold (subtle extra pull-back over first 40 ms).
      if (!await this.animate(65, E.linear, (_e, p) => {
        const pull = clamp01(p / 0.6);
        this.cur = lerpPose(cock, pulled, pull);
      }, () => tk === this.token)) return;
      // Phase 3: 90 ms accelerating inward twin-jaw side clamp pinching disc 0.76 x 1.28.
      const clamped = {
        blue: {...M.blue, x: M.blue.x + 6, rot: 0},
        teal: {...M.teal, x: M.teal.x - 6, rot: 0},
        disc: {...M.disc},
      };
      if (!await this.animate(90, E.linear, (_e, p) => {
        this.cur = lerpPose(pulled, clamped, easeIn(p));
        const pinch = clamp01((p - 0.30) / 0.50);
        fx.dsx = lerp(1, 0.76, pinch);
        fx.dsy = lerp(1, 1.28, pinch);
      }, () => tk === this.token)) return;
      fx.dsx = 0.76; fx.dsy = 1.28; fx.punch = 1.07;
      this.cur = clone(clamped);
      this.formed = true;
      window.AtelierFoley?.click();
      // Phase 4: crisp 24 ms impact hitstop.
      if (!await this.sleep(24, tk)) return;
      // Phase 5: recoil + spring lock + green wash + Contact Light + ripple + 16 Stage SVG sparks.
      const green = this.view.status().complete;
      const colour = this.colourTo(all(green), 220, {disc: 0, blue: 60, teal: 120});
      fx.ringC = green;
      const ripple = this.tier !== 'stage' ? null : this.animate(620, E.out, (e, p) => {
        fx.ringR = 60 + e * 140; fx.ringW = 12 * Math.pow(1 - p, .6); fx.ringOp = Math.pow(1 - p, 1.4);
      }, () => tk === this.token);
      this.chromaTask = null;
      if (this.tier === 'stage') {
        const smooth = x => { const c = clamp01(x); return c * c * (3 - 2 * c); };
        this.chromaTask = this.animate(1160, E.linear, (_e, p) => {
          const age = p * 1160;
          fx.chromaAge = age;
          fx.chroma = smooth(age / 140) * (1 - smooth((age - 620) / 540));
        }, () => tk === this.token && this.modeNow === 'full' && this.tier === 'stage')
          .then(() => {
            if (tk === this.token && this.modeNow === 'full') {
              fx.chroma = 0; fx.chromaAge = 0; this.touch();
            }
          });
      }
      const sparkTask = this.tier === 'stage' ? this.spawnSparks(M.disc.x, M.disc.y, 16, tk) : null;
      const recoilPose = {blue: {...M.blue, x: M.blue.x - 3.5, rot: 0}, teal: {...M.teal, x: M.teal.x + 3.5, rot: 0}, disc: {...M.disc}};
      const springDisc = this.animate(320, E.linear, (_e, p) => {
        const s = springSolve(p, 0.38, 16);
        fx.dsx = lerp(0.76, 1, s); fx.dsy = lerp(1.28, 1, s);
      }, () => tk === this.token).then(() => { if (tk === this.token) { fx.dsx = 1; fx.dsy = 1; } });
      const springPunch = this.animate(280, E.linear, (_e, p) => {
        fx.punch = lerp(1.09, 1, springSolve(p, 0.48, 15));
      }, () => tk === this.token).then(() => { if (tk === this.token) fx.punch = 1; });
      const lock = this.animate(85, E.out, e => { this.cur = lerpPose(clamped, recoilPose, e); }, () => tk === this.token)
        .then(ok => ok && this.animate(190, E.linear, (_e, p) => {
          this.cur = lerpPose(recoilPose, M, springSolve(p, 0.48, 15));
        }, () => tk === this.token));
      await Promise.all([lock, springDisc, springPunch, ripple, colour, framed]);
      if (tk !== this.token) return;
      this.place(cleanPose(M));
      if (!await this.sleep(160, tk)) return;
      await this.colourTo(CAT, 380);
      await Promise.all([this.chromaTask, sparkTask]);
      if (tk === this.token) {
        fx.chroma = 0; fx.chromaAge = 0; fx.sparks = [];
        fx.punch = 1; fx.dsx = 1; fx.dsy = 1;
        this.touch();
      }
    }
    async fullWarning(tk) {
      const W = POSES.warning, alive = () => tk === this.token;
      this.frameTo('warning');
      if (!this.isCat()) this.colourTo(CAT, 180);
      const from = clone(this.cur);
      // Staggered bottom-up stack: disc anchors the dot, mesh lands as stem, tile arcs onto top.
      if (!await this.animate(440, E.linear, (_e, p) => {
        const pd = E.out(clamp01(p / 0.56));
        const pt = E.out(clamp01((p - 0.10) / 0.68));
        const pb = E.out(clamp01((p - 0.20) / 0.80));
        const disc = lerpPieceFull(from.disc, W.disc, pd);
        const teal = lerpPieceFull(from.teal, W.teal, pt);
        const blue = lerpPieceFull(from.blue, W.blue, pb);
        disc.y += 12 * Math.sin(Math.PI * pd);
        teal.y -= 38 * Math.sin(Math.PI * pt);
        blue.y -= 64 * Math.sin(Math.PI * pb);
        // Subtle landing compress on the disc as it anchors the bottom dot.
        const sq = p > 0.50 && p < 0.78 ? Math.sin(Math.PI * ((p - 0.50) / 0.28)) : 0;
        this.fx.dsx = 1 + 0.10 * sq;
        this.fx.dsy = 1 - 0.10 * sq;
        this.cur = {blue, teal, disc};
      }, alive)) return;
      this.fx.dsx = 1; this.fx.dsy = 1;
      this.place(cleanPose(W));
      this.formed = true;
      this.colourTo(all(this.view.status().warning), 200);
      const sway = t => 8 * Math.exp(-2.2 * t) * Math.sin(2 * Math.PI * 1.4 * t);
      if (!this.wobbles()) {
        const swayMs = 820;
        if (!await this.animate(swayMs, E.linear, (_e, p) => {
          const t = p * 0.82, w = (1 - p) * (1 - p);
          this.cur = warningPose(WREST.th + sway(t) * (0.4 + 0.6 * w), WREST.ph - 0.6 * sway(Math.max(0, t - 0.08)) * (0.4 + 0.6 * w));
        }, alive)) return;
        this.place(cleanPose(W));
        await this.frameTo('warning-formed');
        return;
      }
      if (!await this.animate(1600, E.linear, (_e, p) => {
        const t = p * 1.6, w = (1 - p) * (1 - p);
        this.cur = warningPose(WREST.th + sway(t) * (0.35 + 0.65 * w), WREST.ph - 0.6 * sway(Math.max(0, t - 0.08)) * (0.35 + 0.65 * w));
      }, alive)) return;
      await this.wobble(tk);
    }
    async fullError(tk) {
      const X = POSES.error;
      this.frameTo('error');
      if (!this.isCat()) this.colourTo(CAT, 180);
      const wide = {
        blue: {...X.blue, x: 240 - 96, rot: -62, m: 1, morph: 'bar', morphAmt: 1},
        teal: {...X.teal, x: 240 + 96, rot: 62, m: 1, morph: 'bar', morphAmt: 1},
        disc: {...X.disc, y: 120},
      };
      // Phase 1: morph into bars & cock wide to opposite sides.
      if (!await this.retargetTo(wide, 320, E.out, tk, {clean: false})) return;
      // Phase 2: 110 ms accelerating clamp shut into +-42 deg.
      const slammed = {
        blue: {...X.blue, m: 1, morph: 'bar', morphAmt: 1},
        teal: {...X.teal, m: 1, morph: 'bar', morphAmt: 1},
        disc: {...X.disc},
      };
      if (!await this.animate(110, E.linear, (_e, p) => {
        this.cur = lerpPoseFull(wide, slammed, easeIn(p));
      }, () => tk === this.token)) return;
      this.place(cleanPose(X));
      this.formed = true;
      const colour = this.colourTo(all(this.view.status().error), 200);
      // Phase 3: crisp horizontal +-9u mechanical rattle + brief disc pin squash over 320 ms (2.25 cycles avoids 25 FPS aliasing).
      const rattle = this.animate(320, E.linear, (_e, p) => {
        const dx = 9 * Math.exp(-3.5 * p) * Math.sin(2 * Math.PI * 2.25 * p);
        const q = cleanPose(X);
        q.blue.x += dx; q.teal.x += dx; q.disc.x += dx * 0.65;
        const pin = Math.exp(-6 * p);
        this.fx.dsx = 1 - 0.12 * pin;
        this.fx.dsy = 1 + 0.12 * pin;
        this.cur = q;
      }, () => tk === this.token);
      await Promise.all([rattle, colour, this.frameTo('error-formed')]);
      if (tk === this.token) { this.fx.dsx = 1; this.fx.dsy = 1; this.place(cleanPose(X)); }
    }
    async fullInfo(tk, fresh) {
      const framed = this.frameTo('info', fresh);
      if (!this.isCat()) this.colourTo(CAT, 200);
      if (fresh) { this.place(cleanPose(rest())); await framed; return; }
      const from = clone(this.cur), R = rest();
      await Promise.all([
        this.animate(360, E.linear, (_e, p) => {
          const s = springSolve(p, 0.42, 14), hop = Math.sin(Math.PI * p);
          const q = lerpPoseFull(from, R, s);
          q.blue.y -= 28 * hop; q.teal.y -= 20 * hop; q.disc.y -= 16 * hop;
          this.cur = q;
        }, () => tk === this.token),
        framed,
      ]);
      if (tk === this.token) this.place(cleanPose(R));
    }
    async fullBrand(tk) {
      // Non-status B1 lock-in (category colours only, never green/click/sparks).
      const M = POSES.master, cock = this.b1CockPose(M, 0), pulled = this.b1CockPose(M, JAW_EXTRA);
      this.frameTo('brand');
      this.colourTo(CAT, 200);
      if (!await this.retargetTo(cock, 360, E.out, tk, {hop: true, clean: true})) return;
      if (!await this.animate(65, E.linear, (_e, p) => { this.cur = lerpPose(cock, pulled, clamp01(p / 0.6)); }, () => tk === this.token)) return;
      const clamped = {blue: {...M.blue, x: M.blue.x + 5, rot: 0}, teal: {...M.teal, x: M.teal.x - 5, rot: 0}, disc: {...M.disc}};
      if (!await this.animate(90, E.linear, (_e, p) => {
        this.cur = lerpPose(pulled, clamped, easeIn(p));
        const pinch = clamp01((p - 0.30) / 0.50);
        this.fx.dsx = lerp(1, 0.78, pinch); this.fx.dsy = lerp(1, 1.24, pinch);
      }, () => tk === this.token)) return;
      if (!await this.sleep(24, tk)) return;
      const recoilPose = {blue: {...M.blue, x: M.blue.x - 3.5, rot: 0}, teal: {...M.teal, x: M.teal.x + 3.5, rot: 0}, disc: {...M.disc}};
      await Promise.all([
        this.animate(260, E.linear, (_e, p) => {
          const s = springSolve(p, 0.48, 15);
          this.cur = p < 0.3 ? lerpPose(clamped, recoilPose, p / 0.3) : lerpPose(recoilPose, M, s);
          this.fx.dsx = lerp(0.78, 1, s); this.fx.dsy = lerp(1.24, 1, s);
        }, () => tk === this.token),
      ]);
      if (tk === this.token) { this.fx.dsx = 1; this.fx.dsy = 1; this.place(cleanPose(M)); }
    }
    // Miniature ~1.1 s B1 Twin-Jaw Side Clamp header logo entrance. Category colours only; no green, click, punch, ripple or sparks.
    async fullEntrance(tk, fresh) {
      const M = POSES.master, start = fresh ? logoStart() : clone(this.cur);
      const cock = this.b1CockPose(M, 0), pulled = this.b1CockPose(M, JAW_EXTRA);
      const clamped = {blue: {...M.blue, x: M.blue.x + 5, rot: 0}, teal: {...M.teal, x: M.teal.x - 5, rot: 0}, disc: {...M.disc}};
      const recoilPose = {blue: {...M.blue, x: M.blue.x - 3.5, rot: 0}, teal: {...M.teal, x: M.teal.x + 3.5, rot: 0}, disc: {...M.disc}};
      const mid = {
        blue: {...M.blue, x: 240 - 70, y: 175, w: M.blue.w * 0.72, h: 260 * 0.72, rot: -14, morph: 'squircle', morphAmt: 0.65},
        teal: {...M.teal, x: 240 + 70, y: 175, w: M.teal.w * 0.72, h: 260 * 0.72, rot: 14, morph: 'pill', morphAmt: 0.65},
        disc: {...M.disc, x: M.disc.x, y: M.disc.y - 22},
      };
      this.frameTo('entrance', true);
      if (fresh) this.place(clone(start));
      this.cols = {...CAT};
      this.fx.punch = 1; this.fx.ringOp = 0; this.fx.chroma = 0; this.fx.sparks = [];
      const TOTAL = 1100;
      const ok = await this.animate(TOTAL, E.linear, (_e, p) => {
        const ms = p * TOTAL;
        if (ms < 240) {
          this.cur = lerpPoseFull(start, mid, E.out(ms / 240));
          this.fx.dsx = 1; this.fx.dsy = 1;
        } else if (ms < 620) {
          this.cur = lerpPoseFull(mid, cock, E.out((ms - 240) / 380));
          this.fx.dsx = 1; this.fx.dsy = 1;
        } else if (ms < 685) {
          this.cur = lerpPose(cock, pulled, clamp01((ms - 620) / 40));
          this.fx.dsx = 1; this.fx.dsy = 1;
        } else if (ms < 775) {
          const cp = (ms - 685) / 90;
          this.cur = lerpPose(pulled, clamped, easeIn(cp));
          const pinch = clamp01((cp - 0.30) / 0.50);
          this.fx.dsx = lerp(1, 0.76, pinch); this.fx.dsy = lerp(1, 1.28, pinch);
        } else if (ms < 799) {
          this.cur = clone(clamped);
          this.fx.dsx = 0.76; this.fx.dsy = 1.28;
        } else {
          const rp = (ms - 799) / (TOTAL - 799);
          const s = springSolve(rp, 0.48, 15);
          this.cur = rp < 0.28 ? lerpPose(clamped, recoilPose, E.out(rp / 0.28)) : lerpPose(recoilPose, M, s);
          this.fx.dsx = lerp(0.76, 1, s); this.fx.dsy = lerp(1.28, 1, s);
        }
      }, () => tk === this.token);
      if (!ok || tk !== this.token) return;
      this.fx.dsx = 1; this.fx.dsy = 1;
      this.place(cleanPose(M));
      this.onEntrance?.();
    }
    async runInfo(tk, fresh) {
      const framed = this.frameTo('info', fresh);
      if (!this.isCat()) this.colourTo(CAT, 240);
      if (!atRest(this.cur)) await this.openTo(rest(), tk);
      await framed;
    }
    async runWorking(tk, fresh) {
      this.frameTo('busy', fresh);
      if (this.tier === 'inline') this.pace = .8;
      if (!this.isCat()) this.colourTo(CAT, 240);
      const ATT = fits();
      for (let first = true; tk === this.token; first = false) {
        let i;
        do { i = Math.floor(Math.random() * ATT.length); } while (i === this.lastFit);
        const prev = ATT[this.lastFit], a = ATT[i];
        this.lastFit = i;
        if (first && fresh) this.place(clone(a.approach)); // a glyph that has just appeared starts in a fit, never an A
        else if (first) { if (!await this.openTo(a.approach, tk)) return; }
        else if (!STRAIGHT.has(a.name) || !STRAIGHT.has(prev.name)) { if (!await this.assemble(a, a.approach, tk)) return; }
        else if (!await this.travelTo(a.approach, tk, a.order)) return;
        if (!await this.tweenTo(a.contact, 200 * this.pace, E.out, tk)) return; // dock
        if (!await this.tweenTo(a.tap, 120 * this.pace, E.windup, tk)) return; // test the fit
        if (!await this.tweenTo(a.contact, 110 * this.pace, E.snap, tk)) return; // tap
        if (!await this.sleep(180 * this.pace, tk)) return; // not it
      }
    }
    async runLoader(asset, tk, fresh) {
      this.frameTo('row', fresh);
      if (!this.isCat()) this.colourTo(CAT, 240);
      if (fresh) this.place(clone(rest()));
      else if (!atRest(this.cur)) {
        if (this.modeNow === 'full') { if (!await this.retargetTo(rest(), 320, E.out, tk, {hop: true, clean: true})) return; }
        else if (!await this.openTo(rest(), tk)) return;
      }
      const loaders = this.modeNow === 'calm'
        ? {mesh: this.calmMesh, texture: this.calmTexture, material: this.calmMaterial}
        : {mesh: this.loadMesh, texture: this.loadTexture, material: this.loadMaterial};
      this.moving = loaders[asset].call(this, tk).then(() => { this.moving = null; });
      await this.moving;
    }
    async runSuccess(tk) {
      const M = POSES.master;
      const framed = this.frameTo('success');
      if (!this.isCat()) this.colourTo(CAT, 200);
      if (this.cur.teal.x < this.cur.blue.x) { // from the row: the mesh hops over the tile
        const from = clone(this.cur), to = standOff(nudge(M, 16));
        this.moving = this.animate(380, E.move, e => {
          const q = lerpPose(from, to, e), s = Math.sin(Math.PI * e);
          q.teal.y -= 70 * s; q.blue.y += 30 * s;
          this.cur = q;
        }).then(() => { this.place(clone(to)); this.moving = null; });
        await this.moving;
        if (tk !== this.token) return;
      } else if (!await this.tweenTo(standOff(nudge(M, 16)), 340, E.move, tk)) return; // tile and disc to their seats, mesh stands off
      if (!await this.tweenTo(nudge(M, 16), 110, E.out, tk)) return; // the mesh comes in, already wound up
      if (!await this.tweenTo(nudge(M, -3), 80, E.snap, tk)) return; // snap: the mesh presses 3u past its seat
      this.formed = true;
      const effects = this.impact(tk);
      if (!await this.tweenTo(nudge(M, 1), 110, E.recoil, tk)) return; // recoil
      if (!await this.tweenTo(M, 130, E.rest, tk)) return; // rest
      await Promise.all([effects, framed]);
      if (!await this.sleep(160, tk)) return;
      await this.colourTo(CAT, 380);
      if (this.chromaTask) await this.chromaTask;
      if (tk === this.token) { this.fx.chroma = 0; this.fx.chromaAge = 0; this.touch(); }
    }
    // The click: hard contact, squash, punch, ripple, and Stage Contact Light (SPEC §4.3, D21).
    // Impact effects always finish: cutting them off would pop.
    impact(tk = this.token) {
      const {fx} = this, green = this.view.status().complete, colour = this.colourTo(all(green), 220, {disc: 0, blue: 60, teal: 120});
      this.chromaTask = null;
      if (this.modeNow !== 'full') return colour; // Calm: the shape and the colour, without the flourish
      window.AtelierFoley?.click();
      fx.dsx = .88; fx.dsy = 1.12; fx.punch = 1; fx.ringC = green;
      const ripple = this.tier !== 'stage' ? null : this.animate(620, E.out, (e, p) => { fx.ringR = 60 + e * 140; fx.ringW = 12 * Math.pow(1 - p, .6); fx.ringOp = Math.pow(1 - p, 1.4); });
      if (this.tier === 'stage') {
        const smooth = x => { const c = Math.max(0, Math.min(1, x)); return c * c * (3 - 2 * c); };
        this.chromaTask = this.animate(1160, E.linear, (_e, p) => {
          const age = p * 1160;
          fx.chromaAge = age;
          fx.chroma = smooth(age / 140) * (1 - smooth((age - 620) / 540));
        }, () => tk === this.token && this.modeNow === 'full' && this.tier === 'stage')
          .then(() => { fx.chroma = 0; fx.chromaAge = 0; this.touch(); });
      }
      const squash = this.animate(300, E.punchBack, e => { fx.dsx = .88 + (1 - .88) * e; fx.dsy = 1.12 + (1 - 1.12) * e; });
      const punch = this.animate(70, E.punchOut, e => { fx.punch = 1 + .045 * e; })
        .then(() => this.animate(260, E.punchBack, e => { fx.punch = 1.045 - .045 * e; }));
      return Promise.all([ripple, squash, colour, punch]);
    }
    async runWarning(tk) {
      const W = POSES.warning, alive = () => tk === this.token;
      this.frameTo('warning');
      if (!this.isCat()) this.colourTo(CAT, 200); // back to their own colours first
      if (!await this.assemble({...OUT.warning, contact: W}, W, tk)) return; // dot down, stem on the dot, tile on top
      this.formed = true;
      this.colourTo(all(this.view.status().warning), 200);
      // Catch the balance: a few decaying sways, the tile lagging the stem.
      const sway = t => 5 * Math.exp(-2.4 * t) * Math.sin(2 * Math.PI * 1.3 * t);
      if (!this.wobbles()) {
        // One sway and then still.
        const swayMs = 1000 / 1.3 * .8;
        if (!await this.animate(swayMs, E.linear, (e, p) => {
          const t = p / 1.3, w = (1 - p) * (1 - p);
          this.cur = warningPose(WREST.th + sway(t) * w, WREST.ph - .6 * sway(Math.max(0, t - .1)) * w);
        }, alive)) return;
        this.place(clone(W));
        await this.frameTo('warning-formed');
        return;
      }
      if (!await this.animate(1600, E.linear, (e, p) => {
        const t = p * 1.6, w = (1 - p) * (1 - p);
        this.cur = warningPose(WREST.th + sway(t) * w, WREST.ph - .6 * sway(Math.max(0, t - .1)) * w);
      }, alive)) return;
      await this.wobble(tk);
    }
    // Keep wobbling gently for as long as the warning stands.
    async wobble(tk) {
      const alive = () => tk === this.token;
      for (let n = 0; tk === this.token; n++) {
        if (!await this.animate(2600, E.linear, (e, p) => {
          const a = 2 * Math.PI * p, amp = n ? 1 : p;
          this.cur = warningPose(WREST.th + 1.2 * amp * Math.sin(a), WREST.ph - .7 * amp * Math.sin(a - .5) * Math.min(1, (n + p) * 2));
        }, alive)) return;
      }
    }
    async runError(tk) {
      const X = POSES.error, open = clone(X);
      open.blue.rot -= 6; open.teal.rot += 6;
      this.frameTo('error');
      if (!this.isCat()) this.colourTo(CAT, 200);
      if (!await this.assemble({...OUT.error, contact: open}, open, tk)) return; // bar down, bar across, disc pins them
      if (!await this.tweenTo(X, 150, E.out, tk)) return; // clamp shut
      this.formed = true;
      await Promise.all([this.frameTo('error-formed'), this.colourTo(all(this.view.status().error), 200)]);
    }

    // The brand mark's route (the logo's entrance): the tile settles, the mesh waits, the disc comes in, the mesh closes.
    async runBrand(tk) {
      const M = POSES.master, wait = standOff(M);
      this.frameTo('brand');
      this.colourTo(CAT, 240);
      if (!await this.assemble({...OUT.master, contact: wait, fixed: ['teal']}, wait, tk)) return;
      await this.travelTo(M, tk, ['teal']);
    }

    // The header logo's entrance at small sizes. A brand moment and not a status: category colours only,
    // with no green, click, punch or ripple. It ends exactly on the master mark, so the still logo can take over.
    async runEntrance(tk, fresh) {
      const M = POSES.master, start = logoStart();
      this.frameTo('entrance', true);
      if (fresh) this.place(start);
      this.pace = .8;
      // The tile settles and the mesh goes to its stand-off, then the disc comes in and the mesh closes.
      if (!await this.travelTo({blue: M.blue, teal: standOff(M).teal, disc: start.disc}, tk, ['blue', 'teal'])) return;
      if (!await this.travelTo(M, tk, ['disc', 'teal'])) return;
      this.place(clone(M));
      this.onEntrance?.();
    }

    // ---------- loaders (SPEC section 4.7 / Pixel §5.2B): flat and opaque, a pop and never a blend ----------
    async loadMesh(tk) {
      const R = rest(), lift = clone(R);
      lift.teal.y = R.teal.y - 26;
      await this.animate(180, E.linear, (_e, p) => {
        const s = springSolve(p, 0.42, 14);
        this.cur = lerpPose(R, lift, s);
      }, () => tk === this.token);
      let last = -1, flip = 1;
      while (tk === this.token) {
        let i;
        do { i = Math.floor(Math.random() * CONFIGS.length); } while (i === last);
        last = i;
        flip = -flip;
        const from = clone(this.cur), to = clone(lift);
        to.teal.rot = flip * 6;
        to.teal.x = R.teal.x + flip * 7;
        const load = this.load = {kind: 'mesh', lines: CONFIGS[i], w: 0};
        await this.animate(160, E.linear, (_e, p) => {
          const s = springSolve(p, 0.46, 16);
          this.cur = lerpPose(from, to, s);
          load.w = G * Math.min(1.18, s);
        }, () => tk === this.token);
        if (!await this.sleep(210, tk)) break;
        const settleFrom = clone(this.cur);
        if (!await this.animate(130, E.linear, (_e, p) => {
          const s = springSolve(p, 0.52, 17);
          load.w = G * Math.max(0, 1 - easeIn(p));
          const q = lerpPose(settleFrom, lift, s);
          const sq = 1 - 0.06 * Math.sin(Math.PI * p);
          q.teal.sx = 1 / sq; q.teal.sy = sq;
          this.cur = q;
        }, () => tk === this.token)) break;
      }
      if (tk === this.token) {
        this.load = null;
        await this.moveTo(R, 100, E.rest);
      }
    }
    async loadTexture(tk) {
      const R = rest(), lift = clone(R);
      lift.blue.y = R.blue.y - RISE - 8;
      if (!await this.animate(180, E.linear, (_e, p) => {
        this.cur = lerpPose(R, lift, springSolve(p, 0.42, 14));
      }, () => tk === this.token)) return;
      let n = 0;
      while (tk === this.token) {
        const load = this.load = {kind: 'texture', gap: 0, off: [0, 0, 0, 0, 0], tone: Array(BANDS).fill(CAT.blue)};
        if (!await this.animate(110, E.linear, (_e, p) => {
          const s = springSolve(p, 0.44, 15);
          load.gap = 12 * s;
          this.cur.blue.sy = 1 + 0.08 * Math.sin(Math.PI * p);
          this.cur.blue.sx = 1 / this.cur.blue.sy;
        }, () => tk === this.token)) break;
        for (let r = 0; r < 2 && tk === this.token; r++) {
          const from = [...load.off], to = PATTERNS[n++ % PATTERNS.length].map(v => v * 1.35);
          load.tone = load.tone.map((_, i) => PLATES[(i + n + r * 2) % PLATES.length]); // a pop, never a blend
          if (!await this.animate(120, E.linear, (_e, p) => {
            const s = springSolve(p, 0.46, 16);
            load.off = from.map((f, i) => f + (to[i] - f) * s);
          }, () => tk === this.token)) break;
          if (!await this.sleep(160, tk)) break;
        }
        if (tk !== this.token) break;
        // Cascade back top to bottom with bouncy overshoot, snapping each band to #4F80CC.
        const from = [...load.off];
        await Promise.all(from.map((f, i) => this.sleep(i * 45, tk)
          .then(ok => ok && this.animate(120, E.linear, (_e, p) => {
            load.off[i] = f * (1 - springSolve(p, 0.48, 16));
          }, () => tk === this.token))
          .then(ok => { if (ok && tk === this.token) load.tone[i] = CAT.blue; })));
        if (tk !== this.token) break;
        if (!await this.animate(90, E.windup, e => { load.gap = 12 * (1 - e); }, () => tk === this.token)) break;
        this.load = null;
        this.cur.blue.sx = 1; this.cur.blue.sy = 1;
        this.touch();
        if (tk !== this.token || !await this.sleep(200, tk)) break;
      }
      if (tk === this.token) {
        this.load = null;
        await this.moveTo(R, 100, E.rest);
      }
    }
    // Calm's loaders: nothing lifts, leans, slides or changes colour, and the rhythm is slow. One piece
    // shows it's working with its own quietest gesture, and a new state lands within a step.
    async calmMesh(tk) {
      let last = -1;
      while (tk === this.token) {
        let i;
        do { i = Math.floor(Math.random() * CONFIGS.length); } while (i === last);
        last = i;
        const load = this.load = {kind: 'mesh', lines: CONFIGS[i], w: 0};
        await this.animate(240, E.windup, e => { load.w = G * e; });
        await this.sleep(700, tk);
        await this.animate(240, E.windup, e => { load.w = G * (1 - e); });
        this.load = null;
        this.touch();
        if (!await this.sleep(420, tk)) break;
      }
      this.load = null;
      this.touch();
    }
    async calmTexture(tk) {
      while (tk === this.token) {
        const load = this.load = {kind: 'texture', gap: 0, off: [0, 0, 0, 0, 0], tone: Array(BANDS).fill(CAT.blue)};
        await this.animate(240, E.windup, e => { load.gap = 9 * e; });
        await this.sleep(700, tk);
        await this.animate(240, E.windup, e => { load.gap = 9 * (1 - e); });
        this.load = null;
        this.touch();
        if (!await this.sleep(420, tk)) break;
      }
      this.load = null;
      this.touch();
    }
    async calmMaterial(tk) {
      while (tk === this.token) {
        const load = this.load = {kind: 'material', at: -1.5, ang: 25};
        await this.animate(620, E.move, e => { load.at = -1.5 + 2.9 * e; });
        this.load = null;
        this.touch();
        if (!await this.sleep(980, tk)) break;
      }
      this.load = null;
      this.touch();
    }
    async loadMaterial(tk) {
      const R = rest(), r = R.disc.r, D = 46, x0 = R.disc.x, base = 25;
      let right = false;
      while (tk === this.token) {
        const a = right ? x0 + D : x0, b = right ? x0 : x0 + D, load = this.load = {kind: 'material', at: -1.5, ang: base};
        if (!await this.animate(500, E.move, (e, p) => {
          const x = a + (b - a) * e;
          this.cur = {...this.cur, disc: {...this.cur.disc, x}};
          load.ang = base + (x - x0) / r * 180 / Math.PI;
          load.at = -1.5 + 2.9 * e;
          const vel = moveSlope(p) / MOVE_PEAK;
          const sx = 1 + 0.28 * vel;
          this.bend = sx > 1.001 ? {sx, sy: 1 / sx, ang: 0} : null;
        }, () => tk === this.token)) break;
        right = !right;
        this.load = null;
        this.bend = null;
        this.touch();
        // Smooth ramp into end-stop compression (55 ms cubic easeOut: 1.0 -> 0.86 X, 1.0 -> 1.15 Y).
        if (!await this.animate(55, p => 1 - (1 - p) ** 3, e => {
          this.bend = {sx: lerp(1, 0.86, e), sy: lerp(1, 1.15, e), ang: 0};
        }, () => tk === this.token)) break;
        // Smooth damped spring recovery back to 1.0 x 1.0 (220 ms, zeta = 0.65, omega = 15).
        if (!await this.animate(220, E.linear, (_e, p) => {
          const s = springSolve(p, 0.65, 15);
          this.bend = {sx: lerp(0.86, 1, s), sy: lerp(1.15, 1, s), ang: 0};
        }, () => tk === this.token)) break;
        this.bend = null;
        this.touch();
        if (tk !== this.token || !await this.sleep(right ? 80 : 180, tk)) break;
      }
    }
  }

  assembly.Engine = Engine;
  assembly.clock = clock;
})();
